# Benchmark

Scores for finding tables and reading their structure on the [ICDAR 2013 table competition](https://roundtrippdf.com/en/data-extraction/pdf-table-recognition-dataset/) files: 67 public EU and US government PDFs with hand-made answers. They come from the copy in [tabula-java](https://github.com/tabulapdf/tabula-java) and are not included here.

RESULTS_PLACEHOLDER

## How to read this

- A score compares pairs of neighboring cells, as in the competition. Text must match apart from spaces, letter case and dash or quote styles. F1 combines the averages of each document's precision and recall.
- RowKite was tuned on the `eu` files only. Totals for the `us` files were checked during development, and one crash on an empty scanned page was fixed after seeing it there. Nobody can say whether other tools' models have seen these files.
- Every tool ran with its default table settings. They may do better when tuned for a document. pdfplumber and Camelot do not return merged cells in the form used here, which costs them some pairs.
- Scans are made from the same PDFs: 200 DPI, up to 1.5 degrees of skew, blur, noise and JPEG compression. Real scans can be much worse. RowKite and Docling both used RapidOCR.
- Seconds cover the whole set on a standard GitHub runner and include loading models. They vary between runs.

## Repeat it

Run the **Benchmark** workflow on GitHub, or locally:

```sh
git clone --depth 1 https://github.com/tabulapdf/tabula-java
python -m pip install ".[ocr]" reportlab
python benchmarks/run.py tabula-java/src/test/resources/technology/tabula/icdar2013-dataset --tool rowkite --split us
```

Add `--scan` for image-only copies and `-o result.json` for the score of each document.
