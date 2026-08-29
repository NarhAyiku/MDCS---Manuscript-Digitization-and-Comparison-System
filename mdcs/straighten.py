"""Automatic tilt correction for photographed pages.

An uploaded page photograph should be level before it is read, so the AI
vision service sees straight text lines rather than a diagonal page. The
correction is a fine skew estimate from the dominant text-line angle,
measured with OpenCV alone, so it behaves identically on a laptop and on
the server.

Quarter and half turns are deliberately *not* corrected here. The coarse
orientation check that used to sit in front of this one depended on
Tesseract's orientation-and-script detection, which is no longer part of
the system; the vision models read a sideways or upside-down page
correctly on their own, and a reviewer who wants the stored image itself
turned has the explicit "Page direction" control in Import & Review.

The step is conservative: when too few text lines are found, or the
measured tilt is negligible or implausible, the photograph is left
untouched. The original file on disk is never modified — callers straighten
the in-memory image on the way into preprocessing or an AI request.
"""

from __future__ import annotations

import math
import statistics
from typing import Any

#: Tilt beyond this is treated as a mis-detection rather than a real skew.
MAX_SKEW_DEGREES = 20.0
#: Tilt below this is visually level; rotating would only blur the text.
MIN_SKEW_DEGREES = 0.3
#: Detection runs on a downscaled copy for speed; accuracy is unaffected
#: because text-line direction survives downscaling.
DETECTION_LONG_EDGE = 2000


def _detection_copy(image: Any) -> Any:
    from PIL import Image

    if max(image.size) <= DETECTION_LONG_EDGE:
        return image
    ratio = DETECTION_LONG_EDGE / max(image.size)
    return image.resize(
        (max(1, round(image.width * ratio)), max(1, round(image.height * ratio))),
        Image.Resampling.LANCZOS,
    )


def _text_line_angles(image: Any) -> list[float]:
    """Slopes, in degrees, of the long horizontal text lines on the page.

    Each printed line is smeared into one solid bar; the returned list has
    one nearly-zero angle per detected line. A sideways page therefore
    yields very few entries — and so is left alone — while a tilted page
    yields many entries that all share the tilt.
    """
    try:
        import cv2
        import numpy as np
    except ImportError:
        return []

    gray = np.asarray(_detection_copy(image).convert("L"))
    height, width = gray.shape[:2]
    # Dark text on light paper becomes white-on-black, then each printed
    # line is smeared into one solid horizontal bar.
    _, text_mask = cv2.threshold(
        gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU
    )
    merge_width = max(15, width // 40)
    bars = cv2.dilate(
        text_mask,
        cv2.getStructuringElement(cv2.MORPH_RECT, (merge_width, 1)),
    )
    contours, _ = cv2.findContours(
        bars, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
    )
    angles = []
    for contour in contours:
        x, y, bar_width, bar_height = cv2.boundingRect(contour)
        # Only long, thin shapes vote: those are text lines, not stains,
        # photographs of hands, or page edges.
        if bar_width < width // 6 or bar_height >= max(1, bar_width) / 3:
            continue
        fitted = cv2.fitLine(contour, cv2.DIST_L2, 0, 0.01, 0.01).ravel()
        angle = math.degrees(math.atan2(float(fitted[1]), float(fitted[0])))
        if angle > 90:
            angle -= 180
        elif angle <= -90:
            angle += 180
        if abs(angle) <= MAX_SKEW_DEGREES:
            angles.append(angle)
    return angles


def _fine_skew_degrees(image: Any) -> float:
    """Counterclockwise correction, in degrees, that levels the text lines.

    The angle is the median slope of the detected text lines, which makes a
    few stray diagonal shapes harmless.
    """
    angles = _text_line_angles(image)
    if len(angles) < 3:
        return 0.0
    # Image coordinates grow downward, so a positive text-line angle means
    # the page leans clockwise; the same positive value is the
    # counterclockwise correction PIL's rotate() expects.
    skew = statistics.median(angles)
    if abs(skew) < MIN_SKEW_DEGREES or abs(skew) > MAX_SKEW_DEGREES:
        return 0.0
    return skew


def straighten_page_image(image: Any) -> tuple[Any, dict[str, float]]:
    """Return a level copy of a page photograph.

    The result is ``(corrected_image, applied)`` where ``applied`` records
    ``skew_correction`` (fine tilt, in counterclockwise degrees) and
    ``coarse_rotation``, which is kept at 0 so saved provenance from before
    the orientation step was retired still reads the same way. Both are 0
    when the photograph was already level or detection declined.
    """
    applied = {"coarse_rotation": 0.0, "skew_correction": 0.0}

    skew = _fine_skew_degrees(image)
    if skew:
        image = image.rotate(skew, expand=True, fillcolor="white")
        applied["skew_correction"] = round(float(skew), 3)

    return image, applied


__all__ = [
    "MAX_SKEW_DEGREES",
    "MIN_SKEW_DEGREES",
    "straighten_page_image",
]
