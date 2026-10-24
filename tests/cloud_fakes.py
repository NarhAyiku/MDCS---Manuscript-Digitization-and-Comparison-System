"""In-memory stand-ins for the cloud pipeline's two external services.

The pipeline's whole job is to move work between a bucket and a database,
so testing it against mocks that only record calls would test almost
nothing. These two fakes behave instead: the store really holds bytes and
lists them by prefix, and the database really keeps rows and answers
queries about them. A test can therefore assert on the *state* the pipeline
left behind — which page numbers exist, what a failed page kept — rather
than on the calls it happened to make on the way there.

They are deliberately not complete implementations. Each supports exactly
the operations ``mdcs.cloud`` performs, and anything else is missing on
purpose so that a new call site has to be considered here too.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

from mdcs.cloud import db as real_db
from mdcs.cloud import objects as real_objects


class FakeObjectStore:
    """A bucket that holds bytes in a dictionary."""

    def __init__(self) -> None:
        self.contents: dict[str, bytes] = {}
        self.modified: dict[str, datetime] = {}
        self.downloads: list[str] = []
        self.deleted_prefixes: list[str] = []

    # -- the parts the pipeline uses -------------------------------------

    def put(self, key: str, data: bytes, *, age_seconds: float = 300.0) -> None:
        """Place an object as though a browser had uploaded it."""
        self.contents[key] = data
        self.modified[key] = datetime.now(timezone.utc) - timedelta(
            seconds=age_seconds
        )

    def list_objects(self, prefix: str, **_: Any) -> list[real_objects.StoredObject]:
        return sorted(
            (
                real_objects.StoredObject(
                    key=key,
                    size=len(value),
                    last_modified=self.modified[key].isoformat(),
                )
                for key, value in self.contents.items()
                if key.startswith(prefix)
            ),
            key=lambda item: item.key,
        )

    def download_to(self, key: str, destination: Path | str, **_: Any) -> Path:
        if key not in self.contents:
            raise real_objects.ObjectStoreError(f"{key} is not in the bucket.")
        self.downloads.append(key)
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.contents[key])
        return target

    def put_bytes(self, key: str, data: bytes, **_: Any) -> str:
        self.put(key, data, age_seconds=0.0)
        return key

    def presigned_upload(
        self, key: str, *, content_type: str = "application/octet-stream", **_: Any
    ) -> real_objects.PresignedUpload:
        # Shaped like a real pre-signed URL, with a signature that varies
        # per key, because ``compact_upload_pool`` exists to factor exactly
        # this shape. A fake that returned a bare path would send every test
        # down the uncompacted fallback and leave the encoding the browser
        # actually receives untested.
        signature = hashlib.sha256(key.encode("utf-8")).hexdigest()
        query = (
            "X-Amz-Algorithm=AWS4-HMAC-SHA256"
            "&X-Amz-Credential=fake%2F20260830%2Fauto%2Fs3%2Faws4_request"
            "&X-Amz-Date=20260830T000000Z"
            "&X-Amz-Expires=3600"
            "&X-Amz-SignedHeaders=content-type%3Bhost"
            f"&X-Amz-Signature={signature}"
        )
        return real_objects.PresignedUpload(
            key=key,
            url=f"https://storage.invalid/bucket/{key}?{query}",
            method="PUT",
            headers={"Content-Type": content_type},
            expires_at="2026-01-01T00:00:00+00:00",
        )

    def presigned_download(self, key: str, **_: Any) -> str:
        return f"https://storage.invalid/{key}?signed"

    def object_store_configured(self) -> bool:
        return True

    def get_bytes(self, key: str, max_bytes: int = 64 * 1024, **_: Any) -> bytes | None:
        # The real door stops at 64 KiB (objects.get_bytes); the fake used to
        # hand back the whole object, which is how a truncating caller passed
        # every test and shipped (EL-159). Now the fake truncates too.
        data = self.contents.get(key)
        return None if data is None else data[:max_bytes]

    def get_whole(self, key: str, max_bytes: int = 256 * 1024 * 1024, **_: Any) -> bytes | None:
        data = self.contents.get(key)
        if data is not None and len(data) > max_bytes:
            raise real_objects.ObjectStoreError(f"{key} is larger than {max_bytes:,} bytes.")
        return data

    def delete_objects(self, keys: Iterable[str], **_: Any) -> int:
        requested = [key for key in keys if key]
        for key in requested:
            self.contents.pop(key, None)
            self.modified.pop(key, None)
        return len(requested)

    def delete_prefix(self, prefix: str, **_: Any) -> int:
        # The real one refuses a prefix that is not a directory, and the
        # fake must too: the guard is the difference between deleting one
        # book and deleting the bucket.
        if not prefix or not prefix.endswith("/"):
            raise real_objects.ObjectStoreError(
                f"Refusing to delete under {prefix!r}"
            )
        doomed = [key for key in self.contents if key.startswith(prefix)]
        self.deleted_prefixes.append(prefix)
        return self.delete_objects(doomed)

    # Key construction is real: it is the part that must not drift.
    compact_upload_pool = staticmethod(real_objects.compact_upload_pool)
    source_key = staticmethod(real_objects.source_key)
    source_prefix = staticmethod(real_objects.source_prefix)
    book_prefix = staticmethod(real_objects.book_prefix)
    control_prefix = staticmethod(real_objects.control_prefix)
    prepared_prefix = staticmethod(real_objects.prepared_prefix)
    prepared_key = staticmethod(real_objects.prepared_key)
    upload_marker_key = staticmethod(real_objects.upload_marker_key)
    slot_of = staticmethod(real_objects.slot_of)
    page_image_key = staticmethod(real_objects.page_image_key)
    safe_segment = staticmethod(real_objects.safe_segment)
    ObjectStoreError = real_objects.ObjectStoreError


class FakeDatabase:
    """The books and pages tables, as dictionaries."""

    def __init__(self) -> None:
        self.books: dict[str, dict[str, Any]] = {}
        self.pages: dict[tuple[str, int], dict[str, Any]] = {}
        self._next = 0
        self.schema_checks = 0
        #: What the live viewer asked for, so a test can say what one poll
        #: or one page turn cost: ``(book_id, limit, after_page)`` per call
        #: of ``completed_pages``, and the sheet numbers per call of
        #: ``pages_by_number``.
        self.recent_page_queries: list[tuple[str, int, int]] = []
        self.page_lookups: list[list[int]] = []

    def ensure_correction_columns(self) -> None:
        self.schema_checks += 1

    def ensure_title_columns(self) -> None:
        self.title_checks = getattr(self, "title_checks", 0) + 1

    def ensure_fidelity_columns(self) -> None:
        self.fidelity_checks = getattr(self, "fidelity_checks", 0) + 1

    def ensure_prepared_columns(self) -> None:
        self.prepared_checks = getattr(self, "prepared_checks", 0) + 1

    def book_content_stamp(self, book_id: str) -> str:
        # The same pieces the real query measures, through the same digest,
        # so a stamp here moves for the same reasons it moves in Postgres.
        book = self.books.get(book_id)
        if book is None:
            raise real_db.DatabaseError(f"Book {book_id} is not in the database.")
        rows = [page for key, page in self.pages.items() if key[0] == book_id]

        def latest(column: str):
            moments = [page.get(column) for page in rows if page.get(column)]
            return max(str(m) for m in moments) if moments else None

        return real_db.content_stamp_from(
            (
                book.get("updated_at"),
                len(rows),
                sum(page["status"] == "done" for page in rows),
                sum(page["status"] == "failed" for page in rows),
                latest("completed_at"),
                latest("corrected_at"),
                latest("updated_at"),
            )
        )

    def set_prepared(self, book_id: str, record: dict | None) -> None:
        book = self.books.get(book_id)
        if book is None:
            raise real_db.DatabaseError(f"Nothing was written. Book {book_id} is not in the database.")
        # The real statement leaves updated_at alone on purpose: see
        # db.set_prepared. The fake must too, or the stamp would move.
        book["prepared"] = dict(record) if record is not None else None

    def prepared_record(self, book_id: str) -> dict | None:
        record = (self.books.get(book_id) or {}).get("prepared")
        return dict(record) if isinstance(record, dict) else None

    def save_page_fidelity(self, book_id: str, page_number: int, payload: dict) -> None:
        page = self.pages.get((book_id, int(page_number)))
        if page is None:
            return
        page["fidelity"] = dict(payload)
        page["fidelity_at"] = datetime.now(timezone.utc)

    def page_fidelity(self, book_id: str) -> dict[int, dict]:
        return {
            number: dict(page["fidelity"])
            for (book, number), page in sorted(self.pages.items())
            if book == book_id and page.get("fidelity")
        }

    def set_book_title(self, book_id: str, title: str) -> None:
        self.books[book_id]["title"] = title.strip() or "Untitled book"
        self.books[book_id]["updated_at"] = datetime.now(timezone.utc)

    def set_detected_title(self, book_id: str, title: str) -> None:
        self.books[book_id]["detected_title"] = title.strip()

    def detected_title(self, book_id: str) -> str | None:
        return self.books[book_id].get("detected_title")

    # -- books -----------------------------------------------------------

    def create_book(
        self,
        *,
        title: str,
        product: str = "ebook",
        owner_id: str | None = None,
        upload_batch: str = "",
        language: str = "auto",
    ) -> str:
        self._next += 1
        book_id = f"book-{self._next}"
        self.books[book_id] = {
            "id": book_id,
            "owner_id": owner_id,
            "product": product,
            "title": title.strip() or "Untitled book",
            "upload_batch": upload_batch,
            "sources": [],
            "total_pages": None,
            "status": "awaiting_upload",
            "error": None,
            "language": language,
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        }
        return book_id

    def get_book(self, book_id: str) -> dict[str, Any] | None:
        book = self.books.get(book_id)
        return dict(book) if book else None

    def list_books(self, *, owner_id=None, product=None, limit=50):
        rows = [
            dict(book)
            for book in self.books.values()
            if (owner_id is None or book["owner_id"] == owner_id)
            and (product is None or book["product"] == product)
        ]
        return rows[:limit]

    def set_book_sources(self, book_id: str, sources: Sequence[dict]) -> None:
        self.books[book_id]["sources"] = list(sources)
        self.books[book_id]["updated_at"] = datetime.now(timezone.utc)

    def set_book_status(
        self,
        book_id: str,
        status: str,
        *,
        total_pages: int | None = None,
        error: str | None = None,
    ) -> None:
        if status not in real_db.BOOK_STATUSES:
            raise ValueError(f"Unknown book status: {status}")
        book = self.books[book_id]
        book["status"] = status
        book["error"] = error
        # The real column is `updated_at timestamptz not null default now()`
        # and the stage machine reads it to spot a task that died, so the
        # fake has to move it for the same reasons the table does.
        book["updated_at"] = datetime.now(timezone.utc)
        if total_pages is not None:
            book["total_pages"] = total_pages

    def claim_book_status(
        self,
        book_id: str,
        *,
        expected: str,
        new: str,
        total_pages: int | None = None,
        error: str | None = None,
    ) -> bool:
        """The conditional transition, with the condition actually checked.

        The real one is a single ``update ... where status = %s``, which
        Postgres serialises on the row. A fake that ignored ``expected``
        would let every test pass while the thing the claim exists to
        prevent — two callers both believing they started the reading —
        went on happening in production.
        """
        if new not in real_db.BOOK_STATUSES or expected not in real_db.BOOK_STATUSES:
            raise ValueError(f"Unknown book status: {expected} -> {new}")
        book = self.books.get(book_id)
        if book is None or str(book.get("status") or "") != expected:
            return False
        self.set_book_status(
            book_id, new, total_pages=total_pages, error=error
        )
        return True

    def claim_stalled_book(
        self,
        book_id: str,
        *,
        expected: str,
        new: str,
        older_than_seconds: float,
    ) -> bool:
        if new not in real_db.BOOK_STATUSES or expected not in real_db.BOOK_STATUSES:
            raise ValueError(f"Unknown book status: {expected} -> {new}")
        book = self.books.get(book_id)
        if book is None or str(book.get("status") or "") != expected:
            return False
        updated = book.get("updated_at")
        if not isinstance(updated, datetime):
            return False
        age = (datetime.now(timezone.utc) - updated).total_seconds()
        if age < float(older_than_seconds):
            return False
        book["status"] = new
        book["updated_at"] = datetime.now(timezone.utc)
        return True

    def touch_book(self, book_id: str) -> None:
        book = self.books.get(book_id)
        if book is not None:
            book["updated_at"] = datetime.now(timezone.utc)

    def books_in_flight(self, *, limit: int = 200) -> list[dict[str, Any]]:
        live = [
            dict(book)
            for book in self.books.values()
            if str(book.get("status") or "")
            in {"awaiting_upload", "inspecting", "ready", "reading"}
        ]
        live.sort(
            key=lambda book: book.get("updated_at") or datetime.min.replace(
                tzinfo=timezone.utc
            )
        )
        return live[: max(1, int(limit))]

    def last_page_activity(self, book_id: str) -> datetime | None:
        moments = [
            page["updated_at"]
            for key, page in self.pages.items()
            if key[0] == book_id and isinstance(page.get("updated_at"), datetime)
        ]
        return max(moments) if moments else None

    def delete_book(self, book_id: str) -> None:
        self.books.pop(book_id, None)
        for key in [key for key in self.pages if key[0] == book_id]:
            self.pages.pop(key)

    # -- pages -----------------------------------------------------------

    def create_page_stubs(self, book_id: str, stubs: Iterable) -> int:
        written = 0
        for stub in stubs:
            key = (book_id, int(stub.page_number))
            written += 1
            if key in self.pages:
                # The real table's "on conflict do nothing": a re-run must
                # not reset a page a worker has already finished.
                continue
            self.pages[key] = {
                "book_id": book_id,
                "page_number": int(stub.page_number),
                "source_key": stub.source_key,
                "source_index": int(stub.source_index),
                "source_name": stub.source_name,
                "status": "pending",
                "image_key": None,
                "text": None,
                "document": None,
                "correction": None,
                "corrected_text": None,
                "corrected_at": None,
                "provider": None,
                "model": None,
                "word_count": None,
                "unclear_count": None,
                "attempts": 0,
                "error": None,
                "started_at": None,
                "completed_at": None,
                # The real column is `not null default now()`, and the
                # stalled-fan-out check reads the newest of these to decide
                # that every worker has gone. A fake without it would make
                # that check untestable and, worse, make it look tested.
                "updated_at": datetime.now(timezone.utc),
            }
        return written

    def planned_source_keys(self, book_id: str) -> dict[str, int]:
        highest: dict[str, int] = {}
        for key, page in self.pages.items():
            if key[0] != book_id:
                continue
            source = str(page["source_key"])
            highest[source] = max(
                highest.get(source, 0), int(page["page_number"])
            )
        return highest

    def page_positions(self, book_id: str) -> list[dict[str, Any]]:
        return [
            {
                "page_number": int(page["page_number"]),
                "source_key": str(page["source_key"]),
                "source_index": int(page["source_index"]),
            }
            for key, page in sorted(self.pages.items())
            if key[0] == book_id
        ]

    def renumber_pages(self, book_id: str, moves) -> int:
        pairs = [(int(old), int(new)) for old, new in moves if int(old) != int(new)]
        parked = {old: self.pages.pop((book_id, old)) for old, _ in pairs}
        for old, new in pairs:
            page = parked[old]
            page["page_number"] = new
            page["updated_at"] = datetime.now(timezone.utc)
            # The real table's primary key would refuse this; so does the fake.
            assert (book_id, new) not in self.pages, f"page {new} is already taken"
            self.pages[(book_id, new)] = page
        return len(pairs)

    def pending_page_jobs(self, book_id: str) -> list[dict[str, Any]]:
        stale_before = datetime.now(timezone.utc) - timedelta(
            minutes=real_db.STALE_RUNNING_MINUTES
        )

        def outstanding(page: dict[str, Any]) -> bool:
            if page["status"] in {"pending", "failed"}:
                return True
            # A page whose worker died between claiming it and writing its
            # row is claimed for ever otherwise, and the book stops one page
            # short of its total with nothing to say why.
            started = page.get("started_at")
            return (
                page["status"] == "running"
                and isinstance(started, datetime)
                and started < stale_before
            )

        return [
            dict(page)
            for key, page in sorted(self.pages.items())
            if key[0] == book_id and outstanding(page)
        ]

    def mark_page_running(self, book_id: str, page_number: int) -> None:
        page = self.pages[(book_id, int(page_number))]
        page["status"] = "running"
        page["attempts"] += 1
        page["error"] = None
        page["started_at"] = datetime.now(timezone.utc)
        page["updated_at"] = datetime.now(timezone.utc)

    def write_page_result(
        self,
        *,
        book_id: str,
        page_number: int,
        text: str,
        document=None,
        image_key=None,
        provider=None,
        model=None,
        word_count=None,
        unclear_count=None,
    ) -> None:
        page = self.pages[(book_id, int(page_number))]
        page.update(
            {
                "status": "done",
                "text": text,
                "document": document,
                "image_key": image_key or page["image_key"],
                "provider": provider,
                "model": model,
                "word_count": word_count,
                "unclear_count": unclear_count,
                "error": None,
                "completed_at": datetime.now(timezone.utc).isoformat(),
                "updated_at": datetime.now(timezone.utc),
            }
        )

    def write_page_failure(
        self, *, book_id: str, page_number: int, error: str, image_key=None
    ) -> None:
        page = self.pages[(book_id, int(page_number))]
        page.update(
            {
                # The real statement: a page that holds a reading goes back
                # to done with the error beside it (EL-185).
                "status": "done" if page.get("document") is not None else "failed",
                "error": error[:2000],
                "image_key": image_key or page["image_key"],
                "completed_at": datetime.now(timezone.utc).isoformat(),
                "updated_at": datetime.now(timezone.utc),
            }
        )

    def save_page_correction(
        self,
        *,
        book_id: str,
        page_number: int,
        text: str,
        document: dict,
        unclear_count: int,
    ) -> None:
        page = self.pages.get((book_id, int(page_number)))
        if page is None or page["status"] != "done":
            # The real statement's `where ... and status = 'done'` matches
            # no row, and `must_change` turns that into this.
            raise real_db.DatabaseError(
                f"Nothing was written. Page {page_number} of book {book_id} "
                "is not in the database, or this connection is not "
                "permitted to see it. No page was recorded."
            )
        page.update(
            {
                "correction": document,
                "corrected_text": text,
                "corrected_at": datetime.now(timezone.utc),
                "unclear_count": int(unclear_count),
                "updated_at": datetime.now(timezone.utc),
            }
        )

    def clear_page_correction(
        self, *, book_id: str, page_number: int, unclear_count: int
    ) -> None:
        page = self.pages.get((book_id, int(page_number)))
        if page is None:
            raise real_db.DatabaseError(
                f"Nothing was written. Page {page_number} of book {book_id} "
                "is not in the database, or this connection is not "
                "permitted to see it. No page was recorded."
            )
        page.update(
            {
                "correction": None,
                "corrected_text": None,
                "corrected_at": None,
                "unclear_count": int(unclear_count),
                "updated_at": datetime.now(timezone.utc),
            }
        )

    def reading_census(self, book_id: str) -> dict[str | None, int]:
        counted: dict[str | None, int] = {}
        for key, page in self.pages.items():
            if key[0] != book_id or page["status"] != "done":
                continue
            document = page.get("document") or {}
            reader = document.get("prompt_version") if isinstance(document, dict) else None
            counted[reader] = counted.get(reader, 0) + 1
        return counted

    def pages_behind_reader(self, book_id: str, current=None) -> list[int]:
        if current is None:
            from mdcs.vlm import VLM_PROMPT_VERSION

            current = VLM_PROMPT_VERSION
        behind = []
        for key, page in sorted(self.pages.items()):
            if key[0] != book_id or page["status"] != "done":
                continue
            document = page.get("document") or {}
            reader = document.get("prompt_version") if isinstance(document, dict) else None
            if (reader or "") == current:
                continue
            blocks = document.get("blocks") or [] if isinstance(document, dict) else []
            # The real statement's shape rule for a versionless reading: a
            # block with alignment, or no block but folios, is current.
            if reader is None and (
                any(block.get("alignment") is not None for block in blocks)
                or not any(block.get("kind") != "page_number" for block in blocks)
            ):
                continue
            behind.append(key[1])
        return behind

    def requeue_pages(self, book_id: str, page_numbers) -> int:
        changed = 0
        for number in sorted({int(n) for n in page_numbers}):
            page = self.pages.get((book_id, number))
            if page is None or page["status"] not in {"done", "failed"}:
                continue
            page["status"] = "pending"
            page["error"] = None
            page["updated_at"] = datetime.now(timezone.utc)
            changed += 1
        return changed

    def book_progress(self, book_id: str) -> real_db.BookProgress:
        rows = [page for key, page in self.pages.items() if key[0] == book_id]
        counted = {status: 0 for status in real_db.PAGE_STATUSES}
        for page in rows:
            counted[page["status"]] += 1
        review_blocks = sum(
            int(page.get("unclear_count") or 0) for page in rows
        )
        review_pages = sum(
            page["status"] == "done" and int(page.get("unclear_count") or 0) > 0
            for page in rows
        )
        return real_db.BookProgress(
            total=len(rows),
            review_blocks=review_blocks,
            review_pages=review_pages,
            **counted,
        )

    def completed_pages(self, book_id: str, *, limit=12, after_page=0):
        self.recent_page_queries.append((book_id, limit, after_page))
        rows = [
            dict(page)
            for key, page in self.pages.items()
            if key[0] == book_id
            and page["status"] in {"done", "failed"}
            and page["page_number"] > after_page
        ]
        rows.sort(key=lambda page: page["page_number"], reverse=True)
        return rows[:limit]

    def get_page(self, book_id: str, page_number: int):
        page = self.pages.get((book_id, int(page_number)))
        return dict(page) if page else None

    def pages_by_number(self, book_id: str, numbers):
        self.page_lookups.append(sorted({int(n) for n in numbers}))
        return [
            dict(self.pages[(book_id, int(n))])
            for n in sorted({int(n) for n in numbers})
            if (book_id, int(n)) in self.pages
        ]

    def finished_page_numbers(self, book_id: str):
        return [
            {
                "page_number": int(page["page_number"]),
                "status": page["status"],
                "unclear_count": page.get("unclear_count"),
            }
            for key, page in sorted(self.pages.items())
            if key[0] == book_id and page["status"] in {"done", "failed"}
        ]

    def pages_in_order(self, book_id: str, *, statuses=()):
        rows = [
            dict(page)
            for key, page in sorted(self.pages.items())
            if key[0] == book_id
            and (not statuses or page["status"] in statuses)
        ]
        return rows

    # Constants the pipeline reads off the module.
    PageStub = real_db.PageStub
    BookProgress = real_db.BookProgress
    BOOK_STATUSES = real_db.BOOK_STATUSES
    PAGE_STATUSES = real_db.PAGE_STATUSES
    UNTITLED_CLOUD_BOOK = real_db.UNTITLED_CLOUD_BOOK

    def database_configured(self) -> bool:
        return True


__all__ = ["FakeDatabase", "FakeObjectStore"]
