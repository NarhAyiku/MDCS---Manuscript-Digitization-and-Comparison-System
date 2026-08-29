"""Join ordered manuscript pages into one continuous, readable book text.

``ProjectStore.compile_manuscript`` keeps pages as separate sections with a
form-feed between them, which is right for page-by-page review but reads as
a stack of fragments when the goal is a whole book.  This module builds the
continuous version: pages stay in batch order, printed page numbers and
repeated running headers are dropped from the flow, footnotes are collected
as endnotes, and a paragraph that continues across a page break — a
hyphenated word or an unfinished sentence — is joined back into one
paragraph.

The joining rules are deliberately conservative: only body paragraphs are
ever merged, and only when the page break clearly interrupts a sentence.
Nothing here changes any saved page text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Sequence

from mdcs.layout import LayoutDocument, block_display_text

if TYPE_CHECKING:  # pragma: no cover - typing only
    from mdcs.core import ProjectStore

#: Characters that plausibly end a finished paragraph.  A paragraph ending
#: without one of these is treated as interrupted by the page break.
_TERMINAL_CHARACTERS = ".!?…:;\"'’”)»]"
#: Hyphens a printer uses to break a word at a line or page edge.
_JOINING_HYPHENS = ("-", "‐", "­")


#: Header roles that open a new chapter or major part of the book.  In the
#: exported continuous text these start on a fresh page.
_CHAPTER_ROLES = frozenset({"chapter", "title"})


@dataclass
class _FlowItem:
    kind: str  # LayoutBlock kind
    text: str
    role: str | None = None

    @property
    def chapter_start(self) -> bool:
        return self.kind == "page_header" and (self.role or "") in (
            _CHAPTER_ROLES
        )


@dataclass
class _Paragraph:
    text: str
    chapter_start: bool = False


@dataclass
class PageJoin:
    """A paragraph merged across the break between two pages."""

    previous_page_id: str
    next_page_id: str
    previous_page_name: str
    next_page_name: str
    hyphenated: bool


@dataclass
class ContinuousBook:
    text: str
    joins: list[PageJoin] = field(default_factory=list)
    missing_page_ids: list[str] = field(default_factory=list)
    footnote_count: int = 0


def _last_word(text: str) -> str:
    parts = text.split()
    return parts[-1] if parts else ""


def _first_alpha(text: str) -> str | None:
    for character in text:
        if character.isalpha():
            return character
    return None


def ends_with_joining_hyphen(text: str) -> bool:
    stripped = text.rstrip()
    return bool(stripped) and stripped.endswith(_JOINING_HYPHENS)


def ends_unfinished(text: str) -> bool:
    """Whether the text stops mid-sentence.

    True when it ends in a word broken by a hyphen or ends without any
    terminal punctuation — either way the sentence expects a continuation.
    """
    stripped = text.rstrip()
    if not stripped:
        return False
    if ends_with_joining_hyphen(stripped):
        return True
    return not stripped.endswith(tuple(_TERMINAL_CHARACTERS))


def continues_previous(previous: str, following: str) -> bool:
    """Whether ``following`` looks like the continuation of ``previous``.

    True when the previous paragraph ends in a word broken by a hyphen, or
    ends without terminal punctuation while the next paragraph starts with a
    lowercase letter (including lowercase Ghanaian and phonetic characters,
    which ``str.islower`` recognises).
    """
    previous_stripped = previous.rstrip()
    following_stripped = following.lstrip()
    if not previous_stripped or not following_stripped:
        return False
    if ends_with_joining_hyphen(previous_stripped):
        return True
    if previous_stripped.endswith(tuple(_TERMINAL_CHARACTERS)):
        return False
    first_letter = _first_alpha(following_stripped[:2])
    return bool(first_letter and first_letter.islower())


def merge_continuation(previous: str, following: str) -> str:
    """Merge a continued paragraph, repairing a page-break hyphen."""
    previous_stripped = previous.rstrip()
    following_stripped = following.lstrip()
    if ends_with_joining_hyphen(previous_stripped):
        # The hyphen exists only because the printer ran out of page; the
        # two halves are one word.  A real compound word split at a page
        # break is indistinguishable, so the reviewer sees the join count.
        return previous_stripped.rstrip("".join(_JOINING_HYPHENS)) + (
            following_stripped
        )
    return f"{previous_stripped} {following_stripped}"


def _is_running_header(item_kind: str, role: str | None) -> bool:
    return item_kind == "page_header" and (role or "") == "running_header"


def page_flow(document: LayoutDocument) -> tuple[list[_FlowItem], list[str]]:
    """Split a page into its reading flow and its footnotes.

    Printed page numbers and repeated running headers are navigation for a
    physical page, not book text, so they are excluded from the flow.
    Reconstructed fragments the reviewer has not accepted are excluded, the
    same rule the exporters use.
    """
    flow: list[_FlowItem] = []
    footnotes: list[str] = []
    ordered = sorted(document.blocks, key=lambda item: (item.order, item.id))
    for block in ordered:
        if block.reconstructed and not block.accepted:
            continue
        if block.kind == "page_number":
            continue
        if _is_running_header(block.kind, block.role):
            continue
        text = block_display_text(block).strip()
        if not text:
            continue
        if block.kind == "footnote":
            footnotes.append(text)
            continue
        flow.append(
            _FlowItem(kind=block.kind, text=text, role=block.role)
        )
    return flow, footnotes


def first_flow_paragraph(document: LayoutDocument) -> str | None:
    """The page's first body paragraph, when nothing precedes it.

    Used to test whether the page opens mid-paragraph: a heading or special
    passage in front means the page does not continue the previous one.
    """
    flow, _ = page_flow(document)
    if flow and flow[0].kind == "body_paragraph":
        return flow[0].text
    return None


def last_flow_paragraph(document: LayoutDocument) -> str | None:
    """The page's last body paragraph, when nothing follows it."""
    flow, _ = page_flow(document)
    if flow and flow[-1].kind == "body_paragraph":
        return flow[-1].text
    return None


_PAGE_NUMBER_PATTERN = re.compile(r"\d+")


def printed_page_number(document: LayoutDocument | None) -> int | None:
    """The page number printed on the sheet, as read by the AI service."""
    if document is None:
        return None
    for block in sorted(
        document.blocks, key=lambda item: (item.order, item.id)
    ):
        if block.kind != "page_number":
            continue
        match = _PAGE_NUMBER_PATTERN.search(block.text)
        if match:
            return int(match.group())
    return None


@dataclass
class PageOrderReview:
    """How the batch order compares with the printed page numbers."""

    total: int
    numbered_count: int
    out_of_sequence_ids: list[str] = field(default_factory=list)
    #: Full batch ordering sorted by printed number (stable for pages
    #: without one), or None when the current order already matches.
    proposed_order: list[str] | None = None


def review_page_order(
    pages: Sequence[dict],
    documents: Sequence[LayoutDocument | None],
) -> PageOrderReview:
    """Check the batch order against the printed page numbers.

    Photographs are often imported out of order.  Every page whose printed
    number goes backwards relative to the pages before it is flagged, and a
    corrected ordering is proposed: numbered pages sort by their printed
    number, and unnumbered pages travel with the numbered page they follow.
    """
    if len(pages) != len(documents):
        raise ValueError("Each page needs exactly one document (or None).")
    numbers = [printed_page_number(document) for document in documents]
    review = PageOrderReview(
        total=len(pages),
        numbered_count=sum(number is not None for number in numbers),
    )
    highest: int | None = None
    for page, number in zip(pages, numbers):
        if number is None:
            continue
        if highest is not None and number < highest:
            review.out_of_sequence_ids.append(page["id"])
        else:
            highest = number
    if review.out_of_sequence_ids and review.numbered_count >= 2:
        keys: list[tuple[float, int]] = []
        last: float = float("-inf")
        for index, number in enumerate(numbers):
            if number is not None:
                last = float(number)
            keys.append((last, index))
        proposed = [
            page["id"]
            for _, page in sorted(zip(keys, pages), key=lambda item: item[0])
        ]
        if proposed != [page["id"] for page in pages]:
            review.proposed_order = proposed
    return review


def review_store_page_order(store: "ProjectStore") -> PageOrderReview:
    """Run the printed-number order check for the active batch."""
    pages = store.pages()
    documents = [
        store.effective_layout(page["id"])
        if store.layout_status(page["id"])["has_reading"]
        else None
        for page in pages
    ]
    return review_page_order(pages, documents)


def build_continuous_book(
    pages: Sequence[dict],
    documents: Sequence[LayoutDocument | None],
) -> ContinuousBook:
    """Connect ordered pages into one continuous text with endnotes.

    ``pages`` and ``documents`` run in page order; a ``None`` document (or a
    page with no text) is reported as missing rather than silently skipped.
    """
    if len(pages) != len(documents):
        raise ValueError("Each page needs exactly one document (or None).")

    book = ContinuousBook(text="")
    paragraphs: list[_Paragraph] = []
    # The flow kind of the last emitted paragraph, so merging only ever
    # glues a body paragraph to a body paragraph.
    last_kind: str | None = None
    last_page: dict | None = None
    endnotes: list[str] = []

    for page, document in zip(pages, documents):
        flow, footnotes = (
            page_flow(document) if document is not None else ([], [])
        )
        if not flow and not footnotes:
            book.missing_page_ids.append(page["id"])
            # A gap in the book: never merge across a missing page.
            last_kind = None
            last_page = None
            continue
        for note in footnotes:
            endnotes.append(f"[{page.get('original_name', page['id'])}] {note}")
        for index, item in enumerate(flow):
            if (
                index == 0
                and paragraphs
                and last_kind == "body_paragraph"
                and item.kind == "body_paragraph"
                and last_page is not None
                and continues_previous(paragraphs[-1].text, item.text)
            ):
                hyphenated = ends_with_joining_hyphen(paragraphs[-1].text)
                paragraphs[-1].text = merge_continuation(
                    paragraphs[-1].text, item.text
                )
                book.joins.append(
                    PageJoin(
                        previous_page_id=last_page["id"],
                        next_page_id=page["id"],
                        previous_page_name=str(
                            last_page.get("original_name", last_page["id"])
                        ),
                        next_page_name=str(
                            page.get("original_name", page["id"])
                        ),
                        hyphenated=hyphenated,
                    )
                )
            else:
                paragraphs.append(
                    _Paragraph(
                        text=item.text,
                        chapter_start=item.chapter_start,
                    )
                )
            last_kind = item.kind
        last_page = page

    # A chapter heading starts a fresh page in the exported book: the
    # form feed is the page-break marker every exporter already honours.
    parts: list[str] = []
    for index, paragraph in enumerate(paragraphs):
        if index and paragraph.chapter_start:
            parts.append(f"\f{paragraph.text}")
        else:
            parts.append(paragraph.text)
    body = "\n\n".join(parts).strip()
    if endnotes:
        notes_block = "\n\n".join(endnotes)
        heading = f"\fFootnotes\n\n{notes_block}"
        body = f"{body}\n\n{heading}" if body else heading.lstrip("\f")
    book.text = body
    book.footnote_count = len(endnotes)
    return book


def compile_continuous_manuscript(store: "ProjectStore") -> ContinuousBook:
    """Build the continuous book for the active batch, in page order."""
    pages = store.pages()
    documents: list[LayoutDocument | None] = []
    for page in pages:
        if not store.layout_status(page["id"])["has_reading"]:
            documents.append(None)
            continue
        documents.append(store.effective_layout(page["id"]))
    return build_continuous_book(pages, documents)
