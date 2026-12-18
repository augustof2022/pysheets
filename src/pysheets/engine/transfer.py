"""Send tabs to another file on this computer, and pull data in from one.

**Send** writes tabs of this workbook (or only the rows their filters show) into a file that is
not open here:

* a ``.pysheets`` workbook or an Excel workbook (``.xlsx`` / ``.xlsm``) gets them as **new tabs**,
  or replaces the tabs that have the same name, so opening that file shows them;
* a CSV / TSV / Parquet / JSON file holds a single table, so the rows are **added at the end**
  (columns matched by header, new ones added at the right) or **replace** what it holds.

Values are sent, not formulas (another file can't follow references to this workbook).

**Pull** reads another file, anything Import reads, into a scratch workbook and runs the
Query tabs engine (:mod:`.query`) on it: choose the tab(s), the columns and conditions per
column, and the matching rows become a tab here.  The tab remembers the file and the settings,
so Refresh pulls again (columns you add to it yourself are kept, as with linked files).

The files used last are remembered per computer (``recent_files.json`` next to the Google
login), so the dialogs can offer them again.
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import duckdb

from ..connectors.google import clean_header
from ..formula.compiler import S, duck_to_typ, txt
from . import query as QY
from .io import (
    EXCEL_MAX_ROWS,
    Progress,
    _last_used_row,
    _select_for_export,
    _sniff,
    _xl_name,
    detect_kind,
    import_file,
    list_db_tables,
    lit,
    open_workbook,
    save_workbook,
)
from .model import Column, Sheet
from .workbook import EngineError, Workbook, merge_duck, norm_duck, q

BOOK_EXT = {".pysheets": "pysheets", ".xlsx": "xlsx", ".xlsm": "xlsx"}
TABLE_EXT = {
    ".csv": "csv",
    ".txt": "csv",
    ".psv": "csv",
    ".tsv": "tsv",
    ".tab": "tsv",
    ".parquet": "parquet",
    ".pq": "parquet",
    ".json": "json",
    ".ndjson": "ndjson",
    ".jsonl": "ndjson",
}
BOOK_MODES = ("new", "replace")  # add as new tabs / replace the tabs with the same name
TABLE_MODES = ("append", "replace")  # add rows at the end / replace the file's contents
PULL_LABEL = "Pull from file"


def _base(path: str) -> str:
    return os.path.basename(path)


def _stem(path: str) -> str:
    return os.path.splitext(_base(path))[0] or "Data"


def _db_error(path: str, e: Exception) -> EngineError:
    return EngineError(f"Could not read {_base(path)}: {str(e).splitlines()[0][:300]}")


# ===================================================================== send


def send_format(path: str) -> tuple[str, str]:
    """(format, kind) for a destination file; kind is "book" (holds tabs) or "table" (one table)."""
    ext = os.path.splitext(path)[1].lower()
    if ext in BOOK_EXT:
        return BOOK_EXT[ext], "book"
    if ext in TABLE_EXT:
        return TABLE_EXT[ext], "table"
    if ext in (".xls", ".xlsb", ".ods"):
        raise EngineError(
            f"PySheets can't write {ext} files. Save that file as Excel (.xlsx) first, or choose another file."
        )
    raise EngineError(
        f"PySheets can't send data to {ext or 'that kind of'} files. "
        "Choose a .pysheets, .xlsx, .csv, .tsv, .parquet or .json file."
    )


def _native_tabs(path: str) -> list[str]:
    con = duckdb.connect(path, read_only=True)
    try:
        row = con.execute("SELECT v FROM __pysheets_meta WHERE k = 'workbook'").fetchone()
    except duckdb.Error as e:
        raise _db_error(path, e) from None
    finally:
        con.close()
    meta = json.loads(row[0]) if row else {}
    return [s.get("name") for s in meta.get("sheets", [])]


def _excel_tabs(path: str) -> list[str]:
    from python_calamine import CalamineWorkbook

    try:
        return list(CalamineWorkbook.from_path(path).sheet_names)
    except Exception as e:  # noqa: BLE001 - calamine raises its own error types
        raise _db_error(path, e) from None


def _reader(path: str, fmt: str, delim: str | None = None, header: bool | None = None) -> str:
    if fmt in ("csv", "tsv"):
        args = [lit(path), "all_varchar=true"]
        if delim:
            args.append(f"delim={lit(delim)}")
        if header is not None:
            args.append(f"header={'true' if header else 'false'}")
        return f"read_csv({', '.join(args)})"
    if fmt == "parquet":
        return f"read_parquet({lit(path)})"
    return f"read_json_auto({lit(path)})"


def _table_head(path: str, fmt: str) -> dict:
    """Header (and CSV dialect) of a one-table file."""
    if not os.path.getsize(path):
        return {"columns": [], "header": True, "empty": True}
    con = duckdb.connect()
    try:
        out: dict = {"header": True}
        if fmt in ("csv", "tsv"):
            sn = _sniff(con, path)
            out["delimiter"] = sn.get("delimiter") or ("\t" if fmt == "tsv" else ",")
            out["header"] = sn.get("header", True)
            rel = _reader(path, fmt, out["delimiter"], out["header"])
        else:
            rel = _reader(path, fmt)
        cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {rel}").fetchall()]
        out["columns"] = cols if out["header"] else []
        out["ncols"] = len(cols)
        return out
    except duckdb.Error as e:
        raise _db_error(path, e) from None
    finally:
        con.close()


def send_info(path: str) -> dict:
    """What a destination file holds, so the dialog can offer the right choices."""
    path = os.path.abspath(path)
    fmt, kind = send_format(path)
    exists = os.path.isfile(path)
    out: dict[str, Any] = {"path": path, "book": _base(path), "format": fmt, "kind": kind, "exists": exists}
    if kind == "book":
        out["tabs"] = (_native_tabs(path) if fmt == "pysheets" else _excel_tabs(path)) if exists else []
    else:
        out.update(_table_head(path, fmt) if exists else {"columns": [], "header": True, "empty": True})
    return out


@dataclass
class _Part:
    """One tab to send, read out of the workbook while it is locked."""

    src: Sheet  # a copy of the tab's settings
    name: str
    names: list[str]  # header written to the file (blank headers become column letters)
    cols: list[Column]
    tbl: Any  # Arrow table of the values (columns named by ``names``); None for an empty tab
    rows: int
    whole: bool  # every row (not only the ones a filter shows)
    grid: Any = None  # for .pysheets files: the tab's whole table (``__rid`` + column ids)


def _parts(wb: Workbook, sheet_ids: list[str], visible: bool, native: bool) -> list[_Part]:
    out = []
    with wb.lock:
        wanted = set(sheet_ids)
        for sid in wanted:
            wb.sheet(sid)  # raises for an unknown tab
        for sh in [s for s in wb.sheets if s.id in wanted]:
            filtered = visible and sh.view_table is not None
            src = Sheet.from_meta(copy.deepcopy(sh.to_meta()))
            sql, names, cols = _select_for_export(wb, sh, filtered)
            wb.flush()  # DuckDB 2: finish the counts above before a new query
            tbl = wb.con.sql(sql).to_arrow_table() if names else None
            rows = tbl.num_rows if tbl is not None else 0
            grid = None
            if native:
                if filtered:
                    last = _last_used_row(wb, sh, len(sh.columns))
                    sel = "".join(f", t.{q(c.id)}" for c in sh.columns)
                    wb.flush()
                    grid = wb.con.sql(
                        f"SELECT (row_number() OVER (ORDER BY t.__rid) - 1) AS __rid{sel} FROM {q(sh.table)} t "
                        f"WHERE t.__rid IN (SELECT rid FROM {q(sh.view_table)}) AND t.__rid < {last} "
                        "ORDER BY t.__rid"
                    ).to_arrow_table()
                else:
                    grid = wb.con.sql(f"SELECT * FROM {q(sh.table)} ORDER BY __rid").to_arrow_table()
            out.append(_Part(src, sh.name, names, cols, tbl, rows, not filtered, grid))
    return out


def send(
    wb: Workbook,
    path: str,
    sheet_ids: list[str],
    *,
    visible_only: bool = False,
    mode: str | None = None,
    name: str | None = None,
) -> dict:
    """Send tabs to ``path`` (see the module docstring).

    ``mode``: for workbooks ``"new"`` (default: new tabs, renamed "Sales (2)" when the name is
    taken) or ``"replace"`` (tabs with the same name are replaced); for one-table files
    ``"append"`` (default) or ``"replace"``.  ``name`` renames a single tab in the file.
    ``visible_only`` sends only the rows the filters show (on tabs that have a filter).
    """
    path = os.path.abspath(path)
    fmt, kind = send_format(path)
    if not sheet_ids:
        raise EngineError("Choose at least one tab to send")
    modes = BOOK_MODES if kind == "book" else TABLE_MODES
    mode = mode or modes[0]
    if mode not in modes:
        raise EngineError(f"Unknown send mode '{mode}'")
    if kind == "table" and len(set(sheet_ids)) > 1:
        raise EngineError(
            f"A {fmt.upper()} file holds a single table: send one tab at a time, "
            "or choose a .pysheets or Excel file to send several tabs"
        )
    if os.path.isdir(path):
        raise EngineError(f"{path} is a folder: choose a file")
    if wb.path and _same(path, wb.path):
        raise EngineError(
            "That is the file open in this window. Choose another file, or use Duplicate / Copy to new tab here."
        )
    parts = _parts(wb, sheet_ids, visible_only, native=fmt == "pysheets")
    if name and name.strip() and len(parts) == 1:
        parts[0].name = name.strip()
    root, ext = os.path.splitext(path)
    tmp = f"{root}.pysheets-tmp{ext}"
    with Progress(wb, f"Sending to {_base(path)}") as prog:
        try:
            if fmt == "pysheets":
                res = _send_native(path, parts, mode)
            elif fmt == "xlsx":
                res = _send_xlsx(path, tmp, parts, mode, prog, keep_vba=ext.lower() == ".xlsm")
            else:
                res = _send_table(path, tmp, fmt, parts[0], mode)
        except PermissionError:
            raise EngineError(
                f"{_base(path)} is open in another program or read-only. Close it there and send again."
            ) from None
        finally:
            for p in (tmp, path + ".tmp", path + ".tmp.wal"):
                if os.path.exists(p):
                    try:
                        os.remove(p)
                    except OSError:
                        pass
    res.update(path=path, book=_base(path), format=fmt, kind=kind, mode=mode)
    remember("send", {"path": path, "book": _base(path), "format": fmt, "kind": kind, "mode": mode})
    return res


# ------------------------------------------------------------- .pysheets


def _send_native(path: str, parts: list[_Part], mode: str) -> dict:
    """Open the other workbook in a scratch engine, add (or replace) the tabs, save it back."""
    target = Workbook()
    added, replaced = [], []
    try:
        if os.path.exists(path):
            try:
                open_workbook(target, path)
            except duckdb.Error as e:
                raise _db_error(path, e) from None
        # formulas there that use these tabs are recalculated, unless they may call Python
        # functions that are off until the workbook's scripts are enabled
        can_recalc = target.scripting.trusted
        tables = {s.table for s in target.sheets}
        for p in parts:
            src = p.src
            existing = target.get_sheet(p.name) if mode == "replace" else None
            sid = existing.id if existing is not None else target._new_sheet_id()
            table = existing.table if existing is not None else f"t_{sid}"
            while existing is None and table in tables:
                table = f"t_{sid}_{uuid.uuid4().hex[:6]}"
            tables.add(table)
            sh = Sheet(
                id=sid,
                name=existing.name if existing is not None else target._unique_name(p.name),
                table=table,
                columns=[
                    Column(id=c.id, name=c.name, duck=c.duck, width=c.width, fmt=c.fmt) for c in src.columns
                ],
                next_col=src.next_col,
                frozen_rows=src.frozen_rows,
                frozen_cols=src.frozen_cols,
                row_height=src.row_height,
                tab_color=src.tab_color,
                styles=copy.deepcopy(src.styles) if p.whole else [],
                merges=copy.deepcopy(src.merges) if p.whole else [],
            )
            reg = f"__send_{uuid.uuid4().hex[:8]}"
            with target.lock:
                target.register(reg, p.grid)
                try:
                    if existing is not None:
                        target._drop_view(existing)
                        target.con.execute(f"DROP TABLE IF EXISTS {q(table)}")
                    target.con.execute(f"CREATE TABLE {q(table)} AS SELECT * FROM {reg} ORDER BY __rid")
                finally:
                    target.unregister(reg)
                sh.nrows = target.con.execute(f"SELECT count(*) FROM {q(table)}").fetchone()[0]
                if existing is not None:
                    for fid in [f.id for f in target.formulas.values() if f.sheet_id == sid]:
                        del target.formulas[fid]
                    target.sheets[target.sheets.index(existing)] = sh
                    replaced.append(sh.name)
                else:
                    target.sheets.append(sh)
                    added.append(sh.name)
                target._touch(sh)  # also refreshes pivot tables built on this tab
                if can_recalc and target.formulas:
                    target._recalc_sheet(sh)
        save_workbook(target, path)
    finally:
        _dispose(target)
    return {
        "tabs": added + replaced,
        "added": added,
        "replaced": replaced,
        "rows": sum(p.rows for p in parts),
    }


# ------------------------------------------------------------------ Excel


def _xl_value(v, illegal):
    if v is None:
        return None
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, str):
        return illegal.sub("", v)[:32767]
    if isinstance(v, datetime) and v.tzinfo is not None:
        return v.replace(tzinfo=None)
    if isinstance(v, (list, dict, tuple)):
        return json.dumps(v, default=str)[:32767]
    return v


def _send_xlsx(path: str, tmp: str, parts: list[_Part], mode: str, prog: Progress, keep_vba: bool) -> dict:
    """Add worksheets to an Excel workbook (openpyxl keeps its other sheets, formulas and formatting)."""
    from openpyxl import Workbook as XlBook
    from openpyxl import load_workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    exists = os.path.exists(path)
    try:
        book = load_workbook(path, keep_vba=keep_vba) if exists else XlBook()
    except Exception as e:  # noqa: BLE001 - zip / XML errors from a damaged or foreign file
        raise EngineError(f"Could not open {_base(path)} as an Excel workbook: {e}") from None
    if not exists:
        book.remove(book.active)
    used = {n.lower() for n in book.sheetnames}
    bold = Font(bold=True)
    limit = EXCEL_MAX_ROWS - 1
    total = sum(p.rows for p in parts) or 1
    done = 0
    titles, replaced = [], []
    for p in parts:
        index = None
        if mode == "replace":
            want = _xl_name(p.name, set()).lower()
            hit = next((n for n in book.sheetnames if n.lower() == want), None)
            if hit is not None:
                index = book.sheetnames.index(hit)
                book.remove(book[hit])
                used.discard(hit.lower())
        header = any((c.name or "").strip() for c in p.cols)
        fmts = [c.fmt for c in p.cols]
        nparts = max(1, math.ceil(p.rows / limit))
        batches = p.tbl.to_batches(max_chunksize=20_000) if p.tbl is not None else []
        pending: list = []  # rows read from Arrow but not written yet (a part ended mid-batch)
        it = iter(batches)
        for k in range(nparts):
            title = _xl_name(p.name if k == 0 else f"{p.name} ({k + 1})", used)
            ws = book.create_sheet(title, None if index is None else index + k)
            titles.append(title)
            if index is not None and k == 0:
                replaced.append(title)
            r = 1
            if header:
                ws.append([_xl_value(n, ILLEGAL_CHARACTERS_RE) for n in p.names])
                for cell in ws[1]:
                    cell.font = bold
                    cell.data_type = "s"
                r = 2
            for j, c in enumerate(p.cols):
                ws.column_dimensions[get_column_letter(j + 1)].width = max(6.0, c.width / 7.2)
            written = 0
            while written < limit:
                if not pending:
                    batch = next(it, None)
                    if batch is None:
                        break
                    pending = list(zip(*(col.to_pylist() for col in batch.columns), strict=True))
                take = pending[: limit - written]
                pending = pending[len(take) :]
                for row in take:
                    vals = [_xl_value(v, ILLEGAL_CHARACTERS_RE) for v in row]
                    ws.append(vals)
                    for j, v in enumerate(vals):
                        if fmts[j] and v is not None and not isinstance(v, str):
                            ws.cell(row=r, column=j + 1).number_format = fmts[j]
                        elif isinstance(v, str) and v.startswith("="):
                            ws.cell(row=r, column=j + 1).data_type = "s"  # text, not a formula
                    r += 1
                written += len(take)
                done += len(take)
                prog.update(done, total)
            # a coordinate, not ws.cell(): creating a cell first would push appended rows down
            fr = max(p.src.frozen_rows, 1) if header else p.src.frozen_rows
            if fr or p.src.frozen_cols:
                ws.freeze_panes = f"{get_column_letter(p.src.frozen_cols + 1)}{fr + 1}"
    book.save(tmp)
    os.replace(tmp, path)
    return {
        "tabs": titles,
        "added": [t for t in titles if t not in replaced],
        "replaced": replaced,
        "rows": done,
    }


# ------------------------------------------------- CSV / TSV / Parquet / JSON


def _map_names(ours: list[str], theirs: list[str], by_header: bool) -> list[str]:
    """The file's column for each of our columns (by header, or by position without one);
    a column the file lacks keeps our name (made unique) and is added at the right."""
    by_key: dict[str, str] = {}
    for t in theirs:
        by_key.setdefault(clean_header(t), t)
    taken = {t.lower() for t in theirs}
    used: set[str] = set()
    out: list[str] = []
    for i, n in enumerate(ours):
        match = by_key.get(clean_header(n)) if by_header else (theirs[i] if i < len(theirs) else None)
        if match is not None and match not in used:
            used.add(match)
            out.append(match)
            continue
        base = n if by_header else f"column{i}"
        name, k = base, 2
        while name.lower() in taken:
            name = f"{base}_{k}"
            k += 1
        taken.add(name.lower())
        out.append(name)
    return out


def _send_table(path: str, tmp: str, fmt: str, part: _Part, mode: str) -> dict:
    if part.tbl is None:
        raise EngineError(f"“{part.name}” is empty: there is nothing to send")
    exists = os.path.isfile(path) and os.path.getsize(path) > 0
    con = duckdb.connect()
    added: list[str] = []
    try:
        con.register("__ours", part.tbl)
        delim = "\t" if fmt == "tsv" else ","
        header = True
        if exists and fmt in ("csv", "tsv"):
            sn = _sniff(con, path)
            delim = sn.get("delimiter") or delim
            header = sn.get("header", True)
        if mode == "append" and exists:
            try:
                con.execute(f"CREATE TABLE ex AS SELECT * FROM {_reader(path, fmt, delim, header)}")
            except duckdb.Error as e:
                hint = (
                    ". If it isn't UTF-8 text, use Replace or save it as CSV UTF-8 first"
                    if fmt != "parquet"
                    else ""
                )
                raise EngineError(
                    f"Could not read {_base(path)}: {str(e).splitlines()[0][:200]}{hint}"
                ) from None
            theirs = {r[0]: str(r[1]) for r in con.execute("DESCRIBE ex").fetchall()}
            ours = {r[0]: str(r[1]) for r in con.execute("DESCRIBE __ours").fetchall()}
            text = fmt in ("csv", "tsv")
            mapped = _map_names(part.names, list(theirs), by_header=header or not text)
            sel = []
            for n, m in zip(part.names, mapped, strict=True):
                if m not in theirs:
                    con.execute(f"ALTER TABLE ex ADD COLUMN {q(m)} {'VARCHAR' if text else ours[n]}")
                    added.append(m)
                elif not text and theirs[m].upper() != ours[n].upper():
                    # widen the file's column only when our values wouldn't fit in it
                    t = theirs[m].upper()
                    want = merge_duck(norm_duck(t), norm_duck(ours[n]))
                    if (
                        (want == "VARCHAR" and t != "VARCHAR")
                        or (want == "DOUBLE" and norm_duck(t) == "BIGINT")
                        or (want == "TIMESTAMP" and t == "DATE")
                    ):
                        con.execute(f"ALTER TABLE ex ALTER COLUMN {q(m)} TYPE {want}")
                # in a text file, numbers read as they look (5, not 5.0), like the rows already there
                sel.append(f"{txt(S(q(n), duck_to_typ(ours[n]))) if text else q(n)} AS {q(m)}")
            try:
                con.execute(f"INSERT INTO ex BY NAME SELECT {', '.join(sel)} FROM __ours")
            except duckdb.Error as e:
                raise EngineError(
                    f"Could not add the rows to {_base(path)}: {str(e).splitlines()[0][:200]}"
                ) from None
            body = "SELECT * FROM ex ORDER BY rowid"
        else:
            mode = "replace" if exists else mode
            body = "SELECT * FROM __ours"
        if fmt in ("csv", "tsv"):
            opts = f"FORMAT CSV, HEADER {'true' if header else 'false'}, DELIMITER {lit(delim)}"
        elif fmt == "parquet":
            opts = "FORMAT PARQUET, COMPRESSION ZSTD"
        elif fmt == "json":
            opts = "FORMAT JSON, ARRAY true"
        else:
            opts = "FORMAT JSON"
        con.execute(f"COPY ({body}) TO {lit(tmp)} ({opts})")
    finally:
        con.close()
    os.replace(tmp, path)
    return {"tabs": [], "rows": part.rows, "added_columns": added, "appended": mode == "append" and exists}


# ============================================================ recent files

_RECENT_LOCK = threading.Lock()
RECENT_MAX = 10


def _recent_path():
    from ..connectors.google import app_data_dir

    return app_data_dir() / "recent_files.json"


def _read_recent() -> dict:
    try:
        data = json.loads(_recent_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_recent(data: dict):
    p = _recent_path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def _same(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def recent(kind: str) -> list[dict]:
    """Files used last for ``kind`` ("send" or "pull"), most recent first, that still exist."""
    with _RECENT_LOCK:
        items = _read_recent().get(kind) or []
    return [e for e in items if isinstance(e, dict) and e.get("path") and os.path.isfile(e["path"])]


def remember(kind: str, entry: dict):
    entry = dict(entry, when=datetime.now().isoformat(timespec="seconds"))
    try:
        with _RECENT_LOCK:
            data = _read_recent()
            items = [
                e
                for e in data.get(kind) or []
                if isinstance(e, dict) and not _same(e.get("path", ""), entry["path"])
            ]
            data[kind] = [entry, *items][:RECENT_MAX]
            _write_recent(data)
    except OSError:
        pass  # remembering is a convenience, never a reason to fail


def forget(kind: str, path: str) -> list[dict]:
    with _RECENT_LOCK:
        data = _read_recent()
        data[kind] = [
            e for e in data.get(kind) or [] if isinstance(e, dict) and not _same(e.get("path", ""), path)
        ]
        try:
            _write_recent(data)
        except OSError:
            pass
    return recent(kind)


# ===================================================================== pull


@dataclass
class _Stage:
    """Another file's tabs, read into a scratch workbook so the query engine can run on them."""

    path: str
    stamp: tuple
    header: bool | None
    kind: str
    book: Workbook
    tabs: dict[str, str] = field(default_factory=dict)  # tab name in the file -> scratch sheet id
    all_loaded: bool = False
    used: float = 0.0


_STAGES_LOCK = threading.Lock()
MAX_STAGES = 2  # files kept read in per window (the pull dialog asks about the same file a lot)


def _stamp(path: str) -> tuple:
    st = os.stat(path)
    return (st.st_mtime, st.st_size)


def _dispose(book: Workbook):
    with book.lock:
        book.close()
    shutil.rmtree(book._tmpdir, ignore_errors=True)


def pull_tabs(path: str) -> dict:
    """The tabs (or tables) of a file, without reading their data."""
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        raise EngineError(f"File not found: {path}")
    kind = detect_kind(path)
    if kind == "excel":
        tabs = _excel_tabs(path)
    elif kind == "native":
        tabs = _native_tabs(path)
    elif kind in ("sqlite", "duckdb"):
        try:
            tabs = list_db_tables(path, kind)
        except (duckdb.Error, OSError) as e:
            raise _db_error(path, e) from None
    else:
        tabs = [_stem(path)]
    return {
        "path": path,
        "book": _base(path),
        "kind": kind,
        "tabs": tabs,
        "header_option": kind in ("csv", "excel"),
    }


def _stage(wb: Workbook, path: str, tabs: list[str], header: bool | None, cache: bool = True):
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        raise EngineError(f"File not found: {path}")
    tabs = [t for t in dict.fromkeys(tabs or []) if t]
    if not tabs:
        raise EngineError("Choose a tab to pull from")
    stamp = _stamp(path)
    stale = []
    with _STAGES_LOCK:
        stages: dict[str, _Stage] = wb._pull_stages
        st = stages.get(path) if cache else None
        if st is not None and (st.stamp != stamp or st.header != header):
            stale.append(stages.pop(path))
            st = None
        if st is None:
            st = _Stage(path, stamp, header, detect_kind(path), Workbook())
            if cache:
                stages[path] = st
                while len(stages) > MAX_STAGES:
                    old = min((s for s in stages.values() if s is not st), key=lambda s: s.used)
                    stale.append(stages.pop(old.path))
        st.used = time.time()
    for s in stale:
        _dispose(s.book)
    with st.book.lock:
        missing = [t for t in tabs if t not in st.tabs]
        if missing:
            with Progress(wb, f"Reading {_base(path)}"):
                _load(st, missing)
        absent = [t for t in tabs if t not in st.tabs]
        if absent:
            raise EngineError(f"Tab '{absent[0]}' is not in {_base(path)}")
        ids = [st.tabs[t] for t in tabs]
    return st, ids


def _load(st: _Stage, tabs: list[str]):
    """Read ``tabs`` of the file into the stage's scratch workbook."""
    book = st.book
    try:
        if st.kind == "native":
            if not st.all_loaded:
                open_workbook(book, st.path)
                st.tabs = {s.name: s.id for s in book.sheets}
                st.all_loaded = True
            return
        if st.kind == "excel":
            known = set(_excel_tabs(st.path))
            tabs = [t for t in tabs if t in known]
            if not tabs:
                return
            opts: dict[str, Any] = {"sheets": tabs}
        elif st.kind in ("sqlite", "duckdb"):
            known = set(list_db_tables(st.path, st.kind))
            tabs = [t for t in tabs if t in known]
            if not tabs:
                return
            opts = {"tables": tabs}
        else:
            if _stem(st.path) not in tabs:
                return
            tabs = [_stem(st.path)]
            opts = {}
        if st.header is not None and st.kind in ("csv", "excel"):
            opts["header"] = st.header
        res = import_file(book, st.path, opts)
    except EngineError:
        raise
    except (duckdb.Error, OSError, ValueError) as e:
        raise _db_error(st.path, e) from None
    for t, sid in zip(tabs, res.get("sheets") or [], strict=False):
        st.tabs[t] = sid
    for e in book.undo_stack:
        book._drop_entry(e)
    book.undo_stack.clear()


def pull_close(wb: Workbook, path: str | None = None):
    """Forget the scratch copy of a file (all of them without ``path``): the dialog closed."""
    with _STAGES_LOCK:
        stages: dict[str, _Stage] = wb._pull_stages
        keys = [k for k in stages if path is None or _same(k, path)]
        gone = [stages.pop(k) for k in keys]
    for st in gone:
        _dispose(st.book)
    return {"closed": len(gone)}


def _qspec(book: Workbook, spec: dict | None, ids: list[str]) -> dict:
    """The Query tabs settings for the staged tabs (all their columns when none are chosen)."""
    spec = spec or {}
    out = {k: copy.deepcopy(spec[k]) for k in QY.SPEC_KEYS if k in spec and k != "sources"}
    out["sources"] = list(ids)
    if not out.get("columns"):
        out["columns"] = [f["key"] for f in QY.fields_info(book, ids)["fields"] if not f["source"]]
    return out


def pull_fields(wb: Workbook, path: str, tabs: list[str], header: bool | None = None) -> dict:
    st, ids = _stage(wb, path, tabs, header)
    with st.book.lock:
        return QY.fields_info(st.book, ids)


def pull_values(
    wb: Workbook,
    path: str,
    tabs: list[str],
    key: str,
    search: str = "",
    limit: int = 500,
    header: bool | None = None,
) -> dict:
    st, ids = _stage(wb, path, tabs, header)
    with st.book.lock:
        return QY.values(st.book, ids, key, search, limit)


def pull_preview(
    wb: Workbook, path: str, tabs: list[str], spec: dict | None, limit: int = 50, header: bool | None = None
) -> dict:
    st, ids = _stage(wb, path, tabs, header)
    with st.book.lock:
        return QY.preview(st.book, _qspec(st.book, spec, ids), limit)


def _result(st: _Stage, spec: dict | None, ids: list[str]):
    """Plan and Arrow table of the query on the staged tabs."""
    with st.book.lock:
        qspec = _qspec(st.book, spec, ids)
        try:
            plan = QY._plan(st.book, qspec)
        except EngineError as e:
            raise EngineError(f"{_base(st.path)}: {e}") from None
        try:
            st.book.flush()
            tbl = st.book.con.sql(plan.sql).to_arrow_table()
        except duckdb.Error as e:
            raise QY._db_error(e) from None
    return plan, tbl, qspec


def _default_name(st: _Stage, tabs: list[str]) -> str:
    if st.kind in ("csv", "parquet", "json") or len(tabs) != 1 or re.fullmatch(r"(?i)sheet\s*\d*", tabs[0]):
        return _stem(st.path)
    return tabs[0]


def pull_run(
    wb: Workbook,
    path: str,
    tabs: list[str],
    spec: dict | None = None,
    dest: dict | None = None,
    *,
    header: bool | None = None,
    linked: bool = True,
) -> dict:
    """Pull the chosen columns and matching rows of ``tabs`` into this workbook.

    ``dest`` as in :func:`.query.run`: a new tab (default), an existing tab whose data is
    replaced, or an existing tab the rows are added to.  With ``linked`` (new / replaced tabs)
    the tab remembers the file and settings: Refresh pulls again, and PySheets offers it when
    the file changes.
    """
    dest = dest or {"kind": "new"}
    kind = dest.get("kind", "new")
    if kind not in ("new", "replace", "append"):
        raise EngineError(f"Unknown destination '{kind}'")
    st, ids = _stage(wb, path, tabs, header)
    with Progress(wb, f"Pulling from {_base(st.path)}"):
        plan, tbl, qspec = _result(st, spec, ids)
        link = None
        if linked and kind != "append":
            link = {
                "kind": "pull",
                "path": st.path,
                "book": _base(st.path),
                "tabs": list(tabs),
                "tab": tabs[0] if len(tabs) == 1 else None,
                "header": header,
                "spec": {k: v for k, v in QY.stored_spec(qspec).items() if k != "sources"},
                "mtime": st.stamp[0],
                "refreshed_at": datetime.now().isoformat(timespec="seconds"),
            }
        target = wb.sheet(dest["sheet"]) if kind == "replace" else None
        if link is not None and target is not None and (target.link or {}).get("kind") == "pull":
            sh, n = target, _update_pulled(wb, target, plan.labels, tbl, link)
        else:
            sh, n = _write(
                wb, plan, tbl, dest, (dest.get("name") or "").strip() or _default_name(st, tabs), link
            )
    remember("pull", {"path": st.path, "book": _base(st.path), "tabs": list(tabs)})
    return {"sheet": sh.id, "name": sh.name, "rows": n, "cols": len(plan.out), "linked": link is not None}


def _write(wb: Workbook, plan, tbl, dest: dict, name: str, link: dict | None) -> tuple[Sheet, int]:
    kind = dest.get("kind", "new")
    raw = f"__pull_{uuid.uuid4().hex[:8]}"
    reg = f"{raw}_arrow"
    with wb.lock:
        wb._pending = None
        try:
            target = wb.sheet(dest["sheet"]) if kind != "new" else None
            if kind == "append" and target.pivot:
                raise EngineError("Rows can't be added to a pivot table; choose another tab")
            wb.register(reg, tbl)
            try:
                wb.con.execute(f"CREATE TABLE {q(raw)} AS SELECT * FROM {reg}")
            finally:
                wb.unregister(reg)
            n = wb.con.execute(f"SELECT count(*) FROM {q(raw)}").fetchone()[0]
            if kind == "new":
                sh = QY._write_new(wb, plan, raw, n, name, label=PULL_LABEL)
            elif kind == "replace":
                sh = QY._write_replace(wb, plan, raw, n, target, label=PULL_LABEL)
                sh.query = None
            else:
                sh = QY._write_append(wb, plan, raw, n, target, label=PULL_LABEL)
            if link is not None:
                for c in sh.columns:
                    c.linked = True
                sh.link = dict(link, rows=n)
        except Exception:
            if wb._pending is not None:
                wb.abort_pending()
            raise
        finally:
            wb.con.execute(f"DROP TABLE IF EXISTS {q(raw)}")
            wb._pending = None
    return sh, n


def _update_pulled(wb: Workbook, sh: Sheet, labels: list[str], tbl, link: dict) -> int:
    """New settings for a tab that already pulls from a file: like a Refresh, so the columns
    and formulas added on the tab stay.  Pulled columns the settings no longer bring in are
    removed, new ones are added, and the pulled columns follow the order chosen in the dialog
    (columns added on the tab keep their place).  Like a Refresh, it can't be undone."""
    from .links import write_arrow

    labels = list(labels)
    tbl = tbl.rename_columns([f"__c{j}" for j in range(tbl.num_columns)])
    rank: dict[str, int] = {}
    for j, n in enumerate(labels):
        rank.setdefault(clean_header(n), j)
    with wb.lock:
        write_arrow(wb, labels, tbl, sheet=sh, link=dict(link, rows=tbl.num_rows), label=PULL_LABEL)
        try:
            # pulled columns these settings no longer bring in (a Refresh keeps them, empty)
            gone = [i for i, c in enumerate(sh.columns) if c.linked and clean_header(c.name) not in rank]
            while gone:
                hi = gone.pop()
                lo = hi
                while gone and gone[-1] == lo - 1:
                    lo = gone.pop()
                wb.delete_cols(sh.id, lo, hi)
            # pulled columns in the chosen order, in the places pulled columns have
            cols = list(sh.columns)
            slots = [i for i, c in enumerate(cols) if c.linked]
            pulled = sorted((cols[i] for i in slots), key=lambda c: rank.get(clean_header(c.name), len(rank)))
            want = list(cols)
            for i, c in zip(slots, pulled, strict=True):
                want[i] = c
            for t, c in enumerate(want):
                cur = next(i for i, x in enumerate(sh.columns) if x.id == c.id)
                if cur != t:
                    wb.move_cols(sh.id, cur, cur, t)
        finally:
            wb._pending = None
            for e in wb.undo_stack + wb.redo_stack:
                wb._drop_entry(e)
            wb.undo_stack.clear()
            wb.redo_stack.clear()
    return tbl.num_rows


def refresh_pull(wb: Workbook, sh: Sheet, link: dict) -> dict:
    """Pull again with the tab's saved settings.  Like a linked file's refresh: the pulled
    columns are replaced, columns added on the tab are kept, and formulas recalculate."""
    from .links import write_arrow

    st, ids = _stage(wb, link["path"], link.get("tabs") or [link.get("tab")], link.get("header"), cache=False)
    try:
        with Progress(wb, f"Pulling from {_base(st.path)}"):
            plan, tbl, _ = _result(st, link.get("spec"), ids)
            stamp = st.stamp
    finally:
        _dispose(st.book)
    tbl = tbl.rename_columns([f"__c{j}" for j in range(tbl.num_columns)])
    new_link = dict(
        link,
        mtime=stamp[0],
        rows=tbl.num_rows,
        refreshed_at=datetime.now().isoformat(timespec="seconds"),
    )
    write_arrow(wb, plan.labels, tbl, sheet=sh, link=new_link, label=PULL_LABEL)
    return {"sheets": [sh.id], "rows": tbl.num_rows}
