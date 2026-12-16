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
