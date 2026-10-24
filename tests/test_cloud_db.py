from __future__ import annotations

import inspect
import os
import re
import unittest
from unittest.mock import patch

from mdcs.cloud import db


class FakeCursor:
    def __init__(self, connection: "FakeConnection") -> None:
        self.connection = connection

    @property
    def rowcount(self) -> int:
        return self.connection.rowcount

    def __enter__(self) -> "FakeCursor":
        return self

    def __exit__(self, *exception) -> bool:
        return False

    def execute(self, sql, parameters=()):
        self.connection.statements.append((sql, tuple(parameters)))
        if self.connection.raise_on_execute:
            raise RuntimeError("the statement failed")

    def executemany(self, sql, rows):
        self.connection.many.append((sql, [tuple(row) for row in rows]))

    def fetchone(self):
        return self.connection.rows[0] if self.connection.rows else None

    def fetchall(self):
        return list(self.connection.rows)


class FakeConnection:
    """A DB-API connection that records what was done to it."""

    def __init__(
        self,
        rows=(),
        *,
        raise_on_execute: bool = False,
        rowcount: int = 1,
    ) -> None:
        self.rows = list(rows)
        self.raise_on_execute = raise_on_execute
        self.rowcount = rowcount
        self.statements: list[tuple[str, tuple]] = []
        self.many: list[tuple[str, list]] = []
        self.committed = False
        self.rolled_back = False
        self.closed = False

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.rolled_back = True

    def close(self) -> None:
        self.closed = True


class DatabaseTestCase(unittest.TestCase):
    """Every test here runs against a recorded connection, never a server."""

    rows: tuple = ()
    raise_on_execute = False
    rowcount = 1

    def setUp(self) -> None:
        self.environment = patch.dict(
            os.environ, {"MDCS_DATABASE_URL": "postgresql://x/y"}, clear=True
        )
        self.environment.start()
        self.connections: list[FakeConnection] = []

        def connect(url: str) -> FakeConnection:
            handle = FakeConnection(
                self.rows,
                raise_on_execute=self.raise_on_execute,
                rowcount=self.rowcount,
            )
            self.connections.append(handle)
            return handle

        self.patcher = patch.object(db, "_connect", connect)
        self.patcher.start()

    def tearDown(self) -> None:
        self.patcher.stop()
        self.environment.stop()

    @property
    def last(self) -> FakeConnection:
        return self.connections[-1]

    def sql(self) -> str:
        return self.last.statements[-1][0]


class ConnectionLifetimeTests(DatabaseTestCase):
    """The connection is the resource this pipeline can run out of."""

    def test_a_successful_statement_commits_and_closes(self) -> None:
        db.get_book("b")
        self.assertTrue(self.last.committed)
        self.assertTrue(self.last.closed)

    def test_a_failing_statement_still_gives_the_connection_back(self) -> None:
        self.raise_on_execute = True
        with self.assertRaises(RuntimeError):
            db.get_book("b")
        self.assertTrue(self.last.rolled_back)
        self.assertFalse(self.last.committed)
        self.assertTrue(self.last.closed)

    def test_each_call_opens_and_closes_its_own_connection(self) -> None:
        db.get_book("b")
        db.get_book("b")
        self.assertEqual(len(self.connections), 2)
        self.assertTrue(all(handle.closed for handle in self.connections))

    def test_no_database_url_is_a_named_failure_not_a_crash(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(db.database_configured())
            with self.assertRaises(db.DatabaseNotConfigured) as caught:
                db.get_book("b")
        self.assertIn("MDCS_DATABASE_URL", str(caught.exception))

    def test_the_mdcs_url_wins_over_a_host_supplied_one(self) -> None:
        with patch.dict(
            os.environ,
            {
                "MDCS_DATABASE_URL": "postgresql://mine",
                "DATABASE_URL": "postgresql://theirs",
            },
            clear=True,
        ):
            self.assertEqual(db.database_url(), "postgresql://mine")


class RenumberingTests(DatabaseTestCase):
    """Moving pages is one transaction, and no page ever holds another's number."""

    def test_pages_are_parked_at_their_negatives_before_they_move(self) -> None:
        moved = db.renumber_pages("b1", [(3, 4), (4, 5), (7, 7)])
        self.assertEqual(moved, 2)
        self.assertEqual(len(self.connections), 1)
        park, place = self.last.many
        self.assertIn("-page_number", park[0])
        self.assertEqual(park[1], [("b1", 3), ("b1", 4)])
        self.assertEqual(place[1], [(4, "b1", -3), (5, "b1", -4)])
        self.assertTrue(self.last.committed)
        self.assertTrue(self.last.closed)

    def test_nothing_to_move_touches_no_connection(self) -> None:
        self.assertEqual(db.renumber_pages("b1", [(2, 2)]), 0)
        self.assertEqual(self.connections, [])

    def test_positions_are_read_without_the_readings(self) -> None:
        self.assertEqual(db.page_positions("b1"), [])
        self.assertIn("source_index", self.sql())
        self.assertNotIn("document", self.sql())
        self.assertNotIn("text", self.sql().replace("text", "", 0))


class DriverSettingsTests(unittest.TestCase):
    """What _connect asks the real driver for."""

    def test_prepared_statements_are_switched_off(self) -> None:
        """A transaction-mode pooler hands each transaction a different
        backend, so a statement psycopg thinks it prepared belongs to
        somebody else's session. It surfaces a few hundred pages into a run,
        which is why it has to be settled here rather than found there."""
        import psycopg

        with patch.dict(
            os.environ, {"MDCS_DATABASE_URL": "postgresql://x/y"}, clear=True
        ):
            with patch.object(psycopg, "connect") as connect:
                db._connect(db.database_url())

        self.assertEqual(connect.call_args.kwargs["prepare_threshold"], None)
        self.assertFalse(connect.call_args.kwargs["autocommit"])
        self.assertEqual(
            connect.call_args.kwargs["connect_timeout"],
            db.CONNECT_TIMEOUT_SECONDS,
        )


class ConnectionDiagnosisTests(unittest.TestCase):
    """A connection failure names a host, a port and an errno — none of
    which tell somebody which of the several strings their database offered
    them is in their configuration."""

    POOLER = "postgresql://postgres.ref:pw@aws-1-eu-west-1.pooler.supabase.com:6543/postgres"

    def test_the_direct_host_is_named_as_the_wrong_one(self) -> None:
        message = db.diagnose_connection_failure(
            "postgresql://postgres.ref:pw@db.abc.supabase.co:5432/postgres",
            OSError("nodename nor servname provided, or not known"),
        )
        self.assertIn("direct", message)
        self.assertIn("pooler.supabase.com", message)
        self.assertIn("6543", message)

    def test_an_unreplaced_placeholder_is_spotted(self) -> None:
        message = db.diagnose_connection_failure(
            self.POOLER.replace("pw", "[YOUR-PASSWORD]"),
            OSError("authentication failed"),
        )
        self.assertIn("[YOUR-PASSWORD] placeholder", message)

    def test_session_mode_on_the_pooler_is_spotted(self) -> None:
        message = db.diagnose_connection_failure(
            self.POOLER.replace("6543", "5432"), OSError("timeout")
        )
        self.assertIn("session mode", message)
        self.assertIn("6543", message)

    def test_a_stale_process_is_always_offered_as_an_explanation(self) -> None:
        """The error names the value the process started with, not the one
        in the file — which sends people to a file that is already right."""
        message = db.diagnose_connection_failure(self.POOLER, OSError("x"))
        self.assertIn("still running with the value it started with", message)

    def test_no_password_can_reach_the_message(self) -> None:
        message = db.diagnose_connection_failure(
            self.POOLER,
            Exception(
                "could not connect to "
                "postgresql://postgres.ref:hunter2@host:6543/postgres"
            ),
        )
        self.assertNotIn("hunter2", message)
        self.assertNotIn("pw@", message)

    def test_a_failure_to_connect_arrives_as_a_database_error(self) -> None:
        def refuse(url: str):
            raise OSError("nodename nor servname provided, or not known")

        with patch.dict(
            os.environ,
            {
                "MDCS_DATABASE_URL": (
                    "postgresql://postgres.ref:pw@db.abc.supabase.co:5432/postgres"
                )
            },
            clear=True,
        ):
            with patch.object(db, "_connect", refuse):
                with self.assertRaises(db.DatabaseError) as caught:
                    db.get_book("b")
        self.assertIn("Transaction pooler", str(caught.exception))


class SilentWriteTests(DatabaseTestCase):
    """A write that changed nothing is not a write that succeeded.

    Postgres reports an UPDATE that matched no row as a success with a count
    of zero. Unchecked, a worker reads a page, pays the provider for it,
    writes it against an id that is not there, and reports success while the
    database stays empty.
    """

    rowcount = 0

    def test_recording_a_reading_against_a_missing_page_is_refused(
        self,
    ) -> None:
        with self.assertRaises(db.DatabaseError) as caught:
            db.write_page_result(
                book_id="b", page_number=7, text="a page of text"
            )
        self.assertIn("Page 7 of book b", str(caught.exception))
        self.assertIn("No page was recorded", str(caught.exception))

    def test_the_message_names_the_permission_case_too(self) -> None:
        """Row-level security denying a role looks exactly like a missing
        row, and it is the likelier of the two to reach production."""
        with self.assertRaises(db.DatabaseError) as caught:
            db.mark_page_running("b", 7)
        self.assertIn("not permitted to see it", str(caught.exception))

    def test_the_connection_is_still_given_back(self) -> None:
        with self.assertRaises(db.DatabaseError):
            db.write_page_failure(book_id="b", page_number=7, error="no")
        self.assertTrue(self.last.closed)
        self.assertTrue(self.last.rolled_back)

    def test_every_write_that_addresses_a_row_is_guarded(self) -> None:
        writes = (
            ("set_book_status", lambda: db.set_book_status("b", "ready")),
            ("set_book_sources", lambda: db.set_book_sources("b", [])),
            ("mark_page_running", lambda: db.mark_page_running("b", 1)),
            (
                "write_page_result",
                lambda: db.write_page_result(
                    book_id="b", page_number=1, text=""
                ),
            ),
            (
                "write_page_failure",
                lambda: db.write_page_failure(
                    book_id="b", page_number=1, error="x"
                ),
            ),
            (
                "save_page_correction",
                lambda: db.save_page_correction(
                    book_id="b",
                    page_number=1,
                    text="",
                    document={},
                    unclear_count=0,
                ),
            ),
            (
                "clear_page_correction",
                lambda: db.clear_page_correction(
                    book_id="b", page_number=1, unclear_count=0
                ),
            ),
        )
        for name, call in writes:
            with self.subTest(write=name):
                with self.assertRaises(db.DatabaseError):
                    call()

    def test_deleting_something_already_gone_is_not_an_error(self) -> None:
        """Delete is the one write whose zero is honest."""
        db.delete_book("b")
        self.assertTrue(self.last.committed)


class BookTests(DatabaseTestCase):
    rows = ({"id": "book-uuid"},)

    def test_creating_a_book_returns_its_id(self) -> None:
        self.assertEqual(db.create_book(title="A Book"), "book-uuid")
        self.assertIn("insert into mdcs_books", self.sql())

    def test_a_blank_title_becomes_something_nameable(self) -> None:
        db.create_book(title="   ")
        self.assertIn("Untitled book", self.last.statements[-1][1])

    def test_an_unknown_status_is_refused_before_it_reaches_the_database(
        self,
    ) -> None:
        with self.assertRaises(ValueError):
            db.set_book_status("b", "nearly-done")
        self.assertEqual(self.connections, [])

    def test_listing_without_an_owner_does_not_filter_by_owner(self) -> None:
        db.list_books()
        self.assertNotIn("owner_id = ", self.sql())

    def test_listing_for_one_account_binds_the_owner(self) -> None:
        db.list_books(owner_id="user-1", product="ebook")
        self.assertIn("owner_id = %s", self.sql())
        self.assertEqual(self.last.statements[-1][1][:2], ("user-1", "ebook"))


class PageStubTests(DatabaseTestCase):
    def test_no_stubs_means_no_connection_at_all(self) -> None:
        self.assertEqual(db.create_page_stubs("b", []), 0)
        self.assertEqual(self.connections, [])

    def test_stubs_are_written_in_one_batch_and_tolerate_a_rerun(self) -> None:
        written = db.create_page_stubs(
            "b",
            [
                db.PageStub(page_number=1, source_key="k", source_index=0),
                db.PageStub(page_number=2, source_key="k", source_index=1),
            ],
        )
        self.assertEqual(written, 2)
        sql, rows = self.last.many[-1]
        self.assertIn("on conflict (book_id, page_number) do nothing", sql)
        self.assertEqual([row[1] for row in rows], [1, 2])
        self.assertTrue(self.last.closed)


class PageResultTests(DatabaseTestCase):
    def test_a_reading_is_stored_as_text_and_as_a_document(self) -> None:
        db.write_page_result(
            book_id="b",
            page_number=4,
            text="Nkyerɛkyerɛmu",
            document={"schema_version": 1, "blocks": []},
            image_key="books/b/pages/00004.png",
            provider="openai",
            model="gpt-5.6-terra",
            word_count=1,
            unclear_count=0,
        )
        sql, parameters = self.last.statements[-1]
        self.assertIn("status = 'done'", sql)
        self.assertIn("%s::jsonb", sql)
        self.assertIn("Nkyerɛkyerɛmu", parameters)
        self.assertIn('"schema_version": 1', parameters[1])

    def test_a_failure_records_a_reason_and_writes_over_no_reading(
        self,
    ) -> None:
        db.write_page_failure(
            book_id="b", page_number=4, error="the service refused the key"
        )
        sql = self.sql()
        # A page with no reading fails; a page sent back to the reader that
        # already holds one goes back to done with the reason (EL-185).
        self.assertIn("else 'failed'", sql)
        self.assertIn("when document is not null then 'done'", sql)
        # The boundary the whole pipeline depends on: a failure never
        # touches the columns that hold what somebody may already have read.
        for column in ("text =", "document =", "word_count =", "provider ="):
            self.assertNotIn(column, sql)

    def test_a_very_long_error_is_truncated_before_it_is_stored(self) -> None:
        db.write_page_failure(book_id="b", page_number=1, error="x" * 5000)
        self.assertEqual(len(self.last.statements[-1][1][0]), 2000)

    def test_claiming_a_page_counts_the_attempt(self) -> None:
        db.mark_page_running("b", 3)
        self.assertIn("attempts = attempts + 1", self.sql())


class ReadingCurrencyTests(DatabaseTestCase):
    """Which reader read each page, and sending pages back to it (EL-185)."""

    rows = (
        {"reader": None, "total": 757},
        {"reader": "mdcs-layout-v8-printed-lines", "total": 3},
    )

    def test_the_census_counts_done_pages_by_the_stored_reader_version(
        self,
    ) -> None:
        census = db.reading_census("b")
        sql, parameters = self.last.statements[-1]
        self.assertIn("document->>'prompt_version'", sql)
        self.assertIn("status = 'done'", sql)
        self.assertIn("group by", sql)
        self.assertEqual(parameters, ("b",))
        self.assertEqual(census, {None: 757, "mdcs-layout-v8-printed-lines": 3})

    def test_pages_behind_the_reader_are_those_not_read_by_the_current_one(
        self,
    ) -> None:
        self.rows = ({"page_number": 2}, {"page_number": 5})
        behind = db.pages_behind_reader("b", "mdcs-layout-v8-printed-lines")
        sql, parameters = self.last.statements[-1]
        # No recorded version counts as behind: coalesce to '' and compare…
        self.assertIn("coalesce(document->>'prompt_version', '') <> %s", sql)
        self.assertIn("status = 'done'", sql)
        # …unless the reading's shape proves the current reader made it:
        # a block carrying alignment, which only the reader writes, or
        # nothing but folios on the page.
        self.assertIn("document->>'prompt_version' is null", sql)
        self.assertIn("$.blocks[*].alignment ? (@ != null)", sql)
        self.assertIn('$.blocks[*] ? (@.kind != "page_number")', sql)
        self.assertEqual(parameters, ("b", "mdcs-layout-v8-printed-lines"))
        self.assertEqual(behind, [2, 5])

    def test_the_current_reader_defaults_to_the_prompt_version(self) -> None:
        from mdcs.vlm import VLM_PROMPT_VERSION

        self.rows = ()
        db.pages_behind_reader("b")
        self.assertEqual(self.last.statements[-1][1], ("b", VLM_PROMPT_VERSION))

    def test_requeueing_moves_only_the_status_and_keeps_the_reading(self) -> None:
        self.rowcount = 2
        sent = db.requeue_pages("b", [5, 2, 2])
        sql, parameters = self.last.statements[-1]
        self.assertIn("status = 'pending'", sql)
        self.assertIn("page_number = any(%s)", sql)
        # Only pages that are finished are sent back; a page being read
        # now is left to its worker.
        self.assertIn("status in ('done', 'failed')", sql)
        for column in ("text =", "document =", "word_count =", "completed_at ="):
            self.assertNotIn(column, sql)
        self.assertEqual(parameters, ("b", [2, 5]))
        self.assertEqual(sent, 2)

    def test_requeueing_nothing_touches_the_database_not_at_all(self) -> None:
        self.assertEqual(db.requeue_pages("b", []), 0)
        self.assertEqual(self.connections, [])

    def test_a_requeued_page_is_offered_to_the_next_run_as_pending(self) -> None:
        # The same statement the workers draw from: 'pending' is in it, so
        # a requeued page is read again without any new dispatch path.
        db.pending_page_jobs("b")
        self.assertIn("status in ('pending', 'failed')", self.sql())


class ProgressTests(DatabaseTestCase):
    rows = (
        {
            "total": 10,
            "pending": 4,
            "running": 2,
            "done": 3,
            "failed": 1,
            "review_blocks": 5,
            "review_pages": 2,
        },
    )

    def test_progress_is_counted_in_the_database_not_in_python(self) -> None:
        progress = db.book_progress("b")
        self.assertIn("count(*) filter", self.sql())
        self.assertEqual(progress.done, 3)
        self.assertEqual(progress.review_blocks, 5)
        self.assertEqual(progress.review_pages, 2)
        self.assertEqual(progress.finished, 4)
        self.assertAlmostEqual(progress.fraction, 0.4)
        self.assertFalse(progress.complete)

    def test_a_book_with_no_pages_is_not_reported_as_finished(self) -> None:
        self.assertFalse(db.BookProgress().complete)
        self.assertEqual(db.BookProgress().fraction, 0.0)

    def test_every_page_attempted_counts_as_complete(self) -> None:
        progress = db.BookProgress(total=5, done=4, failed=1)
        self.assertTrue(progress.complete)
        self.assertEqual(progress.fraction, 1.0)


class SelectionTests(DatabaseTestCase):
    rows = ()

    def test_the_live_viewer_never_pulls_the_structured_document(self) -> None:
        db.completed_pages("b", limit=5)
        self.assertNotIn("document", self.sql())

    def test_the_export_path_does_pull_it(self) -> None:
        db.pages_in_order("b")
        self.assertIn("document", self.sql())

    def test_the_live_viewer_never_pulls_the_correction_either(self) -> None:
        """A correction is a whole document too, and the viewer needs only
        its plain text."""
        db.completed_pages("b", limit=5)
        self.assertNotIn("correction", self.sql())
        self.assertIn("corrected_text", self.sql())

    def test_the_editor_and_the_export_pull_the_correction(self) -> None:
        db.get_page("b", 1)
        self.assertIn("correction", self.sql())
        db.pages_in_order("b")
        self.assertIn("correction", self.sql())


class CorrectionWriteTests(DatabaseTestCase):
    """A person's correction lands beside the reading and never on it."""

    def test_a_correction_is_saved_beside_the_reading(self) -> None:
        db.save_page_correction(
            book_id="b",
            page_number=7,
            text="fixed",
            document={"blocks": []},
            unclear_count=2,
        )
        sql, parameters = self.last.statements[-1]
        self.assertIn("correction = %s::jsonb", sql)
        self.assertIn("corrected_text = %s", sql)
        self.assertIn("unclear_count = %s", sql)
        self.assertNotIn("document =", sql)
        self.assertNotIn("set text", sql)
        self.assertIn("status = 'done'", sql)
        self.assertEqual(parameters, ('{"blocks": []}', "fixed", 2, "b", 7))

    def test_clearing_a_correction_leaves_the_reading_alone(self) -> None:
        db.clear_page_correction(book_id="b", page_number=7, unclear_count=3)
        sql, parameters = self.last.statements[-1]
        self.assertIn("correction = null", sql)
        self.assertIn("corrected_text = null", sql)
        self.assertNotIn("document", sql)
        self.assertEqual(parameters, (3, "b", 7))

    def test_the_columns_are_added_idempotently(self) -> None:
        db.ensure_correction_columns()
        sql = self.sql()
        for column in ("correction", "corrected_text", "corrected_at"):
            self.assertIn(f"add column if not exists {column}", sql)
        self.assertTrue(self.last.committed)

    def test_the_schema_file_carries_the_same_statement(self) -> None:
        """The manual path and the application path must not drift."""
        schema = db.SCHEMA_PATH.read_text(encoding="utf-8")
        self.assertIn(db.PAGE_CORRECTION_DDL.strip(), schema)

    def test_an_unknown_status_filter_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            db.pages_in_order("b", statuses=("almost",))
        self.assertEqual(self.connections, [])

    def test_a_status_filter_binds_one_placeholder_per_status(self) -> None:
        db.pages_in_order("b", statuses=("done", "failed"))
        sql, parameters = self.last.statements[-1]
        self.assertIn("status in (%s, %s)", sql)
        self.assertEqual(parameters, ("b", "done", "failed"))

    def test_pending_work_includes_pages_that_failed_before(self) -> None:
        db.pending_page_jobs("b")
        self.assertIn("('pending', 'failed')", self.sql())

    def test_a_page_claimed_long_ago_is_offered_again(self) -> None:
        """A container evicted between the claim and the write leaves a page
        claimed forever, and the book one page short of its total."""
        db.pending_page_jobs("b")
        sql, parameters = self.last.statements[-1]
        self.assertIn("status = 'running'", sql)
        self.assertIn("interval '1 minute'", sql)
        self.assertEqual(parameters, ("b", db.STALE_RUNNING_MINUTES))

    def test_the_stale_threshold_clears_the_longest_honest_read(self) -> None:
        """Three attempts at a five-minute timeout, plus the backoff."""
        from mdcs.cloud import tasks

        longest = (
            tasks.AI_ATTEMPTS_PER_PAGE * tasks.AI_TIMEOUT_SECONDS
            + sum(
                tasks.RETRY_DELAY_SECONDS * attempt
                for attempt in range(1, tasks.AI_ATTEMPTS_PER_PAGE)
            )
        )
        self.assertGreater(db.STALE_RUNNING_MINUTES * 60, longest * 1.5)


class SchemaAgreementTests(unittest.TestCase):
    """Every identifier the queries use must exist in the schema file.

    One pass declares the columns and another pass reads them, and neither
    is visible from the other. Unequal sets are the only cheap proof that
    they still agree — the same shape of check EL-060 came out of.
    """

    #: Words that appear in these statements and are not column names.
    VOCABULARY = {
        "select", "from", "where", "and", "or", "not", "in", "is", "null",
        "insert", "into", "values", "on", "conflict", "do", "nothing",
        "update", "set", "returning", "delete", "order", "by", "desc", "asc",
        "nulls", "last", "limit", "count", "filter", "coalesce", "now",
        "jsonb", "as", "create", "extension", "if", "exists", "table",
        "index", "primary", "key", "references", "cascade", "default",
        "text", "integer", "uuid", "timestamptz", "bigint", "sum",
        "interval", "minute", "max", "group",
        # `case when … then … else … end` is how a failed re-read hands a
        # page that holds a reading back to done (EL-185).
        "case", "when", "then", "else", "end",
        # `jsonb_path_exists` is how a versionless reading's shape is read
        # (db.pages_behind_reader, EL-185).
        "jsonb_path_exists",
        # `left join` is how the content stamp (EL-158) measures a book
        # and its pages in one statement, including a book with no pages.
        "left", "join",
        # `make_interval(secs => ...)` is how a claim measures staleness
        # against the database's own clock rather than the caller's.
        "make_interval", "secs",
        # `excluded` is the row an upsert was *trying* to insert, not a
        # table: `do update set x = excluded.x` is how a session row is
        # written through on a token refresh. The columns it qualifies are
        # still checked, since the guard reads the word after the dot too.
        "excluded", "second",
    }
    #: Aliases the aggregate query invents for its own output.
    ALIASES = {
        "information_schema", "columns", "column_name", "table_name", "table_schema", "current_schema", "any",  # the catalog read in _columns_present (EL-179)
        "total",
        "pending",
        "running",
        "done",
        "failed",
        "review_blocks",
        "review_pages",
        "highest",
        "latest",
        # The reading census's own output (db.reading_census, EL-185).
        "reader",
        # The content stamp's own output (db.book_content_stamp, EL-158).
        "book_updated",
        "last_completed",
        "last_corrected",
        "last_changed",
    }

    def _identifiers(self, block: str) -> str:
        """Reduce one statement to the identifiers it actually names.

        String literals are values, not columns; ``%s`` is a placeholder;
        and a ``{name}`` interpolation is expanded from the module rather
        than dropped, so the shared column list is checked too instead of
        being the one part of the SQL nobody looks at.
        """
        expanded = re.sub(
            r"\{(\w+)\}",
            lambda match: str(getattr(db, match.group(1), "")),
            block,
        )
        expanded = re.sub(r"'[^']*'", " ", expanded)
        return expanded.replace("%s", " ")

    def _schema_names(self) -> set[str]:
        schema = db.SCHEMA_PATH.read_text(encoding="utf-8")
        names = set(re.findall(r"^\s{4}([a-z_]+)\s", schema, re.MULTILINE))
        names |= set(re.findall(r"create table if not exists (\w+)", schema))
        names |= set(re.findall(r"create index if not exists (\w+)", schema))
        return names

    def test_the_schema_declares_every_table(self) -> None:
        names = self._schema_names()
        self.assertIn("mdcs_books", names)
        self.assertIn("mdcs_pages", names)
        # The web application's own table: what keeps a signed-in person
        # signed in across a reload.
        self.assertIn("mdcs_sessions", names)

    def test_no_query_names_a_column_the_schema_does_not_have(self) -> None:
        known = self._schema_names() | self.VOCABULARY | self.ALIASES
        source = inspect.getsource(db)
        statements = [
            block
            for block in re.findall(r'"""(.*?)"""', source, re.DOTALL)
            if re.search(r"\b(select|insert|update|delete)\b", block)
            and "%s" in block
        ]
        self.assertGreater(len(statements), 8, "no statements were found")
        unknown: set[str] = set()
        for block in statements:
            for word in re.findall(r"[a-z_][a-z_0-9]*", self._identifiers(block)):
                if word not in known:
                    unknown.add(word)
        self.assertEqual(unknown, set())

    def test_the_shared_column_list_is_actually_checked(self) -> None:
        """The guard above is only worth anything if it sees that constant."""
        expanded = self._identifiers("select {_PAGE_SUMMARY_COLUMNS} from x")
        self.assertIn("unclear_count", expanded)


class SchemaSecurityTests(unittest.TestCase):
    """The REST surface these tables would otherwise have.

    Supabase publishes every `public` table through PostgREST, so a table
    created without further thought is readable by anyone holding the anon
    key — which is publishable by design. MDCS reads these tables over a
    direct connection and never through that API, so the API is removed
    rather than policed.
    """

    def setUp(self) -> None:
        self.schema = db.SCHEMA_PATH.read_text(encoding="utf-8")
        # The file explains at length what it deliberately does *not* do, so
        # a check against the prose would pass on the warning rather than on
        # the SQL. Only the executable lines are examined.
        self.statements = "\n".join(
            line
            for line in self.schema.splitlines()
            if not line.strip().startswith("--")
        ).lower()

    def test_the_rest_roles_are_stripped_of_every_privilege(self) -> None:
        for role in ("anon", "authenticated"):
            for table in ("mdcs_books", "mdcs_pages", "mdcs_sessions"):
                self.assertIn(
                    f"revoke all on {table} from {role}",
                    self.schema,
                    f"{table} is still reachable by {role}",
                )

    def test_row_level_security_is_on_for_every_table(self) -> None:
        for table in ("mdcs_books", "mdcs_pages", "mdcs_sessions"):
            self.assertIn(
                f"alter table {table} enable row level security", self.schema
            )

    def test_the_session_table_is_never_offered_back_to_a_browser(self) -> None:
        """The file ends by showing how to grant the two content tables back
        for direct REST reads. A session row is a credential, so it must not
        appear in that offer even as a commented example."""

        offers = [
            line
            for line in self.schema.lower().splitlines()
            if "grant select on" in line
        ]
        self.assertTrue(offers, "the worked example has moved or gone")
        for line in offers:
            self.assertNotIn("mdcs_sessions", line)

    def test_no_permissive_policy_is_created(self) -> None:
        """RLS on with no policy denies every role but the owner, and the
        owner is what MDCS connects as. A policy added here would have to be
        one `auth.uid()` could satisfy, and a direct connection carries no
        JWT for it to read."""
        self.assertNotIn("create policy", self.statements)

    def test_the_owner_is_not_forced_under_its_own_policies(self) -> None:
        """`force row level security` would police MDCS's own connection,
        which has no JWT — every read would return nothing."""
        self.assertNotIn("force row level security", self.statements)
        # …but the file must still warn against it, because the reason is
        # not guessable from the schema alone.
        self.assertIn(
            "do not add `force row level security`", self.schema.lower()
        )

    def test_the_revokes_survive_a_database_that_has_no_such_roles(
        self,
    ) -> None:
        """The file has to stay runnable on a plain Postgres."""
        self.assertIn("from pg_roles where rolname = 'anon'", self.schema)
        self.assertIn(
            "from pg_roles where rolname = 'authenticated'", self.schema
        )

    def test_the_schema_still_declares_no_owner_column_on_pages(self) -> None:
        """An owner denormalised onto every page is a second copy of a fact
        that can drift from the first. The commented-out policy links the
        two by subquery instead, and this fails if a column is ever added
        without revisiting that."""
        pages = self.schema.split("create table if not exists mdcs_pages")[1]
        pages = pages.split(");")[0]
        self.assertNotIn("owner", pages)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()


class SchemaColumnsTests(DatabaseTestCase):
    """The columns a page reads are checked with a read and added only when
    missing, under a lock timeout, so a busy table never holds the site
    (EL-179)."""

    def test_a_database_that_has_the_columns_is_left_alone(self) -> None:
        self.rows = (
            {"column_name": "correction"},
            {"column_name": "corrected_text"},
            {"column_name": "corrected_at"},
        )
        db.ensure_correction_columns()
        sql = self.sql()
        self.assertIn("information_schema.columns", sql)
        self.assertNotIn("alter table", sql)

    def test_missing_columns_are_added_under_a_lock_timeout(self) -> None:
        self.rows = ({"column_name": "correction"},)
        db.ensure_correction_columns()
        altering = self.connections[-1]
        statements = [sql for sql, _ in altering.statements]
        self.assertEqual(len(statements), 2)
        self.assertIn("set local lock_timeout", statements[0])
        self.assertIn(f"{db.DDL_LOCK_TIMEOUT_MS}ms", statements[0])
        self.assertIn("add column if not exists corrected_text", statements[1])
        self.assertTrue(altering.committed)

    def test_a_busy_table_is_reported_not_waited_on(self) -> None:
        class LockNotAvailable(Exception):
            sqlstate = "55P03"

        class BusyConnection(FakeConnection):
            def cursor(self):
                outer = self

                class Cursor(FakeCursor):
                    def execute(self, sql, parameters=()):
                        outer.statements.append((sql, tuple(parameters)))
                        if "alter table" in sql:
                            raise LockNotAvailable("canceling statement due to lock timeout")

                return Cursor(outer)

        handles: list[FakeConnection] = []

        def connect(url: str) -> FakeConnection:
            handle = BusyConnection(())
            handles.append(handle)
            return handle

        with patch.object(db, "_connect", connect):
            with self.assertRaises(db.DatabaseError) as caught:
                db.ensure_prepared_columns()
        self.assertIn("busy", str(caught.exception))
        self.assertIn("prepared", str(caught.exception))
        self.assertTrue(handles[-1].rolled_back)
        self.assertTrue(handles[-1].closed)
