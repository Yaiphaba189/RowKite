import hashlib
import io
import random

import pytest

from rowkite import iter_tables
from rowkite import recognize
from rowkite.engine import drop_leaders, find_tables, recognized_grid
from rowkite.layout import Layout, Region, Word


def words(*rows):
    return [Word(x, y, x + 5 * len(t), y + 10, t) for y, row in rows for x, t in row]


TEXT = words(
    (10, [(100, "2026")]),
    (30, [(10, "Rent"), (100, "12"), (160, "14")]),
    (50, [(10, "Power"), (100, "3"), (160, "4")]),
)


def region(score=0.99, spans=()):
    rows = [(0.99, (5, y, 200, y + 18)) for y in (6, 26, 46)]
    columns = [(0.99, (a, 6, b, 64)) for a, b in ((5, 90), (92, 150), (152, 200))]
    return Region(score, (5, 6, 200, 64), rows, columns, list(spans))


def layout(text=TEXT, **more):
    return Layout(1, (0, 0, 300, 300), list(text), **more)


def test_model_rows_and_columns_become_cells():
    merged = (0.9, (92, 6, 200, 24))
    table, = find_tables(layout(regions=[region(spans=[merged])]))
    assert table.sources[0].strategy == "rowkite/model"
    got = {(c.row, c.col, c.rowspan, c.colspan): c.text for c in table.cells}
    assert got[0, 1, 1, 2] == "2026"
    assert got[2, 0, 1, 1] == "Power" and got[2, 2, 1, 1] == "4"


def test_borders_avoid_the_text():
    grid = recognized_grid(region(), TEXT)
    assert all(not w.x0 < x < w.x1 for x in grid.xs for w in TEXT)


def test_unsure_model_does_not_invent_a_table():
    table, = find_tables(layout(regions=[region(score=0.7)]))
    assert table.sources[0].strategy == "rowkite/aligned"
    lone = words((10, [(10, "Dear reader,")]), (30, [(10, "Hello")]))
    assert find_tables(layout(lone, regions=[region(score=0.7)])) == []


def test_drawn_lines_win_over_the_model():
    h = [(y, 5.0, 200.0) for y in (5.0, 25.0, 45.0, 65.0)]
    v = [(x, 5.0, 65.0) for x in (5.0, 95.0, 155.0, 200.0)]
    table, = find_tables(layout(horizontal=h, vertical=v, regions=[region()]))
    assert table.sources[0].strategy == "rowkite/ruled"


def test_model_wins_when_a_line_was_missed():
    # The border between the last two columns is gone and another cuts the text.
    h = [(y, 5.0, 200.0) for y in (5.0, 25.0, 45.0, 65.0)]
    v = [(x, 5.0, 65.0) for x in (5.0, 20.0, 200.0)]
    table, = find_tables(layout(horizontal=h, vertical=v, regions=[region()]))
    assert table.sources[0].strategy == "rowkite/model"
    assert table.ncols == 3


def test_dot_leaders_are_dropped():
    line = words((10, [(10, "Medicare"), (60, "."), (70, "."), (80, "."), (100, "30%")]))
    assert [w.text for w in drop_leaders(line)] == ["Medicare", "30%"]
    joined, = drop_leaders([Word(0, 0, 100, 10, "Rent......")])
    assert joined.text == "Rent" and joined.x1 == pytest.approx(40)
    keep = words((10, [(10, "etc."), (60, "..."), (90, "No.")]))
    assert [w.text for w in drop_leaders(keep)] == ["etc.", "No."]
    assert [w.text for w in drop_leaders(words((10, [(10, "."), (30, "5")])))] == [".", "5"]


@pytest.mark.parametrize("seed", range(60))
def test_any_model_answer_gives_a_complete_grid(seed):
    pick = random.Random(seed)

    def box():
        a, b = sorted(pick.uniform(0, 300) for _ in range(2))
        c, d = sorted(pick.uniform(0, 300) for _ in range(2))
        return a, c, b + 1, d + 1

    def some(n):
        return [(pick.random(), box()) for _ in range(pick.randint(0, n))]

    text = [
        Word(x, y, x + pick.choice([1, 9, 80]), y + 9, pick.choice(["7", "ab", "....", "1.5"]))
        for x, y in ((pick.uniform(0, 290), pick.uniform(0, 290)) for _ in range(40))
    ]
    found = [Region(pick.uniform(0.8, 1), box(), some(12), some(9), some(6)) for _ in range(4)]
    for table in find_tables(layout(text, regions=found)):
        assert all(owner is not None for row in table.grid() for owner in row)


def test_reader_passes_the_page_image_to_a_custom_model():
    import rowkite
    from pathlib import Path

    seen = []

    def nothing(image):
        seen.append(image.size)
        return []

    demo = Path(rowkite.__file__).with_name("demo.pdf")
    assert len(list(iter_tables(demo, strategy="rowkite", model=nothing))) == 2
    assert len(seen) == 2
    with pytest.raises(ValueError, match="rowkite strategy"):
        list(iter_tables(demo, model=nothing))


def test_download_is_checked_and_kept(tmp_path, monkeypatch):
    monkeypatch.setenv("ROWKITE_MODELS", str(tmp_path))
    good = hashlib.sha256(b"weights").hexdigest()
    monkeypatch.setattr(recognize, "FILES", {"detection": ("x", good)})
    monkeypatch.setattr(recognize, "urlopen", lambda *a, **k: io.BytesIO(b"broken"))
    with pytest.raises(RuntimeError, match="damaged"):
        recognize.fetch("detection")
    assert list(tmp_path.iterdir()) == []
    monkeypatch.setattr(recognize, "urlopen", lambda *a, **k: io.BytesIO(b"weights"))
    path = recognize.fetch("detection")
    monkeypatch.setattr(recognize, "urlopen", None)
    assert recognize.fetch("detection") == path and path.read_bytes() == b"weights"
