"""Send tabs to another file (new tabs / rows), and pull chosen columns and rows from one."""

import os
import sqlite3
import time

import pandas as pd
import pytest
from openpyxl import Workbook as XlBook
from openpyxl import load_workbook

from pysheets.api import dispatch
from pysheets.engine import io as IO
from pysheets.engine import transfer as T
from pysheets.engine.links import refresh, stale_file_links
from pysheets.engine.workbook import EngineError, Workbook


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    # remembered files go to a scratch folder, never the real profile
    monkeypatch.setenv("PYSHEETS_HOME", str(tmp_path / "home"))


@pytest.fixture
def sales(wb):
    sh = wb.add_sheet("Sales", record=False)
    wb.set_range(
        sh.id,
        0,
        0,
        [
            ["Region", "Amount", "Code"],
            ["North", 10, "X07"],
            ["South", 20, "X08"],
            ["North", 30, "X09"],
            ["East", 5, "X10"],
        ],
    )
    wb.set_cell(sh.id, 1, 3, "=B2*2")  # a formula: its value is sent
    return sh


def cells(wb, sh, rows=None, cols=None):
    return wb.viewport(sh.id, 0, rows or sh.nrows + 1, 0, cols or len(sh.columns))["cells"]


def reopen(path):
    t = Workbook()
    IO.open_workbook(t, str(path))
    return t


# ===================================================================== send


def test_send_tab_to_pysheets_as_new_tab_and_recalc_there(wb, sales, tmp_path):
    path = tmp_path / "master.pysheets"
    other = Workbook()
    main = other.add_sheet("Main", record=False)
    other.set_range(main.id, 0, 0, [["total"]])
    other.set_cell(main.id, 1, 0, "=SUM(Sales!B:B)")  # refers to a tab the file doesn't have yet
    IO.save_workbook(other, str(path))
    other.close()

    res = T.send(wb, str(path), [sales.id])
    assert res["added"] == ["Sales"] and res["rows"] == 4

    t = reopen(path)
    try:
        assert [s.name for s in t.sheets] == ["Main", "Sales"]
        got = t.get_sheet("Sales")
        rows = cells(t, got, 5, 4)
        assert rows[0] == ["Region", "Amount", "Code", None]
        assert rows[1] == ["North", 10, "X07", 20]  # the formula arrives as its value
        assert not [f for f in t.formulas.values() if f.sheet_id == got.id]
        assert t.get_cell(main.id, 1, 0)["value"] == 65  # the file's formula sees the new tab
    finally:
        t.close()

    # again: the name is taken, so the tab is added as "Sales (2)"
    assert T.send(wb, str(path), [sales.id])["added"] == ["Sales (2)"]
    # replace: the tab with that name is replaced in place, the others stay
    wb.set_cell(sales.id, 2, 1, "100")
    res = T.send(wb, str(path), [sales.id], mode="replace")
    assert res["replaced"] == ["Sales"] and res["added"] == []
    t = reopen(path)
    try:
        assert [s.name for s in t.sheets] == ["Main", "Sales", "Sales (2)"]
        assert t.get_cell(t.get_sheet("Sales").id, 2, 1)["value"] == 100
        assert t.get_cell(main.id, 1, 0)["value"] == 145
    finally:
        t.close()


def test_send_filtered_rows_and_several_tabs_with_new_name(wb, sales, tmp_path):
    path = tmp_path / "out.pysheets"
    wb.set_filter(sales.id, 0, {"include": ["North"]})
    other = wb.add_sheet("Notes", record=False)
    wb.set_range(other.id, 0, 0, [["note"], ["hi"]])

    res = T.send(wb, str(path), [sales.id], visible_only=True, name="North only")
    assert res["added"] == ["North only"] and res["rows"] == 2
    res = T.send(wb, str(path), [sales.id, other.id])  # a new file, two tabs
    assert res["added"] == ["Sales", "Notes"]
    t = reopen(path)
    try:
        north = t.get_sheet("North only")
        assert cells(t, north, 3, 3) == [
            ["Region", "Amount", "Code"],
            ["North", 10, "X07"],
            ["North", 30, "X09"],
        ]
        assert north.nrows == 2  # only the rows the filter showed
        assert t.get_sheet("Sales").nrows == sales.nrows  # without the filter switch: every row
    finally:
        t.close()


def test_send_to_excel_keeps_other_sheets_and_writes_text_as_text(wb, sales, tmp_path):
    path = tmp_path / "book.xlsx"
    xb = XlBook()
    xb.active.title = "Summary"
    xb.active["A1"] = "keep me"
    xb.active["B1"] = "=1+1"
    xb.save(path)
    wb.set_cell(sales.id, 4, 0, "'=not a formula")  # text that looks like a formula
    assert wb.get_cell(sales.id, 4, 0)["value"] == "=not a formula"

    res = T.send(wb, str(path), [sales.id])
    assert res["tabs"] == ["Sales"]
    book = load_workbook(path)
    assert book.sheetnames == ["Summary", "Sales"]
    assert book["Summary"]["A1"].value == "keep me" and book["Summary"]["B1"].value == "=1+1"
    ws = book["Sales"]
    assert [c.value for c in ws[1]] == ["Region", "Amount", "Code", "D"]
    assert ws["A1"].font.b
    assert [c.value for c in ws[2]] == ["North", 10, "X07", 20]
    assert ws.freeze_panes == "A2"
    assert ws["A5"].value == "=not a formula" and ws["A5"].data_type == "s"

    # keep both, then replace: the replaced sheet stays where it was
    T.send(wb, str(path), [sales.id])
    wb.set_cell(sales.id, 2, 1, "99")
    T.send(wb, str(path), [sales.id], mode="replace")
    book = load_workbook(path)
    assert book.sheetnames == ["Summary", "Sales", "Sales (2)"]
    assert book["Sales"]["B3"].value == 99


def test_send_to_csv_appends_by_header_and_leaves_existing_rows_alone(wb, sales, tmp_path):
    path = tmp_path / "log.csv"
    path.write_text("code;region;AMOUNT;note\n001;West;7;first\n")
    wb.set_filter(sales.id, 0, {"include": ["North"]})

    info = T.send_info(str(path))
    assert info["kind"] == "table" and info["columns"] == ["code", "region", "AMOUNT", "note"]
    res = T.send(wb, str(path), [sales.id], visible_only=True)
    assert res["appended"] and res["rows"] == 2 and res["added_columns"] == ["D"]
    lines = path.read_text().splitlines()
    assert lines[0] == "code;region;AMOUNT;note;D"  # same delimiter, new column at the right
    assert lines[1] == "001;West;7;first;"  # untouched ("001" stays "001")
    assert lines[2:] == ["X07;North;10;;20", "X09;North;30;;"]  # numbers read as they look

    res = T.send(wb, str(path), [sales.id], mode="replace")
    assert not res["appended"]
    assert path.read_text().splitlines()[:2] == ["Region;Amount;Code;D", "North;10.0;X07;20.0"]

    with pytest.raises(EngineError, match="single table"):
        T.send(wb, str(path), [sales.id, wb.add_sheet("Other", record=False).id])


def test_send_csv_without_header_and_new_tsv(wb, sales, tmp_path):
    path = tmp_path / "plain.csv"
    path.write_text("West,1,000\n")
    T.send(wb, str(path), [sales.id])
    lines = path.read_text().splitlines()
    # no header row is added to a file that has none; columns line up by position
    assert lines[0] == "West,1,000,"
    assert lines[1] == "North,10,X07,20"

    tsv = tmp_path / "new.tsv"  # a file that doesn't exist yet is created
    T.send(wb, str(tsv), [sales.id])
    assert tsv.read_text().splitlines()[0] == "Region\tAmount\tCode\tD"


def test_send_to_parquet_and_json_append(wb, sales, tmp_path):
    pq = tmp_path / "data.parquet"
    pd.DataFrame({"Region": ["West"], "Amount": [1], "Code": ["x"]}).to_parquet(pq)
    T.send(wb, str(pq), [sales.id])
    df = pd.read_parquet(pq)
    assert list(df["Region"]) == ["West", "North", "South", "North", "East"]
    assert list(df["Amount"]) == [1, 10, 20, 30, 5]  # integers widened to numbers with decimals
    assert "D" in df.columns

    js = tmp_path / "data.json"
    js.write_text('[{"Region": "West", "Amount": 1}]')
    T.send(wb, str(js), [sales.id])
    df = pd.read_json(js)
    assert list(df["Region"]) == ["West", "North", "South", "North", "East"]


def test_send_refuses_unsupported_and_own_file(wb, sales, tmp_path):
    with pytest.raises(EngineError, match="Save that file as Excel"):
        T.send(wb, str(tmp_path / "old.xls"), [sales.id])
    with pytest.raises(EngineError, match="can't send data"):
        T.send(wb, str(tmp_path / "notes.docx"), [sales.id])
    own = tmp_path / "own.pysheets"
    IO.save_workbook(wb, str(own))
    with pytest.raises(EngineError, match="open in this window"):
        T.send(wb, str(own), [sales.id])


def test_send_rpc_and_recent_destinations(wb, sales, tmp_path):
    path = tmp_path / "log.csv"
    path.write_text("Region,Amount\n")
    out = dispatch(wb, "send.run", {"path": str(path), "sheet": sales.id})
    assert out["ok"], out
    assert out["result"]["rows"] == 4
    recent = dispatch(wb, "transfer.recent", {})["result"]
    assert [e["book"] for e in recent["send"]] == ["log.csv"]
    assert recent["send"][0]["mode"] == "append"
    out = dispatch(wb, "transfer.forget", {"kind": "send", "path": str(path)})
    assert out["result"]["items"] == []
    bad = dispatch(wb, "send.run", {"path": str(tmp_path / "x.doc"), "sheet": sales.id})
    assert not bad["ok"] and "can't send" in bad["error"]


# ===================================================================== pull


@pytest.fixture
def excel(tmp_path):
    path = tmp_path / "master.xlsx"
    with pd.ExcelWriter(path) as xw:
        pd.DataFrame(
            {
                "ID": ["A-1", "A-2", "A-3", "A-4", "A-5"],
                "Region": ["North", "South", "North", "East", "North"],
                "Status": ["open", "closed", "open", "open", "closed"],
                "Amount": [100, 250, 75, 40, 10],
            }
        ).to_excel(xw, sheet_name="Jan", index=False)
        pd.DataFrame({"id": ["B-1"], "region": ["North"], "Status": ["open"], "Amount": [5]}).to_excel(
            xw, sheet_name="Feb", index=False
        )
    return path


def test_pull_tabs_fields_values_and_preview(wb, excel):
    info = T.pull_tabs(str(excel))
    assert info["tabs"] == ["Jan", "Feb"] and info["kind"] == "excel"
    fields = T.pull_fields(wb, str(excel), ["Jan"])["fields"]
    assert [f["name"] for f in fields] == ["ID", "Region", "Status", "Amount", "Source tab"]
    vals = T.pull_values(wb, str(excel), ["Jan"], "REGION")["values"]
    assert vals == [["East", 1], ["North", 3], ["South", 1]]
    pv = T.pull_preview(
        wb,
        str(excel),
        ["Jan"],
        {
            "columns": ["AMOUNT", "ID"],
            "conditions": [
                {"field": "REGION", "op": "in", "values": ["North", "East"]},
                {"field": "AMOUNT", "op": "gte", "value": "40"},
            ],
            "sort": [{"field": "AMOUNT", "desc": True}],
        },
    )
    assert pv["labels"] == ["Amount", "ID"]
    assert pv["rows"] == [[100, "A-1"], [75, "A-3"], [40, "A-4"]] and pv["total"] == 3


def test_pull_into_new_tab_is_linked_and_refreshes(wb, excel, tmp_path):
    spec = {"columns": ["ID", "AMOUNT"], "conditions": [{"field": "STATUS", "op": "eq", "value": "open"}]}
    r = T.pull_run(wb, str(excel), ["Jan"], spec)
    assert r["name"] == "Jan" and r["rows"] == 3 and r["linked"]
    sh = wb.sheet(r["sheet"])
    assert cells(wb, sh, 4, 2) == [["ID", "Amount"], ["A-1", 100], ["A-3", 75], ["A-4", 40]]
    assert sh.link["kind"] == "pull" and sh.link["tabs"] == ["Jan"] and sh.link["book"] == "master.xlsx"
    assert wb.undo_stack[-1]["label"] == "Pull from file"

    # a column added by hand survives a refresh, and formulas over the tab follow the new data
    wb.set_range(sh.id, 0, 2, [["Checked"], ["yes"]])
    main = wb.add_sheet("Main", record=False)
    wb.set_cell(main.id, 1, 0, f"=SUM('{sh.name}'!B:B)")
    assert wb.get_cell(main.id, 1, 0)["value"] == 215

    time.sleep(0.05)
    with pd.ExcelWriter(excel) as xw:
        pd.DataFrame(
            {"ID": ["A-1", "A-9"], "Region": ["North", "West"], "Status": ["open", "open"], "Amount": [1, 2]}
        ).to_excel(xw, sheet_name="Jan", index=False)
    os.utime(excel, (time.time() + 5, time.time() + 5))
    assert sh.id in stale_file_links(wb)
    out = refresh(wb, sh.id)
    assert out["rows"] == 2
    assert cells(wb, sh, 3, 3) == [["ID", "Amount", "Checked"], ["A-1", 1, "yes"], ["A-9", 2, None]]
    assert wb.get_cell(main.id, 1, 0)["value"] == 3
    assert sh.id not in stale_file_links(wb)


def test_editing_a_pull_keeps_what_was_added_on_the_tab(wb, excel):
    r = T.pull_run(wb, str(excel), ["Jan"], {"columns": ["ID", "REGION", "AMOUNT"]})
    sh = wb.sheet(r["sheet"])
    wb.set_range(sh.id, 0, 3, [["Checked"], ["yes"]])
    wb.set_cell(sh.id, 1, 4, "=C2*2")  # next to the data: Amount of A-1, twice
    assert wb.get_cell(sh.id, 1, 4)["value"] == 200

    # new settings: Region dropped, Status added, Amount first, only North rows
    spec = {
        "columns": ["AMOUNT", "ID", "STATUS"],
        "conditions": [{"field": "REGION", "op": "eq", "value": "North"}],
    }
    out = T.pull_run(wb, str(excel), ["Jan"], spec, {"kind": "replace", "sheet": sh.id})
    assert out["sheet"] == sh.id and out["rows"] == 3
    # pulled columns in the new order where pulled columns were; a new one goes at the right
    assert cells(wb, sh, 2, 5) == [
        ["Amount", "ID", "Checked", None, "Status"],
        [100, "A-1", "yes", 200, "open"],
    ]
    # the formula followed the Amount column
    assert wb.get_cell(sh.id, 1, 3)["input"] == "=A2*2"
    assert sh.link["spec"]["columns"] == ["AMOUNT", "ID", "STATUS"] and sh.link["rows"] == 3
    assert not wb.undo_stack  # like a Refresh


def test_pull_stacks_tabs_and_writes_to_existing_tabs(wb, excel, sales):
    r = T.pull_run(wb, str(excel), ["Jan", "Feb"], {"columns": ["ID", "REGION", "__source"]}, linked=False)
    sh = wb.sheet(r["sheet"])
    assert r["name"] == "master" and not r["linked"] and sh.link is None
    rows = cells(wb, sh, 7, 3)
    assert rows[0] == ["ID", "Region", "Source tab"]
    assert rows[-1] == ["B-1", "North", "Feb"]  # Feb's "id" / "region" line up with Jan's columns

    # add rows below another tab (columns matched by header)
    T.pull_run(
        wb,
        str(excel),
        ["Feb"],
        {"columns": ["REGION", "AMOUNT"]},
        {"kind": "append", "sheet": sales.id},
    )
    assert cells(wb, sales, 6, 2)[-1] == ["North", 5]
    # replace a tab's data; Undo brings it back
    T.pull_run(wb, str(excel), ["Feb"], None, {"kind": "replace", "sheet": sales.id})
    assert cells(wb, sales, 2, 4) == [["id", "region", "Status", "Amount"], ["B-1", "North", "open", 5]]
    assert sales.link["kind"] == "pull"
    wb.undo()
    assert cells(wb, sales, 2, 2) == [["Region", "Amount"], ["North", 10]]


def test_pull_from_pysheets_csv_and_sqlite(wb, tmp_path):
    other = Workbook()
    s = other.add_sheet("Prices", record=False)
    other.set_range(s.id, 0, 0, [["code", "price"], ["A", 1], ["B", 2]])
    other.set_cell(s.id, 1, 2, "=B2*10")
    path = tmp_path / "prices.pysheets"
    IO.save_workbook(other, str(path))
    other.close()
    assert T.pull_tabs(str(path))["tabs"] == ["Prices"]
    r = T.pull_run(wb, str(path), ["Prices"], {"conditions": [{"field": "CODE", "op": "eq", "value": "b"}]})
    assert cells(wb, wb.sheet(r["sheet"]), 2, 3) == [["code", "price", "Column C"], ["B", 2, None]]

    csv = tmp_path / "people.csv"
    csv.write_text("name,age\nAna,31\nBo,42\nCy,19\n")
    assert T.pull_tabs(str(csv))["tabs"] == ["people"]
    r = T.pull_run(
        wb,
        str(csv),
        ["people"],
        {"columns": ["NAME"], "conditions": [{"field": "AGE", "op": "gt", "value": "20"}]},
    )
    assert r["name"] == "people" and cells(wb, wb.sheet(r["sheet"]), 3, 1) == [["name"], ["Ana"], ["Bo"]]

    db = tmp_path / "shop.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE orders (id INTEGER, total REAL)")
    con.execute("CREATE TABLE customers (name TEXT)")
    con.executemany("INSERT INTO orders VALUES (?, ?)", [(1, 9.5), (2, 20.0)])
    con.commit()
    con.close()
    assert sorted(T.pull_tabs(str(db))["tabs"]) == ["customers", "orders"]
    r = T.pull_run(wb, str(db), ["orders"], {"conditions": [{"field": "TOTAL", "op": "gt", "value": "10"}]})
    assert cells(wb, wb.sheet(r["sheet"]), 2, 2) == [["id", "total"], [2, 20.0]]

    with pytest.raises(EngineError, match="not in shop.sqlite"):
        T.pull_fields(wb, str(db), ["nope"])
    with pytest.raises(EngineError, match="File not found"):
        T.pull_tabs(str(tmp_path / "missing.csv"))


def test_pull_rpc_stages_and_closes(wb, excel):
    base = {"path": str(excel), "tabs": ["Jan"]}
    out = dispatch(wb, "pull.fields", base)
    assert out["ok"], out
    assert str(excel) in wb._pull_stages
    out = dispatch(wb, "pull.preview", {**base, "spec": {"columns": ["ID"]}, "limit": 2})
    assert out["result"]["rows"] == [["A-1"], ["A-2"]] and out["result"]["total"] == 5
    out = dispatch(
        wb, "pull.run", {**base, "spec": {"columns": ["ID"]}, "dest": {"kind": "new", "name": "Jan IDs"}}
    )
    assert out["ok"], out
    assert any(s["name"] == "Jan IDs" and s["link"]["kind"] == "pull" for s in out["info"]["sheets"])
    assert dispatch(wb, "transfer.recent", {})["result"]["pull"][0]["tabs"] == ["Jan"]
    dispatch(wb, "pull.close", {"path": str(excel)})
    assert not wb._pull_stages
    # a changed header choice reads the file again
    dispatch(wb, "pull.fields", {**base, "header": False})
    assert wb._pull_stages[str(excel)].header is False
    fields = dispatch(wb, "pull.fields", {**base, "header": False})["result"]["fields"]
    assert fields[0]["name"] == "Column A"
