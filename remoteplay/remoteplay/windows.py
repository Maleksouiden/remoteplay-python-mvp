"""Find and measure Windows game windows."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass

user32 = ctypes.WinDLL("user32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
DWMWA_EXTENDED_FRAME_BOUNDS = 9

GAME_HINTS = (
    "fireboy",
    "watergirl",
    "fireboy and watergirl",
    "fireboy & watergirl",
)
BROWSER_HINTS = (
    "chrome",
    "edge",
    "firefox",
    "brave",
    "opera",
    "vivaldi",
)


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


user32.EnumWindows.argtypes = (WNDENUMPROC, wintypes.LPARAM)
user32.IsWindowVisible.argtypes = (wintypes.HWND,)
user32.IsIconic.argtypes = (wintypes.HWND,)
user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(RECT))
user32.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
user32.IsWindow.argtypes = (wintypes.HWND,)
dwmapi.DwmGetWindowAttribute.argtypes = (
    wintypes.HWND,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.DWORD,
)


@dataclass
class GameWindow:
    hwnd: int
    title: str
    left: int
    top: int
    width: int
    height: int
    score: int

    @property
    def label(self) -> str:
        return f"{self.title}  ({self.width}×{self.height})"


def enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    if not hwnd or not user32.IsWindow(hwnd) or user32.IsIconic(hwnd):
        return None
    client = RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(client)):
        return None
    origin = wintypes.POINT(0, 0)
    if not user32.ClientToScreen(hwnd, ctypes.byref(origin)):
        return None
    width = int(client.right - client.left)
    height = int(client.bottom - client.top)
    if width < 160 or height < 120:
        bounds = RECT()
        if dwmapi.DwmGetWindowAttribute(
            hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(bounds), ctypes.sizeof(bounds)
        ) == 0:
            width = int(bounds.right - bounds.left)
            height = int(bounds.bottom - bounds.top)
            return int(bounds.left), int(bounds.top), width, height
        return None
    return int(origin.x), int(origin.y), width, height


def _title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value.strip()


def _score(title: str) -> int:
    lowered = title.lower()
    score = 0
    if any(hint in lowered for hint in GAME_HINTS):
        score += 100
    if any(hint in lowered for hint in BROWSER_HINTS):
        score += 20
    return score


def list_windows() -> list[GameWindow]:
    found: list[GameWindow] = []

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        title = _title(hwnd)
        if not title:
            return True
        rect = window_rect(int(hwnd))
        if rect is None:
            return True
        left, top, width, height = rect
        found.append(
            GameWindow(
                hwnd=int(hwnd),
                title=title,
                left=left,
                top=top,
                width=width,
                height=height,
                score=_score(title),
            )
        )
        return True

    user32.EnumWindows(WNDENUMPROC(callback), 0)
    found.sort(key=lambda item: (item.score, item.width * item.height), reverse=True)
    return found


def detect_game_window() -> GameWindow | None:
    windows = list_windows()
    for window in windows:
        if window.score >= 100:
            return window
    for window in windows:
        if window.score >= 20:
            return window
    return windows[0] if windows else None
