"""The grid owns coordinates. Text never determines whether a cell spans."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from math import isfinite
from typing import Iterable, Iterator

from .totals import total_mismatches

Box = tuple[float, float, float, float]
MAX_SLOTS = 1_000_000


class GeometryError(ValueError):
    """A grid cannot be built without losing or overlapping a cell."""


@dataclass(frozen=True, slots=True)
class Cell:
    row: int
    col: int
    rowspan: int
    colspan: int
    text: str
    bbox: Box
    page: int = 1
    source_table: int = 1
    original_text: str | None = None
    confidence: float | None = None

    @property
    def merged(self) -> bool:
        return self.colspan > 1 or self.rowspan > 1


@dataclass(frozen=True, slots=True)
class Source:
    page: int
    number: int
    bbox: Box
    strategy: str
    header_removed: int = 0


@dataclass(frozen=True, slots=True)
class Table:
    page: int
    number: int
    nrows: int
    ncols: int
    cells: tuple[Cell, ...]
    sources: tuple[Source, ...] = ()

    @property
    def bbox(self) -> Box:
        """Coordinates of the first fragment. Every fragment has its own box."""
        if self.sources:
            return self.sources[0].bbox
        return bounds(self.cells)

    def grid(self) -> list[list[Cell | None]]:
        if self.nrows * self.ncols > MAX_SLOTS:
            raise GeometryError(
                "Grid exceeds one million positions. Select a smaller region."
            )
        grid: list[list[Cell | None]] = [[None] * self.ncols for _ in range(self.nrows)]
        for cell in self.cells:
            if (
                cell.row < 0
                or cell.col < 0
                or cell.rowspan < 1
                or cell.colspan < 1
                or cell.row + cell.rowspan > self.nrows
                or cell.col + cell.colspan > self.ncols
            ):
                raise GeometryError("Cell falls outside its grid.")
            for r in range(cell.row, cell.row + cell.rowspan):
                for c in range(cell.col, cell.col + cell.colspan):
                    if grid[r][c] is not None:
                        raise GeometryError(
                            f"Page {cell.page}: overlap at R{r+1}C{c+1}. Check the crop."
                        )
                    grid[r][c] = cell
        return grid

    def rows(self, *, fill: bool = False) -> Iterator[list[str | None]]:
        for r, row in enumerate(self.grid()):
            yield [
                v.text if v and (fill or (r, c) == (v.row, v.col)) else None
                for c, v in enumerate(row)
            ]

    def audit(self) -> dict:
        slots = self.nrows * self.ncols
        covered = sum(c.rowspan * c.colspan for c in self.cells)
        flags = []
        if covered < slots:
            flags.append("missing_grid_positions")
        if not any(c.text.strip() for c in self.cells):
            flags.append("no_selectable_text")
        if min(self.nrows, self.ncols) == 1:
            flags.append("single_row_or_column")
        if any("\ufffd" in c.text or "(cid:" in c.text for c in self.cells):
            flags.append("check_text_encoding")
        result = dict(
            merged=sum(c.merged for c in self.cells),
            blank=sum(not c.text.strip() for c in self.cells),
            gaps=slots - covered,
            warnings=flags,
        )
        # Informational. Shares, averages and rounded figures need not add up.
        mismatches = total_mismatches(self) if covered == slots else []
        if mismatches:
            result["total_mismatches"] = mismatches
        return result

    def as_dict(self) -> dict:
        data = asdict(self)
        for cell in data["cells"]:
            for key in ("original_text", "confidence"):
                if cell[key] is None:
                    del cell[key]
        return {**data, "bbox": self.bbox, "audit": self.audit()}


def bounds(cells: tuple[Cell, ...]) -> Box:
    return (
        min(c.bbox[0] for c in cells),
        min(c.bbox[1] for c in cells),
        max(c.bbox[2] for c in cells),
        max(c.bbox[3] for c in cells),
    )


def _indices(values: Iterable[float], tolerance: float) -> dict[float, int]:
    # Cap the diameter of each cluster so chained rounding errors cannot erase a column.
    result = {}
    first = None
    i = -1
    for value in sorted(set(values)):
        if first is None or value - first > tolerance:
            first = value
            i += 1
        result[value] = i
    return result


def from_cells(
    cells: Iterable[tuple[Box, str]],
    *,
    page: int = 1,
    number: int = 1,
    tolerance: float = 0.0,
    strategy: str = "manual",
) -> Table:
    """Build a grid from ((left, top, right, bottom), text) pairs in PDF points."""
    if not isfinite(tolerance) or tolerance < 0:
        raise ValueError("Tolerance must be finite and non-negative.")
    raw = []
    for box, text in cells:
        lft, top, right, bottom = map(float, box)
        box = (lft, top, right, bottom)
        if not all(map(isfinite, box)) or lft >= right or top >= bottom:
            raise GeometryError(f"Invalid rectangle {box}")
        if not isinstance(text, str):
            raise TypeError(
                "Text must be a string. Use an empty string for a blank cell."
            )
        raw.append((box, text))
    if not raw:
        raise GeometryError("A table needs at least one cell.")
    xs = _indices((v for box, _ in raw for v in box[::2]), tolerance)
    ys = _indices((v for box, _ in raw for v in box[1::2]), tolerance)
    result = []
    for box, text in raw:
        x, y, right, bottom = box
        r, c = ys[y], xs[x]
        h, w = ys[bottom] - r, xs[right] - c
        if h == 0 or w == 0:
            raise GeometryError(f"Tolerance collapsed {box}. Try a smaller tolerance.")
        result.append(Cell(r, c, h, w, text, box, page, number))
    result.sort(key=lambda cell: (cell.row, cell.col))
    records = tuple(result)
    source = Source(page, number, bounds(records), strategy)
    table = Table(page, number, max(ys.values()), max(xs.values()), records, (source,))
    table.grid()
    return table
