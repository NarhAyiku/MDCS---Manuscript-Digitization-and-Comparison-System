"""UI-independent batch page reading.

This module owns the per-page reading pipeline shared by the Streamlit
Import & Review page and the command-line batch reader.  Every page is read
by an AI vision model — the same code path locally and on the server — so a
transcription never depends on which machine happened to run it.  It
prepares a cleaned preview of the photograph for the reviewer, then sends
the original photograph to the vision service for a structured reading.

It preserves the established safety rules:

- a transient AI failure is retried with a growing pause, and then on the
  other configured AI services, before the page is given up on;
- a failed reading never overwrites a saved reading, and never writes a
  guess of its own: the page is simply left as it was, with the reason
  recorded, so it can be re-read once the service is available;
- one failed page does not stop the remaining pages, except when the AI
  service reports a failure that is certain to break every page (exhausted
  credits, rejected API key) — then the rest of the batch is left unread;
- a reading the acceptance gate rejects (``mdcs.reading_gate``) counts as
  a failed reading and goes through the same retries, and with
  ``MDCS_SECOND_READER=1`` every page is read a second time by the other
  OpenAI model so that a page the two readings disagree on is marked for
  a person — the second reading is compared and discarded, never saved.

Callers provide optional callbacks for progress display; this module never
imports Streamlit.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Sequence

from mdcs.core import ProjectStore, preprocess_image
from mdcs.layout import ACCURATE_AI_PROVIDERS, LayoutDocument, layout_to_plain_text
from mdcs.reading_gate import (
    annotate_second_reading,
    second_reader_enabled,
    second_reader_threshold,
    second_reading_disagreement,
)
from mdcs.vlm import (
    VLMConfigurationError,
    VLMError,
    VLMImageError,
    process_manuscript_vlm,
    select_vlm_model,
)

# A transient AI failure (network drop, rate limit, malformed response) is
# retried this many times with a growing pause before the page is given up
# on. Mirrors mdcs.reference_reading.
_AI_ATTEMPTS_PER_PAGE = 3
_RETRY_DELAY_SECONDS = 8.0
# The AI service normalizes page photographs to roughly one megapixel on its
# side, so a 12-megapixel upload adds transfer time and timeout risk without
# adding model-visible detail. Capping the long edge keeps roughly twice the
# service's own ceiling while shrinking a 14 MB payload to about 4 MB — the
# uncapped payloads made whole batches fail with request errors under
# concurrency (see EL-046). A slow reasoning generation can also exceed the
# 180-second default timeout on its own, so batch reads allow five minutes.
_AI_MAX_LONG_EDGE = 2000
_AI_TIMEOUT_SECONDS = 300.0

ProgressCallback = Callable[[float, str | None], None]
PageSavedCallback = Callable[[dict[str, Any]], None]


@dataclass
class ReadingBatchResult:
    accurate_count: int = 0
    failures: list[tuple[str, str]] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    # Set when the AI service rejected the run outright (exhausted credits,
    # bad API key): the remaining pages are left unread instead of being
    # retried one by one against a service that is known to be down.
    abort_reason: str | None = None


def read_pages(
    store: ProjectStore,
    pages: Sequence[dict[str, Any]],
    settings: dict[str, Any],
    *,
    progress: ProgressCallback | None = None,
    on_page_saved: PageSavedCallback | None = None,
    workers: int = 1,
) -> ReadingBatchResult:
    """Read the given pages with the AI vision service, several at a time.

    ``workers`` selects how many pages are in flight at once. The heavy
    stages (image preparation and the AI service round-trips) run
    concurrently; every ProjectStore read and write, every result mutation,
    and every callback runs under one shared lock, because the project
    manifest is a single read-modify-write JSON document and the callbacks
    are not required to be thread-safe.
    """
    result = ReadingBatchResult()
    if not pages:
        return result
    total = len(pages)
    workers = max(1, min(int(workers), total))
    lock = threading.Lock()
    completed = 0
    # Trips when the AI service reports a failure that would also break
    # every remaining page (exhausted credits, rejected API key). Pages that
    # have not started yet are then skipped untouched, so one dead account
    # cannot burn the whole batch against a service that is known to be
    # refusing work.
    abort = threading.Event()

    def report(fraction: float, text: str | None = None) -> None:
        if progress is not None:
            progress(fraction, text)

    report(0.0, "Preparing the first page…")

    def trip_abort(reason: str) -> None:
        """Record the batch-fatal reason once and stop scheduling pages."""
        if not abort.is_set():
            abort.set()
            result.abort_reason = reason
            result.notices.append(
                "Stopping early: the AI service rejected the run "
                f"({reason}). The remaining pages were left unread so they "
                "can be read accurately once the service is available again."
            )

    def read_one(index: int, page: dict[str, Any]) -> None:
        nonlocal completed
        try:
            if abort.is_set():
                with lock:
                    result.failures.append(
                        (
                            page["original_name"],
                            "Skipped: the AI service is unavailable "
                            f"({result.abort_reason}). The page was left "
                            "unread.",
                        )
                    )
                return
            with lock:
                report(
                    (index - 1) / total,
                    f"Preparing page {index} of {total}…",
                )
                previous_document = store.load_layout_extraction(page["id"])
            # The cleaned copy is what the reviewer sees beside the
            # transcription; the AI reads the original photograph.
            image_settings = preprocess_image(
                store.raw_path(page),
                store.processed_path(page["id"]),
                mode=settings["mode"],
                scale=settings["scale"],
                rotation=settings["rotation"],
                preview_destination=store.cleaned_image_path(page["id"]),
            )

            with lock:
                report(
                    (index - 0.35) / total,
                    f"Reading page {index} of {total} at full detail…",
                )

            def read_accurately():
                """Call the AI service, retrying transient failures.

                Configuration and unusable-image errors are never retried;
                batch-fatal errors (dead key, exhausted credits) are raised
                immediately so the run can stop.
                """
                last_error: VLMError | None = None
                for attempt in range(1, _AI_ATTEMPTS_PER_PAGE + 1):
                    try:
                        # The photograph is auto-straightened on the way in,
                        # so a tilted or sideways page is scanned level. The
                        # close-up crop verification pass is intentionally
                        # off: whole pages are read in one piece instead of
                        # being cut up.
                        return process_manuscript_vlm(
                            store.raw_path(page),
                            page_id=page["id"],
                            high_accuracy=True,
                            rotation=settings["rotation"],
                            max_long_edge=_AI_MAX_LONG_EDGE,
                            timeout_seconds=_AI_TIMEOUT_SECONDS,
                            verify_crops=False,
                            language_hint=settings.get("language"),
                        )
                    except VLMError as exc:
                        last_error = exc
                        retryable = not (
                            getattr(exc, "batch_fatal", False)
                            or isinstance(
                                exc,
                                (VLMConfigurationError, VLMImageError),
                            )
                        )
                        if (
                            not retryable
                            or attempt == _AI_ATTEMPTS_PER_PAGE
                            or abort.is_set()
                        ):
                            raise
                        with lock:
                            report(
                                (index - 0.35) / total,
                                (
                                    f"Page {index} of {total}: the AI "
                                    "service failed once; trying again "
                                    f"(attempt {attempt + 1} of "
                                    f"{_AI_ATTEMPTS_PER_PAGE})…"
                                ),
                            )
                        time.sleep(_RETRY_DELAY_SECONDS * attempt)
                raise last_error  # pragma: no cover - loop always raises

            try:
                online_result = read_accurately()
            except VLMError as exc:
                error_detail = (str(exc) or exc.__class__.__name__)[:400]
                if getattr(exc, "batch_fatal", False):
                    with lock:
                        trip_abort(error_detail)
                kept = (
                    previous_document is not None
                    and previous_document.provider in ACCURATE_AI_PROVIDERS
                )
                with lock:
                    store.record_ocr_failure(page["id"], error_detail)
                    result.failures.append(
                        (
                            page["original_name"],
                            "The AI reading failed "
                            f"({error_detail}). "
                            + (
                                "The previous AI reading was kept."
                                if kept
                                else "The page was left unread; nothing was "
                                "written over it."
                            ),
                        )
                    )
                return

            document = online_result.document
            if document.source_sha256 != page["sha256"]:
                # HEIC/AVIF uploads keep the original file's digest as their
                # manifest identity while the stored image is a re-encoded
                # JPEG, so the pipeline's file hash legitimately differs. The
                # reading was made from this page's stored image; carry the
                # manifest identity so the save-boundary guard recognizes
                # it. The stored-file hash remains in the metadata.
                document = document.model_copy(
                    update={"source_sha256": page["sha256"]}
                )
            metadata = online_result.metadata()
            metadata.update(
                {
                    "image_settings": image_settings,
                    "language_hint": settings.get("language") or "auto",
                }
            )
            if second_reader_enabled():
                document, second_metadata, second_notice = _read_again(
                    store.raw_path(page), page, settings, online_result, document
                )
                metadata["second_reader"] = second_metadata
                if second_notice:
                    with lock:
                        result.notices.append(
                            f"{page['original_name']}: {second_notice}"
                        )
            if getattr(online_result, "verification_error", None):
                with lock:
                    result.notices.append(
                        f"{page['original_name']}: the whole-page AI reading "
                        "succeeded, but the independent close-up check was "
                        "unavailable. The page is marked for careful review."
                    )

            with lock:
                store.save_layout_extraction(document, metadata)
                if on_page_saved is not None:
                    on_page_saved(page)
                result.accurate_count += 1
        except Exception as exc:
            message = str(exc) or exc.__class__.__name__
            with lock:
                store.record_ocr_failure(page["id"], message)
                result.failures.append((page["original_name"], message))
        finally:
            with lock:
                completed += 1
                report(completed / total)

    if workers == 1:
        for index, page in enumerate(pages, start=1):
            read_one(index, page)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                pool.submit(read_one, index, page)
                for index, page in enumerate(pages, start=1)
            ]
            for future in futures:
                future.result()
    return result


def other_openai_model(primary_model: str | None) -> str:
    """The OpenAI model the second reader uses: the one the first did not.

    The pair is the quality preset and the everyday preset as the existing
    model selection resolves them, overrides included
    (``MDCS_HIGH_ACCURACY_VLM_MODEL`` and ``MDCS_VLM_MODEL``): a page read
    by one is read again by the other, so the two readings come from
    different models and their disagreement means something.
    """
    quality = select_vlm_model(high_accuracy=True)
    everyday = select_vlm_model(high_accuracy=False)
    return everyday if primary_model == quality else quality


def _read_again(
    image_path: Any,
    page: dict[str, Any],
    settings: dict[str, Any],
    first: Any,
    document: LayoutDocument,
) -> tuple[LayoutDocument, dict[str, Any], str | None]:
    """Read the page a second time with the other OpenAI model and compare.

    Returns the document (marked for review when the readings disagree
    beyond the threshold), the metadata to store beside it — the rate, the
    threshold, the second model — and a notice for the batch when the
    second reading could not be made. The second reading's text is
    compared and then dropped; it is never saved as the page's text.
    """
    model = other_openai_model(
        getattr(first, "model_requested", None) or document.model
    )
    threshold = second_reader_threshold()
    try:
        again = process_manuscript_vlm(
            image_path,
            page_id=page["id"],
            provider="openai",
            model=model,
            high_accuracy=True,
            rotation=settings["rotation"],
            max_long_edge=_AI_MAX_LONG_EDGE,
            timeout_seconds=_AI_TIMEOUT_SECONDS,
            verify_crops=False,
            language_hint=settings.get("language"),
        )
    except VLMError as exc:
        detail = (str(exc) or exc.__class__.__name__)[:400]
        return (
            document,
            {
                "model": model,
                "disagreement": None,
                "threshold": threshold,
                "flagged": False,
                "error": detail,
            },
            "the second reading could not be made "
            f"({detail}); the page was kept from the first reading alone.",
        )
    rate = second_reading_disagreement(
        layout_to_plain_text(document), layout_to_plain_text(again.document)
    )
    document, flagged = annotate_second_reading(
        document, rate=rate, threshold=threshold
    )
    return (
        document,
        {
            "model": getattr(again, "model_returned", None) or model,
            "disagreement": rate,
            "threshold": threshold,
            "flagged": flagged,
            "error": None,
        },
        None,
    )


DEFAULT_READING_SETTINGS: dict[str, Any] = {
    "mode": "Enhanced grayscale",
    "scale": 2.0,
    "rotation": 0,
    # A value from mdcs.vlm.PAGE_LANGUAGES, or free text naming the
    # language. "auto" sends no hint and lets the model read what it sees.
    "language": "auto",
}


def default_reading_settings() -> dict[str, Any]:
    """The same defaults the Import & Review reading options start from."""
    return dict(DEFAULT_READING_SETTINGS)


ReadingScope = Literal["unread", "not-accurate", "cross-check", "all"]


def pages_needing_reading(
    store: ProjectStore,
    *,
    batch_id: str | None = None,
    scope: ReadingScope = "not-accurate",
) -> list[dict[str, Any]]:
    """Select the batch pages a reading run should cover, in page order.

    ``unread`` uses the explicit ``has_reading`` provenance boundary: only
    pages with no reading artifact at all. ``not-accurate`` additionally
    includes pages left over from the retired offline reader, because those
    still need an accurate transcription; saved AI readings are left alone.
    ``cross-check`` is the final quality sweep: unread or non-AI pages plus
    AI readings that still show unclear or flagged text, skipping pages a
    reviewer marked source-checked. ``all`` re-reads every page.
    """
    if scope == "cross-check":
        # Imported lazily: cross_check needs layout artifacts this module
        # never touches, and only this scope pays that cost.
        from mdcs.cross_check import pages_needing_cross_check

        return pages_needing_cross_check(store, batch_id)
    selected: list[dict[str, Any]] = []
    for page in store.pages(batch_id):
        status = store.layout_status(page["id"])
        if scope == "unread" and status["has_reading"]:
            continue
        if scope == "not-accurate" and status["provider"] in ACCURATE_AI_PROVIDERS:
            continue
        selected.append(page)
    return selected
