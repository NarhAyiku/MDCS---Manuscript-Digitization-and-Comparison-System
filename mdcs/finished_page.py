"""The finished page of a manuscript batch, to be seen beside its photograph.

The manuscript studio showed a reading two ways — the editor, and a flowed
HTML preview — and neither was the page the book is set to. The finished
page existed only in the Export downloads, and those were set by a
different, A4 flow. So the person correcting a page could not see what
their photograph had become until they downloaded it (owner's review,
2026-10-17). This module builds the finished copy of a batch with the
same planner the book uses (``mdcs.page_facsimile`` through
``mdcs.complete_book_export``), hands back one page of it as an image, and
measures that page against its photograph, so Import & Review can show
the finished page beside the original and Export can hand out the same
pages.

Nothing here is Streamlit: the studio keeps the copy in its session, keyed
by the batch's stamp, and asks again only when a reading or a correction
has changed.
"""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass, field
from typing import Any

from mdcs import fidelity
from mdcs.complete_book import build_book_draft
from mdcs.complete_book_export import (
    complete_book_docx_bytes,
    complete_book_pdf_bytes,
)
from mdcs.core import ProjectStore
from mdcs.layout import LayoutDocument


@dataclass(frozen=True)
class FinishedBatch:
    """One batch set as a book: its PDF and where each page landed in it."""

    batch_id: str
    stamp: str
    pdf: bytes = field(repr=False)
    page_map: dict[str, int]

    def has(self, page_id: str) -> bool:
        return page_id in self.page_map

    def page_png(self, page_id: str, *, scale: float = 1.5) -> bytes | None:
        """The finished page as a PNG, or None when the page is not in the
        book (no reading yet)."""
        index = self.page_map.get(page_id)
        if index is None:
            return None
        return fidelity.image_png_bytes(
            fidelity.render_pdf_page(self.pdf, int(index), scale=scale)
        )


def batch_stamp(store: ProjectStore, batch_id: str) -> str:
    """What the finished copy depends on: the pages, in order, and each
    one's effective reading. Any change to a reading or a correction
    changes the stamp, and the copy is built again."""
    digest = hashlib.sha256()
    for page in store.pages(batch_id):
        digest.update(str(page["id"]).encode("utf-8"))
        status = store.layout_status(page["id"])
        if not status.get("has_reading"):
            digest.update(b"|unread")
            continue
        document = store.effective_layout(page["id"])
        digest.update(document.model_dump_json().encode("utf-8"))
    return digest.hexdigest()


def build_finished_batch(store: ProjectStore, batch_id: str | None = None) -> FinishedBatch:
    """The batch set as a book, by the same planner the book uses."""
    batch_id = batch_id or store.active_batch_id()
    stamp = batch_stamp(store, batch_id)
    draft = build_book_draft(store, batch_id)
    page_map: dict[str, int] = {}
    pdf = complete_book_pdf_bytes(draft, page_map=page_map)
    return FinishedBatch(batch_id=batch_id, stamp=stamp, pdf=pdf, page_map=page_map)


def finished_docx(store: ProjectStore, batch_id: str | None = None) -> bytes:
    """The same batch as a Word file, with the printed line endings kept."""
    return complete_book_docx_bytes(build_book_draft(store, batch_id or store.active_batch_id()))


def reading_sets_lines(document: LayoutDocument) -> bool:
    """True when the reading can be set line for line: it carries printed
    lines and the photograph's measured lines, and they agree in count for
    at least one block."""
    geometry = document.geometry
    if geometry is None:
        return False
    for block in document.blocks:
        if block.lines and len(geometry.lines.get(block.id, [])) == len(block.lines):
            return True
    return False


def page_fidelity(
    store: ProjectStore, page: dict[str, Any], png: bytes
) -> fidelity.PageFidelity | None:
    """The finished page measured against its photograph, or None when
    the photograph cannot be read."""
    try:
        photo = fidelity.measure_bytes(store.raw_path(page).read_bytes())
    except (OSError, ValueError):
        return None
    with io.BytesIO(png) as handle:
        from PIL import Image

        with Image.open(handle) as image:
            image.load()
            finished = fidelity.measure_image(image)
    return fidelity.compare(photo, finished)


__all__ = [
    "FinishedBatch",
    "batch_stamp",
    "build_finished_batch",
    "finished_docx",
    "page_fidelity",
    "reading_sets_lines",
]
