"""Arithmetic checks. A column that misses its total deserves a second look."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .model import Table

LABEL = re.compile(r"^(grand\s+|sub\s*-?\s*)?(total|sum)\b", re.IGNORECASE)


def parse_number(text: str) -> tuple[float, int] | None:
    """Return the value and its decimal places. Percentages are not summed."""
    raw = re.sub(r"[\s$€£¥₹\u00a0]", "", text).replace("−", "-").replace("–", "-")
    negative = raw.startswith("(") and raw.endswith(")")
    raw = raw.strip("()")
    if not re.fullmatch(r"[+-]?\d[\d.,]*", raw):
        return None
    comma, dot = raw.rfind(","), raw.rfind(".")
    if comma >= 0 and dot >= 0:
        group, point = (",", ".") if dot > comma else (".", ",")
        raw = raw.replace(group, "").replace(point, ".")
    elif comma >= 0:
        thousands = re.fullmatch(r"[+-]?[1-9]\d{0,2}(,\d{2,3})*,\d{3}", raw)
        raw = raw.replace(",", "") if thousands else raw.replace(",", ".")
    if raw.count(".") > 1:
        raw = raw.replace(".", "")
    try:
        value = float(raw)
    except ValueError:
        return None
    return (-value if negative else value), len(raw.partition(".")[2])


def total_mismatches(table: Table) -> list[dict]:
    """Compare a final total row with the figures above it, column by column."""
    grid = table.grid()
    if table.nrows < 4 or table.ncols < 2:
        return []
    label = grid[-1][0]
    if not label or label.rowspan > 1 or not LABEL.match(label.text.strip()):
        return []
    result = []
    for c in range(table.ncols):
        cell = grid[-1][c]
        found = parse_number(cell.text) if cell and cell.colspan == 1 else None
        if cell is label or not found:
            continue
        values = []
        for r in range(table.nrows - 1):
            above, name = grid[r][c], grid[r][0]
            if not above or not above.text.strip() or above.text.strip() in "-–—":
                continue
            number = parse_number(above.text)
            if number is None:
                # Words belong to the header. Anything else makes the sum unsafe.
                if values:
                    break
                continue
            if above.merged or (name and LABEL.match(name.text.strip())):
                break
            values.append(number)
        else:
            if len(values) < 2:
                continue
            places = max(found[1], *(n for _, n in values))
            expected = round(sum(v for v, _ in values), places)
            slack = 0.5 * 10**-places * (len(values) + 1) if places else 0.5
            if abs(expected - found[0]) > slack:
                result.append(
                    dict(row=cell.row, col=c, found=found[0], expected=expected)
                )
    return result
