"""FILTER as a per-row lookup (``=FILTER(B:B, A:A=A2)`` filled down a column).

It used to compare every row with every row of the other range ("plain OR normalised"
equality, a nested loop): a few thousand rows took seconds and froze the app. Text
against text is now one key equality the database can hash-join, with the same matches.
"""

import itertools

from conftest import grid

from pysheets.formula import parser as P
from pysheets.formula.compiler import STR, S, _smart_key, compare, smart_eq


def test_key_equality_matches_the_old_comparison(wb):
    vals = [
        None,
        "",
        " ",
        "abc",
        "ABC",
        " abc ",
        "a  bc",
        "a bc",
        "00123",
        "123",
        "1,234",
        "1234",
        "\u00a0abc",
        "abc\u200b",
        "2026-01-31 00:00:00",
        "2026-01-31",
        "$5",
        "5",
        "TRUE",
        "\t",
    ]
    a, b = S("a", STR), S("b", STR)
    old = f"(coalesce({compare(a, b, '=').sql}, FALSE) OR coalesce({smart_eq(a, b)}, FALSE))"
    new = f"({_smart_key(a)} = {_smart_key(b)})"
    for x, y in itertools.product(vals, vals):
        o, n = wb.con.execute(
            f"SELECT {old}, {new} FROM (SELECT ?::VARCHAR AS a, ?::VARCHAR AS b)", [x, y]
        ).fetchone()
        assert o == n, (x, y)


def test_per_row_filter_finds_the_same_rows(wb):
    ref = wb.add_sheet("Ref", record=False)
    wb.set_range(ref.id, 0, 0, [["id", "url"], ["A1", "u1"], [" a2 ", "u2"], ["00123", "u3"], ["A1", "dup"]])
    main = wb.add_sheet("Main", record=False)
    wb.set_range(main.id, 0, 0, [["id"], ["a1"], ["A2"], ["123"], ["zz"], [""]])
    wb.set_cell(main.id, 1, 1, "=FILTER(Ref!B:B, Ref!A:A=A2)", fill="column")
    assert [r[0] for r in grid(wb, main, 1, 6, 1, 2)] == ["u1", "u2", "u3", None, None]


def test_text_comparison_compiles_to_one_equality(wb):
    sh = wb.add_sheet("S", record=False)
    wb.set_range(sh.id, 0, 0, [["k", "v"], ["a", "1"]])
    comp = wb._compiler(sh, 1, 2, "row")
    v = comp.compile(P.parse_formula("=FILTER(B:B, A:A=A2)"))
    sql = comp.to_scalar(v).sql
    assert " OR " not in sql
