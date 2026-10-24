"""The book prepared without a button (EL-158).

When a reading finishes, the workers build the Word and PDF files and the
page map and keep them beside the photographs. A visit to the finished book
downloads them instead of building a 1,100-page book in the browser; a
correction changes the content stamp, which marks the stored files stale by
itself, and they are rebuilt once.

These tests run on the two cloud fakes and a stub in place of the Modal
spawn, as ``tests/test_cloud_ingest.py`` does for the reading. Nothing here
talks to a provider, a database, a bucket or Modal. The page is driven with
``AppTest`` through the gate harness of
``tests/test_cloud_publication_gate.py``, so the EL-123 gate and the
Word-first order are asserted over the stored files exactly as they are
over files built in the browser.
"""

from __future__ import annotations

import io
import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cloud_fakes import FakeDatabase, FakeObjectStore  # noqa: E402
from test_cloud_publication_gate import PREPARE, GateCase  # noqa: E402

from mdcs import exporters  # noqa: E402
from mdcs.cloud import db as cloud_db  # noqa: E402
from mdcs.cloud import ingest, objects, store_adapter, tasks  # noqa: E402
from mdcs.layout import LayoutBlock, LayoutDocument  # noqa: E402
from mdcs.vlm import VLM_PROMPT_VERSION  # noqa: E402
from mdcs.pages import cloud_pipeline  # noqa: E402


def a_photograph() -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (60, 80), "white").save(buffer, format="JPEG")
    return buffer.getvalue()


def a_read_book(database: FakeDatabase, store: FakeObjectStore, *, pages: int = 2) -> str:
    """A complete book whose pages carry readings and photographs."""
    book_id = database.create_book(title="Kasa Bi")
    database.create_page_stubs(
        book_id,
        [
            cloud_db.PageStub(page_number=n, source_key="k", source_index=n - 1)
            for n in range(1, pages + 1)
        ],
    )
    for n in range(1, pages + 1):
        text = f"Sheet {n} begins here and carries on to its end."
        document = LayoutDocument(
            page_id=f"{book_id}-p{n:05d}",
            source_sha256="0" * 64,
            extraction_id=f"extraction-{n}",
            provider="openai",
            model="gpt-5.6-terra",
            created_at="2026-08-30T00:00:00+00:00",
            prompt_version=VLM_PROMPT_VERSION,
            blocks=[LayoutBlock(id=f"b{n}", kind="body_paragraph", order=0, text=text)],
        )
        image_key = objects.page_image_key(book_id, n)
        store.put(image_key, a_photograph())
        database.write_page_result(
            book_id=book_id,
            page_number=n,
            text=text,
            document=document.model_dump(mode="json"),
            image_key=image_key,
            provider="openai",
            model="gpt-5.6-terra",
            word_count=len(text.split()),
        )
    database.set_book_status(book_id, "complete", total_pages=pages)
    return book_id


def correct(database: FakeDatabase, book_id: str, number: int = 1) -> None:
    page = database.get_page(book_id, number)
    database.save_page_correction(
        book_id=book_id,
        page_number=number,
        text="Corrected wording.",
        document=page["document"],
        unclear_count=0,
    )


class FakesCase(unittest.TestCase):
    """The adapter, the tasks and the ingest module all on the same fakes."""

    def setUp(self) -> None:
        self.database = FakeDatabase()
        self.store = FakeObjectStore()
        self.spawned: list[str] = []
        self.patchers = [
            patch.object(store_adapter, "db", self.database),
            patch.object(store_adapter, "objects", self.store),
            patch.object(tasks, "db", self.database),
            patch.object(tasks, "objects", self.store),
            patch.object(ingest, "db", self.database),
            patch.object(ingest, "objects", self.store),
            patch.object(ingest, "modal_configured", lambda: True),
            patch.object(
                ingest,
                "start_preparation",
                lambda book_id: (self.spawned.append(book_id), "modal")[1],
            ),
        ]
        for patcher in self.patchers:
            patcher.start()

    def tearDown(self) -> None:
        for patcher in reversed(self.patchers):
            patcher.stop()


class ContentStampTests(FakesCase):
    def test_the_stamp_is_steady_while_nothing_changes(self) -> None:
        book_id = a_read_book(self.database, self.store)
        self.assertEqual(
            self.database.book_content_stamp(book_id),
            self.database.book_content_stamp(book_id),
        )

    def test_a_correction_changes_the_stamp_without_moving_the_book(self) -> None:
        # A correction does not move the book row's updated_at (EL-123's
        # history), so the stamp has to see the pages themselves.
        book_id = a_read_book(self.database, self.store)
        before = self.database.book_content_stamp(book_id)
        row_before = self.database.get_book(book_id)["updated_at"]
        correct(self.database, book_id)
        self.assertNotEqual(before, self.database.book_content_stamp(book_id))
        self.assertEqual(self.database.get_book(book_id)["updated_at"], row_before)

    def test_recording_what_is_prepared_does_not_change_the_stamp(self) -> None:
        # Or every build would change the stamp it was built for.
        book_id = a_read_book(self.database, self.store)
        before = self.database.book_content_stamp(book_id)
        self.database.set_prepared(book_id, {"stamp": before, "built_at": "x"})
        self.assertEqual(before, self.database.book_content_stamp(book_id))

    def test_the_stamp_is_short_enough_to_name_a_folder(self) -> None:
        stamp = cloud_db.content_stamp_from(("2026-10-09T10:00:00+00:00", 1104, 1100, 4, None, None, None))
        self.assertRegex(stamp, r"^[0-9a-f]{16}$")
        self.assertEqual(objects.prepared_prefix("b", stamp), f"books/b/prepared/{stamp}/")


class RealQueryTests(unittest.TestCase):
    """The SQL itself, against the recorded connection of test_cloud_db."""

    def setUp(self) -> None:
        from test_cloud_db import FakeConnection

        self.environment = patch.dict(
            os.environ, {"MDCS_DATABASE_URL": "postgresql://x/y"}, clear=True
        )
        self.environment.start()
        self.connections: list = []
        self.rows: list = []

        def connect(url: str):
            handle = FakeConnection(self.rows)
            self.connections.append(handle)
            return handle

        self.patcher = patch.object(cloud_db, "_connect", connect)
        self.patcher.start()

    def tearDown(self) -> None:
        self.patcher.stop()
        self.environment.stop()

    def test_the_schema_file_carries_the_prepared_column(self) -> None:
        schema = cloud_db.SCHEMA_PATH.read_text(encoding="utf-8")
        self.assertIn(cloud_db.BOOK_PREPARED_DDL.strip(), schema)

    def test_recording_the_files_leaves_the_book_clock_alone(self) -> None:
        cloud_db.set_prepared("b", {"stamp": "s"})
        sql, parameters = self.connections[-1].statements[-1]
        self.assertNotIn("updated_at", sql)
        self.assertEqual(parameters, (json.dumps({"stamp": "s"}), "b"))

    def test_the_stamp_is_one_query_over_the_book_and_its_pages(self) -> None:
        self.rows[:] = [
            {
                "book_updated": "2026-10-09T10:00:00+00:00",
                "total": 2, "done": 2, "failed": 0,
                "last_completed": "2026-10-09T09:00:00+00:00",
                "last_corrected": None,
                "last_changed": "2026-10-09T09:00:00+00:00",
            }
        ]
        stamp = cloud_db.book_content_stamp("b")
        self.assertEqual(len(self.connections), 1)
        sql = self.connections[-1].statements[-1][0]
        for column in ("corrected_at", "completed_at", "mdcs_books.updated_at"):
            self.assertIn(column, sql)
        self.assertRegex(stamp, r"^[0-9a-f]{16}$")

    def test_an_unknown_book_has_no_stamp(self) -> None:
        with self.assertRaises(cloud_db.DatabaseError):
            cloud_db.book_content_stamp("gone")


class PrepareAndStoreTests(FakesCase):
    def test_the_three_files_the_record_and_the_scores_are_written(self) -> None:
        book_id = a_read_book(self.database, self.store)
        record = store_adapter.prepare_and_store(book_id)

        stamp = self.database.book_content_stamp(book_id)
        self.assertEqual(record["stamp"], stamp)
        self.assertEqual(record["title"], "Kasa Bi")
        self.assertEqual(record["docx_error"], "")
        self.assertEqual(record["pdf_error"], "")
        self.assertIsNone(record["building_since"])
        keys = sorted(k for k in self.store.contents if "/prepared/" in k)
        self.assertEqual(
            keys,
            [
                objects.prepared_key(book_id, stamp, "book.docx"),
                objects.prepared_key(book_id, stamp, "book.pdf"),
                objects.prepared_key(book_id, stamp, "pages.json"),
            ],
        )
        self.assertTrue(self.store.contents[record["pdf_key"]].startswith(b"%PDF"))
        page_map = json.loads(self.store.contents[record["map_key"]])
        self.assertEqual(set(page_map["pdf_pages"]), {f"{book_id}-p00001", f"{book_id}-p00002"})
        self.assertEqual(self.database.prepared_record(book_id), record)
        # Scores exist without anyone pressing anything.
        self.assertEqual(sorted(self.database.page_fidelity(book_id)), [1, 2])
        self.assertEqual(record["fidelity_error"], "")

    def test_an_older_build_is_removed_once_the_new_one_is_recorded(self) -> None:
        book_id = a_read_book(self.database, self.store)
        first = store_adapter.prepare_and_store(book_id)
        correct(self.database, book_id)
        second = store_adapter.prepare_and_store(book_id)
        self.assertNotEqual(first["stamp"], second["stamp"])
        self.assertNotIn(first["pdf_key"], self.store.contents)
        self.assertIn(second["pdf_key"], self.store.contents)
        self.assertIn(objects.prepared_prefix(book_id, first["stamp"]), self.store.deleted_prefixes)

    def test_missing_book_fonts_cost_the_pdf_not_the_word_file(self) -> None:
        # EL-112/EL-124: a worker without assets/fonts still draws a PDF, in
        # a face 28% wider. Such a file is not kept; the record says why.
        book_id = a_read_book(self.database, self.store)
        with patch.object(exporters, "book_fonts_missing", lambda: ["LiberationSerif-Regular.ttf"]):
            record = store_adapter.prepare_and_store(book_id)
        self.assertIsNotNone(record["docx_key"])
        self.assertIsNone(record["pdf_key"])
        self.assertIsNone(record["map_key"])
        self.assertIn("LiberationSerif-Regular.ttf", record["pdf_error"])
        self.assertIn("assets/fonts", record["pdf_error"])
        self.assertFalse(any(k.endswith("book.pdf") for k in self.store.contents))
        self.assertEqual(self.database.page_fidelity(book_id), {})

    def test_a_build_that_fails_is_recorded_not_raised(self) -> None:
        book_id = a_read_book(self.database, self.store)

        def refuse(book_id, **_):
            raise store_adapter.CloudBookError("the assembler gave up")

        with patch.object(store_adapter, "cloud_book_exports", refuse):
            record = store_adapter.prepare_and_store(book_id)
        self.assertEqual(record["pdf_error"], "the assembler gave up")
        self.assertEqual(record["docx_error"], "the assembler gave up")
        self.assertEqual(self.database.prepared_record(book_id)["stamp"], record["stamp"])
        self.assertEqual(store_adapter.preparation_state(book_id).status, "ready")

    def test_the_fonts_the_repository_carries_are_all_there(self) -> None:
        self.assertEqual(exporters.book_fonts_missing(), [])

    def test_stored_files_come_back_as_the_files_the_page_knows(self) -> None:
        book_id = a_read_book(self.database, self.store)
        record = store_adapter.prepare_and_store(book_id)
        files = store_adapter.stored_prepared_files(record)
        self.assertEqual(files.title, "Kasa Bi")
        self.assertTrue(files.pdf.startswith(b"%PDF"))
        self.assertTrue(files.docx.startswith(b"PK"))
        self.assertEqual(len(files.pdf_pages), 2)
        # A record whose files are gone is a record to distrust.
        self.store.delete_prefix(objects.prepared_prefix(book_id))
        self.assertIsNone(store_adapter.stored_prepared_files(record))

    def test_a_stored_file_larger_than_the_markers_door_comes_back_whole(self) -> None:
        """EL-159: the markers' door stops at 64 KiB; a book's PDF must not.

        The first live build stored a 758 KB PDF and the page read back a
        64 KiB stump through ``objects.get_bytes``. The fake store now
        truncates like the real one, so this test fails on the old code.
        """
        book_id = a_read_book(self.database, self.store)
        record = store_adapter.prepare_and_store(book_id)
        big_pdf = b"%PDF-1.4\n" + b"x" * (300 * 1024)
        self.store.put(record["pdf_key"], big_pdf)
        self.assertLess(len(self.store.get_bytes(record["pdf_key"])), len(big_pdf))
        files = store_adapter.stored_prepared_files(record)
        self.assertEqual(len(files.pdf), len(big_pdf))

    def test_a_photograph_larger_than_the_markers_door_is_still_scored(self) -> None:
        """EL-159: a 20 MB photograph cut at 64 KiB is "image file is truncated".

        The scorer streams the photograph to a file and measures it from
        there, so a page whose photograph outgrows the markers' door still
        gets its score — the first live build of an 82-page book scored none
        of them.
        """
        book_id = a_read_book(self.database, self.store)
        from PIL import Image

        canvas = Image.effect_noise((900, 1200), 64).convert("RGB")
        buffer = io.BytesIO()
        canvas.save(buffer, format="PNG")
        big_photo = buffer.getvalue()
        self.assertGreater(len(big_photo), 64 * 1024)
        self.store.put(objects.page_image_key(book_id, 1), big_photo)
        record = store_adapter.prepare_and_store(book_id)
        self.assertEqual(record["fidelity_error"], "")
        self.assertIn(1, self.database.page_fidelity(book_id))

    def test_the_record_is_written_before_the_scoring_begins(self) -> None:
        """EL-176: a worker cut off while scoring must leave the book ready.

        Nine builds in one day stored their files and then hit the worker's
        time limit while scoring 1,100 pages; the record was written last,
        so each left the book "stale" with its finished files in the bucket.
        The limit ends the process, so here the scorer raises something no
        ``except Exception`` catches, as the limit would.
        """
        book_id = a_read_book(self.database, self.store)
        first = store_adapter.prepare_and_store(book_id)
        correct(self.database, book_id)
        seen: dict = {}

        class TimeRanOut(BaseException):
            pass

        def cut_off(book_id, **_):
            seen["record"] = dict(self.database.prepared_record(book_id) or {})
            seen["old folder gone"] = first["pdf_key"] not in self.store.contents
            raise TimeRanOut()

        with patch.object(store_adapter, "cloud_book_fidelity", cut_off):
            with self.assertRaises(TimeRanOut):
                store_adapter.prepare_and_store(book_id)

        stamp = self.database.book_content_stamp(book_id)
        self.assertEqual(seen["record"]["stamp"], stamp)
        self.assertEqual(seen["record"]["pdf_key"], objects.prepared_key(book_id, stamp, "book.pdf"))
        self.assertIsNone(seen["record"]["building_since"])
        self.assertIn("0 of 2 pages have been scored", seen["record"]["fidelity_error"])
        self.assertTrue(seen["old folder gone"])
        self.assertEqual(store_adapter.preparation_state(book_id).status, "ready")

    def test_the_scoring_notes_its_progress_on_the_record(self) -> None:
        book_id = a_read_book(self.database, self.store)
        notes: list[str] = []
        real_set = self.database.set_prepared

        def watch(book_id, record):
            notes.append((record or {}).get("fidelity_error", ""))
            real_set(book_id, record)

        def score_many(book_id, *, pdf, pdf_pages, progress=None, **_):
            for done in range(1, 251):
                progress(done, 250)

        with patch.object(self.database, "set_prepared", watch):
            with patch.object(store_adapter, "cloud_book_fidelity", score_many):
                record = store_adapter.prepare_and_store(book_id)
        self.assertEqual(record["fidelity_error"], "")
        progress_notes = [n for n in notes if "pages have been scored" in n]
        self.assertEqual(len(progress_notes), 3)  # 0, 100 and 200 of 250
        self.assertIn("100 of 250", progress_notes[1])
        self.assertIn("200 of 250", progress_notes[2])
        self.assertEqual(notes[-1], "")

    def test_a_superseded_scoring_loop_leaves_the_newer_record_alone(self) -> None:
        """A page re-read during the scoring starts a newer build, which
        writes its own record. The older loop's notes must not overwrite it
        (EL-184): it stops, and the newer record stands."""
        book_id = a_read_book(self.database, self.store)
        calls: list[int] = []
        newer = {"stamp": "newer-build", "built_at": "later", "pdf_key": "books/x/prepared/newer-build/book.pdf"}

        def score_many(book_id, *, pdf, pdf_pages, progress=None, **_):
            for done in range(1, 401):
                calls.append(done)
                if done == 150:
                    self.database.set_prepared(book_id, dict(newer))
                progress(done, 400)

        with patch.object(store_adapter, "cloud_book_fidelity", score_many):
            store_adapter.prepare_and_store(book_id)
        self.assertEqual(max(calls), 200, "the loop stopped at the first note after the newer record")
        final = self.database.prepared_record(book_id)
        self.assertEqual(final["stamp"], "newer-build")
        self.assertEqual(final["built_at"], "later")
        self.assertNotIn("pages have been scored", final.get("fidelity_error") or "")

    def test_the_page_waits_as_long_as_the_worker_may_run(self) -> None:
        """The page offers a second build only once the worker's own limit
        has passed; the two are one number, written in two places."""
        source = (
            Path(__file__).resolve().parent.parent / "mdcs" / "cloud" / "modal_app.py"
        ).read_text(encoding="utf-8")
        head, _, _ = source.partition("def prepare_book(")
        decorator = head[head.rfind("@app.function(") :]
        self.assertIn(f"timeout={store_adapter.PREPARING_TIMEOUT_MINUTES * 60},", decorator)
        self.assertGreaterEqual(store_adapter.PREPARING_TIMEOUT_MINUTES, 120)


class TriggerTests(FakesCase):
    def test_finishing_a_complete_book_asks_for_one_build(self) -> None:
        book_id = a_read_book(self.database, self.store)
        self.assertEqual(tasks.finish_book(book_id), "complete")
        self.assertEqual(self.spawned, [book_id])
        record = self.database.prepared_record(book_id)
        self.assertIsNotNone(record["building_since"])
        self.assertEqual(store_adapter.preparation_state(book_id).status, "building")

    def test_a_book_still_reading_asks_for_nothing(self) -> None:
        book_id = self.database.create_book(title="Not yet")
        self.database.create_page_stubs(
            book_id, [cloud_db.PageStub(page_number=1, source_key="k", source_index=0)]
        )
        self.assertEqual(tasks.finish_book(book_id), "reading")
        self.assertEqual(self.spawned, [])

    def test_a_correction_asks_once_and_a_second_waits_for_the_build(self) -> None:
        book_id = a_read_book(self.database, self.store)
        store_adapter.prepare_and_store(book_id)
        self.assertEqual(store_adapter.request_preparation(book_id), "ready")
        self.assertEqual(self.spawned, [])
        correct(self.database, book_id, 1)
        self.assertEqual(store_adapter.request_preparation(book_id), "started")
        correct(self.database, book_id, 2)
        self.assertEqual(store_adapter.request_preparation(book_id), "building")
        self.assertEqual(self.spawned, [book_id])

    def test_a_build_that_never_wrote_its_record_is_offered_again(self) -> None:
        book_id = a_read_book(self.database, self.store)
        long_ago = (
            datetime.now(timezone.utc)
            - timedelta(minutes=store_adapter.PREPARING_TIMEOUT_MINUTES + 1)
        ).isoformat()
        self.database.set_prepared(book_id, {"building_since": long_ago})
        self.assertEqual(store_adapter.request_preparation(book_id), "started")

    def test_without_modal_nothing_is_asked_and_nothing_is_written(self) -> None:
        book_id = a_read_book(self.database, self.store)
        with patch.object(ingest, "modal_configured", lambda: False):
            self.assertEqual(store_adapter.request_preparation(book_id), "unavailable")
        self.assertEqual(self.spawned, [])
        self.assertIsNone(self.database.prepared_record(book_id))

    def test_a_refused_spawn_is_recorded_and_not_repeated_at_once(self) -> None:
        book_id = a_read_book(self.database, self.store)

        def refuse(book_id):
            raise RuntimeError("no such function: prepare_book")

        with patch.object(ingest, "start_preparation", refuse):
            self.assertEqual(store_adapter.request_preparation(book_id), "failed")
            self.assertEqual(store_adapter.request_preparation(book_id), "unavailable")
        record = self.database.prepared_record(book_id)
        self.assertIsNone(record["building_since"])
        self.assertIn("prepare_book", record["request_error"])



class LocalSpawnTests(unittest.TestCase):
    """The real spawn function, not the stub FakesCase puts in its place."""

    def test_the_spawn_skips_without_modal(self) -> None:
        with patch.object(ingest, "modal_configured", lambda: False):
            self.assertEqual(ingest.start_preparation("b"), "skipped")


class InspectionIgnoresPreparedTests(FakesCase):
    def test_prepared_files_are_never_counted_as_photographs(self) -> None:
        book_id = self.database.create_book(title="Kasa", upload_batch="v1")
        self.store.put(objects.source_key(book_id, "v1", 0, "a.jpg"), b"jpeg")
        self.store.put(objects.prepared_key(book_id, "abc", "book.pdf"), b"%PDF")
        self.store.put(objects.prepared_key(book_id, "abc", "pages.json"), b"{}")
        found = ingest.discover_uploads(book_id, "v1")
        self.assertEqual([item.key for item in found], [objects.source_key(book_id, "v1", 0, "a.jpg")])
        self.assertTrue(objects.prepared_prefix(book_id).startswith(objects.book_prefix(book_id)))
        self.assertFalse(objects.prepared_prefix(book_id).startswith(objects.source_prefix(book_id)))


class PageTests(GateCase):
    """The finished book's page, over files the workers built."""

    def setUp(self) -> None:
        super().setUp()
        self.spawned: list[str] = []
        self.modal = patch.object(ingest, "modal_configured", lambda: True)
        self.modal.start()
        self.spawn = patch.object(
            ingest,
            "start_preparation",
            lambda book_id: (self.spawned.append(book_id), "modal")[1],
        )
        self.spawn.start()

    def tearDown(self) -> None:
        self.spawn.stop()
        self.modal.stop()
        super().tearDown()

    def a_prepared_book(self) -> str:
        book_id = a_read_book(self.database, self.store)
        store_adapter.prepare_and_store(book_id)
        return book_id

    def test_the_stored_files_are_offered_without_a_build_or_a_button(self) -> None:
        book_id = self.a_prepared_book()
        with patch.object(store_adapter, "cloud_book_exports") as build:
            app = self.open(book_id)
        build.assert_not_called()
        self.assertNotIn(PREPARE, [button.label for button in app.button])
        self.assertEqual(
            [download.label for download in self.downloads(app)],
            [cloud_pipeline.WORD_DOWNLOAD_LABEL, cloud_pipeline.PDF_DOWNLOAD_LABEL],
        )
        captions = " ".join(caption.value for caption in app.caption)
        self.assertIn("prepared by the workers when the reading finished", captions)
        self.assertEqual(self.spawned, [])

    def test_the_gate_holds_over_stored_files_too(self) -> None:
        # EL-123: stored or built, the files wait for the tick, Word first.
        book_id = self.a_prepared_book()
        app = self.open(book_id)
        word, pdf = self.downloads(app)
        self.assertEqual(word.label, cloud_pipeline.WORD_DOWNLOAD_LABEL)
        self.assertEqual(word.proto.type, "primary")
        self.assertEqual(pdf.proto.type, "secondary")
        self.assertTrue(all(d.proto.disabled for d in self.downloads(app)))
        self.assertEqual(
            self.names_offered(lambda: self.sign_off(app, book_id)),
            ["Kasa Bi.docx", "Kasa Bi.pdf"],
        )
        self.assertFalse(any(d.proto.disabled for d in self.downloads(app)))

    def test_the_files_are_fetched_once_per_session(self) -> None:
        book_id = self.a_prepared_book()
        with patch.object(
            store_adapter, "stored_prepared_files", wraps=store_adapter.stored_prepared_files
        ) as fetch:
            app = self.open(book_id)
            app.run()
            app.run()
        self.assertEqual(fetch.call_count, 1)

    def test_the_finished_page_picture_comes_from_the_stored_pdf(self) -> None:
        book_id = self.a_prepared_book()
        app = self.open(book_id)
        # The scores were written by the worker, so the summary line is
        # drawn and the viewer shows the first sheet as the finished book
        # sets it, from the stored PDF. (EL-160 retired the section's own
        # selectbox; the viewer is the side-by-side now, and
        # tests/test_cloud_finished_page_view.py covers it in full.)
        self.assertEqual(
            [box for box in app.selectbox if box.key == "cloud_fidelity_page"], []
        )
        captions = " ".join(caption.value for caption in app.caption)
        self.assertNotIn("once the book-ready files are prepared", captions)
        self.assertIn("pages measured", captions)
        finished = [
            image
            for image in app.get("image")
            if image.proto.imgs and image.proto.imgs[0].caption == "The finished page"
        ]
        self.assertEqual(len(finished), 1)

    def test_a_build_in_progress_is_said_and_the_button_stays(self) -> None:
        book_id = a_read_book(self.database, self.store)
        self.assertEqual(store_adapter.request_preparation(book_id), "started")
        app = self.open(book_id)
        infos = " ".join(info.value for info in app.info)
        self.assertIn("being prepared", infos)
        self.assertIn("less than a minute ago", infos)
        self.assertIn(PREPARE, [button.label for button in app.button])
        self.assertEqual(self.downloads(app), [])
        # The visit did not ask again.
        self.assertEqual(self.spawned, [book_id])

    def test_a_visit_to_an_unprepared_book_asks_once(self) -> None:
        # A book finished before the workers prepared books gets one build
        # on its first visit, and not another on the next poll.
        book_id = a_read_book(self.database, self.store)
        app = self.open(book_id)
        app.run()
        self.assertEqual(self.spawned, [book_id])
        self.assertIn("being prepared", " ".join(info.value for info in app.info))

    def test_a_correction_marks_the_files_stale_and_asks_for_one_rebuild(self) -> None:
        book_id = self.a_prepared_book()
        app = self.open(book_id)
        self.assertEqual(len(self.downloads(app)), 2)
        correct(self.database, book_id)

        def script() -> None:
            import os

            from mdcs.pages import cloud_pipeline as page

            page._on_page_changed(os.environ["TEST_BOOK_ID"])

        with patch.dict(os.environ, {"TEST_BOOK_ID": book_id}):
            hook = AppTest.from_function(script, default_timeout=30).run()
        self.assertEqual(list(hook.exception), [])
        self.assertEqual(self.spawned, [book_id])
        # The stale files are not offered; the page says a build is on.
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(self.downloads(app), [])
        self.assertIn("being prepared", " ".join(info.value for info in app.info))
        self.assertEqual(self.spawned, [book_id])

    def test_a_worker_that_could_not_build_says_so_and_keeps_the_button(self) -> None:
        book_id = a_read_book(self.database, self.store)

        def refuse(book_id, **_):
            raise store_adapter.CloudBookError("the assembler gave up")

        with patch.object(store_adapter, "cloud_book_exports", refuse):
            store_adapter.prepare_and_store(book_id)
        app = self.open(book_id)
        warnings = " ".join(w.value for w in app.warning)
        self.assertIn("the assembler gave up", warnings)
        self.assertIn(PREPARE, [button.label for button in app.button])
        self.assertEqual(self.spawned, [])

    def test_without_modal_the_page_is_the_page_it_was(self) -> None:
        book_id = a_read_book(self.database, self.store)
        with patch.object(ingest, "modal_configured", lambda: False):
            app = self.open(book_id)
            self.assertIn(PREPARE, [button.label for button in app.button])
            self.assertEqual(list(app.info), [])
            self.prepare(app)
        self.assertEqual(len(self.downloads(app)), 2)
        self.assertEqual(self.spawned, [])
        self.assertIsNone(self.database.prepared_record(book_id))

    def test_the_columns_are_checked_before_they_are_read(self) -> None:
        # EL-154: a column that reaches the code and not the database takes
        # the page with it. The page checks once per process with the other
        # columns; `request_preparation` checks again because it also runs
        # on a worker where no page ever drew.
        self.open(a_read_book(self.database, self.store))
        self.assertGreaterEqual(getattr(self.database, "prepared_checks", 0), 1)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()


class ExporterVersionStampTests(unittest.TestCase):
    """A copy prepared before the exporter changed is stale (2026-10-21)."""

    def test_the_stamp_moves_with_the_exporter_version(self) -> None:
        from mdcs import complete_book_export

        parts = ("2026-10-09T10:00:00+00:00", 1104, 1100, 4, None, None, None)
        before = cloud_db.content_stamp_from(parts)
        with patch.object(complete_book_export, "FINISHED_BOOK_VERSION", "test-next"):
            after = cloud_db.content_stamp_from(parts)
        self.assertNotEqual(before, after)
        self.assertEqual(before, cloud_db.content_stamp_from(parts))
