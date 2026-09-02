"""Offloaded ingestion: the browser uploads, then a task works out what it is.

The old path was: Streamlit receives the file, holds every byte of it in the
server's memory, decodes it, expands it into page images, and writes them to
a mounted disk — all inside one request, while the person watches a spinner.
For a book that is four hundred photographs, that is well over a gigabyte in
flight, which is the reason ``render.yaml`` asks for a Standard instance.

The path here has three steps and the application does the smallest one.

1. :func:`open_upload` writes a parent book record and hands the browser a
   pool of pre-signed URLs. The bytes never come near the application.
2. The browser PUTs directly to the bucket. Nobody is watching; nothing is
   holding the connection open on the server.
3. :func:`inspect_uploads` — a background task, on Modal or in a detached
   process — lists what actually arrived, streams each object to a temporary
   file, asks how many pages are in it, and writes one pending task stub per
   page. It renders nothing.

Step 3 discovers the upload by listing the bucket rather than by being told
about it. A "the upload finished" message can be lost by a closed tab, a
refresh, or a redeploy; an object in a bucket cannot. The same property makes
the task safe to run twice: the stubs are written with the page numbers the
sorted key order implies, so a second run computes the same numbers and the
insert conflicts harmlessly with the first run's rows.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from mdcs.cloud import db, documents, objects
from mdcs.intake import MAX_PAGES_PER_FILE, UnreadableUpload


class CloudIngestError(RuntimeError):
    """Raised when an upload cannot be turned into a plan of page tasks."""

APP_ROOT = Path(__file__).resolve().parent.parent.parent
INSPECTOR_SCRIPT = APP_ROOT / "scripts" / "mdcs_inspect_upload.py"

#: How many pre-signed destinations one visit to the upload panel is given.
#: A book arriving as photographs is the demanding case — one file per page —
#: so the pool has to cover the longest book anyone will bring, not the
#: average one. Sixty was the old figure and it was a wall: a person with a
#: 200-page book was told to add sixty files, then sixty more, and to keep
#: track of where they had got to.
#:
#: Two things make a pool this size cheap. Signing is local arithmetic, so
#: minting them costs about 0.12 ms each — the whole pool is a fifth of a
#: second. And ``objects.compact_upload_pool`` sends what the slots have in
#: common once instead of per slot, which is the difference between roughly
#: 550 bytes of JSON per slot and under 90.
DEFAULT_UPLOAD_SLOTS = 1200

#: The ceiling on that pool, whatever a caller asks for. At this size the
#: payload is a few hundred kilobytes, which is the point where inlining it
#: into the page stops being free.
MAX_UPLOAD_SLOTS = 5000

#: Every slot is signed for this one type, because the file is chosen after
#: the URL is minted and the content type is part of the signature. Nothing
#: downstream trusts it: ``mdcs.cloud.documents`` decides what a file is from
#: its first bytes, exactly as ``mdcs.intake`` does.
UPLOAD_CONTENT_TYPE = "application/octet-stream"

#: How long the set of objects in a book's prefix must stop changing
#: before inspection is allowed to start. A book arriving as four hundred
#: photographs appears in the bucket a few files at a time; inspecting on
#: the first arrival would plan the book from whichever files happened to
#: land first and leave the rest out of it entirely.
UPLOAD_SETTLE_SECONDS = 25.0

#: How long a book may sit at ``inspecting`` before the task is assumed lost
#: and started again. A killed process — an evicted container, a redeployed
#: service — leaves the book in that state with nothing left to move it, and
#: it is the one state the interface offers no way out of. Inspection is
#: idempotent, so starting it again costs a download and nothing else. The
#: threshold is generous because inspecting a very large upload is bounded by
#: transfer, and a slow download must never be mistaken for a dead task.
INSPECTION_TIMEOUT_SECONDS = 1800.0


@dataclass(frozen=True)
class UploadSession:
    """A book waiting for its bytes, and the destinations they may go to."""

    book_id: str
    upload_batch: str
    tickets: list[objects.PresignedUpload] = field(default_factory=list)

    def as_payload(self) -> dict[str, Any]:
        """The shape handed to the browser-side uploader.

        Two encodings, and the panel reads either. ``pool`` is the compact
        one — the slots' common parts sent once — and is what a pool of any
        real size uses. ``slots`` is the plain list of complete URLs, used
        when the pool is too small for the saving to matter or when the
        compact form could not be built and verified. Sending only one of
        them is the point: sending both would give back the bytes.
        """
        payload: dict[str, Any] = {
            "book_id": self.book_id,
            "upload_batch": self.upload_batch,
        }
        compact = objects.compact_upload_pool(self.tickets)
        if compact is not None:
            payload["pool"] = compact
            return payload
        payload["slots"] = [
            {
                "key": ticket.key,
                "url": ticket.url,
                "method": ticket.method,
                "headers": ticket.headers,
            }
            for ticket in self.tickets
        ]
        return payload


@dataclass(frozen=True)
class InspectionResult:
    """What one run of the inspection task established."""

    book_id: str
    source_count: int
    total_pages: int
    stubs_written: int
    skipped: list[str] = field(default_factory=list)


def open_upload(
    *,
    title: str,
    product: str = "ebook",
    owner_id: str | None = None,
    language: str = "auto",
    slot_count: int = DEFAULT_UPLOAD_SLOTS,
) -> UploadSession:
    """Create the parent book record and mint its upload destinations.

    The book record exists before a single byte is sent. An upload that is
    abandoned halfway therefore leaves something visible — a book at
    ``awaiting_upload`` with no pages — rather than leaving no trace and no
    way to tell an abandoned upload from one that was never started.
    """
    upload_batch = uuid.uuid4().hex[:12]
    book_id = db.create_book(
        title=title,
        product=product,
        owner_id=owner_id,
        upload_batch=upload_batch,
        language=language,
    )
    slots = max(1, min(int(slot_count), MAX_UPLOAD_SLOTS))
    tickets = [
        objects.presigned_upload(
            objects.source_key(book_id, upload_batch, slot),
            content_type=UPLOAD_CONTENT_TYPE,
        )
        for slot in range(slots)
    ]
    return UploadSession(
        book_id=book_id, upload_batch=upload_batch, tickets=tickets
    )


def open_upload_destinations(
    book_id: str, upload_batch: str, *, slot_count: int = DEFAULT_UPLOAD_SLOTS
) -> dict[str, Any]:
    """Mint a fresh pool of destinations for a book that already exists.

    A browser that was restarted, or a second person opening the same book,
    needs URLs of their own: a pre-signed URL expires, and the ones minted
    for the first visit are not in this session's memory. Re-minting is
    local arithmetic against the same keys, so it neither costs a request
    nor invalidates a URL somebody is still uploading with.
    """
    tickets = [
        objects.presigned_upload(
            objects.source_key(book_id, upload_batch, slot),
            content_type=UPLOAD_CONTENT_TYPE,
        )
        for slot in range(max(1, min(int(slot_count), MAX_UPLOAD_SLOTS)))
    ]
    return UploadSession(
        book_id=book_id, upload_batch=upload_batch, tickets=tickets
    ).as_payload()


def discover_uploads(
    book_id: str, upload_batch: str
) -> list[objects.StoredObject]:
    """What the browser actually put in this book's prefix, in key order.

    Empty objects are dropped. A zero-length object is what a PUT that was
    cut off can leave behind, and treating it as a page would put a blank
    sheet in the middle of somebody's book.
    """
    prefix = objects.source_prefix(book_id, upload_batch)
    return [item for item in objects.list_objects(prefix) if item.size > 0]


def inspect_uploads(
    book_id: str, *, workdir: Path | str | None = None
) -> InspectionResult:
    """Count the pages that arrived and write one task stub for each.

    This is the background task step 2 of the module docstring triggers. It
    is the only place that opens the uploaded documents, and it opens them
    only far enough to ask how many pages they hold — no page is rendered
    here, so a thousand-page PDF is inspected in about the time it takes to
    download it.
    """
    book = db.get_book(book_id)
    if book is None:
        raise ValueError(f"No such book: {book_id}")
    upload_batch = str(book.get("upload_batch") or "")

    db.set_book_status(book_id, "inspecting")
    try:
        found = discover_uploads(book_id, upload_batch)
        if not found:
            raise UnreadableUpload(
                "Nothing arrived in storage for this book. The upload may "
                "have been interrupted; try adding the files again."
            )
        db.set_book_sources(
            book_id,
            [
                {"key": item.key, "size": item.size, "uploaded_at": item.last_modified}
                for item in found
            ],
        )

        stubs: list[db.PageStub] = []
        skipped: list[str] = []
        page_number = 0
        root = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="mdcs-inspect-"))
        root.mkdir(parents=True, exist_ok=True)
        for item in found:
            local = root / objects.safe_segment(
                item.key.rsplit("/", 1)[-1], fallback="source"
            )
            try:
                objects.download_to(item.key, local)
                count = documents.count_pages_in_file(local)
            except (objects.ObjectStoreError, UnreadableUpload) as exc:
                # One unreadable file must not cost the rest of the book.
                # It is named in the result and left out of the page plan,
                # so the pages that can be read still get read.
                skipped.append(f"{item.key}: {exc}")
                continue
            finally:
                local.unlink(missing_ok=True)
            if count <= 0:
                skipped.append(f"{item.key}: no pages could be found in it.")
                continue
            for index in range(count):
                page_number += 1
                stubs.append(
                    db.PageStub(
                        page_number=page_number,
                        source_key=item.key,
                        source_index=index,
                        source_name=item.key.rsplit("/", 1)[-1],
                    )
                )
            if page_number > MAX_PAGES_PER_FILE:
                raise UnreadableUpload(
                    f"This upload adds up to more than {MAX_PAGES_PER_FILE:,} "
                    "pages. Split it into separate books."
                )

        if not stubs:
            raise UnreadableUpload(
                "None of the uploaded files could be read as pages. "
                + (" ".join(skipped[:3]) if skipped else "")
            )

        written = db.create_page_stubs(book_id, stubs)
        # The stubs are written with "on conflict do nothing", so the driver
        # reporting zero is legitimate on a re-run and cannot be checked
        # directly. Reading the count back can: it is one query per book, and
        # it is the difference between a book that says it has four hundred
        # pages and has them, and one that says so because nothing objected
        # when the rows went nowhere.
        stored = db.book_progress(book_id).total
        if stored < len(stubs):
            raise CloudIngestError(
                f"This book was planned as {len(stubs):,} pages but the "
                f"database holds {stored:,}. The page tasks were not "
                "written, so nothing would be read."
            )
        db.set_book_status(book_id, "ready", total_pages=len(stubs))
        return InspectionResult(
            book_id=book_id,
            source_count=len(found),
            total_pages=len(stubs),
            stubs_written=written,
            skipped=skipped,
        )
    except Exception as exc:
        # A book that failed inspection says so in its own record. Anything
        # else leaves it stuck at "inspecting" forever with no explanation,
        # which is the state that makes people re-upload a working book.
        db.set_book_status(book_id, "failed", error=str(exc)[:2000])
        raise


def modal_configured() -> bool:
    """True when this deployment can hand work to Modal.

    Both halves are needed: the client library, and a named app to look the
    functions up in. Without either, the pipeline runs its background work
    in a detached local process instead.
    """
    if not (os.environ.get("MDCS_MODAL_APP") or "").strip():
        return False
    try:  # pragma: no cover - exercised only where modal is installed
        import modal  # noqa: F401
    except ImportError:
        return False
    return True


def start_inspection(book_id: str) -> str:
    """Trigger the inspection task without waiting for it, and say where.

    On Modal the call is spawned and returns immediately. Otherwise the same
    work runs as a detached local process, started in its own session so it
    outlives the Streamlit rerun that asked for it — the reason
    ``mdcs.background_reading`` exists, for the same reason.
    """
    if modal_configured():  # pragma: no cover - needs a live Modal app
        import modal

        function = modal.Function.from_name(
            os.environ["MDCS_MODAL_APP"].strip(), "inspect_book"
        )
        function.spawn(book_id)
        return "modal"

    subprocess.Popen(
        [sys.executable, str(INSPECTOR_SCRIPT), "--book", book_id],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
        cwd=str(APP_ROOT),
    )
    return "local"


def start_reading(book_id: str) -> str:
    """Fan the book's pending pages out to the workers.

    On Modal this is ``process_page.map()`` over one input per page —
    hundreds of containers reading hundreds of pages at once, each writing
    its own row. Locally it is the same function over a thread pool, which
    is slower but produces byte-identical rows, so a local run and a Modal
    run cannot disagree about what a page says.
    """
    from mdcs.cloud import tasks

    jobs = tasks.page_jobs_for_book(book_id)
    if not jobs:
        return "nothing-to-do"
    db.set_book_status(book_id, "reading")
    if modal_configured():  # pragma: no cover - needs a live Modal app
        import modal

        function = modal.Function.from_name(
            os.environ["MDCS_MODAL_APP"].strip(), "process_page"
        )
        function.spawn_map(jobs)
        return "modal"

    subprocess.Popen(
        [sys.executable, str(INSPECTOR_SCRIPT), "--book", book_id, "--read"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
        cwd=str(APP_ROOT),
    )
    return "local"


def _seconds_since(timestamp: Any) -> float:
    """How long ago a moment was, or a large number if it cannot be read.

    Accepts what either source actually provides: the object store returns
    an ISO string, and the database driver returns a ``datetime``.

    An unreadable or missing value is treated as old rather than as new. The
    alternative — treating it as just-now — would hold a finished book at
    "waiting for the upload to settle", or a dead task at "still working",
    forever.
    """
    if not timestamp:
        return float("inf")
    if isinstance(timestamp, datetime):
        moment = timestamp
    else:
        try:
            moment = datetime.fromisoformat(str(timestamp))
        except ValueError:
            return float("inf")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - moment).total_seconds()


def uploads_have_settled(
    found: Sequence[objects.StoredObject],
    *,
    settle_seconds: float = UPLOAD_SETTLE_SECONDS,
) -> bool:
    """True when nothing new has arrived for long enough to plan the book."""
    if not found:
        return False
    newest = min(
        _seconds_since(item.last_modified) for item in found
    )
    return newest >= settle_seconds


def advance_book(book_id: str) -> str:
    """Move a book to its next stage if it is ready for one.

    This is the pipeline's clock. It is called from whatever happens to be
    watching — the dashboard's poll, a cron, a command — and does nothing
    at all unless the book's own state says the next stage can start. Every
    transition writes the new status *before* it spawns the work, so a
    second caller a moment later sees a book that is already moving and
    leaves it alone. That is what makes it safe to call from a browser poll
    that several people may have open at once.

    Returns the transition it made, or a word for why it made none.
    """
    book = db.get_book(book_id)
    if book is None:
        return "unknown-book"
    status = str(book.get("status") or "")

    if status == "awaiting_upload":
        found = discover_uploads(book_id, str(book.get("upload_batch") or ""))
        if not found:
            return "waiting-for-upload"
        if not uploads_have_settled(found):
            return "upload-in-progress"
        db.set_book_status(book_id, "inspecting")
        try:
            start_inspection(book_id)
        except Exception as exc:
            db.set_book_status(book_id, "failed", error=str(exc)[:2000])
            raise
        return "inspecting"

    if status == "inspecting":
        # Nothing else will move this book if the task that was going to is
        # gone, so the age of the record is the only evidence available.
        if _seconds_since(book.get("updated_at")) < INSPECTION_TIMEOUT_SECONDS:
            return "inspecting"
        db.set_book_status(book_id, "inspecting")
        start_inspection(book_id)
        return "inspecting-again"

    if status == "ready":
        try:
            where = start_reading(book_id)
        except Exception as exc:
            db.set_book_status(book_id, "failed", error=str(exc)[:2000])
            raise
        if where == "nothing-to-do":
            db.set_book_status(book_id, "complete")
            return "complete"
        return "reading"

    if status == "reading" and db.book_progress(book_id).complete:
        from mdcs.cloud import tasks

        return tasks.finish_book(book_id)

    return status or "unknown"


__all__ = [
    "DEFAULT_UPLOAD_SLOTS",
    "MAX_UPLOAD_SLOTS",
    "CloudIngestError",
    "InspectionResult",
    "UPLOAD_CONTENT_TYPE",
    "UPLOAD_SETTLE_SECONDS",
    "INSPECTION_TIMEOUT_SECONDS",
    "advance_book",
    "UploadSession",
    "discover_uploads",
    "inspect_uploads",
    "modal_configured",
    "open_upload",
    "open_upload_destinations",
    "start_inspection",
    "start_reading",
    "uploads_have_settled",
]
