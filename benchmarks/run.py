"""Run one tool over the ICDAR 2013 tables and write its scores as JSON.

    python benchmarks/run.py DATASET --tool rowkite --split us
    python benchmarks/run.py DATASET --tool rowkite --split us --scan

DATASET is the icdar2013-dataset folder from tabula-java. See benchmarks/README.md.
"""

from __future__ import annotations

import argparse
import io
import json
from pathlib import Path
import platform
import tempfile
import time

from score import prf, score, summarize, truth


def rowkite(path, scan):
    from rowkite import iter_tables

    options = {"ocr": "rapidocr"} if scan else {}
    return [
        [(c.row, c.col, c.rowspan, c.colspan, c.text) for c in t.cells]
        for t in iter_tables(path, strategy="rowkite", **options)
    ]


def rowkite_model(path, scan):
    from rowkite import iter_tables

    options = {"ocr": "rapidocr"} if scan else {}
    return [
        [(c.row, c.col, c.rowspan, c.colspan, c.text) for c in t.cells]
        for t in iter_tables(path, strategy="rowkite", model=True, **options)
    ]


def rowkite_tesseract(path, scan):
    from rowkite import iter_tables

    return [
        [(c.row, c.col, c.rowspan, c.colspan, c.text) for c in t.cells]
        for t in iter_tables(path, strategy="rowkite", ocr="tesseract")
    ]


def _matrix(rows):
    return [(r, c, 1, 1, v or "") for r, row in enumerate(rows) for c, v in enumerate(row)]


def pdfplumber(path, scan):
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        return [_matrix(t.extract()) for p in pdf.pages for t in p.find_tables()]


def _camelot(flavor):
    def run(path, scan):
        import camelot

        found = camelot.read_pdf(str(path), pages="all", flavor=flavor)
        return [_matrix(t.df.values.tolist()) for t in found]

    return run


_converters = {}


def docling(path, scan):
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, RapidOcrOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    if scan not in _converters:
        options = PdfPipelineOptions(do_ocr=scan, do_table_structure=True)
        if scan:  # The same OCR engine and runtime as RowKite.
            options.ocr_options = RapidOcrOptions(backend="onnxruntime")
        _converters[scan] = DocumentConverter(
            format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
        )
    document = _converters[scan].convert(path).document
    return [
        [
            (
                c.start_row_offset_idx,
                c.start_col_offset_idx,
                c.end_row_offset_idx - c.start_row_offset_idx,
                c.end_col_offset_idx - c.start_col_offset_idx,
                c.text,
            )
            for c in t.data.table_cells
        ]
        for t in document.tables
    ]


TOOLS = {
    "rowkite": rowkite,
    "rowkite-model": rowkite_model,
    "rowkite-tesseract": rowkite_tesseract,
    "pdfplumber": pdfplumber,
    "camelot-lattice": _camelot("lattice"),
    "camelot-stream": _camelot("stream"),
    "docling": docling,
}


def make_scan(source: Path, target: Path, number: int):
    """Print and scan, roughly: 200 DPI, up to 1.5 degrees of skew, blur, noise, JPEG."""
    import numpy as np
    import pdfplumber
    from PIL import Image, ImageFilter
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas

    random = np.random.default_rng(number)
    angle = float(random.uniform(-1.5, 1.5))
    out = Canvas(str(target))
    with pdfplumber.open(source) as pdf:
        for page in pdf.pages:
            size = float(page.width), float(page.height)
            image = page.to_image(resolution=200, antialias=True).original.convert("L")
            image = image.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=255)
            image = image.filter(ImageFilter.GaussianBlur(0.6))
            pixels = np.asarray(image) + random.normal(0, 8, (image.height, image.width))
            data = io.BytesIO()
            Image.fromarray(np.clip(pixels, 0, 255).astype("uint8")).save(
                data, format="JPEG", quality=70
            )
            out.setPageSize(size)
            out.drawImage(ImageReader(data), 0, 0, *size)
            out.showPage()
    out.save()


def main():
    cmd = argparse.ArgumentParser()
    cmd.add_argument("dataset", type=Path)
    cmd.add_argument("--tool", choices=TOOLS, required=True)
    cmd.add_argument("--split", choices=["eu", "us"], default="us")
    cmd.add_argument("--scan", action="store_true", help="score image-only copies")
    cmd.add_argument("-o", "--output", type=Path)
    args = cmd.parse_args()
    files = sorted(args.dataset.glob(f"competition-dataset-{args.split}/*.pdf"))
    if not files:
        cmd.error("No benchmark PDFs in this folder.")
    documents, errors, seconds = {}, {}, 0.0
    with tempfile.TemporaryDirectory() as folder:
        for number, path in enumerate(files):
            source = path
            if args.scan:
                source = Path(folder) / path.name
                make_scan(path, source, number)
            expected = truth(path.with_name(path.stem + "-str.xml"))
            started = time.perf_counter()
            try:
                found = TOOLS[args.tool](source, args.scan)
            except Exception as exc:  # A failed document counts as no tables.
                errors[path.stem] = f"{type(exc).__name__}: {exc}"[:200]
                found = []
            seconds += time.perf_counter() - started
            documents[path.stem] = score(expected, found)
    p, r, f = summarize(list(documents.values()))
    result = dict(
        tool=args.tool, split=args.split, scan=args.scan, documents=len(files),
        precision=round(p, 3), recall=round(r, 3), f1=round(f, 3),
        perfect=sum(prf(*d)[2] == 1 for d in documents.values()),
        seconds=round(seconds, 1), errors=errors,
        python=platform.python_version(), scores=documents,
    )
    print({k: v for k, v in result.items() if k != "scores"})
    if args.output:
        args.output.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
