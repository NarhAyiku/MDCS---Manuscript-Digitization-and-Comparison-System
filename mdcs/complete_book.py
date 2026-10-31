"""Make Complete Book: photographs of a whole printed book become a soft copy.

The feature takes every photograph of a hard-copy book, reads each page at
full accuracy, and assembles a clean, ordered ebook that mirrors the
original: the same page order, the same printed page numbers, chapter
headings where the book has them, and a freshly generated table of contents
that matches the pages it actually points to.

This module is the assembly engine.  It never talks to Streamlit and never
changes stored page text — it reads the effective text of every page,
understands the book's structure, and reports what it found so the preview
can show it and the reviewer can adjust it:

- **Front matter** (title page, the book's own table of contents) is
  recognised so the soft copy can regenerate it properly instead of copying
  a photographed contents list whose numbers may no longer line up.
- **Printed page numbers** read from the sheets drive the numbering of the
  soft copy.  Sheets whose number could not be read are numbered by their
  neighbours; pages before the first numbered sheet get roman numerals the
  way books number their front matter.
- **Gaps** between printed numbers with too few photographs in between are
  reported — that is how a missing photograph is caught before the book is
  bound.

The reviewer's adjustments (book title, author, per-page number overrides,
pages left out) live in one JSON file inside the batch workspace, so the
draft survives app restarts and reruns.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field, replace
from pathlib import Path
from collections import Counter
from typing import TYPE_CHECKING, Any, Sequence

from mdcs.book_identity import BookIdentity, book_identity
from mdcs.continuity import (
    JOIN_BROKEN,
    JOIN_CONTINUES,
    JOIN_UNKNOWN,
    classify_break_text,
    first_flow_paragraph,
    last_flow_paragraph,
    page_flow,
    page_footnote_blocks,
    _FOLIO_WRAPPING,
    printed_folio,
    roman_to_int,
    versus_line,
)
from mdcs.layout import ACCURATE_AI_PROVIDERS, LayoutDocument, printed_lines_agree

if TYPE_CHECKING:  # pragma: no cover - typing only
    from mdcs.core import ProjectStore

#: Batches created by the Make Complete Book flow carry this kind marker so
#: the rest of the app can tell a book apart from a manuscript batch.
BOOK_BATCH_KIND = "complete_book"
SETTINGS_FILENAME = "complete_book.json"


def new_book_name(existing_count: int) -> str:
    """The name a newly started e-book gets before anyone renames it."""
    return "E-Book" if existing_count == 0 else f"E-Book {existing_count + 1}"


def new_book_description() -> str:
    """The description a newly started e-book carries until it is described.

    A batch is never left with an empty description: an unnamed shelf of
    "E-Book 2, E-Book 3, E-Book 4" is exactly what makes a workspace
    unusable after a few books.
    """
    return (
        "A new e-book. Add the photographs, then describe which book this "
        "is so you know it later."
    )

#: Header roles that open a chapter or major part in the AI layout reading.
_CHAPTER_ROLES = frozenset({"chapter", "title"})
_SECTION_ROLE = "section"

#: A title page is expected within the first few sheets and stays short.
_TITLE_PAGE_SEARCH_LIMIT = 4
_TITLE_PAGE_MAX_WORDS = 60

#: Contents detection: a heading naming the contents, or — only before the
#: body begins — a run of dot-leader lines whose page numbers run forward.
_TOC_HEADING_PATTERN = re.compile(
    r"^(table\s+of\s+)?contents?$|^nsɛm(\s+a\s+ɛwɔ\s+mu)?$", re.IGNORECASE
)
_TOC_LINE_PATTERN = re.compile(r"\S.*?[\s.·…]{2,}(\d{1,4})\s*$")
_MIN_TOC_LINES = 4
_MIN_TOC_LINE_SHARE = 0.6

#: Front and back matter that is *set* like a contents list — a heading,
#: then lines of dot leaders ending in page numbers — but is not one.
#:
#: UAT 2026-10-01 on the cloud book a1159938 (a Ghanaian law sourcebook,
#: 747 pages): four photographed leaves of the "Alphabetical Index of Cases
#: Reported" (folios vii, ix, xix, …) were taken for contents pages because
#: their lines end in page numbers. "Rebuild the table of contents" is on
#: by default, so each was replaced by the generated Contents and its text
#: was gone from the finished book — the worse error by far, since a kept
#: page can be removed by a reviewer but a deleted one cannot be read back.
#:
#: An index, a table of cases or statutes, a bibliography or a glossary is
#: never a contents page, whatever shape its lines take: the generated
#: contents lists chapters and cannot stand in for any of them. A page
#: headed like this is kept however its lines look.
_NOT_TOC_HEADING_PATTERN = re.compile(
    r"^(?:(?:alphabetical|general|subject|consolidated|cumulative|"
    r"chronological)\s+)?"
    r"(?:index|"
    r"table\s+of\s+(?:cases|statutes|authorities|abbreviations|legislation|"
    r"enactments|ordinances|acts|treaties|figures|illustrations|maps|plates)|"
    r"list\s+of\s+(?:cases|statutes|abbreviations|figures|illustrations|"
    r"maps|plates|tables)|"
    r"bibliography|glossary|"
    r"cases\s+reported|cases\s+cited|statutes\s+cited)\b",
    re.IGNORECASE,
)

#: Plain-text chapter heuristics for pages without a structured reading.
_CHAPTER_LINE_PATTERN = re.compile(
    r"^(chapter|part|book|section|ti|ɔfa)\b[\s.:·]*[\divxlc]*\.?$"
    r"|^(chapter|part|book|section|ti|ɔfa)\b.{0,40}$",
    re.IGNORECASE,
)
_HEADING_MAX_WORDS = 8

#: A chapter heading that is only a label — "CHAPTER I", "Part 2",
#: "Chapter Three" — with the chapter's actual title on the line after it.
#: Books set the two as one contents entry and run the title, not the
#: label, in the head of the page.
_BARE_CHAPTER_LABEL = re.compile(
    r"^(chapter|part|book|section|ti|ɔfa)\b[\s.:·]*"
    r"([\divxlc]+|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|"
    r"nineteen|twenty)?\.?$",
    re.IGNORECASE,
)


def is_chapter_label(text: str) -> bool:
    """Whether a heading is a bare chapter label rather than a title."""
    return bool(_BARE_CHAPTER_LABEL.match(" ".join(text.split())))


def chapter_headings(items: Sequence["PageItem"]) -> list[tuple[str, str]]:
    """The chapter entries a page's items make, as (contents title, heading).

    A label line followed by a title line becomes one entry, its contents
    title reading "CHAPTER I · The First Journey" and its heading — the
    text an anchor or a running head points at — the title alone. Any
    other chapter heading is its own entry.
    """
    found: list[tuple[str, str]] = []
    chapters = [item for item in items if item.kind == CHAPTER]
    index = 0
    while index < len(chapters):
        text = " ".join(chapters[index].text.split())
        following = (
            " ".join(chapters[index + 1].text.split())
            if index + 1 < len(chapters)
            else ""
        )
        if is_chapter_label(text) and following and not is_chapter_label(following):
            found.append((f"{text} · {following}", following))
            index += 2
            continue
        found.append((text, text))
        index += 1
    return found

PARAGRAPH = "paragraph"
CHAPTER = "chapter"
SECTION = "section"
SPECIAL = "special"

NUMBER_PRINTED = "printed"
NUMBER_ESTIMATED = "estimated"
NUMBER_ROMAN = "roman"
NUMBER_OVERRIDE = "override"
NUMBER_NONE = "none"
#: A printed folio the neighbouring sheets show was misread by one digit
#: ("152" between 1151 and 1153) and which is set to the number they give
#: (EL-141). The sheet's warning names what was read.
NUMBER_CORRECTED = "corrected"

FRONT_MATTER = "front_matter"
TOC_PAGE = "toc"
BODY = "body"

#: Manual page kinds the reviewer can assign when recognition guesses wrong.
KIND_AUTO = "auto"
KIND_FRONT_COVER = "front_cover"
KIND_BACK_COVER = "back_cover"
KIND_TITLE = "title"
KIND_COPYRIGHT = "copyright"
KIND_TOC = "toc"
KIND_BLANK = "blank"
KIND_PAGE = "page"
MANUAL_KINDS = (
    KIND_AUTO,
    KIND_FRONT_COVER,
    KIND_BACK_COVER,
    KIND_TITLE,
    KIND_COPYRIGHT,
    KIND_TOC,
    KIND_BLANK,
    KIND_PAGE,
)

#: A cover carries at most this many readable words (a title, an author).
_COVER_MAX_WORDS = 30

#: How much of a back cover's photograph its readable words may occupy.
#:
#: A back cover is mostly picture — artwork, a colour field, a publisher's
#: mark — with a few words on it; a closing text page is mostly words. The
#: reader gives every block its box as a fraction of the photograph, so the
#: two can be told apart by area: when all of the last sheet's text together
#: fills no more than this share of the sheet, it is a cover. On the
#: a1159938 sourcebook (UAT 2026-10-01) the back cover carried 24 readable
#: words and so failed the old rule, which accepted the last sheet only at
#: zero words; it was typeset as a text page and numbered "739?".
_COVER_MAX_TEXT_SHARE = 0.2

#: The model name ``ProjectStore.effective_layout`` gives a document it had
#: to build out of a saved plain-text correction, because no structured one
#: exists. It is the one kind of correction whose blocks are a guess.
LEGACY_PLAIN_TEXT_MODEL = "legacy_plain_text"

#: What the reader writes where it could not make out the text. It never
#: guesses a word, so this marks a real hole in the page rather than a
#: doubtful reading.
_UNREADABLE_MARKER = re.compile(r"⟦\s*unclear\s*⟧", re.IGNORECASE)

#: What that hole looks like in the finished book. Square brackets around an
#: ellipsis are the long-standing way to show text that is missing rather
#: than text that was cut: a reviewer reading the page beside its
#: photograph can see exactly where a word belongs and type it in. It is
#: deliberately not a word like "unclear", which would read as part of the
#: sentence and could survive into a final copy unnoticed.
UNREADABLE_PLACEHOLDER = "[...]"


def mark_unreadable(text: str) -> tuple[str, int]:
    """Show every unreadable span as a gap the reviewer can fill.

    Returns the rewritten text and how many gaps it holds. The stored page
    text is never touched — this is how the gap is *presented* in the soft
    copy, and the reviewer's own corrections replace it.
    """
    marked, count = _UNREADABLE_MARKER.subn(UNREADABLE_PLACEHOLDER, text)
    return marked, count


@dataclass
class PageItem:
    """One styled piece of a page: a heading, paragraph, or special passage.

    Beyond its kind and text, an item carries what the reader saw of how it
    is set on the printed page — its box, alignment, first-line indent and
    emphasis — so the finished page can be set the way the photograph shows
    it rather than by house convention. Every one of those is optional: a
    reading made before they existed still lays out, by defaults.
    """

    kind: str  # CHAPTER | SECTION | PARAGRAPH | SPECIAL
    text: str
    block_kind: str = "body_paragraph"  # the reader's own block kind
    role: str | None = None  # title/chapter/section, or the passage type
    style: str | None = None  # e.g. "first-line-indent:yes"
    alignment: str | None = None  # justify | left | center | right | None
    #: (x, y, width, height) in 0..1 of the photograph, or None.
    box: tuple[float, float, float, float] | None = None
    #: Fragments of ``text`` printed in italic or bold (EmphasisSpan).
    emphasis: list = field(default_factory=list)
    label: str | None = None
    #: The block as printed, one string per printed line, when the reader
    #: reported them (LayoutBlock.lines); None otherwise.
    lines: list[str] | None = None
    #: Where each printed line sits on the photograph (LineBox), measured
    #: by ``mdcs.line_geometry``; None when the page carries no geometry.
    #: Only when this and ``lines`` agree in count can the finished page
    #: set the block line for line.
    line_boxes: list | None = None

    @property
    def first_line_indent(self) -> bool:
        return (self.style or "") == "first-line-indent:yes"

    @property
    def line_for_line(self) -> bool:
        """True when every printed line has its text and its place."""
        return bool(
            self.lines
            and self.line_boxes
            and len(self.lines) == len(self.line_boxes)
        )


@dataclass
class BookPageEntry:
    """One photographed sheet, placed and numbered in the soft copy."""

    page_id: str
    name: str
    position: int  # 1-based position in the assembled book
    printed_number: int | None
    display_number: str
    number_source: str
    section: str  # FRONT_MATTER | TOC_PAGE | BODY
    items: list[PageItem] = field(default_factory=list)
    footnotes: list[str] = field(default_factory=list)
    #: The emphasis spans of each footnote, one list per entry of
    #: ``footnotes`` and in the same order (EmphasisSpan). Kept beside the
    #: strings rather than folded into them because every reader of
    #: ``footnotes`` — the plain text, the word count, the Word marker
    #: search — wants the words alone, and a note whose italics went
    #: missing was exactly what the emphasis proof of 2026-10-01 found:
    #: the body kept its case names in italic and the notes printed roman.
    #: May be shorter than ``footnotes`` (an entry built by hand, or from
    #: plain text); read it through ``footnote_emphasis_at``.
    footnote_emphasis: list[list] = field(default_factory=list)
    #: Which numeral the printed folio uses, "arabic" or "roman", and the
    #: folio exactly as read. Roman and arabic folios are separate
    #: sequences and are never compared with each other.
    printed_numeral: str = "arabic"
    printed_text: str = ""
    #: The running header the sheet itself prints, if any, and where its
    #: page number sits. Nothing else is ever put at the head or foot of a
    #: page: what the photograph shows is what the finished page carries.
    running_header: PageItem | None = None
    folio_position: str = "unknown"
    warnings: list[str] = field(default_factory=list)
    has_reading: bool = False
    accurate_reading: bool = False
    is_title_page: bool = False
    is_copyright_page: bool = False
    is_toc_page: bool = False
    is_cover: bool = False
    cover_side: str | None = None  # "front" | "back" when is_cover
    is_blank: bool = False
    kind_locked: bool = False  # the reviewer set the kind by hand
    excluded: bool = False
    #: The paragraphs that meet the sheets on either side, kept so the page
    #: break can be judged without reloading every layout document.
    flow_head: str | None = None
    flow_tail: str | None = None
    #: How this sheet follows the one before it — one of the JOIN_* values
    #: in mdcs.continuity. Evidence about page order that is independent of
    #: the printed page number, and often more reliable than it.
    join_before: str = JOIN_UNKNOWN
    #: How many places on this sheet the reader could not make out. Each one
    #: appears in the soft copy as UNREADABLE_PLACEHOLDER.
    unreadable_spans: int = 0
    #: True when a sentence running across the break proves this sheet
    #: follows the previous one, whatever the printed numbers say.
    order_confirmed_by_text: bool = False
    #: Set when the reader filed the "v" of a case name as this sheet's
    #: printed page number (mdcs.continuity.versus_line): where in ``items``
    #: the line belongs and its text as read. Whether the folio is then
    #: given up is decided against the neighbouring sheets in
    #: ``_review_roman_folios`` — a front-matter page genuinely numbered v
    #: can carry two capitalised headings too.
    versus_at: int | None = None
    versus_text: str = ""
    #: Every running head the reader found on the sheet, in reading order.
    #: ``running_header`` is the one the finished page prints; the full
    #: list is what ``_recover_case_titles`` weighs across the book, since
    #: the reader sometimes files a case's capitalised title as a head
    #: (EL-132).
    running_heads: list[PageItem] = field(default_factory=list)
    #: Set when the sheet is a second photograph of its neighbour and was
    #: left out for that reason (``_leave_out_repeated_photographs``,
    #: EL-131): the name of the sheet kept in its place.
    repeat_of: str | None = None
    #: Set when the sheet is a page of an index — headed as one, or
    #: carrying on an index from the sheet before (EL-133). Such a page is
    #: never a contents page and adds nothing to the generated contents.
    is_index_page: bool = False
    #: Set when the sheet is a page of notes set at the end of a part or
    #: of the book (EL-136): its notes are its body text, in place.
    is_endnotes_page: bool = False
    #: The folio as the reader read it, when the neighbouring sheets showed
    #: it was misread by one digit and it was set to their number (EL-141).
    folio_corrected_from: str = ""
    #: Set on a sheet uploaded after the book was first read — added to a
    #: finished book through "Add more pages to this book". Such a sheet is
    #: placed by its printed page number (EL-142).
    added_later: bool = False

    @property
    def chapter_title(self) -> str | None:
        """The chapter this page opens, as its running head should name it.

        The title, not the label: a page headed "CHAPTER I" and then "The
        First Journey" is the first journey's opening, and that is what a
        reader expects to see at the head of its recto pages.
        """
        headings = chapter_headings(self.items)
        return headings[0][1] if headings else None

    def footnote_emphasis_at(self, index: int) -> list:
        """The spans of footnote ``index``, or none when none were kept."""
        if 0 <= index < len(self.footnote_emphasis):
            return list(self.footnote_emphasis[index])
        return []

    @property
    def plain_text(self) -> str:
        parts = [item.text for item in self.items]
        if self.footnotes:
            parts.append("\n".join(self.footnotes))
        return "\n\n".join(part for part in parts if part.strip())

    @property
    def word_count(self) -> int:
        return sum(len(item.text.split()) for item in self.items)

    @property
    def folio_label(self) -> str:
        """The folio as the *review* shows it, marking an inferred number.

        "424?" is for the studio and the cloud page's "Before you download"
        review (``store_adapter.review_of`` names a doubtful sheet by it),
        where a reviewer needs to see which numbers were read off the page
        and which were worked out from the neighbours. It is not what the
        finished book prints — that is :attr:`printed_label`.
        """
        if not self.display_number:
            return ""
        if self.number_source == NUMBER_ESTIMATED:
            return f"{self.display_number}?"
        return self.display_number

    @property
    def printed_label(self) -> str:
        """The folio the finished Word and PDF pages print.

        Plain, as a printed book prints it: the number read off the sheet,
        or — when none could be read — the number its neighbours give it,
        without a question mark and without a note. The owner's instruction
        on the a1159938 sourcebook (2026-10-01, 104 sheets with no readable
        folio) was exact: "What is in the hard copy book should be what you
        give me in the PDF … if you are following a page number, 1, 2, 3,
        4, 5, just follow the order." A "424?" with a painted explanation
        under it is review apparatus, and the review keeps it
        (:attr:`folio_label`, ``warnings``); the deliverable does not.

        Leaves that a printed book leaves unnumbered — the covers, the
        title page, the copyright page, blank leaves — print nothing,
        whatever number the sequence gives them for counting.
        """
        if (
            self.is_cover
            or self.is_title_page
            or self.is_copyright_page
            or self.is_blank
        ):
            return ""
        return self.display_number

    @property
    def folio_note(self) -> str:
        """Why a question-marked folio is believed to be in this position."""
        if self.number_source != NUMBER_ESTIMATED or not self.display_number:
            return ""
        if self.order_confirmed_by_text:
            return (
                "Original page number unclear · position confirmed by "
                "sequence and a continuing sentence"
            )
        return "Original page number unclear · position inferred from sequence"


@dataclass
class TocEntry:
    title: str
    display_number: str
    page_id: str
    level: int = 1
    #: The heading text this entry points at, when it differs from the
    #: title — a merged "CHAPTER I · The First Journey" links to the
    #: heading "The First Journey".
    heading: str | None = None

    @property
    def target(self) -> str:
        return self.heading or self.title


#: How a notice is weighted on the page that shows it — see ``Notice``.
NOTICE_CHECK = "check"
NOTICE_HANDLED = "handled"
NOTICE_RECORD = "record"


class Notice(str):
    """A sentence the assembler wants read, and how much it should worry anyone.

    A ``str``, so every place that already prints ``draft.notices`` — the
    studio page, the cloud page, the tests that match wording — goes on
    working unchanged. What it adds is the one thing those places could not
    tell from the sentence: whether the person has to *do* anything about
    it. On the owner's 1,104-sheet sourcebook the cloud page showed eleven
    sentences at one weight, and "nothing is missing" sat beside "a
    photograph may be missing" as if they were the same kind of news.

    ``check``: the assembler saw something it could not settle — look.
    ``handled``: it saw something and dealt with it — know, and undo it if
    it was wrong. ``record``: a count worth having, with no action behind
    it. A plain string is a ``check``: whatever nobody classified gets eyes
    on it rather than being tucked away.

    ``details`` carries every named item when the sentence names only the
    first few, so the page can show the rest without a longer sentence —
    eleven pairs of repeated photographs are a list, not a clause.
    """

    tier: str
    details: tuple[str, ...]

    def __new__(
        cls,
        text: str,
        *,
        tier: str = NOTICE_CHECK,
        details: Sequence[str] = (),
    ) -> "Notice":
        notice = super().__new__(cls, text)
        notice.tier = tier
        notice.details = tuple(details)
        return notice

    @staticmethod
    def tier_of(notice: str) -> str:
        return getattr(notice, "tier", NOTICE_CHECK)

    @staticmethod
    def details_of(notice: str) -> tuple[str, ...]:
        return tuple(getattr(notice, "details", ()))


#: How many named things a sentence carries before it says "and N more".
#: The rest travel on the notice as ``details`` for the page to show.
INLINE_NAMED = 3


def _name_some(items: Sequence[str], *, sep: str = ", ") -> str:
    shown = list(items[:INLINE_NAMED])
    more = len(items) - INLINE_NAMED
    if more > 0:
        shown.append(f"and {more} more")
    return sep.join(shown)


@dataclass
class BookDraft:
    """The assembled soft copy, ready to preview and export."""

    title: str
    author: str
    entries: list[BookPageEntry] = field(default_factory=list)
    toc: list[TocEntry] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)

    regenerate_toc: bool = False
    #: Open a book that has no photographed title page or cover with a
    #: generated title leaf (a title page and its copyright verso). Off by
    #: default: the finished book has one page per photograph and no page
    #: the photographs did not give it (owner, 2026-10-21).
    generate_title_leaf: bool = False
    #: The heading the generated contents page prints, and — when set —
    #: the sheet it is placed immediately before. A book of law reports
    #: whose chronological index of cases was not photographed gets its
    #: generated case list under that name, in that index's place: in
    #: front of the alphabetical index (EL-135). Every other book keeps
    #: "Contents", placed as ``build_render_plan`` always placed it.
    toc_title: str = "Contents"
    toc_before_page_id: str | None = None
    #: What the book's own title page says it is — title, edition, volume
    #: and part, editors, publisher — read by ``mdcs.book_identity`` from
    #: the reader's blocks (EL-145). ``title`` above stays the title as
    #: printed (or as typed), because running heads and the cover text are
    #: matched against the page; ``display_title`` and ``full_name`` below
    #: are what a person sees inside the files and on the file itself.
    identity: Any = None
    #: Whether ``title`` was typed by the reviewer rather than read off the
    #: pages. A typed title is kept exactly as typed, shouting or not: the
    #: person who typed it meant it.
    title_typed: bool = False

    @property
    def display_title(self) -> str:
        """The title set the way a title page would set it.

        A title read off a cover in capitals is given title case for the
        Word document's own title, the PDF's metadata and the generated
        pages; a typed title, or one the pages did not yield, is used as
        it is.
        """
        identity = self.identity
        if self.title_typed or identity is None or not identity.found:
            return self.title
        return identity.display_title or self.title

    @property
    def full_name(self) -> str:
        """The name that tells this book from the others in the set.

        The display title followed by the edition, the volume and the part
        the title page printed. This is what the download is called, so
        Part I and Part II of one edition land in a folder under two names
        (EL-145). Falls back to ``title`` when the pages gave nothing.
        """
        identity = self.identity
        if self.title_typed or identity is None or not identity.found:
            return self.title
        return identity.full_name or self.title

    @property
    def included_entries(self) -> list[BookPageEntry]:
        return [entry for entry in self.entries if not entry.excluded]

    @property
    def body_entries(self) -> list[BookPageEntry]:
        return [
            entry
            for entry in self.included_entries
            if not (
                entry.is_title_page
                or entry.is_copyright_page
                or entry.is_toc_page
                or entry.is_cover
                or entry.is_blank
            )
        ]

    @property
    def chapter_count(self) -> int:
        return sum(entry.level == 1 for entry in self.toc) if self.toc else 0

    @property
    def unread_count(self) -> int:
        return sum(
            not entry.has_reading for entry in self.included_entries
        )

    @property
    def rough_count(self) -> int:
        return sum(
            entry.has_reading and not entry.accurate_reading
            for entry in self.included_entries
        )

    @property
    def attention_count(self) -> int:
        return sum(
            bool(entry.warnings) for entry in self.included_entries
        )


# --------------------------------------------------------------------------
# Saved reviewer adjustments


#: What a book is called when the reviewer has typed no title and the pages
#: carry no detectable one. Named rather than inline so a caller that knows a
#: better name — the cloud adapter knows the one the owner typed when the
#: book was created — can recognise the fallback instead of matching a string.
UNTITLED_BOOK = "Complete Book"


def default_book_settings() -> dict[str, Any]:
    return {
        "title": "",
        "author": "",
        "numbers": {},  # page_id -> display number the reviewer typed
        "excluded": [],  # page_ids left out of the soft copy
        "kinds": {},  # page_id -> manual page kind (cover, blank, ...)
        # Keep the contents as shot: the finished book has one page per
        # photograph, no more (owner, 2026-10-21). True rebuilds it, which
        # can take more pages than the photographed list did.
        "regenerate_toc": False,
        "generate_title_leaf": False,  # a generated title page and verso
        "arranged_fingerprint": "",  # page set the auto-arrange last ran on
        "deposit": {},  # how the batch is described to a repository (mdcs.deposit)
    }


def settings_path(store: "ProjectStore", batch_id: str) -> Path:
    return store.batch_workspace(batch_id) / SETTINGS_FILENAME


def load_book_settings(
    store: "ProjectStore", batch_id: str
) -> dict[str, Any]:
    settings = default_book_settings()
    path = settings_path(store, batch_id)
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return settings
    if isinstance(saved, dict):
        for key, value in saved.items():
            if key in settings and isinstance(value, type(settings[key])):
                settings[key] = value
    return settings


def save_book_settings(
    store: "ProjectStore", batch_id: str, settings: dict[str, Any]
) -> None:
    path = settings_path(store, batch_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8"
    )


# --------------------------------------------------------------------------
# Page understanding


def _roman(number: int) -> str:
    """Lowercase roman numerals, the way books number their front matter."""
    values = (
        (1000, "m"), (900, "cm"), (500, "d"), (400, "cd"),
        (100, "c"), (90, "xc"), (50, "l"), (40, "xl"),
        (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"),
    )
    if number <= 0:
        return ""
    result = []
    for value, numeral in values:
        while number >= value:
            result.append(numeral)
            number -= value
    return "".join(result)


def _items_from_document(document: LayoutDocument) -> tuple[
    list[PageItem], list[str], list[list]
]:
    """The page's styled reading flow, minus page furniture.

    ``page_flow`` already drops printed page numbers, running headers, and
    unaccepted reconstructions, so what remains is book text. The third
    value is the footnotes' emphasis, one list of spans per footnote, read
    off the same blocks ``page_flow`` flattened to text — so a note's
    italic case name is set in italic in the finished book, as the body's
    is.
    """
    flow, footnotes = page_flow(document)
    items: list[PageItem] = []
    for part in flow:
        if part.kind == "page_header":
            role = part.role or ""
            kind = CHAPTER if role in _CHAPTER_ROLES else SECTION
        elif part.kind == "special_passage":
            kind = SPECIAL
        else:
            kind = PARAGRAPH
        items.append(
            _item_from_block(
                kind, part.text, part.block, getattr(document, "geometry", None)
            )
        )
    footnote_emphasis = [
        list(block.emphasis) for block in page_footnote_blocks(document)
    ]
    return _upright(items), footnotes, footnote_emphasis


def _upright(items: list[PageItem]) -> list[PageItem]:
    """A page photographed sideways, its boxes turned upright again.

    The copyright page of Volume Two (Part I) was photographed on its side:
    every block's box came back taller than wide, and the finished page set
    them as a staircase of narrow columns (owner, 2026-10-31). When most
    worded blocks are more than twice as tall as wide, the page is turned
    back. The reading order says which way: text turned anticlockwise runs
    bottom to top, so its first block is the photograph's leftmost. The
    measured lines were traced across the sideways photograph and are
    dropped; the block boxes are kept, turned.
    """
    worded = [item for item in items if item.box is not None and len(item.text.split()) >= 4]
    tall = [item for item in worded if item.box[3] > 2 * item.box[2]]
    if len(worded) < 2 or 2 * len(tall) <= len(worded):
        return items
    anticlockwise = worded[0].box[0] <= worded[-1].box[0]

    def turned(box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        x, y, width, height = box
        if anticlockwise:
            return (1.0 - (y + height), x, height, width)
        return (y, 1.0 - (x + width), height, width)

    return [
        replace(item, box=turned(item.box) if item.box is not None else None, line_boxes=None)
        for item in items
    ]


def _mark_unreadable_spans(spans: Sequence[Any]) -> list:
    """The spans with their fragments marked the way the text was.

    An emphasis span names the fragment it covers; ``emphasised_runs``
    searches the text for it and, failing, skips the span — the words are
    always kept, only the styling is lost. So rewriting ⟦unclear⟧ to [...]
    in the text can never crash a render, but it does leave a span whose
    fragment held the marker unmatched. Rewriting the fragment the same
    way keeps such a span pointing at its words. A span whose model cannot
    be copied is passed through untouched rather than lost.
    """
    marked = []
    for span in spans:
        text = getattr(span, "text", None)
        if not isinstance(text, str) or not _UNREADABLE_MARKER.search(text):
            marked.append(span)
            continue
        rewritten, _ = mark_unreadable(text)
        try:
            marked.append(span.model_copy(update={"text": rewritten}))
        except AttributeError:
            marked.append(span)
    return marked


def _item_from_block(
    kind: str, text: str, block: Any | None, geometry: Any | None = None
) -> PageItem:
    """A page item that remembers how the reader saw the block set.

    ``geometry`` is the page's measured line geometry (PageGeometry); the
    block's own line boxes are looked up by its id, so an item knows where
    each of its printed lines sits when the photograph was measured.
    """
    if block is None:
        return PageItem(kind, text)
    box = block.bounding_box
    printed = getattr(block, "lines", None)
    # A correction that rewrote the text whole — in either product's
    # editor — leaves lines that no longer add up to it; those are not
    # set, or the finished page would show the reading the person
    # corrected away. Lines that still agree are kept.
    if printed and not printed_lines_agree(printed, block.text):
        printed = None
    line_boxes = None
    if geometry is not None:
        found = getattr(geometry, "lines", {}).get(block.id)
        if found:
            line_boxes = list(found)
    return PageItem(
        kind,
        text,
        block_kind=str(block.kind),
        role=block.role,
        style=block.style,
        alignment=block.alignment,
        box=(
            (float(box.x), float(box.y), float(box.width), float(box.height))
            if box is not None
            else None
        ),
        emphasis=list(block.emphasis),
        label=block.label,
        lines=list(printed) if printed else None,
        line_boxes=line_boxes,
    )


#: Where a page number may sit, as the reading schema names the places.
_FOLIO_POSITIONS = (
    "top_left",
    "top_center",
    "top_right",
    "bottom_left",
    "bottom_center",
    "bottom_right",
)


def _folio_value(text: str) -> int | None:
    """The number a folio reads as, arabic or roman, or None."""
    token = _FOLIO_WRAPPING.sub("", text.strip())
    if not token:
        return None
    if token.isdigit():
        return int(token)
    return roman_to_int(token)


def _is_folio_head(block: Any) -> bool:
    """Whether a running-head block is only the page's number.

    The reader files the printed folio twice on many sheets: in
    ``page_number``, where it belongs, and again as a ``running_header``
    block carrying its box (489 of the owner's 1,103-sheet sourcebook,
    2026-10-21). Printed as a head it stood centred at the top of the page
    while the folio was printed again at the foot. Such a block is not a
    head; it is the one witness to where the folio sits.
    """
    return (
        block.kind == "page_header"
        and (block.role or "") == "running_header"
        and _folio_value(block.text) is not None
    )


def _position_from_box(box: Any, blocks: Sequence[Any]) -> str:
    """Which corner or centre of the page a boxed folio occupies.

    Left, centre and right are judged against the page's own text block
    (the other boxed blocks' extent), because a photograph's framing moves
    the text about the frame; top and bottom against the frame's middle.
    """
    left, right = 0.0, 1.0
    others = [
        other.bounding_box
        for other in blocks
        if other.bounding_box is not None and other.bounding_box is not box
    ]
    if others:
        left = min(float(other.x) for other in others)
        right = max(float(other.x) + float(other.width) for other in others)
    strip = "top" if float(box.y) + float(box.height) / 2 < 0.5 else "bottom"
    centre = float(box.x) + float(box.width) / 2
    span = right - left
    share = (centre - left) / span if span > 0 else 0.5
    if share < 0.33:
        side = "left"
    elif share > 0.67:
        side = "right"
    else:
        side = "center"
    return f"{strip}_{side}"


def _page_furniture(document: Any) -> tuple[PageItem | None, str]:
    """The running header the sheet prints, and where its folio sits.

    The folio's place is what the reader reported, when it reported one;
    failing that, where the reader boxed the number as a head
    (:func:`_is_folio_head`); failing both, unknown — and
    :func:`_settle_folio_positions` then gives the sheet the place the
    rest of the book shows.
    """
    header: PageItem | None = None
    position = "unknown"
    boxed: str | None = None
    blocks = sorted(document.blocks, key=lambda item: (item.order, item.id))
    for block in blocks:
        if block.reconstructed and not block.accepted:
            continue
        if _is_folio_head(block):
            if boxed is None and block.bounding_box is not None:
                boxed = _position_from_box(block.bounding_box, blocks)
            continue
        if (
            header is None
            and block.kind == "page_header"
            and (block.role or "") == "running_header"
            and block.text.strip()
        ):
            header = _item_from_block(SECTION, block.text.strip(), block)
            if _UNREADABLE_MARKER.search(header.text):
                # A running head is presented like any other text: the
                # reader's ⟦unclear⟧ becomes the reviewer's gap (EL-192).
                header = replace(
                    header,
                    text=mark_unreadable(header.text)[0],
                    emphasis=_mark_unreadable_spans(header.emphasis),
                )
        elif block.kind == "page_number" and (block.style or "").startswith(
            "position:"
        ):
            position = block.style.split(":", 1)[1] or "unknown"
    if position not in _FOLIO_POSITIONS and boxed is not None:
        position = boxed
    return header, position


def _running_heads(document: Any) -> list[PageItem]:
    """Every running head the sheet prints, in reading order (EL-132).

    A head that is only the page's number is the folio, not a head
    (:func:`_is_folio_head`), and is left out.
    """
    return [
        _item_from_block(SECTION, block.text.strip(), block)
        for block in sorted(document.blocks, key=lambda item: (item.order, item.id))
        if not (block.reconstructed and not block.accepted)
        and block.kind == "page_header"
        and (block.role or "") == "running_header"
        and block.text.strip()
        and not _is_folio_head(block)
    ]


def _settle_folio_positions(entries: Sequence["BookPageEntry"]) -> None:
    """Give every numbered sheet whose folio position is unknown the
    position the book's other sheets show.

    A book prints its page numbers in one place. Where the sheets that do
    say where (from the reader, or from a boxed number) put them in the
    corners, the side follows the page: odd numbers on the right-hand
    page, even on the left — checked against those sheets, and dropped
    for the majority side where the book does not keep to it. Where they
    put them in the centre, every sheet's is centred. Nothing is done for
    a book no sheet of which says where its numbers are: the export then
    prints them at the foot, centred, as before.
    """
    known = [
        entry
        for entry in entries
        if not entry.excluded
        and entry.has_reading
        and entry.folio_position in _FOLIO_POSITIONS
    ]
    if not known:
        return
    strips = Counter(entry.folio_position.split("_", 1)[0] for entry in known)
    strip = strips.most_common(1)[0][0]
    sides = Counter(entry.folio_position.split("_", 1)[1] for entry in known)
    if sides["left"] + sides["right"] < sides["center"]:
        side_for = lambda entry: "center"  # noqa: E731
    else:
        agree = disagree = 0
        for entry in known:
            side = entry.folio_position.split("_", 1)[1]
            value = _folio_value(entry.display_number)
            if side == "center" or value is None:
                continue
            if ("right" if value % 2 else "left") == side:
                agree += 1
            else:
                disagree += 1
        majority = "right" if sides["right"] >= sides["left"] else "left"
        if agree >= disagree and agree:

            def side_for(entry: "BookPageEntry") -> str:
                value = _folio_value(entry.display_number)
                if value is None:
                    return majority
                return "right" if value % 2 else "left"

        else:
            side_for = lambda entry: majority  # noqa: E731
    for entry in entries:
        if entry.folio_position in _FOLIO_POSITIONS or not entry.display_number:
            continue
        entry.folio_position = f"{strip}_{side_for(entry)}"


def _looks_like_heading(line: str) -> bool:
    words = line.split()
    if not words or len(words) > _HEADING_MAX_WORDS:
        return False
    if line.rstrip().endswith((".", ",", ";", ":", "…")):
        return False
    if _CHAPTER_LINE_PATTERN.match(line.strip()):
        return True
    letters = [char for char in line if char.isalpha()]
    if letters and all(char.isupper() for char in letters):
        return True
    return False


def _items_from_plain_text(text: str) -> list[PageItem]:
    """Heuristic structure for a page that has only plain corrected text."""
    paragraphs = [
        part.strip()
        for part in re.split(r"\f|\n\s*\n", text)
        if part.strip()
    ]
    items: list[PageItem] = []
    for index, paragraph in enumerate(paragraphs):
        first_line = paragraph.splitlines()[0]
        if (
            index == 0
            and len(paragraph.splitlines()) == 1
            and _looks_like_heading(first_line)
        ):
            items.append(PageItem(CHAPTER, paragraph))
        else:
            items.append(PageItem(PARAGRAPH, paragraph))
    return items


def _page_lines(items: Sequence[PageItem]) -> list[str]:
    return [
        line.strip()
        for item in items
        for line in item.text.splitlines()
        if line.strip()
    ]


def _names_other_front_matter(items: Sequence[PageItem]) -> bool:
    """Whether the page is headed as an index, table of cases, and so on.

    Both the recognised headings and the page's first line are checked:
    a reader that files "ALPHABETICAL INDEX OF CASES REPORTED" as a body
    paragraph rather than a heading has still told us what the page is.
    """
    for item in items:
        if item.kind in (CHAPTER, SECTION) and _NOT_TOC_HEADING_PATTERN.match(
            " ".join(item.text.split())
        ):
            return True
    lines = _page_lines(items)
    return bool(lines) and bool(
        _NOT_TOC_HEADING_PATTERN.match(" ".join(lines[0].split()))
    )


def _dot_leader_numbers_run_forward(lines: Sequence[str]) -> bool:
    """Whether the page numbers at the ends of the lines never go backwards.

    A contents list follows the book, so its numbers climb down the page.
    An index or a table of cases is alphabetical, so its numbers jump about
    — which is how a page of dot leaders that carries no heading is told
    apart from a contents page. A list that goes backwards even once is
    left alone: with the page kept, a wrong guess costs nothing.
    """
    numbers = [
        int(match.group(1))
        for match in (_TOC_LINE_PATTERN.match(line) for line in lines)
        if match
    ]
    return all(a <= b for a, b in zip(numbers, numbers[1:]))


def _looks_like_toc(items: Sequence[PageItem], *, before_body: bool = True) -> bool:
    """Whether a page reads as the book's own table of contents.

    Deliberately strict, because a page that is wrongly taken for the
    contents is *replaced* by the generated one and its photographed text
    leaves the book (see ``_NOT_TOC_HEADING_PATTERN``). A page qualifies
    only when it is headed Contents / Table of Contents, or when it sits
    before the first body page, is mostly dot-leader lines ending in page
    numbers, and those numbers run forward the way a contents list does.
    Anything headed as an index, a table of cases or statutes, a
    bibliography or a glossary never qualifies. In doubt, the page is kept.
    """
    if _names_other_front_matter(items):
        return False
    for item in items:
        if item.kind in (CHAPTER, SECTION) and _TOC_HEADING_PATTERN.match(
            item.text.strip()
        ):
            return True
    if not before_body:
        return False
    lines = _page_lines(items)
    if len(lines) < _MIN_TOC_LINES:
        return False
    dotted = sum(bool(_TOC_LINE_PATTERN.match(line)) for line in lines)
    return (
        dotted >= _MIN_TOC_LINES
        and dotted / len(lines) >= _MIN_TOC_LINE_SHARE
        and _dot_leader_numbers_run_forward(lines)
    )


def _apply_manual_kind(entry: BookPageEntry, kind: str) -> None:
    """A reviewer-assigned kind overrides every automatic guess."""
    if kind not in MANUAL_KINDS or kind == KIND_AUTO:
        return
    entry.kind_locked = True
    if kind == KIND_FRONT_COVER:
        entry.is_cover = True
        entry.cover_side = "front"
        entry.section = FRONT_MATTER
    elif kind == KIND_BACK_COVER:
        entry.is_cover = True
        entry.cover_side = "back"
    elif kind == KIND_TITLE:
        entry.is_title_page = True
        entry.section = FRONT_MATTER
    elif kind == KIND_COPYRIGHT:
        entry.is_copyright_page = True
        entry.section = FRONT_MATTER
    elif kind == KIND_TOC:
        entry.is_toc_page = True
        entry.section = TOC_PAGE
    elif kind == KIND_BLANK:
        entry.is_blank = True
    # KIND_PAGE locks the entry as an ordinary page: no flags set.


def _qualifies_as_title_page(entry: BookPageEntry) -> bool:
    return (
        entry.has_reading
        and not entry.excluded
        and entry.printed_number is None
        and entry.word_count <= _TITLE_PAGE_MAX_WORDS
        and not _looks_like_copyright_page(entry)
        and any(item.kind == CHAPTER for item in entry.items)
    )


def _looks_like_copyright_page(entry: BookPageEntry) -> bool:
    """Whether a short, unnumbered front page carries publication matter."""
    text = " ".join(entry.plain_text.lower().split())
    if not text or entry.printed_number is not None:
        return False
    signals = {
        "copyright": "copyright" in text or "©" in text,
        "rights": "all rights reserved" in text,
        "isbn": "isbn" in text,
        "publisher": "published by" in text or "printed by" in text,
        "typesetter": "typeset" in text,
    }
    return signals["copyright"] or sum(signals.values()) >= 2


def _mostly_non_text(entry: BookPageEntry) -> bool:
    """Whether the sheet's readable words take up little of its photograph.

    Judged from the boxes the reader drew, so a reading made before boxes
    existed cannot qualify: with nothing to measure, the answer is no, and
    the conservative zero-words rule stands for that sheet.
    """
    if not entry.items:
        return True
    if any(item.box is None for item in entry.items):
        return False
    covered = sum(
        max(0.0, item.box[2]) * max(0.0, item.box[3]) for item in entry.items
    )
    return covered <= _COVER_MAX_TEXT_SHARE


def _detect_covers(entries: Sequence[BookPageEntry]) -> None:
    """Mark the front and back covers.

    The first photograph is the front cover when it reads as artwork (no
    words at all) or as a short cover text while a proper title page
    follows it. The last photograph is the back cover when nothing readable
    is on it, or when its few words sit on what is otherwise picture
    (:func:`_mostly_non_text`) — a closing text page must never be
    swallowed. The source photograph remains visible in the studio so a
    wrong guess can be corrected there. The finished edition reproduces the
    cover photograph itself when it can be fetched, and typesets the
    cover's readable wording only when it cannot — so a sheet taken for a
    back cover by mistake still shows every word it carries, as a picture.
    """
    included = [entry for entry in entries if not entry.excluded]
    if not included:
        return
    first = included[0]
    if (
        not first.kind_locked
        and first.has_reading
        and not first.is_cover
        and first.printed_number is None
    ):
        title_follows = any(
            _qualifies_as_title_page(entry)
            for entry in included[1:_TITLE_PAGE_SEARCH_LIMIT]
            if not entry.kind_locked
        )
        if first.word_count == 0 or (
            first.word_count <= _COVER_MAX_WORDS and title_follows
        ):
            first.is_cover = True
            first.cover_side = "front"
            first.section = FRONT_MATTER
    last = included[-1]
    if (
        last is not first
        and not last.kind_locked
        and last.has_reading
        and not last.is_cover
        and last.printed_number is None
        and (
            last.word_count == 0
            or (
                last.word_count <= _COVER_MAX_WORDS
                and _mostly_non_text(last)
            )
        )
    ):
        last.is_cover = True
        last.cover_side = "back"


def _detect_title_page(entries: Sequence[BookPageEntry]) -> None:
    """Mark the title page: an early, short page led by a title heading."""
    if any(entry.is_title_page for entry in entries):
        return
    for entry in entries[:_TITLE_PAGE_SEARCH_LIMIT]:
        if entry.excluded or not entry.has_reading:
            continue
        if entry.kind_locked or entry.is_cover or entry.is_blank:
            continue
        if entry.printed_number is not None:
            continue
        has_heading = any(
            item.kind in (CHAPTER, SECTION) for item in entry.items
        )
        if (
            has_heading
            and entry.word_count <= _TITLE_PAGE_MAX_WORDS
            and not _looks_like_copyright_page(entry)
        ):
            entry.is_title_page = True
            entry.section = FRONT_MATTER
            return


def _detect_copyright_pages(entries: Sequence[BookPageEntry]) -> None:
    """Keep photographed copyright/edition leaves as bare front matter."""
    for entry in entries[:_TITLE_PAGE_SEARCH_LIMIT]:
        if (
            entry.excluded
            or entry.kind_locked
            or entry.is_cover
            or entry.is_title_page
            or entry.is_blank
        ):
            continue
        if _looks_like_copyright_page(entry):
            entry.is_copyright_page = True
            entry.section = FRONT_MATTER


def _first_body_index(entries: Sequence[BookPageEntry]) -> int:
    """Where the body's own (arabic) numbering starts, in ``entries``.

    Everything before it is front matter in the book's own terms. When no
    sheet carries an arabic folio the whole book counts as "before the
    body", which is how it was always treated.
    """
    for index, entry in enumerate(entries):
        if (
            not entry.excluded
            and entry.printed_number is not None
            and entry.printed_numeral == "arabic"
        ):
            return index
    return len(entries)


def _headed_as_index(entry: BookPageEntry) -> bool:
    """Whether the sheet is headed as an index, in its text or its head.

    The running head counts: a continuation page of the sourcebook's
    "Alphabetical Index of Cases Reported" carries that name only as its
    running head (Part I, page ix).
    """
    if _names_other_front_matter(entry.items):
        return True
    return any(
        _NOT_TOC_HEADING_PATTERN.match(" ".join(head.text.split()))
        for head in entry.running_heads
    )


def _opens_new_part(entry: BookPageEntry) -> bool:
    """Whether the sheet starts something an index cannot run on into.

    A chapter or case title, or a contents heading, ends an index: the
    first case of the sourcebook follows its indexes directly.
    """
    return any(
        item.kind == CHAPTER
        or (
            item.kind == SECTION
            and _TOC_HEADING_PATTERN.match(item.text.strip())
        )
        for item in entry.items
    )


def _detect_toc_pages(entries: Sequence[BookPageEntry]) -> None:
    """Mark the book's own contents page(s), including continuations.

    A contents page is recognised by its heading anywhere in the book, and
    by its shape — dot leaders ending in page numbers that run forward —
    only among the sheets before the body's first numbered page. A sheet
    that follows a recognised contents page and keeps that shape without
    the heading is the contents spilling over, and is marked too; but it
    is held to the same tests, so an index that happens to come straight
    after the contents is not swallowed with it (UAT 2026-10-01, book
    a1159938, where the index leaves were lost this way).
    """
    body_start = _first_body_index(entries)
    previous_was_toc = False
    in_index = False
    for index, entry in enumerate(entries):
        if entry.excluded:
            continue
        if entry.is_blank:
            # A blank leaf inside an index does not end it.
            previous_was_toc = False
            continue
        if entry.is_title_page or entry.is_copyright_page or entry.is_cover:
            previous_was_toc = in_index = False
            continue
        # An index — headed as one, or carrying on from a sheet that is one
        # — is never a contents page (EL-133). Book owner's review of Part
        # II (2026-10-07): the Chronological Index of Cases runs over
        # several sheets, and the ones without its heading — dot leaders,
        # page numbers running forward — were taken for contents pages and
        # replaced, so the index came out "cut short". The owner's rule: a
        # photographed page is replaced only when it is headed Contents.
        if _headed_as_index(entry) or (in_index and not _opens_new_part(entry)):
            entry.is_index_page = True
            in_index = True
        else:
            in_index = False
        if entry.kind_locked:
            previous_was_toc = entry.is_toc_page
            continue
        if entry.is_index_page:
            previous_was_toc = False
            continue
        before_body = index < body_start
        if _looks_like_toc(entry.items, before_body=before_body):
            entry.is_toc_page = True
            entry.section = TOC_PAGE
            previous_was_toc = True
            continue
        if previous_was_toc and before_body and not _names_other_front_matter(
            entry.items
        ):
            # A contents list that spills onto the next sheet keeps the
            # dotted number lines but loses the "Contents" heading.
            lines = _page_lines(entry.items)
            dotted = sum(bool(_TOC_LINE_PATTERN.match(line)) for line in lines)
            if (
                lines
                and dotted / len(lines) >= _MIN_TOC_LINE_SHARE
                and _dot_leader_numbers_run_forward(lines)
            ):
                entry.is_toc_page = True
                entry.section = TOC_PAGE
                continue
        previous_was_toc = False


def _detect_book_title(
    entries: Sequence[BookPageEntry],
) -> tuple[str, str]:
    """Best guess at the book's title and author from its display pages.

    Layout readers sometimes preserve a title page as several ``title``
    blocks — one line for the authors' names in the established short title,
    another for the work itself, then edition and publisher lines. Taking
    only the first block turns a real title into a fragment. The front cover
    often carries the same title in one complete block, so it is valid
    evidence too; prefer the longest printed title candidate across the
    cover and title page.
    """
    title_page = next(
        (entry for entry in entries if entry.is_title_page), None
    )
    if title_page is None:
        title_page = next(
            (
                entry
                for entry in entries
                if not entry.excluded and entry.items
            ),
            None,
        )
    if title_page is None:
        return "", ""
    title_sources = [title_page]
    front_cover = next(
        (
            entry
            for entry in entries
            if entry.is_cover and entry.cover_side == "front"
        ),
        None,
    )
    if front_cover is not None and front_cover is not title_page:
        title_sources.append(front_cover)
    title_candidates = [
        " ".join(item.text.split())
        for source in title_sources
        for item in source.items
        if item.kind == CHAPTER and item.text.strip()
    ]
    if not title_candidates:
        title_candidates = [
            " ".join(item.text.split())
            for item in title_page.items
            if item.kind == SECTION and item.text.strip()
        ]
    title = max(title_candidates, key=len, default="")
    author = ""
    if title_page.is_title_page:
        # On a real title page, the author is usually the first short
        # non-heading line that is not the title itself.
        for item in title_page.items:
            if item.kind in (CHAPTER, SECTION):
                continue
            candidate = " ".join(item.text.split())
            if candidate and len(candidate.split()) <= 8:
                author = candidate
                break
    return title, author


# --------------------------------------------------------------------------
# Whole-book judgements: a sheet shot twice, a title read as a running head,
# a page of end notes. Each needs more than the one sheet to decide.

#: A word, for telling a second photograph of a sheet from the sheet: three
#: letters or more, so folios, initials and section numbers do not count.
_REPEAT_WORD = re.compile(r"[^\W\d_]{3,}")
#: Both sheets must carry at least this many such words — a near-empty
#: sheet (a blank leaf with a running head, a half-title) resembles every
#: other near-empty sheet and proves nothing — and share at least this
#: much of them (Jaccard: shared words over all words).
_REPEAT_MIN_WORDS = 15
_REPEAT_MIN_SIMILARITY = 0.8


def _sheet_words(entry: BookPageEntry) -> set[str]:
    texts = [item.text for item in entry.items]
    texts.extend(entry.footnotes)
    texts.extend(head.text for head in entry.running_heads)
    return {word.casefold() for word in _REPEAT_WORD.findall(" ".join(texts))}


def _folio_key(entry: BookPageEntry) -> tuple[str, int] | None:
    if entry.printed_number is None:
        return None
    return (entry.printed_numeral, entry.printed_number)


def _clearer_reading(
    first: BookPageEntry, second: BookPageEntry
) -> tuple[BookPageEntry, BookPageEntry]:
    """(kept, left out): fewer unreadable places, then more words, then first."""

    def rank(entry: BookPageEntry) -> tuple[int, int, int]:
        words = entry.word_count + sum(len(note.split()) for note in entry.footnotes)
        return (entry.unreadable_spans, -words, entry.position)

    return (first, second) if rank(first) <= rank(second) else (second, first)


def _leave_out_repeated_photographs(
    entries: Sequence[BookPageEntry], notices: list[str]
) -> None:
    """Leave out a sheet that is a second photograph of the sheet before it.

    Book owner's review of Part II of the Ghana constitutional-law
    sourcebook (cloud book 2782009f, 2026-10-07, EL-131): sheets 1–22 were
    eleven adjacent pairs — every front-matter page and the first case's
    first page had been photographed twice. Each pair was typeset twice,
    so the copyright page appeared twice, every folio after it was paired
    ("v, v, vi, vi"), and the first case was printed twice over.

    Two sheets are one page photographed twice when they carry the same
    printed folio (or neither carries one) and nearly the same words: a
    word-set similarity of at least ``_REPEAT_MIN_SIMILARITY`` over words
    of three letters or more, both sheets carrying at least
    ``_REPEAT_MIN_WORDS`` of them. On the two real books that separates
    exactly the eleven pairs (similarity 0.90–1.00) from every other
    neighbouring pair (at most 0.68, and those carry different folios).

    The clearer reading is kept — fewer places the reader could not make
    out, then more words, then the earlier photograph — and the other is
    left out the way a reviewer leaves a sheet out, never deleted. A sheet
    whose kind the reviewer set by hand is never the one left out, which
    is how a wrong guess is undone: set the sheet's kind to "Ordinary
    page" in the studio.
    """
    repeats: list[tuple[BookPageEntry, BookPageEntry]] = []
    kept: BookPageEntry | None = None
    kept_words: set[str] = set()
    for entry in entries:
        if entry.excluded:
            # Left out by the reviewer: as though it were not there.
            continue
        if not entry.has_reading:
            kept, kept_words = None, set()
            continue
        words = _sheet_words(entry)
        if (
            kept is not None
            and _folio_key(kept) == _folio_key(entry)
            and len(words) >= _REPEAT_MIN_WORDS
            and len(kept_words) >= _REPEAT_MIN_WORDS
            and len(words & kept_words) / len(words | kept_words)
            >= _REPEAT_MIN_SIMILARITY
        ):
            keep, drop = _clearer_reading(kept, entry)
            if drop.kind_locked:
                keep, drop = drop, keep
            if not drop.kind_locked:
                drop.excluded = True
                drop.repeat_of = keep.name
                drop.warnings.append(
                    f"This photograph repeats {keep.name}, so it is left out "
                    f"and {keep.name} — the clearer reading — is kept. If it "
                    "is not a repeat, set its kind to “Ordinary page” to put "
                    "it back."
                )
                repeats.append((drop, keep))
                if keep is entry:
                    kept_words = words
                kept = keep
                continue
        kept, kept_words = entry, words
    if not repeats:
        return
    pairs = [f"{drop.name} repeats {keep.name}" for drop, keep in repeats]
    count = len(repeats)
    noun = "sheet was" if count == 1 else "sheets were"
    notices.append(
        Notice(
            f"{count} {noun} photographed twice: {_name_some(pairs)} — the "
            "clearer reading of each is kept and the repeat left out; "
            "restore a sheet in the studio (set its kind to “Ordinary "
            "page”) if it was not a repeat.",
            tier=NOTICE_HANDLED,
            details=pairs,
        )
    )


#: A repeat that is not the sheet's neighbour needs more to go on: the
#: words must agree more closely, since only chance stands between it and
#: a page of the same case that merely discusses the same things.
_DISTANT_REPEAT_MIN_SIMILARITY = 0.9
#: How many fewer unreadable places a later photograph needs before it is
#: kept in place of the earlier one. Keeping the later sheet moves the page
#: to where the repeat sits, out of the book's order, so one word is not
#: worth it: Part I's sheet 434 reads one place its earlier shot (402)
#: could not, and keeping it would put page 426 after page 436.
_DISTANT_REPEAT_CLEARER_BY = 2


def _folios_agree(first: BookPageEntry, second: BookPageEntry) -> bool:
    """Same printed folio, or one of the two could not be read at all."""
    one, other = _folio_key(first), _folio_key(second)
    return one is None or other is None or one == other


def _printed_span(run: Sequence[BookPageEntry]) -> str:
    """The printed pages a run of consecutive sheets covers, from its folios."""
    numbered = [
        (offset, entry)
        for offset, entry in enumerate(run)
        if entry.printed_number is not None and entry.printed_numeral == "arabic"
    ]
    if not numbered:
        return ""
    first_offset, first = numbered[0]
    last_offset, last = numbered[-1]
    low = first.printed_number - first_offset
    high = last.printed_number + (len(run) - 1 - last_offset)
    if low < 1 or high < low:
        return ""
    return f"printed page {low}" if low == high else f"printed pages {low}–{high}"


def _leave_out_distant_repeats(
    entries: Sequence[BookPageEntry], notices: list[str]
) -> None:
    """Leave out a sheet that repeats one photographed earlier, not just before.

    Part I of the sourcebook (cloud book a1159938, EL-131): sheets 413–444
    are a second photograph of sheets 381–412 (printed pages 405–436),
    word for word, while printed pages 373–404 were never photographed at
    all — the photographer shot one stretch twice and skipped the one
    before it. The neighbour rule cannot see it, and the book printed
    thirty-two pages twice, Thompson v. Attorney-General among them.

    A sheet repeats an earlier kept one when their folios agree (the same
    folio, or one of them unreadable) and their word sets agree to at
    least ``_DISTANT_REPEAT_MIN_SIMILARITY`` over at least
    ``_REPEAT_MIN_WORDS`` words each. On the two real books nothing but
    those thirty-two pairs comes within 0.7. The earlier photograph is
    kept unless the later one has fewer places the reader could not make
    out; a sheet whose kind the reviewer set by hand is never left out.
    Consecutive repeats are named as one range.
    """
    candidates = [
        entry for entry in entries if entry.has_reading and not entry.excluded
    ]
    words = {id(entry): _sheet_words(entry) for entry in candidates}
    kept: list[BookPageEntry] = []
    repeats: list[tuple[BookPageEntry, BookPageEntry]] = []
    for entry in candidates:
        own = words[id(entry)]
        match: BookPageEntry | None = None
        if len(own) >= _REPEAT_MIN_WORDS:
            for earlier in kept:
                theirs = words[id(earlier)]
                if len(theirs) < _REPEAT_MIN_WORDS or not _folios_agree(
                    earlier, entry
                ):
                    continue
                if (
                    len(own & theirs) / len(own | theirs)
                    >= _DISTANT_REPEAT_MIN_SIMILARITY
                ):
                    match = earlier
                    break
        if match is None:
            kept.append(entry)
            continue
        keep, drop = match, entry
        if (
            entry.unreadable_spans
            <= match.unreadable_spans - _DISTANT_REPEAT_CLEARER_BY
        ):
            keep, drop = entry, match
        if drop.kind_locked:
            keep, drop = drop, keep
        if drop.kind_locked:
            kept.append(entry)
            continue
        drop.excluded = True
        drop.repeat_of = keep.name
        drop.warnings.append(
            f"This photograph repeats {keep.name}, taken earlier in the book, "
            "so it is left out. If it is not a repeat, set its kind to "
            "“Ordinary page” to put it back."
        )
        repeats.append((drop, keep))
        if keep is entry:
            kept[kept.index(match)] = entry
        elif drop.unreadable_spans < keep.unreadable_spans:
            keep.warnings.append(
                f"A second photograph of this page, {drop.name}, was left out "
                "as a repeat but reads more of it: compare the two if a word "
                "here is shown as missing."
            )
    if not repeats:
        return
    # Consecutive repeats of consecutive sheets are one stretch shot twice.
    order = {id(entry): index for index, entry in enumerate(candidates)}
    runs: list[list[tuple[BookPageEntry, BookPageEntry]]] = []
    for pair in sorted(repeats, key=lambda pair: order[id(pair[0])]):
        if runs:
            last_drop, last_keep = runs[-1][-1]
            if (
                order[id(pair[0])] == order[id(last_drop)] + 1
                and order[id(pair[1])] == order[id(last_keep)] + 1
            ):
                runs[-1].append(pair)
                continue
        runs.append([pair])
    parts: list[str] = []
    for run in runs:
        drops = [drop for drop, _ in run]
        keeps = [keep for _, keep in run]
        if len(run) == 1:
            text = f"sheet {drops[0].position} repeats sheet {keeps[0].position}"
        else:
            text = (
                f"sheets {drops[0].position}–{drops[-1].position} repeat "
                f"sheets {keeps[0].position}–{keeps[-1].position}"
            )
        span = _printed_span(keeps)
        parts.append(f"{text} ({span})" if span else text)
    count = len(repeats)
    noun = "sheet repeats" if count == 1 else "sheets repeat"
    notices.append(
        Notice(
            f"{count} {noun} a page photographed earlier in the book: "
            f"{_name_some(parts, sep='; ')}. The earlier photograph of each "
            "is kept and the repeat left out; restore a sheet in the studio "
            "(set its kind to “Ordinary page”) if it was not a repeat.",
            tier=NOTICE_HANDLED,
            details=parts,
        )
    )


#: A running head is a page's title when most of its letters are capitals,
#: it has at least this many letters, it is not the book's own recurring
#: head, and the case it names has not been the head in the last few
#: sheets (EL-132).
_TITLE_MIN_CAPITAL_SHARE = 0.6
_TITLE_MIN_LETTERS = 4
_RECURRING_HEAD_SHARE = 0.15
_TITLE_LOOKBACK = 3


def _head_key(text: str) -> str:
    """A head's text compared loosely: the same case named twice matches.

    "BOAMPONG v. ABOAGYE and Others" on a case's first page and
    "Boampong v. Aboagye and Others" on the next are one name, as are
    "DARKWA v. THE REPUBLIC" and "Darkwa v. Republic".
    """
    key = text.casefold()
    key = re.sub(r"[^\w\s]", " ", key)
    key = re.sub(r"\band\s+others?\b", " ", key)
    key = re.sub(r"\bthe\b", " ", key)
    return " ".join(key.split())


def _mostly_capitals(text: str) -> bool:
    letters = [char for char in text if char.isalpha()]
    if len(letters) < _TITLE_MIN_LETTERS:
        return False
    capitals = sum(char.isupper() for char in letters)
    return capitals / len(letters) >= _TITLE_MIN_CAPITAL_SHARE


def recurring_heads(entries: Sequence[BookPageEntry]) -> set[str]:
    """The heads the book prints on page after page, as ``_head_key``s.

    A head is the book's own when it stands on more than
    ``_RECURRING_HEAD_SHARE`` of the read sheets (and on two at least): the
    sourcebook's "A Sourcebook of the Constitutional Law of Ghana" is on
    every verso. Such a head is never a page's title and never a contents
    entry.
    """
    read = [entry for entry in entries if entry.has_reading and not entry.excluded]
    counts: dict[str, int] = {}
    for entry in read:
        for key in {_head_key(head.text) for head in entry.running_heads}:
            if key:
                counts[key] = counts.get(key, 0) + 1
    return {
        key
        for key, count in counts.items()
        if count >= 2 and count > _RECURRING_HEAD_SHARE * len(read)
    }


def _recover_case_titles(
    entries: Sequence[BookPageEntry],
    recurring: set[str],
    notices: list[str],
) -> None:
    """Give a case back the title the reader filed as a running head.

    Book owner's review of the sourcebook, Parts I and II (2026-10-07,
    EL-132): on a case's first page the reader often filed the capitalised
    title — "OSMAN v. TEDAM", "DARKWA v. THE REPUBLIC", "BOAMPONG v.
    ABOAGYE and Others" — as the page's running head, because the next
    sheets print the same name, in Title Case, as their real running head.
    A running head is page furniture, so the title left the body text and
    never reached the contents; the contents named the court or the date
    line under it instead ("Darkwa v Republic captured as Court of
    Appeal").

    A running head is the page's title when it is set mostly in capitals,
    is not the book's recurring head (``recurring_heads``), and the case
    it names has not been the head on any of the ``_TITLE_LOOKBACK``
    sheets before — the first page of a case, not a continuation page.
    Two guards keep an ordinary book's capitalised recto heads where they
    are: the head must not repeat the title of the chapter it sits in (a
    novel heads the pages after a chapter opening with that chapter's
    title), and it must name a case ("v", "ex parte", "in re") or be
    carried on as the head of one of the next sheets. It becomes the
    page's first heading, kept in the body and the contents, and is no
    longer printed as the page's running head.
    """
    included = [
        entry for entry in entries if entry.has_reading and not entry.excluded
    ]
    recovered: list[BookPageEntry] = []
    chapter_key = ""
    for index, entry in enumerate(included):
        earlier = {
            _head_key(head.text)
            for previous in included[max(0, index - _TITLE_LOOKBACK) : index]
            for head in previous.running_heads
        }
        later = {
            _head_key(head.text)
            for following in included[index + 1 : index + 1 + _TITLE_LOOKBACK]
            for head in following.running_heads
        }
        for head in entry.running_heads:
            key = _head_key(head.text)
            if not key or key in recurring or key in earlier:
                continue
            if key == chapter_key or not _mostly_capitals(head.text):
                continue
            if not (_CASE_NAME.search(head.text) or key in later):
                continue
            if any(
                item.kind == CHAPTER and _head_key(item.text) == key
                for item in entry.items
            ):
                break
            text, _ = mark_unreadable(head.text)
            entry.items.insert(
                0,
                replace(
                    head,
                    kind=CHAPTER,
                    role="title",
                    text=text,
                    emphasis=_mark_unreadable_spans(head.emphasis),
                ),
            )
            if entry.versus_at is not None:
                entry.versus_at += 1
            # The page now opens on a heading: it starts something new
            # rather than carrying on the sentence of the sheet before.
            entry.flow_head = None
            others = [other for other in entry.running_heads if other is not head]
            entry.running_header = others[0] if others else None
            recovered.append(entry)
            break
        titles = [item for item in entry.items if item.kind == CHAPTER]
        if titles:
            chapter_key = _head_key(titles[-1].text)
    if recovered:
        count = len(recovered)
        noun = "title" if count == 1 else "titles"
        notices.append(
            Notice(
                f"{count} case {noun} had been read as the page's running "
                f"head ({_describe_pages(recovered)}). Each is set as the "
                "title at the top of its page and listed in the contents.",
                tier=NOTICE_HANDLED,
                details=_page_descriptions(recovered),
            )
        )


#: A page of notes set at the end of a part or of the book (EL-136).
_ENDNOTES_HEADING = re.compile(r"^(?:end\s*notes?|notes)$", re.IGNORECASE)
_ENDNOTES_MIN_NOTES = 5


def _endnote_label(label: str | None) -> str:
    """A note's number as plain text: the reader may keep "⁴¹" or "⁷⁵ᵃ"."""
    return unicodedata.normalize("NFKC", label or "").strip()


def _set_endnotes_as_text(entry: BookPageEntry, document: LayoutDocument) -> None:
    """Make a page of end notes read as what it is: notes, as body text.

    Book owner's review of Part I of the sourcebook (2026-10-07, EL-136):
    the book closes with END NOTES pages — notes 1–40 under that heading on
    one sheet, 41–86 with superscript numbers and no heading on the next,
    and an earlier END NOTES page mid-book. The reader filed every note as
    a ``footnote`` block, which the finished page sets in the footnote
    band at the foot of the page; a page that is nothing *but* notes
    overflowed that band, and the PDF lost the second sheet's notes
    altogether ("86 end notes but only 40 came").

    A sheet is an endnotes page when it is headed END NOTES / NOTES /
    ENDNOTES and carries notes, or carries at least ``_ENDNOTES_MIN_NOTES``
    notes and no body paragraph. Its notes then become the page's
    paragraphs, in reading order, each as its number and its words, with
    the box and the italics the reader gave it — so the page is set where
    the photograph has each note — and the sheet has no footnotes left.
    """
    notes = page_footnote_blocks(document)
    if not notes:
        return
    headed = any(
        item.kind in (CHAPTER, SECTION)
        and _ENDNOTES_HEADING.match(" ".join(item.text.split()))
        for item in entry.items
    )
    unheaded = len(notes) >= _ENDNOTES_MIN_NOTES and not any(
        item.kind == PARAGRAPH for item in entry.items
    )
    if not (headed or unheaded):
        return
    flow, _ = page_flow(document)
    placed: list[tuple[int, int, PageItem]] = [
        (part.block.order if part.block is not None else index, index, item)
        for index, (part, item) in enumerate(zip(flow, entry.items))
    ]
    for offset, block in enumerate(notes):
        label = _endnote_label(block.label)
        text = f"{label} {block.text.strip()}".strip()
        note = _item_from_block(PARAGRAPH, text, block)
        placed.append(
            (block.order, len(flow) + offset, replace(note, label=label or None))
        )
    placed.sort(key=lambda part: (part[0], part[1]))
    entry.items = [item for _, _, item in placed]
    entry.footnotes = []
    entry.footnote_emphasis = []
    entry.is_endnotes_page = True


# --------------------------------------------------------------------------
# Numbering

#: How far a roman folio may sit from the place its roman neighbours give
#: it and still be believed. A sheet or two can be missing from the
#: photographs; a folio twenty places out was not read off this book.
_ROMAN_FOLIO_TOLERANCE = 3


def _review_roman_folios(entries: Sequence[BookPageEntry]) -> None:
    """Give up a roman folio that the sheets around it contradict.

    UAT 2026-10-01 on the cloud book a1159938 (a Ghanaian law sourcebook):
    page 129 is headed "ALUWAH and Others / v / BARTLETT (DISTRICT
    COMMISSIONER) and F. G. CROWTHER". The reader filed the "v" — the
    versus of the case name, centred on its own line — as the printed page
    number. It is a faultless roman five, so the finished book printed
    folio "v" on a sheet between 128 and 130, and the case name lost its
    "v". The folio parser cannot know better from one sheet; this pass can,
    because it sees the neighbours.

    A roman folio is *supported* when a neighbouring roman folio puts it
    within a few places of where it says it is — the ordinary front matter
    case, where iv, v, vi follow each other. An unsupported one is given up
    in two situations, and only those:

    - the sheet carries a versus line (``versus_at``): the "v" goes back
      into the heading where it was read, between the two party names,
      and the sheet is numbered from its neighbours like any unnumbered
      sheet;
    - the folio sits between two arabic folios, e.g. "xi" between 120 and
      122: it is not printed, the sheet is numbered from its neighbours,
      and the page carries a note saying what was read.

    A lone roman folio with no roman neighbour and no arabic sheet on both
    sides — the one roman number the reader managed in a short front
    matter — is left exactly as read. Nothing here touches arabic folios.
    """
    included = [
        entry
        for entry in entries
        if not entry.excluded
        and not entry.is_cover
        and not entry.is_title_page
        and not entry.is_copyright_page
    ]
    numbered = [
        (index, entry)
        for index, entry in enumerate(included)
        if entry.printed_number is not None
    ]
    for position, (index, entry) in enumerate(numbered):
        if entry.printed_numeral != "roman":
            continue
        before = numbered[position - 1] if position else None
        after = numbered[position + 1] if position + 1 < len(numbered) else None
        supported = False
        for neighbour in (before, after):
            if neighbour is None or neighbour[1].printed_numeral != "roman":
                continue
            other_index, other = neighbour
            expected = other.printed_number + (index - other_index)
            if abs(expected - entry.printed_number) <= _ROMAN_FOLIO_TOLERANCE:
                supported = True
        if supported:
            continue
        between_arabic = (
            before is not None
            and after is not None
            and before[1].printed_numeral == "arabic"
            and after[1].printed_numeral == "arabic"
        )
        if entry.versus_at is not None:
            _restore_versus_line(entry)
        elif between_arabic:
            read_as = entry.printed_text or _roman(entry.printed_number)
            _forget_printed_folio(entry)
            entry.warnings.append(
                f"The page number on this sheet was read as “{read_as}”, a "
                "roman numeral, but the numbered sheets on either side of "
                f"it are pages {before[1].printed_number} and "
                f"{after[1].printed_number}. That reading is not used; the "
                "sheet is numbered from its neighbours instead. Check the "
                "number on the photograph."
            )


def _forget_printed_folio(entry: BookPageEntry) -> None:
    """Leave the sheet as one whose number could not be read."""
    entry.printed_number = None
    entry.printed_numeral = "arabic"
    entry.printed_text = ""
    if entry.section == FRONT_MATTER and not (
        entry.is_title_page or entry.is_copyright_page or entry.is_cover
    ):
        # ``_set_printed_folio`` filed a roman-numbered sheet as front
        # matter. Without the folio that is no longer known; numbering
        # files it again by where it sits.
        entry.section = BODY


def _restore_versus_line(entry: BookPageEntry) -> None:
    """Put the "v" back between the party names and drop it as a folio."""
    text = entry.versus_text or entry.printed_text or "v"
    at = max(0, min(entry.versus_at or 0, len(entry.items)))
    above = " ".join(entry.items[at - 1].text.split()) if at else ""
    below = " ".join(entry.items[at].text.split()) if at < len(entry.items) else ""
    entry.items.insert(
        at,
        PageItem(
            PARAGRAPH,
            text,
            block_kind="body_paragraph",
            role="versus",
            alignment="center",
        ),
    )
    entry.versus_at = None
    _forget_printed_folio(entry)
    entry.warnings.append(
        f"The “{text}” of the case name — the line between "
        f"“{above}” and “{below}” — was read as this sheet's page number. "
        "It has been put back into the heading, and the sheet is numbered "
        "from its neighbours instead."
    )


def _place_added_sheets(
    entries: list[BookPageEntry], notices: list[str]
) -> None:
    """Put each sheet added to a finished book where its page number says.

    Book owner's review of Part I of the sourcebook (2026-10-07, EL-142):
    printed pages 373–404 were never photographed. Photographs added to the
    finished book later land after its last page, because uploads are
    numbered in the order they arrive. Here each added sheet whose printed
    page number falls between two of the book's numbered sheets — 373
    between 372 and 405 — is moved to sit between them, so the gap is
    filled in place. The original sheets keep their order. An added sheet
    with no readable page number stays at the end with a note; one whose
    number fits nowhere stays where it is with a note.
    """
    added = [entry for entry in entries if entry.added_later]
    if not added:
        return
    book = [entry for entry in entries if not entry.added_later]
    placed: list[tuple[BookPageEntry, str]] = []
    left: list[BookPageEntry] = []
    for entry in added:
        number = entry.printed_number
        if number is None:
            left.append(entry)
            if not entry.excluded:
                entry.warnings.append(
                    "This page was added after the book was first read, and "
                    "no printed page number could be read on it, so it has "
                    "been left at the end of the book. Move it to its place "
                    "before downloading, or photograph it again with its "
                    "page number in view and add it once more."
                )
            continue
        same = [
            (index, other.printed_number)
            for index, other in enumerate(book)
            if other.printed_number is not None
            and other.printed_numeral == entry.printed_numeral
            and not other.excluded
            and not other.is_cover
        ]
        slot = None
        for (i0, n0), (_i1, n1) in zip(same, same[1:]):
            if n0 < number < n1:
                slot = i0 + 1
                break
        if slot is None:
            left.append(entry)
            if same and number <= same[-1][1] and not entry.excluded:
                entry.warnings.append(
                    "This page was added after the book was first read. Its "
                    f"printed page number, {entry.printed_text or number}, "
                    "is already in the book or does not fall in a gap, so "
                    "it has been left at the end. Check it is not a second "
                    "photograph of a page the book already has."
                )
            continue
        book.insert(slot, entry)
        placed.append((entry, str(entry.printed_text or number)))
    entries[:] = book + left
    if placed:
        numbers = ", ".join(shown for _entry, shown in placed[:12])
        more = f" and {len(placed) - 12} more" if len(placed) > 12 else ""
        notices.append(
            Notice(
                f"{len(placed)} page(s) added after the book was first read "
                "were put in their places by their printed page numbers "
                f"(pages {numbers}{more}).",
                tier=NOTICE_HANDLED,
                details=[shown for _entry, shown in placed],
            )
        )
    unnumbered = [entry for entry in left if entry.printed_number is None]
    if unnumbered:
        notices.append(
            Notice(
                f"{len(unnumbered)} added page(s) carry no readable page "
                "number and were left at the end of the book "
                f"({_describe_pages(unnumbered)}). Each carries a note.",
                details=_page_descriptions(unnumbered),
            )
        )


def _near_miss(read: str, expected: str) -> bool:
    """Whether ``read`` is ``expected`` with one digit dropped, added,
    changed, or two adjacent digits swapped (EL-141)."""
    if read == expected or not (read.isdigit() and expected.isdigit()):
        return False
    if len(read) == len(expected):
        differ = [at for at, (a, b) in enumerate(zip(read, expected)) if a != b]
        if len(differ) == 1:
            return True
        return (
            len(differ) == 2
            and differ[1] == differ[0] + 1
            and read[differ[0]] == expected[differ[1]]
            and read[differ[1]] == expected[differ[0]]
        )
    shorter, longer = sorted((read, expected), key=len)
    if len(longer) - len(shorter) != 1:
        return False
    return any(
        longer[:at] + longer[at + 1 :] == shorter for at in range(len(longer))
    )


def _correct_misread_folios(
    entries: Sequence[BookPageEntry], notices: list[str]
) -> None:
    """Set a folio misread by one digit to the number its neighbours give.

    Book owner's review of Part II of the sourcebook (2026-10-07, EL-141):
    sheet 0432-upload was read as page "152" between 1151 and 1153. Left
    alone, it broke the run, and the book reported that a thousand pages
    were missing or a number misread. A folio is corrected only when the
    nearest numbered sheet on each side agree with each other — they fix
    the expected number exactly — and the folio read is that number with
    one digit dropped, added or changed, or two adjacent digits swapped.
    A folio that differs any other way is left as read, so a real gap
    between two confirmed folios is still reported as one.
    """
    numbered = [
        (index, entry)
        for index, entry in enumerate(
            entry
            for entry in entries
            if not entry.excluded
            and not entry.is_cover
            and not entry.is_title_page
            and not entry.is_copyright_page
        )
        if entry.printed_number is not None and entry.printed_numeral == "arabic"
    ]
    corrected: list[str] = []
    for at in range(1, len(numbered) - 1):
        i0, before = numbered[at - 1]
        index, entry = numbered[at]
        i1, after = numbered[at + 1]
        if index - i0 > 3 or i1 - index > 3:
            continue
        n0, n1 = before.printed_number, after.printed_number
        if n1 - n0 != i1 - i0:
            # The neighbours disagree with each other: nothing is certain.
            continue
        expected = n0 + (index - i0)
        read = str(entry.printed_number)
        if not _near_miss(read, str(expected)):
            continue
        shown = entry.printed_text or read
        entry.folio_corrected_from = shown
        entry.printed_number = expected
        entry.printed_text = str(expected)
        entry.warnings.append(
            f"The page number was read as {shown}; its neighbours {n0} and "
            f"{n1} make it {expected}."
        )
        corrected.append(f"{entry.name} ({shown} → {expected})")
    if corrected:
        notices.append(
            Notice(
                f"{len(corrected)} page number(s) were misread by one digit "
                "and have been set to the number the pages on either side "
                f"give: {_name_some(corrected)}.",
                details=corrected,
            )
        )


def _apply_continuity(
    entries: Sequence[BookPageEntry],
    notices: list[str],
) -> None:
    """Judge each page break by the text that runs across it.

    A printed page number is one witness to page order. On a photographed
    book it is frequently the weaker one: a folio sits at the very edge of
    the sheet, which is exactly where a hand-held photograph clips, and a
    misread digit turns 51 into 5l. The sentence carrying on from the foot
    of one sheet to the head of the next is a second witness that owes
    nothing to the first, and this pass records what it says.

    Nothing here reorders pages or rewrites a number. It records the verdict
    on each entry, so that numbering can lean on it, and it raises a notice
    only where the two witnesses actually disagree — a contradiction is
    worth a reviewer's attention, whereas agreement is just the ordinary
    case and should stay quiet.
    """
    included = [
        entry
        for entry in entries
        if not entry.excluded and not entry.is_cover
    ]
    misread_numbers: list[str] = []
    unpunctuated_breaks: list[BookPageEntry] = []
    suspected_gaps: list[str] = []

    def agrees(index: int, step: int) -> bool:
        """Whether the nearest numbered sheet on one side bears out a folio.

        ``step`` is -1 to look before ``included[index]`` and +1 to look
        after it. A folio its own neighbours confirm (371 before 372, 406
        after 405) was not misread, whatever the text at the break says.
        """
        number = included[index].printed_number
        probe = index + step
        while 0 <= probe < len(included) and abs(probe - index) <= 3:
            other = included[probe].printed_number
            if other is not None:
                return other == number + (probe - index)
            probe += step
        return False

    for position, (previous, following) in enumerate(
        zip(included, included[1:])
    ):
        # A blank leaf legitimately interrupts the prose without a sheet
        # being missing, so it is never read as a broken sentence.
        if previous.is_blank or following.is_blank:
            following.join_before = JOIN_UNKNOWN
            continue

        verdict = classify_break_text(previous.flow_tail, following.flow_head)
        following.join_before = verdict.kind

        n0, n1 = previous.printed_number, following.printed_number
        numbered = n0 is not None and n1 is not None

        if verdict.kind == JOIN_CONTINUES:
            following.order_confirmed_by_text = True
            if (
                numbered
                and n1 > n0 + 1
                and not (agrees(position, -1) and agrees(position + 1, 1))
            ):
                # The numbers say sheets are missing; the sentence says
                # nothing is missing at all. A misread folio explains both
                # — unless each folio is borne out by the sheets on its own
                # side, as at Part I's 372 → 405 (EL-131): then the pages
                # between were simply not photographed, and a sentence that
                # happens to read on across the gap proves nothing.
                misread_numbers.append(
                    f"{previous.name} is numbered {n0} and {following.name} "
                    f"is numbered {n1}, which would leave {n1 - n0 - 1} "
                    "page(s) out — but a sentence runs straight from one "
                    "sheet onto the next, so the more likely explanation is "
                    "that one of those two numbers was misread."
                )
        elif verdict.kind == JOIN_BROKEN:
            if numbered and n1 == n0 + 1:
                # Consecutive by number, interrupted by text. The folios are
                # the stronger witness here, so this is not a book-level
                # problem: it is a note on the sheet itself, most often a
                # line that simply carries no closing punctuation.
                following.join_before = JOIN_BROKEN
                unpunctuated_breaks.append(following)
                following.warnings.append(
                    f"The sheet before this one (page {n0}) stops "
                    "mid-sentence and this page does not carry it on, "
                    "though their printed numbers do follow each other. "
                    "Usually a line that ends without a full stop; check "
                    "the foot of the previous page if the text looks short."
                )
            elif not numbered:
                # No folio to appeal to, and the prose is interrupted: this
                # is the case where a missing photograph hides completely.
                suspected_gaps.append(
                    f"{previous.name} → {following.name}"
                )

    # Ordered by how much they should worry a reviewer. A folio that
    # disagrees with the prose is worth naming one by one; a sentence that
    # merely lacks a full stop, where the folios agree, is one line.
    if misread_numbers:
        notices.extend(misread_numbers[:5])
        if len(misread_numbers) > 5:
            notices.append(
                f"{len(misread_numbers) - 5} further page break(s) where "
                "the printed numbers skip but the text runs straight on."
            )
    if unpunctuated_breaks:
        count = len(unpunctuated_breaks)
        sheet_word = "sheet" if count == 1 else "sheets"
        notices.append(
            Notice(
                f"{count} {sheet_word} end mid-sentence where the next sheet "
                "does not carry the sentence on. Their printed page numbers "
                "still follow each other, so nothing is missing — this is "
                "usually a line that ends without a full stop. Each of those "
                "pages carries a note.",
                tier=NOTICE_RECORD,
            )
        )
    if suspected_gaps:
        shown = ", ".join(suspected_gaps[:4])
        more = (
            f", and {len(suspected_gaps) - 4} more"
            if len(suspected_gaps) > 4
            else ""
        )
        notices.append(
            Notice(
                f"{len(suspected_gaps)} page break(s) interrupt a sentence "
                "where neither sheet carries a readable page number, so a "
                f"photograph may be missing between them ({shown}{more}).",
                details=suspected_gaps,
            )
        )


def _body_lead_in(
    included: Sequence[BookPageEntry], anchors: Sequence[tuple[int, int]]
) -> set[int]:
    """The unnumbered sheets just before the first arabic folio that open the body.

    A chapter's — or a case's — first page often prints no folio, and the
    body's very first page is one. Book owner's review of the sourcebook
    (2026-10-07, EL-131): Part II's first case, STATE v. OTCHERE, opens on
    an unnumbered sheet before printed 740, and Part I's first two cases
    open on unnumbered sheets before printed 3. Because the front matter
    is numbered in roman, those sheets were counted on from it — "xi",
    "xiii", "xiv" — though the book's own index of cases gives them as
    pages 739, 1 and 2.

    Walking back from the first arabic folio, an unnumbered sheet belongs
    to the body when it opens a chapter or a case (a title heading), or a
    sentence runs from it onto the sheet after; and the arabic number it
    would take is at least 1. The walk stops at the first sheet that does
    not qualify — a numbered one, a blank, a title, copyright, contents or
    index page — so the front matter is never pulled into the body.
    """
    if not anchors:
        return set()
    first_index, first_number = anchors[0]
    lead: set[int] = set()
    for index in range(first_index - 1, -1, -1):
        entry = included[index]
        if (
            entry.printed_number is not None
            or entry.is_cover
            or entry.is_title_page
            or entry.is_copyright_page
            or entry.is_toc_page
            or entry.is_blank
            or entry.is_index_page
            or first_number - (first_index - index) < 1
        ):
            break
        opens = any(item.kind == CHAPTER for item in entry.items)
        runs_on = included[index + 1].join_before == JOIN_CONTINUES
        if not (opens or runs_on):
            break
        lead.add(index)
    return lead


def _folios_in_order(
    sequence: Sequence[tuple[int, int]],
) -> list[tuple[int, int]]:
    """The (sheet, folio) anchors left once the out-of-order ones are set aside.

    The longest run of folios that rises with the sheets, so a single
    misread folio is the one set aside, not the hundreds around it.
    """
    if not sequence:
        return []
    best: list[int] = [1] * len(sequence)
    back: list[int] = [-1] * len(sequence)
    for later in range(len(sequence)):
        for earlier in range(max(0, later - 50), later):
            if (
                sequence[earlier][1] < sequence[later][1]
                and best[earlier] + 1 > best[later]
            ):
                best[later] = best[earlier] + 1
                back[later] = earlier
    # Of equally long runs, the one ending on the lower folio: a folio
    # read too high ("xix" for xi) is the likelier misreading than every
    # folio after it.
    index = max(range(len(sequence)), key=lambda at: (best[at], -sequence[at][1]))
    chain: list[tuple[int, int]] = []
    while index != -1:
        chain.append(sequence[index])
        index = back[index]
    return chain[::-1]


def _apply_numbering(
    entries: Sequence[BookPageEntry],
    overrides: dict[str, str],
    notices: list[str],
) -> None:
    included = [entry for entry in entries if not entry.excluded]

    def anchors_of(numeral: str) -> list[tuple[int, int]]:
        return [
            (index, entry.printed_number)
            for index, entry in enumerate(included)
            if entry.printed_number is not None
            and entry.printed_numeral == numeral
            and not entry.is_title_page
            and not entry.is_copyright_page
            and not entry.is_cover
        ]

    # Roman and arabic folios are two sequences. The front matter's xxiv
    # and the body's 1 are consecutive pages of the book and must never be
    # read as numbers running backwards, nor as twenty-three missing sheets.
    roman_anchors = anchors_of("roman")
    anchors = anchors_of("arabic")
    roman_texts = [
        entry.printed_text
        for entry in included
        if entry.printed_number is not None
        and entry.printed_numeral == "roman"
        and entry.printed_text
    ]
    # Books number their front matter in lower case almost without
    # exception; a reader that returns "V" for a printed "v" has read the
    # letter, not its case. Capitals are kept only when every roman folio
    # in the book came back capital.
    roman_upper = bool(roman_texts) and all(
        text.isupper() for text in roman_texts
    )

    def roman_label(number: int) -> str:
        label = _roman(number)
        return label.upper() if roman_upper else label

    def display_of(number: int, numeral: str) -> str:
        return roman_label(number) if numeral == "roman" else str(number)

    for sequence, numeral in ((roman_anchors, "roman"), (anchors, "arabic")):
        decreasing = [
            (included[i0], included[i1])
            for (i0, n0), (i1, n1) in zip(sequence, sequence[1:])
            if n1 <= n0
        ]
        if decreasing:
            first_pair = decreasing[0]
            notices.append(
                "The printed page numbers do not always increase along the "
                f"current order (for example {first_pair[0].name} then "
                f"{first_pair[1].name}). Arrange the pages automatically or "
                "move the affected pages before downloading."
            )
            # A lone misread folio ("1" between 168 and 170) is what
            # usually breaks the order. It used to silence every gap in
            # the book with it, so Part I's 32 unphotographed pages went
            # unreported (EL-131). The gaps are still judged, between the
            # folios that do run in order.
            sequence = _folios_in_order(sequence)
        for at, ((i0, n0), (i1, n1)) in enumerate(zip(sequence, sequence[1:])):
            photos_between = i1 - i0 - 1
            numbers_between = n1 - n0 - 1
            shown0, shown1 = display_of(n0, numeral), display_of(n1, numeral)
            # Said plainly only when both folios are borne out by the folio
            # on their other side (371 before 372, 406 after 405): then the
            # pages between were not photographed, not misread.
            borne_out = (
                at > 0
                and sequence[at - 1][1] == n0 - (i0 - sequence[at - 1][0])
                and at + 2 < len(sequence)
                and sequence[at + 2][1] == n1 + (sequence[at + 2][0] - i1)
            )
            if numbers_between > photos_between:
                missing = numbers_between - photos_between
                first, last = display_of(n0 + 1, numeral), display_of(n1 - 1, numeral)
                pages = (
                    f"printed page {first}" if first == last
                    else f"printed pages {first}–{last}"
                )
                if photos_between == 0 and borne_out:
                    notices.append(
                        f"The original book runs from printed page {shown0} "
                        f"to {shown1} with no photograph between them: "
                        f"{pages} {'was' if first == last else 'were'} not "
                        "photographed. Photograph "
                        f"{'it' if first == last else 'them'} and add "
                        f"{'it' if first == last else 'them'} with “Add more "
                        "pages to this book”: each goes in its place by "
                        "its page number."
                    )
                else:
                    which = (
                        pages if missing == numbers_between
                        else f"{missing} of {pages}"
                    )
                    notices.append(
                        f"The original book runs from printed page {shown0} to "
                        f"{shown1}, but only {photos_between} photograph(s) sit "
                        f"between them — {which} may be missing from your "
                        "photographs, unless a page number was misread."
                    )
            elif numbers_between < photos_between:
                notices.append(
                    f"Between printed pages {shown0} and {shown1} there are "
                    "more photographs than the page numbers allow — check "
                    "for duplicate photographs in that stretch."
                )

    def estimate_from(
        sequence: list[tuple[int, int]], index: int
    ) -> int | None:
        before = [(i, n) for i, n in sequence if i < index]
        after = [(i, n) for i, n in sequence if i > index]
        if before:
            i0, n0 = before[-1]
            return n0 + (index - i0)
        if after:
            i1, n1 = after[0]
            return n1 - (i1 - index)
        return None

    def estimate(index: int) -> int | None:
        return estimate_from(anchors, index)

    # Where the body's own numbering starts; sheets before it that carry no
    # folio belong to the front matter's roman sequence when one exists —
    # except the body's own first pages, which often print no folio
    # (``_body_lead_in``).
    body_start = anchors[0][0] if anchors else len(included)
    lead_in = _body_lead_in(included, anchors)
    if lead_in:
        body_start = min(lead_in)

    front_matter_count = 0
    for index, entry in enumerate(included):
        override = str(overrides.get(entry.page_id, "")).strip()
        if override:
            entry.display_number = override
            entry.number_source = NUMBER_OVERRIDE
            continue
        if entry.is_cover:
            # A cover is the binding, not a leaf: it carries no number and
            # does not advance the front-matter count.
            entry.display_number = ""
            entry.number_source = NUMBER_NONE
            continue
        if entry.is_title_page:
            entry.display_number = ""
            entry.number_source = NUMBER_NONE
            front_matter_count += 1
            continue
        if entry.is_copyright_page:
            # Publication leaves are part of the binding but conventionally
            # carry neither a visible folio nor a running head.
            entry.display_number = ""
            entry.number_source = NUMBER_NONE
            front_matter_count += 1
            continue
        if entry.printed_number is not None:
            entry.display_number = display_of(
                entry.printed_number, entry.printed_numeral
            )
            entry.number_source = (
                NUMBER_CORRECTED
                if entry.folio_corrected_from
                else NUMBER_PRINTED
            )
            if entry.printed_numeral == "roman":
                front_matter_count += 1
                if entry.section == BODY:
                    entry.section = FRONT_MATTER
            continue
        if roman_anchors and index < body_start:
            # An unnumbered sheet among roman-numbered ones: its place in
            # that sequence, marked as an estimate the way an unnumbered
            # body sheet is.
            roman_estimate = estimate_from(roman_anchors, index)
            if roman_estimate is not None and roman_estimate >= 1:
                front_matter_count += 1
                if entry.section == BODY:
                    entry.section = FRONT_MATTER
                entry.display_number = roman_label(roman_estimate)
                entry.number_source = NUMBER_ESTIMATED
                if not entry.is_blank:
                    entry.warnings.append(
                        "No printed page number could be read on this "
                        f"sheet; its neighbours suggest page "
                        f"{entry.display_number}."
                    )
                continue
        estimated = estimate(index)
        if estimated is not None and estimated >= 1:
            entry.display_number = str(estimated)
            entry.number_source = NUMBER_ESTIMATED
            if not entry.is_blank:
                # A blank sheet naturally prints no number; only a page
                # with text deserves the double-check nudge. Where a
                # sentence runs onto this sheet from the one before, the
                # estimate rests on more than arithmetic and the warning
                # says so rather than sounding equally uncertain.
                if entry.order_confirmed_by_text:
                    entry.warnings.append(
                        "No printed page number could be read on this "
                        f"sheet. It is numbered {estimated} from its "
                        "neighbours, and a sentence carrying on from the "
                        "sheet before confirms it follows directly."
                    )
                else:
                    entry.warnings.append(
                        "No printed page number could be read on this "
                        f"sheet; its neighbours suggest page {estimated}."
                    )
            continue
        # Before the first numbered sheet (or with no numbers at all in
        # the front): number the way books do, with roman numerals.
        front_matter_count += 1
        if entry.section == BODY:
            entry.section = FRONT_MATTER
        entry.display_number = _roman(front_matter_count)
        entry.number_source = NUMBER_ROMAN

    if not anchors and any(
        entry.number_source == NUMBER_ROMAN for entry in included
    ):
        # No sheet carried a readable printed number: number the pages
        # straight through so the soft copy is still fully numbered.
        counter = 0
        for entry in included:
            if entry.number_source != NUMBER_ROMAN:
                continue
            counter += 1
            entry.display_number = str(counter)
            entry.number_source = NUMBER_ESTIMATED
            if entry.section == FRONT_MATTER and not entry.is_title_page:
                entry.section = BODY
        notices.append(
            "No printed page numbers could be read anywhere, so the "
            "pages were numbered straight through in their current order."
        )


# --------------------------------------------------------------------------
# Assembly


#: Lines a law report sets under a case's title, which the reader often
#: files as headings, and which are never contents entries (EL-134).
_MONTHS = (
    "january|february|march|april|may|june|july|august|september|sept|"
    "october|november|december"
)
#: A date line: a month and a year in a short line ("5th July, 1963",
#: "Accra, 6th June, 1940.", "DELIVERED THE 18TH JULY, 1922").
_DATE_MONTH = re.compile(rf"\b(?:{_MONTHS})\b", re.IGNORECASE)
_DATE_YEAR = re.compile(r"\b1[5-9]\d\d\b|\b20\d\d\b")
_DATE_MAX_WORDS = 10
_COURT_LINE = re.compile(
    r"^\(?\s*(?:in\s+)?(?:the\s+)?(?:[\w'’.&-]+\s+){0,3}?"
    r"(?:court|tribunal|privy\s+council|judicial\s+committee)\b",
    re.IGNORECASE,
)
#: The bench: "Before …", "Cor. …", a line ending in a judge's title
#: ("ARCHER J.", "… JJ.S.C.)"), one carrying "C.J." or "J.A." anywhere,
#: or a short line naming "Mr. Justice …".
_BENCH_LINE = re.compile(
    r"^\(?\s*(?:before|cor(?:am)?\.)(?:\s|$)"
    r"|\b(?:j|jj|c\.?\s?j|j\.?\s?a|jj\.?\s?a|j\.?\s?s\.?\s?c|jj\.?\s?s\.?\s?c)"
    r"\.?\s*\)?\.?\s*$"
    r"|\bc\.\s?jj?\.|\bjj?\.\s?a\.|\bjj?\.\s?s\.\s?c\b"
    r"|^\(?\s*(?:mr\.?\s+)?justice\s+\S+\.?\)?$"
    r"|^\(?\s*mr\.?\s+justice\b",
    re.IGNORECASE,
)
_REPORT_WORD_LINE = re.compile(
    r"^(?:(?:judgment|ruling)\b.*|(?:page|notes|end\s*notes?|endnotes)[.:]?)$",
    re.IGNORECASE,
)
#: The "v" between two parties — or "ex parte", "in re" — marks a case's
#: name. A line carrying one is a title, whatever else it holds: "REPUBLIC
#: v. KPAVE DISTRICT COURT GRADE II" names a court and is still a case.
_CASE_NAME = re.compile(
    r"\S\s+vs?\.?\s+\S|\bex\s+parte\b|^\s*(?:in\s+)?re\b"
    r"|\bin\s+the\s+matter\s+of\b"
    r"|:\s*(?:plaintiffs?|defendants?|appellants?|respondents?)\b",
    re.IGNORECASE,
)
#: The "v" a law report sets on its own line between the two parties.
_VERSUS_ITEM = re.compile(r"^vs?\.?$", re.IGNORECASE)
#: How many words a fragment may have and still be the tail of the title
#: before it ("GOVERNMENT and Others", "ODURO") rather than a new heading.
_TITLE_TAIL_MAX_WORDS = 4
#: In a book of cases, a level-two entry survives only as a part or a
#: division of the book, never as a line from inside a report.
#: "Section 22 provides:" introduces a quotation, and is not a division.
_PART_HEADING = re.compile(
    r"^(?:part|book|division|chapter|section)\b(?:\s+\S+){0,7}$(?<![:;,])",
    re.IGNORECASE,
)


def _contents_text(text: str) -> str:
    """A heading as one line: a word broken at a line end is put back.

    "OFOSU-\nAMAAH" is one name; so is "ATTORNEY- GENERAL", the same
    break after the reader collapsed it. The hyphen is kept, since a real
    one ("Ofosu-Amaah") and a printer's one cannot be told apart.
    """
    joined = re.sub(r"(\w)-\s+(\w)", r"\1-\2", " ".join(text.split()))
    return joined


#: A title the reader split over two headings: the first half ends on a
#: word that cannot end it, or the second starts on one that cannot start
#: one — "REPUBLIC v. DIRECTOR OF PRISONS and Others; EX PARTE" / "ODURO",
#: "MEKKAOUI v. MINISTER OF INTERNAL AFFAIRS" / "and Another".
_TITLE_RUNS_ON = re.compile(
    r"(?:[;,:-]|\b(?:ex\s+parte|and|of|the|vs?\.?))\s*$", re.IGNORECASE
)
_TITLE_CARRIES_ON = re.compile(r"^(?:ex\s+parte|and|of|&)\b", re.IGNORECASE)


def _title_continues(previous: str, following: str) -> bool:
    first = next((char for char in following if char.isalpha()), "")
    return bool(
        _TITLE_RUNS_ON.search(previous)
        or _TITLE_CARRIES_ON.match(following)
        or (first and first.islower())
    )


def _not_a_contents_entry(title: str, book_heads: set[str]) -> bool:
    """Whether a heading is apparatus rather than something to list."""
    letters = sum(char.isalpha() for char in title)
    if letters < 2:
        return True  # an index letter, a stray numeral
    if _head_key(title) in book_heads:
        return True  # the book's own running head, read as a heading
    if _TOC_HEADING_PATTERN.match(title):
        return True
    if _REPORT_WORD_LINE.match(title):
        return True
    if _CASE_NAME.search(title):
        return False
    return bool(
        (
            _DATE_MONTH.search(title)
            and _DATE_YEAR.search(title)
            and len(title.split()) <= _DATE_MAX_WORDS
        )
        or _COURT_LINE.match(title)
        or _BENCH_LINE.search(title)
    )


def _parties_joined(items: Sequence[PageItem]) -> tuple[list[PageItem], dict[str, str]]:
    """A case name set as party, "v", party is one heading, as printed.

    Older law reports set "THOMAS HARRISON ODONKOR: Appellant", then "v"
    on its own line, then "KONOR EMMANUEL MATE KOLE and others:
    Respondents." The reader gives each line its own block. Returns the
    items with each such run made one chapter heading, and for each joined
    heading the first line's text — the heading the page actually prints,
    which is what a contents link points at.
    """
    joined: list[PageItem] = []
    anchors: dict[str, str] = {}
    index = 0
    while index < len(items):
        item = items[index]
        if (
            item.kind == CHAPTER
            and index + 2 < len(items)
            and _VERSUS_ITEM.match(items[index + 1].text.strip())
            and items[index + 2].kind == CHAPTER
        ):
            text = " ".join(
                (item.text, items[index + 1].text.strip(), items[index + 2].text)
            )
            anchors[" ".join(text.split())] = " ".join(item.text.split())
            joined.append(replace(item, text=text))
            index += 3
            continue
        joined.append(item)
        index += 1
    return joined, anchors


def _build_toc(
    entries: Sequence[BookPageEntry], recurring: set[str] | None = None
) -> list[TocEntry]:
    """The generated contents: what a reader looks things up by.

    Book owner's review of the sourcebook (2026-10-07, EL-134): the old
    contents listed every heading the reader found — 283 entries for Part
    II, among them the title page's lines, "Page", the dates, the courts
    and the benches under each case, "JUDGMENT", the book's own running
    head, "END NOTES", "Index of Subjects" and the index's sub-entries.
    The owner wanted "a list of the cases".

    Every book loses the apparatus (``_not_a_contents_entry``), the pages
    of end notes, the sub-entries of an index, and a title repeated on
    the very next entry. A book of cases — at least half of its titles
    name a case — goes further: it lists the case titles, in book order,
    from the body's first page on (the first sheet numbered in arabic),
    each with the folio printed on its page, keeps a level-two heading
    only as a part or division of the book, and leaves its indexes out
    altogether. Any other book keeps its chapters and section headings as
    before, and its index by its heading.
    """
    recurring = recurring or set()
    included = [entry for entry in entries if not entry.excluded]
    body_start = next(
        (
            index
            for index, entry in enumerate(included)
            if entry.display_number.isdigit()
        ),
        len(included),
    )
    # A recurring head is the *book's* head where it ran before the heading
    # that repeats it: "A Sourcebook of the Constitutional Law of Ghana"
    # read as a title on page 972. A novel whose recto heads repeat the
    # chapter title has the title first and the heads after; that title
    # stays.
    first_head: dict[str, int] = {}
    for index, entry in enumerate(included):
        for head in entry.running_heads:
            first_head.setdefault(_head_key(head.text), index)
    found: list[tuple[int, TocEntry]] = []
    for index, entry in enumerate(included):
        if (
            entry.is_title_page
            or entry.is_copyright_page
            or entry.is_toc_page
            or entry.is_cover
            or entry.is_blank
            or entry.is_endnotes_page
        ):
            continue
        # The contents list the number a reader will find printed on the
        # page, so it carries the same plain folio the page prints
        # (``printed_label``), never the review's "424?".
        items, anchors = _parties_joined(entry.items)
        for title, heading in chapter_headings(items):
            heading = anchors.get(heading, heading)
            text = _contents_text(title)
            found.append(
                (
                    index,
                    TocEntry(
                        title=text,
                        display_number=entry.printed_label,
                        page_id=entry.page_id,
                        level=1,
                        heading=heading if heading != text else None,
                    ),
                )
            )
        for item in entry.items:
            if item.kind == SECTION and not entry.is_index_page:
                found.append(
                    (
                        index,
                        TocEntry(
                            title=_contents_text(item.text),
                            display_number=entry.printed_label,
                            page_id=entry.page_id,
                            level=2,
                            heading=" ".join(item.text.split()),
                        ),
                    )
                )
    for _, toc_entry in found:
        if toc_entry.heading == toc_entry.title:
            toc_entry.heading = None
    kept = [
        (index, toc_entry)
        for index, toc_entry in found
        if not _not_a_contents_entry(
            toc_entry.title,
            {
                key
                for key in recurring
                if first_head.get(key, len(included)) < index
            },
        )
    ]
    titles = [toc_entry.title for _, toc_entry in kept if toc_entry.level == 1]
    case_book = bool(titles) and (
        sum(bool(_CASE_NAME.search(title)) for title in titles)
        >= max(3, len(titles) / 2)
    )
    toc: list[TocEntry] = []
    for index, toc_entry in kept:
        if case_book and (
            index < body_start
            or included[index].is_index_page
            or _NOT_TOC_HEADING_PATTERN.match(toc_entry.title)
            or (toc_entry.level > 1 and not _PART_HEADING.match(toc_entry.title))
        ):
            continue
        if (
            toc
            and toc[-1].level == toc_entry.level == 1
            and toc[-1].page_id == toc_entry.page_id
            and (
                _title_continues(toc[-1].title, toc_entry.title)
                or (
                    _CASE_NAME.search(toc[-1].title)
                    and not _CASE_NAME.search(toc_entry.title)
                    and len(toc_entry.title.split()) <= _TITLE_TAIL_MAX_WORDS
                )
            )
        ):
            # One title the reader set as two headings: one entry, which
            # still points at the first heading on the page.
            previous = toc[-1]
            if previous.heading is None:
                previous.heading = previous.title
            previous.title = f"{previous.title} {toc_entry.title}"
            continue
        if (
            toc
            and toc[-1].level == toc_entry.level
            and _head_key(toc[-1].title) == _head_key(toc_entry.title)
        ):
            continue
        toc.append(toc_entry)
    return toc


_ALPHABETICAL_CASES = re.compile(
    r"^alphabetical\s+index\s+of\s+cases\b", re.IGNORECASE
)
_CHRONOLOGICAL_INDEX = re.compile(r"\bchronological\s+index\b", re.IGNORECASE)
CHRONOLOGICAL_INDEX_TITLE = "Chronological Index of Cases Reported"


def _index_headings(entry: BookPageEntry) -> list[str]:
    texts = [
        item.text for item in entry.items if item.kind in (CHAPTER, SECTION)
    ]
    texts.extend(head.text for head in entry.running_heads)
    lines = _page_lines(entry.items)
    if lines:
        texts.append(lines[0])
    return [" ".join(text.split()) for text in texts]


def _chronological_index_place(
    entries: Sequence[BookPageEntry],
) -> str | None:
    """Where a generated chronological index of cases belongs, if anywhere.

    Book owner's review of Part I of the sourcebook (2026-10-07, EL-135):
    "the chronological index of cases, which must come before the table of
    contents, is missing". The hard copy's pages v–vi were never
    photographed: the photographs run from the copyright page straight to
    the Alphabetical Index of Cases Reported. A chronological index is the
    list of cases in page order with their printed numbers — exactly what
    the generated contents of a book of cases is. So when the book has a
    photographed alphabetical index of cases, no photographed chronological
    index and no photographed contents page, the generated list takes the
    missing index's name and place: immediately before the first
    alphabetical index page. Returns that page's id.
    """
    included = [entry for entry in entries if not entry.excluded]
    if any(entry.is_toc_page for entry in included):
        return None
    first_alphabetical: BookPageEntry | None = None
    for entry in included:
        headings = _index_headings(entry)
        if any(_CHRONOLOGICAL_INDEX.search(text) for text in headings):
            return None
        if first_alphabetical is None and any(
            _ALPHABETICAL_CASES.match(text) for text in headings
        ):
            first_alphabetical = entry
    return first_alphabetical.page_id if first_alphabetical else None


#: How much of a page's first line a notice quotes.
_FIRST_LINE_LIMIT = 60


def _page_descriptions(entries: Sequence[BookPageEntry]) -> list[str]:
    """Name pages the way a reviewer finds them: photograph, folio, first line.

    "IMG_0007.jpg, page vii: “ALPHABETICAL INDEX OF CASES REPORTED”" is
    enough to tell a contents page from an index without opening either.
    Every page, so a notice can carry the whole list as its ``details``.
    """
    parts: list[str] = []
    for entry in entries:
        lines = _page_lines(entry.items)
        first = " ".join(lines[0].split()) if lines else ""
        if len(first) > _FIRST_LINE_LIMIT:
            first = first[: _FIRST_LINE_LIMIT - 1].rstrip() + "…"
        where = (
            f"{entry.name}, page {entry.folio_label}"
            if entry.folio_label
            else entry.name
        )
        parts.append(f"{where}: “{first}”" if first else where)
    return parts


def _describe_pages(entries: Sequence[BookPageEntry]) -> str:
    """The first few of ``_page_descriptions``, as a clause."""
    return _name_some(_page_descriptions(entries), sep="; ")


def _set_printed_folio(entry: BookPageEntry, folio: Any | None) -> None:
    if folio is None:
        return
    entry.printed_number = folio.number
    entry.printed_numeral = folio.numeral
    entry.printed_text = folio.text
    if folio.numeral == "roman":
        entry.section = FRONT_MATTER


def pages_fingerprint(pages: Sequence[dict[str, Any]]) -> str:
    """A stable identity for 'the same set of photographs'."""
    return ",".join(sorted(str(page["id"]) for page in pages))


def build_book_draft(
    store: "ProjectStore", batch_id: str | None = None
) -> BookDraft:
    """Assemble the soft copy of the book from the batch's pages.

    Nothing is written: the draft reflects the stored page order, the
    saved readings and corrections, and the reviewer's saved adjustments.
    """
    batch_id = batch_id or store.active_batch_id()
    settings = load_book_settings(store, batch_id)
    overrides = {
        str(key): str(value)
        for key, value in dict(settings.get("numbers", {})).items()
    }
    excluded = {str(page_id) for page_id in settings.get("excluded", [])}
    manual_kinds = {
        str(key): str(value)
        for key, value in dict(settings.get("kinds", {})).items()
    }

    entries: list[BookPageEntry] = []
    for position, page in enumerate(store.pages(batch_id), start=1):
        status = store.layout_status(page["id"])
        entry = BookPageEntry(
            page_id=page["id"],
            name=str(page.get("original_name") or f"Page {position}"),
            position=position,
            printed_number=None,
            display_number="",
            number_source=NUMBER_NONE,
            section=BODY,
            has_reading=bool(status["has_reading"]),
            accurate_reading=status["provider"] in ACCURATE_AI_PROVIDERS,
            excluded=page["id"] in excluded,
            added_later=bool(page.get("added_later")),
        )
        if status["has_reading"]:
            document = store.effective_layout(page["id"])
            gaps = 0
            _set_printed_folio(entry, printed_folio(document))
            entry.running_header, entry.folio_position = _page_furniture(
                document
            )
            entry.running_heads = _running_heads(document)
            if (
                document.provider == "human_review"
                and document.model == LEGACY_PLAIN_TEXT_MODEL
            ):
                # A plain-text correction replaced the structured layout;
                # the printed number, if any, came from the AI reading. A
                # *structured* correction — the reviewer edited the blocks
                # the reader found — keeps its headings and footnotes and is
                # laid out below like any other document. Routing it through
                # the plain text here used to turn every footnote into a
                # closing paragraph.
                original = store.load_layout_extraction(page["id"])
                if entry.printed_number is None:
                    _set_printed_folio(entry, printed_folio(original))
                entry.items = _items_from_plain_text(
                    store.corrected_text(page["id"]) or ""
                )
            else:
                (
                    entry.items,
                    entry.footnotes,
                    entry.footnote_emphasis,
                ) = _items_from_document(document)
                # A page of end notes keeps its notes as its text, where
                # the photograph has them, not in a footnote band (EL-136).
                _set_endnotes_as_text(entry, document)
                versus = versus_line(document)
                if versus is not None:
                    # Remembered, not acted on: whether this "v" is a
                    # folio or the middle of a case name is settled once
                    # the neighbouring sheets' numbers are known.
                    entry.versus_at = versus.flow_index
                    entry.versus_text = versus.text
            # Every place the reader could not make out becomes a visible
            # gap in the soft copy rather than a silent join between the
            # words on either side of it.
            marked_items: list[PageItem] = []
            for item in entry.items:
                text, found = mark_unreadable(item.text)
                gaps += found
                marked_items.append(
                    replace(
                        item,
                        text=text,
                        emphasis=_mark_unreadable_spans(item.emphasis),
                    )
                )
            entry.items = marked_items
            marked_footnotes: list[str] = []
            for footnote in entry.footnotes:
                text, found = mark_unreadable(footnote)
                gaps += found
                marked_footnotes.append(text)
            entry.footnotes = marked_footnotes
            # The spans are fragments, not offsets, so the shorter text
            # above does not move them; only a fragment that itself held
            # the marker needs the same rewrite.
            entry.footnote_emphasis = [
                _mark_unreadable_spans(spans)
                for spans in entry.footnote_emphasis
            ]
            entry.unreadable_spans = gaps
            if gaps:
                place_word = "place" if gaps == 1 else "places"
                entry.warnings.append(
                    f"{gaps} {place_word} on this sheet could not be read. "
                    f"Each one is shown as {UNREADABLE_PLACEHOLDER} in the "
                    "soft copy — read it off the photograph and type the "
                    "words in before downloading."
                )
            entry.flow_head = first_flow_paragraph(document)
            entry.flow_tail = last_flow_paragraph(document)
            for warning in document.warnings:
                entry.warnings.append(str(warning))
            if not entry.accurate_reading:
                entry.warnings.append(
                    "Only a draft from the retired offline reader exists "
                    "for this page — re-read it with AI before trusting its "
                    "wording."
                )
        _apply_manual_kind(entry, manual_kinds.get(page["id"], KIND_AUTO))
        if not status["has_reading"] and not (
            entry.is_blank or entry.is_cover
        ):
            entry.warnings.append(
                "This page has not been read yet, so the soft copy "
                "would leave its text empty."
            )
        entries.append(entry)

    notices: list[str] = []
    # Photographs added to a finished book go where their page numbers say
    # before anything compares neighbours (EL-142): a repeat is then beside
    # the page it repeats, and a filled gap is no longer a gap.
    _place_added_sheets(entries, notices)
    # A sheet photographed twice is left out before anything is recognised
    # or numbered, so the repeat cannot pair the folios or print a page
    # twice (EL-131). Then the case titles the reader filed as running
    # heads go back to the top of their pages (EL-132), which needs the
    # whole book: a head is only a title where it is not the book's own
    # and the case is new.
    _leave_out_repeated_photographs(entries, notices)
    _leave_out_distant_repeats(entries, notices)
    recurring = recurring_heads(entries)
    _recover_case_titles(entries, recurring, notices)
    _detect_covers(entries)
    _detect_title_page(entries)
    _detect_copyright_pages(entries)
    _detect_toc_pages(entries)
    for entry in entries:
        # A read sheet with nothing on it is a real blank leaf of the
        # original book — reproduced blank, in place, with its number.
        if (
            entry.has_reading
            and not entry.kind_locked
            and not entry.is_cover
            and not entry.items
        ):
            entry.is_blank = True

    # A roman folio the neighbouring sheets contradict — above all the "v"
    # of a case name read as page five — is given up before anything is
    # numbered or compared.
    _review_roman_folios(entries)
    # An arabic folio misread by one digit, which its neighbours fix
    # exactly, is set right before it can be taken for a gap (EL-141).
    _correct_misread_folios(entries, notices)
    # Order first, numbers second. A sentence running across a page break is
    # independent evidence about which sheet follows which, and on a
    # photographed book it survives a folio that the camera cut off.
    _apply_continuity(entries, notices)
    _apply_numbering(entries, overrides, notices)
    # A sheet whose folio position the reader did not give takes the
    # place the book's other sheets show, now that every sheet is numbered.
    _settle_folio_positions(entries)

    detected_title, detected_author = _detect_book_title(entries)
    # The title page read as a whole — edition, volume, part, editors,
    # publisher — rather than the one longest heading (EL-145). Its people
    # are the author of record when nobody typed one: the older guess took
    # the first short non-heading line, which on a real title page was
    # "Second Edition".
    identity = book_identity(entries)
    typed_title = str(settings.get("title", "")).strip()
    title = typed_title or detected_title or identity.title or UNTITLED_BOOK
    author = (
        str(settings.get("author", "")).strip()
        or identity.creator
        or detected_author
    )

    toc = _build_toc(entries, recurring)
    draft = BookDraft(
        title=title,
        author=author,
        entries=entries,
        toc=toc,
        notices=notices,
        regenerate_toc=bool(settings.get("regenerate_toc", False)),
        generate_title_leaf=bool(settings.get("generate_title_leaf", False)),
        identity=identity,
        title_typed=bool(typed_title),
    )
    chronological_before = _chronological_index_place(entries)
    if chronological_before is not None and draft.regenerate_toc and toc:
        draft.toc_title = CHRONOLOGICAL_INDEX_TITLE
        draft.toc_before_page_id = chronological_before
        draft.notices.append(
            Notice(
                "No chronological index of cases was photographed, so one is "
                f"made from the case titles, {len(toc)} entries in page order "
                "with their printed page numbers, and placed before the "
                "Alphabetical Index of Cases Reported.",
                tier=NOTICE_HANDLED,
            )
        )
    endnote_pages = [
        entry for entry in draft.included_entries if entry.is_endnotes_page
    ]
    if endnote_pages:
        draft.notices.append(
            Notice(
                f"{len(endnote_pages)} page(s) of end notes were recognised "
                f"({_describe_pages(endnote_pages)}). Their notes are set as "
                "the page's text, in place, rather than at the foot of the "
                "page.",
                tier=NOTICE_HANDLED,
                details=_page_descriptions(endnote_pages),
            )
        )

    cover_sides = [
        entry.cover_side
        for entry in draft.included_entries
        if entry.is_cover
    ]
    if cover_sides:
        described = " and ".join(
            f"{side} cover" for side in ("front", "back") if side in cover_sides
        )
        # The finished files carry the cover as the photograph, since the
        # owner asked for the book as it is in the hard copy (2026-10-01),
        # in colour as shot or in black and white. The typeset wording is
        # only the stand-in for a photograph that cannot be fetched.
        verb = "were" if len(cover_sides) > 1 else "was"
        draft.notices.append(
            Notice(
                f"The {described} {verb} recognised. The finished files show "
                "the cover photograph itself, in colour or in black and "
                "white as you choose; if the photograph cannot be fetched, "
                "the cover's readable wording is typeset in its place.",
                tier=NOTICE_HANDLED,
            )
        )
    blank_count = sum(
        entry.is_blank for entry in draft.included_entries
    )
    if blank_count:
        draft.notices.append(
            Notice(
                f"{blank_count} blank sheet(s) were recognised. They stay in "
                "the soft copy as blank pages, in place and counted, just "
                "like the original.",
                tier=NOTICE_HANDLED,
            )
        )
    gap_pages = [
        entry for entry in draft.included_entries if entry.unreadable_spans
    ]
    if gap_pages:
        gap_total = sum(entry.unreadable_spans for entry in gap_pages)
        sheet_word = "sheet" if len(gap_pages) == 1 else "sheets"
        place_word = "place" if gap_total == 1 else "places"
        draft.notices.append(
            f"{gap_total} {place_word} across {len(gap_pages)} {sheet_word} "
            "could not be read from the photographs. Each appears in the "
            f"soft copy as {UNREADABLE_PLACEHOLDER}, so nothing is invented "
            "and every gap is easy to find and fill in during review."
        )
    toc_pages = [entry for entry in entries if entry.is_toc_page]
    if toc_pages:
        # Each replaced page is named, with its folio and first line, so a
        # reviewer can see at once whether every one of them really is the
        # contents. On the a1159938 sourcebook (UAT 2026-10-01) the count
        # alone — "4 photographed contents page(s)" — hid that the four
        # were the index of cases, until the finished book was read.
        named = _describe_pages(toc_pages)
        toc_page_count = len(toc_pages)
        if draft.regenerate_toc and draft.toc:
            draft.notices.append(
                Notice(
                    f"{toc_page_count} photographed contents page(s) were "
                    f"recognised: {named}. The soft copy rebuilds the table "
                    "of contents in their place so it matches the assembled "
                    "pages. If any of these is not a contents page, set its "
                    "kind to “Ordinary page” in the list below, or switch "
                    "off “Rebuild the table of contents” to keep every "
                    "photographed page word for word.",
                    tier=NOTICE_HANDLED,
                    details=_page_descriptions(toc_pages),
                )
            )
        else:
            draft.notices.append(
                Notice(
                    f"{toc_page_count} photographed contents page(s) were "
                    f"recognised ({named}) and are reproduced word for word, "
                    "as provided.",
                    tier=NOTICE_HANDLED,
                    details=_page_descriptions(toc_pages),
                )
            )
    if draft.unread_count:
        one = draft.unread_count == 1
        draft.notices.append(
            f"{draft.unread_count} {'page has' if one else 'pages have'} not "
            f"been read yet and {'stands' if one else 'stand'} in the book "
            f"as {'a marked gap' if one else 'marked gaps'}; "
            f"{'its' if one else 'their'} text is missing from the soft copy."
        )
    if draft.rough_count:
        draft.notices.append(
            f"{draft.rough_count} page(s) still carry a draft from the "
            "retired offline reader. Re-read them with AI before "
            "downloading the final book."
        )
    return draft


# --------------------------------------------------------------------------
# Render plan: the exact sequence of pages the exports produce

RENDER_COVER = "cover"
RENDER_GENERATED_TITLE = "generated_title"
RENDER_GENERATED_COPYRIGHT = "generated_copyright"
RENDER_GENERATED_TOC = "generated_toc"
RENDER_BLANK = "blank"
RENDER_PAGE = "page"


@dataclass
class RenderPage:
    """One page of the finished soft copy, in output order."""

    kind: str  # RENDER_COVER | RENDER_GENERATED_TITLE | ...
    entry: BookPageEntry | None = None


def build_render_plan(draft: BookDraft) -> list[RenderPage]:
    """Sequence the soft copy the way books are made.

    Front cover first, then every source sheet in order — title page,
    blanks, contents, body — and the back cover last. Nothing in the
    readings is dropped: a recognised contents page is either
    rebuilt **in its own place** (so its numbers match the assembled
    pages) or reproduced word for word, and a synthetic title page or
    contents is only added when the book itself has none.
    """
    included = draft.included_entries
    front = next(
        (
            entry
            for entry in included
            if entry.is_cover and entry.cover_side == "front"
        ),
        None,
    )
    back = next(
        (
            entry
            for entry in included
            if entry.is_cover and entry.cover_side == "back"
        ),
        None,
    )
    middle = [
        entry for entry in included if entry is not front and entry is not back
    ]

    plan: list[RenderPage] = []
    if front is not None:
        plan.append(RenderPage(RENDER_COVER, front))
    has_title = any(entry.is_title_page for entry in middle)
    if not has_title and not front and draft.generate_title_leaf:
        # No photographed title page and no cover: open the soft copy
        # with a clean typographic title page so the book has a face,
        # followed by an edition notice on its verso — the way printed
        # books carry their copyright page behind the title page.
        plan.append(RenderPage(RENDER_GENERATED_TITLE))
        plan.append(RenderPage(RENDER_GENERATED_COPYRIGHT))

    rebuilt_toc = draft.regenerate_toc and bool(draft.toc)
    toc_emitted = False
    has_original_toc = any(entry.is_toc_page for entry in middle)
    for entry in middle:
        if entry.is_toc_page and rebuilt_toc:
            if not toc_emitted:
                plan.append(RenderPage(RENDER_GENERATED_TOC))
                toc_emitted = True
            continue
        if entry.is_blank:
            plan.append(RenderPage(RENDER_BLANK, entry))
            continue
        plan.append(RenderPage(RENDER_PAGE, entry))

    before = next(
        (
            index
            for index, page in enumerate(plan)
            if draft.toc_before_page_id is not None
            and page.entry is not None
            and page.entry.page_id == draft.toc_before_page_id
        ),
        None,
    )
    if rebuilt_toc and not has_original_toc and before is not None:
        # The generated list stands in for an index the photographs
        # missed, so it goes where that index was: right before the
        # alphabetical index of cases (EL-135).
        plan.insert(before, RenderPage(RENDER_GENERATED_TOC))
    elif rebuilt_toc and not has_original_toc:
        # The book itself has no contents page: put the generated one
        # where a printer would — after the title leaf, that is after the
        # title page *and* the copyright page printed on its verso, and so
        # before any index or other front matter that follows. It used to
        # go straight after the title page, which on the sourcebook's Part
        # II split the title from its own copyright verso and threw every
        # later recto onto a verso (owner's review, 2026-10-07).
        insert_at = 0
        for index, page in enumerate(plan):
            opening = page.kind in (
                RENDER_COVER,
                RENDER_GENERATED_TITLE,
                RENDER_GENERATED_COPYRIGHT,
            ) or (
                page.entry is not None
                and page.entry.is_cover
                or page.entry is not None
                and (page.entry.is_title_page or page.entry.is_copyright_page)
            )
            if opening:
                insert_at = index + 1
            elif insert_at:
                break
        plan.insert(insert_at, RenderPage(RENDER_GENERATED_TOC))

    if back is not None:
        plan.append(RenderPage(RENDER_COVER, back))
    return plan


__all__ = [
    "BOOK_BATCH_KIND",
    "CHRONOLOGICAL_INDEX_TITLE",
    "UNTITLED_BOOK",
    "BookDraft",
    "BookIdentity",
    "BookPageEntry",
    "PageItem",
    "TocEntry",
    "CHAPTER",
    "SECTION",
    "SPECIAL",
    "PARAGRAPH",
    "FRONT_MATTER",
    "TOC_PAGE",
    "BODY",
    "NUMBER_PRINTED",
    "NUMBER_ESTIMATED",
    "NUMBER_ROMAN",
    "NUMBER_OVERRIDE",
    "NUMBER_NONE",
    "NUMBER_CORRECTED",
    "KIND_AUTO",
    "KIND_FRONT_COVER",
    "KIND_BACK_COVER",
    "KIND_COPYRIGHT",
    "KIND_TITLE",
    "KIND_TOC",
    "KIND_BLANK",
    "KIND_PAGE",
    "MANUAL_KINDS",
    "RENDER_COVER",
    "RENDER_GENERATED_TITLE",
    "RENDER_GENERATED_COPYRIGHT",
    "RENDER_GENERATED_TOC",
    "RENDER_BLANK",
    "RENDER_PAGE",
    "RenderPage",
    "build_render_plan",
    "build_book_draft",
    "book_identity",
    "default_book_settings",
    "load_book_settings",
    "save_book_settings",
    "pages_fingerprint",
    "settings_path",
]
