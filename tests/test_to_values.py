"""Convert formulas to values: keep what the cells show, drop the formulas (copy, paste values)."""

import pytest
from conftest import grid, val


@pytest.fixture
def sheet(wb):
    sh = wb.add_sheet("S", record=False)
    rows = [["Key", "Num", "Out"]] + [[f"k{r}", str(r), ""] for r in range(1, 7)]
    wb.set_range(sh.id, 0, 0, rows)
    return sh


def formulas(wb, sh):
    return [f for f in wb.formulas.values() if f.sheet_id == sh.id]


def out(wb, sh):
    return [r[0] for r in grid(wb, sh, 1, 7, 2, 3)]


def test_whole_column_keeps_values_and_stops_recalculating(wb, sheet):
    wb.set_cell(sheet.id, 1, 2, "=B2*10", fill="column")
    assert out(wb, sheet) == [10, 20, 30, 40, 50, 60]
    res = wb.formulas_to_values(sheet.id, 0, 2, sheet.nrows, 2)
    assert res["converted"] == 1
    assert formulas(wb, sheet) == []
    assert out(wb, sheet) == [10, 20, 30, 40, 50, 60]
    wb.set_cell(sheet.id, 1, 1, "7")  # the source changes, the value stays
    assert val(wb, sheet, 1, 2) == 10
    assert wb.get_cell(sheet.id, 1, 2).get("formula") is None


def test_undo_brings_the_formulas_back(wb, sheet):
    wb.set_cell(sheet.id, 1, 2, "=B2*10", fill="column")
    wb.formulas_to_values(sheet.id, 0, 2, sheet.nrows, 2)
    assert wb.undo_stack[-1]["label"] == "Convert to values"
    wb.undo()
    assert len(formulas(wb, sheet)) == 1
    wb.set_cell(sheet.id, 1, 1, "7")
    assert val(wb, sheet, 1, 2) == 70


def test_part_of_a_column_formula(wb, sheet):
    wb.set_cell(sheet.id, 1, 2, "=B2*10", fill="column")
    wb.formulas_to_values(sheet.id, 2, 2, 3, 2)  # rows 3-4 only
    wb.set_range(sheet.id, 1, 1, [["1"], ["8"], ["8"], ["8"], ["8"], ["8"]])
    # rows 3 and 4 keep their old values, the rest still follow column B
    assert out(wb, sheet) == [10, 20, 30, 80, 80, 80]


def test_filter_result_is_kept_whole(wb, sheet):
    wb.set_cell(sheet.id, 0, 4, '=FILTER(A1:B7, B1:B7<>"3")')
    before = grid(wb, sheet, 0, 7, 4, 6)
    # select one cell inside the spilled result, not the formula cell
    res = wb.formulas_to_values(sheet.id, 3, 5, 3, 5)
    assert res["converted"] == 1
    assert formulas(wb, sheet) == []
    assert grid(wb, sheet, 0, 7, 4, 6) == before
    wb.set_cell(sheet.id, 1, 0, "changed")
    assert grid(wb, sheet, 0, 7, 4, 6) == before


def test_filtered_view_converts_visible_rows_only(wb, sheet):
    wb.set_cell(sheet.id, 1, 2, "=B2*10", fill="column")
    wb.set_filter(sheet.id, 0, {"include": ["k2", "k4"]})
    wb.formulas_to_values(sheet.id, 1, 2, 2, 2, view=True)
    wb.toggle_filter(sheet.id, False)
    wb.set_range(sheet.id, 1, 1, [["5"]] * 6)
    assert out(wb, sheet) == [50, 20, 50, 40, 50, 50]


def test_nothing_to_convert(wb, sheet):
    n = len(wb.undo_stack)
    assert wb.formulas_to_values(sheet.id, 1, 0, 6, 1)["converted"] == 0
    assert len(wb.undo_stack) == n
