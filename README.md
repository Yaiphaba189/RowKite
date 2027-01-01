![RowKite. Trace a table cell back to its PDF.](https://raw.githubusercontent.com/Yaiphaba189/RowKite/main/examples/rowkite.svg)

# RowKite

**Extract PDF tables, inspect the evidence, and keep a record of corrections.** RowKite is a local Python library and CLI for PDF tables. It reads ruled and borderless tables with its own engine, reads scans with optional OCR, and can also use [pdfplumber](https://github.com/jsvine/pdfplumber)'s detection. Every cell carries its source page, table number, bounding box, row span and column span.

[Sample PDF](https://github.com/Yaiphaba189/RowKite/blob/main/src/rowkite/demo.pdf) · [Sample JSON](https://github.com/Yaiphaba189/RowKite/blob/main/examples/sample.json) · [Downloadable HTML review](https://github.com/Yaiphaba189/RowKite/blob/main/examples/review.html) · [Python example](https://github.com/Yaiphaba189/RowKite/blob/main/examples/inspect_spans.py) · [Contributing](https://github.com/Yaiphaba189/RowKite/blob/main/CONTRIBUTING.md)

## Try it in a minute

Use Python 3.10+ in a virtual environment. Run

```sh
python -m pip install "rowkite[excel]"
rowkite --demo --join --header-rows 2 -o review.html
```

From a checkout, use `python -m pip install ".[excel]"` instead.

Open the HTML file in a browser. Select **Stoneware mug** in the grid. The highlighted rectangle moves to page 2 even though the exported grid combines both pages. Green cells span multiple positions. A striped slot has no detected rectangle. The empty shipment for **Kraft mailer** is an actual blank.

Change a value and click **Apply edit**. Select **Save reviewed JSON** to keep all tables, including each corrected cell’s original text. Point the following command at the downloaded file.

```sh
rowkite --reviewed reviewed.json -o checked.xlsx --source-index
```

The source index has a filter for edited cells, the old and new values, and PDF coordinates. Click a sheet name to jump to the cell. For large sheets, links cover the first 65,530 entries. Row and column numbers remain available for every entry.

## CLI recipes

```sh
# Use RowKite's own engine for ruled and borderless tables
rowkite report.pdf --strategy rowkite -o review.html

# Add a table model for tables without lines (pip install "rowkite[model]")
rowkite report.pdf --model -o review.html

# Read scanned pages too (pip install "rowkite[ocr]")
rowkite scan.pdf --ocr -o review.html

# Inspect the structure first
rowkite report.pdf --pages 1,3-5 -f summary

# Try ruled tables first and fall back to aligned text
rowkite report.pdf --strategy auto --dedupe -o review.html

# Restrict detection to a rectangle, in PDF points
rowkite report.pdf --pages 1 --crop 40,120,560,700 -o cropped.json

# Reject an unexpected number of columns or a table with structural warnings
rowkite report.pdf --expect-columns 5 --strict -o checked.jsonl

# Combine matching pages and repeat values only within their merged rectangles
rowkite report.pdf --pages 2-4 --join --header-rows 2 --fill -o rows.csv

# Send an individual table to a Markdown document
rowkite report.pdf --table 1 -f md
```

| Option | Behavior |
| --- | --- |
| `--strategy` | `lines` is the default. `lines_strict` ignores rectangles. `text` infers boundaries from words. `auto` tries these in order and keeps the first page result without invalid geometry containing a grid with at least two rows, two columns and some text. If none qualifies, it returns the first nonempty detection. |
| `--strategy rowkite` | RowKite's engine. Cells cannot overlap, wrapped headers stay together, and every cell gets a confidence for review. Settings and tolerance do not apply. |
| `--model` | Also use a table model with the rowkite strategy. Best for borderless tables. Downloads 230 MB on first use. |
| `--ocr [ENGINE]` | Read image-only pages with the rowkite strategy. `auto` prefers RapidOCR, then a `tesseract` command. Pages with selectable text are not sent to OCR. |
| `--ocr-dpi N` | Resolution for scans. The default is 200. |
| `--settings FILE` | Read a JSON object of [pdfplumber settings](https://github.com/jsvine/pdfplumber#table-extraction-settings). Explicit axis settings override the chosen strategy and cannot be combined with auto. |
| `--tolerance 0.5` | Align edges after detection, in points. The default is zero. A tolerance that collapses a cell raises an error. |
| `--skip-errors` | Report tables with overlapping or collapsed cells on stderr and export the rest. Skipped tables do not count toward `--table N`. |
| `--password-prompt` | Ask for a PDF password without putting it on the command line. |
| `--table N` | Select one table across all selected pages in document order, starting at 1. |
| `--no-images` | Keep coordinates and editing in HTML while omitting the source pictures. |
| `--force` | Replace an export after successful rendering. Output files are written through a temporary file in the destination directory. |

JSON goes to stdout by default. Output paths infer the format from the extension. JSON Lines emits a record per table as extraction proceeds. Other formats collect selected tables first. Diagnostics go to stderr. Exit status 0 means success, 1 means no tables and 2 means invalid input or an extraction error. With streamed stdout, earlier records can precede an error. Use a file for all-or-nothing export.

## Python API

```python
from pathlib import Path
from rowkite import iter_tables, stitch, to_html, to_xlsx

source = Path("report.pdf")
parts = list(iter_tables(source, pages=[1, 2], dedupe=True))
table = stitch(parts, header_rows=2)
print(table.audit())

for cell in table.cells:
    if cell.merged:
        print(cell.text, cell.rowspan, cell.colspan, cell.page, cell.bbox)

Path("review.html").write_text(to_html([table], source=source), encoding="utf-8")
Path("report.xlsx").write_bytes(to_xlsx([table], include_sources=True))
```

You can reuse an existing detection with `from_pdfplumber(page.find_tables()[0])` when the page contains a table. Supply your own rectangles with `from_cells`.

```python
from rowkite import from_cells

table = from_cells([
    ((0, 0, 230, 30), "Movement"),
    ((0, 30, 80, 55), "Received"),
    ((80, 30, 230, 55), ""),
])
print(list(table.rows()))           # [['Movement', None], ['Received', '']]
print(list(table.rows(fill=True)))  # [['Movement', 'Movement'], ['Received', '']]
```

### Data contract

- Python and JSON use zero-based cell positions. Pages, source table numbers and the review display start at one. `bbox` means left, top, right, bottom in PDF points, with y increasing down the page.
- In `table.grid()`, covered positions reference the same cell. A gap has no owner and returns `None`. A physical blank has text `""`.
- Schema 2 stores each cell once. The `sources` array tracks the original table boxes, strategies and removed header rows. A joined table’s top-level `bbox` describes its first fragment. Use `cell.page` and `cell.bbox` for individual values.
- `from_dict(item)` loads one table entry from `document["tables"]`. JSON Lines uses a single `table` key per record. Downloaded review JSON excludes the images.
- The HTML file embeds the detected table crops and all extracted text locally. Treat it as a copy of that data. Reopening reviewed JSON retains coordinates without embedding the original PDF.

### Engine, scans and confidence

The engine cuts a ruled table into small slots and joins slots that have no line between them, so each position has one owner. Borderless tables come from gaps that line up across text rows. Shading counts as weaker evidence than a drawn line.

With `--ocr`, RowKite straightens each scanned page, finds its lines, and runs OCR on your computer. The same engine then builds the table. In Python, pass `ocr="auto"` or your own function.

```python
tables = list(iter_tables("scan.pdf", strategy="rowkite", ocr="auto"))
doubtful = [c for t in tables for c in t.cells if c.confidence < 0.85]
```

With `--model`, Microsoft's [Table Transformer](https://github.com/microsoft/table-transformer) says where tables, rows, columns and merged areas are. The engine still builds every cell, and the text still comes from the PDF or OCR, so the model cannot invent a value or make cells overlap. It can still place text in the wrong row or column. In Python, pass `model=True`.

The model is an [ONNX conversion](https://huggingface.co/Xenova/table-transformer-structure-recognition-v1.1-all) pinned to one version. RowKite downloads it from Hugging Face once, checks its hash and keeps it in `~/.cache/rowkite`, or in the folder named by `ROWKITE_MODELS`. Your PDF is never uploaded. Without `--model`, nothing is downloaded.

Rows of dots that lead to a number are dropped from the text.

The review page marks cells below 85% with an orange edge, and **Next to check** opens them from the least certain. Confidence is a rule of thumb, not a probability, and it misses many errors. If the last row is a total that the figures above do not add up to, `audit()` lists it under `total_mismatches`.

### Accuracy

On 40 public government PDFs from the ICDAR 2013 table competition, kept out of tuning, the engine scores an F1 of 0.874, or 0.906 with `--model`. pdfplumber scores 0.521 and Camelot 0.558 with default settings. Docling is more accurate at 0.956 but took about 10 times as long as RowKite with `--model`. On scanned copies of the same files RowKite scores 0.801, or 0.840 with `--model`, and Docling scores 0.923. See the [full results and limits](https://github.com/Yaiphaba189/RowKite/blob/main/benchmarks/README.md).

### Failure modes

`stitch` expects one table per consecutive page with identical header text after whitespace normalization, matching header spans and compatible column edges. Positions are normalized to table width with a default tolerance of 1.5%. A header that crosses into the body is rejected. Identical headings can occur in unrelated tables, so joining is opt-in.

`--strict` rejects missing grid positions, single-row or single-column tables, tables with no selectable text, and common encoding artifacts. Blank cells alone are valid. These are diagnostics, not a measure of accuracy. A missing line can look like a legitimate merge. Auto mode chooses one detection strategy per page. Check mixed layouts visually or crop each region separately.

Scans need `--ocr`. Handwriting, photos, faint print and pages turned sideways are not handled reliably. With the pdfplumber strategies, overlaps, collapsed cells and grids above one million positions raise `GeometryError`. Use `--skip-errors` or `iter_tables(..., on_error=callback)` to continue with the other tables. CSV and Markdown flatten spans and cannot distinguish all kinds of blanks. Markdown treats only the first row as the header. Excel stores values as literal strings, including leading zeros. CSV writes raw text that spreadsheet apps may interpret as formulas.

## Project

Created by [Yaiphaba189](https://github.com/Yaiphaba189) · [MIT license](https://github.com/Yaiphaba189/RowKite/blob/main/LICENSE) · [Release notes](https://github.com/Yaiphaba189/RowKite/blob/main/CHANGELOG.md)

Inspired by the pdfplumber community’s discussions on [merged cells](https://github.com/jsvine/pdfplumber/issues/685) and [row and column spans](https://github.com/jsvine/pdfplumber/discussions/929). RowKite is an independent project.
