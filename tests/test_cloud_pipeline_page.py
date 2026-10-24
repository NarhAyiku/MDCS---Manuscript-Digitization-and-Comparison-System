from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

#: The application entry point, as an absolute path.
#:
#: ``AppTest.from_file("app.py")`` resolved against the working directory
#: until Streamlit 1.63 and resolves against the file that calls it from
#: 1.63 onwards — which is this one, in ``tests/``, where there is no
#: ``app.py``. Either way a suite whose result depends on the interpreter's
#: working directory is one nobody can trust (EL-117).
APP_SCRIPT = str(Path(__file__).resolve().parent.parent / "app.py")



sys.path.insert(0, str(Path(__file__).resolve().parent))

from cloud_fakes import FakeDatabase, FakeObjectStore  # noqa: E402

from mdcs.cloud import (  # noqa: E402
    ingest,
    library,
    objects,
    progress_view,
    store_adapter,
)
from mdcs.pages import cloud_pipeline  # noqa: E402

CLOUD_ENVIRONMENT = {
    "MDCS_OBJECT_STORE_BUCKET": "mdcs-pages",
    "MDCS_OBJECT_STORE_ENDPOINT": "https://account.r2.cloudflarestorage.com",
    "MDCS_OBJECT_STORE_ACCESS_KEY_ID": "key",
    "MDCS_OBJECT_STORE_SECRET_ACCESS_KEY": "secret",
    "MDCS_DATABASE_URL": "postgresql://x/y",
}


def page_script() -> None:
    from mdcs.pages import cloud_pipeline

    cloud_pipeline.render()


class UnconfiguredTests(unittest.TestCase):
    """A deployment that has not adopted the pipeline loses nothing."""

    def test_the_page_explains_what_is_missing_and_offers_no_controls(
        self,
    ) -> None:
        with patch.dict(os.environ, {"MDCS_LOAD_DOTENV": "0"}, clear=True):
            app = AppTest.from_function(page_script, default_timeout=30).run()
        self.assertEqual(list(app.exception), [])
        notice = app.info[0].value
        self.assertIn("MDCS_OBJECT_STORE_BUCKET", notice)
        self.assertIn("MDCS_DATABASE_URL", notice)
        self.assertEqual(list(app.text_input), [])

    def test_a_bucket_without_a_database_is_still_unconfigured(self) -> None:
        with patch.dict(
            os.environ,
            {
                "MDCS_LOAD_DOTENV": "0",
                "MDCS_OBJECT_STORE_BUCKET": "mdcs-pages",
            },
            clear=True,
        ):
            app = AppTest.from_function(page_script, default_timeout=30).run()
        self.assertIn("MDCS_DATABASE_URL", app.info[0].value)
        self.assertNotIn("MDCS_OBJECT_STORE_BUCKET", app.info[0].value)


class ConfiguredTests(unittest.TestCase):
    def setUp(self) -> None:
        self.database = FakeDatabase()
        self.store = FakeObjectStore()
        self.environment = patch.dict(
            os.environ, {**CLOUD_ENVIRONMENT, "MDCS_LOAD_DOTENV": "0"}
        )
        self.environment.start()
        self.patchers = [
            patch.object(ingest, "db", self.database),
            patch.object(ingest, "objects", self.store),
            patch.object(cloud_pipeline, "db", self.database),
            patch.object(store_adapter, "db", self.database),
            patch.object(store_adapter, "objects", self.store),
            patch.object(progress_view, "db", self.database),
            patch.object(progress_view, "objects", self.store),
            patch.object(library, "db", self.database),
            patch.object(library, "objects", self.store),
        ]
        for patcher in self.patchers:
            patcher.start()
        # The schema check runs once per process; each test is a process
        # of its own as far as that is concerned.
        cloud_pipeline._SCHEMA_READY = False

    def tearDown(self) -> None:
        for patcher in reversed(self.patchers):
            patcher.stop()
        self.environment.stop()

    def run_app(self) -> AppTest:
        app = AppTest.from_function(page_script, default_timeout=30).run()
        self.assertEqual(list(app.exception), [])
        return app

    def test_a_configured_deployment_offers_a_book_to_start(self) -> None:
        app = self.run_app()
        self.assertEqual(list(app.info), [])
        self.assertTrue(app.text_input)
        self.assertIn("Detect from the page", app.selectbox[0].options)

    def test_naming_a_book_creates_it_before_anything_is_uploaded(
        self,
    ) -> None:
        app = self.run_app()
        app.text_input[0].set_value("Kasa Bi")
        app.selectbox[0].set_value("akan_twi")
        app.button[0].click().run()

        self.assertEqual(len(self.database.books), 1)
        book = list(self.database.books.values())[0]
        self.assertEqual(book["title"], "Kasa Bi")
        self.assertEqual(book["language"], "akan_twi")
        self.assertEqual(book["status"], "awaiting_upload")
        self.assertEqual(self.store.contents, {})

    def test_a_book_awaiting_its_files_is_shown_the_upload_panel(self) -> None:
        app = self.run_app()
        app.text_input[0].set_value("Kasa Bi")
        app.button[0].click().run()
        self.assertEqual(list(app.exception), [])
        # The panel itself is an iframe, which the test harness cannot
        # look inside, so what is asserted is the promise made beside it.
        self.assertTrue(
            any(
                "Leave this panel on screen" in element.value
                for element in app.caption
            ),
            [element.value for element in app.caption],
        )

    def test_an_existing_book_is_listed_to_be_opened(self) -> None:
        self.database.create_book(title="An Earlier Book")
        app = self.run_app()
        labels = [button.label for button in app.button]
        self.assertTrue(
            any("An Earlier Book" in label for label in labels), labels
        )

    def test_a_book_that_vanished_does_not_wedge_the_page(self) -> None:
        app = self.run_app()
        app.session_state["cloud_open_book_id"] = "book-that-was-deleted"
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertTrue(app.text_input)

    def test_an_unavailable_database_becomes_an_error_not_a_loading_loop(
        self,
    ) -> None:
        app = AppTest.from_function(page_script, default_timeout=30)
        app.session_state["cloud_open_book_id"] = "book-1"
        with patch.object(
            self.database,
            "get_book",
            side_effect=RuntimeError("connection timed out"),
        ):
            app.run()

        self.assertEqual(list(app.exception), [])
        self.assertIn("did not answer", app.error[0].value)
        self.assertIn("timed out", app.error[0].value)
        self.assertIn(
            "Try the book library again",
            [button.label for button in app.button],
        )


class DownloadTests(ConfiguredTests):
    """A cloud-read book has to be able to leave the pipeline."""

    def a_read_book(self) -> str:
        from mdcs.cloud import db as cloud_db
        from mdcs.layout import LayoutBlock, LayoutDocument

        book_id = self.database.create_book(title="Kasa Bi")
        self.database.create_page_stubs(
            book_id,
            [cloud_db.PageStub(page_number=1, source_key="k", source_index=0)],
        )
        document = LayoutDocument(
            page_id=f"{book_id}-p00001",
            source_sha256="0" * 64,
            extraction_id="extraction-1",
            provider="openai",
            model="gpt-5.6-terra",
            created_at="2026-08-30T00:00:00+00:00",
            blocks=[
                LayoutBlock(
                    id="b1",
                    kind="body_paragraph",
                    order=0,
                    text="Nkyerɛkyerɛmu a ɛdi kan.",
                )
            ],
        )
        self.database.write_page_result(
            book_id=book_id,
            page_number=1,
            text="Nkyerɛkyerɛmu a ɛdi kan.",
            document=document.model_dump(mode="json"),
            provider="openai",
            model="gpt-5.6-terra",
            word_count=4,
        )
        self.database.set_book_status(book_id, "complete", total_pages=1)
        return book_id

    def test_a_book_with_nothing_read_is_not_offered_for_download(
        self,
    ) -> None:
        book_id = self.database.create_book(title="Not read yet")
        self.database.set_book_status(book_id, "reading", total_pages=3)
        app = AppTest.from_function(page_script, default_timeout=30)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertNotIn(
            "Prepare the book-ready files",
            [button.label for button in app.button],
        )

    def test_a_read_book_offers_the_word_file(self) -> None:
        book_id = self.a_read_book()
        app = AppTest.from_function(page_script, default_timeout=30)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()
        self.assertEqual(list(app.exception), [])
        labels = [button.label for button in app.button]
        self.assertIn("Prepare the book-ready files", labels)
        captions = " ".join(caption.value for caption in app.caption)
        self.assertIn("clean typeset pages only", captions)
        self.assertIn("not placed inside the Word or PDF", captions)
        self.assertFalse(
            any("photograph" in toggle.label.lower() for toggle in app.toggle)
        )

    def test_unclear_words_are_not_silently_called_publication_final(
        self,
    ) -> None:
        book_id = self.a_read_book()
        self.database.pages[(book_id, 1)]["unclear_count"] = 2
        app = AppTest.from_function(page_script, default_timeout=30)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()

        self.assertEqual(list(app.exception), [])
        self.assertTrue(app.warning)
        self.assertIn("2 text sections", app.warning[0].value)
        self.assertIn("layout is ready", app.warning[0].value)

    def test_pressing_it_hands_over_the_finished_word_file(self) -> None:
        """The bytes are checked in tests/test_cloud_store_adapter.py; what
        this proves is that the page really builds the book rather than
        offering a button that does something else."""
        book_id = self.a_read_book()
        app = AppTest.from_function(page_script, default_timeout=60)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()
        build = next(
            button
            for button in app.button
            if button.label == "Prepare the book-ready files"
        )
        build.click().run()

        self.assertEqual(list(app.exception), [])
        downloads = app.get("download_button")
        self.assertTrue(downloads, "no download was offered")
        # The name comes from the assembled draft's own title, so it is
        # evidence that the export ran on this book's rows.
        self.assertEqual(
            [download.label for download in downloads],
            ["Download for editing (Word)", "Download to read or print (PDF)"],
        )
        self.assertTrue(all(download.proto.url for download in downloads))

    def test_the_word_file_is_offered_first_as_the_one_to_edit(self) -> None:
        """The book's author revises the next edition in Word; a PDF cannot
        be edited without retyping it (owner review, 2026-10-07). So Word is
        the first button and the primary one, the PDF the second and plain,
        and a line says which is which."""
        book_id = self.a_read_book()
        app = AppTest.from_function(page_script, default_timeout=60)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()
        next(
            button
            for button in app.button
            if button.label == "Prepare the book-ready files"
        ).click().run()
        self.assertEqual(list(app.exception), [])
        word, pdf = app.get("download_button")
        self.assertEqual(word.label, "Download for editing (Word)")
        self.assertEqual(word.proto.type, "primary")
        self.assertEqual(pdf.label, "Download to read or print (PDF)")
        self.assertEqual(pdf.proto.type, "secondary")
        captions = " ".join(caption.value for caption in app.caption)
        self.assertIn("Revise the book in the Word file", captions)
        self.assertIn("fixed copy for reading", captions)

    def test_the_viewer_opens_on_the_first_page_in_the_book_s_own_order(
        self,
    ) -> None:
        # The review is built on this draw and the viewer under it reads
        # the book's order off it: the label names the printed page, the
        # sheet, and the place in the book (EL-157).
        book_id = self.a_read_book()
        app = AppTest.from_function(page_script, default_timeout=60)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()
        self.assertEqual(list(app.exception), [])
        shown = " ".join(element.value for element in app.markdown)
        self.assertIn("sheet 1", shown)
        self.assertIn("1 of 1", shown)
        captions = " ".join(caption.value for caption in app.caption)
        self.assertNotIn("sheet order for now", captions)
        self.assertEqual(self.database.recent_page_queries, [])
        self.assertEqual(self.database.page_lookups, [[1]])

    def test_a_book_that_cannot_be_assembled_says_so(self) -> None:
        # The check before download is the assembly itself, so a book that
        # cannot be assembled is found out on the first draw — before any
        # button is pressed — and nothing is offered (EL-123).
        book_id = self.a_read_book()
        self.database.pages[(book_id, 1)]["document"] = "{not json"
        app = AppTest.from_function(page_script, default_timeout=60)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertNotIn(
            "Prepare the book-ready files",
            [button.label for button in app.button],
        )
        self.assertEqual(list(app.get("download_button")), [])
        self.assertIn("could not be built", app.error[0].value)
        self.assertIn("not offered for download", app.error[0].value)


class ReadingCurrencyTests(DownloadTests):
    """Pages read by an older reader are counted, priced and offered again (EL-185)."""

    def open_book(self, book_id: str) -> AppTest:
        app = AppTest.from_function(page_script, default_timeout=30)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()
        self.assertEqual(list(app.exception), [])
        return app

    def reread_buttons(self, app: AppTest) -> list:
        return [
            button for button in app.button if button.label.startswith("Read ")
            and button.label.endswith(" again")
            and "could not be read" not in button.label
        ]

    def test_a_page_read_before_the_version_was_recorded_is_counted_and_priced(
        self,
    ) -> None:
        from mdcs.cost import REREAD_USD_PER_PAGE
        from mdcs.vlm import VLM_PROMPT_VERSION

        book_id = self.a_read_book()  # its document carries no prompt_version
        app = self.open_book(book_id)
        captions = [caption.value for caption in app.caption]
        said = [c for c in captions if "before the reader learned" in c]
        self.assertEqual(len(said), 1, captions)
        self.assertIn("1 page was read before the reader learned italics", said[0])
        self.assertIn(VLM_PROMPT_VERSION, said[0])
        self.assertIn(f"${REREAD_USD_PER_PAGE:,.2f}", said[0])
        buttons = self.reread_buttons(app)
        self.assertEqual([b.label for b in buttons], ["Read that page again"])
        # Nothing was sent back by merely looking.
        self.assertEqual(self.database.pages[(book_id, 1)]["status"], "done")
        self.assertEqual(self.database.books[book_id]["status"], "complete")

    def test_pressing_the_button_requeues_the_pages_and_restarts_the_book(
        self,
    ) -> None:
        book_id = self.a_read_book()
        app = self.open_book(book_id)
        # The redraw after the click polls the stage machine, which in this
        # harness has no workers to hand the book to; it is held still so
        # the state the button left can be seen.
        with patch.object(progress_view.ingest, "advance_book", return_value="left") as advanced:
            self.reread_buttons(app)[0].click().run()
        self.assertEqual(list(app.exception), [])
        # The existing dispatch is what reads the pages: the redraw asked it.
        self.assertTrue(advanced.called)
        page = self.database.pages[(book_id, 1)]
        self.assertEqual(page["status"], "pending")
        # The old reading stays on the page until a new one is written.
        self.assertEqual(page["text"], "Nkyerɛkyerɛmu a ɛdi kan.")
        self.assertIsNotNone(page["document"])
        self.assertEqual(self.database.books[book_id]["status"], "ready")
        progress = self.database.book_progress(book_id)
        self.assertEqual((progress.pending, progress.done), (1, 0))

    def test_a_book_read_by_the_current_reader_is_offered_nothing(self) -> None:
        from mdcs.vlm import VLM_PROMPT_VERSION

        book_id = self.a_read_book()
        page = self.database.pages[(book_id, 1)]
        page["document"] = {**page["document"], "prompt_version": VLM_PROMPT_VERSION}
        app = self.open_book(book_id)
        self.assertFalse(
            [c.value for c in app.caption if "before the reader learned" in c.value]
        )
        self.assertEqual(self.reread_buttons(app), [])

    def test_a_versionless_reading_whose_blocks_are_aligned_is_current(
        self,
    ) -> None:
        # The 2026-10-22 re-read of the sourcebook: no version recorded,
        # but every block carries the alignment only the current reader
        # writes. Nothing is offered for it.
        book_id = self.a_read_book()
        page = self.database.pages[(book_id, 1)]
        blocks = [{**block, "alignment": "justify"} for block in page["document"]["blocks"]]
        page["document"] = {**page["document"], "blocks": blocks}
        self.assertIsNone(page["document"].get("prompt_version"))
        app = self.open_book(book_id)
        self.assertFalse(
            [c.value for c in app.caption if "before the reader learned" in c.value]
        )
        self.assertEqual(self.reread_buttons(app), [])

    def test_the_count_and_the_price_speak_of_many_pages(self) -> None:
        from mdcs.cloud import db as cloud_db
        from mdcs.cost import reread_estimate_usd

        book_id = self.a_read_book()
        self.database.create_page_stubs(
            book_id,
            [
                cloud_db.PageStub(page_number=n, source_key=f"k{n}", source_index=0)
                for n in (2, 3)
            ],
        )
        for n in (2, 3):
            self.database.write_page_result(
                book_id=book_id,
                page_number=n,
                text="Krataa",
                # Text without alignment and without a version: an old
                # reading. (A page of folios only would count as current.)
                document={
                    "schema_version": 1,
                    "blocks": [
                        {"id": "b", "kind": "body_paragraph", "order": 0, "text": "Krataa"}
                    ],
                },
                word_count=1,
            )
        self.database.set_book_status(book_id, "complete", total_pages=3)
        app = self.open_book(book_id)
        said = [c.value for c in app.caption if "before the reader learned" in c.value]
        self.assertIn("3 pages were read before the reader learned", said[0])
        self.assertIn(f"${reread_estimate_usd(3):,.2f}", said[0])
        self.assertEqual(
            [b.label for b in self.reread_buttons(app)], ["Read those 3 pages again"]
        )

    def test_a_failed_re_read_keeps_the_old_reading_and_shows_as_read(self) -> None:
        book_id = self.a_read_book()
        self.database.requeue_pages(book_id, [1])
        self.database.mark_page_running(book_id, 1)
        self.database.write_page_failure(
            book_id=book_id, page_number=1, error="the service timed out"
        )
        page = self.database.pages[(book_id, 1)]
        self.assertEqual(page["status"], "done")
        self.assertEqual(page["text"], "Nkyerɛkyerɛmu a ɛdi kan.")
        self.assertEqual(self.database.book_progress(book_id).done, 1)
        self.database.set_book_status(book_id, "complete")
        app = self.open_book(book_id)
        warnings = " ".join(w.value for w in app.warning)
        self.assertIn("could not be read again", warnings)
        self.assertIn("the service timed out", warnings)
        self.assertIn("earlier reading is kept", warnings)


class AddingToABookTests(DownloadTests):
    """A finished book must be able to take the pages it is missing.

    The upload panel used to be drawn only for a book at
    ``awaiting_upload``. That is an iframe holding the person's chosen
    files, and Streamlit destroys an iframe it stops drawing — so the moment
    the book's status changed, every file still queued in the browser was
    thrown away. On a 700-file upload the status changed at file 82
    (EL-097).
    """

    def open_at(self, book_id: str, **state) -> AppTest:
        app = AppTest.from_function(page_script, default_timeout=60)
        app.session_state["cloud_open_book_id"] = book_id
        for key, value in state.items():
            app.session_state[key] = value
        app.run()
        self.assertEqual(list(app.exception), [])
        return app

    def test_a_finished_book_offers_to_take_more_pages(self) -> None:
        app = self.open_at(self.a_read_book())
        self.assertIn(
            "Add more pages to this book",
            [button.label for button in app.button],
        )

    def test_the_panel_is_drawn_for_a_book_that_is_not_awaiting_upload(
        self,
    ) -> None:
        book_id = self.a_read_book()
        app = self.open_at(book_id, **{f"cloud_adding_to_{book_id}": True})
        captions = " ".join(caption.value for caption in app.caption)
        self.assertIn("onwards", captions)
        self.assertIn("Add more pages to this book", captions + " ".join(
            heading.value for heading in app.markdown
        ))

    def test_pressing_add_more_opens_the_panel_for_adding(self) -> None:
        """EL-142: the action opens the upload panel in its continuing
        mode — new places after the last page, placed by page number."""
        book_id = self.a_read_book()
        app = self.open_at(book_id)
        next(
            button
            for button in app.button
            if button.label == "Add more pages to this book"
        ).click().run()
        self.assertEqual(list(app.exception), [])
        self.assertTrue(app.session_state[f"cloud_adding_to_{book_id}"])
        self.assertIn(
            "### Add more pages to this book",
            [heading.value for heading in app.markdown],
        )
        self.assertIn(
            "onwards", " ".join(caption.value for caption in app.caption)
        )
        self.assertNotIn(
            "Add more pages to this book",
            [button.label for button in app.button],
        )

    def test_the_new_files_are_offered_slots_past_the_existing_pages(
        self,
    ) -> None:
        book_id = self.a_read_book()
        book = self.database.get_book(book_id)
        batch = str(book.get("upload_batch") or "")
        for slot in range(4):
            self.store.put(
                ingest.objects.source_key(book_id, batch, slot), b"page"
            )
        app = self.open_at(book_id, **{f"cloud_adding_to_{book_id}": True})
        payload = app.session_state["cloud_upload_payload"]
        self.assertEqual(payload["first_slot"], 4)
        # And the caption tells the person where the new pages will land.
        self.assertTrue(
            any("from page 5" in caption.value for caption in app.caption),
            [caption.value for caption in app.caption],
        )

    def test_files_left_out_of_the_book_are_named_and_can_be_added(
        self,
    ) -> None:
        book_id = self.a_read_book()
        book = self.database.get_book(book_id)
        batch = str(book.get("upload_batch") or "")
        # The book was planned from source "k"; these two arrived after.
        for slot in range(2):
            self.store.put(
                ingest.objects.source_key(book_id, batch, slot), b"page"
            )
        app = self.open_at(book_id)
        self.assertTrue(app.warning, "nothing said the book was short")
        self.assertIn("2 files you sent", app.warning[0].value)
        self.assertIn(
            "Add those 2 pages to the book",
            [button.label for button in app.button],
        )

    def test_a_complete_book_with_nothing_missing_says_nothing(self) -> None:
        book_id = self.a_read_book()
        self.database.pages[(book_id, 1)]["source_key"] = (
            ingest.objects.source_key(
                book_id, str(self.database.get_book(book_id)["upload_batch"]), 0
            )
        )
        self.store.put(self.database.pages[(book_id, 1)]["source_key"], b"page")
        app = self.open_at(book_id)
        self.assertEqual(
            [warning.value for warning in app.warning if "storage" in warning.value],
            [],
        )


class OrderOfRecoveryTests(DownloadTests):
    """Strays are folded in before more files are added, not after.

    Page numbers continue after the pages a book already has, so a source
    stored at slot 50 but planned *after* one stored at slot 90 would sit
    behind it in the finished book. The owner's damaged book is exactly
    this shape: 45 pages, 37 strays, and several hundred files still to
    come.
    """

    def test_pressing_add_more_plans_the_strays_first(self) -> None:
        book_id = self.a_read_book()
        batch = str(self.database.get_book(book_id)["upload_batch"])
        for slot in range(3):
            self.store.put(
                ingest.objects.source_key(book_id, batch, slot), b"page"
            )
        app = AppTest.from_function(page_script, default_timeout=60)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()
        with patch.object(ingest, "start_inspection") as inspection:
            next(
                button
                for button in app.button
                if button.label == "Add more pages to this book"
            ).click().run()
        self.assertEqual(list(app.exception), [])
        inspection.assert_called_once_with(book_id)
        self.assertEqual(
            self.database.get_book(book_id)["status"], "inspecting"
        )

    def test_a_healthy_book_is_not_disturbed_by_pressing_it(self) -> None:
        book_id = self.a_read_book()
        self.database.pages[(book_id, 1)]["source_key"] = (
            ingest.objects.source_key(
                book_id, str(self.database.get_book(book_id)["upload_batch"]), 0
            )
        )
        self.store.put(self.database.pages[(book_id, 1)]["source_key"], b"page")
        app = AppTest.from_function(page_script, default_timeout=60)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()
        with patch.object(ingest, "start_inspection") as inspection:
            next(
                button
                for button in app.button
                if button.label == "Add more pages to this book"
            ).click().run()
        self.assertEqual(list(app.exception), [])
        inspection.assert_not_called()
        self.assertEqual(
            self.database.get_book(book_id)["status"], "complete"
        )


class InterruptedUploadTests(DownloadTests):
    """A known short upload must not look like a finished e-book."""

    def _mark_interrupted(
        self,
        book_id: str,
        *,
        expected: int = 4,
        stored: int = 2,
        age_seconds: float = 900.0,
    ) -> None:
        self.store.put(
            objects.upload_marker_key(book_id, "stopped", "active"),
            json.dumps(
                {"expected": expected, "stored": stored, "failed": 0}
            ).encode("utf-8"),
            age_seconds=age_seconds,
        )

    def test_an_awaiting_book_asks_for_the_full_set_again(self) -> None:
        session = ingest.open_upload(title="Interrupted")
        for slot in range(2):
            self.store.put(
                objects.source_key(
                    session.book_id, session.upload_batch, slot
                ),
                b"page",
                age_seconds=600.0,
            )
        self._mark_interrupted(session.book_id)
        app = AppTest.from_function(page_script, default_timeout=60)
        app.session_state["cloud_open_book_id"] = session.book_id
        app.run()
        self.assertEqual(list(app.exception), [])
        warnings = " ".join(item.value for item in app.warning)
        self.assertIn("2 of 4 numbered file places", warnings)
        self.assertIn("has not started reading", warnings)

    def test_a_partial_terminal_book_hides_both_exports(self) -> None:
        book_id = self.a_read_book()
        book = self.database.get_book(book_id)
        for slot in range(2):
            self.store.put(
                objects.source_key(
                    book_id, str(book["upload_batch"]), slot
                ),
                b"page",
                age_seconds=600.0,
            )
        self._mark_interrupted(book_id)
        app = AppTest.from_function(page_script, default_timeout=60)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()
        self.assertEqual(list(app.exception), [])
        errors = " ".join(item.value for item in app.error)
        self.assertIn("partial book", errors)
        self.assertNotIn(
            "Prepare the book-ready files",
            [button.label for button in app.button],
        )

    def test_a_partial_terminal_book_offers_to_be_finished_in_place(self) -> None:
        """The owner's direction: continue from here, not start again."""
        book_id = self.a_read_book()
        book = self.database.get_book(book_id)
        for slot in range(2):
            self.store.put(
                objects.source_key(book_id, str(book["upload_batch"]), slot),
                b"page",
                age_seconds=600.0,
            )
        self._mark_interrupted(book_id)
        app = AppTest.from_function(page_script, default_timeout=60)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()
        self.assertEqual(list(app.exception), [])
        labels = [button.label for button in app.button]
        self.assertIn("Add missing pages", labels)
        self.assertNotIn("Add more pages to this book", labels)
        captions = " ".join(item.value for item in app.caption)
        self.assertNotIn("Starting clean is necessary", captions)

        app.button(key=f"cloud_finish_{book_id}").click().run()
        self.assertEqual(list(app.exception), [])
        payload = app.session_state["cloud_upload_payload"]
        self.assertTrue(payload["fill"])
        self.assertEqual(payload["expected"], 4)
        self.assertEqual(sorted(payload["stored"]), [0, 1])
        headings = " ".join(item.value for item in app.markdown)
        self.assertIn("Add missing pages", headings)

    def test_a_live_marker_cannot_make_a_partial_terminal_book_exportable(
        self,
    ) -> None:
        book_id = self.a_read_book()
        book = self.database.get_book(book_id)
        for slot in range(2):
            self.store.put(
                objects.source_key(
                    book_id, str(book["upload_batch"]), slot
                ),
                b"page",
                age_seconds=1.0,
            )
        self._mark_interrupted(book_id, age_seconds=1.0)
        app = AppTest.from_function(page_script, default_timeout=60)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertIn("partial book", " ".join(item.value for item in app.error))
        self.assertNotIn(
            "Prepare the book-ready files",
            [button.label for button in app.button],
        )

class CheckingTheUploadTests(InterruptedUploadTests):
    """Owner direction (2026-09-11): a way to ask again, and send the rest."""

    def _awaiting_book_missing_one(self) -> str:
        session = ingest.open_upload(title="Half sent")
        for slot in (0, 1, 3):
            self.store.put(
                objects.source_key(session.book_id, session.upload_batch, slot),
                b"page",
                age_seconds=600.0,
            )
        self._mark_interrupted(session.book_id, expected=4, stored=3)
        return session.book_id

    def _open(self, book_id: str) -> AppTest:
        app = AppTest.from_function(page_script, default_timeout=60)
        app.session_state["cloud_open_book_id"] = book_id
        return app.run()

    def _press(self, app: AppTest, fragment: str) -> AppTest:
        for button in app.button:
            if fragment in button.label:
                return button.click().run()
        raise AssertionError(
            f"no button matching {fragment!r} in {[b.label for b in app.button]}"
        )

    def test_the_upload_step_offers_the_check(self) -> None:
        app = self._open(self._awaiting_book_missing_one())
        self.assertEqual(list(app.exception), [])
        self.assertIn(
            "Check what reached storage", [b.label for b in app.button]
        )

    def test_the_check_names_the_places_that_are_still_empty(self) -> None:
        app = self._press(
            self._open(self._awaiting_book_missing_one()),
            "Check what reached storage",
        )
        self.assertEqual(list(app.exception), [])
        warnings = " ".join(item.value for item in app.warning)
        self.assertIn("3 of 4 file places are filled", warnings)
        # Slot 2 is page 3 — the person is told the page, not the slot.
        self.assertIn("page 3", warnings)

    def test_the_check_says_so_when_everything_arrived(self) -> None:
        session = ingest.open_upload(title="All there")
        for slot in range(4):
            self.store.put(
                objects.source_key(session.book_id, session.upload_batch, slot),
                b"page",
                age_seconds=1.0,
            )
        # Still marked live, so the book stays on the upload step rather
        # than moving on to counting its pages while the answer is read.
        self._mark_interrupted(
            session.book_id, expected=4, stored=4, age_seconds=2.0
        )
        app = self._press(
            self._open(session.book_id), "Check what reached storage"
        )
        self.assertEqual(list(app.exception), [])
        self.assertEqual(list(app.exception), [])
        self.assertIn(
            "All 4 file places are filled",
            " ".join(item.value for item in app.success),
        )

    def test_the_check_points_at_the_panel_already_on_screen(self) -> None:
        # It reports and does not act. A second route to the same fill
        # could be pressed while the browser was still sending, which is
        # how an upload loses everything queued inside the panel (EL-097).
        app = self._press(
            self._open(self._awaiting_book_missing_one()),
            "Check what reached storage",
        )
        self.assertEqual(list(app.exception), [])
        captions = " ".join(item.value for item in app.caption)
        self.assertIn("press “Add missing pages”", captions)
        self.assertNotIn(
            "Send the 1 missing file(s)", [b.label for b in app.button]
        )

    def test_a_live_upload_is_reported_as_a_moving_picture(self) -> None:
        # The likeliest moment to press it is in the middle of the upload.
        session = ingest.open_upload(title="Still going")
        for slot in (0, 1):
            self.store.put(
                objects.source_key(session.book_id, session.upload_batch, slot),
                b"page",
                age_seconds=1.0,
            )
        self._mark_interrupted(
            session.book_id, expected=4, stored=2, age_seconds=2.0
        )
        app = self._press(
            self._open(session.book_id), "Check what reached storage"
        )
        self.assertEqual(list(app.exception), [])
        self.assertIn(
            "2 of 4 file places are filled",
            " ".join(item.value for item in app.warning),
        )
        self.assertIn(
            "still sending", " ".join(item.value for item in app.caption)
        )

    def test_the_check_does_not_read_or_plan_anything(self) -> None:
        book_id = self._awaiting_book_missing_one()
        before = dict(self.database.get_book(book_id))
        stored = dict(self.store.contents)
        app = self._press(
            self._open(book_id), "Check what reached storage"
        )
        self.assertEqual(list(app.exception), [])
        self.assertEqual(self.database.get_book(book_id)["status"], before["status"])
        self.assertEqual(set(self.store.contents), set(stored))


class AddMissingPagesPageTests(InterruptedUploadTests):
    """EL-144: the owner's "Add missing pages" after the internet cuts out."""

    def _awaiting(self, stored=(0, 1), expected: int = 4, manifest: bool = True) -> str:
        session = ingest.open_upload(title="Cut off")
        for slot in stored:
            self.store.put(
                objects.source_key(session.book_id, session.upload_batch, slot),
                b"page",
                age_seconds=600.0,
            )
        self._mark_interrupted(
            session.book_id, expected=expected, stored=len(stored)
        )
        if manifest:
            self.store.put(
                objects.upload_marker_key(session.book_id, "stopped", "manifest"),
                json.dumps(
                    {
                        "files": [
                            {"name": f"p{slot}.jpg", "size": 4, "slot": slot}
                            for slot in range(expected)
                        ]
                    }
                ).encode("utf-8"),
                age_seconds=600.0,
            )
        return session.book_id

    def _open(self, book_id: str) -> AppTest:
        app = AppTest.from_function(page_script, default_timeout=60)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()
        self.assertEqual(list(app.exception), [])
        return app

    def test_an_interrupted_book_offers_add_missing_pages(self) -> None:
        book_id = self._awaiting()
        app = self._open(book_id)
        labels = [button.label for button in app.button]
        self.assertIn("Add missing pages", labels)
        self.assertIn("Carry on without the 2 missing pages", labels)

    def test_the_panel_opens_with_forgiving_copy(self) -> None:
        book_id = self._awaiting()
        app = self._open(book_id)
        app.button(key=f"cloud_finish_{book_id}").click().run()
        self.assertEqual(list(app.exception), [])
        payload = app.session_state["cloud_upload_payload"]
        self.assertTrue(payload["fill"])
        self.assertEqual(len(payload["manifest"]), 4)
        self.assertIn(
            "Add missing pages", " ".join(item.value for item in app.markdown)
        )
        captions = " ".join(item.value for item in app.caption)
        self.assertIn("recognised by their name and size", captions)
        self.assertIn(
            "Carry on without the 2 missing pages",
            [button.label for button in app.button],
        )

    def test_a_book_from_before_manifests_keeps_the_exacting_copy(self) -> None:
        book_id = self._awaiting(manifest=False)
        app = self._open(book_id)
        app.button(key=f"cloud_finish_{book_id}").click().run()
        self.assertEqual(list(app.exception), [])
        captions = " ".join(item.value for item in app.caption)
        self.assertIn("before the system kept a list of file names", captions)

    def test_no_carry_on_when_nothing_is_missing(self) -> None:
        book_id = self._awaiting(stored=range(4))
        app = self._open(book_id)
        labels = [button.label for button in app.button]
        self.assertFalse(any(label.startswith("Carry on") for label in labels))
        self.assertNotIn("Add missing pages", labels)

    def test_carrying_on_lets_the_book_go_on(self) -> None:
        book_id = self._awaiting()
        app = self._open(book_id)
        # The page's poll may claim the book for inspection, which must not
        # start a real process from a test.
        with patch.object(ingest, "start_inspection") as inspection:
            app.button(key=f"cloud_carry_on_{book_id}").click().run()
            self.assertEqual(list(app.exception), [])
            if self.database.get_book(book_id)["status"] == "awaiting_upload":
                self.assertEqual(ingest.advance_book(book_id), "inspecting")
        inspection.assert_called_once_with(book_id)
        gaps = ingest.upload_gaps(
            book_id, str(self.database.get_book(book_id)["upload_batch"])
        )
        self.assertEqual((gaps.missing, gaps.waived), ((), (2, 3)))
        self.assertNotIn(
            "Add missing pages", [button.label for button in app.button]
        )

    def test_a_finished_book_carried_on_is_not_blocked_but_can_add_them(
        self,
    ) -> None:
        book_id = self.a_read_book()
        book = self.database.get_book(book_id)
        for slot in range(2):
            self.store.put(
                objects.source_key(book_id, str(book["upload_batch"]), slot),
                b"page",
                age_seconds=600.0,
            )
        self._mark_interrupted(book_id)
        ingest.carry_on_without_missing(book_id, str(book["upload_batch"]))
        app = self._open(book_id)
        self.assertNotIn("partial book", " ".join(item.value for item in app.error))
        self.assertIn(
            "carried on without 2 missing pages",
            " ".join(item.value for item in app.info),
        )
        labels = [button.label for button in app.button]
        self.assertIn("Add missing pages", labels)
        self.assertFalse(any(label.startswith("Carry on") for label in labels))


class PartialExportTests(DownloadTests):
    """Whichever edition built is handed over, and the other says why."""

    def test_a_missing_font_costs_the_pdf_and_not_the_word_file(self) -> None:
        book_id = self.a_read_book()
        app = AppTest.from_function(page_script, default_timeout=60)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()
        with patch("mdcs.exporters._unicode_font_path", return_value=None):
            next(
                button
                for button in app.button
                if button.label == "Prepare the book-ready files"
            ).click().run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(
            [download.label for download in app.get("download_button")],
            ["Download for editing (Word)"],
        )
        self.assertTrue(app.error)
        self.assertIn("PDF edition could not be built", app.error[0].value)
        self.assertIn("fonts-dejavu", app.error[0].value)


class SentencesThatCountTests(DownloadTests):
    """What the page says when there is exactly one of something.

    The owner's 1,104-page volume lost a single page and the page told
    them "1 page(s) could not be read. They stay in the book" — two lines
    above a block that had been pluralising properly all along.
    """

    def a_book_with_one_lost_page(self) -> str:
        book_id = self.a_read_book()
        from mdcs.cloud import db as cloud_db

        self.database.create_page_stubs(
            book_id,
            [cloud_db.PageStub(page_number=2, source_key="k2", source_index=1)],
        )
        self.database.write_page_failure(
            book_id=book_id,
            page_number=2,
            error="The online page reconstruction request failed.",
        )
        self.database.set_book_status(book_id, "complete", total_pages=2)
        return book_id

    def captions_of(self, app) -> str:
        return "\n".join(
            element.value for element in app.caption if element.value
        )

    def test_one_lost_page_is_spoken_of_as_one(self) -> None:
        app = AppTest.from_function(page_script, default_timeout=60)
        app.session_state["cloud_open_book_id"] = self.a_book_with_one_lost_page()
        app.run()
        self.assertEqual(list(app.exception), [])

        said = self.captions_of(app)
        self.assertIn("1 page could not be read.", said)
        self.assertIn("It stays in the book as a marked gap", said)

    def test_this_page_never_speaks_in_bracketed_plurals(self) -> None:
        """`page(s)` is the shape of a sentence that was not written for the
        number it is about to be given.

        Scoped to what this page says in its own voice. The bullets under
        "Before you download" are the assembler's notices, written in
        `mdcs.complete_book`, which still has about a dozen of these — a
        separate change, in a file this one does not touch.
        """

        app = AppTest.from_function(page_script, default_timeout=60)
        app.session_state["cloud_open_book_id"] = self.a_book_with_one_lost_page()
        app.run()
        for element in list(app.caption) + list(app.warning):
            self.assertNotIn("page(s)", element.value or "")
            self.assertNotIn("file(s)", element.value or "")


class WhoseBooksAreListedTests(ConfiguredTests):
    """A visitor with no usable identity must be shown nothing, not everything.

    ``db.list_books(owner_id=None)`` means "every book, whoever owns it".
    That is deliberate and right for a laptop with no sign-in, and it was
    also what this page fell back to when ``current_user()`` returned a
    record with no ``id`` — which on a deployment with accounts would have
    shown one person's manuscripts to another.
    """

    def test_a_signed_in_visitor_sees_only_their_own_books(self) -> None:
        self.database.create_book(title="Mine", owner_id="user-1")
        self.database.create_book(title="Somebody else's", owner_id="user-2")
        with patch.object(
            cloud_pipeline, "current_user", lambda: {"id": "user-1"}
        ):
            app = self.run_app()
        labels = " ".join(button.label for button in app.button)
        self.assertIn("Mine", labels)
        self.assertNotIn("Somebody else's", labels)

    def test_an_identity_that_did_not_arrive_sees_nothing(self) -> None:
        self.database.create_book(title="Somebody else's", owner_id="user-2")
        with patch.object(cloud_pipeline, "current_user", lambda: {}):
            with patch.object(cloud_pipeline, "auth_configured", lambda: True):
                app = self.run_app()
        labels = " ".join(button.label for button in app.button)
        self.assertNotIn("Somebody else's", labels)

    def test_a_deployment_with_no_accounts_still_sees_its_own_work(self) -> None:
        # The laptop case. There is nobody to scope to, and hiding the work
        # would leave the page permanently empty.
        self.database.create_book(title="Local book")
        with patch.object(cloud_pipeline, "current_user", lambda: None):
            with patch.object(cloud_pipeline, "auth_configured", lambda: False):
                app = self.run_app()
        labels = " ".join(button.label for button in app.button)
        self.assertIn("Local book", labels)


class DeletingABookTests(DownloadTests):
    """A book can be removed from the list, and from its own page."""

    def files_of(self, book_id: str) -> list[str]:
        keys = [
            objects.source_key(book_id, "b", 0, "sheet.jpg"),
            objects.page_image_key(book_id, 1),
            objects.upload_marker_key(book_id, "visit", "done"),
        ]
        for key in keys:
            self.store.put(key, b"x")
        return keys

    def test_each_listed_book_carries_a_delete_control(self) -> None:
        first = self.a_read_book()
        second = self.database.create_book(title="Another")
        app = self.run_app()
        for book_id in (first, second):
            commit = app.button(key=f"cloud_book_delete_commit_{book_id}")
            self.assertTrue(commit.proto.disabled, "armed before confirming")
            self.assertIn("Delete", commit.label)

    def test_confirming_deletes_the_book_and_its_files(self) -> None:
        book_id = self.a_read_book()
        other = self.database.create_book(title="Another")
        mine = self.files_of(book_id)
        theirs = self.files_of(other)
        app = self.run_app()
        app.checkbox(key=f"cloud_book_delete_confirm_{book_id}").set_value(True).run()
        app.button(key=f"cloud_book_delete_commit_{book_id}").click().run()

        self.assertEqual(list(app.exception), [])
        self.assertNotIn(book_id, self.database.books)
        self.assertEqual(
            [key for key in self.database.pages if key[0] == book_id], []
        )
        for key in mine:
            self.assertNotIn(key, self.store.contents)
        self.assertIn(other, self.database.books)
        for key in theirs:
            self.assertIn(key, self.store.contents)
        self.assertTrue(app.success)
        self.assertIn("Kasa Bi was deleted", app.success[0].value)
        self.assertIn("3 stored files", app.success[0].value)
        self.assertNotIn("Kasa Bi", " ".join(b.label for b in app.button))

    def test_the_commit_button_alone_does_not_delete(self) -> None:
        """The confirmation is re-checked in Python, so a click that reaches
        the handler without the checkbox deletes nothing."""
        book_id = self.a_read_book()
        app = self.run_app()
        # The browser-facing half: without the tick there is nothing to
        # press. (AppTest will not simulate a click on a disabled widget,
        # which is why the Python half is proven separately below.)
        self.assertTrue(
            app.button(key=f"cloud_book_delete_commit_{book_id}").disabled
        )

        # The Python half: a button that reports itself pressed while the
        # checkbox reports itself unticked — which is what a tampered
        # widget payload looks like — still deletes nothing.
        deleted: list[str] = []

        def pressed_without_confirming() -> None:
            from unittest.mock import patch as _patch

            from mdcs.cloud import progress_view as view

            with _patch.object(view.st, "button", return_value=True), \
                    _patch.object(view.st, "checkbox", return_value=False):
                view.render_book_list(
                    [{"id": "book-9", "title": "Kasa Bi", "status": "complete"}],
                    on_open=lambda _: None,
                    on_delete=deleted.append,
                )

        AppTest.from_function(pressed_without_confirming, default_timeout=30).run()
        self.assertEqual(deleted, [])
        self.assertIn(book_id, self.database.books)

    def test_another_account_s_book_is_left_alone(self) -> None:
        book_id = self.database.create_book(title="Theirs", owner_id="user-2")
        with patch.object(
            cloud_pipeline, "current_user", lambda: {"id": "user-1"}
        ):
            app = self.run_app()
            # The list does not show it, so the id has to arrive the way a
            # tampered widget value would: straight into the handler.
            self.assertFalse(cloud_pipeline._remove_book(book_id))
        self.assertIn(book_id, self.database.books)
        self.assertNotIn("Theirs", " ".join(b.label for b in app.button))

    def test_a_bucket_that_refuses_keeps_the_book_and_says_so(self) -> None:
        book_id = self.a_read_book()

        def refuse(prefix: str, **_) -> int:
            raise objects.ObjectStoreError("the bucket said no")

        app = self.run_app()
        app.checkbox(key=f"cloud_book_delete_confirm_{book_id}").set_value(True).run()
        with patch.object(self.store, "delete_prefix", refuse):
            app.button(key=f"cloud_book_delete_commit_{book_id}").click().run()
        self.assertEqual(list(app.exception), [])
        self.assertIn(book_id, self.database.books)
        self.assertTrue(app.error)
        self.assertIn("could not be deleted", app.error[0].value)
        self.assertIn("still in the pipeline", app.error[0].value)

    def test_the_open_book_can_be_deleted_from_its_own_page(self) -> None:
        book_id = self.a_read_book()
        self.files_of(book_id)
        app = AppTest.from_function(page_script, default_timeout=30)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()
        app.checkbox(key=f"cloud_open_delete_confirm_{book_id}").set_value(True).run()
        app.button(key=f"cloud_open_delete_commit_{book_id}").click().run()

        self.assertEqual(list(app.exception), [])
        self.assertNotIn(book_id, self.database.books)
        self.assertNotIn("cloud_open_book_id", app.session_state)
        # Back on the list, with the form to start a new book.
        self.assertTrue(app.text_input)
        self.assertTrue(app.success)


class SchemaCheckTests(ConfiguredTests):
    """An older database gains the correction columns on the first draw."""

    def test_the_columns_are_checked_once_per_process(self) -> None:
        self.run_app()
        self.run_app()
        self.assertEqual(self.database.schema_checks, 1)

    def test_the_fidelity_columns_are_checked_with_the_others(self) -> None:
        # PR #31 shipped ensure_fidelity_columns and nothing called it, so
        # the first finished book drawn on the live database crashed on an
        # undefined column (EL-154). Every column the page reads is added
        # by the one guard.
        self.run_app()
        self.assertEqual(getattr(self.database, "fidelity_checks", 0), 1)
        self.assertEqual(getattr(self.database, "title_checks", 0), 1)

    def test_a_database_that_cannot_be_altered_is_reported_not_fatal(
        self,
    ) -> None:
        def refuse() -> None:
            raise RuntimeError("permission denied for table mdcs_pages")

        with patch.object(self.database, "ensure_correction_columns", refuse):
            app = self.run_app()
        self.assertTrue(app.warning)
        self.assertIn("schema.sql", app.warning[0].value)
        self.assertIn("permission denied", app.warning[0].value)
        # The page is still drawn.
        self.assertTrue(app.text_input)
        self.assertFalse(cloud_pipeline._SCHEMA_READY)


class StudioIsUnchangedTests(unittest.TestCase):
    """The studio must look exactly as it did where nothing is configured."""

    def setUp(self) -> None:
        self.project = tempfile.TemporaryDirectory()

    def tearDown(self) -> None:
        self.project.cleanup()

    def _environment(self, environment: dict):
        """The deployment's whole environment, for as long as it is needed.

        Every run of the app has to happen inside this: leaving it between
        runs silently changes the deployment out from under the person, and
        the second run answers a different question from the first.
        """
        return patch.dict(
            os.environ,
            {
                "MDCS_LOAD_DOTENV": "0",
                "MDCS_PROJECT_DIR": self.project.name,
                **environment,
            },
            clear=True,
        )

    def _app(self, environment: dict) -> AppTest:
        with self._environment(environment):
            app = AppTest.from_file(APP_SCRIPT, default_timeout=60)
            app.query_params["app"] = "ebook"
            return app.run()

    def test_without_a_bucket_there_is_no_choice_to_make(self) -> None:
        app = self._app({})
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.title[0].value, "E-Book Studio")
        self.assertEqual(
            # The appearance control is the sidebar's own; the page adds none.
            [radio.label for radio in app.radio if radio.key != "theme_mode"],
            [],
            "an unconfigured deployment must see no new control",
        )

    def test_with_a_bucket_the_cloud_is_the_only_way(self) -> None:
        """The radio that offered "On this server" is gone (owner, 2026-10-08):
        a deployment with a bucket, a database and workers reads in the
        cloud, and nothing in the sidebar offers the slow route."""

        app = self._app(CLOUD_ENVIRONMENT)
        self.assertEqual(list(app.exception), [])
        self.assertNotIn(
            "Where should this book be read?",
            [radio.label for radio in app.radio],
        )
        self.assertEqual(app.title[0].value, "Cloud reading")

    def test_the_cloud_sidebar_has_no_empty_band_in_it(self) -> None:
        """Two rules with nothing between them read as something that failed
        to load, not as nothing to show.

        There is nothing between them because this view has nothing to put
        there: it draws no book list — its books are listed on its own page
        — and, since the owner had the "where should this be read" radio
        removed, no radio either.
        """

        app = self._app(CLOUD_ENVIRONMENT)
        self.assertEqual(list(app.exception), [])
        self.assertEqual(
            self.empty_bands(app), [], f"{self.sidebar_shape(app)}"
        )

    def test_the_studio_sidebar_has_none_either(self) -> None:
        """A deployment with no bucket sees the studio, which does have a
        list to divide off."""

        app = self._app({})
        self.assertEqual(list(app.exception), [])
        self.assertEqual(
            self.empty_bands(app), [], f"{self.sidebar_shape(app)}"
        )

    def sidebar_shape(self, app) -> str:
        return " ".join(type(element).__name__ for element in app.sidebar)

    def empty_bands(self, app) -> list:
        """Where one divider is followed immediately by another."""

        kinds = [type(element).__name__ for element in app.sidebar]
        self.assertIn("Divider", kinds, "the sidebar stopped dividing itself")
        return [
            index
            for index, (first, second) in enumerate(zip(kinds, kinds[1:]))
            if first == "Divider" and second == "Divider"
        ]



class FidelityTests(ConfiguredTests):
    """Every finished page beside its photograph, scored (mdcs.fidelity)."""

    def a_read_book_with_a_photograph(self) -> str:
        import io

        from PIL import Image, ImageDraw

        from mdcs.cloud import db as cloud_db
        from mdcs.layout import LayoutBlock, LayoutDocument

        book_id = self.database.create_book(title="Kasa Bi")
        self.database.create_page_stubs(
            book_id,
            [cloud_db.PageStub(page_number=1, source_key="k", source_index=0)],
        )
        # A photograph with twenty lines of "type" on it.
        image = Image.new("RGB", (800, 1100), (248, 246, 240))
        draw = ImageDraw.Draw(image)
        for index in range(20):
            y = 130 + index * 20
            draw.rectangle((110, y, 690, y + 11), fill=(28, 26, 22))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        self.store.put_bytes("photos/p1.png", buffer.getvalue())
        document = LayoutDocument(
            page_id=f"{book_id}-p00001",
            source_sha256="0" * 64,
            extraction_id="extraction-1",
            provider="openai",
            model="gpt-5.6-terra",
            created_at="2026-08-30T00:00:00+00:00",
            blocks=[
                LayoutBlock(
                    id="b1",
                    kind="body_paragraph",
                    order=0,
                    text="Nkyerɛkyerɛmu a ɛdi kan. " * 12,
                )
            ],
        )
        self.database.write_page_result(
            book_id=book_id,
            page_number=1,
            text="Nkyerɛkyerɛmu a ɛdi kan. " * 12,
            document=document.model_dump(mode="json"),
            image_key="photos/p1.png",
            provider="openai",
            model="gpt-5.6-terra",
            word_count=60,
        )
        self.database.set_book_status(book_id, "complete", total_pages=1)
        return book_id

    def test_the_check_waits_for_the_prepared_files(self) -> None:
        book_id = self.a_read_book_with_a_photograph()
        app = AppTest.from_function(page_script, default_timeout=60)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertNotIn(
            "Check every page against its photograph",
            [button.label for button in app.button],
        )
        captions = " ".join(caption.value for caption in app.caption)
        self.assertIn("Prepare the book-ready files first", captions)

    def test_every_page_is_measured_and_shown_beside_its_photograph(self) -> None:
        book_id = self.a_read_book_with_a_photograph()
        app = AppTest.from_function(page_script, default_timeout=120)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()
        app.button(key=f"cloud_build_docx_{book_id}").click().run()
        self.assertEqual(list(app.exception), [])
        prepared = app.session_state["cloud_prepared_book_files"]
        self.assertIn(f"{book_id}-p00001", prepared["pdf_pages"])

        app.button(key="cloud_fidelity_run").click().run()
        self.assertEqual(list(app.exception), [])

        stored = self.database.page_fidelity(book_id)
        self.assertEqual(sorted(stored), [1])
        payload = stored[1]
        self.assertIn("score", payload)
        self.assertEqual(payload["image_key"], "photos/p1.png")
        self.assertEqual(payload["photo"]["line_count"], 20)
        self.assertGreaterEqual(payload["finished"]["line_count"], 1)
        self.assertTrue(payload["notes"])

        captions = " ".join(caption.value for caption in app.caption)
        self.assertIn("1 pages measured", captions)
        # EL-160: the section's own page dropdown and photograph /
        # finished-page pair are gone. The viewer under the book is that
        # pair now, for whichever page is turned to, so what this asserts
        # is that the viewer shows the finished page rendered from the PDF
        # built a moment ago — not a selectbox that no longer exists.
        self.assertEqual(
            [box for box in app.selectbox if box.key == "cloud_fidelity_page"], []
        )
        finished = [
            image
            for image in app.get("image")
            if image.proto.imgs and image.proto.imgs[0].caption == "The finished page"
        ]
        self.assertEqual(len(finished), 1)


class StaleFinishedCopyTests(FidelityTests):
    """A fresh session still sees the finished page after a re-read moved
    the book's stamp from under the workers' stored copy (EL-182)."""

    FINISHED = "The finished page"
    STALE_LINE = "This page was prepared before your correction"
    EMPTY_LINE = "The finished page appears here once the book-ready files"

    def a_book_with_stored_files(self, *, stamp: str | None, with_pdf: bool = True) -> str:
        """A read book whose workers' record points at files in the bucket,
        built for ``stamp`` (``None`` means the book as it is now)."""
        from datetime import datetime, timezone

        book_id = self.a_read_book_with_a_photograph()
        self.database.save_page_fidelity(
            book_id,
            1,
            {"score": 87, "printed_number": 1, "notes": ["One line fewer than the photograph."]},
        )
        built_for = stamp if stamp is not None else self.database.book_content_stamp(book_id)
        record = {
            "stamp": built_for,
            "title": "Kasa Bi",
            "built_at": datetime.now(timezone.utc).isoformat(),
            "building_since": None,
            "pdf_key": None,
            "docx_key": None,
            "map_key": None,
            "pdf_error": "",
            "docx_error": "",
        }
        if with_pdf:
            files = store_adapter.cloud_book_exports(book_id)
            self.assertTrue(files.pdf)
            record["pdf_key"] = objects.prepared_key(book_id, built_for, "book.pdf")
            record["map_key"] = objects.prepared_key(book_id, built_for, "pages.json")
            self.store.put_bytes(record["pdf_key"], files.pdf)
            self.store.put_bytes(
                record["map_key"], json.dumps({"pdf_pages": dict(files.pdf_pages)}).encode()
            )
        self.database.set_prepared(book_id, record)
        return book_id

    def finished_images(self, app: AppTest) -> list:
        return [
            image
            for image in app.get("image")
            if image.proto.imgs and image.proto.imgs[0].caption == self.FINISHED
        ]

    def captions(self, app: AppTest) -> str:
        return " ".join(caption.value for caption in app.caption)

    def open_fresh(self, book_id: str) -> AppTest:
        app = AppTest.from_function(page_script, default_timeout=120)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()
        self.assertEqual(list(app.exception), [])
        return app

    def test_a_stale_stored_copy_is_fetched_once_and_shown_as_stale(self) -> None:
        book_id = self.a_book_with_stored_files(stamp="stamp-before-the-re-read")
        with patch.object(
            store_adapter, "stored_prepared_files", wraps=store_adapter.stored_prepared_files
        ) as fetched:
            app = self.open_fresh(book_id)
            self.assertEqual(len(self.finished_images(app)), 1)
            captions = self.captions(app)
            self.assertIn(self.STALE_LINE, captions)
            self.assertNotIn(self.EMPTY_LINE, captions)
            # The fidelity line under the finished page keeps the stored score.
            self.assertIn("87 of 100", captions)
            self.assertEqual(fetched.call_count, 1)
            # Only the PDF and its map are fetched for the viewer.
            self.assertIsNone(fetched.call_args.args[0].get("docx_key"))

            app.run()
            self.assertEqual(list(app.exception), [])
            self.assertEqual(len(self.finished_images(app)), 1)
            self.assertIn(self.STALE_LINE, self.captions(app))
            self.assertEqual(fetched.call_count, 1)
        held = app.session_state["cloud_last_finished_copy"]
        self.assertEqual(held["stamp"], "stamp-before-the-re-read")
        self.assertTrue(held["copy"].stale)

    def test_a_current_stored_copy_is_shown_as_before(self) -> None:
        book_id = self.a_book_with_stored_files(stamp=None)
        with patch.object(
            store_adapter, "stored_prepared_files", wraps=store_adapter.stored_prepared_files
        ) as fetched:
            app = self.open_fresh(book_id)
            self.assertEqual(len(self.finished_images(app)), 1)
            captions = self.captions(app)
            self.assertNotIn(self.STALE_LINE, captions)
            self.assertIn("87 of 100", captions)
            self.assertEqual(fetched.call_count, 1)
            app.run()
            self.assertEqual(fetched.call_count, 1)
        self.assertEqual(
            app.session_state["cloud_prepared_book_files"]["source"], "stored"
        )
        self.assertFalse(app.session_state["cloud_last_finished_copy"]["copy"].stale)

    def test_a_record_without_files_shows_no_finished_page(self) -> None:
        book_id = self.a_book_with_stored_files(
            stamp="stamp-before-the-re-read", with_pdf=False
        )
        with patch.object(
            store_adapter, "stored_prepared_files", wraps=store_adapter.stored_prepared_files
        ) as fetched:
            app = self.open_fresh(book_id)
            self.assertEqual(self.finished_images(app), [])
            self.assertIn(self.EMPTY_LINE, self.captions(app))
            self.assertEqual(fetched.call_count, 0)
        self.assertNotIn("cloud_last_finished_copy", app.session_state)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
