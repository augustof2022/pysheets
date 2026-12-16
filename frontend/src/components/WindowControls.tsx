import { Copy, Minus, Square, X } from "lucide-react";
import { useEffect, useState } from "react";
import { FRAMELESS, rpc } from "../api";

// In the Windows desktop app the header is the title bar: Windows' own title bar is hidden (the
// window keeps its frame, so Windows still animates minimize, maximize and close). These pieces
// give the header what the title bar did: buttons, dragging to move, edges to resize.

let own = FRAMELESS; // the app hid the system title bar
let maxState = false;
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((l) => l());

/** Re-render when the title bar state (own / maximized) changes. */
function useWindowState() {
  const [, bump] = useState(0);
  useEffect(() => {
    const l = () => bump((x) => x + 1);
    listeners.add(l);
    return () => {
      listeners.delete(l);
    };
  }, []);
  return { own, maximized: maxState };
}

export function useOwnTitleBar() {
  return useWindowState().own;
}

async function windowCall(method: string, params: Record<string, unknown> = {}) {
  try {
    const { result } = await rpc<{ maximized?: boolean; own_title_bar?: boolean } | null>(method, params);
    if (!result) return;
    let changed = false;
    if (typeof result.maximized === "boolean" && result.maximized !== maxState) {
      maxState = result.maximized;
      changed = true;
    }
    if (typeof result.own_title_bar === "boolean" && result.own_title_bar !== own) {
      own = result.own_title_bar;
      changed = true;
    }
    if (changed) notify();
  } catch {
    /* the window is closing */
  }
}

export const toggleMaximize = () => windowCall("window.toggle_maximize");

/** Follow the pointer until release: move the window ("move") or resize it from an edge. */
function track(kind: string, e: React.PointerEvent) {
  const sx = e.screenX;
  const sy = e.screenY;
  const start = { kind, sx, sy, cx: e.clientX, cy: e.clientY, pw: window.innerWidth };
  let begun: Promise<void> | null = null;
  let last = { dx: 0, dy: 0 };
  let inflight = false;
  let dirty = false;
  // one call in flight at a time, always with the latest position
  const pump = async () => {
    if (inflight || !dirty) return;
    inflight = true;
    dirty = false;
    try {
      await begun;
      await rpc("window.drag", last);
    } catch {
      /* ignore */
    } finally {
      inflight = false;
      if (dirty) pump();
    }
  };
  const onMove = (ev: PointerEvent) => {
    const dx = ev.screenX - sx;
    const dy = ev.screenY - sy;
    // a click (or the first click of a double-click) doesn't move the window
    if (!begun && Math.abs(dx) + Math.abs(dy) < 4) return;
    if (!begun) begun = windowCall("window.begin", start);
    last = { dx, dy };
    dirty = true;
    pump();
  };
  const onUp = async () => {
    window.removeEventListener("pointermove", onMove);
    window.removeEventListener("pointerup", onUp);
    window.removeEventListener("pointercancel", onUp);
    if (!begun) return;
    while (inflight) await new Promise((r) => setTimeout(r, 10));
    await windowCall("window.end");
  };
  window.addEventListener("pointermove", onMove);
  window.addEventListener("pointerup", onUp);
  window.addEventListener("pointercancel", onUp);
}

/** Pointer-down on the header: drag the window unless it was on something clickable. */
export function headerPointerDown(e: React.PointerEvent) {
  if (!own || e.button !== 0) return;
  if ((e.target as HTMLElement).closest("button, input, a, select, textarea, nav, [data-no-drag]")) return;
  e.preventDefault();
  track("move", e);
}

export function headerDoubleClick(e: React.MouseEvent) {
  if (!own) return;
  if ((e.target as HTMLElement).closest("button, input, a, select, textarea, nav, [data-no-drag]")) return;
  toggleMaximize();
}

export function WindowButtons() {
  const { own: on, maximized: max } = useWindowState();
  useEffect(() => {
    if (!FRAMELESS) return;
    windowCall("window.state");
    // the window can also be maximized or restored by Windows (Win+Up, the taskbar, a snap):
    // keep the maximize / restore icon right
    let t = 0;
    const onResize = () => {
      window.clearTimeout(t);
      t = window.setTimeout(() => windowCall("window.state"), 120);
    };
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
      window.clearTimeout(t);
    };
  }, []);
  if (!on) return null;
  return (
    <>
      <div className="win-buttons" data-no-drag>
        <button className="win-btn" aria-label="Minimize" data-tip="Minimize" onClick={() => windowCall("window.minimize")}>
          <Minus size={16} strokeWidth={1.6} />
        </button>
        <button className="win-btn" aria-label={max ? "Restore down" : "Maximize"} data-tip={max ? "Restore down" : "Maximize"} onClick={toggleMaximize}>
          {max ? <Copy size={13} strokeWidth={1.6} style={{ transform: "scaleX(-1)" }} /> : <Square size={13} strokeWidth={1.6} />}
        </button>
        <button className="win-btn close" aria-label="Close" data-tip="Close" onClick={() => windowCall("window.close")}>
          <X size={17} strokeWidth={1.6} />
        </button>
      </div>
      {!max && (
        <div className="win-edges" aria-hidden data-no-drag>
          {["n", "s", "e", "w", "ne", "nw", "se", "sw"].map((k) => (
            <div
              key={k}
              className={`win-edge ${k}`}
              onPointerDown={(e) => {
                if (e.button !== 0) return;
                e.preventDefault();
                e.stopPropagation(); // the edges live inside the header: don't also move the window
                track(k, e);
              }}
            />
          ))}
        </div>
      )}
    </>
  );
}
