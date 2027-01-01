import json

import pytest

from rowkite import (
    GeometryError,
    from_cells,
    from_dict,
    iter_tables,
    stitch,
    to_csv,
    to_html,
    to_json,
    to_markdown,
    to_xlsx,
)


def test_spans_and_blanks_stay_distinct():
    table = from_cells(
        [((0, 0, 20, 10), "Top"), ((0, 10, 10, 20), "a"), ((10, 10, 20, 20), "")]
    )
    assert list(table.rows()) == [["Top", None], ["a", ""]]
    assert list(table.rows(fill=True)) == [["Top", "Top"], ["a", ""]]


def test_overlap_is_rejected():
    with pytest.raises(GeometryError, match="overlap"):
        from_cells([((0, 0, 10, 10), ""), ((5, 0, 15, 10), "")])


def test_demo_join_keeps_sources(demo):
    table = stitch(demo, header_rows=2)
    assert (table.nrows, table.ncols) == (12, 5)
    assert table.audit()["warnings"] == []
    mug = next(c for c in table.cells if c.text == "Stoneware mug")
    assert mug.page == 2


def test_join_rejects_header_crossing(demo):
    with pytest.raises(GeometryError, match="header boundary"):
        stitch(demo, header_rows=1)


def test_json_round_trip(demo):
    data = json.loads(to_json(demo))
    assert [from_dict(t) for t in data["tables"]] == demo


def test_exports(demo):
    assert "Stationery,Field notebook,120,43,77" in to_csv(demo[0], fill=True)
    assert to_markdown(demo).count("### Table") == 2
    assert to_xlsx(demo, include_sources=True).startswith(b"PK")


def test_html_escapes_script_content():
    table = from_cells([((0, 0, 10, 10), "</script><script>alert(1)</script>")])
    assert "<script>alert(1)" not in to_html([table])


def test_overlap_raises_by_default(overlap_pdf):
    with pytest.raises(GeometryError):
        list(iter_tables(overlap_pdf))


def test_on_error_continues(overlap_pdf):
    seen = []
    tables = list(iter_tables(overlap_pdf, on_error=lambda *a: seen.append(a)))
    assert [t.page for t in tables] == [2]
    assert [(page, number) for page, number, _ in seen] == [(1, 1)]


def test_auto_tries_the_next_strategy(overlap_pdf):
    tables = list(iter_tables(overlap_pdf, strategy="auto"))
    assert [(t.page, t.sources[0].strategy) for t in tables] == [
        (1, "lines_strict"),
        (2, "lines"),
    ]


def test_auto_raises_when_no_strategy_is_valid(overlap_pdf, monkeypatch):
    def broken(*args, **kwargs):
        raise GeometryError("broken")

    monkeypatch.setattr("rowkite.reader.from_pdfplumber", broken)
    with pytest.raises(GeometryError, match="broken"):
        list(iter_tables(overlap_pdf, strategy="auto"))


@pytest.mark.parametrize(
    "item, message",
    [
        ({}, "missing 'sources'"),
        ([], "table object"),
        ({"sources": 1}, "list of objects"),
        ({"sources": [{"page": 1, "number": 1, "bbox": None}]}, "rectangle"),
    ],
)
def test_bad_records_are_explained(item, message):
    with pytest.raises(ValueError, match=message):
        from_dict(item)
