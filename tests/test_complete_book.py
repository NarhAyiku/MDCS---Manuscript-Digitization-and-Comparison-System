from __future__ import annotations

import io
import tempfile
import unittest
import zipfile
from dataclasses import replace
from unittest.mock import patch
from pathlib import Path

from mdcs.complete_book import (
    NOTICE_HANDLED,
    Notice,
    BODY,
    BOOK_BATCH_KIND,
    CHAPTER,
    FRONT_MATTER,
    KIND_BLANK,
    KIND_COPYRIGHT,
    KIND_FRONT_COVER,
    KIND_PAGE,
    NUMBER_CORRECTED,
    NUMBER_ESTIMATED,
    NUMBER_NONE,
    NUMBER_OVERRIDE,
    NUMBER_PRINTED,
    NUMBER_ROMAN,
    PARAGRAPH,
    RENDER_BLANK,
    RENDER_COVER,
    RENDER_GENERATED_TITLE,
    RENDER_GENERATED_TOC,
    RENDER_PAGE,
    SECTION,
    TOC_PAGE,
    PageItem,
    _looks_like_toc,
    build_book_draft,
    build_render_plan,
    load_book_settings,
    save_book_settings,
)
from mdcs.complete_book_export import (
    _MODE_DISPLAY,
    _furniture_plan,
    book_filename,
    complete_book_docx_bytes,
    complete_book_pdf_bytes,
)
from mdcs.core import ProjectStore
from mdcs.layout import BoundingBox, EmphasisSpan, LayoutBlock, LayoutDocument


def _png_bytes(seed: int) -> bytes:
    from PIL import Image

    image = Image.new("RGB", (60, 80), (seed % 255, 120, 90))
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _document(
    page_id: str, sha256: str, blocks: list[LayoutBlock]
) -> LayoutDocument:
    return LayoutDocument(
        page_id=page_id,
        source_sha256=sha256,
        extraction_id=f"extraction-{page_id}",
        provider="openai",
        model="test-model",
        created_at="2026-08-08T00:00:00+00:00",
        blocks=blocks,
    )


def _paragraph(identifier: str, order: int, text: str) -> LayoutBlock:
    return LayoutBlock(
        id=identifier, kind="body_paragraph", order=order, text=text
    )


def _page_number(identifier: str, order: int, number: int) -> LayoutBlock:
    return LayoutBlock(
        id=identifier,
        kind="page_number",
        order=order,
        text=str(number),
        role="printed_page_number",
    )


def _box(x: float, y: float, width: float, height: float) -> BoundingBox:
    return BoundingBox(x=x, y=y, width=width, height=height)


def _boxed_paragraph(
    identifier: str,
    order: int,
    text: str,
    box: BoundingBox,
    *,
    emphasis: list[EmphasisSpan] | None = None,
    indent: str = "no",
    alignment: str | None = None,
) -> LayoutBlock:
    return LayoutBlock(
        id=identifier,
        kind="body_paragraph",
        order=order,
        text=text,
        style=f"first-line-indent:{indent}",
        alignment=alignment,
        bounding_box=box,
        emphasis=emphasis or [],
    )


def _boxed_special(
    identifier: str,
    order: int,
    text: str,
    box: BoundingBox,
    *,
    emphasis: list[EmphasisSpan] | None = None,
    alignment: str | None = None,
) -> LayoutBlock:
    return LayoutBlock(
        id=identifier,
        kind="special_passage",
        order=order,
        text=text,
        role="other",
        alignment=alignment,
        bounding_box=box,
        emphasis=emphasis or [],
    )


def _roman_page_number(identifier: str, order: int, text: str) -> LayoutBlock:
    return LayoutBlock(
        id=identifier,
        kind="page_number",
        order=order,
        text=text,
        role="printed_page_number",
    )


def _header(
    identifier: str, order: int, text: str, role: str
) -> LayoutBlock:
    return LayoutBlock(
        id=identifier, kind="page_header", order=order, text=text, role=role
    )


class _BookProjectMixin(unittest.TestCase):
    def setUp(self) -> None:
        self._project_dir = tempfile.TemporaryDirectory()
        self.store = ProjectStore(Path(self._project_dir.name))
        self.batch = self.store.create_batch(
            "Complete Book", kind=BOOK_BATCH_KIND
        )

    def tearDown(self) -> None:
        self._project_dir.cleanup()

    def _add_page(self, name: str, seed: int) -> dict:
        result = self.store.add_uploads([(name, _png_bytes(seed))])
        self.assertEqual(result["errors"], [])
        return result["added"][0]

    def _save_reading(
        self, page: dict, blocks: list[LayoutBlock]
    ) -> None:
        document = _document(page["id"], page["sha256"], blocks)
        self.store.save_layout_extraction(document, {"provider": "openai"})

    def _build_sample_book(self) -> list[dict]:
        """Title page, contents page, then three body sheets (one gap)."""
        pages = [
            self._add_page(f"IMG_{index:03d}.png", index)
            for index in range(1, 6)
        ]
        self._save_reading(
            pages[0],
            [
                _header("h1", 0, "AKAN MMEBUSƐM", "title"),
                _paragraph("p1", 1, "J. G. Christaller"),
            ],
        )
        self._save_reading(
            pages[1],
            [
                _header("h2", 0, "Contents", "section"),
                _paragraph(
                    "p2",
                    1,
                    "The First Journey ....... 1\n"
                    "The Long Road ....... 5",
                ),
            ],
        )
        self._save_reading(
            pages[2],
            [
                _header("h3", 0, "The First Journey", "chapter"),
                _page_number("n3", 1, 1),
                _paragraph(
                    "p3",
                    2,
                    "The elders gathered beneath the silk cotton tree to "
                    "hear the message from the north.",
                ),
            ],
        )
        self._save_reading(
            pages[3],
            [
                _paragraph(
                    "p4",
                    0,
                    "They spoke until the moon rose high over the river "
                    "and the drums fell silent at last.",
                ),
            ],
        )
        self._save_reading(
            pages[4],
            [
                _header("h5", 0, "The Long Road", "chapter"),
                _page_number("n5", 1, 5),
                _paragraph(
                    "p5",
                    2,
                    "Before dawn the baskets were packed and the journey "
                    "through the forest paths began.",
                ),
            ],
        )
        return pages


class BookDraftStructureTests(_BookProjectMixin):
    def test_title_page_contents_page_and_chapters_are_recognised(
        self,
    ) -> None:
        self._build_sample_book()
        settings = load_book_settings(self.store, self.batch["id"])
        settings["regenerate_toc"] = True
        save_book_settings(self.store, self.batch["id"], settings)
        draft = build_book_draft(self.store)

        self.assertEqual(draft.title, "AKAN MMEBUSƐM")
        self.assertEqual(draft.author, "J. G. Christaller")

        entries = draft.entries
        self.assertTrue(entries[0].is_title_page)
        self.assertEqual(entries[0].section, FRONT_MATTER)
        self.assertEqual(entries[0].display_number, "")
        self.assertEqual(entries[0].number_source, NUMBER_NONE)

        self.assertTrue(entries[1].is_toc_page)
        self.assertTrue(
            any("table of contents" in note for note in draft.notices)
        )

        # The regenerated contents comes from the chapter headings, not
        # from the photographed contents page.
        chapter_titles = [entry.title for entry in draft.toc]
        self.assertIn("The First Journey", chapter_titles)
        self.assertIn("The Long Road", chapter_titles)
        self.assertNotIn("Contents", chapter_titles)

        # Title and contents pages are regenerated, so they leave the body.
        body_ids = [entry.page_id for entry in draft.body_entries]
        self.assertNotIn(entries[0].page_id, body_ids)
        self.assertNotIn(entries[1].page_id, body_ids)

    def test_numbering_uses_printed_estimated_and_roman_numbers(
        self,
    ) -> None:
        self._build_sample_book()
        draft = build_book_draft(self.store)
        entries = draft.entries

        # The contents sheet sits before printed page 1: roman numbering.
        self.assertEqual(entries[1].number_source, NUMBER_ROMAN)
        self.assertEqual(entries[1].display_number, "ii")

        self.assertEqual(entries[2].number_source, NUMBER_PRINTED)
        self.assertEqual(entries[2].display_number, "1")

        # The unnumbered sheet between printed 1 and 5 is estimated.
        self.assertEqual(entries[3].number_source, NUMBER_ESTIMATED)
        self.assertEqual(entries[3].display_number, "2")
        self.assertEqual(entries[3].folio_label, "2?")
        self.assertIn("inferred from sequence", entries[3].folio_note)
        self.assertTrue(entries[3].warnings)

        # Printed 1 → 5 with one photograph between: pages may be missing.
        self.assertTrue(
            any("may be missing" in note for note in draft.notices)
        )

    def test_roman_folios_are_printed_as_read_and_kept_apart_from_the_body(
        self,
    ) -> None:
        pages = [
            self._add_page(f"IMG_{index:03d}.png", index) for index in range(1, 6)
        ]
        body = (
            "The elders gathered beneath the silk cotton tree to hear the "
            "message from the north."
        )
        self._save_reading(pages[0], [_header("t", 0, "AKAN MMEBUSƐM", "title")])
        # Printed v, then an unnumbered sheet, then vii: the middle one is
        # vi by estimate, not renumbered from the title page.
        self._save_reading(
            pages[1],
            [_paragraph("p1", 0, body), _roman_page_number("n1", 1, "V")],
        )
        self._save_reading(pages[2], [_paragraph("p2", 0, body)])
        self._save_reading(
            pages[3],
            [_paragraph("p3", 0, body), _roman_page_number("n3", 1, "vii")],
        )
        self._save_reading(
            pages[4],
            [_paragraph("p4", 0, body), _page_number("n4", 1, 1)],
        )
        draft = build_book_draft(self.store)
        entries = draft.entries
        self.assertEqual(entries[1].display_number, "v")
        self.assertEqual(entries[1].number_source, NUMBER_PRINTED)
        self.assertEqual(entries[1].section, FRONT_MATTER)
        self.assertEqual(entries[2].display_number, "vi")
        self.assertEqual(entries[2].number_source, NUMBER_ESTIMATED)
        self.assertEqual(entries[2].folio_label, "vi?")
        self.assertEqual(entries[3].display_number, "vii")
        self.assertEqual(entries[4].display_number, "1")
        self.assertEqual(entries[4].number_source, NUMBER_PRINTED)
        # vii followed by 1 is the book's own order, not numbers running
        # backwards and not a stretch of missing pages.
        self.assertFalse(
            [n for n in draft.notices if "do not always increase" in n]
        )
        self.assertFalse([n for n in draft.notices if "may be missing" in n])

    def test_a_continuing_sentence_confirms_an_unclear_folio(self) -> None:
        pages = [
            self._add_page(f"continuity-{index}.png", 130 + index)
            for index in range(1, 4)
        ]
        self._save_reading(
            pages[0],
            [
                _page_number("number-10", 0, 10),
                _paragraph(
                    "tail-10",
                    1,
                    "The council agreed that the next",
                ),
            ],
        )
        self._save_reading(
            pages[1],
            [
                _paragraph(
                    "head-11",
                    0,
                    "meeting would begin at sunrise.",
                )
            ],
        )
        self._save_reading(
            pages[2],
            [
                _page_number("number-12", 0, 12),
                _paragraph(
                    "body-12",
                    1,
                    "The minutes were approved before the members left.",
                ),
            ],
        )

        draft = build_book_draft(self.store)
        middle = draft.entries[1]

        self.assertEqual(middle.display_number, "11")
        self.assertEqual(middle.number_source, NUMBER_ESTIMATED)
        self.assertTrue(middle.order_confirmed_by_text)
        self.assertEqual(middle.folio_label, "11?")
        self.assertIn("continuing sentence", middle.folio_note)
        # The doubt lives in the review; the finished pages print the
        # number plainly, as the hard copy would (owner, 2026-10-01).
        self.assertEqual(middle.printed_label, "11")

        word = complete_book_docx_bytes(draft)
        with zipfile.ZipFile(io.BytesIO(word)) as archive:
            footers = "".join(
                archive.read(name).decode("utf-8")
                for name in archive.namelist()
                if name.startswith("word/footer")
            )
        self.assertIn("<w:t>11</w:t>", footers)
        self.assertNotIn("11?", footers)
        self.assertNotIn("continuing sentence", footers)

        import pymupdf

        pdf = pymupdf.open(
            stream=complete_book_pdf_bytes(draft), filetype="pdf"
        )
        try:
            pdf_text = "\n".join(page.get_text() for page in pdf)
        finally:
            pdf.close()
        self.assertIn("11", pdf_text)
        self.assertNotIn("11?", pdf_text)
        self.assertNotIn("continuing sentence", pdf_text)

    def test_overrides_and_exclusions_are_respected(self) -> None:
        pages = self._build_sample_book()
        settings = load_book_settings(self.store, self.batch["id"])
        settings["title"] = "My Book"
        settings["numbers"] = {pages[3]["id"]: "2b"}
        settings["excluded"] = [pages[4]["id"]]
        save_book_settings(self.store, self.batch["id"], settings)

        draft = build_book_draft(self.store)
        self.assertEqual(draft.title, "My Book")
        by_id = {entry.page_id: entry for entry in draft.entries}
        self.assertEqual(by_id[pages[3]["id"]].display_number, "2b")
        self.assertEqual(
            by_id[pages[3]["id"]].number_source, NUMBER_OVERRIDE
        )
        self.assertTrue(by_id[pages[4]["id"]].excluded)
        self.assertNotIn(
            pages[4]["id"],
            [entry.page_id for entry in draft.included_entries],
        )

    def test_book_without_printed_numbers_is_numbered_straight_through(
        self,
    ) -> None:
        for index in range(1, 4):
            page = self._add_page(f"plain_{index}.png", index + 20)
            self._save_reading(
                page,
                [
                    _paragraph(
                        f"pp{index}",
                        0,
                        "A quiet page of continuous prose that carries no "
                        "printed number anywhere on the sheet at all.",
                    )
                ],
            )
        draft = build_book_draft(self.store)
        self.assertEqual(
            [entry.display_number for entry in draft.entries],
            ["1", "2", "3"],
        )
        self.assertTrue(
            any("numbered straight through" in note for note in draft.notices)
        )

    def test_unread_pages_are_reported_not_dropped(self) -> None:
        self._add_page("unread.png", 77)
        draft = build_book_draft(self.store)
        self.assertEqual(len(draft.entries), 1)
        self.assertFalse(draft.entries[0].has_reading)
        self.assertTrue(draft.entries[0].warnings)
        self.assertTrue(
            any("not been read" in note for note in draft.notices)
        )

    def test_saved_correction_supplies_the_page_text(self) -> None:
        pages = self._build_sample_book()
        self.store.save_correction(
            pages[3]["id"], "The corrected wording of this page."
        )
        draft = build_book_draft(self.store)
        by_id = {entry.page_id: entry for entry in draft.entries}
        self.assertIn(
            "The corrected wording of this page.",
            by_id[pages[3]["id"]].plain_text,
        )


class CorrectionLayoutTests(_BookProjectMixin):
    """Which correction is laid out from its text, and which from its blocks."""

    LONG = (
        "The elders gathered under the tree before the first light and spoke "
        "at length about the harvest, the roads, the school, the well, and "
        "the ⟦unclear⟧ that had been promised to the town the year before."
    )
    FIXED = LONG.replace("⟦unclear⟧", "clinic")

    def _page_with_a_footnote(self) -> dict:
        page = self._add_page("IMG_101.png", 101)
        self._save_reading(
            page,
            [
                _paragraph("p1", 0, self.LONG),
                LayoutBlock(
                    id="f1", kind="footnote", order=1, text="A note.", label="1"
                ),
            ],
        )
        return page

    def test_a_structured_correction_keeps_its_footnote(self) -> None:
        from mdcs.layout import apply_document_edits

        page = self._page_with_a_footnote()
        original = self.store.load_layout_extraction(page["id"])
        self.store.save_layout_correction(
            apply_document_edits(original, {"p1": self.FIXED}),
            {"editor": "test"},
        )
        entry = build_book_draft(self.store).entries[0]
        self.assertEqual([item.text for item in entry.items], [self.FIXED])
        self.assertEqual(entry.footnotes, ["1 A note."])
        self.assertEqual(entry.unreadable_spans, 0)

    def test_a_plain_text_correction_is_still_laid_out_from_its_text(
        self,
    ) -> None:
        page = self._page_with_a_footnote()
        self.store.save_correction(page["id"], f"{self.FIXED}\n\nA second one.")
        entry = build_book_draft(self.store).entries[0]
        self.assertEqual(
            [item.text for item in entry.items], [self.FIXED, "A second one."]
        )
        self.assertEqual(entry.footnotes, [])


class ReadableBookTests(_BookProjectMixin):
    """What makes the finished book read like a book rather than a dump."""

    BODY = (
        "The elders gathered under the great tree before first light and "
        "spoke at length about the harvest, the roads to the coast, the "
        "school that was promised, and the well that had run dry in the "
        "long season, and the many small matters a town keeps."
    )

    def _chaptered_book(self) -> list[dict]:
        pages = [self._add_page(f"IMG_{i:03d}.png", i) for i in (1, 2, 3)]
        self._save_reading(
            pages[0],
            [
                _header("h1", 0, "CHAPTER I", "chapter"),
                _header("h1b", 1, "The First Journey", "chapter"),
                _paragraph("p1", 2, self.BODY),
                _page_number("n1", 3, 1),
            ],
        )
        self._save_reading(
            pages[1],
            [
                _header("rh", 0, "AKAN MMEBUSƐM", "running_header"),
                _paragraph("p2", 1, self.BODY),
                _page_number("n2", 2, 2),
            ],
        )
        self._save_reading(
            pages[2],
            [
                _header("h3", 0, "Chapter Two", "chapter"),
                _paragraph("p3", 1, self.BODY),
                _page_number("n3", 2, 3),
            ],
        )
        return pages

    def _pdf_text(self, draft) -> str:
        import pymupdf

        pdf = pymupdf.open(stream=complete_book_pdf_bytes(draft), filetype="pdf")
        try:
            return "\n".join(page.get_text() for page in pdf)
        finally:
            pdf.close()

    def test_a_chapter_label_and_its_title_make_one_contents_entry(self) -> None:
        self._chaptered_book()
        draft = build_book_draft(self.store)
        titles = [entry.title for entry in draft.toc]
        self.assertEqual(titles, ["CHAPTER I · The First Journey", "Chapter Two"])
        self.assertEqual(draft.toc[0].heading, "The First Journey")
        self.assertEqual(draft.toc[0].target, "The First Journey")
        self.assertIsNone(draft.toc[1].heading)

    def test_the_running_head_carries_the_title_not_the_label(self) -> None:
        self._chaptered_book()
        draft = build_book_draft(self.store)
        self.assertEqual(draft.entries[0].chapter_title, "The First Journey")
        text = self._pdf_text(draft)
        # Page 2 is a verso and carries the book title; page 3 opens a
        # chapter. The recto running head is proven on the Word side, where
        # the header text is inspectable; here the label must not lead.
        self.assertNotIn("CHAPTER I\nCHAPTER I", text)

    def test_the_contents_page_has_dot_leaders_and_links(self) -> None:
        self._chaptered_book()
        settings = load_book_settings(self.store, self.batch["id"])
        settings["regenerate_toc"] = True
        save_book_settings(self.store, self.batch["id"], settings)
        draft = build_book_draft(self.store)
        import pymupdf

        pdf = pymupdf.open(stream=complete_book_pdf_bytes(draft), filetype="pdf")
        try:
            contents = next(
                page for page in pdf if "Contents" in page.get_text()
            )
            text = contents.get_text()
            self.assertIn("The First Journey", text)
            self.assertIn(".....", text)
            self.assertTrue(
                [link for link in contents.get_links() if link.get("kind") == 1],
                "no internal links on the contents page",
            )
        finally:
            pdf.close()

    def test_the_word_contents_links_a_merged_entry(self) -> None:
        self._chaptered_book()
        settings = load_book_settings(self.store, self.batch["id"])
        settings["regenerate_toc"] = True
        save_book_settings(self.store, self.batch["id"], settings)
        draft = build_book_draft(self.store)
        with zipfile.ZipFile(io.BytesIO(complete_book_docx_bytes(draft))) as archive:
            body = archive.read("word/document.xml").decode("utf-8")
        self.assertIn("CHAPTER I · The First Journey", body)
        # A hyperlink anchor for the merged entry, and a bookmark it points at.
        self.assertRegex(body, r'<w:hyperlink[^>]*w:anchor="[^"]+"')
        self.assertIn("The First Journey", body)

    def test_an_estimated_folio_prints_plainly_with_no_note(self) -> None:
        """The owner's instruction on the a1159938 sourcebook, where 104
        sheets had no readable folio and each printed "424?" with a painted
        note under it: "if you are following a page number, 1, 2, 3, 4, 5,
        just follow the order." The number is printed; the doubt stays in
        the review (``folio_label``, ``warnings``)."""
        import re

        self._build_sample_book()
        draft = build_book_draft(self.store)
        estimated = draft.entries[3]
        self.assertEqual(estimated.number_source, NUMBER_ESTIMATED)
        self.assertEqual(estimated.folio_label, "2?")
        self.assertEqual(estimated.printed_label, "2")
        self.assertTrue(estimated.warnings)

        plan = build_render_plan(draft)
        spec = next(
            spec
            for page, spec in zip(plan, _furniture_plan(draft, plan))
            if page.entry is estimated
        )
        self.assertEqual(spec.folio, "2")

        text = self._pdf_text(draft)
        self.assertNotIn("Original page number unclear", text)
        self.assertIsNone(re.search(r"\d\?", text), text)

    def test_footnotes_sit_under_a_rule_not_a_row_of_dashes(self) -> None:
        page = self._add_page("IMG_009.png", 9)
        self._save_reading(
            page,
            [
                _paragraph("p1", 0, self.BODY),
                LayoutBlock(
                    id="f1", kind="footnote", order=1, text="A note.", label="1"
                ),
            ],
        )
        draft = build_book_draft(self.store)
        text = self._pdf_text(draft)
        self.assertIn("1 A note.", text)
        self.assertNotIn("―――", text)

    def test_an_unread_page_is_worded_for_either_reader(self) -> None:
        self._add_page("IMG_077.png", 77)
        draft = build_book_draft(self.store)
        text = self._pdf_text(draft)
        self.assertIn("has no reading yet", text)
        self.assertIn("IMG_077.png", text)
        self.assertNotIn("E-Book Studio and export", text)


class BookExportTests(_BookProjectMixin):
    def test_word_export_carries_title_contents_and_page_numbers(
        self,
    ) -> None:
        self._build_sample_book()
        draft = build_book_draft(self.store)
        payload = complete_book_docx_bytes(draft)
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            body = archive.read("word/document.xml").decode("utf-8")
            footers = "".join(
                archive.read(name).decode("utf-8")
                for name in archive.namelist()
                if name.startswith("word/footer")
            )
        self.assertIn("AKAN MMEBUSƐM", body)
        self.assertIn("Contents", body)
        self.assertIn("The First Journey", body)
        # The folios sit in real footers now, like a printed book — and
        # the estimated one prints as plainly as the printed one.
        self.assertIn("<w:t>1</w:t>", footers)
        self.assertIn("<w:t>2</w:t>", footers)
        self.assertNotIn("2?", footers)
        self.assertNotIn("Original page number unclear", footers)

    def test_word_export_can_embed_the_page_photographs(self) -> None:
        self._build_sample_book()
        draft = build_book_draft(self.store)
        payload = complete_book_docx_bytes(
            draft,
            include_images=True,
            image_path_for=lambda page_id: self.store.raw_path(page_id),
        )
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            media = [
                name
                for name in archive.namelist()
                if name.startswith("word/media/")
            ]
        # Every rendered photographed page gets its photograph; the
        # rebuilt contents page has none of its own.
        rendered_pages = [
            page
            for page in build_render_plan(draft)
            if page.kind == RENDER_PAGE
        ]
        self.assertEqual(len(media), len(rendered_pages))

    def test_pdf_export_produces_a_pdf(self) -> None:
        self._build_sample_book()
        draft = build_book_draft(self.store)
        payload = complete_book_pdf_bytes(draft)
        self.assertTrue(payload.startswith(b"%PDF"))

    def test_pdf_embeds_every_font_it_names(self) -> None:
        # Until 2026-10-24 every page's resources named Helvetica — the
        # font reportlab opens a page in before the book's face is set —
        # and that unembedded standard font fails a print house's or
        # KDP's font check (EL-186). The finished PDF names only the
        # embedded serif.
        import pymupdf

        self._build_sample_book()
        draft = build_book_draft(self.store)
        pdf = pymupdf.open(stream=complete_book_pdf_bytes(draft), filetype="pdf")
        self.addCleanup(pdf.close)
        for page in pdf:
            for font in page.get_fonts(full=True):
                name = font[3]
                self.assertNotIn("Helvetica", name, f"page {page.number}: {name}")
                # An embedded subset carries the six-letter tag; a standard
                # font that was never embedded carries none.
                self.assertRegex(name, r"^[A-Z]{6}\+", f"page {page.number}: {name}")

    def test_a_character_the_serif_lacks_does_not_cost_the_book_its_serif(self) -> None:
        # EL-192: two ⟦unclear⟧ markers set a 757-page book in DejaVu Sans
        # regular from cover to cover. The serif sets the book; only the
        # character it lacks is set in the Unicode face.
        import pymupdf

        self._build_sample_book()
        draft = build_book_draft(self.store)
        item = draft.entries[0].items[0]
        draft.entries[0].items[0] = replace(item, text=item.text + " ⟦x⟧")
        pdf = pymupdf.open(stream=complete_book_pdf_bytes(draft), filetype="pdf")
        self.addCleanup(pdf.close)
        names = {font[3] for page in pdf for font in page.get_fonts(full=True)}
        self.assertTrue(any("LiberationSerif" in name for name in names), names)
        # The Unicode face (DejaVu Sans on the workers, Arial Unicode MS on
        # a Mac) is there for the one character, beside the serif.
        self.assertTrue(any("LiberationSerif" not in name for name in names), names)
        for name in names:
            self.assertRegex(name, r"^[A-Z]{6}\+")

    def test_book_filename_is_the_books_own_name(self) -> None:
        # Until 2026-10-08 the name was a lower-case hyphenated slug
        # ("akan-mmebusɛm-a-reader.docx"). The owner asked for the actual
        # names of the books on the files (EL-144), so capitals, spaces
        # and punctuation now stay; only the colon, which no Windows file
        # name may carry, is dropped.
        self.assertEqual(
            book_filename("Akan Mmebusɛm: A Reader!", "docx"),
            "Akan Mmebusɛm A Reader!.docx",
        )
        self.assertEqual(book_filename("   ", "pdf"), "Complete Book.pdf")


class CoverAndBlankTests(_BookProjectMixin):
    def _build_book_with_covers_and_blank(self) -> list[dict]:
        """Cover, title, blank leaf, one body page, back cover."""
        pages = [
            self._add_page(f"COV_{index:03d}.png", index + 40)
            for index in range(1, 6)
        ]
        self._save_reading(pages[0], [])  # artwork cover: nothing readable
        self._save_reading(
            pages[1],
            [
                _header("t1", 0, "AKAN MMEBUSƐM", "title"),
                _paragraph("t2", 1, "J. G. Christaller"),
            ],
        )
        self._save_reading(pages[2], [])  # a genuinely blank leaf
        self._save_reading(
            pages[3],
            [
                _page_number("bn", 0, 2),
                _paragraph(
                    "bp",
                    1,
                    "The story begins on the second printed page of the "
                    "little book.",
                ),
            ],
        )
        self._save_reading(pages[4], [])  # back cover: nothing readable
        return pages

    def test_covers_and_blank_sheets_are_recognised(self) -> None:
        self._build_book_with_covers_and_blank()
        draft = build_book_draft(self.store)
        entries = draft.entries

        self.assertTrue(entries[0].is_cover)
        self.assertEqual(entries[0].cover_side, "front")
        self.assertEqual(entries[0].display_number, "")

        self.assertTrue(entries[1].is_title_page)

        self.assertTrue(entries[2].is_blank)
        # The blank leaf is counted: printed 2 follows it, so it is 1.
        self.assertEqual(entries[2].display_number, "1")
        self.assertEqual(entries[2].warnings, [])

        self.assertTrue(entries[4].is_cover)
        self.assertEqual(entries[4].cover_side, "back")

        self.assertTrue(
            any("cover" in note for note in draft.notices)
        )
        self.assertTrue(
            any("blank sheet" in note for note in draft.notices)
        )

    def test_a_complete_cover_title_beats_one_fragmented_title_page_line(
        self,
    ) -> None:
        cover = self._add_page("front-cover.png", 91)
        title_page = self._add_page("title-page.png", 92)
        body = self._add_page("body.png", 93)
        full_title = (
            "GYANDOH & GRIFFITHS’ SOURCEBOOK OF THE CONSTITUTIONAL LAW "
            "OF GHANA"
        )
        self._save_reading(
            cover,
            [_header("cover-title", 0, full_title, "title")],
        )
        self._save_reading(
            title_page,
            [
                _header("short-title", 0, "GYANDOH AND GRIFFITHS’", "title"),
                _header(
                    "title-rest",
                    1,
                    "SOURCEBOOK OF THE CONSTITUTIONAL LAW OF GHANA",
                    "title",
                ),
                _header("edition", 2, "Second Edition", "title"),
            ],
        )
        self._save_reading(
            body,
            [_paragraph("body-text", 0, "The text of the book begins here.")],
        )

        draft = build_book_draft(self.store)

        self.assertTrue(draft.entries[0].is_cover)
        self.assertTrue(draft.entries[1].is_title_page)
        self.assertEqual(draft.title, full_title)

    def test_render_plan_sequences_like_a_book(self) -> None:
        self._build_book_with_covers_and_blank()
        draft = build_book_draft(self.store)
        plan = build_render_plan(draft)

        self.assertEqual(plan[0].kind, RENDER_COVER)
        self.assertEqual(plan[0].entry.cover_side, "front")
        self.assertEqual(plan[-1].kind, RENDER_COVER)
        self.assertEqual(plan[-1].entry.cover_side, "back")
        # The original title page is used: no synthetic title page.
        self.assertNotIn(
            RENDER_GENERATED_TITLE, [page.kind for page in plan]
        )
        blank_pages = [
            page for page in plan if page.kind == RENDER_BLANK
        ]
        self.assertEqual(len(blank_pages), 1)

    def _docx_media(self, payload: bytes) -> list[str]:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            return [
                name
                for name in archive.namelist()
                if name.startswith("word/media/")
            ]

    def test_finished_edition_reproduces_the_cover_photograph(self) -> None:
        """"What is in the hard copy book should be what you give me in the
        PDF" (owner, 2026-10-01): the cover is its photograph, across the
        whole page, and the title is not typeset over it. Body pages stay
        typeset, with no photograph behind them."""
        import pymupdf

        self._build_book_with_covers_and_blank()
        draft = build_book_draft(self.store)
        resolver = lambda page_id: self.store.raw_path(page_id)  # noqa: E731

        payload = complete_book_docx_bytes(draft, image_path_for=resolver)
        # One picture per cover — front and back — and nothing else.
        self.assertEqual(len(self._docx_media(payload)), 2)

        pdf = pymupdf.open(
            stream=complete_book_pdf_bytes(draft, image_path_for=resolver),
            filetype="pdf",
        )
        try:
            self.assertEqual(len(pdf[0].get_images()), 1)
            self.assertEqual(len(pdf[-1].get_images()), 1)
            self.assertTrue(all(not page.get_images() for page in list(pdf)[1:-1]))
            self.assertNotIn("AKAN MMEBUSƐM", pdf[0].get_text())
            # Edge to edge: the picture spans the page, not the text block.
            image_rect = pdf[0].get_image_rects(pdf[0].get_images()[0][0])[0]
            self.assertGreater(image_rect.height, 0.95 * pdf[0].rect.height)
            # The title page behind the cover is still a text page.
            self.assertIn("AKAN MMEBUSƐM", pdf[1].get_text())
        finally:
            pdf.close()

    def test_the_cover_can_be_reproduced_in_black_and_white(self) -> None:
        """"If you can make a black-and-white version of the cover of the
        book, do that" (owner, 2026-10-01). The greyscale cover is a real
        single-channel image, so the PDF says DeviceGray of it; the colour
        one stays DeviceRGB."""
        import pymupdf

        self._build_book_with_covers_and_blank()
        draft = build_book_draft(self.store)
        resolver = lambda page_id: self.store.raw_path(page_id)  # noqa: E731

        for cover, colourspace in (("colour", "DeviceRGB"), ("greyscale", "DeviceGray")):
            with self.subTest(cover=cover):
                pdf = pymupdf.open(
                    stream=complete_book_pdf_bytes(
                        draft, image_path_for=resolver, cover=cover
                    ),
                    filetype="pdf",
                )
                try:
                    self.assertEqual(pdf[0].get_images()[0][5], colourspace)
                finally:
                    pdf.close()
                payload = complete_book_docx_bytes(
                    draft, image_path_for=resolver, cover=cover
                )
                self.assertEqual(len(self._docx_media(payload)), 2)

        with self.assertRaises(ValueError):
            complete_book_pdf_bytes(draft, image_path_for=resolver, cover="sepia")
        with self.assertRaises(ValueError):
            complete_book_docx_bytes(draft, image_path_for=resolver, cover="sepia")

    def test_finished_edition_typesets_the_cover_without_a_photograph(
        self,
    ) -> None:
        """No photograph to hand — the studio's store has none, or the
        fetch failed — and the cover's words are typeset so the first page
        is never a blank."""
        self._build_book_with_covers_and_blank()
        draft = build_book_draft(self.store)
        payload = complete_book_docx_bytes(draft, image_path_for=None)
        self.assertEqual(self._docx_media(payload), [])
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            body = archive.read("word/document.xml").decode("utf-8")
        self.assertIn("AKAN MMEBUSƐM", body)

        import pymupdf

        pdf = pymupdf.open(
            stream=complete_book_pdf_bytes(draft, image_path_for=None),
            filetype="pdf",
        )
        try:
            self.assertTrue(all(not page.get_images() for page in pdf))
            # The typeset stand-in cover sets the title the way a title
            # page would, not in the cover's shouting capitals (EL-144);
            # the book's own title page inside keeps its capitals.
            self.assertIn("Akan Mmebusɛm", pdf[0].get_text())
        finally:
            pdf.close()

    def test_unnumbered_leaves_print_no_folio(self) -> None:
        """A printed book numbers neither its covers nor its title page
        nor its blank leaves, whatever the sequence counts them as."""
        self._build_book_with_covers_and_blank()
        draft = build_book_draft(self.store)
        entries = draft.entries
        self.assertTrue(entries[0].is_cover)
        self.assertTrue(entries[1].is_title_page)
        self.assertTrue(entries[2].is_blank)
        self.assertEqual(entries[2].display_number, "1")  # counted…
        for entry in (entries[0], entries[1], entries[2], entries[4]):
            self.assertEqual(entry.printed_label, "")  # …but not printed
        self.assertEqual(entries[3].printed_label, "2")

    def test_a_back_cover_with_a_few_words_on_artwork_is_a_cover(self) -> None:
        """The a1159938 sourcebook's back cover carried 24 readable words,
        so the zero-words rule typeset it as a text page numbered "739?".
        A few words sitting on what is otherwise picture make a back cover;
        a sheet whose words fill it is a text page, and a reading with no
        boxes to measure keeps the old, conservative rule."""
        def last_sheet(blocks: list) -> None:
            pages = [self._add_page(f"BC_{i:03d}.png", i + 60) for i in (1, 2, 3)]
            self._save_reading(pages[0], [])
            self._save_reading(
                pages[1],
                [_page_number("n", 0, 7), _paragraph("p", 1, "The body of the book.")],
            )
            self._save_reading(pages[2], blocks)

        blurb = "A sourcebook of the constitutional law of Ghana, second edition."
        with self.subTest("few words on artwork"):
            last_sheet([_boxed_paragraph("b", 0, blurb, _box(0.2, 0.8, 0.6, 0.05))])
            last = build_book_draft(self.store).entries[-1]
            self.assertTrue(last.is_cover)
            self.assertEqual(last.cover_side, "back")
            self.assertEqual(last.printed_label, "")

        self.tearDown(); self.setUp()
        with self.subTest("few words filling the sheet"):
            last_sheet([_boxed_paragraph("b", 0, blurb, _box(0.1, 0.1, 0.8, 0.8))])
            last = build_book_draft(self.store).entries[-1]
            self.assertFalse(last.is_cover)

        self.tearDown(); self.setUp()
        with self.subTest("few words, no boxes"):
            last_sheet([_paragraph("b", 0, blurb)])
            last = build_book_draft(self.store).entries[-1]
            self.assertFalse(last.is_cover)

    def test_manual_kind_overrides_beat_recognition(self) -> None:
        pages = self._build_sample_book()
        settings = load_book_settings(self.store, self.batch["id"])
        settings["kinds"] = {
            pages[0]["id"]: KIND_FRONT_COVER,
            pages[3]["id"]: KIND_BLANK,
        }
        save_book_settings(self.store, self.batch["id"], settings)
        draft = build_book_draft(self.store)
        by_id = {entry.page_id: entry for entry in draft.entries}
        self.assertTrue(by_id[pages[0]["id"]].is_cover)
        self.assertFalse(by_id[pages[0]["id"]].is_title_page)
        self.assertTrue(by_id[pages[3]["id"]].is_blank)

    def test_photographed_contents_can_be_kept_word_for_word(self) -> None:
        self._build_sample_book()
        settings = load_book_settings(self.store, self.batch["id"])
        settings["regenerate_toc"] = False
        save_book_settings(self.store, self.batch["id"], settings)
        draft = build_book_draft(self.store)
        self.assertFalse(draft.regenerate_toc)
        plan = build_render_plan(draft)
        self.assertNotIn(
            RENDER_GENERATED_TOC, [page.kind for page in plan]
        )
        payload = complete_book_docx_bytes(draft)
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            body = archive.read("word/document.xml").decode("utf-8")
        # The photographed contents line survives exactly as read.
        self.assertIn("The First Journey ....... 1", body)


class PublicationMatterTests(_BookProjectMixin):
    def _build_publication_opening(self) -> list[dict]:
        pages = [
            self._add_page(f"opening-{index}.png", 110 + index)
            for index in range(4)
        ]
        self._save_reading(
            pages[0],
            [_header("cover", 0, "THE CONSTITUTIONAL READER", "title")],
        )
        self._save_reading(
            pages[1],
            [
                _header("title", 0, "THE CONSTITUTIONAL READER", "title"),
                _header("edition", 1, "Second Edition", "title"),
                _header("credit", 2, "Edited by Ama Mensah", "title"),
                _header("imprint", 3, "BLACK MASK LTD, 2009", "title"),
            ],
        )
        self._save_reading(
            pages[2],
            [
                _paragraph("copyright", 0, "Copyright © Ama Mensah 2009"),
                _paragraph("rights", 1, "All rights reserved."),
                _paragraph("isbn", 2, "ISBN 978-0-00-000000-0"),
                _paragraph("printer", 3, "Printed by Black Mask Limited"),
            ],
        )
        self._save_reading(
            pages[3],
            [
                _header("chapter", 0, "Chapter One", "chapter"),
                _page_number("folio", 1, 1),
                _paragraph(
                    "opening",
                    2,
                    "The first chapter opens with ordinary readable prose.",
                ),
            ],
        )
        return pages

    def test_copyright_leaf_has_no_folio_or_running_head(self) -> None:
        self._build_publication_opening()
        draft = build_book_draft(self.store)
        copyright_page = draft.entries[2]

        self.assertTrue(copyright_page.is_copyright_page)
        self.assertEqual(copyright_page.section, FRONT_MATTER)
        self.assertEqual(copyright_page.display_number, "")
        self.assertEqual(copyright_page.printed_label, "")
        self.assertEqual(copyright_page.number_source, NUMBER_NONE)
        self.assertNotIn(copyright_page, draft.body_entries)

        plan = build_render_plan(draft)
        furniture = _furniture_plan(draft, plan)
        copyright_furniture = next(
            spec
            for page, spec in zip(plan, furniture)
            if page.entry is copyright_page
        )
        self.assertEqual(copyright_furniture.mode, _MODE_DISPLAY)

    def test_title_page_metadata_is_quieter_than_the_title_in_word(self) -> None:
        from docx import Document

        self._build_publication_opening()
        draft = build_book_draft(self.store)
        payload = complete_book_docx_bytes(
            draft, image_path_for=lambda page_id: self.store.raw_path(page_id)
        )
        document = Document(io.BytesIO(payload))
        by_text = {
            paragraph.text: paragraph
            for paragraph in document.paragraphs
            if paragraph.text
        }

        title_size = by_text["THE CONSTITUTIONAL READER"].runs[0].font.size.pt
        edition_size = by_text["Second Edition"].runs[0].font.size.pt
        imprint_size = by_text["BLACK MASK LTD, 2009"].runs[0].font.size.pt
        self.assertGreater(title_size, edition_size)
        self.assertGreater(edition_size, imprint_size)

    def test_pdf_outline_contains_chapters_not_title_page_metadata(self) -> None:
        import pymupdf

        self._build_publication_opening()
        draft = build_book_draft(self.store)
        payload = complete_book_pdf_bytes(
            draft, image_path_for=lambda page_id: self.store.raw_path(page_id)
        )
        document = pymupdf.open(stream=payload, filetype="pdf")
        outline = [item[1] for item in document.get_toc()]

        self.assertIn("Chapter One", outline)
        self.assertNotIn("Second Edition", outline)
        self.assertNotIn("BLACK MASK LTD, 2009", outline)

    def test_a_reviewer_can_mark_a_publication_page_manually(self) -> None:
        page = self._add_page("edition-notice.png", 125)
        self._save_reading(
            page, [_paragraph("edition-text", 0, "A quiet edition notice.")]
        )
        settings = load_book_settings(self.store, self.batch["id"])
        settings["kinds"] = {page["id"]: KIND_COPYRIGHT}
        save_book_settings(self.store, self.batch["id"], settings)

        entry = build_book_draft(self.store).entries[0]

        self.assertTrue(entry.is_copyright_page)
        self.assertEqual(entry.display_number, "")


class FacsimilePageTests(_BookProjectMixin):
    """The finished page looks like its photograph: same page, same space,
    same size, same emphasis, nothing invented."""

    LONG = (
        "Three times in the history of our national constitution the "
        "changes to be introduced were subjected to a referendum. The third "
        "of these, the 1992 Constitution, is still in force. Apart from the "
        "1925 Constitution which lasted some 25 years, the 1992 Constitution "
        "is the second longest in time. It has guided our nation for 16 "
        "years. Not surprisingly, therefore, it has given rise to some "
        "important cases. Among these may be mentioned the New Patriotic "
        "Party v. Ghana Broadcasting Corporation; the National Media "
        "Commission v. The Attorney-General; J.H. Mensah v. The "
        "Attorney-General and the New Patriotic Party v. the "
        "Inspector-General of Police."
    )
    SHORT = (
        "As with the first edition, our hope is that this Second Edition of "
        "the SOURCEBOOK will make it possible for us to have an informed "
        "national conversation about our republic and her governance issues."
    )
    NOTE = (
        "The First Edition of the SOURCEBOOK was the work of Professors "
        "S.O. Gyandoh Jr. and John Griffiths. The present edition was "
        "largely edited by Professor Kofi Kumado who from now onwards will "
        "have the sole responsibility for editing subsequent issues."
    )

    def _photographed_page(self, page: dict, *, folio: str = "vii") -> None:
        """Page vii of the sourcebook, as the reader saw it."""
        self._save_reading(
            page,
            [
                _boxed_paragraph(
                    "p1", 0, self.LONG, _box(0.106, 0.27, 0.743, 0.16),
                    emphasis=[
                        EmphasisSpan(
                            text="New Patriotic Party v. Ghana Broadcasting Corporation",
                            style="italic",
                        )
                    ],
                ),
                _boxed_paragraph(
                    "p2", 1, self.SHORT, _box(0.106, 0.574, 0.742, 0.053)
                ),
                _boxed_special(
                    "s1", 2, "K.K.\nS.O.G. Jr.", _box(0.742, 0.652, 0.106, 0.037),
                    emphasis=[
                        EmphasisSpan(text="K.K.", style="bold_italic"),
                        EmphasisSpan(text="S.O.G. Jr.", style="bold_italic"),
                    ],
                ),
                _boxed_special(
                    "s2", 3, "NOTE FROM THE EDITORS", _box(0.336, 0.747, 0.282, 0.018),
                    emphasis=[EmphasisSpan(text="NOTE FROM THE EDITORS", style="bold")],
                ),
                _boxed_paragraph(
                    "p3", 4, self.NOTE, _box(0.106, 0.789, 0.744, 0.056)
                ),
                LayoutBlock(
                    id="n1",
                    kind="page_number",
                    order=5,
                    text=folio,
                    role="printed_page_number",
                    style="position:bottom_center",
                ),
            ],
        )

    def _spans(self, pdf_page) -> list[dict]:
        spans = []
        for block in pdf_page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    if span["text"].strip():
                        spans.append(span)
        return spans

    def _build(self):
        import pymupdf

        pages = [self._add_page(f"IMG_{i:03d}.png", i) for i in (1, 2)]
        self._photographed_page(pages[0])
        self._save_reading(
            pages[1],
            [
                _boxed_paragraph("q1", 0, self.LONG, _box(0.106, 0.27, 0.743, 0.16)),
                LayoutBlock(
                    id="n2", kind="page_number", order=1, text="viii",
                    role="printed_page_number", style="position:top_right",
                ),
            ],
        )
        draft = build_book_draft(self.store)
        pdf = pymupdf.open(stream=complete_book_pdf_bytes(draft), filetype="pdf")
        self.addCleanup(pdf.close)
        return draft, pdf

    def _page_with(self, pdf, text: str):
        return next(page for page in pdf if text in page.get_text())

    def test_one_photographed_page_is_one_output_page(self) -> None:
        draft, pdf = self._build()
        # A generated title page and its verso open the book; then one
        # output page per photographed page, and no continuation pages.
        self.assertEqual(pdf.page_count, len(build_render_plan(draft)))
        first = self._page_with(pdf, "NOTE FROM THE EDITORS").get_text()
        self.assertIn("Three times in the history", first)
        self.assertIn("sole responsibility", first)
        self.assertIn("vii", first)

    def test_emphasis_alignment_and_folio_follow_the_photograph(self) -> None:
        draft, pdf = self._build()
        page = self._page_with(pdf, "NOTE FROM THE EDITORS")
        spans = self._spans(page)
        width = page.rect.width
        # The italic case name is set in an italic face.
        italic = [s for s in spans if "Broadcasting" in s["text"]]
        self.assertTrue(italic)
        self.assertTrue(all(s["flags"] & 2 for s in italic), italic[0]["font"])
        # The signature is right-aligned and bold italic.
        signature = next(s for s in spans if s["text"].strip() == "S.O.G. Jr.")
        self.assertGreater(signature["bbox"][2], 0.75 * width)
        self.assertTrue(signature["flags"] & 2 and signature["flags"] & 16, signature["font"])
        # The note heading is centred on the text block — which sits where
        # the photograph's does, not necessarily mid-page — and bold, not
        # indented italic.
        body = [s for s in spans if "referendum" in s["text"] or "Constitution" in s["text"]]
        block_left = min(s["bbox"][0] for s in body)
        block_right = max(s["bbox"][2] for s in body)
        note = next(s for s in spans if s["text"].strip() == "NOTE FROM THE EDITORS")
        centre = (note["bbox"][0] + note["bbox"][2]) / 2
        self.assertAlmostEqual(centre, (block_left + block_right) / 2, delta=8)
        self.assertTrue(note["flags"] & 16, note["font"])
        self.assertFalse(note["flags"] & 2)
        # The printed folio, as printed, where printed — and nothing else at
        # the head of the page: no running head composed from the title.
        folio = next(s for s in spans if s["text"].strip() == "vii")
        self.assertGreater(folio["bbox"][1], 0.9 * page.rect.height)
        top_texts = [s["text"] for s in spans if s["bbox"][1] < 0.1 * page.rect.height]
        self.assertEqual(top_texts, [])
        # The second photographed page prints its folio at the top right.
        spans2 = self._spans(self._page_with(pdf, "viii"))
        folio2 = next(s for s in spans2 if s["text"].strip() == "viii")
        first_line = min(s["bbox"][1] for s in spans2 if "referendum" in s["text"] or "Constitution" in s["text"])
        self.assertLess(folio2["bbox"][3], first_line)
        self.assertGreater(folio2["bbox"][2], 0.7 * width)

    def test_the_word_edition_keeps_the_same_settings(self) -> None:
        pages = [self._add_page("IMG_001.png", 1)]
        self._photographed_page(pages[0])
        draft = build_book_draft(self.store)
        with zipfile.ZipFile(io.BytesIO(complete_book_docx_bytes(draft))) as archive:
            body = archive.read("word/document.xml").decode("utf-8")
            footers = "".join(
                archive.read(name).decode("utf-8")
                for name in archive.namelist()
                if name.startswith("word/footer")
            )
            headers = "".join(
                archive.read(name).decode("utf-8")
                for name in archive.namelist()
                if name.startswith("word/header")
            )
        self.assertIn("<w:t>vii</w:t>", footers)
        # No running head composed from the title.
        self.assertNotIn("AKAN", headers)
        # The signature paragraph is right-aligned and its runs bold italic.
        signature_at = body.index("S.O.G. Jr.")
        paragraph_start = body.rfind("<w:p>", 0, signature_at)
        paragraph_start = max(paragraph_start, body.rfind("<w:p ", 0, signature_at))
        paragraph = body[paragraph_start:signature_at]
        self.assertIn('w:jc w:val="right"', paragraph)
        self.assertIn("<w:b/>", paragraph)
        self.assertIn("<w:i/>", paragraph)
        # The italic case name sits in a run of its own, italic.
        case_at = body.index("New Patriotic Party v. Ghana Broadcasting Corporation")
        run_start = body.rfind("<w:r>", 0, case_at)
        self.assertIn("<w:i/>", body[run_start:case_at])

    def test_a_reading_without_boxes_still_sets_a_page(self) -> None:
        self._build_sample_book()
        draft = build_book_draft(self.store)
        payload = complete_book_pdf_bytes(draft)
        self.assertTrue(payload.startswith(b"%PDF"))

    # -- A footnote's emphasis, and a heading the reader set plain -------
    #
    # Emphasis proof on a synthetic page (2026-10-01): prompt v7 returned
    # spans for every block and the body kept them in both editions, but
    # a footnote's italic case name printed roman, and a section heading
    # the reader reported centred and plain was set bold by convention.

    FOOTNOTE = "See Rattray, Ashanti Law and Constitution, p. 214, on the point."
    FOOTNOTE_ITALIC = "Ashanti Law and Constitution"

    def _noted_page(self, page: dict, note: str, spans: list[EmphasisSpan]) -> None:
        """A photographed page whose body calls one footnote."""
        self._save_reading(
            page,
            [
                LayoutBlock(
                    id="h1",
                    kind="page_header",
                    order=0,
                    text="Judgment delivered on 14 March 1962",
                    role="section",
                    style="center",
                    alignment="center",
                    bounding_box=_box(0.294, 0.174, 0.391, 0.018),
                    emphasis=[],
                ),
                _boxed_paragraph(
                    "p1", 1, self.LONG + "¹", _box(0.106, 0.27, 0.743, 0.16),
                    alignment="justify",
                    emphasis=[
                        EmphasisSpan(
                            text="New Patriotic Party v. Ghana Broadcasting Corporation",
                            style="italic",
                        )
                    ],
                ),
                LayoutBlock(
                    id="f1",
                    kind="footnote",
                    order=2,
                    text=note,
                    label="¹",
                    bounding_box=_box(0.106, 0.86, 0.744, 0.03),
                    emphasis=spans,
                ),
                LayoutBlock(
                    id="n1", kind="page_number", order=3, text="vii",
                    role="printed_page_number", style="position:bottom_center",
                ),
            ],
        )

    def _pdf_of(self, draft):
        import pymupdf

        pdf = pymupdf.open(stream=complete_book_pdf_bytes(draft), filetype="pdf")
        self.addCleanup(pdf.close)
        return pdf

    def _word_footnotes(self, draft) -> str:
        with zipfile.ZipFile(io.BytesIO(complete_book_docx_bytes(draft))) as archive:
            return archive.read("word/footnotes.xml").decode("utf-8")

    def _run_before(self, xml: str, phrase: str) -> str:
        at = xml.index(phrase)
        return xml[xml.rfind("<w:r>", 0, at) : at]

    def test_a_footnotes_italic_reaches_both_editions(self) -> None:
        page = self._add_page("IMG_001.png", 1)
        self._noted_page(
            page, self.FOOTNOTE, [EmphasisSpan(text=self.FOOTNOTE_ITALIC, style="italic")]
        )
        draft = build_book_draft(self.store)
        entry = next(e for e in draft.entries if e.footnotes)
        # The draft carries the spans beside the note, one list per note.
        self.assertEqual(entry.footnotes, [f"¹ {self.FOOTNOTE}"])
        self.assertEqual(
            [[span.text for span in spans] for spans in entry.footnote_emphasis],
            [[self.FOOTNOTE_ITALIC]],
        )
        # PDF: the phrase is set in the italic face, the rest of the note is not.
        spans = self._spans(self._page_with(self._pdf_of(draft), "Rattray"))
        italic = [s for s in spans if "Ashanti" in s["text"]]
        self.assertTrue(italic)
        for span in italic:
            self.assertTrue(span["flags"] & 2, span["font"])
            self.assertTrue(span["font"].endswith("Italic"), span["font"])
        roman = next(s for s in spans if "Rattray" in s["text"])
        self.assertFalse(roman["flags"] & 2, roman["font"])
        # Word: the phrase is a run of its own carrying <w:i/>; its
        # neighbours are plain, and the note's words all survive.
        notes = self._word_footnotes(draft)
        self.assertIn("<w:i/>", self._run_before(notes, self.FOOTNOTE_ITALIC))
        self.assertNotIn("<w:i/>", self._run_before(notes, "See Rattray"))
        self.assertIn(" See Rattray, ", notes)
        self.assertIn(", p. 214, on the point.", notes)

    def test_a_gap_in_a_footnote_leaves_its_italic_in_place(self) -> None:
        note = "See ⟦unclear⟧ Rattray, Ashanti Law and Constitution, p. 214."
        page = self._add_page("IMG_001.png", 1)
        self._noted_page(
            page,
            note,
            [
                # A span whose fragment holds the marker, and one after it.
                EmphasisSpan(text="⟦unclear⟧ Rattray", style="bold"),
                EmphasisSpan(text=self.FOOTNOTE_ITALIC, style="italic"),
            ],
        )
        draft = build_book_draft(self.store)
        entry = next(e for e in draft.entries if e.footnotes)
        self.assertEqual(entry.footnotes, ["¹ See [...] Rattray, Ashanti Law and Constitution, p. 214."])
        self.assertEqual(entry.unreadable_spans, 1)
        # The marked fragment follows the text; the later span is untouched.
        self.assertEqual(
            [span.text for span in entry.footnote_emphasis[0]],
            ["[...] Rattray", self.FOOTNOTE_ITALIC],
        )
        spans = self._spans(self._page_with(self._pdf_of(draft), "Rattray"))
        italic = [s for s in spans if "Ashanti" in s["text"]]
        self.assertTrue(italic)
        self.assertTrue(all(s["flags"] & 2 for s in italic), italic[0]["font"])
        gap = next(s for s in spans if "[...]" in s["text"])
        self.assertTrue(gap["flags"] & 16, gap["font"])
        notes = self._word_footnotes(draft)
        self.assertIn("[...] Rattray", notes)
        self.assertNotIn("⟦", notes)
        self.assertIn("<w:i/>", self._run_before(notes, self.FOOTNOTE_ITALIC))

    def test_a_heading_the_reader_set_plain_is_not_bolded(self) -> None:
        page = self._add_page("IMG_001.png", 1)
        self._noted_page(page, self.FOOTNOTE, [])
        draft = build_book_draft(self.store)
        spans = self._spans(self._page_with(self._pdf_of(draft), "Rattray"))
        heading = [s for s in spans if "14 March 1962" in s["text"]]
        self.assertTrue(heading)
        for span in heading:
            self.assertFalse(span["flags"] & 16, span["font"])
            self.assertFalse(span["flags"] & 2, span["font"])


class BookSettingsTests(_BookProjectMixin):
    def test_settings_round_trip_and_ignore_damage(self) -> None:
        settings = load_book_settings(self.store, self.batch["id"])
        settings["title"] = "Saved Title"
        settings["excluded"] = ["page-x"]
        save_book_settings(self.store, self.batch["id"], settings)
        reloaded = load_book_settings(self.store, self.batch["id"])
        self.assertEqual(reloaded["title"], "Saved Title")
        self.assertEqual(reloaded["excluded"], ["page-x"])

        # A damaged settings file must never break the draft.
        from mdcs.complete_book import settings_path

        settings_path(self.store, self.batch["id"]).write_text(
            "{broken", encoding="utf-8"
        )
        self.assertEqual(
            load_book_settings(self.store, self.batch["id"])["title"], ""
        )


#: Dot-leader lines whose numbers climb, the way a contents list does.
_FORWARD_LINES = (
    "Introduction ....... 1\n"
    "The Courts ....... 9\n"
    "The Judges ....... 23\n"
    "Appeals ....... 48"
)
#: Dot-leader lines in alphabetical order, the way an index of cases is
#: set: the page numbers jump about.
_INDEX_LINES = (
    "Aluwah and Others v. Bartlett ....... 129\n"
    "Ackah v. Pergah ....... 301\n"
    "Adjei v. Ripley ....... 77\n"
    "Amoako v. Asante ....... 212\n"
    "Anane v. Donkor ....... 45"
)


class ContentsHeuristicTests(unittest.TestCase):
    """What may and may not be taken for the book's own contents page.

    UAT 2026-10-01, cloud book a1159938 (a Ghanaian law sourcebook): four
    index-of-cases leaves were taken for contents pages and replaced by the
    generated Contents. A wrong guess here deletes a photographed page, so
    the heuristic errs towards keeping.
    """

    def _page(self, heading: str, lines: str) -> list[PageItem]:
        return [PageItem(SECTION, heading), PageItem(PARAGRAPH, lines)]

    def test_pages_headed_as_an_index_or_table_are_never_the_contents(
        self,
    ) -> None:
        for heading in (
            "Index",
            "ALPHABETICAL INDEX OF CASES REPORTED",
            "Alphabetical Index",
            "Table of Cases",
            "TABLE OF STATUTES",
            "Bibliography",
            "Glossary",
            "List of Abbreviations",
        ):
            self.assertFalse(
                _looks_like_toc(self._page(heading, _FORWARD_LINES)), heading
            )
            # Read as a plain first line rather than a heading, it still
            # says what the page is.
            self.assertFalse(
                _looks_like_toc(
                    [PageItem(PARAGRAPH, f"{heading}\n{_FORWARD_LINES}")]
                ),
                heading,
            )

    def test_a_contents_heading_qualifies_wherever_the_page_sits(self) -> None:
        for heading in ("Contents", "CONTENTS", "Table of Contents"):
            self.assertTrue(
                _looks_like_toc(
                    self._page(heading, "Introduction ....... 1"),
                    before_body=False,
                ),
                heading,
            )

    def test_dot_leaders_alone_qualify_only_before_the_body_and_in_order(
        self,
    ) -> None:
        forward = [PageItem(PARAGRAPH, _FORWARD_LINES)]
        self.assertTrue(_looks_like_toc(forward, before_body=True))
        # The same shape inside the body is a list, a table, a schedule —
        # anything but the contents.
        self.assertFalse(_looks_like_toc(forward, before_body=False))
        # Alphabetical order with jumping numbers is an index, kept.
        self.assertFalse(
            _looks_like_toc([PageItem(PARAGRAPH, _INDEX_LINES)], before_body=True)
        )


class SourcebookIntegrityTests(_BookProjectMixin):
    """The two integrity defects of UAT 2026-10-01 on cloud book a1159938.

    A 747-page Ghanaian law sourcebook: its "Alphabetical Index of Cases
    Reported" leaves were deleted as contents pages, and on page 129 the
    "v" of "ALUWAH and Others v BARTLETT (DISTRICT COMMISSIONER) and F. G.
    CROWTHER" was printed as the folio and dropped from the case name.
    """

    _ALUWAH = "ALUWAH and Others"
    _BARTLETT = "BARTLETT (DISTRICT COMMISSIONER) and F. G. CROWTHER"

    def _build_sourcebook(self) -> list[dict]:
        pages = [
            self._add_page(f"IMG_{index:03d}.png", index)
            for index in range(1, 8)
        ]
        self._save_reading(
            pages[0],
            [
                _header("t", 0, "GHANA LAW REPORTS", "title"),
                _paragraph("ta", 1, "Selected cases"),
            ],
        )
        # The book's own contents, folio v.
        self._save_reading(
            pages[1],
            [
                _header("ch", 0, "Contents", "section"),
                _paragraph(
                    "cl",
                    1,
                    "Alphabetical index of cases reported ....... vi\n"
                    "Abbey v. Ollenu ....... 128\n"
                    "Aluwah v. Bartlett ....... 129",
                ),
                _roman_page_number("cn", 2, "v"),
            ],
        )
        # The index of cases, headed, folio vi — set with dot leaders like
        # a contents page, and alphabetical.
        self._save_reading(
            pages[2],
            [
                _header("ih", 0, "ALPHABETICAL INDEX OF CASES REPORTED", "section"),
                _paragraph("il", 1, _INDEX_LINES),
                _roman_page_number("in", 2, "vi"),
            ],
        )
        # The index running on without its heading, folio vii.
        self._save_reading(
            pages[3],
            [
                _paragraph(
                    "jl",
                    0,
                    "Bartlett v. Aluwah ....... 129\n"
                    "Boateng v. Mensah ....... 12\n"
                    "Brown v. Kwame ....... 410\n"
                    "Buor v. Addo ....... 88",
                ),
                _roman_page_number("jn", 1, "vii"),
            ],
        )
        self._save_reading(
            pages[4],
            [
                _header("h4", 0, "ABBEY v. OLLENU", "title"),
                _page_number("n4", 1, 128),
                _paragraph(
                    "p4", 2, "The appellant was convicted and sentenced."
                ),
            ],
        )
        # Page 129 as photographed: the "v" between the parties, which the
        # reader filed as the printed page number.
        self._save_reading(
            pages[5],
            [
                _header("h5a", 0, self._ALUWAH, "title"),
                _roman_page_number("n5", 1, "v"),
                _header("h5b", 2, self._BARTLETT, "title"),
                _paragraph(
                    "p5", 3, "Appeal from the judgment of the Divisional Court."
                ),
            ],
        )
        self._save_reading(
            pages[6],
            [
                _header("h6", 0, "ACKAH v. PERGAH", "title"),
                _page_number("n6", 1, 130),
                _paragraph("p6", 2, "The plaintiff claimed damages."),
            ],
        )
        return pages

    def test_the_index_of_cases_is_kept_and_only_the_contents_is_rebuilt(
        self,
    ) -> None:
        pages = self._build_sourcebook()
        settings = load_book_settings(self.store, self.batch["id"])
        settings["regenerate_toc"] = True
        save_book_settings(self.store, self.batch["id"], settings)
        draft = build_book_draft(self.store)
        entries = draft.entries

        contents, index, index_more = entries[1], entries[2], entries[3]
        self.assertTrue(contents.is_toc_page)
        self.assertEqual(contents.section, TOC_PAGE)
        self.assertFalse(index.is_toc_page)
        self.assertFalse(index_more.is_toc_page)
        self.assertNotEqual(index.section, TOC_PAGE)

        # The index text is all there, heading and entries alike.
        self.assertIn("ALPHABETICAL INDEX OF CASES REPORTED", index.plain_text)
        self.assertIn("Ackah v. Pergah ....... 301", index.plain_text)
        self.assertIn("Boateng v. Mensah ....... 12", index_more.plain_text)

        # And it is printed: the index leaves are pages of the finished
        # book, while the contents is rebuilt once in its own place.
        plan = build_render_plan(draft)
        kinds = [page.kind for page in plan]
        self.assertEqual(kinds.count(RENDER_GENERATED_TOC), 1)
        printed_ids = [
            page.entry.page_id for page in plan if page.kind == RENDER_PAGE
        ]
        self.assertIn(pages[2]["id"], printed_ids)
        self.assertIn(pages[3]["id"], printed_ids)
        self.assertNotIn(pages[1]["id"], printed_ids)

    def test_the_notice_names_each_replaced_contents_page(self) -> None:
        self._build_sourcebook()
        settings = load_book_settings(self.store, self.batch["id"])
        settings["regenerate_toc"] = True
        save_book_settings(self.store, self.batch["id"], settings)
        draft = build_book_draft(self.store)
        notice = next(
            note for note in draft.notices if "table of contents" in note
        )
        self.assertIn("1 photographed contents page(s)", notice)
        # Photograph, folio and first line — enough to tell a contents
        # page from an index without opening either.
        self.assertIn("IMG_002.png, page v: “Contents”", notice)
        self.assertNotIn("IMG_003.png", notice)
        self.assertIn("Ordinary page", notice)

    def test_the_versus_of_a_case_name_is_not_the_folio(self) -> None:
        self._build_sourcebook()
        draft = build_book_draft(self.store)
        aluwah = draft.entries[5]

        # Numbered from 128 and 130, honestly marked as an estimate.
        self.assertIsNone(aluwah.printed_number)
        self.assertEqual(aluwah.number_source, NUMBER_ESTIMATED)
        self.assertEqual(aluwah.display_number, "129")
        self.assertEqual(aluwah.folio_label, "129?")
        self.assertEqual(aluwah.section, BODY)

        # The "v" is back in the heading, where the photograph has it.
        texts = [item.text for item in aluwah.items]
        self.assertEqual(texts[:3], [self._ALUWAH, "v", self._BARTLETT])
        versus = aluwah.items[1]
        self.assertEqual(versus.kind, PARAGRAPH)
        self.assertEqual(versus.alignment, "center")
        # It is not a chapter of the book.
        self.assertNotIn("v", [entry.title for entry in draft.toc])
        self.assertTrue(
            any("case name" in warning for warning in aluwah.warnings),
            aluwah.warnings,
        )
        # Nor does a phantom page v upset the book's own sequences.
        self.assertFalse([n for n in draft.notices if "may be missing" in n])
        self.assertFalse(
            [n for n in draft.notices if "do not always increase" in n]
        )

    def test_a_real_page_v_with_two_headings_keeps_its_folio(self) -> None:
        """Front matter: PREFACE / TO THE FIRST EDITION on page v stays v."""
        pages = [
            self._add_page(f"IMG_{index:03d}.png", index)
            for index in range(1, 6)
        ]
        body = "The elders gathered beneath the silk cotton tree."
        self._save_reading(pages[0], [_header("t", 0, "AKAN MMEBUSƐM", "title")])
        self._save_reading(
            pages[1],
            [_paragraph("p1", 0, body), _roman_page_number("n1", 1, "iv")],
        )
        self._save_reading(
            pages[2],
            [
                _header("h2a", 0, "PREFACE", "title"),
                _header("h2b", 1, "TO THE FIRST EDITION", "section"),
                _paragraph("p2", 2, body),
                _roman_page_number("n2", 3, "v"),
            ],
        )
        self._save_reading(
            pages[3],
            [_paragraph("p3", 0, body), _roman_page_number("n3", 1, "vi")],
        )
        self._save_reading(
            pages[4],
            [_paragraph("p4", 0, body), _page_number("n4", 1, 1)],
        )
        draft = build_book_draft(self.store)
        preface = draft.entries[2]
        self.assertEqual(preface.display_number, "v")
        self.assertEqual(preface.number_source, NUMBER_PRINTED)
        self.assertEqual(preface.section, FRONT_MATTER)
        self.assertNotIn("v", [item.text for item in preface.items])


# --------------------------------------------------------------------------
# The book owner's review of the sourcebook, Parts I and II (2026-10-07).
# Every fixture below copies the block structure of a real sheet of cloud
# books a1159938 (Part I) and 2782009f (Part II), with the text shortened.

_RECURRING_HEAD = "A Sourcebook of the Constitutional Law of Ghana"

_TITLE_PAGE_TEXT = (
    "GYANDOH & GRIFFITHS’\nSOURCEBOOK OF THE\nCONSTITUTIONAL LAW OF GHANA"
)
_COPYRIGHT = (
    "Copyright © S. O. Gyandoh Jr. and John Griffiths 1972 & 2010. All "
    "rights reserved. No part of this book may be reproduced or "
    "transmitted in any form or by any means without the permission of "
    "the publishers. Published by Black Mask Limited, Cantonments, Accra."
)
_CHRONOLOGICAL_LINES = (
    "State v Otchere and Others ....................... 739\n"
    "Minister of Local Government v Nii Akrashi II and Others ...... 817\n"
    "Aidoo v Commissioner of Police (No.2) ....................... 841\n"
    "Aidoo v Commissioner of Police (No.3) ....................... 850\n"
    "Akowuah v Commissioner of Police ....................... 857"
)
_CHRONOLOGICAL_MORE = (
    "Awoonor-Williams v. Gbedemah ....................... 1184\n"
    "Cosser v. Avadetsi ....................... 1220\n"
    "Captan v. Minister for Home Affairs ....................... 1223\n"
    "Osman v. Darko ....................... 1244\n"
    "Osman v. Tedam ....................... 1246"
)
_CASE_OPENING = (
    "Five persons were charged with the offence of conspiracy to commit "
    "treason, contrary to section 330 of the Criminal Code, and the trial "
    "proceeded before the Special Criminal Division of the High Court."
)
_CASE_TEXT = (
    "guilty. The prosecution suggested that his plea of guilty was made "
    "in order to secure a lighter sentence, and the court considered the "
    "evidence of every witness with care before it reached a conclusion."
)


def _list(identifier: str, order: int, text: str, label: str | None = None) -> LayoutBlock:
    return LayoutBlock(
        id=identifier,
        kind="special_passage",
        order=order,
        role="list",
        label=label,
        text=text,
    )


class OwnerReviewMixin(_BookProjectMixin):
    """Pages shaped like the sourcebook's, for the 2026-10-07 review."""

    def _sheet(self, name: str, blocks: list[LayoutBlock]) -> dict:
        page = self._add_page(name, len(self.store.pages()) + 1)
        self._save_reading(page, blocks)
        return page

    def _title_page(self, name: str) -> dict:
        # Part II sheets 1 and 2: three title blocks, then the edition.
        return self._sheet(
            name,
            [
                _header("t1", 0, _TITLE_PAGE_TEXT, "title"),
                _header("t2", 1, "Second Edition", "title"),
                _header("t3", 2, "Volume Two (Part II)", "title"),
                _paragraph(
                    "t4",
                    3,
                    "Edited by Kofi Kumado and S. O. Gyandoh Jr. This book "
                    "may be cited as 2 G & G 2 (2d). Black Mask Ltd, 2010",
                ),
            ],
        )

    def _copyright_page(self, name: str) -> dict:
        return self._sheet(name, [_paragraph("c1", 0, _COPYRIGHT)])

    def _chronological_index(self, name: str, *, unclear: bool = False) -> dict:
        # Part II sheet 5: the heading, "Page" as a section, one list.
        lines = _CHRONOLOGICAL_LINES
        if unclear:
            lines = lines.replace("Otchere", "⟦unclear⟧")
        return self._sheet(
            name,
            [
                _header("r", 0, "v", "running_header"),
                _header("h", 1, "Chronological Index of Cases Reported", "title"),
                _header("pg", 2, "Page", "section"),
                _list("l", 3, lines),
                _roman_page_number("n", 4, "v"),
            ],
        )

    def _index_continuation(self, name: str, folio: str) -> dict:
        # Part II sheet 7: no heading, the book's head, dot leaders whose
        # numbers run forward — the shape of a contents page.
        return self._sheet(
            name,
            [
                _header("r", 0, _RECURRING_HEAD, "running_header"),
                _list("l", 1, _CHRONOLOGICAL_MORE),
                _roman_page_number("n", 2, folio),
            ],
        )

    def _case_opening(
        self, name: str, title: str, *, folio: int | None, text: str = _CASE_OPENING
    ) -> dict:
        # Part II sheet 17: title, court, date and bench as headings, and
        # no folio — a case's first page prints none.
        blocks = [
            _header("h1", 0, title, "title"),
            _header("h2", 1, "HIGH COURT (SPECIAL CRIMINAL DIVISION), ACCRA", "section"),
            _header("h3", 2, "9th December, 1963", "section"),
            _header("h4", 3, "KORSAH C.J., VAN LARE AND AKUFO-ADOO JJ.S.C.", "section"),
            _paragraph("p1", 4, text),
            _paragraph("p2", 5, "The evidence against the first accused was that he pleaded"),
        ]
        if folio is not None:
            blocks.append(_page_number("n", 6, folio))
        return self._sheet(name, blocks)

    def _case_page(self, name: str, folio: int, head: str = _RECURRING_HEAD) -> dict:
        return self._sheet(
            name,
            [
                _header("r", 0, head, "running_header"),
                _paragraph("p", 1, _CASE_TEXT),
                _page_number("n", 2, folio),
            ],
        )


class RepeatedPhotographTests(OwnerReviewMixin):
    """EL-131: Part II's sheets 1–22 were eleven pairs of one page shot twice."""

    def _part_two_front(self) -> list[dict]:
        return [
            self._title_page("0000-upload"),
            self._title_page("0001-upload"),
            self._copyright_page("0002-upload"),
            self._copyright_page("0003-upload"),
            self._chronological_index("0004-upload", unclear=True),
            self._chronological_index("0005-upload"),
            self._index_continuation("0006-upload", "vi"),
            self._case_opening("0016-upload", "STATE v. OTCHERE and Others", folio=None),
            self._case_opening("0017-upload", "STATE v. OTCHERE and Others", folio=None),
            self._case_page("0018-upload", 740),
            self._case_page("0019-upload", 741),
        ]

    def test_each_repeat_is_left_out_and_named_once(self) -> None:
        self._part_two_front()
        draft = build_book_draft(self.store)
        left_out = [entry.name for entry in draft.entries if entry.excluded]
        self.assertEqual(
            left_out, ["0001-upload", "0003-upload", "0004-upload", "0017-upload"]
        )
        repeats = [note for note in draft.notices if "photographed twice" in note]
        self.assertEqual(len(repeats), 1)
        self.assertIn("4 sheets were photographed twice", repeats[0])
        self.assertIn("0001-upload repeats 0000-upload", repeats[0])
        # The clearer reading is kept even when it is the second shot.
        self.assertIn("0004-upload repeats 0005-upload", repeats[0])
        self.assertIn("Ordinary page", repeats[0])
        # The sentence names the first few; the notice carries them all,
        # and knows it is something dealt with rather than something to
        # look at.
        self.assertIn("and 1 more", repeats[0])
        self.assertNotIn("0017-upload repeats 0016-upload", repeats[0])
        self.assertEqual(
            Notice.details_of(repeats[0]),
            (
                "0001-upload repeats 0000-upload",
                "0003-upload repeats 0002-upload",
                "0004-upload repeats 0005-upload",
                "0017-upload repeats 0016-upload",
            ),
        )
        self.assertEqual(Notice.tier_of(repeats[0]), NOTICE_HANDLED)

    def test_the_folios_run_as_the_book_prints_them(self) -> None:
        self._part_two_front()
        draft = build_book_draft(self.store)
        labels = [entry.printed_label for entry in draft.included_entries]
        # Title, copyright, v, vi, then the first case's unnumbered
        # opening page is 739 — the body's, not the front matter's "vii".
        self.assertEqual(labels, ["", "", "v", "vi", "739", "740", "741"])
        opening = draft.included_entries[4]
        self.assertEqual(opening.number_source, NUMBER_ESTIMATED)
        self.assertEqual(opening.section, BODY)
        self.assertFalse(
            [note for note in draft.notices if "do not always increase" in note]
        )

    def test_a_reviewer_can_put_a_repeat_back(self) -> None:
        pages = self._part_two_front()
        settings = load_book_settings(self.store, self.batch["id"])
        settings["kinds"] = {pages[3]["id"]: KIND_PAGE}
        save_book_settings(self.store, self.batch["id"], settings)
        draft = build_book_draft(self.store)
        by_id = {entry.page_id: entry for entry in draft.entries}
        self.assertFalse(by_id[pages[3]["id"]].excluded)
        # The other of the pair goes instead, so the page is still once.
        self.assertTrue(by_id[pages[2]["id"]].excluded)

    def test_neighbours_with_different_folios_are_not_repeats(self) -> None:
        self._case_page("0100-upload", 740)
        self._case_page("0101-upload", 741)
        draft = build_book_draft(self.store)
        self.assertFalse([entry for entry in draft.entries if entry.excluded])
        self.assertFalse(
            [note for note in draft.notices if "photographed twice" in note]
        )

    def test_part_one_first_cases_open_on_pages_one_and_two(self) -> None:
        # Part I: index pages vii–x, a blank xii, then ABADIE (1) and
        # QUACOE BUAFOO (2) on unnumbered sheets before printed 3.
        self._title_page("0001-upload")
        self._copyright_page("0002-upload")
        self._sheet(
            "0003-upload",
            [
                _header("h", 0, "Alphabetical Index of Cases Reported", "title"),
                _list("l", 1, "Abadie v Quasie Oyam ......... 1", "A"),
                _roman_page_number("n", 2, "vii"),
            ],
        )
        self._sheet(
            "0007-upload",
            [
                _header("r", 0, _RECURRING_HEAD, "running_header"),
                _roman_page_number("n", 1, "xii"),
            ],
        )
        self._case_opening("0008-upload", "ABADIE v QUASIE OYAM", folio=None)
        self._case_opening(
            "0009-upload",
            "QUACOE BUAFOO OF AMANTIN v ENIMIL",
            folio=None,
            text=(
                "Action for the recovery of the stool of Amantin, which the "
                "plaintiff claims as the rightful successor of his uncle, "
                "against the defendant, who holds the stool and its property."
            ),
        )
        self._case_page("0010-upload", 3)
        draft = build_book_draft(self.store)
        labels = [entry.folio_label for entry in draft.entries]
        self.assertEqual(labels, ["", "", "vii", "xii", "1?", "2?", "3"])


_VOCABULARY = (
    "applicant respondent tribunal detention minister council ordinance "
    "governor habeas corpus warrant liberty statute parliament assembly "
    "judgment appeal evidence witness counsel petition remedy prerogative "
    "certiorari mandamus prohibition jurisdiction authority executive "
    "legislature constitution republic citizen custody prison detainee "
    "affidavit hearing adjournment registrar commissioner inspector police "
    "officer district region chief stool elders customary tradition "
    "succession lineage family property land tenure grant lease covenant "
    "contract damages injunction declaration costs order decree motion "
    "summons notice service process proceedings trial accused prosecution "
    "defence verdict sentence conviction acquittal offence charge count "
    "particulars statement confession inducement promise threat voluntary "
    "admissible inadmissible precedent authority binding persuasive "
    "obiter ratio principle doctrine maxim equity fairness natural justice "
    "bias prejudice interest disqualification audi alteram partem hearing"
).split()


def _page_words(number: int) -> str:
    """Twenty-odd words that differ from any other page's."""
    start = (number * 23) % (len(_VOCABULARY) - 24)
    return " ".join(_VOCABULARY[start : start + 24]) + "."


class DistantRepeatTests(OwnerReviewMixin):
    """EL-131: Part I's sheets 413–444 repeat 381–412; 373–404 never shot."""

    def _part_one_stretch(self) -> None:
        def page(name: str, number: int | None, folio: int | None = None) -> None:
            blocks = [
                _header("r", 0, _RECURRING_HEAD, "running_header"),
                _paragraph("p", 1, f"{_page_words(number)} Then the court"),
            ]
            if folio is not None:
                blocks.append(_page_number("n", 2, folio))
            self._sheet(name, blocks)

        page("0378-upload", 371, 371)
        page("0379-upload", 372, 372)
        for _ in range(2):  # the stretch, shot twice
            page("a405", 405, 405)
            page("a406", 406, 406)
            # Part I sheet 400: THOMPSON v. ATTORNEY-GENERAL as its head,
            # no folio.
            self._sheet(
                "a407",
                [
                    _header("r", 0, "THOMPSON v. ATTORNEY-GENERAL", "running_header"),
                    _header("s", 1, "In the Court of Appeal, 3 April 1959", "section"),
                    _paragraph("p", 2, _page_words(407)),
                ],
            )
            page("a408", 408, 408)
            page("a409", 409, 409)
        page("0444-upload", 437, 437)
        page("0445-upload", 438, 438)

    def test_the_second_shot_of_the_stretch_is_left_out(self) -> None:
        self._part_one_stretch()
        draft = build_book_draft(self.store)
        left_out = [entry.position for entry in draft.entries if entry.excluded]
        self.assertEqual(left_out, [8, 9, 10, 11, 12])
        notice = next(
            note for note in draft.notices if "photographed earlier" in note
        )
        self.assertIn(
            "sheets 8–12 repeat sheets 3–7 (printed pages 405–409)", notice
        )
        self.assertFalse(
            [note for note in draft.notices if "photographed twice" in note]
        )
        # What is missing is said plainly, and not explained away as a
        # misread folio because a sentence reads on across the gap.
        self.assertTrue(
            any(
                "printed pages 373–404 were not photographed" in note
                for note in draft.notices
            ),
            draft.notices,
        )
        self.assertFalse([note for note in draft.notices if "misread" in note])
        self.assertEqual(
            [entry.title for entry in draft.toc], ["THOMPSON v. ATTORNEY-GENERAL"]
        )
        self.assertEqual(
            [entry.printed_label for entry in draft.included_entries],
            ["371", "372", "405", "406", "407", "408", "409", "437", "438"],
        )


class _FolioStretchMixin(OwnerReviewMixin):
    def _run(self, *pages: tuple[str, int | None]) -> list[dict]:
        made = []
        for name, folio in pages:
            blocks = [
                _header("r", 0, _RECURRING_HEAD, "running_header"),
                _paragraph(
                    "p", 1, f"{_page_words(len(made) * 7 + 3)} Then the court"
                ),
            ]
            if folio is not None:
                blocks.append(_page_number("n", 2, folio))
            made.append(self._sheet(name, blocks))
        return made

    def _draft_with_added(self, added_names: set[str]):
        pages = []
        for page in self.store.pages():
            page = dict(page)
            page["added_later"] = page["original_name"] in added_names
            pages.append(page)
        with patch.object(self.store, "pages", return_value=pages):
            return build_book_draft(self.store)


class MisreadFolioTests(_FolioStretchMixin):
    """EL-141: Part II's sheet 0432-upload was read "152" between 1151 and 1153."""

    def test_a_dropped_digit_is_set_to_what_the_neighbours_give(self) -> None:
        self._run(("a", 1150), ("b", 1151), ("0432-upload", 152), ("c", 1153), ("d", 1154))
        draft = build_book_draft(self.store)
        entry = next(e for e in draft.entries if e.name == "0432-upload")
        self.assertEqual(entry.display_number, "1152")
        self.assertEqual(entry.number_source, NUMBER_CORRECTED)
        self.assertEqual(entry.folio_corrected_from, "152")
        self.assertIn(
            "The page number was read as 152; its neighbours 1151 and 1153 "
            "make it 1152.",
            entry.warnings,
        )
        self.assertTrue(
            any("0432-upload (152 → 1152)" in note for note in draft.notices),
            draft.notices,
        )
        self.assertFalse(
            [note for note in draft.notices if "would leave" in note]
        )
        self.assertFalse([note for note in draft.notices if "1000" in note])

    def test_near_misses_of_every_kind(self) -> None:
        from mdcs.complete_book import _near_miss

        self.assertTrue(_near_miss("152", "1152"))  # dropped
        self.assertTrue(_near_miss("11522", "1152"))  # added
        self.assertTrue(_near_miss("1162", "1152"))  # changed
        self.assertTrue(_near_miss("1125", "1152"))  # swapped
        self.assertFalse(_near_miss("405", "373"))
        self.assertFalse(_near_miss("1215", "1152"))
        self.assertFalse(_near_miss("1152", "1152"))

    def test_nothing_is_corrected_when_the_neighbours_disagree(self) -> None:
        self._run(("a", 1150), ("b", 1151), ("x", 152), ("c", 1160), ("d", 1161))
        draft = build_book_draft(self.store)
        entry = next(e for e in draft.entries if e.name == "x")
        self.assertEqual(entry.folio_corrected_from, "")
        self.assertNotEqual(entry.number_source, NUMBER_CORRECTED)

    def test_a_real_gap_between_confirmed_folios_is_left_alone(self) -> None:
        self._run(("a", 371), ("b", 372), ("c", 405), ("d", 406))
        draft = build_book_draft(self.store)
        self.assertFalse(any(e.folio_corrected_from for e in draft.entries))
        self.assertTrue(
            any(
                "printed pages 373–404 were not photographed" in note
                for note in draft.notices
            ),
            draft.notices,
        )


class AddedPhotographTests(_FolioStretchMixin):
    """EL-142: Part I's pages 373–404, photographed later and added."""

    def test_added_pages_go_between_the_pages_that_bracket_them(self) -> None:
        self._run(
            ("s371", 371), ("s372", 372), ("s405", 405), ("s406", 406),
            ("n373", 373), ("n374", 374), ("n375", 375),
        )
        draft = self._draft_with_added({"n373", "n374", "n375"})
        self.assertEqual(
            [entry.printed_label for entry in draft.included_entries],
            ["371", "372", "373", "374", "375", "405", "406"],
        )
        self.assertTrue(
            any("3 page(s) added" in note for note in draft.notices),
            draft.notices,
        )
        # Still a gap, but a smaller one.
        self.assertTrue(
            any("376–404" in note for note in draft.notices), draft.notices
        )
        self.assertFalse(any("373–404" in note for note in draft.notices))

    def test_a_filled_gap_is_no_longer_reported(self) -> None:
        self._run(
            ("s371", 371), ("s372", 372), ("s375", 375), ("s376", 376),
            ("n373", 373), ("n374", 374),
        )
        draft = self._draft_with_added({"n373", "n374"})
        self.assertEqual(
            [entry.printed_label for entry in draft.included_entries],
            ["371", "372", "373", "374", "375", "376"],
        )
        self.assertFalse(
            [note for note in draft.notices if "photograph" in note and "373" in note],
        )

    def test_an_added_page_with_no_number_stays_last_with_a_note(self) -> None:
        self._run(
            ("s371", 371), ("s372", 372), ("s405", 405),
            ("n373", 373), ("loose", None),
        )
        draft = self._draft_with_added({"n373", "loose"})
        names = [entry.name for entry in draft.included_entries]
        self.assertEqual(names, ["s371", "s372", "n373", "s405", "loose"])
        loose = draft.included_entries[-1]
        self.assertTrue(
            any("left at the end of the book" in w for w in loose.warnings),
            loose.warnings,
        )

    def test_a_book_with_nothing_added_keeps_its_order(self) -> None:
        self._run(("s371", 371), ("s372", 372), ("s405", 405), ("n373", 373))
        draft = build_book_draft(self.store)
        self.assertEqual(
            [entry.name for entry in draft.included_entries],
            ["s371", "s372", "s405", "n373"],
        )


class ContentsPlacementTests(OwnerReviewMixin):
    """The generated contents follows the title leaf, recto and verso."""

    def test_contents_comes_after_the_copyright_page_and_before_the_index(
        self,
    ) -> None:
        title = self._title_page("0000-upload")
        copyright_page = self._copyright_page("0002-upload")
        index = self._sheet(
            "0004-upload",
            [
                _header("h", 0, "Table of Statutes", "title"),
                _list("l", 1, "Courts Ordinance, c. 4 ........ 333"),
                _roman_page_number("n", 2, "v"),
            ],
        )
        self._sheet(
            "0006-upload",
            [
                _header("h", 0, "The Courts", "chapter"),
                _paragraph("p", 1, _CASE_TEXT),
                _page_number("n", 2, 1),
            ],
        )
        settings = load_book_settings(self.store, self.batch["id"])
        settings["regenerate_toc"] = True
        save_book_settings(self.store, self.batch["id"], settings)
        draft = build_book_draft(self.store)
        order = [
            page.kind if page.entry is None else page.entry.page_id
            for page in build_render_plan(draft)
        ]
        self.assertEqual(
            order[:4],
            [title["id"], copyright_page["id"], RENDER_GENERATED_TOC, index["id"]],
        )


class CaseTitleRecoveryTests(OwnerReviewMixin):
    """EL-132: "OSMAN v. TEDAM" was read as the running head of its page."""

    def _osman(self) -> list[dict]:
        # The book's head stands on most pages, the case's on a few.
        for number in range(1230, 1244):
            self._case_page(f"{number}.png", number)
        return [
            self._case_page("0524-upload", 1244),
            self._case_page("0525-upload", 1245, head="Osman v. Darko"),
            # Part II sheet 527: the title as a running head, the court
            # line under it as a section, no folio.
            self._sheet(
                "0526-upload",
                [
                    _header("r", 0, "OSMAN v. TEDAM", "running_header"),
                    _header(
                        "s",
                        1,
                        "(In the Court of Appeal sitting as the Supreme Court, "
                        "25 February 1970, Apaloo, Lassey, Sowah JJ.A.)",
                        "section",
                    ),
                    _paragraph("p", 2, _CASE_OPENING),
                ],
            ),
            # Sheet 528: the same name in Title Case is the real head.
            self._case_page("0527-upload", 1247, head="Osman v. Tedam"),
            self._case_page("0528-upload", 1248),
            self._case_page("0529-upload", 1249, head="Osman v. Tedam"),
        ]

    def test_the_title_returns_to_the_top_of_its_page(self) -> None:
        self._osman()
        draft = build_book_draft(self.store)
        tedam = draft.entries[16]
        self.assertEqual(tedam.items[0].kind, CHAPTER)
        self.assertEqual(tedam.items[0].text, "OSMAN v. TEDAM")
        # Printed once: as the title, not again as the page's head.
        self.assertIsNone(tedam.running_header)
        self.assertEqual(tedam.display_number, "1246")
        # The Title Case heads of the next pages stay running heads.
        for entry in draft.entries[17:]:
            self.assertNotEqual(entry.items[0].kind, CHAPTER)
            self.assertIsNotNone(entry.running_header)
        self.assertEqual(
            [(entry.title, entry.display_number) for entry in draft.toc],
            [("OSMAN v. TEDAM", "1246")],
        )
        self.assertTrue(
            any("read as the page's running head" in note for note in draft.notices)
        )

    def test_a_novels_capitalised_recto_head_stays_a_head(self) -> None:
        body = _CASE_TEXT
        self._sheet(
            "a.png",
            [
                _header("h", 0, "The First Journey", "chapter"),
                _paragraph("p", 1, body),
                _page_number("n", 2, 1),
            ],
        )
        for number in range(2, 8):
            head = "AKAN MMEBUSƐM" if number % 2 == 0 else "THE FIRST JOURNEY"
            self._sheet(
                f"{number}.png",
                [
                    _header("r", 0, head, "running_header"),
                    _paragraph("p", 1, body),
                    _page_number("n", 2, number),
                ],
            )
        draft = build_book_draft(self.store)
        self.assertEqual(
            [entry.title for entry in draft.toc], ["The First Journey"]
        )
        self.assertTrue(
            all(entry.items[0].kind == PARAGRAPH for entry in draft.entries[1:])
        )


class IndexContinuationTests(OwnerReviewMixin):
    """EL-133: an index's unheaded pages are never contents pages."""

    def test_the_chronological_index_is_kept_whole(self) -> None:
        self._title_page("0000-upload")
        self._chronological_index("0004-upload")
        more = self._index_continuation("0006-upload", "vi")
        # Part II sheet 10: the index's name as the running head only.
        self._sheet(
            "0009-upload",
            [
                _header("r", 0, "Chronological Index of Cases Reported", "running_header"),
                _list("l", 1, "Republic v. Special Tribunal; Ex parte Forson ...... 1628"),
                _roman_page_number("n", 2, "vii"),
            ],
        )
        self._case_opening("0016-upload", "STATE v. OTCHERE and Others", folio=None)
        self._case_page("0018-upload", 740)
        draft = build_book_draft(self.store)
        index_pages = draft.entries[1:4]
        self.assertTrue(all(entry.is_index_page for entry in index_pages))
        self.assertFalse(any(entry.is_toc_page for entry in draft.entries))
        printed = [
            page.entry.page_id
            for page in build_render_plan(draft)
            if page.kind == RENDER_PAGE
        ]
        self.assertIn(more["id"], printed)
        self.assertFalse(draft.entries[4].is_index_page)

    def test_a_page_headed_contents_after_an_index_is_still_contents(self) -> None:
        self._chronological_index("0004-upload")
        self._sheet(
            "0005-upload",
            [
                _header("h", 0, "Contents", "section"),
                _list("l", 1, "Part One ....... 1\nPart Two ....... 40"),
                _roman_page_number("n", 2, "vi"),
            ],
        )
        self._case_page("0006-upload", 1)
        draft = build_book_draft(self.store)
        self.assertTrue(draft.entries[1].is_toc_page)
        self.assertFalse(draft.entries[1].is_index_page)


class CaseContentsTests(OwnerReviewMixin):
    """EL-134: the generated contents of a book of cases lists the cases."""

    def _cases(self) -> None:
        self._title_page("0000-upload")
        self._chronological_index("0004-upload")
        self._case_opening("0016-upload", "STATE v. OTCHERE and Others", folio=None)
        self._case_page("0018-upload", 740)
        # Part II sheet 96: END NOTES set under the last page of a case.
        self._sheet(
            "0095-upload",
            [
                _header("r", 0, _RECURRING_HEAD, "running_header"),
                _paragraph("p", 1, _CASE_TEXT),
                _header("e", 2, "END NOTES", "section"),
                LayoutBlock(id="f", kind="footnote", order=3, label="1", text="Cap. 30."),
                _page_number("n", 4, 741),
            ],
        )
        # Sheet 97: the next case, with the date and bench as headings,
        # "IN THE SUPREME COURT" and "JUDGMENT".
        self._sheet(
            "0096-upload",
            [
                _header("h1", 0, "MINISTER OF LOCAL GOVERNMENT v. NII AKRASHI II and Others", "title"),
                _header("h2", 1, "IN THE SUPREME COURT", "section"),
                _header("h3", 2, "23rd December, 1963", "section"),
                _header("h4", 3, "SARKODEE-ADOO, ADUMUA-BOSSMAN AND BLAY JJ.S.C.", "section"),
                _header("h5", 4, "JUDGMENT", "section"),
                _paragraph("p", 5, _CASE_TEXT),
                _page_number("n", 6, 742),
            ],
        )
        # The book's own head read as a title (Part II, page 972).
        self._sheet(
            "0097-upload",
            [
                _header("h", 0, _RECURRING_HEAD, "title"),
                _paragraph("p", 1, _CASE_TEXT),
                _page_number("n", 2, 743),
            ],
        )
        self._case_page("0098-upload", 744)
        # A title the reader split over two headings (Part II, 1601), and
        # one set party, "v", party (Part I, page 118).
        self._sheet(
            "0099-upload",
            [
                _header("h1", 0, "REPUBLIC v. DIRECTOR OF PRISONS and Others; EX PARTE", "title"),
                _header("h2", 1, "ODURO", "title"),
                _header("h3", 2, "COURT OF APPEAL, ACCRA", "title"),
                _paragraph("p", 3, _CASE_TEXT),
                _page_number("n", 4, 745),
            ],
        )
        self._sheet(
            "0100-upload",
            [
                _header("h1", 0, "THOMAS HARRISON ODONKOR: Appellant", "chapter"),
                _header("v", 1, "v", "section"),
                _header("h2", 2, "KONOR EMMANUEL MATE KOLE and others: Respondents.", "chapter"),
                _header("h3", 3, "THE SUPREME COURT OF THE GOLD COAST COLONY.", "chapter"),
                _paragraph("p", 4, _CASE_TEXT),
                _page_number("n", 5, 746),
            ],
        )
        self._case_page("0101-upload", 747)

    def test_the_contents_lists_the_cases_with_their_folios(self) -> None:
        self._cases()
        draft = build_book_draft(self.store)
        self.assertEqual(
            [(entry.title, entry.display_number, entry.level) for entry in draft.toc],
            [
                ("STATE v. OTCHERE and Others", "739", 1),
                ("MINISTER OF LOCAL GOVERNMENT v. NII AKRASHI II and Others", "742", 1),
                ("REPUBLIC v. DIRECTOR OF PRISONS and Others; EX PARTE ODURO", "745", 1),
                (
                    "THOMAS HARRISON ODONKOR: Appellant v KONOR EMMANUEL MATE "
                    "KOLE and others: Respondents.",
                    "746",
                    1,
                ),
            ],
        )
        # A joined entry still links to the heading its page prints.
        self.assertEqual(
            draft.toc[2].target, "REPUBLIC v. DIRECTOR OF PRISONS and Others; EX PARTE"
        )
        self.assertEqual(draft.toc[3].target, "THOMAS HARRISON ODONKOR: Appellant")
        # The photographed chronological index is the book's own: the
        # generated list keeps its ordinary name and place.
        self.assertEqual(draft.toc_title, "Contents")
        self.assertIsNone(draft.toc_before_page_id)

    def test_an_ordinary_book_keeps_its_section_headings(self) -> None:
        self._sheet(
            "a.png",
            [
                _header("h", 0, "The First Journey", "chapter"),
                _header("s", 1, "At the River", "section"),
                _paragraph("p", 2, _CASE_TEXT),
                _page_number("n", 3, 1),
            ],
        )
        draft = build_book_draft(self.store)
        self.assertEqual(
            [(entry.title, entry.level) for entry in draft.toc],
            [("The First Journey", 1), ("At the River", 2)],
        )


class ChronologicalIndexTests(OwnerReviewMixin):
    """EL-135: Part I's chronological index was never photographed."""

    def _part_one(self) -> dict:
        self._title_page("0001-upload")
        self._copyright_page("0002-upload")
        alphabetical = self._sheet(
            "0003-upload",
            [
                _header("h", 0, "Alphabetical Index of Cases Reported", "title"),
                _header("r", 1, "Page", "running_header"),
                _list("a", 2, "Abadie v Quasie Oyam ........... 1", "A"),
                _list("b", 3, "Bainyi v Dantsi; and Bainyi v Appiah ...... 29", "B"),
                _roman_page_number("n", 4, "vii"),
            ],
        )
        self._case_opening("0008-upload", "ABADIE v QUASIE OYAM", folio=None)
        self._case_page("0009-upload", 2)
        self._case_opening("0010-upload", "BAINYI v DANTSI; and BAINYI v APPIAH", folio=3)
        self._case_page("0011-upload", 4)
        return alphabetical

    def test_the_case_list_stands_in_for_it_before_the_alphabetical_index(self) -> None:
        alphabetical = self._part_one()
        settings = load_book_settings(self.store, self.batch["id"])
        settings["regenerate_toc"] = True
        save_book_settings(self.store, self.batch["id"], settings)
        draft = build_book_draft(self.store)
        self.assertEqual(draft.toc_title, "Chronological Index of Cases Reported")
        self.assertEqual(draft.toc_before_page_id, alphabetical["id"])
        plan = build_render_plan(draft)
        kinds = [page.kind for page in plan]
        at = kinds.index(RENDER_GENERATED_TOC)
        self.assertEqual(kinds.count(RENDER_GENERATED_TOC), 1)
        self.assertEqual(plan[at + 1].entry.page_id, alphabetical["id"])
        self.assertTrue(plan[at - 1].entry.is_copyright_page)
        self.assertTrue(
            any("No chronological index of cases" in note for note in draft.notices)
        )

        import pymupdf

        pdf = pymupdf.open(stream=complete_book_pdf_bytes(draft), filetype="pdf")
        self.addCleanup(pdf.close)
        text = "\n".join(page.get_text() for page in pdf)
        self.assertIn("Chronological Index of Cases Reported", text)
        self.assertNotIn("Contents", text)
        payload = complete_book_docx_bytes(draft)
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            body = archive.read("word/document.xml").decode("utf-8")
        self.assertIn("Chronological Index of Cases Reported", body)

    def test_a_photographed_chronological_index_keeps_contents_as_it_was(self) -> None:
        self._title_page("0000-upload")
        self._chronological_index("0004-upload")
        self._sheet(
            "0010-upload",
            [
                _header("h", 0, "Alphabetical Index of Cases Reported", "title"),
                _list("a", 1, "Adzaku v. Galenku ............ 1553", "A"),
                _roman_page_number("n", 2, "viii"),
            ],
        )
        self._case_opening("0016-upload", "STATE v. OTCHERE and Others", folio=None)
        self._case_page("0018-upload", 740)
        draft = build_book_draft(self.store)
        self.assertEqual(draft.toc_title, "Contents")
        self.assertIsNone(draft.toc_before_page_id)


class EndnotesPageTests(OwnerReviewMixin):
    """EL-136: Part I's END NOTES pages lost 46 of their 86 notes."""

    def _note(self, identifier: str, order: int, label: str, text: str, y: float) -> LayoutBlock:
        return LayoutBlock(
            id=identifier,
            kind="footnote",
            order=order,
            label=label,
            text=text,
            bounding_box=_box(0.1, y, 0.5, 0.012),
            emphasis=[EmphasisSpan(text="Ibid.", style="italic")] if "Ibid." in text else [],
        )

    def _end_notes(self) -> tuple[dict, dict]:
        # Sheet 737: END NOTES as the title, notes 1–40.
        headed = self._sheet(
            "0736-upload",
            [
                _header("r1", 0, "State v Asantehene's Divisional Court B1: Ex Parte Kusada", "running_header"),
                _header("r2", 1, "729", "running_header"),
                _header("h", 2, "END NOTES", "title"),
                self._note("f1", 3, "1", "L. N. 140A.", 0.10),
                self._note("f2", 4, "2", "Vol. VIII (1954 Rev.), p. 797.", 0.12),
                self._note("f3", 5, "3", "Ibid. at p. 615.", 0.14),
                _page_number("n", 6, 729),
            ],
        )
        # Sheet 738: no heading, superscript labels, 75a among them.
        labels = ["⁴¹", "⁴²", "⁴³", "⁴⁴", "⁷⁵ᵃ"]
        texts = [
            "[1921] 1 K. B. 248.",
            "(1870) L.R. 5 Q.B. 466 at p. 472.",
            "[1954] 1 W. L. R. at p. 207.",
            "[1955] 2 All E.R. 327.",
            "Ibid. at pp. 407-8, C.A.",
        ]
        unheaded = self._sheet(
            "0737-upload",
            [_header("r", 0, _RECURRING_HEAD, "running_header")]
            + [
                self._note(f"g{index}", index + 1, label, text, 0.1 + 0.02 * index)
                for index, (label, text) in enumerate(zip(labels, texts))
            ]
            + [_page_number("n", 9, 730)],
        )
        return headed, unheaded

    def test_the_notes_become_the_pages_text_in_place(self) -> None:
        self._end_notes()
        draft = build_book_draft(self.store)
        headed, unheaded = draft.entries
        self.assertTrue(headed.is_endnotes_page and unheaded.is_endnotes_page)
        self.assertEqual(headed.footnotes, [])
        self.assertEqual(unheaded.footnotes, [])
        self.assertEqual(
            [item.text for item in headed.items],
            ["END NOTES", "1 L. N. 140A.", "2 Vol. VIII (1954 Rev.), p. 797.", "3 Ibid. at p. 615."],
        )
        notes = unheaded.items
        self.assertEqual(
            [item.text.split()[0] for item in notes], ["41", "42", "43", "44", "75a"]
        )
        self.assertTrue(all(item.kind == PARAGRAPH for item in notes))
        self.assertEqual(notes[0].box, (0.1, 0.1, 0.5, 0.012))
        self.assertEqual(notes[-1].emphasis[0].text, "Ibid.")
        # Not a chapter, and not in the contents.
        self.assertFalse([entry for entry in draft.toc if "NOTES" in entry.title])
        self.assertTrue(any("end notes" in note for note in draft.notices))

    def test_every_note_reaches_both_editions(self) -> None:
        import pymupdf

        self._end_notes()
        draft = build_book_draft(self.store)
        pdf = pymupdf.open(stream=complete_book_pdf_bytes(draft), filetype="pdf")
        self.addCleanup(pdf.close)
        text = " ".join(" ".join(page.get_text() for page in pdf).split())
        payload = complete_book_docx_bytes(draft)
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            body = archive.read("word/document.xml").decode("utf-8")
        for note in ("L. N. 140A.", "[1921] 1 K. B. 248.", "[1955] 2 All E.R. 327.", "75a"):
            self.assertIn(note, text)
            self.assertIn(note, body)

    def test_a_page_with_a_few_footnotes_keeps_them_as_footnotes(self) -> None:
        self._sheet(
            "a.png",
            [
                _paragraph("p", 0, _CASE_TEXT),
                LayoutBlock(id="f", kind="footnote", order=1, label="1", text="[1961] G.L.R. 434."),
                _page_number("n", 2, 5),
            ],
        )
        entry = build_book_draft(self.store).entries[0]
        self.assertFalse(entry.is_endnotes_page)
        self.assertEqual(entry.footnotes, ["1 [1961] G.L.R. 434."])


class IndexPageExportTests(_BookProjectMixin):
    """An index page set as the book sets it, in both editions (EL-137):
    the main heading on its own line, each level further in, a dot leader
    to the page numbers flush right — and in Word real paragraphs with a
    right tab stop and a dot leader, so the owner can edit the index."""

    INDEX = (
        "  Invalidity of\n"
        "      Consequential invalidity of minister’s order\n"
        "            thereunder ........................................425"
    )

    def _index_book(self):
        page = self._add_page("IMG_739.png", 739)
        self._save_reading(
            page,
            [
                LayoutBlock(
                    id="h1", kind="page_header", order=0, role="title",
                    text="Index of Subjects",
                    bounding_box=_box(0.402, 0.109, 0.171, 0.021),
                ),
                LayoutBlock(
                    id="s1", kind="special_passage", order=1, role="list",
                    label="Act of Parliament", text=self.INDEX,
                    bounding_box=_box(0.108, 0.14, 0.742, 0.102),
                ),
                LayoutBlock(
                    id="s2", kind="special_passage", order=2, role="list",
                    text="(a) the first ground\n(b) the second ground",
                    bounding_box=_box(0.108, 0.26, 0.742, 0.04),
                ),
                LayoutBlock(
                    id="n1", kind="page_number", order=3, text="731",
                    role="printed_page_number", style="position:top_right",
                ),
            ],
        )
        return build_book_draft(self.store)

    def test_word_sets_index_lines_on_a_right_dot_tab(self) -> None:
        from docx import Document
        from docx.enum.text import WD_TAB_ALIGNMENT, WD_TAB_LEADER

        document = Document(io.BytesIO(complete_book_docx_bytes(self._index_book())))
        paragraphs = {p.text: p for p in document.paragraphs if p.text.strip()}
        self.assertIn("Act of Parliament", paragraphs, "the heading is a line of its own")
        self.assertNotIn("Act of Parliament Invalidity of", paragraphs)
        heading = paragraphs["Act of Parliament"]
        self.assertTrue(all(run.bold for run in heading.runs))
        entry = paragraphs["thereunder\t425"]
        (stop,) = entry.paragraph_format.tab_stops
        self.assertEqual(stop.alignment, WD_TAB_ALIGNMENT.RIGHT)
        self.assertEqual(stop.leader, WD_TAB_LEADER.DOTS)
        section = document.sections[-1]
        text_width = section.page_width - section.left_margin - section.right_margin
        self.assertLess(abs(stop.position - text_width), 12700, "at the right margin")
        indents = [
            paragraphs[text].paragraph_format.left_indent or 0
            for text in (
                "Act of Parliament",
                "Invalidity of",
                "Consequential invalidity of minister’s order",
                "thereunder\t425",
            )
        ]
        self.assertEqual(indents, sorted(set(indents)), "each level further in")
        # A lettered list is not an index: one paragraph, as before.
        self.assertIn("(a) the first ground\n(b) the second ground", paragraphs)

    def test_pdf_sets_the_number_at_the_right_margin(self) -> None:
        import pymupdf

        from mdcs import page_facsimile
        from mdcs.complete_book_export import _reportlab_measurer

        draft = self._index_book()
        measurer, _ = _reportlab_measurer(set())
        metrics, _ = page_facsimile.plan_book(draft, measurer)
        pdf = pymupdf.open(stream=complete_book_pdf_bytes(draft), filetype="pdf")
        self.addCleanup(pdf.close)
        page = next(page for page in pdf if "Invalidity of" in page.get_text())
        spans = [
            span
            for block in page.get_text("dict")["blocks"]
            for line in block.get("lines", [])
            for span in line["spans"]
            if span["text"].strip()
        ]
        number = next(span for span in spans if span["text"].strip() == "425")
        entry = next(span for span in spans if span["text"].strip() == "thereunder")
        lettered = next(span for span in spans if "(a) the first ground" in span["text"])
        # The lettered list's lines run from the text block's left edge,
        # and an index line's numbers end at its right edge.
        self.assertAlmostEqual(
            number["bbox"][2], metrics.left + metrics.measure, delta=1.0
        )
        self.assertGreater(number["bbox"][0], entry["bbox"][2] + 50, "a leader between")
        self.assertAlmostEqual(entry["bbox"][3], number["bbox"][3], delta=1.0)
        self.assertLess(lettered["bbox"][0], entry["bbox"][0])
        self.assertTrue(
            any(set(span["text"].replace(" ", "")) == {"."} for span in spans),
            "a dot leader",
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()


def _boxed_header(
    identifier: str, order: int, text: str, role: str, box: BoundingBox, *, style: str | None = None
) -> LayoutBlock:
    return LayoutBlock(
        id=identifier, kind="page_header", order=order, text=text, role=role, style=style, bounding_box=box
    )


class FolioPositionTests(_BookProjectMixin):
    """The page number read as a running head is the folio, and says where
    the folio sits (owner's review of the sourcebook's page v, 2026-10-21)."""

    _INDEX = "\n".join(
        [
            "State v Otchere and Others 739",
            "Minister of Local Government v Nii Akrashi II and Others 817",
            "Aidoo v Commissioner of Police (No.2) 841",
        ]
    )

    def _sheet(self, name: str, blocks: list[LayoutBlock]) -> dict:
        page = self._add_page(name, len(self.store.pages()) + 1)
        self._save_reading(page, blocks)
        return page

    def test_a_number_read_as_a_head_places_the_folio_and_is_not_a_head(self) -> None:
        # Page v as the reader returned it: "v" boxed top right as a
        # running head, the title, "Page" set right, the list, and the
        # page number again with no position.
        self._sheet("0004-upload", [_boxed_paragraph("p", 0, _CASE_TEXT, _box(0.29, 0.15, 0.57, 0.6)), _roman_page_number("n", 1, "iv")])
        page = self._sheet(
            "0005-upload",
            [
                _boxed_header("h1", 0, "v", "running_header", _box(0.814, 0.118, 0.016, 0.012), style="right"),
                _boxed_header("h2", 1, "Chronological Index of Cases Reported", "title", _box(0.297, 0.155, 0.437, 0.026), style="center"),
                _boxed_header("h3", 2, "Page", "section", _box(0.797, 0.177, 0.043, 0.016), style="right"),
                LayoutBlock(id="l", kind="special_passage", order=3, role="list", text=self._INDEX, bounding_box=_box(0.194, 0.214, 0.665, 0.73)),
                _roman_page_number("n", 4, "v"),
            ],
        )
        self._sheet("0006-upload", [_boxed_paragraph("p", 0, _CASE_TEXT, _box(0.29, 0.15, 0.57, 0.6)), _roman_page_number("n", 1, "vi")])
        draft = build_book_draft(self.store)
        entry = next(e for e in draft.entries if e.page_id == page["id"])
        self.assertEqual(entry.display_number, "v")
        self.assertIsNone(entry.running_header)
        self.assertEqual(entry.running_heads, [])
        self.assertEqual(entry.folio_position, "top_right")
        furniture = _furniture_plan(draft, build_render_plan(draft))
        self.assertEqual([f.folio for f in furniture if f.folio], ["iv", "v", "vi"])

    def test_the_other_head_is_kept_when_the_number_comes_first(self) -> None:
        page = self._sheet(
            "0019-upload",
            [
                _boxed_header("h1", 0, "740", "running_header", _box(0.296, 0.122, 0.035, 0.015)),
                _boxed_header("h2", 1, "A Sourcebook of the Constitutional Law of Ghana", "running_header", _box(0.357, 0.121, 0.376, 0.016)),
                _boxed_paragraph("p", 2, _CASE_TEXT, _box(0.289, 0.153, 0.574, 0.6)),
                _page_number("n", 3, 740),
            ],
        )
        draft = build_book_draft(self.store)
        entry = next(e for e in draft.entries if e.page_id == page["id"])
        self.assertEqual(entry.running_header.text, "A Sourcebook of the Constitutional Law of Ghana")
        self.assertEqual([head.text for head in entry.running_heads], ["A Sourcebook of the Constitutional Law of Ghana"])
        self.assertEqual(entry.folio_position, "top_left")

    def test_the_reader_s_own_position_wins_over_the_box(self) -> None:
        page = self._sheet(
            "0021-upload",
            [
                _boxed_header("h1", 0, "741", "running_header", _box(0.80, 0.12, 0.035, 0.015)),
                _boxed_paragraph("p", 1, _CASE_TEXT, _box(0.289, 0.153, 0.574, 0.6)),
                LayoutBlock(id="n", kind="page_number", order=2, text="741", role="printed_page_number", style="position:bottom_center"),
            ],
        )
        draft = build_book_draft(self.store)
        entry = next(e for e in draft.entries if e.page_id == page["id"])
        self.assertEqual(entry.folio_position, "bottom_center")

    def _numbered(self, name: str, number: int, *, boxed_side: str | None) -> dict:
        blocks: list[LayoutBlock] = []
        if boxed_side is not None:
            x = 0.80 if boxed_side == "right" else 0.29
            blocks.append(_boxed_header("h", 0, str(number), "running_header", _box(x, 0.12, 0.035, 0.015)))
        blocks.append(_boxed_paragraph("p", 1, _CASE_TEXT, _box(0.289, 0.153, 0.574, 0.6)))
        blocks.append(_page_number("n", 2, number))
        return self._sheet(name, blocks)

    def test_sheets_that_do_not_say_where_take_the_book_s_corners_by_page(self) -> None:
        self._numbered("0001-upload", 11, boxed_side="right")
        self._numbered("0002-upload", 12, boxed_side="left")
        unknown_odd = self._numbered("0003-upload", 13, boxed_side=None)
        unknown_even = self._numbered("0004-upload", 14, boxed_side=None)
        draft = build_book_draft(self.store)
        by_id = {e.page_id: e for e in draft.entries}
        self.assertEqual(by_id[unknown_odd["id"]].folio_position, "top_right")
        self.assertEqual(by_id[unknown_even["id"]].folio_position, "top_left")

    def test_a_book_whose_numbers_are_centred_centres_them_all(self) -> None:
        self._sheet(
            "0001-upload",
            [
                _boxed_header("h", 0, "11", "running_header", _box(0.55, 0.93, 0.03, 0.015)),
                _boxed_paragraph("p", 1, _CASE_TEXT, _box(0.289, 0.153, 0.574, 0.6)),
                _page_number("n", 2, 11),
            ],
        )
        unknown = self._numbered("0002-upload", 12, boxed_side=None)
        draft = build_book_draft(self.store)
        entry = next(e for e in draft.entries if e.page_id == unknown["id"])
        self.assertEqual(entry.folio_position, "bottom_center")

    def test_a_book_no_sheet_of_which_says_where_is_left_alone(self) -> None:
        unknown = self._numbered("0001-upload", 11, boxed_side=None)
        self._numbered("0002-upload", 12, boxed_side=None)
        draft = build_book_draft(self.store)
        entry = next(e for e in draft.entries if e.page_id == unknown["id"])
        self.assertEqual(entry.folio_position, "unknown")


class OnePagePerPhotographTests(_BookProjectMixin):
    """The finished book has exactly one page per photograph (owner,
    2026-10-21): no contents list is generated unless asked for."""

    def test_no_contents_is_generated_by_default(self) -> None:
        self._build_sample_book()
        draft = build_book_draft(self.store)
        self.assertFalse(draft.regenerate_toc)
        plan = build_render_plan(draft)
        kinds = [page.kind for page in plan]
        self.assertNotIn(RENDER_GENERATED_TOC, kinds)
        self.assertNotIn(RENDER_GENERATED_TITLE, kinds)
        self.assertEqual(len(plan), len(draft.included_entries))
        self.assertTrue(all(page.entry is not None for page in plan))

    def test_an_index_entry_wider_than_its_column_stays_on_its_line(self) -> None:
        import pymupdf

        entry = "The State v. Awudome Traditional Council; Ex parte Togbe Adzima IX"
        page = self._add_page("0005-upload", 1)
        self._save_reading(
            page,
            [
                _boxed_header("h2", 0, "Chronological Index of Cases Reported", "title", _box(0.297, 0.155, 0.437, 0.026), style="center"),
                LayoutBlock(
                    id="l",
                    kind="special_passage",
                    order=1,
                    role="list",
                    text="\n".join(
                        [
                            "State v Otchere and Others ......... 739",
                            f"{entry} ......... 893",
                            "Bosompem Kwaku v the State ......... 897",
                        ]
                    ),
                    bounding_box=_box(0.194, 0.214, 0.665, 0.2),
                ),
                _roman_page_number("n", 2, "v"),
            ],
        )
        draft = build_book_draft(self.store)
        pdf = complete_book_pdf_bytes(draft)
        document = pymupdf.open(stream=pdf, filetype="pdf")
        self.assertEqual(document.page_count, 1)
        lines = [
            " ".join(span["text"] for span in line["spans"]).strip()
            for block in document[0].get_text("dict")["blocks"]
            for line in block.get("lines", [])
        ]
        joined = [line for line in lines if "Adzima IX" in line]
        self.assertTrue(joined, lines)
        self.assertTrue(any(line.startswith("The State v. Awudome") for line in joined), lines)


class BoxlessPageTests(_BookProjectMixin):
    """A page read with no boxes at all is squeezed onto one page like any
    other (sourcebook page 1603, 2026-10-22)."""

    def test_a_dense_boxless_page_keeps_to_one_page(self) -> None:
        import pymupdf

        sentence = "The court held that the detention was lawful under the decree then in force and dismissed the application with costs. "
        blocks = [_paragraph(f"p{i}", i, sentence * 4) for i in range(6)]
        blocks.append(_page_number("n", 6, 1603))
        page = self._add_page("0884-upload", 1)
        self._save_reading(page, blocks)
        draft = build_book_draft(self.store)
        entry = draft.included_entries[0]
        self.assertTrue(all(item.box is None for item in entry.items))
        pdf = complete_book_pdf_bytes(draft)
        self.assertEqual(pymupdf.open(stream=pdf, filetype="pdf").page_count, 1)
