"""Opening Excel / CSV files as the workbook, saving them back in their own format,
and exporting a chosen set of tabs."""

import pytest
from conftest import val

from pysheets import api
from pysheets.engine import io as IO
from pysheets.engine.workbook import EngineError, Workbook


def _xlsx(wb, sales, tmp_path, name="book.xlsx"):
    wb.add_sheet("Notes")
    p = str(tmp_path / name)
    IO.export(wb, p, "xlsx", "all")
    return p


def test_open_excel_then_save_keeps_xlsx(wb, sales, tmp_path):
    p = _xlsx(wb, sales, tmp_path)
    other = Workbook()
    try:
        res = IO.open_file(other, p)
        assert res["path"] == p
        assert [s.name for s in other.sheets] == ["Sales", "Notes"]  # no leftover blank Sheet1
        assert other.path == p and other.title == "book" and not other.dirty
        assert other.info()["format"] == "xlsx"
        assert not other.undo_stack
        sh = other.sheets[0]
        other.set_cell(sh.id, 1, 1, "Changed")
        out = api.dispatch(other, "workbook.save", {})
        assert out["ok"], out
        assert other.path == p and not other.dirty
        # the file on disk is still Excel and has the edit
        again = Workbook()
        try:
            IO.open_file(again, p)
            assert val(again, again.sheets[0], 1, 1) == "Changed"
            assert again.sheets[0].nrows == 1000
        finally:
            again.close()
    finally:
        other.close()


def test_open_keeps_sheet1_name(tmp_path):
    src = Workbook()
    try:
        src.sheet_from_sql("Sheet1", "SELECT range AS n FROM range(3)", record=False)
        p = str(tmp_path / "plain.xlsx")
        IO.export(src, p, "xlsx", "all")
    finally:
        src.close()
    wb = Workbook()
    try:
        IO.open_file(wb, p)
        assert [s.name for s in wb.sheets] == ["Sheet1"]
    finally:
        wb.close()


def test_partial_excel_open_does_not_overwrite(wb, sales, tmp_path):
    p = _xlsx(wb, sales, tmp_path)
    other = Workbook()
    try:
        res = IO.open_file(other, p, {"sheets": ["Sales"]})
        assert res["path"] is None and other.path is None
        assert other.title == "book"
    finally:
        other.close()


def test_csv_save_keeps_delimiter_and_header(tmp_path):
    p = tmp_path / "semi.csv"
    p.write_text("a;b\n1;x\n2;y\n")
    wb = Workbook()
    try:
        IO.open_file(wb, str(p))
        assert wb.path == str(p)
        wb.set_cell(wb.sheets[0].id, 1, 1, "z")
        IO.save_as(wb, wb.path)
        assert p.read_text().splitlines() == ["a;b", "1;z", "2;y"]
    finally:
        wb.close()


def test_csv_without_header_saves_without_header(tmp_path):
    p = tmp_path / "nohdr.csv"
    p.write_text("1,2\n3,4\n")
    wb = Workbook()
    try:
        IO.open_file(wb, str(p), {"header": False})
        IO.save_as(wb, wb.path)
        assert p.read_text().splitlines() == ["1,2", "3,4"]
    finally:
        wb.close()


def test_single_tab_formats_refuse_many_tabs(wb, sales, tmp_path):
    wb.add_sheet("Other")
    with pytest.raises(EngineError, match="single tab"):
        IO.save_as(wb, str(tmp_path / "x.csv"))
    assert not (tmp_path / "x.csv").exists()


def test_unwritable_format_is_refused(wb, sales, tmp_path):
    with pytest.raises(EngineError, match="can't write"):
        IO.save_as(wb, str(tmp_path / "x.xls"))


def test_save_as_switches_formats(wb, sales, tmp_path):
    x = str(tmp_path / "a.xlsx")
    IO.save_as(wb, x)
    assert wb.path == x and wb.info()["format"] == "xlsx"
    n = str(tmp_path / "a.pysheets")
    IO.save_as(wb, n)
    assert wb.path == n and wb.info()["format"] == "pysheets"


def test_save_rpc_uses_format_and_extension(wb, sales, tmp_path):
    run = api.dispatch
    p = str(tmp_path / "rpc.xlsx")
    out = run(wb, "workbook.save", {"path": p})
    assert out["ok"], out
    assert out["result"]["format"] == "xlsx" and wb.path == p
    out = run(wb, "workbook.save", {"path": str(tmp_path / "plain")})
    assert out["ok"] and out["result"]["path"].endswith("plain.pysheets")
    out = run(wb, "workbook.save", {"path": str(tmp_path / "old.xls")})
    assert not out["ok"] and "can't write" in out["error"]


def test_export_chosen_tabs(wb, sales, tmp_path):
    wb.add_sheet("Skip")
    keep = wb.sheet_from_sql("Keep", "SELECT range AS n FROM range(3)", record=False)
    p = str(tmp_path / "picked.xlsx")
    IO.export(wb, p, "xlsx", "sheets", sheet_ids=[keep.id, sales.id])
    prev = IO.preview(wb, p)
    assert [t["name"] for t in prev["tables"]] == ["Sales", "Keep"]  # tab order, not pick order
    csvs = IO.export(wb, str(tmp_path / "p.csv"), "csv", "sheets", sheet_ids=[sales.id, keep.id])
    assert len(csvs["files"]) == 2
