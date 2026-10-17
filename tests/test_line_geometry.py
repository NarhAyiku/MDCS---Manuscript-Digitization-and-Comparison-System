"""The printed lines of a page, measured on its photograph (mdcs.line_geometry).

A page is drawn with real type (the vendored Liberation Serif) so the
measurement meets letters with ascenders and descenders, not bars: the
lines found must be the lines drawn, their baselines must sit where the
type was drawn, and the x-height must be the face's, within a pixel.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from mdcs import line_geometry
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


if __name__ == "__main__":
    unittest.main()
