"""Turn a microfilm frame into readable pages: split, polarity, density,
deskew, crop — and the synthetic frame that exercises them.

A library's newspapers reach MDCS as scans of microfilm, not photographs
of paper (LIBRARY_PLAN §2A). A frame of film often holds two facing pages
with a strip of unexposed film between them; the film may be a negative,
white type on a dark ground; one reel is denser than the next; the page
sits on the frame a degree or three off square; and the useful page is a
bright rectangle on a black surround. Each of those is undone here with
numpy and OpenCV alone, so the same code runs on a laptop and on the
server, and each step is a plain function on a Pillow image so it can be
measured on its own.

No raw two-up frames are public (SCOUT_FILM_NEWSPAPER §1), so
:func:`degrade` builds one from two clean pages with a known gutter, skew,
polarity, gamma and blur, and the recovery steps are scored against those
known values (``scripts/mdcs_film_sim.py``).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Sequence

import cv2
import numpy as np
from PIL import Image

#: A frame is read as a negative when more than this share of its pixels
#: fall on the dark side of Otsu's threshold: type is a minority of a page,
#: so a page that is mostly dark is dark paper carrying light type.
NEGATIVE_DARK_SHARE = 0.5
#: Polarity is judged inside the frame with this share of each edge cut
#: away, where the page is rather than the film surround.
POLARITY_INSET = 0.15

#: The gutter between two pages is looked for in this central share of the
#: frame's width.
GUTTER_SEARCH_SHARE = 0.30
#: The column profile's minimum counts as a gutter only when it is this
#: dark relative to the pages beside it; otherwise the frame holds one page.
GUTTER_DEPTH = 0.5

#: Deskew searches this far either side of level, coarsely then finely.
SKEW_LIMIT_DEGREES = 6.0
SKEW_COARSE_STEP = 0.5
SKEW_FINE_STEP = 0.05
#: Below this the page is level; rotating would only soften the type.
SKEW_MIN_DEGREES = 0.1
#: The skew search runs on a copy no longer than this on its long edge.
SKEW_LONG_EDGE = 1200
#: Column sums above this percentile of the inked columns are capped.
SKEW_COLUMN_CAP_PERCENTILE = 90

#: Density is stretched between these pooled percentiles of a reel.
DENSITY_LOW_PERCENTILE = 1.0
DENSITY_HIGH_PERCENTILE = 99.0

#: Margin kept around the page when cropping, as a share of its size.
CROP_MARGIN = 0.005


def _gray(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert("L"), dtype=np.uint8)


def _scaled_gray(image: Image.Image, long_edge: int) -> np.ndarray:
    gray = _gray(image)
    height, width = gray.shape
    longest = max(height, width)
    if longest <= long_edge:
        return gray
    ratio = long_edge / longest
    return cv2.resize(
        gray,
        (max(1, round(width * ratio)), max(1, round(height * ratio))),
        interpolation=cv2.INTER_AREA,
    )


# ------------------------------------------------------------------ polarity


def is_negative(image: Image.Image) -> bool:
    """True when the frame is white type on dark paper.

    Otsu's threshold divides the frame into its dark and light populations;
    on a positive page the dark population is the type, a minority, and on
    a negative it is the paper, the majority. The judgement is made on the
    central part of the frame, where the page is, so a wide black film
    surround on a positive frame is not mistaken for dark paper.
    """
    gray = _scaled_gray(image, 1000)
    if gray.size == 0:
        return False
    height, width = gray.shape
    inset_y, inset_x = int(height * POLARITY_INSET), int(width * POLARITY_INSET)
    gray = gray[inset_y:height - inset_y, inset_x:width - inset_x]
    if gray.size == 0:
        return False
    threshold, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return float(np.mean(gray <= threshold)) > NEGATIVE_DARK_SHARE


def invert(image: Image.Image) -> Image.Image:
    """The frame with its tones reversed, in the same mode."""
    if image.mode in ("L", "RGB"):
        return Image.fromarray(255 - np.asarray(image))
    if image.mode == "RGBA":
        rgba = np.asarray(image).copy()
        rgba[..., :3] = 255 - rgba[..., :3]
        return Image.fromarray(rgba)
    return Image.fromarray(255 - np.asarray(image.convert("L")))


def to_positive(image: Image.Image) -> tuple[Image.Image, bool]:
    """The frame as dark type on light paper, and whether it was inverted."""
    if is_negative(image):
        return invert(image), True
    return image, False


# ------------------------------------------------------------------- density


def density_bounds(
    images: Sequence[Image.Image],
    *,
    low: float = DENSITY_LOW_PERCENTILE,
    high: float = DENSITY_HIGH_PERCENTILE,
) -> tuple[float, float]:
    """The reel's pooled dark and light points, from every frame together."""
    samples = []
    for image in images:
        gray = _scaled_gray(image, 800)
        samples.append(gray.ravel())
    if not samples:
        return 0.0, 255.0
    pooled = np.concatenate(samples)
    lo = float(np.percentile(pooled, low))
    hi = float(np.percentile(pooled, high))
    if hi - lo < 1.0:
        return 0.0, 255.0
    return lo, hi


def stretch(image: Image.Image, lo: float, hi: float) -> Image.Image:
    """``image`` with ``lo`` taken to black and ``hi`` to white."""
    array = np.asarray(image.convert("L") if image.mode not in ("L", "RGB") else image)
    stretched = (array.astype(np.float32) - lo) * (255.0 / max(hi - lo, 1e-6))
    return Image.fromarray(np.clip(np.rint(stretched), 0, 255).astype(np.uint8))


def normalise_density(images: Sequence[Image.Image]) -> list[Image.Image]:
    """Every frame of a reel stretched between the reel's own 1st and 99th
    percentiles — the same stretch for every frame, so a thin page is not
    pulled to the contrast of a dense one and the reel stays one reel.

    Applying it twice changes nothing: the stretched reel's 1st percentile
    is black and its 99th white already.
    """
    lo, hi = density_bounds(images)
    return [stretch(image, lo, hi) for image in images]


# --------------------------------------------------------------------- split


def gutter_column(frame: Image.Image) -> tuple[int | None, dict[str, float]]:
    """Where the gutter between two pages falls, in pixels of the frame.

    The frame is first made positive (bright paper on the dark film
    surround); the mean brightness of each column is smoothed, and the
    deepest dip within the central share of the width is the gutter when
    it is dark enough beside the pages on either side. ``None`` when the
    frame holds one page.
    """
    positive, _ = to_positive(frame)
    gray = _scaled_gray(positive, 1600)
    height, width = gray.shape
    if width < 20:
        return None, {"depth": 0.0}
    profile = gray.mean(axis=0).astype(np.float32)
    window = max(3, (width // 200) | 1)
    smoothed = cv2.blur(profile.reshape(1, -1), (window, 1)).ravel()
    left = int(width * (0.5 - GUTTER_SEARCH_SHARE / 2))
    right = int(width * (0.5 + GUTTER_SEARCH_SHARE / 2))
    central = smoothed[left:right]
    at = int(np.argmin(central)) + left
    floor = float(smoothed[at])
    # The pages beside the dip: the brightest of each side's smoothed
    # profile, so a dark margin next to the gutter is not the reference.
    beside_left = float(np.max(smoothed[max(0, left - width // 10):at])) if at > 0 else floor
    beside_right = (
        float(np.max(smoothed[at:min(width, right + width // 10)]))
        if at < width - 1
        else floor
    )
    beside = min(beside_left, beside_right)
    depth = 1.0 - floor / beside if beside > 0 else 0.0
    scale = frame.width / width
    detail = {"depth": round(depth, 3), "floor": round(floor, 1), "beside": round(beside, 1)}
    if depth < GUTTER_DEPTH:
        return None, detail
    return int(round(at * scale)), detail


def split_two_up(frame: Image.Image) -> list[Image.Image]:
    """The pages of a frame: two when a gutter is found, else the frame.

    Each half keeps the frame's polarity and tones; later steps decide
    those.
    """
    at, _ = gutter_column(frame)
    if at is None:
        return [frame]
    return [
        frame.crop((0, 0, at, frame.height)),
        frame.crop((at, 0, frame.width, frame.height)),
    ]


# -------------------------------------------------------------------- deskew


def _ink_mask_for_skew(image: Image.Image) -> np.ndarray:
    """Type as white on black, at search size, whatever the polarity.

    Two thresholds: Otsu over the whole frame finds the paper against the
    film surround, and Otsu again over the paper alone finds the type
    against the paper. One threshold over a frame with a black surround
    lands between surround and everything else, and loses the lighter
    type; the surround's edge is shaved off the paper region so a tilted
    page edge is not counted as a long straight stroke.
    """
    positive, _ = to_positive(image)
    gray = _scaled_gray(positive, SKEW_LONG_EDGE)
    if gray.size == 0:
        return np.zeros((0, 0), dtype=np.uint8)
    _, bright = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    height, width = gray.shape
    kernel = cv2.getStructuringElement(
        cv2.MORPH_RECT, (max(3, width // 40), max(3, height // 40))
    )
    paper = cv2.erode(cv2.morphologyEx(bright, cv2.MORPH_CLOSE, kernel), kernel)
    inside = gray[paper > 0]
    if inside.size == 0:
        return np.zeros_like(gray)
    threshold, _ = cv2.threshold(
        inside.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU
    )
    return ((gray <= threshold) & (paper > 0)).astype(np.uint8) * 255


def _turned(mask: np.ndarray, angle: float) -> np.ndarray:
    """The mask turned by ``angle`` degrees counterclockwise, sampled
    bilinearly: nearest-neighbour sampling of a regular pattern of lines
    beats against the pixel grid at particular angles and throws a false
    spike into the projection there."""
    height, width = mask.shape
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
    return cv2.warpAffine(
        mask, matrix, (width, height), flags=cv2.INTER_LINEAR, borderValue=0
    )


def _sharpness(profile: np.ndarray) -> float:
    """How abruptly a projection changes from one position to the next,
    scaled by its ink so a dense strip and a sparse one weigh the same."""
    ink = profile.sum()
    if ink <= 0:
        return 0.0
    return float(np.sum(np.diff(profile) ** 2) / (ink * ink))


def _column_sharpness(turned: np.ndarray) -> float:
    """Column-projection sharpness: the white gaps and rules between
    columns run the full height of a newspaper page, and a third of a
    degree smears them, so this is the sharper cue by far on such a page.
    The busiest columns are capped so one dark crease or rule cannot
    carry the vote alone."""
    columns = turned.sum(axis=0, dtype=np.float64) / 255.0
    busy = columns[columns > 0]
    if busy.size == 0:
        return 0.0
    columns = np.minimum(columns, np.percentile(busy, SKEW_COLUMN_CAP_PERCENTILE))
    return _sharpness(columns)


def _best_angle(mask: np.ndarray, angles: np.ndarray) -> float:
    """The angle in ``angles`` at which the columns are sharpest."""
    scores = [_column_sharpness(_turned(mask, float(angle))) for angle in angles]
    return float(angles[int(np.argmax(scores))])


def skew_degrees(image: Image.Image) -> float:
    """The counterclockwise rotation, in degrees, that levels the page.

    A projection-profile search on the page's *columns*: the ink mask is
    turned through candidate angles, coarsely across the whole range and
    then finely around the best, and the angle at which the column gaps
    and rules are sharpest wins. The usual row-of-type projection is the
    wrong cue for a newspaper: its seven columns set their lines at
    unrelated phases and the projection has no peak to speak of — on the
    five library pages tried it was up to two degrees out, while the
    column cue agreed between each page and the same page turned to
    within 0.2°, and to within 0.02° on drawn pages. Its known failure is
    a fold crease that bends the columns beside it (the Planet's page 1,
    0.9° out); a page with no columns at all has no cue and is left as it
    is.
    """
    mask = _ink_mask_for_skew(image)
    if mask.size == 0 or not mask.any():
        return 0.0
    coarse = np.arange(-SKEW_LIMIT_DEGREES, SKEW_LIMIT_DEGREES + 1e-9, SKEW_COARSE_STEP)
    best = _best_angle(mask, coarse)
    fine = np.arange(best - SKEW_COARSE_STEP, best + SKEW_COARSE_STEP + 1e-9, SKEW_FINE_STEP)
    angle = float(round(_best_angle(mask, fine), 2))
    if abs(angle) < SKEW_MIN_DEGREES:
        return 0.0
    return angle


def _surround_tone(image: Image.Image) -> int:
    """The tone of the frame's border, to fill the corners a turn exposes."""
    gray = _gray(image)
    if gray.size == 0:
        return 0
    edge = np.concatenate([gray[0], gray[-1], gray[:, 0], gray[:, -1]])
    return int(np.median(edge))


def deskew(image: Image.Image) -> tuple[Image.Image, float]:
    """``(levelled image, degrees turned)``; the degrees are counterclockwise
    and are the correction applied, so a page turned 2° clockwise comes back
    with +2."""
    angle = skew_degrees(image)
    if not angle:
        return image, 0.0
    tone = _surround_tone(image)
    fill = tone if image.mode == "L" else (tone, tone, tone)
    return image.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=fill), angle


# ---------------------------------------------------------------------- crop


def page_bounds(image: Image.Image) -> tuple[int, int, int, int] | None:
    """``(left, top, right, bottom)`` of the largest bright region, in
    pixels of ``image``, or None when no region stands out."""
    positive, _ = to_positive(image)
    gray = _scaled_gray(positive, 1200)
    height, width = gray.shape
    if gray.size == 0:
        return None
    _, bright = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    # Close the type into the paper so the page is one region, then open
    # away thin bright film edges and flare.
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(3, width // 60), max(3, height // 60)))
    closed = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, kernel)
    opened = cv2.morphologyEx(closed, cv2.MORPH_OPEN, kernel)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(opened, connectivity=8)
    if count <= 1:
        return None
    areas = stats[1:, cv2.CC_STAT_AREA]
    largest = int(np.argmax(areas)) + 1
    x, y, w, h = (int(stats[largest, i]) for i in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
    if w * h < 0.05 * width * height:
        return None
    sx = image.width / width
    sy = image.height / height
    margin_x = int(w * sx * CROP_MARGIN)
    margin_y = int(h * sy * CROP_MARGIN)
    left = max(0, int(x * sx) - margin_x)
    top = max(0, int(y * sy) - margin_y)
    right = min(image.width, int((x + w) * sx) + margin_x)
    bottom = min(image.height, int((y + h) * sy) + margin_y)
    return left, top, right, bottom


def crop_to_page(image: Image.Image) -> Image.Image:
    """The largest bright region of the frame, the page, cut out; the frame
    itself when nothing stands out."""
    bounds = page_bounds(image)
    if bounds is None:
        return image
    return image.crop(bounds)


# ------------------------------------------------------------------ recovery


@dataclass
class RecoveredPage:
    image: Image.Image
    inverted: bool
    skew_correction: float
    crop: tuple[int, int, int, int] | None


def recover_pages(
    frame: Image.Image, *, density: tuple[float, float] | None = None
) -> tuple[list[RecoveredPage], int | None]:
    """Split, polarity, density, deskew, crop on one frame.

    Returns the recovered pages and the gutter column found (None when the
    frame held one page). ``density`` is the reel's ``(lo, hi)`` from
    :func:`density_bounds`; without it the frame's own bounds are used.
    """
    gutter, _ = gutter_column(frame)
    halves = split_two_up(frame) if gutter is not None else [frame]
    lo, hi = density if density is not None else density_bounds([frame])
    pages = []
    for half in halves:
        positive, inverted = to_positive(half)
        levelled, angle = deskew(stretch(positive, lo, hi))
        bounds = page_bounds(levelled)
        page = levelled.crop(bounds) if bounds else levelled
        pages.append(RecoveredPage(page, inverted, angle, bounds))
    return pages, gutter


# ------------------------------------------------------------------- degrade


@dataclass
class DegradedFrame:
    """A synthetic two-up frame and the truth it was built with."""

    image: Image.Image
    gutter_x: int
    gutter_width: int
    skew_a: float
    skew_b: float
    negative: bool
    gamma: float
    blur: float
    seed: int
    #: Each page's placement on the frame, before any skew: (l, t, r, b).
    boxes: list[tuple[int, int, int, int]] = field(default_factory=list)


def _fit_height(page: Image.Image, height: int) -> Image.Image:
    if page.height == height:
        return page
    ratio = height / page.height
    return page.resize((max(1, round(page.width * ratio)), height), Image.Resampling.LANCZOS)


def degrade(
    page_a: Image.Image,
    page_b: Image.Image,
    *,
    gutter: float = 0.03,
    skew: tuple[float, float] = (-3.0, 3.0),
    negative: bool = True,
    gamma: float | tuple[float, float] = (0.7, 1.4),
    blur: float | tuple[float, float] = (0.0, 1.2),
    margin: float = 0.03,
    seed: int = 0,
) -> DegradedFrame:
    """Two clean pages composited onto a black film frame.

    The pages are set side by side with ``gutter`` of the frame's width
    between them and ``margin`` of film around them, each turned by a skew
    drawn from the ``skew`` range; the frame is then taken through a gamma
    shift and a blur drawn from their ranges (or fixed, when a number is
    given) and, with ``negative``, inverted. Everything drawn comes from
    ``seed``, so the same call gives the same frame.
    """
    rng = np.random.RandomState(seed)
    skew_a = float(round(rng.uniform(*skew), 2))
    skew_b = float(round(rng.uniform(*skew), 2))
    gamma_value = float(rng.uniform(*gamma)) if isinstance(gamma, tuple) else float(gamma)
    blur_value = float(rng.uniform(*blur)) if isinstance(blur, tuple) else float(blur)

    a = page_a.convert("L")
    b = page_b.convert("L")
    height = min(a.height, b.height)
    a = _fit_height(a, height)
    b = _fit_height(b, height)
    page_width = a.width + b.width
    # The frame's width is the pages plus the gutter plus two margins,
    # all expressed as shares of that same frame width.
    frame_width = int(round(page_width / (1.0 - gutter - 2 * margin)))
    gutter_px = int(round(frame_width * gutter))
    margin_px = int(round(frame_width * margin))
    frame_height = height + 2 * margin_px
    frame = Image.new("L", (frame_width, frame_height), 0)

    boxes = []
    x = margin_px
    for page, angle in ((a, skew_a), (b, skew_b)):
        box = (x, margin_px, x + page.width, margin_px + page.height)
        turned = page.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=0)
        centre_x = x + page.width // 2
        centre_y = margin_px + page.height // 2
        frame.paste(
            turned,
            (centre_x - turned.width // 2, centre_y - turned.height // 2),
            mask=turned.point(lambda v: 255 if v > 0 else 0),
        )
        boxes.append(box)
        x += page.width + gutter_px
    gutter_x = boxes[0][2] + gutter_px // 2

    array = np.asarray(frame).astype(np.float32) / 255.0
    array = np.power(array, gamma_value)
    array = (array * 255.0).astype(np.uint8)
    if blur_value > 0.05:
        array = cv2.GaussianBlur(array, (0, 0), blur_value)
    if negative:
        array = 255 - array
    return DegradedFrame(
        Image.fromarray(array), gutter_x, gutter_px, skew_a, skew_b,
        negative, round(gamma_value, 3), round(blur_value, 3), seed, boxes,
    )


__all__ = [
    "DegradedFrame",
    "RecoveredPage",
    "crop_to_page",
    "degrade",
    "density_bounds",
    "deskew",
    "gutter_column",
    "invert",
    "is_negative",
    "normalise_density",
    "page_bounds",
    "recover_pages",
    "skew_degrees",
    "split_two_up",
    "stretch",
    "to_positive",
]
