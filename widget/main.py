"""AGY 哈基米猫娘挂件 — Main PySide6 transparent floating companion widget."""

from __future__ import annotations

import math
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

# Allow direct execution: python widget/main.py
if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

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
    load_config,
    read_json,
    save_config,
)
from widget.quotes import pick_quote, pick_turn_reaction
from widget.server import WidgetControlServer, notify_existing_instance
from widget.settings_dialog import SettingsDialog
from widget.sounds import SoundPlayer
from widget.win_follow import (
    HotkeyEventFilter,
    find_antigravity_window,
    get_foreground_process_info,
)


def should_show_in_follow_mode(
    win_exists: bool,
    win_minimized: bool,
    agy_foreground: bool,
    is_self_fg: bool,
    settings_open: bool,
    menu_open: bool,
    manual_grace_active: bool,
) -> bool:
    """Return True when the widget should stay visible in Antigravity-follow mode."""
    if manual_grace_active:
        return True
    if not win_exists or win_minimized:
        return False
    return bool(agy_foreground or is_self_fg or settings_open or menu_open)

# Logical base dimensions at scale=1.0
BASE_MASCOT_W = 148
BASE_MASCOT_H = 148
BASE_BUBBLE_W = 246
BASE_BUBBLE_H = 128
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
        self._flipped = self.cfg.get("snap_h", "right") == "left"
        self._hovered = False
        self._user_hidden = False
        self._follow_hidden = False
        self._menu_open = False
        self._manual_show_until = 0.0

        # View cycle index: 0=today, 1=last_turn, 2=quota_or_api, 3=quote1, 4=quote2, 5=close
        self._cycle_idx = -1
        self._last_quote_text = ""

        # Animation state
        self._squish_x = 1.0
        self._squish_y = 1.0
        self._squish_target_x = 1.0
        self._squish_target_y = 1.0
        self._squish_vx = 0.0
        self._squish_vy = 0.0
        self._phase = 0.0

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

        # Frameless translucent always-on-top tool window
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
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
        self._snap_anim.setDuration(240)
        self._snap_anim.setEasingCurve(QEasingCurve.OutCubic)

        # Auto-close timer for turn cost bubble
        self._turn_close_timer = QTimer(self)
        self._turn_close_timer.setSingleShot(True)
        self._turn_close_timer.timeout.connect(self._on_turn_bubble_timeout)

        # Animation timer (runs gently for breathing/squish/rolling number/thinking chip)
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(33)
        self._anim_timer.timeout.connect(self._tick_anim)
        self._anim_timer.start()

        # Window follow timer (120ms)
        self._follow_timer = QTimer(self)
        self._follow_timer.setInterval(120)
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
        sz = 24.0 * s
        # Place on upper outer corner of mascot
        x = mr.left() + 4 * s if self._flipped else mr.right() - sz - 4 * s
        y = mr.top() + 2 * s
        return QRectF(x, y, sz, sz)

    def _load_mascot(self) -> None:
        if self._mascot_movie is not None:
            self._mascot_movie.stop()
            self._mascot_movie.deleteLater()
            self._mascot_movie = None

        custom = str(self.cfg.get("custom_mascot_path") or "").strip()
        target = Path(custom) if custom and Path(custom).is_file() else DEFAULT_MASCOT_PATH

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
            self._mascot_pixmap = pm
        self.update()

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

        menu.addSeparator()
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
        if not self._user_hidden:
            self.show()
        self._reposition_to_anchor(animate=True)

    # ---- Positioning & Window Follow ----
    def _target_bounds(self) -> tuple[int, int, int, int, bool]:
        """Return (left, top, right, bottom, is_minimized)."""
        mode = self.cfg.get("follow_mode", "antigravity")
        if mode == "antigravity":
            win = find_antigravity_window()
            if win is not None:
                _, bounds, minimized, _is_fg = win
                return bounds[0], bounds[1], bounds[2], bounds[3], minimized

        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            return geo.left(), geo.top(), geo.right(), geo.bottom(), False
        return 0, 0, 1280, 720, False

    def _geometry_snapshot(self) -> dict[str, Any]:
        mode = self.cfg.get("follow_mode", "antigravity")
        win = find_antigravity_window() if mode == "antigravity" else None
        l, t, r, b, minimized = self._target_bounds()
        return {
            "visible": bool(self.isVisible()),
            "pos": [int(self.x()), int(self.y())],
            "size": [int(self.width()), int(self.height())],
            "bounds": [int(l), int(t), int(r), int(b)],
            "minimized": bool(minimized),
            "follow_mode": mode,
            "agy_foreground": bool(win[3]) if win is not None else False,
        }

    def _compute_anchor_pos(self, bounds: tuple[int, int, int, int]) -> QPoint:
        left, top, right, bottom = bounds
        snap_h = self.cfg.get("snap_h", "right")
        snap_v = self.cfg.get("snap_v", "bottom")
        ox = int(self.cfg.get("offset_x", 24))
        oy = int(self.cfg.get("offset_y", 32))

        if snap_h == "left":
            x = left + 8
        elif snap_h == "right":
            x = right - self.width() - 8
        else:
            x = left + ox

        if snap_v == "top":
            y = top + 36
        elif snap_v == "bottom":
            y = bottom - self.height() - 12
        else:
            y = top + oy

        # Clamp strictly within bounds
        x = max(left - int(self.width() * 0.2), min(right - int(self.width() * 0.8), x))
        y = max(top, min(bottom - self.height() + 6, y))

        # Also clamp strictly inside the containing screen's availableGeometry
        # so the mascot never sinks below the taskbar or goes off-screen.
        cx = int(x + self.width() / 2)
        cy = int(y + self.height() / 2)
        screen = QGuiApplication.screenAt(QPoint(cx, cy)) or QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            x = max(geo.left(), min(geo.right() - self.width() + 1, x))
            y = max(geo.top(), min(geo.bottom() - self.height() + 1, y))
        return QPoint(int(x), int(y))

    def _reposition_to_anchor(self, animate: bool = False) -> None:
        l, t, r, b, minimized = self._target_bounds()
        if minimized and self.cfg.get("follow_mode") == "antigravity":
            return
        self._flipped = self.cfg.get("snap_h", "right") == "left"
        target = self._compute_anchor_pos((l, t, r, b))
        if animate and self.isVisible():
            self._snap_anim.stop()
            self._snap_anim.setStartValue(self.pos())
            self._snap_anim.setEndValue(target)
            self._snap_anim.start()
        else:
            self.move(target)
        self.update()

    def _tick_follow(self) -> None:
        if self._dragging or self._user_hidden:
            return
        if self._snap_anim.state() == QPropertyAnimation.Running:
            return

        mode = self.cfg.get("follow_mode", "antigravity")
        if mode == "antigravity":
            win = find_antigravity_window()
            fg_pid, _fg_exe = get_foreground_process_info()
            is_self_fg = fg_pid == os.getpid()
            settings_open = bool(self._settings_dlg and self._settings_dlg.isVisible())
            manual_grace = time.monotonic() < self._manual_show_until
            should_show = should_show_in_follow_mode(
                win_exists=(win is not None),
                win_minimized=bool(win[2]) if win is not None else False,
                agy_foreground=bool(win[3]) if win is not None else False,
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

            if win is not None:
                target = self._compute_anchor_pos(win[1])
                if (target - self.pos()).manhattanLength() > 2:
                    self.move(target)
            return

        # Desktop free-standing mode: always visible unless user hid it
        if self._follow_hidden and not self._user_hidden:
            self._follow_hidden = False
            self.show()
        l, t, r, b, _ = self._target_bounds()
        target = self._compute_anchor_pos((l, t, r, b))
        if (target - self.pos()).manhattanLength() > 2:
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
        def _worker() -> None:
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
        today = self._status.get("today", {})
        inp = int(today.get("input_tokens", 0))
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
            self.raise_()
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

        if dirty:
            self.update()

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
            draw_rect = QRectF(-mr.width() / 2.0, -mr.height(), mr.width(), mr.height())
            scaled = pm.scaled(
                QSize(max(1, int(mr.width() * self.devicePixelRatioF())), max(1, int(mr.height() * self.devicePixelRatioF()))),
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
            scaled.setDevicePixelRatio(self.devicePixelRatioF())
            # Center horizontally and align bottom
            sw = scaled.width() / self.devicePixelRatioF()
            sh = scaled.height() / self.devicePixelRatioF()
            painter.drawPixmap(QPointF(-sw / 2.0, -sh), scaled)
            painter.restore()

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
        self._hovered = True
        self.update()

    def leaveEvent(self, _event: Any) -> None:
        self._hovered = False
        self.update()

    def mousePressEvent(self, event: Any) -> None:
        pos = event.position()
        if event.button() == Qt.RightButton:
            self._show_context_menu(QCursor.pos())
            return
        if event.button() != Qt.LeftButton:
            return

        # Menu pill click
        if self._hovered and self._menu_btn_rect().contains(pos):
            self.open_settings()
            return

        self._press_global = event.globalPosition().toPoint()
        self._press_win_pos = self.pos()
        self._dragging = False
        self._pressed_on_mascot = self._mascot_rect().contains(pos)
        self._pressed_on_bubble = self.bubble.visible and self._bubble_rect().contains(pos)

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
                self.refresh_all_async()
            self._advance_cycle()

    def _apply_quarter_zone_snap(self) -> None:
        l, t, r, b, _ = self._target_bounds()
        bw = max(1, r - l)
        bh = max(1, b - t)
        cx = self.x() + self.width() / 2.0
        cy = self.y() + self.height() / 2.0
        rx = (cx - l) / bw
        ry = (cy - t) / bh

        if rx < 0.25:
            self.cfg["snap_h"] = "left"
        elif rx > 0.75:
            self.cfg["snap_h"] = "right"
        else:
            self.cfg["snap_h"] = "none"
            self.cfg["offset_x"] = self.x() - l

        if ry < 0.25:
            self.cfg["snap_v"] = "top"
        elif ry > 0.75:
            self.cfg["snap_v"] = "bottom"
        else:
            self.cfg["snap_v"] = "none"
            self.cfg["offset_y"] = self.y() - t

        save_config(self.cfg)
        self._reposition_to_anchor(animate=True)

    def _show_context_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        menu.addAction("✦ 今日用量", self.show_today_stat)
        menu.addAction("⏱ 最近一轮消耗", self.show_last_turn_stat)
        menu.addAction("💰 额度 / API 余额", self.show_quota_or_api)
        menu.addAction("💬 随机 Gemini 语录", self.show_random_quote)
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
        old_mascot = self.cfg.get("custom_mascot_path", "")
        old_scale = self.cfg.get("scale", 1.0)
        self.cfg = new_cfg
        save_config(self.cfg)
        if self._a_follow_exists():
            self._a_follow.setChecked(self.cfg.get("follow_mode", "antigravity") == "antigravity")
        if new_cfg.get("custom_mascot_path", "") != old_mascot:
            self._load_mascot()
        if abs(float(new_cfg.get("scale", 1.0)) - float(old_scale)) > 0.001:
            self._apply_window_size()
            self._reposition_to_anchor(animate=False)
        self.update()

    def _a_follow_exists(self) -> bool:
        return hasattr(self, "_a_follow") and self._a_follow is not None

    def quit_app(self) -> None:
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
    if "--quiet" not in sys.argv and "--from-sidecar" not in sys.argv:
        QTimer.singleShot(600, widget.show_welcome_bubble)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
