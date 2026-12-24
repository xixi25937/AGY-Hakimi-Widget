"""Win32 window tracking (follow Antigravity window) and global hotkey helper."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter

if sys.platform == "win32":
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    WM_HOTKEY = 0x0312
    MOD_ALT = 0x0001
    MOD_SHIFT = 0x0004
    MOD_NOREPEAT = 0x4000
    VK_G = 0x47
    HOTKEY_ID = 0xA611

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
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
    HOTKEY_ID = 0xA611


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
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return True
        w = rect.right - rect.left
        h = rect.bottom - rect.top
        if not minimized and (w < 350 or h < 250):
            return True

        dpi_scale = get_window_dpi_scale(hwnd)
        logical_bounds = physical_rect_to_logical((rect.left, rect.top, rect.right, rect.bottom), dpi_scale)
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
