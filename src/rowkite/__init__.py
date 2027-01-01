"""RowKite • local PDF tables with source coordinates."""

from .model import Box, Cell, Source, GeometryError, Table, from_cells
from .reader import iter_tables, from_pdfplumber
from .formats import to_json, json_line, to_csv, to_xlsx, to_markdown
from .join import stitch
from .review import to_html
from .reload import from_dict

__version__ = "0.3.0"
__all__ = [
    "Box",
    "Cell",
    "Source",
    "GeometryError",
    "Table",
    "from_cells",
    "from_pdfplumber",
    "iter_tables",
    "from_dict",
    "stitch",
    "to_csv",
    "to_json",
    "json_line",
    "to_html",
    "to_xlsx",
    "to_markdown",
]
