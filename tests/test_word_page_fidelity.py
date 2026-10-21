"""The Word edition keeps the PDF's pages (EL-138).

Measured in Microsoft Word on Part I (2026-10-07): the Word file ran to 845
pages against the PDF's 767. Seventy-one pages were a single last line that
Word would not let past the bottom margin; four were a contents page set on
the template's 10pt-after, 1.15 spacing; the rest were pages of notes. The
footnotes also printed Word's running count (37–51 where the page reads
1–15) and a two-digit marker lost its second digit to the note's text.

These tests pin the XML that fixes each, since Word itself is not available
to the suite.
"""

from __future__ import annotations

import io
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

from docx import Document

from mdcs import docx_apparatus as apparatus
from mdcs.complete_book import BOOK_BATCH_KIND, build_book_draft
from mdcs.complete_book_export import (
    _draft_characters,
    _reportlab_measurer,
    _split_footnote_marker,
    _word_footer_distance,
    complete_book_docx_bytes,
)
from mdcs.core import ProjectStore
from mdcs.layout import LayoutBlock, LayoutDocument
from mdcs.page_facsimile import plan_book


def _png_bytes(seed: int) -> bytes:
    from PIL import Image

    image = Image.new("RGB", (60, 80), (seed % 255, 120, 90))
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _twips(points: float) -> int:
    return int(round(points * 20))


class WordPageFidelityTests(unittest.TestCase):
    def setUp(self) -> None:
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.store = ProjectStore(Path(self._dir.name))
        self.store.create_batch("Complete Book", kind=BOOK_BATCH_KIND)
        sheets = [
            [
                LayoutBlock(id="h", kind="page_header", order=0, text="Contents", role="section"),
                LayoutBlock(
                    id="c",
                    kind="body_paragraph",
                    order=1,
                    text="The First Case ....... 1\nThe Second Case ....... 2",
                ),
            ],
            [
                LayoutBlock(id="h", kind="page_header", order=0, text="The First Case", role="chapter"),
                LayoutBlock(id="n", kind="page_number", order=1, text="1", role="printed_page_number"),
                LayoutBlock(
                    id="p",
                    kind="body_paragraph",
                    order=2,
                    text="The court followed the earlier ruling13 and dismissed it.",
                ),
                LayoutBlock(
                    id="f",
                    kind="footnote",
                    order=3,
                    label="13",
                    text="(1938) 4 W.A.C.A. 202 at p. 207.",
                ),
            ],
            [
                LayoutBlock(id="h", kind="page_header", order=0, text="The Second Case", role="chapter"),
                LayoutBlock(id="n", kind="page_number", order=1, text="2", role="printed_page_number"),
                LayoutBlock(id="p", kind="body_paragraph", order=2, text="Appeal allowed."),
            ],
        ]
        for index, blocks in enumerate(sheets, start=1):
            page = self.store.add_uploads([(f"IMG_{index:03d}.png", _png_bytes(index))])[
                "added"
            ][0]
            self.store.save_layout_extraction(
                LayoutDocument(
                    page_id=page["id"],
                    source_sha256=page["sha256"],
                    extraction_id=f"extraction-{page['id']}",
                    provider="openai",
                    model="test-model",
                    created_at="2026-10-07T00:00:00+00:00",
                    blocks=blocks,
                ),
                {"provider": "openai"},
            )
        self.draft = build_book_draft(self.store)
        # These pages carry a generated contents, which is off by default.
        self.draft.regenerate_toc = True
        measurer, _ = _reportlab_measurer(_draft_characters(self.draft))
        self.metrics, _ = plan_book(self.draft, measurer)
        with zipfile.ZipFile(io.BytesIO(complete_book_docx_bytes(self.draft))) as archive:
            self.body = archive.read("word/document.xml").decode("utf-8")
            self.styles = archive.read("word/styles.xml").decode("utf-8")
            self.notes = archive.read("word/footnotes.xml").decode("utf-8")
            self.settings = archive.read("word/settings.xml").decode("utf-8")

    def _style(self, style_id: str) -> str:
        match = re.search(
            rf'<w:style [^>]*w:styleId="{style_id}".*?</w:style>', self.styles, re.S
        )
        self.assertIsNotNone(match, style_id)
        return match.group(0)

    def test_the_bottom_margin_gives_the_last_line_room(self) -> None:
        bottoms = re.findall(r'<w:pgMar [^>]*w:bottom="(\d+)"', self.body)
        expected = _twips(self.metrics.bottom - self.metrics.leading)
        self.assertLess(expected, _twips(self.metrics.bottom))
        # Every planned page has the lower margin; the generated contents,
        # which flows like the PDF's frame, keeps the book's own.
        self.assertEqual(
            set(bottoms) - {"0"}, {str(expected), str(_twips(self.metrics.bottom))}
        )
        self.assertEqual(bottoms.count(str(_twips(self.metrics.bottom))), 1)

    def test_word_is_not_asked_to_update_fields_on_opening(self) -> None:
        # The flag made Word ask about "fields that may refer to other
        # files" on every opening of a book that has no fields.
        self.assertNotIn("updateFields", self.settings)
        self.assertNotIn("instrText", self.body)
        self.assertNotIn("fldSimple", self.body)

    def test_the_footer_sits_below_the_book_s_margin(self) -> None:
        footers = set(re.findall(r'<w:pgMar [^>]*w:footer="(\d+)"', self.body))
        distance = _word_footer_distance(self.metrics)
        self.assertEqual(footers, {str(_twips(distance))})
        # The folio's line ends below the margin the PDF keeps, so Word
        # lets the body run as far as the PDF does.
        folio_line = 1.15 * 0.95 * self.metrics.body_size
        self.assertLess(distance + folio_line, self.metrics.bottom)

    def test_normal_has_no_inherited_spacing(self) -> None:
        normal = self._style("Normal")
        self.assertIn('w:after="0"', normal)
        self.assertIn('w:line="240"', normal)
        self.assertIn('w:lineRule="auto"', normal)

    def test_contents_entries_are_set_as_the_pdf_sets_them(self) -> None:
        entries = [
            paragraph
            for paragraph in re.findall(r"<w:p>.*?</w:p>|<w:p .*?</w:p>", self.body, re.S)
            if 'w:leader="dot"' in paragraph and "The First Case" in paragraph
        ]
        self.assertTrue(entries)
        for entry in entries:
            self.assertIn('w:after="60"', entry)
            self.assertIn('w:line="300"', entry)
            self.assertIn('w:lineRule="exact"', entry)
            self.assertIn('<w:sz w:val="21"/>', entry)
            self.assertIn("<w:keepLines/>", entry)

    def test_a_two_digit_marker_is_kept_whole(self) -> None:
        self.assertEqual(
            _split_footnote_marker("13 (1938) 4 W.A.C.A. 202"),
            ("13", "(1938) 4 W.A.C.A. 202"),
        )
        self.assertEqual(_split_footnote_marker("¹² Rattray"), ("¹²", "Rattray"))
        self.assertEqual(_split_footnote_marker("1 No. 23 of 1958."), ("1", "No. 23 of 1958."))
        # In the book: the note reads as the original, under its own number.
        self.assertIn("(1938) 4 W.A.C.A. 202 at p. 207.", self.notes)
        self.assertNotIn("3 (1938)", self.notes)
        self.assertIn('w:customMarkFollows="1"', self.body)
        self.assertRegex(self.body, r'w:customMarkFollows="1"/><w:t[^>]*>13</w:t>')
        self.assertRegex(self.notes, r"<w:t[^>]*>13</w:t>")
        self.assertIn("ruling", self.body)

    def test_automatic_footnote_numbers_restart_on_every_page(self) -> None:
        sections = re.findall(r"<w:sectPr.*?</w:sectPr>", self.body, re.S)
        self.assertTrue(sections)
        for section in sections:
            self.assertIn('<w:footnotePr><w:numRestart w:val="eachPage"/></w:footnotePr>', section)
            # Schema order: after the header and footer references, before
            # the page size.
            self.assertLess(section.index("w:footnotePr"), section.index("w:pgSz"))
            last_reference = max(
                section.rfind("w:headerReference"), section.rfind("w:footerReference")
            )
            self.assertLess(last_reference, section.index("w:footnotePr"))

    def test_the_footnote_style_is_set_on_an_exact_line(self) -> None:
        style = self._style("FootnoteText")
        leading = _twips(round(self.metrics.leading * 0.85, 2))
        self.assertIn(f'w:line="{leading}"', style)
        self.assertIn('w:lineRule="exact"', style)
        self.assertIn('w:after="0"', style)


class CustomMarkTests(unittest.TestCase):
    def _saved(self, document) -> tuple[str, str]:
        output = io.BytesIO()
        document.save(output)
        with zipfile.ZipFile(io.BytesIO(output.getvalue())) as package:
            return (
                package.read("word/document.xml").decode(),
                package.read("word/footnotes.xml").decode(),
            )

    def test_a_kept_marker_prints_the_original_number(self) -> None:
        document = Document()
        paragraph = document.add_paragraph("dates accepted⁴¹ and revised")
        notes = apparatus.Footnotes(document)
        self.assertTrue(
            notes.add_at_marker(paragraph, "⁴¹", "Rattray.", keep_marker=True)
        )
        body, filed = self._saved(document)
        self.assertRegex(body, r'w:customMarkFollows="1"/><w:t[^>]*>41</w:t>')
        self.assertNotIn("<w:footnoteRef/>", filed)
        self.assertRegex(filed, r"<w:t[^>]*>41</w:t>")
        self.assertIn(" Rattray.", filed)

    def test_without_it_word_numbers_the_note(self) -> None:
        document = Document()
        notes = apparatus.Footnotes(document)
        notes.add(document.add_paragraph("body"), "a note")
        body, filed = self._saved(document)
        self.assertNotIn("customMarkFollows", body)
        self.assertIn("<w:footnoteRef/>", filed)


if __name__ == "__main__":
    unittest.main()
