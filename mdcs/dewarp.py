"""Level the lines of a photographed page before they are measured.

A photographed page is never flat: its lines bow where the sheet curls
and slope where a pasted strip was laid down crooked. The line measurement
(``mdcs.line_geometry``) reads a block in narrow strips so a sloping line
is still one line, but when the slope across a block is larger than the
gap between its lines, the rows of neighbouring lines overlap and the
lines fuse. This module takes the slope and the bow out first, by
Leptonica's method (http://www.leptonica.org/dewarping.html) in OpenCV:

1. the ink centre of each long line, sampled column by column
   (``ink_centres``), and a least-squares *quadratic* through it
   (``fit_baselines``) — a higher order would follow the outliers;
2. a vertical disparity field — how far each pixel's row is from where a
   level page would have it — interpolated between the fitted lines on a
   coarse grid and resized to the page (``disparity_field``);
3. the page resampled through that field with ``cv2.remap``
   (``dewarp``).

``straighten_curvature`` ties them together and is the identity when the
page shows too few long lines to trust, or they are level already. The
field it returns maps a point of the levelled page back to the
photograph, which is how the measurement reports its lines in the frame
the reader's boxes refer to. The photograph the reader is sent is not
touched: this is for measuring, not for reading.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

import numpy as np
from PIL import Image

from mdcs.line_geometry import _chains, _strip_edges, _strip_lines, page_mask

#: A line is fitted when it reaches across this share of the page's width:
#: a short last line fixes the slope of nothing.
LONG_LINE_SHARE = 0.4
#: Fewer fitted lines than this and the page is left as it is.
MIN_LONG_LINES = 3
#: A page whose fitted lines never depart from level by this many pixels
#: is level; resampling it would only blur it.
MIN_DISPLACEMENT = 2.0
#: The ink centre of a line is sampled over columns this wide.
CENTRE_COLUMN = 24
#: A sample column needs this share of its pixels inked to count: a word
#: space has no centre.
MIN_CENTRE_INK = 0.03
#: A quadratic through fewer samples than this is not trusted.
MIN_FIT_POINTS = 8
#: A fit whose samples scatter more than this many pixels about it is
#: not one line — two that fused, or a line through a stain's edge.
MAX_FIT_RESIDUAL = 4.0
#: The disparity grid: this many columns, and a row every this many pixels.
FIELD_COLUMNS = 32
FIELD_ROW_STEP = 16

#: A piece of a line: the rows (top, bottom) it occupies over the columns
#: (left, right). A line that slopes is several pieces, one per strip.
Piece = tuple[int, int, int, int]


@dataclass(frozen=True)
class BaselineFit:
    """A quadratic ``y = a x² + b x + c`` through one line's ink centre
    over the columns ``left`` to ``right``."""

    a: float
    b: float
    c: float
    left: int
    right: int
    residual: float

    def y_at(self, x: Any) -> Any:
        return (self.a * x + self.b) * x + self.c

    @property
    def x_ref(self) -> float:
        return 0.5 * (self.left + self.right)

    @property
    def y_ref(self) -> float:
        """The row the line is levelled to: its fitted row at mid-span."""
        return float(self.y_at(self.x_ref))

    @property
    def sag(self) -> float:
        """How far the bow departs from the chord, in pixels."""
        half = 0.5 * (self.right - self.left)
        return abs(self.a) * half * half

    @property
    def displacement(self) -> float:
        """The line's largest departure from its levelled row."""
        xs = [self.left, self.right]
        if self.a:
            vertex = -self.b / (2.0 * self.a)
            if self.left < vertex < self.right:
                xs.append(vertex)
        return max(abs(float(self.y_at(x)) - self.y_ref) for x in xs)


def ink_centres(
    mask: np.ndarray, pieces: Sequence[Piece], *, step: int = CENTRE_COLUMN
) -> tuple[np.ndarray, np.ndarray]:
    """The ink centre of a line, column by column: ``(xs, ys)`` with one
    sample per ``step`` columns of each piece, the row being the
    ink-weighted mean row of the piece's band there."""
    xs: list[float] = []
    ys: list[float] = []
    for top, bottom, left, right in pieces:
        band = mask[top:bottom, left:right]
        if band.size == 0:
            continue
        rows = np.arange(top, bottom, dtype=np.float64)
        count = max(1, round((right - left) / step))
        edges = np.linspace(left, right, count + 1).astype(int)
        for a, b in zip(edges[:-1], edges[1:]):
            part = band[:, a - left : b - left]
            if part.size == 0:
                continue
            row_ink = part.sum(axis=1).astype(np.float64)
            total = row_ink.sum()
            if total < MIN_CENTRE_INK * part.size:
                continue
            xs.append(0.5 * (a + b))
            ys.append(float((rows * row_ink).sum() / total))
    return np.array(xs, dtype=np.float64), np.array(ys, dtype=np.float64)


def fit_baselines(
    mask: np.ndarray, lines: Sequence[Sequence[Piece]]
) -> list[BaselineFit]:
    """A quadratic through the ink centre of each of ``lines`` that reaches
    across ``LONG_LINE_SHARE`` of the page, top to bottom; a line whose
    centres scatter about the fit by more than ``MAX_FIT_RESIDUAL`` is
    left out, because it is not one line."""
    width = mask.shape[1]
    fits: list[BaselineFit] = []
    for pieces in lines:
        if not pieces:
            continue
        left = min(piece[2] for piece in pieces)
        right = max(piece[3] for piece in pieces)
        if right - left < LONG_LINE_SHARE * width:
            continue
        xs, ys = ink_centres(mask, pieces)
        if xs.size < MIN_FIT_POINTS or xs.max() - xs.min() < LONG_LINE_SHARE * width:
            continue
        a, b, c = np.polyfit(xs, ys, 2)
        residual = float(np.sqrt(np.mean((ys - np.polyval((a, b, c), xs)) ** 2)))
        if residual > MAX_FIT_RESIDUAL:
            continue
        fits.append(
            BaselineFit(float(a), float(b), float(c), int(xs.min()), int(xs.max()), residual)
        )
    fits.sort(key=lambda fit: fit.y_ref)
    return fits


def disparity_field(
    fits: Sequence[BaselineFit],
    shape: tuple[int, ...],
    *,
    columns: int = FIELD_COLUMNS,
    row_step: int = FIELD_ROW_STEP,
) -> np.ndarray:
    """The vertical disparity at every pixel of a page of ``shape``: how
    many rows further down the photograph the levelled page's pixel is.

    Each fitted line gives the disparity along its own row (its fitted
    row less its levelled row, held at its end values beyond its span);
    between lines it is interpolated row by row, and held beyond the
    first and last. Built on a grid of ``columns`` by one row every
    ``row_step`` pixels and resized to the page: the grid's samples sit at
    the centres of the cells ``cv2.resize`` interpolates between, so the
    resize reproduces the grid exactly.
    """
    import cv2

    height, width = int(shape[0]), int(shape[1])
    field = np.zeros((height, width), dtype=np.float32)
    if not fits:
        return field
    rows_n = max(2, -(-height // row_step))
    cols_n = max(2, min(columns, width))
    ys = (np.arange(rows_n) + 0.5) * height / rows_n - 0.5
    xs = (np.arange(cols_n) + 0.5) * width / cols_n - 0.5
    refs: list[float] = []
    table: list[np.ndarray] = []
    for fit in sorted(fits, key=lambda fit: fit.y_ref):
        along = fit.y_at(np.clip(xs, fit.left, fit.right)) - fit.y_ref
        if refs and fit.y_ref - refs[-1] < 1.0:
            # Two lines on the same row — columns, or a heading beside a
            # paragraph — share it.
            table[-1] = 0.5 * (table[-1] + along)
            continue
        refs.append(fit.y_ref)
        table.append(along.astype(np.float64))
    stack = np.array(table)
    coarse = np.empty((rows_n, cols_n), dtype=np.float32)
    for j in range(cols_n):
        coarse[:, j] = np.interp(ys, refs, stack[:, j])
    if coarse.shape == (height, width):
        return coarse
    return cv2.resize(coarse, (width, height), interpolation=cv2.INTER_LINEAR)


def dewarp(image: Any, field: np.ndarray) -> Any:
    """``image`` resampled through ``field``: the pixel at (x, y) of the
    result is the photograph's at (x, y + field[y, x]). Takes and returns
    a PIL image or an array (a boolean mask comes back boolean)."""
    import cv2

    height, width = field.shape
    pil = isinstance(image, Image.Image)
    array = np.asarray(image)
    boolean = array.dtype == bool
    if boolean:
        array = array.astype(np.uint8) * 255
    if array.shape[:2] != (height, width):
        raise ValueError("The field does not match the image.")
    map_x = np.tile(np.arange(width, dtype=np.float32), (height, 1))
    map_y = np.arange(height, dtype=np.float32)[:, None] + field.astype(np.float32)
    out = cv2.remap(
        np.ascontiguousarray(array), map_x, map_y, cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )
    if boolean:
        return out > 127
    return Image.fromarray(out, mode=image.mode) if pil else out


def page_lines(mask: np.ndarray) -> list[list[Piece]]:
    """The lines of a whole page as pieces, one per strip, from the strip
    finder of ``mdcs.line_geometry`` run over the page as one region."""
    edges = _strip_edges(mask.shape[1])
    return [
        [(start, stop, int(edges[strip]), int(edges[strip + 1]))
         for strip, start, stop, _core_top, _core_bottom in chain]
        for chain in _chains(_strip_lines(mask))
    ]


def rows_in_original(field: np.ndarray, row: float, left: int, right: int) -> np.ndarray:
    """Where the levelled page's ``row`` over columns ``left:right`` lies
    on the photograph, column by column."""
    height, width = field.shape
    at = min(max(int(round(row)), 0), height - 1)
    left = min(max(int(left), 0), width - 1)
    right = min(max(int(right), left + 1), width)
    return row + field[at, left:right]


def box_to_original(
    field: np.ndarray, top: float, bottom: float, baseline: float, left: int, right: int
) -> tuple[float, float, float]:
    """A line's rows on the levelled page, as rows on the photograph.

    The line is one level run there, so it is set where its middle lies
    on the photograph: all three rows move by the median of the field
    along the baseline, which keeps the measured height and the baseline
    together, as a sloping line measured without levelling kept a middle
    baseline (``mdcs.line_geometry._joined_lines``)."""
    shift = float(np.median(rows_in_original(field, baseline, left, right))) - baseline
    return top + shift, bottom + shift, baseline + shift


def box_to_dewarped(
    field: np.ndarray, top: int, bottom: int, left: int, right: int
) -> tuple[int, int]:
    """A box's rows on the photograph, as the rows on the levelled page
    that lie inside it over all its columns.

    The box was drawn round sloping lines; levelled, its top and bottom
    edges slope the other way, and the rectangle inside both is the
    levelled lines themselves — the rectangle round both would take in
    the corner of the paragraph above or below. A box drawn clear of its
    lines keeps its slack on the side where the slope leaves it."""
    upper, lower = box_edges_in_dewarped(field, top, bottom, left, right)
    height = field.shape[0]
    new_top = int(np.floor(upper.max()))
    new_bottom = int(np.ceil(lower.min()))
    return max(0, new_top), min(height, max(new_bottom, new_top))


def box_edges_in_dewarped(
    field: np.ndarray, top: int, bottom: int, left: int, right: int
) -> tuple[np.ndarray, np.ndarray]:
    """Where a box's top and bottom edges on the photograph run on the
    levelled page, column by column over ``left:right``: two arrays of
    rows, the upper edge and the lower."""
    height, width = field.shape
    at_top = min(max(int(top), 0), height - 1)
    at_bottom = min(max(int(bottom), 0), height - 1)
    left = min(max(int(left), 0), width - 1)
    right = min(max(int(right), left + 1), width)
    return top - field[at_top, left:right], bottom - field[at_bottom, left:right]


def straighten_curvature(
    image: Any, *, mask: np.ndarray | None = None, ink_mask: str | None = None
) -> tuple[Any, dict[str, Any]]:
    """``image`` with its lines levelled, and what was done.

    ``image`` is the page at measuring size (a PIL image or an array);
    ``mask`` its ink mask when the caller has one. The info carries
    ``applied``, the counts of ``lines`` seen and ``long_lines`` fitted,
    the largest ``displacement`` any fitted line needed and the largest
    ``curvature`` (bow) among them, both in pixels, and when applied the
    ``field`` (``disparity_field``). The image comes back as it was when
    fewer than ``MIN_LONG_LINES`` lines could be fitted or none departs
    from level by ``MIN_DISPLACEMENT`` pixels.
    """
    if mask is None:
        page = image if isinstance(image, Image.Image) else Image.fromarray(np.asarray(image))
        mask = page_mask(page.convert("RGB"), ink_mask)
    info: dict[str, Any] = {
        "applied": False, "lines": 0, "long_lines": 0,
        "displacement": 0.0, "curvature": 0.0, "field": None,
    }
    if mask.ndim != 2 or not mask.any():
        return image, info
    lines = page_lines(mask)
    fits = fit_baselines(mask, lines)
    info["lines"] = len(lines)
    info["long_lines"] = len(fits)
    if len(fits) < MIN_LONG_LINES:
        return image, info
    info["displacement"] = round(max(fit.displacement for fit in fits), 2)
    info["curvature"] = round(max(fit.sag for fit in fits), 2)
    if info["displacement"] < MIN_DISPLACEMENT:
        return image, info
    field = disparity_field(fits, mask.shape)
    info["applied"] = True
    info["field"] = field
    return dewarp(image, field), info


__all__ = [
    "BaselineFit",
    "box_edges_in_dewarped",
    "box_to_dewarped",
    "box_to_original",
    "dewarp",
    "disparity_field",
    "fit_baselines",
    "ink_centres",
    "page_lines",
    "straighten_curvature",
]
