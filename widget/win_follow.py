"""Win32 window tracking (follow Antigravity window) and global hotkey helper."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter

if sys.platform == "win32":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.windll.kernel32
    try:
        dwmapi = ctypes.windll.dwmapi
    except Exception:
        dwmapi = None

    DWMWA_EXTENDED_FRAME_BOUNDS = 9
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    GWLP_HWNDPARENT = -8
    GWL_EXSTYLE = -20
    WS_EX_TOPMOST = 0x00000008
    GW_HWNDPREV = 3
    GW_OWNER = 4
    HWND_TOP = wintypes.HWND(0)
    HWND_TOPMOST = wintypes.HWND(-1)
    HWND_NOTOPMOST = wintypes.HWND(-2)
    SWP_NOSIZE = 0x0001
    SWP_NOMOVE = 0x0002
    SWP_NOACTIVATE = 0x0010
    SWP_NOOWNERZORDER = 0x0200
    EVENT_SYSTEM_MINIMIZESTART = 0x0016
    EVENT_SYSTEM_MINIMIZEEND = 0x0017
    EVENT_OBJECT_LOCATIONCHANGE = 0x800B
    WINEVENT_OUTOFCONTEXT = 0x0000
    WINEVENT_SKIPOWNPROCESS = 0x0002
    WM_HOTKEY = 0x0312
    MOD_ALT = 0x0001
    MOD_SHIFT = 0x0004
    MOD_NOREPEAT = 0x4000
    VK_G = 0x47
    HOTKEY_ID = 0xA611

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    WINEVENTPROC = ctypes.WINFUNCTYPE(
        None,
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.HWND,
        wintypes.LONG,
        wintypes.LONG,
        wintypes.DWORD,
        wintypes.DWORD,
    )

    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindow.restype = wintypes.HWND
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = wintypes.LONG
    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.SetWinEventHook.argtypes = [
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HMODULE,
        WINEVENTPROC,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
    ]
    user32.SetWinEventHook.restype = wintypes.HANDLE
    user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
    user32.UnhookWinEvent.restype = wintypes.BOOL
    _SET_WINDOW_LONG_PTR = getattr(user32, "SetWindowLongPtrW", None) or getattr(user32, "SetWindowLongW", None)
    if _SET_WINDOW_LONG_PTR is not None:
        _SET_WINDOW_LONG_PTR.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        _SET_WINDOW_LONG_PTR.restype = ctypes.c_ssize_t
    try:
        user32.GetDpiForWindow.argtypes = [wintypes.HWND]
        user32.GetDpiForWindow.restype = wintypes.UINT
    except AttributeError:
        pass
    user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    user32.RegisterHotKey.restype = wintypes.BOOL
    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.UnregisterHotKey.restype = wintypes.BOOL

    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    class MSG(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("message", wintypes.UINT),
            ("wParam", wintypes.WPARAM),
            ("lParam", wintypes.LPARAM),
            ("time", wintypes.DWORD),
            ("pt", wintypes.POINT),
        ]
else:
    user32 = None
    kernel32 = None
    dwmapi = None
    _SET_WINDOW_LONG_PTR = None
    HOTKEY_ID = 0xA611


def _get_visible_window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """Return exact visible window rect using DWM extended frame bounds (fallback GetWindowRect)."""
    if sys.platform != "win32" or not hwnd:
        return None
    rect = wintypes.RECT()
    if dwmapi is not None:
        try:
            hr = dwmapi.DwmGetWindowAttribute(
                wintypes.HWND(hwnd),
                wintypes.DWORD(DWMWA_EXTENDED_FRAME_BOUNDS),
                ctypes.byref(rect),
                ctypes.sizeof(rect),
            )
            if hr == 0 and rect.right > rect.left and rect.bottom > rect.top:
                return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
        except Exception:
            pass
    if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
    return None


def _get_exe_name(pid: int) -> str:
    if sys.platform != "win32" or pid <= 0:
        return ""
    hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not hproc:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(512)
        if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
            path = buf.value
            return path.replace("/", "\\").rsplit("\\", 1)[-1].lower()
    finally:
        kernel32.CloseHandle(hproc)
    return ""


def get_window_dpi_scale(hwnd: int) -> float:
    """Return DPI scale factor for a Win32 window (e.g. 1.25 for 125% scaling)."""
    if sys.platform != "win32" or not hwnd:
        return 1.0
    try:
        dpi = int(user32.GetDpiForWindow(hwnd))
        if dpi > 0:
            return dpi / 96.0
    except Exception:
        pass
    return 1.0


def physical_rect_to_logical(rect: tuple[int, int, int, int], dpi_scale: float) -> tuple[int, int, int, int]:
    """Convert Win32 physical pixel bounds into Qt logical pixel bounds."""
    scale = dpi_scale if dpi_scale and dpi_scale > 0 else 1.0
    left, top, right, bottom = rect
    return (
        int(round(left / scale)),
        int(round(top / scale)),
        int(round(right / scale)),
        int(round(bottom / scale)),
    )


def get_foreground_hwnd_and_pid() -> tuple[int, int]:
    """Lightweight (hwnd, pid) lookup for the foreground window without OpenProcess."""
    if sys.platform != "win32":
        return (0, 0)
    fg_hwnd = user32.GetForegroundWindow()
    if not fg_hwnd:
        return (0, 0)
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(fg_hwnd, ctypes.byref(pid))
    return (int(fg_hwnd), int(pid.value))


def get_foreground_process_info() -> tuple[int, str]:
    """Return (pid, lowercase_exe_basename) for the current foreground window."""
    if sys.platform != "win32":
        return (0, "")
    fg_hwnd = user32.GetForegroundWindow()
    if not fg_hwnd:
        return (0, "")
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(fg_hwnd, ctypes.byref(pid))
    fg_pid = int(pid.value)
    return (fg_pid, _get_exe_name(fg_pid))


def find_antigravity_window() -> tuple[int, tuple[int, int, int, int], bool, bool] | None:
    """Return (hwnd, (left, top, right, bottom) in logical px, is_minimized, is_agy_foreground) or None."""
    if sys.platform != "win32":
        return None

    fg_hwnd = user32.GetForegroundWindow()
    _fg_pid, fg_exe = get_foreground_process_info()
    is_agy_fg = fg_exe == "antigravity.exe"
    candidates: list[tuple[int, int, int, tuple[int, int, int, int], bool, bool]] = []

    def enum_cb(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        exe = _get_exe_name(int(pid.value))
        if exe != "antigravity.exe":
            return True

        minimized = bool(user32.IsIconic(hwnd))
        raw_rect = _get_visible_window_rect(hwnd)
        if raw_rect is None:
            return True
        w = raw_rect[2] - raw_rect[0]
        h = raw_rect[3] - raw_rect[1]
        if not minimized and (w < 350 or h < 250):
            return True

        dpi_scale = get_window_dpi_scale(hwnd)
        logical_bounds = physical_rect_to_logical(raw_rect, dpi_scale)
        is_exact_fg = hwnd == fg_hwnd
        area = w * h if not minimized else 1
        candidates.append((1 if is_exact_fg else 0, area, int(hwnd), logical_bounds, minimized, is_agy_fg))
        return True

    cb = WNDENUMPROC(enum_cb)
    user32.EnumWindows(cb, 0)
    if not candidates:
        return None

    # Prioritize foreground Antigravity window, then largest visible window
    candidates.sort(key=lambda item: (item[0], 0 if item[4] else 1, item[1]), reverse=True)
    _, _, hwnd, bounds, minimized, agy_fg = candidates[0]
    return (hwnd, bounds, minimized, agy_fg)


def is_window_valid(hwnd: int) -> bool:
    """Return True if hwnd still refers to a valid visible Win32 window."""
    if sys.platform != "win32" or not hwnd:
        return False
    return bool(user32.IsWindow(wintypes.HWND(hwnd)) and user32.IsWindowVisible(wintypes.HWND(hwnd)))


def get_window_pid_tid(hwnd: int) -> tuple[int, int]:
    """Return (pid, tid) owning hwnd."""
    if sys.platform != "win32" or not hwnd:
        return (0, 0)
    pid = wintypes.DWORD(0)
    tid = int(user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid)))
    return (int(pid.value), tid)


def get_window_state(hwnd: int) -> tuple[tuple[int, int, int, int], bool] | None:
    """Fast single-HWND lookup returning ((left, top, right, bottom) in logical px, is_minimized)."""
    if sys.platform != "win32" or not hwnd:
        return None
    if not user32.IsWindow(wintypes.HWND(hwnd)) or not user32.IsWindowVisible(wintypes.HWND(hwnd)):
        return None
    minimized = bool(user32.IsIconic(wintypes.HWND(hwnd)))
    raw_rect = _get_visible_window_rect(hwnd)
    if raw_rect is None:
        return None
    dpi_scale = get_window_dpi_scale(hwnd)
    logical_bounds = physical_rect_to_logical(raw_rect, dpi_scale)
    return (logical_bounds, minimized)


def get_window_owner(hwnd: int) -> int:
    """Return real Win32 GW_OWNER HWND (0 if unowned)."""
    if sys.platform != "win32" or not hwnd:
        return 0
    try:
        return int(user32.GetWindow(wintypes.HWND(hwnd), GW_OWNER) or 0)
    except Exception:
        return 0


def is_window_topmost(hwnd: int) -> bool:
    """Return True if hwnd currently has WS_EX_TOPMOST set."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        ex = int(user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE))
        return bool(ex & WS_EX_TOPMOST)
    except Exception:
        return False


def compute_zorder_action(
    chain_above_host: list[tuple[int, bool, bool]],
    overlay_hwnd: int,
) -> tuple[str, int]:
    """Given windows ordered bottom-to-top strictly above host_hwnd as (hwnd, visible, topmost),
    return the minimal Z-order action to keep overlay immediately above host_hwnd and below
    any visible non-topmost window covering host_hwnd.
    """
    seen_overlay = False
    for hwnd, visible, topmost in chain_above_host:
        if hwnd == overlay_hwnd:
            seen_overlay = True
            continue
        if visible and not topmost:
            if seen_overlay:
                return ("noop", 0)
            return ("insert_after", hwnd)
    if seen_overlay:
        return ("noop", 0)
    return ("hwnd_top", 0)


def is_window_above(overlay_hwnd: int, host_hwnd: int, max_steps: int = 512) -> bool:
    """Return True if overlay_hwnd appears above host_hwnd in Win32 Z-order."""
    if sys.platform != "win32" or not overlay_hwnd or not host_hwnd:
        return False
    cur = int(host_hwnd)
    for _ in range(max_steps):
        prev = int(user32.GetWindow(wintypes.HWND(cur), GW_HWNDPREV) or 0)
        if not prev:
            return False
        if prev == int(overlay_hwnd):
            return True
        cur = prev
    return False


def ensure_stacked_immediately_above(overlay_hwnd: int, host_hwnd: int) -> bool:
    """Keep overlay strictly above host_hwnd and strictly below any visible window covering host_hwnd."""
    if sys.platform != "win32" or not overlay_hwnd or not host_hwnd:
        return False
    if is_window_topmost(overlay_hwnd):
        set_window_topmost(overlay_hwnd, False)
    if get_window_owner(overlay_hwnd) != int(host_hwnd):
        set_window_owner(overlay_hwnd, host_hwnd)

    chain: list[tuple[int, bool, bool]] = []
    cur = int(host_hwnd)
    for _ in range(512):
        prev = int(user32.GetWindow(wintypes.HWND(cur), GW_HWNDPREV) or 0)
        if not prev:
            break
        vis = bool(user32.IsWindowVisible(wintypes.HWND(prev)))
        top = is_window_topmost(prev)
        chain.append((prev, vis, top))
        cur = prev

    action, ref_hwnd = compute_zorder_action(chain, int(overlay_hwnd))
    if action == "noop":
        return False
    insert_after = wintypes.HWND(ref_hwnd) if action == "insert_after" else HWND_TOP
    try:
        return bool(
            user32.SetWindowPos(
                wintypes.HWND(overlay_hwnd),
                insert_after,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER,
            )
        )
    except Exception:
        return False


def set_window_owner(child_hwnd: int, owner_hwnd: int) -> bool:
    """Bind child_hwnd's Z-order owner via GWLP_HWNDPARENT (0 clears owner)."""
    if sys.platform != "win32" or not child_hwnd or _SET_WINDOW_LONG_PTR is None:
        return False
    try:
        ctypes.set_last_error(0)
        _SET_WINDOW_LONG_PTR(wintypes.HWND(child_hwnd), GWLP_HWNDPARENT, int(owner_hwnd))
        return ctypes.get_last_error() == 0
    except Exception:
        return False


def set_window_topmost(hwnd: int, topmost: bool) -> bool:
    """Toggle HWND_TOPMOST vs HWND_NOTOPMOST without recreating the Qt HWND."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        insert_after = HWND_TOPMOST if topmost else HWND_NOTOPMOST
        return bool(
            user32.SetWindowPos(
                wintypes.HWND(hwnd),
                insert_after,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )
        )
    except Exception:
        return False


class WindowLocationWatcher:
    """Subscribes to Win32 EVENT_OBJECT_LOCATIONCHANGE & minimize events for 0ms drag follow."""

    def __init__(self) -> None:
        self._target_hwnd = 0
        self._on_moved: Callable[[], None] | None = None
        self._proc = None
        self._hooks: list[int] = []

    def attach(self, hwnd: int, on_moved: Callable[[], None]) -> bool:
        if sys.platform != "win32" or not hwnd:
            self.detach()
            return False
        if self._target_hwnd == hwnd and self._hooks:
            self._on_moved = on_moved
            return True

        self.detach()
        pid, tid = get_window_pid_tid(hwnd)
        if pid <= 0 or tid <= 0:
            return False

        self._target_hwnd = int(hwnd)
        self._on_moved = on_moved

        def _cb(
            _h_hook: int,
            _event: int,
            ev_hwnd: int,
            id_object: int,
            id_child: int,
            _ev_thread: int,
            _ev_time: int,
        ) -> None:
            try:
                if ev_hwnd and int(ev_hwnd) == self._target_hwnd and id_object == 0 and id_child == 0:
                    cb = self._on_moved
                    if cb is not None:
                        cb()
            except Exception:
                pass

        self._proc = WINEVENTPROC(_cb)
        flags = WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS
        for ev_min, ev_max in (
            (EVENT_OBJECT_LOCATIONCHANGE, EVENT_OBJECT_LOCATIONCHANGE),
            (EVENT_SYSTEM_MINIMIZESTART, EVENT_SYSTEM_MINIMIZEEND),
        ):
            hh = user32.SetWinEventHook(ev_min, ev_max, None, self._proc, pid, tid, flags)
            if hh:
                self._hooks.append(int(hh))
        return bool(self._hooks)

    def detach(self) -> None:
        if sys.platform == "win32":
            for hh in self._hooks:
                try:
                    user32.UnhookWinEvent(wintypes.HANDLE(hh))
                except Exception:
                    pass
        self._hooks.clear()
        self._proc = None
        self._target_hwnd = 0
        self._on_moved = None


class HotkeyEventFilter(QAbstractNativeEventFilter):
    """Global Alt+Shift+G hotkey filter for Windows."""

    def __init__(self, on_hotkey: Callable[[], None]) -> None:
        super().__init__()
        self._on_hotkey = on_hotkey
        self._registered = False

    def register(self) -> bool:
        if sys.platform != "win32" or self._registered:
            return self._registered
        ok = bool(user32.RegisterHotKey(None, HOTKEY_ID, MOD_ALT | MOD_SHIFT | MOD_NOREPEAT, VK_G))
        self._registered = ok
        return ok

    def unregister(self) -> None:
        if sys.platform != "win32" or not self._registered:
            return
        try:
            user32.UnregisterHotKey(None, HOTKEY_ID)
        except Exception:
            pass
        self._registered = False

    def nativeEventFilter(self, event_type: bytes, message: int) -> tuple[bool, int]:
        if sys.platform == "win32" and event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                    self._on_hotkey()
                    return True, 0
            except Exception:
                pass
        return False, 0
