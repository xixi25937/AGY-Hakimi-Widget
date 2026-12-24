"""AGY 哈基米猫娘挂件 — Main PySide6 transparent floating companion widget."""

from __future__ import annotations

import math
import os
import random
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

# Allow direct execution: python widget/main.py
if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _iter_python_candidates(env_path: str | None = None, prefer_windowless: bool = True) -> list[Path]:
    """Return deduplicated Python executables found in PATH (plus parent of Scripts/) and conda roots."""
    exe_name = ("pythonw.exe" if prefer_windowless else "python.exe") if sys.platform == "win32" else "python3"
    raw_dirs: list[Path] = []
    path_str = os.environ.get("PATH", "") if env_path is None else env_path
    for entry in path_str.split(os.pathsep):
        entry = entry.strip().strip('"')
        if not entry:
            continue
        p = Path(entry)
        raw_dirs.append(p)
        if p.name.lower() == "scripts":
            raw_dirs.append(p.parent)

    conda_prefix = os.environ.get("CONDA_PREFIX", "").strip()
    if conda_prefix:
        raw_dirs.append(Path(conda_prefix))
    home = Path.home()
    for name in ("miniforge3", "mambaforge", "anaconda3", "miniconda3"):
        raw_dirs.append(home / name)

    try:
        self_resolved = Path(sys.executable).resolve()
    except OSError:
        self_resolved = Path(sys.executable)

    seen: set[Path] = set()
    out: list[Path] = []
    for d in raw_dirs:
        cand = d / exe_name
        if not cand.is_file():
            continue
        try:
            key = cand.resolve()
        except OSError:
            key = cand
        if key == self_resolved or key in seen:
            continue
        seen.add(key)
        out.append(cand)
    return out


def _reexec_with_pyside6() -> None:
    if os.environ.get("AGY_WIDGET_REEXEC") == "1":
        return
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if sys.platform == "win32" else 0
    for cand in _iter_python_candidates(prefer_windowless=(sys.platform == "win32")):
        try:
            probe = subprocess.run(
                [str(cand), "-c", "import PySide6, PIL"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                creationflags=flags,
            )
        except Exception:
            continue
        if probe.returncode == 0:
            env = dict(os.environ)
            env["AGY_WIDGET_REEXEC"] = "1"
            rc = subprocess.call(
                [str(cand), str(Path(__file__).resolve()), *sys.argv[1:]],
                env=env,
                creationflags=flags,
            )
            raise SystemExit(rc)


try:
    import PySide6  # noqa: F401
except ModuleNotFoundError:
    _reexec_with_pyside6()
    raise

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QGuiApplication,
    QIcon,
    QMovie,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QApplication,
    QMenu,
    QSystemTrayIcon,
    QWidget,
)

from widget.bubble import BubbleState, draw_speech_bubble, draw_thinking_chip
from widget.ledger import (
    fetch_agy_usage,
    fetch_api_balance,
    get_status_snapshot,
    scan_transcripts_today,
)
from widget.paths import (
    CUSTOM_QUOTES_PATH,
    DEFAULT_MASCOT_PATH,
    LOGO_PATH,
    PIXEL_MASCOT_GIF,
    PIXEL_MASCOT_PNG,
    load_config,
    read_json,
    save_config,
)
from widget.quotes import get_burn_tier, pick_party_quote, pick_quote, pick_turn_reaction
from widget.server import WidgetControlServer, notify_existing_instance
from widget.settings_dialog import SettingsDialog
from widget.sounds import SoundPlayer
from widget.win_follow import (
    HotkeyEventFilter,
    WindowLocationWatcher,
    ensure_stacked_immediately_above,
    find_antigravity_window,
    get_foreground_hwnd_and_pid,
    get_window_owner,
    get_window_state,
    is_window_above,
    is_window_topmost,
    is_window_valid,
    set_window_owner,
    set_window_topmost,
)


def should_show_in_follow_mode(
    win_exists: bool,
    win_minimized: bool,
    agy_foreground: bool = False,
    is_self_fg: bool = False,
    settings_open: bool = False,
    menu_open: bool = False,
    manual_grace_active: bool = False,
) -> bool:
    """Return True when the widget should stay visible in Antigravity-follow mode.

    Uses Win32 owned-window Z-order (GWLP_HWNDPARENT) so overlapping windows
    naturally cover both Antigravity and the widget, while clicking another
    window side-by-side keeps the widget visible on Antigravity.
    """
    if manual_grace_active or is_self_fg or settings_open or menu_open:
        return True
    if not win_exists or win_minimized:
        return False
    return True


def compute_snap_decision(
    mascot_rect_screen: tuple[float, float, float, float],
    bounds: tuple[int, int, int, int],
) -> tuple[str, str, int, int]:
    """Decide (snap_h, snap_v, free_offset_x, free_offset_y) from the mascot's visual rect."""
    ml, mt, mr, mb = mascot_rect_screen
    bl, bt, br, bb = bounds
    bw = max(1.0, float(br - bl))
    bh = max(1.0, float(bb - bt))
    mcx = (ml + mr) / 2.0
    mcy = (mt + mb) / 2.0
    rx = (mcx - bl) / bw
    ry = (mcy - bt) / bh

    if rx < 0.25 or (ml - bl) <= 48:
        snap_h = "left"
    elif rx > 0.75 or (br - mr) <= 48:
        snap_h = "right"
    else:
        snap_h = "none"

    if ry < 0.22 or (mt - bt) <= 56:
        snap_v = "top"
    elif ry > 0.75 or (bb - mb) <= 48:
        snap_v = "bottom"
    else:
        snap_v = "none"

    free_ox = int(round(ml - bl))
    free_oy = int(round(mt - bt))
    return (snap_h, snap_v, free_ox, free_oy)

# Logical base dimensions at scale=1.0
BASE_MASCOT_W = 148
BASE_MASCOT_H = 148
BASE_BUBBLE_W = 264
BASE_BUBBLE_H = 152
BASE_GAP_X = -10  # Slight tuck toward mascot ear
BASE_GAP_Y = -20
BASE_PAD = 10


def _fmt_tok(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(int(n))


class GeminiCatWidget(QWidget):
    _agy_updated = Signal(dict)
    _api_updated = Signal(dict)
    _scan_updated = Signal(dict)

    def __init__(self, start_server: bool = True, register_hotkey: bool = True) -> None:
        super().__init__()
        self.cfg: dict[str, Any] = load_config()
        self.sound_player = SoundPlayer()
        self.bubble = BubbleState()

        self._mascot_pixmap = QPixmap()
        self._mascot_movie: QMovie | None = None
        self._is_pixel_mascot = False
        self._loaded_mascot_key: tuple[str, str] = ("", "")
        self._loaded_scale = 0.0
        self._scaled_pm_cache_key: tuple[int, int, int, float, bool] | None = None
        self._scaled_pm_cache: QPixmap | None = None
        self._flipped = self.cfg.get("snap_h", "right") == "left"
        self._hovered = False
        self._user_hidden = False
        self._follow_hidden = False
        self._menu_open = False
        self._manual_show_until = 0.0
        self._tracked_hwnd = 0
        self._owner_attached_hwnd = 0
        self._last_enum_ts = 0.0
        self._last_fg_hwnd = 0
        self._last_zorder_ts = 0.0
        self._refresh_lock = threading.Lock()
        self._refresh_in_flight = False
        self._loc_watcher = WindowLocationWatcher()

        # View cycle index: 0=today, 1=last_turn, 2=quota_or_api, 3=quote1, 4=quote2, 5=close
        self._cycle_idx = -1
        self._last_quote_text = ""

        # Animation & party particle state
        self._squish_x = 1.0
        self._squish_y = 1.0
        self._squish_target_x = 1.0
        self._squish_target_y = 1.0
        self._squish_vx = 0.0
        self._squish_vy = 0.0
        self._phase = 0.0
        self._particles: list[dict[str, float | str]] = []
        self._click_times: list[float] = []

        # Thinking indicator
        self._thinking_until = 0.0
        self._thinking_model = ""

        # Cached backend snapshots
        self._status = get_status_snapshot()
        self._agy_status: dict[str, Any] = {"ok": False, "signed_in": False, "summary": "待查询"}
        self._api_status: dict[str, Any] = {"ok": False, "disabled": True, "error": "未启用"}
        self._last_hero_num = 0.0

        # Drag state
        self._press_global: QPoint | None = None
        self._press_win_pos: QPoint | None = None
        self._dragging = False
        self._pressed_on_mascot = False
        self._pressed_on_bubble = False

        # Dialog & Tray
        self._settings_dlg: SettingsDialog | None = None
        self._tray: QSystemTrayIcon | None = None
        self._hotkey_filter: HotkeyEventFilter | None = None
        self._server: WidgetControlServer | None = None

        # Frameless translucent tool window (Z-order managed via Win32 owner / topmost)
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)
        self.setWindowTitle("AGY 哈基米猫娘挂件")

        # Load mascot & initial geometry
        self._load_mascot()
        self._apply_window_size()
        self._snap_anim = QPropertyAnimation(self, b"pos", self)
        self._snap_anim.setDuration(200)
        self._snap_anim.setEasingCurve(QEasingCurve.OutCubic)

        # Auto-close timer for turn cost bubble
        self._turn_close_timer = QTimer(self)
        self._turn_close_timer.setSingleShot(True)
        self._turn_close_timer.timeout.connect(self._on_turn_bubble_timeout)

        # Hover grace timer so ⋯ button stays clickable across transparent gaps
        self._hover_leave_timer = QTimer(self)
        self._hover_leave_timer.setSingleShot(True)
        self._hover_leave_timer.setInterval(450)
        self._hover_leave_timer.timeout.connect(self._on_hover_leave_timeout)

        # Animation timer (runs gently for breathing/squish/rolling number/thinking chip)
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(33)
        self._anim_timer.timeout.connect(self._tick_anim)
        self._anim_timer.start()

        # Window follow timer (16ms 60Hz fallback alongside 0ms SetWinEventHook)
        self._follow_timer = QTimer(self)
        self._follow_timer.setInterval(16)
        self._follow_timer.timeout.connect(self._tick_follow)
        self._follow_timer.start()

        # Periodic background data refresh (60s)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(60_000)
        self._refresh_timer.timeout.connect(self.refresh_all_async)
        self._refresh_timer.start()

        # Signals from background threads
        self._agy_updated.connect(self._on_agy_updated)
        self._api_updated.connect(self._on_api_updated)
        self._scan_updated.connect(self._on_scan_updated)

        # Initial placement
        self._reposition_to_anchor(animate=False)

        # System tray
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._init_tray()

        # Control server (for hooks & CLI/skill control)
        if start_server:
            self._server = WidgetControlServer(get_geometry=self._geometry_snapshot, parent=self)
            self._server.event_received.connect(self._on_hook_event)
            self._server.command_received.connect(self._on_command)
            self._server.start()

        # Global hotkey Alt+Shift+G
        if register_hotkey and self.cfg.get("hotkey_enabled", True):
            app = QApplication.instance()
            if app is not None:
                self._hotkey_filter = HotkeyEventFilter(self.toggle_visibility)
                if self._hotkey_filter.register():
                    app.installNativeEventFilter(self._hotkey_filter)

        # Kick off initial scan + quota refresh
        QTimer.singleShot(250, self.refresh_all_async)

    # ---- Layout geometry helpers ----
    def _scale(self) -> float:
        return max(0.6, min(2.2, float(self.cfg.get("scale", 1.0))))

    def _apply_window_size(self) -> None:
        s = self._scale()
        self._loaded_scale = s
        self._scaled_pm_cache_key = None
        self._scaled_pm_cache = None
        w = int((BASE_BUBBLE_W + BASE_MASCOT_W + BASE_GAP_X + BASE_PAD * 2) * s)
        h = int((max(BASE_MASCOT_H, BASE_BUBBLE_H) + 34 + BASE_PAD * 2) * s)
        self.setFixedSize(w, h)

    def _mascot_rect(self) -> QRectF:
        s = self._scale()
        mw = BASE_MASCOT_W * s
        mh = BASE_MASCOT_H * s
        pad = BASE_PAD * s
        y = self.height() - mh - pad
        x = pad if self._flipped else self.width() - mw - pad
        return QRectF(x, y, mw, mh)

    def _bubble_rect(self) -> QRectF:
        s = self._scale()
        bw = BASE_BUBBLE_W * s
        bh = BASE_BUBBLE_H * s
        pad = BASE_PAD * s
        y = pad + 4 * s
        x = self.width() - bw - pad if self._flipped else pad
        return QRectF(x, y, bw, bh)

    def _menu_btn_rect(self) -> QRectF:
        s = self._scale()
        mr = self._mascot_rect()
        sz = 26.0 * s
        # Place neatly near upper outer corner of mascot (within hover-grace zone)
        x = mr.left() + 6 * s if self._flipped else mr.right() - sz - 6 * s
        y = mr.top() + 6 * s
        return QRectF(x, y, sz, sz)

    def _resolve_mascot_path(self) -> tuple[Path, bool]:
        preset = str(self.cfg.get("mascot_preset") or "default")
        custom = str(self.cfg.get("custom_mascot_path") or "").strip()
        if preset == "pixel_mini":
            if PIXEL_MASCOT_GIF.is_file():
                return PIXEL_MASCOT_GIF, True
            if PIXEL_MASCOT_PNG.is_file():
                return PIXEL_MASCOT_PNG, True
        elif preset == "custom" and custom and Path(custom).is_file():
            is_px = Path(custom).stem.lower().startswith(("pixel-", "pixel_"))
            return Path(custom), is_px
        return DEFAULT_MASCOT_PATH, False

    def _load_mascot(self) -> None:
        if self._mascot_movie is not None:
            self._mascot_movie.stop()
            self._mascot_movie.deleteLater()
            self._mascot_movie = None

        target, is_pixel = self._resolve_mascot_path()
        self._is_pixel_mascot = is_pixel
        self._loaded_mascot_key = (
            str(self.cfg.get("mascot_preset") or "default"),
            str(self.cfg.get("custom_mascot_path") or "").strip(),
        )
        self._scaled_pm_cache_key = None
        self._scaled_pm_cache = None

        if target.suffix.lower() == ".gif":
            movie = QMovie(str(target))
            movie.frameChanged.connect(lambda _idx: self.update())
            movie.start()
            self._mascot_movie = movie
            self._mascot_pixmap = movie.currentPixmap()
        else:
            pm = QPixmap(str(target))
            if pm.isNull() and target != DEFAULT_MASCOT_PATH:
                pm = QPixmap(str(DEFAULT_MASCOT_PATH))
                self._is_pixel_mascot = False
            self._mascot_pixmap = pm
        self.update()

    def set_mascot_preset(self, preset: str) -> None:
        if preset not in ("default", "pixel_mini", "custom"):
            preset = "default"
        self.cfg["mascot_preset"] = preset
        save_config(self.cfg)
        self._load_mascot()
        if hasattr(self, "_a_pixel") and self._a_pixel is not None:
            self._a_pixel.setChecked(preset == "pixel_mini")
        if self._settings_dlg and self._settings_dlg.isVisible():
            self._settings_dlg.sync_mascot_controls()
        self.spawn_party_particles(10)

    def toggle_pixel_mascot(self) -> None:
        cur = str(self.cfg.get("mascot_preset") or "default")
        self.set_mascot_preset("default" if cur == "pixel_mini" else "pixel_mini")

    # ---- Tray Icon ----
    def _init_tray(self) -> None:
        icon = QIcon(str(LOGO_PATH)) if LOGO_PATH.is_file() else self.style().standardIcon(self.style().StandardPixmap.SP_ComputerIcon)
        tray = QSystemTrayIcon(icon, self)
        tray.setToolTip("AGY 哈基米猫娘挂件 (Alt+Shift+G)")

        menu = QMenu()
        a_toggle = QAction("显示 / 隐藏挂件 (Alt+Shift+G)", self)
        a_toggle.triggered.connect(self.toggle_visibility)
        menu.addAction(a_toggle)

        a_quote = QAction("弹一条 Gemini 语录", self)
        a_quote.triggered.connect(self.show_random_quote)
        menu.addAction(a_quote)

        a_today = QAction("显示今日用量", self)
        a_today.triggered.connect(self.show_today_stat)
        menu.addAction(a_today)

        a_party = QAction("🔥 烧额度狂欢！", self)
        a_party.triggered.connect(lambda: self.show_party_bubble(0))
        menu.addAction(a_party)

        menu.addSeparator()
        self._a_pixel = QAction("👾 像素迷你哈基米", self, checkable=True)
        self._a_pixel.setChecked(str(self.cfg.get("mascot_preset") or "default") == "pixel_mini")
        self._a_pixel.triggered.connect(lambda checked: self.set_mascot_preset("pixel_mini" if checked else "default"))
        menu.addAction(self._a_pixel)

        self._a_follow = QAction("跟随 Antigravity 窗口", self, checkable=True)
        self._a_follow.setChecked(self.cfg.get("follow_mode", "antigravity") == "antigravity")
        self._a_follow.triggered.connect(self._toggle_follow_mode)
        menu.addAction(self._a_follow)

        a_reset = QAction("重置位置到右下角", self)
        a_reset.triggered.connect(self.reset_position)
        menu.addAction(a_reset)

        a_refresh = QAction("立即刷新数据", self)
        a_refresh.triggered.connect(self.refresh_all_async)
        menu.addAction(a_refresh)

        a_settings = QAction("设置与账本…", self)
        a_settings.triggered.connect(self.open_settings)
        menu.addAction(a_settings)

        menu.addSeparator()
        a_quit = QAction("退出挂件", self)
        a_quit.triggered.connect(self.quit_app)
        menu.addAction(a_quit)

        tray.setContextMenu(menu)
        tray.activated.connect(lambda reason: self.toggle_visibility() if reason == QSystemTrayIcon.Trigger else None)
        tray.show()
        self._tray = tray

    def _toggle_follow_mode(self, checked: bool) -> None:
        self.cfg["follow_mode"] = "antigravity" if checked else "desktop"
        save_config(self.cfg)
        self._follow_hidden = False
        self._sync_zorder_mode(self._tracked_hwnd)
        if not self._user_hidden:
            self.show()
        self._reposition_to_anchor(animate=True)

    def _sync_zorder_mode(self, target_hwnd: int) -> None:
        widget_hwnd = int(self.winId())
        mode = self.cfg.get("follow_mode", "antigravity")
        if mode == "antigravity" and target_hwnd:
            self._loc_watcher.attach(target_hwnd, self._on_target_moved)
            ensure_stacked_immediately_above(widget_hwnd, target_hwnd)
            self._owner_attached_hwnd = get_window_owner(widget_hwnd)
            return

        self._loc_watcher.detach()
        if get_window_owner(widget_hwnd) != 0:
            set_window_owner(widget_hwnd, 0)
        self._owner_attached_hwnd = 0
        if mode == "desktop" and not is_window_topmost(widget_hwnd):
            set_window_topmost(widget_hwnd, True)

    def _on_target_moved(self) -> None:
        """Called synchronously by Win32 SetWinEventHook on every pixel of AGY window move/resize."""
        if self._dragging or self._user_hidden:
            return
        if self.cfg.get("follow_mode", "antigravity") != "antigravity":
            return
        if not self._tracked_hwnd:
            return
        st = get_window_state(self._tracked_hwnd)
        if st is None:
            return
        bounds, minimized = st
        if minimized:
            if not self._follow_hidden or self.isVisible():
                self._follow_hidden = True
                self.hide()
            return
        if self._follow_hidden and not self._user_hidden:
            self._follow_hidden = False
            self.show()
        target = self._compute_anchor_pos(bounds)
        if target != self.pos():
            if self._snap_anim.state() == QPropertyAnimation.Running:
                self._snap_anim.stop()
            self.move(target)

    # ---- Positioning & Window Follow ----
    def _target_bounds(self) -> tuple[int, int, int, int, bool]:
        """Return (left, top, right, bottom, is_minimized)."""
        mode = self.cfg.get("follow_mode", "antigravity")
        if mode == "antigravity":
            if self._tracked_hwnd and is_window_valid(self._tracked_hwnd):
                st = get_window_state(self._tracked_hwnd)
                if st is not None:
                    b, minimized = st
                    return b[0], b[1], b[2], b[3], minimized
            win = find_antigravity_window()
            if win is not None:
                self._tracked_hwnd = win[0]
                bounds = win[1]
                return bounds[0], bounds[1], bounds[2], bounds[3], win[2]

        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            return geo.left(), geo.top(), geo.right(), geo.bottom(), False
        return 0, 0, 1280, 720, False

    def _geometry_snapshot(self) -> dict[str, Any]:
        mode = self.cfg.get("follow_mode", "antigravity")
        l, t, r, b, minimized = self._target_bounds()
        widget_hwnd = int(self.winId())
        real_owner = get_window_owner(widget_hwnd)
        return {
            "visible": bool(self.isVisible()),
            "pos": [int(self.x()), int(self.y())],
            "size": [int(self.width()), int(self.height())],
            "bounds": [int(l), int(t), int(r), int(b)],
            "minimized": bool(minimized),
            "follow_mode": mode,
            "mascot_preset": str(self.cfg.get("mascot_preset") or "default"),
            "tracked_hwnd": int(self._tracked_hwnd),
            "owner_hwnd": int(real_owner),
            "topmost": bool(is_window_topmost(widget_hwnd)),
            "above_host": bool(is_window_above(widget_hwnd, self._tracked_hwnd)) if self._tracked_hwnd else False,
        }

    def _compute_anchor_pos(self, bounds: tuple[int, int, int, int]) -> QPoint:
        left, top, right, bottom = bounds
        snap_h = self.cfg.get("snap_h", "right")
        snap_v = self.cfg.get("snap_v", "bottom")
        ox = int(self.cfg.get("offset_x", 24))
        oy = int(self.cfg.get("offset_y", 32))
        mr = self._mascot_rect()

        if snap_h == "left":
            mascot_left = left + 8.0
        elif snap_h == "right":
            mascot_left = right - 8.0 - mr.width()
        else:
            mascot_left = left + float(ox)
            mascot_left = max(left + 4.0, min(right - mr.width() - 4.0, mascot_left))

        if snap_v == "top":
            mascot_top = top + 42.0
        elif snap_v == "bottom":
            mascot_top = bottom - 8.0 - mr.height()
        else:
            mascot_top = top + float(oy)
            mascot_top = max(top + 36.0, min(bottom - mr.height() - 4.0, mascot_top))

        win_x = mascot_left - mr.left()
        win_y = mascot_top - mr.top()

        # Clamp strictly so the mascot rect stays 100% inside the containing screen's availableGeometry
        cx = int(win_x + mr.center().x())
        cy = int(win_y + mr.center().y())
        screen = QGuiApplication.screenAt(QPoint(cx, cy)) or QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            min_win_x = geo.left() - mr.left()
            max_win_x = (geo.right() + 1) - mr.right()
            min_win_y = geo.top() - mr.top()
            max_win_y = (geo.bottom() + 1) - mr.bottom()
            win_x = max(min_win_x, min(max_win_x, win_x))
            win_y = max(min_win_y, min(max_win_y, win_y))

            # If bubble is visible and room permits, keep bubble inside screen horizontally too
            if self.bubble.visible and self.width() <= geo.width():
                win_x = max(float(geo.left()), min(float(geo.right() + 1 - self.width()), win_x))
        return QPoint(int(round(win_x)), int(round(win_y)))

    def _reposition_to_anchor(self, animate: bool = False) -> None:
        l, t, r, b, minimized = self._target_bounds()
        if minimized and self.cfg.get("follow_mode") == "antigravity":
            return

        old_flipped = self._flipped
        old_mascot_x = self.x() + self._mascot_rect().left()
        new_flipped = self.cfg.get("snap_h", "right") == "left"
        self._flipped = new_flipped
        target = self._compute_anchor_pos((l, t, r, b))

        if animate and self.isVisible():
            start_pos = self.pos()
            if new_flipped != old_flipped:
                # Keep the mascot's visual X continuous across the mirror flip (no teleport jump!)
                start_pos = QPoint(int(round(old_mascot_x - self._mascot_rect().left())), self.y())
                self.move(start_pos)
            self._snap_anim.stop()
            self._snap_anim.setStartValue(start_pos)
            self._snap_anim.setEndValue(target)
            self._snap_anim.start()
        else:
            self.move(target)
        self.update()

    def _tick_follow(self) -> None:
        if self._dragging or self._user_hidden:
            return

        mode = self.cfg.get("follow_mode", "antigravity")
        if mode == "antigravity":
            now = time.monotonic()
            # Re-enumerate only when cached HWND is missing/invalid or every 1.5s
            if (
                not self._tracked_hwnd
                or not is_window_valid(self._tracked_hwnd)
                or (now - self._last_enum_ts) >= 1.5
            ):
                self._last_enum_ts = now
                win = find_antigravity_window()
                if win is not None:
                    self._tracked_hwnd = int(win[0])
                else:
                    self._tracked_hwnd = 0

            fg_hwnd, fg_pid = get_foreground_hwnd_and_pid()
            if (
                fg_hwnd != self._last_fg_hwnd
                or self._tracked_hwnd != self._owner_attached_hwnd
                or (now - self._last_zorder_ts) >= 0.25
            ):
                self._last_fg_hwnd = fg_hwnd
                self._last_zorder_ts = now
                self._sync_zorder_mode(self._tracked_hwnd)

            st = get_window_state(self._tracked_hwnd) if self._tracked_hwnd else None
            is_self_fg = fg_pid == os.getpid()
            settings_open = bool(self._settings_dlg and self._settings_dlg.isVisible())
            manual_grace = now < self._manual_show_until
            should_show = should_show_in_follow_mode(
                win_exists=(st is not None),
                win_minimized=bool(st[1]) if st is not None else False,
                agy_foreground=False,
                is_self_fg=is_self_fg,
                settings_open=settings_open,
                menu_open=self._menu_open,
                manual_grace_active=manual_grace,
            )
            if not should_show:
                if not self._follow_hidden or self.isVisible():
                    self._follow_hidden = True
                    self.hide()
                return

            if self._follow_hidden and not self._user_hidden:
                self._follow_hidden = False
                self.show()
                self._sync_zorder_mode(self._tracked_hwnd)

            if st is not None and self._snap_anim.state() != QPropertyAnimation.Running:
                target = self._compute_anchor_pos(st[0])
                if target != self.pos():
                    self.move(target)
            return

        # Desktop free-standing mode: always topmost & visible unless user hid it
        self._sync_zorder_mode(0)
        if self._follow_hidden and not self._user_hidden:
            self._follow_hidden = False
            self.show()
        if self._snap_anim.state() != QPropertyAnimation.Running:
            l, t, r, b, _ = self._target_bounds()
            target = self._compute_anchor_pos((l, t, r, b))
            if target != self.pos():
                self.move(target)

    def reset_position(self) -> None:
        self.cfg["snap_h"] = "right"
        self.cfg["snap_v"] = "bottom"
        self.cfg["offset_x"] = 24
        self.cfg["offset_y"] = 32
        self._flipped = False
        save_config(self.cfg)
        self._user_hidden = False
        self._follow_hidden = False
        self.show()
        self._reposition_to_anchor(animate=True)

    # ---- Background Data Refresh ----
    def refresh_all_async(self) -> None:
        with self._refresh_lock:
            if self._refresh_in_flight:
                return
            self._refresh_in_flight = True

        def _worker() -> None:
            try:
                scan_transcripts_today()
                snap = get_status_snapshot()
                self._scan_updated.emit(snap)

                if self.cfg.get("agy_quota_enabled", True):
                    agy = fetch_agy_usage(timeout_sec=8.0)
                    self._agy_updated.emit(agy)

                ap = self.cfg.get("api_provider", {})
                if ap.get("type", "none") != "none":
                    api = fetch_api_balance(ap, use_cache=True)
                    self._api_updated.emit(api)
            finally:
                with self._refresh_lock:
                    self._refresh_in_flight = False

        threading.Thread(target=_worker, daemon=True).start()

    def _on_scan_updated(self, snap: dict[str, Any]) -> None:
        self._status = snap
        if self._settings_dlg and self._settings_dlg.isVisible():
            self._settings_dlg.refresh_ledger_views()
        # Only update displayed bubble if it's currently showing today stat and NOT protected turn-cost bubble
        if self.bubble.visible and self.bubble.mode == "stat" and not self.bubble.cost_bubble_active and self._cycle_idx == 0:
            self.show_today_stat(animate_roll=True)

    def _on_agy_updated(self, res: dict[str, Any]) -> None:
        self._agy_status = res
        if self._settings_dlg and self._settings_dlg.isVisible():
            self._settings_dlg.refresh_ledger_views()

    def _on_api_updated(self, res: dict[str, Any]) -> None:
        self._api_status = res
        if self._settings_dlg and self._settings_dlg.isVisible():
            self._settings_dlg.refresh_ledger_views()

    # ---- Bubble Presentation ----
    def _fmt_cost(self, usd: float) -> tuple[str, float, str]:
        cur = self.cfg.get("currency", "CNY")
        rate = float(self.cfg.get("usd_cny_rate", 7.25))
        if cur == "CNY":
            return "¥", usd * rate, ""
        return "$", usd, ""

    def show_today_stat(self, animate_roll: bool = True) -> None:
        if not self.cfg.get("bubble_enabled", True) or self.bubble.cost_bubble_active:
            return
        self._turn_close_timer.stop()
        today = self._status.get("today", {})
        total = int(today.get("total_tokens", 0))
        cache_pct = float(self._status.get("cache_ratio", 0.0)) * 100.0
        usd = float(today.get("est_usd", 0.0))
        sym, val, suf = self._fmt_cost(usd)
        turns = int(today.get("turns", 0))
        steps = int(today.get("steps", 0))

        self.bubble = BubbleState(
            visible=True,
            mode="stat",
            badge="✦ 今日 AGY 用量",
            label=f"共 {_fmt_tok(total)} tokens · 缓存 {cache_pct:.0f}%",
            hero=f"{sym}{val:.2f}" if sym == "¥" else f"{sym}{val:.4f}",
            hint=f"{turns} 轮 / {steps} 步 · 再点切换下一个",
            cost_bubble_active=False,
            anim_prefix=sym,
            anim_suffix=suf,
            anim_decimals=2 if sym == "¥" else 4,
            anim_from=self._last_hero_num if animate_roll else val,
            anim_to=val,
            anim_progress=0.0 if (animate_roll and abs(val - self._last_hero_num) > 0.0001) else 1.0,
        )
        self._last_hero_num = val
        self._cycle_idx = 0
        self.update()

    def show_last_turn_stat(self) -> None:
        if not self.cfg.get("bubble_enabled", True):
            return
        self._turn_close_timer.stop()
        t = self._status.get("last_turn")
        if not t:
            self.bubble = BubbleState(
                visible=True,
                mode="stat",
                badge="✦ 最近一轮",
                label="暂无记录的轮次",
                hero="快去发句话吧~",
                hint="下次对话结束后自动记账喵",
            )
        else:
            usd = float(t.get("est_usd", 0.0))
            sym, val, _ = self._fmt_cost(usd)
            tok = int(t.get("total_tokens", 0))
            inp = int(t.get("input_tokens", 0))
            cache = int(t.get("cache_read_tokens", 0))
            total_prompt = inp + cache
            ratio = (cache / total_prompt) if total_prompt > 0 else 0.0
            self.bubble = BubbleState(
                visible=True,
                mode="stat",
                badge="✦ 最近一轮消耗",
                label=str(t.get("model", "gemini"))[:26],
                hero=f"{_fmt_tok(tok)} · {sym}{val:.2f}" if sym == "¥" else f"{_fmt_tok(tok)} · {sym}{val:.4f}",
                hint=pick_turn_reaction(tok, ratio, str(t.get("model", ""))),
            )
        self._cycle_idx = 1
        self.update()

    def show_quota_or_api(self) -> None:
        if not self.cfg.get("bubble_enabled", True):
            return
        self._turn_close_timer.stop()
        if self._api_status.get("ok"):
            bal = float(self._api_status.get("balance", 0.0))
            cur = self._api_status.get("currency", "CNY")
            sym = "¥" if cur == "CNY" else "$"
            drop = float(self._api_status.get("today_drop", 0.0))
            prov = str(self._api_status.get("provider", "API")).upper()
            self.bubble = BubbleState(
                visible=True,
                mode="stat",
                badge=f"✦ {prov} 账户余额",
                label="外部 API 实时观测",
                hero=f"{sym}{bal:.2f}",
                hint=f"今日已观测下降 {sym}{drop:.2f}" + (" (缓存)" if self._api_status.get("stale") else ""),
            )
        elif self._agy_status.get("signed_in"):
            self.bubble = BubbleState(
                visible=True,
                mode="stat",
                badge="✦ AGY 官方额度",
                label="CLI 账户查询",
                hero=str(self._agy_status.get("summary", "已登录"))[:16],
                hint="数据源：agy usage --json",
            )
        else:
            self.bubble = BubbleState(
                visible=True,
                mode="stat",
                badge="✦ AGY 官方额度",
                label="CLI 未登录",
                hero="已用本机账本",
                hint="在设置 → 额度与 API 中点击 agy login",
            )
        self._cycle_idx = 2
        self.update()

    def show_random_quote(self, cycle_slot: int = 3) -> None:
        if not self.cfg.get("bubble_enabled", True):
            return
        self._turn_close_timer.stop()
        custom = read_json(CUSTOM_QUOTES_PATH, [])
        cat, text = pick_quote(
            self.cfg.get("quote_categories"),
            custom if isinstance(custom, list) else [],
            last_text=self._last_quote_text,
        )
        self._last_quote_text = text
        self.bubble = BubbleState(
            visible=True,
            mode="quote",
            badge="",
            quote_text=text,
            cost_bubble_active=False,
        )
        self._cycle_idx = cycle_slot
        self.update()

    def show_turn_end_bubble(self, turn: dict[str, Any]) -> None:
        if not self.cfg.get("turn_bubble_enabled", True):
            return
        tok = int(turn.get("total_tokens", 0))
        inp = int(turn.get("input_tokens", 0))
        cache = int(turn.get("cache_read_tokens", 0))
        total_prompt = inp + cache
        ratio = (cache / total_prompt) if total_prompt > 0 else 0.0
        usd = float(turn.get("est_usd", 0.0))
        sym, val, _ = self._fmt_cost(usd)
        hero = f"{_fmt_tok(tok)} · {sym}{val:.2f}" if sym == "¥" else f"{_fmt_tok(tok)} · {sym}{val:.4f}"

        self.bubble = BubbleState(
            visible=True,
            mode="turn_cost",
            badge="✦ 本轮结算",
            label="上一轮对话消耗:",
            hero=hero,
            hint=pick_turn_reaction(tok, ratio, str(turn.get("model", ""))),
            cost_bubble_active=True,
        )
        self._turn_close_timer.stop()
        close_sec = int(self.cfg.get("turn_bubble_close_sec", 6))
        if close_sec > 0:
            self._turn_close_timer.start(close_sec * 1000)

        self.sound_player.play(
            "turn_done",
            sound_set=str(self.cfg.get("sound_set", "meow")),
            volume=float(self.cfg.get("volume", 0.6)),
            enabled=bool(self.cfg.get("sound_enabled", True)),
        )
        self.update()

    def spawn_party_particles(self, count: int = 18) -> None:
        s = self._scale()
        mr = self._mascot_rect()
        palette = ("#A8B2FF", "#E692F2", "#FCD660", "#C4E8FF", "#FF8AC4", "#FFFFFF")
        kinds = ("star", "heart", "pixel")
        cx = mr.center().x()
        cy = mr.top() + mr.height() * 0.28
        for _ in range(max(1, int(count))):
            angle = random.uniform(-math.pi * 0.88, -math.pi * 0.12)
            speed = random.uniform(2.2, 5.6) * s
            life = random.uniform(0.85, 1.45)
            self._particles.append({
                "x": cx + random.uniform(-mr.width() * 0.26, mr.width() * 0.26),
                "y": cy + random.uniform(-mr.height() * 0.10, mr.height() * 0.16),
                "vx": math.cos(angle) * speed,
                "vy": math.sin(angle) * speed - random.uniform(0.6, 1.8) * s,
                "size": random.uniform(3.5, 6.5) * s,
                "life": life,
                "max_life": life,
                "color": random.choice(palette),
                "kind": random.choice(kinds),
            })
        if len(self._particles) > 80:
            del self._particles[:-80]
        self.update()

    def show_party_bubble(self, combo_count: int = 0) -> None:
        self._turn_close_timer.stop()
        self.spawn_party_particles(20)
        self._squish_vy -= 0.14
        self._squish_vx += 0.08
        self.sound_player.play(
            "turn_done",
            sound_set=str(self.cfg.get("sound_set", "meow")),
            volume=float(self.cfg.get("volume", 0.6)),
            enabled=bool(self.cfg.get("sound_enabled", True)),
        )
        if not self.cfg.get("bubble_enabled", True):
            self.update()
            return
        today = self._status.get("today", {})
        total = int(today.get("total_tokens", 0))
        usd = float(today.get("est_usd", 0.0))
        sym, val, _ = self._fmt_cost(usd)
        cost_str = f"{sym}{val:.2f}" if sym == "¥" else f"{sym}{val:.4f}"
        badge, tier_title, _ = get_burn_tier(total)
        self.bubble = BubbleState(
            visible=True,
            mode="party",
            badge=badge,
            label=f"今日已烧 {_fmt_tok(total)} · {cost_str}",
            hero=f"连戳 ×{combo_count}!" if combo_count >= 5 else tier_title,
            hint=pick_party_quote(total, combo_count=combo_count),
            cost_bubble_active=False,
        )
        self._turn_close_timer.start(7000)
        self.update()

    def show_welcome_bubble(self, text: str | None = None) -> None:
        msg = text or "哈基米报到喵✦ 点击我查看今日 Token 用量、切换语录，右键可打开设置！"
        self.bubble = BubbleState(
            visible=True,
            mode="quote",
            badge="",
            quote_text=msg,
            cost_bubble_active=False,
        )
        self._turn_close_timer.stop()
        self._turn_close_timer.start(8000)
        self.update()

    def _on_turn_bubble_timeout(self) -> None:
        self.bubble.cost_bubble_active = False
        self.bubble.visible = False
        self._cycle_idx = -1
        self.update()

    def _advance_cycle(self) -> None:
        if self.bubble.cost_bubble_active:
            self._turn_close_timer.stop()
            self.bubble.cost_bubble_active = False
            self.bubble.visible = False
            self._cycle_idx = -1
            self.update()
            return

        nxt = (self._cycle_idx + 1) % 6
        if nxt == 0:
            self.show_today_stat(animate_roll=True)
        elif nxt == 1:
            self.show_last_turn_stat()
        elif nxt == 2:
            self.show_quota_or_api()
        elif nxt == 3:
            self.show_random_quote(cycle_slot=3)
        elif nxt == 4:
            self.show_random_quote(cycle_slot=4)
        else:
            self.bubble.visible = False
            self._cycle_idx = -1
            self.update()

    # ---- Hook & Control Server Handlers ----
    def _on_hook_event(self, payload: dict[str, Any]) -> None:
        ev = str(payload.get("event") or "")
        if ev == "thinking":
            self._thinking_model = str(payload.get("model") or "")
            self._thinking_until = time.monotonic() + 25.0
            self.update()
        elif ev == "turn_end":
            self._thinking_until = 0.0
            turn = payload.get("turn")
            self.refresh_all_async()
            if isinstance(turn, dict):
                self._status["last_turn"] = turn
                self.show_turn_end_bubble(turn)
        elif ev == "welcome":
            self.show_welcome_bubble(payload.get("text"))
        elif ev == "quote":
            self.show_random_quote()

    def _on_command(self, cmd: str, payload: dict[str, Any]) -> None:
        if cmd == "show":
            self._user_hidden = False
            self._follow_hidden = False
            self._manual_show_until = time.monotonic() + 2.5
            self.show()
            self._sync_zorder_mode(self._tracked_hwnd)
            if payload.get("welcome"):
                self.show_welcome_bubble(payload.get("text"))
        elif cmd == "hide":
            self._user_hidden = True
            self.hide()
        elif cmd == "toggle":
            self.toggle_visibility()
        elif cmd == "refresh":
            self.refresh_all_async()
        elif cmd == "quote":
            self.show_random_quote()
        elif cmd == "party":
            self.show_party_bubble(int(payload.get("combo", 0) or 0))
        elif cmd == "mascot":
            preset = str(payload.get("preset") or "").strip()
            if preset in ("default", "pixel_mini", "custom"):
                self.set_mascot_preset(preset)
            else:
                self.toggle_pixel_mascot()
        elif cmd == "quit":
            self.quit_app()

    def toggle_visibility(self) -> None:
        if self.isVisible():
            self._user_hidden = True
            self.hide()
        else:
            self._user_hidden = False
            self._follow_hidden = False
            self._manual_show_until = time.monotonic() + 2.5
            self.show()
            self._reposition_to_anchor(animate=False)
            self._sync_zorder_mode(self._tracked_hwnd)

    # ---- Animation Tick ----
    def _tick_anim(self) -> None:
        self._phase += 0.08
        dirty = False

        # Spring physics for Q-弹 squish bounce
        k = 0.30
        damp = 0.62
        fx = (self._squish_target_x - self._squish_x) * k
        fy = (self._squish_target_y - self._squish_y) * k
        self._squish_vx = (self._squish_vx + fx) * damp
        self._squish_vy = (self._squish_vy + fy) * damp
        if abs(self._squish_vx) > 0.0005 or abs(self._squish_vy) > 0.0005 or abs(self._squish_target_x - self._squish_x) > 0.001:
            self._squish_x += self._squish_vx
            self._squish_y += self._squish_vy
            dirty = True

        # Rolling number animation (~350ms)
        if self.bubble.visible and self.bubble.anim_progress < 1.0:
            self.bubble.anim_progress = min(1.0, self.bubble.anim_progress + 0.095)
            dirty = True

        # Thinking chip bob
        if time.monotonic() < self._thinking_until:
            dirty = True
        elif self._thinking_until > 0.0:
            self._thinking_until = 0.0
            dirty = True

        # Idle breathing float
        if self.cfg.get("breath_enabled", True) and self.isVisible():
            dirty = True

        # Celebratory party / petting sparkles
        if self._particles:
            s = self._scale()
            gravity = 0.28 * s
            alive: list[dict[str, float | str]] = []
            for p in self._particles:
                life = float(p["life"]) - 0.033
                if life <= 0:
                    continue
                vy = float(p["vy"]) + gravity
                p["x"] = float(p["x"]) + float(p["vx"])
                p["y"] = float(p["y"]) + vy
                p["vy"] = vy
                p["life"] = life
                alive.append(p)
            self._particles = alive
            dirty = True

        if dirty:
            self.update()

    def _draw_particles(self, painter: QPainter) -> None:
        if not self._particles:
            return
        painter.save()
        painter.setPen(QPen(QColor("#3B2D7A"), 1.0))
        for p in self._particles:
            life = float(p["life"])
            max_life = max(0.01, float(p["max_life"]))
            alpha = max(0, min(255, int(255 * (life / max_life))))
            color = QColor(str(p["color"]))
            color.setAlpha(alpha)
            painter.setBrush(color)
            x = float(p["x"])
            y = float(p["y"])
            r = float(p["size"])
            kind = str(p["kind"])
            if kind == "star":
                inner = r * 0.36
                poly = QPolygonF([
                    QPointF(x, y - r),
                    QPointF(x + inner, y - inner),
                    QPointF(x + r, y),
                    QPointF(x + inner, y + inner),
                    QPointF(x, y + r),
                    QPointF(x - inner, y + inner),
                    QPointF(x - r, y),
                    QPointF(x - inner, y - inner),
                ])
                painter.drawPolygon(poly)
            elif kind == "heart":
                u = max(1.5, round(r * 0.42))
                painter.setPen(Qt.NoPen)
                for dx, dy in ((-1, -1), (1, -1), (-1.5, 0), (-0.5, 0), (0.5, 0), (1.5, 0), (-0.5, 1), (0.5, 1)):
                    painter.drawRect(QRectF(x + dx * u, y + dy * u, u, u))
                painter.setPen(QPen(QColor("#3B2D7A"), 1.0))
            else:
                sq = max(2.0, round(r * 0.9))
                painter.drawRect(QRectF(round(x - sq / 2.0), round(y - sq / 2.0), sq, sq))
        painter.restore()

    # ---- Painting ----
    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        s = self._scale()

        # Draw speech bubble behind/beside mascot head
        if self.bubble.visible:
            draw_speech_bubble(painter, self._bubble_rect(), self._flipped, self.bubble, scale=s)

        # Draw mascot with bottom-center anchor for squish + idle breathing
        mr = self._mascot_rect()
        pm = self._mascot_movie.currentPixmap() if self._mascot_movie else self._mascot_pixmap
        if not pm.isNull():
            breath_y = math.sin(self._phase * 0.7) * 2.2 * s if self.cfg.get("breath_enabled", True) else 0.0
            anchor_x = mr.center().x()
            anchor_y = mr.bottom() + breath_y

            painter.save()
            painter.translate(anchor_x, anchor_y)
            flip_x = -1.0 if self._flipped else 1.0
            painter.scale(flip_x * self._squish_x, self._squish_y)
            dpr = self.devicePixelRatioF()
            tw = max(1, int(mr.width() * dpr))
            th = max(1, int(mr.height() * dpr))
            cache_key = (int(pm.cacheKey()), tw, th, round(dpr, 2), self._is_pixel_mascot)
            if cache_key == self._scaled_pm_cache_key and self._scaled_pm_cache is not None:
                scaled = self._scaled_pm_cache
            else:
                mode = Qt.FastTransformation if self._is_pixel_mascot else Qt.SmoothTransformation
                scaled = pm.scaled(QSize(tw, th), Qt.KeepAspectRatio, mode)
                scaled.setDevicePixelRatio(dpr)
                self._scaled_pm_cache_key = cache_key
                self._scaled_pm_cache = scaled
            if self._is_pixel_mascot:
                painter.setRenderHint(QPainter.SmoothPixmapTransform, False)
            # Center horizontally and align bottom
            sw = scaled.width() / dpr
            sh = scaled.height() / dpr
            painter.drawPixmap(QPointF(-sw / 2.0, -sh), scaled)
            painter.restore()

        # Celebratory star/heart/pixel particle burst
        self._draw_particles(painter)

        # Thinking sparkle chip
        if time.monotonic() < self._thinking_until and not self.bubble.visible:
            draw_thinking_chip(painter, mr, "✦ 算力全开...", self._phase, scale=s)

        # Hover menu button (⋯)
        if self._hovered:
            br = self._menu_btn_rect()
            painter.save()
            painter.setPen(QPen(QColor("#3B2D7A"), 1.6))
            painter.setBrush(QColor(255, 255, 255, 238))
            painter.drawEllipse(br)
            painter.setPen(QColor("#4A34A8"))
            dot_r = max(1.6, 1.9 * s)
            cy = br.center().y()
            for dx in (-5.0 * s, 0.0, 5.0 * s):
                painter.setBrush(QColor("#4A34A8"))
                painter.drawEllipse(QPointF(br.center().x() + dx, cy), dot_r, dot_r)
            painter.restore()

        painter.end()

    # ---- Pointer Interaction ----
    def enterEvent(self, _event: Any) -> None:
        self._hover_leave_timer.stop()
        self._hovered = True
        self.update()

    def leaveEvent(self, _event: Any) -> None:
        # Keep ⋯ button alive while cursor crosses the transparent gap toward it
        self._hover_leave_timer.start(450)

    def _on_hover_leave_timeout(self) -> None:
        if self.isVisible():
            s = self._scale()
            local = QPointF(self.mapFromGlobal(QCursor.pos()))
            pad = 8.0 * s
            in_mascot = self._mascot_rect().adjusted(-pad, -pad, pad, pad).contains(local)
            in_menu = self._menu_btn_rect().adjusted(-pad, -pad, pad, pad).contains(local)
            if in_mascot or in_menu:
                self._hovered = True
                self._hover_leave_timer.start(250)
                return
        self._hovered = False
        self.update()

    def mousePressEvent(self, event: Any) -> None:
        pos = event.position()
        if event.button() == Qt.RightButton:
            self._show_context_menu(QCursor.pos())
            return
        if event.button() != Qt.LeftButton:
            return

        # Menu pill click (slight extra hit padding for easy clicking)
        s = self._scale()
        if self._hovered and self._menu_btn_rect().adjusted(-4 * s, -4 * s, 4 * s, 4 * s).contains(pos):
            self._hover_leave_timer.stop()
            self.open_settings()
            return

        self._pressed_on_mascot = self._mascot_rect().contains(pos)
        self._pressed_on_bubble = self.bubble.visible and self._bubble_rect().contains(pos)
        if not (self._pressed_on_mascot or self._pressed_on_bubble):
            return

        self._press_global = event.globalPosition().toPoint()
        self._press_win_pos = self.pos()
        self._dragging = False

        if self._pressed_on_mascot:
            self._squish_target_x = 1.07
            self._squish_target_y = 0.87
            self.sound_player.play(
                "press",
                sound_set=str(self.cfg.get("sound_set", "meow")),
                volume=float(self.cfg.get("volume", 0.6)),
                enabled=bool(self.cfg.get("sound_enabled", True)),
                custom_press=str(self.cfg.get("custom_press_wav", "")),
                custom_release=str(self.cfg.get("custom_release_wav", "")),
            )

    def mouseMoveEvent(self, event: Any) -> None:
        if self._press_global is None or self._press_win_pos is None:
            return
        delta = event.globalPosition().toPoint() - self._press_global
        if not self._dragging and (delta.x() * delta.x() + delta.y() * delta.y()) >= 9:
            self._dragging = True
            self._snap_anim.stop()
        if self._dragging:
            self.move(self._press_win_pos + delta)

    def mouseReleaseEvent(self, event: Any) -> None:
        if event.button() != Qt.LeftButton:
            return
        was_dragging = self._dragging
        was_mascot = self._pressed_on_mascot
        was_bubble = self._pressed_on_bubble
        self._press_global = None
        self._press_win_pos = None
        self._dragging = False
        self._pressed_on_mascot = False
        self._pressed_on_bubble = False

        if was_mascot:
            self._squish_target_x = 1.0
            self._squish_target_y = 1.0
            self.sound_player.play(
                "release",
                sound_set=str(self.cfg.get("sound_set", "meow")),
                volume=float(self.cfg.get("volume", 0.6)),
                enabled=bool(self.cfg.get("sound_enabled", True)),
                custom_press=str(self.cfg.get("custom_press_wav", "")),
                custom_release=str(self.cfg.get("custom_release_wav", "")),
            )

        if was_dragging:
            self._apply_quarter_zone_snap()
        elif was_bubble or was_mascot:
            if was_mascot:
                now = time.monotonic()
                self._click_times = [ts for ts in self._click_times if now - ts <= 2.5]
                self._click_times.append(now)
                if len(self._click_times) >= 5:
                    combo = len(self._click_times)
                    self._click_times.clear()
                    self.show_party_bubble(combo_count=combo)
                    return
                self.spawn_party_particles(3)
                self.refresh_all_async()
            self._advance_cycle()

    def _apply_quarter_zone_snap(self) -> None:
        l, t, r, b, _ = self._target_bounds()
        mr = self._mascot_rect()
        mascot_screen = (
            self.x() + mr.left(),
            self.y() + mr.top(),
            self.x() + mr.right(),
            self.y() + mr.bottom(),
        )
        snap_h, snap_v, free_ox, free_oy = compute_snap_decision(mascot_screen, (l, t, r, b))
        self.cfg["snap_h"] = snap_h
        self.cfg["snap_v"] = snap_v
        if snap_h == "none":
            self.cfg["offset_x"] = free_ox
        if snap_v == "none":
            self.cfg["offset_y"] = free_oy

        save_config(self.cfg)
        self._reposition_to_anchor(animate=True)

    def _show_context_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        menu.addAction("✦ 今日用量", self.show_today_stat)
        menu.addAction("⏱ 最近一轮消耗", self.show_last_turn_stat)
        menu.addAction("💰 额度 / API 余额", self.show_quota_or_api)
        menu.addAction("💬 随机 Gemini 语录", self.show_random_quote)
        menu.addAction("🔥 烧额度狂欢！", lambda: self.show_party_bubble(0))
        is_px = str(self.cfg.get("mascot_preset") or "default") == "pixel_mini"
        menu.addAction("👾 切换为经典猫娘" if is_px else "👾 切换为像素迷你哈基米", self.toggle_pixel_mascot)
        menu.addSeparator()
        menu.addAction("🔄 立即刷新数据", self.refresh_all_async)
        menu.addAction("📍 重置位置到右下角", self.reset_position)
        menu.addAction("⚙ 设置与账本…", self.open_settings)
        menu.addSeparator()
        menu.addAction("隐藏挂件 (Alt+Shift+G)", self.toggle_visibility)
        menu.addAction("退出挂件", self.quit_app)
        self._menu_open = True
        try:
            menu.exec(global_pos)
        finally:
            self._menu_open = False

    # ---- Settings Dialog ----
    def open_settings(self) -> None:
        if self._settings_dlg is None:
            self._settings_dlg = SettingsDialog(
                cfg=self.cfg,
                sound_player=self.sound_player,
                on_config_changed=self._on_config_changed,
                on_reset_position=self.reset_position,
                on_show_quote=self.show_random_quote,
                on_refresh_all=self.refresh_all_async,
                get_agy_status=lambda: self._agy_status,
                get_api_status=lambda: self._api_status,
                parent=None,
            )
        self._settings_dlg.refresh_ledger_views()
        self._settings_dlg.show()
        self._settings_dlg.raise_()
        self._settings_dlg.activateWindow()

    def _on_config_changed(self, new_cfg: dict[str, Any]) -> None:
        self.cfg = new_cfg
        save_config(self.cfg)
        if self._a_follow_exists():
            self._a_follow.setChecked(self.cfg.get("follow_mode", "antigravity") == "antigravity")
        if hasattr(self, "_a_pixel") and self._a_pixel is not None:
            self._a_pixel.setChecked(str(self.cfg.get("mascot_preset") or "default") == "pixel_mini")
        self._sync_zorder_mode(self._tracked_hwnd)
        new_mascot_key = (
            str(self.cfg.get("mascot_preset") or "default"),
            str(self.cfg.get("custom_mascot_path") or "").strip(),
        )
        if new_mascot_key != self._loaded_mascot_key:
            self._load_mascot()
        if abs(self._scale() - self._loaded_scale) > 0.001:
            self._apply_window_size()
            self._reposition_to_anchor(animate=False)
        if not self.cfg.get("bubble_enabled", True) and self.bubble.visible and not self.bubble.cost_bubble_active:
            self._turn_close_timer.stop()
            self.bubble.visible = False
        self.update()

    def _a_follow_exists(self) -> bool:
        return hasattr(self, "_a_follow") and self._a_follow is not None

    def quit_app(self) -> None:
        self._loc_watcher.detach()
        if self._owner_attached_hwnd:
            set_window_owner(int(self.winId()), 0)
            self._owner_attached_hwnd = 0
        if self._hotkey_filter is not None:
            self._hotkey_filter.unregister()
        if self._server is not None:
            self._server.stop()
        if self._tray is not None:
            self._tray.hide()
        app = QApplication.instance()
        if app is not None:
            app.quit()


def main() -> int:
    # Single-instance check: if already running, ask it to show and exit cleanly
    if "--no-singleton" not in sys.argv and notify_existing_instance("/show"):
        return 0

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("AGY Gemini Widget")

    widget = GeminiCatWidget(start_server=True, register_hotkey=True)
    widget.show()
    QTimer.singleShot(80, lambda: widget._sync_zorder_mode(widget._tracked_hwnd))
    if "--quiet" not in sys.argv and "--from-sidecar" not in sys.argv:
        QTimer.singleShot(600, widget.show_welcome_bubble)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
