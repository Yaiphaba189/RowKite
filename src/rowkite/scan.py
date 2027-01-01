"""Scanned pages. Straighten the image, find ruling lines and read words with OCR.

Needs numpy and an OCR engine: RapidOCR from the ocr extra, a tesseract command on the
path, or any function that takes a Pillow image and returns words in pixels.
"""

from __future__ import annotations

import csv
import io
import shutil
import subprocess
from dataclasses import replace
from functools import lru_cache
from math import cos, radians, sin
from typing import Any, Callable, Iterable

from .layout import Layout, Rule, Word
from .model import Table, bounds
from .recognize import regions

# (left, top, right, bottom) in pixels, text, confidence from 0 to 1.
OcrWord = tuple[tuple[float, float, float, float], str, float]
Reader = Callable[[Any], Iterable[OcrWord]]
LINE_MARGIN = 20  # Faint rules are lighter than type.
ENGINES = ("auto", "rapidocr", "tesseract")


def is_scan(page) -> bool:
    """A page with almost no text that is mostly covered by pictures."""
    if len(page.chars) > 20:
        return False
    x0, top, x1, bottom = page.bbox
    area = sum(
        max(0, min(i["x1"], x1) - max(i["x0"], x0))
        * max(0, min(i["bottom"], bottom) - max(i["top"], top))
        for i in page.images
    )
    return area >= 0.4 * (x1 - x0) * (bottom - top)


def _numpy():
    try:
        import numpy
    except ImportError as exc:
        raise RuntimeError(
            'Scans need the OCR extra. Run pip install "rowkite[ocr]"'
        ) from exc
    return numpy


# OCR engines


@lru_cache(maxsize=1)
def _rapidocr() -> Reader:
    from rapidocr import RapidOCR

    engine = RapidOCR(params={"Global.log_level": "error", "Global.max_side_len": 4000})
    np = _numpy()

    def read(image):
        result = engine(np.asarray(image.convert("RGB"))[:, :, ::-1], return_word_box=True)
        if not result.txts:
            return
        for line in result.word_results or ():
            for text, score, box in line or ():
                if box is not None and text.strip():
                    xs, ys = [p[0] for p in box], [p[1] for p in box]
                    yield (min(xs), min(ys), max(xs), max(ys)), text, float(score)

    return read


def _tesseract(image) -> Iterable[OcrWord]:
    data = io.BytesIO()
    image.save(data, format="PNG")
    done = subprocess.run(
        ["tesseract", "stdin", "stdout", "--psm", "11", "tsv"],
        input=data.getvalue(),
        capture_output=True,
        timeout=300,
    )
    if done.returncode:
        message = done.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError("Tesseract failed: " + message[-200:])
    table = io.StringIO(done.stdout.decode("utf-8"))
    for row in csv.DictReader(table, delimiter="\t", quoting=csv.QUOTE_NONE):
        text, score = (row["text"] or "").strip(), float(row["conf"])
        if text and score >= 0:
            x, y, w, h = (int(row[k]) for k in ("left", "top", "width", "height"))
            yield (x, y, x + w, y + h), text, score / 100


def reader(name: str | Reader) -> Reader:
    """Choose an engine. Auto prefers RapidOCR, then Tesseract."""
    if callable(name):
        return name
    if name not in ENGINES:
        raise ValueError(f"Unknown OCR engine: {name}")
    if name != "tesseract":
        try:
            return _rapidocr()
        except ImportError as exc:
            if name == "rapidocr":
                raise RuntimeError(
                    'RapidOCR is missing. Run pip install "rowkite[ocr]"'
                ) from exc
    if shutil.which("tesseract"):
        return _tesseract
    raise RuntimeError(
        'No OCR engine found. Run pip install "rowkite[ocr]" or install Tesseract.'
    )


# Image cleanup


def threshold(gray) -> int:
    """Otsu's split between ink and paper."""
    np = _numpy()
    counts = np.bincount(gray.ravel(), minlength=256).astype(float)
    weight = np.cumsum(counts)
    total = np.cumsum(counts * np.arange(256))
    rest = weight[-1] - weight
    with np.errstate(divide="ignore", invalid="ignore"):
        spread = weight * rest * (total / weight - (total[-1] - total) / rest) ** 2
    spread = np.nan_to_num(spread)
    best = np.flatnonzero(spread >= spread.max() * (1 - 1e-9))
    return int(best.mean()) if spread.max() > 0 else 0


def skew(gray, limit: float = 4.0) -> float:
    """Degrees to rotate the image counterclockwise so that text lines are level."""
    np = _numpy()
    step = max(1, max(gray.shape) // 1100)
    ink = gray[::step, ::step] < threshold(gray)
    ys, xs = np.nonzero(ink)
    if len(ys) < 200:
        return 0.0
    if len(ys) > 120_000:
        pick = np.linspace(0, len(ys) - 1, 120_000).astype(int)
        ys, xs = ys[pick], xs[pick]

    def sharpness(angle):
        rows = ys - xs * np.tan(radians(angle))
        counts = np.bincount((rows - rows.min()).astype(int)).astype(float)
        return float((np.diff(counts) ** 2).sum())

    coarse = max(np.arange(-limit, limit + 0.01, 0.25), key=sharpness)
    best = max(np.arange(coarse - 0.25, coarse + 0.26, 0.05), key=sharpness)
    # Leave the page alone unless turning it is a clear improvement.
    if abs(best) < 0.1 or sharpness(best) < 1.05 * sharpness(0):
        return 0.0
    return float(best)


def _long_runs(ink, length: int):
    """Keep only pixels inside horizontal runs of at least the given length."""
    np = _numpy()
    height, width = ink.shape
    if width < length:
        return np.zeros_like(ink)
    total = np.zeros((height, width + 1), dtype=np.int32)
    np.cumsum(ink, axis=1, out=total[:, 1:])
    starts = total[:, length:] - total[:, :-length] == length
    marks = np.zeros((height, width + 1), dtype=np.int32)
    marks[:, : starts.shape[1]] += starts
    marks[:, length : length + starts.shape[1]] -= starts
    return np.cumsum(marks, axis=1)[:, :width] > 0


def _segments(ink, length: int, thick: float) -> list[Rule]:
    """Horizontal lines as (center, start, end). Solid blocks give two edges."""
    np = _numpy()
    # Close one-pixel gaps across the line, which also absorbs slight skew.
    wide = ink.copy()
    wide[1:] |= ink[:-1]
    wide[:-1] |= ink[1:]
    mask = _long_runs(wide, length)
    edges = np.diff(np.pad(mask, ((0, 0), (1, 1))).astype(np.int8), axis=1)
    rows, starts = np.nonzero(edges == 1)
    _, ends = np.nonzero(edges == -1)
    done: list[list[float]] = []
    open_: list[list[float]] = []  # start, end, first row, last row
    for y, a, b in zip(rows.tolist(), starts.tolist(), ends.tolist()):
        still = []
        for run in open_:
            (still if run[3] >= y - 1 else done).append(run)
        open_ = still
        match = next(
            (
                run
                for run in open_
                if min(b, run[1]) - max(a, run[0]) > 0.5 * min(b - a, run[1] - run[0])
            ),
            None,
        )
        if match:
            match[0], match[1], match[3] = min(a, match[0]), max(b, match[1]), y
        else:
            open_.append([a, b, y, y])
    result = []
    for a, b, first, last in done + open_:
        if last - first + 1 <= thick:
            result.append(((first + last + 1) / 2, a, b))
        else:
            result += [(first + 1, a, b), (last, a, b)]
    return result


def _solid(ink, size: int):
    """Areas that are mostly ink, including the gaps left by light text."""
    np = _numpy()
    height, width = ink.shape
    total = np.zeros((height + 1, width + 1), dtype=np.int32)
    total[1:, 1:] = np.cumsum(np.cumsum(ink, axis=0, dtype=np.int32), axis=1)
    half = size // 2
    top = np.clip(np.arange(height) - half, 0, height)
    bottom = np.clip(np.arange(height) + half + 1, 0, height)
    left = np.clip(np.arange(width) - half, 0, width)
    right = np.clip(np.arange(width) + half + 1, 0, width)
    count = (
        total[np.ix_(bottom, right)]
        - total[np.ix_(top, right)]
        - total[np.ix_(bottom, left)]
        + total[np.ix_(top, left)]
    )
    area = (bottom - top)[:, None] * (right - left)[None, :]
    return count > 0.6 * area


def find_rules(gray, scale: float) -> tuple[list[Rule], list[Rule]]:
    """Ruling lines in pixels. Scale is pixels per point."""
    ink = gray < min(threshold(gray) + LINE_MARGIN, 235)
    # Light text on a dark bar would otherwise look like many short edges.
    ink = ink | _solid(ink, max(3, int(7 * scale)))
    thick = 5 * scale
    horizontal = _segments(ink, int(24 * scale), thick)
    vertical = _segments(ink.T, int(15 * scale), thick)
    return horizontal, vertical


def erase(image, horizontal: list[Rule], vertical: list[Rule], scale: float):
    """Paint paper over thin rules. Solid blocks only lose a hairline."""
    from PIL import ImageDraw

    image = image.copy()
    draw = ImageDraw.Draw(image)
    half = max(1, round(0.6 * scale))
    for y, a, b in horizontal:
        draw.rectangle((a - half, y - half, b + half, y + half), fill=255)
    for x, a, b in vertical:
        draw.rectangle((x - half, a - half, x + half, b + half), fill=255)
    return image


def read_scan(
    page, ocr: str | Reader = "auto", dpi: int = 200, recognize=None
) -> tuple[Layout, float]:
    """Build a layout from page pixels. Returns the applied rotation in degrees."""
    np = _numpy()
    from PIL import Image, ImageOps

    read = reader(ocr)
    x0, top, x1, bottom = page.bbox
    image = page.to_image(resolution=dpi, antialias=True).original
    image = ImageOps.autocontrast(image.convert("L"), cutoff=1)
    angle = skew(np.asarray(image))
    if angle:
        image = image.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=255)
    sx, sy = image.width / (x1 - x0), image.height / (bottom - top)
    horizontal, vertical = find_rules(np.asarray(image), (sx + sy) / 2)
    upright = image
    if read is _tesseract:
        # Tesseract reads ruling lines as letters. RapidOCR does better without this.
        image = erase(image, horizontal, vertical, (sx + sy) / 2)
    words = []
    for (left, up, right, down), text, score in read(image):
        text = " ".join(text.split())
        if not text or right <= left or down <= up:
            continue
        # Detectors pad their boxes. Trim them closer to the height of the type.
        pad = 0.08 * (down - up)
        words.append(
            Word(
                x0 + left / sx,
                top + (up + pad) / sy,
                x0 + right / sx,
                top + (down - pad) / sy,
                text,
                max(0.0, min(1.0, float(score))),
            )
        )
    layout = Layout(
        page.page_number,
        tuple(page.bbox),
        words,
        [(top + y / sy, x0 + a / sx, x0 + b / sx) for y, a, b in horizontal],
        [(x0 + x / sx, top + a / sy, top + b / sy) for x, a, b in vertical],
        ocr=True,
    )
    if recognize is not None:
        layout.regions = regions(upright, layout, recognize)
    return layout, angle


def unrotate(table: Table, angle: float, page_box) -> Table:
    """Move cell boxes back onto the page as it was scanned."""
    if not angle:
        return table
    x0, top, x1, bottom = page_box
    cx, cy = (x0 + x1) / 2, (top + bottom) / 2
    c, s = cos(radians(angle)), sin(radians(angle))

    def move(box):
        mx, my = (box[0] + box[2]) / 2 - cx, (box[1] + box[3]) / 2 - cy
        dx, dy = mx * c - my * s - mx, mx * s + my * c - my
        moved = (
            max(x0, box[0] + dx),
            max(top, box[1] + dy),
            min(x1, box[2] + dx),
            min(bottom, box[3] + dy),
        )
        return moved if moved[0] < moved[2] and moved[1] < moved[3] else box

    cells = tuple(replace(cell, bbox=move(cell.bbox)) for cell in table.cells)
    sources = tuple(replace(s, bbox=bounds(cells)) for s in table.sources)
    return replace(table, cells=cells, sources=sources)
