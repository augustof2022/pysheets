import { DESKTOP, rpc } from "./api";
import { invalidate } from "./actions";
import { call, openDialog, query, toast, useApp } from "./store";

export async function newWorkbook() {
  const info = useApp.getState().info;
  if (info?.dirty && !window.confirm("Discard unsaved changes and start a new spreadsheet?")) return;
  await call("workbook.new");
  useApp.setState({ perSheet: {} });
  invalidate();
}

export async function openFile() {
  if (DESKTOP) {
    const res = await query<{ paths?: string[] }>("dialog.open", { multiple: true });
    const paths = res?.paths || [];
    if (!paths.length) return;
    if (paths.length === 1 && paths[0].toLowerCase().endsWith(".pysheets")) {
      const info = useApp.getState().info;
      const hasWork = !!info && (!!info.path || info.dirty || info.sheets.some((s) => s.nrows > 0 && s.columns.some((c) => c.name)));
      if (hasWork) {
        // keep both: add its tabs here (usable in formulas), or replace the current workbook
        openDialog("link", { path: paths[0], offerOpen: true });
        return;
      }
      await call("workbook.open", { path: paths[0] }, { label: "Opening", success: "Workbook opened" });
      useApp.setState({ perSheet: {} });
      invalidate();
      return;
    }
    const info = useApp.getState().info;
    const unsaved = !!info && (info.dirty || (!info.path && info.sheets.some((s) => s.nrows > 0 && s.columns.some((c) => c.name))));
    // a single spreadsheet picked with Open becomes the workbook, unless that would drop unsaved work
    openDialog("import", { paths, open: paths.length === 1 && !unsaved });
    return;
  }
  openDialog("import");
}

/** File types File > Save can write back in place (anything else is saved via Save As). */
export const SAVE_TYPES = [
  { fmt: "pysheets", ext: "pysheets", label: "PySheets workbook", desc: "Everything: formulas, formats, scripts, every tab" },
  { fmt: "xlsx", ext: "xlsx", label: "Excel workbook", desc: "Every tab, values and number formats" },
  { fmt: "csv", ext: "csv", label: "CSV (comma-separated)", desc: "One tab, plain values" },
  { fmt: "tsv", ext: "tsv", label: "TSV (tab-separated)", desc: "One tab, plain values" },
  { fmt: "parquet", ext: "parquet", label: "Parquet", desc: "One tab, compressed columnar" },
  { fmt: "json", ext: "json", label: "JSON", desc: "One tab, array of row objects" },
] as const;
export type SaveFormat = (typeof SAVE_TYPES)[number]["fmt"];

const isSaveFormat = (f: string | null | undefined): f is SaveFormat => !!f && SAVE_TYPES.some((t) => t.fmt === f);
export const formatLabel = (f: string) => SAVE_TYPES.find((t) => t.fmt === f)?.label ?? f.toUpperCase();
const baseName = (path: string) => path.split(/[\\/]/).pop() || path;
const dirName = (path: string) => path.replace(/[\\/][^\\/]*$/, "");

// files whose format the user agreed to keep this session (asked once per file, like Excel's prompt)
const keptFormat = new Set<string>();

export async function saveWorkbook() {
  const info = useApp.getState().info;
  if (!info?.path) return saveWorkbookAs();
  const fmt = info.format;
  if (!isSaveFormat(fmt)) {
    // e.g. .xls / .xlsm / .txt: can't be written back, so pick a place (Excel in the same folder)
    toast(`PySheets can't write .${fmt} files — choose where to save a copy`, "info");
    return saveWorkbookAs(/^xl/.test(fmt || "") ? "xlsx" : undefined);
  }
  if (fmt !== "pysheets" && !keptFormat.has(info.path)) {
    openDialog("keepformat", { path: info.path, format: fmt });
    return;
  }
  await saveTo(info.path, fmt);
}

/** Write the workbook to `path` in `fmt` (after any format question has been answered). */
export async function saveTo(path: string | null, fmt: SaveFormat, opts: { announce?: boolean } = {}) {
  if (path && fmt !== "pysheets") keptFormat.add(path);
  const args: Record<string, unknown> = { format: fmt };
  if (path) args.path = path;
  const r = await call<{ path: string }>("workbook.save", args, { label: "Saving", success: opts.announce ? undefined : "Saved" });
  if (r?.path && opts.announce) {
    const show = { label: "Show in folder", run: () => revealPath(r.path) };
    if (fmt === "pysheets") toast(`Saved to ${r.path}`, "success", show, 6000);
    else toast(`Saved as ${formatLabel(fmt)}: ${baseName(r.path)}. Formulas are stored as their values; save a PySheets copy to keep them.`, "success", show, 7000);
  }
  if (r?.path && fmt !== "pysheets") keptFormat.add(r.path);
  return r;
}

/**
 * Save As offers every format Save can write; it starts in the open file's format and folder.
 * New workbooks are saved in Documents\PySheets (the save dialog starts there).
 */
export async function saveWorkbookAs(prefer?: SaveFormat) {
  const info = useApp.getState().info;
  const current: SaveFormat = prefer ?? (isSaveFormat(info?.format) ? info!.format as SaveFormat : "pysheets");
  if (!DESKTOP) {
    // browser mode: no native dialog — pick the format here, the server saves into Documents/PySheets
    openDialog("saveas", { format: current });
    return;
  }
  const first = SAVE_TYPES.find((t) => t.fmt === current)!;
  const ordered = [first, ...SAVE_TYPES.filter((t) => t !== first)];
  const name = `${(info?.title || "Untitled spreadsheet").replace(/[\\/:*?"<>|]+/g, "_")}.${first.ext}`;
  const args: Record<string, unknown> = { name, types: ordered.map((t) => `${t.label} (*.${t.ext})`) };
  if (info?.path) args.directory = dirName(info.path);
  const res = await query<{ path?: string | null }>("dialog.save", args);
  if (!res?.path) return;
  let path = res.path;
  const ext = (path.match(/\.([^.\\/]+)$/)?.[1] || "").toLowerCase();
  let fmt = SAVE_TYPES.find((t) => t.ext === ext)?.fmt;
  if (!fmt) {
    // no (or an unknown) extension typed: use the format the dialog started with
    path += `.${first.ext}`;
    fmt = first.fmt;
  }
  const nTabs = info?.sheets.length ?? 1;
  if (fmt !== "pysheets" && fmt !== "xlsx" && nTabs > 1) {
    toast(`${formatLabel(fmt)} holds a single tab — this workbook has ${nTabs}. Choose Excel or PySheets to keep every tab.`, "error");
    return;
  }
  await saveTo(path, fmt, { announce: true });
}

export function revealPath(path?: string) {
  rpc("paths.reveal", path ? { path } : {}).catch((e) => toast(e instanceof Error ? e.message : String(e), "error"));
}

export function openPySheetsFolder() {
  revealPath();
}

export function triggerDownload(url: string) {
  const a = document.createElement("a");
  a.href = url;
  a.download = "";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

export function exportDialog() {
  openDialog("export");
}
