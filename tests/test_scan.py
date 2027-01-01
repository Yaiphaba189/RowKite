"""Scans with a stand-in OCR engine, so the suite needs no models."""

import pytest
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

np = pytest.importorskip("numpy")
import pdfplumber  # noqa: E402
from PIL import Image  # noqa: E402

from rowkite import iter_tables  # noqa: E402
from rowkite import scan  # noqa: E402
from rowkite.cli import main  # noqa: E402

DPI = 200


def scanned(source, target, angle=0.0):
    """Turn each page into a picture and remember where its words were."""
    found = []
    with pdfplumber.open(source) as pdf:
        out = None
        for page in pdf.pages:
            size = (float(page.width), float(page.height))
            out = out or canvas.Canvas(str(target), pagesize=size)
            image = page.to_image(resolution=DPI, antialias=True).original.convert("L")
            image = image.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=255)
            noise = np.random.default_rng(1).normal(0, 6, (image.height, image.width))
            image = Image.fromarray(np.clip(np.asarray(image) + noise, 0, 255).astype("uint8"))
            out.drawImage(ImageReader(image), 0, 0, *size)
            out.showPage()
            scale = DPI / 72
            found.append(
                [
                    (tuple(w[k] * scale for k in ("x0", "top", "x1", "bottom")), w["text"], 0.95)
                    for w in page.extract_words()
                ]
            )
        out.save()
    return found


@pytest.fixture
def demo_path():
    from pathlib import Path

    import rowkite

    return Path(rowkite.__file__).with_name("demo.pdf")


@pytest.mark.parametrize("angle", [0.0, 1.5, -2.0])
def test_scan_matches_the_original(tmp_path, demo, demo_path, angle):
    path = tmp_path / "scan.pdf"
    pages = iter(scanned(demo_path, path, angle))
    found = list(iter_tables(path, strategy="rowkite", ocr=lambda image: next(pages)))
    flat = [[[v and v.replace("\n", " ") for v in r] for r in t.rows()] for t in found]
    assert flat == [list(t.rows()) for t in demo]
    assert found[0].sources[0].strategy == "rowkite/ocr/ruled"
    assert all(c.confidence <= 0.95 for t in found for c in t.cells if c.text)
    if not angle:
        for a, b in zip(found[0].bbox, demo[0].bbox):
            assert abs(a - b) < 1.5


@pytest.mark.parametrize("angle", [1.0, -2.5])
def test_skew_is_measured(demo_path, angle):
    with pdfplumber.open(demo_path) as pdf:
        image = pdf.pages[0].to_image(resolution=DPI).original.convert("L")
    turned = np.asarray(image.rotate(angle, fillcolor=255))
    assert abs(scan.skew(turned) + angle) < 0.15
    assert scan.skew(np.asarray(image)) == 0


def test_blank_image():
    blank = np.full((300, 300), 255, dtype="uint8")
    assert scan.skew(blank) == 0
    assert scan.find_rules(blank, 2.0) == ([], [])


def test_only_scans_use_ocr(demo_path, tmp_path):
    def fail(image):
        raise AssertionError("This page has selectable text.")

    assert len(list(iter_tables(demo_path, strategy="rowkite", ocr=fail))) == 2
    path = tmp_path / "scan.pdf"
    scanned(demo_path, path)
    assert list(iter_tables(path, strategy="rowkite")) == []


def test_missing_engine_is_explained(demo_path, monkeypatch, capsys):
    def missing():
        raise ImportError

    monkeypatch.setattr(scan, "_rapidocr", missing)
    monkeypatch.setattr(scan.shutil, "which", lambda name: None)
    assert main([str(demo_path), "--ocr"]) == 2
    assert "rowkite[ocr]" in capsys.readouterr().err


def test_tesseract_output_is_parsed(monkeypatch):
    head = "level page_num block_num par_num line_num word_num left top width height conf text"
    rows = ["5 1 1 1 1 1 10 20 30 12 91.5 Mug", "4 1 1 1 1 0 10 20 30 12 -1 "]
    output = "\n".join(r.replace(" ", "\t") for r in [head, *rows])

    class Done:
        returncode = 0
        stdout = output.encode()

    monkeypatch.setattr(scan.subprocess, "run", lambda *a, **k: Done)
    image = Image.new("L", (100, 100), 255)
    assert list(scan._tesseract(image)) == [((10, 20, 40, 32), "Mug", 0.915)]
