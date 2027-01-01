"""Small synthetic PDFs. No real documents belong in this suite."""

import pytest
from reportlab.pdfgen import canvas

from rowkite import iter_tables


def draw_grid(c, x=50, y=100):
    for dx in (0, 100, 200):
        c.line(x + dx, y, x + dx, y + 60)
    for dy in (0, 30, 60):
        c.line(x, y + dy, x + 200, y + dy)
    for col in range(2):
        for row in range(2):
            c.drawString(x + 100 * col + 5, y + 40 - 30 * row, f"R{row+1}C{col+1}")


@pytest.fixture
def grid_pdf(tmp_path):
    path = tmp_path / "grid.pdf"
    c = canvas.Canvas(str(path), pagesize=(400, 400))
    draw_grid(c)
    c.save()
    return path


@pytest.fixture
def locked_pdf(tmp_path):
    path = tmp_path / "locked.pdf"
    c = canvas.Canvas(str(path), pagesize=(400, 400), encrypt="secret")
    draw_grid(c)
    c.save()
    return path


@pytest.fixture
def overlap_pdf(tmp_path):
    """Page 1 has a small box in a cell corner, which overlaps. Page 2 is valid."""
    path = tmp_path / "overlap.pdf"
    c = canvas.Canvas(str(path), pagesize=(400, 400))
    draw_grid(c)
    c.rect(220, 100, 30, 15)
    c.showPage()
    draw_grid(c)
    c.save()
    return path


@pytest.fixture
def demo():
    from importlib.resources import files

    with files("rowkite").joinpath("demo.pdf").open("rb") as pdf:
        return list(iter_tables(pdf))
