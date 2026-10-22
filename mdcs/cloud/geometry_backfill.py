"""Measure the printed lines of pages that were read before the measuring existed.

Every page read since 2026-10-17 carries its line geometry: where each
printed line sits on the photograph, measured by ``mdcs.line_geometry`` on
the frame the reader saw. Pages read before then — every page of the
owner's books read in September and early October 2026 — carry the
reader's boxes and words but no lines, and the finished page re-wraps
their words at the book's measure. Measuring them now costs nothing: the
stored page image is the same frame, scaled, and the measurement is local.
With the lines measured, the planner deals the reader's words onto them
(``mdcs.page_facsimile.fit_words_to_lines``), and an old reading is set
line for line like a new one — without italics, which only a reader can
see, and without a single paid call (owner, 2026-10-22).

The pass runs where the book is prepared, before the content stamp is
taken, so the stamp covers the measured pages; a page it cannot measure
is left as it was and counted, never failed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from mdcs.cloud import db, objects
from mdcs.layout import LayoutDocument


@dataclass
class BackfillReport:
    """What a pass over one book did."""

    measured: int = 0
    already: int = 0
    unmeasurable: int = 0
    failed: list[str] = field(default_factory=list)

    def summary(self) -> str:
        parts = [f"{self.measured} measured", f"{self.already} already had lines"]
        if self.unmeasurable:
            parts.append(f"{self.unmeasurable} could not be measured")
        if self.failed:
            parts.append(f"{len(self.failed)} failed")
        return ", ".join(parts)


def _as_document(value: Any) -> LayoutDocument | None:
    if value in (None, "", {}):
        return None
    if isinstance(value, (str, bytes)):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    if not isinstance(value, dict):
        return None
    try:
        return LayoutDocument.model_validate(value)
    except ValueError:
        return None


def needs_geometry(document: LayoutDocument | None) -> bool:
    """Whether the reading has boxes to measure within and no lines yet —
    or lines found another way than the measuring now finds them
    (``GEOMETRY_METHOD``), as the workers did before the lines were found
    over the whole column (2026-10-22)."""
    from mdcs.line_geometry import GEOMETRY_METHOD

    if document is None:
        return False
    if document.geometry is not None:
        return document.geometry.method != GEOMETRY_METHOD
    return any(block.bounding_box is not None for block in document.blocks)


def measure_document_from_image(data: bytes, document: LayoutDocument) -> LayoutDocument | None:
    """The document with its lines measured on the page image, or None
    when the image yields no lines."""
    from mdcs.line_geometry import measure_document_bytes

    measured = measure_document_bytes(data, document)
    return measured if measured.geometry is not None else None


def backfill_book_geometry(
    book_id: str,
    *,
    rows: list[Mapping[str, Any]] | None = None,
    fetch: Callable[[str], bytes | None] | None = None,
    save: Callable[[str, int, dict], None] | None = None,
) -> BackfillReport:
    """Measure every page of the book that still lacks its line geometry.

    ``rows``, ``fetch`` and ``save`` are the database rows, the image
    fetcher and the writer, replaceable for tests; by default the pages
    come from the database, the images from the object store, and each
    measured reading is written back in place of the old one.
    """
    report = BackfillReport()
    rows = db.pages_in_order(book_id) if rows is None else rows
    fetch = fetch or (lambda key: objects.get_whole(key))
    save = save or (lambda book, number, doc: db.update_page_document(book, number, doc))
    for row in rows:
        document = _as_document(row.get("document"))
        if document is None:
            continue
        if not needs_geometry(document):
            report.already += 1
            continue
        number = int(row["page_number"])
        key = str(row.get("image_key") or "")
        try:
            data = fetch(key) if key else None
            if not data:
                report.unmeasurable += 1
                continue
            measured = measure_document_from_image(data, document)
            if measured is None:
                report.unmeasurable += 1
                continue
            save(book_id, number, measured.model_dump(mode="json"))
            report.measured += 1
        except Exception as exc:  # noqa: BLE001 - one page's trouble is not the book's
            report.failed.append(f"page {number}: {exc}"[:200])
    return report


__all__ = [
    "BackfillReport",
    "backfill_book_geometry",
    "measure_document_from_image",
    "needs_geometry",
]
