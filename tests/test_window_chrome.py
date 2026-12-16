"""Our own title bar for the frameless desktop window (geometry logic, no real window)."""

from pysheets import api
from pysheets.window_chrome import MIN_H, MIN_W, FixPoint, WindowChrome


class FakeWindow:
    def __init__(self, x=100, y=50, w=1440, h=900):
        self.x, self.y, self.width, self.height = x, y, w, h
        self.calls = []

    def move(self, x, y):
        self.calls.append(("move", x, y))
        self.x, self.y = x, y

    def resize(self, w, h, fix=FixPoint.NORTH | FixPoint.WEST):
        self.calls.append(("resize", w, h, fix))
        if fix & FixPoint.EAST:
            self.x += self.width - w
        if fix & FixPoint.SOUTH:
            self.y += self.height - h
        self.width, self.height = w, h

    def maximize(self):
        self.calls.append(("maximize",))

    def restore(self):
        self.calls.append(("restore",))

    def minimize(self):
        self.calls.append(("minimize",))

    def destroy(self):
        self.calls.append(("destroy",))


AREA = (0, 0, 1920, 1040)  # screen minus taskbar


def chrome(win, area=AREA):
    return WindowChrome(win, work_area=lambda w: area)


def bounds(w):
    return (w.x, w.y, w.width, w.height)


def test_drag_header_moves_window():
    w = FakeWindow()
    c = chrome(w)
    c.begin("move", 500, 60)
    c.drag(30, 10)
    c.drag(80, -20)  # deltas are from where the drag began, not cumulative
    c.end()
    assert bounds(w) == (180, 30, 1440, 900)
    c.drag(5, 5)  # after end nothing moves
    assert bounds(w) == (180, 30, 1440, 900)


def test_resize_from_each_edge_keeps_the_opposite_edge():
    for kind, d, want in [
        ("e", (100, 0), (100, 50, 1540, 900)),
        ("s", (0, 50), (100, 50, 1440, 950)),
        ("w", (-100, 0), (0, 50, 1540, 900)),  # right edge stays at 1540
        ("n", (0, -40), (100, 10, 1440, 940)),  # bottom edge stays at 950
        ("se", (20, 30), (100, 50, 1460, 930)),
        ("nw", (10, 10), (110, 60, 1430, 890)),
    ]:
        w = FakeWindow()
        c = chrome(w)
        c.begin(kind)
        c.drag(*d)
        assert bounds(w) == want, kind


def test_resize_stops_at_minimum_size():
    w = FakeWindow()
    c = chrome(w)
    c.begin("se")
    c.drag(-5000, -5000)
    assert (w.width, w.height) == (MIN_W, MIN_H)
    w = FakeWindow()
    c = chrome(w)
    c.begin("w")
    c.drag(5000, 0)
    assert w.width == MIN_W and w.x + w.width == 1540  # right edge didn't move


def test_unknown_drag_kind_is_ignored():
    w = FakeWindow()
    c = chrome(w)
    c.begin("teleport")
    c.drag(10, 10)
    assert bounds(w) == (100, 50, 1440, 900)


def test_maximize_fills_the_work_area_and_restores():
    w = FakeWindow()
    c = chrome(w)
    assert c.toggle_maximize() == {"maximized": True}
    assert bounds(w) == AREA  # not over the taskbar
    c.begin("se")  # edges don't resize a maximized window
    c.drag(50, 50)
    assert bounds(w) == AREA
    assert c.toggle_maximize() == {"maximized": False}
    assert bounds(w) == (100, 50, 1440, 900)


def test_dragging_a_maximized_window_restores_it_under_the_cursor():
    w = FakeWindow()
    c = chrome(w)
    c.toggle_maximize()
    # grab the header at the middle of the screen
    st = c.begin("move", screen_x=960, screen_y=20, client_x=960, client_y=20, page_w=1920)
    assert st == {"maximized": False}
    assert (w.width, w.height) == (1440, 900) and w.x == 960 - 720 and w.y == 0
    c.drag(100, 200)
    assert (w.x, w.y) == (340, 200)


def test_maximize_falls_back_to_the_system_when_work_area_is_unknown():
    w = FakeWindow()
    c = chrome(w, area=None)
    c.toggle_maximize()
    c.toggle_maximize()
    assert [x[0] for x in w.calls] == ["maximize", "restore"]


def test_minimize_and_close():
    w = FakeWindow()
    c = chrome(w)
    c.minimize()
    c.close()
    assert [x[0] for x in w.calls] == ["minimize", "destroy"]


def test_window_rpcs(wb):
    w = FakeWindow()
    ctx = {"window": w, "chrome": chrome(w)}
    assert api.dispatch(wb, "window.begin", {"kind": "e", "sx": 0, "sy": 0}, ctx)["ok"]
    api.dispatch(wb, "window.drag", {"dx": 60, "dy": 0}, ctx)
    api.dispatch(wb, "window.end", {}, ctx)
    assert w.width == 1500
    assert api.dispatch(wb, "window.toggle_maximize", {}, ctx)["result"] == {"maximized": True}
    assert api.dispatch(wb, "window.state", {}, ctx)["result"] == {"maximized": True}
    # in the browser (no frameless window) the calls fail politely
    res = api.dispatch(wb, "window.minimize", {}, {"window": None, "chrome": None})
    assert not res["ok"] and "window" in res["error"]
    assert api.dispatch(wb, "window.state", {}, {"window": None, "chrome": None})["result"] == {
        "maximized": False
    }
