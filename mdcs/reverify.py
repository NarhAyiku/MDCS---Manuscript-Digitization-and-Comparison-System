"""Retry the independent close-up check for saved AI readings.

The accurate reading pipeline treats a close-up verification failure as
non-fatal: the whole-page reading is kept and the page is flagged for
careful review (EL-042). Re-reading such a page would repeat the whole
extraction — slower, costlier, and it discards nothing that was wrong.
This module instead re-runs only the verification pass against the saved
document and updates the stored verification record in place.

Safety rules preserved:

- only pages whose active extraction is an AI reading with a recorded
  verification error are eligible;
- a failed retry changes nothing — the saved reading and its metadata
  stay exactly as they were;
- verification annotations remain review-only; canonical text never
  changes, so an existing human correction keeps its source extraction
  and is not marked stale.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from mdcs.core import ProjectStore
from mdcs.vlm import VLMError, verify_document_crops_vlm


def _extraction_metadata(store: ProjectStore, page_id: str) -> dict[str, Any]:
    path = store.layout_extracted_path(page_id)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    metadata = raw.get("metadata")
    return metadata if isinstance(metadata, dict) else {}


def verification_error(store: ProjectStore, page_id: str) -> str | None:
    """The recorded close-up failure for the page's active extraction."""
    metadata = _extraction_metadata(store, page_id)
    verification = metadata.get("verification")
    if not isinstance(verification, dict):
        return None
    error = verification.get("error")
    return str(error) if error else None


def pages_needing_reverify(
    store: ProjectStore,
    batch_id: str | None = None,
) -> list[dict[str, Any]]:
    """Batch pages whose saved AI reading has a failed close-up check."""
    selected = []
    for page in store.pages(batch_id):
        status = store.layout_status(page["id"])
        if status["provider"] != "openai":
            continue
        if verification_error(store, page["id"]):
            selected.append(page)
    return selected


def reverify_page(
    store: ProjectStore,
    page_id: str,
    *,
    attempts: int = 2,
    verify: Callable[..., Any] = verify_document_crops_vlm,
) -> dict[str, Any]:
    """Re-run only the close-up check for one saved AI reading.

    Returns a summary dict with ``ok``, ``error``, and crop counts. On
    failure the stored artifact is left untouched.
    """
    page = store.get_page(page_id)
    document = store.load_layout_extraction(page_id)
    if document is None or document.provider != "openai":
        return {"ok": False, "error": "The page has no saved AI reading."}
    metadata = _extraction_metadata(store, page_id)
    rotation = 0
    image_settings = metadata.get("image_settings")
    if isinstance(image_settings, dict):
        try:
            rotation = int(image_settings.get("rotation", 0))
        except (TypeError, ValueError):
            rotation = 0

    last_error: str | None = None
    for _ in range(max(1, attempts)):
        try:
            verification = verify(
                store.raw_path(page),
                document,
                model=metadata.get("model_requested"),
                image_detail=metadata.get("image_detail", "original"),
                reasoning_effort=metadata.get("reasoning_effort", "medium"),
                rotation=rotation,
            )
        except VLMError as exc:
            last_error = str(exc)
            continue
        updated_metadata = {
            **metadata,
            "verification": {
                "response_id": verification.response_id,
                "request_fingerprint": verification.request_fingerprint,
                "prompt_version": verification.prompt_version,
                "prompt_sha256": verification.prompt_sha256,
                "schema_sha256": verification.schema_sha256,
                "usage": verification.usage,
                "summary": verification.summary,
                "crop_count": len(verification.crop_sha256),
                "crop_sha256": list(verification.crop_sha256),
                "error": None,
                "retried": True,
            },
        }
        store.save_layout_extraction(verification.document, updated_metadata)
        return {
            "ok": True,
            "error": None,
            "crop_count": len(verification.crop_sha256),
            "summary": dict(verification.summary),
        }
    return {"ok": False, "error": last_error or "Verification failed."}
