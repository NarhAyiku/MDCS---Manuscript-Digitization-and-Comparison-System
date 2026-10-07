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
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Sequence

from mdcs.continuity import (
    JOIN_BROKEN,
    JOIN_CONTINUES,
    JOIN_UNKNOWN,
    classify_break_text,
    first_flow_paragraph,
    last_flow_paragraph,
    page_flow,
    page_footnote_blocks,
    printed_folio,
    versus_line,
)
from mdcs.layout import ACCURATE_AI_PROVIDERS, LayoutDocument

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

    @property
    def first_line_indent(self) -> bool:
        return (self.style or "") == "first-line-indent:yes"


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


@dataclass
class BookDraft:
    """The assembled soft copy, ready to preview and export."""

    title: str
    author: str
    entries: list[BookPageEntry] = field(default_factory=list)
    toc: list[TocEntry] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)

    regenerate_toc: bool = True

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
        "regenerate_toc": True,  # rebuild the contents, or keep it as shot
        "arranged_fingerprint": "",  # page set the auto-arrange last ran on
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
        items.append(_item_from_block(kind, part.text, part.block))
    footnote_emphasis = [
        list(block.emphasis) for block in page_footnote_blocks(document)
    ]
    return items, footnotes, footnote_emphasis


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


def _item_from_block(kind: str, text: str, block: Any | None) -> PageItem:
    """A page item that remembers how the reader saw the block set."""
    if block is None:
        return PageItem(kind, text)
    box = block.bounding_box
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
    )


def _page_furniture(document: Any) -> tuple[PageItem | None, str]:
    """The running header the sheet prints, and where its folio sits."""
    header: PageItem | None = None
    position = "unknown"
    for block in sorted(document.blocks, key=lambda item: (item.order, item.id)):
        if block.reconstructed and not block.accepted:
            continue
        if (
            header is None
            and block.kind == "page_header"
            and (block.role or "") == "running_header"
            and block.text.strip()
        ):
            header = _item_from_block(SECTION, block.text.strip(), block)
        elif block.kind == "page_number" and (block.style or "").startswith(
            "position:"
        ):
            position = block.style.split(":", 1)[1] or "unknown"
    return header, position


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
    for index, entry in enumerate(entries):
        if (
            entry.excluded
            or entry.is_title_page
            or entry.is_copyright_page
            or entry.is_cover
            or entry.is_blank
        ):
            previous_was_toc = False
            continue
        if entry.kind_locked:
            previous_was_toc = entry.is_toc_page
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

    for previous, following in zip(included, included[1:]):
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
            if numbered and n1 > n0 + 1:
                # The numbers say sheets are missing; the sentence says
                # nothing is missing at all. A misread folio explains both.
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
            f"{count} {sheet_word} end mid-sentence where the next sheet "
            "does not carry the sentence on. Their printed page numbers "
            "still follow each other, so nothing is missing — this is "
            "usually a line that ends without a full stop. Each of those "
            "pages carries a note."
        )
    if suspected_gaps:
        shown = ", ".join(suspected_gaps[:4])
        more = (
            f", and {len(suspected_gaps) - 4} more"
            if len(suspected_gaps) > 4
            else ""
        )
        notices.append(
            f"{len(suspected_gaps)} page break(s) interrupt a sentence "
            "where neither sheet carries a readable page number, so a "
            f"photograph may be missing between them ({shown}{more})."
        )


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
            continue
        for (i0, n0), (i1, n1) in zip(sequence, sequence[1:]):
            photos_between = i1 - i0 - 1
            numbers_between = n1 - n0 - 1
            shown0, shown1 = display_of(n0, numeral), display_of(n1, numeral)
            if numbers_between > photos_between:
                missing = numbers_between - photos_between
                notices.append(
                    f"The original book runs from printed page {shown0} to "
                    f"{shown1}, but only {photos_between} photograph(s) sit "
                    f"between them — {missing} page(s) may be missing "
                    "from your photographs."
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
    # folio belong to the front matter's roman sequence when one exists.
    body_start = anchors[0][0] if anchors else len(included)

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
            entry.number_source = NUMBER_PRINTED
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


def _build_toc(entries: Sequence[BookPageEntry]) -> list[TocEntry]:
    toc: list[TocEntry] = []
    for entry in entries:
        if (
            entry.excluded
            or entry.is_title_page
            or entry.is_copyright_page
            or entry.is_toc_page
            or entry.is_cover
            or entry.is_blank
        ):
            continue
        # The contents list the number a reader will find printed on the
        # page, so it carries the same plain folio the page prints
        # (``printed_label``), never the review's "424?".
        for title, heading in chapter_headings(entry.items):
            toc.append(
                TocEntry(
                    title=title,
                    display_number=entry.printed_label,
                    page_id=entry.page_id,
                    level=1,
                    heading=heading if heading != title else None,
                )
            )
        for item in entry.items:
            if item.kind == SECTION:
                toc.append(
                    TocEntry(
                        title=" ".join(item.text.split()),
                        display_number=entry.printed_label,
                        page_id=entry.page_id,
                        level=2,
                    )
                )
    return toc


#: How many pages a notice names one by one before it says "and N more",
#: and how much of a page's first line it quotes.
_NAMED_PAGES_LIMIT = 6
_FIRST_LINE_LIMIT = 60


def _describe_pages(entries: Sequence[BookPageEntry]) -> str:
    """Name pages the way a reviewer finds them: photograph, folio, first line.

    "IMG_0007.jpg, page vii: “ALPHABETICAL INDEX OF CASES REPORTED”" is
    enough to tell a contents page from an index without opening either.
    """
    parts: list[str] = []
    for entry in entries[:_NAMED_PAGES_LIMIT]:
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
    more = len(entries) - _NAMED_PAGES_LIMIT
    if more > 0:
        parts.append(f"and {more} more")
    return "; ".join(parts)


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
        )
        if status["has_reading"]:
            document = store.effective_layout(page["id"])
            gaps = 0
            _set_printed_folio(entry, printed_folio(document))
            entry.running_header, entry.folio_position = _page_furniture(
                document
            )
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

    notices: list[str] = []
    # A roman folio the neighbouring sheets contradict — above all the "v"
    # of a case name read as page five — is given up before anything is
    # numbered or compared.
    _review_roman_folios(entries)
    # Order first, numbers second. A sentence running across a page break is
    # independent evidence about which sheet follows which, and on a
    # photographed book it survives a folio that the camera cut off.
    _apply_continuity(entries, notices)
    _apply_numbering(entries, overrides, notices)

    detected_title, detected_author = _detect_book_title(entries)
    title = (
        str(settings.get("title", "")).strip()
        or detected_title
        or UNTITLED_BOOK
    )
    author = str(settings.get("author", "")).strip() or detected_author

    toc = _build_toc(entries)
    draft = BookDraft(
        title=title,
        author=author,
        entries=entries,
        toc=toc,
        notices=notices,
        regenerate_toc=bool(settings.get("regenerate_toc", True)),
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
            f"The {described} {verb} recognised. The finished files show the "
            "cover photograph itself, in colour or in black and white as "
            "you choose; if the photograph cannot be fetched, the cover's "
            "readable wording is typeset in its place."
        )
    blank_count = sum(
        entry.is_blank for entry in draft.included_entries
    )
    if blank_count:
        draft.notices.append(
            f"{blank_count} blank sheet(s) were recognised. They stay in "
            "the soft copy as blank pages, in place and counted, just "
            "like the original."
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
                f"{toc_page_count} photographed contents page(s) were "
                f"recognised: {named}. The soft copy rebuilds the table of "
                "contents in their place so it matches the assembled pages. "
                "If any of these is not a contents page, set its kind to "
                "“Ordinary page” in the list below, or switch off “Rebuild "
                "the table of contents” to keep every photographed page "
                "word for word."
            )
        else:
            draft.notices.append(
                f"{toc_page_count} photographed contents page(s) were "
                f"recognised ({named}) and are reproduced word for word, "
                "as provided."
            )
    if draft.unread_count:
        draft.notices.append(
            f"{draft.unread_count} page(s) have not been read yet — their "
            "text would be missing from the soft copy."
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
    if not has_title and not front:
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

    if rebuilt_toc and not has_original_toc:
        # The book itself has no contents page: put the generated one
        # where a printer would — right after the title page.
        insert_at = 0
        for index, page in enumerate(plan):
            if page.kind in (RENDER_COVER, RENDER_GENERATED_TITLE) or (
                page.entry is not None and page.entry.is_title_page
            ):
                insert_at = index + 1
            elif index >= insert_at and insert_at:
                break
        plan.insert(insert_at, RenderPage(RENDER_GENERATED_TOC))

    if back is not None:
        plan.append(RenderPage(RENDER_COVER, back))
    return plan


__all__ = [
    "BOOK_BATCH_KIND",
    "UNTITLED_BOOK",
    "BookDraft",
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
    "default_book_settings",
    "load_book_settings",
    "save_book_settings",
    "pages_fingerprint",
    "settings_path",
]
