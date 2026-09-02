from __future__ import annotations

import io
import sys
import tempfile
import json
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cloud_fakes import FakeDatabase, FakeObjectStore  # noqa: E402

from mdcs.cloud import ingest, objects  # noqa: E402


def a_pdf(pages: int) -> bytes:
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    document = canvas.Canvas(buffer)
    for number in range(pages):
        document.drawString(72, 720, f"Page {number + 1}")
        document.showPage()
    document.save()
    return buffer.getvalue()


def a_photograph() -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (60, 80), "white").save(buffer, format="JPEG")
    return buffer.getvalue()


def _expand_pool(pool: dict) -> list[str]:
    """Rebuild the full URLs from the compact pool, as the panel's JS does."""
    urls = []
    for index, tail in enumerate(pool["tails"]):
        query = list(pool["shape"])
        for entry in pool["varying"]:
            query[entry["at"]] = f"{entry['name']}={entry['values'][index]}"
        urls.append(pool["prefix"] + tail + "?" + "&".join(query))
    return urls


class IngestTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.store = FakeObjectStore()
        self.database = FakeDatabase()
        self.patchers = [
            patch.object(ingest, "objects", self.store),
            patch.object(ingest, "db", self.database),
        ]
        for patcher in self.patchers:
            patcher.start()
        self.workdir = tempfile.TemporaryDirectory()

    def tearDown(self) -> None:
        self.workdir.cleanup()
        for patcher in reversed(self.patchers):
            patcher.stop()

    def a_book(self, **kwargs) -> ingest.UploadSession:
        return ingest.open_upload(title="Kasa", **kwargs)

    def upload(self, session, slot: int, data: bytes, *, age: float = 300.0) -> str:
        key = objects.source_key(session.book_id, session.upload_batch, slot)
        self.store.put(key, data, age_seconds=age)
        return key

    def inspect(self, book_id: str):
        return ingest.inspect_uploads(book_id, workdir=self.workdir.name)


class OpeningAnUploadTests(IngestTestCase):
    def test_the_book_record_exists_before_any_byte_is_sent(self) -> None:
        session = self.a_book(owner_id="user-1")
        book = self.database.get_book(session.book_id)
        self.assertEqual(book["status"], "awaiting_upload")
        self.assertEqual(book["owner_id"], "user-1")
        self.assertEqual(self.store.contents, {})

    def test_every_destination_is_inside_this_book_and_this_visit(self) -> None:
        session = self.a_book()
        prefix = objects.source_prefix(session.book_id, session.upload_batch)
        self.assertTrue(session.tickets)
        for ticket in session.tickets:
            self.assertTrue(ticket.key.startswith(prefix))

    def test_the_payload_carries_the_header_the_browser_must_send(self) -> None:
        payload = self.a_book().as_payload()
        self.assertEqual(
            payload["pool"]["headers"]["Content-Type"],
            ingest.UPLOAD_CONTENT_TYPE,
        )
        self.assertEqual(payload["pool"]["method"], "PUT")

    def test_the_payload_is_sent_in_one_encoding_not_both(self) -> None:
        # Carrying both forms would hand back the saving the compact one
        # exists for, so exactly one of them is present.
        payload = self.a_book().as_payload()
        self.assertIn("pool", payload)
        self.assertNotIn("slots", payload)

    def test_a_pool_large_enough_for_a_long_book_stays_small(self) -> None:
        # The pool used to be capped at 60 because the payload was the whole
        # URL per slot. This is the guard on that not coming back.
        session = ingest.open_upload(title="Long", slot_count=700)
        payload = session.as_payload()
        per_slot = len(json.dumps(payload)) / 700
        self.assertLess(per_slot, 150)

    def test_a_second_visit_gets_fresh_urls_for_the_same_keys(self) -> None:
        session = self.a_book()
        again = ingest.open_upload_destinations(
            session.book_id, session.upload_batch
        )
        rebuilt = _expand_pool(again["pool"])
        self.assertEqual(len(rebuilt), len(session.tickets))
        for url, ticket in zip(rebuilt, session.tickets):
            self.assertIn(ticket.key, url)

    def test_two_visits_to_the_same_book_do_not_share_a_prefix(self) -> None:
        first = self.a_book()
        second = self.a_book()
        self.assertNotEqual(first.upload_batch, second.upload_batch)


class InspectionTests(IngestTestCase):
    def test_a_pdf_and_a_photograph_become_one_page_plan(self) -> None:
        session = self.a_book()
        self.upload(session, 0, a_pdf(3))
        self.upload(session, 1, a_photograph())

        result = self.inspect(session.book_id)

        self.assertEqual(result.total_pages, 4)
        numbers = sorted(
            page["page_number"]
            for key, page in self.database.pages.items()
            if key[0] == session.book_id
        )
        self.assertEqual(numbers, [1, 2, 3, 4])
        indexes = [
            self.database.get_page(session.book_id, number)["source_index"]
            for number in numbers
        ]
        # Three pages inside one file, then the first page of the next.
        self.assertEqual(indexes, [0, 1, 2, 0])
        self.assertEqual(
            self.database.get_book(session.book_id)["status"], "ready"
        )
        self.assertEqual(
            self.database.get_book(session.book_id)["total_pages"], 4
        )

    def test_inspection_never_renders_a_page(self) -> None:
        session = self.a_book()
        self.upload(session, 0, a_pdf(5))
        self.inspect(session.book_id)
        # Only the source was fetched; no page image was written back.
        self.assertEqual(len(self.store.downloads), 1)
        self.assertFalse(
            [key for key in self.store.contents if "/pages/" in key]
        )

    def test_what_arrived_is_recorded_on_the_book(self) -> None:
        session = self.a_book()
        key = self.upload(session, 0, a_photograph())
        self.inspect(session.book_id)
        sources = self.database.get_book(session.book_id)["sources"]
        self.assertEqual([item["key"] for item in sources], [key])

    def test_one_unreadable_file_does_not_cost_the_rest_of_the_book(
        self,
    ) -> None:
        session = self.a_book()
        self.upload(session, 0, b"this is not a document at all")
        self.upload(session, 1, a_pdf(2))

        result = self.inspect(session.book_id)

        # The junk file counts as one page rather than nothing, matching
        # mdcs.intake: an unreadable file is reported when it is read.
        self.assertEqual(result.total_pages, 3)
        self.assertEqual(
            self.database.get_book(session.book_id)["status"], "ready"
        )

    def test_an_empty_object_is_not_a_blank_page(self) -> None:
        session = self.a_book()
        self.upload(session, 0, b"")
        self.upload(session, 1, a_photograph())
        result = self.inspect(session.book_id)
        self.assertEqual(result.total_pages, 1)
        self.assertEqual(result.source_count, 1)

    def test_nothing_in_the_bucket_leaves_the_book_saying_why(self) -> None:
        session = self.a_book()
        with self.assertRaises(Exception):
            self.inspect(session.book_id)
        book = self.database.get_book(session.book_id)
        self.assertEqual(book["status"], "failed")
        self.assertIn("Nothing arrived", book["error"])

    def test_running_inspection_twice_does_not_undo_a_finished_page(
        self,
    ) -> None:
        session = self.a_book()
        self.upload(session, 0, a_pdf(3))
        self.inspect(session.book_id)
        self.database.write_page_result(
            book_id=session.book_id, page_number=2, text="already read"
        )

        self.inspect(session.book_id)

        page = self.database.get_page(session.book_id, 2)
        self.assertEqual(page["status"], "done")
        self.assertEqual(page["text"], "already read")

    def test_a_page_plan_that_did_not_reach_the_database_is_caught(
        self,
    ) -> None:
        """The stubs are written with "on conflict do nothing", so the
        driver reporting zero is legitimate on a re-run and proves nothing.
        Reading the count back is what separates a book that says it has
        four hundred pages from one that has them."""
        session = self.a_book()
        self.upload(session, 0, a_pdf(3))
        with patch.object(
            self.database, "create_page_stubs", lambda book_id, stubs: 0
        ):
            with self.assertRaises(ingest.CloudIngestError) as caught:
                self.inspect(session.book_id)
        self.assertIn("planned as 3 pages", str(caught.exception))
        self.assertIn("holds 0", str(caught.exception))
        self.assertEqual(
            self.database.get_book(session.book_id)["status"], "failed"
        )

    def test_an_unknown_book_is_refused_rather_than_invented(self) -> None:
        with self.assertRaises(ValueError):
            self.inspect("no-such-book")


class SettlingTests(unittest.TestCase):
    def test_a_prefix_that_is_still_growing_has_not_settled(self) -> None:
        store = FakeObjectStore()
        store.put("books/b/source/x/0000-a", b"a", age_seconds=600)
        store.put("books/b/source/x/0001-b", b"b", age_seconds=1)
        self.assertFalse(
            ingest.uploads_have_settled(store.list_objects("books/b/"))
        )

    def test_a_prefix_that_has_stopped_changing_has_settled(self) -> None:
        store = FakeObjectStore()
        store.put("books/b/source/x/0000-a", b"a", age_seconds=600)
        self.assertTrue(
            ingest.uploads_have_settled(store.list_objects("books/b/"))
        )

    def test_an_empty_prefix_is_not_a_settled_one(self) -> None:
        self.assertFalse(ingest.uploads_have_settled([]))

    def test_an_unreadable_timestamp_is_treated_as_old(self) -> None:
        stale = objects.StoredObject(key="k", size=1, last_modified=None)
        self.assertTrue(ingest.uploads_have_settled([stale]))


class AdvanceTests(IngestTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.started: list[str] = []
        self.read: list[str] = []
        self.patchers.append(
            patch.object(
                ingest, "start_inspection", lambda book_id: self.started.append(book_id)
            )
        )
        self.patchers.append(
            patch.object(
                ingest,
                "start_reading",
                lambda book_id: (self.read.append(book_id), "local")[1],
            )
        )
        for patcher in self.patchers[-2:]:
            patcher.start()

    def test_an_empty_prefix_waits(self) -> None:
        session = self.a_book()
        self.assertEqual(
            ingest.advance_book(session.book_id), "waiting-for-upload"
        )
        self.assertEqual(self.started, [])

    def test_an_upload_still_arriving_is_left_alone(self) -> None:
        session = self.a_book()
        self.upload(session, 0, a_photograph(), age=1.0)
        self.assertEqual(
            ingest.advance_book(session.book_id), "upload-in-progress"
        )
        self.assertEqual(self.started, [])

    def test_a_settled_upload_starts_inspection_exactly_once(self) -> None:
        session = self.a_book()
        self.upload(session, 0, a_photograph(), age=600.0)

        self.assertEqual(ingest.advance_book(session.book_id), "inspecting")
        # A second watcher a moment later sees a book already moving.
        self.assertEqual(ingest.advance_book(session.book_id), "inspecting")

        self.assertEqual(self.started, [session.book_id])

    def test_a_book_still_being_inspected_is_left_alone(self) -> None:
        session = self.a_book()
        self.database.set_book_status(session.book_id, "inspecting")
        self.assertEqual(ingest.advance_book(session.book_id), "inspecting")
        self.assertEqual(self.started, [])

    def test_an_inspection_that_died_is_started_again(self) -> None:
        """The one state nothing else would ever move it out of."""
        from datetime import datetime, timedelta, timezone

        session = self.a_book()
        self.database.set_book_status(session.book_id, "inspecting")
        self.database.books[session.book_id]["updated_at"] = datetime.now(
            timezone.utc
        ) - timedelta(seconds=ingest.INSPECTION_TIMEOUT_SECONDS + 60)

        self.assertEqual(
            ingest.advance_book(session.book_id), "inspecting-again"
        )
        self.assertEqual(self.started, [session.book_id])

    def test_a_ready_book_is_handed_to_the_workers(self) -> None:
        session = self.a_book()
        self.database.set_book_status(session.book_id, "ready")
        self.assertEqual(ingest.advance_book(session.book_id), "reading")
        self.assertEqual(self.read, [session.book_id])

    def test_a_book_whose_pages_are_all_attempted_is_finished(self) -> None:
        session = self.a_book()
        self.upload(session, 0, a_pdf(2))
        self.inspect(session.book_id)
        self.database.set_book_status(session.book_id, "reading")
        self.database.write_page_result(
            book_id=session.book_id, page_number=1, text="one"
        )
        self.database.write_page_failure(
            book_id=session.book_id, page_number=2, error="the service refused"
        )

        with patch("mdcs.cloud.tasks.db", self.database):
            self.assertEqual(ingest.advance_book(session.book_id), "complete")

        book = self.database.get_book(session.book_id)
        self.assertEqual(book["status"], "complete")
        self.assertIn("1 page(s) could not be read", book["error"])

    def test_a_book_still_being_read_is_not_declared_finished(self) -> None:
        session = self.a_book()
        self.upload(session, 0, a_pdf(2))
        self.inspect(session.book_id)
        self.database.set_book_status(session.book_id, "reading")
        self.database.write_page_result(
            book_id=session.book_id, page_number=1, text="one"
        )
        self.assertEqual(ingest.advance_book(session.book_id), "reading")

    def test_an_unknown_book_is_named_rather_than_crashed_on(self) -> None:
        self.assertEqual(ingest.advance_book("nobody"), "unknown-book")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()


class UploadActivityTests(IngestTestCase):
    """The channel the browser uses to say whether it is still uploading."""

    def mark(self, book_id: str, visit: str, kind: str, body: dict, *, age: float) -> None:
        self.store.put(
            objects.upload_marker_key(book_id, visit, kind),
            json.dumps(body).encode("utf-8"),
            age_seconds=age,
        )

    def test_a_fresh_heartbeat_means_the_upload_is_still_running(self) -> None:
        session = self.a_book()
        self.mark(
            session.book_id, "v1", "active",
            {"expected": 700, "stored": 45, "failed": 0}, age=4.0,
        )
        activity = ingest.upload_activity(session.book_id)
        self.assertTrue(activity.live)
        self.assertFalse(activity.finished)
        self.assertEqual(activity.expected, 700)
        self.assertEqual(activity.stored, 45)

    def test_a_finished_marker_means_the_upload_is_over(self) -> None:
        session = self.a_book()
        self.mark(
            session.book_id, "v1", "done",
            {"expected": 12, "stored": 12, "failed": 0}, age=1.0,
        )
        activity = ingest.upload_activity(session.book_id)
        self.assertTrue(activity.finished)
        self.assertFalse(activity.live)

    def test_a_heartbeat_that_stopped_claims_nothing_either_way(self) -> None:
        # The tab was closed mid-upload. Neither "still going" nor
        # "finished" is true, so the settle timer has to decide.
        session = self.a_book()
        self.mark(session.book_id, "v1", "active", {"expected": 700}, age=900.0)
        activity = ingest.upload_activity(session.book_id)
        self.assertFalse(activity.live)
        self.assertFalse(activity.finished)
        self.assertFalse(activity.known)

    def test_the_newest_visit_answers_not_an_older_finished_one(self) -> None:
        # Somebody uploaded, finished, then started adding more files. The
        # first visit's "done" must not say the second visit is over.
        session = self.a_book()
        self.mark(session.book_id, "v1", "done", {"stored": 20}, age=600.0)
        self.mark(session.book_id, "v2", "active", {"expected": 30}, age=3.0)
        activity = ingest.upload_activity(session.book_id)
        self.assertTrue(activity.live)
        self.assertFalse(activity.finished)

    def test_no_marker_at_all_claims_nothing(self) -> None:
        self.assertFalse(ingest.upload_activity(self.a_book().book_id).known)

    def test_a_marker_that_is_not_json_claims_nothing_and_does_not_raise(self) -> None:
        session = self.a_book()
        self.store.put(
            objects.upload_marker_key(session.book_id, "v1", "active"),
            b"<html>not json</html>",
            age_seconds=2.0,
        )
        activity = ingest.upload_activity(session.book_id)
        self.assertTrue(activity.live)
        self.assertIsNone(activity.expected)


class SettlingWithAPanelTests(IngestTestCase):
    """A stall in an upload is not the end of one.

    This is the regression that cost a 700-page book most of its pages: a
    forty-second lull in an hour-long upload passed the settle timer, the
    book was planned from what had arrived, and everything still to come was
    left out of it.
    """

    def stalled(self) -> list[objects.StoredObject]:
        store = FakeObjectStore()
        store.put("books/b/source/x/0000-a", b"a", age_seconds=600)
        store.put("books/b/source/x/0044-b", b"b", age_seconds=40)
        return store.list_objects("books/b/")

    def test_a_stall_is_not_the_end_when_the_panel_says_it_is_sending(self) -> None:
        self.assertFalse(
            ingest.uploads_have_settled(
                self.stalled(), activity=ingest.UploadActivity(live=True)
            )
        )

    def test_a_long_stall_is_still_not_the_end_while_the_panel_is_live(self) -> None:
        store = FakeObjectStore()
        store.put("books/b/source/x/0000-a", b"a", age_seconds=100_000)
        self.assertFalse(
            ingest.uploads_have_settled(
                store.list_objects("books/b/"),
                activity=ingest.UploadActivity(live=True),
            )
        )

    def test_a_finished_panel_needs_no_timer_at_all(self) -> None:
        store = FakeObjectStore()
        store.put("books/b/source/x/0000-a", b"a", age_seconds=0.0)
        self.assertTrue(
            ingest.uploads_have_settled(
                store.list_objects("books/b/"),
                activity=ingest.UploadActivity(finished=True),
            )
        )

    def test_the_fallback_timer_is_long_enough_to_ride_out_a_stall(self) -> None:
        # 40 seconds of silence was what fooled the old rule.
        self.assertGreater(ingest.UPLOAD_SETTLE_SECONDS, 60.0)
        self.assertFalse(ingest.uploads_have_settled(self.stalled()))

    def test_a_live_panel_holds_the_book_at_awaiting_upload(self) -> None:
        session = self.a_book()
        self.upload(session, 0, a_photograph(), age=600.0)
        self.store.put(
            objects.upload_marker_key(session.book_id, "v1", "active"),
            b'{"expected": 700, "stored": 1}',
            age_seconds=2.0,
        )
        with patch.object(ingest, "start_inspection") as inspection:
            self.assertEqual(
                ingest.advance_book(session.book_id), "upload-in-progress"
            )
        inspection.assert_not_called()
        self.assertEqual(
            self.database.get_book(session.book_id)["status"], "awaiting_upload"
        )

    def test_a_finished_panel_starts_inspection_without_waiting(self) -> None:
        session = self.a_book()
        self.upload(session, 0, a_photograph(), age=0.0)
        self.store.put(
            objects.upload_marker_key(session.book_id, "v1", "done"),
            b'{"expected": 1, "stored": 1, "failed": 0}',
            age_seconds=0.0,
        )
        with patch.object(ingest, "start_inspection") as inspection:
            self.assertEqual(ingest.advance_book(session.book_id), "inspecting")
        inspection.assert_called_once_with(session.book_id)


class LateArrivalTests(IngestTestCase):
    """Nothing that reached the bucket may stay out of the book."""

    def test_inspection_adds_late_files_and_leaves_read_pages_alone(self) -> None:
        session = self.a_book()
        for slot in range(3):
            self.upload(session, slot, a_photograph())
        first = self.inspect(session.book_id)
        self.assertEqual(first.total_pages, 3)

        # Page 2 is read, and only then do the rest of the files arrive —
        # exactly what happened when the panel kept uploading into a book
        # that had already been planned.
        self.database.write_page_result(
            book_id=session.book_id, page_number=2, text="already read"
        )
        for slot in range(3, 7):
            self.upload(session, slot, a_photograph())

        second = self.inspect(session.book_id)
        self.assertEqual(second.total_pages, 7)
        self.assertEqual(second.stubs_written, 4)
        self.assertEqual(self.database.book_progress(session.book_id).total, 7)
        # The reading that existed is untouched.
        page = self.database.get_page(session.book_id, 2)
        self.assertEqual(page["status"], "done")
        self.assertEqual(page["text"], "already read")
        # And the new pages carry on the numbering in key order.
        added = [
            self.database.get_page(session.book_id, number)
            for number in range(4, 8)
        ]
        self.assertEqual(
            [page["source_key"] for page in added],
            [
                objects.source_key(session.book_id, session.upload_batch, slot)
                for slot in range(3, 7)
            ],
        )

    def test_re_inspecting_an_unchanged_book_changes_nothing(self) -> None:
        session = self.a_book()
        for slot in range(3):
            self.upload(session, slot, a_photograph())
        self.inspect(session.book_id)
        again = self.inspect(session.book_id)
        self.assertEqual(again.total_pages, 3)
        self.assertEqual(again.stubs_written, 0)
        self.assertEqual(self.database.book_progress(session.book_id).total, 3)

    def test_unplanned_sources_names_exactly_what_was_left_out(self) -> None:
        session = self.a_book()
        for slot in range(2):
            self.upload(session, slot, a_photograph())
        self.inspect(session.book_id)
        self.assertEqual(ingest.unplanned_sources(session.book_id), [])
        late = self.upload(session, 2, a_photograph())
        self.assertEqual(
            [item.key for item in ingest.unplanned_sources(session.book_id)],
            [late],
        )

    def test_a_finished_book_with_files_left_out_is_inspected_again(self) -> None:
        session = self.a_book()
        self.upload(session, 0, a_photograph())
        self.inspect(session.book_id)
        self.database.write_page_result(
            book_id=session.book_id, page_number=1, text="read"
        )
        self.database.set_book_status(session.book_id, "complete")
        self.upload(session, 1, a_photograph(), age=600.0)
        with patch.object(ingest, "start_inspection") as inspection:
            self.assertEqual(
                ingest.advance_book(session.book_id), "inspecting-late-arrivals"
            )
        inspection.assert_called_once_with(session.book_id)

    def test_a_finished_book_with_nothing_left_out_is_left_alone(self) -> None:
        session = self.a_book()
        self.upload(session, 0, a_photograph())
        self.inspect(session.book_id)
        self.database.set_book_status(session.book_id, "complete")
        with patch.object(ingest, "start_inspection") as inspection:
            self.assertEqual(ingest.advance_book(session.book_id), "complete")
        inspection.assert_not_called()

    def test_a_book_still_receiving_files_is_not_re_inspected_yet(self) -> None:
        session = self.a_book()
        self.upload(session, 0, a_photograph())
        self.inspect(session.book_id)
        self.database.set_book_status(session.book_id, "complete")
        self.upload(session, 1, a_photograph(), age=1.0)
        self.store.put(
            objects.upload_marker_key(session.book_id, "v9", "active"),
            b'{"expected": 300}',
            age_seconds=1.0,
        )
        with patch.object(ingest, "start_inspection") as inspection:
            ingest.advance_book(session.book_id)
        inspection.assert_not_called()


class ContinuingAnUploadTests(IngestTestCase):
    """A second visit adds to the book instead of overwriting it."""

    def test_a_continuing_pool_starts_past_what_is_already_stored(self) -> None:
        session = self.a_book()
        for slot in range(5):
            self.upload(session, slot, a_photograph())
        payload = ingest.open_upload_destinations(
            session.book_id,
            session.upload_batch,
            slot_count=3,
            continuing=True,
        )
        self.assertEqual(payload["first_slot"], 5)
        stored = set(self.store.contents)
        for url in _expand_pool(payload["pool"]):
            self.assertFalse(
                any(url.startswith(f"https://storage.invalid/bucket/{key}?") for key in stored),
                "a continuing pool must not point at a key already stored",
            )

    def test_an_ordinary_re_mint_still_starts_at_the_beginning(self) -> None:
        session = self.a_book()
        payload = ingest.open_upload_destinations(
            session.book_id, session.upload_batch, slot_count=2
        )
        self.assertEqual(payload["first_slot"], 0)

    def test_the_slot_in_a_key_can_be_read_back(self) -> None:
        key = objects.source_key("book", "batch", 417)
        self.assertEqual(objects.slot_of(key), 417)
        self.assertEqual(objects.slot_of("books/b/control/v1.active"), -1)


class ControlDestinationTests(IngestTestCase):
    """The panel is handed somewhere to say what it is doing."""

    def test_the_payload_carries_both_markers_and_the_heartbeat(self) -> None:
        payload = self.a_book().as_payload()
        control = payload["control"]
        self.assertEqual(
            control["heartbeat_seconds"], ingest.UPLOAD_HEARTBEAT_SECONDS
        )
        self.assertTrue(control["active"]["url"])
        self.assertTrue(control["done"]["url"])

    def test_the_markers_are_not_inside_the_pages_prefix(self) -> None:
        # An inspection task that mistook a marker for a photograph would
        # put a blank leaf in the middle of the book.
        session = self.a_book()
        pages = objects.source_prefix(session.book_id)
        for ticket in (session.active_ticket, session.done_ticket):
            self.assertFalse(ticket.key.startswith(pages))
            self.assertTrue(
                ticket.key.startswith(objects.control_prefix(session.book_id))
            )

    def test_a_marker_is_never_read_as_a_page(self) -> None:
        session = self.a_book()
        self.upload(session, 0, a_photograph())
        self.store.put(session.active_ticket.key, b'{"expected": 1}')
        result = self.inspect(session.book_id)
        self.assertEqual(result.source_count, 1)
        self.assertEqual(result.total_pages, 1)

    def test_each_visit_gets_markers_of_its_own(self) -> None:
        session = self.a_book()
        second = ingest.open_upload_destinations(
            session.book_id, session.upload_batch, slot_count=2
        )
        self.assertNotEqual(
            session.active_ticket.key, second["control"]["active"]["key"]
        )


class PageOrderTests(IngestTestCase):
    """Page order is the slot number, and stays so past four digits."""

    def test_a_book_past_nine_thousand_pages_stays_in_order(self) -> None:
        session = self.a_book()
        # "10000" sorts before "9999" as text, so a book long enough to
        # reach five digits would be bound with its last thousand pages in
        # front of the ones before them.
        for slot in (9998, 9999, 10000, 10001):
            self.upload(session, slot, a_photograph())
        found = ingest.discover_uploads(session.book_id, session.upload_batch)
        self.assertEqual(
            [objects.slot_of(item.key) for item in found],
            [9998, 9999, 10000, 10001],
        )

    def test_slots_of_different_widths_still_sort_by_number(self) -> None:
        session = self.a_book()
        for slot in (7, 82, 1200):
            self.upload(session, slot, a_photograph())
        found = ingest.discover_uploads(session.book_id, session.upload_batch)
        self.assertEqual(
            [objects.slot_of(item.key) for item in found], [7, 82, 1200]
        )


class TheSevenHundredPageBookTests(IngestTestCase):
    """The reported failure, reproduced end to end.

    A person chose 700 photographs. The panel uploaded them a few at a
    time. Forty seconds passed with nothing landing — ordinary, in an hour
    of uploading over a home connection — and the poller read that silence
    as the end of the upload. The book was planned from the 45 files that
    had arrived; the 37 already stored behind them were never looked at
    again; and when those 45 finished reading the page reran whole, took
    the upload panel off the screen, and killed the 618 files still queued
    in the browser. The reader was shown a finished 45-page book.

    This walks the same sequence and insists on a different ending.
    """

    def poll(self) -> str:
        """One turn of the dashboard's clock."""
        with patch.object(ingest, "start_inspection"), patch.object(
            ingest, "start_reading", return_value="local"
        ):
            return ingest.advance_book(self.book_id)

    def panel_says(self, kind: str, stored: int, *, age: float = 2.0) -> None:
        self.store.put(
            objects.upload_marker_key(self.book_id, "visit-1", kind),
            json.dumps(
                {"expected": 700, "stored": stored, "failed": 0}
            ).encode("utf-8"),
            age_seconds=age,
        )

    def arrive(self, slots: range, *, age: float) -> None:
        for slot in slots:
            self.upload(self.session, slot, a_photograph(), age=age)

    def setUp(self) -> None:
        super().setUp()
        self.session = self.a_book()
        self.book_id = self.session.book_id

    def test_a_stall_mid_upload_no_longer_ends_the_book(self) -> None:
        # The first 45 files land, and the panel is plainly still working.
        self.panel_says("active", 45)
        self.arrive(range(45), age=30.0)
        self.assertEqual(self.poll(), "upload-in-progress")

        # The stall. Every file is now older than the settle window that
        # used to decide this, and the old rule would have planned the book
        # here — from exactly the 45 pages the owner ended up with.
        self.arrive(range(45), age=45.0)
        self.panel_says("active", 45, age=6.0)
        self.assertEqual(self.poll(), "upload-in-progress")
        self.assertEqual(
            self.database.get_book(self.book_id)["status"], "awaiting_upload"
        )

        # The upload resumes and finishes.
        self.arrive(range(45, 82), age=5.0)
        self.panel_says("done", 82, age=0.0)
        self.assertEqual(self.poll(), "inspecting")

        result = self.inspect(self.book_id)
        self.assertEqual(result.total_pages, 82)
        self.assertEqual(self.database.book_progress(self.book_id).total, 82)
        # In the order they were chosen, with nothing missing and nothing
        # counted twice.
        numbers = sorted(
            page["page_number"]
            for key, page in self.database.pages.items()
            if key[0] == self.book_id
        )
        self.assertEqual(numbers, list(range(1, 83)))
        self.assertEqual(ingest.unplanned_sources(self.book_id), [])

    def test_the_old_rule_would_have_lost_the_book_here(self) -> None:
        """The counter-test: without the panel's word, that same stall is
        indistinguishable from a finished upload. This is what makes the
        marker load-bearing rather than decorative."""
        self.arrive(range(45), age=45.0)
        found = ingest.discover_uploads(self.book_id, self.session.upload_batch)
        self.assertTrue(
            ingest.uploads_have_settled(found, settle_seconds=25.0),
            "the old 25-second window really did call this a finished upload",
        )
        self.assertFalse(
            ingest.uploads_have_settled(
                found, activity=ingest.UploadActivity(live=True)
            )
        )

    def test_a_closed_tab_still_gets_its_pages_read_eventually(self) -> None:
        # Nobody is coming back to press anything, so the fallback timer is
        # the only thing left — and it must still work.
        self.arrive(range(45), age=ingest.UPLOAD_SETTLE_SECONDS + 10)
        self.panel_says("active", 45, age=ingest.UPLOAD_HEARTBEAT_GRACE_SECONDS + 10)
        self.assertEqual(self.poll(), "inspecting")
        self.assertEqual(self.inspect(self.book_id).total_pages, 45)

    def test_files_that_arrive_after_the_book_is_read_are_added(self) -> None:
        # The other half of the loss: 37 objects that were in the bucket
        # before the book was ever declared finished, and stayed there.
        self.arrive(range(45), age=600.0)
        self.inspect(self.book_id)
        for number in range(1, 46):
            self.database.write_page_result(
                book_id=self.book_id, page_number=number, text="read"
            )
        self.database.set_book_status(self.book_id, "complete")
        self.arrive(range(45, 82), age=600.0)

        self.assertEqual(
            len(ingest.unplanned_sources(self.book_id)), 37
        )
        self.assertEqual(self.poll(), "inspecting-late-arrivals")
        self.assertEqual(self.inspect(self.book_id).total_pages, 82)
        # And the 45 that were read are still read.
        self.assertEqual(
            self.database.book_progress(self.book_id).done, 45
        )
        self.assertEqual(
            self.database.book_progress(self.book_id).pending, 37
        )
