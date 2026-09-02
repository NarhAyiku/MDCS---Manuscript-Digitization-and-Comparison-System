from __future__ import annotations

import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from mdcs.complete_book import (
    BOOK_BATCH_KIND,
    FRONT_MATTER,
    KIND_BLANK,
    KIND_COPYRIGHT,
    KIND_FRONT_COVER,
    NUMBER_ESTIMATED,
    NUMBER_NONE,
    NUMBER_OVERRIDE,
    NUMBER_PRINTED,
    NUMBER_ROMAN,
    RENDER_BLANK,
    RENDER_COVER,
    RENDER_GENERATED_TITLE,
    RENDER_GENERATED_TOC,
    RENDER_PAGE,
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
from mdcs.layout import LayoutBlock, LayoutDocument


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

        word = complete_book_docx_bytes(draft)
        with zipfile.ZipFile(io.BytesIO(word)) as archive:
            footers = "".join(
                archive.read(name).decode("utf-8")
                for name in archive.namelist()
                if name.startswith("word/footer")
            )
        self.assertIn("11?", footers)
        self.assertIn("continuing sentence", footers)

        import pymupdf

        pdf = pymupdf.open(
            stream=complete_book_pdf_bytes(draft), filetype="pdf"
        )
        try:
            pdf_text = "\n".join(page.get_text() for page in pdf)
        finally:
            pdf.close()
        self.assertIn("11?", pdf_text)
        self.assertIn("continuing sentence", pdf_text)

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
        draft = build_book_draft(self.store)
        with zipfile.ZipFile(io.BytesIO(complete_book_docx_bytes(draft))) as archive:
            body = archive.read("word/document.xml").decode("utf-8")
        self.assertIn("CHAPTER I · The First Journey", body)
        # A hyperlink anchor for the merged entry, and a bookmark it points at.
        self.assertRegex(body, r'<w:hyperlink[^>]*w:anchor="[^"]+"')
        self.assertIn("The First Journey", body)

    def test_a_long_folio_note_is_never_cut_by_the_page_edge(self) -> None:
        self._chaptered_book()
        draft = build_book_draft(self.store)
        note = (
            "Original page number unclear · position confirmed by sequence "
            "and a continuing sentence, and by the catchword at the foot of "
            "the sheet before it, which the reader could also make out"
        )
        from unittest.mock import PropertyMock, patch

        from mdcs.complete_book import BookPageEntry

        with patch.object(
            BookPageEntry, "folio_note", new_callable=PropertyMock, return_value=note
        ):
            text = self._pdf_text(draft).replace("\n", " ")
        self.assertIn("could also make out", text)
        self.assertIn("continuing sentence", text)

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
        # The folios sit in real footers now, like a printed book.
        self.assertIn("<w:t>1</w:t>", footers)
        self.assertIn("<w:t>2?</w:t>", footers)
        self.assertIn("Original page number unclear", footers)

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

    def test_book_filename_is_tidy(self) -> None:
        self.assertEqual(
            book_filename("Akan Mmebusɛm: A Reader!", "docx"),
            "akan-mmebusɛm-a-reader.docx",
        )
        self.assertEqual(book_filename("   ", "pdf"), "complete-book.pdf")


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

    def test_finished_edition_typesets_the_cover_without_a_photograph(
        self,
    ) -> None:
        self._build_book_with_covers_and_blank()
        draft = build_book_draft(self.store)
        payload = complete_book_docx_bytes(
            draft,
            include_images=False,
            image_path_for=lambda page_id: self.store.raw_path(page_id),
        )
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            media = [
                name
                for name in archive.namelist()
                if name.startswith("word/media/")
            ]
        self.assertEqual(media, [])
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            body = archive.read("word/document.xml").decode("utf-8")
        self.assertIn("AKAN MMEBUSƐM", body)

        import pymupdf

        pdf = pymupdf.open(
            stream=complete_book_pdf_bytes(
                draft,
                include_images=False,
                image_path_for=lambda page_id: self.store.raw_path(page_id),
            ),
            filetype="pdf",
        )
        try:
            self.assertTrue(all(not page.get_images() for page in pdf))
            self.assertIn("AKAN MMEBUSƐM", pdf[0].get_text())
        finally:
            pdf.close()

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


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
