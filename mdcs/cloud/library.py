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
from typing import Any, Iterable, Mapping, Sequence

from mdcs.cloud import db, objects
from mdcs.layout import (
    LayoutDocument,
    apply_document_edits,
    document_fingerprint,
    join_printed_lines,
    keep_agreeing_lines,
    layout_to_plain_text,
    printed_lines,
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
    #: The block as printed, one string per line, when the reader gave
    #: its lines and they still add up to ``text``; None otherwise. The
    #: editor shows such a block one line per line and saves the lines
    #: back, so the printed line endings survive a correction.
    lines: list[str] | None = None

    @property
    def lines_text(self) -> str:
        """What the editor's box holds: the lines, one per line, or the
        text whole when the reader gave no lines."""
        return "\n".join(self.lines) if self.lines else self.text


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
        document = LayoutDocument.model_validate(value)
    except ValueError as exc:
        raise CorrectionError(
            f"The {what} does not match the structured page format: {exc}"
        ) from exc
    # Lines that no longer add up to their block's text are not the
    # page's lines any more; dropped here, so the editor never offers
    # them and the finished page is never set from them.
    return keep_agreeing_lines(document)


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
                lines=printed_lines(block.lines, block.text) if block.lines else None,
            )
        )
    return result


def clean_printed_lines(raw: str | Sequence[str]) -> list[str]:
    """The printed lines a person typed, one per line, blank lines dropped.

    ``raw`` is the editor's box — one string with a newline between
    lines — or lines already split. A changed count is allowed: the
    finished page places however many lines there are from the block's
    box.
    """
    pieces = raw.split("\n") if isinstance(raw, str) else list(raw)
    return [str(piece).strip() for piece in pieces if str(piece).strip()]


def text_of_lines(kind: str, lines: Sequence[str]) -> str:
    """The block's text the printed lines make.

    A set-off passage keeps its lines as lines (its text is the lines
    joined with newlines, as the reader gives it); any other block is
    prose, in which a wrap becomes a space and a word broken at a line's
    end is joined back (``join_printed_lines``, the same rule the
    manuscript editor applies).
    """
    if kind == "special_passage":
        return "\n".join(lines)
    return join_printed_lines(lines)


def build_correction(
    reading: LayoutDocument,
    values: Mapping[str, str],
    *,
    previous: LayoutDocument | None = None,
    confirmed: Iterable[str] = (),
    lines: Mapping[str, str | Sequence[str]] | None = None,
) -> LayoutDocument:
    """The corrected document, from what the person typed.

    Edits are applied on top of the previous correction when there is one,
    so a second visit to a page carries the first visit's fixes. A block
    the person changed stops being marked for review once no ``⟦unclear⟧``
    is left in it; a block they did not touch keeps the reader's mark,
    because nothing about it has been checked. ``confirmed`` names blocks
    the person looked at and found right as they stand — those lose their
    mark without a change of text.

    ``lines`` holds the blocks edited line by line: the printed lines the
    person typed, one per line. For those, the text is what the lines make
    (``text_of_lines``) and the lines are saved with it, so the printed
    line endings survive the correction; what ``values`` says for such a
    block is ignored. A block edited whole, through ``values`` alone,
    keeps its lines only while they still add up to the new text.
    """
    base = previous or reading
    known = {block.id for block in base.blocks}
    typed_lines: dict[str, list[str]] = {
        str(block_id): clean_printed_lines(raw)
        for block_id, raw in (lines or {}).items()
    }
    unknown = sorted((set(values) | set(typed_lines)) - known)
    if unknown:
        raise CorrectionError(
            f"The page has no section called {unknown[0]!r}. The reading "
            "may have been replaced since the editor was opened."
        )
    texts = dict(values)
    for block in base.blocks:
        if block.id not in typed_lines:
            continue
        kept = typed_lines[block.id]
        if kept and kept == (printed_lines(block.lines, block.text) if block.lines else None):
            # The same lines as before make the same text as before; the
            # reader's own spacing and hyphens are not rewritten.
            texts[block.id] = block.text
        else:
            texts[block.id] = text_of_lines(block.kind, kept)
    values = texts
    confirmed_ids = {str(item) for item in confirmed} & known
    edited = apply_document_edits(base, values)
    blocks = []
    for before, after in zip(base.blocks, edited.blocks):
        if before.id in typed_lines:
            kept_lines = printed_lines(typed_lines[before.id], after.text)
        elif before.lines:
            kept_lines = printed_lines(before.lines, after.text)
        else:
            kept_lines = None
        if kept_lines != after.lines:
            after = after.model_copy(update={"lines": kept_lines})
        changed = before.id in values and (
            after.text != before.text or after.lines != before.lines
        )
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
    lines: Mapping[str, str | Sequence[str]] | None = None,
) -> SavedCorrection:
    """Save what the person typed for one page, if it changed anything.

    ``lines`` names the blocks edited line by line (see
    :func:`build_correction`); their text and lines are saved together,
    in the same ``correction`` document, so a read-back has both.
    """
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
        reading, values, previous=previous, confirmed=confirmed, lines=lines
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
    "clean_printed_lines",
    "discard_page_correction",
    "editable_blocks",
    "page_documents",
    "remove_book",
    "save_page_correction",
    "still_unclear",
    "text_of_lines",
    "unclear_blocks",
]
