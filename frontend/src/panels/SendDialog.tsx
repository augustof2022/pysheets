import { AlertTriangle, ArrowRight, Check, Info, Send, Sheet as SheetIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { rpc } from "../api";
import { revealPath } from "../fileops";
import { call, closeDialog, currentSheet, toast, useApp } from "../store";
import { Shell } from "./Dialogs";
import { FilePicker, RecentFiles } from "./PullDialog";
import { errText } from "./QueryBuilder";

/**
 * Toolbar > Send: copy this tab, chosen tabs or every tab (or only the rows their filters show)
 * into another file on this computer.  A PySheets or Excel file gets them as new tabs; a CSV,
 * TSV, Parquet or JSON file (one table) gets the rows added at the end, or replaced.
 */

const clean = (s: string) => s.trim().replace(/\s+/g, " ").toUpperCase();

const SEND_TYPES = ["Spreadsheets and data (*.pysheets;*.xlsx;*.xlsm;*.csv;*.tsv;*.txt;*.parquet;*.json;*.ndjson;*.jsonl)", "All files (*.*)"];
const NEW_TYPES = ["Excel workbook (*.xlsx)", "PySheets workbook (*.pysheets)", "CSV (*.csv)", "TSV (*.tsv)", "Parquet (*.parquet)", "JSON (*.json)"];

interface SendInfo {
  path: string;
  book: string;
  format: string;
  kind: "book" | "table";
  exists: boolean;
  tabs?: string[];
  columns?: string[];
  header?: boolean;
  ncols?: number;
  empty?: boolean;
}

interface SendResult {
  path: string;
  book: string;
  kind: "book" | "table";
  rows: number;
  added?: string[];
  replaced?: string[];
  added_columns?: string[];
  appended?: boolean;
}

const FORMAT_LABEL: Record<string, string> = { pysheets: "PySheets", xlsx: "Excel", csv: "CSV", tsv: "TSV", parquet: "Parquet", json: "JSON", ndjson: "JSON lines" };

export function SendDialog() {
  const props = useApp((s) => s.dialogProps) as { scope?: "sheet" | "pick" | "all"; sheet?: string; visible?: boolean };
  const allSheets = useApp((s) => s.info?.sheets ?? []);
  const own = useApp((s) => s.info?.path ?? null);
  const sheet = (props.sheet && allSheets.find((s) => s.id === props.sheet)) || currentSheet();
  const nSheets = allSheets.length || 1;

  const [scope, setScope] = useState<"sheet" | "pick" | "all">(props.scope || "sheet");
  const [picked, setPicked] = useState<Set<string>>(() => new Set(sheet ? [sheet.id] : []));
  const [visible, setVisible] = useState(props.visible ?? !!sheet?.filtered);
  const [path, setPath] = useState("");
  const [info, setInfo] = useState<SendInfo | null>(null);
  const [infoErr, setInfoErr] = useState<string | null>(null);
  const [mode, setMode] = useState("");
  const [name, setName] = useState("");
  const [running, setRunning] = useState(false);

  const ids = scope === "all" ? allSheets.map((s) => s.id) : scope === "pick" ? allSheets.filter((s) => picked.has(s.id)).map((s) => s.id) : sheet ? [sheet.id] : [];
  const chosen = allSheets.filter((s) => ids.includes(s.id));
  const filtered = chosen.filter((s) => s.filtered);
  const single = chosen.length === 1 ? chosen[0] : null;
  const onlyVisible = visible && filtered.length > 0;

  useEffect(() => {
    if (!path) {
      setInfo(null);
      setInfoErr(null);
      return;
    }
    let alive = true;
    rpc<SendInfo>("send.info", { path })
      .then(({ result }) => {
        if (!alive) return;
        setInfo(result);
        setInfoErr(null);
        setMode((m) => (result.kind === "book" ? (m === "replace" ? "replace" : "new") : m === "replace" ? "replace" : "append"));
      })
      .catch((e) => alive && (setInfo(null), setInfoErr(errText(e))));
    return () => {
      alive = false;
    };
  }, [path]);

  const togglePick = (id: string) => {
    const s = new Set(picked);
    if (s.has(id)) s.delete(id);
    else s.add(id);
    setPicked(s);
  };

  // what happens in the file
  const sameFile = !!info && !!own && info.path.toLowerCase() === own.toLowerCase();
  const tooMany = info?.kind === "table" && chosen.length > 1;
  const sentNames = single ? [name.trim() || single.name] : chosen.map((s) => s.name);
  const theirTabs = info?.tabs ?? [];
  const clashes = sentNames.filter((n) => theirTabs.some((t) => t.toLowerCase() === n.toLowerCase()));
  const canSend = !running && !!info && !infoErr && chosen.length > 0 && !tooMany && !sameFile;

  const run = async () => {
    if (!info) return;
    if (info.kind === "table" && mode === "replace" && info.exists && !info.empty && !window.confirm(`Replace everything in ${info.book} with “${single?.name}”? This can't be undone.`)) return;
    if (info.kind === "book" && mode === "replace" && clashes.length && !window.confirm(`Replace ${clashes.map((n) => `“${n}”`).join(", ")} in ${info.book}? This can't be undone.`)) return;
    setRunning(true);
    const r = await call<SendResult>("send.run", { path: info.path, sheets: ids, visible: onlyVisible, mode, name: single ? name.trim() || undefined : undefined }, { label: `Sending to ${info.book}` });
    setRunning(false);
    if (!r) return;
    closeDialog();
    const rows = `${r.rows.toLocaleString()} row${r.rows === 1 ? "" : "s"}`;
    let text: string;
    if (r.kind === "book") {
      const parts = [];
      if (r.added?.length) parts.push(`added ${r.added.map((t) => `“${t}”`).join(", ")}`);
      if (r.replaced?.length) parts.push(`replaced ${r.replaced.map((t) => `“${t}”`).join(", ")}`);
      text = `Sent ${rows} to ${r.book}: ${parts.join(", ")}`;
    } else {
      text = r.appended ? `Added ${rows} to the end of ${r.book}` : `Wrote ${rows} to ${r.book}`;
      if (r.added_columns?.length) text += ` (new column${r.added_columns.length === 1 ? "" : "s"} ${r.added_columns.join(", ")})`;
    }
    toast(text, "success", { label: "Show in folder", run: () => revealPath(r.path) }, 7000);
  };

  // --------------------------------------------------------------- view

  const sub =
    scope === "all"
      ? `All ${nSheets} tabs`
      : scope === "pick"
        ? `${chosen.length} of ${nSheets} tabs`
        : onlyVisible && sheet
          ? `Tab “${sheet.name}” · ${sheet.nview.toLocaleString()} filtered rows of ${sheet.nrows.toLocaleString()}`
          : `Tab “${sheet?.name}” · ${sheet?.nrows.toLocaleString()} rows`;

  return (
    <Shell
      title="Send to another file"
      sub={sub}
      wide
      footer={
        <>
          <div className="seg">
            <button className={scope === "sheet" ? "on" : ""} onClick={() => setScope("sheet")}>
              This tab
            </button>
            {nSheets > 1 && (
              <button className={scope === "pick" ? "on" : ""} onClick={() => setScope("pick")}>
                Choose tabs
              </button>
            )}
            {nSheets > 1 && (
              <button className={scope === "all" ? "on" : ""} onClick={() => setScope("all")}>
                All tabs
              </button>
            )}
          </div>
          {filtered.length > 0 && (
            <label className="switch" data-tip={filtered.length === chosen.length ? undefined : "Tabs without a filter are sent whole"}>
              <input type="checkbox" checked={visible} onChange={(e) => setVisible(e.target.checked)} />
              <span /> Only filtered rows
            </label>
          )}
          <div className="tb-flex" />
          <button className="btn ghost" onClick={closeDialog}>
            Cancel
          </button>
          <button className="btn primary" disabled={!canSend} onClick={run}>
            <Send size={15} /> Send
          </button>
        </>
      }
    >
      {scope === "pick" && (
        <div className="table-pick">
          <div className="label">
            Tabs to send
            <button className="link" onClick={() => setPicked(new Set(picked.size === nSheets ? [] : allSheets.map((s) => s.id)))}>
              {picked.size === nSheets ? "Clear" : "Select all"}
            </button>
          </div>
          <div className="chips">
            {allSheets.map((t) => (
              <button key={t.id} className={`chip lg ${picked.has(t.id) ? "on" : ""}`} onClick={() => togglePick(t.id)}>
                <SheetIcon size={13} /> {t.name}
                {t.filtered && <span className="chip-note">filtered</span>}
              </button>
            ))}
          </div>
        </div>
      )}

      <FilePicker path={path} onPath={setPath} types={SEND_TYPES} title="Send to" save={{ name: `${(single?.name || useApp.getState().info?.title || "Data").replace(/[\\/:*?"<>|]+/g, "_")}.xlsx`, types: NEW_TYPES }} />
      {!path && <RecentFiles kind="send" current={path} onPick={(r) => (setPath(r.path), r.mode && setMode(r.mode))} />}
      {!path && (
        <div className="pull-empty muted">
          <Send size={26} />
          <div>Choose the file to send to: a PySheets or Excel workbook gets the tabs as new tabs; a CSV, TSV, Parquet or JSON file gets the rows. Open it later and the data is there.</div>
        </div>
      )}

      {infoErr && (
        <div className="note err">
          <AlertTriangle size={14} /> {infoErr}
        </div>
      )}
      {sameFile && (
        <div className="note err">
          <AlertTriangle size={14} /> That is the file open in this window. Choose another file, or use Duplicate to copy a tab here.
        </div>
      )}

      {info && !sameFile && info.kind === "book" && (
        <div className="pv-section">
          <div className="pv-title">
            <span>
              {FORMAT_LABEL[info.format] ?? info.format} workbook{info.exists ? ` · ${theirTabs.length} tab${theirTabs.length === 1 ? "" : "s"}` : " · new file"}
            </span>
          </div>
          {theirTabs.length > 0 && (
            <div className="chips send-tabs">
              {theirTabs.map((t) => (
                <span key={t} className={`chip ${clashes.some((n) => n.toLowerCase() === t.toLowerCase()) ? "warn" : ""}`}>
                  {t}
                </span>
              ))}
              {sentNames
                .filter((n) => !clashes.includes(n) || mode === "new")
                .map((n) => (
                  <span key={`+${n}`} className="chip on">
                    + {mode === "new" && clashes.includes(n) ? `${n} (2)` : n}
                  </span>
                ))}
            </div>
          )}
          {single && (
            <div className="field">
              <label>Name in {info.book}</label>
              <input placeholder={single.name} value={name} onChange={(e) => setName(e.target.value)} />
            </div>
          )}
          <div className="seg full">
            <button className={mode === "new" ? "on" : ""} onClick={() => setMode("new")}>
              Add as new tab{chosen.length > 1 ? "s" : ""}
            </button>
            <button className={mode === "replace" ? "on" : ""} onClick={() => setMode("replace")}>
              Replace the tab{chosen.length > 1 ? "s" : ""} with the same name
            </button>
          </div>
          <small className="muted small">
            {!info.exists
              ? `${info.book} is created with ${chosen.length === 1 ? "this tab" : `these ${chosen.length} tabs`}.`
              : clashes.length
                ? mode === "new"
                  ? `${clashes.map((n) => `“${n}”`).join(", ")} ${clashes.length === 1 ? "is" : "are"} already in the file: the sent tab gets a new name like “${clashes[0]} (2)”.`
                  : `${clashes.map((n) => `“${n}”`).join(", ")} in the file ${clashes.length === 1 ? "is" : "are"} replaced; formulas there that use ${clashes.length === 1 ? "it" : "them"} see the new data.`
                : `The other tabs in ${info.book} are left as they are.`}
            {onlyVisible ? " Only the rows the filters show are sent." : ""}
          </small>
          {info.format === "xlsx" && (
            <div className="note">
              <Info size={14} /> Close {info.book} in Excel first. PySheets rewrites the file: values, formats and other tabs are kept, but charts, pictures and slicers in it may be lost.
            </div>
          )}
          {info.format === "pysheets" && info.exists && (
            <div className="note">
              <Info size={14} /> If {info.book} is open in another PySheets window, close it there first; saving it there would overwrite the new tab{chosen.length > 1 ? "s" : ""}.
            </div>
          )}
        </div>
      )}

      {info && !sameFile && info.kind === "table" && (
        <div className="pv-section">
          <div className="pv-title">
            <span>
              {FORMAT_LABEL[info.format] ?? info.format} file{!info.exists ? " · new file" : info.empty ? " · empty" : info.header === false ? ` · ${info.ncols} columns, no header row` : ` · ${info.columns?.length ?? 0} columns`}
            </span>
          </div>
          {tooMany ? (
            <div className="note err">
              <AlertTriangle size={14} /> A {FORMAT_LABEL[info.format] ?? info.format} file holds a single table. Send one tab at a time, or choose a PySheets or Excel file to send several tabs.
            </div>
          ) : (
            <>
              {info.exists && !info.empty && (
                <div className="seg full">
                  <button className={mode === "append" ? "on" : ""} onClick={() => setMode("append")}>
                    Add rows at the end
                  </button>
                  <button className={mode === "replace" ? "on" : ""} onClick={() => setMode("replace")}>
                    Replace its contents
                  </button>
                </div>
              )}
              {single && info.exists && !info.empty && mode === "append" && <ColumnMatch ours={single.columns.map((c) => c.name).filter(Boolean)} theirs={info.columns ?? []} header={info.header !== false} ncols={info.ncols ?? 0} />}
              <small className="muted small">
                {!info.exists || info.empty
                  ? `${info.book} gets “${single?.name ?? ""}” with its header row.`
                  : mode === "append"
                    ? `The ${single ? (onlyVisible && single.filtered ? `${single.nview.toLocaleString()} filtered rows` : `${single.nrows.toLocaleString()} rows`) : "rows"} go below the rows already in ${info.book}; its rows are not changed.`
                    : `${info.book} is overwritten with “${single?.name ?? ""}”. This can't be undone.`}
              </small>
            </>
          )}
        </div>
      )}
    </Shell>
  );
}

/** Which of our columns land in which of theirs when rows are added to a one-table file. */
function ColumnMatch({ ours, theirs, header, ncols }: { ours: string[]; theirs: string[]; header: boolean; ncols: number }) {
  if (!header) {
    return (
      <div className="note">
        <Info size={14} /> The file has no header row: columns go in by position, first to first ({ncols} column{ncols === 1 ? "" : "s"} in the file{ours.length > ncols ? `; ${ours.length - ncols} more are added` : ""}).
      </div>
    );
  }
  const keys = new Map(theirs.map((t) => [clean(t), t]));
  const ourKeys = new Set(ours.map(clean));
  const added = ours.filter((n) => !keys.has(clean(n)));
  const blank = theirs.filter((t) => !ourKeys.has(clean(t)));
  return (
    <div className="col-match">
      {ours.map((n) => {
        const m = keys.get(clean(n));
        return (
          <div key={n} className={`col-match-row ${m ? "" : "new"}`}>
            <span>{n}</span>
            <ArrowRight size={12} className="muted" />
            {m ? (
              <span>
                <Check size={12} /> {m}
              </span>
            ) : (
              <span className="muted">new column at the right</span>
            )}
          </div>
        );
      })}
      {(added.length > 0 || blank.length > 0) && (
        <small className="muted small">
          Columns are matched by header (case and spaces don't matter).
          {blank.length > 0 ? ` ${blank.join(", ")} ${blank.length === 1 ? "is" : "are"} left empty in the new rows.` : ""}
        </small>
      )}
    </div>
  );
}
