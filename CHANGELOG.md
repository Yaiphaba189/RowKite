# Changes

## 0.4.0

- Add `--model` and `model=True`, which use Microsoft's Table Transformer for tables without drawn lines. Install `rowkite[model]`. The model is downloaded once and runs on your computer.
- Drop dot leaders, such as `Medicare . . . . 30%`, from the text found by the rowkite strategy.

## 0.3.0

- Add RowKite's own table engine as `--strategy rowkite`, for ruled and borderless tables. The default strategy is unchanged.
- Read scanned pages with `--ocr`, using RapidOCR from the new `ocr` extra or an installed Tesseract.
- Add a confidence to each cell found by the engine, and a **Next to check** button to the review page.
- Report final totals that do not match the figures above them.
- Add a reproducible benchmark on the ICDAR 2013 tables.
- JSON stays on schema 2. `confidence` and `total_mismatches` are new optional keys.

## 0.2.1

- Give exported files the usual permissions. They were readable only by their owner.
- Let `--strategy auto` try the next strategy when one produces overlapping cells.
- Add `--skip-errors` and the `on_error` argument of `iter_tables` to continue past tables with invalid geometry.
- Reopen JSON Lines exports with `--reviewed`.
- Stop the review page from marking cells with Windows line endings as edited when they are only selected.
- Explain invalid reviewed files, PDF password errors and missing output folders.
- Add a test suite.

## 0.2.0

- Add a self-contained review page with PDF evidence, keyboard selection, text corrections and export of the original values.
- Keep source page and rectangle for each cell when joining tables with repeated headers.
- Add page-level strategy fallback, duplicate glyph removal, crop selection, settings files and a password prompt.
- Add audit warnings, expected column counts, streaming JSON Lines, Markdown and optional Excel source links.
- Replace the demo with a two-page stock report. Use `--pages 1` to export a single unjoined demo table.
- JSON now uses schema 2. The public geometry and export functions from 0.1 remain available. HTML is now an interactive document and requires JavaScript. The CLI embeds table crops unless `--no-images` is supplied.
- This checkout was reconstructed from the earlier project source and package metadata. The original Git history was unavailable.

## 0.1.0

Initial Python and CLI design for merged PDF cells and JSON, HTML, CSV and Excel output.
