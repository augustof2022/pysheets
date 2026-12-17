"""File dialog filters must pass pywebview's check, or the dialog never opens."""

from webview.util import parse_file_type

from pysheets.api import _file_types


def test_save_as_filters_are_valid():
    types = _file_types(
        [
            "PySheets workbook (*.pysheets)",
            "Excel workbook (*.xlsx)",
            "CSV (comma-separated) (*.csv)",
            "TSV (tab-separated) (*.tsv)",
            "Parquet (*.parquet)",
            "JSON (*.json)",
        ],
        ("All files (*.*)",),
    )
    assert len(types) == 6
    assert types[2] == "CSV comma separated (*.csv)"
    for t in types:
        parse_file_type(t)  # raises ValueError on an invalid filter


def test_default_and_multi_extension_filters_pass_through():
    multi = "Spreadsheets (*.pysheets;*.xlsx;*.csv)"
    assert _file_types(None, (multi, "All files (*.*)")) == (multi, "All files (*.*)")
    assert _file_types([multi], ()) == (multi,)


def test_unusable_filters_fall_back_to_default():
    assert _file_types(["no pattern here"], ("All files (*.*)",)) == ("All files (*.*)",)
