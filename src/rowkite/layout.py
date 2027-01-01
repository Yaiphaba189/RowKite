"""Words and ruling lines. The engine reads the same shape from a PDF or a scan."""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass, field
from typing import Any

from .model import Box

# Position, start and end. Horizontal rules store y first, vertical rules store x.
Rule = tuple[float, float, float]
THIN = 3.0


@dataclass(frozen=True, slots=True)
class Word:
    x0: float
    top: float
    x1: float
    bottom: float
    text: str
    confidence: float | None = None

    @property
    def height(self) -> float:
        return self.bottom - self.top

    @property
    def middle(self) -> float:
        return (self.top + self.bottom) / 2


@dataclass(slots=True)
class Region:
    """A table proposed by a recognition model, in page points."""

    score: float
    bbox: Box
    rows: list[tuple[float, Box]]
    columns: list[tuple[float, Box]]
    spans: list[tuple[float, Box]] = field(default_factory=list)


@dataclass(slots=True)
class Layout:
    page: int
    bbox: Box
    words: list[Word]
    horizontal: list[Rule] = field(default_factory=list)
    vertical: list[Rule] = field(default_factory=list)
    shaded: list[float] = field(default_factory=list)  # Row edges from fills only.
    ocr: bool = False
    regions: list[Region] | None = None  # None when no model was used.


def _visible(obj: dict[str, Any], key: str) -> bool:
    """White strokes and fills are usually masks rather than borders."""
    color = obj.get(key)
    if color is None:
        return True
    values = color if isinstance(color, (tuple, list)) else (color,)
    if not values or not all(isinstance(v, (int, float)) for v in values):
        return True
    return max(values) > 0.02 if len(values) == 4 else min(values) < 0.98


def _rules(page) -> tuple[list[Rule], list[Rule], list[float]]:
    horizontal: list[Rule] = []
    vertical: list[Rule] = []
    fills: set[float] = set()

    def segment(x0, top, x1, bottom):
        width, height = x1 - x0, bottom - top
        if height <= THIN and width > height:
            horizontal.append(((top + bottom) / 2, x0, x1))
        elif width <= THIN and height > width:
            vertical.append(((x0 + x1) / 2, top, bottom))
        else:
            return False
        return True

    for line in page.lines:
        if _visible(line, "stroking_color"):
            segment(line["x0"], line["top"], line["x1"], line["bottom"])
    for rect in page.rects:
        x0, top, x1, bottom = (rect[k] for k in ("x0", "top", "x1", "bottom"))
        stroked = rect.get("stroke") and _visible(rect, "stroking_color")
        filled = rect.get("fill") and _visible(rect, "non_stroking_color")
        if not stroked and not filled:
            continue
        if segment(x0, top, x1, bottom):
            continue
        horizontal += [(top, x0, x1), (bottom, x0, x1)]
        if not stroked:
            fills.update((top, bottom))
        vertical += [(x0, top, bottom), (x1, top, bottom)]
    for curve in page.curves:
        if not curve.get("stroke") or not _visible(curve, "stroking_color"):
            continue
        points = curve.get("pts") or []
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            if abs(ax - bx) < 0.5 or abs(ay - by) < 0.5:
                segment(min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))
    # Shading is often painted one text line at a time, so its edges are weaker.
    drawn = sorted(y for y, _, _ in horizontal if y not in fills)
    shaded = [
        y
        for y in sorted(fills)
        if not any(abs(y - d) <= 2 for d in drawn[bisect_left(drawn, y - 2) :][:1])
    ]
    return horizontal, vertical, shaded


def _split(word: dict, vertical: list[Rule]) -> list[Word]:
    """Separate text that runs through a border without a space."""
    middle = (word["top"] + word["bottom"]) / 2
    cuts = [
        x
        for x, top, bottom in vertical
        if top <= middle <= bottom and word["x0"] + 1 < x < word["x1"] - 1
    ]
    groups: dict[int, list[dict]] = {}
    for char in word["chars"]:
        center = (char["x0"] + char["x1"]) / 2
        groups.setdefault(sum(center > x for x in cuts), []).append(char)
    if len(groups) < 2:
        return [
            Word(word["x0"], word["top"], word["x1"], word["bottom"], word["text"])
        ]
    return [
        Word(
            min(c["x0"] for c in chars),
            word["top"],
            max(c["x1"] for c in chars),
            word["bottom"],
            "".join(c["text"] for c in chars),
        )
        for _, chars in sorted(groups.items())
    ]


def read_layout(page) -> Layout:
    """Collect upright words and straight rules from a pdfplumber page."""
    horizontal, vertical, shaded = _rules(page)
    found = page.extract_words(
        x_tolerance_ratio=0.25, y_tolerance=2, return_chars=True
    )
    words = [
        part
        for word in found
        if word["upright"] and word["text"].strip() and word["bottom"] > word["top"]
        for part in _split(word, vertical)
    ]
    return Layout(page.page_number, tuple(page.bbox), words, horizontal, vertical, shaded)
