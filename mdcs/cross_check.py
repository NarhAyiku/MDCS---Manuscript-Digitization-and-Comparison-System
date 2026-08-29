"""Select the batch pages that deserve one last accurate AI pass.

The cross check is a final quality sweep over a batch: every page is
inspected locally for free, and only the pages that were not done well are
sent back to the AI service. A page is "not done well" when any of these
saved signals is present:

- it has no reading at all;
- its only reading is a rough local draft (including AI-failure fallbacks);
- its recorded independent close-up check failed;
- the text the reviewer currently sees still contains ``⟦unclear⟧`` markers
  or sections the close-up check flagged as disputed, unclear, or cropped.

Pages a reviewer marked source-checked are never selected: a human has
certified that exact saved version, so no credit should be spent on it.
Detection reads only saved project artifacts — building the selection never
contacts the AI service.
"""

from __future__ import annotations

from typing import Any

from mdcs.core import ProjectStore
from mdcs.layout import ACCURATE_AI_PROVIDERS
from mdcs.reverify import verification_error

UNCLEAR_MARKER = "⟦unclear⟧"
_FLAGGED_STATUSES = frozenset({"disputed", "unclear", "cropped_or_missing"})


def cross_check_reasons(store: ProjectStore, page_id: str) -> list[str]:
    """Why this page needs another AI pass; empty when it was done well."""
    if store.is_page_source_checked(page_id):
        return []
    status = store.layout_status(page_id)
    if not status["has_reading"]:
        return ["it has not been read yet"]
    if status["provider"] not in ACCURATE_AI_PROVIDERS:
        return ["its only reading is a rough local draft"]

    reasons: list[str] = []
    if verification_error(store, page_id):
        reasons.append("its independent close-up check failed")
    # The effective layout is what the reviewer currently sees: a human
    # correction that already resolved an unclear passage clears the page.
    document = store.effective_layout(page_id)
    unclear_count = sum(
        1 for block in document.blocks if UNCLEAR_MARKER in block.text
    )
    if unclear_count:
        reasons.append(
            f"{unclear_count} section(s) still contain {UNCLEAR_MARKER} text"
        )
    flagged_count = sum(
        1
        for block in document.blocks
        if block.verification_status in _FLAGGED_STATUSES
    )
    if flagged_count:
        reasons.append(
            f"{flagged_count} section(s) were flagged by the close-up check"
        )
    return reasons


def pages_needing_cross_check(
    store: ProjectStore,
    batch_id: str | None = None,
) -> list[dict[str, Any]]:
    """Batch pages that need one last AI pass, in page order."""
    return [
        page
        for page in store.pages(batch_id)
        if cross_check_reasons(store, page["id"])
    ]
