"""ICDAR 2013 table scoring. Compares neighboring cell pairs, as in the competition.

Blank cells are skipped and whitespace is ignored. Scores cover a whole document, so
missed tables lower recall and false tables lower precision.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
import re
import xml.etree.ElementTree as ET

Cell = tuple[int, int, int, int, str]  # row, column, row span, column span, text


def normal(text: str) -> str:
    text = re.sub(r"\s+", "", text).lower()
    return re.sub("[‐‑‒–—−]", "-", text).replace("’", "'").replace("‘", "'")


def relations(cells: list[Cell]) -> Counter:
    owner = {}
    texts = []
    for r, c, h, w, text in cells:
        text = normal(text)
        if not text:
            continue
        texts.append((r, c, h, w, text))
        for i in range(r, r + h):
            for j in range(c, c + w):
                owner[i, j] = len(texts) - 1
    if not owner:
        return Counter()
    rows = max(r for r, _ in owner) + 1
    cols = max(c for _, c in owner) + 1
    pairs = set()
    for (r, c), i in owner.items():
        for j in range(c + 1, cols):
            other = owner.get((r, j))
            if other is not None:
                if other != i:
                    pairs.add((i, other, "right"))
                break
        for j in range(r + 1, rows):
            other = owner.get((j, c))
            if other is not None:
                if other != i:
                    pairs.add((i, other, "down"))
                break
    return Counter((texts[a][4], texts[b][4], way) for a, b, way in pairs)


def truth(path: Path) -> list[list[Cell]]:
    """Read one -str.xml file. Regions of a table are scored separately."""
    result = []
    for table in ET.parse(path).getroot().iter("table"):
        for region in table.iter("region"):
            cells = []
            for cell in region.iter("cell"):
                r, c = int(cell.get("start-row")), int(cell.get("start-col"))
                r2 = int(cell.get("end-row") or r)
                c2 = int(cell.get("end-col") or c)
                text = "".join(cell.find("content").itertext())
                cells.append((r, c, r2 - r + 1, c2 - c + 1, text))
            result.append(cells)
    return result


def score(expected: list[list[Cell]], found: list[list[Cell]]) -> tuple[int, int, int]:
    """Correct, expected and found relation counts."""
    want = sum(map(relations, expected), Counter())
    have = sum(map(relations, found), Counter())
    return sum((want & have).values()), sum(want.values()), sum(have.values())


def prf(correct: int, expected: int, found: int) -> tuple[float, float, float]:
    p = correct / found if found else 0.0
    r = correct / expected if expected else 0.0
    return p, r, 2 * p * r / (p + r) if p + r else 0.0


def summarize(rows: list[tuple[int, int, int]]) -> tuple[float, float, float]:
    """Average the document scores, so long tables do not dominate."""
    each = [prf(*row) for row in rows]
    p, r = (sum(x[i] for x in each) / len(each) for i in (0, 1))
    return p, r, 2 * p * r / (p + r) if p + r else 0.0
