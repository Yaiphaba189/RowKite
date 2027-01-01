"""The engine works on plain words and rules, so most cases need no PDF."""

import json

import pytest
from reportlab.pdfgen import canvas

from rowkite import from_dict, iter_tables, to_json
from rowkite.engine import find_tables, merge_rules
from rowkite.layout import Layout, Word


def words(rows, xs, top=10, step=20, size=10):
    result = []
    for r, row in enumerate(rows):
        for x, text in zip(xs, row):
            if text:
                y = top + r * step
                result.append(Word(x, y, x + 5 * len(text), y + size, text))
    return result


def box(x0, top, x1, bottom):
    return [(top, x0, x1), (bottom, x0, x1)], [(x0, top, bottom), (x1, top, bottom)]


def page(found, horizontal=(), vertical=(), **kwargs):
    return Layout(1, (0, 0, 600, 800), found, list(horizontal), list(vertical), **kwargs)


def text(layout):
    return [list(t.rows()) for t in find_tables(layout)]


ROWS = [["Item", "In", "Out"], ["Mug", "12", "5"], ["Tote", "30", "8"], ["Pad", "7", "1"]]


def test_dashes_and_double_strokes_become_one_rule():
    found = merge_rules([(10, 0, 20), (10.5, 22, 50), (11, 0, 50), (30, 0, 50)])
    assert [(a, b) for _, a, b in found] == [(0, 50), (0, 50)]


def test_ruled_table_with_a_merged_cell():
    h = [(0, 0, 300), (25, 100, 300), (50, 0, 300)]
    v = [(0, 0, 50), (100, 0, 50), (200, 25, 50), (300, 0, 50)]
    found = [
        Word(10, 8, 40, 18, "Item"),
        Word(110, 8, 160, 18, "Movement"),
        Word(110, 33, 130, 43, "12"),
        Word(210, 33, 230, 43, "5"),
    ]
    assert text(page(found, h, v)) == [
        [["Item", "Movement", None], [None, "12", "5"]]
    ]


def test_borderless_table():
    assert text(page(words(ROWS, (10, 120, 220)))) == [ROWS]


def test_columns_without_inner_borders_are_split():
    h, v = box(0, 0, 320, 90)
    v.append((100, 0, 90))
    assert text(page(words(ROWS, (10, 120, 220)), h, v)) == [ROWS]


def test_wrapped_header_stays_in_one_row():
    rows = [["Item", "Goods", "Goods"], ["", "received", "shipped"]] + ROWS[1:]
    found = text(page(words(rows, (10, 120, 220), step=15)))
    assert found[0][0] == ["Item", "Goods\nreceived", "Goods\nshipped"]


def test_paragraphs_and_charts_are_ignored():
    line = "These words form an ordinary paragraph of text in a report".split()
    prose = []
    for r in range(6):
        x = 20
        for word in line:
            prose.append(Word(x, 20 + 14 * r, x + 5 * len(word), 30 + 14 * r, word))
            x += 5 * len(word) + 3
    assert find_tables(page(prose)) == []
    axis = [Word(10, 20 * r, 25, 20 * r + 9, str(100 * r)) for r in range(8)]
    axis += [Word(60 * c, 170, 60 * c + 20, 179, str(2000 + c)) for c in range(1, 8)]
    assert find_tables(page(axis)) == []


def test_empty_page():
    assert find_tables(page([])) == []


def test_overlapping_boxes_still_make_a_valid_grid(overlap_pdf):
    tables = list(iter_tables(overlap_pdf, strategy="rowkite"))
    assert [t.page for t in tables] == [1, 2]
    for table in tables:
        owners = [c for row in table.grid() for c in row]
        assert None not in owners


def test_demo_matches_pdfplumber(demo):
    from importlib.resources import files

    with files("rowkite").joinpath("demo.pdf").open("rb") as pdf:
        own = list(iter_tables(pdf, strategy="rowkite"))
    assert [list(t.rows()) for t in own] == [list(t.rows()) for t in demo]
    assert all(0 < c.confidence <= 1 for t in own for c in t.cells)


def test_confidence_survives_json(grid_pdf):
    table = next(iter_tables(grid_pdf, strategy="rowkite"))
    item = json.loads(to_json([table]))["tables"][0]
    assert from_dict(item) == table
    item["cells"][0]["confidence"] = 2
    with pytest.raises(ValueError, match="confidence"):
        from_dict(item)


def test_engine_rejects_pdfplumber_options(grid_pdf):
    with pytest.raises(ValueError, match="pdfplumber"):
        list(iter_tables(grid_pdf, strategy="rowkite", tolerance=1))
    with pytest.raises(ValueError, match="rowkite strategy"):
        list(iter_tables(grid_pdf, ocr="auto"))


def test_text_crossing_a_border_is_split(tmp_path):
    path = tmp_path / "tight.pdf"
    c = canvas.Canvas(str(path), pagesize=(300, 200))
    c.setFont("Courier", 10)
    for y in (100, 120, 140):
        c.line(20, y, 140, y)
    for x in (20, 80, 140):
        c.line(x, 100, x, 140)
    c.drawString(62, 126, "123456")  # Six points per character, border after 123.
    c.drawString(25, 106, "a")
    c.drawString(85, 106, "b")
    c.save()
    table = next(iter_tables(path, strategy="rowkite"))
    assert list(table.rows()) == [["123", "456"], ["a", "b"]]


def test_narrow_marks_keep_a_valid_span():
    """An OCR speck on a column boundary once produced an empty span."""
    found = words(ROWS, (10, 120, 220)) + [
        Word(x, 90, x + 1, 100, "|") for x in (62, 82.5, 85, 100, 177, 180)
    ]
    for table in find_tables(page(found)):
        assert all(c.colspan > 0 and c.rowspan > 0 for c in table.cells)


@pytest.mark.parametrize("seed", [*range(40), 167, 826, 1081])
def test_random_layouts_always_give_complete_grids(seed):
    import random

    pick = random.Random(seed)
    spots = [pick.uniform(0, 400) for _ in range(6)]
    found, h, v = [], [], []
    for _ in range(pick.randint(5, 90)):
        x = pick.choice(spots) + pick.uniform(-4, 4)
        y = 14 * pick.randint(0, 25) + pick.uniform(-2, 2)
        size = pick.choice([0.5, 6, 20, 60, 180])
        found.append(Word(x, y, x + size, y + pick.choice([3, 9, 12]), pick.choice(["7", "ab", "1.5", "|"])))
    for _ in range(pick.randint(0, 25)):
        a, b = sorted(pick.uniform(0, 400) for _ in range(2))
        h.append((pick.choice(spots), a, b + 1))
        v.append((pick.choice(spots), a, b + 1))
    for table in find_tables(page(found, h, v, shaded=spots[:3], ocr=seed % 2 == 0)):
        assert all(owner is not None for row in table.grid() for owner in row)
        assert all(0 <= c.confidence <= 1 for c in table.cells)
        for c in table.cells:
            assert c.bbox[0] < c.bbox[2] and c.bbox[1] < c.bbox[3]
