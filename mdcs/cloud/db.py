"""The books and pages tables, and short-lived connections to them.

Every function here opens a connection, does one unit of work, and closes
it. There is no pool and no module-level connection, and that is a design
decision rather than an omission: the heaviest caller is a fan-out of
hundreds of Modal workers, each of which is awake for a few seconds of
database time inside a few minutes of model time. A worker that held a
connection for its whole life would exhaust a Postgres connection limit at
about fifty pages in flight, and the Supabase pooler's limit sooner. Holding
one only across the write costs a connection handshake per page — a few
milliseconds against a read that takes seconds — and the fan-out then scales
with the worker count instead of against it.

The SQL is written in one place, in :data:`_QUERIES`-style inline strings,
and never assembled from caller-supplied text. Values are always bound
parameters. The one piece of structure a caller can influence is a status
name, and those are validated against :data:`PAGE_STATUSES` before use.

psycopg is imported lazily inside :func:`_connect`, so this module can be
imported — and most of it tested — on a machine that has no database driver
and no database.
"""

from __future__ import annotations

import json
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence
from urllib.parse import urlparse

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

# A pooler or network path that accepts no socket must not leave Streamlit's
# request thread spinning forever. Ten seconds is long enough for a cold
# hosted Postgres connection and short enough to return a useful error.
CONNECT_TIMEOUT_SECONDS = 10

#: The states one page task moves through. ``pending`` is what the
#: inspection task writes; a worker takes it to ``running`` and then to
#: ``done`` or ``failed``. Nothing else is ever written to the column.
PAGE_STATUSES = frozenset({"pending", "running", "done", "failed"})

#: The states a book moves through. ``awaiting_upload`` exists from the
#: moment a destination is offered, because a book record that appears only
#: after a successful upload leaves a failed upload with nothing to report.
BOOK_STATUSES = frozenset(
    {
        "awaiting_upload",
        "inspecting",
        "ready",
        "reading",
        "complete",
        "failed",
    }
)

#: How long a page may sit at ``running`` before it is offered again. A
#: worker's container can be evicted between claiming a page and writing its
#: row, and nothing else would ever notice: the page would stay claimed, the
#: book would never reach its total, and the only symptom would be a count
#: that stops one short. The threshold has to clear the longest legitimate
#: read — three attempts at a five-minute timeout, plus the backoff between
#: them — by enough that a slow page is never taken for a lost one.
STALE_RUNNING_MINUTES = 45

#: Columns of ``mdcs_pages`` that the live viewer needs. Listed rather than
#: selected with ``*`` so that adding a column — the structured document is
#: the large one — does not silently start shipping it to every poll.
_PAGE_SUMMARY_COLUMNS = (
    "book_id, page_number, source_key, source_index, source_name, status, "
    "image_key, text, corrected_text, corrected_at, provider, model, "
    "word_count, unclear_count, attempts, error, started_at, completed_at, "
    "updated_at"
)

#: The columns a person's correction of a page lives in, as one idempotent
#: statement. ``schema.sql`` carries the same statement for the manual path;
#: this copy is what :func:`ensure_correction_columns` runs, so a database
#: set up before corrections existed gains the columns the first time the
#: pipeline page is drawn rather than failing every page query until
#: somebody re-runs the file by hand.
PAGE_CORRECTION_DDL = """
alter table mdcs_pages
    add column if not exists correction     jsonb,
    add column if not exists corrected_text text,
    add column if not exists corrected_at   timestamptz
"""



#: The name the book's own title page gives it, kept beside the name the
#: owner typed when the book was created (EL-145). Nullable and additive,
#: created on first use like the correction columns, so a database that
#: predates it needs no manual step. ``schema.sql`` carries the same
#: statement for the manual path.
BOOK_TITLE_DDL = """
alter table mdcs_books
    add column if not exists detected_title text
"""

#: Where a finished page's comparison with its photograph is kept
#: (``mdcs.fidelity``): one JSON document per page, written when the
#: book's pages are checked, read by the viewer and by the book list.
PAGE_FIDELITY_DDL = """
alter table mdcs_pages
    add column if not exists fidelity    jsonb,
    add column if not exists fidelity_at timestamptz
"""

#: Where the book-ready files are recorded once the workers have built them
#: (EL-158). One JSON document per book: the content stamp the files were
#: built from, the bucket keys of the PDF, the Word file and the page map,
#: when they were built, why an edition could not be, and when a build was
#: last started. Nullable and additive, created on first use like the
#: others, so a database that predates it needs no manual step.
#: ``schema.sql`` carries the same statement for the manual path.
BOOK_PREPARED_DDL = """
alter table mdcs_books
    add column if not exists prepared jsonb
"""

#: The title a book is given when the person left the box blank. Named so
#: the code that decides whether to adopt the title page's name can
#: recognise the placeholder instead of matching a string in three places.
UNTITLED_CLOUD_BOOK = "Untitled book"

#: The table that keeps a signed-in visitor signed in across a page reload.
#:
#: Streamlit keys ``st.session_state`` to a WebSocket connection, so a hard
#: refresh opens a new connection and the visitor lands back at the sign-in
#: form with everything they were doing gone. The fix has to put *something*
#: in the browser, and what goes there is deliberately worthless: a random
#: value whose SHA-256 is the key of this table. The Supabase tokens stay on
#: this side of the wire, which is the promise ``mdcs.auth`` was written
#: around, and a session can be ended from the database rather than only by
#: waiting for a token to expire.
#:
#: Created on first use like the correction columns, so a database that
#: predates it needs no manual step.
SESSION_TABLE_DDL = """
create table if not exists mdcs_sessions (
    token_hash    text        primary key,
    user_id       uuid,
    email         text,
    access_token  text        not null,
    refresh_token text        not null,
    token_expires bigint,
    created_at    timestamptz not null default now(),
    last_seen_at  timestamptz not null default now(),
    ends_at       timestamptz not null
)
"""

#: Expiry is swept by age, so the sweep reads an index rather than the table.
SESSION_INDEX_DDL = """
create index if not exists mdcs_sessions_ends_at_idx
    on mdcs_sessions (ends_at)
"""

#: What keeps the session table off Supabase's public REST API. Every table
#: in ``public`` is served there unless it is closed, and a row here is a
#: credential. ``schema.sql`` says the same, but a table this module creates
#: by itself has to be closed by this module too: relying on somebody
#: re-running the file left the live table readable and writable with the
#: publishable key until 2026-12-12 (EL-197). The roles are Supabase's own
#: and do not exist on a plain Postgres.
SESSION_LOCK_DDL = """
do $$
begin
    if exists (select 1 from pg_roles where rolname = 'anon') then
        execute 'revoke all on mdcs_sessions from anon';
    end if;
    if exists (select 1 from pg_roles where rolname = 'authenticated') then
        execute 'revoke all on mdcs_sessions from authenticated';
    end if;
end
$$;
alter table mdcs_sessions enable row level security
"""

#: One plain read that says whether the table exists and is closed, so the
#: usual sign-in asks for no lock on it (EL-179).
SESSION_CLOSED_SQL = """
select c.relrowsecurity
       and not exists (
           select 1
             from pg_roles r
            where r.rolname in ('anon', 'authenticated')
              and has_table_privilege(
                  r.oid, c.oid, 'select, insert, update, delete, truncate'
              )
       ) as closed
  from pg_class c
 where c.oid = to_regclass('mdcs_sessions')
"""


#: Credentials must never reach a log or a screen, and a driver's connection
#: error is one of the few places they could. Anything shaped like a URL with
#: a password in it is removed before the message is shown.
_CREDENTIAL_IN_URL = re.compile(r"(?i)\b[a-z+]+://[^\s:@/]+:[^\s@/]+@")


def _redact(message: str) -> str:
    return _CREDENTIAL_IN_URL.sub("<connection string>@", message)


def diagnose_connection_failure(url: str, error: Exception) -> str:
    """Turn a driver error into something the reader can act on.

    A connection failure names a host, a port and an errno. None of those
    tell somebody which of the several strings their database offered them
    is in their configuration, and the commonest mistakes all produce
    errors that look like network trouble. Each branch here is a mistake
    that was actually made rather than one that could be.
    """
    detail = _redact(str(error).strip())
    host = ""
    try:
        host = urlparse(url).hostname or ""
    except ValueError:
        pass

    hints: list[str] = []
    if "[YOUR-PASSWORD]" in url or "%5BYOUR-PASSWORD%5D" in url:
        hints.append(
            "The connection string still contains the literal "
            "[YOUR-PASSWORD] placeholder. Replace it, square brackets and "
            "all, with the database password."
        )
    elif host.startswith("db.") and host.endswith(".supabase.co"):
        hints.append(
            f"{host} is the *direct* connection, which resolves over IPv6 "
            "only and is not what this pipeline should use. Take the "
            "Transaction pooler string instead — press Connect in the "
            "Supabase dashboard and choose the one whose host contains "
            "pooler.supabase.com and whose port is 6543."
        )
    elif "pooler.supabase.com" in host and urlparse(url).port == 5432:
        hints.append(
            "Port 5432 on the pooler is session mode. This pipeline opens "
            "a connection per statement and wants transaction mode, on "
            "port 6543."
        )

    # A long-running process reads its .env once, at startup. An error that
    # names a value the file no longer holds is this, every time.
    hints.append(
        "If the host named above is not the one in your configuration, the "
        "application is still running with the value it started with. Stop "
        "it and start it again."
    )
    return detail + " — " + " ".join(hints)


class DatabaseError(RuntimeError):
    """Raised when the pipeline database is unusable."""


class DatabaseUnreachable(DatabaseError):
    """Raised when the database did not accept a connection.

    Its message names hosts and settings for whoever runs the deployment,
    so :mod:`mdcs.visitor_errors` does not repeat it on a public one.
    """


class DatabaseNotConfigured(DatabaseError):
    """Raised when a database operation is attempted with no URL set."""


@dataclass(frozen=True)
class BookProgress:
    """How far one book has got, counted in the database itself."""

    total: int = 0
    pending: int = 0
    running: int = 0
    done: int = 0
    failed: int = 0
    review_blocks: int = 0
    review_pages: int = 0

    @property
    def finished(self) -> int:
        """Pages that will not be worked on again, read or given up on."""
        return self.done + self.failed

    @property
    def fraction(self) -> float:
        if self.total <= 0:
            return 0.0
        return min(1.0, self.finished / self.total)

    @property
    def complete(self) -> bool:
        return self.total > 0 and self.finished >= self.total


@dataclass(frozen=True)
class PageStub:
    """One unit of work, as the inspection task creates it."""

    page_number: int
    source_key: str
    source_index: int = 0
    source_name: str = ""


def database_url() -> str | None:
    """The Postgres connection string, or ``None`` when unset.

    ``MDCS_DATABASE_URL`` is read first; ``DATABASE_URL`` is accepted as a
    fallback because that is the name most hosts inject on their own.
    """
    for name in ("MDCS_DATABASE_URL", "DATABASE_URL"):
        value = (os.environ.get(name) or "").strip()
        if value:
            return value
    return None


def database_configured() -> bool:
    """True when this deployment has a pipeline database."""
    return database_url() is not None


def _tls_options(url: str) -> dict[str, str]:
    """Insist on encryption to any database that is not on this machine.

    The driver's own default is ``prefer``: it tries TLS and silently
    carries on in the clear if it is refused. A connection string that
    states an ``sslmode`` keeps it.
    """
    try:
        parts = urlparse(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return {}
    if "sslmode=" in parts.query or host in {"", "localhost", "127.0.0.1", "::1"}:
        return {}
    return {"sslmode": "require"}


def _connect(url: str) -> Any:
    """Open one Postgres connection. Replaced wholesale in tests."""
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:  # pragma: no cover - dependency guard
        raise DatabaseError(
            "The Postgres driver is not installed. Add psycopg[binary] to "
            "the environment to use the cloud pipeline."
        ) from exc
    return psycopg.connect(
        url,
        row_factory=dict_row,
        autocommit=False,
        connect_timeout=CONNECT_TIMEOUT_SECONDS,
        # psycopg promotes a query to a *server-side* prepared statement
        # after it has run a few times. A transaction-mode pooler — which is
        # what this pipeline should be pointed at, because forty workers
        # opening connections is exactly what a pooler is for — hands each
        # transaction whichever backend is free, so the statement psycopg
        # thinks it prepared belongs to somebody else's session. The run then
        # fails with `prepared statement "_pg3_0" already exists`, and not at
        # the start: it takes a few hundred pages to reach the threshold, so
        # it reads like a scaling problem rather than a setting. None turns
        # the feature off, which costs a little planning time per statement
        # and nothing else at this volume.
        prepare_threshold=None,
        **_tls_options(url),
    )


@contextmanager
def connection() -> Iterator[Any]:
    """Open a connection, commit on success, and always close it.

    The ``finally`` is the contract this module makes with its callers: a
    worker that raised mid-write still gives the connection back, so one
    failing page cannot take a connection slot with it.
    """
    url = database_url()
    if url is None:
        raise DatabaseNotConfigured(
            "No pipeline database is configured. Set MDCS_DATABASE_URL to "
            "the project's Postgres connection string."
        )
    try:
        handle = _connect(url)
    except DatabaseError:
        raise
    except Exception as exc:
        raise DatabaseUnreachable(diagnose_connection_failure(url, exc)) from exc
    try:
        yield handle
        handle.commit()
    except Exception:
        try:
            handle.rollback()
        except Exception:  # pragma: no cover - rollback on a dead socket
            pass
        raise
    finally:
        try:
            handle.close()
        except Exception:  # pragma: no cover - close on a dead socket
            pass


def _execute(
    sql: str,
    parameters: Sequence[Any] = (),
    *,
    fetch: str = "none",
    must_change: str | None = None,
) -> Any:
    """Run one statement on its own connection and hand the socket back.

    ``must_change`` names what the statement was supposed to write. An
    ``UPDATE`` that matches no row is not an error to Postgres — it succeeds
    and reports zero — so without this check a worker can read a page, pay
    the provider for it, write it against an id that is not there, and
    report success while the database stays empty.

    Two things cause it, and both are silent otherwise: a page or book that
    does not exist, and a connection that cannot *see* the row it is
    addressing. The second is what row-level security does to a role with no
    matching policy, which makes this check the thing standing between a
    misconfigured database user and a run that appears to work and stores
    nothing.
    """
    with connection() as handle:
        with handle.cursor() as cursor:
            cursor.execute(sql, tuple(parameters))
            if must_change is not None and cursor.rowcount == 0:
                raise DatabaseError(
                    f"Nothing was written. {must_change} is not in the "
                    "database, or this connection is not permitted to see "
                    "it. No page was recorded."
                )
            if fetch == "one":
                return cursor.fetchone()
            if fetch == "all":
                return list(cursor.fetchall())
            if fetch == "rowcount":
                return int(cursor.rowcount)
            return None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def apply_schema() -> None:
    """Create the tables if they are not there yet.

    Kept runnable from the application so a fresh deployment is not one
    forgotten manual step away from a confusing failure. The file is
    idempotent, so this is safe to call on every start.
    """
    statements = SCHEMA_PATH.read_text(encoding="utf-8")
    with connection() as handle:
        with handle.cursor() as cursor:
            cursor.execute(statements)


#: How long a schema statement may wait for its lock before giving up.
#: ``alter table … add column if not exists`` is a no-op on a database that
#: has the column, but it still asks for an exclusive lock on the table, and
#: a lock request queues every reader behind it. One session left idle in
#: a transaction held that lock for forty minutes on 2026-10-23 and the
#: whole site drew nothing (EL-179). Three seconds is longer than any honest
#: wait between a worker's single-statement writes.
DDL_LOCK_TIMEOUT_MS = 3000


def _columns_present(table: str, columns: Sequence[str]) -> bool:
    """True when the table already has every named column — a plain read,
    which waits on nobody."""
    rows = _execute(
        """
        select column_name
          from information_schema.columns
         where table_schema = current_schema()
           and table_name = %s
           and column_name = any(%s)
        """,
        (table, list(columns)),
        fetch="all",
    )
    present = set()
    for row in rows or ():
        if isinstance(row, dict):
            present.add(str(row.get("column_name")))
        else:
            present.add(str(row[0]))
    return set(columns) <= present


def _is_lock_timeout(exc: BaseException) -> bool:
    return (
        getattr(exc, "sqlstate", None) == "55P03"
        or type(exc).__name__ == "LockNotAvailable"
    )


def _ensure_columns(table: str, columns: Sequence[str], ddl: str) -> None:
    """Add the columns to a database that predates them, without ever
    holding the site hostage to a lock.

    The columns are looked up first; a database that has them is left
    alone, so the usual start costs one read and asks for no lock at all.
    Only a database that lacks them gets the statement, under a lock
    timeout, and a table too busy to be altered just now is reported as
    such rather than waited on behind whoever holds it.
    """
    if _columns_present(table, columns):
        return
    try:
        with connection() as handle:
            with handle.cursor() as cursor:
                cursor.execute(f"set local lock_timeout = '{int(DDL_LOCK_TIMEOUT_MS)}ms'")
                cursor.execute(ddl)
    except DatabaseError:
        raise
    except Exception as exc:
        if _is_lock_timeout(exc):
            raise DatabaseError(
                f"The table {table} is busy and could not be altered within "
                f"{DDL_LOCK_TIMEOUT_MS / 1000:g} s; the columns "
                f"{', '.join(columns)} were not added. Try again when the "
                "workers are quiet, or run mdcs/cloud/schema.sql once."
            ) from exc
        raise


def ensure_correction_columns() -> None:
    """Add the page-correction columns to a database that predates them.

    One statement, a no-op where the columns already exist. It is the
    narrow form of :func:`apply_schema`: the whole file also revokes
    privileges and switches on row-level security, which a web process has
    no business re-asserting on every start, whereas three nullable columns
    it is about to read are exactly its business.
    """
    _ensure_columns(
        "mdcs_pages", ("correction", "corrected_text", "corrected_at"), PAGE_CORRECTION_DDL
    )


def ensure_title_columns() -> None:
    """Add the detected-title column to a database that predates it."""
    _ensure_columns("mdcs_books", ("detected_title",), BOOK_TITLE_DDL)


def ensure_fidelity_columns() -> None:
    """Add the page-fidelity columns to a database that predates them."""
    _ensure_columns("mdcs_pages", ("fidelity", "fidelity_at"), PAGE_FIDELITY_DDL)


def ensure_prepared_columns() -> None:
    """Add the prepared-files column to a database that predates it."""
    _ensure_columns("mdcs_books", ("prepared",), BOOK_PREPARED_DDL)


def content_stamp_from(parts: Iterable[Any]) -> str:
    """Reduce what a book's finished files depend on to one short string.

    The pieces are whatever the caller measured — counts and moments — and
    the result changes whenever any of them does. It is a digest rather
    than the pieces joined, because it names a folder in the bucket
    (``books/<id>/prepared/<stamp>/``) and a folder name made of five
    timestamps is long and full of characters a key should not carry.
    Shared with the test fake so both compute the stamp the same way.
    """
    import hashlib

    from mdcs.complete_book_export import FINISHED_BOOK_VERSION

    # The files also depend on how the book is set: a change to the
    # exporter (the page furniture, the index lines, 2026-10-21) must
    # give every book a new stamp, or the page would go on serving the
    # copy built before it until the book itself changed.
    text = "|".join("" if part is None else str(part) for part in parts)
    text += f"|{FINISHED_BOOK_VERSION}"
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def book_content_stamp(book_id: str) -> str:
    """A string that changes whenever the book-ready files would differ.

    One query over the book's row and its pages (EL-158). The files are
    built from the pages' readings and corrections and carry the book's
    title, so the stamp takes the moment the last page was read, the moment
    the last correction was saved or set aside, the pages' latest change,
    the book row's own ``updated_at`` (which a rename moves), and how many
    pages there are in each state. A correction does *not* move the book's
    ``updated_at`` (EL-123's history), which is why the pages are measured
    directly rather than through the row.

    What must *not* be in here is anything the preparation itself writes:
    the page scores set ``fidelity_at`` only, and the prepared record is
    written without touching ``updated_at``, or every build would change
    the stamp it was built for and the files would be stale for ever.
    """
    row = _execute(
        """
        select mdcs_books.updated_at as book_updated,
               count(mdcs_pages.page_number) as total,
               count(mdcs_pages.page_number)
                   filter (where mdcs_pages.status = 'done') as done,
               count(mdcs_pages.page_number)
                   filter (where mdcs_pages.status = 'failed') as failed,
               max(mdcs_pages.completed_at) as last_completed,
               max(mdcs_pages.corrected_at) as last_corrected,
               max(mdcs_pages.updated_at) as last_changed
          from mdcs_books
          left join mdcs_pages on mdcs_pages.book_id = mdcs_books.id
         where mdcs_books.id = %s
         group by mdcs_books.id, mdcs_books.updated_at
        """,
        (book_id,),
        fetch="one",
    )
    if not row:
        raise DatabaseError(f"Book {book_id} is not in the database.")
    return content_stamp_from(
        row.get(name)
        for name in (
            "book_updated",
            "total",
            "done",
            "failed",
            "last_completed",
            "last_corrected",
            "last_changed",
        )
    )


def set_prepared(book_id: str, record: dict | None) -> None:
    """Record what is prepared for a book, or clear it.

    Deliberately leaves ``updated_at`` alone: the record describes the
    book's files, it is not a change to the book, and moving the row's
    clock here would change the content stamp the record was just written
    for (see :func:`book_content_stamp`).
    """
    _execute(
        """
        update mdcs_books
           set prepared = %s::jsonb
         where id = %s
        """,
        (json.dumps(record) if record is not None else None, book_id),
        must_change=f"Book {book_id}",
    )


def prepared_record(book_id: str) -> dict | None:
    """What was last recorded as prepared for a book, or ``None``."""
    row = _execute(
        "select prepared from mdcs_books where id = %s",
        (book_id,),
        fetch="one",
    )
    payload = (row or {}).get("prepared")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            return None
    return dict(payload) if isinstance(payload, dict) else None


def save_page_fidelity(book_id: str, page_number: int, payload: dict) -> None:
    """Keep one page's comparison with its photograph."""
    _execute(
        """
        update mdcs_pages
           set fidelity = %s::jsonb,
               fidelity_at = now()
         where book_id = %s and page_number = %s
        """,
        (json.dumps(payload), book_id, int(page_number)),
    )


def page_fidelity(book_id: str) -> dict[int, dict]:
    """Every checked page of a book: page number → its comparison."""
    rows = _execute(
        """
        select page_number, fidelity
          from mdcs_pages
         where book_id = %s and fidelity is not null
         order by page_number
        """,
        (book_id,),
        fetch="all",
    )
    result: dict[int, dict] = {}
    for row in rows:
        payload = row.get("fidelity")
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except ValueError:
                continue
        if isinstance(payload, dict):
            result[int(row["page_number"])] = payload
    return result


def set_book_title(book_id: str, title: str) -> None:
    """Rename a book — to the name its title page gives it, or one typed."""
    clean = title.strip() or UNTITLED_CLOUD_BOOK
    _execute(
        """
        update mdcs_books
           set title = %s, updated_at = now()
         where id = %s
        """,
        (clean, book_id),
        must_change=f"Book {book_id}",
    )


def set_detected_title(book_id: str, title: str) -> None:
    """Record what the book's own title page says it is called.

    Kept apart from ``title`` so a name the owner typed is never written
    over without them asking; the page offers the detected name beside it.
    """
    _execute(
        """
        update mdcs_books
           set detected_title = %s, updated_at = now()
         where id = %s
        """,
        (title.strip(), book_id),
        must_change=f"Book {book_id}",
    )


def detected_title(book_id: str) -> str | None:
    """The name read off the title page, or ``None`` if never looked for.

    ``None`` and ``""`` differ: an empty string says the pages were read
    and gave no title, so the page need not try again on every poll.
    """
    row = _execute(
        "select detected_title from mdcs_books where id = %s",
        (book_id,),
        fetch="one",
    )
    if not row:
        return None
    value = row["detected_title"] if isinstance(row, dict) else row[0]
    return None if value is None else str(value)


# --- Signed-in sessions -----------------------------------------------------


def ensure_session_table() -> None:
    """Create the session table where it is missing, and never leave it open.

    Creating and closing happen in one transaction, so there is no moment at
    which the table exists and the public API can read it. If it cannot be
    closed this raises, and ``mdcs.auth_sessions`` then keeps no session at
    all: being asked to sign in again is the cheaper failure.
    """
    row = _execute(SESSION_CLOSED_SQL, fetch="one")
    if row and (row.get("closed") if isinstance(row, dict) else row[0]):
        return
    with connection() as handle:
        with handle.cursor() as cursor:
            cursor.execute(f"set local lock_timeout = '{int(DDL_LOCK_TIMEOUT_MS)}ms'")
            cursor.execute(SESSION_TABLE_DDL)
            cursor.execute(SESSION_INDEX_DDL)
            cursor.execute(SESSION_LOCK_DDL)


def remember_session(
    token_hash: str,
    *,
    user_id: str | None,
    email: str | None,
    access_token: str,
    refresh_token: str,
    token_expires: int | None,
    lifetime_seconds: int,
) -> None:
    """Write, or refresh in place, the session behind one browser cookie.

    Written in place rather than as a new row per token refresh: Supabase
    hands out a new access token every hour, and minting a cookie each time
    would both churn this table and ask the browser to swallow a new value
    on a page it may be in the middle of using.
    """
    _execute(
        """
        insert into mdcs_sessions (
            token_hash, user_id, email, access_token, refresh_token,
            token_expires, ends_at
        )
        values (%s, %s, %s, %s, %s, %s, now() + %s * interval '1 second')
        on conflict (token_hash) do update set
            user_id       = excluded.user_id,
            email         = excluded.email,
            access_token  = excluded.access_token,
            refresh_token = excluded.refresh_token,
            token_expires = excluded.token_expires,
            last_seen_at  = now(),
            ends_at       = excluded.ends_at
        """,
        (
            token_hash,
            user_id,
            email,
            access_token,
            refresh_token,
            token_expires,
            int(lifetime_seconds),
        ),
    )


def load_session(
    token_hash: str, *, lifetime_seconds: int, max_age_seconds: int | None = None
) -> dict[str, Any] | None:
    """The live session behind a cookie, with its life extended by the visit.

    The read and the extension are one statement so a session cannot be
    read as live and then expire between two round trips, and so an ordinary
    page load costs one query rather than two. An expired row returns
    nothing and is left for the sweep: deleting from a read is how a slow
    reader loses a session that was still valid when it started.

    ``lifetime_seconds`` is the idle window: ``ends_at`` is pushed that far
    past this visit. ``max_age_seconds`` is the absolute limit, counted from
    ``created_at``, which a refresh never moves: past it the row reads as
    nothing however recently it was used.
    """
    rows = _execute(
        """
        update mdcs_sessions
           set last_seen_at = now(),
               ends_at      = now() + %s * interval '1 second'
         where token_hash = %s
           and ends_at > now()
           and (%s::bigint is null
                or created_at > now() - %s * interval '1 second')
        returning user_id, email, access_token, refresh_token, token_expires,
                  created_at
        """,
        (
            int(lifetime_seconds),
            token_hash,
            None if max_age_seconds is None else int(max_age_seconds),
            0 if max_age_seconds is None else int(max_age_seconds),
        ),
        fetch="all",
    ) or []
    return dict(rows[0]) if rows else None


def forget_session(token_hash: str) -> None:
    """End one session now, everywhere it could have been used."""

    _execute("delete from mdcs_sessions where token_hash = %s", (token_hash,))


def forget_expired_sessions() -> int:
    """Drop every session whose life has run out. Returns how many went."""

    rows = _execute(
        "delete from mdcs_sessions where ends_at <= now() returning token_hash",
        fetch="all",
    ) or []
    return len(rows)


# --- Books ------------------------------------------------------------------


def create_book(
    *,
    title: str,
    product: str = "ebook",
    owner_id: str | None = None,
    upload_batch: str = "",
    language: str = "auto",
) -> str:
    """Record the parent book and return its id.

    The record is written *before* the upload, not after it. That is what
    makes an abandoned upload visible: the book sits at
    ``awaiting_upload`` with no pages, which is a state somebody can be
    shown and can clear, rather than nothing at all.
    """
    row = _execute(
        """
        insert into mdcs_books
            (owner_id, product, title, upload_batch, language, status)
        values (%s, %s, %s, %s, %s, 'awaiting_upload')
        returning id
        """,
        (owner_id, product, title.strip() or UNTITLED_CLOUD_BOOK, upload_batch, language),
        fetch="one",
    )
    if not row:
        raise DatabaseError("The book record could not be created.")
    return str(row["id"] if isinstance(row, dict) else row[0])


def set_book_sources(
    book_id: str, sources: Sequence[dict[str, Any]]
) -> None:
    """Record what actually landed in the bucket for this book."""
    _execute(
        """
        update mdcs_books
           set sources = %s::jsonb, updated_at = now()
         where id = %s
        """,
        (json.dumps(list(sources)), book_id),
        must_change=f"Book {book_id}",
    )


def set_book_status(
    book_id: str,
    status: str,
    *,
    total_pages: int | None = None,
    error: str | None = None,
) -> None:
    """Move a book to a new state, optionally recording its page count."""
    if status not in BOOK_STATUSES:
        raise ValueError(f"Unknown book status: {status}")
    _execute(
        """
        update mdcs_books
           set status = %s,
               total_pages = coalesce(%s, total_pages),
               error = %s,
               updated_at = now()
         where id = %s
        """,
        (status, total_pages, error, book_id),
        must_change=f"Book {book_id}",
    )


def claim_book_status(
    book_id: str,
    *,
    expected: str,
    new: str,
    total_pages: int | None = None,
    error: str | None = None,
) -> bool:
    """Move a book on **only if** it is still where the caller last saw it.

    This is the difference between a status change and a claim, and the
    difference costs money. :func:`set_book_status` writes unconditionally,
    so two pollers that both read ``ready`` a millisecond apart both believe
    they are the one starting the reading, and both fan seven hundred pages
    out to the workers. Every page is then read twice, paid for twice, and
    the second reading overwrites the first with an identical row — so
    nothing in the database ever shows that it happened.

    The ``where`` clause is the lock. Postgres serialises the two updates on
    the row, the first changes ``status`` out from under the second, and the
    second matches nothing and returns ``False``. The loser does not spawn.

    Returns ``True`` when this caller made the transition, ``False`` when
    somebody else already had.
    """
    if new not in BOOK_STATUSES:
        raise ValueError(f"Unknown book status: {new}")
    if expected not in BOOK_STATUSES:
        raise ValueError(f"Unknown book status: {expected}")
    changed = _execute(
        """
        update mdcs_books
           set status = %s,
               total_pages = coalesce(%s, total_pages),
               error = %s,
               updated_at = now()
         where id = %s and status = %s
        """,
        (new, total_pages, error, book_id, expected),
        fetch="rowcount",
    )
    return bool(changed)


def claim_stalled_book(
    book_id: str,
    *,
    expected: str,
    new: str,
    older_than_seconds: float,
) -> bool:
    """Claim a book whose task appears to have died, and only then.

    Both halves of the condition are evaluated by Postgres on one row, which
    is what makes this safe to call from a sweeper, a browser poll, and a
    command at the same moment. The age is measured against the database's
    own clock rather than the caller's: a container whose clock is a minute
    fast would otherwise declare every book stalled.

    ``expected`` and ``new`` are usually the same status. Restarting a lost
    inspection does not move the book anywhere — it moves the *work* — and
    the update's only other effect, refreshing ``updated_at``, is precisely
    what stops the next caller a second later from restarting it again.
    """
    if new not in BOOK_STATUSES or expected not in BOOK_STATUSES:
        raise ValueError(f"Unknown book status: {expected} -> {new}")
    changed = _execute(
        """
        update mdcs_books
           set status = %s, updated_at = now()
         where id = %s
           and status = %s
           and updated_at < now() - make_interval(secs => %s)
        """,
        (new, book_id, expected, float(older_than_seconds)),
        fetch="rowcount",
    )
    return bool(changed)


def touch_book(book_id: str) -> None:
    """Mark a book as looked at, without changing where it has got to.

    The age of ``updated_at`` is what the recovery paths read to decide that
    a task has died. A retry that did not also refresh it would be started
    again by the very next caller, and then by the one after that.
    """
    _execute(
        "update mdcs_books set updated_at = now() where id = %s",
        (book_id,),
    )


def books_in_flight(*, limit: int = 200) -> list[dict[str, Any]]:
    """Every book that is part-way through, oldest attention first.

    This is what a sweeper walks. A book reaches a terminal state on its
    own only while somebody has its page open, so without a caller for this
    the pipeline's clock is a browser tab — and the upload panel tells the
    person they may close it.

    Terminal books are excluded deliberately: a finished book is swept only
    by the person opening it, because the sweep for late arrivals costs a
    listing of the whole prefix and a finished book is the common case.
    """
    return _execute(
        """
        select id, owner_id, product, title, upload_batch, total_pages,
               status, error, language, created_at, updated_at
          from mdcs_books
         where status in ('awaiting_upload', 'inspecting', 'ready', 'reading')
         order by updated_at asc
         limit %s
        """,
        (max(1, int(limit)),),
        fetch="all",
    ) or []


def last_page_activity(book_id: str) -> datetime | None:
    """When any page of this book last changed, or ``None`` if none has.

    A book at ``reading`` whose pages have all stopped moving is a book
    whose fan-out was lost — the spawn never landed, or the containers were
    taken away. Nothing else can tell that apart from a book that is simply
    slow, because both look like "not finished yet" in every count the
    pipeline keeps.
    """
    row = _execute(
        """
        select max(updated_at) as latest
          from mdcs_pages
         where book_id = %s
        """,
        (book_id,),
        fetch="one",
    )
    if not row:
        return None
    latest = row["latest"] if isinstance(row, dict) else row[0]
    return latest if isinstance(latest, datetime) else None


def get_book(book_id: str) -> dict[str, Any] | None:
    """One book record, or ``None`` when the id is unknown."""
    return _execute(
        """
        select id, owner_id, product, title, upload_batch, sources,
               total_pages, status, error, language, created_at, updated_at
          from mdcs_books
         where id = %s
        """,
        (book_id,),
        fetch="one",
    )


def list_books(
    *, owner_id: str | None = None, product: str | None = None, limit: int = 50
) -> list[dict[str, Any]]:
    """Recent books, newest first, optionally for one account or product.

    ``owner_id`` of ``None`` deliberately means "every book", not "books
    with no owner": a local run has no accounts and must still see its work.
    Filtering to one account is the caller's decision, made where the
    signed-in identity is known.
    """
    clauses = []
    parameters: list[Any] = []
    if owner_id is not None:
        clauses.append("owner_id = %s")
        parameters.append(owner_id)
    if product is not None:
        clauses.append("product = %s")
        parameters.append(product)
    where = f"where {' and '.join(clauses)}" if clauses else ""
    parameters.append(max(1, int(limit)))
    return _execute(
        f"""
        select id, owner_id, product, title, upload_batch, total_pages,
               status, error, language, created_at, updated_at
          from mdcs_books
          {where}
         order by created_at desc
         limit %s
        """,
        parameters,
        fetch="all",
    ) or []


def delete_book(book_id: str) -> None:
    """Remove a book and, by cascade, its page rows."""
    _execute("delete from mdcs_books where id = %s", (book_id,))


# --- Page stubs -------------------------------------------------------------


def create_page_stubs(book_id: str, stubs: Iterable[PageStub]) -> int:
    """Write one pending task row per page, and return how many.

    ``on conflict do nothing`` makes re-running the inspection task
    harmless: a task that was killed after writing four hundred of a
    thousand stubs can simply be run again, and the four hundred already
    written keep whatever a worker has since done to them.
    """
    rows = [
        (
            book_id,
            int(stub.page_number),
            stub.source_key,
            int(stub.source_index),
            stub.source_name or "",
        )
        for stub in stubs
    ]
    if not rows:
        return 0
    with connection() as handle:
        with handle.cursor() as cursor:
            cursor.executemany(
                """
                insert into mdcs_pages
                    (book_id, page_number, source_key, source_index,
                     source_name, status)
                values (%s, %s, %s, %s, %s, 'pending')
                on conflict (book_id, page_number) do nothing
                """,
                rows,
            )
    return len(rows)


def planned_source_keys(book_id: str) -> dict[str, int]:
    """Every uploaded object this book already has pages for.

    Maps the source key to the highest page number planned from it, so the
    inspection task can both skip what is done and know where to continue
    numbering. One grouped query rather than fetching the rows, because on a
    seven-hundred-page book the rows carry the readings.
    """
    rows = _execute(
        """
        select source_key, max(page_number) as highest
          from mdcs_pages
         where book_id = %s
         group by source_key
        """,
        (book_id,),
        fetch="all",
    ) or []
    return {
        str(row["source_key"]): int(row["highest"] or 0) for row in rows
    }


def page_positions(book_id: str) -> list[dict[str, Any]]:
    """Every page's number and source, without its reading, in page order.

    What re-planning needs and nothing more: on a seven-hundred-page book
    the rows carry the readings, and numbering must not have to load them.
    """
    rows = _execute(
        """
        select page_number, source_key, source_index
          from mdcs_pages
         where book_id = %s
         order by page_number
        """,
        (book_id,),
        fetch="all",
    ) or []
    return [
        {
            "page_number": int(row["page_number"]),
            "source_key": str(row["source_key"]),
            "source_index": int(row["source_index"] or 0),
        }
        for row in rows
    ]


def renumber_pages(book_id: str, moves: Sequence[tuple[int, int]]) -> int:
    """Move pages to new numbers — readings, corrections and all — at once.

    A file that arrives late with a *lower* slot than pages already planned
    belongs before them, and the only way to put it there is to move them.
    Two phases inside one transaction, because ``(book_id, page_number)``
    is the primary key and a page cannot take a number another page still
    holds: every moving page is first parked at its own number negated,
    then each is set to its new number. Nothing about the page changes but
    the number, and a worker's result written by number in the meantime is
    exactly what the caller must rule out before calling this.
    """
    pairs = [(int(old), int(new)) for old, new in moves if int(old) != int(new)]
    if not pairs:
        return 0
    with connection() as handle:
        with handle.cursor() as cursor:
            cursor.executemany(
                """
                update mdcs_pages
                   set page_number = -page_number
                 where book_id = %s and page_number = %s
                """,
                [(book_id, old) for old, _ in pairs],
            )
            cursor.executemany(
                """
                update mdcs_pages
                   set page_number = %s, updated_at = now()
                 where book_id = %s and page_number = %s
                """,
                [(new, book_id, -old) for old, new in pairs],
            )
    return len(pairs)


def pending_page_jobs(book_id: str) -> list[dict[str, Any]]:
    """The pages still to be read, in page order.

    Three states qualify. ``pending`` has never been attempted. ``failed`` is
    included because a page that failed on a dead API key is exactly the page
    a re-run is for, and re-reading it cannot lose anything — a failed page
    holds no reading. ``running`` qualifies only once it is older than
    :data:`STALE_RUNNING_MINUTES`, which is how a page whose worker died
    without writing anything gets picked up again instead of holding the
    book one page short of its total forever.
    """
    return _execute(
        """
        select book_id, page_number, source_key, source_index, source_name
          from mdcs_pages
         where book_id = %s
           and (
                status in ('pending', 'failed')
                or (
                    status = 'running'
                    and started_at < now() - %s * interval '1 minute'
                )
           )
         order by page_number
        """,
        (book_id, STALE_RUNNING_MINUTES),
        fetch="all",
    ) or []


def update_page_document(book_id: str, page_number: int, document: Any) -> None:
    """Replace one page's stored reading with ``document`` (a dict or a
    JSON string), as when its line geometry is measured after the fact.
    The page's ``updated_at`` moves, so the book's content stamp moves."""
    payload = document if isinstance(document, str) else json.dumps(document, ensure_ascii=False)
    _execute(
        """
        update mdcs_pages
           set document = %s::jsonb,
               updated_at = now()
         where book_id = %s and page_number = %s
        """,
        (payload, book_id, page_number),
        must_change=f"Page {page_number} of book {book_id}",
    )


def mark_page_running(book_id: str, page_number: int) -> None:
    """Claim one page, counting the attempt.

    This is a marker for the viewer, not a lock. Modal already guarantees
    one invocation per input, and a lock taken here would have to be
    released by a container that may have been killed — leaving the page
    permanently claimed and permanently unread, which is worse than the
    duplicate work it would prevent.
    """
    _execute(
        """
        update mdcs_pages
           set status = 'running',
               attempts = attempts + 1,
               started_at = now(),
               error = null,
               updated_at = now()
         where book_id = %s and page_number = %s
        """,
        (book_id, page_number),
        must_change=f"Page {page_number} of book {book_id}",
    )


def write_page_result(
    *,
    book_id: str,
    page_number: int,
    text: str,
    document: dict[str, Any] | None = None,
    image_key: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    word_count: int | None = None,
    unclear_count: int | None = None,
) -> None:
    """Record a finished page and let the connection go.

    Called once per page by the worker that read it. The whole database
    lifetime of a Modal invocation is this statement plus the claim above.
    """
    _execute(
        """
        update mdcs_pages
           set status = 'done',
               text = %s,
               document = %s::jsonb,
               image_key = coalesce(%s, image_key),
               provider = %s,
               model = %s,
               word_count = %s,
               unclear_count = %s,
               error = null,
               completed_at = now(),
               updated_at = now()
         where book_id = %s and page_number = %s
        """,
        (
            text,
            json.dumps(document) if document is not None else None,
            image_key,
            provider,
            model,
            word_count,
            unclear_count,
            book_id,
            page_number,
        ),
        must_change=f"Page {page_number} of book {book_id}",
    )


def write_page_failure(
    *, book_id: str, page_number: int, error: str, image_key: str | None = None
) -> None:
    """Record why a page could not be read, without writing over a reading.

    The reading columns are untouched here. That is the same boundary the
    local pipeline keeps (see ``mdcs.reading``): a failure records a reason,
    never a guess, and never removes text somebody may already have read.

    A page that already holds a reading — one sent back to the reader by
    :func:`requeue_pages` whose second reading failed — goes back to
    ``done`` with the failure in ``error`` (EL-185): the book keeps the
    reading it had, and the page's caption says the re-read did not take.
    A page with no reading is ``failed``, as before.
    """
    _execute(
        """
        update mdcs_pages
           set status = case when document is not null then 'done'
                             else 'failed' end,
               error = %s,
               image_key = coalesce(%s, image_key),
               completed_at = now(),
               updated_at = now()
         where book_id = %s and page_number = %s
        """,
        (error[:2000], image_key, book_id, page_number),
        must_change=f"Page {page_number} of book {book_id}",
    )


def book_progress(book_id: str) -> BookProgress:
    """Count this book's pages by state, in one query.

    Counted in the database rather than by fetching rows and counting them
    in Python: the viewer polls this every couple of seconds, and a
    thousand-page book must not become a thousand-row transfer each time.
    """
    row = _execute(
        """
        select count(*) as total,
               count(*) filter (where status = 'pending') as pending,
               count(*) filter (where status = 'running') as running,
               count(*) filter (where status = 'done')    as done,
               count(*) filter (where status = 'failed')  as failed,
               coalesce(sum(unclear_count), 0)             as review_blocks,
               count(*) filter (
                   where status = 'done' and unclear_count > 0
               )                                           as review_pages
          from mdcs_pages
         where book_id = %s
        """,
        (book_id,),
        fetch="one",
    )
    if not row:
        return BookProgress()
    return BookProgress(
        total=int(row["total"] or 0),
        pending=int(row["pending"] or 0),
        running=int(row["running"] or 0),
        done=int(row["done"] or 0),
        failed=int(row["failed"] or 0),
        review_blocks=int(row.get("review_blocks") or 0),
        review_pages=int(row.get("review_pages") or 0),
    )


def reading_census(book_id: str) -> dict[str | None, int]:
    """How many of the book's read pages each version of the reader produced.

    Counted from the stored document's ``prompt_version`` (EL-185). ``None``
    is a reading made before the reader recorded its version — every page
    read through 2026-10-06, which the finished page sets as plain roman
    because that reader was never asked for italics, alignment or printed
    lines. One statement: the viewer may ask on every redraw.
    """
    rows = _execute(
        """
        select document->>'prompt_version' as reader,
               count(*) as total
          from mdcs_pages
         where book_id = %s and status = 'done'
         group by document->>'prompt_version'
         order by total desc
        """,
        (book_id,),
        fetch="all",
    ) or []
    return {row.get("reader"): int(row.get("total") or 0) for row in rows}


def pages_behind_reader(
    book_id: str, current: str | None = None
) -> list[int]:
    """The read pages whose reading is not the current reader's, in order.

    ``current`` defaults to ``mdcs.vlm.VLM_PROMPT_VERSION``.

    A reading with no recorded version — every page read before
    2026-10-24 — is behind unless its shape proves otherwise. The proof
    accepted is a block carrying ``alignment``: only the reader writes it
    (the geometry backfill writes ``lines`` and ``geometry`` after the fact,
    never alignment), the reader before 2026-10-01 had no such field, and
    no cloud page was read between that reader and the current one (the
    census of completion dates: 2026-09-30, then 2026-10-22). So an
    aligned, versionless reading is a current reading; one without
    alignment on any block, with text to align, is behind. A page whose
    only blocks are folios has nothing alignment or italics could change
    and is not behind. From now on every reading carries its version, so
    this rule only ever speaks for the rows that exist today.
    """
    if current is None:
        from mdcs.vlm import VLM_PROMPT_VERSION

        current = VLM_PROMPT_VERSION
    rows = _execute(
        """
        select page_number
          from mdcs_pages
         where book_id = %s
           and status = 'done'
           and coalesce(document->>'prompt_version', '') <> %s
           and not (
                document->>'prompt_version' is null
                and (
                    jsonb_path_exists(
                        document, '$.blocks[*].alignment ? (@ != null)'
                    )
                    or not jsonb_path_exists(
                        document, '$.blocks[*] ? (@.kind != "page_number")'
                    )
                )
           )
         order by page_number
        """,
        (book_id, current),
        fetch="all",
    ) or []
    return [int(row["page_number"]) for row in rows]


def requeue_pages(book_id: str, page_numbers: Sequence[int]) -> int:
    """Send read pages back to the reader without losing what they hold.

    Only ``status`` moves, to ``pending``, so :func:`pending_page_jobs`
    offers them to the next run and :func:`book_progress` counts them as
    waiting rather than read. ``text`` and ``document`` stay exactly as
    they are: the old reading is on the page until a new one is written
    over it, and a re-read that fails hands the page back to ``done`` with
    its old reading (:func:`write_page_failure`). Returns how many pages
    were sent back.
    """
    wanted = sorted({int(number) for number in page_numbers})
    if not wanted:
        return 0
    changed = _execute(
        """
        update mdcs_pages
           set status = 'pending',
               error = null,
               updated_at = now()
         where book_id = %s
           and page_number = any(%s)
           and status in ('done', 'failed')
        """,
        (book_id, wanted),
        fetch="rowcount",
    )
    return int(changed or 0)


def completed_pages(
    book_id: str, *, limit: int = 12, after_page: int = 0
) -> list[dict[str, Any]]:
    """Finished pages, most recently completed first.

    The structured document is not selected. The viewer shows the plain
    text beside the image, and shipping a full layout document for every
    page on every two-second poll would make the dashboard the most
    expensive thing in the pipeline.
    """
    return _execute(
        f"""
        select {_PAGE_SUMMARY_COLUMNS}
          from mdcs_pages
         where book_id = %s
           and status in ('done', 'failed')
           and page_number > %s
         order by completed_at desc nulls last, page_number desc
         limit %s
        """,
        (book_id, int(after_page), max(1, int(limit))),
        fetch="all",
    ) or []


def pages_by_number(
    book_id: str, numbers: Sequence[int]
) -> list[dict[str, Any]]:
    """The named pages, as the live viewer shows them, in sheet order.

    This is what the viewer under a *finished* book asks for on each turn
    of a page: the page being looked at and the one on either side of it,
    so their photographs can be fetched before they are asked for (EL-157).
    One statement for the three, because this module opens a connection
    per statement and a page turn that cost three round trips would feel
    like three. The structured document is left out for the same reason it
    is left out of :func:`completed_pages` — the viewer shows the plain
    text, and the editor fetches the document itself when it is opened.
    """
    wanted = sorted({int(number) for number in numbers})
    if not wanted:
        return []
    placeholders = ", ".join(["%s"] * len(wanted))
    return _execute(
        f"""
        select {_PAGE_SUMMARY_COLUMNS}
          from mdcs_pages
         where book_id = %s
           and page_number in ({placeholders})
         order by page_number
        """,
        [book_id, *wanted],
        fetch="all",
    ) or []


def finished_page_numbers(book_id: str) -> list[dict[str, Any]]:
    """Every finished page's number, status and unclear count, in sheet order.

    Three small columns per page and nothing else: the viewer needs this to
    walk a finished book from its first sheet while the assembler has not
    yet said what the book's own order is (EL-157). On an 1,100-page book
    it is 1,100 short rows, fetched once per version of the book and kept
    in the session, not on every poll.
    """
    return _execute(
        """
        select page_number, status, unclear_count
          from mdcs_pages
         where book_id = %s
           and status in ('done', 'failed')
         order by page_number
        """,
        (book_id,),
        fetch="all",
    ) or []


def get_page(book_id: str, page_number: int) -> dict[str, Any] | None:
    """One page including its structured document, for a detailed view.

    The correction comes too. It is the document the page editor starts
    from when there is one, and the export is built from it.
    """
    return _execute(
        f"""
        select {_PAGE_SUMMARY_COLUMNS}, document, correction
          from mdcs_pages
         where book_id = %s and page_number = %s
        """,
        (book_id, int(page_number)),
        fetch="one",
    )


def save_page_correction(
    *,
    book_id: str,
    page_number: int,
    text: str,
    document: dict[str, Any],
    unclear_count: int,
) -> None:
    """Record a person's corrected reading beside the reader's own.

    The reading columns are untouched: ``text`` and ``document`` stay what
    the worker wrote, so a correction can always be set aside again. What
    does move is ``unclear_count``, which the progress query sums into the
    review warning — it now counts what is *still* unclear after the
    correction, or the warning would go on naming gaps that have been
    filled. Only a page that was read can be corrected; a failed page has
    nothing to correct and is offered for reading again instead.
    """
    _execute(
        """
        update mdcs_pages
           set correction = %s::jsonb,
               corrected_text = %s,
               corrected_at = now(),
               unclear_count = %s,
               updated_at = now()
         where book_id = %s and page_number = %s and status = 'done'
        """,
        (
            json.dumps(document),
            text,
            int(unclear_count),
            book_id,
            int(page_number),
        ),
        must_change=f"Page {page_number} of book {book_id}",
    )


def clear_page_correction(
    *, book_id: str, page_number: int, unclear_count: int
) -> None:
    """Set a person's correction aside, leaving the reader's text in place.

    ``unclear_count`` goes back to what the reader's own document says, so
    the review warning counts the reader's gaps again.
    """
    _execute(
        """
        update mdcs_pages
           set correction = null,
               corrected_text = null,
               corrected_at = null,
               unclear_count = %s,
               updated_at = now()
         where book_id = %s and page_number = %s
        """,
        (int(unclear_count), book_id, int(page_number)),
        must_change=f"Page {page_number} of book {book_id}",
    )


def pages_in_order(
    book_id: str, *, statuses: Sequence[str] = ()
) -> list[dict[str, Any]]:
    """Every page of the book in reading order, optionally filtered.

    This is the export path: it is what an assembled e-book is built from,
    so it selects the structured document rather than only the plain text.
    """
    for status in statuses:
        if status not in PAGE_STATUSES:
            raise ValueError(f"Unknown page status: {status}")
    clause = ""
    parameters: list[Any] = [book_id]
    if statuses:
        placeholders = ", ".join(["%s"] * len(statuses))
        clause = f"and status in ({placeholders})"
        parameters.extend(statuses)
    return _execute(
        f"""
        select {_PAGE_SUMMARY_COLUMNS}, document, correction
          from mdcs_pages
         where book_id = %s {clause}
         order by page_number
        """,
        parameters,
        fetch="all",
    ) or []


def image_keys_in_use() -> set[str]:
    """Every stored page image some page of some book points at.

    The other half of finding what the bucket holds for nobody: a page image
    that is not in this set belongs to a reading that has been replaced.
    """
    rows = _execute(
        "select image_key from mdcs_pages where image_key is not null",
        fetch="all",
    ) or []
    return {str(row["image_key"]) for row in rows}


__all__ = [
    "BOOK_STATUSES",
    "CONNECT_TIMEOUT_SECONDS",
    "BookProgress",
    "DatabaseError",
    "DatabaseNotConfigured",
    "DatabaseUnreachable",
    "PAGE_STATUSES",
    "PAGE_CORRECTION_DDL",
    "BOOK_PREPARED_DDL",
    "PageStub",
    "SCHEMA_PATH",
    "STALE_RUNNING_MINUTES",
    "apply_schema",
    "book_content_stamp",
    "book_progress",
    "books_in_flight",
    "claim_book_status",
    "claim_stalled_book",
    "clear_page_correction",
    "completed_pages",
    "finished_page_numbers",
    "connection",
    "create_book",
    "create_page_stubs",
    "database_configured",
    "database_url",
    "diagnose_connection_failure",
    "delete_book",
    "detected_title",
    "content_stamp_from",
    "ensure_correction_columns",
    "ensure_prepared_columns",
    "ensure_session_table",
    "ensure_title_columns",
    "set_book_title",
    "set_detected_title",
    "forget_expired_sessions",
    "forget_session",
    "load_session",
    "remember_session",
    "get_book",
    "get_page",
    "image_keys_in_use",
    "last_page_activity",
    "list_books",
    "mark_page_running",
    "pages_by_number",
    "pages_in_order",
    "planned_source_keys",
    "pending_page_jobs",
    "prepared_record",
    "pages_behind_reader",
    "reading_census",
    "requeue_pages",
    "set_prepared",
    "save_page_correction",
    "set_book_sources",
    "set_book_status",
    "touch_book",
    "UNTITLED_CLOUD_BOOK",
    "write_page_failure",
    "write_page_result",
]
