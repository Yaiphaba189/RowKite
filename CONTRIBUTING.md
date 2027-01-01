# Contributing

Please use a Python 3.10+ virtual environment and install from the checkout.

```sh
python -m pip install -e ".[excel,examples,test]"
python -m pytest
rowkite --demo -f summary
python examples/inspect_spans.py
```

The demo comes from `examples/make_demo.py`. To regenerate the public examples after changing the sample, run

```sh
python examples/make_demo.py
rowkite --demo --join --header-rows 2 -o examples/review.html --force
rowkite --demo --join --header-rows 2 -o examples/sample.json --force
```

## Choose a starting point

| File in src/rowkite | Responsibility |
| --- | --- |
| model.py | Cell ownership, edges and diagnostics |
| reader.py | Per-page detection and pdfplumber integration |
| layout.py and engine.py | Words, rules and RowKite's own table detection |
| scan.py | Skew, line detection and OCR engines |
| recognize.py | Optional table model: download, inference and regions |
| totals.py | Checks that columns add up |
| join.py | Header and column matching |
| review.py and review.html | Source images, keyboard navigation and corrections |
| reload.py | Import reviewed records |
| formats.py | Structured and spreadsheet exports |
| cli.py | Options, streaming and file handling |

For geometry issues, share a short list of rectangles for `from_cells` or a small synthetic PDF. Include versions, the command, expected cells and actual output. Avoid confidential files and generated review pages with real customer data.

For a pull request, explain the user problem and include a small before-and-after example. Prefer focused changes and preserve the difference between blank, covered and missing positions. Discuss schema changes first.

## Comparing extractors

For accuracy claims, publish the documents, ground truth, tool versions, settings and hardware. Include ruled, borderless, mixed and multi-page layouts. Count missed tables as well as incorrect detections. Report exact cell text, row and column spans, retained source positions, and repeated-header errors separately. Measure extraction time independently from HTML rendering and manual corrections. `benchmarks/README.md` explains how to repeat the published scores. Tune on the `eu` files only and keep `us` unseen. The included two-page example is a demonstration and cannot establish comparative accuracy.
