"""Reopen reviewed JSON while preserving the original page geometry."""

from math import isfinite

from .model import Cell, Table, Source, GeometryError


def _integer(x, minimum=0):
    if type(x) is not int or x < minimum:
        raise ValueError("Invalid index in RowKite data.")
    return x


def _box(values):
    try:
        x0, y0, x1, y1 = map(float, values)
    except (TypeError, ValueError) as exc:
        raise GeometryError("Invalid source rectangle.") from exc
    if not all(map(isfinite, (x0, y0, x1, y1))) or x0 >= x1 or y0 >= y1:
        raise GeometryError("Invalid source rectangle.")
    return x0, y0, x1, y1


def _records(item, key):
    values = item[key]
    if not isinstance(values, (list, tuple)) or not all(
        isinstance(v, dict) for v in values
    ):
        raise ValueError(f"Expected a list of objects in {key!r}.")
    return values


def from_dict(item: dict) -> Table:
    """Load a single entry from a schema 2 tables array. Recompute diagnostics."""
    if not isinstance(item, dict):
        raise ValueError("Expected a RowKite table object.")
    try:
        return _load(item)
    except KeyError as exc:
        raise ValueError(f"RowKite table data is missing {exc.args[0]!r}.") from exc


def _load(item: dict) -> Table:
    sources = tuple(
        Source(
            _integer(s["page"], 1),
            _integer(s["number"], 1),
            _box(s["bbox"]),
            str(s["strategy"]),
            _integer(s.get("header_removed", 0)),
        )
        for s in _records(item, "sources")
    )
    refs = {(s.page, s.number) for s in sources}
    cells = []
    for d in _records(item, "cells"):
        text = d["text"]
        if not isinstance(text, str):
            raise TypeError("Cell text must be a string.")
        origin = (_integer(d["page"], 1), _integer(d["source_table"], 1))
        if refs and origin not in refs:
            raise ValueError("Unknown cell source.")
        original = d.get("original_text")
        if original is not None and not isinstance(original, str):
            raise TypeError("Original cell text must be a string.")
        confidence = d.get("confidence")
        if confidence is not None:
            if type(confidence) not in (int, float) or not 0 <= confidence <= 1:
                raise ValueError("Cell confidence must be between 0 and 1.")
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
                confidence,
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
