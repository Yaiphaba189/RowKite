"""RowKite's table detection. It has no PDF or image dependency.

Ruled tables are cut into elementary slots. Slots without a wall between them are
merged, so every slot has exactly one owner and cells cannot overlap. Tables without
borders are read from aligned gaps in the text. Where both readings compete for the
same area, the better scoring grid wins.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from statistics import median
from typing import Sequence

from .layout import Layout, Region, Rule, Word
from .model import MAX_SLOTS, Box, Cell, Source, Table
from .totals import total_mismatches

JOIN = 3.0  # Points between rule ends that still touch.
MAX_RULES = 4000
NUMBER = re.compile(r"^[\s$€£¥₹(+\-–—−.,\d%)*/:]*\d[\s$€£¥₹(+\-–—−.,\d%)*/:a-zA-Z]{0,4}$")
PLACEHOLDER = {"-", "–", "—", "−", "..", "...", "…", "*", "n/a", "na", ":", "x"}


@dataclass(slots=True)
class Grid:
    """A candidate table before its text is read into cells."""

    xs: list[float]
    ys: list[float]
    cells: list[tuple[int, int, int, int]]  # row, column, row span, column span
    words: dict[int, list[Word]]
    kind: str
    score: float = 0.0
    support: float = 1.0

    @property
    def bbox(self) -> Box:
        return self.xs[0], self.ys[0], self.xs[-1], self.ys[-1]


def is_number(text: str) -> bool:
    text = text.strip()
    return bool(NUMBER.match(text)) or text.lower() in PLACEHOLDER


# Ruled tables


def merge_rules(rules: Sequence[Rule], near: float = 2.0) -> list[Rule]:
    """Join dashes, repeated strokes and the two edges of a thick line."""
    result: list[Rule] = []
    group: list[Rule] = []

    def finish():
        if not group:
            return
        weight = sum(b - a for _, a, b in group) or 1
        position = sum(p * (b - a) for p, a, b in group) / weight
        start, end = None, None
        for _, a, b in sorted(group, key=lambda r: r[1]):
            if start is None:
                start, end = a, b
            elif a <= end + JOIN:
                end = max(end, b)
            else:
                result.append((position, start, end))
                start, end = a, b
        result.append((position, start, end))

    for rule in sorted(rules):
        if group and rule[0] - group[0][0] > near:
            finish()
            group = []
        group.append(rule)
    finish()
    return result


def _find(parent: list[int], i: int) -> int:
    while parent[i] != i:
        parent[i] = parent[parent[i]]
        i = parent[i]
    return i


def _components(horizontal, vertical):
    parent = list(range(len(horizontal) + len(vertical)))
    offset = len(horizontal)
    for i, (y, a, b) in enumerate(horizontal):
        for j, (x, top, bottom) in enumerate(vertical):
            if a - JOIN <= x <= b + JOIN and top - JOIN <= y <= bottom + JOIN:
                parent[_find(parent, i)] = _find(parent, offset + j)
    groups: dict[int, tuple[list, list]] = {}
    for i, rule in enumerate(horizontal):
        groups.setdefault(_find(parent, i), ([], []))[0].append(rule)
    for j, rule in enumerate(vertical):
        groups.setdefault(_find(parent, offset + j), ([], []))[1].append(rule)
    return [g for g in groups.values() if g[0] and g[1]]


def _positions(values, low, high) -> list[float]:
    """Unique line positions, closed at the outer extent of the crossing rules."""
    result: list[float] = []
    for value in sorted(values):
        if not result or value - result[-1] > JOIN:
            result.append(value)
    if not result or low < result[0] - 2 * JOIN:
        result.insert(0, low)
    if high > result[-1] + 2 * JOIN:
        result.append(high)
    return result


def _walls(rules, lines, steps) -> list[list[bool]]:
    """walls[i][k] is true when a rule on lines[i] covers the step k."""
    result = [[False] * (len(steps) - 1) for _ in lines]
    for position, start, end in rules:
        i = min(range(len(lines)), key=lambda n: abs(lines[n] - position))
        if abs(lines[i] - position) > JOIN + 0.01:
            continue
        for k, (a, b) in enumerate(zip(steps, steps[1:])):
            if min(end, b) - max(start, a) >= 0.6 * (b - a):
                result[i][k] = True
    return result


def _rectangles(owner: list[list[int]]) -> list[tuple[int, int, int, int]]:
    """Cover each region with rectangles. Most regions already are one."""
    rows, cols = len(owner), len(owner[0])
    used = [[False] * cols for _ in range(rows)]
    result = []
    for r in range(rows):
        for c in range(cols):
            if used[r][c]:
                continue
            region = owner[r][c]
            right = c
            while (
                right < cols and owner[r][right] == region and not used[r][right]
            ):
                right += 1
            bottom = r + 1
            while bottom < rows and all(
                owner[bottom][k] == region and not used[bottom][k]
                for k in range(c, right)
            ):
                bottom += 1
            for i in range(r, bottom):
                for k in range(c, right):
                    used[i][k] = True
            result.append((r, c, bottom - r, right - c))
    return result


def _assign(xs, ys, cells, words) -> tuple[dict[int, list[Word]], int]:
    """Give each word to the cell under its center. Count words cut by a border."""
    from bisect import bisect_right

    owner = {}
    for i, (r, c, h, w) in enumerate(cells):
        for a in range(r, r + h):
            for b in range(c, c + w):
                owner[a, b] = i
    content: dict[int, list[Word]] = {}
    cut = 0
    for word in words:
        center = (word.x0 + word.x1) / 2
        if not (xs[0] <= center <= xs[-1] and ys[0] <= word.middle <= ys[-1]):
            continue
        row = min(bisect_right(ys, word.middle) - 1, len(ys) - 2)
        col = min(bisect_right(xs, center) - 1, len(xs) - 2)
        i = owner[row, col]
        content.setdefault(i, []).append(word)
        _, c, _, w = cells[i]
        slack = max(2.0, 0.25 * word.height)
        if word.x0 < xs[c] - slack or word.x1 > xs[c + w] + slack:
            cut += 1
    return content, cut


def ruled_grids(layout: Layout) -> list[Grid]:
    horizontal = [r for r in merge_rules(layout.horizontal) if r[2] - r[1] > 4]
    vertical = [r for r in merge_rules(layout.vertical) if r[2] - r[1] > 4]
    if len(horizontal) > MAX_RULES or len(vertical) > MAX_RULES:
        return []
    result = []
    for hs, vs in _components(horizontal, vertical):
        xs = _positions([v[0] for v in vs], min(h[1] for h in hs), max(h[2] for h in hs))
        ys = _positions([h[0] for h in hs], min(v[1] for v in vs), max(v[2] for v in vs))
        rows, cols = len(ys) - 1, len(xs) - 1
        if rows < 1 or cols < 1 or rows * cols < 2 or rows * cols > MAX_SLOTS:
            continue
        across = _walls(hs, ys, xs)
        down = _walls(vs, xs, ys)
        parent = list(range(rows * cols))
        for r in range(rows):
            for c in range(cols):
                if c + 1 < cols and not down[c + 1][r]:
                    parent[_find(parent, r * cols + c)] = _find(
                        parent, r * cols + c + 1
                    )
                if r + 1 < rows and not across[r + 1][c]:
                    parent[_find(parent, r * cols + c)] = _find(
                        parent, (r + 1) * cols + c
                    )
        owner = [
            [_find(parent, r * cols + c) for c in range(cols)] for r in range(rows)
        ]
        cells = _rectangles(owner)
        content, cut = _assign(xs, ys, cells, layout.words)
        grid = Grid(xs, ys, cells, content, "ruled")
        grid = _trim(_split_rows(_split_columns(_split_spans(grid))))
        if grid:
            grid = _join_shaded(grid, layout.shaded)
            grid.score = _score(grid, cut)
            result.append(grid)
    return result


def _rebuild(grid: Grid, xs, ys, cells) -> Grid:
    words = [w for group in grid.words.values() for w in group]
    content, _ = _assign(xs, ys, cells, words)
    return Grid(xs, ys, cells, content, grid.kind, grid.score, grid.support)


def _trim(grid: Grid) -> Grid | None:
    """Drop blank rows and columns that come from double borders and padding."""
    rows, cols = len(grid.ys) - 1, len(grid.xs) - 1

    def narrow(edges, n, limit):
        return edges[n + 1] - edges[n] < limit

    size = median([w.height for g in grid.words.values() for w in g] or [0])
    if not size:
        return None
    filled_rows, filled_cols = set(), set()
    for i, (r, c, h, w) in enumerate(grid.cells):
        if grid.words.get(i):
            if h == 1:
                filled_rows.add(r)
            if w == 1:
                filled_cols.add(c)
    drop_rows = {
        r
        for r in range(rows)
        if r not in filled_rows and narrow(grid.ys, r, 0.7 * size)
    }
    drop_cols = {
        c
        for c in range(cols)
        if c not in filled_cols and narrow(grid.xs, c, 0.9 * size)
    }
    if not drop_rows and not drop_cols:
        return grid
    if len(drop_rows) == rows or len(drop_cols) == cols:
        return None
    keep_r = [r for r in range(rows) if r not in drop_rows]
    keep_c = [c for c in range(cols) if c not in drop_cols]
    cells = []
    for r, c, h, w in grid.cells:
        rs = [keep_r.index(k) for k in range(r, r + h) if k not in drop_rows]
        cs = [keep_c.index(k) for k in range(c, c + w) if k not in drop_cols]
        if rs and cs:
            cells.append((rs[0], cs[0], len(rs), len(cs)))
    ys = [grid.ys[r] for r in keep_r] + [grid.ys[keep_r[-1] + 1]]
    xs = [grid.xs[c] for c in keep_c] + [grid.xs[keep_c[-1] + 1]]
    return _rebuild(grid, xs, ys, cells)


def _split_spans(grid: Grid) -> Grid:
    """Undo merges where the text still follows the column lines of other rows."""
    cells = []
    changed = False
    for i, (r, c, h, w) in enumerate(grid.cells):
        lines = [_row(x).chunks for x in text_lines(grid.words.get(i, []))]
        cuts = []
        if w > 1 and any(len(x) > 1 for x in lines):
            for k in range(c + 1, c + w):
                x = grid.xs[k]
                # Chunks may touch a line slightly, but none may run across it.
                if all(
                    chunk.x1 <= x + 2 or chunk.x0 >= x - 2
                    for line in lines
                    for chunk in line
                ):
                    cuts.append(k)
            edges = [c, *cuts, c + w]
            filled = sum(
                any(
                    grid.xs[a] <= (k.x0 + k.x1) / 2 < grid.xs[b]
                    for line in lines
                    for k in line
                )
                for a, b in zip(edges, edges[1:])
            )
            if filled < 2:
                cuts = []
        changed = changed or bool(cuts)
        edges = [c, *cuts, c + w]
        cells += [(r, a, h, b - a) for a, b in zip(edges, edges[1:])]
    return _rebuild(grid, grid.xs, grid.ys, cells) if changed else grid


def _split_columns(grid: Grid) -> Grid:
    """Separate figures that share one ruled column without inner borders."""
    cols = len(grid.xs) - 1
    extra: list[float] = []
    for c in range(cols):
        rows = [
            _row(line)
            for i, (_, a, _, w) in enumerate(grid.cells)
            if a == c and w == 1
            for line in text_lines(grid.words.get(i, []))
        ]
        several = [r for r in rows if len(r.chunks) > 1]
        if len(several) < 3 or len(several) < 0.7 * len(rows):
            continue
        texts = [k.text for r in several for k in r.chunks]
        if sum(map(is_number, texts)) < 0.5 * len(texts):
            continue
        gaps = _separators(several, median(r.size for r in several))
        extra += [(a + b) / 2 for a, b in gaps]
    if not extra:
        return grid
    xs = sorted(set(grid.xs) | set(extra))
    index = {x: n for n, x in enumerate(xs)}
    cells = []
    for i, (r, c, h, w) in enumerate(grid.cells):
        first, last = index[grid.xs[c]], index[grid.xs[c + w]]
        if w > 1 or last - first == 1:
            cells.append((r, first, h, last - first))
            continue
        edges = [first]
        found = [
            k for line in text_lines(grid.words.get(i, [])) for k in _row(line).chunks
        ]
        for k in range(first + 1, last):
            if all(n.x1 <= xs[k] + 2 or n.x0 >= xs[k] - 2 for n in found):
                edges.append(k)
        edges.append(last)
        cells += [(r, a, h, b - a) for a, b in zip(edges, edges[1:])]
    return _rebuild(grid, xs, grid.ys, cells)


def _join_shaded(grid: Grid, shaded: Sequence[float]) -> Grid:
    """Rejoin wrapped text when only background shading separates the lines."""
    k = 1
    started = False
    while k < len(grid.ys) - 1:
        upper = {c: (w, i) for i, (r, c, h, w) in enumerate(grid.cells) if r == k - 1 and h == 1}
        lower = {c: (w, i) for i, (r, c, h, w) in enumerate(grid.cells) if r == k and h == 1}
        soft = any(abs(grid.ys[k] - y) <= JOIN for y in shaded)
        same = {c: v[0] for c, v in upper.items()} == {c: v[0] for c, v in lower.items()}
        # Cells that start or end here on one side only would collide after a join.
        same = same and not any(
            h > 1 and k in (r, r + h) for r, _, h, _ in grid.cells
        )
        above = {c: _flat(grid.words.get(i, [])) for c, (_, i) in upper.items()}
        below = {c: _flat(grid.words.get(i, [])) for c, (_, i) in lower.items()}
        started = started or any(is_number(t) for t in above.values() if t)
        texts = {c: t for c, t in below.items() if t}
        wraps = (
            soft
            and same
            and bool(texts)
            and not any(map(is_number, texts.values()))
            and not any(is_number(above[c]) for c in texts)
        )
        if wraps and started:
            # A body label continues in lower case or in brackets.
            head = texts.get(min(texts), "")
            wraps = set(texts) == {0} and bool(above.get(0)) and (
                head[:1].islower() or head[:1] == "("
            )
        elif wraps:
            wraps = len(texts) > 1 or 0 not in texts
        if not wraps:
            k += 1
            continue
        ys = grid.ys[:k] + grid.ys[k + 1 :]
        cells = []
        for r, c, h, w in grid.cells:
            if r == k and h == 1:
                continue
            if r < k < r + h:
                h -= 1
            cells.append((r - (r >= k), c, h, w))
        grid = _rebuild(grid, grid.xs, ys, cells)
    return grid


def _flat(words: list[Word]) -> str:
    return " ".join(w.text for w in words)


def _split_rows(grid: Grid) -> Grid:
    """Separate records that share one ruled row, such as a boxed body of figures."""
    rows = len(grid.ys) - 1
    cuts: dict[int, list[float]] = {}
    for r in range(rows):
        members = [
            (i, c)
            for i, c in enumerate(grid.cells)
            if c[0] <= r < c[0] + c[2] and grid.words.get(i)
        ]
        if len(members) < 2 or any(c[2] > 1 for _, c in members):
            continue
        columns = [text_lines(grid.words[i]) for i, _ in members]
        if max(map(len, columns)) < 3:
            continue
        lines = text_lines([w for i, _ in members for w in grid.words[i]])
        middles = [median(w.middle for w in line) for line in lines]
        full = numeric = 0
        for column in columns:
            if len(column) >= 0.7 * len(lines):
                full += 1
                texts = [" ".join(w.text for w in line) for line in column]
                numeric += sum(map(is_number, texts)) >= 0.6 * len(texts)
        if numeric and full >= max(2, 0.5 * len(columns)):
            figures = {
                i
                for (i, _), column in zip(members, columns)
                if sum(is_number(" ".join(w.text for w in x)) for x in column)
                >= 0.6 * len(column)
            }
            owner = {id(w): i for i, _ in members for w in grid.words[i]}
            edges = []
            for line, a, b in zip(lines[1:], middles, middles[1:]):
                wraps = line[0].text[:1].islower() and not any(
                    owner[id(w)] in figures for w in line
                )
                if not wraps:
                    edges.append((a + b) / 2)
            cuts[r] = edges
    if not cuts:
        return grid
    ys = sorted(set(grid.ys) | {y for values in cuts.values() for y in values})
    index = {y: n for n, y in enumerate(ys)}
    cells = []
    for r, c, h, w in grid.cells:
        first, last = index[grid.ys[r]], index[grid.ys[r + h]]
        if h == 1 and r in cuts:
            cells += [(k, c, 1, w) for k in range(first, last)]
        else:
            cells.append((first, c, last - first, w))
    return _rebuild(grid, grid.xs, ys, cells)


# Tables without borders


def text_lines(words: Sequence[Word]) -> list[list[Word]]:
    """Group words that share a baseline, top to bottom and left to right."""
    lines: list[list[Word]] = []
    for word in sorted(words, key=lambda w: (w.middle, w.x0)):
        if lines:
            line = lines[-1]
            middle = sum(w.middle for w in line) / len(line)
            if word.middle - middle < 0.45 * min(
                word.height, max(w.height for w in line)
            ):
                line.append(word)
                continue
        lines.append([word])
    for line in lines:
        line.sort(key=lambda w: w.x0)
    return lines


@dataclass(slots=True)
class Chunk:
    """Words separated by ordinary spaces."""

    words: list[Word]

    @property
    def x0(self):
        return self.words[0].x0

    @property
    def x1(self):
        return max(w.x1 for w in self.words)

    @property
    def text(self):
        return " ".join(w.text for w in self.words)


def chunks(line: Sequence[Word], gap: float = 0.85) -> list[Chunk]:
    result = [Chunk([line[0]])]
    for before, word in zip(line, line[1:]):
        size = min(before.height, word.height)
        if word.x0 - before.x1 > gap * size:
            result.append(Chunk([word]))
        else:
            result[-1].words.append(word)
    return result


@dataclass(slots=True)
class Row:
    chunks: list[Chunk]
    top: float
    bottom: float

    @property
    def size(self):
        return self.bottom - self.top


def _row(line) -> Row:
    return Row(chunks(line), min(w.top for w in line), max(w.bottom for w in line))


def _prose(row: Row, width: float) -> bool:
    """A wide run of words, as in a paragraph."""
    return any(
        len(c.words) >= 7 and c.x1 - c.x0 > 0.45 * width and not is_number(c.text)
        for c in row.chunks
    )


def _regions(rows: list[Row], width: float) -> list[list[Row]]:
    regions: list[list[Row]] = []
    current: list[Row] = []
    waiting: list[Row] = []

    def finish():
        nonlocal current, waiting
        if sum(len(r.chunks) > 1 for r in current) >= 2:
            regions.append(current)
        current, waiting = [], []

    for row in rows:
        previous = (waiting or current)[-1] if current else None
        if previous and row.top - previous.bottom > 2.2 * max(
            row.size, previous.size
        ):
            finish()
        tabular = len(row.chunks) > 1
        if tabular and not (len(row.chunks) == 2 and _prose(row, width)):
            current += waiting + [row]
            waiting = []
        elif current:
            waiting.append(row)
            if len(waiting) > 2 or _prose(row, width):
                finish()
    finish()
    return regions


def _separators(rows: list[Row], size: float) -> list[tuple[float, float]]:
    """Vertical gaps that nearly every line of the region respects."""
    table = [r for r in rows if len(r.chunks) > 1]
    allowed = max(1 if len(table) >= 4 else 0, int(0.12 * len(table)))
    events = []
    for row in table:
        for chunk in row.chunks:
            events += [(chunk.x0, 1), (chunk.x1, -1)]
    events.sort()
    gaps = []
    depth, start = 0, None
    for x, step in events:
        depth += step
        if depth <= allowed and start is None:
            start = x
        elif depth > allowed and start is not None:
            if x - start > 0.35 * size:
                gaps.append((start, x))
            start = None
    left = min(c.x0 for r in table for c in r.chunks)
    gaps = [g for g in gaps if g[0] > left]
    # A column needs text on at least two lines. Otherwise join it to its neighbor.
    while gaps:
        edges = [left - 1] + [(a + b) / 2 for a, b in gaps] + [float("inf")]
        counts = [
            sum(any(a <= (c.x0 + c.x1) / 2 < b for c in r.chunks) for r in table)
            for a, b in zip(edges, edges[1:])
        ]
        weak = next((i for i, n in enumerate(counts) if n < 2), None)
        if weak is None:
            break
        gaps.pop(min(weak, len(gaps) - 1))
    return gaps


def borderless_grids(layout: Layout, words: Sequence[Word] | None = None) -> list[Grid]:
    words = layout.words if words is None else words
    if not words:
        return []
    width = max(w.x1 for w in words) - min(w.x0 for w in words)
    rows = [_row(line) for line in text_lines(words)]
    result = []
    for region in _regions(rows, width):
        grid = _borderless(region, layout)
        if grid:
            result.append(grid)
    return result


def _borderless(region: list[Row], layout: Layout) -> Grid | None:
    size = median(r.size for r in region)
    gaps = _separators(region, size)
    if not gaps:
        return None
    left = min(c.x0 for r in region for c in r.chunks)
    right = max(c.x1 for r in region for c in r.chunks)
    xs = [left - 1] + [(a + b) / 2 for a, b in gaps] + [right + 1]
    cols = len(xs) - 1

    def column(x):
        return max(0, min(cols - 1, sum(x >= edge for edge in xs[1:-1])))

    placed = []
    for row in region:
        spans = []
        for chunk in row.chunks:
            inset = min(0.3 * size, (chunk.x1 - chunk.x0) / 2)
            a, b = column(chunk.x0 + inset), column(chunk.x1 - inset)
            if spans and a <= spans[-1][1]:
                # Two chunks meet in one column, so read them as one value.
                spans[-1] = (spans[-1][0], max(b, spans[-1][1]), spans[-1][2] + chunk.words)
            else:
                spans.append((a, b, list(chunk.words)))
        placed.append(spans)
    texts = [" ".join(w.text for w in s[2]) for spans in placed for s in spans]
    numbers = sum(map(is_number, texts)) / len(texts)
    words_each = median(len(t.split()) for t in texts)
    tabular = sum(len(s) > 1 for s in placed)
    if tabular < 2 or sum(t.count("....") > 0 for t in texts) > 0.3 * len(region):
        return None
    if tabular < 3 and numbers < 0.3:
        return None
    if numbers < 0.15 and (words_each > 4 or tabular < 3 or cols < 3):
        return None
    if numbers < 0.3 and cols == 2 and words_each > 3:
        return None

    if cols == 2 and tabular < 3:
        return None
    groups = _wrapped(region, placed, layout, (xs[0], xs[-1]), size)
    ys = [region[0].top - 1]
    for a, b in zip(groups, groups[1:]):
        ys.append((region[a[-1]].bottom + region[b[0]].top) / 2)
    ys.append(region[-1].bottom + 1)
    if any(b <= a for a, b in zip(ys, ys[1:])):
        return None
    cells, content = [], {}
    clean = 0
    for r, group in enumerate(groups):
        # Lines that wrap inside a row are combined where their columns meet.
        merged: list[list] = []
        spans = [s for n in group for s in placed[n]]
        for a, b, found in sorted(spans, key=lambda s: s[:2]):
            if merged and a <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], b)
                merged[-1][2] += found
            else:
                merged.append([a, b, list(found)])
        taken = set()
        for a, b, found in merged:
            content[len(cells)] = found
            cells.append((r, a, 1, b - a + 1))
            taken.update(range(a, b + 1))
            clean += a == b
        cells += [(r, c, 1, 1) for c in range(cols) if c not in taken]
    total = len(content)
    if total < 0.4 * len(groups) * cols and cols > 2:
        return None  # Axis labels and scattered captions.
    grid = Grid(xs, ys, cells, content, "aligned", support=clean / max(1, total))
    grid.score = _score(grid, 0) * (0.6 + 0.4 * grid.support)
    return grid


def _same_header(above, spans, step, usual) -> bool:
    """Column titles often wrap. Keep a spanning title above its own columns."""
    if step > 1.1 * usual:
        return False
    if all(b == 0 for _, b, _ in spans) and step > 0.8 * usual:
        return False  # Probably a section label.
    return not any(
        b > a and sum(a <= x and y <= b for x, y, _ in spans) > 1 for a, b, _ in above
    )


def _wrapped(region, placed, layout, extent, size) -> list[list[int]]:
    """Decide which text lines belong to one table row."""
    n = len(region)
    rules = sorted(
        y
        for y, a, b in merge_rules(layout.horizontal)
        if min(b, extent[1]) - max(a, extent[0]) > 0.7 * (extent[1] - extent[0])
        and region[0].bottom < y < region[-1].top
    )
    if len(rules) >= 3:
        bands: dict[int, list[int]] = {}
        for i, row in enumerate(region):
            middle = (row.top + row.bottom) / 2
            bands.setdefault(sum(middle > y for y in rules), []).append(i)
        if max(map(len, bands.values())) <= 4:
            return list(bands.values())
    steps = [region[i + 1].top - region[i].top for i in range(n - 1)]
    usual = median(steps) if steps else size
    first = next(
        (
            i
            for i, spans in enumerate(placed)
            if sum(is_number(" ".join(w.text for w in s[2])) for s in spans) >= 0.5 * len(spans)
            and len(spans) > 1
        ),
        0,
    )
    groups = [[0]]
    for i in range(1, n):
        if i < first and _same_header(placed[i - 1], placed[i], steps[i - 1], usual):
            groups[-1].append(i)
            continue
        spans, above = placed[i], placed[i - 1]
        columns = {c for a, b, _ in spans for c in range(a, b + 1)}
        above_columns = {c for a, b, _ in above for c in range(a, b + 1)}
        close = steps[i - 1] < 0.8 * usual
        text = all(not is_number(" ".join(w.text for w in s[2])) for s in spans)
        lower = spans[0][2][0].text[:1].islower()
        if (
            text
            and columns <= above_columns
            and len(spans) < max(2, len(above))
            and (close or lower)
        ):
            groups[-1].append(i)
        else:
            groups.append([i])
    return groups


# Choosing between readings


# Dot leaders and recognized tables

LEADER = re.compile(r"[.·_…]+")


def drop_leaders(words: Sequence[Word]) -> list[Word]:
    """Remove rows of dots that lead the eye to a number. They bridge columns."""

    def size(text: str) -> int:
        return len(text) + 2 * text.count("…")

    kept = []
    for line in text_lines(words):
        i = 0
        while i < len(line):
            j = i
            while j < len(line) and LEADER.fullmatch(line[j].text):
                j += 1
            if j > i and sum(size(w.text) for w in line[i:j]) >= 3:
                i = j
                continue
            word = line[i]
            text = re.sub(r"[.·_…]{4,}$", "", word.text)
            if text and text != word.text:
                share = len(text) / len(word.text)
                word = replace(word, text=text, x1=word.x0 + share * (word.x1 - word.x0))
            kept.append(word)
            i += 1
    return kept


def _bands(found, axis: int) -> list[Box]:
    """Rows or columns in order, without duplicates."""
    kept: list[Box] = []
    for score, box in sorted(found, reverse=True):
        a0, a1 = box[axis], box[axis + 2]
        if score > 0.5 and a1 > a0 and all(
            min(a1, k[axis + 2]) - max(a0, k[axis])
            < 0.5 * min(a1 - a0, k[axis + 2] - k[axis])
            for k in kept
        ):
            kept.append(box)
    return sorted(kept, key=lambda b: b[axis] + b[axis + 2])


def _edges(bands, extents, low: float, high: float) -> list[float] | None:
    """Put each border in the gap between the text of neighboring bands."""
    inner = []
    for n, ((_, a1), (b0, _)) in enumerate(zip(bands, bands[1:])):
        left = [e for e, k in extents if k == n]
        right = [e for e, k in extents if k == n + 1]
        edge = (a1 + b0) / 2
        if left and right:
            end, start = max(e[1] for e in left), min(e[0] for e in right)
            if end <= start:
                edge = (end + start) / 2
        inner.append(edge)
    edges = [min([low, bands[0][0]]), *inner, max([high, bands[-1][1]])]
    return edges if all(a < b for a, b in zip(edges, edges[1:])) else None


def recognized_grid(region: Region, words: Sequence[Word]) -> Grid | None:
    """Turn the rows, columns and merged areas named by a model into a grid."""
    rows, columns = _bands(region.rows, 1), _bands(region.columns, 0)
    if min(len(rows), len(columns)) < 2 or len(rows) * len(columns) > MAX_SLOTS:
        return None
    ry = [(b[1], b[3]) for b in rows]
    cx = [(b[0], b[2]) for b in columns]
    x0, top, x1, bottom = region.bbox
    inside = [
        w
        for w in words
        if x0 - 6 < (w.x0 + w.x1) / 2 < x1 + 6 and top - 4 < w.middle < bottom + 4
    ]
    if not inside:
        return None

    def nearest(bands, a, b):
        return max(
            range(len(bands)), key=lambda i: min(b, bands[i][1]) - max(a, bands[i][0])
        )

    slots = [(nearest(ry, w.top, w.bottom), nearest(cx, w.x0, w.x1)) for w in inside]
    owner: dict[tuple[int, int], tuple[int, int, int, int]] = {}
    for score, (a0, b0, a1, b1) in sorted(region.spans, reverse=True):
        if score <= 0.5:
            continue
        cs = [i for i, (a, b) in enumerate(cx) if min(b, a1) - max(a, a0) > (b - a) / 2]
        rs = [i for i, (a, b) in enumerate(ry) if min(b, b1) - max(a, b0) > (b - a) / 2]
        area = [(r, c) for r in rs for c in cs]
        if len(area) < 2 or any(slot in owner for slot in area):
            continue
        if rs[-1] - rs[0] + 1 != len(rs) or cs[-1] - cs[0] + 1 != len(cs):
            continue
        owner.update(dict.fromkeys(area, (rs[0], cs[0], len(rs), len(cs))))

    # Merged text may cross a border, so it has no say in where the border goes.
    plain = [(w, s) for w, s in zip(inside, slots) if s not in owner]
    xs = _edges(
        cx,
        [((w.x0, w.x1), c) for w, (_, c) in plain],
        min(w.x0 for w in inside),
        max(w.x1 for w in inside),
    )
    ys = _edges(
        ry,
        [((w.top, w.bottom), r) for w, (r, _) in plain],
        min(w.top for w in inside),
        max(w.bottom for w in inside),
    )
    if xs is None or ys is None:
        return None
    cells = sorted(
        {
            owner.get((r, c), (r, c, 1, 1))
            for r in range(len(ry))
            for c in range(len(cx))
        }
    )
    sure = [s for s, _ in (*region.rows, *region.columns) if s > 0.5]
    content, cut = _assign(xs, ys, cells, inside)
    grid = Grid(xs, ys, cells, content, "model", support=sum(sure) / len(sure))
    grid.score = _score(grid, cut)
    return grid


def _combine(layout: Layout, grids: list[Grid]) -> list[Grid]:
    """Drawn lines win unless the model's grid fits the words better.

    Scans blur lines, and a missing line shows up as text cut by a border.
    """
    kept: list[Grid] = []
    used: set[int] = set()
    for region in sorted(layout.regions or (), key=lambda r: -r.score):
        under = [
            i
            for i, g in enumerate(grids)
            if i not in used and _overlap(region.bbox, g.bbox) > 0.3
        ]
        used.update(under)
        ruled = [grids[i] for i in under if grids[i].kind == "ruled"]
        grid = recognized_grid(region, layout.words) if region.score >= 0.9 else None
        if under and len(ruled) == len(under):
            fit = min(g.score for g in ruled)
            if fit > 0.6 and (grid is None or grid.score <= fit):
                kept += ruled
                continue
        if grid is not None and _useful(grid):
            if all(_overlap(grid.bbox, k.bbox) < 0.2 for k in kept):
                kept.append(grid)
        else:
            kept += [grids[i] for i in under]
    # The model saw no table here. Trust lines, but not aligned text alone.
    kept += [
        g
        for i, g in enumerate(grids)
        if i not in used and g.kind == "ruled" and g.score > 0.6
    ]
    return kept


def _score(grid: Grid, cut: int) -> float:
    """0 to 1. Penalizes cut text, unused columns and mostly blank grids."""
    rows, cols = len(grid.ys) - 1, len(grid.xs) - 1
    words = sum(map(len, grid.words.values()))
    if not words:
        return 0.0
    area = sum(h * w for i, (_, _, h, w) in enumerate(grid.cells) if grid.words.get(i))
    fill = area / (rows * cols)
    used = {
        c
        for i, (_, a, _, w) in enumerate(grid.cells)
        if grid.words.get(i)
        for c in range(a, a + w)
    }
    return max(0.0, 1 - 2 * cut / words) * (0.4 + 0.6 * min(1, fill / 0.5)) * (
        len(used) / cols
    )


def _useful(grid: Grid) -> bool:
    """Reject frames, charts and decoration."""
    rows, cols = len(grid.ys) - 1, len(grid.xs) - 1
    filled = [c for i, c in enumerate(grid.cells) if grid.words.get(i)]
    if min(rows, cols) < 2 or len(filled) < 3:
        return False
    lines = {c[0] for c in filled}
    columns = {c[1] for c in filled}
    return len(lines) > 1 and len(columns) > 1 and grid.score >= 0.35


def _overlap(a: Box, b: Box) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return w * h / smaller


def find_grids(layout: Layout) -> list[Grid]:
    layout = replace(layout, words=drop_leaders(layout.words))
    ruled = [g for g in ruled_grids(layout) if _useful(g)]
    # Keep the outer table when a ruled box sits inside one of its cells.
    ruled.sort(key=lambda g: -len(g.cells))
    kept: list[Grid] = []
    for grid in ruled:
        if all(_overlap(grid.bbox, k.bbox) < 0.5 for k in kept):
            kept.append(grid)
    inside = {
        id(w) for g in kept for group in g.words.values() for w in group
    }
    rest = [w for w in layout.words if id(w) not in inside]
    for grid in borderless_grids(layout, rest):
        if _useful(grid) and all(_overlap(grid.bbox, k.bbox) < 0.2 for k in kept):
            kept.append(grid)
    if layout.regions is not None:
        kept = _combine(layout, kept)
    return sorted(kept, key=lambda g: (g.ys[0], g.xs[0]))


def _cell_text(words: list[Word]) -> str:
    return "\n".join(" ".join(w.text for w in line) for line in text_lines(words))


def _confidence(grid: Grid, i: int, xs, words: list[Word]) -> float:
    """A rule of thumb for review order. It is not a probability."""
    value = min(1.0, 0.5 + 0.5 * grid.score)
    if grid.kind in ("aligned", "model"):
        value *= 0.75 + 0.2 * grid.support
    _, c, _, w = grid.cells[i]
    if grid.kind == "aligned" and w > 1:
        value *= 0.8
    for word in words:
        slack = max(1.0, 0.1 * word.height)
        if word.x0 < xs[c] - slack or word.x1 > xs[c + w] + slack:
            value *= 0.6
            break
    known = [w.confidence for w in words if w.confidence is not None]
    if known:
        value *= min(known)
    return round(value, 3)


def _doubt_totals(table: Table) -> Table:
    """One misread digit breaks a sum, so send that whole column to review."""
    columns = {m["col"] for m in total_mismatches(table)}
    if not columns:
        return table
    cells = tuple(
        replace(c, confidence=round(0.6 * (c.confidence or 1), 3))
        if c.col in columns and is_number(c.text)
        else c
        for c in table.cells
    )
    return replace(table, cells=cells)


def find_tables(layout: Layout, strategy: str = "rowkite") -> list[Table]:
    """Turn a layout into tables with one owner for every grid position."""
    result = []
    for number, grid in enumerate(find_grids(layout), 1):
        cells = []
        for i, (r, c, h, w) in enumerate(grid.cells):
            words = grid.words.get(i, [])
            box = (grid.xs[c], grid.ys[r], grid.xs[c + w], grid.ys[r + h])
            cells.append(
                Cell(
                    r, c, h, w, _cell_text(words), box, layout.page, number,
                    confidence=_confidence(grid, i, grid.xs, words),
                )
            )
        cells.sort(key=lambda cell: (cell.row, cell.col))
        source = Source(layout.page, number, grid.bbox, f"{strategy}/{grid.kind}")
        table = Table(
            layout.page, number, len(grid.ys) - 1, len(grid.xs) - 1, tuple(cells), (source,)
        )
        if layout.ocr:
            table = _doubt_totals(table)
        table.grid()
        result.append(table)
    return result
