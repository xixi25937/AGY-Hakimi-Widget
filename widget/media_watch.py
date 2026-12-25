"""Lightweight Windows SMTC playback monitor & compact music mini-window locator."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from typing import Any, Callable

from .win_follow import physical_rect_to_logical

if sys.platform == "win32":
    import ctypes
    import ctypes.wintypes as wt

    _u32 = ctypes.windll.user32
    _k32 = ctypes.windll.kernel32
    _ENUM_PROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    _CREATE_NO_WINDOW = 0x08000000
else:
    _u32 = None
    _k32 = None
    _ENUM_PROC = None
    _CREATE_NO_WINDOW = 0

_APP_PROC_MAP: list[tuple[str, tuple[str, ...]]] = [
    ("msedge", ("msedge.exe",)),
    ("chrome", ("chrome.exe",)),
    ("firefox", ("firefox.exe",)),
    ("brave", ("brave.exe",)),
    ("opera", ("opera.exe",)),
    ("spotify", ("spotify.exe",)),
    ("cloudmusic", ("cloudmusic.exe",)),
    ("netease", ("cloudmusic.exe",)),
    ("qqmusic", ("qqmusic.exe",)),
    ("kugou", ("kugou.exe",)),
    ("kuwo", ("kwmusic.exe", "kuwomusic.exe")),
    ("lx-music", ("lx-music-desktop.exe",)),
    ("potplayer", ("potplayermini64.exe", "potplayermini.exe")),
    ("vlc", ("vlc.exe",)),
    ("bilibili", ("bilibili.exe",)),
    ("applemusic", ("applemusic.exe",)),
    ("itunes", ("itunes.exe",)),
    ("musicbee", ("musicbee.exe",)),
    ("foobar", ("foobar2000.exe",)),
    ("mpv", ("mpv.exe",)),
    ("groovemusic", ("music.ui.exe", "microsoft.media.player.exe")),
    ("media.player", ("microsoft.media.player.exe",)),
]

_BROWSER_PROCS = ("msedge.exe", "chrome.exe", "firefox.exe", "brave.exe", "opera.exe")
_PIP_KEYWORDS = ("画中画", "picture-in-picture", "picture in picture", "miniplayer", "迷你", "小窗")

_SMTC_PS_SCRIPT = r"""
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await-WinRT($op, $type) {
    $asTaskGeneric.MakeGenericMethod($type).Invoke($null, @($op)).GetAwaiter().GetResult()
}
$mgrType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType=WindowsRuntime]
$propType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties, Windows.Media.Control, ContentType=WindowsRuntime]
$mgr = Await-WinRT ($mgrType::RequestAsync()) $mgrType
while ($true) {
    if ($env:AGY_PARENT_PID -and -not (Get-Process -Id ([int]$env:AGY_PARENT_PID) -ErrorAction SilentlyContinue)) {
        break
    }
    $out = @{ playing = $false; app = ''; title = ''; artist = '' }
    try {
        $chosen = $null
        foreach ($s in $mgr.GetSessions()) {
            $pi = $s.GetPlaybackInfo()
            if ($pi -and $pi.PlaybackStatus.ToString() -eq 'Playing') {
                $chosen = $s
                break
            }
        }
        if ($null -ne $chosen) {
            $out.playing = $true
            $out.app = [string]$chosen.SourceAppUserModelId
            try {
                $mp = Await-WinRT ($chosen.TryGetMediaPropertiesAsync()) $propType
                if ($mp) {
                    $out.title = [string]$mp.Title
                    $out.artist = [string]$mp.Artist
                }
            } catch {}
        }
    } catch {}
    Write-Output ($out | ConvertTo-Json -Compress)
    [Console]::Out.Flush()
    Start-Sleep -Seconds 3
}
""".strip()


def app_id_to_process_names(app_id: str) -> tuple[str, ...]:
    """Map an SMTC SourceAppUserModelId to likely lowercase Windows process exe names."""
    low = (app_id or "").strip().lower()
    if not low:
        return ()
    for token, procs in _APP_PROC_MAP:
        if token in low:
            return procs
    base = low.split("!")[0].split("\\")[-1].strip()
    if base.endswith(".exe"):
        return (base,)
    if base and "." not in base:
        return (f"{base}.exe",)
    return ()


def score_music_window(
    proc_name: str,
    title: str,
    rect: tuple[int, int, int, int],
    screen_size: tuple[int, int],
    target_procs: tuple[str, ...],
    media_title: str = "",
) -> int:
    """Score a visible window as a music/video mini-window candidate (<=0 means reject)."""
    w = rect[2] - rect[0]
    h = rect[3] - rect[1]
    if w < 100 or h < 60:
        return 0
    sw = max(1, int(screen_size[0]))
    sh = max(1, int(screen_size[1]))

    proc_low = (proc_name or "").lower()
    title_low = (title or "").lower()
    is_pip = any(k in title_low for k in _PIP_KEYWORDS)

    if not is_pip and w >= 0.85 * sw and h >= 0.85 * sh:
        return 0

    proc_match = any(p in proc_low for p in target_procs) if target_procs else False
    if target_procs and not proc_match:
        return 0
    if not target_procs and not is_pip:
        return 0

    mt = (media_title or "").strip().lower()
    title_match = len(mt) >= 3 and mt[:10] in title_low
    is_browser = any(bp in proc_low for bp in _BROWSER_PROCS)
    # Ignore unrelated small browser popups unless they are explicit PiP or show the track title
    if is_browser and not is_pip and not title_match:
        return 0

    score = 10 if proc_match else 0
    if is_pip:
        score += 100
    if title_match:
        score += 55
    if w <= 0.72 * sw and h <= 0.72 * sh:
        score += 45
    return score


def _get_hwnd_scale(hwnd: int) -> float:
    if _u32 is None:
        return 1.0
    try:
        dpi = int(_u32.GetDpiForWindow(hwnd))
        return max(1.0, dpi / 96.0) if dpi > 0 else 1.0
    except Exception:
        return 1.0


def find_music_mini_window(
    app_id: str,
    media_title: str,
    own_pid: int,
    screen_size: tuple[int, int],
) -> dict[str, Any] | None:
    """Find the best compact visible music/PiP window in Qt logical screen coordinates."""
    if sys.platform != "win32" or _u32 is None or _k32 is None:
        return None
    target_procs = app_id_to_process_names(app_id)
    best_score = 0
    best_win: dict[str, Any] | None = None

    def _cb(hwnd: int, _lparam: int) -> bool:
        nonlocal best_score, best_win
        try:
            if not _u32.IsWindowVisible(hwnd) or _u32.IsIconic(hwnd):
                return True
            pid = wt.DWORD()
            _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == own_pid:
                return True
            tlen = _u32.GetWindowTextLengthW(hwnd)
            if tlen <= 0:
                return True
            tbuf = ctypes.create_unicode_buffer(tlen + 1)
            _u32.GetWindowTextW(hwnd, tbuf, tlen + 1)
            title = tbuf.value

            proc_name = ""
            ph = _k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
            if ph:
                try:
                    pbuf = ctypes.create_unicode_buffer(260)
                    sz = wt.DWORD(260)
                    if _k32.QueryFullProcessImageNameW(ph, 0, pbuf, ctypes.byref(sz)):
                        proc_name = pbuf.value.rsplit("\\", 1)[-1]
                finally:
                    _k32.CloseHandle(ph)

            r = wt.RECT()
            if not _u32.GetWindowRect(hwnd, ctypes.byref(r)):
                return True
            scale = _get_hwnd_scale(hwnd)
            lrect = physical_rect_to_logical((r.left, r.top, r.right, r.bottom), scale)
            sc = score_music_window(proc_name, title, lrect, screen_size, target_procs, media_title)
            if sc > best_score:
                best_score = sc
                best_win = {
                    "hwnd": int(hwnd),
                    "title": title,
                    "proc": proc_name,
                    "rect": list(lrect),
                }
        except Exception:
            pass
        return True

    cb_fn = _ENUM_PROC(_cb)
    _u32.EnumWindows(cb_fn, 0)
    return best_win


def compute_listen_spot(
    music_rect: tuple[int, int, int, int] | list[int],
    bounds: tuple[int, int, int, int],
    mascot_w: float,
    mascot_h: float,
) -> tuple[float, float, bool]:
    """Compute (offset_x, offset_y, face_flipped) beside music_rect relative to bounds."""
    ml_win, mt_win, mr_win, mb_win = (float(v) for v in music_rect)
    bl, bt, br, bb = (float(v) for v in bounds)
    min_ox = 8.0
    max_ox = max(8.0, (br - bl) - mascot_w - 8.0)
    min_oy = 42.0
    max_oy = max(42.0, (bb - bt) - mascot_h - 12.0)

    if mr_win - 6.0 + mascot_w <= br - 8.0:
        ox = mr_win - 6.0 - bl
        oy = mb_win - mascot_h - bt
        face_flipped = False
    elif ml_win + 6.0 - mascot_w >= bl + 8.0:
        ox = ml_win + 6.0 - mascot_w - bl
        oy = mb_win - mascot_h - bt
        face_flipped = True
    elif mt_win - mascot_h + 4.0 >= bt + 42.0:
        ox = (ml_win + mr_win - mascot_w) * 0.5 - bl
        oy = mt_win - mascot_h + 4.0 - bt
        face_flipped = False
    else:
        ox = (ml_win + mr_win - mascot_w) * 0.5 - bl
        oy = mb_win + 6.0 - bt
        face_flipped = False

    ox = max(min_ox, min(max_ox, ox))
    oy = max(min_oy, min(max_oy, oy))
    return ox, oy, face_flipped


class MediaWatcher:
    """Background daemon polling Windows SMTC via one hidden PowerShell helper."""

    def __init__(
        self,
        on_update: Callable[[dict[str, Any]], None],
        get_screen_size: Callable[[], tuple[int, int]],
        own_pid: int | None = None,
    ) -> None:
        self._on_update = on_update
        self._get_screen_size = get_screen_size
        self._own_pid = own_pid if own_pid is not None else os.getpid()
        self._stop = threading.Event()
        self._proc: subprocess.Popen[str] | None = None
        self._thread: threading.Thread | None = None
        self._last_key: tuple[Any, ...] | None = None

    def start(self) -> None:
        if sys.platform != "win32" or self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="agy-media-watch", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def _run(self) -> None:
        try:
            proc = subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command", _SMTC_PS_SCRIPT],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env={**os.environ, "AGY_PARENT_PID": str(self._own_pid)},
                creationflags=_CREATE_NO_WINDOW,
            )
            self._proc = proc
        except Exception:
            return

        assert proc.stdout is not None
        for line in proc.stdout:
            if self._stop.is_set():
                break
            raw = line.strip()
            if not raw or not raw.startswith("{"):
                continue
            try:
                data = json.loads(raw)
            except Exception:
                continue
            playing = bool(data.get("playing"))
            app = str(data.get("app") or "")
            title = str(data.get("title") or "")
            artist = str(data.get("artist") or "")
            win_info: dict[str, Any] | None = None
            if playing:
                try:
                    win_info = find_music_mini_window(app, title, self._own_pid, self._get_screen_size())
                except Exception:
                    win_info = None
            wrect = tuple(win_info["rect"]) if win_info is not None else None
            key = (playing, app, title, artist, wrect)
            if key != self._last_key:
                self._last_key = key
                self._on_update({
                    "playing": playing,
                    "app": app,
                    "title": title,
                    "artist": artist,
                    "window": win_info,
                })
        self.stop()
