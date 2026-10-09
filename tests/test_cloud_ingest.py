from __future__ import annotations

import io
import sys
import tempfile
import json
import unittest
from datetime import datetime, timedelta, timezone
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


class RefusedSpawnTests(IngestTestCase):
    """A provider that will not take the work has to leave a mark.

    The live failure this is written from: a Modal workspace spend limit
    refused every call for sixteen hours. The book sat at ``inspecting``
    with an empty error column, the dashboard said "Counting the pages…",
    and the only evidence anywhere was a traceback the person could not
    reach (EL-115).
    """

    class Refused(Exception):
        pass

    def a_settled_book(self) -> str:
        session = self.a_book()
        self.upload(session, 0, b"page", age=600.0)
        return session.book_id

    def test_a_refused_inspection_is_recorded_on_the_book(self) -> None:
        book_id = self.a_settled_book()
        with patch.object(
            ingest,
            "start_inspection",
            lambda _: (_ for _ in ()).throw(self.Refused("no")),
        ):
            with self.assertRaises(self.Refused):
                ingest.advance_book(book_id)
        book = self.database.get_book(book_id)
        self.assertEqual(book["status"], "failed")
        self.assertIn("would not take the work", book["error"])

    def test_a_stalled_retry_that_is_refused_stops_saying_nothing(self) -> None:
        """The gap that cost sixteen hours: this path recorded nothing, so
        the book kept counting every half hour for ever."""

        book_id = self.a_settled_book()
        self.database.set_book_status(book_id, "inspecting")
        self.database.books[book_id]["updated_at"] = datetime.now(
            timezone.utc
        ) - timedelta(seconds=ingest.INSPECTION_TIMEOUT_SECONDS + 60)
        with patch.object(
            ingest,
            "start_inspection",
            lambda _: (_ for _ in ()).throw(self.Refused("no")),
        ):
            with self.assertRaises(self.Refused):
                ingest.advance_book(book_id)
        book = self.database.get_book(book_id)
        self.assertEqual(book["status"], "failed")
        self.assertTrue(str(book["error"]).strip())

    def test_a_spending_limit_is_said_in_the_owner_s_words(self) -> None:
        class ResourceExhaustedError(Exception):
            pass

        sentence = ingest.refusal_sentence(
            ResourceExhaustedError(
                "Function call failed: workspace billing cycle spend limit "
                "reached"
            )
        )
        self.assertIn("spending limit", sentence)
        self.assertIn("still stored", sentence)
        for jargon in ("Modal", "spawn", "ResourceExhausted", "Traceback"):
            self.assertNotIn(jargon, sentence)

    def test_any_other_refusal_still_says_what_happened(self) -> None:
        sentence = ingest.refusal_sentence(RuntimeError("the socket closed"))
        self.assertIn("the socket closed", sentence)
        self.assertIn("still stored", sentence)

    def test_a_book_recovers_by_itself_once_the_service_answers(self) -> None:
        """Nothing needs re-uploading: a failed book whose sources have no
        pages is inspected again by the ordinary late-arrival path."""

        book_id = self.a_settled_book()
        with patch.object(
            ingest,
            "start_inspection",
            lambda _: (_ for _ in ()).throw(self.Refused("no")),
        ):
            with self.assertRaises(self.Refused):
                ingest.advance_book(book_id)
        started: list[str] = []
        with patch.object(ingest, "start_inspection", started.append):
            self.assertEqual(
                ingest.advance_book(book_id), "inspecting-late-arrivals"
            )
        self.assertEqual(started, [book_id])
        self.assertEqual(self.database.get_book(book_id)["status"], "inspecting")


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


class TwoPanelsOnOneBookTests(IngestTestCase):
    """A `done` marker must never speak for an upload that is still going.

    Two ways this happens, and neither was caught. A person uses the panel
    twice — the summary tells them to, when some files fail — and the second
    send writes a fresh `active` beside the first send's `done`, in the same
    visit. Or two tabs are open on one book, and one of them finishes while
    the other is still sending. Both used to be read as "finished", and a
    book read as finished mid-upload is planned from the part of itself that
    happened to have arrived (EL-097).
    """

    def mark(self, book_id: str, visit: str, kind: str, body: dict, *, age: float) -> None:
        self.store.put(
            objects.upload_marker_key(book_id, visit, kind),
            json.dumps(body).encode("utf-8"),
            age_seconds=age,
        )

    def test_a_second_send_in_one_visit_is_not_read_as_finished(self) -> None:
        session = self.a_book()
        # The first send's finishing mark, then the second send's heartbeat.
        self.mark(session.book_id, "v1", "done", {"stored": 3}, age=40.0)
        self.mark(
            session.book_id, "v1", "active",
            {"expected": 8, "stored": 2}, age=3.0,
        )
        activity = ingest.upload_activity(session.book_id)
        self.assertTrue(activity.live, "a live heartbeat lost to a stale done")
        self.assertFalse(activity.finished)
        self.assertEqual(activity.expected, 8)

    def test_a_live_tab_outranks_another_tab_that_finished(self) -> None:
        session = self.a_book()
        # v2 finished three seconds ago; v1 is still going and its heartbeat
        # is five seconds old. The freshest *marker* is v2's, and picking by
        # that is what used to plan the book while v1 was still sending.
        self.mark(session.book_id, "v1", "active", {"expected": 700, "stored": 90}, age=5.0)
        self.mark(session.book_id, "v2", "done", {"stored": 4}, age=3.0)
        activity = ingest.upload_activity(session.book_id)
        self.assertTrue(activity.live)
        self.assertFalse(activity.finished)
        self.assertEqual(activity.expected, 700)

    def test_a_book_with_a_live_panel_is_not_planned(self) -> None:
        session = self.a_book()
        self.upload(session, 0, b"page", age=600.0)
        self.mark(session.book_id, "v1", "done", {"stored": 1}, age=60.0)
        self.mark(session.book_id, "v1", "active", {"expected": 40}, age=2.0)
        with patch.object(ingest, "start_inspection") as inspection:
            self.assertEqual(
                ingest.advance_book(session.book_id), "upload-in-progress"
            )
        inspection.assert_not_called()

    def test_a_send_that_really_did_finish_is_still_believed(self) -> None:
        # The fix must not turn every `done` into "maybe". One send, one
        # heartbeat, one finishing mark written after it.
        session = self.a_book()
        self.mark(session.book_id, "v1", "active", {"expected": 4, "stored": 4}, age=12.0)
        self.mark(session.book_id, "v1", "done", {"expected": 4, "stored": 4}, age=2.0)
        activity = ingest.upload_activity(session.book_id)
        self.assertTrue(activity.finished)
        self.assertFalse(activity.live)


class OnlyOneCallerStartsTheWorkTests(IngestTestCase):
    """Two watchers of one book must not both spawn the same work.

    Every transition used to be a plain write: read the status, write the
    next one, spawn the task. Two browser polls a millisecond apart both
    read `ready`, both wrote `reading`, and both fanned the same seven
    hundred pages out — every page read twice, paid for twice, and the
    second reading writing an identical row over the first, so nothing in
    the database ever showed that it had happened.
    """

    def a_ready_book(self) -> str:
        session = self.a_book()
        self.upload(session, 0, b"page", age=600.0)
        self.inspect(session.book_id)
        return session.book_id

    def test_a_second_poller_acting_on_a_stale_read_does_not_fan_out_again(
        self,
    ) -> None:
        """The race, as it actually happens.

        Two browsers poll a book within the same millisecond. Both read
        ``ready`` — the second one's read lands before the first one's write
        — and both then act on what they saw. Calling ``advance_book`` twice
        in a row does not reproduce this, because the second call reads a
        status the first has already changed; the stale snapshot is the
        whole of the bug, so the test has to hold one.
        """
        book_id = self.a_ready_book()
        stale = dict(self.database.get_book(book_id))
        self.assertEqual(stale["status"], "ready")
        spawns: list[str] = []
        with patch.object(
            ingest,
            "start_reading",
            lambda book: (spawns.append(book), "modal")[1],
        ):
            self.assertEqual(ingest.advance_book(book_id), "reading")
            with patch.object(self.database, "get_book", return_value=stale):
                self.assertEqual(
                    ingest.advance_book(book_id), "already-moving"
                )
        self.assertEqual(
            spawns, [book_id], "every page would have been read twice"
        )

    def test_a_second_poller_acting_on_a_stale_read_does_not_inspect_again(
        self,
    ) -> None:
        session = self.a_book()
        self.upload(session, 0, b"page", age=600.0)
        stale = dict(self.database.get_book(session.book_id))
        self.assertEqual(stale["status"], "awaiting_upload")
        starts: list[str] = []
        with patch.object(
            ingest, "start_inspection", lambda book: starts.append(book)
        ):
            self.assertEqual(
                ingest.advance_book(session.book_id), "inspecting"
            )
            with patch.object(self.database, "get_book", return_value=stale):
                self.assertEqual(
                    ingest.advance_book(session.book_id), "already-moving"
                )
        self.assertEqual(starts, [session.book_id])

    def test_the_ordinary_sequential_case_still_moves_the_book(self) -> None:
        book_id = self.a_ready_book()
        spawns: list[str] = []
        with patch.object(
            ingest,
            "start_reading",
            lambda book: (spawns.append(book), "modal")[1],
        ):
            self.assertEqual(ingest.advance_book(book_id), "reading")
            self.assertEqual(ingest.advance_book(book_id), "reading")
        self.assertEqual(spawns, [book_id])

    def test_the_loser_does_not_report_that_it_moved_the_book(self) -> None:
        book_id = self.a_ready_book()
        self.database.set_book_status(book_id, "reading")
        with patch.object(ingest, "start_reading") as reading:
            self.assertEqual(ingest.advance_book(book_id), "reading")
        reading.assert_not_called()


class TheBookThatStoppedReadingTests(IngestTestCase):
    """A lost fan-out used to leave a book counting towards a total for ever.

    A book leaves `reading` only when its pages add up to its total, so a
    spawn that never landed — or containers taken away mid-run — left the
    book stuck with pages still pending, no worker anywhere, and no control
    in the interface that could restart it. The stale-page reclaim in
    `db.pending_page_jobs` was written for exactly this and could not be
    reached from the state it was written for.
    """

    def a_reading_book(self, pages: int = 3) -> str:
        session = self.a_book()
        for slot in range(pages):
            self.upload(session, slot, b"page", age=600.0)
        self.inspect(session.book_id)
        self.database.set_book_status(session.book_id, "reading")
        return session.book_id

    def age_everything(self, book_id: str, seconds: float) -> None:
        """Push this book and its pages that far into the past."""
        moment = datetime.now(timezone.utc) - timedelta(seconds=seconds)
        self.database.books[book_id]["updated_at"] = moment
        for key, page in self.database.pages.items():
            if key[0] == book_id:
                page["updated_at"] = moment

    def test_a_book_whose_pages_stopped_moving_is_started_again(self) -> None:
        book_id = self.a_reading_book()
        self.age_everything(book_id, ingest.READING_STALL_SECONDS + 60)
        with patch.object(
            ingest, "start_reading", return_value="modal"
        ) as reading:
            self.assertEqual(ingest.advance_book(book_id), "reading-again")
        reading.assert_called_once_with(book_id)

    def test_a_book_that_is_merely_slow_is_left_alone(self) -> None:
        book_id = self.a_reading_book()
        self.age_everything(book_id, ingest.READING_STALL_SECONDS - 60)
        with patch.object(ingest, "start_reading") as reading:
            self.assertEqual(ingest.advance_book(book_id), "reading")
        reading.assert_not_called()

    def test_the_restart_happens_once_not_on_every_poll(self) -> None:
        # The claim refreshes the book's own timestamp, so the next caller a
        # second later finds a book that is no longer stale.
        book_id = self.a_reading_book()
        self.age_everything(book_id, ingest.READING_STALL_SECONDS + 60)
        starts: list[str] = []
        with patch.object(
            ingest,
            "start_reading",
            lambda book: (starts.append(book), "modal")[1],
        ):
            ingest.advance_book(book_id)
            ingest.advance_book(book_id)
            ingest.advance_book(book_id)
        self.assertEqual(starts, [book_id])

    def test_a_finished_book_is_settled_rather_than_restarted(self) -> None:
        book_id = self.a_reading_book(2)
        for page in (1, 2):
            self.database.write_page_result(
                book_id=book_id, page_number=page, text="read"
            )
        self.age_everything(book_id, ingest.READING_STALL_SECONDS + 60)
        with patch("mdcs.cloud.tasks.db", self.database):
            with patch.object(ingest, "start_reading") as reading:
                self.assertEqual(ingest.advance_book(book_id), "complete")
        reading.assert_not_called()


class TheSweepTests(IngestTestCase):
    """The pipeline's clock, which for a long time was a browser tab.

    `advance_book` had exactly one caller in the repository — the
    dashboard's polling fragment — while the upload panel told the person
    they could close the tab. Everything else in the pipeline is durable;
    only the thing that noticed was not.
    """

    def test_it_advances_a_book_nobody_is_watching(self) -> None:
        session = self.a_book()
        self.upload(session, 0, b"page", age=600.0)
        with patch.object(ingest, "start_inspection") as inspection:
            outcomes = ingest.sweep_books()
        self.assertEqual(outcomes.get(session.book_id), "inspecting")
        inspection.assert_called_once_with(session.book_id)

    def test_a_finished_book_is_not_swept(self) -> None:
        session = self.a_book()
        self.database.set_book_status(session.book_id, "complete")
        self.assertEqual(ingest.sweep_books(), {})

    def test_one_books_failure_does_not_end_the_sweep(self) -> None:
        first = self.a_book()
        self.upload(first, 0, b"page", age=600.0)
        second = self.a_book()
        self.upload(second, 0, b"page", age=600.0)
        calls: list[str] = []

        def explode_once(book_id: str) -> None:
            calls.append(book_id)
            if book_id == first.book_id:
                raise RuntimeError("modal is unreachable")

        with patch.object(ingest, "start_inspection", explode_once):
            outcomes = ingest.sweep_books()
        self.assertEqual(sorted(calls), sorted([first.book_id, second.book_id]))
        self.assertTrue(outcomes[first.book_id].startswith("error:"))
        self.assertEqual(outcomes[second.book_id], "inspecting")

    def test_two_sweeps_at_once_start_the_work_once(self) -> None:
        session = self.a_book()
        self.upload(session, 0, b"page", age=600.0)
        starts: list[str] = []
        with patch.object(
            ingest, "start_inspection", lambda book: starts.append(book)
        ):
            ingest.sweep_books()
            ingest.sweep_books()
        self.assertEqual(starts, [session.book_id])

    def test_a_book_nobody_ever_uploaded_to_is_eventually_closed(self) -> None:
        session = self.a_book()
        self.database.books[session.book_id]["created_at"] = (
            datetime.now(timezone.utc)
            - timedelta(seconds=ingest.ABANDONED_UPLOAD_SECONDS + 60)
        )
        self.assertEqual(ingest.advance_book(session.book_id), "abandoned")
        self.assertEqual(
            self.database.get_book(session.book_id)["status"], "failed"
        )

    def test_a_book_made_a_moment_ago_is_not_closed(self) -> None:
        session = self.a_book()
        self.assertEqual(
            ingest.advance_book(session.book_id), "waiting-for-upload"
        )


class TheWorkContinuesWithoutABrowserTests(IngestTestCase):
    """Inspection must hand on to reading by itself.

    This is the hole the whole upload panel stood over. Inspection ended by
    setting the book to ``ready``, and the only thing in MDCS that moved a
    book from ``ready`` to ``reading`` was the dashboard's polling fragment
    — while the panel told the person, correctly as far as the bytes went,
    that they could close the tab. Closing it during inspection left a fully
    planned book that nothing would ever read.
    """

    def test_the_local_inspector_goes_on_to_read_the_book(self) -> None:
        seen: list[list[str]] = []
        with patch.object(ingest, "modal_configured", return_value=False):
            with patch.object(
                ingest.subprocess, "Popen", lambda argv, **_: seen.append(argv)
            ):
                self.assertEqual(ingest.start_inspection("book-1"), "local")
        self.assertEqual(len(seen), 1)
        self.assertIn("--read", seen[0])
        self.assertIn("book-1", seen[0])

    def test_the_local_reader_does_not_inspect_all_over_again(self) -> None:
        # Re-inspecting would download the whole upload a second time to
        # learn nothing that is not already in the page rows.
        session = self.a_book()
        self.upload(session, 0, b"page", age=600.0)
        self.inspect(session.book_id)
        seen: list[list[str]] = []
        with patch("mdcs.cloud.tasks.db", self.database):
            with patch.object(ingest, "modal_configured", return_value=False):
                with patch.object(
                    ingest.subprocess, "Popen", lambda argv, **_: seen.append(argv)
                ):
                    self.assertEqual(
                        ingest.start_reading(session.book_id), "local"
                    )
        self.assertEqual(len(seen), 1)
        self.assertIn("--read-only", seen[0])
        self.assertNotIn("--read", seen[0])


class TheDeployedWorkerContinuesTooTests(unittest.TestCase):
    """The same two guarantees on the Modal side, read from its source.

    ``modal`` is not installed here — the deployment file cannot be
    imported, only read — so these are checks on the text. That is weaker
    than running it and much stronger than nothing: the failure they guard
    against is somebody removing the hand-off, and the hand-off is one
    identifiable line.
    """

    def source(self) -> str:
        return Path("mdcs/cloud/modal_app.py").read_text(encoding="utf-8")

    def test_inspection_starts_the_reading_when_it_finishes(self) -> None:
        body = self.source().split("def inspect_book(", 1)[1].split("\n@app", 1)[0]
        self.assertIn("claim_book_status", body)
        self.assertIn("read_book.spawn", body)

    def test_it_claims_the_book_rather_than_assuming_it(self) -> None:
        # A browser poll may have got there first. Both must not fan out.
        body = self.source().split("def inspect_book(", 1)[1].split("\n@app", 1)[0]
        self.assertIn('expected="ready"', body)
        self.assertIn('new="reading"', body)

    def test_there_is_a_scheduled_sweep(self) -> None:
        source = self.source()
        self.assertIn("schedule=modal.Period", source)
        self.assertIn("ingest.sweep_books()", source)

    def test_a_book_with_nothing_left_to_read_is_still_settled(self) -> None:
        body = self.source().split("def read_book(", 1)[1].split("\n@app", 1)[0]
        head = body.split("db.set_book_status", 1)[0]
        self.assertIn("finish_book", head, "an early return left it reading")


class InspectingManyFilesAtOnceTests(IngestTestCase):
    """Counting is parallel; numbering is not.

    Inspection is bounded by transfer and renders nothing, so it is the part
    of the pipeline with the most to gain from being done many at a time.
    What must not change is the book: page numbers come from the sorted slot
    order, never from which download happened to finish first.
    """

    def test_the_page_order_does_not_depend_on_the_download_order(self) -> None:
        session = self.a_book()
        for slot in range(12):
            self.upload(session, slot, f"page-{slot}".encode(), age=600.0)

        real_download = self.store.download_to
        order: list[str] = []

        def jumbled(key: str, destination, **kwargs):
            # Finish the later files first, which is what a pool of
            # sixteen lanes against a real bucket does anyway.
            order.append(key)
            return real_download(key, destination, **kwargs)

        with patch.object(self.store, "download_to", jumbled):
            result = self.inspect(session.book_id)

        self.assertEqual(result.total_pages, 12)
        pages = self.database.pages_in_order(session.book_id)
        self.assertEqual(
            [page["source_key"] for page in pages],
            [
                objects.source_key(session.book_id, session.upload_batch, slot)
                for slot in range(12)
            ],
        )

    def test_every_file_gets_its_own_scratch_file(self) -> None:
        # Two downloads in flight that shared a path on disk would hand one
        # file's bytes to the other's page count.
        session = self.a_book()
        for slot in range(6):
            self.upload(session, slot, f"page-{slot}".encode(), age=600.0)
        seen: list[str] = []
        real_download = self.store.download_to

        def note(key: str, destination, **kwargs):
            seen.append(str(destination))
            return real_download(key, destination, **kwargs)

        with patch.object(self.store, "download_to", note):
            self.inspect(session.book_id)
        self.assertEqual(len(seen), len(set(seen)))

    def test_one_unreadable_file_still_costs_only_itself(self) -> None:
        session = self.a_book()
        for slot in range(4):
            self.upload(session, slot, f"page-{slot}".encode(), age=600.0)
        bad = objects.source_key(session.book_id, session.upload_batch, 2)
        real_download = self.store.download_to

        def refuse_one(key: str, destination, **kwargs):
            if key == bad:
                raise objects.ObjectStoreError("it could not be downloaded")
            return real_download(key, destination, **kwargs)

        with patch.object(self.store, "download_to", refuse_one):
            result = self.inspect(session.book_id)
        self.assertEqual(result.total_pages, 3)
        self.assertEqual(len(result.skipped), 1)
        self.assertIn(bad, result.skipped[0])

    def test_the_stubs_are_written_in_batches(self) -> None:
        session = self.a_book()
        for slot in range(ingest.STUB_WRITE_CHUNK + 5):
            self.upload(session, slot, b"p", age=600.0)
        batches: list[int] = []
        real_create = self.database.create_page_stubs

        def counted(book_id: str, stubs):
            listed = list(stubs)
            batches.append(len(listed))
            return real_create(book_id, listed)

        with patch.object(self.database, "create_page_stubs", counted):
            result = self.inspect(session.book_id)
        self.assertEqual(result.total_pages, ingest.STUB_WRITE_CHUNK + 5)
        self.assertGreater(len(batches), 1, "written in one statement")
        self.assertTrue(all(size <= ingest.STUB_WRITE_CHUNK for size in batches))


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

    def test_a_stale_heartbeat_cannot_finish_a_known_incomplete_selection(
        self,
    ) -> None:
        """The second live long-book failure, reduced to four slots.

        The browser announced the target, stopped writing heartbeats, and
        still had most of its files only on the owner's machine. Silence may
        say the browser stopped; it cannot say those missing slots arrived.
        """
        session = self.a_book()
        for slot in range(2):
            self.upload(session, slot, a_photograph(), age=600.0)
        self.store.put(
            objects.upload_marker_key(session.book_id, "v1", "active"),
            b'{"expected": 4, "stored": 2, "failed": 0}',
            age_seconds=900.0,
        )
        with patch.object(ingest, "start_inspection") as inspection:
            self.assertEqual(
                ingest.advance_book(session.book_id), "upload-interrupted"
            )
        inspection.assert_not_called()
        self.assertEqual(
            self.database.get_book(session.book_id)["status"],
            "awaiting_upload",
        )

    def test_a_done_marker_with_failed_slots_does_not_bind_a_short_book(
        self,
    ) -> None:
        session = self.a_book()
        for slot in (0, 2):
            self.upload(session, slot, a_photograph(), age=600.0)
        self.store.put(
            objects.upload_marker_key(session.book_id, "v1", "done"),
            b'{"expected": 3, "stored": 2, "failed": 1}',
            age_seconds=1.0,
        )
        with patch.object(ingest, "start_inspection") as inspection:
            self.assertEqual(
                ingest.advance_book(session.book_id), "upload-interrupted"
            )
        inspection.assert_not_called()

    def test_a_panel_that_gave_up_leaves_the_book_waiting_for_the_rest(
        self,
    ) -> None:
        """The server half of the give-up end state (audit 2026-10-01).

        When the connection does not return, the panel stops and writes its
        finishing marker with the honest counts — eight of twenty stored,
        twelve not. That marker must not read as "finished": the book stays
        at awaiting_upload, and a reload is offered the fill panel with the
        eight places already stored and the original twenty as its target,
        so nothing is sent twice and the count cannot drift.
        """
        session = self.a_book()
        for slot in range(8):
            self.upload(session, slot, a_photograph(), age=600.0)
        self.store.put(
            objects.upload_marker_key(session.book_id, "v1", "done"),
            b'{"expected": 20, "stored": 8, "failed": 12}',
            age_seconds=1.0,
        )
        with patch.object(ingest, "start_inspection") as inspection:
            self.assertEqual(
                ingest.advance_book(session.book_id), "upload-interrupted"
            )
        inspection.assert_not_called()
        self.assertEqual(
            self.database.get_book(session.book_id)["status"], "awaiting_upload"
        )
        payload = ingest.open_upload_destinations(
            session.book_id, session.upload_batch, slot_count=4, fill=True
        )
        self.assertTrue(payload["fill"])
        self.assertEqual(payload["expected"], 20)
        self.assertEqual(sorted(payload["stored"]), list(range(8)))
        self.assertEqual(len(_expand_pool(payload["pool"])), 20)

    def test_all_expected_slots_may_recover_when_the_done_marker_is_missing(
        self,
    ) -> None:
        session = self.a_book()
        for slot in range(3):
            self.upload(session, slot, a_photograph(), age=600.0)
        self.store.put(
            objects.upload_marker_key(session.book_id, "v1", "active"),
            b'{"expected": 3, "stored": 2, "failed": 0}',
            age_seconds=900.0,
        )
        with patch.object(ingest, "start_inspection") as inspection:
            self.assertEqual(ingest.advance_book(session.book_id), "inspecting")
        inspection.assert_called_once_with(session.book_id)

    def test_a_smaller_restart_does_not_erase_the_original_target(self) -> None:
        session = self.a_book()
        self.store.put(
            objects.upload_marker_key(session.book_id, "first", "active"),
            b'{"expected": 731, "stored": 50, "failed": 2}',
            age_seconds=900.0,
        )
        self.store.put(
            objects.upload_marker_key(session.book_id, "restart", "done"),
            b'{"expected": 681, "stored": 681, "failed": 0}',
            age_seconds=1.0,
        )
        activity = ingest.upload_activity(session.book_id)
        self.assertTrue(activity.finished)
        self.assertEqual(activity.expected, 731)

    def test_completeness_requires_every_numbered_slot_not_only_the_count(
        self,
    ) -> None:
        store = FakeObjectStore()
        for slot in (0, 1, 3, 4):
            store.put(f"books/b/source/x/{slot:04d}-upload", b"page")
        found = store.list_objects("books/b/source/x/")
        self.assertFalse(ingest.upload_selection_complete(found, 4))
        store.put("books/b/source/x/0002-upload", b"page")
        self.assertTrue(
            ingest.upload_selection_complete(
                store.list_objects("books/b/source/x/"), 4
            )
        )


class CheckingAnUploadTests(IngestTestCase):
    """Owner direction (2026-09-11): let us ask again whether it all went up.

    The pipeline only ever needed yes or no. A person needs which, and
    needs to be able to ask a second time — a file the browser could not
    read off the disk at the time often goes through on the next attempt.
    """

    def a_selection(self, expected: int, stored) -> ingest.UploadSession:
        session = self.a_book()
        for slot in stored:
            self.upload(session, slot, b"page")
        self.store.put(
            objects.upload_marker_key(session.book_id, "v1", "done"),
            f'{{"expected": {expected}, "stored": {len(list(stored))}, "failed": 0}}'.encode(),
            age_seconds=5.0,
        )
        return session

    def test_the_empty_places_are_named_not_merely_counted(self) -> None:
        session = self.a_selection(6, (0, 1, 3, 5))
        gaps = ingest.upload_gaps(session.book_id, session.upload_batch)
        self.assertEqual(gaps.expected, 6)
        self.assertEqual(gaps.stored, 4)
        self.assertEqual(gaps.missing, (2, 4))
        self.assertFalse(gaps.complete)

    def test_a_whole_selection_has_nothing_missing(self) -> None:
        session = self.a_selection(4, range(4))
        gaps = ingest.upload_gaps(session.book_id, session.upload_batch)
        self.assertTrue(gaps.complete)
        self.assertEqual(gaps.missing, ())

    def test_an_upload_with_no_marker_has_no_total_to_check_against(
        self,
    ) -> None:
        session = self.a_book()
        for slot in range(3):
            self.upload(session, slot, b"page")
        gaps = ingest.upload_gaps(session.book_id, session.upload_batch)
        self.assertIsNone(gaps.expected)
        self.assertEqual(gaps.stored, 3)
        # Nothing promised, so nothing can be called missing — and the
        # check must not invent a shortfall to report.
        self.assertEqual(gaps.missing, ())
        self.assertFalse(gaps.complete)

    def test_a_zero_byte_place_counts_as_empty(self) -> None:
        # A PUT that was cut off mid-body leaves a key behind. The pipeline
        # already refuses to count one as a page; so must the check.
        session = self.a_selection(3, (0, 1))
        self.upload(session, 2, b"")
        gaps = ingest.upload_gaps(session.book_id, session.upload_batch)
        self.assertEqual(gaps.missing, (2,))

    def test_the_missing_places_are_read_as_page_runs(self) -> None:
        # 310 numbers listed one by one is not something anybody reads.
        self.assertEqual(ingest.describe_slots([]), "")
        self.assertEqual(ingest.describe_slots([0]), "1")
        self.assertEqual(ingest.describe_slots([617, 618, 619]), "618-620")
        self.assertEqual(
            ingest.describe_slots(list(range(1200, 1510))), "1,201-1,510"
        )
        self.assertEqual(
            ingest.describe_slots([0, 2, 3, 9]), "1, 3-4, 10"
        )
        self.assertEqual(
            ingest.describe_slots([0, 2, 4, 6, 8, 10, 12, 14], limit=3),
            "1, 3, 5, and 5 more",
        )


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

    def added_keys(self, book_id: str) -> list[str]:
        return [
            item["key"]
            for item in self.database.get_book(book_id)["sources"]
            if item.get("added")
        ]

    def test_files_added_past_the_original_selection_are_marked_added(
        self,
    ) -> None:
        """EL-142: pages added to a finished book are placed by folio, so
        inspection records which files came after the original set."""
        session = self.a_book()
        self.store.put(
            objects.upload_marker_key(session.book_id, "v1", "done"),
            b'{"expected": 3, "stored": 3, "failed": 0}',
            age_seconds=900.0,
        )
        for slot in range(3):
            self.upload(session, slot, a_photograph())
        self.inspect(session.book_id)
        self.assertEqual(self.added_keys(session.book_id), [])
        added = [self.upload(session, slot, a_photograph()) for slot in (3, 4)]
        second = self.inspect(session.book_id)
        self.assertEqual(second.stubs_written, 2)
        self.assertEqual(self.added_keys(session.book_id), added)
        # A third inspection keeps what it knew.
        self.inspect(session.book_id)
        self.assertEqual(self.added_keys(session.book_id), added)

    def test_finishing_an_interrupted_upload_adds_nothing(self) -> None:
        """Files that fill the original selection's own places are not
        added pages: they already have their places by slot."""
        session = self.a_book()
        self.store.put(
            objects.upload_marker_key(session.book_id, "v1", "active"),
            b'{"expected": 5, "stored": 3, "failed": 0}',
            age_seconds=900.0,
        )
        for slot in range(3):
            self.upload(session, slot, a_photograph())
        self.inspect(session.book_id)
        for slot in (3, 4):
            self.upload(session, slot, a_photograph())
        self.inspect(session.book_id)
        self.assertEqual(self.added_keys(session.book_id), [])

    def test_a_lower_slot_arriving_late_takes_its_place_and_moves_the_rest(
        self,
    ) -> None:
        """Finishing an upload in place, reduced to four photographs.

        The owner's book was planned at 49 while photograph 48 was still
        on a dead connection. Appending it later would bind it after page
        49; here it takes its own place, and the page read already moves
        down one with its reading and its picture intact.
        """
        session = self.a_book()
        for slot in (0, 1, 3):
            self.upload(session, slot, a_photograph())
        first = self.inspect(session.book_id)
        self.assertEqual(first.total_pages, 3)
        self.database.write_page_result(
            book_id=session.book_id,
            page_number=3,
            text="the page from slot three",
            image_key="books/x/pages/00003-abcd1234.png",
        )

        late = self.upload(session, 2, a_photograph())
        second = self.inspect(session.book_id)
        self.assertEqual(second.total_pages, 4)
        self.assertEqual(second.stubs_written, 1)

        pages = self.database.pages_in_order(session.book_id)
        self.assertEqual([page["page_number"] for page in pages], [1, 2, 3, 4])
        self.assertEqual(
            [page["source_key"] for page in pages],
            [
                objects.source_key(session.book_id, session.upload_batch, slot)
                for slot in (0, 1, 2, 3)
            ],
        )
        self.assertEqual(pages[2]["source_key"], late)
        self.assertEqual(pages[2]["status"], "pending")
        moved = pages[3]
        self.assertEqual(moved["status"], "done")
        self.assertEqual(moved["text"], "the page from slot three")
        self.assertEqual(moved["image_key"], "books/x/pages/00003-abcd1234.png")

    def test_pages_are_not_moved_from_under_a_worker(self) -> None:
        # The guard, not the path: nothing inspects a book mid-read, but if
        # something did, a page a worker holds by number must stay put and
        # the late file is numbered after the rest, as before.
        session = self.a_book()
        for slot in (0, 2):
            self.upload(session, slot, a_photograph())
        self.inspect(session.book_id)
        self.database.mark_page_running(session.book_id, 2)
        self.upload(session, 1, a_photograph())
        self.inspect(session.book_id)
        pages = self.database.pages_in_order(session.book_id)
        self.assertEqual(
            [(page["page_number"], objects.slot_of(page["source_key"])) for page in pages],
            [(1, 0), (2, 2), (3, 1)],
        )

    def test_the_fill_payload_names_what_is_stored_and_what_was_chosen(
        self,
    ) -> None:
        session = self.a_book()
        self.upload(session, 0, b"aaa")
        self.upload(session, 2, b"ccccc")
        self.store.put(
            objects.upload_marker_key(session.book_id, "v1", "active"),
            b'{"expected": 4, "stored": 2, "failed": 0}',
            age_seconds=900.0,
        )
        payload = ingest.open_upload_destinations(
            session.book_id, session.upload_batch, fill=True
        )
        self.assertTrue(payload["fill"])
        self.assertEqual(payload["stored"], {0: 3, 2: 5})
        self.assertEqual(payload["expected"], 4)
        self.assertEqual(payload["first_slot"], 0)
        # Every place of the original selection has a destination.
        slots = payload.get("slots") or []
        pool = payload.get("pool") or {}
        self.assertGreaterEqual(len(slots) or len(pool.get("tails", [])), 4)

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
                # Eighty-two slots keep this end-to-end regression quick;
                # the separate cardinality tests exercise the real 731-file
                # target that exposed the second failure.
                {"expected": 82, "stored": stored, "failed": 0}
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

    def test_a_closed_tab_cannot_turn_a_known_selection_into_a_short_book(
        self,
    ) -> None:
        # The old fallback looked helpful when a tab really had been closed,
        # but the second live 700-page attempt proved the server cannot tell
        # that from a browser which slept and will resume later. The promised
        # 700 slots therefore remain the gate, however old the heartbeat is.
        self.arrive(range(45), age=ingest.UPLOAD_SETTLE_SECONDS + 10)
        self.panel_says("active", 45, age=ingest.UPLOAD_HEARTBEAT_GRACE_SECONDS + 10)
        self.assertEqual(self.poll(), "upload-interrupted")
        self.assertEqual(
            self.database.get_book(self.book_id)["status"], "awaiting_upload"
        )
        self.assertEqual(self.database.book_progress(self.book_id).total, 0)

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


class AddMissingPagesTests(IngestTestCase):
    """EL-144: the owner's "Add missing pages" after the internet cuts out.

    Every visit records what it chose in a manifest; the server reads them
    all, says what is still missing, and lets a person carry on without it.
    """

    added_keys = LateArrivalTests.added_keys

    def a_manifest(self, session, visit: str, files: list[tuple]) -> None:
        self.store.put(
            objects.upload_marker_key(
                session.book_id, visit, ingest.MANIFEST_MARKER
            ),
            json.dumps(
                {
                    "visit": visit,
                    "files": [
                        {
                            "name": name,
                            "size": size,
                            "lastModified": 1,
                            "slot": slot,
                            "added": added,
                        }
                        for name, size, slot, added in files
                    ],
                }
            ).encode("utf-8"),
            age_seconds=600.0,
        )

    def a_marker(self, session, kind: str, expected: int, stored: int) -> None:
        self.store.put(
            objects.upload_marker_key(session.book_id, "v1", kind),
            json.dumps(
                {"expected": expected, "stored": stored, "failed": expected - stored}
            ).encode("utf-8"),
            age_seconds=600.0,
        )

    def test_every_visit_is_handed_a_manifest_destination_of_its_own(self) -> None:
        session = self.a_book()
        key = session.as_payload()["control"]["manifest"]["key"]
        self.assertTrue(key.startswith(objects.control_prefix(session.book_id)))
        self.assertTrue(key.endswith(".manifest"))
        again = ingest.open_upload_destinations(
            session.book_id, session.upload_batch, slot_count=2
        )
        self.assertNotEqual(key, again["control"]["manifest"]["key"])

    def test_manifests_from_several_visits_are_all_read(self) -> None:
        session = self.a_book()
        self.a_manifest(session, "v1", [("a.jpg", 3, 0, False), ("b.jpg", 3, 1, False)])
        self.a_manifest(session, "v2", [("extra.jpg", 5, 2, True)])
        promise = ingest.upload_promise(session.book_id)
        self.assertEqual(
            sorted(entry["name"] for entry in promise.manifest),
            ["a.jpg", "b.jpg", "extra.jpg"],
        )
        self.assertEqual(promise.slots, {0, 1, 2})
        self.assertEqual(promise.added_slots, {2})
        # A manifest is not a heartbeat: it never makes an upload look live
        # or finished.
        self.assertFalse(ingest.upload_activity(session.book_id).known)

    def test_a_manifest_of_a_thousand_photographs_is_read_whole(self) -> None:
        """EL-159: a thousand-file manifest is ~100 KB, past the markers' door.

        Read through ``get_bytes`` it was cut at 64 KiB, failed to parse,
        and emptied — so every file of that visit was "unknown" on the next
        resume and would have been added again as a new page.
        """
        session = self.a_book()
        files = [
            (f"IMG_{n:04d}_a_long_camera_filename_with_room_to_spare.jpg", 3_000_000 + n, n, False)
            for n in range(1_200)
        ]
        self.a_manifest(session, "v1", files)
        key = objects.upload_marker_key(session.book_id, "v1", ingest.MANIFEST_MARKER)
        self.assertGreater(len(self.store.contents[key]), 64 * 1024)
        promise = ingest.upload_promise(session.book_id)
        self.assertEqual(len(promise.manifest), 1_200)

    def test_the_fill_payload_carries_the_manifests_and_room_for_new_files(
        self,
    ) -> None:
        session = self.a_book()
        for slot in (0, 2):
            self.upload(session, slot, a_photograph())
        self.a_marker(session, "done", 4, 2)
        self.a_manifest(
            session, "v1", [(n, 3, s, False) for s, n in enumerate("abcd")]
        )
        payload = ingest.open_upload_destinations(
            session.book_id, session.upload_batch, slot_count=4, fill=True
        )
        self.assertEqual(len(payload["manifest"]), 4)
        self.assertEqual(payload["next_slot"], 4)
        self.assertEqual(payload["waived"], [])
        self.assertEqual(
            len(_expand_pool(payload["pool"])), 4 + ingest.FILL_HEADROOM_SLOTS
        )

    def test_a_book_from_before_manifests_keeps_the_position_fill(self) -> None:
        session = self.a_book()
        for slot in (0, 2):
            self.upload(session, slot, a_photograph())
        self.a_marker(session, "done", 4, 2)
        payload = ingest.open_upload_destinations(
            session.book_id, session.upload_batch, slot_count=4, fill=True
        )
        self.assertEqual(payload["manifest"], [])
        self.assertEqual(len(_expand_pool(payload["pool"])), 4)
        self.assertEqual(
            ingest.upload_gaps(session.book_id, session.upload_batch).missing,
            (1, 3),
        )

    def test_a_manifested_place_beyond_the_marker_is_still_waited_for(
        self,
    ) -> None:
        # An extra photograph recorded in a manifest whose PUT never landed.
        session = self.a_book()
        for slot in range(4):
            self.upload(session, slot, a_photograph())
        self.a_marker(session, "done", 4, 4)
        self.a_manifest(session, "v2", [("extra.jpg", 5, 4, True)])
        with patch.object(ingest, "start_inspection") as inspection:
            self.assertEqual(
                ingest.advance_book(session.book_id), "upload-interrupted"
            )
        inspection.assert_not_called()
        self.assertEqual(
            ingest.upload_gaps(session.book_id, session.upload_batch).missing,
            (4,),
        )

    def test_carrying_on_lets_a_short_book_proceed(self) -> None:
        session = self.a_book()
        for slot in (0, 1, 3):
            self.upload(session, slot, a_photograph())
        self.a_marker(session, "done", 4, 3)
        with patch.object(ingest, "start_inspection") as inspection:
            self.assertEqual(
                ingest.advance_book(session.book_id), "upload-interrupted"
            )
            self.assertEqual(
                ingest.carry_on_without_missing(
                    session.book_id, session.upload_batch
                ),
                1,
            )
            gaps = ingest.upload_gaps(session.book_id, session.upload_batch)
            self.assertEqual((gaps.missing, gaps.waived), ((), (2,)))
            self.assertTrue(gaps.complete)
            self.assertEqual(ingest.advance_book(session.book_id), "inspecting")
        inspection.assert_called_once_with(session.book_id)

    def test_carrying_on_waives_only_what_was_missing_then(self) -> None:
        session = self.a_book()
        for slot in (0, 1, 3):
            self.upload(session, slot, a_photograph())
        self.a_marker(session, "done", 4, 3)
        ingest.carry_on_without_missing(session.book_id, session.upload_batch)
        # A later selection that fails part-way is waited for as before.
        self.a_manifest(session, "v2", [("late.jpg", 5, 4, True)])
        gaps = ingest.upload_gaps(session.book_id, session.upload_batch)
        self.assertEqual(gaps.missing, (4,))

    def test_an_extra_photograph_is_added_even_before_the_book_was_planned(
        self,
    ) -> None:
        # Chosen alongside the folder in "Add missing pages": it has no
        # place of its own, so assembly must place it by folio (EL-142).
        session = self.a_book()
        self.a_marker(session, "done", 3, 3)
        self.a_manifest(
            session,
            "v1",
            [("a.jpg", 3, 0, False), ("b.jpg", 3, 1, False), ("x.jpg", 3, 2, True)],
        )
        keys = [self.upload(session, slot, a_photograph()) for slot in range(3)]
        self.inspect(session.book_id)
        self.assertEqual(self.added_keys(session.book_id), [keys[2]])
