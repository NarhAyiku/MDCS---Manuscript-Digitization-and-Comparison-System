"""One page, read from end to end, by itself.

This is the unit the whole cloud pipeline is built to multiply.
:func:`process_page` takes a plain dictionary describing one page — which
object it is inside, and where inside it — and returns a plain dictionary
saying what happened. Between those it downloads the source, renders that
one page, sends it to the vision model, and writes the result row.

Three properties matter, and each is a constraint on how it is written.

**It must be serialisable at both ends.** Modal sends the input to a
container and brings the output back, so a job is a dict of strings and
integers and a result is a small dict — never a ``ProjectStore``, never a
``LayoutDocument``, never anything holding a file handle. The full reading
goes to the database from inside the worker; only a summary comes back
across the wire, so a thousand-page fan-out does not return a thousand
documents to the caller.

**It must hold its database connection for as little time as possible.** A
page spends seconds in the model and milliseconds in Postgres. Both of this
module's writes go through ``mdcs.cloud.db``, which opens a connection, runs
one statement, and closes it — so five hundred workers in flight are almost
never five hundred connections.

**It must never write a guess.** This is the same boundary the local reader
keeps: a failed reading records its reason in the ``error`` column and
leaves the text columns exactly as they were. A page that could not be read
stays unread, visibly, rather than quietly acquiring text nobody produced.

The source document is cached per container. Modal reuses a warm container
for many inputs, so a book that is one large PDF is downloaded once per
container rather than once per page — the difference between a few hundred
megabytes of transfer and a few hundred gigabytes.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import uuid
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from mdcs.cloud import db, documents, objects
from mdcs.intake import UnreadableUpload
from mdcs.layout import layout_to_plain_text
from mdcs.vlm import (
    VLMConfigurationError,
    VLMError,
    VLMImageError,
    process_manuscript_vlm,
)

#: The same retry shape as the local reader (``mdcs.reading``): a transient
#: failure is worth three attempts with a growing pause, and a configuration
#: or unusable-image failure is worth none, because it will fail identically
#: however many times it is tried.
AI_ATTEMPTS_PER_PAGE = 3
RETRY_DELAY_SECONDS = 8.0

#: The vision service normalises a page to roughly a megapixel on its side,
#: so sending more than this adds transfer time and timeout risk without
#: adding anything the model can see. See EL-046.
AI_MAX_LONG_EDGE = 2000
AI_TIMEOUT_SECONDS = 300.0


@dataclass(frozen=True)
class PageJob:
    """One page's worth of work, as it crosses the wire."""

    book_id: str
    page_number: int
    source_key: str
    source_index: int = 0
    source_name: str = ""
    language: str = "auto"

    def as_dict(self) -> dict[str, Any]:
        return {
            "book_id": self.book_id,
            "page_number": int(self.page_number),
            "source_key": self.source_key,
            "source_index": int(self.source_index),
            "source_name": self.source_name,
            "language": self.language,
        }

    @classmethod
    def from_mapping(cls, job: Mapping[str, Any]) -> "PageJob":
        return cls(
            book_id=str(job["book_id"]),
            page_number=int(job["page_number"]),
            source_key=str(job["source_key"]),
            source_index=int(job.get("source_index") or 0),
            source_name=str(job.get("source_name") or ""),
            language=str(job.get("language") or "auto"),
        )


# --- Per-container source cache --------------------------------------------

_CACHE_LOCK = threading.Lock()
_CACHED_SOURCES: dict[str, Path] = {}


def _cache_root() -> Path:
    root = Path(
        os.environ.get("MDCS_WORKER_CACHE_DIR") or tempfile.gettempdir()
    ) / "mdcs-sources"
    root.mkdir(parents=True, exist_ok=True)
    return root


def local_source(source_key: str) -> Path:
    """The source document for this key, on this container's disk.

    Downloaded on first use and reused afterwards. The lock is held for the
    whole download rather than only around the dictionary: without that, two
    inputs starting together would both download the same object, and for a
    large PDF that is the most expensive mistake this module could make.
    """
    with _CACHE_LOCK:
        cached = _CACHED_SOURCES.get(source_key)
        if cached is not None and cached.is_file():
            return cached
        target = _cache_root() / hashlib.sha256(
            source_key.encode("utf-8")
        ).hexdigest()
        if not target.is_file():
            objects.download_to(source_key, target)
        _CACHED_SOURCES[source_key] = target
        return target


def forget_cached_sources() -> None:
    """Drop the container's source cache. For tests and for a retry."""
    with _CACHE_LOCK:
        _CACHED_SOURCES.clear()


# --- The unit of work -------------------------------------------------------


def page_jobs_for_book(book_id: str) -> list[dict[str, Any]]:
    """Every page of this book still waiting to be read, as job dicts.

    Returned as dictionaries rather than as :class:`PageJob` because this is
    what gets handed to ``process_page.map()``, and Modal serialises the
    inputs. A plain dict is the shape that survives that trip unchanged in
    every client version.
    """
    book = db.get_book(book_id)
    language = str((book or {}).get("language") or "auto")
    return [
        PageJob(
            book_id=str(row["book_id"]),
            page_number=int(row["page_number"]),
            source_key=str(row["source_key"]),
            source_index=int(row.get("source_index") or 0),
            source_name=str(row.get("source_name") or ""),
            language=language,
        ).as_dict()
        for row in db.pending_page_jobs(book_id)
    ]


def _read_with_retries(image_path: Path, page_id: str, language: str) -> Any:
    """Call the vision service, retrying only what retrying can fix."""
    last_error: VLMError | None = None
    for attempt in range(1, AI_ATTEMPTS_PER_PAGE + 1):
        try:
            return process_manuscript_vlm(
                image_path,
                page_id=page_id,
                high_accuracy=True,
                max_long_edge=AI_MAX_LONG_EDGE,
                timeout_seconds=AI_TIMEOUT_SECONDS,
                # Whole pages are read in one piece; the close-up crop
                # verification pass is deliberately off here as it is in
                # the local reader.
                verify_crops=False,
                language_hint=None if language == "auto" else language,
            )
        except VLMError as exc:
            last_error = exc
            fatal = getattr(exc, "batch_fatal", False) or isinstance(
                exc, (VLMConfigurationError, VLMImageError)
            )
            if fatal or attempt == AI_ATTEMPTS_PER_PAGE:
                raise
            time.sleep(RETRY_DELAY_SECONDS * attempt)
    raise last_error  # pragma: no cover - the loop always raises or returns


def process_page(job: Mapping[str, Any]) -> dict[str, Any]:
    """Read one page and record it. The function Modal maps over.

    Returns a small summary. It never raises for an ordinary page failure —
    a page that could not be read is a recorded outcome, not an exception —
    because a raised exception in a mapped function is a failed *invocation*,
    which Modal will retry, and retrying a page whose image is unreadable
    only spends money to fail again. Genuinely retryable trouble (the object
    store or the database being unreachable) is allowed to propagate, which
    is exactly what should be retried.
    """
    parsed = PageJob.from_mapping(job)
    page_id = f"{parsed.book_id}-p{parsed.page_number:05d}"
    started = time.monotonic()
    db.mark_page_running(parsed.book_id, parsed.page_number)

    image_key: str | None = None
    rendered: Path | None = None
    try:
        source = local_source(parsed.source_key)
        try:
            page_png = documents.render_page(source, parsed.source_index)
        except UnreadableUpload as exc:
            db.write_page_failure(
                book_id=parsed.book_id,
                page_number=parsed.page_number,
                error=f"The page image could not be produced: {exc}",
            )
            return _summary(parsed, ok=False, error=str(exc), started=started)

        # The rendered page is stored before it is read. The live viewer can
        # then show the page the moment work starts on it, and a reading
        # that fails still leaves something a person can look at to see why.
        image_key = objects.page_image_key(
            parsed.book_id, parsed.page_number, token=uuid.uuid4().hex[:8]
        )
        objects.put_bytes(image_key, page_png, content_type="image/png")

        handle, path = tempfile.mkstemp(prefix="mdcs-page-", suffix=".png")
        os.close(handle)
        rendered = Path(path)
        rendered.write_bytes(page_png)

        try:
            outcome = _read_with_retries(rendered, page_id, parsed.language)
        except VLMError as exc:
            detail = (str(exc) or exc.__class__.__name__)[:400]
            db.write_page_failure(
                book_id=parsed.book_id,
                page_number=parsed.page_number,
                error=detail,
                image_key=image_key,
            )
            return _summary(
                parsed,
                ok=False,
                error=detail,
                image_key=image_key,
                started=started,
                batch_fatal=bool(getattr(exc, "batch_fatal", False)),
            )

        document = outcome.document
        text = layout_to_plain_text(document)
        db.write_page_result(
            book_id=parsed.book_id,
            page_number=parsed.page_number,
            text=text,
            document=document.model_dump(mode="json"),
            image_key=image_key,
            provider=document.provider,
            model=document.model,
            word_count=len(text.split()),
            unclear_count=sum(
                1 for block in document.blocks if block.needs_review
            ),
        )
        return _summary(
            parsed,
            ok=True,
            image_key=image_key,
            started=started,
            word_count=len(text.split()),
            provider=document.provider,
            model=document.model,
        )
    finally:
        if rendered is not None:
            rendered.unlink(missing_ok=True)


def _summary(
    job: PageJob,
    *,
    ok: bool,
    started: float,
    error: str | None = None,
    image_key: str | None = None,
    word_count: int = 0,
    provider: str | None = None,
    model: str | None = None,
    batch_fatal: bool = False,
) -> dict[str, Any]:
    return {
        "book_id": job.book_id,
        "page_number": job.page_number,
        "ok": ok,
        "error": error,
        "image_key": image_key,
        "word_count": word_count,
        "provider": provider,
        "model": model,
        "batch_fatal": batch_fatal,
        "seconds": round(time.monotonic() - started, 2),
    }


def process_pages_locally(
    jobs: Sequence[Mapping[str, Any]], *, workers: int = 6
) -> list[dict[str, Any]]:
    """Run the same function over a thread pool instead of over Modal.

    This exists so the pipeline is testable and runnable without a Modal
    account, and so a small book is not worth a cold start. It calls exactly
    the same :func:`process_page`, so the rows it writes are the rows Modal
    would have written.

    A batch-fatal failure — an exhausted account, a rejected key — stops the
    run rather than being repeated once per remaining page. Modal's own
    fan-out has no equivalent, which is a real difference between the two
    paths and is recorded in the deployment notes.
    """
    from concurrent.futures import ThreadPoolExecutor

    if not jobs:
        return []
    stop = threading.Event()
    results: list[dict[str, Any]] = []
    lock = threading.Lock()

    def run(job: Mapping[str, Any]) -> None:
        if stop.is_set():
            return
        outcome = process_page(job)
        with lock:
            results.append(outcome)
        if outcome.get("batch_fatal"):
            stop.set()

    with ThreadPoolExecutor(
        max_workers=max(1, min(int(workers), 16))
    ) as pool:
        for future in [pool.submit(run, job) for job in jobs]:
            future.result()
    results.sort(key=lambda row: row["page_number"])
    return results


def finish_book(book_id: str) -> str:
    """Set the book's final state from what its page rows actually say."""
    progress = db.book_progress(book_id)
    status = "complete" if progress.complete else "reading"
    error = (
        f"{progress.failed} page(s) could not be read."
        if progress.complete and progress.failed
        else None
    )
    db.set_book_status(book_id, status, error=error)
    return status


__all__ = [
    "AI_ATTEMPTS_PER_PAGE",
    "AI_MAX_LONG_EDGE",
    "AI_TIMEOUT_SECONDS",
    "PageJob",
    "RETRY_DELAY_SECONDS",
    "finish_book",
    "forget_cached_sources",
    "local_source",
    "page_jobs_for_book",
    "process_page",
    "process_pages_locally",
]
