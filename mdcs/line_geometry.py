"""Measure the printed lines of a page on the photograph it was read from.

The reader returns the words of each block and a box around it; it is not
asked where each line sits, because a vision model's coordinates are
placement hints, not measurements (FACSIMILE_RESEARCH §3). The lines
themselves are measured here, on the photograph, with ink projections: the
rows of a block's box that carry ink are its lines, the dense core of each
line is its x-height, and the foot of that core is the baseline the letters
stand on. From those the finished page can set each printed line where the
photograph has it, at the size the photograph shows
(``mdcs.page_facsimile``), and the two can be laid side by side.

Everything is a fraction of the photograph's own width or height, so the
same geometry serves a 12-megapixel photograph and the 2,000-pixel copy the
reader was sent, provided both show the same frame — which is why the
measurement is taken on the prepared image the reader saw
(``mdcs.vlm.prepare_manuscript_image``), never on the raw file.

Nothing here reads text, and nothing here fails a reading: a page whose
lines cannot be measured simply carries no geometry, and is set the way
pages were set before.
"""

from __future__ import annotations

import io
from typing import Iterable, Sequence

import numpy as np
from PIL import Image

from mdcs.fidelity import _ink_mask, _runs
from mdcs.layout import LayoutBlock, LayoutDocument, LineBox, PageGeometry

#: Block kinds whose lines are measured. Page numbers and overlay
#: fragments are not set line for line.
MEASURED_KINDS = frozenset(
    {"page_header", "body_paragraph", "special_passage", "footnote"}
)

#: The photograph is measured at no more than this many pixels on its long
#: edge: fractions do not change with resolution, and a 12-megapixel frame
#: costs seconds the measurement does not need.
MAX_LONG_EDGE = 2400

#: A block's box is widened by this fraction of the page on each side
#: before its rows are read, because the reader's box is drawn to the ink
#: it saw and may clip a descender or the last letter of a long line.
BOX_PAD = 0.004

#: A row belongs to a line when it carries this share of the ink the
#: block's busiest rows carry.
ROW_INK_SHARE = 0.10
#: Rows carrying this share of a line's busiest row form its core: the
#: x-height, where every letter has ink. Ascenders and descenders, which
#: only some letters have, fall below it.
CORE_SHARE = 0.5


def _resized(image: Image.Image) -> Image.Image:
    longest = max(image.size)
    if longest <= MAX_LONG_EDGE:
        return image
    scale = MAX_LONG_EDGE / longest
    return image.resize(
        (max(1, round(image.width * scale)), max(1, round(image.height * scale))),
        Image.LANCZOS,
    )


def _line_runs(row_ink: np.ndarray) -> list[tuple[int, int]]:
    """Start and end rows of each printed line in a block, top to bottom."""
    if row_ink.size == 0 or row_ink.max() <= 0:
        return []
    busy = float(np.percentile(row_ink[row_ink > 0], 95))
    runs = _runs(row_ink >= max(busy * ROW_INK_SHARE, 0.004))
    if not runs:
        return []
    heights = np.array([stop - start for start, stop in runs], dtype=float)
    typical = float(np.median(heights))
    merged: list[tuple[int, int]] = []
    for start, stop in runs:
        if merged and start - merged[-1][1] < typical / 3.0:
            merged[-1] = (merged[-1][0], stop)
        else:
            merged.append((start, stop))
    lines = [(s, e) for s, e in merged if (e - s) >= typical / 3.0]
    return lines or merged


def _core(band: np.ndarray) -> tuple[int, int]:
    """The rows of one line's band that every letter inks: its x-height,
    as (top, bottom) offsets within the band."""
    row_ink = band.mean(axis=1) if band.size else np.zeros(0)
    if row_ink.size == 0 or row_ink.max() <= 0:
        return 0, band.shape[0]
    core = np.flatnonzero(row_ink >= row_ink.max() * CORE_SHARE)
    return int(core[0]), int(core[-1]) + 1


def _line_box(
    mask: np.ndarray,
    *,
    top: int,
    bottom: int,
    left: int,
    right: int,
    baseline: float,
    x_height: float,
    page_width: int,
    page_height: int,
) -> LineBox | None:
    band = mask[top:bottom, left:right]
    if band.size == 0:
        return None
    col_ink = band.mean(axis=0)
    inked = np.flatnonzero(col_ink > 0)
    if inked.size == 0:
        return None
    # The 1st and 99th percentiles of inked columns, so a speck beside the
    # line does not widen it.
    x0 = left + float(np.percentile(inked, 1))
    x1 = left + float(np.percentile(inked, 99)) + 1.0
    return LineBox(
        x=round(x0 / page_width, 5),
        y=round(top / page_height, 5),
        width=round((x1 - x0) / page_width, 5),
        height=round((bottom - top) / page_height, 5),
        baseline=round(baseline / page_height, 5),
        x_height=round(max(1.0, x_height) / page_height, 5),
    )


#: A block wider than this many pixels is read in strips, so a line that
#: slopes or curves across it — a photographed page is never quite flat —
#: is found in each strip and joined, instead of merging with its
#: neighbours in one projection of the whole width.
STRIP_MIN_WIDTH = 160
#: A strip is about this wide: narrow enough that a line sloping two or
#: three degrees rises less than the gap between lines within it.
STRIP_WIDTH = 150
MAX_STRIPS = 12


def _strip_lines(region: np.ndarray) -> list[list[tuple[int, int, int, int]]]:
    """Each strip's lines as (start, stop, core_top, core_bottom) rows."""
    width = region.shape[1]
    count = max(1, min(MAX_STRIPS, width // STRIP_WIDTH)) if width >= STRIP_MIN_WIDTH else 1
    edges = np.linspace(0, width, count + 1).astype(int)
    strips: list[list[tuple[int, int, int, int]]] = []
    for s0, s1 in zip(edges[:-1], edges[1:]):
        part = region[:, s0:s1]
        found = []
        for start, stop in _line_runs(part.mean(axis=1)):
            core_top, core_bottom = _core(part[start:stop])
            found.append((start, stop, start + core_top, start + core_bottom))
        strips.append(found)
    return strips


#: Two runs in neighbouring strips are the same line when their rows
#: overlap by this share of the shorter run.
OVERLAP_SHARE = 0.3
#: An x-height is never more than this share of the line's inked height
#: (0.46 em of a 1 em ascender-to-descender span in a text face); a core
#: that measures more is a line with no descenders or ascenders to speak
#: of — a line of capitals, a rule — and is capped.
MAX_X_HEIGHT_SHARE = 0.6
#: A line shorter than this share of the page's typical line height is a
#: sliver, not a line.
SLIVER_SHARE = 0.35


def _joined_lines(
    strips: list[list[tuple[int, int, int, int]]],
) -> list[tuple[int, int, float, float]]:
    """The block's lines from its strips: (start, stop, baseline, x_height).

    A line is a chain of runs through neighbouring strips whose rows
    overlap: the chain follows a line that slopes or curves across the
    block, and a short last line that reaches only the first strips is a
    chain of its own rather than a count the other strips disagree with.
    A line's rows are the union of its runs', its baseline and x-height
    the medians over them, so a sloping line keeps a middle baseline.
    """
    candidates: list[tuple[int, int, int, int, int]] = [
        (strip, *run) for strip, found in enumerate(strips) for run in found
    ]
    if not candidates:
        return []

    def overlapping(a: tuple, b: tuple) -> bool:
        shared = min(a[2], b[2]) - max(a[1], b[1])
        shortest = min(a[2] - a[1], b[2] - b[1])
        return shortest > 0 and shared >= OVERLAP_SHARE * shortest

    # A run that overlaps two or more runs of a neighbouring strip is two
    # or more lines that merged in its own strip — the lines slope enough
    # there to touch — and it is set aside, or it would chain every line
    # it touches into one.
    def merged(run: tuple) -> bool:
        for side in (-1, 1):
            neighbours = [
                other for other in candidates
                if other[0] == run[0] + side and overlapping(run, other)
            ]
            if len(neighbours) >= 2:
                return True
        return False

    runs = [run for run in candidates if not merged(run)]
    if not runs:
        return []
    parent = list(range(len(runs)))

    def root(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for i, a in enumerate(runs):
        for j, b in enumerate(runs):
            if j <= i or b[0] != a[0] + 1:
                continue
            if overlapping(a, b):
                parent[root(j)] = root(i)
    groups: dict[int, list[tuple[int, int, int, int, int]]] = {}
    for index, run in enumerate(runs):
        groups.setdefault(root(index), []).append(run)
    # A chain seen in one strip alone, on a block wide enough for several,
    # is a speck or a shadow's edge rather than a line; a real line, even
    # a short last one, reaches across two strips.
    support = 2 if len(strips) >= 4 else 1
    chains = [
        sorted(members, key=lambda run: run[0])
        for members in groups.values()
        if len({run[0] for run in members}) >= support
    ]
    chains.sort(key=lambda members: min(run[1] for run in members))
    # Two chains that overlap in rows are one line whose chain broke where
    # a strip's run was set aside; they are joined back.
    joined: list[list[tuple[int, int, int, int, int]]] = []
    for members in chains:
        if joined:
            previous = joined[-1]
            a = (0, min(r[1] for r in previous), max(r[2] for r in previous))
            b = (0, min(r[1] for r in members), max(r[2] for r in members))
            if overlapping(a, b):
                previous.extend(members)
                continue
        joined.append(list(members))
    lines: list[tuple[int, int, float, float]] = []
    for members in joined:
        start = min(run[1] for run in members)
        stop = max(run[2] for run in members)
        baseline = float(np.median([run[4] for run in members]))
        x_height = float(np.median([run[4] - run[3] for run in members]))
        x_height = min(x_height, MAX_X_HEIGHT_SHARE * (stop - start))
        lines.append((start, stop, baseline, x_height))
    lines.sort(key=lambda line: line[0])
    return lines


def _block_lines(
    mask: np.ndarray, block: LayoutBlock, page_width: int, page_height: int
) -> list[LineBox]:
    box = block.bounding_box
    if box is None or box.width <= 0 or box.height <= 0:
        return []
    pad_x = int(BOX_PAD * page_width)
    pad_y = int(BOX_PAD * page_height)
    left = max(0, int(box.x * page_width) - pad_x)
    right = min(page_width, int((box.x + box.width) * page_width) + pad_x)
    top = max(0, int(box.y * page_height) - pad_y)
    bottom = min(page_height, int((box.y + box.height) * page_height) + pad_y)
    if right - left < 2 or bottom - top < 2:
        return []
    region = mask[top:bottom, left:right]
    lines: list[LineBox] = []
    for start, stop, baseline, x_height in _joined_lines(_strip_lines(region)):
        line = _line_box(
            mask,
            top=top + start,
            bottom=top + stop,
            left=left,
            right=right,
            baseline=top + baseline,
            x_height=x_height,
            page_width=page_width,
            page_height=page_height,
        )
        if line is not None:
            lines.append(line)
    return lines


def _median(values: Iterable[float]) -> float | None:
    data = [float(value) for value in values]
    return float(np.median(data)) if data else None


def measure_page(
    image: Image.Image, blocks: Sequence[LayoutBlock]
) -> PageGeometry | None:
    """The printed lines inside each block's box, measured on ``image``.

    Returns None when the image has no measurable ink or no block carries a
    box. Blocks of other kinds, and blocks in which no line is found, are
    left out of the result rather than given empty lists, so a caller can
    tell "not measured" from "measured, nothing there" by their absence.
    """
    page = _resized(image.convert("RGB"))
    width, height = page.size
    if width < 2 or height < 2:
        return None
    mask = _ink_mask(page)
    if not mask.any():
        return None
    lines: dict[str, list[LineBox]] = {}
    for block in blocks:
        if block.kind not in MEASURED_KINDS:
            continue
        found = _block_lines(mask, block, width, height)
        if found:
            lines[block.id] = found
    if not lines:
        return None
    # A "line" much shorter than the page's lines is a rule, a speck, or a
    # line split at its x-height by a gap in faint ink; it is dropped so
    # it neither miscounts a block nor pulls the page's x-height down.
    typical = _median(line.height for found in lines.values() for line in found) or 0.0
    lines = {
        block_id: [line for line in found if line.height >= SLIVER_SHARE * typical]
        for block_id, found in lines.items()
    }
    lines = {block_id: found for block_id, found in lines.items() if found}
    if not lines:
        return None
    # The page's x-height is taken from blocks of running text — two lines
    # or more — when it has any, because a one-line block may be a heading
    # in capitals or a label, whose "x-height" is not the body's.
    running = [found for found in lines.values() if len(found) >= 2]
    witnesses = [line for found in (running or list(lines.values())) for line in found]
    pitches: list[float] = []
    for found in running:
        for before, after in zip(found, found[1:]):
            pitches.append(after.baseline - before.baseline)
    return PageGeometry(
        width=width,
        height=height,
        lines=lines,
        x_height=_median(line.x_height for line in witnesses),
        pitch=_median(pitch for pitch in pitches if pitch > 0),
    )


def measure_document(
    image: Image.Image, document: LayoutDocument
) -> LayoutDocument:
    """``document`` with its geometry measured on ``image``; unchanged when
    nothing could be measured."""
    geometry = measure_page(image, document.blocks)
    if geometry is None:
        return document
    return document.model_copy(update={"geometry": geometry})


def measure_document_bytes(data: bytes, document: LayoutDocument) -> LayoutDocument:
    """``measure_document`` for an encoded image (the prepared PNG)."""
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        return measure_document(image, document)


__all__ = [
    "MEASURED_KINDS",
    "measure_document",
    "measure_document_bytes",
    "measure_page",
]
