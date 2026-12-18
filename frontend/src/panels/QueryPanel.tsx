import { AlertTriangle, ListFilter } from "lucide-react";
import { useMemo, useState } from "react";
import * as A from "../actions";
import { rpc } from "../api";
import { call, selectSheet, toast, useApp } from "../store";
import type { QuerySpec } from "../types";
import { PanelShell } from "./PanelShell";
import { ColumnsSection, ConditionsSection, PreviewBox, SortSection, useQueryBuilder, type QField, type QPreview, type QueryApi, type ValueCount } from "./QueryBuilder";

/**
 * Data > Query tabs: stack tabs (columns matched by header), tick and order the columns to
 * return, keep only the rows that match conditions, and put the result in a new or existing
 * tab.  Like `SELECT columns FROM tabs WHERE conditions`, as plain values you can edit after.
 */

type DestKind = "new" | "replace" | "append";

export function QueryPanel() {
  const props = useApp((s) => s.panelProps) as { target?: string | null; sources?: string[] };
  const info = useApp((s) => s.info);
  const sheets = info?.sheets ?? [];
  const target = props.target ? sheets.find((s) => s.id === props.target) : undefined;
  const saved: QuerySpec | null = target?.query ?? null; // editing the query that made `target`

  const [sources, setSources] = useState<string[]>(() => (saved?.sources ?? props.sources ?? []).filter((id) => sheets.some((s) => s.id === id)));
  const [lostTabs] = useState(() => (saved ? saved.sources.filter((id) => !sheets.some((s) => s.id === id)).length : 0));
  const [destKind, setDestKind] = useState<DestKind>(target ? "replace" : "new");
  const [destName, setDestName] = useState("");
  const [destSheet, setDestSheet] = useState(() => target?.id ?? useApp.getState().sheetId ?? sheets[0]?.id ?? "");

  const live = sources.filter((id) => sheets.some((s) => s.id === id));
  const srcKey = live.map((id) => `${id}:${sheets.find((s) => s.id === id)?.version ?? 0}`).join(",");
  const nTabs = live.length;

  // the chosen tabs of this workbook, through the query.* methods
  const api = useMemo<QueryApi | null>(
    () =>
      live.length
        ? {
            key: srcKey,
            fields: async () => (await rpc<{ fields: QField[] }>("query.fields", { sources: live })).result.fields,
            values: async (field, search, limit) => (await rpc<{ values: ValueCount[]; truncated: boolean }>("query.values", { sources: live, field, search, limit })).result,
            preview: async (spec, limit) => (await rpc<QPreview>("query.preview", { spec: { ...spec, sources: live }, limit })).result,
          }
        : null,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [srcKey],
  );
  const qb = useQueryBuilder(api, { saved, multi: live.length > 1 });
  const { columns, preview, loading, err, fields } = qb;
  const spec: QuerySpec = { ...qb.spec, sources: live };

  // ------------------------------------------------------------- editing

  const tabs = sheets.filter((s) => !(saved && s.id === target?.id)); // a result tab isn't its own source
  const setTabs = (ids: Set<string>) => setSources(sheets.filter((s) => ids.has(s.id)).map((s) => s.id));
  const toggleTab = (id: string) => {
    const ids = new Set(live);
    if (ids.has(id)) ids.delete(id);
    else ids.add(id);
    setTabs(ids);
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

      <ColumnsSection qb={qb} nTabs={nTabs} />
      <ConditionsSection qb={qb} />
      <SortSection qb={qb} />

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

      <PreviewBox qb={qb} />
    </PanelShell>
  );
}
