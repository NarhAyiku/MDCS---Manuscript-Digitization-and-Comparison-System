"""Measure a finished page against the photograph it was read from.

The finished book is a typeset edition, not a scan: the same words, in the
book's own type, structure and emphasis. The owner's question is the right
one — does the page that comes out look like the page that went in? — and
until now the answer was asserted, never measured. This module measures it.

Both sides are reduced to the same handful of numbers a reader notices
without reading: how many lines of text the page carries, where the text
block starts and ends, how far it reaches left and right, and how dense the
ink is. The photograph is measured from its levelled image; the finished
page is measured from a rendering of the PDF. The two are compared, each
difference is written out in plain words, and the page gets a score out of
a hundred. Nothing here reads the text: the words were checked when the
page was read, and a person checks them again beside the photograph. This
is about the shape of the page.

The measurements are deliberately simple — ink projections, not layout
analysis — so they behave the same on a crisp scan and on a phone
photograph with a shadow across one corner: the paper is found first and
only the paper is measured, the central band of it is what is measured
for lines, and thresholds are relative to the page's own paper and ink
rather than fixed.
"""

from __future__ import annotations

import io
import warnings
from dataclasses import asdict, dataclass, field
from typing import Any, Mapping, Sequence

import numpy as np
from PIL import Image

#: A page scores from 0 to 100; below this it is flagged for a person.
FLAG_BELOW = 70

#: The columns of the paper measured for lines, as fractions of its width.
#: The outer tenths are left out: a photograph's edges carry the binding's
#: shadow and the table, a rendering's carry nothing, and neither is text.
_BAND = (0.10, 0.90)

#: Finding the paper in a photograph. A pixel is surround-dark below this
#: fraction of the paper's brightness, and a row at the image's border
#: belongs to the surround while more than a seventh of it is that dark;
#: the walk from the centre outward ends at a step down of this fraction
#: of the paper's brightness, confirmed over a window this fraction of
#: the axis long; and this fraction of the paper is trimmed inside each
#: edge that was found, where the page's own edge and the binding's
#: shadow lie.
_PAPER_DARK = 0.55
_PAPER_STEP = 0.10
_PAPER_WINDOW = 0.015
_PAPER_TRIM = 0.015


@dataclass(frozen=True)
class PageMeasures:
    """What one page looks like, as numbers: the shape of its text.

    Every length is a fraction of the page's own height or width, so a
    photograph at 3,000 pixels and a rendering at 1,000 compare directly.
    """

    line_count: int
    text_top: float
    text_bottom: float
    text_left: float
    text_right: float
    #: Ink pixels as a fraction of the text block's area: how dark the page
    #: reads. Bold type, tight leading and small margins all raise it.
    ink_density: float
    #: The typical distance from one line to the next, as a fraction of
    #: the page's height; the leading, seen from the outside.
    line_pitch: float
    #: How many lines sit in the top, middle and bottom third of the page.
    #: A page with the right number of lines in the wrong places — the
    #: photograph's text set higher, or a curved page's lines drifting —
    #: shows here when the total hides it.
    band_lines: tuple[int, int, int] = (0, 0, 0)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["band_lines"] = list(self.band_lines)
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "PageMeasures":
        bands = data.get("band_lines") or (0, 0, 0)
        return cls(
            line_count=int(data.get("line_count", 0)),
            text_top=float(data.get("text_top", 0.0)),
            text_bottom=float(data.get("text_bottom", 0.0)),
            text_left=float(data.get("text_left", 0.0)),
            text_right=float(data.get("text_right", 0.0)),
            ink_density=float(data.get("ink_density", 0.0)),
            line_pitch=float(data.get("line_pitch", 0.0)),
            band_lines=tuple(int(value) for value in list(bands)[:3]) + (0,) * (3 - len(list(bands)[:3])),
        )

    @property
    def block_height(self) -> float:
        return max(0.0, self.text_bottom - self.text_top)


@dataclass(frozen=True)
class PageFidelity:
    """How one finished page compares with its photograph."""

    score: int
    notes: list[str]
    photo: PageMeasures
    finished: PageMeasures
    #: Structure the reading knew about and the finished page should keep.
    structure: dict[str, Any] = field(default_factory=dict)

    @property
    def flagged(self) -> bool:
        return self.score < FLAG_BELOW

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": self.score,
            "notes": list(self.notes),
            "photo": self.photo.to_dict(),
            "finished": self.finished.to_dict(),
            "structure": dict(self.structure),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "PageFidelity":
        return cls(
            score=int(data.get("score", 0)),
            notes=[str(note) for note in data.get("notes", [])],
            photo=PageMeasures.from_dict(data.get("photo") or {}),
            finished=PageMeasures.from_dict(data.get("finished") or {}),
            structure=dict(data.get("structure") or {}),
        )


# --- measuring an image ---------------------------------------------------


def _ink_mask(image: Image.Image, *, depth: float = 1 / 3) -> np.ndarray:
    """True where the page carries ink, judged against its own paper.

    ``depth`` is how far from the paper towards the ink a pixel must be
    to count: a third of the way by default, half the way for the
    stricter mask that leaves out what shows through from the other side
    of the leaf.

    Paper is the bright ninth decile of each tile of the page, taken tile
    by tile because a photograph's shading moves it across the sheet, and
    as a high decile rather than a median because a tile of dense type is
    mostly ink and its median would be ink too. Ink is taken once for the
    whole page, as the darker tenth of whatever is clearly darker than
    its own tile's paper. A pixel darker than the point a third of the
    way from its tile's paper to the page's ink is ink. A shadow across a
    corner darkens that corner's paper reference along with its pixels,
    so the shadow is not read as a wall of text — which is what happened
    when the ink reference was taken per band: a blank, shaded band's
    darkest pixels were shaded paper. And a pixel counts as clearly
    darker only against its own tile's paper, not the page's brightest:
    on a page shaded a third darker at one corner, the shaded paper is
    well below the bright paper, and if it were allowed into the ink
    reference the reference would be shaded paper and the shaded corner
    would read as a wall of text.
    """

    gray = np.asarray(image.convert("L"), dtype=np.float32)
    height, width = gray.shape
    mask = np.zeros_like(gray, dtype=bool)
    if height == 0 or width == 0:
        return mask
    rows = max(1, min(16, height // 64))
    cols = max(1, min(8, width // 64))
    row_edges = np.linspace(0, height, rows + 1).astype(int)
    col_edges = np.linspace(0, width, cols + 1).astype(int)
    tiles: list[tuple[int, int, int, int, float]] = []
    dark_parts: list[np.ndarray] = []
    for top, bottom in zip(row_edges[:-1], row_edges[1:]):
        for left, right in zip(col_edges[:-1], col_edges[1:]):
            tile = gray[top:bottom, left:right]
            if tile.size == 0:
                continue
            paper = float(np.percentile(tile, 90))
            tiles.append((top, bottom, left, right, paper))
            dark_parts.append(tile[tile < paper - 48])
    dark = np.concatenate(dark_parts) if dark_parts else np.zeros(0, dtype=np.float32)
    if dark.size == 0:
        # A page with no ink at all: blank paper, or sky.
        return mask
    # The page's ink is the darker tenth of its clearly dark pixels. Taking
    # ink as a fixed low percentile of the whole page fails on a page with
    # one short line on it, where the second percentile is still paper.
    ink = float(np.percentile(dark, 10))
    for top, bottom, left, right, paper in tiles:
        if paper - ink < 24:
            continue
        threshold = paper - (paper - ink) * depth
        mask[top:bottom, left:right] = gray[top:bottom, left:right] < threshold
    return mask


def _split_at_valleys(
    runs: list[tuple[int, int]], row_ink: np.ndarray, window: int, least: int
) -> list[tuple[int, int]]:
    """Runs of inked rows cut where the ink between two lines dips.

    Lines of type leaded tightly, photographed a little off true or with
    dot leaders to the baseline, never let the row profile fall to the
    threshold between them, and a run of inked rows then holds several
    lines. Within a line the profile rises and falls once; between two
    lines it dips. So each run's profile, smoothed over ``window`` rows,
    is cut at every valley below ``_VALLEY`` of the lower of the peaks on
    either side of it, deepest valleys first, and never into a piece
    shorter than ``least`` rows, half a line, since the dip between a
    line's ascenders and its x-height is not a line. A run with one hump
    — one line, however tall its type — is never cut, so a rendering,
    whose lines are parted by blank rows already, is counted as before.
    """

    window = max(3, window)
    least = max(window, least)
    kernel = np.ones(window, dtype=np.float64) / window
    pieces: list[tuple[int, int]] = []
    for start, stop in runs:
        if stop - start < 3 * window:
            pieces.append((start, stop))
            continue
        smooth = np.convolve(row_ink[start:stop].astype(np.float64), kernel, mode="same")
        inner = np.arange(1, len(smooth) - 1)
        minima = inner[(smooth[inner] < smooth[inner - 1]) & (smooth[inner] <= smooth[inner + 1])]
        cuts: list[int] = []
        for index in sorted(minima, key=lambda i: smooth[i]):
            left = max([c for c in cuts if c < index], default=0)
            right = min([c for c in cuts if c > index], default=len(smooth))
            if index - left < least or right - index < least:
                continue
            peaks = min(float(smooth[left:index].max()), float(smooth[index:right].max()))
            if smooth[index] < peaks * _VALLEY:
                cuts.append(int(index))
        edges = [0] + sorted(cuts) + [len(smooth)]
        pieces.extend((start + a, start + b) for a, b in zip(edges[:-1], edges[1:]))
    return pieces


def _runs(flags: np.ndarray) -> list[tuple[int, int]]:
    """Start and end (exclusive) of each run of True."""

    runs: list[tuple[int, int]] = []
    start: int | None = None
    for index, flag in enumerate(flags):
        if flag and start is None:
            start = index
        elif not flag and start is not None:
            runs.append((start, index))
            start = None
    if start is not None:
        runs.append((start, len(flags)))
    return runs


def _paper_span(sample: np.ndarray, axis: int) -> tuple[int, int, bool, bool]:
    """Where the paper lies along one axis of a photograph.

    ``sample`` is the page's luminance, thinned; ``axis`` is the one each
    row (or column) runs along. Two things are known about a photographed
    page that a measurement can use. The surround — the desk, the black
    beyond the book, the binding's shadow — touches the image's border and
    is dark where the paper is bright, so the paper begins where, walking
    in from each border, the rows stop carrying a fair share of pixels
    darker than ``_PAPER_DARK`` of the paper. A line of type is dark too,
    but it does not touch the border, and a tilted page edge, which does,
    darkens part of each row along it and is walked past the same way.
    And the page's edge is a step where shading is a slope: a desk only a
    fifth darker than the paper, as above the sourcebook's title page, is
    as bright as the shaded top of another page but arrives all at once.
    So the span is walked from its centre outward, and ends where the
    paper's brightness over the next window of rows differs by more than
    ``_PAPER_STEP`` of itself from the window just inside — a step down
    into a shadow or a desk, or a step up onto the brighter strip of the
    facing page beyond a shallow gutter, which is not this page either;
    a page curling up to catch the light is a slope, not a step. The paper's
    brightness in a row is its ninth decile, so a dense line of type,
    even a bar of solid ink across most of the row, reads as paper; in a
    column it is the median of the pixels that are not surround-dark,
    which the amount of type in the column cannot move, because the
    shadow along the binding, which a column runs along, is a shallow
    step that a high decile smooths away.

    Returns the start, the end (exclusive) and whether each end was found
    inside the image rather than at its border: a rendering is paper to
    the edge on every side and is returned whole.
    """

    count = sample.shape[1 - axis]
    if count == 0 or sample.size == 0:
        return 0, count, False, False
    paper = np.percentile(sample, 90, axis=axis)
    reference = float(np.percentile(paper, 90))
    if reference <= 0:
        return 0, count, False, False
    dark = sample < reference * _PAPER_DARK
    if axis == 1:
        bright = paper
    else:
        with warnings.catch_warnings():
            # A column that is surround from top to bottom has no paper.
            warnings.simplefilter("ignore", RuntimeWarning)
            bright = np.nanmedian(np.where(dark, np.nan, sample), axis=axis)
        bright = np.nan_to_num(bright, nan=0.0)

    dark_share = dark.mean(axis=axis)
    low, high = 0, count
    while low < count and dark_share[low] > 0.15:
        low += 1
    while high > low and dark_share[high - 1] > 0.15:
        high -= 1
    if high - low < count * 0.2:
        return 0, count, False, False

    window = max(2, int(round(count * _PAPER_WINDOW)))
    tolerance = reference * _PAPER_STEP
    middle = (low + high) // 2
    stop = high
    for index in range(middle, high - window + 1):
        inner = float(np.median(bright[max(low, index - window) : index]))
        outer = float(np.median(bright[index : index + window]))
        if abs(outer - inner) > tolerance:
            stop = index
            break
    start = low
    for index in range(middle, low + window - 1, -1):
        inner = float(np.median(bright[index : min(high, index + window)]))
        outer = float(np.median(bright[index - window : index]))
        if abs(outer - inner) > tolerance:
            start = index
            break
    return start, stop, start > 0, stop < count


def _edge_line(sample: np.ndarray, reference: float, side: int) -> int | None:
    """A page's side edge drawn as a thin dark line, if the photograph has one.

    Beside the fore-edge of a book lies the strip of the other pages'
    edges, as bright as the paper, and between the two a thin shadow
    where this page ends — tilted a little when the page is, so it
    crosses columns and no column's own brightness shows it. The same
    line lies along the binding when the facing page is in the shot. It
    is found row by row: walking in from the side (``side`` is 0 for the
    left, 1 for the right), the first dark run that is thin and is
    followed by a stretch of bright paper is the edge in that row; when
    most rows agree, and within the outer part of the width, the edge is
    the position inside nine tenths of them. The top and bottom are not
    looked at this way: a thin dark line across the top of a page is a
    rule under the running head.

    Returns the edge as a column of ``sample``, measured from the left,
    or None.
    """

    height, width = sample.shape
    if height < 8 or width < 32:
        return None
    thin = max(1, int(round(width * 0.015)))
    margin = max(2, int(round(width * 0.03)))
    outer = int(round(width * 0.15))
    dark = sample < reference * 0.8
    if side == 1:
        dark = dark[:, ::-1]
    found: list[int] = []
    for row in dark:
        hits = np.flatnonzero(row[:outer])
        if hits.size == 0:
            continue
        start = int(hits[0])
        after = np.flatnonzero(~row[start:])
        length = int(after[0]) if after.size else len(row) - start
        if length > thin:
            continue
        beyond = row[start + length : start + length + margin]
        if beyond.size < margin or beyond.mean() > 0.1:
            continue
        found.append(start)
    if len(found) < height * 0.6:
        return None
    edge = int(np.percentile(found, 90))
    return width - edge if side == 1 else edge


def _find_paper(gray: np.ndarray) -> tuple[int, int, int, int]:
    """The paper's box in a page image: top, bottom, left, right (exclusive).

    A rendering, white to its edges, is returned whole. A photograph loses
    its surround, and ``_PAPER_TRIM`` of the paper inside each edge that
    was found, so the page's edge and the shadow along the binding are
    measured as neither text nor margin.
    """

    height, width = gray.shape
    stride = max(1, min(height, width) // 700)
    sample = gray[::stride, ::stride]
    spans = []
    for axis, extent in ((1, height), (0, width)):
        start, stop, found_start, found_stop = _paper_span(sample, axis)
        if axis == 0:
            rows = spans[0]
            inside = sample[rows[0] : max(rows[0] + 1, rows[1]), start:stop]
            reference = float(np.percentile(np.percentile(inside, 90, axis=1), 90))
            left_line = _edge_line(inside, reference, 0)
            right_line = _edge_line(inside, reference, 1)
            if left_line:
                start, found_start = start + left_line, True
            if right_line is not None and start + right_line < stop:
                stop, found_stop = start + right_line, True
        spans.append((start, stop, found_start, found_stop))
    boxes = []
    for (start, stop, found_start, found_stop), extent in zip(spans, (height, width)):
        start, stop = start * stride, min(extent, stop * stride)
        trim = int(round((stop - start) * _PAPER_TRIM))
        if found_start:
            start += trim
        if found_stop:
            stop -= trim
        if stop - start < 2:
            start, stop = 0, extent
        boxes.append((start, stop))
    (top, bottom), (left, right) = boxes
    return top, bottom, left, right


#: Levelling the lines. Skews up to this many degrees are tried, this many
#: degrees apart, and the lines are sheared level only when that sharpens
#: the row profile by more than this fraction: a rendering is level and
#: must measure as it is.
_LEVEL_LIMIT = 2.0
_LEVEL_STEP = 0.25
_LEVEL_GAIN = 0.02

#: A dip in a run of inked rows below this fraction of the lower of the
#: peaks beside it parts two lines of type.
_VALLEY = 0.7

#: On a photograph, inked columns of one line further apart than this
#: fraction of the width belong to different things: the line, and the
#: dust beyond it.
_COLUMN_GAP = 0.03


def _sheared_profile(mask: np.ndarray, tangent: float) -> np.ndarray:
    """The row profile of ``mask`` with each column shifted by its skew."""

    height, width = mask.shape
    profile = np.zeros(height, dtype=np.float64)
    for column in range(width):
        shift = int(round((column - width / 2.0) * tangent))
        if shift >= 0:
            profile[shift:] += mask[: height - shift, column]
        else:
            profile[: height + shift] += mask[-shift:, column]
    return profile / max(1, width)


def _level(mask: np.ndarray) -> np.ndarray:
    """The ink mask with its lines of type made level.

    A photograph a degree off true shifts the right end of a line a
    line's height from its left end, and the projection of two lines of
    tightly leaded type then overlaps: the gaps between them close and a
    whole group of lines counts as one. The skew is found by trying small
    shears of the central band at low resolution and keeping the one with
    the sharpest row profile; the whole mask is then sheared by it,
    column by column, so the measurement sees level lines. A rendering is
    level already and no shear sharpens it, so it is returned untouched.
    """

    height, width = mask.shape
    if height < 64 or width < 64:
        return mask
    step = max(1, height // 1200)
    band = mask[::step, int(width * _BAND[0]) : int(width * _BAND[1]) : step].astype(np.float32)
    if not band.any():
        return mask
    best_angle, best_gain = 0.0, 0.0
    flat = float(np.var(_sheared_profile(band, 0.0)))
    if flat <= 0:
        return mask
    angle = -_LEVEL_LIMIT
    while angle <= _LEVEL_LIMIT + 1e-9:
        if abs(angle) > 1e-9:
            gain = float(np.var(_sheared_profile(band, np.tan(np.radians(angle))))) / flat - 1.0
            if gain > best_gain:
                best_angle, best_gain = angle, gain
        angle += _LEVEL_STEP
    if best_gain < _LEVEL_GAIN:
        return mask
    tangent = float(np.tan(np.radians(best_angle)))
    level = np.zeros_like(mask)
    block = max(1, width // 256)
    for left in range(0, width, block):
        right = min(width, left + block)
        shift = int(round(((left + right) / 2.0 - width / 2.0) * tangent))
        if shift >= 0:
            level[shift:, left:right] = mask[: height - shift, left:right]
        else:
            level[: height + shift, left:right] = mask[-shift:, left:right]
    return level


def measure_image(image: Image.Image) -> PageMeasures:
    """Measure one page image, photograph or rendering alike.

    The paper is found first and everything is measured within it, as a
    fraction of the paper: a photograph's desk, binding shadow and page
    edge are not the page, and a rendering, which is paper to its edges,
    is measured whole.
    """

    gray_image = image.convert("L")
    gray = np.asarray(gray_image, dtype=np.float32)
    if gray.size == 0:
        return PageMeasures(0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    top, bottom, left, right = _find_paper(gray)
    photograph = (top, bottom, left, right) != (0, gray.shape[0], 0, gray.shape[1])
    if photograph:
        gray_image = gray_image.crop((left, top, right, bottom))
    mask = _level(_ink_mask(gray_image))
    height, width = mask.shape
    if height == 0 or width == 0:
        return PageMeasures(0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    left_col, right_col = int(width * _BAND[0]), int(width * _BAND[1])
    band = mask[:, left_col:right_col]
    row_ink = band.mean(axis=1)  # fraction of the band's pixels inked, per row
    if row_ink.max() <= 0:
        return PageMeasures(0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    # A row is part of a text line when it carries a tenth of the ink the
    # busiest rows carry; the busiest are taken as the 95th percentile so
    # one heavy rule across the page does not set the bar for everything.
    busy = float(np.percentile(row_ink[row_ink > 0], 95))
    text_rows = row_ink >= max(busy * 0.10, 0.004)
    runs = _runs(text_rows)
    if not runs:
        return PageMeasures(0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    # Lines are runs of inked rows, parted where the ink dips between two
    # lines a run holds together; descenders and ascenders can split one
    # line into two runs a row apart, so runs closer than a third of the
    # typical run are merged, and runs thinner than a third of the typical
    # run (a rule, a speck) are not counted as lines.
    heights = np.array([stop - start for start, stop in runs], dtype=float)
    typical = float(np.median(heights))
    merged: list[tuple[int, int]] = []
    for start, stop in runs:
        if merged and start - merged[-1][1] < typical / 3.0:
            merged[-1] = (merged[-1][0], stop)
        else:
            merged.append((start, stop))
    merged = _split_at_valleys(merged, row_ink, int(typical / 4), int(typical / 2))
    lines = [(s, e) for s, e in merged if (e - s) >= typical / 3.0]
    if not lines:
        lines = merged

    top_row, bottom_row = lines[0][0], lines[-1][1]
    text_top, text_bottom = top_row / height, bottom_row / height

    # Left and right: the columns that carry ink within the text rows, as
    # the 1st and 99th percentiles of inked columns so a stray mark at the
    # edge does not widen the block. A photograph carries more than stray
    # marks: dust, the shadow where the page's edge fades, and the type
    # showing through from the other side of the leaf — faint, but on
    # the bright side of a curling page dark enough for the ordinary
    # mask, and reaching wherever the other side's lines reach. So on a
    # photograph each line is measured on its own, through the stricter
    # mask: a line's ink is the one stretch of inked columns in its rows
    # that holds the most ink, allowing gaps of ``_COLUMN_GAP`` of the
    # width, which no word space reaches and which dust seldom bridges in
    # the rows of one line; the block reaches as far as its widest line.
    # A rendering has no dust and no other side.
    rows_mask = np.zeros(height, dtype=bool)
    for start, stop in lines:
        rows_mask[start:stop] = True
    if photograph:
        wide = _level(_ink_mask(gray_image, depth=0.5))
        allowance = max(1, int(round(width * _COLUMN_GAP)))
        lefts: list[int] = []
        rights: list[int] = []
        for start, stop in lines:
            line_ink = wide[start:stop].mean(axis=0)
            columns = np.flatnonzero(line_ink > max(line_ink.max() * 0.05, 0.002))
            if columns.size == 0:
                continue
            stretches: list[list[int]] = [[int(columns[0])]]
            for column in columns[1:]:
                if column - stretches[-1][-1] > allowance:
                    stretches.append([])
                stretches[-1].append(int(column))
            best = max(stretches, key=lambda cols: line_ink[cols].sum())
            lefts.append(best[0])
            rights.append(best[-1])
        if lefts:
            text_left, text_right = min(lefts) / width, max(rights) / width
        else:
            text_left, text_right = 0.0, 0.0
    else:
        block = mask[rows_mask]
        col_ink = block.mean(axis=0)
        inked_cols = np.flatnonzero(col_ink > max(col_ink.max() * 0.05, 0.002))
        if inked_cols.size:
            text_left = float(np.percentile(inked_cols, 1)) / width
            text_right = float(np.percentile(inked_cols, 99)) / width
        else:
            text_left, text_right = 0.0, 0.0

    area_cols = max(1, int((text_right - text_left) * width))
    ink_in_block = mask[top_row:bottom_row, int(text_left * width) : int(text_left * width) + area_cols]
    ink_density = float(ink_in_block.mean()) if ink_in_block.size else 0.0

    centres = np.array([(s + e) / 2.0 for s, e in lines])
    if len(lines) >= 2:
        line_pitch = float(np.median(np.diff(centres))) / height
    else:
        line_pitch = 0.0
    thirds = centres / height
    band_lines = (
        int((thirds < 1 / 3).sum()),
        int(((thirds >= 1 / 3) & (thirds < 2 / 3)).sum()),
        int((thirds >= 2 / 3).sum()),
    )

    return PageMeasures(
        line_count=len(lines),
        text_top=round(text_top, 4),
        text_bottom=round(text_bottom, 4),
        text_left=round(text_left, 4),
        text_right=round(text_right, 4),
        ink_density=round(ink_density, 4),
        line_pitch=round(line_pitch, 4),
        band_lines=band_lines,
    )


def measure_bytes(data: bytes) -> PageMeasures:
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        return measure_image(image)


# --- the finished page ----------------------------------------------------


def render_pdf_page(pdf: bytes, index: int, *, scale: float = 1.5) -> Image.Image:
    """One page of a PDF as an image. ``index`` is zero-based."""

    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(pdf)
    try:
        page = document[index]
        try:
            return page.render(scale=scale).to_pil().convert("RGB")
        finally:
            page.close()
    finally:
        document.close()


def pdf_page_count(pdf: bytes) -> int:
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(pdf)
    try:
        return len(document)
    finally:
        document.close()


def image_png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


# --- the comparison -------------------------------------------------------


def _pct(value: float) -> str:
    return f"{abs(value) * 100:.0f}%"


def compare(
    photo: PageMeasures,
    finished: PageMeasures,
    *,
    structure: Mapping[str, Any] | None = None,
) -> PageFidelity:
    """Score a finished page against its photograph and say what differs.

    Each difference costs points in proportion to how visible it is; the
    notes name the difference in the photograph's terms, so a person can
    look at the two pages and see what the number means. ``structure``
    carries what the reading knew — footnotes, emphasised runs, a running
    head, a folio — paired with what the finished page carries, as
    ``{"footnotes": (photo, finished), …}``.
    """

    notes: list[str] = []
    penalty = 0.0

    if photo.line_count and finished.line_count:
        delta = finished.line_count - photo.line_count
        if delta:
            penalty += min(30.0, abs(delta) * 4.0)
            more = "more" if delta > 0 else "fewer"
            notes.append(
                f"The finished page has {abs(delta)} {more} "
                f"line{'s' if abs(delta) != 1 else ''} than the photograph "
                f"({finished.line_count} against {photo.line_count})."
            )
    elif photo.line_count != finished.line_count:
        penalty += 30.0
        notes.append(
            "One side carries no measurable text: the photograph "
            f"{photo.line_count} line(s), the finished page {finished.line_count}."
        )

    # The same number of lines in different places: the finished page's
    # text set higher or lower than the photograph's, or a curved
    # photograph's lines drifting out of their thirds. Each band is
    # judged on its own so the total cannot hide it.
    band_drift = 0
    for name, before, after in zip(
        ("top", "middle", "bottom"), photo.band_lines, finished.band_lines
    ):
        if abs(after - before) >= 2 and (before or after):
            band_drift += abs(after - before)
            notes.append(
                f"The {name} third of the finished page carries {after} "
                f"line{'s' if after != 1 else ''} where the photograph's "
                f"carries {before}."
            )
    if band_drift:
        penalty += min(12.0, band_drift * 2.0)

    for name, before, after, cap in (
        ("starts", photo.text_top, finished.text_top, 20.0),
        ("ends", photo.text_bottom, finished.text_bottom, 20.0),
    ):
        delta = after - before
        if abs(delta) >= 0.03:
            penalty += min(cap, abs(delta) * 100.0)
            direction = "lower" if delta > 0 else "higher"
            notes.append(
                f"The text {name} {_pct(delta)} of the page {direction} than in "
                "the photograph."
            )

    for name, before, after in (
        ("left margin", photo.text_left, finished.text_left),
        ("right edge of the text", photo.text_right, finished.text_right),
    ):
        delta = after - before
        if abs(delta) >= 0.04:
            penalty += min(10.0, abs(delta) * 100.0)
            direction = "further in" if (delta > 0) == (name == "left margin") else "further out"
            notes.append(
                f"The {name} sits {_pct(delta)} of the page's width {direction} "
                "than in the photograph."
            )

    if photo.ink_density and finished.ink_density:
        ratio = finished.ink_density / photo.ink_density
        if ratio < 0.7 or ratio > 1.4:
            penalty += 10.0
            notes.append(
                "The finished page reads "
                + ("lighter" if ratio < 1 else "darker")
                + f" than the photograph (ink density {finished.ink_density:.3f} "
                f"against {photo.ink_density:.3f})."
            )

    kept: dict[str, Any] = {}
    for key, label in (
        ("footnotes", "footnote"),
        ("emphasis", "emphasised run"),
    ):
        pair = (structure or {}).get(key)
        if not pair:
            continue
        before, after = int(pair[0]), int(pair[1])
        kept[key] = [before, after]
        if before != after:
            penalty += min(15.0, abs(before - after) * 5.0)
            notes.append(
                f"The photograph has {before} {label}{'s' if before != 1 else ''}; "
                f"the finished page carries {after}."
            )
    for key, label in (("running_head", "running head"), ("folio", "page number")):
        pair = (structure or {}).get(key)
        if not pair:
            continue
        before, after = bool(pair[0]), bool(pair[1])
        kept[key] = [before, after]
        if before and not after:
            penalty += 8.0
            notes.append(f"The photograph has a {label}; the finished page does not.")
        elif after and not before:
            penalty += 4.0
            notes.append(f"The finished page has a {label} the photograph does not show.")

    score = int(round(max(0.0, 100.0 - penalty)))
    if not notes:
        notes.append("Lines, margins, density and structure match the photograph.")
    return PageFidelity(score=score, notes=notes, photo=photo, finished=finished, structure=kept)


@dataclass(frozen=True)
class BookFidelity:
    """The whole book's pages, scored."""

    pages: list[tuple[str, int | None, PageFidelity]]  # page_id, printed number, result

    @property
    def mean_score(self) -> float:
        if not self.pages:
            return 0.0
        return sum(result.score for _, _, result in self.pages) / len(self.pages)

    @property
    def flagged(self) -> list[tuple[str, int | None, PageFidelity]]:
        return [row for row in self.pages if row[2].flagged]

    def worst(self, count: int = 10) -> list[tuple[str, int | None, PageFidelity]]:
        return sorted(self.pages, key=lambda row: row[2].score)[:count]


def summarise(results: Sequence[tuple[str, int | None, PageFidelity]]) -> BookFidelity:
    return BookFidelity(pages=list(results))


__all__ = [
    "FLAG_BELOW",
    "BookFidelity",
    "PageFidelity",
    "PageMeasures",
    "compare",
    "image_png_bytes",
    "measure_bytes",
    "measure_image",
    "pdf_page_count",
    "render_pdf_page",
    "summarise",
]
