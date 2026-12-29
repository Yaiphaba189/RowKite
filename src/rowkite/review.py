"""Offline HTML. Only the detected rectangles are included in the evidence images."""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from typing import BinaryIO, Sequence

import pdfplumber

from .model import Table


def _crops(tables, source, password):
    images = {}
    by_page = {}
    for table in tables:
        for fragment in table.sources:
            by_page.setdefault(fragment.page, {})[fragment.number] = fragment.bbox
    with pdfplumber.open(source, pages=sorted(by_page), password=password) as pdf:
        if len(pdf.pages) != len(by_page):
            raise ValueError("Source pages are missing from the supplied PDF.")
        for page in pdf.pages:
            try:
                extent = max(page.width, page.height)
                if not 0 < extent <= 14400:
                    raise ValueError(
                        "Page too large for a raster preview. Use --no-images."
                    )
                resolution = min(160, 2200 * 72 / extent)
                view = page.to_image(resolution=resolution, antialias=True)
                x, y, right, bottom = view.bbox
                sx = view.original.width / (right - x)
                sy = view.original.height / (bottom - y)
                for number, box in by_page[page.page_number].items():
                    x0, top, x1, bot = box
                    if not (x <= x0 < x1 <= right and y <= top < bot <= bottom):
                        raise ValueError(
                            "A table extends beyond the visible PDF. Use --no-images."
                        )
                    left_px, top_px = round((x0 - x) * sx), round((top - y) * sy)
                    region = (
                        left_px,
                        top_px,
                        max(left_px + 1, round((x1 - x) * sx)),
                        max(top_px + 1, round((bot - y) * sy)),
                    )
                    b = io.BytesIO()
                    view.original.crop(region).save(b, format="PNG")
                    images[f"{page.page_number}/{number}"] = base64.b64encode(
                        b.getvalue()
                    ).decode()
            finally:
                page.close()
    return images


def to_html(
    tables: Sequence[Table],
    *,
    source: str | Path | BinaryIO | None = None,
    password: str | None = None,
) -> str:
    """Create a single offline review file. Source images are optional."""
    if not tables:
        raise ValueError("Choose at least one table.")
    data = {
        "schema_version": 2,
        "tables": [t.as_dict() for t in tables],
        "images": _crops(tables, source, password) if source is not None else {},
    }
    # Keep PDF content outside executable script and markup contexts.
    payload = json.dumps(data, allow_nan=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    return (
        Path(__file__)
        .with_name("review.html")
        .read_text(encoding="utf-8")
        .replace("__ROWKITE_DATA__", payload)
    )
