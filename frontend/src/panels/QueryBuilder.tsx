import { AlertTriangle, GripVertical, Plus, Search, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { formatCell } from "../format";
import type { ColType, QueryCondition } from "../types";

/**
 * The column picker, conditions, sort and live preview shared by Data > Query tabs (tabs of
 * this workbook) and Pull from another file (tabs of a file on disk).  Both run the same engine;
 * a `QueryApi` says where the data comes from.
 */

export interface QField {
  key: string;
  name: string;
  type: ColType;
  tabs: number; // how many of the chosen tabs have this column
  source: boolean; // the "Source tab" column
}

export interface QPreview {
  labels: string[];
  types: ColType[];
  rows: unknown[][];
  total: number;
}

export type ValueCount = [unknown, number | null];
export type SortSpec = { field: string; name?: string; desc?: boolean };

/** The settings the builder edits (the caller adds where the data comes from). */
export interface BuilderSpec {
  columns: string[];
  conditions: QueryCondition[];
  match: "all" | "any";
  distinct: boolean;
  sort: SortSpec[];
}

export interface QueryApi {
  /** changes whenever the data may have changed: the column list is fetched again */
  key: string;
  fields(): Promise<QField[]>;
  values(field: string, search: string, limit: number): Promise<{ values: ValueCount[]; truncated: boolean }>;
  preview(spec: BuilderSpec, limit: number): Promise<QPreview>;
}

type Arity = 0 | 1 | 2 | "list";

export const SOURCE = "__source";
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
export const errText = (e: unknown) => String((e as Error)?.message || e);
const keyOf = (v: unknown) => `${typeof v}:${String(v)}`;

export function cellText(v: unknown, type?: ColType) {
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

export type QueryBuilder = ReturnType<typeof useQueryBuilder>;

/**
 * State of a query: columns (ticked + order), conditions, sort, duplicates, and the live
 * preview.  `api` null means nothing is chosen yet.  `multi`: several tabs are stacked, so
 * "Source tab" is ticked until the user decides otherwise.
 */
export function useQueryBuilder(api: QueryApi | null, opts: { saved?: Partial<BuilderSpec> | null; multi: boolean }) {
  const saved = opts.saved ?? null;
  const [fields, setFields] = useState<QField[] | null>(null);
  const [order, setOrder] = useState<string[]>([]);
  const [picked, setPicked] = useState<Set<string>>(() => new Set());
  const [colSearch, setColSearch] = useState("");
  const [drag, setDrag] = useState<{ key: string; over: string | null } | null>(null);
  const [conds, setConds] = useState<QueryCondition[]>(() => saved?.conditions ?? []);
  const [match, setMatch] = useState<"all" | "any">(saved?.match ?? "all");
  const [distinct, setDistinct] = useState(!!saved?.distinct);
  const [sort, setSort] = useState<SortSpec | null>(saved?.sort?.[0] ?? null);
  const [preview, setPreview] = useState<QPreview | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const firstLoad = useRef(true);
  const known = useRef(new Set<string>()); // columns already listed: unticked ones stay unticked
  const sourceTouched = useRef(!!saved); // the user ticked / unticked "Source tab" themselves
  const key = api ? api.key : "";

  // the columns the chosen data offers (again when it changes)
  useEffect(() => {
    if (!api) {
      setFields([]);
      return;
    }
    let alive = true;
    api
      .fields()
      .then((result) => {
        if (!alive) return;
        const keys = result.map((f) => f.key);
        const init = firstLoad.current && saved?.columns?.length ? saved.columns : null;
        firstLoad.current = false;
        const seen = new Set(known.current);
        keys.forEach((k) => known.current.add(k));
        setOrder((prev) => mergeOrder(init ? [...init] : prev, keys));
        setPicked((prev) => {
          if (init) return new Set(init.filter((k) => keys.includes(k)));
          const next = new Set<string>();
          for (const f of result) {
            if (f.source ? (sourceTouched.current ? prev.has(f.key) : opts.multi) : prev.has(f.key) || !seen.has(f.key)) next.add(f.key);
          }
          return next;
        });
        setFields(result);
        setErr(null);
      })
      .catch((e) => {
        if (!alive) return;
        setFields(null);
        setErr(errText(e));
      });
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  const fmap = useMemo(() => new Map((fields ?? []).map((f) => [f.key, f])), [fields]);
  const columns = order.filter((k) => picked.has(k) && fmap.has(k));
  const spec: BuilderSpec = { columns, conditions: conds, match, distinct, sort: sort ? [sort] : [] };
  const specKey = JSON.stringify(spec);

  // live preview
  useEffect(() => {
    if (!api || !fields || !columns.length) {
      setPreview(null);
      setLoading(false);
      if (fields) setErr(null);
      return;
    }
    let alive = true;
    setLoading(true);
    const t = window.setTimeout(async () => {
      try {
        const result = await api.preview(spec, PREVIEW_ROWS);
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
  }, [specKey, key, fields]);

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
  const moveCol = (k: string, onto: string) =>
    setOrder((o) => {
      const from = o.indexOf(k);
      const to = o.indexOf(onto);
      if (from < 0 || to < 0 || from === to) return o;
      const out = [...o];
      out.splice(from, 1);
      out.splice(to, 0, k); // dragged down: lands after `onto`; up: before it
      return out;
    });
  const setCond = (i: number, patch: Partial<QueryCondition>) => setConds((cs) => cs.map((c, j) => (j === i ? { ...c, ...patch } : c)));
  const addCond = () => {
    const f = (fields ?? []).find((x) => !x.source) ?? fields?.[0];
    if (f) setConds((cs) => [...cs, { field: f.key, name: f.name, op: "eq", value: "" }]);
  };
  const removeCond = (i: number) => setConds((cs) => cs.filter((_, j) => j !== i));
  const fieldOptions = order.filter((k) => fmap.has(k)).map((k) => fmap.get(k)!);

  return {
    api,
    fields,
    fmap,
    order,
    picked,
    columns,
    fieldOptions,
    colSearch,
    setColSearch,
    drag,
    setDrag,
    conds,
    match,
    setMatch,
    distinct,
    setDistinct,
    sort,
    setSort,
    spec,
    preview,
    loading,
    err,
    toggleCol,
    pickAll,
    moveCol,
    setCond,
    addCond,
    removeCond,
  };
}

// ------------------------------------------------------------------ sections

export function ColumnsSection({ qb, nTabs, empty }: { qb: QueryBuilder; nTabs: number; empty?: React.ReactNode }) {
  const { fields, fmap, order, picked, colSearch, drag, columns, fieldOptions } = qb;
  const visible = order.filter((k) => fmap.has(k) && (!colSearch || fmap.get(k)!.name.toLowerCase().includes(colSearch.toLowerCase())));
  return (
    <div className="pv-section">
      <div className="pv-title">
        <span>Columns{fields && fields.length ? ` · ${columns.length} of ${fieldOptions.length}` : ""}</span>
        <span className="q-links">
          <button className="link" onClick={() => qb.pickAll(true)}>
            All
          </button>
          <button className="link" onClick={() => qb.pickAll(false)}>
            None
          </button>
        </span>
      </div>
      {fieldOptions.length > 10 && (
        <div className="fp-search">
          <Search size={14} />
          <input placeholder="Find a column" value={colSearch} onChange={(e) => qb.setColSearch(e.target.value)} />
        </div>
      )}
      {!fields ? (
        qb.api && !qb.err ? (
          <div className="loading-block">
            <span className="mini-spin" />
          </div>
        ) : null
      ) : !qb.api ? (
        <small className="muted small">{empty ?? "Choose at least one tab."}</small>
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
                  qb.setDrag({ key: k, over: null });
                }}
                onDragOver={(e) => {
                  if (!drag) return;
                  e.preventDefault();
                  if (drag.over !== k) qb.setDrag({ ...drag, over: k });
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  if (drag) qb.moveCol(drag.key, k);
                  qb.setDrag(null);
                }}
                onDragEnd={() => qb.setDrag(null)}
              >
                {!colSearch && <GripVertical size={14} className="q-grip" />}
                <label className="q-check">
                  <input type="checkbox" checked={on} onChange={() => qb.toggleCol(k)} />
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
      {fields && qb.api && <small className="muted small">Tick the columns to keep; drag them to change the order.</small>}
    </div>
  );
}

export function ConditionsSection({ qb }: { qb: QueryBuilder }) {
  const { conds, fmap, fieldOptions, match, api } = qb;
  return (
    <div className="pv-section">
      <div className="pv-title">
        <span>Only rows where</span>
      </div>
      {conds.length > 1 && (
        <div className="q-match">
          Keep rows that match
          <div className="seg">
            <button className={match === "all" ? "on" : ""} onClick={() => qb.setMatch("all")}>
              all
            </button>
            <button className={match === "any" ? "on" : ""} onClick={() => qb.setMatch("any")}>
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
                  qb.setCond(i, { field: e.target.value, name: nf?.name, values: [] });
                }}
              >
                {!f && <option value={c.field}>{c.name || c.field} (not in this data)</option>}
                {fieldOptions.map((o) => (
                  <option key={o.key} value={o.key}>
                    {o.name}
                  </option>
                ))}
              </select>
              <button className="icon-btn sm" data-tip="Remove condition" onClick={() => qb.removeCond(i)}>
                <X size={14} />
              </button>
            </div>
            <div className="q-row">
              <select value={c.op} onChange={(e) => qb.setCond(i, { op: e.target.value })}>
                {OPS.map(([op, label]) => (
                  <option key={op} value={op}>
                    {(isDate && DATE_OPS[op]) || label}
                  </option>
                ))}
              </select>
              {ar === 1 && api && <ValueInput api={api} field={c.field} value={c.value ?? ""} placeholder={isDate ? "e.g. 1/31/2026" : "Value"} onChange={(v) => qb.setCond(i, { value: v })} />}
            </div>
            {ar === 2 && api && (
              <div className="q-row">
                <ValueInput api={api} field={c.field} value={c.value ?? ""} placeholder="From" onChange={(v) => qb.setCond(i, { value: v })} />
                <span className="q-and">and</span>
                <ValueInput api={api} field={c.field} value={c.value2 ?? ""} placeholder="To" onChange={(v) => qb.setCond(i, { value2: v })} />
              </div>
            )}
            {ar === "list" && f && api && <ValueList api={api} field={c.field} type={f.type} keep={c.op === "in"} values={c.values ?? []} onChange={(values) => qb.setCond(i, { values })} />}
          </div>
        );
      })}
      <button className="btn ghost full" disabled={!qb.fields?.length} onClick={qb.addCond}>
        <Plus size={15} /> Add condition
      </button>
    </div>
  );
}

export function SortSection({ qb, keepLabel = "Keep the tabs' order" }: { qb: QueryBuilder; keepLabel?: string }) {
  const { sort, fmap, fieldOptions, distinct } = qb;
  return (
    <div className="pv-section">
      <div className="pv-title">
        <span>Sort & duplicates</span>
      </div>
      <div className="q-row">
        <select
          value={sort?.field ?? ""}
          onChange={(e) => {
            const k = e.target.value;
            qb.setSort(k ? { field: k, name: fmap.get(k)?.name, desc: sort?.desc ?? false } : null);
          }}
        >
          <option value="">{keepLabel}</option>
          {sort && !fmap.has(sort.field) && <option value={sort.field}>{sort.name || sort.field} (not in this data)</option>}
          {fieldOptions.map((o) => (
            <option key={o.key} value={o.key}>
              Sort by {o.name}
            </option>
          ))}
        </select>
        {sort && (
          <div className="seg">
            <button className={!sort.desc ? "on" : ""} onClick={() => qb.setSort({ ...sort, desc: false })}>
              A → Z
            </button>
            <button className={sort.desc ? "on" : ""} onClick={() => qb.setSort({ ...sort, desc: true })}>
              Z → A
            </button>
          </div>
        )}
      </div>
      <label className="switch">
        <input type="checkbox" checked={distinct} onChange={(e) => qb.setDistinct(e.target.checked)} />
        <span /> Remove duplicate rows
      </label>
    </div>
  );
}

export function PreviewBox({ qb }: { qb: QueryBuilder }) {
  const { preview, loading, err } = qb;
  return (
    <>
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
    </>
  );
}

/** A condition value, with the column's values as suggestions. */
function ValueInput({ api, field, value, placeholder, onChange }: { api: QueryApi; field: string; value: string; placeholder: string; onChange: (v: string) => void }) {
  const [opts, setOpts] = useState<string[] | null>(null);
  const id = useMemo(() => `qv-${Math.random().toString(36).slice(2)}`, []);
  useEffect(() => setOpts(null), [field, api.key]);
  const load = async () => {
    if (opts) return;
    try {
      const result = await api.values(field, "", 200);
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
function ValueList({ api, field, type, keep, values, onChange }: { api: QueryApi; field: string; type: ColType; keep: boolean; values: unknown[]; onChange: (v: unknown[]) => void }) {
  const [search, setSearch] = useState("");
  const [vals, setVals] = useState<ValueCount[] | null>(null);
  const [truncated, setTruncated] = useState(false);
  useEffect(() => {
    let alive = true;
    const t = window.setTimeout(
      async () => {
        try {
          const result = await api.values(field, search, LIST_LIMIT);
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
  }, [api.key, field, search]);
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
