"""Windows CI check of the frameless window: drive the real PySheets.exe with the mouse.

    python packaging/smoke_window.py dist/PySheets/PySheets.exe

Checks that the window keeps its system frame (so Windows animates minimize, maximize and
close) but shows no system title bar (the page fills the whole window), and that the header's
own controls work: maximize fills the work area (not over the taskbar) and restores, minimize
goes to the taskbar and comes back, dragging the header moves the window, dragging the left
and bottom edges resizes it, and Close quits.
"""

from __future__ import annotations

import ctypes
import os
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

WS_CAPTION, WS_SYSMENU, WS_THICKFRAME, WS_MINIMIZEBOX, WS_MAXIMIZEBOX = (
    0x00C00000,
    0x00080000,
    0x00040000,
    0x00020000,
    0x00010000,
)
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.IsZoomed.argtypes = [wintypes.HWND]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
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


def client_on_screen(hwnd) -> tuple[int, int, int, int]:
    """The page's area on screen (the client area)."""
    c = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(c))
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y, pt.x + c.right, pt.y + c.bottom


def animations_on(hwnd) -> tuple[int, int]:
    """(Windows' minimize/maximize animation setting, DWM transitions disabled for this window)."""

    class ANIMATIONINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("iMinAnimate", ctypes.c_int)]

    a = ANIMATIONINFO(ctypes.sizeof(ANIMATIONINFO), 0)
    user32.SystemParametersInfoW(0x0048, ctypes.sizeof(a), ctypes.byref(a), 0)  # SPI_GETANIMATION
    off = ctypes.c_int(0)
    ctypes.WinDLL("dwmapi").DwmGetWindowAttribute(
        wintypes.HWND(hwnd), 3, ctypes.byref(off), ctypes.sizeof(off)
    )  # DWMWA_TRANSITIONS_FORCEDISABLED
    return a.iMinAnimate, off.value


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


def snap(name: str) -> None:
    """Print a PNG of the window to the log (base64 lines), to look at a failure."""
    import base64
    import struct
    import zlib

    h = HWND_MAIN[0]
    left, top, right, bottom = rect(h)
    w, hgt = right - left, bottom - top
    gdi32 = ctypes.WinDLL("gdi32")
    user32.GetDC.restype = wintypes.HDC
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.BitBlt.argtypes = (
        [wintypes.HDC] + [ctypes.c_int] * 4 + [wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
    )
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC,
        wintypes.HBITMAP,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.UINT,
    ]
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(screen)
    bmp = gdi32.CreateCompatibleBitmap(screen, w, hgt)
    gdi32.SelectObject(mem, bmp)
    gdi32.BitBlt(mem, 0, 0, w, hgt, screen, left, top, 0x00CC0020)  # SRCCOPY

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", ctypes.c_long),
            ("biHeight", ctypes.c_long),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", ctypes.c_long),
            ("biYPelsPerMeter", ctypes.c_long),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    bih = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -hgt, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(w * hgt * 4)
    gdi32.GetDIBits(mem, bmp, 0, hgt, buf, ctypes.byref(bih), 0)
    raw = buf.raw
    rows = b"".join(
        b"\x00"
        + bytes(
            c
            for px in range(w)
            for c in (raw[(y * w + px) * 4 + 2], raw[(y * w + px) * 4 + 1], raw[(y * w + px) * 4])
        )
        for y in range(hgt)
    )

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, hgt, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b"")
    data = base64.b64encode(png).decode()
    for i in range(0, len(data), 3000):
        print(f"SNAP {name} {data[i : i + 3000]}", flush=True)


HWND_MAIN = [0]
user32.IsHungAppWindow.argtypes = [wintypes.HWND]
user32.GetForegroundWindow.restype = wintypes.HWND


def children() -> None:
    """Print the window's child windows (class, visible, rect), to look at a failure."""
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(h, _):
        name = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(h, name, 128)
        print("  child", name.value, "visible", bool(user32.IsWindowVisible(h)), rect(h), flush=True)
        return True

    user32.EnumChildWindows(HWND_MAIN[0], proto(cb), 0)


def status() -> str:
    h = HWND_MAIN[0]
    if not h:
        return ""
    fg = user32.GetForegroundWindow() == h
    return (
        f"  [zoomed={bool(user32.IsZoomed(h))} iconic={bool(user32.IsIconic(h))} "
        f"hung={bool(user32.IsHungAppWindow(h))} foreground={fg} client={client_on_screen(h)}]"
    )


def check(ok: bool, what: str, got=None):
    print(
        ("ok   " if ok else "FAIL ")
        + what
        + ("" if got is None else f"  ({got})")
        + ("" if ok else status()),
        flush=True,
    )
    if not ok:
        failures.append(what)


failures: list[str] = []


def main(exe: str) -> int:
    proc = subprocess.Popen([exe])
    try:
        hwnd = find_window(proc.pid)
        HWND_MAIN[0] = hwnd
        time.sleep(12)  # WebView2 starts and the page loads
        style = user32.GetWindowLongW(hwnd, -16) & 0xFFFFFFFF
        frame = WS_CAPTION | WS_SYSMENU | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
        check(style & frame == frame, "keeps the system frame, so Windows animates it", hex(style))
        setting, disabled = animations_on(hwnd)
        print(f"animation setting {setting}, transitions disabled for the window {disabled}", flush=True)
        check(disabled == 0, "window transitions not disabled", disabled)
        check(near(client_on_screen(hwnd), rect(hwnd), 0), "no system title bar (page fills the window)")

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
        check(bool(user32.IsZoomed(hwnd)), "maximize")
        check(
            near(client_on_screen(hwnd), wa, 0), "maximized page fills the work area", client_on_screen(hwnd)
        )
        r = client_on_screen(hwnd)
        click(r[2] - 69 * s, r[1] + 17 * s)  # now "restore down", same place
        time.sleep(1.5)
        check(not user32.IsZoomed(hwnd) and near(rect(hwnd), r0), "restore down", rect(hwnd))
        if failures:
            snap("after-restore")

        click(r0[2] - 115 * s, r0[1] + 17 * s)  # minimize
        time.sleep(1.5)
        check(bool(user32.IsIconic(hwnd)), "minimize")
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE, as clicking the taskbar button does
        time.sleep(1.5)
        check(not user32.IsIconic(hwnd) and near(rect(hwnd), r0), "back from the taskbar", rect(hwnd))
        if failures:
            snap("after-taskbar")
            children()
        user32.SetForegroundWindow(hwnd)

        drag(r0[0] + 25 * s, r0[1] + 20 * s, 30, 20)  # grab the header by the logo
        time.sleep(1)
        r1 = rect(hwnd)
        check(near(r1, (r0[0] + 30, r0[1] + 20, r0[2] + 30, r0[3] + 20), 6), "drag header moves window", r1)
        if failures:
            snap("after-drag")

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
        logf = os.path.join(os.environ.get("LOCALAPPDATA", ""), "PySheets", "pysheets.log")
        if failures and os.path.exists(logf):
            print("--- pysheets.log (last 60 lines)")
            with open(logf, encoding="utf-8", errors="replace") as f:
                print("".join(f.readlines()[-60:]))
    if failures:
        print("failed:", ", ".join(failures))
        return 1
    print("frameless window ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
