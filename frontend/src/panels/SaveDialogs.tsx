import { Boxes, FileJson, FileSpreadsheet, FileText, Sheet } from "lucide-react";
import { useState } from "react";
import { SAVE_TYPES, type SaveFormat, formatLabel, saveTo, saveWorkbookAs } from "../fileops";
import { closeDialog, toast, useApp } from "../store";
import { Shell } from "./Dialogs";

const ICONS: Record<SaveFormat, typeof Sheet> = {
  pysheets: Sheet,
  xlsx: FileSpreadsheet,
  csv: FileText,
  tsv: FileText,
  parquet: Boxes,
  json: FileJson,
};

/**
 * Asked the first time an Excel / CSV / … file is saved with File > Save: keep its format
 * (what you'd expect from an opened .xlsx) or switch to a PySheets workbook, which keeps everything.
 */
export function KeepFormatDialog() {
  const { path, format } = useApp((s) => s.dialogProps) as { path: string; format: SaveFormat };
  const name = path.split(/[\\/]/).pop() || path;
  const label = formatLabel(format);
  const single = format !== "xlsx";
  return (
    <Shell
      title={`Keep the ${label} format?`}
      sub={name}
      footer={
        <>
          <button
            className="btn ghost"
            onClick={() => {
              closeDialog();
              saveWorkbookAs("pysheets");
            }}
          >
            Save as PySheets…
          </button>
          <div className="tb-flex" />
          <button className="btn ghost" onClick={closeDialog}>
            Cancel
          </button>
          <button
            className="btn primary"
            autoFocus
            onClick={() => {
              closeDialog();
              saveTo(path, format);
            }}
          >
            Keep {label}
          </button>
        </>
      }
    >
      <p className="dialog-text">
        This file is saved back as <b>{label}</b>{single ? ", which holds one tab of plain values" : " with every tab, your values and number formats"}. PySheets formulas
        are written as their current values, and scripts, filters and conditional formats are only kept in a PySheets workbook.
      </p>
      <p className="dialog-text muted">You'll only be asked once for this file while PySheets is open.</p>
    </Shell>
  );
}

/** Browser mode has no native save dialog: choose the format here, it's saved in Documents/PySheets. */
export function SaveAsDialog() {
  const props = useApp((s) => s.dialogProps) as { format?: SaveFormat };
  const nTabs = useApp((s) => s.info?.sheets.length ?? 1);
  const [fmt, setFmt] = useState<SaveFormat>(props.format || "pysheets");
  const ok = fmt === "pysheets" || fmt === "xlsx" || nTabs <= 1;
  return (
    <Shell
      title="Save as"
      sub="Saved in Documents/PySheets"
      wide
      footer={
        <>
          <div className="tb-flex" />
          <button className="btn ghost" onClick={closeDialog}>
            Cancel
          </button>
          <button
            className="btn primary"
            disabled={!ok}
            onClick={() => {
              if (!ok) return toast("Choose Excel or PySheets to keep every tab", "error");
              closeDialog();
              saveTo(null, fmt, { announce: true });
            }}
          >
            Save {formatLabel(fmt)}
          </button>
        </>
      }
    >
      <div className="format-grid">
        {SAVE_TYPES.map((t) => {
          const Icon = ICONS[t.fmt];
          return (
            <button key={t.fmt} className={`format-card ${fmt === t.fmt ? "on" : ""}`} onClick={() => setFmt(t.fmt)}>
              <Icon size={22} />
              <div>
                <b>{t.label}</b>
                <span>{t.desc}</span>
              </div>
            </button>
          );
        })}
      </div>
      {!ok && <div className="note err">{formatLabel(fmt)} holds a single tab and this workbook has {nTabs}. Choose Excel or PySheets to keep every tab.</div>}
    </Shell>
  );
}
