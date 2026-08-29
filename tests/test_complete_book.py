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
        self.assertTrue(entries[3].warnings)

        # Printed 1 → 5 with one photograph between: pages may be missing.
        self.assertTrue(
            any("may be missing" in note for note in draft.notices)
        )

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
        self.assertIn("<w:t>2</w:t>", footers)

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

    def test_cover_photograph_is_embedded_without_the_images_option(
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
        self.assertEqual(len(media), 2)  # front and back cover photographs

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
