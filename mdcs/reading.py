"""UI-independent batch page reading.

This module owns the per-page reading pipeline shared by the Streamlit
Import & Review page and the command-line batch reader.  It performs local
preprocessing and Tesseract OCR for every page, then optionally requests the
accurate structured AI reading.  It preserves the established safety rules:

- a transient AI failure is retried with a growing pause before any rough
  fallback is written;
- an accurate-AI failure never replaces a saved AI extraction with a rough
  draft;
- a rough rebuild never overwrites a saved AI extraction without an explicit
  override;
- one failed page does not stop the remaining pages, except when the AI
  service reports a failure that is certain to break every page (exhausted
  credits, rejected API key) — then the rest of the batch is left unread
  instead of being flooded with rough fallback drafts.

Callers provide optional callbacks for progress display; this module never
imports Streamlit.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Sequence

from mdcs.core import (
    ProjectStore,
    preprocess_image,
    run_tesseract_ocr,
)
from mdcs.layout import ACCURATE_AI_PROVIDERS, layout_from_plain_text
from mdcs.vlm import (
    VLMConfigurationError,
    VLMError,
    VLMImageError,
    process_manuscript_vlm,
)

# A transient AI failure (network drop, rate limit, malformed response) is
# retried this many times with a growing pause before the page is allowed to
# fall back to a rough local draft. Mirrors mdcs.reference_reading.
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

ReadingMode = Literal["accurate_ai", "rough_local"]
ProgressCallback = Callable[[float, str | None], None]
PageSavedCallback = Callable[[dict[str, Any]], None]


@dataclass
class ReadingBatchResult:
    accurate_count: int = 0
    rough_count: int = 0
    fallback_count: int = 0
    failures: list[tuple[str, str]] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    # Set when the AI service rejected the run outright (exhausted credits,
    # bad API key): the remaining pages are left unread instead of being
    # filled with rough fallback drafts that would all need re-reading.
    abort_reason: str | None = None


def read_pages(
    store: ProjectStore,
    pages: Sequence[dict[str, Any]],
    settings: dict[str, Any],
    *,
    reading_mode: ReadingMode,
    allow_rough_overwrite: bool = False,
    progress: ProgressCallback | None = None,
    on_page_saved: PageSavedCallback | None = None,
    workers: int = 1,
) -> ReadingBatchResult:
    """Read the given pages, optionally several at a time.

    ``workers`` selects how many pages are in flight at once. The heavy
    stages (image preparation, Tesseract, and the AI service round-trips)
    run concurrently; every ProjectStore read and write, every result
    mutation, and every callback runs under one shared lock, because the
    project manifest is a single read-modify-write JSON document and the
    callbacks are not required to be thread-safe.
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
    # have not started yet are then skipped untouched — no rough fallback is
    # written over their unread state — so one dead account cannot turn a
    # whole batch into garbled Tesseract drafts.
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
            if reading_mode == "accurate_ai" and abort.is_set():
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
                    f"Improving page {index} of {total}…",
                )
                previous_document = store.load_layout_extraction(page["id"])
            if (
                reading_mode == "rough_local"
                and previous_document is not None
                and previous_document.provider in ACCURATE_AI_PROVIDERS
                and not allow_rough_overwrite
            ):
                with lock:
                    result.notices.append(
                        f"{page['original_name']}: the existing AI reading "
                        "was kept. Confirm replacement before rebuilding a "
                        "rough local draft."
                    )
                return
            image_settings = preprocess_image(
                store.raw_path(page),
                store.processed_path(page["id"]),
                mode=settings["mode"],
                scale=settings["scale"],
                rotation=settings["rotation"],
                preview_destination=store.cleaned_image_path(page["id"]),
            )
            local_result = run_tesseract_ocr(
                store.processed_path(page["id"]),
                language=settings["language"],
                page_segmentation_mode=settings["page_segmentation_mode"],
            )
            with lock:
                store.save_ocr(
                    page["id"],
                    local_result,
                    {
                        **image_settings,
                        "language": settings["language"],
                        "page_segmentation_mode": settings[
                            "page_segmentation_mode"
                        ],
                    },
                )

            local_warning = (
                "Rough local draft: this reading is only an offline backup. "
                "Expect mistakes in punctuation, Akan/Twi characters, line "
                "order, and damaged areas."
            )
            document = layout_from_plain_text(
                page_id=page["id"],
                source_sha256=page["sha256"],
                text=local_result.text,
                warning=local_warning,
            )
            metadata: dict[str, Any] = {
                "provider": "local_tesseract",
                "image_settings": image_settings,
                "requested_mode": reading_mode,
                "fallback_used": False,
            }
            save_document = True
            reading_succeeded = reading_mode == "rough_local"

            if reading_mode == "accurate_ai":
                with lock:
                    report(
                        (index - 0.35) / total,
                        (
                            f"Reading page {index} of {total} at full "
                            "detail…"
                        ),
                    )
                def read_accurately():
                    """Call the AI service, retrying transient failures.

                    Configuration and unusable-image errors are never
                    retried; batch-fatal errors (dead key, exhausted
                    credits) are raised immediately so the run can stop.
                    """
                    last_error: VLMError | None = None
                    for attempt in range(1, _AI_ATTEMPTS_PER_PAGE + 1):
                        try:
                            # The photograph is auto-straightened on the way
                            # in, so a tilted or sideways page is scanned
                            # level. The close-up crop verification pass is
                            # intentionally off: whole pages are read in one
                            # piece instead of being cut up.
                            return process_manuscript_vlm(
                                store.raw_path(page),
                                page_id=page["id"],
                                high_accuracy=True,
                                rotation=settings["rotation"],
                                max_long_edge=_AI_MAX_LONG_EDGE,
                                timeout_seconds=_AI_TIMEOUT_SECONDS,
                                verify_crops=False,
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
                    document = online_result.document
                    if document.source_sha256 != page["sha256"]:
                        # HEIC/AVIF uploads keep the original file's digest
                        # as their manifest identity while the stored image
                        # is a re-encoded JPEG, so the pipeline's file hash
                        # legitimately differs. The reading was made from
                        # this page's stored image; carry the manifest
                        # identity so the save-boundary guard recognizes it.
                        # The stored-file hash remains in the metadata.
                        document = document.model_copy(
                            update={"source_sha256": page["sha256"]}
                        )
                    metadata = online_result.metadata()
                    metadata.update(
                        {
                            "requested_mode": reading_mode,
                            "fallback_used": False,
                        }
                    )
                    reading_succeeded = True
                    if getattr(online_result, "verification_error", None):
                        with lock:
                            result.notices.append(
                                f"{page['original_name']}: the whole-page "
                                "AI reading succeeded, but the independent "
                                "close-up check was unavailable. The page is "
                                "marked for careful review."
                            )
                except VLMError as exc:
                    reading_succeeded = False
                    error_detail = (
                        str(exc) or exc.__class__.__name__
                    )[:400]
                    if getattr(exc, "batch_fatal", False):
                        with lock:
                            trip_abort(error_detail)
                    if (
                        previous_document is not None
                        and previous_document.provider in ACCURATE_AI_PROVIDERS
                    ):
                        save_document = False
                        with lock:
                            result.failures.append(
                                (
                                    page["original_name"],
                                    "The accurate AI reading failed "
                                    f"({error_detail}). The previous AI "
                                    "reading was kept; no rough draft "
                                    "replaced it.",
                                )
                            )
                    else:
                        metadata.update(
                            {
                                "requested_mode": reading_mode,
                                "fallback_used": True,
                                "ai_error_type": exc.__class__.__name__,
                                "ai_error_detail": error_detail,
                            }
                        )
                        document = document.model_copy(
                            update={
                                "warnings": [
                                    *document.warnings,
                                    "Accurate AI reading failed "
                                    f"({error_detail}). The text shown is a "
                                    "rough local fallback and should not be "
                                    "treated as a finished transcription.",
                                ]
                            }
                        )
                        with lock:
                            result.fallback_count += 1
                            result.failures.append(
                                (
                                    page["original_name"],
                                    "The accurate AI reading failed "
                                    f"({error_detail}). A rough local "
                                    "fallback is shown so work is not lost; "
                                    "retry the accurate reading before "
                                    "proofreading it.",
                                )
                            )

            if save_document:
                with lock:
                    store.save_layout_extraction(document, metadata)
                    if on_page_saved is not None:
                        on_page_saved(page)

            if reading_succeeded:
                with lock:
                    if reading_mode == "accurate_ai":
                        result.accurate_count += 1
                    else:
                        result.rough_count += 1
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


DEFAULT_READING_SETTINGS: dict[str, Any] = {
    "mode": "Enhanced grayscale",
    "scale": 2.0,
    "rotation": 0,
    "language": "eng",
    "page_segmentation_mode": 3,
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
    includes pages whose only reading is a rough local draft, because those
    still need an accurate transcription; saved AI readings are left alone.
    ``cross-check`` is the final quality sweep: rough or unread pages plus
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
