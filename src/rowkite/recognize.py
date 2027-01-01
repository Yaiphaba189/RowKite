"""Optional table recognition with Microsoft's Table Transformer.

The model only says where tables, rows, columns and merged areas are. The engine turns
that into a grid, and the text always comes from the PDF or from OCR. Two files of about
115 MB are downloaded on first use and checked against a fixed hash.
"""

from __future__ import annotations

import hashlib
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable
from urllib.request import urlopen

from .layout import Layout, Region
from .model import Box

# ONNX conversions of microsoft/table-transformer-* (MIT), pinned to one revision.
HOST = "https://huggingface.co/Xenova/table-transformer-"
FILES = {
    "detection": (
        "detection/resolve/187ac355617c8fee3d69c00d461ecf8eb8a4a5b7/onnx/model.onnx",
        "5be82ec9d157814ea8616588398d7baec17aed0780b870f7adf24b280ee1b5aa",
    ),
    "structure": (
        "structure-recognition-v1.1-all/resolve/"
        "76c3afa174a0f36bafa9438934f57dcdb6e486a5/onnx/model.onnx",
        "72cc56f6db91132df16fb7f99b2b7033a287948d6c5656ecbbec195db0caad03",
    ),
}
DPI = 144
Found = tuple[int, float, Box]  # label, score, pixel box
# Takes a page image. Returns (score, table box, parts of that table) in pixels.
Recognizer = Callable[[Any], list[tuple[float, Box, list[Found]]]]


def folder() -> Path:
    base = os.environ.get("ROWKITE_MODELS")
    return Path(base) if base else Path.home() / ".cache" / "rowkite"


def fetch(name: str) -> Path:
    """Return the model file, downloading it once."""
    path, digest = FILES[name]
    target = folder() / f"{name}-{digest[:12]}.onnx"
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(f".{os.getpid()}.part")
    seen = hashlib.sha256()
    try:
        with urlopen(HOST + path, timeout=60) as reply, open(part, "wb") as out:
            while block := reply.read(1 << 20):
                seen.update(block)
                out.write(block)
        if seen.hexdigest() != digest:
            raise RuntimeError(f"The downloaded {name} model is damaged. Try again.")
        part.replace(target)
    except OSError as exc:
        raise RuntimeError(f"Could not download the {name} model: {exc}") from exc
    finally:
        part.unlink(missing_ok=True)
    return target


@lru_cache(maxsize=1)
def table_transformer() -> Recognizer:
    try:
        import numpy as np
        import onnxruntime as ort
    except ImportError as exc:
        raise RuntimeError(
            'The table model needs an extra. Run pip install "rowkite[model]"'
        ) from exc
    options = ort.SessionOptions()
    options.log_severity_level = 3
    sessions = {
        name: ort.InferenceSession(
            str(fetch(name)), options, providers=["CPUExecutionProvider"]
        )
        for name in FILES
    }
    mean = np.array([0.485, 0.456, 0.406], np.float32)
    spread = np.array([0.229, 0.224, 0.225], np.float32)

    def run(name, image, longest) -> list[Found]:
        session = sessions[name]
        k = longest / max(image.size)
        size = tuple(max(1, round(side * k)) for side in image.size)
        pixels = np.asarray(image.resize(size, 2), np.float32) / 255
        pixels = ((pixels - mean) / spread).transpose(2, 0, 1)[None]
        feed = {
            i.name: pixels if i.name == "pixel_values" else np.ones((1, 64, 64), np.int64)
            for i in session.get_inputs()
        }
        names = [o.name for o in session.get_outputs()]
        out = dict(zip(names, session.run(None, feed)))
        logits = out["logits"][0]
        chance = np.exp(logits - logits.max(-1, keepdims=True))
        chance = (chance / chance.sum(-1, keepdims=True))[:, :-1]
        found = []
        for p, (cx, cy, w, h) in zip(chance, out["pred_boxes"][0]):
            if p.max() > 0.3:
                box = (
                    float(cx - w / 2) * image.width,
                    float(cy - h / 2) * image.height,
                    float(cx + w / 2) * image.width,
                    float(cy + h / 2) * image.height,
                )
                found.append((int(p.argmax()), float(p.max()), box))
        return found

    def recognize(image):
        image = image.convert("RGB")
        result = []
        for label, score, box in run("detection", image, 800):
            if label != 0 or score < 0.5:  # Label 1 is a sideways table.
                continue
            x0, y0 = max(0, int(box[0] - 24)), max(0, int(box[1] - 24))
            x1 = min(image.width, int(box[2] + 24))
            y1 = min(image.height, int(box[3] + 24))
            if x1 - x0 < 8 or y1 - y0 < 8:
                continue
            parts = [
                (kind, sure, (b[0] + x0, b[1] + y0, b[2] + x0, b[3] + y0))
                for kind, sure, b in run("structure", image.crop((x0, y0, x1, y1)), 1000)
            ]
            result.append((score, box, parts))
        return result

    return recognize


def regions(image, layout: Layout, recognize: Recognizer) -> list[Region]:
    """Run the model on a page image and convert its boxes to points."""
    x0, top, x1, bottom = layout.bbox
    kx, ky = (x1 - x0) / image.width, (bottom - top) / image.height

    def points(b: Box) -> Box:
        return x0 + b[0] * kx, top + b[1] * ky, x0 + b[2] * kx, top + b[3] * ky

    result = []
    for score, box, parts in recognize(image):
        named: dict[int, list[tuple[float, Box]]] = {}
        for label, sure, part in parts:
            named.setdefault(label, []).append((sure, points(part)))
        result.append(
            Region(
                score,
                points(box),
                rows=named.get(2, []),
                columns=named.get(1, []),
                spans=named.get(4, []) + named.get(5, []),  # Section rows and merges.
            )
        )
    return result
