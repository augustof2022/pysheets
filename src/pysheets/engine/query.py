"""Query tabs: combine tabs, keep the chosen columns and the rows that match, write the result.

It works like ``SELECT columns FROM tab1 UNION ALL tab2 … WHERE conditions ORDER BY …``:

* **Tabs** are stacked.  Their columns are matched by header, ignoring case, spaces and line
  breaks (the same rule as the Google Sheets consolidation); a column a tab lacks is blank there.
* **Columns** picks which columns come back and in what order.  The extra *Source tab* column
  holds the name of the tab each row came from.
* **Conditions** keep only the rows whose values match (all conditions, or any of them).
  Rows that are blank in every chosen column are left out.

The result is written as plain values, to a new tab or to an existing one (replacing its data or
adding rows below it), so it can be edited like any other tab.  The settings are kept on the
result tab (``Sheet.query``) so the panel can reopen them and update the tab.
"""

from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass, field

import duckdb

from ..connectors.google import clean_header
from ..formula.compiler import DATE, STR, TS, S, duck_to_typ, sql_str, txt
from ..formula.refs import col_to_letters
from .features import _compare_expr, filter_condition
from .model import Column, Sheet
from .values import parse_input, to_json
from .workbook import EngineError, Workbook, merge_duck, norm_duck, q

SOURCE = "__source"  # key of the "Source tab" column: the name of the tab a row came from
SOURCE_NAME = "Source tab"

# condition operators: those that need no value, one value, two values, or a list of values
NO_VALUE = {"empty", "not_empty"}
ONE_VALUE = {"eq", "neq", "contains", "not_contains", "starts", "ends", "gt", "gte", "lt", "lte"}
TWO_VALUES = {"between"}
LIST = {"in", "not_in"}
OPS = NO_VALUE | ONE_VALUE | TWO_VALUES | LIST

SPEC_KEYS = ("sources", "columns", "conditions", "match", "distinct", "sort")


@dataclass
class Field:
    """A column of the combined data: same-named columns of the chosen tabs."""

    key: str
    name: str
    duck: str = "VARCHAR"
    cols: dict[str, Column] = field(default_factory=dict)  # sheet id -> that tab's column
    filled: int = 0  # tabs where the column holds data (only those decide the type)

    @property
    def is_source(self) -> bool:
        return self.key == SOURCE

    @property
    def typ(self) -> str:
        return duck_to_typ(self.duck)

    def first(self) -> Column | None:
        return next(iter(self.cols.values()), None)


@dataclass
class Plan:
    sql: str  # the query; its columns are o0, o1, … in output order
    out: list[Field]
    labels: list[str]
    sources: list[Sheet]


# ------------------------------------------------------------------ columns


def _tab_fields(wb: Workbook, sh: Sheet) -> list[tuple[str, str, Column, int]]:
    """(key, name, column, non-blank count) of each column of ``sh`` worth offering.

    Unnamed columns are called "Column B" …, and only offered when they hold data (a new tab's
    26 empty columns are not).  A repeated header gets " (2)", " (3)" …
    """
    ck = ("query_fields", sh.id, sh.version)
    hit = wb._cache.get(ck)
    if hit is not None:
        return hit
    counts = [0] * len(sh.columns)
    if sh.columns and sh.nrows:
        sel = ", ".join(f"count({q(c.id)})" for c in sh.columns)
        counts = list(wb.con.execute(f"SELECT {sel} FROM {q(sh.table)}").fetchone())
    out = []
    seen: dict[str, int] = {}
    for i, (c, n) in enumerate(zip(sh.columns, counts, strict=True)):
        name = " ".join(str(c.name or "").split())
        if not name:
            if not n:
                continue
            name = f"Column {col_to_letters(i)}"
        key = clean_header(name)
        if key in seen:
            seen[key] += 1
            name = f"{name} ({seen[key]})"
            key = clean_header(name)
        seen.setdefault(key, 1)
        out.append((key, name, c, n))
    wb._cache[ck] = out
    return out


def _sources(wb: Workbook, ids) -> list[Sheet]:
    out: list[Sheet] = []
    for sid in ids or []:
        try:
            sh = wb.sheet(sid)
        except EngineError:
            raise EngineError("A chosen tab no longer exists: choose the tabs again") from None
        if sh not in out:
            out.append(sh)
    if not out:
        raise EngineError("Choose at least one tab")
    return out


def _fields(wb: Workbook, srcs: list[Sheet]) -> list[Field]:
    """Columns of ``srcs`` matched by header, in first-seen order, then *Source tab*."""
    by_key: dict[str, Field] = {}
    order: list[Field] = []
    for sh in srcs:
        for key, name, c, n in _tab_fields(wb, sh):
            f = by_key.get(key)
            if f is None:
                f = by_key[key] = Field(key, name, norm_duck(c.duck))
                order.append(f)
            if n:
                # a column with data decides the type; DOUBLE + BIGINT -> DOUBLE, mixed -> text
                f.duck = norm_duck(c.duck) if not f.filled else norm_duck(merge_duck(f.duck, c.duck))
                f.filled += 1
            f.cols.setdefault(sh.id, c)
    name = SOURCE_NAME
    i = 1
    while clean_header(name) in by_key:
        i += 1
        name = f"{SOURCE_NAME} ({i})"
    order.append(Field(SOURCE, name, "VARCHAR"))
    return order


def fields_info(wb: Workbook, source_ids: list[str]) -> dict:
    """The columns the chosen tabs offer (for the panel's column list)."""
    srcs = _sources(wb, source_ids)
    return {
        "fields": [
            {
                "key": f.key,
                "name": f.name,
                "type": f.typ,
                "tabs": len(srcs) if f.is_source else len(f.cols),
                "source": f.is_source,
            }
            for f in _fields(wb, srcs)
        ],
        "tabs": len(srcs),
    }


# ---------------------------------------------------------------- the query


def _cast(c: Column, duck: str, alias: str = "t") -> str:
    """``c`` as ``duck`` (numbers that land in a text column read as they look: 5, not 5.0)."""
    x = f"{alias}.{q(c.id)}"
    if norm_duck(c.duck) == duck:
        return x
    if duck == "VARCHAR":
        return txt(S(x, c.typ))
    return f"TRY_CAST({x} AS {duck})"


def _user_value(col: Column, v):
    """A typed condition value; dates as typed (1/31/2026, 2026-01-31 …) become ISO dates."""
    if v is None or col.typ not in (DATE, TS):
        return v
    val, duck, _ = parse_input(str(v).strip())
    if duck == "DATE":
        return val.isoformat()
    if duck == "TIMESTAMP":
        return val.date().isoformat()
    return v


def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _condition(col: Column, cond: dict) -> str | None:
    """SQL for one condition on combined column ``col`` (alias ``u``); None while incomplete."""
    op = cond.get("op") or "eq"
    if op not in OPS:
        raise EngineError(f"Unknown condition '{op}'")
    x = f"u.{q(col.id)}"
    if op in LIST:
        vals = cond.get("values") or []
        if not vals:
            return None
        return filter_condition(col, {"include" if op == "in" else "exclude": list(vals)}, alias="u")
    if op in NO_VALUE:
        return _compare_expr(col, x, op, None)
    v, v2 = cond.get("value"), cond.get("value2")
    if _blank(v) or (op in TWO_VALUES and _blank(v2)):
        return None
    v, v2 = _user_value(col, v), _user_value(col, v2)
    if op == "neq":  # "is not" keeps blanks, like Excel's "does not equal"
        return f"NOT coalesce({_compare_expr(col, x, 'eq', v)}, FALSE)"
    try:
        e = _compare_expr(col, x, op, v, v2)
    except (TypeError, ValueError):
        raise EngineError(f"'{v}' is not a number or date to compare with") from None
    return f"coalesce({e}, FALSE)"


def _plan(wb: Workbook, spec: dict) -> Plan:
    srcs = _sources(wb, spec.get("sources"))
    fields = _fields(wb, srcs)
    by_key = {f.key: f for f in fields}

    def get(key, name=None) -> Field:
        f = by_key.get(key) or by_key.get(clean_header(key))
        if f is None:
            raise EngineError(f"Column '{name or key}' is not in the chosen tabs")
        return f

    out: list[Field] = []
    for k in spec.get("columns") or []:
        f = get(k)
        if f not in out:
            out.append(f)
    if not out:
        raise EngineError("Choose at least one column")
    conds = [(get(c.get("field"), c.get("name")), c) for c in spec.get("conditions") or []]
    sorts = [(get(s.get("field"), s.get("name")), bool(s.get("desc"))) for s in spec.get("sort") or []]
    # rows blank in every chosen column are left out (e.g. the empty rows below a tab's data)
    blank_check = [f for f in out if not f.is_source] or [f for f in fields if not f.is_source]

    need: list[Field] = []
    for f in [*out, *(f for f, _ in conds), *(f for f, _ in sorts), *blank_check]:
        if f not in need:
            need.append(f)
    alias = {f.key: f"k{i}" for i, f in enumerate(need)}

    parts = []
    for i, sh in enumerate(srcs):
        sel = []
        for f in need:
            if f.is_source:
                e = f"CAST({sql_str(sh.name)} AS VARCHAR)"
            else:
                c = f.cols.get(sh.id)
                e = _cast(c, f.duck) if c is not None else f"CAST(NULL AS {f.duck})"
            sel.append(f"{e} AS {q(alias[f.key])}")
        parts.append(f"SELECT {', '.join(sel)}, {i} AS __o1, t.__rid AS __o2 FROM {q(sh.table)} t")
    union = " UNION ALL ".join(parts)

    def ucol(f: Field) -> Column:
        return Column(id=alias[f.key], duck=f.duck)

    where = []
    if blank_check:
        where.append(
            "NOT ("
            + " AND ".join(
                f"coalesce(trim(CAST(u.{q(alias[f.key])} AS VARCHAR)), '') = ''" for f in blank_check
            )
            + ")"
        )
    cond_sql = [e for e in (_condition(ucol(f), c) for f, c in conds) if e]
    if cond_sql:
        joiner = " OR " if spec.get("match") == "any" else " AND "
        where.append("(" + joiner.join(cond_sql) + ")")
    where_sql = " WHERE " + " AND ".join(where) if where else ""

    distinct = bool(spec.get("distinct"))
    order = []
    for f, desc in sorts:
        x = f"u.{q(alias[f.key])}"
        e = f"lower({x})" if f.typ == STR else x
        if distinct and f not in out:
            e = f"min({e})"
        order.append(f"{e} {'DESC' if desc else 'ASC'} NULLS LAST")
    sel = ", ".join(f"u.{q(alias[f.key])} AS {q(f'o{j}')}" for j, f in enumerate(out))
    sql = f"SELECT {sel} FROM ({union}) u{where_sql}"
    if distinct:
        sql += " GROUP BY " + ", ".join(f"u.{q(alias[f.key])}" for f in out)
        order += ["min(u.__o1)", "min(u.__o2)"]
    else:
        order += ["u.__o1", "u.__o2"]
    sql += " ORDER BY " + ", ".join(order)
    return Plan(sql, out, [f.name for f in out], srcs)


def _db_error(e: duckdb.Error) -> EngineError:
    return EngineError("The query could not run: " + str(e).split("\n")[0])


def preview(wb: Workbook, spec: dict, limit: int = 50) -> dict:
    """The first rows of the result and how many rows it has."""
    p = _plan(wb, spec)
    try:
        total = wb.con.execute(f"SELECT count(*) FROM ({p.sql})").fetchone()[0]
        rows = wb.con.execute(f"{p.sql} LIMIT {int(limit)}").fetchall()
    except duckdb.Error as e:
        raise _db_error(e) from None
    return {
        "labels": p.labels,
        "types": [f.typ for f in p.out],
        "rows": [[to_json(v) for v in r] for r in rows],
        "total": total,
    }


def values(wb: Workbook, source_ids: list[str], key: str, search: str = "", limit: int = 500) -> dict:
    """Distinct values of a combined column with how often they occur (for "is any of")."""
    srcs = _sources(wb, source_ids)
    f = next((x for x in _fields(wb, srcs) if x.key == key or x.key == clean_header(key)), None)
    if f is None:
        raise EngineError(f"Column '{key}' is not in the chosen tabs")
    if f.is_source:
        names = [sh.name for sh in srcs if not search or search.lower() in sh.name.lower()]
        return {"values": [[n, None] for n in names], "truncated": False}
    parts = [
        f"SELECT {_cast(c, f.duck)} AS v FROM {q(sh.table)} t" for sh in srcs if (c := f.cols.get(sh.id))
    ]
    vs = S("v", f.typ)
    where = "v IS NOT NULL"
    if search:
        pat = "%" + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where += f" AND {txt(vs)} ILIKE {sql_str(pat)} ESCAPE '\\'"
    order = "lower(v), v" if f.typ == STR else "v"
    try:
        rows = wb.con.execute(
            f"SELECT v, count(*) FROM ({' UNION ALL '.join(parts)}) WHERE {where} "
            f"GROUP BY v ORDER BY {order} LIMIT {int(limit) + 1}"
        ).fetchall()
    except duckdb.Error as e:
        raise _db_error(e) from None
    return {"values": [[to_json(v), n] for v, n in rows[:limit]], "truncated": len(rows) > limit}


# ---------------------------------------------------------------- writing


def stored_spec(spec: dict) -> dict:
    """The settings kept on a result tab (no destination: updating writes to that tab)."""
    return copy.deepcopy({k: spec[k] for k in SPEC_KEYS if k in spec})


def run(wb: Workbook, spec: dict, dest: dict | None = None) -> dict:
    """Run the query and write the result.

    ``dest``: ``{"kind": "new", "name": …}`` (default), ``{"kind": "replace", "sheet": id}``
    (the tab's data becomes the result) or ``{"kind": "append", "sheet": id}`` (rows go below its
    data; columns are matched by header and missing ones are added).
    """
    dest = dest or {"kind": "new"}
    kind = dest.get("kind", "new")
    if kind not in ("new", "replace", "append"):
        raise EngineError(f"Unknown destination '{kind}'")
    target = wb.sheet(dest["sheet"]) if kind != "new" else None
    if kind == "append" and target.pivot:
        raise EngineError("Rows can't be added to a pivot table; choose another tab")
    p = _plan(wb, spec)
    raw = f"__query_{uuid.uuid4().hex[:8]}"
    try:
        wb.con.execute(f"CREATE OR REPLACE TABLE {q(raw)} AS {p.sql}")
    except duckdb.Error as e:
        raise _db_error(e) from None
    try:
        n = wb.con.execute(f"SELECT count(*) FROM {q(raw)}").fetchone()[0]
        if kind == "new":
            sh = _write_new(wb, p, raw, n, dest.get("name"))
        elif kind == "replace":
            sh = _write_replace(wb, p, raw, n, target)
        else:
            sh = _write_append(wb, p, raw, n, target)
        if kind != "append":
            # ran_version: the panel warns before Update replaces edits made to the tab since
            sh.query = {**stored_spec(spec), "ran_version": sh.version}
    finally:
        wb.con.execute(f"DROP TABLE IF EXISTS {q(raw)}")
    return {"sheet": sh.id, "name": sh.name, "rows": n, "cols": len(p.out)}


def _new_column(sh: Sheet, f: Field, label: str) -> Column:
    src = f.first()
    return Column(
        id=sh.new_col_id(),
        name=label,
        duck=f.duck,
        width=src.width if src is not None else 120,
        fmt=src.fmt if src is not None else None,
    )


def _fill(wb: Workbook, sh: Sheet, raw: str, cols: list[Column]):
    sel = ", ".join(f"CAST({q(f'o{j}')} AS {c.duck}) AS {q(c.id)}" for j, c in enumerate(cols))
    wb.con.execute(
        f"CREATE OR REPLACE TABLE {q(sh.table)} AS SELECT rowid AS __rid, {sel} FROM {q(raw)} ORDER BY rowid"
    )


def _write_new(wb: Workbook, p: Plan, raw: str, n: int, name: str | None, label: str = "Query tabs") -> Sheet:
    wb._begin(label, [])
    sid = wb._new_sheet_id()
    sh = Sheet(
        id=sid,
        name=wb._unique_name((name or "").strip() or "Query result"),
        table=f"t_{sid}",
        frozen_rows=1,
    )
    sh.columns = [_new_column(sh, f, lab) for f, lab in zip(p.out, p.labels, strict=True)]
    _fill(wb, sh, raw, sh.columns)
    sh.nrows = n
    auto = [c for c, f in zip(sh.columns, p.out, strict=True) if f.first() is None]
    if auto:
        widths = {c.id: c.width for c in sh.columns}
        wb._autosize(sh)
        for c in sh.columns:
            if c not in auto:
                c.width = widths[c.id]
    wb.sheets.append(sh)
    wb._touch(sh)
    return sh


def _write_replace(wb: Workbook, p: Plan, raw: str, n: int, sh: Sheet, label: str = "Query tabs") -> Sheet:
    """The tab's rows and columns become the result.  Columns with the same header keep their
    width, number format, filter and rules; formulas on the tab are removed (Undo restores)."""
    wb._begin(label, [(sh.id, "table")])
    for fid in [f.id for f in wb.formulas.values() if f.sheet_id == sh.id]:
        del wb.formulas[fid]
    old: dict[str, Column] = {}
    for c in sh.columns:
        k = clean_header(c.name)
        if k and k not in old:
            old[k] = c
    cols = []
    for f, lab in zip(p.out, p.labels, strict=True):
        prev = old.pop(clean_header(lab), None)
        if prev is not None:
            cols.append(Column(id=prev.id, name=lab, duck=f.duck, width=prev.width, fmt=prev.fmt))
        else:
            cols.append(_new_column(sh, f, lab))
    removed = {c.id for c in sh.columns} - {c.id for c in cols}
    sh.columns = cols
    _fill(wb, sh, raw, cols)
    sh.nrows = n
    for cid in removed:
        sh.filters.pop(cid, None)
    for rule in sh.cond_formats + sh.validations:
        rule["cols"] = [c for c in rule.get("cols", []) if c not in removed]
    sh.merges = []
    sh.pivot = None  # the tab now holds the query result, not a pivot or linked data
    sh.link = None
    sh.frozen_rows = max(sh.frozen_rows, 1)
    sh.frozen_cols = min(sh.frozen_cols, len(cols))
    wb._apply_filters(sh)
    wb._recalc_sheet(sh)
    wb._touch(sh)
    return sh


def _write_append(wb: Workbook, p: Plan, raw: str, n: int, sh: Sheet, label: str = "Query tabs") -> Sheet:
    """Rows go below the tab's data.  Columns are matched by header; a result column the tab
    lacks goes into the first empty unnamed column, or a new column at the right."""
    from .io import _last_used_row

    wb._begin(label, [(sh.id, "table")])
    last = _last_used_row(wb, sh, len(sh.columns))
    counts = [0] * len(sh.columns)
    if sh.columns and sh.nrows:
        sel = ", ".join(f"count({q(c.id)})" for c in sh.columns)
        counts = list(wb.con.execute(f"SELECT {sel} FROM {q(sh.table)}").fetchone())
    filled = {c.id: k for c, k in zip(sh.columns, counts, strict=True)}
    with_formulas = {f.col_id for f in wb.formulas.values() if f.sheet_id == sh.id}
    by_key: dict[str, Column] = {}
    for c in sh.columns:
        k = clean_header(c.name)
        if k and k not in by_key:
            by_key[k] = c
    free = [
        c for c in sh.columns if not clean_header(c.name) and not filled[c.id] and c.id not in with_formulas
    ]
    targets = []
    for f, lab in zip(p.out, p.labels, strict=True):
        c = by_key.get(clean_header(lab))
        if c is None:
            if free:
                c = free.pop(0)
            else:
                wb._ensure_cols(sh, len(sh.columns))
                c = sh.columns[-1]
                src = f.first()
                c.width = src.width if src is not None else c.width
            c.name = lab
            c.fmt = c.fmt or (f.first().fmt if f.first() is not None else None)
            wb._retype(sh, c, f.duck)
        else:
            wb._retype(sh, c, f.duck if not filled.get(c.id) else norm_duck(merge_duck(c.duck, f.duck)))
        targets.append(c)
    vals = []
    for j, (f, c) in enumerate(zip(p.out, targets, strict=True)):
        o = q(f"o{j}")
        if c.duck == f.duck:
            vals.append(o)
        elif c.duck == "VARCHAR":
            vals.append(txt(S(o, f.typ)))
        else:
            vals.append(f"TRY_CAST({o} AS {c.duck})")
    wb.con.execute(f"DELETE FROM {q(sh.table)} WHERE __rid >= {last}")
    wb.con.execute(
        f"INSERT INTO {q(sh.table)} (__rid, {', '.join(q(c.id) for c in targets)}) "
        f"SELECT {last} + rowid, {', '.join(vals)} FROM {q(raw)} ORDER BY rowid"
    )
    total = max(sh.nrows, last + n)
    if total > last + n:
        wb.con.execute(f"INSERT INTO {q(sh.table)} (__rid) SELECT range FROM range({last + n}, {total})")
    sh.nrows = total
    sh.frozen_rows = max(sh.frozen_rows, 1)
    wb._apply_filters(sh)
    wb._recalc_sheet(sh)
    wb._touch(sh)
    return sh
