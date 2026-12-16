"""Our own title bar for the desktop window on Windows.

The window keeps its normal Windows frame styles (caption, resize border, minimize and maximize
boxes), so Windows still animates minimize, maximize / restore and close, and a maximized window
leaves the taskbar visible. :func:`install_native_frame` hides the title bar Windows would draw:
it answers ``WM_NCCALCSIZE`` so the whole window is page, and the page's header (with its own
minimize / maximize / close buttons) is the title bar.

The page can't be dragged or resized by Windows (it covers the frame), so it draws edge handles
and reports pointer moves to :class:`WindowChrome` through RPC. Positions and sizes are
pywebview's logical pixels, which are the page's CSS pixels.
"""

from __future__ import annotations

import logging
import sys
import threading
from typing import Any

log = logging.getLogger("pysheets")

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


def use_own_title_bar() -> bool:
    """Draw our own title bar (Windows only: elsewhere the system title bar stays)."""
    return sys.platform == "win32"


class WindowChrome:
    def __init__(self, window: Any, zoomed=None, show=None):
        self.window = window
        self.enabled = False  # set once the system title bar is hidden (install_native_frame)
        self._zoomed = zoomed or _is_zoomed
        self._show = show or _show_window
        self._lock = threading.Lock()
        self._start: tuple[int, int, int, int] | None = None  # bounds when the drag began
        self._kind: str | None = None

    def _bounds(self) -> tuple[int, int, int, int]:
        w = self.window
        return int(w.x), int(w.y), int(w.width), int(w.height)

    def maximized(self) -> bool:
        try:
            return bool(self._zoomed(self.window))
        except Exception:  # noqa: BLE001 - window closing
            return False

    def state(self) -> dict:
        return {"maximized": self.maximized(), "own_title_bar": self.enabled}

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
        log.debug("window: begin %s maximized=%s", kind, self.maximized())
        with self._lock:
            self._kind = None
            if kind != "move" and kind not in EDGES:
                return self.state()
            if self.maximized():
                if kind != "move":
                    return self.state()  # a maximized window isn't resized from its edges
                # dragging the title bar of a maximized window: back to its normal size,
                # keeping the cursor at the same place along the title bar
                self._show(self.window, "restore")
                _, _, w, h = self._bounds()
                ratio = client_x / page_w if page_w else 0.5
                x, y = int(screen_x - ratio * w), int(screen_y - client_y)
                self.window.move(x, y)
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
    # The system maximize / restore / minimize / close: Windows animates them.

    def toggle_maximize(self) -> dict:
        log.debug("window: toggle maximize (maximized=%s)", self.maximized())
        with self._lock:
            self._show(self.window, "restore" if self.maximized() else "maximize")
        return self.state()

    def minimize(self) -> dict:
        self._show(self.window, "minimize")
        return self.state()

    def close(self) -> dict:
        log.debug("window: close")
        # goes through the window's closing event, so unsaved changes are still asked about
        self.window.destroy()
        return self.state()


# ------------------------------------------------------------------- Windows

WM_SIZE = 0x0005
WM_WINDOWPOSCHANGING = 0x0046
WM_WINDOWPOSCHANGED = 0x0047
WM_NCCALCSIZE = 0x0083
WM_NCACTIVATE = 0x0086
SWP_NOSIZE, SWP_NOMOVE = 0x0001, 0x0002
_procs: list = []  # keep the ctypes callbacks alive


def _hwnd(window: Any) -> int:
    return int(window.native.Handle.ToInt64())


def _is_zoomed(window: Any) -> bool:
    if sys.platform != "win32" or getattr(window, "native", None) is None:
        return False
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    user32.IsZoomed.argtypes = [wintypes.HWND]
    return bool(user32.IsZoomed(_hwnd(window)))


def _show_window(window: Any, how: str) -> None:
    """Maximize / restore / minimize the way Windows does (animated).

    Straight to Windows rather than through Windows Forms: Forms would restore the window to
    its size plus the title bar and border it thinks the window still has.
    """
    if sys.platform != "win32" or getattr(window, "native", None) is None:
        getattr(window, how)()
        return
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow(_hwnd(window), {"maximize": 3, "restore": 9, "minimize": 6}[how])


def install_native_frame(window: Any, chrome: WindowChrome) -> bool:
    """Hide the system title bar but keep the frame. Call on the window's thread before it shows
    (pywebview's ``before_show`` event). Returns False, leaving the system title bar, on failure."""
    try:
        _subclass(window)
        form = window.native
        # if Windows Forms ever recreates the window handle, hide the title bar again
        form.HandleCreated += lambda *_: _subclass(window)
    except Exception:  # noqa: BLE001 - keep the normal title bar rather than fail to start
        log.exception("Could not hide the system title bar")
        return False
    chrome.enabled = True
    return True


def _subclass(window: Any) -> None:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    comctl32 = ctypes.WinDLL("comctl32")
    lresult = ctypes.c_ssize_t
    SUBCLASSPROC = ctypes.WINFUNCTYPE(
        lresult,
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
        ctypes.c_size_t,
        ctypes.c_size_t,
    )
    comctl32.SetWindowSubclass.argtypes = [wintypes.HWND, SUBCLASSPROC, ctypes.c_size_t, ctypes.c_size_t]
    comctl32.SetWindowSubclass.restype = wintypes.BOOL
    comctl32.DefSubclassProc.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    comctl32.DefSubclassProc.restype = lresult
    user32.IsZoomed.argtypes = [wintypes.HWND]
    user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    user32.GetDpiForWindow.restype = wintypes.UINT
    user32.GetSystemMetricsForDpi.argtypes = [ctypes.c_int, wintypes.UINT]
    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]

    user32.IsIconic.argtypes = [wintypes.HWND]

    class NCCALCSIZE_PARAMS(ctypes.Structure):
        _fields_ = [("rgrc", wintypes.RECT * 3), ("lppos", ctypes.c_void_p)]

    class WINDOWPOS(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("after", wintypes.HWND),
            ("x", ctypes.c_int),
            ("y", ctypes.c_int),
            ("cx", ctypes.c_int),
            ("cy", ctypes.c_int),
            ("flags", wintypes.UINT),
        ]

    # Windows Forms remembers the page size when the window leaves its normal state and, when it
    # comes back, sets the window to that size plus the title bar and border it thinks the window
    # has. Windows has already put the window back where it was: keep it there.
    st = {"was": 0, "back": 0}  # was: 0 normal, 1 minimized, 2 maximized; back: restoring now

    def where(hwnd) -> int:
        return 2 if user32.IsZoomed(hwnd) else 1 if user32.IsIconic(hwnd) else 0

    @SUBCLASSPROC
    def proc(hwnd, msg, wp, lp, _uid, _ref):
        try:
            if msg in (WM_WINDOWPOSCHANGED, WM_SIZE):
                now, was = where(hwnd), st["was"]
                st["was"] = now
                if now == 0 and was:
                    st["back"] += 1
                    try:
                        return comctl32.DefSubclassProc(hwnd, msg, wp, lp)
                    finally:
                        st["back"] -= 1
            if msg == WM_WINDOWPOSCHANGING and st["back"] and lp:
                pos = ctypes.cast(lp, ctypes.POINTER(WINDOWPOS)).contents
                if not pos.flags & SWP_NOSIZE:
                    log.debug("window: kept restored size (asked %sx%s)", pos.cx, pos.cy)
                pos.flags |= SWP_NOSIZE | SWP_NOMOVE
            if msg == WM_NCCALCSIZE and wp:
                # the whole window is client area: no title bar or border drawn by Windows
                if user32.IsZoomed(hwnd):
                    # a maximized window hangs its (now invisible) frame off the screen edges:
                    # keep the page inside the work area
                    p = ctypes.cast(lp, ctypes.POINTER(NCCALCSIZE_PARAMS)).contents
                    dpi = user32.GetDpiForWindow(hwnd) or 96
                    pad = user32.GetSystemMetricsForDpi(92, dpi)  # SM_CXPADDEDBORDER
                    fx = user32.GetSystemMetricsForDpi(32, dpi) + pad  # SM_CXFRAME
                    fy = user32.GetSystemMetricsForDpi(33, dpi) + pad  # SM_CYFRAME
                    r = p.rgrc[0]
                    r.left += fx
                    r.top += fy
                    r.right -= fx
                    r.bottom -= fy
                return 0
            if msg == WM_NCACTIVATE:
                # don't let Windows repaint a title bar when the window (de)activates
                return comctl32.DefSubclassProc(hwnd, msg, wp, -1)
        except Exception:  # noqa: BLE001 - never let an error escape into Windows
            pass
        return comctl32.DefSubclassProc(hwnd, msg, wp, lp)

    hwnd = _hwnd(window)
    if not comctl32.SetWindowSubclass(hwnd, proc, 1, 0):
        raise OSError("SetWindowSubclass failed")
    _procs.append(proc)
    # SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE
    user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x0020 | 0x0002 | 0x0001 | 0x0004 | 0x0010)
