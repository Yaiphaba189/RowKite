"""Adapters for pdfplumber and local files."""

from __future__ import annotations

from pathlib import Path
from typing import Any, BinaryIO, Callable, Iterable, Iterator

import pdfplumber
from pdfplumber.table import Table as RawTable, TableSettings

from .engine import find_tables
from .layout import read_layout
from .model import Box, GeometryError, Table, from_cells
from .recognize import DPI, Recognizer, regions, table_transformer
from .scan import Reader, is_scan, read_scan, reader, unrotate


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


def _rowkite(page, ocr, dpi, recognize) -> list[Table]:
    if ocr is None or not is_scan(page):
        layout = read_layout(page)
        if recognize is not None:
            image = page.to_image(resolution=DPI).original
            layout.regions = regions(image, layout, recognize)
        return find_tables(layout)
    layout, angle = read_scan(page, ocr, dpi, recognize)
    return [
        unrotate(table, angle, page.bbox)
        for table in find_tables(layout, "rowkite/ocr")
    ]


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
    on_error: Callable[[int, int, GeometryError], None] | None = None,
    ocr: str | Reader | None = None,
    ocr_dpi: int = 200,
    model: bool | Recognizer = False,
) -> Iterator[Table]:
    """Read in document order. Page numbers start at 1. Crop is in PDF points.

    A table whose cells do not form a grid raises GeometryError. Pass on_error to
    receive (page, table number, error) instead and continue with the other tables.

    The rowkite strategy uses RowKite's own engine, which cannot produce overlapping
    cells. With ocr, its scanned pages are read by "rapidocr", "tesseract", "auto" or a
    function that returns (pixel box, text, confidence) for each word of an image.
    With model=True, a table model also finds tables that have no drawn lines. It is
    downloaded on first use and runs on this computer.
    """
    selected = sorted(set(pages)) if pages is not None else None
    if selected is not None and (not selected or selected[0] < 1):
        raise ValueError("Select at least one page, starting at 1.")
    if strategy not in {"auto", "lines", "lines_strict", "text", "rowkite"}:
        raise ValueError(f"Unknown strategy: {strategy}")
    if strategy == "rowkite" and (settings or tolerance):
        raise ValueError("Settings and tolerance apply to pdfplumber strategies only.")
    if ocr is not None:
        if strategy != "rowkite":
            raise ValueError("OCR needs the rowkite strategy.")
        if not 72 <= ocr_dpi <= 600:
            raise ValueError("Use an OCR resolution between 72 and 600 DPI.")
        ocr = reader(ocr)
    if model and strategy != "rowkite":
        raise ValueError("The table model needs the rowkite strategy.")
    recognize = (model if callable(model) else table_transformer()) if model else None
    if strategy == "auto" and any(
        k in (settings or {}) for k in ("vertical_strategy", "horizontal_strategy")
    ):
        raise ValueError("Use explicit strategies or auto detection, not both.")
    if strategy == "rowkite":
        modes = []
    else:
        modes = (
            ["lines", "lines_strict", "text"] if strategy == "auto" else [strategy]
        )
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
                if strategy == "rowkite":
                    yield from _rowkite(page, ocr, ocr_dpi, recognize)
                    continue
                fallback = []
                failures = []
                for options, label in configs:
                    found = page.find_tables(options)
                    if not found:
                        continue
                    if strategy != "auto":
                        for number, raw in enumerate(found, 1):
                            try:
                                table = from_pdfplumber(
                                    raw,
                                    number=number,
                                    tolerance=tolerance,
                                    text_settings=options.text_settings,
                                    strategy=label,
                                )
                            except GeometryError as exc:
                                if on_error is None:
                                    raise
                                on_error(original.page_number, number, exc)
                                continue
                            yield table
                        break
                    candidates = []
                    rejected = []
                    for number, raw in enumerate(found, 1):
                        try:
                            candidates.append(
                                from_pdfplumber(
                                    raw,
                                    number=number,
                                    tolerance=tolerance,
                                    text_settings=options.text_settings,
                                    strategy=label,
                                )
                            )
                        except GeometryError as exc:
                            rejected.append((number, exc))
                    if rejected:
                        # A partial page is only acceptable when the caller is told.
                        failures = failures or rejected
                        if on_error is None:
                            continue
                    if not fallback:
                        fallback = candidates
                    if any(
                        min(t.nrows, t.ncols) >= 2
                        and any(c.text.strip() for c in t.cells)
                        for t in candidates
                    ):
                        for number, exc in rejected:
                            on_error(original.page_number, number, exc)
                        yield from candidates
                        break
                else:
                    for number, exc in failures:
                        if on_error is None:
                            raise exc
                        on_error(original.page_number, number, exc)
                    yield from fallback
            finally:
                if page is not original:
                    page.close()
                original.close()
