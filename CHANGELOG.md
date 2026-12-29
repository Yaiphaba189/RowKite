# Changes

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
