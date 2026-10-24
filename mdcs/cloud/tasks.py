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
import re
import tempfile
import unicodedata
import uuid
import threading
import time
from datetime import datetime, timedelta, timezone

from mdcs.cloud.db import STALE_RUNNING_MINUTES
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
    verify_document_crops_vlm,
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

#: Second look at unreadable places (EL-139). A page whose reading still
#: holds ``⟦unclear⟧`` gets one close-up crop check with the same model and
#: effort as the first reading. About 3% of pages carry unreadable places on
#: the two real books (21 of 747, 26 of 1104), so the extra spend is cents
#: per book. Set False to switch it off.
#:
#: OFF (2026-10-07, EL-139): ``verify_document_crops_vlm`` only attaches
#: review-only suggestions and never rewrites a block's text, so a checked
#: document can never have fewer markers than the first and the call would
#: be pure spend. Turn this on only together with a second look that may
#: replace an unreadable span's text.
SECOND_LOOK_UNCLEAR = False

#: Second look at skipped note numbers (EL-140). A page whose numbered notes
#: skip numbers inside their own rising run (Part I's end-notes read 41-67,
#: 72-86: 68-71 dropped) is read once more at a larger size. Only such pages
#: pay for it — a handful per book, again cents. Set False to switch it off.
NOTES_REREAD = True
NOTES_REREAD_LONG_EDGE = 3000
#: A run must be this long, and a skip this many missing numbers, before the
#: page is read again; a single missing number is too often the author's own.
NOTES_RUN_MIN_LABELS = 5
NOTES_GAP_MIN_MISSING = 2

UNCLEAR_MARKER = "⟦unclear⟧"
_NOTE_LABEL = re.compile(r"\(?(\d{1,4})[a-z]?[.)]?")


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


def _read_with_retries(
    image_path: Path,
    page_id: str,
    language: str,
    *,
    max_long_edge: int = AI_MAX_LONG_EDGE,
) -> Any:
    """Call the vision service, retrying only what retrying can fix."""
    last_error: VLMError | None = None
    for attempt in range(1, AI_ATTEMPTS_PER_PAGE + 1):
        try:
            return process_manuscript_vlm(
                image_path,
                page_id=page_id,
                high_accuracy=True,
                max_long_edge=max_long_edge,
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


def unclear_markers(document: Any) -> int:
    """How many ``⟦unclear⟧`` markers the reading's block text holds."""
    return sum(
        (block.text or "").count(UNCLEAR_MARKER) for block in document.blocks
    )


def _word_count(document: Any) -> int:
    return len(layout_to_plain_text(document).split())


def note_numbers(document: Any) -> list[int]:
    """The numeric labels of the reading's notes, in reading order.

    Superscript digits are folded with NFKC, so ``⁶⁸`` counts as 68; a
    variant such as ``75a`` counts as 75.
    """
    numbers: list[int] = []
    for block in sorted(document.blocks, key=lambda item: item.order):
        if block.kind != "footnote" or not block.label:
            continue
        label = unicodedata.normalize("NFKC", block.label).strip()
        match = _NOTE_LABEL.fullmatch(label)
        if match:
            numbers.append(int(match.group(1)))
    return numbers


def notes_skip_numbers(document: Any) -> bool:
    """True when the notes skip numbers inside their own rising run (EL-140).

    The run must be at least :data:`NOTES_RUN_MIN_LABELS` long and never go
    backwards (a repeat, as with ``75``/``75a``, is allowed); a step that
    leaves out :data:`NOTES_GAP_MIN_MISSING` or more numbers is a skip.
    """
    numbers = note_numbers(document)
    if len(numbers) < NOTES_RUN_MIN_LABELS:
        return False
    steps = [after - before for before, after in zip(numbers, numbers[1:])]
    if any(step < 0 for step in steps):
        return False
    return any(step - 1 >= NOTES_GAP_MIN_MISSING for step in steps)


def _with_warning(document: Any, warning: str) -> Any:
    return document.model_copy(
        update={"warnings": [*document.warnings, warning]}
    )


def _second_looks(
    image_path: Path, page_id: str, language: str, outcome: Any
) -> tuple[Any, list[dict[str, Any]]]:
    """Look again where the first reading left work for a person.

    Each look runs only on a page that needs it and never fails the page: a
    look that errors, or that reads no better, leaves the first reading in
    place. Every look taken is returned with its usage, so its cost shows.
    """
    document = outcome.document
    looks: list[dict[str, Any]] = []

    if NOTES_REREAD and notes_skip_numbers(document):
        look: dict[str, Any] = {
            "kind": "notes_reread",
            "max_long_edge": NOTES_REREAD_LONG_EDGE,
            "used": False,
            "usage": {},
            "error": None,
        }
        try:
            again = _read_with_retries(
                image_path,
                page_id,
                language,
                max_long_edge=NOTES_REREAD_LONG_EDGE,
            )
        except VLMError as exc:
            look["error"] = (str(exc) or exc.__class__.__name__)[:300]
            document = _with_warning(
                document,
                "The larger second reading for skipped note numbers failed; "
                "the first reading was kept.",
            )
        else:
            look["usage"] = dict(getattr(again, "usage", None) or {})
            fuller = len(note_numbers(again.document)) > len(
                note_numbers(document)
            )
            no_less_clear = unclear_markers(again.document) <= unclear_markers(
                document
            )
            if fuller and no_less_clear:
                look["used"] = True
                outcome = again
                document = again.document
        looks.append(look)

    if SECOND_LOOK_UNCLEAR and unclear_markers(document):
        look = {
            "kind": "unclear_crop_check",
            "used": False,
            "usage": {},
            "error": None,
        }
        # Called exactly as process_manuscript_vlm's own verify_crops branch
        # calls it, with the model and effort the first reading used. The
        # cloud reader never rotates a page, so rotation is the default 0.
        options: dict[str, Any] = {
            "model": getattr(outcome, "model_requested", None)
            or document.model,
            "timeout_seconds": AI_TIMEOUT_SECONDS,
        }
        for name in ("reasoning_effort", "image_detail"):
            value = getattr(outcome, name, None)
            if value:
                options[name] = value
        try:
            checked = verify_document_crops_vlm(image_path, document, **options)
        except VLMError as exc:
            look["error"] = (str(exc) or exc.__class__.__name__)[:300]
            document = _with_warning(
                document,
                "The close-up second look at unreadable places failed; "
                "the first reading was kept.",
            )
        else:
            look["usage"] = dict(getattr(checked, "usage", None) or {})
            fewer = unclear_markers(checked.document) < unclear_markers(
                document
            )
            if fewer and _word_count(checked.document) >= _word_count(document):
                look["used"] = True
                document = checked.document
        looks.append(look)

    return document, looks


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
    if _job_is_stale(parsed):
        # The page was read (or is being read) since this job was queued:
        # two windows fanned the same book out, or a run was restarted. A
        # second reading of a page already current costs a page's worth
        # of credit and says nothing new (EL-189). Only a page that is
        # waiting or failed is worth a reader's call.
        return _summary(
            parsed, ok=True, started=started, error=None, skipped=True
        )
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

        document, second_looks = _second_looks(
            rendered, page_id, parsed.language, outcome
        )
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
            usage=dict(getattr(outcome, "usage", None) or {}),
            second_looks=second_looks,
        )
    finally:
        if rendered is not None:
            rendered.unlink(missing_ok=True)


#: A page in one of these states is waiting for a reader; any other state
#: means a reader has it or had it since the job was queued.
_READABLE_STATES = frozenset({"pending", "failed"})


def _job_is_stale(job: PageJob) -> bool:
    """True when the page this job names no longer needs reading."""
    try:
        row = db.get_page(job.book_id, job.page_number)
    except Exception:  # pragma: no cover - a database hiccup reads the page
        return False
    if not row:
        return False
    status = str(row.get("status") or "").strip().lower()
    if status == "running" and _running_too_long(row.get("started_at")):
        # The worker that claimed it is gone (EL-191): the stale-running
        # rule of ``pending_page_jobs`` offered the page again, and the
        # skip of EL-189 must not hand it straight back to nobody.
        return False
    return bool(status) and status not in _READABLE_STATES


def _running_too_long(started_at: Any) -> bool:
    """True when a page has been 'running' past ``STALE_RUNNING_MINUTES``,
    or carries no start time to judge by."""
    if started_at is None:
        return True
    if isinstance(started_at, str):
        try:
            started_at = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
        except ValueError:
            return True
    if not isinstance(started_at, datetime):
        return True
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    age = datetime.now(timezone.utc) - started_at
    return age >= timedelta(minutes=STALE_RUNNING_MINUTES)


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
    usage: Mapping[str, Any] | None = None,
    second_looks: Sequence[Mapping[str, Any]] = (),
    skipped: bool = False,
) -> dict[str, Any]:
    return {
        "skipped": skipped,
        # The first reading's usage, and each second look with its own, so
        # the extra spend of EL-139/EL-140 stays visible per page.
        "usage": dict(usage or {}),
        "second_looks": [dict(look) for look in second_looks],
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
    if status == "complete":
        # The finished book names itself from its title page (EL-145): a
        # blank title is replaced, a typed one gets the detected name kept
        # beside it for the page to offer. Naming is a courtesy on top of a
        # book that is already complete, so no failure here — a database
        # that cannot take the column, a page that will not assemble — is
        # allowed to undo the status just written or fail the worker.
        try:
            from mdcs.cloud import store_adapter

            store_adapter.name_book_from_pages(book_id)
        except Exception:
            pass
        # And the book is prepared without a button (EL-158): the workers
        # build the Word and PDF files and the page map now, so a visit to
        # the finished book downloads them instead of building a
        # 1,100-page book in the browser. Asked for, not done here — this
        # function runs at the tail of the reading's own container, and
        # the build is minutes of work with its own timeout. Where Modal
        # is not configured nothing is asked and the page keeps its own
        # button. Like naming, a courtesy: no failure here may undo the
        # status just written.
        try:
            from mdcs.cloud import store_adapter

            store_adapter.request_preparation(book_id)
        except Exception:
            pass
    return status


__all__ = [
    "AI_ATTEMPTS_PER_PAGE",
    "AI_MAX_LONG_EDGE",
    "AI_TIMEOUT_SECONDS",
    "NOTES_REREAD",
    "NOTES_REREAD_LONG_EDGE",
    "PageJob",
    "RETRY_DELAY_SECONDS",
    "SECOND_LOOK_UNCLEAR",
    "finish_book",
    "forget_cached_sources",
    "local_source",
    "page_jobs_for_book",
    "process_page",
    "process_pages_locally",
]
