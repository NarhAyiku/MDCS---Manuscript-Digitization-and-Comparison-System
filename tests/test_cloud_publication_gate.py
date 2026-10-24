"""The double-check between a cloud book finishing and its files leaving.

UAT 2026-10-01, the owner's real 747-sheet book: the pipeline page offered
Word and PDF downloads on the strength of the book's status alone. The
assembler behind those files had already found eleven things worth saying —
sheets numbered out of order, sentences broken across sheets whose numbers
could not be read, photographed contents pages set aside — and had left a
note on 516 of the 747 sheets. None of it reached the screen, and the file
was called ``<title>.docx`` as if it were the book. The owner's requirement:
nothing that looks like a publication leaves without being double-checked.

These tests cover the three parts of that check, each on a small fake book
whose faults are planted on purpose: the notes are shown first; the
downloads stay disabled until the person ticks that they read them; and the
files are named ``-draft`` until then, or for as long as a page has no
reading at all (EL-123).

The harness is ``AppTest`` over the page function with the two cloud fakes,
as in ``tests/test_cloud_pipeline_page.py``. Widgets are armed with their
own ``.run()`` before they are used (EL-117).
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cloud_fakes import FakeDatabase, FakeObjectStore  # noqa: E402
from test_cloud_pipeline_page import CLOUD_ENVIRONMENT, page_script  # noqa: E402

from mdcs.cloud import db as cloud_db  # noqa: E402
from mdcs.cloud import (  # noqa: E402
    ingest,
    library,
    progress_view,
    store_adapter,
)
from mdcs.complete_book import (  # noqa: E402
    NOTICE_HANDLED,
    NOTICE_RECORD,
    BookDraft,
    BookPageEntry,
    Notice,
    PageItem,
    TocEntry,
)
from mdcs.layout import LayoutBlock, LayoutDocument  # noqa: E402
from mdcs.vlm import VLM_PROMPT_VERSION  # noqa: E402
from mdcs.pages import cloud_pipeline  # noqa: E402

SIGN_OFF = "I have read these notes and checked the pages they name"
PREPARE = "Prepare the book-ready files"


class GateCase(unittest.TestCase):
    """A configured deployment with one finished book, faults planted."""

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
        cloud_pipeline._SCHEMA_READY = False

    def tearDown(self) -> None:
        for patcher in reversed(self.patchers):
            patcher.stop()
        self.environment.stop()

    def a_book(
        self,
        *,
        pages: int = 2,
        unclear_on: tuple[int, ...] = (),
        failed: tuple[int, ...] = (),
        status: str = "complete",
        behind: tuple[int, ...] = (),
    ) -> str:
        """A read book. ``unclear_on`` plants a ``⟦unclear⟧`` in those sheets,
        which the assembler turns into a ``[...]`` and a note on the sheet;
        ``failed`` leaves those sheets with no reading at all; ``behind``
        leaves those sheets' readings without the reader's version, as every
        page read before 2026-10-06 is (EL-185)."""
        book_id = self.database.create_book(title="Kasa Bi")
        self.database.create_page_stubs(
            book_id,
            [
                cloud_db.PageStub(page_number=n, source_key="k", source_index=n - 1)
                for n in range(1, pages + 1)
            ],
        )
        for n in range(1, pages + 1):
            if n in failed:
                self.database.write_page_failure(
                    book_id=book_id,
                    page_number=n,
                    error="The photograph could not be read.",
                )
                continue
            gap = "⟦unclear⟧ " if n in unclear_on else ""
            text = f"Sheet {n} begins {gap}here and carries on to its end."
            document = LayoutDocument(
                page_id=f"{book_id}-p{n:05d}",
                source_sha256="0" * 64,
                extraction_id=f"extraction-{n}",
                provider="openai",
                model="gpt-5.6-terra",
                created_at="2026-08-30T00:00:00+00:00",
                prompt_version=None if n in behind else VLM_PROMPT_VERSION,
                blocks=[
                    LayoutBlock(
                        id=f"b{n}", kind="body_paragraph", order=0, text=text
                    )
                ],
            )
            self.database.write_page_result(
                book_id=book_id,
                page_number=n,
                text=text,
                document=document.model_dump(mode="json"),
                provider="openai",
                model="gpt-5.6-terra",
                word_count=len(text.split()),
                unclear_count=1 if n in unclear_on else 0,
            )
        self.database.set_book_status(book_id, status, total_pages=pages)
        return book_id

    def open(self, book_id: str) -> AppTest:
        app = AppTest.from_function(page_script, default_timeout=60)
        app.session_state["cloud_open_book_id"] = book_id
        app.run()
        self.assertEqual(list(app.exception), [])
        return app

    @staticmethod
    def notes(app: AppTest) -> str:
        """Everything the review says, whatever weight it was given."""
        pieces = [element.value for element in app.markdown]
        pieces += [element.value for element in app.caption]
        pieces += [element.value for element in app.success]
        pieces += [element.value for element in app.warning]
        pieces += [element.value for element in app.info]
        return " ".join(pieces)

    def prepare(self, app: AppTest) -> AppTest:
        next(button for button in app.button if button.label == PREPARE).click().run()
        self.assertEqual(list(app.exception), [])
        return app

    def sign_off(self, app: AppTest, book_id: str, value: bool = True) -> AppTest:
        app.checkbox(key=f"cloud_sign_off_{book_id}").set_value(value).run()
        self.assertEqual(list(app.exception), [])
        return app

    def downloads(self, app: AppTest) -> list:
        return list(app.get("download_button"))

    def names_offered(self, run) -> list[str]:
        """The file names handed to the download buttons during one run.

        The test runtime registers a download under a hash, not its name,
        so the name is caught on its way into the widget instead.
        """
        with patch.object(
            cloud_pipeline.st,
            "download_button",
            wraps=cloud_pipeline.st.download_button,
        ) as spy:
            run()
        return [call.kwargs["file_name"] for call in spy.call_args_list]


class NotesBeforeDownloadTests(GateCase):
    def test_the_assembler_s_notes_are_shown_before_anything_is_offered(
        self,
    ) -> None:
        app = self.open(self.a_book(unclear_on=(1,)))
        notes = self.notes(app)
        self.assertIn("Before you download", notes)
        # The assembler's own sentence, word for word.
        self.assertIn("1 place across 1 sheet could not be read", notes)
        # The ledger: how many sheets carry a note, and which, with their
        # opening words so they can be found in the viewer.
        self.assertIn("The reader left a note on 1 of the 2 sheets", notes)
        self.assertIn("Sheet 1 begins [...] here", notes)
        # Once. The page used to add its own count of the unreadable places
        # under the assembler's sentence saying the same thing.
        self.assertEqual(notes.count("could not be read from the photographs"), 1)
        self.assertNotIn("appears in the text as [...]", notes)
        # The counts line, then the things that need eyes, open.
        self.assertIn("2 sheets · **2 things to check** · 1 place marked [...] · notes on 1 sheet", notes)
        self.assertIn("Needs your eyes", notes)
        # Shown on the first draw, before the files exist.
        self.assertIn(SIGN_OFF, [box.label for box in app.checkbox])
        self.assertEqual(self.downloads(app), [])

    def test_only_the_first_few_noted_sheets_are_named(self) -> None:
        app = self.open(self.a_book(pages=8, unclear_on=tuple(range(1, 9))))
        notes = self.notes(app)
        self.assertIn("a note on 8 of the 8 sheets. The first 5 are:", notes)
        self.assertIn("Sheet 5 begins", notes)
        self.assertNotIn("Sheet 6 begins", notes)

    def test_a_clean_book_says_nothing_was_flagged_and_still_asks(self) -> None:
        # No fake book is clean to the assembler — two sheets with no
        # printed folio earn a numbering notice — so the empty review is
        # handed in directly to reach the wording for it.
        clean = store_adapter.ReviewSummary(
            notices=[],
            warned_pages=[],
            unreadable_places=0,
            failed_pages=0,
            generated_contents_pages=0,
        )
        with patch.object(store_adapter, "book_review", return_value=clean):
            app = self.open(self.a_book())
        notes = self.notes(app)
        self.assertIn("**nothing to check**", notes)
        self.assertIn("Nothing needs your eyes", notes)
        self.assertNotIn("Needs your eyes", notes)
        self.assertNotIn("Handled for you", " ".join(e.label for e in app.expander))
        self.assertIn(SIGN_OFF, [box.label for box in app.checkbox])
        self.assertEqual(
            [m.value for m in app.markdown if m.value.startswith("- ")], []
        )

    def test_what_was_handled_is_folded_away_with_its_full_list(self) -> None:
        # The owner's sourcebook: eleven repeated photographs named in one
        # sentence, six case titles in another, "nothing is missing" at
        # the same weight as "a photograph may be missing" (2026-10-08).
        pairs = [f"{n + 1:04d}-upload repeats {n:04d}-upload" for n in range(0, 22, 2)]
        review = store_adapter.ReviewSummary(
            notices=[
                Notice(
                    "11 sheets were photographed twice: "
                    + ", ".join(pairs[:3]) + ", and 8 more — the clearer "
                    "reading of each is kept and the repeat left out.",
                    tier=NOTICE_HANDLED,
                    details=pairs,
                ),
                Notice(
                    "64 sheets end mid-sentence where the next sheet does not "
                    "carry the sentence on. Their printed page numbers still "
                    "follow each other, so nothing is missing.",
                    tier=NOTICE_RECORD,
                ),
                "5 page break(s) interrupt a sentence where neither sheet "
                "carries a readable page number, so a photograph may be "
                "missing between them.",
            ],
            warned_pages=[],
            unreadable_places=0,
            failed_pages=0,
            generated_contents_pages=0,
        )
        with patch.object(store_adapter, "book_review", return_value=review):
            app = self.open(self.a_book())
        notes = self.notes(app)
        self.assertIn("**1 thing to check** · 1 handled for you", notes)
        # The suspected gap is open on the page, under its own heading.
        self.assertIn("Needs your eyes", notes)
        self.assertIn("a photograph may be missing", notes)
        # The repeats are behind a fold, with every pair listed there.
        labels = [e.label for e in app.expander]
        self.assertIn("Handled for you (1) — undo any that was wrong", labels)
        self.assertIn("All of them: " + "; ".join(pairs) + ".", notes)
        # The count that is only a count is small type, not a bullet.
        self.assertIn("For the record: 64 sheets end mid-sentence", notes)
        self.assertNotIn("- 64 sheets", notes)

    def test_the_check_runs_once_per_version_of_the_book(self) -> None:
        # Building the review is the whole assembly — about a minute on the
        # owner's book — and the page is redrawn on every poll.
        book_id = self.a_book()
        with patch.object(
            store_adapter, "book_review", wraps=store_adapter.book_review
        ) as review:
            app = self.open(book_id)
            app.run()
            app.run()
            self.assertEqual(review.call_count, 1)
            # The book changing underneath is what makes it run again.
            self.database.set_book_status(book_id, "complete", total_pages=2)
            app.run()
            self.assertEqual(review.call_count, 2)

    def test_a_new_version_of_the_book_unticks_the_box(self) -> None:
        book_id = self.a_book()
        app = self.sign_off(self.open(book_id), book_id)
        self.assertTrue(app.checkbox(key=f"cloud_sign_off_{book_id}").value)
        self.database.set_book_status(book_id, "complete", total_pages=2)
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertFalse(app.checkbox(key=f"cloud_sign_off_{book_id}").value)

    def test_a_correction_forgets_the_files_the_review_and_the_tick(self) -> None:
        # What the viewer calls when a page is corrected. The three go
        # together: yesterday's notes and yesterday's tick must not be
        # offered over today's book.
        def script() -> None:
            import streamlit as st

            from mdcs.pages import cloud_pipeline as page

            st.session_state["cloud_prepared_book_files"] = {"book_id": "b"}
            st.session_state["cloud_review_b"] = {"stamp": "x"}
            st.session_state["cloud_sign_off_b"] = True
            page._forget_prepared("b")

        app = AppTest.from_function(script, default_timeout=30).run()
        self.assertEqual(list(app.exception), [])
        for key in ("cloud_prepared_book_files", "cloud_review_b", "cloud_sign_off_b"):
            self.assertNotIn(key, app.session_state, key)


class FidelityDoesNotCostThePageTests(GateCase):
    def test_a_database_without_the_score_columns_still_draws_the_page(
        self,
    ) -> None:
        # The live failure of 2026-10-09: psycopg UndefinedColumn out of
        # db.page_fidelity, and the whole finished-book page gone with it.
        def refuse(book_id: str) -> dict:
            raise RuntimeError('column "fidelity" does not exist')

        with patch.object(cloud_pipeline.db, "page_fidelity", refuse):
            app = self.open(self.a_book())
        self.assertEqual(list(app.exception), [])
        self.assertIn("Before you download", self.notes(app))
        self.assertIn(PREPARE, [button.label for button in app.button])
        captions = " ".join(caption.value for caption in app.caption)
        self.assertIn("page scores could not be read", captions)
        self.assertIn('column "fidelity" does not exist', captions)


class SignOffTests(GateCase):
    def test_the_downloads_stay_disabled_until_the_box_is_ticked(self) -> None:
        book_id = self.a_book(unclear_on=(1,))
        app = self.prepare(self.open(book_id))
        downloads = self.downloads(app)
        self.assertEqual(len(downloads), 2)
        for download in downloads:
            self.assertTrue(download.proto.disabled, download.label)
            self.assertIn("Tick", download.proto.help)
            self.assertIn("not handed over", download.proto.help)
        self.sign_off(app, book_id)
        for download in self.downloads(app):
            self.assertFalse(download.proto.disabled, download.label)
            self.assertIn("Saved as", download.proto.help)

    def test_word_comes_first_and_both_editions_wait_for_the_tick(
        self,
    ) -> None:
        # Making Word the primary edition must not lift it out of the gate:
        # the editable file is the one most likely to be passed on as the
        # book, so it is held back exactly as the PDF is (EL-123).
        book_id = self.a_book(unclear_on=(1,))
        app = self.prepare(self.open(book_id))
        self.assertEqual(
            [download.label for download in self.downloads(app)],
            [
                cloud_pipeline.WORD_DOWNLOAD_LABEL,
                cloud_pipeline.PDF_DOWNLOAD_LABEL,
            ],
        )
        self.assertTrue(all(d.proto.disabled for d in self.downloads(app)))
        self.sign_off(app, book_id)
        self.assertEqual(
            [download.label for download in self.downloads(app)],
            [
                cloud_pipeline.WORD_DOWNLOAD_LABEL,
                cloud_pipeline.PDF_DOWNLOAD_LABEL,
            ],
        )
        self.assertFalse(any(d.proto.disabled for d in self.downloads(app)))

    def test_the_prepared_files_survive_the_tick(self) -> None:
        # Ticking renames; it must not throw the built files away and make
        # the person build them again.
        book_id = self.a_book()
        app = self.prepare(self.open(book_id))
        self.sign_off(app, book_id)
        self.assertEqual(len(self.downloads(app)), 2)


class FilenameTests(GateCase):
    # These books are created as "Kasa Bi" and their pages carry no title
    # page, so the typed name is the file name. Until 2026-10-08 it was
    # slugged to "kasa-bi"; the owner asked for the books' actual names on
    # the files (EL-144), so the name is now kept as typed, spaces and
    # capitals included. The -draft rule (EL-123) is unchanged.
    def test_the_files_are_a_draft_until_signed_off_and_the_edition_after(
        self,
    ) -> None:
        book_id = self.a_book(unclear_on=(1,))
        app = self.open(book_id)
        self.assertEqual(
            self.names_offered(lambda: self.prepare(app)),
            ["Kasa Bi-draft.docx", "Kasa Bi-draft.pdf"],
        )
        self.assertEqual(
            self.names_offered(lambda: self.sign_off(app, book_id)),
            ["Kasa Bi.docx", "Kasa Bi.pdf"],
        )
        # And back, if the tick is taken away.
        self.assertEqual(
            self.names_offered(lambda: self.sign_off(app, book_id, False)),
            ["Kasa Bi-draft.docx", "Kasa Bi-draft.pdf"],
        )

    def test_a_book_with_a_page_behind_the_reader_is_only_ever_a_draft(
        self,
    ) -> None:
        # EL-185: a reading fix never reached this page. The review says so
        # as a thing to check, and the files stay a draft whatever is ticked.
        book_id = self.a_book(pages=3, behind=(2,))
        app = self.open(book_id)
        notes = self.notes(app)
        self.assertIn("1 page was read before the reader learned italics", notes)
        self.assertIn(VLM_PROMPT_VERSION, notes)
        self.assertIn("Needs your eyes", notes)
        self.assertIn(
            "1 page read by an older reader keep these files a draft",
            " ".join(caption.value for caption in app.caption),
        )
        self.prepare(app)
        self.assertEqual(
            self.names_offered(lambda: self.sign_off(app, book_id)),
            ["Kasa Bi-draft.docx", "Kasa Bi-draft.pdf"],
        )
        for download in self.downloads(app):
            self.assertIn("read by an older reader", download.proto.help)

    def test_a_book_with_an_unread_page_is_only_ever_a_draft(self) -> None:
        book_id = self.a_book(pages=3, failed=(2,), status="failed")
        app = self.open(book_id)
        notes = self.notes(app)
        # The assembler's sentence, once, said as one page; the page no
        # longer repeats it with a count of its own.
        self.assertEqual(notes.count("1 page has not been read yet"), 1)
        self.assertIn("stands in the book as a marked gap", notes)
        self.assertNotIn("have no reading at all", notes)
        self.assertIn(
            "keep these files a draft",
            " ".join(caption.value for caption in app.caption),
        )
        self.prepare(app)
        self.assertEqual(
            self.names_offered(lambda: self.sign_off(app, book_id)),
            ["Kasa Bi-draft.docx", "Kasa Bi-draft.pdf"],
        )
        downloads = self.downloads(app)
        self.assertTrue(downloads)
        for download in downloads:
            self.assertFalse(download.proto.disabled)
            self.assertIn("a draft, because pages are still unread", download.proto.help)


class AdapterUnitTests(unittest.TestCase):
    """The pure parts: naming a file, and reducing a draft to its facts."""

    def test_the_draft_suffix_goes_on_before_the_extension(self) -> None:
        self.assertEqual(
            store_adapter.export_filename("Kasa Bi", "docx", signed_off=False),
            "Kasa Bi-draft.docx",
        )
        self.assertEqual(
            store_adapter.export_filename("Kasa Bi", "pdf", signed_off=True),
            "Kasa Bi.pdf",
        )

    def test_a_long_title_cannot_squeeze_the_suffix_out(self) -> None:
        name = store_adapter.export_filename("word " * 40, "pdf", signed_off=False)
        self.assertTrue(name.endswith("-draft.pdf"), name)
        self.assertEqual(
            name[: -len("-draft.pdf")],
            store_adapter.export_filename("word " * 40, "pdf", signed_off=True)[
                : -len(".pdf")
            ],
        )

    @staticmethod
    def entry(position: int, **fields) -> BookPageEntry:
        base = dict(
            page_id=f"p{position}",
            name=f"IMG_{position:04d}.jpg",
            position=position,
            printed_number=None,
            display_number="",
            number_source="none",
            section="BODY",
            has_reading=True,
        )
        base.update(fields)
        return BookPageEntry(**base)

    def test_review_of_reduces_a_draft_to_what_the_page_shows(self) -> None:
        draft = BookDraft(
            title="Kasa Bi",
            author="",
            notices=["Two sheets are numbered out of order."],
            toc=[TocEntry(title="One", display_number="1", page_id="p1")],
            regenerate_toc=True,
            entries=[
                self.entry(
                    1,
                    display_number="5",
                    number_source="printed",
                    items=[PageItem(kind="PARAGRAPH", text="Ɔkɔɔ fie na ɔdaa hɔ kɔsii anɔpa")],
                    warnings=["out of order"],
                    unreadable_spans=2,
                ),
                self.entry(2, items=[], warnings=["no text"]),
                self.entry(3, has_reading=False, items=[], warnings=["unread"]),
                self.entry(4, is_toc_page=True, items=[PageItem(kind="PARAGRAPH", text="Contents")]),
                self.entry(5, excluded=True, warnings=["left out"]),
            ],
        )
        review = store_adapter.review_of(draft)
        self.assertEqual(review.notices, ["Two sheets are numbered out of order."])
        self.assertEqual(
            review.warned_pages,
            [
                ("page 5", "Ɔkɔɔ fie na ɔdaa hɔ kɔsii…"),
                ("sheet 2 (IMG_0002.jpg)", "no text on this sheet"),
                ("sheet 3 (IMG_0003.jpg)", "no reading yet"),
            ],
        )
        self.assertEqual(review.unreadable_places, 2)
        self.assertEqual(review.failed_pages, 1)
        self.assertEqual(review.generated_contents_pages, 1)
        self.assertTrue(review.draft_only)
        self.assertTrue(review.has_anything_to_say)

    def test_notices_are_grouped_by_weight_and_a_plain_string_is_a_check(
        self,
    ) -> None:
        draft = BookDraft(
            title="Kasa Bi",
            author="",
            notices=[
                "Two sheets are numbered out of order.",
                Notice("Two covers were recognised.", tier=NOTICE_HANDLED),
                Notice("Three sheets end without a full stop.", tier=NOTICE_RECORD),
                Notice("A folio was corrected.", details=("0432-upload",)),
            ],
            entries=[self.entry(1)],
        )
        review = store_adapter.review_of(draft)
        self.assertEqual(
            review.to_check,
            ["Two sheets are numbered out of order.", "A folio was corrected."],
        )
        self.assertEqual(review.handled, ["Two covers were recognised."])
        self.assertEqual(review.for_record, ["Three sheets end without a full stop."])
        # Still strings, for everything that prints them as strings.
        self.assertTrue(all(isinstance(n, str) for n in review.notices))
        self.assertEqual(Notice.details_of(review.to_check[1]), ("0432-upload",))
        self.assertEqual(Notice.details_of(review.to_check[0]), ())

    def test_a_contents_page_kept_as_shot_is_not_called_generated(self) -> None:
        draft = BookDraft(
            title="Kasa Bi",
            author="",
            regenerate_toc=False,
            entries=[self.entry(1, is_toc_page=True)],
        )
        review = store_adapter.review_of(draft)
        self.assertEqual(review.generated_contents_pages, 0)
        self.assertFalse(review.draft_only)
        self.assertFalse(review.has_anything_to_say)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
