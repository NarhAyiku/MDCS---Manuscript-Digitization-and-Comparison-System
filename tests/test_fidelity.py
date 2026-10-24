"""A finished page measured against its photograph (mdcs.fidelity).

The measurements are exercised on drawn pages whose line count, margins
and density are known exactly, and on the same page photographed badly:
shaded, tinted, skewed by a pixel or two. The comparison is exercised on
measures chosen by hand, so each note's wording and each penalty is
pinned to the difference it names.
"""

from __future__ import annotations

import unittest

import numpy as np

from PIL import Image, ImageDraw

from mdcs import fidelity


def _page(
    *,
    lines: int,
    top: float = 0.12,
    left: float = 0.14,
    right: float = 0.86,
    pitch: float = 0.018,
    thickness: float = 0.55,
    width: int = 800,
    height: int = 1100,
    paper=(248, 246, 240),
    ink=(28, 26, 22),
    shade: bool = False,
) -> Image.Image:
    """A drawn page: ``lines`` dark bars where lines of type would be.

    Each bar is ``pitch`` of the page apart and ``thickness`` of that
    pitch tall, which is roughly what text at ordinary leading looks like
    to a row projection. ``shade`` darkens one corner the way a phone
    photograph does.
    """

    image = Image.new("RGB", (width, height), paper)
    draw = ImageDraw.Draw(image)
    bar = max(1, int(pitch * height * thickness))
    for index in range(lines):
        y = int((top + index * pitch) * height)
        # Lines vary in length a little, as set type does.
        reach = right - (0.03 if index % 7 == 3 else 0.0)
        draw.rectangle(
            (int(left * width), y, int(reach * width), y + bar), fill=ink
        )
    if shade:
        # A gradient from the top-left corner, darkening the paper by up
        # to a third, over the whole page: the shadow of a hand or a wall.
        pixels = image.load()
        for y in range(height):
            for x in range(0, width, 1):
                factor = 1.0 - 0.33 * max(0.0, 1.0 - (x / width + y / height))
                r, g, b = pixels[x, y]
                pixels[x, y] = (int(r * factor), int(g * factor), int(b * factor))
    return image


def _photograph(
    page: Image.Image,
    *,
    surround=(46, 44, 42),
    top: float = 0.06,
    left: float = 0.05,
    bottom: float = 0.07,
    right: float = 0.06,
    desk=None,
    gutter: bool = False,
) -> Image.Image:
    """The drawn page as a phone photograph: set on its surround.

    The surround is the desk and the dark beyond the book; ``top`` and
    the rest say how much of the photograph it takes on each side. A
    ``desk`` colour lays a lighter desk above the page, the way the
    sourcebook's title page was shot on one only a fifth darker than the
    paper; ``gutter`` puts the facing page's bright strip and the shadow
    of the binding along the left.
    """

    page_width, page_height = page.size
    width = int(round(page_width / (1.0 - left - right)))
    height = int(round(page_height / (1.0 - top - bottom)))
    photo = Image.new("RGB", (width, height), surround)
    x0, y0 = int(left * width), int(top * height)
    draw = ImageDraw.Draw(photo)
    if desk is not None:
        draw.rectangle((0, 0, width, y0 - 1), fill=desk)
    if gutter:
        shadow = max(2, int(0.012 * width))
        draw.rectangle((0, 0, x0 - shadow - 1, height), fill=(236, 234, 228))
        draw.rectangle((x0 - shadow, 0, x0 - 1, height), fill=(70, 68, 64))
    photo.paste(page, (x0, y0))
    return photo


def _skewed_page(*, lines: int, degrees: float, pitch: float = 0.018, thickness: float = 0.7) -> Image.Image:
    """A drawn page whose lines slope by ``degrees``, leaded tightly."""

    import math

    width, height = 800, 1100
    image = Image.new("RGB", (width, height), (248, 246, 240))
    draw = ImageDraw.Draw(image)
    bar = max(1, int(pitch * height * thickness))
    x0, x1 = int(0.14 * width), int(0.86 * width)
    slope = math.tan(math.radians(degrees))
    for index in range(lines):
        y = (0.12 + index * pitch) * height
        rise = (x1 - x0) * slope
        draw.polygon(
            [(x0, y), (x1, y + rise), (x1, y + rise + bar), (x0, y + bar)],
            fill=(28, 26, 22),
        )
    return image


class MeasureTests(unittest.TestCase):
    def test_a_drawn_page_is_measured_as_drawn(self) -> None:
        measures = fidelity.measure_image(_page(lines=39))
        self.assertEqual(measures.line_count, 39)
        self.assertAlmostEqual(measures.text_top, 0.12, delta=0.01)
        self.assertAlmostEqual(measures.text_bottom, 0.12 + 38 * 0.018 + 0.018 * 0.55, delta=0.012)
        self.assertAlmostEqual(measures.text_left, 0.14, delta=0.01)
        self.assertAlmostEqual(measures.text_right, 0.86, delta=0.015)
        self.assertAlmostEqual(measures.line_pitch, 0.018, delta=0.001)
        self.assertGreater(measures.ink_density, 0.3)

    def test_a_shaded_photograph_measures_the_same_as_a_clean_scan(self) -> None:
        clean = fidelity.measure_image(_page(lines=39))
        shaded = fidelity.measure_image(_page(lines=39, shade=True))
        self.assertEqual(shaded.line_count, clean.line_count)
        self.assertAlmostEqual(shaded.text_top, clean.text_top, delta=0.005)
        self.assertAlmostEqual(shaded.text_bottom, clean.text_bottom, delta=0.005)
        self.assertAlmostEqual(shaded.text_left, clean.text_left, delta=0.01)

    def test_a_blank_page_has_no_lines(self) -> None:
        measures = fidelity.measure_image(_page(lines=0))
        self.assertEqual(measures.line_count, 0)
        self.assertEqual(measures.text_top, 0.0)

    def test_a_rule_across_the_page_is_not_a_line_of_text(self) -> None:
        image = _page(lines=20)
        draw = ImageDraw.Draw(image)
        # A hairline rule, far thinner than the lines, below the text.
        draw.rectangle((100, 900, 700, 901), fill=(28, 26, 22))
        self.assertEqual(fidelity.measure_image(image).line_count, 20)

    def test_measures_survive_a_round_trip_through_json(self) -> None:
        measures = fidelity.measure_image(_page(lines=12))
        again = fidelity.PageMeasures.from_dict(measures.to_dict())
        self.assertEqual(again, measures)


class PhotographTests(unittest.TestCase):
    """The paper is found first; a photograph measures as its page."""

    def test_a_photographed_page_measures_as_the_page(self) -> None:
        page = _page(lines=24, top=0.25)
        photo = fidelity.measure_image(_photograph(page))
        self.assertEqual(photo.line_count, 24)
        # Each measure is a fraction of the paper, not of the photograph,
        # less the sliver trimmed inside each edge for the page's shadow.
        self.assertAlmostEqual(photo.text_top, 0.25, delta=0.015)
        self.assertAlmostEqual(photo.text_left, 0.14, delta=0.015)
        self.assertAlmostEqual(photo.text_right, 0.86, delta=0.02)
        plain = fidelity.measure_image(page)
        self.assertEqual(photo.band_lines, plain.band_lines)
        self.assertAlmostEqual(photo.line_pitch, plain.line_pitch, delta=0.001)
        self.assertLessEqual(fidelity.compare(photo, plain).score, 100)
        self.assertGreaterEqual(fidelity.compare(photo, plain).score, fidelity.FLAG_BELOW)

    def test_a_white_rendering_is_paper_to_its_edges(self) -> None:
        page = _page(lines=20)
        gray = np.asarray(page.convert("L"), dtype=np.float32)
        self.assertEqual(fidelity._find_paper(gray), (0, 1100, 0, 800))
        measures = fidelity.measure_image(page)
        self.assertEqual(measures.line_count, 20)
        self.assertAlmostEqual(measures.text_top, 0.12, delta=0.003)
        self.assertAlmostEqual(measures.text_left, 0.14, delta=0.01)

    def test_the_title_page_on_a_light_desk_beside_the_gutter(self) -> None:
        # Sheet 1 of the sourcebook: ten lines from a quarter of the way
        # down, the desk above only a fifth darker than the paper, the
        # facing page's strip and the binding's shadow along the left.
        # Measured over the whole photograph it read 12 lines from the top.
        page = _page(lines=10, top=0.26, left=0.26, right=0.73, pitch=0.038, thickness=0.5)
        photo = _photograph(page, desk=(198, 197, 192), gutter=True, top=0.05, left=0.08)
        measures = fidelity.measure_image(photo)
        self.assertEqual(measures.line_count, 10)
        self.assertAlmostEqual(measures.text_top, 0.26, delta=0.02)
        self.assertAlmostEqual(measures.text_left, 0.26, delta=0.03)
        self.assertAlmostEqual(measures.text_right, 0.73, delta=0.03)

    def test_a_skewed_photograph_counts_every_line(self) -> None:
        # Three quarters of a degree off true, with tight leading, the
        # lines' projections overlap and run together unless the mask
        # is levelled first.
        photo = _photograph(_skewed_page(lines=30, degrees=0.75))
        self.assertEqual(fidelity.measure_image(photo).line_count, 30)
        level = _photograph(_skewed_page(lines=30, degrees=0.0))
        self.assertEqual(fidelity.measure_image(level).line_count, 30)

    def test_bleed_through_and_dust_do_not_widen_the_text(self) -> None:
        page = _page(lines=20, right=0.80)
        draw = ImageDraw.Draw(page)
        # The other side's lines showing through, faint, beyond the text.
        bar = max(1, int(0.018 * 1100 * 0.55))
        for index in range(20):
            y = int((0.12 + index * 0.018) * 1100)
            draw.rectangle((int(0.84 * 800), y, int(0.95 * 800), y + bar), fill=(154, 152, 148))
            if index % 4 == 1:
                # A speck of dust near the edge, as dark as ink.
                draw.rectangle((int(0.92 * 800), y + 2, int(0.92 * 800) + 2, y + 4), fill=(28, 26, 22))
        measures = fidelity.measure_image(_photograph(page))
        self.assertEqual(measures.line_count, 20)
        self.assertAlmostEqual(measures.text_right, 0.80, delta=0.02)
        self.assertAlmostEqual(measures.text_left, 0.14, delta=0.015)


class CompareTests(unittest.TestCase):
    def _measures(self, **overrides) -> fidelity.PageMeasures:
        base = dict(
            line_count=39, text_top=0.12, text_bottom=0.82, text_left=0.14,
            text_right=0.86, ink_density=0.35, line_pitch=0.018,
        )
        base.update(overrides)
        return fidelity.PageMeasures(**base)

    def test_a_matching_page_scores_full_marks(self) -> None:
        result = fidelity.compare(self._measures(), self._measures())
        self.assertEqual(result.score, 100)
        self.assertFalse(result.flagged)
        self.assertEqual(result.notes, ["Lines, margins, density and structure match the photograph."])

    def test_two_extra_lines_cost_eight_points_and_are_named(self) -> None:
        result = fidelity.compare(self._measures(), self._measures(line_count=41))
        self.assertEqual(result.score, 92)
        self.assertIn("The finished page has 2 more lines than the photograph (41 against 39).", result.notes)

    def test_a_block_that_starts_lower_is_named_in_the_photographs_terms(self) -> None:
        result = fidelity.compare(self._measures(), self._measures(text_top=0.18))
        self.assertEqual(result.score, 94)
        self.assertIn("The text starts 6% of the page lower than in the photograph.", result.notes)

    def test_structure_the_reading_knew_is_held_to_account(self) -> None:
        result = fidelity.compare(
            self._measures(),
            self._measures(),
            structure={"footnotes": (3, 1), "running_head": (True, False), "folio": (True, True)},
        )
        self.assertEqual(result.score, 100 - 10 - 8)
        self.assertIn("The photograph has 3 footnotes; the finished page carries 1.", result.notes)
        self.assertIn("The photograph has a running head; the finished page does not.", result.notes)
        self.assertEqual(result.structure["folio"], [True, True])

    def test_a_page_far_from_its_photograph_is_flagged(self) -> None:
        result = fidelity.compare(
            self._measures(),
            self._measures(line_count=30, text_top=0.30, text_bottom=0.70, ink_density=0.15),
        )
        self.assertTrue(result.flagged)
        self.assertLess(result.score, fidelity.FLAG_BELOW)

    def test_the_result_survives_a_round_trip_through_json(self) -> None:
        result = fidelity.compare(self._measures(), self._measures(line_count=40))
        again = fidelity.PageFidelity.from_dict(result.to_dict())
        self.assertEqual(again.score, result.score)
        self.assertEqual(again.notes, result.notes)
        self.assertEqual(again.photo, result.photo)


class BookSummaryTests(unittest.TestCase):
    def test_the_summary_averages_and_sorts(self) -> None:
        measures = fidelity.PageMeasures(39, 0.12, 0.82, 0.14, 0.86, 0.35, 0.018)
        good = fidelity.compare(measures, measures)
        bad = fidelity.compare(measures, fidelity.PageMeasures(20, 0.3, 0.6, 0.14, 0.86, 0.35, 0.018))
        book = fidelity.summarise([("p1", 1, good), ("p2", 2, bad), ("p3", 3, good)])
        self.assertAlmostEqual(book.mean_score, (100 + 100 + bad.score) / 3)
        self.assertEqual([row[0] for row in book.flagged], ["p2"])
        self.assertEqual(book.worst(1)[0][0], "p2")


class RenderTests(unittest.TestCase):
    def test_a_pdf_page_renders_to_an_image_that_measures(self) -> None:
        from reportlab.lib.pagesizes import A5
        from reportlab.pdfgen import canvas
        import io

        buffer = io.BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=A5)
        width, height = A5
        for index in range(30):
            pdf.rect(50, height - 80 - index * 14, width - 100, 7, fill=1, stroke=0)
        pdf.showPage()
        pdf.drawString(50, height / 2, "second page")
        pdf.showPage()
        pdf.save()
        data = buffer.getvalue()

        self.assertEqual(fidelity.pdf_page_count(data), 2)
        image = fidelity.render_pdf_page(data, 0)
        self.assertEqual(fidelity.measure_image(image).line_count, 30)
        png = fidelity.image_png_bytes(image)
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(fidelity.measure_bytes(png).line_count, 30)


class PageMapTests(unittest.TestCase):
    """The PDF builder says which PDF page holds each source page."""

    def test_each_body_page_is_found_on_its_own_pdf_page(self) -> None:
        from mdcs.complete_book import PARAGRAPH, BookDraft, BookPageEntry, PageItem
        from mdcs.complete_book_export import complete_book_pdf_bytes

        def entry(position: int) -> BookPageEntry:
            return BookPageEntry(
                page_id=f"book-p{position:05d}",
                name=f"p{position}.jpg",
                position=position,
                printed_number=position,
                display_number=str(position),
                number_source="printed",
                section="BODY",
                items=[
                    PageItem(PARAGRAPH, f"Page {position} says this and only this.", box=(0.1, 0.1, 0.8, 0.05))
                ],
                has_reading=True,
            )

        draft = BookDraft(title="A Test", author="", entries=[entry(1), entry(2), entry(3)])
        page_map: dict[str, int] = {}
        pdf = complete_book_pdf_bytes(draft, page_map=page_map)

        self.assertEqual(set(page_map), {"book-p00001", "book-p00002", "book-p00003"})
        indexes = [page_map[f"book-p{n:05d}"] for n in (1, 2, 3)]
        self.assertEqual(indexes, sorted(indexes))
        self.assertEqual(len(set(indexes)), 3)
        self.assertLess(max(indexes), fidelity.pdf_page_count(pdf))
        # The page the map names carries text; the title page before it is
        # not in the map at all.
        image = fidelity.render_pdf_page(pdf, page_map["book-p00002"])
        self.assertGreaterEqual(fidelity.measure_image(image).line_count, 1)


class BandTests(unittest.TestCase):
    """The same number of lines in different thirds of the page is a
    difference the total hides; each third is judged on its own."""

    def test_lines_are_counted_by_third(self) -> None:
        measures = fidelity.measure_image(_page(lines=30, top=0.11, pitch=0.025))
        self.assertEqual(sum(measures.band_lines), measures.line_count)
        self.assertEqual(measures.band_lines[0], 9, "0.11 to 0.33 holds nine lines")
        again = fidelity.PageMeasures.from_dict(measures.to_dict())
        self.assertEqual(again.band_lines, measures.band_lines)
        self.assertEqual(fidelity.PageMeasures.from_dict({}).band_lines, (0, 0, 0))

    def test_the_same_lines_set_lower_are_named_by_their_third(self) -> None:
        photo = fidelity.measure_image(_page(lines=30, top=0.10, pitch=0.025))
        finished = fidelity.measure_image(_page(lines=30, top=0.20, pitch=0.025))
        result = fidelity.compare(photo, finished)
        self.assertTrue(any("third of the finished page" in note for note in result.notes))
        same = fidelity.compare(photo, photo)
        self.assertFalse(any("third" in note for note in same.notes))
