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
    from mdcs.layout import LayoutBlock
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
    #: The block itself, for the exports that set the page the way the
    #: photograph shows it: its bounding box, alignment, emphasis, style.
    block: "LayoutBlock | None" = None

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


def _page_parts(
    document: LayoutDocument,
) -> tuple[list[_FlowItem], list["LayoutBlock"]]:
    """The page's reading flow and its footnote *blocks*, one filter.

    Printed page numbers and repeated running headers are navigation for a
    physical page, not book text, so they are excluded from the flow.
    Reconstructed fragments the reviewer has not accepted are excluded, the
    same rule the exporters use. The footnotes come back as the reader's
    blocks rather than as text so that a caller which sets the finished
    page can keep what the block carries beyond its words — its emphasis
    spans above all. ``page_flow`` flattens them to text for the callers
    that only read.
    """
    flow: list[_FlowItem] = []
    footnotes: list["LayoutBlock"] = []
    ordered = sorted(document.blocks, key=lambda item: (item.order, item.id))
    for block in ordered:
        if block.reconstructed and not block.accepted:
            continue
        if block.kind == "page_number":
            continue
        if _is_running_header(block.kind, block.role):
            continue
        # Only the end is trimmed. A reader keeps an index's levels as
        # leading spaces ("  Invalidity of\n      Consequential …"), and an
        # index continuation block whose first line is already indented
        # lost that level to a full strip, so the typesetter set it one
        # level too shallow (EL-137). Emptiness is still judged stripped.
        text = block_display_text(block).rstrip()
        if not text.strip():
            continue
        if block.kind == "footnote":
            footnotes.append(block)
            continue
        flow.append(
            _FlowItem(
                kind=block.kind, text=text, role=block.role, block=block
            )
        )
    return flow, footnotes


def footnote_text(block: "LayoutBlock") -> str:
    """A footnote as it is printed: its marker, then its words."""
    return block_display_text(block).strip()


def page_flow(document: LayoutDocument) -> tuple[list[_FlowItem], list[str]]:
    """Split a page into its reading flow and its footnotes, as text.

    The flow items keep their blocks; the footnotes are plain strings, which
    is all the continuous-book and sequencing callers need. A caller that
    sets the page — the soft copy's draft — uses ``page_footnote_blocks``
    beside this so a footnote's italic and bold reach the finished page
    too. Until it did, the book's body kept its emphasis and its notes lost
    theirs, because this was the one place a footnote was reduced to its
    words (emphasis proof on a synthetic page, 2026-10-01).
    """
    flow, notes = _page_parts(document)
    return flow, [footnote_text(block) for block in notes]


def page_footnote_blocks(document: LayoutDocument) -> list["LayoutBlock"]:
    """The footnote blocks ``page_flow`` reports, in the same order.

    Same filter, same order, same count as ``page_flow(document)[1]``, so
    the two can be walked side by side.
    """
    return _page_parts(document)[1]


#: Block kinds that carry running prose, and can therefore have a sentence
#: interrupted by a page break. A heading is deliberately excluded: it
#: legitimately interrupts the flow without a sheet being missing. Quoted
#: and set-off passages are included, because in a statute book or a
#: catalogue they carry most of the text and run across pages exactly as
#: body paragraphs do.
_PROSE_KINDS = frozenset({"body_paragraph", "special_passage"})


def first_flow_paragraph(document: LayoutDocument) -> str | None:
    """The prose the page opens with, when nothing precedes it.

    Returns None when the page opens on a heading: the page then starts
    something new rather than continuing the sheet before it.
    """
    flow, _ = page_flow(document)
    if flow and flow[0].kind in _PROSE_KINDS:
        return flow[0].text
    return None


def last_flow_paragraph(document: LayoutDocument) -> str | None:
    """The prose the page ends with, when nothing follows it."""
    flow, _ = page_flow(document)
    if flow and flow[-1].kind in _PROSE_KINDS:
        return flow[-1].text
    return None


#: Words that cannot end an English sentence. When a sheet's last word is
#: one of these the sentence is unfinished no matter what the next sheet
#: starts with — which matters because a continuation often resumes on a
#: proper noun ("...Order in" / "Council 1949..."), and a capital letter
#: would otherwise be read as the start of something new.
#:
#: English-only by design, and used only to *add* confidence: a book in Twi,
#: Ga, or Ewe simply never matches here and falls through to the general
#: lowercase test below, which is language-neutral.
_DANGLING_WORDS = frozenset(
    """
    a an the and or nor but so yet for of in on at to by with from into onto
    upon over under within without through during before after between among
    against about across behind beside besides beyond near since until while
    whereas whether that which who whom whose than as if is are was were be
    been being has have had do does did shall will would should could may
    might must not no其
    """.split()
) - {"其"}

#: A labelled field opening a paragraph — "Sources:", "Later History:".
#: Reference works and catalogues are written in these, and such a field
#: routinely ends without terminal punctuation, which would otherwise read
#: as an interrupted sentence at every page break.
_FIELD_LABEL_PATTERN = re.compile(r"^[A-Z][\w .'’-]{0,28}:\s")

#: How one page meets the next.
JOIN_CONTINUES = "continues"
JOIN_CLEAN = "clean"
JOIN_BROKEN = "broken"
JOIN_UNKNOWN = "unknown"


@dataclass(frozen=True)
class PageBreak:
    """What the text itself says about two sheets being consecutive.

    A printed page number is one witness to page order, and on a
    photographed book it is often the *weakest* one: it can be cut off by
    the edge of the frame, obscured by a thumb, or misread as another digit.
    The sentence running across the foot of one sheet and the head of the
    next is a second, independent witness, and it is the one a person uses
    without thinking.

    - ``continues``: the first sheet stops mid-sentence and the second picks
      that sentence up. The two sheets are almost certainly consecutive.
    - ``clean``: the first sheet finishes its sentence. An ordinary page
      break — it neither confirms nor denies that a sheet is missing.
    - ``broken``: the first sheet stops mid-sentence and the second does not
      continue it. Something is interrupted: most often a missing
      photograph, sometimes only a line that happens to carry no closing
      punctuation.
    - ``unknown``: one of the sheets has no readable body text to compare —
      a cover, a blank leaf, a page that opens on a heading, or a page that
      has not been read yet.
    """

    kind: str
    detail: str

    @property
    def confirms_order(self) -> bool:
        return self.kind == JOIN_CONTINUES

    @property
    def suggests_missing_page(self) -> bool:
        return self.kind == JOIN_BROKEN


def ends_dangling(text: str) -> bool:
    """Whether the text ends on a word that cannot finish a sentence."""
    words = re.findall(r"[\w'’-]+", text.lower())
    return bool(words) and words[-1] in _DANGLING_WORDS


def opens_labelled_field(text: str) -> bool:
    """Whether the text opens with a labelled field such as ``Sources:``."""
    return bool(_FIELD_LABEL_PATTERN.match(text.lstrip()))


def classify_page_break(
    previous: LayoutDocument | None,
    following: LayoutDocument | None,
) -> PageBreak:
    """Read the join between two sheets from their text alone.

    Deliberately says ``unknown`` rather than guessing. A page that ends on
    a heading, or opens on one, is excluded because a heading legitimately
    interrupts a sentence's flow and would otherwise read as a break.
    """
    if previous is None or following is None:
        return PageBreak(JOIN_UNKNOWN, "One of these sheets has not been read.")
    return classify_break_text(
        last_flow_paragraph(previous), first_flow_paragraph(following)
    )


def classify_break_text(tail: str | None, head: str | None) -> PageBreak:
    """Classify a page break from the two paragraphs that meet at it.

    Separated from :func:`classify_page_break` so a caller that already
    holds the text — the book assembler does — need not reload and re-parse
    every layout document to ask this question.
    """
    if tail is None:
        return PageBreak(
            JOIN_UNKNOWN,
            "The first sheet does not end in a paragraph, so its text "
            "cannot be followed across the break.",
        )
    if head is None:
        return PageBreak(
            JOIN_UNKNOWN,
            "The second sheet does not open with a paragraph, so its text "
            "cannot be followed back across the break.",
        )

    if not ends_unfinished(tail):
        return PageBreak(
            JOIN_CLEAN,
            "The first sheet finishes its sentence, so the break says "
            "nothing either way.",
        )
    if ends_dangling(tail):
        # "...Trusteeship Order in" cannot be the end of anything. Whatever
        # the next sheet opens with — including a proper noun — it is the
        # rest of this sentence.
        return PageBreak(
            JOIN_CONTINUES,
            "The first sheet ends on a word that cannot finish a sentence, "
            "so the second sheet carries it on.",
        )
    if opens_labelled_field(head):
        # The next sheet starts a new labelled entry, so the previous one
        # was finished even though it carried no full stop. Reading this as
        # an interrupted sentence would flag a missing page at nearly every
        # break in a catalogue or a reference work.
        return PageBreak(
            JOIN_CLEAN,
            "The second sheet opens a new labelled section, so the first "
            "one had ended even without a full stop.",
        )
    if continues_previous(tail, head):
        return PageBreak(
            JOIN_CONTINUES,
            "A sentence runs from the foot of the first sheet onto the "
            "second, so they follow each other.",
        )
    return PageBreak(
        JOIN_BROKEN,
        "The first sheet stops mid-sentence and the second does not carry "
        "it on.",
    )


_PAGE_NUMBER_PATTERN = re.compile(r"\d+")

#: A whole token that is a well-formed roman numeral. Anchored to the token,
#: so "mix" or "did" inside a caption can never read as a page number, and
#: capped by value below: front matter runs to a few dozen pages, never to a
#: thousand.
_ROMAN_TOKEN = re.compile(
    r"^(m{0,3})(cm|cd|d?c{0,3})(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})$",
    re.IGNORECASE,
)
_ROMAN_VALUES = {"m": 1000, "d": 500, "c": 100, "l": 50, "x": 10, "v": 5, "i": 1}
_ROMAN_LIMIT = 400
#: What a reader may wrap a folio in: "p. vii", "[vii]", "- vii -", "(vii)".
_FOLIO_WRAPPING = re.compile(r"^(?:p(?:age)?\.?\s*)?[\[\(\-–—\s]*|[\]\)\-–—\s.]*$")


def roman_to_int(token: str) -> int | None:
    """The value of a roman numeral token, or None when it is not one."""
    token = token.strip()
    if not token or not _ROMAN_TOKEN.match(token):
        return None
    total = 0
    previous = 0
    for char in reversed(token.lower()):
        value = _ROMAN_VALUES[char]
        if value < previous:
            total -= value
        else:
            total += value
            previous = value
    if total <= 0 or total > _ROMAN_LIMIT:
        return None
    return total


@dataclass(frozen=True)
class PrintedFolio:
    """The page number a sheet prints: its value, its numeral, its text.

    Front matter is numbered in roman numerals and the body in arabic ones,
    and the two are separate sequences: xxiv is not "before" page 1 in
    arithmetic, only in the book. Anything that compares folios must
    compare within one numeral kind.
    """

    number: int
    numeral: str  # "arabic" | "roman"
    text: str  # as printed, wrapping stripped


def printed_folio(document: LayoutDocument | None) -> PrintedFolio | None:
    """The folio printed on the sheet, roman or arabic, as read."""
    if document is None:
        return None
    for block in sorted(
        document.blocks, key=lambda item: (item.order, item.id)
    ):
        if block.kind != "page_number":
            continue
        match = _PAGE_NUMBER_PATTERN.search(block.text)
        if match:
            return PrintedFolio(int(match.group()), "arabic", match.group())
        token = _FOLIO_WRAPPING.sub("", block.text.strip())
        value = roman_to_int(token)
        if value is not None:
            return PrintedFolio(value, "roman", token.strip())
    return None


def printed_page_number(document: LayoutDocument | None) -> int | None:
    """The arabic page number printed on the sheet, as read by the reader.

    Roman folios are deliberately not returned here: this value orders the
    body of a book (``mdcs.sequencing``) and a front-matter xxiv must never
    sort after body page 1. :func:`printed_folio` returns both kinds.
    """
    folio = printed_folio(document)
    if folio is None or folio.numeral != "arabic":
        return None
    return folio.number


#: The "versus" of a case name once ``_FOLIO_WRAPPING`` has taken off the
#: dashes and full stop a law report may set it with ("v.", "-v-", "vs.").
#: "v" is also a faultless roman five, which is the whole problem.
_VERSUS_TOKENS = frozenset({"v", "vs"})
#: Heading roles that can be a party's name. The running head is excluded:
#: it repeats the case name at the top of every page and is never one half
#: of a "X v Y" pair with the folio between them.
_PARTY_HEADING_ROLES = frozenset({"title", "chapter", "section"})


@dataclass(frozen=True)
class VersusLine:
    """A ``page_number`` block that is really the "v" between two parties.

    UAT 2026-10-01 on the cloud book a1159938 (a Ghanaian law sourcebook,
    747 pages): page 129 is headed "ALUWAH and Others / v / BARTLETT
    (DISTRICT COMMISSIONER) and F. G. CROWTHER", the "v" centred on its own
    line between the two party names, as every law report sets a case name.
    The reader filed that line as the page's printed number — "v" is a
    faultless roman five — so the finished book printed folio "v" on a
    sheet sitting between 128 and 130 and the case name lost its "v".

    ``block`` is the misfiled block and ``flow_index`` is where the line
    belongs in :func:`page_flow`'s result: insert it *before* that index,
    which is the second party's heading. The index is worked out from the
    headings, not from ``block.order``, because ``mdcs.layout`` appends the
    page-number block after every other block whatever its place on the
    sheet.
    """

    block: "LayoutBlock"
    flow_index: int
    text: str


def _party_heading(block: "LayoutBlock") -> bool:
    """Whether a flow block reads as one party of a case name.

    A heading that starts with a capital letter and is not itself the
    "v". Nothing stronger is attempted here — "PREFACE" also passes — so
    the caller must still weigh the folio against its neighbours
    (``mdcs.complete_book`` does) before deciding the sheet has no number.
    """
    if block.kind != "page_header":
        return False
    if (block.role or "") not in _PARTY_HEADING_ROLES:
        return False
    text = block_display_text(block).strip()
    if not text or text.lower() in _VERSUS_TOKENS:
        return False
    first = _first_alpha(text)
    return bool(first) and first.isupper()


def versus_line(document: LayoutDocument | None) -> VersusLine | None:
    """The page-number block that is the "v" of a case name, if there is one.

    The shape looked for is narrow on purpose: the block's whole text is a
    versus token, and the page's reading flow holds two headings next to
    each other (nothing but the misfiled block itself between them), each
    starting with a capital. When the block's own ``order`` places it
    between a pair of headings that pair is taken; otherwise the first
    adjacent pair is, since the layout conversion gives the block no useful
    order of its own.

    This is a local judgement about the sheet. It is not by itself proof
    that the sheet is unnumbered: a front-matter page genuinely numbered v
    can carry two capitalised headings too. Deciding between the two needs
    the neighbouring sheets' folios, which only the book assembly has.
    """
    if document is None:
        return None
    ordered = sorted(document.blocks, key=lambda item: (item.order, item.id))
    candidate = None
    for block in ordered:
        if block.kind != "page_number":
            continue
        if block.reconstructed and not block.accepted:
            continue
        # The wrapping regex strips the dashes and full stop a reader may
        # keep, so "-v-", "v." and "vs." all come out as "v" or "vs".
        token = _FOLIO_WRAPPING.sub("", block.text.strip()).strip().lower()
        if token in _VERSUS_TOKENS:
            candidate = block
            break
    if candidate is None:
        return None

    flow, _ = page_flow(document)
    pairs: list[int] = []  # flow index of the second heading of each pair
    for index in range(1, len(flow)):
        above, below = flow[index - 1].block, flow[index].block
        if above is None or below is None:
            continue
        if _party_heading(above) and _party_heading(below):
            pairs.append(index)
    if not pairs:
        return None
    for index in pairs:
        above, below = flow[index - 1].block, flow[index].block
        if above.order < candidate.order < below.order:
            return VersusLine(candidate, index, candidate.text.strip())
    return VersusLine(candidate, pairs[0], candidate.text.strip())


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
