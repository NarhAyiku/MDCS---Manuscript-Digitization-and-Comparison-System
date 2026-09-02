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
