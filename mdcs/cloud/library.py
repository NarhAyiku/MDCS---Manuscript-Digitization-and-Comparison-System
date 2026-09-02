"""What a person does to a book once the pipeline has read it.

Two things, and both are the person's rather than the pipeline's.

**Correcting a page.** The reader writes ``⟦unclear⟧`` where it could not
make out a word, and never guesses. Somebody who can read the photograph
can. Their corrected reading is saved *beside* the reader's — in
``mdcs_pages.correction``, never over ``mdcs_pages.document`` — so the
reader's text is always there to go back to, and the finished book is built
from the correction wherever one exists. A page nobody has corrected exports
exactly as before: every ``⟦unclear⟧`` becomes a visible ``[...]`` in the
Word and PDF editions, so the book can leave the pipeline with its gaps
shown rather than waiting for them all to be filled.

**Removing a book.** A book is rows in the database and objects in the
bucket: the uploads, the rendered page images, the upload's own markers.
Removing it takes both. The objects go first, so that a bucket that refuses
leaves a book still listed and still deletable, rather than a set of
photographs with no book left to find them by. Nothing is kept anywhere —
this is the one deletion in MDCS that is not recoverable, and the
confirmation that leads here says so.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from mdcs.cloud import db, objects
from mdcs.layout import (
    LayoutDocument,
    apply_document_edits,
    document_fingerprint,
    layout_to_plain_text,
)

#: What the reader writes where it could not make out the text. The same
#: pattern ``mdcs.complete_book`` turns into ``[...]`` in the finished book.
UNCLEAR_MARKER = re.compile(r"⟦\s*unclear\s*⟧", re.IGNORECASE)

#: The word for each kind of block, as the editor labels it.
_KIND_WORDS = {
    "page_header": "Heading",
    "page_number": "Page number",
    "body_paragraph": "Paragraph",
    "special_passage": "Set-off passage",
    "footnote": "Footnote",
    "overlay_fragment": "Reconstructed fragment",
}


class LibraryError(RuntimeError):
    """Raised when a book or page cannot be acted on as asked."""


class CorrectionError(LibraryError):
    """Raised when a page has nothing that can be corrected."""


@dataclass(frozen=True)
class EditableBlock:
    """One block of a page as the editor shows it."""

    id: str
    kind: str
    title: str
    text: str
    needs_review: bool
    note: str | None
    label: str | None


@dataclass(frozen=True)
class SavedCorrection:
    """What a save left behind."""

    text: str
    unclear_count: int
    #: False when what was typed matched what was already stored, in which
    #: case nothing was written and no correction was manufactured out of
    #: an unchanged page.
    changed: bool


@dataclass(frozen=True)
class RemovedBook:
    book_id: str
    title: str
    pages: int
    objects_removed: int


def _parse(value: Any, *, what: str) -> LayoutDocument | None:
    """A LayoutDocument out of a ``jsonb`` column, whatever the driver did.

    Tolerant of the column arriving as text or as a parsed object, as
    ``mdcs.cloud.store_adapter`` is, and strict about everything else: a
    reading that cannot be validated is a defect to say so about, not a page
    to quietly treat as unread.
    """
    if value in (None, "", {}):
        return None
    if isinstance(value, (str, bytes)):
        try:
            value = json.loads(value)
        except ValueError as exc:
            raise CorrectionError(f"The {what} is not readable JSON.") from exc
    if not isinstance(value, dict):
        raise CorrectionError(
            f"The {what} is of an unexpected shape ({type(value).__name__})."
        )
    try:
        return LayoutDocument.model_validate(value)
    except ValueError as exc:
        raise CorrectionError(
            f"The {what} does not match the structured page format: {exc}"
        ) from exc


def page_documents(
    row: Mapping[str, Any],
) -> tuple[LayoutDocument | None, LayoutDocument | None]:
    """The reader's document and the person's correction, either or both."""
    return (
        _parse(row.get("document"), what="reading"),
        _parse(row.get("correction"), what="correction"),
    )


def still_unclear(text: str) -> bool:
    """Whether a block's text still carries a mark the reader left."""
    return bool(UNCLEAR_MARKER.search(text))


def unclear_blocks(document: LayoutDocument) -> int:
    """How many blocks are still marked for review.

    This is the number the worker wrote into ``unclear_count`` when it read
    the page, computed the same way, so a corrected page's count means the
    same thing as an uncorrected one's.
    """
    return sum(1 for block in document.blocks if block.needs_review)


def editable_blocks(document: LayoutDocument) -> list[EditableBlock]:
    """The blocks a person may edit, in reading order, each with a title.

    The order and the selection are those of :func:`layout_to_plain_text`,
    so the editor shows the same pieces the viewer's text was made of. A
    kind that occurs once is titled by its word alone; one that occurs more
    than once is numbered, so "Paragraph 3" can be found on the photograph.
    """
    ordered = [
        block
        for block in sorted(document.blocks, key=lambda item: (item.order, item.id))
        if not (block.reconstructed and not block.accepted)
    ]
    totals: dict[str, int] = {}
    for block in ordered:
        totals[block.kind] = totals.get(block.kind, 0) + 1
    seen: dict[str, int] = {}
    result: list[EditableBlock] = []
    for block in ordered:
        seen[block.kind] = seen.get(block.kind, 0) + 1
        word = _KIND_WORDS.get(block.kind, "Text")
        title = f"{word} {seen[block.kind]}" if totals[block.kind] > 1 else word
        result.append(
            EditableBlock(
                id=block.id,
                kind=block.kind,
                title=title,
                text=block.text,
                needs_review=bool(block.needs_review),
                note=block.note,
                label=block.label,
            )
        )
    return result


def build_correction(
    reading: LayoutDocument,
    values: Mapping[str, str],
    *,
    previous: LayoutDocument | None = None,
    confirmed: Iterable[str] = (),
) -> LayoutDocument:
    """The corrected document, from what the person typed.

    Edits are applied on top of the previous correction when there is one,
    so a second visit to a page carries the first visit's fixes. A block
    the person changed stops being marked for review once no ``⟦unclear⟧``
    is left in it; a block they did not touch keeps the reader's mark,
    because nothing about it has been checked. ``confirmed`` names blocks
    the person looked at and found right as they stand — those lose their
    mark without a change of text.
    """
    base = previous or reading
    known = {block.id for block in base.blocks}
    unknown = sorted(set(values) - known)
    if unknown:
        raise CorrectionError(
            f"The page has no section called {unknown[0]!r}. The reading "
            "may have been replaced since the editor was opened."
        )
    confirmed_ids = {str(item) for item in confirmed} & known
    edited = apply_document_edits(base, values)
    blocks = []
    for before, after in zip(base.blocks, edited.blocks):
        changed = before.id in values and after.text != before.text
        if changed:
            blocks.append(
                after.model_copy(
                    update={"needs_review": still_unclear(after.text)}
                )
            )
        elif before.id in confirmed_ids and before.needs_review:
            blocks.append(
                after.model_copy(
                    update={
                        "needs_review": False,
                        "verification_status": "confirmed",
                    }
                )
            )
        else:
            blocks.append(after)
    return edited.model_copy(
        update={
            "blocks": blocks,
            # Whatever the base was, the correction descends from the
            # reader's document, and says so.
            "source_extraction_id": reading.extraction_id,
        }
    )


def save_page_correction(
    book_id: str,
    page_number: int,
    values: Mapping[str, str],
    *,
    confirmed: Iterable[str] = (),
) -> SavedCorrection:
    """Save what the person typed for one page, if it changed anything."""
    row = db.get_page(book_id, int(page_number))
    if row is None:
        raise CorrectionError("This page is no longer in the book.")
    if str(row.get("status") or "") != "done":
        raise CorrectionError(
            "This page has no reading to correct. A page that could not be "
            "read can be tried again from the book's own controls."
        )
    reading, previous = page_documents(row)
    if reading is None:
        raise CorrectionError(
            "This page's reading has no sections to edit."
        )
    corrected = build_correction(
        reading, values, previous=previous, confirmed=confirmed
    )
    baseline = previous or reading
    if document_fingerprint(corrected) == document_fingerprint(baseline):
        return SavedCorrection(
            text=layout_to_plain_text(baseline),
            unclear_count=unclear_blocks(baseline),
            changed=False,
        )
    text = layout_to_plain_text(corrected)
    count = unclear_blocks(corrected)
    db.save_page_correction(
        book_id=book_id,
        page_number=int(page_number),
        text=text,
        document=corrected.model_dump(mode="json"),
        unclear_count=count,
    )
    return SavedCorrection(text=text, unclear_count=count, changed=True)


def discard_page_correction(book_id: str, page_number: int) -> int:
    """Set a page's correction aside and return the reader's unclear count.

    Idempotent: a page with no correction is left as it is.
    """
    row = db.get_page(book_id, int(page_number))
    if row is None:
        raise CorrectionError("This page is no longer in the book.")
    reading, previous = page_documents(row)
    count = unclear_blocks(reading) if reading is not None else 0
    if previous is None:
        return count
    db.clear_page_correction(
        book_id=book_id, page_number=int(page_number), unclear_count=count
    )
    return count


def remove_book(book_id: str) -> RemovedBook:
    """Delete a book: its stored files first, then its rows.

    In that order on purpose. If the bucket refuses, the book is still
    listed and can be deleted again once the bucket answers; the reverse
    order would leave photographs in storage with no record naming them.
    An object-store failure is allowed to propagate, and says which key
    was refused.
    """
    book = db.get_book(book_id)
    if book is None:
        raise LibraryError("This book is not in the pipeline any more.")
    title = str(book.get("title") or "Untitled book")
    pages = db.book_progress(book_id).total
    removed = objects.delete_prefix(objects.book_prefix(book_id))
    db.delete_book(book_id)
    return RemovedBook(
        book_id=book_id, title=title, pages=pages, objects_removed=removed
    )


__all__ = [
    "UNCLEAR_MARKER",
    "CorrectionError",
    "EditableBlock",
    "LibraryError",
    "RemovedBook",
    "SavedCorrection",
    "build_correction",
    "discard_page_correction",
    "editable_blocks",
    "page_documents",
    "remove_book",
    "save_page_correction",
    "still_unclear",
    "unclear_blocks",
]
