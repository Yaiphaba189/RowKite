"""Adapters for pdfplumber and local files."""

from __future__ import annotations

from pathlib import Path
from typing import Any, BinaryIO, Iterable, Iterator

import pdfplumber
from pdfplumber.table import Table as RawTable, TableSettings

from .model import Box, GeometryError, Table, from_cells


def from_pdfplumber(
    table: RawTable,
    *,
    number: int = 1,
    tolerance: float = 0.0,
    text_settings: dict[str, Any] | None = None,
    strategy: str = "custom",
) -> Table:
    """Reuse an existing detection, including a table on a cropped page."""
    values = table.extract(**(text_settings or {}))
    cells = [
        (box, value if value is not None else "")
        for row, texts in zip(table.rows, values, strict=True)
        for box, value in zip(row.cells, texts, strict=True)
        if box is not None
    ]
    if len(cells) != len(table.cells):
        raise GeometryError(
            "Multiple cells share an origin. Check the detected boundaries."
        )
    return from_cells(
        cells,
        page=table.page.page_number,
        number=number,
        tolerance=tolerance,
        strategy=strategy,
    )


def iter_tables(
    source: str | Path | BinaryIO,
    *,
    pages: Iterable[int] | None = None,
    settings: dict[str, Any] | None = None,
    tolerance: float = 0.0,
    password: str | None = None,
    strategy: str = "lines",
    crop: Box | None = None,
    dedupe: bool = False,
) -> Iterator[Table]:
    """Read in document order. Page numbers start at 1. Crop is in PDF points."""
    selected = sorted(set(pages)) if pages is not None else None
    if selected is not None and (not selected or selected[0] < 1):
        raise ValueError("Select at least one page, starting at 1.")
    if strategy not in {"auto", "lines", "lines_strict", "text"}:
        raise ValueError(f"Unknown strategy: {strategy}")
    if strategy == "auto" and any(
        k in (settings or {}) for k in ("vertical_strategy", "horizontal_strategy")
    ):
        raise ValueError("Use explicit strategies or auto detection, not both.")
    modes = ["lines", "lines_strict", "text"] if strategy == "auto" else [strategy]
    configs = []
    for mode in modes:
        opts = TableSettings.resolve(
            {"vertical_strategy": mode, "horizontal_strategy": mode, **(settings or {})}
        )
        label = opts.vertical_strategy
        if label != opts.horizontal_strategy:
            label += "/" + opts.horizontal_strategy
        configs.append((opts, label))
    with pdfplumber.open(source, pages=selected, password=password) as pdf:
        if selected and len(pdf.pages) != len(selected):
            raise ValueError("The page selection extends beyond this PDF.")
        for original in pdf.pages:
            page = original
            try:
                if crop is not None:
                    page = page.crop(crop)
                if dedupe:
                    page = page.dedupe_chars()
                fallback = []
                for options, label in configs:
                    found = page.find_tables(options)
                    if not found:
                        continue
                    if strategy != "auto":
                        for number, raw in enumerate(found, 1):
                            yield from_pdfplumber(
                                raw,
                                number=number,
                                tolerance=tolerance,
                                text_settings=options.text_settings,
                                strategy=label,
                            )
                        break
                    candidates = [
                        from_pdfplumber(
                            t,
                            number=i,
                            tolerance=tolerance,
                            text_settings=options.text_settings,
                            strategy=label,
                        )
                        for i, t in enumerate(found, 1)
                    ]
                    if not fallback:
                        fallback = candidates
                    if any(
                        min(t.nrows, t.ncols) >= 2
                        and any(c.text.strip() for c in t.cells)
                        for t in candidates
                    ):
                        yield from candidates
                        break
                else:
                    yield from fallback
            finally:
                if page is not original:
                    page.close()
                original.close()
