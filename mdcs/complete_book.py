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
from dataclasses import dataclass, field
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
    printed_page_number,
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

#: Contents detection: a heading naming the contents, or a run of short
#: lines that end in page numbers.
_TOC_HEADING_PATTERN = re.compile(
    r"^(table\s+of\s+)?contents?$|^nsɛm(\s+a\s+ɛwɔ\s+mu)?$", re.IGNORECASE
)
_TOC_LINE_PATTERN = re.compile(r"\S.*?[\s.·…]{2,}\d{1,4}\s*$")
_MIN_TOC_LINES = 4
_MIN_TOC_LINE_SHARE = 0.6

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
    """One styled piece of a page: a heading, paragraph, or special passage."""

    kind: str  # CHAPTER | SECTION | PARAGRAPH | SPECIAL
    text: str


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

    @property
    def chapter_title(self) -> str | None:
        """The chapter this page opens, as its running head should name it.

        The title, not the label: a page headed "CHAPTER I" and then "The
        First Journey" is the first journey's opening, and that is what a
        reader expects to see at the head of its recto pages.
        """
        headings = chapter_headings(self.items)
        return headings[0][1] if headings else None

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
        """The visible folio, marking a supplied/inferred number honestly."""
        if not self.display_number:
            return ""
        if self.number_source == NUMBER_ESTIMATED:
            return f"{self.display_number}?"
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
    list[PageItem], list[str]
]:
    """The page's styled reading flow, minus page furniture.

    ``page_flow`` already drops printed page numbers, running headers, and
    unaccepted reconstructions, so what remains is book text.
    """
    flow, footnotes = page_flow(document)
    items: list[PageItem] = []
    for part in flow:
        if part.kind == "page_header":
            role = part.role or ""
            if role in _CHAPTER_ROLES:
                items.append(PageItem(CHAPTER, part.text))
            else:
                items.append(PageItem(SECTION, part.text))
        elif part.kind == "special_passage":
            items.append(PageItem(SPECIAL, part.text))
        else:
            items.append(PageItem(PARAGRAPH, part.text))
    return items, footnotes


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


def _looks_like_toc(items: Sequence[PageItem]) -> bool:
    """Whether a page reads as the book's own table of contents."""
    for item in items:
        if item.kind in (CHAPTER, SECTION) and _TOC_HEADING_PATTERN.match(
            item.text.strip()
        ):
            return True
    lines = [
        line.strip()
        for item in items
        for line in item.text.splitlines()
        if line.strip()
    ]
    if len(lines) < _MIN_TOC_LINES:
        return False
    dotted = sum(bool(_TOC_LINE_PATTERN.match(line)) for line in lines)
    return (
        dotted >= _MIN_TOC_LINES
        and dotted / len(lines) >= _MIN_TOC_LINE_SHARE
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


def _detect_covers(entries: Sequence[BookPageEntry]) -> None:
    """Mark the front and back covers.

    The first photograph is the front cover when it reads as artwork (no
    words at all) or as a short cover text while a proper title page
    follows it. The last photograph is the back cover only when nothing
    readable is on it — a closing text page must never be swallowed.
    The source photograph remains visible in the studio so a wrong guess can
    be corrected there; the finished edition typesets any readable cover
    wording and does not embed the photograph.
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
        and last.word_count == 0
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


def _detect_toc_pages(entries: Sequence[BookPageEntry]) -> None:
    """Mark the book's own contents page(s), including continuations."""
    previous_was_toc = False
    for entry in entries:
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
        if _looks_like_toc(entry.items):
            entry.is_toc_page = True
            entry.section = TOC_PAGE
            previous_was_toc = True
            continue
        if previous_was_toc:
            # A contents list that spills onto the next sheet keeps the
            # dotted number lines but loses the "Contents" heading.
            lines = [
                line
                for item in entry.items
                for line in item.text.splitlines()
                if line.strip()
            ]
            dotted = sum(
                bool(_TOC_LINE_PATTERN.match(line.strip()))
                for line in lines
            )
            if lines and dotted / len(lines) >= _MIN_TOC_LINE_SHARE:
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
    anchors = [
        (index, entry.printed_number)
        for index, entry in enumerate(included)
        if entry.printed_number is not None
        and not entry.is_title_page
        and not entry.is_copyright_page
        and not entry.is_cover
    ]

    decreasing = [
        (included[i0], included[i1])
        for (i0, n0), (i1, n1) in zip(anchors, anchors[1:])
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
    else:
        for (i0, n0), (i1, n1) in zip(anchors, anchors[1:]):
            photos_between = i1 - i0 - 1
            numbers_between = n1 - n0 - 1
            if numbers_between > photos_between:
                missing = numbers_between - photos_between
                notices.append(
                    f"The original book runs from printed page {n0} to "
                    f"{n1}, but only {photos_between} photograph(s) sit "
                    f"between them — {missing} page(s) may be missing "
                    "from your photographs."
                )
            elif numbers_between < photos_between:
                notices.append(
                    f"Between printed pages {n0} and {n1} there are more "
                    "photographs than the page numbers allow — check for "
                    "duplicate photographs in that stretch."
                )

    def estimate(index: int) -> int | None:
        before = [(i, n) for i, n in anchors if i < index]
        after = [(i, n) for i, n in anchors if i > index]
        if before:
            i0, n0 = before[-1]
            return n0 + (index - i0)
        if after:
            i1, n1 = after[0]
            return n1 - (i1 - index)
        return None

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
            entry.display_number = str(entry.printed_number)
            entry.number_source = NUMBER_PRINTED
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
        for title, heading in chapter_headings(entry.items):
            toc.append(
                TocEntry(
                    title=title,
                    display_number=entry.folio_label,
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
                        display_number=entry.folio_label,
                        page_id=entry.page_id,
                        level=2,
                    )
                )
    return toc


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
            entry.printed_number = printed_page_number(document)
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
                    entry.printed_number = printed_page_number(original)
                entry.items = _items_from_plain_text(
                    store.corrected_text(page["id"]) or ""
                )
            else:
                entry.items, entry.footnotes = _items_from_document(
                    document
                )
            # Every place the reader could not make out becomes a visible
            # gap in the soft copy rather than a silent join between the
            # words on either side of it.
            marked_items: list[PageItem] = []
            for item in entry.items:
                text, found = mark_unreadable(item.text)
                gaps += found
                marked_items.append(PageItem(item.kind, text))
            entry.items = marked_items
            marked_footnotes: list[str] = []
            for footnote in entry.footnotes:
                text, found = mark_unreadable(footnote)
                gaps += found
                marked_footnotes.append(text)
            entry.footnotes = marked_footnotes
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
        draft.notices.append(
            f"The {described} was recognised. Its readable wording is "
            "typeset as a cover; the source photograph stays in the studio "
            "for checking and is not placed in the finished files."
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
    toc_page_count = sum(entry.is_toc_page for entry in entries)
    if toc_page_count:
        if draft.regenerate_toc and draft.toc:
            draft.notices.append(
                f"{toc_page_count} photographed contents page(s) were "
                "recognised. The soft copy rebuilds the table of contents "
                "in their place so it matches the assembled pages; switch "
                "off “Rebuild the table of contents” below to keep the "
                "photographed one word for word."
            )
        else:
            draft.notices.append(
                f"{toc_page_count} photographed contents page(s) were "
                "recognised and are reproduced word for word, as provided."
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
