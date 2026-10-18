from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cloud_fakes import FakeDatabase, FakeObjectStore  # noqa: E402

from mdcs.cloud import db, library, objects, progress_view  # noqa: E402
from mdcs.cloud.store_adapter import PageStop  # noqa: E402


def advancing_dashboard_script() -> None:
    """The same dashboard with its clock on, for the poll-cost tests."""
    from mdcs.cloud import progress_view

    progress_view.render_book_dashboard("book-1", poll_seconds=0.0)


def dashboard_script() -> None:
    """The app under test: one dashboard for the book the fake holds."""
    from mdcs.cloud import progress_view

    progress_view.render_book_dashboard(
        "book-1", poll_seconds=60.0, advance=False
    )


def listening_dashboard_script() -> None:
    """The dashboard with something to tell when a page is corrected."""
    import streamlit as st

    from mdcs.cloud import progress_view

    progress_view.render_book_dashboard(
        "book-1",
        poll_seconds=60.0,
        advance=False,
        on_page_changed=lambda: st.session_state.__setitem__("told", True),
    )


class StatusWordingTests(unittest.TestCase):
    """The line a person reads never names a table or a worker."""

    def test_reading_says_how_far_it_has_got(self) -> None:
        line = progress_view.status_line(
            {"status": "reading"},
            db.BookProgress(total=700, done=120, running=8),
        )
        self.assertIn("120 of 700 pages read", line)
        self.assertIn("8 being read now", line)

    def test_a_clean_finish_does_not_mention_failures(self) -> None:
        line = progress_view.status_line(
            {"status": "complete"}, db.BookProgress(total=12, done=12)
        )
        self.assertEqual(line, "All 12 pages were read.")

    def test_a_finish_with_gaps_says_they_can_be_tried_again(self) -> None:
        line = progress_view.status_line(
            {"status": "complete"}, db.BookProgress(total=12, done=10, failed=2)
        )
        self.assertIn("2 could not be read", line)
        self.assertIn("tried again", line)

    def test_a_stopped_book_carries_its_reason(self) -> None:
        line = progress_view.status_line(
            {"status": "failed", "error": "the storage bucket was unreachable"},
            db.BookProgress(),
        )
        self.assertIn("unreachable", line)

    def test_a_stopped_book_with_no_reason_still_reads_as_a_sentence(
        self,
    ) -> None:
        line = progress_view.status_line(
            {"status": "failed", "error": ""}, db.BookProgress()
        )
        self.assertIn("No reason was recorded", line)

    def test_no_status_word_leaks_the_machinery(self) -> None:
        for status in db.BOOK_STATUSES:
            line = progress_view.status_line(
                {"status": status, "error": "x"}, db.BookProgress(total=1)
            )
            for word in ("mdcs_pages", "stub", "worker", "modal", "bucket"):
                self.assertNotIn(word, line.lower())


class DashboardCase(unittest.TestCase):
    """A book of five pages being read, with nothing finished yet."""

    def setUp(self) -> None:
        self.database = FakeDatabase()
        self.store = FakeObjectStore()
        self.book_id = self.database.create_book(title="Kasa Bi")
        # The fake numbers its books from one, and the script under test
        # names the first one, so this must be the first book created.
        self.assertEqual(self.book_id, "book-1")
        self.database.set_book_status(self.book_id, "reading", total_pages=5)
        self.database.create_page_stubs(
            self.book_id,
            [
                db.PageStub(page_number=n, source_key="k", source_index=n - 1)
                for n in range(1, 6)
            ],
        )
        self.patchers = [
            patch.object(progress_view, "db", self.database),
            patch.object(progress_view, "objects", self.store),
            # The editor saves through the library, which holds its own
            # reference to the database module.
            patch.object(library, "db", self.database),
            patch.object(library, "objects", self.store),
        ]
        for patcher in self.patchers:
            patcher.start()

    def tearDown(self) -> None:
        for patcher in reversed(self.patchers):
            patcher.stop()

    def read_page(self, number: int, text: str = "Nkyerɛkyerɛmu") -> None:
        self.store.put(objects.page_image_key(self.book_id, number), b"png")
        self.database.write_page_result(
            book_id=self.book_id,
            page_number=number,
            text=text,
            image_key=objects.page_image_key(self.book_id, number),
            provider="openai",
            model="gpt-5.6-terra",
            word_count=len(text.split()),
        )

    @staticmethod
    def markdown_text(app: AppTest) -> str:
        """Everything the run wrote as markdown, joined."""
        return " ".join(element.value for element in app.markdown)

    @staticmethod
    def progress_text(app: AppTest) -> str:
        """The label Streamlit put on the progress bars in this run."""
        return " ".join(
            element.proto.text for element in app.get("progress")
        )

    def run_app(self) -> AppTest:
        app = AppTest.from_function(dashboard_script, default_timeout=30).run()
        self.assertEqual(list(app.exception), [])
        return app


class DashboardTests(DashboardCase):
    def test_the_count_is_shown_before_any_page_is_finished(self) -> None:
        app = self.run_app()
        self.assertIn(
            "0 / 5 pages",
            self.progress_text(app),
        )

    def test_nothing_finished_yet_promises_the_first_page_will_appear(
        self,
    ) -> None:
        app = self.run_app()
        captions = " ".join(element.value for element in app.caption)
        self.assertIn("first page will appear", captions)
        self.assertEqual(list(app.text_area), [])

    def test_a_page_appears_as_soon_as_its_row_exists(self) -> None:
        self.read_page(1)
        app = self.run_app()
        self.assertIn(
            "1 / 5 pages",
            self.progress_text(app),
        )
        self.assertEqual(app.text_area[0].value, "Nkyerɛkyerɛmu")

    def test_the_newest_finished_page_is_the_one_shown(self) -> None:
        self.read_page(1, "the first page")
        self.read_page(4, "the fourth page")
        app = self.run_app()
        self.assertIn("Page 4", self.markdown_text(app))
        self.assertEqual(app.text_area[0].value, "the fourth page")

    def test_an_arrow_steps_to_the_page_beside_it(self) -> None:
        self.read_page(1, "the first page")
        self.read_page(4, "the fourth page")
        app = self.run_app()
        app.button(key=f"cloud_page_back_{self.book_id}").click().run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.text_area[0].value, "the first page")
        self.assertIn("Page 1", self.markdown_text(app))
        app.button(key=f"cloud_page_forward_{self.book_id}").click().run()
        self.assertEqual(app.text_area[0].value, "the fourth page")

    def test_the_arrows_stop_at_the_ends(self) -> None:
        self.read_page(1)
        self.read_page(2)
        app = self.run_app()
        # The newest page is shown, so there is nowhere forward to go.
        self.assertTrue(
            app.button(key=f"cloud_page_forward_{self.book_id}").disabled
        )
        app.button(key=f"cloud_page_back_{self.book_id}").click().run()
        self.assertTrue(
            app.button(key=f"cloud_page_back_{self.book_id}").disabled
        )


    def test_the_counts_separate_read_from_being_read_from_failed(
        self,
    ) -> None:
        self.read_page(1)
        self.database.mark_page_running(self.book_id, 2)
        self.database.write_page_failure(
            book_id=self.book_id, page_number=3, error="the service refused"
        )
        app = self.run_app()
        metrics = {element.label: element.value for element in app.metric}
        self.assertEqual(metrics["Read"], "1")
        self.assertEqual(metrics["Being read"], "1")
        self.assertEqual(metrics["Could not be read"], "1")

    def test_a_book_that_is_gone_says_so_instead_of_failing(self) -> None:
        self.database.delete_book(self.book_id)
        app = self.run_app()
        self.assertTrue(app.info)

    def test_a_finished_book_renders_as_a_static_fragment(self) -> None:
        """A completed book must not leave Streamlit polling forever."""
        self.database.set_book_status(self.book_id, "complete", total_pages=5)
        intervals: list[float | None] = []
        real_fragment = progress_view.st.fragment

        def record_interval(*args, **kwargs):
            intervals.append(kwargs.get("run_every"))
            return real_fragment(*args, **kwargs)

        with patch.object(progress_view.st, "fragment", record_interval):
            app = self.run_app()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(intervals, [None])


class WhatOnePollCostsTests(DashboardTests):
    """Each poll should read the book record once, not twice.

    `mdcs.cloud.db` opens a connection per statement, which is the right
    trade for forty workers each writing one row and the wrong one for a
    viewer polling the same book every three seconds for an hour. The panel
    used to fetch the record, advance the book, and then fetch the record
    again to see whether anything had changed — which, on the poll that
    finds a book still reading, it had not.
    """

    def counted_get_book(self) -> list[str]:
        seen: list[str] = []
        real = self.database.get_book

        def counting(book_id: str):
            seen.append(book_id)
            return real(book_id)

        self.database.get_book = counting  # type: ignore[method-assign]
        return seen

    #: A full draw reads the record twice whatever happens: once outside the
    #: fragment, to settle whether this book still needs a timer at all, and
    #: once inside it. A poll on its own reruns only the fragment, so it is
    #: the *third* read — the one taken after advancing — that this is
    #: about.
    DRAW_READS = 2

    def run_with(self, outcome: str) -> int:
        seen = self.counted_get_book()
        with patch.object(
            progress_view.ingest, "advance_book", return_value=outcome
        ):
            AppTest.from_function(
                advancing_dashboard_script, default_timeout=30
            ).run()
        return len(seen)

    def test_a_poll_that_changes_nothing_does_not_read_the_book_again(
        self,
    ) -> None:
        self.assertEqual(self.run_with("reading"), self.DRAW_READS)

    def test_a_poll_that_finishes_the_book_reads_it_again(self) -> None:
        # Here the extra read is the point: the panel has to see the new
        # status to cross the terminal boundary and stop polling.
        self.assertEqual(self.run_with("complete"), self.DRAW_READS + 1)

    def test_a_poll_that_starts_the_reading_reads_it_again(self) -> None:
        # "reading" is what advance_book answers both when it has just
        # started the reading and when the book was already reading, so the
        # panel compares it with the status it is holding rather than
        # trusting the word.
        self.database.set_book_status(self.book_id, "ready")
        self.assertEqual(self.run_with("reading"), self.DRAW_READS + 1)

    def test_a_restart_is_treated_as_a_change(self) -> None:
        self.assertEqual(self.run_with("reading-again"), self.DRAW_READS + 1)


class ImageUrlTests(unittest.TestCase):
    """A picture that is re-addressed every poll is re-downloaded every poll."""

    class CountingStore:
        ObjectStoreError = objects.ObjectStoreError

        def __init__(self) -> None:
            self.mints = 0

        def presigned_download(self, key: str, **_: object) -> str:
            self.mints += 1
            return f"https://storage.invalid/{key}?signature={self.mints}"

    def test_one_page_keeps_its_url_between_renders(self) -> None:
        store = self.CountingStore()

        def script() -> None:
            from mdcs.cloud import progress_view

            import streamlit as st

            st.markdown(progress_view.image_url("books/b/pages/00001.png"))

        with patch.object(progress_view, "objects", store):
            app = AppTest.from_function(script, default_timeout=30).run()
            first = app.markdown[0].value
            app.run()
            second = app.markdown[0].value

        self.assertEqual(list(app.exception), [])
        self.assertEqual(first, second)
        self.assertEqual(store.mints, 1)

    def test_a_different_page_gets_its_own_url(self) -> None:
        store = self.CountingStore()

        def script() -> None:
            from mdcs.cloud import progress_view

            import streamlit as st

            st.markdown(progress_view.image_url("books/b/pages/00001.png"))
            st.markdown(progress_view.image_url("books/b/pages/00002.png"))

        with patch.object(progress_view, "objects", store):
            app = AppTest.from_function(script, default_timeout=30).run()

        self.assertEqual(list(app.exception), [])
        self.assertNotEqual(app.markdown[0].value, app.markdown[1].value)
        self.assertEqual(store.mints, 2)


class CorrectionTests(DashboardCase):
    """Once a book is finished, its pages can be corrected in place."""

    GAP = "Ɔdomankoma ⟦unclear⟧ nyinaa."
    FIXED = "Ɔdomankoma Nyankopɔn nyinaa."

    def setUp(self) -> None:
        super().setUp()
        self.document = self.a_document(1)
        self.store.put(objects.page_image_key(self.book_id, 1), b"png")
        self.database.write_page_result(
            book_id=self.book_id,
            page_number=1,
            text="\n\n".join(block.text for block in self.document.blocks),
            document=self.document.model_dump(mode="json"),
            image_key=objects.page_image_key(self.book_id, 1),
            provider="openai",
            model="gpt-5.6-terra",
            word_count=7,
            unclear_count=1,
        )
        self.database.set_book_status(self.book_id, "complete", total_pages=5)

    def a_document(self, number: int):
        from mdcs.layout import LayoutBlock, LayoutDocument

        return LayoutDocument(
            page_id=f"{self.book_id}-p{number:05d}",
            source_sha256="0" * 64,
            extraction_id=f"extraction-{number}",
            provider="openai",
            model="gpt-5.6-terra",
            created_at="2026-08-30T00:00:00+00:00",
            blocks=[
                LayoutBlock(
                    id="p1", kind="body_paragraph", order=0, text="Nkyerɛkyerɛmu."
                ),
                LayoutBlock(
                    id="p2",
                    kind="body_paragraph",
                    order=1,
                    text=self.GAP,
                    needs_review=True,
                    note="ankoma (blur)",
                ),
            ],
        )

    @staticmethod
    def labels(app: AppTest) -> list[str]:
        return [button.label for button in app.button]

    @staticmethod
    def box(app: AppTest, starts_with: str):
        return next(
            area for area in app.text_area if area.label.startswith(starts_with)
        )

    def row(self) -> dict:
        return self.database.pages[(self.book_id, 1)]

    def open_editor(self, app: AppTest | None = None) -> AppTest:
        app = app or self.run_app()
        app.button(key=f"cloud_page_edit_{self.book_id}_1").click().run()
        self.assertEqual(list(app.exception), [])
        return app

    def test_a_finished_book_offers_to_correct_the_page(self) -> None:
        app = self.run_app()
        self.assertIn("Correct this page", self.labels(app))

    def test_a_book_still_being_read_does_not(self) -> None:
        self.database.set_book_status(self.book_id, "reading", total_pages=5)
        app = self.run_app()
        self.assertNotIn("Correct this page", self.labels(app))

    def test_the_editor_shows_one_box_per_section_and_names_the_unclear_one(
        self,
    ) -> None:
        app = self.open_editor()
        labels = [area.label for area in app.text_area]
        self.assertEqual(
            labels, ["Paragraph 1", "Paragraph 2 · marked unclear by the reader"]
        )
        self.assertEqual(self.box(app, "Paragraph 2").value, self.GAP)
        self.assertEqual(
            [box.label for box in app.checkbox],
            ["It reads correctly as it stands"],
        )
        captions = " ".join(caption.value for caption in app.caption)
        self.assertIn("[...]", captions)

    def test_saving_writes_the_correction_and_shows_it(self) -> None:
        app = self.open_editor()
        self.box(app, "Paragraph 2").set_value(self.FIXED).run()
        app.button(key=f"cloud_page_save_{self.book_id}_1").click().run()
        self.assertEqual(list(app.exception), [])

        row = self.row()
        self.assertIsNotNone(row["correction"])
        self.assertIn(self.FIXED, row["corrected_text"])
        self.assertEqual(row["unclear_count"], 0)
        # The reader's own text is exactly where it was.
        self.assertIn(self.GAP, row["text"])
        # Back in the viewer, the corrected text is what is shown.
        shown = app.text_area(key=f"cloud_page_text_{self.book_id}_1")
        self.assertIn(self.FIXED, shown.value)
        captions = " ".join(caption.value for caption in app.caption)
        self.assertIn("Corrected by hand", captions)
        self.assertIn("first read by openai · gpt-5.6-terra", captions)

    def test_a_saved_correction_tells_the_page_around_it(self) -> None:
        app = AppTest.from_function(
            listening_dashboard_script, default_timeout=30
        ).run()
        app = self.open_editor(app)
        self.box(app, "Paragraph 2").set_value(self.FIXED).run()
        app.button(key=f"cloud_page_save_{self.book_id}_1").click().run()
        self.assertEqual(list(app.exception), [])
        self.assertTrue(app.session_state["told"])

    def test_typing_nothing_new_saves_nothing_and_says_nothing(self) -> None:
        app = self.open_editor()
        app.button(key=f"cloud_page_save_{self.book_id}_1").click().run()
        self.assertEqual(list(app.exception), [])
        self.assertIsNone(self.row()["correction"])
        self.assertEqual(list(app.error), [])

    def test_confirming_a_marked_section_clears_its_mark(self) -> None:
        app = self.open_editor()
        app.checkbox[0].set_value(True).run()
        app.button(key=f"cloud_page_save_{self.book_id}_1").click().run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(self.row()["unclear_count"], 0)
        self.assertIn(self.GAP, self.row()["corrected_text"])

    def test_cancel_forgets_what_was_typed(self) -> None:
        app = self.open_editor()
        self.box(app, "Paragraph 2").set_value("half a thought").run()
        app.button(key=f"cloud_page_cancel_{self.book_id}_1").click().run()
        self.assertEqual(list(app.exception), [])
        self.assertIsNone(self.row()["correction"])
        self.assertIn("Correct this page", self.labels(app))
        app = self.open_editor(app)
        self.assertEqual(self.box(app, "Paragraph 2").value, self.GAP)

    def test_the_reader_s_text_can_be_brought_back(self) -> None:
        library.save_page_correction(self.book_id, 1, {"p2": self.FIXED})
        app = self.open_editor()
        self.assertEqual(self.box(app, "Paragraph 2").value, self.FIXED)
        app.button(key=f"cloud_page_restore_{self.book_id}_1").click().run()
        self.assertEqual(list(app.exception), [])
        self.assertIsNone(self.row()["correction"])
        self.assertEqual(self.row()["unclear_count"], 1)
        captions = " ".join(caption.value for caption in app.caption)
        self.assertIn("Read by openai", captions)

    def test_without_a_correction_there_is_nothing_to_bring_back(self) -> None:
        app = self.open_editor()
        self.assertNotIn("Use the reader's text again", self.labels(app))

    LINES = ["Nkyerɛkyerɛmu a ɛdi", "kan no."]

    def with_printed_lines(self) -> None:
        """Page 1 read again, its first paragraph with the lines printed."""
        from mdcs.layout import join_printed_lines

        document = self.document.model_copy(
            update={
                "blocks": [
                    block.model_copy(
                        update={
                            "text": join_printed_lines(self.LINES),
                            "lines": list(self.LINES),
                        }
                    )
                    if block.id == "p1"
                    else block
                    for block in self.document.blocks
                ]
            }
        )
        self.database.write_page_result(
            book_id=self.book_id,
            page_number=1,
            text="\n\n".join(block.text for block in document.blocks),
            document=document.model_dump(mode="json"),
            image_key=objects.page_image_key(self.book_id, 1),
            provider="openai",
            model="gpt-5.6-terra",
            word_count=7,
            unclear_count=1,
        )

    def test_a_section_with_printed_lines_is_edited_line_by_line(self) -> None:
        self.with_printed_lines()
        app = self.open_editor()
        box = self.box(app, "Paragraph 1")
        self.assertTrue(box.label.endswith("Printed lines — one per line"))
        self.assertEqual(box.value, "\n".join(self.LINES))
        # The unclear paragraph has no lines and is edited whole, as before.
        self.assertEqual(self.box(app, "Paragraph 2").value, self.GAP)
        captions = " ".join(caption.value for caption in app.caption)
        self.assertIn("kept as printed", captions)

        box.set_value("Nkyerɛkyerɛmu a ɛdi\nkan nso.\n").run()
        app.button(key=f"cloud_page_save_{self.book_id}_1").click().run()
        self.assertEqual(list(app.exception), [])
        correction = self.row()["correction"]
        first = next(b for b in correction["blocks"] if b["id"] == "p1")
        self.assertEqual(first["lines"], ["Nkyerɛkyerɛmu a ɛdi", "kan nso."])
        self.assertEqual(first["text"], "Nkyerɛkyerɛmu a ɛdi kan nso.")
        # Opened again, the editor shows the corrected lines, still one per line.
        app = self.open_editor(app)
        self.assertEqual(
            self.box(app, "Paragraph 1").value, "Nkyerɛkyerɛmu a ɛdi\nkan nso."
        )

    def test_a_failed_page_offers_no_editor(self) -> None:
        self.database.write_page_failure(
            book_id=self.book_id, page_number=2, error="refused"
        )
        app = self.run_app()
        # The finished book opens at its first sheet, which was read; the
        # failed sheet is the next page to check, and it has no editor.
        self.assertFalse(app.warning)
        app.button(key=f"cloud_page_next_check_{self.book_id}").click().run()
        self.assertEqual(list(app.exception), [])
        self.assertTrue(app.warning)
        self.assertNotIn("Correct this page", self.labels(app))


def ordered_dashboard_script(order=None, flagged_pages=()) -> None:
    """The dashboard as the pipeline page draws it under a finished book:
    told the book's order by the review, and which sheets scored low."""
    from mdcs.cloud import progress_view

    progress_view.render_book_dashboard(
        "book-1",
        poll_seconds=60.0,
        advance=False,
        order=order,
        flagged_pages=flagged_pages,
    )


class ReadingTheFinishedBookTests(DashboardCase):
    """Once a book is finished, the viewer is the book (EL-157).

    The owner's words: "it should first take you to page 1 — the beginning
    of the book, the cover — so that you see where it starts from", then
    let you "scroll through the book or skip through page by page, to see
    where you need correction".
    """

    def finish(self, pages: int) -> None:
        # The base case stubs five sheets; a longer book needs the rest.
        self.database.create_page_stubs(
            self.book_id,
            [
                db.PageStub(page_number=n, source_key="k", source_index=n - 1)
                for n in range(6, pages + 1)
            ],
        )
        for number in range(1, pages + 1):
            self.read_page(number, f"sheet {number} text")
        self.database.set_book_status(
            self.book_id, "complete", total_pages=pages
        )

    @staticmethod
    def stop(number: int, label: str = "", **flags) -> PageStop:
        return PageStop(
            page_number=number,
            label=label,
            is_cover=flags.get("is_cover", False),
            unreadable=flags.get("unreadable", 0),
            warnings=flags.get("warnings", 0),
            unread=flags.get("unread", False),
        )

    def run_with(self, order=None, flagged_pages=()) -> AppTest:
        app = AppTest.from_function(
            ordered_dashboard_script,
            kwargs={"order": order, "flagged_pages": flagged_pages},
            default_timeout=30,
        ).run()
        self.assertEqual(list(app.exception), [])
        return app

    def shown(self, app: AppTest) -> str:
        return app.text_area[0].value

    def captions(self, app: AppTest) -> str:
        return " ".join(caption.value for caption in app.caption)

    # -- where it opens ----------------------------------------------------

    def test_a_book_still_being_read_opens_on_the_newest_page(self) -> None:
        self.read_page(1, "the first page")
        self.read_page(4, "the fourth page")
        app = self.run_app()
        self.assertEqual(self.shown(app), "the fourth page")
        self.assertIn("Page 4", self.markdown_text(app))

    def test_a_finished_book_opens_on_its_first_sheet(self) -> None:
        self.finish(3)
        app = self.run_with()
        self.assertEqual(self.shown(app), "sheet 1 text")
        self.assertIn("Sheet 1", self.markdown_text(app))
        self.assertIn("1 of 3", self.markdown_text(app))

    def test_a_finished_book_opens_on_its_cover_when_one_was_recognised(
        self,
    ) -> None:
        self.finish(3)
        # The assembler put the photograph of the cover — sheet 2 — first.
        order = [self.stop(2, is_cover=True), self.stop(1, "i"), self.stop(3, "1")]
        app = self.run_with(order)
        self.assertEqual(self.shown(app), "sheet 2 text")
        self.assertIn("Sheet 2", self.markdown_text(app))
        self.assertIn("1 of 3", self.markdown_text(app))
        app.button(key=f"cloud_page_forward_{self.book_id}").click().run()
        self.assertEqual(self.shown(app), "sheet 1 text")
        self.assertIn("Page i · sheet 1", self.markdown_text(app))

    def test_the_page_left_open_while_reading_is_not_where_the_book_opens(
        self,
    ) -> None:
        # While the book was being read the viewer was left on sheet 3;
        # the finished book still opens at the beginning.
        self.finish(3)
        app = AppTest.from_function(
            ordered_dashboard_script, kwargs={"order": None}, default_timeout=30
        )
        app.session_state[f"cloud_page_choice_{self.book_id}"] = 3
        app.session_state["cloud_page_mode_book-1"] = "recent"
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(self.shown(app), "sheet 1 text")

    def test_before_the_review_exists_the_sheets_are_walked_in_sheet_order_and_it_says_so(
        self,
    ) -> None:
        self.finish(2)
        app = self.run_with(order=None)
        self.assertIn("sheet order for now", self.captions(app))
        app = self.run_with(order=[self.stop(1, "1"), self.stop(2, "2")])
        self.assertNotIn("sheet order for now", self.captions(app))
        self.assertNotIn("finished most recently", self.captions(app))

    # -- walking the whole book ---------------------------------------------

    def test_the_arrows_walk_past_the_strip_s_two_dozen(self) -> None:
        pages = progress_view.RECENT_PAGE_LIMIT + 6
        self.finish(pages)
        app = self.run_with()
        self.assertIn(f"1 of {pages}", self.markdown_text(app))
        app.text_input(key=f"cloud_page_goto_{self.book_id}").input(
            f"sheet {pages - 1}"
        ).run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(self.shown(app), f"sheet {pages - 1} text")
        app.button(key=f"cloud_page_forward_{self.book_id}").click().run()
        self.assertEqual(self.shown(app), f"sheet {pages} text")
        self.assertIn(f"{pages} of {pages}", self.markdown_text(app))
        self.assertTrue(app.button(key=f"cloud_page_forward_{self.book_id}").disabled)
        # The whole book never went through the poll's query, and each turn
        # fetched the page shown and its neighbours, nothing more.
        self.assertEqual(self.database.recent_page_queries, [])
        self.assertEqual(self.database.page_lookups[-1], [pages - 1, pages])

    def test_the_poll_s_own_query_is_unchanged_while_the_book_is_read(
        self,
    ) -> None:
        self.read_page(1)
        self.run_app()
        self.assertEqual(
            self.database.recent_page_queries,
            [(self.book_id, progress_view.RECENT_PAGE_LIMIT, 0)],
        )
        self.assertEqual(self.database.page_lookups, [])

    def test_the_label_puts_the_printed_number_first(self) -> None:
        self.finish(3)
        order = [self.stop(1), self.stop(2, "142"), self.stop(3, "143")]
        app = self.run_with(order)
        self.assertIn("Sheet 1", self.markdown_text(app))
        app.button(key=f"cloud_page_forward_{self.book_id}").click().run()
        self.assertIn("Page 142 · sheet 2", self.markdown_text(app))
        self.assertIn("2 of 3", self.markdown_text(app))

    # -- skipping -------------------------------------------------------------

    def test_go_to_page_takes_a_printed_number(self) -> None:
        self.finish(3)
        order = [self.stop(1), self.stop(2, "142"), self.stop(3, "143")]
        app = self.run_with(order)
        app.text_input(key=f"cloud_page_goto_{self.book_id}").input("143").run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(self.shown(app), "sheet 3 text")
        self.assertEqual(app.text_input(key=f"cloud_page_goto_{self.book_id}").value, "")

    def test_go_to_page_takes_a_sheet(self) -> None:
        self.finish(3)
        order = [self.stop(1), self.stop(2, "142"), self.stop(3, "143")]
        app = self.run_with(order)
        app.text_input(key=f"cloud_page_goto_{self.book_id}").input("sheet 2").run()
        self.assertEqual(self.shown(app), "sheet 2 text")

    def test_a_number_the_book_does_not_have_is_answered_not_guessed(
        self,
    ) -> None:
        self.finish(3)
        order = [self.stop(1), self.stop(2, "142"), self.stop(3, "143")]
        app = self.run_with(order)
        app.text_input(key=f"cloud_page_goto_{self.book_id}").input("900").run()
        self.assertEqual(self.shown(app), "sheet 1 text")
        self.assertIn("No page in this book is numbered 900", self.captions(app))

    def test_next_page_to_check_lands_on_the_next_flagged_sheet(self) -> None:
        self.finish(5)
        order = [
            self.stop(1, "1"),
            self.stop(2, "2"),
            self.stop(3, "3", unreadable=2),
            self.stop(4, "4"),
            self.stop(5, "5", warnings=1),
        ]
        app = self.run_with(order)
        self.assertIn("2 of 5 pages have something to check", self.captions(app))
        app.button(key=f"cloud_page_next_check_{self.book_id}").click().run()
        self.assertEqual(self.shown(app), "sheet 3 text")
        app.button(key=f"cloud_page_next_check_{self.book_id}").click().run()
        self.assertEqual(self.shown(app), "sheet 5 text")
        app.button(key=f"cloud_page_next_check_{self.book_id}").click().run()
        self.assertEqual(self.shown(app), "sheet 5 text")
        self.assertIn("No more pages to check", self.captions(app))
        app.button(key=f"cloud_page_previous_check_{self.book_id}").click().run()
        self.assertEqual(self.shown(app), "sheet 3 text")

    def test_a_low_fidelity_score_is_a_reason_to_check_too(self) -> None:
        self.finish(4)
        order = [self.stop(n, str(n)) for n in range(1, 5)]
        app = self.run_with(order, flagged_pages=frozenset({4}))
        app.button(key=f"cloud_page_next_check_{self.book_id}").click().run()
        self.assertEqual(self.shown(app), "sheet 4 text")

    def test_with_nothing_to_check_the_buttons_are_quiet(self) -> None:
        self.finish(2)
        app = self.run_with([self.stop(1, "1"), self.stop(2, "2")])
        self.assertTrue(app.button(key=f"cloud_page_next_check_{self.book_id}").disabled)

    def test_the_arrow_keys_press_the_arrows(self) -> None:
        self.finish(2)
        with patch("mdcs.browser_script.components.html") as embed:
            self.run_with()
        embed.assert_called()
        script = embed.call_args[0][0]
        self.assertIn("ArrowLeft", script)
        self.assertIn("ArrowRight", script)
        self.assertIn("\\u25c0".encode().decode("unicode_escape"), script)
        self.assertIn('tag === "TEXTAREA"', script)
        self.assertEqual(embed.call_args[1], {"height": 0})

    def test_correcting_still_works_on_whatever_page_is_shown(self) -> None:
        self.finish(3)
        app = self.run_with([self.stop(n, str(n)) for n in range(1, 4)])
        app.button(key=f"cloud_page_forward_{self.book_id}").click().run()
        self.assertIn("Correct this page", [button.label for button in app.button])
        self.assertTrue(app.button(key=f"cloud_page_edit_{self.book_id}_2"))


class FailedPagePreviewTests(unittest.TestCase):
    def test_a_failed_page_shows_the_reason_and_no_transcription(self) -> None:
        store = FakeObjectStore()
        store.put("books/book-1/pages/00009.png", b"png")

        def script() -> None:
            from mdcs.cloud import progress_view

            progress_view.render_page_preview(
                {
                    "book_id": "book-1",
                    "page_number": 9,
                    "status": "failed",
                    "error": "the vision service refused the key",
                    "image_key": "books/book-1/pages/00009.png",
                    "text": None,
                }
            )

        with patch.object(progress_view, "objects", store):
            app = AppTest.from_function(script, default_timeout=30).run()

        self.assertEqual(list(app.exception), [])
        self.assertEqual(list(app.text_area), [])
        self.assertIn("refused the key", app.warning[0].value)
        self.assertIn("Nothing was written over it", app.caption[0].value)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()


class UploadLineTests(unittest.TestCase):
    """The count the database does not have yet.

    A book planned mid-upload showed 45 pages, all read, nothing failed —
    while the browser was on file 82 of 700. Nothing on the page could
    contradict it, which is what made the loss invisible (EL-097).
    """

    def line(self, **kwargs) -> str:
        from mdcs.cloud import ingest

        return progress_view.upload_line(ingest.UploadActivity(**kwargs))

    def test_an_upload_in_flight_names_both_numbers(self) -> None:
        said = self.line(live=True, expected=700, stored=82, failed=0)
        self.assertIn("700", said)
        self.assertIn("82", said)
        self.assertIn("Keep this tab open", said)

    def test_an_upload_that_fell_short_says_so(self) -> None:
        said = self.line(finished=True, expected=700, stored=82, failed=3)
        self.assertIn("82 of 700", said)
        self.assertIn("3 could not be sent", said)
        self.assertIn("full original set", said)

    def test_a_complete_upload_says_it_is_complete(self) -> None:
        said = self.line(finished=True, expected=700, stored=700, failed=0)
        self.assertIn("All 700", said)

    def test_a_browser_that_stopped_is_not_reported_as_finished(self) -> None:
        said = self.line(expected=700, stored=82)
        self.assertIn("stopped at", said)

        self.assertIn("wait", said)
        self.assertIn("full original set", said)

    def test_an_upload_that_said_nothing_draws_no_line(self) -> None:
        self.assertEqual(self.line(), "")


class StalledBookNoticeTests(unittest.TestCase):
    """A book that has stopped must not look like a book that is working.

    This is the EL-115 complaint written as a test: "Counting the pages…"
    was shown for sixteen hours with nothing behind it, and a person with
    no way to tell a stalled book from a slow one re-uploads a book that is
    already safely stored.
    """

    def note(self, status: str, still_for: float, **counts: int) -> str:
        return progress_view.stall_notice(
            {"status": status}, db.BookProgress(**counts), still_for
        )

    def test_a_book_that_is_moving_says_nothing_extra(self) -> None:
        self.assertEqual(self.note("reading", 5.0, total=10, done=3), "")

    def test_stillness_shorter_than_the_threshold_says_nothing(self) -> None:
        self.assertEqual(
            self.note(
                "inspecting", progress_view.STALL_NOTICE_SECONDS - 1.0
            ),
            "",
        )

    def test_a_finished_book_is_never_called_stalled(self) -> None:
        # A complete book stops changing for ever, which is not a fault.
        for status in ("complete", "failed", "awaiting_upload"):
            with self.subTest(status=status):
                self.assertEqual(self.note(status, 86_400.0), "")

    def test_a_stopped_book_says_what_is_wrong_and_that_nothing_is_lost(
        self,
    ) -> None:
        said = self.note("inspecting", 600.0)
        self.assertIn("10 minutes", said)
        self.assertIn("stored and safe", said)
        self.assertIn("none of it needs sending again", said)
        self.assertIn("picked up again by itself", said)

    def test_a_stalled_reading_counts_the_pages_already_safe(self) -> None:
        said = self.note("reading", 600.0, total=757, done=738)
        self.assertIn("738 page(s) already read are saved and safe", said)
        self.assertIn("Nothing needs sending again", said)

    def test_the_notice_never_names_the_machinery(self) -> None:
        # Same constraint the status words are held to: this is read by the
        # person who owns the book, not by whoever maintains the pipeline.
        for status in ("inspecting", "reading"):
            said = self.note(status, 3_600.0, total=5, done=2).lower()
            for word in ("modal", "mdcs_pages", "bucket", "worker", "spawn"):
                with self.subTest(status=status, word=word):
                    self.assertNotIn(word, said)


class WhenTheNoticeAppearsTests(unittest.TestCase):
    """The clock behind the notice, which must cost no extra query."""

    def setUp(self) -> None:
        self.state: dict[str, object] = {}
        patcher = patch.object(progress_view, "st")
        self.st = patcher.start()
        self.addCleanup(patcher.stop)
        self.st.session_state = self.state

    def still(self, status: str, done: int, now: float) -> float:
        return progress_view._still_for(
            "book-1",
            {"status": status, "updated_at": None},
            db.BookProgress(total=10, done=done),
            now=now,
        )

    def test_the_clock_starts_at_zero_and_runs_while_nothing_changes(
        self,
    ) -> None:
        self.assertEqual(self.still("reading", 3, 1_000.0), 0.0)
        self.assertEqual(self.still("reading", 3, 1_300.0), 300.0)

    def test_a_page_finishing_resets_the_clock(self) -> None:
        self.still("reading", 3, 1_000.0)
        self.assertEqual(self.still("reading", 3, 1_300.0), 300.0)
        # One more page read: the book is alive, so the wait starts over.
        self.assertEqual(self.still("reading", 4, 1_301.0), 0.0)

    def test_a_reading_book_is_not_judged_by_its_own_record(self) -> None:
        """`updated_at` is written once when a reading starts.

        Trusting it would call every healthy long book stalled — the trap
        `ingest._reading_has_stalled` documents.
        """
        from datetime import datetime, timedelta, timezone

        long_ago = datetime.now(timezone.utc) - timedelta(hours=3)
        seconds = progress_view._still_for(
            "book-1",
            {"status": "reading", "updated_at": long_ago},
            db.BookProgress(total=10, done=3),
            now=1_000.0,
        )
        self.assertEqual(seconds, 0.0)

    def test_a_book_that_is_not_reading_is_judged_by_its_record(self) -> None:
        """So a stall that began before this tab opened is still seen."""
        from datetime import datetime, timedelta, timezone

        long_ago = datetime.now(timezone.utc) - timedelta(minutes=40)
        seconds = progress_view._still_for(
            "book-1",
            {"status": "inspecting", "updated_at": long_ago},
            db.BookProgress(),
            now=1_000.0,
        )
        self.assertGreater(seconds, progress_view.STALL_NOTICE_SECONDS)
