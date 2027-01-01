# Benchmark

Scores for finding tables and reading their structure on the [ICDAR 2013 table competition](https://roundtrippdf.com/en/data-extraction/pdf-table-recognition-dataset/) files: 67 public EU and US government PDFs with hand-made answers. They come from the copy in [tabula-java](https://github.com/tabulapdf/tabula-java) and are not included here.

<!-- results -->
Measured on 1 January 2027. The 40 `us` files were kept out of RowKite's tuning, so they are the fairer column. 1.000 is perfect.

### PDFs with selectable text

| Tool | Precision (us) | Recall (us) | F1 (us) | Seconds (us) | F1 (eu) |
| --- | --- | --- | --- | --- | --- |
| RowKite 0.4.0 with --model | 0.913 | 0.898 | 0.906 | 105 | 0.981 |
| RowKite 0.4.0 | 0.889 | 0.859 | 0.874 | 8 | 0.963 |
| Docling 2.159.2 | 0.954 | 0.957 | 0.956 | 1,035 | 0.977 |
| Camelot 2.3.0, stream | 0.444 | 0.750 | 0.558 | 6 | 0.732 |
| Camelot 2.3.0, lattice | 0.480 | 0.462 | 0.471 | 20 | 0.724 |
| pdfplumber 0.11.11 | 0.532 | 0.510 | 0.521 | 11 | 0.679 |

### Scanned copies

| Tool | Precision (us) | Recall (us) | F1 (us) | Seconds (us) | F1 (eu) |
| --- | --- | --- | --- | --- | --- |
| RowKite with --model, RapidOCR | 0.845 | 0.834 | 0.840 | 1,056 | 0.948 |
| RowKite, RapidOCR | 0.824 | 0.779 | 0.801 | 730 | 0.891 |
| RowKite, Tesseract | 0.681 | 0.662 | 0.671 | 343 | 0.677 |
| Docling, RapidOCR | 0.928 | 0.918 | 0.923 | 1,923 | 0.956 |

Docling is more accurate than RowKite on the `us` files, both digital and scanned. With `--model`, RowKite took about 10% of Docling's time on digital files and 55% on scans. RowKite's small lead on the digital `eu` files does not count for much, because its rules were written with those files.
<!-- /results -->

## How to read this

- A score compares pairs of neighboring cells, as in the competition. Text must match apart from spaces, letter case and dash or quote styles. F1 combines the averages of each document's precision and recall.
- RowKite was tuned on the `eu` files only. Totals for the `us` files were checked during development, and one crash on an empty scanned page was fixed after seeing it there. The rules for combining the engine and the table model were set on the `eu` files and on cropped FinTabNet.c tables, then run once on the `us` files. Nobody can say whether other tools' models have seen these files.
- Every tool ran with its default table settings. They may do better when tuned for a document. pdfplumber and Camelot do not return merged cells in the form used here, which costs them some pairs.
- Scans are made from the same PDFs: 200 DPI, up to 1.5 degrees of skew, blur, noise and JPEG compression. Real scans can be much worse. RowKite and Docling both used RapidOCR.
- Seconds cover the whole set on a standard GitHub runner and include loading models. They vary between runs.

## Repeat it

Run the **Benchmark** workflow on GitHub, or locally:

```sh
git clone --depth 1 https://github.com/tabulapdf/tabula-java
python -m pip install ".[ocr,model]" reportlab
python benchmarks/run.py tabula-java/src/test/resources/technology/tabula/icdar2013-dataset --tool rowkite-model --split us
```

Add `--scan` for image-only copies and `-o result.json` for the score of each document.
