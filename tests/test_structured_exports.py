from __future__ import annotations

import io
import unittest
import zipfile

from mdcs.layout import LayoutBlock, LayoutDocument, ReadableSuggestion
from mdcs.structured_exports import (
    clean_markdown_bytes,
    formatted_html_bytes,
    formatted_pdf_bytes,
    structured_word_bytes,
)


def sample_document(page_number: int) -> LayoutDocument:
    return LayoutDocument(
        page_id=f"page-{page_number:04d}",
        source_sha256=f"{page_number:064x}",
        extraction_id=f"extraction-{page_number}",
        provider="test",
        model="test-model",
        created_at="2026-07-25T00:00:00+00:00",
        blocks=[
            LayoutBlock(
                id="page-header-0001",
                kind="page_header",
                order=0,
                text=f"AKAN PAGE {page_number}",
                role="title",
            ),
            LayoutBlock(
                id="body-paragraph-0001",
                kind="body_paragraph",
                order=1,
                text=(
                    "Ɛ́yɛ Ɔkwan. Ɛ ɛ Ŋ ŋ ɔ́ ⁷ ⁸ "
                    "<script>alert('unsafe')</script>"
                ),
            ),
            LayoutBlock(
                id="special-passage-0001",
                kind="special_passage",
                order=2,
                text="Line one\nLine two",
                label="(a)",
                role="drum_verse",
            ),
            LayoutBlock(
                id="overlay-fragment-0001",
                kind="overlay_fragment",
                order=3,
                text="Possible repaired wording",
                label="Reconstructed fragment",
                reconstructed=True,
                needs_review=True,
                accepted=False,
            ),
            LayoutBlock(
                id="footnote-0001",
                kind="footnote",
                order=4,
                text="Nkyerɛkyerɛmu",
                label="⁷",
            ),
        ],
        suggestions=[
            ReadableSuggestion(
                id="review-only-0001",
                block_id="body-paragraph-0001",
                proposed_text="UNACCEPTED READABLE EDITION PROPOSAL",
                category="contextual_repair",
                evidence_basis="model_inference",
                explanation="A review-only contextual proposal.",
                requires_human_review=True,
            )
        ],
    )


class StructuredExportTests(unittest.TestCase):
    def test_formatted_html_is_multipage_utf8_and_escaped(self) -> None:
        output = formatted_html_bytes(
            [sample_document(1), sample_document(2)],
            'Akan & "Twi"',
        )
        rendered = output.decode("utf-8")

        self.assertTrue(rendered.startswith("<!doctype html>"))
        self.assertIn('<meta charset="utf-8">', rendered)
        self.assertIn("<title>Akan &amp; &quot;Twi&quot;</title>", rendered)
        self.assertEqual(
            rendered.count('aria-label="Digitized manuscript page '),
            2,
        )
        self.assertIn("Ɛ́yɛ Ɔkwan. Ɛ ɛ Ŋ ŋ ɔ́ ⁷ ⁸", rendered)
        self.assertNotIn("<script>alert", rendered)
        self.assertIn("&lt;script&gt;", rendered)
        self.assertNotIn("UNACCEPTED READABLE EDITION PROPOSAL", rendered)
        self.assertIn("page-break-after: always", rendered)

    def test_clean_markdown_keeps_structure_and_page_boundaries(self) -> None:
        output = clean_markdown_bytes(
            (sample_document(index) for index in (1, 2)),
            "Akan\n  Manuscript",
        )
        rendered = output.decode("utf-8")

        self.assertTrue(rendered.startswith("# Akan Manuscript\n"))
        self.assertIn("# AKAN PAGE 1", rendered)
        self.assertIn("> **(a)** Line one", rendered)
        self.assertIn("**⁷** Nkyerɛkyerɛmu", rendered)
        self.assertIn("<!-- Page 2 -->", rendered)
        self.assertIn("Ɛ́yɛ Ɔkwan. Ɛ ɛ Ŋ ŋ ɔ́ ⁷ ⁸", rendered)
        self.assertIn("&lt;script&gt;", rendered)
        self.assertNotIn("UNACCEPTED READABLE EDITION PROPOSAL", rendered)
        self.assertTrue(rendered.endswith("\n"))

    def test_pdf_is_valid_multipage_and_unicode_font_is_embedded(self) -> None:
        output = formatted_pdf_bytes(
            [sample_document(1), sample_document(2)],
            "Akan/Twi Manuscript",
        )

        self.assertTrue(output.startswith(b"%PDF"))
        self.assertGreater(len(output), 10_000)
        self.assertGreaterEqual(output.count(b"/Type /Page"), 2)
        self.assertIn(b"/Subtype /TrueType", output)
        self.assertIn(b"/ToUnicode", output)

    def test_empty_exports_remain_valid_downloads(self) -> None:
        html_output = formatted_html_bytes([], "Empty manuscript")
        markdown_output = clean_markdown_bytes([], "Empty manuscript")
        pdf_output = formatted_pdf_bytes([], "Empty manuscript")

        self.assertIn(
            "No reconstructed pages are available.",
            html_output.decode("utf-8"),
        )
        self.assertEqual(
            markdown_output.decode("utf-8"),
            "# Empty manuscript\n",
        )
        self.assertTrue(pdf_output.startswith(b"%PDF"))


def _document_xml(payload: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        return archive.read("word/document.xml").decode("utf-8")


def _bare_document(page_number: int, blocks: list[LayoutBlock]) -> LayoutDocument:
    return LayoutDocument(
        page_id=f"page-{page_number:04d}",
        source_sha256=f"{page_number:064x}",
        extraction_id=f"extraction-{page_number}",
        provider="test",
        model="test-model",
        created_at="2026-07-25T00:00:00+00:00",
        blocks=blocks,
    )


class StructuredWordExportTests(unittest.TestCase):
    def test_word_export_has_one_page_per_document(self) -> None:
        output = structured_word_bytes(
            [sample_document(1), sample_document(2)],
            "Akan/Twi Manuscript",
        )
        xml = _document_xml(output)

        self.assertEqual(xml.count('<w:br w:type="page"/>'), 1)
        self.assertIn("Ɛ́yɛ Ɔkwan. Ɛ ɛ Ŋ ŋ ɔ́ ⁷ ⁸", xml)
        self.assertNotIn("UNACCEPTED READABLE EDITION PROPOSAL", xml)

    def test_footnotes_stay_on_their_own_page(self) -> None:
        output = structured_word_bytes([sample_document(1), sample_document(2)])
        xml = _document_xml(output)
        first_page = xml.split('<w:br w:type="page"/>')[0]

        self.assertIn("Nkyerɛkyerɛmu", first_page)
        self.assertIn('<w:vertAlign w:val="superscript"/>', first_page)
        self.assertIn("<w:pBdr>", first_page)
        self.assertIn("⁷", first_page)

    def test_page_furniture_is_searchable(self) -> None:
        document = _bare_document(
            1,
            [
                LayoutBlock(
                    id="running-header-0001",
                    kind="page_header",
                    order=0,
                    text="REGALIA",
                    role="running_header",
                ),
                LayoutBlock(
                    id="page-number-0001",
                    kind="page_number",
                    order=1,
                    text="214",
                ),
                LayoutBlock(
                    id="body-paragraph-0001",
                    kind="body_paragraph",
                    order=2,
                    text="A short page.",
                ),
            ],
        )
        xml = _document_xml(structured_word_bytes([document]))

        self.assertIn("REGALIA", xml)
        self.assertIn("214", xml)

    def test_bounding_box_gap_inserts_capped_blank_paragraphs(self) -> None:
        document = _bare_document(
            1,
            [
                LayoutBlock(
                    id="body-paragraph-0001",
                    kind="body_paragraph",
                    order=0,
                    text="TOP BLOCK",
                    bounding_box={
                        "x": 0.1, "y": 0.10, "width": 0.8, "height": 0.05,
                    },
                ),
                LayoutBlock(
                    id="body-paragraph-0002",
                    kind="body_paragraph",
                    order=1,
                    text="BOTTOM BLOCK",
                    bounding_box={
                        "x": 0.1, "y": 0.50, "width": 0.8, "height": 0.05,
                    },
                ),
            ],
        )
        xml = _document_xml(structured_word_bytes([document]))
        between = xml.split("TOP BLOCK")[1].split("BOTTOM BLOCK")[0]

        self.assertEqual(between.count("<w:p/>"), 8)

    def test_missing_bounding_boxes_add_no_blank_paragraphs(self) -> None:
        document = _bare_document(
            1,
            [
                LayoutBlock(
                    id="body-paragraph-0001",
                    kind="body_paragraph",
                    order=0,
                    text="TOP BLOCK",
                ),
                LayoutBlock(
                    id="body-paragraph-0002",
                    kind="body_paragraph",
                    order=1,
                    text="BOTTOM BLOCK",
                ),
            ],
        )
        xml = _document_xml(structured_word_bytes([document]))
        between = xml.split("TOP BLOCK")[1].split("BOTTOM BLOCK")[0]

        self.assertEqual(between.count("<w:p/>"), 0)

    def test_special_passage_lines_are_separate_paragraphs(self) -> None:
        xml = _document_xml(structured_word_bytes([sample_document(1)]))

        self.assertIn("Line one", xml)
        self.assertIn("Line two", xml)
        between = xml.split("Line one")[1].split("Line two")[0]
        self.assertIn("</w:p>", between)

    def test_empty_word_export_remains_valid_download(self) -> None:
        xml = _document_xml(structured_word_bytes([], "Empty manuscript"))

        self.assertIn("No reconstructed pages are available.", xml)


if __name__ == "__main__":
    unittest.main()


class FlowingGapTests(unittest.TestCase):
    """A running-on page never asks for a spacer the frame cannot hold (EL-171)."""

    def test_a_gap_that_fits_is_kept(self) -> None:
        from mdcs.complete_book_export import flowing_gap

        self.assertEqual(flowing_gap(40.0, 100.0, 535.0), 40.0)

    def test_a_gap_beyond_the_frame_is_bounded_so_the_block_still_fits(self) -> None:
        from mdcs.complete_book_export import flowing_gap

        self.assertEqual(flowing_gap(1083.6, 100.0, 535.0), 435.0)

    def test_a_block_taller_than_the_frame_gets_no_gap(self) -> None:
        from mdcs.complete_book_export import flowing_gap

        self.assertEqual(flowing_gap(40.0, 600.0, 535.0), 0.0)


class MeasuringFaceTests(unittest.TestCase):
    """The planner measures in the face the PDF draws in (EL-174)."""

    def test_a_raised_footnote_mark_does_not_change_the_measuring_face(self) -> None:
        from mdcs.complete_book_export import _reportlab_measurer

        _, plain = _reportlab_measurer({"a", "b", "v"})
        _, raised = _reportlab_measurer({"a", "b", "v", "\u2070"})
        self.assertIn("LiberationSerif", plain)
        self.assertEqual(plain, raised)
