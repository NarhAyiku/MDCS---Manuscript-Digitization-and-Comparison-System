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

Two things happen before a block is read in strips. The ink is told from
the paper by Sauvola's rule (``sauvola_mask``: a pixel is ink when it is
darker than its own neighbourhood allows), so a smooth stain across a
paste-up page is paper and not a wall of ink that bridges the lines
under it; and the page's lines are levelled (``mdcs.dewarp``), so lines
that slope or bow across a block do not fuse in its strips. The lines
are measured on the levelled page and reported in the photograph's own
frame, through the levelling field, so they and the reader's boxes
refer to the same image. The photograph the reader is sent is never
binarised or levelled: this is for measuring, not for reading.

Nothing here reads text, and nothing here fails a reading: a page whose
lines cannot be measured simply carries no geometry, and is set the way
pages were set before.
"""

from __future__ import annotations

import io
import os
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
#: Names the way lines are found, carried on every PageGeometry; a page
#: measured another way is measured again when its book is prepared.
GEOMETRY_METHOD = "column-2026-10-22"

#: A block's box is widened by this fraction of the page on each side
#: before its rows are read, because the reader's box is drawn to the ink
#: it saw and may clip a descender or the last letter of a long line.
BOX_PAD = 0.004
#: The page's text column (``text_column``) is widened by this fraction
#: of the page on each side, so a line's last letter is never cut.
COLUMN_PAD = 0.01
#: How far beyond its block's box, as a fraction of the page's width, a
#: line's ink is looked for: a reader's box clips a line's last letters
#: by a few per cent of the page, never by more.
LINE_REACH = 0.04
#: The blocks whose boxes span the text column: the body, not a running
#: head or folio, which sit outside it and would widen it to the margins.
COLUMN_KINDS = frozenset({"body_paragraph", "special_passage", "footnote"})

#: A row belongs to a line when it carries this share of the ink the
#: block's busiest rows carry.
ROW_INK_SHARE = 0.10
#: Two runs of ink are joined into one line only while the band they make
#: is no taller than this share of a typical run: taller, and they are two
#: tight-set lines, not one line broken at a thin row.
MERGED_LINE_SHARE = 2.0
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


#: Which ink mask the measurement reads. ``sauvola`` judges each pixel
#: against its own neighbourhood's mean and deviation, so a smooth stain —
#: which has little deviation — is paper and only the sharp strokes of
#: type are ink; ``percentile`` is the page-wide mask of ``mdcs.fidelity``
#: (ink is the darkest decile of what is clearly darker than its own
#: tile's paper, paper each tile's bright decile), which read a dark
#: stain as a wall of ink and bridged the lines under it until EL-181
#: taught it to judge dark against each tile's own paper. Sauvola is the
#: default because it measured the owner's stained paste-up page to the
#: reader's counts where the percentile mask of the day found a third of
#: the lines, and measured the clean page the same (9, 21, 8).
#: ``MDCS_LINE_MASK`` overrides it.
LINE_MASK_ENV = "MDCS_LINE_MASK"
DEFAULT_LINE_MASK = "sauvola"
LINE_MASKS = ("sauvola", "percentile")

#: Sauvola's window is this many x-heights wide: wide enough to hold a
#: letter and the paper around it, narrow enough to follow a stain's
#: shading from one line to the next.
SAUVOLA_WINDOW_X_HEIGHTS = 2.5
#: Sauvola's ``k``: how far below the local mean, in units of the local
#: deviation, a pixel must fall to be ink. 0.2–0.3 is the usual range
#: for printed text; 0.25 keeps faint strokes without taking the grain
#: of the paper.
SAUVOLA_K = 0.25
#: The dynamic range of the deviation for 8-bit grey, Sauvola's ``R``.
SAUVOLA_R = 128.0
#: When no line can be found to estimate the x-height from, it is taken
#: as this share of the image's height, which is a small book face on a
#: photograph of a whole page.
FALLBACK_X_HEIGHT_SHARE = 0.01


def sauvola_mask(gray: np.ndarray, window: int, k: float = SAUVOLA_K) -> np.ndarray:
    """True where ``gray`` (8-bit, one channel) carries ink by Sauvola's
    rule: darker than ``mean * (1 + k * (deviation / R - 1))`` over a
    ``window``-pixel square around it.

    The local mean and deviation come from two ``cv2.boxFilter`` passes
    (the mean, and the mean of squares), which cost a few hundredths of a
    second on a 2,400-pixel page; the rule itself is Sauvola and
    Pietikäinen's (2000), as the document-analysis libraries implement it.
    """
    import cv2

    if gray.ndim != 2:
        raise ValueError("sauvola_mask takes a single-channel image.")
    window = max(3, int(window) | 1)
    values = np.asarray(gray, dtype=np.float32)
    mean = cv2.boxFilter(values, cv2.CV_32F, (window, window), normalize=True)
    mean_sq = cv2.boxFilter(values * values, cv2.CV_32F, (window, window), normalize=True)
    deviation = np.sqrt(np.maximum(mean_sq - mean * mean, 0.0))
    threshold = mean * (1.0 + k * (deviation / SAUVOLA_R - 1.0))
    return values < threshold


def _x_height_estimate(page: Image.Image, mask: np.ndarray | None = None) -> float:
    """The page's x-height in pixels, from a first pass with the
    percentile mask: the median core height of the runs its strips find.
    Falls back to ``FALLBACK_X_HEIGHT_SHARE`` of the height when the page
    shows no lines."""
    mask = _ink_mask(page) if mask is None else mask
    cores: list[int] = []
    if mask.any():
        for found in _strip_lines(mask):
            cores.extend(core_bottom - core_top for _, _, core_top, core_bottom in found)
    cores = [core for core in cores if core > 0]
    if len(cores) < 3:
        return max(2.0, FALLBACK_X_HEIGHT_SHARE * mask.shape[0])
    return max(2.0, float(np.median(cores)))


def line_mask_name(name: str | None = None) -> str:
    """The ink mask the measurement uses: ``name``, else ``MDCS_LINE_MASK``,
    else the default."""
    chosen = (name or os.environ.get(LINE_MASK_ENV) or DEFAULT_LINE_MASK).strip().lower()
    return chosen if chosen in LINE_MASKS else DEFAULT_LINE_MASK


def page_mask(page: Image.Image, mask: str | None = None) -> np.ndarray:
    """The ink mask of ``page`` (an RGB image at measuring size) by the
    chosen rule, as a boolean array."""
    if line_mask_name(mask) == "percentile":
        return _ink_mask(page)
    gray = np.asarray(page.convert("L"), dtype=np.uint8)
    window = int(round(SAUVOLA_WINDOW_X_HEIGHTS * _x_height_estimate(page)))
    return sauvola_mask(gray, window)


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
        # A run a hair below the one before is the same line broken at a
        # row with little ink (between an x-height and its descenders) —
        # unless joining them would make a band taller than a line, in
        # which case they are two lines set tight, whose descenders and
        # ascenders nearly touch (sourcebook quotations, 2026-10-22).
        if (
            merged
            and start - merged[-1][1] < typical / 3.0
            and stop - merged[-1][0] <= MERGED_LINE_SHARE * typical
        ):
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
    band: np.ndarray,
    *,
    top: int,
    left: int,
    baseline: float,
    x_height: float,
    page_width: int,
    page_height: int,
    field: np.ndarray | None = None,
) -> LineBox | None:
    """The box of one line from ``band``, the rows of the block's region
    it occupies, whose first row is ``top`` and first column ``left`` on
    the page the lines are measured on."""
    if band.size == 0:
        return None
    bottom = top + band.shape[0]
    # The width is read off the line's core rows — its x-height, where
    # every letter has ink — not the whole band: the band's first rows
    # hold the descenders of the line above and its last the ascenders
    # of the line below where lines are set tight, and those would pull
    # the line's edges out to theirs (page 743, 2026-10-22).
    core_top = int(max(0, round(baseline - top - x_height)))
    core_bottom = int(min(band.shape[0], round(baseline - top)))
    core = band[core_top:core_bottom] if core_bottom - core_top >= 2 else band
    col_ink = core.mean(axis=0)
    inked = np.flatnonzero(col_ink > 0)
    if inked.size == 0:
        col_ink = band.mean(axis=0)
        inked = np.flatnonzero(col_ink > 0)
    if inked.size == 0:
        return None
    # The 1st and 99th percentiles of inked columns, so a speck beside the
    # line does not widen it.
    x0 = left + float(np.percentile(inked, 1))
    x1 = left + float(np.percentile(inked, 99)) + 1.0
    top_row, bottom_row = float(top), float(bottom)
    if field is not None:
        # Measured on the levelled page; reported on the photograph, the
        # frame the reader's boxes refer to.
        from mdcs.dewarp import box_to_original

        top_row, bottom_row, baseline = box_to_original(
            field, top, bottom, baseline, int(x0), int(np.ceil(x1))
        )
    return LineBox(
        x=round(x0 / page_width, 5),
        y=round(top_row / page_height, 5),
        width=round((x1 - x0) / page_width, 5),
        height=round((bottom_row - top_row) / page_height, 5),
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


def _strip_edges(width: int) -> np.ndarray:
    """The column edges of the strips a region ``width`` pixels wide is
    read in: ``count + 1`` values from 0 to ``width``."""
    count = max(1, min(MAX_STRIPS, width // STRIP_WIDTH)) if width >= STRIP_MIN_WIDTH else 1
    return np.linspace(0, width, count + 1).astype(int)


def _strip_lines(region: np.ndarray) -> list[list[tuple[int, int, int, int]]]:
    """Each strip's lines as (start, stop, core_top, core_bottom) rows."""
    edges = _strip_edges(region.shape[1])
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
#: A run seen in one strip alone is kept as a line when it is at least
#: this share of a typical run's height (and overlaps no other line).
LONE_LINE_SHARE = 0.6


#: A run of one strip: (strip, start, stop, core_top, core_bottom).
StripRun = tuple[int, int, int, int, int]


def _chains(strips: list[list[tuple[int, int, int, int]]]) -> list[list[StripRun]]:
    """The lines of a block as chains of its strips' runs, top to bottom.

    A line is a chain of runs through neighbouring strips whose rows
    overlap: the chain follows a line that slopes or curves across the
    block, and a short last line that reaches only the first strips is a
    chain of its own rather than a count the other strips disagree with.
    Each chain's runs are sorted by strip. These are the chains before
    ``_joined_lines`` joins broken ones back together, so a chain here is
    never more than one line — which is what the dewarp fits its
    baselines to (``mdcs.dewarp``).
    """
    candidates: list[StripRun] = [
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
    # is a speck or a shadow's edge rather than a line — unless it is as
    # tall as a line and shares no rows with any other chain: a one-word
    # last line ("court.", "action.") fills one strip and no more
    # (2026-10-22). A speck beside a line shares that line's rows.
    support = 2 if len(strips) >= 4 else 1
    typical = float(np.median([run[2] - run[1] for run in runs])) if runs else 0.0
    members_by_root = list(groups.values())

    def rows_of(members: list) -> tuple[int, int]:
        return min(run[1] for run in members), max(run[2] for run in members)

    def alone_but_a_line(members: list) -> bool:
        start, stop = rows_of(members)
        if stop - start < LONE_LINE_SHARE * typical:
            return False
        for others in members_by_root:
            if others is members:
                continue
            other_start, other_stop = rows_of(others)
            if min(stop, other_stop) - max(start, other_start) > 0:
                return False
        return True

    chains = [
        sorted(members, key=lambda run: run[0])
        for members in members_by_root
        if len({run[0] for run in members}) >= support or alone_but_a_line(members)
    ]
    chains.sort(key=lambda members: min(run[1] for run in members))
    return chains


def _joined_lines(
    strips: list[list[tuple[int, int, int, int]]],
) -> list[tuple[int, int, float, float]]:
    """The block's lines from its strips: (start, stop, baseline, x_height).

    The chains of ``_chains``, with a line's rows the union of its runs',
    its baseline and x-height the medians over them, so a sloping line
    keeps a middle baseline.
    """
    chains = _chains(strips)
    if not chains:
        return []

    def overlapping(a: tuple, b: tuple) -> bool:
        shared = min(a[2], b[2]) - max(a[1], b[1])
        shortest = min(a[2] - a[1], b[2] - b[1])
        return shortest > 0 and shared >= OVERLAP_SHARE * shortest

    # Two chains that overlap in rows are one line whose chain broke where
    # a strip's run was set aside; they are joined back.
    joined: list[list[StripRun]] = []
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


def _block_region(
    mask: np.ndarray,
    *,
    top: int,
    bottom: int,
    left: int,
    right: int,
    field: np.ndarray | None,
) -> tuple[np.ndarray, int]:
    """The rows and columns of a block's box as a region of ``mask``, and
    the region's first row. With a ``field`` the box was drawn on the
    photograph and the mask is the levelled page: the region is the rows
    that lie inside the box over all its columns there
    (``mdcs.dewarp.box_to_dewarped``)."""
    if field is None:
        return mask[top:bottom, left:right], top
    from mdcs.dewarp import box_to_dewarped

    top_d, bottom_d = box_to_dewarped(field, top, bottom, left, right)
    return mask[top_d:bottom_d, left:right], top_d


def text_column(
    blocks: Sequence[LayoutBlock], page_width: int
) -> tuple[int, int] | None:
    """The columns of the page's text block: from the leftmost measured
    block's box to the rightmost's, widened by ``COLUMN_PAD``.

    A reader's box is drawn to the ink it saw and clips the ends of the
    longest lines — on the owner's sourcebook by 15–25% of a line on the
    readings made before 2026-10-17, enough that the words of a paragraph
    could not be fitted onto its measured lines. The lines of every block
    are therefore read across the whole column, where a line's own ink
    says how wide it is; the block's box still says which rows are its.
    """
    boxes = [
        block.bounding_box
        for block in blocks
        if block.kind in COLUMN_KINDS and block.bounding_box is not None
    ]
    if not boxes:
        return None
    pad = int(COLUMN_PAD * page_width)
    left = max(0, int(min(box.x for box in boxes) * page_width) - pad)
    right = min(page_width, int(max(box.x + box.width for box in boxes) * page_width) + pad)
    return (left, right) if right - left >= 2 else None


def _block_lines(
    mask: np.ndarray,
    block: LayoutBlock,
    page_width: int,
    page_height: int,
    field: np.ndarray | None = None,
    column: tuple[int, int] | None = None,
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
    region, top = _block_region(
        mask, top=top, bottom=bottom, left=left, right=right, field=field
    )
    if region.shape[0] < 2 or region.shape[1] < 2:
        return []
    # The lines are found inside the box, whose width keeps the strips
    # and their chains to this block's slope; each line's own width is
    # then read across the text column, where the ink of a line the box
    # clipped still is (``text_column``).
    wide_left, wide_right = left, right
    if column is not None:
        wide_left = min(left, column[0])
        wide_right = max(right, column[1])
    wide = mask[top : top + region.shape[0], wide_left:wide_right]
    lines: list[LineBox] = []
    for start, stop, baseline, x_height in _joined_lines(_strip_lines(region)):
        line = _line_box(
            wide[start:stop],
            top=top + start,
            left=wide_left,
            baseline=top + baseline,
            x_height=x_height,
            page_width=page_width,
            page_height=page_height,
            field=field,
        )
        if line is not None:
            lines.append(line)
    return lines


def _median(values: Iterable[float]) -> float | None:
    data = [float(value) for value in values]
    return float(np.median(data)) if data else None


#: A line whose baseline lies within this many line pitches outside a
#: block's box still belongs to the block: a reader's box is drawn to the
#: ink it saw and stops short of a paragraph's last line more often than
#: not (page 869 of the owner's sourcebook: every box clipped its last
#: line, 2026-10-22). Within a pitch the line can only be this block's.
BOX_SLACK_PITCHES = 0.75


def page_lines(
    mask: np.ndarray,
    column: tuple[int, int],
) -> list[tuple[int, int, float, float]]:
    """Every printed line of the text column, top to bottom, as
    (start, stop, baseline, x_height) rows of ``mask``."""
    left, right = column
    region = mask[:, left:right]
    if region.shape[0] < 2 or region.shape[1] < 2:
        return []
    return _joined_lines(_strip_lines(region))


def _block_rows(
    block: LayoutBlock,
    page_width: int,
    page_height: int,
    field: np.ndarray | None,
) -> tuple[int, int] | None:
    """The rows of the block's box on the page the lines are found on."""
    box = block.bounding_box
    if box is None or box.width <= 0 or box.height <= 0:
        return None
    pad_y = int(BOX_PAD * page_height)
    left = max(0, int(box.x * page_width))
    right = min(page_width, int((box.x + box.width) * page_width))
    top = max(0, int(box.y * page_height) - pad_y)
    bottom = min(page_height, int((box.y + box.height) * page_height) + pad_y)
    if right - left < 2 or bottom - top < 2:
        return None
    if field is not None:
        from mdcs.dewarp import box_to_dewarped

        top, bottom = box_to_dewarped(field, top, bottom, left, right)
    return top, bottom


def assign_lines(
    found: Sequence[tuple[int, int, float, float]],
    rows: dict[str, tuple[int, int]],
    expected: dict[str, int] | None = None,
) -> dict[str, list[int]]:
    """Which of the page's lines (by index) belong to which block.

    The lines are dealt top to bottom and the blocks stand in the order
    of their boxes, so a line never goes to a block above one that has
    already taken a line. A line belongs to the block whose rows hold
    its baseline; a line that no box holds goes to the nearest box when
    it lies within ``BOX_SLACK_PITCHES`` of it — the last line a reader's
    box stopped short of — and to none otherwise. A line inside two
    boxes, where a reader drew the lower box up over the paragraph
    before it, stays with the upper block while that block is still
    short of the lines the reader counted for it (``expected``), and
    goes to the lower one once the upper is full; without a count, to
    the one whose middle is nearer.
    """
    if not found or not rows:
        return {}
    expected = expected or {}
    baselines = [line[2] for line in found]
    gaps = [b - a for a, b in zip(baselines, baselines[1:]) if b > a]
    pitch = float(np.median(gaps)) if gaps else float(np.median([line[1] - line[0] for line in found]) or 1.0)
    slack = BOX_SLACK_PITCHES * pitch
    order = sorted(rows, key=lambda block_id: (rows[block_id][0], rows[block_id][1]))
    rank = {block_id: position for position, block_id in enumerate(order)}
    assigned: dict[str, list[int]] = {block_id: [] for block_id in rows}
    reached = 0  # no line goes to a block before this one in the order
    for index in sorted(range(len(found)), key=lambda i: found[i][2]):
        start, stop, baseline, _ = found[index]
        # The block the dealing has reached, still short of the lines the
        # reader counted for it, takes a line within reach of its box's
        # foot before any box below is consulted: the box below was drawn
        # up over this block's last line (page 743, 2026-10-22).
        current = order[reached]
        wanted = expected.get(current)
        if (
            wanted is not None
            and len(assigned[current]) < wanted
            and assigned[current]
            and baseline <= rows[current][1] + slack
        ):
            assigned[current].append(index)
            continue
        inside = [
            block_id
            for block_id, (top, bottom) in rows.items()
            if top <= baseline <= bottom and rank[block_id] >= reached
        ]
        if not inside:
            near = [
                (min(abs(baseline - top), abs(baseline - bottom)), block_id)
                for block_id, (top, bottom) in rows.items()
                if rank[block_id] >= reached
            ]
            if not near:
                continue
            distance, block_id = min(near)
            if distance > slack:
                continue
            inside = [block_id]
        if len(inside) > 1:
            inside.sort(key=lambda block_id: rank[block_id])
            upper = inside[0]
            wanted = expected.get(upper)
            if wanted is not None:
                chosen = upper if len(assigned[upper]) < wanted else inside[1]
            else:
                chosen = min(
                    inside,
                    key=lambda block_id: abs(
                        baseline - (rows[block_id][0] + rows[block_id][1]) / 2.0
                    ),
                )
            inside = [chosen]
        assigned[inside[0]].append(index)
        reached = rank[inside[0]]
    return {block_id: indexes for block_id, indexes in assigned.items() if indexes}


def measure_page(
    image: Image.Image,
    blocks: Sequence[LayoutBlock],
    *,
    dewarp: bool = True,
    ink_mask: str | None = None,
) -> PageGeometry | None:
    """The printed lines inside each block's box, measured on ``image``.

    The lines are found once, over the page's whole text column
    (``text_column``), so a line that a reader's box clipped — at its
    end, or the whole last line of a paragraph — is found all the same;
    each line then goes to the block whose box holds its baseline, with a
    little slack (``assign_lines``). With ``dewarp`` the page's lines are
    levelled first (``mdcs.dewarp.straighten_curvature``) and measured
    level, so lines that slope across a block do not fuse; the boxes come
    back in the frame of ``image`` itself, mapped through the levelling
    field, so they and the reader's boxes refer to the same photograph.
    ``ink_mask`` names the mask (``LINE_MASKS``); unset, ``MDCS_LINE_MASK``
    or the default decides.

    Returns None when the image has no measurable ink or no block carries a
    box. Blocks of other kinds, and blocks in which no line is found, are
    left out of the result rather than given empty lists, so a caller can
    tell "not measured" from "measured, nothing there" by their absence.
    """
    page = _resized(image.convert("RGB"))
    width, height = page.size
    if width < 2 or height < 2:
        return None
    mask = page_mask(page, ink_mask)
    if not mask.any():
        return None
    field: np.ndarray | None = None
    if dewarp:
        from mdcs.dewarp import straighten_curvature

        levelled, info = straighten_curvature(page, mask=mask)
        if info["applied"]:
            field = info["field"]
            mask = page_mask(levelled, ink_mask)
    measured = [block for block in blocks if block.kind in MEASURED_KINDS]
    rows: dict[str, tuple[int, int]] = {}
    for block in measured:
        span = _block_rows(block, width, height, field)
        if span is not None:
            rows[block.id] = span
    if not rows:
        return None
    column = text_column(blocks, width)
    if column is None:
        boxes = [block.bounding_box for block in measured if block.bounding_box is not None]
        pad = int(COLUMN_PAD * width)
        column = (
            max(0, int(min(box.x for box in boxes) * width) - pad),
            min(width, int(max(box.x + box.width for box in boxes) * width) + pad),
        )
    found = page_lines(mask, column)
    if not found:
        return None
    expected = {
        block.id: len(block.lines)
        for block in measured
        if block.lines and block.id in rows
    }
    assigned = assign_lines(found, rows, expected)
    lines: dict[str, list[LineBox]] = {}
    reach = int(LINE_REACH * width)
    for block in measured:
        indexes = assigned.get(block.id)
        if not indexes:
            continue
        # A line's width is read a little beyond its block's box — where
        # the letters a reader's box clipped still are — but not across
        # the whole column, where the end of a neighbouring line on a
        # page the levelling did not flatten would pull its edge out.
        box = block.bounding_box
        left = max(column[0], int(box.x * width) - reach)
        right = min(column[1], int((box.x + box.width) * width) + reach)
        if right - left < 2:
            continue
        boxed: list[LineBox] = []
        for index in indexes:
            start, stop, baseline, x_height = found[index]
            line = _line_box(
                mask[start:stop, left:right],
                top=start,
                left=left,
                baseline=baseline,
                x_height=x_height,
                page_width=width,
                page_height=height,
                field=field,
            )
            if line is not None:
                boxed.append(line)
        if boxed:
            lines[block.id] = boxed
    if not lines:
        return None
    typical = _median(line.height for found_lines in lines.values() for line in found_lines) or 0.0
    lines = {
        block_id: [line for line in found_lines if line.height >= SLIVER_SHARE * typical]
        for block_id, found_lines in lines.items()
    }
    lines = {block_id: found_lines for block_id, found_lines in lines.items() if found_lines}
    if not lines:
        return None
    running = [found_lines for found_lines in lines.values() if len(found_lines) >= 2]
    witnesses = [line for found_lines in (running or list(lines.values())) for line in found_lines]
    pitches: list[float] = []
    for found_lines in running:
        for before, after in zip(found_lines, found_lines[1:]):
            pitches.append(after.baseline - before.baseline)
    return PageGeometry(
        width=width,
        height=height,
        lines=lines,
        x_height=_median(line.x_height for line in witnesses),
        pitch=_median(pitch for pitch in pitches if pitch > 0),
        method=GEOMETRY_METHOD,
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
    "DEFAULT_LINE_MASK",
    "GEOMETRY_METHOD",
    "LINE_MASKS",
    "LINE_MASK_ENV",
    "MEASURED_KINDS",
    "line_mask_name",
    "measure_document",
    "measure_document_bytes",
    "measure_page",
    "page_mask",
    "sauvola_mask",
    "text_column",
    "page_lines",
    "assign_lines",
]
