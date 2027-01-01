"""Data exports. Excel cells are written as literal strings."""

from __future__ import annotations

import csv
import io
import json
from html import escape
from typing import Sequence

from .model import Table


def to_json(tables: Sequence[Table]) -> str:
    return (
        json.dumps(
            {"schema_version": 2, "tables": [t.as_dict() for t in tables]},
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
        + "\n"
    )


def json_line(table: Table) -> str:
    return (
        json.dumps(
            {"schema_version": 2, "table": table.as_dict()},
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        )
        + "\n"
    )


def to_csv(table: Table, *, fill: bool = False) -> str:
    stream = io.StringIO(newline="")
    csv.writer(stream).writerows(table.rows(fill=fill))
    return stream.getvalue()


def to_markdown(tables: Sequence[Table], *, fill: bool = False) -> str:
    def line(row):
        return (
            "| "
            + " | ".join(
                escape(v or "", quote=False)
                .replace("\\", "\\\\")
                .replace("|", "\\|")
                .replace("\r\n", "\n")
                .replace("\r", "\n")
                .replace("\n", "<br>")
                for v in row
            )
            + " |"
        )

    chunks = []
    for i, t in enumerate(tables, 1):
        rows = iter(t.rows(fill=fill))
        chunks.extend(
            [
                f"### Table {i} · page {t.page}",
                "",
                line(next(rows)),
                line(["---"] * t.ncols),
            ]
        )
        chunks.extend(map(line, rows))
        chunks.append("")
    return "\n".join(chunks)


def to_xlsx(tables: Sequence[Table], *, include_sources: bool = False) -> bytes:
    """Preserve merges and optionally include a cell-level source index."""
    try:
        import xlsxwriter
        from xlsxwriter.utility import xl_rowcol_to_cell
    except ImportError as exc:
        raise RuntimeError(
            'Install the Excel extra with pip install "rowkite[excel]"'
        ) from exc
    if not tables:
        raise ValueError("No tables to export.")
    output = io.BytesIO()
    opts = {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False}
    with xlsxwriter.Workbook(output, opts) as book:
        base = {
            "valign": "vcenter",
            "border": 1,
            "border_color": "#DDE5ED",
            "font_color": "#17314B",
            "text_wrap": True,
            "font_size": 11,
        }
        plain = book.add_format(base)
        span = book.add_format({**base, "bg_color": "#D6F4E9", "bold": True})
        head = book.add_format(
            {**base, "bg_color": "#163651", "font_color": "#FFFFFF", "bold": True}
        )
        index = None
        idx = 1
        if include_sources:
            if sum(len(t.cells) for t in tables) > 1048575:
                raise ValueError(
                    "The source index exceeds Excel's row limit. Export JSON Lines."
                )
            index = book.add_worksheet("Source index")
            index.freeze_panes(1, 2)
            index.set_column(0, 9, 15)
            index.set_column(1, 1, 30)
            index.set_column(10, 10, 30)
            index.set_column(11, 11, 12)
            index.write_row(
                0,
                0,
                [
                    "Sheet",
                    "Value",
                    "Row",
                    "Column",
                    "Page",
                    "Source table",
                    "Left",
                    "Top",
                    "Right",
                    "Bottom",
                    "Before review",
                    "Edited",
                ],
                head,
            )
        for i, t in enumerate(tables, 1):
            if t.ncols > 16384 or t.nrows > 1048576:
                raise ValueError("The grid exceeds Excel's size limit.")
            name = f"Table {i}"
            sheet = book.add_worksheet(name)
            if i == 1:
                sheet.activate()
            sheet.hide_gridlines(2)
            sheet.set_default_row(25)
            widths = [13] * t.ncols
            for c in t.cells:
                if len(c.text) > 32767:
                    raise ValueError("A cell exceeds Excel's text limit. Export JSON.")
                r, col = c.row, c.col
                style = span if c.merged else plain
                if c.merged:
                    sheet.merge_range(
                        r, col, r + c.rowspan - 1, col + c.colspan - 1, "", style
                    )
                sheet.write_string(r, col, c.text, style)
                length = max(map(len, c.text.split("\n")))
                for j in range(col, col + c.colspan):
                    widths[j] = max(widths[j], min(65, length // c.colspan + 4))
                if index is not None:
                    if idx <= 65530:
                        index.write_url(
                            idx,
                            0,
                            f"internal:'{name}'!{xl_rowcol_to_cell(r,col)}",
                            string=name,
                        )
                    else:
                        index.write_string(idx, 0, name)
                    index.write_string(idx, 1, c.text)
                    index.write_row(
                        idx, 2, [r + 1, col + 1, c.page, c.source_table, *c.bbox]
                    )
                    if c.original_text is not None:
                        if len(c.original_text) > 32767:
                            raise ValueError(
                                "Original text exceeds Excel's cell limit."
                            )
                        index.write_string(idx, 10, c.original_text)
                    index.write_string(
                        idx, 11, "Yes" if c.original_text is not None else "No"
                    )
                    idx += 1
            for j, width in enumerate(widths):
                sheet.set_column(j, j, width)
        if index is not None:
            index.autofilter(0, 0, idx - 1, 11)
    return output.getvalue()
