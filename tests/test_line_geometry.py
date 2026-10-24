"""The printed lines of a page, measured on its photograph (mdcs.line_geometry).

A page is drawn with real type (the vendored Liberation Serif) so the
measurement meets letters with ascenders and descenders, not bars: the
lines found must be the lines drawn, their baselines must sit where the
type was drawn, and the x-height must be the face's, within a pixel.
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from mdcs import dewarp, line_geometry
from mdcs.layout import BoundingBox, LayoutBlock, LayoutDocument

FONT = Path(__file__).resolve().parents[1] / "assets" / "fonts" / "LiberationSerif-Regular.ttf"
PAPER = (247, 244, 236)
INK = (30, 28, 24)

LINES = [
    "Furthermore, the basic question is of course a",
    "constitutional one, and it is a question which",
    "neither courts nor constitution-makers have found",
    "at all easy of resolution. The problems unleashed",
    "by the long process of efforts at fusion of law",
]


def drawn_page(
    *, size: int = 28, pitch: int = 40, left: int = 90, top: int = 120,
    width: int = 800, height: int = 1100, lines: list[str] | None = None,
) -> tuple[Image.Image, list[int], BoundingBox]:
    """A page with ``lines`` of real type; returns it, the baselines drawn
    (in pixels), and a box around the paragraph as a reader would draw it."""
    lines = LINES if lines is None else lines
    font = ImageFont.truetype(str(FONT), size)
    image = Image.new("RGB", (width, height), PAPER)
    draw = ImageDraw.Draw(image)
    baselines = []
    right = left
    for index, text in enumerate(lines):
        baseline = top + index * pitch
        draw.text((left, baseline), text, font=font, fill=INK, anchor="ls")
        baselines.append(baseline)
        right = max(right, left + int(draw.textlength(text, font=font)))
    ascent, descent = font.getmetrics()
    box = BoundingBox(
        x=(left - 4) / width,
        y=(baselines[0] - ascent) / height,
        width=(right - left + 8) / width,
        height=(baselines[-1] + descent - (baselines[0] - ascent)) / height,
    )
    return image, baselines, box


def paragraph(box: BoundingBox | None, identifier: str = "body-paragraph-0001") -> LayoutBlock:
    return LayoutBlock(
        id=identifier, kind="body_paragraph", order=0, text=" ".join(LINES), bounding_box=box
    )


class MeasuredLinesTests(unittest.TestCase):
    def test_every_drawn_line_is_found_at_its_baseline(self) -> None:
        image, baselines, box = drawn_page()
        geometry = line_geometry.measure_page(image, [paragraph(box)])
        self.assertIsNotNone(geometry)
        found = geometry.lines["body-paragraph-0001"]
        self.assertEqual(len(found), len(LINES))
        for line, drawn in zip(found, baselines):
            measured = line.baseline * image.height
            self.assertLessEqual(
                abs(measured - drawn), 2.0,
                f"baseline {measured:.1f} px against {drawn} drawn",
            )
        self.assertEqual([round(l.y, 3) for l in found], sorted(round(l.y, 3) for l in found))

    def test_x_height_and_pitch_are_the_type_drawn(self) -> None:
        image, _, box = drawn_page(size=28, pitch=40)
        geometry = line_geometry.measure_page(image, [paragraph(box)])
        # Liberation Serif's x-height is 0.459 em: 12.9 px at 28 px.
        x_height = geometry.x_height * image.height
        self.assertAlmostEqual(x_height, 0.459 * 28, delta=2.0)
        self.assertAlmostEqual(geometry.pitch * image.height, 40, delta=1.0)

    def test_the_lines_span_the_type_not_the_box(self) -> None:
        image, _, box = drawn_page()
        geometry = line_geometry.measure_page(image, [paragraph(box)])
        widest = max(geometry.lines["body-paragraph-0001"], key=lambda l: l.width)
        # The box was drawn 4 px proud of the ink on each side; the line is not.
        self.assertGreater(widest.x, box.x)
        self.assertLess(widest.x + widest.width, box.x + box.width)

    def test_a_block_without_a_box_or_a_page_without_ink_measures_nothing(self) -> None:
        image, _, _ = drawn_page()
        self.assertIsNone(line_geometry.measure_page(image, [paragraph(None)]))
        blank = Image.new("RGB", (400, 600), PAPER)
        _, _, box = drawn_page()
        self.assertIsNone(line_geometry.measure_page(blank, [paragraph(box)]))

    def test_a_document_gains_its_geometry_and_a_blank_one_is_left_alone(self) -> None:
        image, _, box = drawn_page()
        document = LayoutDocument(
            page_id="p1", source_sha256="0" * 64, extraction_id="e1",
            provider="openai", model="m", created_at="2026-10-17T00:00:00+00:00",
            blocks=[paragraph(box)],
        )
        measured = line_geometry.measure_document(image, document)
        self.assertIsNotNone(measured.geometry)
        self.assertEqual(measured.geometry.width, image.width)
        # Round trip through the stored form.
        again = LayoutDocument.model_validate(measured.model_dump())
        self.assertEqual(len(again.geometry.lines["body-paragraph-0001"]), len(LINES))
        self.assertIsNone(document.geometry, "the original is not touched")
        untouched = line_geometry.measure_document(Image.new("RGB", (400, 600), PAPER), document)
        self.assertIs(untouched, document)

    def test_a_large_photograph_is_measured_in_fractions_that_do_not_change(self) -> None:
        small, _, box = drawn_page()
        large = small.resize((small.width * 4, small.height * 4), Image.LANCZOS)
        a = line_geometry.measure_page(small, [paragraph(box)])
        b = line_geometry.measure_page(large, [paragraph(box)])
        self.assertEqual(len(a.lines["body-paragraph-0001"]), len(b.lines["body-paragraph-0001"]))
        for x, y in zip(a.lines["body-paragraph-0001"], b.lines["body-paragraph-0001"]):
            self.assertAlmostEqual(x.baseline, y.baseline, delta=0.003)


def bend(image: Image.Image, amplitude: float) -> tuple[Image.Image, np.ndarray]:
    """``image`` with its rows pushed down by ``d(x) = amplitude * u²``,
    ``u`` running from -1 at the left edge to 1 at the right: every line
    becomes the same known quadratic. Returns the bent page and ``d``."""
    width, height = image.size
    u = (np.arange(width, dtype=np.float32) - width / 2) / (width / 2)
    d = (amplitude * u * u).astype(np.float32)
    map_x = np.tile(np.arange(width, dtype=np.float32), (height, 1))
    map_y = np.arange(height, dtype=np.float32)[:, None] - d[None, :]
    bent = cv2.remap(np.asarray(image), map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return Image.fromarray(bent), d


def line_spans(size: int = 28, left: int = 90) -> list[tuple[int, int]]:
    font = ImageFont.truetype(str(FONT), size)
    return [(left, left + int(font.getlength(text))) for text in LINES]


class DewarpTests(unittest.TestCase):
    AMPLITUDE = 14.0

    def test_bent_lines_are_all_found_and_reported_on_the_bent_page(self) -> None:
        straight, baselines, box = drawn_page()
        page, d = bend(straight, self.AMPLITUDE)
        geometry = line_geometry.measure_page(page, [paragraph(box)])
        self.assertIsNotNone(geometry)
        found = geometry.lines["body-paragraph-0001"]
        self.assertEqual(len(found), len(LINES))
        # Each line is reported where its middle lies on the bent page:
        # the drawn baseline plus the median of the bend over its columns.
        for line, drawn, (x0, x1) in zip(found, baselines, line_spans()):
            expected = drawn + float(np.median(d[x0:x1]))
            measured = line.baseline * page.height
            self.assertLessEqual(
                abs(measured - expected), 2.0,
                f"baseline {measured:.1f} px against {expected:.1f} expected",
            )
            self.assertGreater(line.x * page.width, x0 - 6)
            self.assertLess((line.x + line.width) * page.width, x1 + 6)
        self.assertAlmostEqual(geometry.pitch * page.height, 40, delta=1.0)
        self.assertAlmostEqual(geometry.x_height * page.height, 0.459 * 28, delta=2.0)

    def test_levelling_puts_the_baselines_back_within_two_pixels(self) -> None:
        straight, baselines, box = drawn_page()
        page, d = bend(straight, self.AMPLITUDE)
        mask = line_geometry.page_mask(page)
        levelled, info = dewarp.straighten_curvature(page, mask=mask)
        self.assertTrue(info["applied"], info)
        self.assertGreaterEqual(info["long_lines"], 3)
        self.assertGreater(info["curvature"], 2.0)
        self.assertIsNot(levelled, page)
        # Measured flat, the levelled page's lines sit at the drawn
        # baselines shifted by the bend at each line's mid-span, which is
        # the row each was levelled to.
        geometry = line_geometry.measure_page(levelled, [paragraph(box)], dewarp=False)
        found = geometry.lines["body-paragraph-0001"]
        self.assertEqual(len(found), len(LINES))
        for line, drawn, (x0, x1) in zip(found, baselines, line_spans()):
            expected = drawn + float(d[(x0 + x1) // 2])
            measured = line.baseline * page.height
            self.assertLessEqual(abs(measured - expected), 2.0, f"{measured:.1f} vs {expected:.1f}")
        # The field maps the levelled page back to the bent one: along a
        # line's levelled row it is the bend less the bend at mid-span.
        field = info["field"]
        self.assertEqual(field.shape, (page.height, page.width))
        for fit in dewarp.fit_baselines(mask, dewarp.page_lines(mask)):
            row = int(round(fit.y_ref))
            for x in (fit.left + 10, int(fit.x_ref), fit.right - 10):
                self.assertLessEqual(
                    abs(float(field[row, x]) - (d[x] - d[int(fit.x_ref)])), 2.0
                )

    def test_a_flat_page_is_left_exactly_as_it_is(self) -> None:
        page, _, box = drawn_page()
        levelled, info = dewarp.straighten_curvature(page)
        self.assertIs(levelled, page)
        self.assertFalse(info["applied"])
        self.assertIsNone(info["field"])
        self.assertLess(info["displacement"], dewarp.MIN_DISPLACEMENT)
        with_dewarp = line_geometry.measure_page(page, [paragraph(box)], dewarp=True)
        without = line_geometry.measure_page(page, [paragraph(box)], dewarp=False)
        self.assertEqual(with_dewarp, without)

    def test_too_few_long_lines_means_no_levelling(self) -> None:
        page, _, _ = drawn_page(lines=LINES[:2])
        bent, _ = bend(page, self.AMPLITUDE)
        levelled, info = dewarp.straighten_curvature(bent)
        self.assertIs(levelled, bent)
        self.assertFalse(info["applied"])
        self.assertLess(info["long_lines"], dewarp.MIN_LONG_LINES)

    def test_the_field_is_built_from_the_fits_and_remap_undoes_the_bend(self) -> None:
        straight, _, _ = drawn_page()
        page, _ = bend(straight, self.AMPLITUDE)
        mask = line_geometry.page_mask(page)
        fits = dewarp.fit_baselines(mask, dewarp.page_lines(mask))
        self.assertEqual(len(fits), len(LINES))
        for fit in fits:
            self.assertLess(fit.residual, 2.0)
        field = dewarp.disparity_field(fits, mask.shape)
        self.assertEqual(field.dtype, np.float32)
        levelled_mask = dewarp.dewarp(mask, field)
        self.assertEqual(levelled_mask.dtype, bool)
        # Level, each line is one run of rows in a projection of the whole width.
        row_ink = levelled_mask[:, 80:720].mean(axis=1)
        runs = [run for run in line_geometry._runs(row_ink > 0.02) if run[1] - run[0] > 8]
        self.assertEqual(len(runs), len(LINES))


def stained_page(*, darkest: float = 0.38) -> tuple[Image.Image, list[int], BoundingBox]:
    """The drawn page under a smooth dark stain: a gradient that falls to
    ``darkest`` of the paper's brightness over the right half of the
    paragraph, the way a water stain shades a photographed page."""
    page, baselines, box = drawn_page()
    array = np.asarray(page).astype(np.float32)
    height, width = array.shape[:2]
    ys, xs = np.mgrid[0:height, 0:width]
    centre_x, centre_y = width * 0.65, baselines[2]
    radius = np.sqrt(((xs - centre_x) / (width * 0.45)) ** 2 + ((ys - centre_y) / (height * 0.2)) ** 2)
    shade = darkest + (1.0 - darkest) * np.clip(radius, 0.0, 1.0) ** 1.5
    stained = (array * shade[:, :, None]).clip(0, 255).astype(np.uint8)
    return Image.fromarray(stained), baselines, box


class SauvolaTests(unittest.TestCase):
    def test_flat_paper_has_no_ink_and_a_stroke_is_ink(self) -> None:
        gray = np.full((200, 300), 240, dtype=np.uint8)
        rng = np.random.default_rng(1)
        gray = (gray.astype(np.int16) + rng.integers(-6, 7, gray.shape)).clip(0, 255).astype(np.uint8)
        self.assertFalse(line_geometry.sauvola_mask(gray, 31).any())
        gray[100:104, 50:250] = 40
        mask = line_geometry.sauvola_mask(gray, 31)
        self.assertTrue(mask[100:104, 60:240].all())
        self.assertFalse(mask[:90].any())
        self.assertFalse(mask[114:].any())

    def test_every_line_is_found_under_a_dark_gradient_stain(self) -> None:
        page, baselines, box = stained_page()
        geometry = line_geometry.measure_page(page, [paragraph(box)], ink_mask="sauvola")
        self.assertIsNotNone(geometry)
        found = geometry.lines["body-paragraph-0001"]
        self.assertEqual(len(found), len(LINES))
        for line, drawn in zip(found, baselines):
            self.assertLessEqual(abs(line.baseline * page.height - drawn), 2.0)
        self.assertAlmostEqual(geometry.x_height * page.height, 0.459 * 28, delta=2.0)
        # The percentile mask read the stain as ink and lost lines there,
        # which is why Sauvola is the default; since it judges dark
        # against each tile's own paper (EL-181) it finds them too.
        percentile = line_geometry.measure_page(page, [paragraph(box)], ink_mask="percentile")
        self.assertIsNotNone(percentile)
        self.assertEqual(len(percentile.lines.get("body-paragraph-0001", [])), len(LINES))

    def test_the_mask_is_chosen_by_argument_then_environment_then_default(self) -> None:
        self.assertEqual(line_geometry.DEFAULT_LINE_MASK, "sauvola")
        with mock.patch.dict(os.environ, {line_geometry.LINE_MASK_ENV: "percentile"}):
            self.assertEqual(line_geometry.line_mask_name(), "percentile")
            self.assertEqual(line_geometry.line_mask_name("sauvola"), "sauvola")
        with mock.patch.dict(os.environ, {line_geometry.LINE_MASK_ENV: "otsu"}):
            self.assertEqual(line_geometry.line_mask_name(), "sauvola")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(line_geometry.LINE_MASK_ENV, None)
            self.assertEqual(line_geometry.line_mask_name(), "sauvola")

    def test_the_window_follows_the_x_height(self) -> None:
        page, _, _ = drawn_page(size=28)
        self.assertAlmostEqual(line_geometry._x_height_estimate(page), 0.459 * 28, delta=3.0)
        blank = Image.new("RGB", (400, 600), PAPER)
        self.assertEqual(line_geometry._x_height_estimate(blank), 6.0)


if __name__ == "__main__":
    unittest.main()


class ColumnTests(unittest.TestCase):
    """A box that clips the ends of its lines does not narrow the lines
    measured inside it (2026-10-22)."""

    def test_lines_are_measured_across_the_text_column(self) -> None:
        image, baselines, box = drawn_page()
        # A reader's box three per cent of the page short of the ink on the right.
        clipped = BoundingBox(x=box.x, y=box.y, width=box.width - 0.03, height=box.height)
        wide = LayoutBlock(id="wide", kind="body_paragraph", order=1, text="x", bounding_box=box)
        narrow_only = line_geometry.measure_page(image, [paragraph(clipped)], dewarp=False)
        with_column = line_geometry.measure_page(image, [paragraph(clipped), wide], dewarp=False)
        self.assertIsNotNone(narrow_only)
        self.assertIsNotNone(with_column)
        narrow = narrow_only.lines["body-paragraph-0001"]
        full = with_column.lines["body-paragraph-0001"]
        self.assertEqual(len(full), len(LINES))
        self.assertGreater(max(line.width for line in full), max(line.width for line in narrow))
        self.assertAlmostEqual(max(line.x + line.width for line in full), box.x + box.width, delta=0.02)

    def test_the_column_spans_the_measured_blocks(self) -> None:
        a = LayoutBlock(id="a", kind="body_paragraph", order=0, text="x", bounding_box=BoundingBox(x=0.2, y=0.1, width=0.3, height=0.1))
        b = LayoutBlock(id="b", kind="footnote", order=1, text="x", bounding_box=BoundingBox(x=0.4, y=0.5, width=0.4, height=0.1))
        h = LayoutBlock(id="h", kind="page_header", order=2, text="x", bounding_box=BoundingBox(x=0.0, y=0.0, width=1.0, height=0.05))
        self.assertEqual(line_geometry.text_column([a, b, h], 1000), (190, 810))
        self.assertIsNone(line_geometry.text_column([h], 1000))


class ClippedBoxTests(unittest.TestCase):
    """A box that stops short of a paragraph's last line still gets that
    line: the page's lines are found once and handed to the nearest box
    (page 869, 2026-10-22)."""

    def test_the_last_line_outside_the_box_is_still_the_block_s(self) -> None:
        image, baselines, box = drawn_page()
        # The box ends above the last printed line.
        short = BoundingBox(x=box.x, y=box.y, width=box.width, height=box.height * (len(LINES) - 0.7) / len(LINES))
        geometry = line_geometry.measure_page(image, [paragraph(short)], dewarp=False)
        self.assertIsNotNone(geometry)
        self.assertEqual(len(geometry.lines["body-paragraph-0001"]), len(LINES))

    def test_two_paragraphs_keep_their_own_lines(self) -> None:
        upper = LINES[:3]
        lower = LINES[3:]
        image, baselines, box_all = drawn_page(lines=upper + lower)
        pitch = baselines[1] - baselines[0]
        split = (baselines[2] + pitch * 0.55) / image.height
        box_upper = BoundingBox(x=box_all.x, y=box_all.y, width=box_all.width, height=split - box_all.y)
        box_lower = BoundingBox(x=box_all.x, y=split, width=box_all.width, height=box_all.y + box_all.height - split)
        blocks = [paragraph(box_upper, "p1"), paragraph(box_lower, "p2")]
        geometry = line_geometry.measure_page(image, blocks, dewarp=False)
        self.assertEqual(len(geometry.lines["p1"]), 3)
        self.assertEqual(len(geometry.lines["p2"]), 2)

    def test_a_line_far_from_every_box_belongs_to_none(self) -> None:
        found = [(0, 10, 5.0, 3.0), (100, 110, 105.0, 3.0), (300, 310, 305.0, 3.0)]
        rows = {"a": (0, 120)}
        self.assertEqual(line_geometry.assign_lines(found, rows), {"a": [0, 1]})


class OrderedAssignmentTests(unittest.TestCase):
    """Lines are dealt in order: a lower box drawn up over the paragraph
    above does not take that paragraph's last line (page 743, 2026-10-22)."""

    def test_an_overlapping_lower_box_waits_for_the_upper_block_s_count(self) -> None:
        found = [(0, 10, 8.0, 3.0), (20, 30, 28.0, 3.0), (40, 50, 48.0, 3.0), (60, 70, 68.0, 3.0)]
        rows = {"upper": (0, 52), "lower": (36, 80)}  # the lower box starts over the upper's last line
        with_count = line_geometry.assign_lines(found, rows, {"upper": 3, "lower": 1})
        self.assertEqual(with_count, {"upper": [0, 1, 2], "lower": [3]})

    def test_without_a_count_the_nearer_middle_decides(self) -> None:
        found = [(0, 10, 8.0, 3.0), (20, 30, 28.0, 3.0), (40, 50, 48.0, 3.0), (60, 70, 68.0, 3.0)]
        rows = {"upper": (0, 52), "lower": (36, 80)}
        self.assertEqual(line_geometry.assign_lines(found, rows), {"upper": [0, 1], "lower": [2, 3]})

    def test_a_line_never_goes_back_to_an_earlier_block(self) -> None:
        found = [(0, 10, 8.0, 3.0), (20, 30, 28.0, 3.0), (40, 50, 48.0, 3.0)]
        rows = {"a": (0, 60), "b": (15, 35)}
        assigned = line_geometry.assign_lines(found, rows, {"a": 1, "b": 1})
        self.assertEqual(assigned["a"], [0])
        self.assertIn(1, assigned["b"])
        self.assertNotIn(2, assigned["a"])

    def test_a_block_short_of_its_count_takes_the_line_at_its_foot(self) -> None:
        # The upper box's dewarped foot falls just above its last line,
        # which the lower box alone holds; the count says it is the upper's.
        found = [(0, 10, 8.0, 3.0), (20, 30, 28.0, 3.0), (40, 50, 48.0, 3.0), (60, 70, 68.0, 3.0)]
        rows = {"upper": (0, 45), "lower": (44, 80)}
        self.assertEqual(
            line_geometry.assign_lines(found, rows, {"upper": 3, "lower": 1}),
            {"upper": [0, 1, 2], "lower": [3]},
        )
