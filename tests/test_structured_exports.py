from __future__ import annotations

import unittest

from mdcs.layout import LayoutBlock, LayoutDocument, ReadableSuggestion
from mdcs.structured_exports import (
    clean_markdown_bytes,
    formatted_html_bytes,
    formatted_pdf_bytes,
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


if __name__ == "__main__":
    unittest.main()
