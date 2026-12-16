"""Our own title bar for the desktop window: move, resize, maximize without the system frame.

On Windows PySheets opens a frameless pywebview window so its header is the only title bar.
A frameless window has no caption to drag and no border to resize, so the page draws the
window buttons and edge handles and calls :class:`WindowChrome` through RPC. Positions and
sizes are pywebview's logical pixels, which are the page's CSS pixels.
"""

from __future__ import annotations

import sys
import threading
from typing import Any

MIN_W, MIN_H = 960, 600
EDGES = ("n", "s", "e", "w", "ne", "nw", "se", "sw")

try:  # pywebview is optional (browser / server mode, tests)
    from webview.window import FixPoint
except ImportError:  # pragma: no cover - exercised only without pywebview
    from enum import Flag, auto

    class FixPoint(Flag):  # type: ignore[no-redef]
        NORTH = auto()
        WEST = auto()
        EAST = auto()
        SOUTH = auto()


def use_frameless() -> bool:
    """Draw our own title bar (Windows only: elsewhere the system title bar stays)."""
    return sys.platform == "win32"


class WindowChrome:
    def __init__(self, window: Any, work_area=None):
        self.window = window
        self._work_area = work_area or monitor_work_area
        self._lock = threading.Lock()
        self.maximized = False
        self._native_max = False  # fell back to the system maximize (work area unknown)
        self._normal: tuple[int, int, int, int] | None = None  # bounds before maximizing
        self._start: tuple[int, int, int, int] | None = None  # bounds when the drag began
        self._kind: str | None = None

    def _bounds(self) -> tuple[int, int, int, int]:
        w = self.window
        return int(w.x), int(w.y), int(w.width), int(w.height)

    def state(self) -> dict:
        return {"maximized": self.maximized}

    # ------------------------------------------------------------------ drag

    def begin(
        self,
        kind: str,
        screen_x: float = 0,
        screen_y: float = 0,
        client_x: float = 0,
        client_y: float = 0,
        page_w: float = 0,
    ) -> dict:
        """Start moving (``kind="move"``) or resizing from an edge (``"n"``, ``"se"``, ...)."""
        with self._lock:
            self._kind = None
            if kind != "move" and kind not in EDGES:
                return self.state()
            if self.maximized:
                if kind != "move" or self._native_max or not self._normal:
                    return self.state()  # a maximized window isn't resized from its edges
                # dragging the title bar of a maximized window: back to its normal size,
                # keeping the cursor at the same place along the title bar
                _, _, w, h = self._normal
                ratio = client_x / page_w if page_w else 0.5
                x, y = int(screen_x - ratio * w), int(screen_y - client_y)
                self.window.resize(w, h)
                self.window.move(x, y)
                self.maximized = False
                self._start = (x, y, w, h)
            else:
                self._start = self._bounds()
            self._kind = kind
        return self.state()

    def drag(self, dx: float, dy: float) -> None:
        """The pointer moved ``dx, dy`` since :meth:`begin`."""
        with self._lock:
            if not self._kind or not self._start:
                return
            x, y, w, h = self._start
            dx, dy = int(round(dx)), int(round(dy))
            k = self._kind
            if k == "move":
                self.window.move(x + dx, y + dy)
                return
            nw, nh = w, h
            if "e" in k:
                nw = max(MIN_W, w + dx)
            if "w" in k:
                nw = max(MIN_W, w - dx)
            if "s" in k:
                nh = max(MIN_H, h + dy)
            if "n" in k:
                nh = max(MIN_H, h - dy)
            # keep the opposite edges where they are
            fix = (FixPoint.EAST if "w" in k else FixPoint.WEST) | (
                FixPoint.SOUTH if "n" in k else FixPoint.NORTH
            )
            self.window.resize(nw, nh, fix)

    def end(self) -> None:
        with self._lock:
            self._kind = None
            self._start = None

    # ---------------------------------------------------------------- buttons

    def toggle_maximize(self) -> dict:
        with self._lock:
            if self.maximized:
                if self._native_max:
                    self.window.restore()
                elif self._normal:
                    x, y, w, h = self._normal
                    self.window.resize(w, h)
                    self.window.move(x, y)
                self.maximized = False
                self._native_max = False
                return self.state()
            self._normal = self._bounds()
            area = None
            try:
                area = self._work_area(self.window)
            except Exception:  # noqa: BLE001 - fall back to the system maximize
                area = None
            if area:
                # fill the screen's work area: a frameless window maximized by the system
                # would also cover the taskbar
                ax, ay, aw, ah = (int(round(v)) for v in area)
                self.window.move(ax, ay)
                self.window.resize(aw, ah)
                self._native_max = False
            else:
                self.window.maximize()
                self._native_max = True
            self.maximized = True
            return self.state()

    def minimize(self) -> dict:
        self.window.minimize()
        return self.state()

    def close(self) -> dict:
        # goes through the window's closing event, so unsaved changes are still asked about
        self.window.destroy()
        return self.state()


def monitor_work_area(window: Any) -> tuple[float, float, float, float] | None:
    """Work area (screen minus taskbar) of the monitor the window is on, in logical pixels."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    user32 = ctypes.WinDLL("user32")  # own instance: argtypes don't leak into pywebview's calls
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL
    user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    user32.GetDpiForWindow.restype = wintypes.UINT

    hwnd = window.native.Handle.ToInt64()
    mon = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    if not mon or not user32.GetMonitorInfoW(mon, ctypes.byref(info)):
        return None
    scale = (user32.GetDpiForWindow(hwnd) or 96) / 96
    r = info.rcWork
    return r.left / scale, r.top / scale, (r.right - r.left) / scale, (r.bottom - r.top) / scale
