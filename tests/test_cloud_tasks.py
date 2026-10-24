from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cloud_fakes import FakeDatabase, FakeObjectStore  # noqa: E402

from mdcs.cloud import objects, tasks  # noqa: E402
from mdcs.layout import LayoutBlock, LayoutDocument  # noqa: E402
from mdcs.vlm import (  # noqa: E402
    VLMConfigurationError,
    VLMRequestError,
)


def a_photograph(colour: str = "white") -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (60, 80), colour).save(buffer, format="JPEG")
    return buffer.getvalue()


def a_reading(page_id: str, *, unclear: int = 0) -> SimpleNamespace:
    """What a successful call to the vision service comes back with."""
    blocks = [
        LayoutBlock(
            id="b1",
            kind="body_paragraph",
            order=0,
            text="Nkyerɛkyerɛmu a ɛdi kan",
        )
    ]
    for index in range(unclear):
        blocks.append(
            LayoutBlock(
                id=f"u{index}",
                kind="body_paragraph",
                order=index + 1,
                text="unclear line",
                needs_review=True,
            )
        )
    document = LayoutDocument(
        page_id=page_id,
        source_sha256="0" * 64,
        extraction_id="extraction-1",
        provider="openai",
        model="gpt-5.6-terra",
        created_at="2026-08-30T00:00:00+00:00",
        blocks=blocks,
    )
    return SimpleNamespace(document=document)


class TaskTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tasks.forget_cached_sources()
        self.store = FakeObjectStore()
        self.database = FakeDatabase()
        self.calls: list[Path] = []
        # The worker's source cache is a directory on the container's disk
        # that deliberately outlives one invocation. Each test gets its own,
        # or a source downloaded by an earlier test would still be sitting
        # there and the download under test would never happen.
        self.cache = tempfile.TemporaryDirectory()
        self.patchers = [
            patch.dict(os.environ, {"MDCS_WORKER_CACHE_DIR": self.cache.name}),
            patch.object(tasks, "objects", self.store),
            patch.object(tasks, "db", self.database),
            patch.object(tasks, "RETRY_DELAY_SECONDS", 0.0),
        ]
        for patcher in self.patchers:
            patcher.start()

        self.book_id = self.database.create_book(title="Kasa", language="akan_twi")
        self.source = objects.source_key(self.book_id, "batch", 0)
        self.store.put(self.source, a_photograph())
        self.database.create_page_stubs(
            self.book_id,
            [
                self.database.PageStub(
                    page_number=1, source_key=self.source, source_index=0
                )
            ],
        )

    def tearDown(self) -> None:
        for patcher in reversed(self.patchers):
            patcher.stop()
        tasks.forget_cached_sources()
        self.cache.cleanup()

    def job(self, **overrides) -> dict:
        job = {
            "book_id": self.book_id,
            "page_number": 1,
            "source_key": self.source,
            "source_index": 0,
            "language": "akan_twi",
        }
        job.update(overrides)
        return job

    def reader(self, *outcomes):
        """A stand-in vision service that returns or raises in turn."""
        remaining = list(outcomes)

        def read(image_path, **keywords):
            self.calls.append((Path(image_path), keywords))
            outcome = remaining.pop(0) if remaining else outcomes[-1]
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        return patch.object(tasks, "process_manuscript_vlm", read)


class StaleJobTests(TaskTestCase):
    """EL-189: a job for a page already read since it was queued is skipped."""

    def test_a_page_already_done_is_not_read_again(self) -> None:
        with self.reader(a_reading(f"{self.book_id}-p00001")):
            first = tasks.process_page(self.job())
            second = tasks.process_page(self.job())
        self.assertFalse(first["skipped"])
        self.assertTrue(second["ok"])
        self.assertTrue(second["skipped"])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.database.get_page(self.book_id, 1)["status"], "done")

    def test_a_page_sent_back_to_pending_is_read_again(self) -> None:
        with self.reader(a_reading(f"{self.book_id}-p00001")):
            tasks.process_page(self.job())
            self.database.requeue_pages(self.book_id, [1])
            again = tasks.process_page(self.job())
        self.assertFalse(again["skipped"])
        self.assertEqual(len(self.calls), 2)

    def test_a_page_running_too_long_is_read_again(self) -> None:
        # EL-191: the stale-running rule offered the page; the skip must
        # not hand it back to a worker that is gone.
        from datetime import datetime, timedelta, timezone

        with self.reader(a_reading(f"{self.book_id}-p00001")):
            tasks.process_page(self.job())
            row = self.database.pages[(self.book_id, 1)]
            row["status"] = "running"
            row["started_at"] = datetime.now(timezone.utc) - timedelta(minutes=46)
            again = tasks.process_page(self.job())
        self.assertFalse(again["skipped"])
        self.assertEqual(len(self.calls), 2)

    def test_a_page_running_for_minutes_is_left_to_its_worker(self) -> None:
        from datetime import datetime, timedelta, timezone

        with self.reader(a_reading(f"{self.book_id}-p00001")):
            tasks.process_page(self.job())
            row = self.database.pages[(self.book_id, 1)]
            row["status"] = "running"
            row["started_at"] = datetime.now(timezone.utc) - timedelta(minutes=5)
            again = tasks.process_page(self.job())
        self.assertTrue(again["skipped"])
        self.assertEqual(len(self.calls), 1)

    def test_a_failed_page_is_read_again(self) -> None:
        with self.reader(a_reading(f"{self.book_id}-p00001")):
            tasks.process_page(self.job())
            self.database.pages[(self.book_id, 1)]["status"] = "failed"
            again = tasks.process_page(self.job())
        self.assertFalse(again["skipped"])
        self.assertTrue(again["ok"])
        self.assertEqual(len(self.calls), 2)


class ReadingOnePageTests(TaskTestCase):
    def test_a_read_page_is_recorded_with_its_text_and_its_source(self) -> None:
        with self.reader(a_reading(f"{self.book_id}-p00001", unclear=2)):
            summary = tasks.process_page(self.job())

        self.assertTrue(summary["ok"])
        page = self.database.get_page(self.book_id, 1)
        self.assertEqual(page["status"], "done")
        self.assertIn("Nkyerɛkyerɛmu", page["text"])
        self.assertEqual(page["provider"], "openai")
        self.assertEqual(page["model"], "gpt-5.6-terra")
        self.assertEqual(page["unclear_count"], 2)
        self.assertEqual(page["attempts"], 1)
        self.assertIsNotNone(page["document"])

    def test_the_page_image_is_stored_where_the_viewer_can_show_it(
        self,
    ) -> None:
        with self.reader(a_reading(f"{self.book_id}-p00001")):
            tasks.process_page(self.job())
        # The key carries the page number and a token of its own, so a page
        # that is later renumbered keeps its picture and no later reading
        # under that number can write over it.
        stem = objects.page_image_key(self.book_id, 1)[:-4] + "-"
        stored = [key for key in self.store.contents if key.startswith(stem)]
        self.assertEqual(len(stored), 1, list(self.store.contents))
        key = stored[0]
        self.assertTrue(key.endswith(".png"))
        self.assertTrue(self.store.contents[key].startswith(b"\x89PNG"))
        self.assertEqual(self.database.get_page(self.book_id, 1)["image_key"], key)

    def test_the_named_language_reaches_the_vision_service(self) -> None:
        with self.reader(a_reading(f"{self.book_id}-p00001")):
            tasks.process_page(self.job())
        self.assertEqual(self.calls[0][1]["language_hint"], "akan_twi")

    def test_detecting_the_language_sends_no_hint_at_all(self) -> None:
        with self.reader(a_reading(f"{self.book_id}-p00001")):
            tasks.process_page(self.job(language="auto"))
        self.assertIsNone(self.calls[0][1]["language_hint"])

    def test_the_temporary_page_file_does_not_outlive_the_task(self) -> None:
        with self.reader(a_reading(f"{self.book_id}-p00001")):
            tasks.process_page(self.job())
        self.assertFalse(self.calls[0][0].exists())


class FailureTests(TaskTestCase):
    def test_a_failed_reading_records_a_reason_and_writes_no_text(self) -> None:
        with self.reader(VLMRequestError("the service refused", reason="quota")):
            summary = tasks.process_page(self.job())

        self.assertFalse(summary["ok"])
        page = self.database.get_page(self.book_id, 1)
        self.assertEqual(page["status"], "failed")
        self.assertIsNone(page["text"])
        self.assertIn("quota", page["error"])

    def test_a_failed_page_still_leaves_its_image_to_look_at(self) -> None:
        with self.reader(VLMRequestError("no")):
            tasks.process_page(self.job())
        page = self.database.get_page(self.book_id, 1)
        self.assertTrue(
            str(page["image_key"]).startswith(
                objects.page_image_key(self.book_id, 1)[:-4] + "-"
            ),
            page["image_key"],
        )

    def test_an_ordinary_page_failure_is_a_result_rather_than_an_exception(
        self,
    ) -> None:
        """A raised exception would be a failed invocation Modal retries.

        Retrying a page the service has already refused only spends money
        to be refused again, so the refusal is recorded and returned.
        """
        with self.reader(VLMRequestError("no")):
            summary = tasks.process_page(self.job())
        self.assertEqual(summary["page_number"], 1)
        self.assertFalse(summary["ok"])

    def test_an_unreadable_source_never_reaches_the_vision_service(self) -> None:
        self.store.contents[self.source] = b"not a document"
        with self.reader(a_reading("x")):
            summary = tasks.process_page(self.job())
        self.assertFalse(summary["ok"])
        self.assertEqual(self.calls, [])
        self.assertEqual(
            self.database.get_page(self.book_id, 1)["status"], "failed"
        )

    def test_a_transient_failure_is_tried_again(self) -> None:
        with self.reader(
            VLMRequestError("a network hiccup"),
            VLMRequestError("another one"),
            a_reading(f"{self.book_id}-p00001"),
        ):
            summary = tasks.process_page(self.job())
        self.assertTrue(summary["ok"])
        self.assertEqual(len(self.calls), tasks.AI_ATTEMPTS_PER_PAGE)

    def test_a_configuration_failure_is_not_tried_again(self) -> None:
        with self.reader(VLMConfigurationError("no API key is set")):
            tasks.process_page(self.job())
        self.assertEqual(len(self.calls), 1)

    def test_a_dead_account_is_reported_as_fatal_to_the_whole_run(self) -> None:
        with self.reader(
            VLMRequestError("rejected", reason="key", batch_fatal=True)
        ):
            summary = tasks.process_page(self.job())
        self.assertTrue(summary["batch_fatal"])
        self.assertEqual(len(self.calls), 1)


class SourceCacheTests(TaskTestCase):
    def test_one_container_downloads_a_source_once(self) -> None:
        self.database.create_page_stubs(
            self.book_id,
            [
                self.database.PageStub(
                    page_number=n, source_key=self.source, source_index=0
                )
                for n in (2, 3)
            ],
        )
        with self.reader(a_reading("x")):
            for number in (1, 2, 3):
                tasks.process_page(self.job(page_number=number))
        self.assertEqual(self.store.downloads, [self.source])

    def test_a_cold_container_fetches_the_source_for_itself(self) -> None:
        """The cache is per container, not shared between them."""
        with self.reader(a_reading("x")):
            tasks.process_page(self.job())
            tasks.forget_cached_sources()
            for path in Path(self.cache.name).rglob("*"):
                if path.is_file():
                    path.unlink()
            # A second read only happens for a page sent back to pending
            # (EL-189); the first reading left it done.
            self.database.requeue_pages(self.book_id, [1])
            tasks.process_page(self.job())
        self.assertEqual(len(self.store.downloads), 2)


class FanOutTests(TaskTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.database.create_page_stubs(
            self.book_id,
            [
                self.database.PageStub(
                    page_number=n, source_key=self.source, source_index=0
                )
                for n in range(2, 6)
            ],
        )

    def test_jobs_carry_the_book_language_to_every_worker(self) -> None:
        jobs = tasks.page_jobs_for_book(self.book_id)
        self.assertEqual(len(jobs), 5)
        self.assertTrue(all(job["language"] == "akan_twi" for job in jobs))
        self.assertEqual([job["page_number"] for job in jobs], [1, 2, 3, 4, 5])

    def test_a_page_already_read_is_not_offered_again(self) -> None:
        self.database.write_page_result(
            book_id=self.book_id, page_number=3, text="read"
        )
        numbers = [job["page_number"] for job in tasks.page_jobs_for_book(self.book_id)]
        self.assertNotIn(3, numbers)

    def test_a_page_that_failed_is_offered_again(self) -> None:
        self.database.write_page_failure(
            book_id=self.book_id, page_number=3, error="a hiccup"
        )
        numbers = [job["page_number"] for job in tasks.page_jobs_for_book(self.book_id)]
        self.assertIn(3, numbers)

    def test_a_local_run_stops_when_the_account_is_dead(self) -> None:
        with self.reader(
            VLMRequestError("rejected", reason="key", batch_fatal=True)
        ):
            outcomes = tasks.process_pages_locally(
                tasks.page_jobs_for_book(self.book_id), workers=1
            )
        self.assertEqual(len(outcomes), 1)
        self.assertTrue(outcomes[0]["batch_fatal"])
        # The pages that were never attempted keep their stub, unread.
        self.assertEqual(
            self.database.get_page(self.book_id, 5)["status"], "pending"
        )

    def test_a_local_run_reads_every_page_and_reports_in_order(self) -> None:
        with self.reader(a_reading("x")):
            outcomes = tasks.process_pages_locally(
                tasks.page_jobs_for_book(self.book_id), workers=3
            )
        self.assertEqual([row["page_number"] for row in outcomes], [1, 2, 3, 4, 5])
        self.assertTrue(all(row["ok"] for row in outcomes))
        self.assertEqual(self.database.book_progress(self.book_id).done, 5)

    def test_finishing_a_book_reports_what_its_rows_say(self) -> None:
        with self.reader(a_reading("x")):
            tasks.process_pages_locally(tasks.page_jobs_for_book(self.book_id))
        self.assertEqual(tasks.finish_book(self.book_id), "complete")
        self.assertIsNone(self.database.get_book(self.book_id)["error"])

    def test_an_unfinished_book_is_not_declared_complete(self) -> None:
        self.assertEqual(tasks.finish_book(self.book_id), "reading")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()


def a_page_reading(
    page_id: str,
    *,
    markers: int = 0,
    notes: tuple[str, ...] = (),
    words: str = "Nkyerɛkyerɛmu a ɛdi kan",
    usage: dict | None = None,
) -> SimpleNamespace:
    """A reading with ⟦unclear⟧ markers and numbered notes, as the service
    returns them."""
    blocks = [
        LayoutBlock(id="b1", kind="body_paragraph", order=0, text=words)
    ]
    for index in range(markers):
        blocks.append(
            LayoutBlock(
                id=f"u{index}",
                kind="body_paragraph",
                order=len(blocks),
                text="nsɛm ⟦unclear⟧ bi",
                needs_review=True,
            )
        )
    for label in notes:
        blocks.append(
            LayoutBlock(
                id=f"n{len(blocks)}",
                kind="footnote",
                order=len(blocks),
                label=label,
                text="Note text",
            )
        )
    document = LayoutDocument(
        page_id=page_id,
        source_sha256="0" * 64,
        extraction_id="extraction-1",
        provider="openai",
        model="gpt-5.6-terra",
        created_at="2026-08-30T00:00:00+00:00",
        blocks=blocks,
    )
    return SimpleNamespace(
        document=document,
        model_requested="gpt-5.6-terra",
        reasoning_effort="high",
        image_detail="original",
        usage=usage or {"input_tokens": 100, "output_tokens": 50},
    )


class SecondLookTests(TaskTestCase):
    """EL-139 / EL-140: a second look only where the first left work."""

    def setUp(self) -> None:
        super().setUp()
        # The crop check ships switched off (EL-139: it can only annotate,
        # never replace a span), so these tests switch it on to keep its
        # code honest for the day it is paired with a span re-read.
        switch = patch.object(tasks, "SECOND_LOOK_UNCLEAR", True)
        switch.start()
        self.addCleanup(switch.stop)

    def page_id(self) -> str:
        return f"{self.book_id}-p00001"

    def crop_check(self, outcome):
        checks: list[dict] = []

        def check(image_path, document, **keywords):
            checks.append(keywords)
            if isinstance(outcome, Exception):
                raise outcome
            return SimpleNamespace(
                document=outcome,
                usage={"input_tokens": 20, "output_tokens": 10},
            )

        return checks, patch.object(tasks, "verify_document_crops_vlm", check)

    def test_a_clear_page_is_read_once_and_never_checked(self) -> None:
        checks, crop = self.crop_check(RuntimeError("must not be called"))
        with self.reader(a_page_reading(self.page_id())), crop:
            summary = tasks.process_page(self.job())
        self.assertTrue(summary["ok"])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(checks, [])
        self.assertEqual(summary["second_looks"], [])

    def test_unreadable_places_get_one_crop_check_and_its_better_reading(
        self,
    ) -> None:
        first = a_page_reading(self.page_id(), markers=3)
        # The close-up made out two of the three places; nothing was lost.
        better = first.document.model_copy(
            update={
                "blocks": [
                    block.model_copy(update={"text": "nsɛm kɛse bi"})
                    if block.id in {"u0", "u1"}
                    else block
                    for block in first.document.blocks
                ]
            }
        )
        checks, crop = self.crop_check(better)
        with self.reader(first), crop:
            summary = tasks.process_page(self.job())
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(checks), 1)
        self.assertEqual(checks[0]["model"], "gpt-5.6-terra")
        self.assertEqual(checks[0]["reasoning_effort"], "high")
        self.assertEqual(checks[0]["image_detail"], "original")
        page = self.database.get_page(self.book_id, 1)
        self.assertEqual(page["text"].count("⟦unclear⟧"), 1)
        (look,) = summary["second_looks"]
        self.assertEqual(look["kind"], "unclear_crop_check")
        self.assertTrue(look["used"])
        self.assertEqual(look["usage"]["input_tokens"], 20)

    def test_a_worse_crop_check_leaves_the_first_reading(self) -> None:
        # Fewer markers but fewer words is not a better reading.
        worse = a_page_reading(self.page_id(), markers=1, words="kan").document
        checks, crop = self.crop_check(worse)
        with self.reader(a_page_reading(self.page_id(), markers=2)), crop:
            summary = tasks.process_page(self.job())
        page = self.database.get_page(self.book_id, 1)
        self.assertEqual(page["text"].count("⟦unclear⟧"), 2)
        self.assertIn("Nkyerɛkyerɛmu", page["text"])
        self.assertFalse(summary["second_looks"][0]["used"])

    def test_a_failed_crop_check_never_fails_the_page(self) -> None:
        checks, crop = self.crop_check(VLMRequestError("service busy"))
        with self.reader(a_page_reading(self.page_id(), markers=2)), crop:
            summary = tasks.process_page(self.job())
        self.assertTrue(summary["ok"])
        page = self.database.get_page(self.book_id, 1)
        self.assertEqual(page["status"], "done")
        self.assertEqual(page["text"].count("⟦unclear⟧"), 2)
        self.assertTrue(
            any("second look" in w for w in page["document"]["warnings"])
        )
        self.assertIn("service busy", summary["second_looks"][0]["error"])

    def test_skipped_note_numbers_are_read_again_larger(self) -> None:
        first = a_page_reading(
            self.page_id(),
            notes=("64", "65", "66", "67", "⁷²", "73"),
        )
        fuller = a_page_reading(
            self.page_id(),
            notes=("64", "65", "66", "67", "68", "69", "70", "71", "72", "73"),
            usage={"input_tokens": 200, "output_tokens": 90},
        )
        with self.reader(first, fuller):
            summary = tasks.process_page(self.job())
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.calls[0][1]["max_long_edge"], 2000)
        self.assertEqual(self.calls[1][1]["max_long_edge"], 3000)
        page = self.database.get_page(self.book_id, 1)
        labels = [
            block["label"]
            for block in page["document"]["blocks"]
            if block["kind"] == "footnote"
        ]
        self.assertIn("70", labels)
        (look,) = summary["second_looks"]
        self.assertEqual(look["kind"], "notes_reread")
        self.assertTrue(look["used"])
        self.assertEqual(look["usage"]["input_tokens"], 200)

    def test_a_no_fuller_reread_leaves_the_first_reading(self) -> None:
        first = a_page_reading(
            self.page_id(), notes=("41", "42", "43", "44", "48", "49")
        )
        with self.reader(first, first):
            summary = tasks.process_page(self.job())
        self.assertEqual(len(self.calls), 2)
        self.assertFalse(summary["second_looks"][0]["used"])

    def test_notes_in_an_unbroken_run_are_not_read_again(self) -> None:
        first = a_page_reading(
            self.page_id(),
            notes=("72", "73", "74", "75", "75a", "76", "77"),
        )
        with self.reader(first):
            summary = tasks.process_page(self.job())
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(summary["second_looks"], [])

    def test_each_second_look_can_be_switched_off(self) -> None:
        first = a_page_reading(
            self.page_id(), markers=1, notes=("1", "2", "3", "4", "9")
        )
        checks, crop = self.crop_check(RuntimeError("must not be called"))
        with self.reader(first), crop, patch.object(
            tasks, "SECOND_LOOK_UNCLEAR", False
        ), patch.object(tasks, "NOTES_REREAD", False):
            summary = tasks.process_page(self.job())
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(summary["second_looks"], [])
