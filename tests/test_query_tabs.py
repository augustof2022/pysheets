"""Data > Query tabs: combine tabs, pick columns, keep matching rows, write the result."""

import json

import duckdb
import pytest

from pysheets.engine import io as IO
from pysheets.engine import query as QY
from pysheets.engine.query import SOURCE
from pysheets.engine.workbook import EngineError


@pytest.fixture
def jan(wb):
    return wb.sheet_from_sql(
        "Jan",
        """SELECT * FROM (VALUES
             ('A-1', 'North', 'open',   100.0, DATE '2026-01-05'),
             ('A-2', 'South', 'Closed', 250.5, DATE '2026-01-20'),
             ('A-3', 'North', 'OPEN',   NULL,  DATE '2026-01-31'),
             ('A-4', NULL,    'open',   75.0,  NULL)
           ) v("ID", "Region", "Status", "Amount", "Date")""",
        record=False,
    )


@pytest.fixture
def feb(wb):
    # same data, other column order, header spelled differently, an extra column, no Date
    return wb.sheet_from_sql(
        "Feb",
        """SELECT * FROM (VALUES
             (300, 'B-1', 'open',   'East',  'rush'),
             (40,  'B-2', 'closed', 'North', NULL),
             (10,  'B-3', 'open',   'South', 'late')
           ) v(" amount ", "id", "STATUS", "Region", "Note")""",
        record=False,
    )


def spec(*sources, **kw):
    base = {"sources": [s.id for s in sources], "columns": ["ID", "REGION", "STATUS", "AMOUNT"]}
    base.update(kw)
    return base


def rows_of(wb, sh, ncols=None):
    ncols = ncols or len(sh.columns)
    return wb.viewport(sh.id, 0, sh.nrows + 1, 0, ncols)["cells"]


# ------------------------------------------------------------------ columns


def test_fields_are_matched_by_header_across_tabs(wb, jan, feb):
    info = QY.fields_info(wb, [jan.id, feb.id])
    fields = {f["key"]: f for f in info["fields"]}
    assert [f["name"] for f in info["fields"]] == [
        "ID",
        "Region",
        "Status",
        "Amount",
        "Date",
        "Note",
        "Source tab",
    ]
    assert fields["AMOUNT"]["tabs"] == 2 and fields["AMOUNT"]["type"] == "num"  # DOUBLE + BIGINT
    assert fields["DATE"]["tabs"] == 1 and fields["NOTE"]["tabs"] == 1
    assert fields[SOURCE]["source"] and info["tabs"] == 2


def test_empty_unnamed_columns_are_not_offered(wb):
    sh = wb.add_sheet("Blank", record=False)  # 26 empty columns, 1000 empty rows
    wb.set_cell(sh.id, 0, 0, "Name")
    wb.set_cell(sh.id, 1, 0, "x")
    wb.set_cell(sh.id, 1, 2, "loose value")
    names = [f["name"] for f in QY.fields_info(wb, [sh.id])["fields"]]
    assert names == ["Name", "Column C", "Source tab"]


def test_mixed_types_become_text(wb, jan):
    other = wb.sheet_from_sql("Other", """SELECT 'n/a' AS "Amount", 'Z-1' AS "ID" """, record=False)
    res = QY.preview(wb, {"sources": [jan.id, other.id], "columns": ["ID", "AMOUNT"]})
    assert res["types"] == ["str", "str"]
    assert [r[1] for r in res["rows"]] == ["100", "250.5", None, "75", "n/a"]  # 100, not 100.0


# --------------------------------------------------------------- select / rows


def test_combines_tabs_in_order_with_chosen_columns(wb, jan, feb):
    res = QY.preview(wb, spec(jan, feb, columns=["ID", "AMOUNT", SOURCE]))
    assert res["labels"] == ["ID", "Amount", "Source tab"]
    assert res["total"] == 7
    assert res["rows"][0] == ["A-1", 100.0, "Jan"]
    assert res["rows"][4] == ["B-1", 300.0, "Feb"]


def test_blank_rows_below_the_data_are_left_out(wb):
    sh = wb.add_sheet("Typed", record=False)
    for r, v in enumerate(["Name", "a", "b"]):
        wb.set_cell(sh.id, r, 0, v)
    wb.set_cell(sh.id, 6, 0, "c")  # a gap of blank rows inside the data is skipped as well
    res = QY.preview(wb, {"sources": [sh.id], "columns": ["NAME"]})
    assert res["total"] == 3 and [r[0] for r in res["rows"]] == ["a", "b", "c"]


def test_equals_ignores_case_and_any_of_is_exact(wb, jan, feb):
    eq = QY.preview(wb, spec(jan, feb, conditions=[{"field": "STATUS", "op": "eq", "value": "open"}]))
    assert [r[0] for r in eq["rows"]] == ["A-1", "A-3", "A-4", "B-1", "B-3"]
    anyof = QY.preview(wb, spec(jan, feb, conditions=[{"field": "STATUS", "op": "in", "values": ["open"]}]))
    assert [r[0] for r in anyof["rows"]] == ["A-1", "A-4", "B-1", "B-3"]


def test_is_not_keeps_blanks(wb, jan, feb):
    res = QY.preview(wb, spec(jan, feb, conditions=[{"field": "REGION", "op": "neq", "value": "north"}]))
    assert [r[0] for r in res["rows"]] == ["A-2", "A-4", "B-1", "B-3"]


def test_none_of_with_blanks(wb, jan, feb):
    c = [{"field": "REGION", "op": "not_in", "values": ["North", None]}]
    assert [r[0] for r in QY.preview(wb, spec(jan, feb, conditions=c))["rows"]] == ["A-2", "B-1", "B-3"]


def test_number_text_and_empty_conditions(wb, jan, feb):
    def ids(*conds, match="all"):
        return [r[0] for r in QY.preview(wb, spec(jan, feb, conditions=list(conds), match=match))["rows"]]

    assert ids({"field": "AMOUNT", "op": "gt", "value": "99"}) == ["A-1", "A-2", "B-1"]
    assert ids({"field": "AMOUNT", "op": "between", "value": "40", "value2": "100"}) == ["A-1", "A-4", "B-2"]
    assert ids({"field": "ID", "op": "starts", "value": "b-"}) == ["B-1", "B-2", "B-3"]
    assert ids({"field": "NOTE", "op": "contains", "value": "a"}) == ["B-3"]
    assert ids({"field": "AMOUNT", "op": "empty"}) == ["A-3"]
    assert ids({"field": "REGION", "op": "not_empty"}, {"field": "ID", "op": "ends", "value": "3"}) == [
        "A-3",
        "B-3",
    ]
    # any: either condition
    assert ids(
        {"field": "REGION", "op": "eq", "value": "east"},
        {"field": "AMOUNT", "op": "lt", "value": "50"},
        match="any",
    ) == ["B-1", "B-2", "B-3"]


def test_date_conditions_accept_typed_dates(wb, jan):
    s = {"sources": [jan.id], "columns": ["ID"]}
    for typed in ("1/20/2026", "2026-01-20"):
        res = QY.preview(wb, dict(s, conditions=[{"field": "DATE", "op": "gte", "value": typed}]))
        assert [r[0] for r in res["rows"]] == ["A-2", "A-3"]


def test_incomplete_conditions_are_ignored(wb, jan):
    res = QY.preview(
        wb, spec(jan, conditions=[{"field": "STATUS", "op": "eq", "value": " "}, {"field": "ID", "op": "in"}])
    )
    assert res["total"] == 4


def test_filter_on_source_tab(wb, jan, feb):
    c = [{"field": SOURCE, "op": "eq", "value": "feb"}]
    assert QY.preview(wb, spec(jan, feb, conditions=c))["total"] == 3


def test_remove_duplicates_and_sort(wb, jan, feb):
    res = QY.preview(wb, spec(jan, feb, columns=["REGION"], distinct=True))
    assert [r[0] for r in res["rows"]] == ["North", "South", "East"]  # first-seen order
    res = QY.preview(wb, spec(jan, feb, columns=["REGION"], distinct=True, sort=[{"field": "REGION"}]))
    assert [r[0] for r in res["rows"]] == ["East", "North", "South"]
    res = QY.preview(wb, spec(jan, feb, sort=[{"field": "AMOUNT", "desc": True}]))
    assert [r[0] for r in res["rows"]][:3] == ["B-1", "A-2", "A-1"] and res["rows"][-1][
        0
    ] == "A-3"  # blanks last
    # sort by a column that isn't returned, with duplicates removed
    res = QY.preview(
        wb, spec(jan, feb, columns=["REGION"], distinct=True, sort=[{"field": "AMOUNT", "desc": True}])
    )
    assert [r[0] for r in res["rows"]][0] == "East"


def test_values_for_the_picker(wb, jan, feb):
    v = QY.values(wb, [jan.id, feb.id], "STATUS")
    assert v["values"] == [["Closed", 1], ["closed", 1], ["OPEN", 1], ["open", 4]] and not v["truncated"]
    assert QY.values(wb, [jan.id, feb.id], "REGION", search="th")["values"] == [["North", 3], ["South", 2]]
    assert QY.values(wb, [jan.id, feb.id], SOURCE)["values"] == [["Jan", None], ["Feb", None]]
    assert QY.values(wb, [jan.id], "STATUS", limit=1)["truncated"]


def test_errors(wb, jan):
    with pytest.raises(EngineError, match="at least one tab"):
        QY.preview(wb, {"sources": [], "columns": ["ID"]})
    with pytest.raises(EngineError, match="at least one column"):
        QY.preview(wb, {"sources": [jan.id], "columns": []})
    with pytest.raises(EngineError, match="'Status code' is not in the chosen tabs"):
        QY.preview(
            wb,
            spec(jan, conditions=[{"field": "STATUS CODE", "name": "Status code", "op": "eq", "value": "x"}]),
        )
    with pytest.raises(EngineError, match="no longer exists"):
        QY.preview(wb, {"sources": ["s999"], "columns": ["ID"]})
    with pytest.raises(EngineError, match="not a number"):
        QY.preview(
            wb, spec(jan, conditions=[{"field": "AMOUNT", "op": "between", "value": "a", "value2": "b"}])
        )


# ----------------------------------------------------------------- writing


def test_new_tab_holds_editable_values(wb, jan, feb):
    n = len(wb.sheets)
    s = spec(
        jan,
        feb,
        columns=[SOURCE, "ID", "AMOUNT"],
        conditions=[{"field": "STATUS", "op": "eq", "value": "open"}],
    )
    res = QY.run(wb, s, {"kind": "new", "name": "Open items"})
    sh = wb.sheet(res["sheet"])
    assert res["rows"] == 5 and sh.name == "Open items" and len(wb.sheets) == n + 1
    assert rows_of(wb, sh)[:3] == [
        ["Source tab", "ID", "Amount"],
        ["Jan", "A-1", 100.0],
        ["Jan", "A-3", None],
    ]
    assert sh.query["conditions"][0]["value"] == "open" and "dest" not in sh.query
    assert sh.query["ran_version"] == sh.version
    assert sh.frozen_rows == 1 and not sh.pivot and not sh.link
    # a plain tab: edit it, add a formula column
    wb.set_cell(sh.id, 1, 2, "999")
    assert sh.version != sh.query["ran_version"]  # edited since the query ran
    wb.set_cell(sh.id, 0, 3, "Double")
    wb.set_cell(sh.id, 1, 3, "=C2*2", fill="column")
    assert rows_of(wb, sh)[1] == ["Jan", "A-1", 999.0, 1998.0]
    # the sources are untouched; undo goes back step by step to no result tab
    assert jan.nrows == 4 and feb.nrows == 3
    while len(wb.sheets) > n:
        wb.undo()
    assert [s.name for s in wb.sheets] == ["Jan", "Feb"]


def test_new_tab_keeps_source_widths_and_formats(wb, jan, feb):
    jan.col_by_id(jan.columns[3].id).fmt = "#,##0.00"
    jan.columns[3].width = 155
    res = QY.run(wb, spec(jan, feb, columns=["AMOUNT", SOURCE]))
    sh = wb.sheet(res["sheet"])
    assert sh.name == "Query result" and sh.columns[0].fmt == "#,##0.00" and sh.columns[0].width == 155
    assert QY.run(wb, spec(jan, columns=["ID"]))["name"] == "Query result (2)"


def test_replace_updates_a_result_tab_and_undo_restores_it(wb, jan, feb):
    res = QY.run(wb, spec(jan, feb), {"kind": "new", "name": "Result"})
    sh = wb.sheet(res["sheet"])
    amount = sh.columns[3]
    amount.width = 200
    wb.set_cell(sh.id, 0, 4, "Check")
    wb.set_cell(sh.id, 1, 4, "=D2>100", fill="column")
    wb.set_filter(sh.id, 3, {"cond": {"op": "gt", "value": 0}})
    before = rows_of(wb, sh)
    # update: only North, Amount before ID, no Status
    s2 = spec(
        jan,
        feb,
        columns=["AMOUNT", "ID", "REGION"],
        conditions=[{"field": "REGION", "op": "eq", "value": "north"}],
    )
    out = QY.run(wb, s2, {"kind": "replace", "sheet": sh.id})
    assert out["rows"] == 3 and out["sheet"] == sh.id
    assert [c.name for c in sh.columns] == ["Amount", "ID", "Region"]
    assert sh.columns[0].id == amount.id and sh.columns[0].width == 200  # same column, kept settings
    assert amount.id in sh.filters  # its filter stays
    assert not [f for f in wb.formulas.values() if f.sheet_id == sh.id]
    assert sh.query["columns"] == ["AMOUNT", "ID", "REGION"]
    wb.undo()
    sh = wb.sheet(sh.id)
    assert rows_of(wb, sh) == before and sh.query["columns"] == ["ID", "REGION", "STATUS", "AMOUNT"]


def test_replace_a_source_tab_filters_it_in_place(wb, jan):
    QY.run(
        wb,
        spec(jan, columns=["ID"], conditions=[{"field": "REGION", "op": "eq", "value": "North"}]),
        {"kind": "replace", "sheet": jan.id},
    )
    assert rows_of(wb, jan) == [["ID"], ["A-1"], ["A-3"]]


def test_replace_recalculates_formulas_that_use_the_tab(wb, jan, feb):
    res = QY.run(wb, spec(jan, feb, columns=["AMOUNT"]), {"kind": "new", "name": "R"})
    other = wb.add_sheet("Sum", record=False)
    wb.set_cell(other.id, 1, 0, "=SUM(R!A:A)")
    assert rows_of(wb, other, 1)[1] == [775.5]
    QY.run(wb, spec(jan, columns=["AMOUNT"]), {"kind": "replace", "sheet": res["sheet"]})
    assert rows_of(wb, other, 1)[1] == [425.5]


def test_replace_turns_a_pivot_into_a_plain_tab(wb, jan):
    from pysheets.engine import features as F

    pv = wb.sheet(F.create_pivot(wb, {"source": jan.id, "rows": [jan.columns[1].id], "values": []})["sheet"])
    QY.run(wb, spec(jan, columns=["ID"]), {"kind": "replace", "sheet": pv.id})
    assert pv.pivot is None and pv.nrows == 4
    jan_amount = jan.columns[0].id
    wb.set_cell(jan.id, 1, 0, "changed")  # pivot refresh must not overwrite the query result
    assert rows_of(wb, pv)[1] == ["A-1"] and jan_amount


def test_append_matches_columns_by_header(wb, jan, feb):
    out = QY.run(
        wb, spec(feb, columns=["ID", "REGION", "AMOUNT", "NOTE"]), {"kind": "append", "sheet": jan.id}
    )
    assert out["rows"] == 3 and jan.nrows == 7
    names = [c.name for c in jan.columns]
    assert names == ["ID", "Region", "Status", "Amount", "Date", "Note"]
    rows = rows_of(wb, jan)
    assert rows[4] == ["A-4", None, "open", 75.0, None, None]
    assert rows[5] == ["B-1", "East", None, 300.0, None, "rush"]
    assert jan.query is None  # rows added to a tab don't make it a query result
    wb.undo()
    jan = wb.sheet(jan.id)  # undo rebuilds the tab objects
    assert jan.nrows == 4 and [c.name for c in jan.columns] == names[:5]


def test_append_into_an_empty_tab_starts_at_column_a(wb, jan):
    sh = wb.add_sheet("Empty", record=False)
    QY.run(wb, spec(jan, columns=["ID", "AMOUNT"]), {"kind": "append", "sheet": sh.id})
    assert [c.name for c in sh.columns[:3]] == ["ID", "Amount", ""] and len(sh.columns) == 26
    assert rows_of(wb, sh, 2)[:3] == [["ID", "Amount"], ["A-1", 100.0], ["A-2", 250.5]]
    assert sh.nrows == 1000  # the blank rows below stay for typing


def test_append_below_typed_data_widens_types(wb, jan):
    sh = wb.add_sheet("Log", record=False)
    wb.set_cell(sh.id, 0, 0, "Amount")
    wb.set_cell(sh.id, 1, 0, "pending")
    QY.run(wb, spec(jan, columns=["AMOUNT"]), {"kind": "append", "sheet": sh.id})
    assert [r[0] for r in rows_of(wb, sh, 1)[:6]] == ["Amount", "pending", "100", "250.5", "75", None]


def test_append_to_a_pivot_is_refused(wb, jan):
    from pysheets.engine import features as F

    pv = F.create_pivot(wb, {"source": jan.id, "rows": [jan.columns[1].id], "values": []})["sheet"]
    with pytest.raises(EngineError, match="pivot"):
        QY.run(wb, spec(jan), {"kind": "append", "sheet": pv})


def test_query_settings_survive_save_and_open(wb, jan, feb, tmp_path):
    s = spec(
        jan, feb, conditions=[{"field": "STATUS", "op": "in", "values": ["open"]}], match="any", distinct=True
    )
    sid = QY.run(wb, s)["sheet"]
    path = str(tmp_path / "q.pysheets")
    IO.save_workbook(wb, path)
    # older PySheets build tabs with Sheet(**entry): the tab entries must not gain new keys
    con = duckdb.connect(path, read_only=True)
    meta = json.loads(con.execute("SELECT v FROM __pysheets_meta WHERE k = 'workbook'").fetchone()[0])
    con.close()
    assert all("query" not in m for m in meta["sheets"]) and meta["queries"][sid]["distinct"] is True
    IO.new_workbook(wb)
    IO.open_workbook(wb, path)
    saved = wb.sheet(sid).query
    assert (
        saved == {**QY.stored_spec(s), "ran_version": wb.sheet(sid).version}
        and wb.sheet(jan.id).query is None
    )
    assert QY.preview(wb, wb.sheet(sid).query)["total"] == 4


def test_tab_entries_from_a_newer_version_load(wb):
    from pysheets.engine.model import Sheet

    sh = Sheet.from_meta({"id": "s1", "name": "A", "table": "t_s1", "columns": [], "future_option": 1})
    assert sh.name == "A"


def test_rpc(wb, jan, feb):
    from pysheets.api import dispatch

    out = dispatch(wb, "query.fields", {"sources": [jan.id, feb.id]})
    assert out["ok"] and len(out["result"]["fields"]) == 7
    out = dispatch(wb, "query.run", {"spec": spec(jan, feb), "dest": {"kind": "new", "name": "X"}})
    assert out["ok"] and out["result"]["rows"] == 7
    assert any(s["name"] == "X" and s["query"] for s in out["info"]["sheets"])
    bad = dispatch(wb, "query.run", {"spec": spec(jan, columns=["NOPE"])})
    assert not bad["ok"] and "NOPE" in bad["error"]
