"""Conservative vertical joins with per-cell provenance."""

from dataclasses import replace
from math import isfinite
from typing import Sequence

from .model import Table, GeometryError, Source


def _signature(table: Table, headers: int) -> tuple:
    if table.nrows <= headers:
        raise GeometryError(f"Page {table.page} has no body rows after the header.")
    header = []
    for cell in table.cells:
        if cell.row < headers:
            if cell.row + cell.rowspan > headers:
                raise GeometryError(
                    f"Page {table.page} has a merge crossing the header boundary."
                )
            header.append(
                (
                    cell.row,
                    cell.col,
                    cell.rowspan,
                    cell.colspan,
                    " ".join(cell.text.split()),
                )
            )
    if not any(c[-1] for c in header):
        raise GeometryError("Cannot identify an empty repeated header.")
    return tuple(header)


def _columns(table: Table) -> list[float]:
    left, _, right, _ = table.bbox
    # Sample both sides so a missing slot cannot shift a later column.
    samples: list[list[float]] = [[] for _ in range(table.ncols + 1)]
    for c in table.cells:
        samples[c.col].append(c.bbox[0])
        samples[c.col + c.colspan].append(c.bbox[2])
    if not all(samples):
        raise GeometryError("A column has no observed edge.")
    return [(sum(x) / len(x) - left) / (right - left) for x in samples]


def stitch(
    tables: Sequence[Table], *, header_rows: int = 1, max_shift: float = 0.015
) -> Table:
    """Join consecutive pages only when headers and normalized column edges agree."""
    if (
        not tables
        or header_rows < 1
        or not isfinite(max_shift)
        or not 0 <= max_shift <= 1
    ):
        raise ValueError(
            "Supply tables, positive header_rows, and max_shift between 0 and 1."
        )
    base = tables[0]
    signature = _signature(base, header_rows)
    columns = _columns(base)
    cells = []
    sources = []
    offset = 0
    for i, table in enumerate(tables):
        if len(table.sources) > 1 or table.page != base.page + i:
            raise GeometryError(
                "Join requires one table per consecutive page, in order."
            )
        if table.ncols != base.ncols or _signature(table, header_rows) != signature:
            raise GeometryError(
                f"Header or column mismatch on page {table.page}. Export separately."
            )
        if any(abs(a - b) > max_shift for a, b in zip(columns, _columns(table))):
            raise GeometryError(
                f"Column positions differ on page {table.page}. Export separately."
            )
        skip = header_rows if i else 0
        fragment = (
            table.sources[0]
            if table.sources
            else Source(table.page, table.number, table.bbox, "manual")
        )
        sources.append(replace(fragment, header_removed=skip))
        cells.extend(
            replace(c, row=c.row + offset - skip) for c in table.cells if c.row >= skip
        )
        offset += table.nrows - skip
    result = Table(
        base.page, base.number, offset, base.ncols, tuple(cells), tuple(sources)
    )
    result.grid()
    return result
