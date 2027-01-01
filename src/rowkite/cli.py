"""Shell interface. Diagnostics stay on stderr. File exports are atomic."""

from __future__ import annotations
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import stat
import sys
from tempfile import NamedTemporaryFile
from math import isfinite

from pdfminer.pdfdocument import PDFPasswordIncorrect

from . import (
    __version__,
    iter_tables,
    stitch,
    from_dict,
    to_html,
    json_line,
    to_csv,
    to_json,
    to_markdown,
    to_xlsx,
)
from .scan import ENGINES

STRATEGIES = ("lines", "lines_strict", "auto", "text", "rowkite")
FORMATS = ("json", "jsonl", "csv", "md", "html", "xlsx", "summary")


def pages(value):
    result = set()
    try:
        for span in value.split(","):
            first, dash, last = span.partition("-")
            a, b = int(first), int(last if dash else first)
            if not 1 <= a <= b or b - a >= 100000:
                raise ValueError
            result.update(range(a, b + 1))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Use one-based pages such as 1,3-5.") from exc
    return sorted(result)


def rectangle(value):
    try:
        box = tuple(map(float, value.split(",")))
        a, b, c, d = box
        if not (a < c and b < d and all(map(isfinite, box))):
            raise ValueError
        return box
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "Expected left,top,right,bottom in points."
        ) from exc


def parser():
    cmd = argparse.ArgumentParser(
        prog="rowkite",
        description="Extract, inspect and join PDF tables. All processing stays local.",
        epilog="Example: rowkite --demo --join --header-rows 2 -o review.html",
    )
    cmd.add_argument("--version", action="version", version="%(prog)s " + __version__)
    src = cmd.add_mutually_exclusive_group(required=True)
    src.add_argument("pdf", type=Path, nargs="?", help="PDF on disk")
    src.add_argument("--demo", action="store_true", help="read the two-page sample")
    src.add_argument(
        "--reviewed",
        type=Path,
        metavar="FILE",
        help="open RowKite JSON or JSON Lines instead of a PDF",
    )
    cmd.add_argument("-o", "--output", type=Path, help="filename, otherwise stdout")
    cmd.add_argument(
        "-f", "--format", choices=FORMATS, help="default: file extension or JSON"
    )
    cmd.add_argument("--force", action="store_true", help="replace an existing export")
    cmd.add_argument("--debug", action="store_true", help="show tracebacks")
    g = cmd.add_argument_group("detection")
    g.add_argument("--pages", type=pages, help="one-based list, e.g. 1,3-5")
    g.add_argument("--crop", type=rectangle, help="left,top,right,bottom in PDF points")
    g.add_argument(
        "--strategy",
        choices=STRATEGIES,
        help="rowkite is the built-in engine, the others use pdfplumber",
    )
    g.add_argument(
        "--ocr",
        nargs="?",
        const="auto",
        choices=ENGINES,
        help="read scanned pages with the rowkite strategy (default engine: auto)",
    )
    g.add_argument(
        "--ocr-dpi", type=int, metavar="N", help="scan resolution (default 200)"
    )
    g.add_argument(
        "--model",
        action="store_true",
        help="also use a table model, downloaded once (230 MB), for borderless tables",
    )
    g.add_argument("--dedupe", action="store_true", help="remove duplicate text layers")
    g.add_argument(
        "--tolerance", type=float, default=0.0, help="align edges within N points"
    )
    g.add_argument(
        "--settings", type=Path, help="JSON file of pdfplumber table settings"
    )
    g.add_argument(
        "--password-prompt",
        action="store_true",
        help="read a PDF password interactively",
    )
    g.add_argument(
        "--skip-errors",
        action="store_true",
        help="report tables with invalid geometry on stderr and continue",
    )
    g = cmd.add_argument_group("selection and validation")
    g.add_argument("--table", type=int, help="one-based table in the selected document")
    g.add_argument(
        "--join",
        action="store_true",
        help="combine consecutive tables with matching headers",
    )
    g.add_argument(
        "--header-rows",
        type=int,
        help="number of repeated header rows with --join (default 1)",
    )
    g.add_argument(
        "--expect-columns",
        type=int,
        help="fail if any output grid has a different width",
    )
    g.add_argument("--strict", action="store_true", help="reject audit warnings")
    g = cmd.add_argument_group("export options")
    g.add_argument(
        "--no-images", action="store_true", help="omit source images from HTML"
    )
    g.add_argument(
        "--source-index",
        action="store_true",
        help="include cell coordinates in a separate XLSX sheet",
    )
    g.add_argument(
        "--fill", action="store_true", help="repeat merged values in CSV or Markdown"
    )
    return cmd


@contextmanager
def destination(path, force):
    if path is None:
        yield sys.stdout.buffer
        return
    if path.exists() and not force:
        raise FileExistsError(f"{path} exists. Choose another file or pass --force.")
    if not path.parent.is_dir():
        raise FileNotFoundError(f"Folder {path.parent} does not exist.")
    # Temporary files are private. Give exports the usual permissions instead.
    if path.exists():
        mode = stat.S_IMODE(path.stat().st_mode)
    else:
        mask = os.umask(0)
        os.umask(mask)
        mode = 0o666 & ~mask
    out = NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with out:
            yield out
        os.chmod(out.name, mode)
        if force:
            os.replace(out.name, path)
        else:
            os.link(out.name, path)
    finally:
        Path(out.name).unlink(missing_ok=True)


def summary(t):
    audit = t.audit()
    pages = ", ".join(str(s.page) for s in t.sources)
    line = (
        f"Pages {pages or t.page} / Table {t.number}   {t.nrows} rows × {t.ncols} columns"
        f"   {audit['merged']} merged   {audit['blank']} blank   {audit['gaps']} gaps\n"
    )
    for c in t.cells:
        if c.merged:
            line += f"  R{c.row+1}C{c.col+1}   {c.rowspan} × {c.colspan}   {c.text[:60]!r}  (p{c.page})\n"
    doubtful = sum(c.confidence is not None and c.confidence < 0.85 for c in t.cells)
    if doubtful:
        line += f"  ? {doubtful} cell(s) to check\n"
    for m in audit.get("total_mismatches", []):
        line += f"  ? R{m['row']+1}C{m['col']+1} says {m['found']:g}, rows add up to {m['expected']:g}\n"
    for flag in audit["warnings"]:
        line += "  ! " + flag + "\n"
    return line


def reviewed_tables(path):
    text = path.read_text(encoding="utf-8-sig")
    try:
        records = [json.loads(text)]
    except json.JSONDecodeError as error:
        # Split on newlines only. Cell text may contain other Unicode separators.
        try:
            records = [json.loads(x) for x in text.split("\n") if x.strip()]
        except json.JSONDecodeError:
            records = []
        if not records:
            raise ValueError(f"{path} is not valid JSON: {error}") from error
    items = []
    for record in records:
        if not isinstance(record, dict) or record.get("schema_version") != 2:
            raise ValueError("Expected a RowKite schema 2 JSON document.")
        found = [record["table"]] if "table" in record else record.get("tables")
        if not isinstance(found, list):
            raise ValueError("RowKite data has no tables list.")
        items.extend(found)
    return map(from_dict, items)


def report_skipped(page, number, exc):
    print(f"Skipped page {page}, table {number}: {exc}", file=sys.stderr)


def password_error(exc):
    """pdfplumber wraps the password error, so look inside it."""
    return any(
        isinstance(e, PDFPasswordIncorrect)
        for e in (exc, exc.__cause__, exc.__context__, *exc.args)
    )


def selected_tables(args, source, password):
    if args.reviewed:
        tables = reviewed_tables(source)
    else:
        settings = (
            json.loads(args.settings.read_text(encoding="utf-8"))
            if args.settings
            else {}
        )
        if not isinstance(settings, dict):
            raise ValueError("Settings must be a JSON object.")
        tables = iter_tables(
            source,
            pages=args.pages,
            settings=settings,
            strategy=args.strategy or ("rowkite" if args.ocr or args.model else "lines"),
            crop=args.crop,
            dedupe=args.dedupe,
            tolerance=args.tolerance,
            password=password,
            ocr=args.ocr,
            ocr_dpi=args.ocr_dpi or 200,
            model=args.model,
            on_error=report_skipped if args.skip_errors else None,
        )
    if args.join:
        fragments = list(tables)
        if not fragments:
            return
        tables = [stitch(fragments, header_rows=args.header_rows or 1)]
    for i, t in enumerate(tables, 1):
        if args.table and i != args.table:
            continue
        if args.expect_columns and t.ncols != args.expect_columns:
            raise ValueError(
                f"Page {t.page}: expected {args.expect_columns} columns, found {t.ncols}."
            )
        warnings = t.audit()["warnings"]
        if args.strict and warnings:
            raise ValueError(f"Page {t.page}, table {t.number}: {', '.join(warnings)}")
        yield t
        if args.table:
            return
    if args.table:
        raise ValueError(f"Table {args.table} not found.")


class NoTables(Exception):
    pass


def emit(tables, fmt, args, source, password, out):
    if fmt == "jsonl":
        count = 0
        for count, t in enumerate(tables, 1):
            out.write(json_line(t).encode())
        if not count:
            raise NoTables
        return count
    items = list(tables)
    if not items:
        raise NoTables
    if fmt == "csv":
        if len(items) != 1:
            raise ValueError(
                f"CSV needs one table. Found {len(items)}. Use --table or --join."
            )
        data = to_csv(items[0], fill=args.fill)
    elif fmt == "md":
        data = to_markdown(items, fill=args.fill)
    elif fmt == "xlsx":
        data = to_xlsx(items, include_sources=args.source_index)
    elif fmt == "summary":
        data = "".join(summary(t) for t in items)
    elif fmt == "html":
        evidence = None if args.no_images or args.reviewed else source
        data = to_html(items, source=evidence, password=password)
    else:
        data = to_json(items)
    out.write(data if isinstance(data, bytes) else data.encode("utf-8"))
    return len(items)


def main(argv: list[str] | None = None) -> int:
    cmd = parser()
    args = cmd.parse_args(argv)
    source = (
        Path(__file__).with_name("demo.pdf") if args.demo else args.reviewed or args.pdf
    )
    path = args.output
    fmt = args.format or (path.suffix[1:].lower() if path else "json")
    if fmt not in FORMATS:
        cmd.error("Specify --format or use a recognized output extension.")
    if fmt == "xlsx" and not path:
        cmd.error("Excel export requires -o output.xlsx.")
    if args.fill and fmt not in ("csv", "md"):
        cmd.error("--fill applies to CSV and Markdown.")
    if (args.no_images and fmt != "html") or (args.source_index and fmt != "xlsx"):
        cmd.error("--no-images needs HTML. --source-index needs Excel.")
    if args.table and args.join:
        cmd.error("Choose either --table or --join.")
    if args.ocr and args.strategy not in (None, "rowkite"):
        cmd.error("--ocr needs --strategy rowkite.")
    if args.model and args.strategy not in (None, "rowkite"):
        cmd.error("--model needs --strategy rowkite.")
    if args.ocr_dpi is not None and not (args.ocr and 72 <= args.ocr_dpi <= 600):
        cmd.error("--ocr-dpi needs --ocr and a value between 72 and 600.")
    if args.strategy == "rowkite" and (args.settings or args.tolerance):
        cmd.error("--settings and --tolerance apply to pdfplumber strategies.")
    if args.skip_errors and (args.join or args.strict):
        cmd.error("--skip-errors cannot be combined with --join or --strict.")
    if args.header_rows is not None and not args.join:
        cmd.error("--header-rows requires --join.")
    if any(
        v is not None and v < 1
        for v in (args.header_rows, args.table, args.expect_columns)
    ):
        cmd.error("Header rows, table number and column count must be positive.")
    if not isfinite(args.tolerance) or args.tolerance < 0:
        cmd.error("Use a finite non-negative tolerance.")
    if args.reviewed and any(
        (
            args.pages,
            args.strategy,
            args.crop,
            args.dedupe,
            args.tolerance,
            args.settings,
            args.password_prompt,
            args.skip_errors,
            args.ocr,
            args.model,
        )
    ):
        cmd.error("PDF detection options do not apply to --reviewed.")
    try:
        if path and (
            path.is_symlink()
            or path.suffix.lower() == ".pdf"
            or any(path.resolve() == f.resolve() for f in (source, args.settings) if f)
        ):
            cmd.error("Choose a separate export filename.")
        password = None
        if args.password_prompt:
            from getpass import getpass

            password = getpass("PDF password: ")
        tables = selected_tables(args, source, password)
        with destination(path, args.force) as out:
            count = emit(tables, fmt, args, source, password, out)
        if path:
            print(f"Wrote {count} table(s) to {path}", file=sys.stderr)
        return 0
    except NoTables:
        print(
            "No tables detected. Try --strategy rowkite, or --ocr for scans.",
            file=sys.stderr,
        )
        return 1
    except BrokenPipeError:
        return 0
    except Exception as exc:
        if args.debug:
            raise
        message = str(exc) or type(exc).__name__
        if password_error(exc):
            message = (
                "Incorrect PDF password."
                if args.password_prompt
                else "This PDF needs a password. Use --password-prompt."
            )
        print(f"rowkite: {message}", file=sys.stderr)
        return 2
