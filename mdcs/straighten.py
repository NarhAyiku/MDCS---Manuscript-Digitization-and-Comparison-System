"""Automatic orientation and tilt correction for photographed pages.

Every uploaded page photograph should end up upright and level before any
reading happens, so neither the local reader nor the AI service has to cope
with sideways or tilted text. Two corrections are applied in order:

1. A coarse orientation check (0/90/180/270 degrees) using Tesseract's
   orientation-and-script detection, so a page photographed sideways or
   upside down is turned the right way up.
2. A fine skew estimate from the dominant text-line angle, so a page that
   was photographed slightly tilted is rotated back to level.

Both steps are conservative: when detection is unavailable, unconfident, or
the measured tilt is negligible, the photograph is left untouched. The
original file on disk is never modified — callers straighten the in-memory
image on the way into preprocessing or an AI request.
"""

from __future__ import annotations

import math
import re
import statistics
from typing import Any

#: Tilt beyond this is treated as a mis-detection rather than a real skew.
MAX_SKEW_DEGREES = 20.0
#: Tilt below this is visually level; rotating would only blur the text.
MIN_SKEW_DEGREES = 0.3
#: Tesseract reports orientation confidence; below this the page keeps its
#: current orientation. Kept permissive because every proposed turn must
#: additionally pass the read-better-than-before cross-check.
MIN_OSD_CONFIDENCE = 0.5
#: A proposed quarter or half turn must read at least this many word-
#: confidence points better than the current orientation to be applied.
MIN_ROTATION_GAIN = 5.0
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


def _mean_word_confidence(image: Any) -> float:
    """Average Tesseract word confidence, or -1 when it cannot be measured."""
    try:
        import pytesseract
        from pytesseract import Output

        data = pytesseract.image_to_data(
            image.convert("L"), output_type=Output.DICT
        )
    except Exception:
        return -1.0
    confidences = []
    for value, text in zip(data.get("conf", []), data.get("text", [])):
        try:
            confidence = float(value)
        except (TypeError, ValueError):
            continue
        if confidence >= 0 and str(text).strip():
            confidences.append(confidence)
    if len(confidences) < 5:
        return -1.0
    return sum(confidences) / len(confidences)


def _coarse_osd_rotation(image: Any) -> int:
    """Degrees of clockwise rotation that make the text upright, or 0.

    Tesseract's orientation detector occasionally proposes a turn for a page
    that is already upright (stains, tape, and unusual characters confuse
    it), so a proposed turn is only applied when actually reading the turned
    page works clearly better than reading the page as it is.
    """
    try:
        import pytesseract

        detection = _detection_copy(image)
        report = pytesseract.image_to_osd(detection.convert("L"))
    except Exception:
        return 0
    rotate_match = re.search(r"Rotate:\s*(\d+)", report)
    confidence_match = re.search(r"Orientation confidence:\s*([\d.]+)", report)
    if not rotate_match:
        return 0
    rotation = int(rotate_match.group(1)) % 360
    if rotation not in {90, 180, 270}:
        return 0
    if confidence_match and float(confidence_match.group(1)) < MIN_OSD_CONFIDENCE:
        return 0
    # Tesseract's "Rotate" value is applied counterclockwise, which is also
    # PIL's positive direction.
    rotated = detection.rotate(rotation, expand=True, fillcolor="white")
    if rotation == 180:
        # An upside-down page reads clearly worse than an upright one, so a
        # proposed half turn must actually improve recognition.
        current_score = _mean_word_confidence(detection)
        rotated_score = _mean_word_confidence(rotated)
        if (
            rotated_score < 0
            or rotated_score < current_score + MIN_ROTATION_GAIN
        ):
            return 0
        return rotation
    # For a quarter turn, recognition confidence cannot discriminate
    # (Tesseract reads sideways text lines equally well), but the number of
    # horizontal text lines can: a sideways page has almost none until it
    # is turned upright.
    current_lines = len(_text_line_angles(detection))
    rotated_lines = len(_text_line_angles(rotated))
    if rotated_lines < 3 or rotated_lines < 2 * max(1, current_lines):
        return 0
    return rotation


def _text_line_angles(image: Any) -> list[float]:
    """Slopes, in degrees, of the long horizontal text lines on the page.

    Each printed line is smeared into one solid bar; the returned list has
    one nearly-zero angle per detected line. A sideways page therefore
    yields very few entries, and a tilted page yields many entries that all
    share the tilt.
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
    """Return an upright, level copy of a page photograph.

    The result is ``(corrected_image, applied)`` where ``applied`` records
    ``coarse_rotation`` (quarter/half turns, in counterclockwise degrees)
    and ``skew_correction`` (fine tilt, in counterclockwise degrees). Both
    are 0 when the photograph was already straight or detection declined.
    """
    applied = {"coarse_rotation": 0.0, "skew_correction": 0.0}

    coarse = _coarse_osd_rotation(image)
    if coarse:
        image = image.rotate(coarse, expand=True, fillcolor="white")
        applied["coarse_rotation"] = float(coarse)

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
