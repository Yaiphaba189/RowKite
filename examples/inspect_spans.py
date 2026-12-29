"""Use RowKite directly in a Python workflow."""

from importlib.resources import files
from pathlib import Path

from rowkite import iter_tables, stitch, to_html

with files("rowkite").joinpath("demo.pdf").open("rb") as pdf:
    table = stitch(list(iter_tables(pdf)), header_rows=2)
    print(table.audit())
    for cell in table.cells:
        if cell.merged:
            print(cell.text, cell.rowspan, cell.colspan, cell.page, cell.bbox)
    pdf.seek(0)
    Path("review.html").write_text(to_html([table], source=pdf), encoding="utf-8")
