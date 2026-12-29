"""Reopen reviewed JSON while preserving the original page geometry."""

from math import isfinite

from .model import Cell, Table, Source, GeometryError


def _integer(x, minimum=0):
    if type(x) is not int or x < minimum:
        raise ValueError("Invalid index in RowKite data.")
    return x


def _box(values):
    x0, y0, x1, y1 = map(float, values)
    if not all(map(isfinite, (x0, y0, x1, y1))) or x0 >= x1 or y0 >= y1:
        raise GeometryError("Invalid source rectangle.")
    return x0, y0, x1, y1


def from_dict(item: dict) -> Table:
    """Load a single entry from a schema 2 tables array. Recompute diagnostics."""
    sources = tuple(
        Source(
            _integer(s["page"], 1),
            _integer(s["number"], 1),
            _box(s["bbox"]),
            str(s["strategy"]),
            _integer(s.get("header_removed", 0)),
        )
        for s in item["sources"]
    )
    refs = {(s.page, s.number) for s in sources}
    cells = []
    for d in item["cells"]:
        text = d["text"]
        if not isinstance(text, str):
            raise TypeError("Cell text must be a string.")
        origin = (_integer(d["page"], 1), _integer(d["source_table"], 1))
        if refs and origin not in refs:
            raise ValueError("Unknown cell source.")
        original = d.get("original_text")
        if original is not None and not isinstance(original, str):
            raise TypeError("Original cell text must be a string.")
        cells.append(
            Cell(
                _integer(d["row"]),
                _integer(d["col"]),
                _integer(d["rowspan"], 1),
                _integer(d["colspan"], 1),
                text,
                _box(d["bbox"]),
                *origin,
                original,
            )
        )
    if not cells:
        raise ValueError("Empty cell list.")
    table = Table(
        _integer(item["page"], 1),
        _integer(item["number"], 1),
        _integer(item["nrows"], 1),
        _integer(item["ncols"], 1),
        tuple(cells),
        sources,
    )
    table.grid()
    return table
