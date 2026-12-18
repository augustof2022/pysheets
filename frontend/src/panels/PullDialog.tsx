import { AlertTriangle, Clock, FileInput, FileSpreadsheet, FolderOpen, RefreshCw, Upload, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { invalidate } from "../actions";
import { DESKTOP, rpc, upload } from "../api";
import { call, closeDialog, selectSheet, toast, useApp } from "../store";
import type { SheetInfo } from "../types";
import { Shell } from "./Dialogs";
import { ColumnsSection, ConditionsSection, PreviewBox, SortSection, errText, useQueryBuilder, type QField, type QPreview, type QueryApi, type ValueCount } from "./QueryBuilder";

/**
 * Toolbar > Pull: bring data in from another file on this computer.  Pick the file and its
 * tab(s), tick the columns, keep only the rows that match conditions, and put the result in a
 * new or existing tab.  The tab stays linked to the file, so Refresh pulls again.
 */

const base = (p: string) => p.split(/[\\/]/).pop() || p;
const stem = (p: string) => base(p).replace(/\.[^.]+$/, "");

const PULL_TYPES = [
  "Spreadsheets and data (*.pysheets;*.xlsx;*.xlsm;*.xls;*.xlsb;*.ods;*.csv;*.tsv;*.txt;*.parquet;*.json;*.ndjson;*.jsonl;*.sqlite;*.db;*.duckdb)",
  "All files (*.*)",
];

export interface RecentFile {
  path: string;
  book: string;
  tabs?: string[];
  format?: string;
  kind?: string;
  mode?: string;
  when?: string;
}

interface FileTabs {
  path: string;
  book: string;
  kind: string;
  tabs: string[];
  header_option: boolean;
}

type DestKind = "new" | "replace" | "append";

/** "2 hours ago" for a recent-file list. */
export function ago(when?: string) {
  if (!when) return "";
  const s = (Date.now() - new Date(when).getTime()) / 1000;
  if (!isFinite(s) || s < 0) return "";
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  const d = Math.round(s / 86400);
  return d === 1 ? "yesterday" : `${d} days ago`;
}

/** The file row: what is chosen, and how to choose another. */
export function FilePicker({ path, onPath, types, title, save }: { path: string; onPath: (p: string) => void; types: string[]; title: string; save?: { name: string; types: string[] } }) {
  const [typed, setTyped] = useState(path);
  const fileRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState<number | null>(null);
  useEffect(() => setTyped(path), [path]);

  const browse = async () => {
    try {
      const { result } = await rpc<{ paths?: string[] }>("dialog.open", { types, directory: path ? path.replace(/[\\/][^\\/]*$/, "") : undefined });
      if (result?.paths?.[0]) onPath(result.paths[0]);
    } catch (e) {
      toast(errText(e), "error");
    }
  };
  const newFile = async () => {
    try {
      if (!save) return;
      const { result } = await rpc<{ path?: string | null }>("dialog.save", { name: save.name, types: save.types, directory: path ? path.replace(/[\\/][^\\/]*$/, "") : undefined });
      if (result?.path) onPath(result.path);
    } catch (e) {
      toast(errText(e), "error");
    }
  };
  const onUpload = async (f: File | undefined) => {
    if (!f) return;
    setUploading(0);
    try {
      onPath(await upload(f, setUploading));
    } catch (e) {
      toast(errText(e), "error");
    } finally {
      setUploading(null);
    }
  };

  return (
    <div className="field">
      <label>{title}</label>
      <div className="row-gap">
        {DESKTOP ? (
          <div className="link-file" title={path}>
            <FileSpreadsheet size={16} />
            <span>{path ? base(path) : "No file chosen"}</span>
            {path && <small className="muted">{path.replace(/[\\/][^\\/]*$/, "")}</small>}
          </div>
        ) : (
          <input
            value={typed}
            placeholder="Full path on this computer, e.g. C:\Users\me\Documents\sales.xlsx"
            onChange={(e) => setTyped(e.target.value)}
            onBlur={() => typed.trim() !== path && onPath(typed.trim())}
            onKeyDown={(e) => e.key === "Enter" && onPath(typed.trim())}
          />
        )}
        {DESKTOP ? (
          <>
            <button className="btn ghost" onClick={browse}>
              <FolderOpen size={15} /> Choose…
            </button>
            {save && (
              <button className="btn ghost" onClick={newFile} data-tip="Create a new file to send to">
                New file…
              </button>
            )}
          </>
        ) : (
          !save && (
            <>
              <input ref={fileRef} type="file" hidden onChange={(e) => onUpload(e.target.files?.[0])} />
              <button className="btn ghost" onClick={() => fileRef.current?.click()} disabled={uploading !== null}>
                <Upload size={15} /> {uploading !== null ? `${Math.round(uploading * 100)}%` : "Upload…"}
              </button>
            </>
          )
        )}
      </div>
    </div>
  );
}

/** Files used last for this kind of transfer, to pick again in one click. */
export function RecentFiles({ kind, current, onPick }: { kind: "send" | "pull"; current: string; onPick: (r: RecentFile) => void }) {
  const [items, setItems] = useState<RecentFile[] | null>(null);
  useEffect(() => {
    rpc<Record<string, RecentFile[]>>("transfer.recent", {})
      .then(({ result }) => setItems(result[kind] ?? []))
      .catch(() => setItems([]));
  }, [kind]);
  const forget = async (path: string) => {
    try {
      const { result } = await rpc<{ items: RecentFile[] }>("transfer.forget", { kind, path });
      setItems(result.items);
    } catch (e) {
      toast(errText(e), "error");
    }
  };
  const shown = (items ?? []).filter((r) => r.path !== current);
  if (!shown.length) return null;
  return (
    <div className="pv-section">
      <div className="pv-title">
        <span>Recent</span>
      </div>
      <div className="recent-files">
        {shown.map((r) => (
          <div key={r.path} className="recent-file" role="button" tabIndex={0} onClick={() => onPick(r)} onKeyDown={(e) => e.key === "Enter" && onPick(r)}>
            <Clock size={14} className="muted" />
            <b>{r.book}</b>
            {r.tabs?.length ? <span className="muted">{r.tabs.join(", ")}</span> : null}
            <small className="muted" title={r.path}>
              {r.path.replace(/[\\/][^\\/]*$/, "")}
            </small>
            <span className="tb-flex" />
            <small className="muted">{ago(r.when)}</small>
            <button
              className="icon-btn sm"
              data-tip="Remove from this list"
              onClick={(e) => {
                e.stopPropagation();
                forget(r.path);
              }}
            >
              <X size={13} />
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}

export function PullDialog() {
  const props = useApp((s) => s.dialogProps) as { target?: string };
  const sheets = useApp((s) => s.info?.sheets ?? []);
  const target = props.target ? sheets.find((s) => s.id === props.target && s.link?.kind === "pull") : undefined;
  const [path, setPath] = useState(target?.link?.path ?? "");
  const [tabsHint, setTabsHint] = useState<string[] | null>(null);
  const changed = useRef(false);

  // the files the dialog read in are let go when it closes
  useEffect(
    () => () => {
      rpc("pull.close", {}).catch(() => {});
    },
    [],
  );

  const choose = (p: string, tabs?: string[]) => {
    changed.current = true;
    setTabsHint(tabs ?? null);
    setPath(p);
  };
  const editing = !!target && path === target.link?.path;
  return <PullForm key={path} path={path} onPath={choose} tabsHint={tabsHint} target={editing ? target : undefined} still={changed.current} />;
}

function PullForm({ path, onPath, tabsHint, target, still }: { path: string; onPath: (p: string, tabs?: string[]) => void; tabsHint: string[] | null; target?: SheetInfo; still: boolean }) {
  const sheets = useApp((s) => s.info?.sheets ?? []);
  const link = target?.link ?? null;
  const [file, setFile] = useState<FileTabs | null>(null);
  const [fileErr, setFileErr] = useState<string | null>(null);
  const [tabs, setTabs] = useState<string[]>([]);
  const [header, setHeader] = useState<boolean | null>(link?.header ?? null);
  const [destKind, setDestKind] = useState<DestKind>(target ? "replace" : "new");
  const [destName, setDestName] = useState("");
  const [destSheet, setDestSheet] = useState(() => target?.id ?? useApp.getState().sheetId ?? sheets[0]?.id ?? "");
  const [linked, setLinked] = useState(true);
  const [running, setRunning] = useState(false);

  useEffect(() => {
    if (!path) return;
    let alive = true;
    rpc<FileTabs>("pull.tabs", { path })
      .then(({ result }) => {
        if (!alive) return;
        setFile(result);
        setFileErr(null);
        const want = (link?.tabs ?? tabsHint ?? []).filter((t) => result.tabs.includes(t));
        setTabs(want.length ? want : result.tabs.slice(0, 1));
      })
      .catch((e) => alive && (setFile(null), setFileErr(errText(e))));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path]);

  const live = file ? file.tabs.filter((t) => tabs.includes(t)) : [];
  const where = { path: file?.path ?? path, tabs: live, header };
  const key = `${where.path}\u0001${live.join("\u0001")}\u0001${header}`;
  const api = useMemo<QueryApi | null>(
    () =>
      file && live.length
        ? {
            key,
            fields: async () => (await rpc<{ fields: QField[] }>("pull.fields", where)).result.fields,
            values: async (field, search, limit) => (await rpc<{ values: ValueCount[]; truncated: boolean }>("pull.values", { ...where, field, search, limit })).result,
            preview: async (spec, limit) => (await rpc<QPreview>("pull.preview", { ...where, spec, limit })).result,
          }
        : null,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [key, !!file],
  );
  const qb = useQueryBuilder(api, { saved: link?.spec ?? null, multi: live.length > 1 });
  const { columns, preview, loading, err, fields } = qb;

  const toggleTab = (t: string) => setTabs((cur) => (cur.includes(t) ? cur.filter((x) => x !== t) : [...cur, t]));

  // ------------------------------------------------------------ running

  const destTab = sheets.find((s) => s.id === destSheet);
  const updating = destKind === "replace" && !!target && destSheet === target.id;
  const confirmUpdate = updating && linked;
  const destHasData = !!destTab && (destTab.columns.some((c) => c.name) || destTab.formulas.length > 0);
  const canRun = !running && !!file && live.length > 0 && !!fields && columns.length > 0 && !err && (destKind === "new" || !!destTab);
  const defaultName = !file ? "" : ["csv", "parquet", "json"].includes(file.kind) || live.length !== 1 || /^sheet\s*\d*$/i.test(live[0]) ? stem(file.path) : live[0];
  const runLabel = destKind === "new" ? "Pull into new tab" : updating ? "Update tab" : destKind === "replace" ? "Replace data" : "Add rows";

  const run = async () => {
    if (!file) return;
    if (destKind === "replace" && destTab && !confirmUpdate && destHasData && !window.confirm(`Replace everything in “${destTab.name}” with the rows from ${file.book}? Undo brings it back.`)) return;
    const dest = destKind === "new" ? { kind: "new", name: destName.trim() } : { kind: destKind, sheet: destSheet };
    setRunning(true);
    const r = await call<{ sheet: string; name: string; rows: number; linked: boolean }>(
      "pull.run",
      { ...where, spec: qb.spec, dest, linked: linked && destKind !== "append" },
      { label: `Pulling from ${file.book}` },
    );
    setRunning(false);
    if (!r) return;
    closeDialog();
    selectSheet(r.sheet);
    invalidate();
    const n = `${r.rows.toLocaleString()} row${r.rows === 1 ? "" : "s"}`;
    const what = destKind === "append" ? `Added ${n} to “${r.name}”` : updating ? `Updated “${r.name}”: ${n}` : `Pulled ${n} into “${r.name}”`;
    toast(r.linked ? `${what}. Refresh pulls again from ${file.book}.` : what, "success", undefined, 6000);
  };

  // --------------------------------------------------------------- view

  const nTabs = live.length;
  const sub = target ? `“${target.name}” pulls from ${link?.book}` : "Bring in tabs, columns and rows from a file on this computer";
  return (
    <Shell
      title={target ? "Edit pull" : "Pull from a file"}
      sub={sub}
      className={`xwide ${still ? "still" : ""}`}
      footer={
        <>
          <span className="foot-note">
            {preview ? `${preview.total.toLocaleString()} row${preview.total === 1 ? "" : "s"} · ${columns.length} column${columns.length === 1 ? "" : "s"}` : loading ? "Counting…" : ""}
          </span>
          <div className="tb-flex" />
          <button className="btn ghost" onClick={closeDialog}>
            Cancel
          </button>
          <button className="btn primary" disabled={!canRun} onClick={run}>
            {updating ? <RefreshCw size={15} /> : <FileInput size={15} />} {runLabel}
          </button>
        </>
      }
    >
      <FilePicker path={path} onPath={(p) => onPath(p)} types={PULL_TYPES} title="File" />
      {!path && <RecentFiles kind="pull" current={path} onPick={(r) => onPath(r.path, r.tabs)} />}
      {!path && (
        <div className="pull-empty muted">
          <FileInput size={28} />
          <div>
            Choose a PySheets, Excel, CSV, TSV, Parquet, JSON, SQLite or DuckDB file. Then pick the tab, the columns you want and the conditions rows must meet: only that comes in.
          </div>
        </div>
      )}
      {fileErr && (
        <div className="note err">
          <AlertTriangle size={14} /> {fileErr}
        </div>
      )}
      {file && !file.tabs.length && (
        <div className="note err">
          <AlertTriangle size={14} /> {file.book} has no tabs or tables to pull from.
        </div>
      )}
      {file && file.tabs.length > 0 && (
        <div className="pull-grid">
          <div className="pull-main">
            {file.tabs.length > 1 && (
              <div className="pv-section">
                <div className="pv-title">
                  <span>{file.kind === "sqlite" || file.kind === "duckdb" ? "Tables" : "Tabs"}</span>
                  <span className="q-links">
                    <button className="link" onClick={() => setTabs(file.tabs)}>
                      All
                    </button>
                    <button className="link" onClick={() => setTabs([])}>
                      None
                    </button>
                  </span>
                </div>
                <div className="chips wrap">
                  {file.tabs.map((t) => (
                    <button key={t} className={`chip lg ${tabs.includes(t) ? "on" : ""}`} onClick={() => toggleTab(t)}>
                      {t}
                    </button>
                  ))}
                </div>
                <small className="muted small">{nTabs > 1 ? `${nTabs} tabs are stacked into one list. Columns with the same header line up.` : nTabs ? "Pick more tabs to stack them into one list." : "Pick the tab to pull from."}</small>
              </div>
            )}
            {file.header_option && (
              <div className="pv-section">
                <div className="pv-title">
                  <span>First row</span>
                </div>
                <div className="seg full">
                  <button className={header === null ? "on" : ""} onClick={() => setHeader(null)}>
                    Detect
                  </button>
                  <button className={header === true ? "on" : ""} onClick={() => setHeader(true)}>
                    Is the header
                  </button>
                  <button className={header === false ? "on" : ""} onClick={() => setHeader(false)}>
                    Is data
                  </button>
                </div>
              </div>
            )}
            <ColumnsSection qb={qb} nTabs={nTabs} empty={nTabs ? undefined : <small className="muted small">Pick a tab first.</small>} />
            <ConditionsSection qb={qb} />
            <SortSection qb={qb} keepLabel={nTabs > 1 ? "Keep the tabs' order" : "Keep the file's order"} />
          </div>

          <div className="pull-side">
            <PreviewBox qb={qb} />
            {!preview && !err && nTabs > 0 && <div className="preview-placeholder muted">{fields ? (columns.length ? "Loading preview…" : "Tick at least one column.") : `Reading ${file.book}…`}</div>}

            <div className="pv-section">
              <div className="pv-title">
                <span>Put the rows in</span>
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
                  <input placeholder={defaultName || "Tab name"} value={destName} onChange={(e) => setDestName(e.target.value)} />
                </div>
              ) : (
                <>
                  <select value={destSheet} onChange={(e) => setDestSheet(e.target.value)}>
                    {sheets.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                        {s.id === target?.id ? " (pulls from this file)" : ""}
                      </option>
                    ))}
                  </select>
                  <div className="seg full">
                    <button className={destKind === "replace" ? "on" : ""} onClick={() => setDestKind("replace")}>
                      {updating ? "Update it" : "Replace its data"}
                    </button>
                    <button className={destKind === "append" ? "on" : ""} onClick={() => setDestKind("append")}>
                      Add rows below
                    </button>
                  </div>
                </>
              )}
              {destKind !== "append" && (
                <label className="switch">
                  <input type="checkbox" checked={linked} onChange={(e) => setLinked(e.target.checked)} />
                  <span /> Keep linked to {file.book}: Refresh pulls again
                </label>
              )}
              <small className="muted small">
                {destKind === "new"
                  ? linked
                    ? "The tab is an ordinary tab: add columns and formulas next to the data. Refresh replaces the pulled columns with the file's current rows and keeps yours."
                    : "The rows are copied once. The tab doesn't change when the file does."
                  : updating && linked
                    ? "Like Refresh, with these settings: columns and formulas you added to the tab stay. Pulled columns you untick are removed; new ones go at the right. This can't be undone."
                    : destKind === "replace"
                      ? `Everything in “${destTab?.name ?? ""}” is replaced by these rows. Undo brings it back.`
                      : `Rows go below the data in “${destTab?.name ?? ""}”. Columns are matched by header; missing ones are added at the right.`}
              </small>
            </div>
          </div>
        </div>
      )}
    </Shell>
  );
}
