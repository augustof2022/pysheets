"""Windows CI check of the frameless window: drive the real PySheets.exe with the mouse.

    python packaging/smoke_window.py dist/PySheets/PySheets.exe

Checks that the window has no system title bar, and that the header's own controls work:
maximize fills the work area (not over the taskbar) and restores, dragging the header moves
the window, dragging the left and bottom edges resizes it, and Close quits.
"""

from __future__ import annotations

import ctypes
import subprocess
import sys
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor v2: physical pixels
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetDpiForWindow.argtypes = [wintypes.HWND]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.SetWindowPos.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR

WS_CAPTION = 0x00C00000
LEFTDOWN, LEFTUP = 0x0002, 0x0004


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]


def find_window(pid: int, timeout: float = 90) -> int:
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True

    end = time.time() + timeout
    while time.time() < end:
        found.clear()
        user32.EnumWindows(cb, 0)
        if found:
            return found[0]
        time.sleep(0.5)
    raise SystemExit("PySheets window did not appear")


def rect(hwnd) -> tuple[int, int, int, int]:
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def work_area(hwnd) -> tuple[int, int, int, int]:
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info))
    w = info.rcWork
    return w.left, w.top, w.right, w.bottom


def click(x: int, y: int):
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.2)
    user32.mouse_event(LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.05)
    user32.mouse_event(LEFTUP, 0, 0, 0, 0)


def drag(x: int, y: int, dx: int, dy: int, steps: int = 12):
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.2)
    user32.mouse_event(LEFTDOWN, 0, 0, 0, 0)
    for i in range(1, steps + 1):
        user32.SetCursorPos(int(x + dx * i / steps), int(y + dy * i / steps))
        time.sleep(0.05)
    time.sleep(0.4)
    user32.mouse_event(LEFTUP, 0, 0, 0, 0)


def near(a, b, tol=4) -> bool:
    return all(abs(p - q) <= tol for p, q in zip(a, b, strict=True))


def check(ok: bool, what: str, got=None):
    print(("ok   " if ok else "FAIL ") + what + ("" if got is None else f"  ({got})"), flush=True)
    if not ok:
        failures.append(what)


failures: list[str] = []


def main(exe: str) -> int:
    proc = subprocess.Popen([exe])
    try:
        hwnd = find_window(proc.pid)
        time.sleep(12)  # WebView2 starts and the page loads
        style = user32.GetWindowLongW(hwnd, -16)
        check(style & WS_CAPTION != WS_CAPTION, "no system title bar", hex(style))

        # start from a known place that fits the runner's small screen (1024 x 720 work area),
        # so every edge and button stays on screen
        wa = work_area(hwnd)
        s = user32.GetDpiForWindow(hwnd) / 96
        user32.SetWindowPos(hwnd, None, wa[0] + 10, wa[1] + 10, int(960 * s), int(600 * s), 0x0004)
        user32.SetForegroundWindow(hwnd)
        time.sleep(1.5)
        r0 = rect(hwnd)
        print("work area", wa, "window", r0, "scale", s, flush=True)
        max_btn = (r0[2] - 69 * s, r0[1] + 17 * s)  # buttons are 46 px wide: close, maximize, minimize

        click(*max_btn)
        time.sleep(1.5)
        check(near(rect(hwnd), wa), "maximize fills the work area", rect(hwnd))
        r = rect(hwnd)
        click(r[2] - 69 * s, r[1] + 17 * s)  # now "restore down", same place
        time.sleep(1.5)
        check(near(rect(hwnd), r0), "restore down", rect(hwnd))

        drag(r0[0] + 25 * s, r0[1] + 20 * s, 30, 20)  # grab the header by the logo
        time.sleep(1)
        r1 = rect(hwnd)
        check(near(r1, (r0[0] + 30, r0[1] + 20, r0[2] + 30, r0[3] + 20), 6), "drag header moves window", r1)

        drag(r1[0] + 2, (r1[1] + r1[3]) // 2, -25, 0)  # left edge: wider, right edge stays
        time.sleep(1)
        r2 = rect(hwnd)
        check(near(r2, (r1[0] - 25, r1[1], r1[2], r1[3]), 6), "drag left edge resizes window", r2)

        drag((r2[0] + r2[2]) // 2, r2[3] - 2, 0, 40)  # bottom edge: taller
        time.sleep(1)
        r3 = rect(hwnd)
        check(near(r3, (r2[0], r2[1], r2[2], r2[3] + 40), 6), "drag bottom edge resizes window", r3)
        r2 = r3

        click(r2[2] - 23 * s, r2[1] + 17 * s)  # close (nothing unsaved: no prompt)
        try:
            proc.wait(20)
            check(True, "close quits")
        except subprocess.TimeoutExpired:
            check(False, "close quits")
    finally:
        if proc.poll() is None:
            proc.kill()
    if failures:
        print("failed:", ", ".join(failures))
        return 1
    print("frameless window ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
