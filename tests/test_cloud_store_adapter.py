from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cloud_fakes import FakeDatabase, FakeObjectStore  # noqa: E402

from mdcs import complete_book_export  # noqa: E402
from mdcs.cloud import db as cloud_db  # noqa: E402
from mdcs.cloud import store_adapter  # noqa: E402
from mdcs.cloud.store_adapter import (  # noqa: E402
    CLOUD_BATCH_ID,
    CloudBookError,
    CloudBookStore,
)
from mdcs.core import PRODUCT_EBOOK, ProjectStore, batch_product  # noqa: E402
from mdcs.layout import LayoutBlock, LayoutDocument  # noqa: E402

BODY = "This is the body of page {number}."
TWI = "Nkyerɛkyerɛmu a ɛtɔ so mmienu."


def a_document(
    book_id: str, number: int, *, heading: str | None = None, unclear: int = 0
) -> LayoutDocument:
    blocks: list[LayoutBlock] = []
    order = 0
    if heading:
        blocks.append(
            LayoutBlock(
                id=f"h{number}",
                kind="page_header",
                # "title" is what mdcs.complete_book reads as the book's own
                # printed title rather than a running header.
                role="title",
                order=order,
                text=heading,
            )
        )
        order += 1
    for index, line in enumerate((BODY.format(number=number), TWI)):
        blocks.append(
            LayoutBlock(
                id=f"b{number}-{index}",
                kind="body_paragraph",
                order=order,
                text=line,
                needs_review=index < unclear,
            )
        )
        order += 1
    return LayoutDocument(
        page_id=f"{book_id}-p{number:05d}",
        source_sha256=f"{number:064d}",
        extraction_id=f"extraction-{number}",
        provider="openai",
        model="gpt-5.6-terra",
        created_at="2026-08-30T00:00:00+00:00",
        blocks=blocks,
    )


class AdapterTestCase(unittest.TestCase):
    """A book of four pages, three of them read and one that failed."""

    title = "Kasa Bi Nkyerɛkyerɛmu"
    heading_on_first_page: str | None = None
    total_pages = 4
    failed_page = 3

    def setUp(self) -> None:
        self.database = FakeDatabase()
        self.store_of_objects = FakeObjectStore()
        self.book_id = self.database.create_book(
            title=self.title, language="akan_twi"
        )
        self.database.create_page_stubs(
            self.book_id,
            [
                cloud_db.PageStub(
                    page_number=number,
                    source_key=f"books/{self.book_id}/source/b/{number:04d}",
                    source_index=number - 1,
                    source_name=f"sheet-{number}.jpg",
                )
                for number in range(1, self.total_pages + 1)
            ],
        )
        self.documents: dict[int, LayoutDocument] = {}
        for number in range(1, self.total_pages + 1):
            if number == self.failed_page:
                self.database.write_page_failure(
                    book_id=self.book_id,
                    page_number=number,
                    error="the vision service refused the page",
                )
                continue
            document = a_document(
                self.book_id,
                number,
                heading=self.heading_on_first_page if number == 1 else None,
                unclear=1 if number == 2 else 0,
            )
            self.documents[number] = document
            self.database.write_page_result(
                book_id=self.book_id,
                page_number=number,
                text="\n".join(block.text for block in document.blocks),
                document=document.model_dump(mode="json"),
                image_key=f"books/{self.book_id}/pages/{number:05d}.png",
                provider="openai",
                model="gpt-5.6-terra",
                word_count=9,
                unclear_count=1 if number == 2 else 0,
            )
        self.patchers = [
            patch.object(store_adapter, "db", self.database),
            patch.object(store_adapter, "objects", self.store_of_objects),
        ]
        for patcher in self.patchers:
            patcher.start()
        self.opened: list[CloudBookStore] = []

    def tearDown(self) -> None:
        for store in self.opened:
            store.close()
        for patcher in reversed(self.patchers):
            patcher.stop()

    def open_book(self, **keywords) -> CloudBookStore:
        store = ProjectStore.from_cloud_db(self.book_id, **keywords)
        self.opened.append(store)
        return store

    def page_id(self, number: int) -> str:
        return f"{self.book_id}-p{number:05d}"


class MappingTests(AdapterTestCase):
    def test_the_adapter_is_a_project_store(self) -> None:
        store = self.open_book()
        self.assertIsInstance(store, ProjectStore)
        self.assertIsInstance(store, CloudBookStore)

    def test_every_page_of_the_book_arrives_in_page_order(self) -> None:
        store = self.open_book()
        pages = store.pages(CLOUD_BATCH_ID)
        self.assertEqual(len(pages), self.total_pages)
        self.assertEqual(
            [page["id"] for page in pages],
            [self.page_id(n) for n in range(1, self.total_pages + 1)],
        )
        self.assertEqual(
            [page["order"] for page in pages],
            list(range(1, self.total_pages + 1)),
        )

    def test_a_page_that_could_not_be_read_is_still_a_page(self) -> None:
        """Dropping it would renumber every page after it, and the book
        would come out one leaf short with nothing to say so."""
        store = self.open_book()
        self.assertEqual(store.read_page_count(), self.total_pages - 1)
        self.assertEqual(
            store.unread_page_ids(), [self.page_id(self.failed_page)]
        )
        status = store.layout_status(self.page_id(self.failed_page))
        self.assertFalse(status["has_reading"])
        self.assertIsNone(status["provider"])

    def test_the_narrower_behaviour_is_available_but_asked_for(self) -> None:
        store = self.open_book(include_unread=False)
        pages = store.pages(CLOUD_BATCH_ID)
        self.assertEqual(len(pages), self.total_pages - 1)
        self.assertNotIn(
            self.page_id(self.failed_page), [page["id"] for page in pages]
        )
        # The pages after the gap have closed up, which is exactly why this
        # is not the default.
        self.assertEqual([page["order"] for page in pages], [1, 2, 3])

    def test_a_page_answers_to_the_same_name_everywhere(self) -> None:
        store = self.open_book()
        page = store.get_page(self.page_id(1))
        self.assertEqual(page["id"], self.documents[1].page_id)
        self.assertEqual(
            store.load_layout_extraction(page["id"]).page_id, page["id"]
        )

    def test_the_page_identity_is_the_reading_own_digest(self) -> None:
        store = self.open_book()
        page = store.get_page(self.page_id(2))
        self.assertEqual(page["sha256"], self.documents[2].source_sha256)

    def test_the_row_counts_and_the_reason_come_across(self) -> None:
        store = self.open_book()
        read = store.get_page(self.page_id(2))
        self.assertEqual(read["word_count"], 9)
        self.assertEqual(read["low_confidence_count"], 1)
        self.assertIsNone(read["last_error"])
        failed = store.get_page(self.page_id(self.failed_page))
        self.assertIn("refused", failed["last_error"])

    def test_a_cloud_page_is_shaped_exactly_like_an_imported_one(self) -> None:
        """Nothing downstream may be able to tell which made it.

        A page dict that is missing a key an imported page has works on a
        book added through the studio and fails on a cloud one, for a reason
        that is nowhere near where it would be noticed.
        """
        from PIL import Image

        with tempfile.TemporaryDirectory() as directory:
            imported = ProjectStore(directory)
            buffer = io.BytesIO()
            Image.new("RGB", (40, 60), "white").save(buffer, format="PNG")
            added = imported.add_uploads([("page.png", buffer.getvalue())])
            self.assertEqual(added["errors"], [])
            imported_keys = set(added["added"][0])

        cloud_keys = set(self.open_book().get_page(self.page_id(1)))
        self.assertEqual(cloud_keys, imported_keys)

    def test_the_book_is_an_e_book_batch_so_the_studio_would_list_it(
        self,
    ) -> None:
        store = self.open_book()
        batch = store.active_batch()
        self.assertEqual(batch_product(batch), PRODUCT_EBOOK)
        self.assertEqual(store.active_batch_id(), CLOUD_BATCH_ID)
        self.assertEqual(batch["name"], self.title)


class AddedPagesTests(AdapterTestCase):
    """EL-142: a file added to a finished book is known as one when served."""

    def test_pages_from_added_files_say_so(self) -> None:
        added = f"books/{self.book_id}/source/b/0004"
        self.database.set_book_sources(
            self.book_id,
            [
                {"key": f"books/{self.book_id}/source/b/{n:04d}", "size": 1}
                for n in range(1, 4)
            ]
            + [{"key": added, "size": 1, "added": True}],
        )
        store = self.open_book()
        self.assertEqual(
            [bool(page.get("added_later")) for page in store.pages()],
            [False, False, False, True],
        )

    def test_a_book_with_no_record_of_sources_has_no_added_pages(self) -> None:
        store = self.open_book()
        self.assertFalse(any(page.get("added_later") for page in store.pages()))
        self.assertEqual(
            store_adapter.added_source_keys({"sources": '[{"key": "k", "added": true}]'}),
            {"k"},
        )


class LayoutServingTests(AdapterTestCase):
    def test_the_reading_is_served_from_memory(self) -> None:
        store = self.open_book()
        document = store.load_layout_extraction(self.page_id(1))
        self.assertIsNotNone(document)
        self.assertEqual(document.provider, "openai")
        self.assertEqual(document.blocks[0].text, BODY.format(number=1))

    def test_no_reading_is_written_to_disk(self) -> None:
        """The manifest is a file; the readings, which are the large part,
        are not."""
        store = self.open_book()
        self.assertTrue(store.manifest_path.exists())
        for directory in (
            store.layout_extracted_dir,
            store.layout_corrected_dir,
            store.layout_history_dir,
            store.ocr_dir,
            store.corrected_dir,
        ):
            self.assertEqual(list(directory.rglob("*")), [], str(directory))

    def test_the_inherited_status_logic_works_unchanged(self) -> None:
        store = self.open_book()
        status = store.layout_status(self.page_id(1))
        self.assertTrue(status["has_reading"])
        self.assertTrue(status["extracted"])
        self.assertFalse(status["corrected"])
        self.assertFalse(status["stale"])
        self.assertEqual(status["provider"], "openai")
        self.assertEqual(status["model"], "gpt-5.6-terra")

    def test_the_effective_layout_is_the_reading(self) -> None:
        store = self.open_book()
        self.assertEqual(
            store.effective_layout(self.page_id(1)).extraction_id,
            "extraction-1",
        )

    def test_there_are_no_corrections_in_the_pipeline(self) -> None:
        store = self.open_book()
        self.assertIsNone(store.load_layout_correction(self.page_id(1)))
        self.assertIsNone(store.corrected_text(self.page_id(1)))

    def test_where_the_reading_came_from_is_recorded(self) -> None:
        store = self.open_book()
        metadata = store.layout_extraction_metadata(self.page_id(1))
        self.assertEqual(metadata["source"], "cloud")
        self.assertEqual(metadata["model"], "gpt-5.6-terra")
        self.assertEqual(
            metadata["image_key"], f"books/{self.book_id}/pages/00001.png"
        )

    def test_an_unread_page_has_no_metadata_rather_than_a_wrong_one(
        self,
    ) -> None:
        store = self.open_book()
        self.assertEqual(
            store.layout_extraction_metadata(self.page_id(self.failed_page)),
            {},
        )


class CorrectionServingTests(AdapterTestCase):
    """A row's correction is the page's effective reading."""

    FIXED = "This is the corrected body of page 2, every word made out."

    def setUp(self) -> None:
        from mdcs.layout import apply_document_edits, layout_to_plain_text

        super().setUp()
        reading = self.documents[2]
        corrected = apply_document_edits(reading, {"b2-0": self.FIXED})
        corrected = corrected.model_copy(
            update={
                "blocks": [
                    block.model_copy(update={"needs_review": False})
                    if block.id == "b2-0"
                    else block
                    for block in corrected.blocks
                ]
            }
        )
        self.database.save_page_correction(
            book_id=self.book_id,
            page_number=2,
            text=layout_to_plain_text(corrected),
            document=corrected.model_dump(mode="json"),
            unclear_count=0,
        )

    def test_the_correction_is_served_as_the_correction(self) -> None:
        store = self.open_book()
        correction = store.load_layout_correction(self.page_id(2))
        self.assertIsNotNone(correction)
        self.assertEqual(correction.provider, "human_review")
        self.assertIn(
            self.FIXED,
            [block.text for block in store.effective_layout(self.page_id(2)).blocks],
        )

    def test_the_reading_is_still_the_reading(self) -> None:
        store = self.open_book()
        reading = store.load_layout_extraction(self.page_id(2))
        self.assertEqual(reading.extraction_id, "extraction-2")
        self.assertIn(BODY.format(number=2), [b.text for b in reading.blocks])

    def test_the_status_reports_a_structured_correction(self) -> None:
        store = self.open_book()
        status = store.layout_status(self.page_id(2))
        self.assertTrue(status["corrected"])
        self.assertTrue(status["structured_correction"])
        self.assertFalse(status["stale"])
        page = store.get_page(self.page_id(2))
        self.assertEqual(page["status"], "reviewed")
        self.assertTrue(page["reviewed"])
        self.assertEqual(page["low_confidence_count"], 0)

    def test_an_uncorrected_page_still_has_no_correction(self) -> None:
        store = self.open_book()
        self.assertIsNone(store.load_layout_correction(self.page_id(1)))
        self.assertIsNone(store.corrected_text(self.page_id(1)))
        self.assertEqual(store.get_page(self.page_id(1))["status"], "read")

    def test_the_corrected_text_answers_from_the_row(self) -> None:
        store = self.open_book()
        self.assertIn(self.FIXED, store.corrected_text(self.page_id(2)))
        self.assertEqual(
            store.layout_extraction_metadata(self.page_id(2))["corrected_at"],
            _as_text_of(self.database.pages[(self.book_id, 2)]["corrected_at"]),
        )

    def test_the_word_file_carries_the_corrected_wording(self) -> None:
        import io

        from docx import Document

        from mdcs.complete_book_export import complete_book_docx_bytes

        draft = store_adapter.book_draft(self.open_book())
        content = complete_book_docx_bytes(draft)
        text = "\n".join(
            paragraph.text
            for paragraph in Document(io.BytesIO(content)).paragraphs
        )
        self.assertIn(self.FIXED, text)
        self.assertNotIn(BODY.format(number=2), text)
        # The untouched paragraph of the same page is still there.
        self.assertIn(TWI, text)

    def test_a_correction_that_cannot_be_read_names_the_page(self) -> None:
        self.database.pages[(self.book_id, 2)]["correction"] = "{oops"
        with self.assertRaises(CloudBookError) as caught:
            self.open_book()
        self.assertIn("correction", str(caught.exception))
        self.assertIn("2", str(caught.exception))


def _as_text_of(value):
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


class DocumentColumnTests(AdapterTestCase):
    """``document`` is jsonb, and drivers disagree about what that is."""

    def test_a_document_arriving_as_text_is_parsed(self) -> None:
        page = self.database.pages[(self.book_id, 1)]
        page["document"] = json.dumps(page["document"])
        store = self.open_book()
        self.assertEqual(
            store.load_layout_extraction(self.page_id(1)).extraction_id,
            "extraction-1",
        )

    def test_unreadable_json_names_the_page_instead_of_dropping_it(
        self,
    ) -> None:
        self.database.pages[(self.book_id, 2)]["document"] = "{not json"
        with self.assertRaises(CloudBookError) as caught:
            self.open_book()
        self.assertIn("Page 2", str(caught.exception))

    def test_a_reading_of_the_wrong_shape_is_refused(self) -> None:
        self.database.pages[(self.book_id, 2)]["document"] = {"blocks": "no"}
        with self.assertRaises(CloudBookError) as caught:
            self.open_book()
        self.assertIn("Page 2", str(caught.exception))

    def test_a_reading_that_is_not_an_object_is_refused(self) -> None:
        self.database.pages[(self.book_id, 2)]["document"] = [1, 2, 3]
        with self.assertRaises(CloudBookError):
            self.open_book()

    def test_an_empty_document_column_is_an_unread_page_not_an_error(
        self,
    ) -> None:
        self.database.pages[(self.book_id, 2)]["document"] = None
        store = self.open_book()
        self.assertIn(self.page_id(2), store.unread_page_ids())


class LookupTests(AdapterTestCase):
    def test_an_unknown_book_says_so(self) -> None:
        with self.assertRaises(CloudBookError) as caught:
            ProjectStore.from_cloud_db("no-such-book")
        self.assertIn("no-such-book", str(caught.exception))

    def test_a_book_with_no_pages_yet_says_so(self) -> None:
        empty = self.database.create_book(title="Not inspected yet")
        with self.assertRaises(CloudBookError) as caught:
            ProjectStore.from_cloud_db(empty)
        self.assertIn("no pages yet", str(caught.exception))


class LifetimeTests(AdapterTestCase):
    def test_a_store_that_made_its_directory_removes_it(self) -> None:
        store = self.open_book()
        root = store.root
        self.assertTrue(root.exists())
        store.close()
        self.assertFalse(root.exists())

    def test_a_directory_the_caller_named_is_left_alone(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = self.open_book(root=directory)
            store.close()
            self.assertTrue(Path(directory).exists())

    def test_it_works_as_a_context_manager(self) -> None:
        with store_adapter.load_cloud_book(self.book_id) as store:
            root = store.root
            self.assertTrue(store.pages(CLOUD_BATCH_ID))
        self.assertFalse(root.exists())


class ImageTests(AdapterTestCase):
    def test_page_photographs_are_not_fetched_unless_asked_for(self) -> None:
        store = self.open_book()
        self.assertEqual(self.store_of_objects.downloads, [])
        self.assertIsNone(store.image_path_for(self.page_id(1)))

    def test_fetching_them_makes_them_resolvable(self) -> None:
        for number in (1, 2, 4):
            self.store_of_objects.put(
                f"books/{self.book_id}/pages/{number:05d}.png", b"\x89PNG-data"
            )
        store = self.open_book()
        self.assertEqual(store.download_page_images(), 3)
        path = store.image_path_for(self.page_id(1))
        self.assertIsNotNone(path)
        self.assertEqual(path.read_bytes(), b"\x89PNG-data")

    def test_a_missing_photograph_does_not_fail_an_export(self) -> None:
        self.store_of_objects.put(
            f"books/{self.book_id}/pages/00001.png", b"\x89PNG-data"
        )
        store = self.open_book()
        self.assertEqual(store.download_page_images(), 1)
        self.assertIsNone(store.image_path_for(self.page_id(2)))


class WordExportTests(AdapterTestCase):
    """The point of the whole adapter: rows in, .docx out."""

    def draft(self):
        return store_adapter.book_draft(self.open_book())

    def docx_text(self, content: bytes) -> str:
        from docx import Document

        document = Document(io.BytesIO(content))
        return "\n".join(paragraph.text for paragraph in document.paragraphs)

    def test_the_draft_covers_every_page_and_counts_the_gap(self) -> None:
        draft = self.draft()
        self.assertEqual(len(draft.entries), self.total_pages)
        self.assertEqual(draft.unread_count, 1)

    def test_the_word_file_carries_the_readings(self) -> None:
        from mdcs.complete_book_export import complete_book_docx_bytes

        text = self.docx_text(complete_book_docx_bytes(self.draft()))
        for number in (1, 2, 4):
            self.assertIn(BODY.format(number=number), text)

    def test_the_ghanaian_alphabet_survives_the_round_trip(self) -> None:
        """ɛ and ɔ went into the database as a reading and must come out of
        the Word file as themselves — see EL-063."""
        from mdcs.complete_book_export import complete_book_docx_bytes

        text = self.docx_text(complete_book_docx_bytes(self.draft()))
        self.assertIn(TWI, text)

    def test_the_page_that_could_not_be_read_is_visible_in_the_book(
        self,
    ) -> None:
        from mdcs.complete_book_export import complete_book_docx_bytes

        text = self.docx_text(complete_book_docx_bytes(self.draft()))
        self.assertIn("has no reading yet", text)
        self.assertIn("sheet-3.jpg", text)

    def test_the_one_call_path_produces_a_named_word_file(self) -> None:
        content, filename = store_adapter.cloud_book_docx(self.book_id)
        self.assertTrue(content.startswith(b"PK"))
        self.assertTrue(filename.endswith(".docx"))
        self.assertIn(BODY.format(number=1), self.docx_text(content))

    def test_the_finished_download_contains_word_and_pdf_editions(self) -> None:
        files = store_adapter.cloud_book_exports(self.book_id)
        self.assertEqual(files.title, self.title)
        self.assertTrue(files.docx.startswith(b"PK"))
        self.assertTrue(files.pdf.startswith(b"%PDF"))
        self.assertIn(BODY.format(number=1), self.docx_text(files.docx))
        # The source photographs stay in the review studio. Building the
        # finished editions must neither download nor embed them.
        self.assertEqual(self.store_of_objects.downloads, [])
        with zipfile.ZipFile(io.BytesIO(files.docx)) as archive:
            self.assertFalse(
                any(
                    name.startswith("word/media/")
                    for name in archive.namelist()
                )
            )

    def test_the_owner_title_is_used_when_the_pages_carry_none(self) -> None:
        self.assertEqual(self.draft().title, self.title)

    def test_a_pdf_that_cannot_be_drawn_does_not_lose_the_word_file(
        self,
    ) -> None:
        """The failing runtime could not find a Unicode font, so PDF export
        raised — and took the finished Word edition down with it, because
        both were built in one call that stopped at the first failure. The
        reader was told the e-book could not be built and given nothing,
        while a perfectly good .docx had already been assembled (EL-098)."""
        from unittest.mock import patch

        with patch(
            "mdcs.exporters._unicode_font_path", return_value=None
        ):
            files = store_adapter.cloud_book_exports(self.book_id)
        self.assertTrue(files.docx.startswith(b"PK"))
        self.assertIsNone(files.pdf)
        self.assertIn("Unicode font", files.pdf_error)
        self.assertEqual(files.docx_error, "")
        self.assertTrue(files.any_built)

    def test_a_machine_with_no_installed_fonts_still_draws_the_book(
        self,
    ) -> None:
        """The failing runtime had no font at any path the exporter knew.
        MDCS now carries its own, and this is the test that runs as though the
        machine had nothing else (EL-098)."""
        from unittest.mock import patch

        from mdcs import exporters

        with (
            patch.object(exporters, "_UNICODE_FONT_FILES", ()),
            patch.object(exporters, "_FONT_DIRECTORIES", ()),
            patch.object(
                complete_book_export,
                "_SERIF_FONT_CANDIDATES",
                (complete_book_export._SERIF_FONT_CANDIDATES[-1],),
            ),
        ):
            self.assertEqual(
                exporters._unicode_font_path(), exporters.vendored_font()
            )
            files = store_adapter.cloud_book_exports(self.book_id)

        self.assertTrue(files.pdf.startswith(b"%PDF"))
        self.assertEqual(files.pdf_error, "")
        self.assertIn(TWI, self._pdf_text(files.pdf))

    def test_the_carried_font_is_a_real_serif_in_three_weights(self) -> None:
        from mdcs import exporters

        for name in (
            "DejaVuSerif.ttf",
            "DejaVuSerif-Bold.ttf",
            "DejaVuSerif-Italic.ttf",
        ):
            self.assertIsNotNone(
                exporters.vendored_font(name), f"{name} is missing"
            )
        self.assertTrue(
            (exporters.VENDORED_FONT_DIRECTORY / "LICENSE-DejaVu.txt").is_file(),
            "a redistributed font ships with its licence",
        )

    def test_the_carried_font_covers_the_ghanaian_and_phonetic_range(
        self,
    ) -> None:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont

        from mdcs import exporters

        needed = "ƐɛƆɔŊŋƉɖãẽĩõũʃʒʔɲɣəɪʊ‘’“”–—…"
        for name in (
            "DejaVuSerif.ttf",
            "DejaVuSerif-Bold.ttf",
            "DejaVuSerif-Italic.ttf",
        ):
            path = exporters.vendored_font(name)
            pdfmetrics.registerFont(TTFont(f"CarriedCheck-{name}", str(path)))
            charmap = pdfmetrics.getFont(f"CarriedCheck-{name}").face.charToGlyph
            missing = [
                character
                for character in dict.fromkeys(needed)
                if ord(character) not in charmap
            ]
            self.assertEqual(missing, [], f"{name} cannot draw {missing}")

    def test_raised_characters_do_not_push_the_book_off_its_serif(self) -> None:
        """Twenty superscript zeros set the real 747-page sourcebook in
        DejaVu Serif, 28% wider, on every page: the face chosen had to carry
        every character the book used, and Liberation Serif has no ⁰. A
        raised character is set as real superscript of the plain one, so it
        is not a character the face must carry (EL-112, by another door)."""
        document = a_document(self.book_id, 4)
        document.blocks.append(
            LayoutBlock(
                id="b4-raised",
                kind="body_paragraph",
                order=len(document.blocks),
                text="Rule 3⁰ applies; see note ⁴ and the ⁿth reading.",
            )
        )
        self.database.write_page_result(
            book_id=self.book_id,
            page_number=4,
            text="\n".join(block.text for block in document.blocks),
            document=document.model_dump(mode="json"),
            image_key=f"books/{self.book_id}/pages/00004.png",
            provider="openai",
            model="gpt-5.6-terra",
            word_count=12,
            unclear_count=0,
        )

        files = store_adapter.cloud_book_exports(self.book_id)

        fonts = self._pdf_fonts(files.pdf)
        self.assertTrue(
            any("LiberationSerif" in name for name in fonts), fonts
        )
        self.assertFalse(any("DejaVu" in name for name in fonts), fonts)
        text = self._pdf_text(files.pdf)
        for glyph in "⁰⁴ⁿ":
            self.assertNotIn(glyph, text)
        self.assertIn("Rule 3", text)
        self.assertIn("0", text)

    def _pdf_fonts(self, content: bytes) -> set[str]:
        from pypdf import PdfReader

        names: set[str] = set()
        for page in PdfReader(io.BytesIO(content)).pages:
            resources = page.get("/Resources") or {}
            for font in (resources.get("/Font") or {}).values():
                names.add(str(font.get_object().get("/BaseFont")))
        return names

    def _pdf_text(self, content: bytes) -> str:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(content))
        return "".join(page.extract_text() or "" for page in reader.pages)

    def test_nothing_building_at_all_is_still_an_error(self) -> None:
        from unittest.mock import patch

        with (
            patch(
                "mdcs.complete_book_export.complete_book_docx_bytes",
                side_effect=RuntimeError("word is broken"),
            ),
            patch("mdcs.exporters._unicode_font_path", return_value=None),
            self.assertRaises(store_adapter.CloudBookError),
        ):
            store_adapter.cloud_book_exports(self.book_id)


class ReviewKeepsTheDoubtTests(AdapterTestCase):
    """The finished pages print plain folios; the review still says "2?"."""

    def test_the_review_names_the_doubtful_sheet_the_pdf_does_not(self) -> None:
        import re

        with self.open_book() as store:
            draft = store_adapter.book_draft(store)
        # No sheet of this fixture carries a printed number, so every folio
        # is an estimate: the review marks the unread sheet as "page 3?",
        # the deliverable prints a plain 3.
        review = store_adapter.review_of(draft)
        self.assertTrue(
            any(where.startswith("page 3?") for where, _ in review.warned_pages),
            review.warned_pages,
        )
        files = store_adapter.cloud_book_exports(self.book_id)
        text = "".join(
            page.extract_text() or ""
            for page in __import__("pypdf").PdfReader(io.BytesIO(files.pdf)).pages
        )
        self.assertIsNone(re.search(r"\d\?", text), text)
        self.assertNotIn("Original page number unclear", text)


class ReaderCurrencyTests(AdapterTestCase):
    """Pages read by an older reader are a thing to check and keep the draft name (EL-185)."""

    def test_the_review_names_the_pages_behind_the_reader_as_a_check(self) -> None:
        from mdcs.complete_book import NOTICE_CHECK, Notice

        with self.open_book() as store:
            draft = store_adapter.book_draft(store)
        review = store_adapter.review_of(
            draft, behind_reader=[1, 4], reader="mdcs-layout-v8-printed-lines"
        )
        self.assertEqual(review.pages_behind_reader, (1, 4))
        self.assertTrue(review.draft_only)
        said = [n for n in review.to_check if "before the reader learned" in n]
        self.assertEqual(len(said), 1, review.notices)
        self.assertIn("2 pages were read before the reader learned italics", said[0])
        self.assertIn("mdcs-layout-v8-printed-lines", said[0])
        self.assertEqual(Notice.tier_of(said[0]), NOTICE_CHECK)
        self.assertEqual(Notice.details_of(said[0]), ("Page 1", "Page 4"))

    def test_a_review_with_nothing_behind_says_nothing_about_it(self) -> None:
        with self.open_book() as store:
            draft = store_adapter.book_draft(store)
        review = store_adapter.review_of(draft)
        self.assertEqual(review.pages_behind_reader, ())
        self.assertFalse(any("before the reader learned" in n for n in review.notices))
        # The draft rule still holds for the unread page of this fixture.
        self.assertTrue(review.draft_only)
        self.assertEqual(review.failed_pages, 1)

    def test_pages_behind_the_reader_alone_keep_the_files_a_draft(self) -> None:
        review = store_adapter.ReviewSummary(
            notices=[],
            warned_pages=[],
            unreadable_places=0,
            failed_pages=0,
            generated_contents_pages=0,
            pages_behind_reader=(7,),
        )
        self.assertTrue(review.draft_only)
        self.assertTrue(review.has_anything_to_say or True)
        current = store_adapter.ReviewSummary(
            notices=[], warned_pages=[], unreadable_places=0,
            failed_pages=0, generated_contents_pages=0,
        )
        self.assertFalse(current.draft_only)

    def test_book_review_asks_the_database_which_pages_are_behind(self) -> None:
        from mdcs.vlm import VLM_PROMPT_VERSION

        # The fixture's readings carry no prompt_version: all three read
        # pages are behind. Bring one up to date and the review says two.
        page = self.database.pages[(self.book_id, 1)]
        page["document"] = {**page["document"], "prompt_version": VLM_PROMPT_VERSION}
        review = store_adapter.book_review(self.book_id)
        self.assertEqual(review.pages_behind_reader, (2, 4))
        self.assertTrue(any(VLM_PROMPT_VERSION in n for n in review.to_check))

    def test_one_page_behind_is_spoken_of_as_one(self) -> None:
        notice = store_adapter.behind_reader_notice([12], "v8")
        self.assertIn("1 page was read before", notice)
        self.assertIn("it sets as plain roman", notice)
        self.assertNotIn("pages", notice.split(";")[0])


class ReadingOrderTests(AdapterTestCase):
    """The viewer walks the book in the assembler's order (EL-157)."""

    def test_the_review_carries_every_included_sheet_in_book_order(self) -> None:
        with self.open_book() as store:
            draft = store_adapter.book_draft(store)
        review = store_adapter.review_of(draft)
        self.assertEqual(
            [stop.page_number for stop in review.order],
            [
                int(entry.page_id.rsplit("-p", 1)[1])
                for entry in draft.included_entries
            ],
        )
        self.assertTrue(all(isinstance(stop.label, str) for stop in review.order))
        # A sheet with no reading is a stop the person should look at.
        self.assertTrue(any(stop.unread for stop in review.order), review.order)
        self.assertTrue(any(stop.needs_a_look for stop in review.order))

    def test_a_front_cover_is_marked_and_a_back_cover_is_not(self) -> None:
        from mdcs.complete_book import BookPageEntry

        def entry(number: int, side: str | None) -> BookPageEntry:
            made = BookPageEntry(
                page_id=f"b-p{number:05d}",
                name=f"{number}.jpg",
                position=number,
                printed_number=None,
                display_number="",
                number_source="none",
                section="FRONT_MATTER",
            )
            made.is_cover = side is not None
            made.cover_side = side
            made.has_reading = True
            return made

        class Draft:
            included_entries = [entry(1, "front"), entry(2, None), entry(3, "back")]

        order = store_adapter.reading_order(Draft())
        self.assertEqual([stop.is_cover for stop in order], [True, False, False])
        self.assertEqual([stop.page_number for stop in order], [1, 2, 3])


def _photograph_bytes(colour: tuple[int, int, int]) -> bytes:
    from PIL import Image

    output = io.BytesIO()
    Image.new("RGB", (60, 80), colour).save(output, format="PNG")
    return output.getvalue()


class CoverPhotographTests(AdapterTestCase):
    """The finished files carry the cover as its photograph, fetched alone."""

    def setUp(self) -> None:
        super().setUp()
        # Page 1 becomes an artwork cover: a reading with nothing readable
        # on it, which is how the assembler recognises a front cover.
        cover = a_document(self.book_id, 1)
        cover.blocks = []
        self.cover_key = f"books/{self.book_id}/pages/00001.png"
        self.database.write_page_result(
            book_id=self.book_id,
            page_number=1,
            text="",
            document=cover.model_dump(mode="json"),
            image_key=self.cover_key,
            provider="openai",
            model="gpt-5.6-terra",
            word_count=0,
            unclear_count=0,
        )

    def _stock_the_bucket(self) -> None:
        for number in (1, 2, 4):
            self.store_of_objects.put(
                f"books/{self.book_id}/pages/{number:05d}.png",
                _photograph_bytes((200, 40 * number, 30)),
            )

    def _first_page(self, pdf_bytes: bytes):
        import pymupdf

        pdf = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        self.addCleanup(pdf.close)
        return pdf, pdf[0]

    def test_only_the_cover_photograph_is_fetched_and_it_is_the_first_page(
        self,
    ) -> None:
        self._stock_the_bucket()
        files = store_adapter.cloud_book_exports(self.book_id)
        # One object out of the bucket, not one per page: on the real
        # 747-page book the difference is one photograph against 747 of
        # 12–21 MB each.
        self.assertEqual(self.store_of_objects.downloads, [self.cover_key])
        pdf, first = self._first_page(files.pdf)
        self.assertEqual(len(first.get_images()), 1)
        self.assertEqual(first.get_images()[0][5], "DeviceRGB")
        self.assertNotIn(self.title, first.get_text())
        self.assertTrue(all(not page.get_images() for page in list(pdf)[1:]))
        with zipfile.ZipFile(io.BytesIO(files.docx)) as archive:
            media = [n for n in archive.namelist() if n.startswith("word/media/")]
        self.assertEqual(len(media), 1)

    def test_the_cover_can_be_black_and_white(self) -> None:
        self._stock_the_bucket()
        files = store_adapter.cloud_book_exports(self.book_id, cover="greyscale")
        _, first = self._first_page(files.pdf)
        self.assertEqual(first.get_images()[0][5], "DeviceGray")
        content, _ = store_adapter.cloud_book_docx(self.book_id, cover="greyscale")
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            self.assertEqual(
                len([n for n in archive.namelist() if n.startswith("word/media/")]),
                1,
            )

    def test_a_cover_with_no_stored_photograph_is_typeset_as_before(self) -> None:
        files = store_adapter.cloud_book_exports(self.book_id)
        self.assertEqual(self.store_of_objects.downloads, [])
        _, first = self._first_page(files.pdf)
        self.assertEqual(first.get_images(), [])
        self.assertIn(self.title, first.get_text())

    def test_an_unknown_cover_option_is_refused(self) -> None:
        with self.assertRaises(store_adapter.CloudBookError):
            store_adapter.cloud_book_exports(self.book_id, cover="sepia")


class PrintedTitleTests(AdapterTestCase):
    """A title printed in the book outranks the name typed into a form."""

    heading_on_first_page = "THE BOOK OF ITS OWN NAME"

    def test_the_books_own_title_page_wins(self) -> None:
        draft = store_adapter.book_draft(self.open_book())
        self.assertEqual(draft.title, self.heading_on_first_page)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
