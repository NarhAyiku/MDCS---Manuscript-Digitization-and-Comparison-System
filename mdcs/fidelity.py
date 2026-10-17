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
photograph with a shadow across one corner: the central band of the page
is what is measured, and thresholds are relative to the page's own paper
and ink rather than fixed.
"""

from __future__ import annotations

import io
from dataclasses import asdict, dataclass, field
from typing import Any, Mapping, Sequence

import numpy as np
from PIL import Image

#: A page scores from 0 to 100; below this it is flagged for a person.
FLAG_BELOW = 70

#: The columns of the page measured for lines, as fractions of its width.
#: The outer tenths are left out: a photograph's edges carry the binding's
#: shadow and the table, a rendering's carry nothing, and neither is text.
_BAND = (0.10, 0.90)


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


def _ink_mask(image: Image.Image) -> np.ndarray:
    """True where the page carries ink, judged against its own paper.

    Ink is the page's own darkest two per cent, taken once for the whole
    page; paper is the bright ninth decile of each tile of the page, taken
    tile by tile because a photograph's shading moves it across the sheet,
    and as a high decile rather than a median because a tile of dense type
    is mostly ink and its median would be ink too. A pixel
    darker than the point a third of the way from its tile's paper to the
    page's ink is ink. A shadow across a corner darkens that corner's paper
    reference along with its pixels, so the shadow is not read as a wall of
    text — which is what happened when the ink reference was taken per
    band: a blank, shaded band's darkest pixels were shaded paper.
    """

    gray = np.asarray(image.convert("L"), dtype=np.float32)
    height, width = gray.shape
    mask = np.zeros_like(gray, dtype=bool)
    if height == 0 or width == 0:
        return mask
    # The page's paper is its bright ninth decile; its ink is the darker
    # tenth of whatever is clearly darker than that paper. Taking ink as a
    # fixed low percentile of the whole page fails on a page with one
    # short line on it, where the second percentile is still paper.
    paper_overall = float(np.percentile(gray, 90))
    dark = gray[gray < paper_overall - 48]
    if dark.size == 0:
        # A page with no ink at all: blank paper, or sky.
        return mask
    ink = float(np.percentile(dark, 10))
    rows = max(1, min(16, height // 64))
    cols = max(1, min(8, width // 64))
    row_edges = np.linspace(0, height, rows + 1).astype(int)
    col_edges = np.linspace(0, width, cols + 1).astype(int)
    for top, bottom in zip(row_edges[:-1], row_edges[1:]):
        for left, right in zip(col_edges[:-1], col_edges[1:]):
            tile = gray[top:bottom, left:right]
            if tile.size == 0:
                continue
            paper = float(np.percentile(tile, 90))
            if paper - ink < 24:
                continue
            threshold = paper - (paper - ink) / 3.0
            mask[top:bottom, left:right] = tile < threshold
    return mask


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


def measure_image(image: Image.Image) -> PageMeasures:
    """Measure one page image, photograph or rendering alike."""

    mask = _ink_mask(image)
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

    # Lines are runs of inked rows; descenders and ascenders can split one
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
    lines = [(s, e) for s, e in merged if (e - s) >= typical / 3.0]
    if not lines:
        lines = merged

    top_row, bottom_row = lines[0][0], lines[-1][1]
    text_top, text_bottom = top_row / height, bottom_row / height

    # Left and right: the columns that carry ink within the text rows, as
    # the 1st and 99th percentiles of inked columns so a stray mark at the
    # edge does not widen the block.
    rows_mask = np.zeros(height, dtype=bool)
    for start, stop in lines:
        rows_mask[start:stop] = True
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
