import { AlertTriangle, GripVertical, ListFilter, Plus, Search, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import * as A from "../actions";
import { rpc } from "../api";
import { formatCell } from "../format";
import { call, selectSheet, toast, useApp } from "../store";
import type { ColType, QueryCondition, QuerySpec } from "../types";
import { PanelShell } from "./PanelShell";

/**
 * Data > Query tabs: stack tabs (columns matched by header), tick and order the columns to
 * return, keep only the rows that match conditions, and put the result in a new or existing
 * tab.  Like `SELECT columns FROM tabs WHERE conditions`, as plain values you can edit after.
 */

interface QField {
  key: string;
  name: string;
  type: ColType;
  tabs: number; // how many of the chosen tabs have this column
  source: boolean; // the "Source tab" column
}

interface Preview {
  labels: string[];
  types: ColType[];
  rows: unknown[][];
  total: number;
}

type ValueCount = [unknown, number | null];
type DestKind = "new" | "replace" | "append";
type Arity = 0 | 1 | 2 | "list";

const SOURCE = "__source";
const PREVIEW_ROWS = 50;
const LIST_LIMIT = 300;

const OPS: [string, string, Arity][] = [
  ["eq", "is", 1],
  ["neq", "is not", 1],
  ["in", "is any of", "list"],
  ["not_in", "is none of", "list"],
  ["contains", "contains", 1],
  ["not_contains", "does not contain", 1],
  ["starts", "starts with", 1],
  ["ends", "ends with", 1],
  ["gt", "is greater than", 1],
  ["gte", "is at least", 1],
  ["lt", "is less than", 1],
  ["lte", "is at most", 1],
  ["between", "is between", 2],
  ["empty", "is empty", 0],
  ["not_empty", "is not empty", 0],
];
const DATE_OPS: Record<string, string> = { gt: "is after", gte: "is on or after", lt: "is before", lte: "is on or before" };
const TYPE_LABEL: Record<ColType, string> = { num: "123", str: "Abc", bool: "✓", date: "Date", ts: "Date" };

const arityOf = (op: string): Arity => OPS.find((o) => o[0] === op)?.[2] ?? 1;
const errText = (e: unknown) => String((e as Error)?.message || e);
const keyOf = (v: unknown) => `${typeof v}:${String(v)}`;

function cellText(v: unknown, type?: ColType) {
  if (v === null || v === undefined) return "";
  return formatCell(v, type).text || String(v);
}

/** Keep `prev`'s order for keys that still exist; new keys go before "Source tab" when it is last. */
function mergeOrder(prev: string[], keys: string[]): string[] {
  const out = prev.filter((k) => keys.includes(k));
  for (const k of keys) {
    if (out.includes(k)) continue;
    if (k !== SOURCE && out[out.length - 1] === SOURCE) out.splice(out.length - 1, 0, k);
    else out.push(k);
  }
  return out;
}

export function QueryPanel() {
  const props = useApp((s) => s.panelProps) as { target?: string | null; sources?: string[] };
  const info = useApp((s) => s.info);
  const sheets = info?.sheets ?? [];
  const target = props.target ? sheets.find((s) => s.id === props.target) : undefined;
  const saved: QuerySpec | null = target?.query ?? null; // editing the query that made `target`

  const [sources, setSources] = useState<string[]>(() => (saved?.sources ?? props.sources ?? []).filter((id) => sheets.some((s) => s.id === id)));
  const [lostTabs] = useState(() => (saved ? saved.sources.filter((id) => !sheets.some((s) => s.id === id)).length : 0));
  const [fields, setFields] = useState<QField[] | null>(null);
  const [order, setOrder] = useState<string[]>([]);
  const [picked, setPicked] = useState<Set<string>>(() => new Set());
  const [colSearch, setColSearch] = useState("");
  const [drag, setDrag] = useState<{ key: string; over: string | null } | null>(null);
  const [conds, setConds] = useState<QueryCondition[]>(() => saved?.conditions ?? []);
  const [match, setMatch] = useState<"all" | "any">(saved?.match ?? "all");
  const [distinct, setDistinct] = useState(!!saved?.distinct);
  const [sort, setSort] = useState<{ field: string; name?: string; desc?: boolean } | null>(saved?.sort?.[0] ?? null);
  const [destKind, setDestKind] = useState<DestKind>(target ? "replace" : "new");
  const [destName, setDestName] = useState("");
  const [destSheet, setDestSheet] = useState(() => target?.id ?? useApp.getState().sheetId ?? sheets[0]?.id ?? "");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const firstLoad = useRef(true);
  const known = useRef(new Set<string>()); // columns already listed: unticked ones stay unticked
  const sourceTouched = useRef(!!saved); // the user ticked / unticked "Source tab" themselves

  const live = sources.filter((id) => sheets.some((s) => s.id === id));
  const srcKey = live.map((id) => `${id}:${sheets.find((s) => s.id === id)?.version ?? 0}`).join(",");
  const fmap = useMemo(() => new Map((fields ?? []).map((f) => [f.key, f])), [fields]);
  const nTabs = live.length;

  // the columns the chosen tabs offer (again when a tab changes)
  useEffect(() => {
    if (!live.length) {
      setFields([]);
      return;
    }
    let alive = true;
    rpc<{ fields: QField[] }>("query.fields", { sources: live })
      .then(({ result }) => {
        if (!alive) return;
        const keys = result.fields.map((f) => f.key);
        const init = firstLoad.current && saved ? saved.columns : null;
        firstLoad.current = false;
        const seen = new Set(known.current);
        keys.forEach((k) => known.current.add(k));
        const autoSource = live.length > 1; // several tabs: say which one each row came from
        setOrder((prev) => mergeOrder(init ? [...init] : prev, keys));
        setPicked((prev) => {
          if (init) return new Set(init.filter((k) => keys.includes(k)));
          const next = new Set<string>();
          for (const f of result.fields) {
            if (f.source ? (sourceTouched.current ? prev.has(f.key) : autoSource) : prev.has(f.key) || !seen.has(f.key)) next.add(f.key);
          }
          return next;
        });
        setFields(result.fields);
        setErr(null);
      })
      .catch((e) => alive && setErr(errText(e)));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [srcKey]);

  const columns = order.filter((k) => picked.has(k) && fmap.has(k));
  const spec: QuerySpec = { sources: live, columns, conditions: conds, match, distinct, sort: sort ? [sort] : [] };
  const specKey = JSON.stringify(spec);

  // live preview
  useEffect(() => {
    if (!fields || !live.length || !columns.length) {
      setPreview(null);
      setLoading(false);
      if (fields) setErr(null);
      return;
    }
    let alive = true;
    setLoading(true);
    const t = window.setTimeout(async () => {
      try {
        const { result } = await rpc<Preview>("query.preview", { spec, limit: PREVIEW_ROWS });
        if (!alive) return;
        setPreview(result);
        setErr(null);
      } catch (e) {
        if (!alive) return;
        setPreview(null);
        setErr(errText(e));
      } finally {
        if (alive) setLoading(false);
      }
    }, 250);
    return () => {
      alive = false;
      window.clearTimeout(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [specKey, srcKey, fields]);

  // ------------------------------------------------------------- editing

  const tabs = sheets.filter((s) => !(saved && s.id === target?.id)); // a result tab isn't its own source
  const setTabs = (ids: Set<string>) => setSources(sheets.filter((s) => ids.has(s.id)).map((s) => s.id));
  const toggleTab = (id: string) => {
    const ids = new Set(live);
    if (ids.has(id)) ids.delete(id);
    else ids.add(id);
    setTabs(ids);
  };

  const toggleCol = (k: string) => {
    if (k === SOURCE) sourceTouched.current = true;
    setPicked((p) => {
      const n = new Set(p);
      if (n.has(k)) n.delete(k);
      else n.add(k);
      return n;
    });
  };
  const pickAll = (on: boolean) => {
    if (!on) sourceTouched.current = true;
    setPicked(on ? new Set(order.filter((k) => k !== SOURCE || picked.has(SOURCE))) : new Set());
  };
  const moveCol = (key: string, onto: string) =>
    setOrder((o) => {
      const from = o.indexOf(key);
      const to = o.indexOf(onto);
      if (from < 0 || to < 0 || from === to) return o;
      const out = [...o];
      out.splice(from, 1);
      out.splice(to, 0, key); // dragged down: lands after `onto`; up: before it
      return out;
    });

  const setCond = (i: number, patch: Partial<QueryCondition>) => setConds((cs) => cs.map((c, j) => (j === i ? { ...c, ...patch } : c)));
  const addCond = () => {
    const f = (fields ?? []).find((x) => !x.source) ?? fields?.[0];
    if (f) setConds((cs) => [...cs, { field: f.key, name: f.name, op: "eq", value: "" }]);
  };

  // ------------------------------------------------------------ running

  const destTab = sheets.find((s) => s.id === destSheet);
  const updating = destKind === "replace" && !!target && destSheet === target.id;
  const destHasData = !!destTab && (destTab.columns.some((c) => c.name) || destTab.formulas.length > 0);
  const canRun = !!fields && live.length > 0 && columns.length > 0 && !err && (destKind === "new" || !!destTab);
  const runLabel = destKind === "new" ? "Create tab" : updating ? "Update tab" : destKind === "replace" ? "Replace data" : "Add rows";

  const run = async () => {
    if (destKind === "replace" && destTab) {
      if (updating) {
        const edited = saved?.ran_version !== undefined && destTab.version !== saved.ran_version;
        if (edited && !window.confirm(`“${destTab.name}” changed after the query last ran. Update it anyway? Its rows are replaced by the new result, edits included (Undo brings them back).`)) return;
      } else if (destHasData && !window.confirm(`Replace everything in “${destTab.name}” with the result? Undo brings it back.`)) return;
    }
    const dest = destKind === "new" ? { kind: "new", name: destName.trim() } : { kind: destKind, sheet: destSheet };
    const r = await call<{ sheet: string; name: string; rows: number }>("query.run", { spec, dest }, { label: "Running query" });
    if (!r) return;
    selectSheet(r.sheet);
    A.invalidate();
    const n = `${r.rows.toLocaleString()} row${r.rows === 1 ? "" : "s"}`;
    toast(destKind === "append" ? `Added ${n} to “${r.name}”` : updating ? `Updated “${r.name}”: ${n}` : `${n} in “${r.name}”`, "success");
    // from now on the panel edits the result tab, so the next click updates it
    if (destKind !== "append") useApp.setState({ panelProps: { target: r.sheet } });
  };

  // --------------------------------------------------------------- view

  const visible = order.filter((k) => fmap.has(k) && (!colSearch || fmap.get(k)!.name.toLowerCase().includes(colSearch.toLowerCase())));
  const fieldOptions = order.filter((k) => fmap.has(k)).map((k) => fmap.get(k)!);

  return (
    <PanelShell
      title={saved ? "Edit query" : "Query tabs"}
      footer={
        <>
          <span className="foot-note">
            {preview ? `${preview.total.toLocaleString()} rows · ${columns.length} column${columns.length === 1 ? "" : "s"}` : loading ? "Counting…" : ""}
          </span>
          <div className="tb-flex" />
          <button className="btn primary" disabled={!canRun} onClick={run}>
            {runLabel}
          </button>
        </>
      }
    >
      {saved && target && (
        <div className="note">
          <ListFilter size={14} /> <span>These settings made “{target.name}”. Change them, then Update tab.</span>
        </div>
      )}
      {lostTabs > 0 && (
        <div className="note err">
          <AlertTriangle size={14} /> {lostTabs === 1 ? "A tab" : `${lostTabs} tabs`} this query used no longer exist{lostTabs === 1 ? "s" : ""}.
        </div>
      )}

      <div className="pv-section">
        <div className="pv-title">
          <span>Tabs</span>
          <span className="q-links">
            <button className="link" onClick={() => setTabs(new Set(tabs.map((s) => s.id)))}>
              All
            </button>
            <button className="link" onClick={() => setTabs(new Set())}>
              None
            </button>
          </span>
        </div>
        <div className="fp-list q-tabs">
          {tabs.map((s) => (
            <label key={s.id} className="fp-item">
              <input type="checkbox" checked={live.includes(s.id)} onChange={() => toggleTab(s.id)} />
              <span className="fp-val">{s.name}</span>
              {s.pivot && <span className="fp-n">pivot</span>}
              {s.query && <span className="fp-n">query</span>}
            </label>
          ))}
        </div>
        <small className="muted small">
          {nTabs > 1 ? `${nTabs} tabs are stacked. Columns with the same header line up (case and spaces don't matter).` : "Tick more tabs to combine them into one list."}
        </small>
      </div>

      <div className="pv-section">
        <div className="pv-title">
          <span>
            Columns{fields && fields.length ? ` · ${columns.length} of ${fieldOptions.length}` : ""}
          </span>
          <span className="q-links">
            <button className="link" onClick={() => pickAll(true)}>
              All
            </button>
            <button className="link" onClick={() => pickAll(false)}>
              None
            </button>
          </span>
        </div>
        {fieldOptions.length > 10 && (
          <div className="fp-search">
            <Search size={14} />
            <input placeholder="Find a column" value={colSearch} onChange={(e) => setColSearch(e.target.value)} />
          </div>
        )}
        {!fields ? (
          live.length ? (
            <div className="loading-block">
              <span className="mini-spin" />
            </div>
          ) : null
        ) : !live.length ? (
          <small className="muted small">Choose at least one tab.</small>
        ) : (
          <div className="q-cols">
            {visible.map((k) => {
              const f = fmap.get(k)!;
              const on = picked.has(k);
              const over = drag && drag.over === k && drag.key !== k ? (order.indexOf(drag.key) < order.indexOf(k) ? "drop-after" : "drop-before") : "";
              return (
                <div
                  key={k}
                  className={`q-col ${on ? "on" : ""} ${over} ${drag?.key === k ? "dragging" : ""}`}
                  draggable={!colSearch}
                  onDragStart={(e) => {
                    e.dataTransfer.effectAllowed = "move";
                    e.dataTransfer.setData("text/plain", k);
                    setDrag({ key: k, over: null });
                  }}
                  onDragOver={(e) => {
                    if (!drag) return;
                    e.preventDefault();
                    if (drag.over !== k) setDrag({ ...drag, over: k });
                  }}
                  onDrop={(e) => {
                    e.preventDefault();
                    if (drag) moveCol(drag.key, k);
                    setDrag(null);
                  }}
                  onDragEnd={() => setDrag(null)}
                >
                  {!colSearch && <GripVertical size={14} className="q-grip" />}
                  <label className="q-check">
                    <input type="checkbox" checked={on} onChange={() => toggleCol(k)} />
                    <span className="q-name">{f.name}</span>
                  </label>
                  {f.source ? (
                    <span className="q-tag" data-tip="The name of the tab each row came from">
                      tab name
                    </span>
                  ) : f.tabs < nTabs ? (
                    <span className="q-tag warn" data-tip={`Only in ${f.tabs} of the ${nTabs} tabs`} data-tip-desc="Rows from the other tabs are blank in this column">
                      {f.tabs}/{nTabs} tabs
                    </span>
                  ) : null}
                  <span className="q-type">{TYPE_LABEL[f.type]}</span>
                </div>
              );
            })}
          </div>
        )}
        {fields && live.length > 0 && <small className="muted small">Tick the columns to return; drag them to change the order.</small>}
      </div>

      <div className="pv-section">
        <div className="pv-title">
          <span>Only rows where</span>
        </div>
        {conds.length > 1 && (
          <div className="q-match">
            Keep rows that match
            <div className="seg">
              <button className={match === "all" ? "on" : ""} onClick={() => setMatch("all")}>
                all
              </button>
              <button className={match === "any" ? "on" : ""} onClick={() => setMatch("any")}>
                any
              </button>
            </div>
            of these
          </div>
        )}
        {conds.map((c, i) => {
          const f = fmap.get(c.field);
          const ar = arityOf(c.op);
          const isDate = f?.type === "date" || f?.type === "ts";
          return (
            <div className="q-cond" key={i}>
              <div className="q-row">
                <select
                  value={c.field}
                  onChange={(e) => {
                    const nf = fmap.get(e.target.value);
                    setCond(i, { field: e.target.value, name: nf?.name, values: [] });
                  }}
                >
                  {!f && <option value={c.field}>{c.name || c.field} (not in these tabs)</option>}
                  {fieldOptions.map((o) => (
                    <option key={o.key} value={o.key}>
                      {o.name}
                    </option>
                  ))}
                </select>
                <button className="icon-btn sm" data-tip="Remove condition" onClick={() => setConds((cs) => cs.filter((_, j) => j !== i))}>
                  <X size={14} />
                </button>
              </div>
              <div className="q-row">
                <select value={c.op} onChange={(e) => setCond(i, { op: e.target.value })}>
                  {OPS.map(([op, label]) => (
                    <option key={op} value={op}>
                      {(isDate && DATE_OPS[op]) || label}
                    </option>
                  ))}
                </select>
                {ar === 1 && <ValueInput sources={live} field={c.field} value={c.value ?? ""} placeholder={isDate ? "e.g. 1/31/2026" : "Value"} onChange={(v) => setCond(i, { value: v })} />}
              </div>
              {ar === 2 && (
                <div className="q-row">
                  <ValueInput sources={live} field={c.field} value={c.value ?? ""} placeholder="From" onChange={(v) => setCond(i, { value: v })} />
                  <span className="q-and">and</span>
                  <ValueInput sources={live} field={c.field} value={c.value2 ?? ""} placeholder="To" onChange={(v) => setCond(i, { value2: v })} />
                </div>
              )}
              {ar === "list" && f && <ValueList sources={live} field={c.field} type={f.type} keep={c.op === "in"} values={c.values ?? []} onChange={(values) => setCond(i, { values })} />}
            </div>
          );
        })}
        <button className="btn ghost full" disabled={!fields?.length} onClick={addCond}>
          <Plus size={15} /> Add condition
        </button>
      </div>

      <div className="pv-section">
        <div className="pv-title">
          <span>Sort & duplicates</span>
        </div>
        <div className="q-row">
          <select
            value={sort?.field ?? ""}
            onChange={(e) => {
              const k = e.target.value;
              setSort(k ? { field: k, name: fmap.get(k)?.name, desc: sort?.desc ?? false } : null);
            }}
          >
            <option value="">Keep the tabs' order</option>
            {sort && !fmap.has(sort.field) && <option value={sort.field}>{sort.name || sort.field} (not in these tabs)</option>}
            {fieldOptions.map((o) => (
              <option key={o.key} value={o.key}>
                Sort by {o.name}
              </option>
            ))}
          </select>
          {sort && (
            <div className="seg">
              <button className={!sort.desc ? "on" : ""} onClick={() => setSort({ ...sort, desc: false })}>
                A → Z
              </button>
              <button className={sort.desc ? "on" : ""} onClick={() => setSort({ ...sort, desc: true })}>
                Z → A
              </button>
            </div>
          )}
        </div>
        <label className="switch">
          <input type="checkbox" checked={distinct} onChange={(e) => setDistinct(e.target.checked)} />
          <span /> Remove duplicate rows
        </label>
      </div>

      <div className="pv-section">
        <div className="pv-title">
          <span>Put the result in</span>
        </div>
        <div className="seg full">
          <button className={destKind === "new" ? "on" : ""} onClick={() => setDestKind("new")}>
            New tab
          </button>
          <button className={destKind !== "new" ? "on" : ""} onClick={() => destKind === "new" && setDestKind("replace")}>
            Existing tab
          </button>
        </div>
        {destKind === "new" ? (
          <div className="field">
            <input placeholder="Query result" value={destName} onChange={(e) => setDestName(e.target.value)} />
          </div>
        ) : (
          <>
            <select value={destSheet} onChange={(e) => setDestSheet(e.target.value)}>
              {sheets.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                  {s.id === target?.id && saved ? " (this query's tab)" : ""}
                </option>
              ))}
            </select>
            <div className="seg full">
              <button className={destKind === "replace" ? "on" : ""} onClick={() => setDestKind("replace")}>
                Replace its data
              </button>
              <button className={destKind === "append" ? "on" : ""} onClick={() => setDestKind("append")}>
                Add rows below
              </button>
            </div>
          </>
        )}
        <small className="muted small">
          {destKind === "new"
            ? "The result is an ordinary tab: edit it, add columns and formulas. The settings are kept with it, so Data → Edit query… can change and update it later."
            : updating
              ? "Updates this tab with the new result. Edits made in it are replaced too; Undo brings them back."
              : destKind === "replace"
                ? `Everything in “${destTab?.name ?? ""}” is replaced by the result. Undo brings it back.`
                : `Rows go below the data in “${destTab?.name ?? ""}”. Columns are matched by header; missing ones are added at the right.`}
        </small>
      </div>

      {err && (
        <div className="note err">
          <AlertTriangle size={14} /> {err}
        </div>
      )}
      {preview && (
        <div className="preview small">
          <div className="label">
            Preview{loading && <span className="mini-spin q-spin" />}
            {preview.total > preview.rows.length ? ` · first ${preview.rows.length} of ${preview.total.toLocaleString()} rows` : ""}
          </div>
          {preview.total === 0 ? (
            <div className="muted small">No rows match.</div>
          ) : (
            <div className="preview-scroll">
              <table>
                <thead>
                  <tr>
                    {preview.labels.map((l, i) => (
                      <th key={i}>{l}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {preview.rows.map((r, i) => (
                    <tr key={i}>
                      {r.map((v, j) => (
                        <td key={j} className={typeof v === "number" ? "num" : ""}>
                          {cellText(v, preview.types[j])}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </PanelShell>
  );
}

/** A condition value, with the column's values as suggestions. */
function ValueInput({ sources, field, value, placeholder, onChange }: { sources: string[]; field: string; value: string; placeholder: string; onChange: (v: string) => void }) {
  const [opts, setOpts] = useState<string[] | null>(null);
  const id = useMemo(() => `qv-${Math.random().toString(36).slice(2)}`, []);
  const srcs = sources.join(",");
  useEffect(() => setOpts(null), [field, srcs]);
  const load = async () => {
    if (opts) return;
    try {
      const { result } = await rpc<{ values: ValueCount[] }>("query.values", { sources, field, limit: 200 });
      setOpts(result.values.map(([v]) => String(v)));
    } catch {
      setOpts([]);
    }
  };
  return (
    <>
      <input list={id} value={value} placeholder={placeholder} onFocus={load} onChange={(e) => onChange(e.target.value)} />
      <datalist id={id}>
        {(opts ?? []).map((o) => (
          <option key={o} value={o} />
        ))}
      </datalist>
    </>
  );
}

/** Tick the values to keep ("is any of") or leave out ("is none of"). */
function ValueList({ sources, field, type, keep, values, onChange }: { sources: string[]; field: string; type: ColType; keep: boolean; values: unknown[]; onChange: (v: unknown[]) => void }) {
  const [search, setSearch] = useState("");
  const [vals, setVals] = useState<ValueCount[] | null>(null);
  const [truncated, setTruncated] = useState(false);
  const srcs = sources.join(",");
  useEffect(() => {
    let alive = true;
    const t = window.setTimeout(
      async () => {
        try {
          const { result } = await rpc<{ values: ValueCount[]; truncated: boolean }>("query.values", { sources, field, search, limit: LIST_LIMIT });
          if (!alive) return;
          setVals(result.values);
          setTruncated(result.truncated);
        } catch {
          if (alive) setVals([]);
        }
      },
      search ? 200 : 0,
    );
    return () => {
      alive = false;
      window.clearTimeout(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [srcs, field, search]);
  const chosen = new Set(values.map(keyOf));
  const toggle = (v: unknown) => onChange(chosen.has(keyOf(v)) ? values.filter((x) => keyOf(x) !== keyOf(v)) : [...values, v]);
  const list: ValueCount[] = [...(search ? [] : [[null, null] as ValueCount]), ...(vals ?? [])];
  return (
    <div className="q-values">
      <div className="fp-search">
        <Search size={14} />
        <input placeholder="Search values" value={search} onChange={(e) => setSearch(e.target.value)} />
      </div>
      <div className="fp-list">
        {vals === null ? (
          <div className="fp-more">
            <span className="mini-spin" />
          </div>
        ) : (
          list.map(([v, n]) => (
            <label key={keyOf(v)} className="fp-item">
              <input type="checkbox" checked={chosen.has(keyOf(v))} onChange={() => toggle(v)} />
              <span className={`fp-val ${v === null ? "muted" : ""}`}>{v === null ? "(Blanks)" : cellText(v, type)}</span>
              {n !== null && <span className="fp-n">{n.toLocaleString()}</span>}
            </label>
          ))
        )}
        {truncated && <div className="fp-more">Showing the first {LIST_LIMIT} values: search to find others</div>}
      </div>
      <div className="q-picked">
        {values.length ? (
          <>
            {values.length} {keep ? "kept" : "left out"} ·
            <button className="link" onClick={() => onChange([])}>
              Clear
            </button>
          </>
        ) : (
          <span>Tick the values to {keep ? "keep" : "leave out"}.</span>
        )}
      </div>
    </div>
  );
}
