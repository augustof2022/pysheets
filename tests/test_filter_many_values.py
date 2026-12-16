"""Filters on columns with more distinct values than the filter list loads (1000)."""

import pytest


@pytest.fixture
def big(wb):
    # 100,000 rows: 30,000 blanks; of the rest 80% contain "open", each value distinct-ish
    return wb.sheet_from_sql(
        "Big",
        """SELECT range AS "ID",
           CASE WHEN range % 10 < 3 THEN NULL
                WHEN range % 10 < 9 THEN 'open ' || range
                ELSE 'closed ' || range END AS "Status"
           FROM range(100000)""",
        record=False,
    )


def test_unticking_blanks_keeps_every_other_row(wb, big):
    listed = wb.column_values(big.id, 1, limit=1000)
    assert listed["truncated"]  # far more distinct values than the list shows
    res = wb.set_filter(big.id, 1, {"exclude": [None]})
    assert res["nview"] == 70_000


def test_search_then_select_all_takes_every_match(wb, big):
    listed = wb.column_values(big.id, 1, search="open", limit=1000)
    assert listed["truncated"] and listed["distinct"] == 60_000
    res = wb.set_filter(big.id, 1, {"search": "open"})
    assert res["nview"] == 60_000


def test_search_with_some_unticked(wb, big):
    res = wb.set_filter(big.id, 1, {"search": "OPEN", "exclude": ["open 3", "open 4"]})
    assert res["nview"] == 59_998


def test_search_escapes_like_wildcards(wb, big):
    assert wb.set_filter(big.id, 1, {"search": "%"})["nview"] == 0
    assert wb.column_values(big.id, 1, search="_")["distinct"] == 0


def test_filtered_rows_to_new_tab(wb, big):
    wb.set_filter(big.id, 1, {"exclude": [None]})
    new = wb.filtered_to_sheet(big.id)
    assert new.nrows == 70_000 and new.name == "Big (filtered)"
    assert [s.id for s in wb.sheets].index(new.id) == [s.id for s in wb.sheets].index(big.id) + 1
    assert [c.name for c in new.columns] == ["ID", "Status"]
    assert not new.view_table and not new.filters  # a plain tab, no filter of its own
    rows = wb.viewport(new.id, 0, 4, 0, 2)["cells"]
    assert [r[1] for r in rows[1:4]] == ["open 3", "open 4", "open 5"]  # header, then the visible rows
    # the original is untouched and still filtered
    assert wb.sheet(big.id).nview == 70_000 and wb.sheet(big.id).nrows == 100_000
    # a second copy gets its own name
    assert wb.filtered_to_sheet(big.id).name == "Big (filtered) (2)"


def test_filtered_to_new_tab_needs_a_filter(wb, big):
    from pysheets.engine.workbook import EngineError

    with pytest.raises(EngineError):
        wb.filtered_to_sheet(big.id)


def test_filtered_to_new_tab_undo(wb, big):
    wb.set_filter(big.id, 1, {"search": "closed"})
    n = len(wb.sheets)
    wb.filtered_to_sheet(big.id, "Closed")
    assert len(wb.sheets) == n + 1 and wb.sheets[-1].name == "Closed" and wb.sheets[-1].nrows == 10_000
    wb.undo()
    assert len(wb.sheets) == n


def test_filtered_to_new_tab_keeps_formula_results_as_values(wb, sales):
    wb.set_cell(sales.id, 0, 5, "Total")
    wb.set_cell(sales.id, 1, 5, "=D2*E2", fill="column")
    wb.set_filter(sales.id, 1, {"include": ["North"]})
    new = wb.filtered_to_sheet(sales.id)
    assert new.nrows == 250 and new.columns[5].name == "Total"
    src_rows = wb.viewport(sales.id, 1, 4, 0, 6)["cells"]  # filtered view: the North rows
    assert wb.viewport(new.id, 1, 4, 0, 6)["cells"] == src_rows
    assert not [f for f in wb.formulas.values() if f.sheet_id == new.id]  # values only
    wb.set_cell(sales.id, 1, 3, 1000)  # editing the source doesn't change the copy
    assert wb.viewport(new.id, 1, 2, 5, 6)["cells"][0][0] == src_rows[0][5]
