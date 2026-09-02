from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cloud_fakes import FakeDatabase, FakeObjectStore  # noqa: E402

from mdcs.cloud import db, objects, progress_view  # noqa: E402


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


class DashboardTests(unittest.TestCase):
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

    def test_a_complete_upload_says_it_is_complete(self) -> None:
        said = self.line(finished=True, expected=700, stored=700, failed=0)
        self.assertIn("All 700", said)

    def test_a_browser_that_stopped_is_not_reported_as_finished(self) -> None:
        said = self.line(expected=700, stored=82)
        self.assertIn("stopped at", said)

    def test_an_upload_that_said_nothing_draws_no_line(self) -> None:
        self.assertEqual(self.line(), "")
