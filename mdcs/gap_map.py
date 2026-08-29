"""Book flow check: read the whole book in order and point at the holes.

The scattered-sheets workspace already places a found sheet between two
book pages.  This module answers the companion question: *where are the
holes?*  It walks the main book page by page, in printed order, and
reports every place the text stops flowing —

* a page with no readable text at all;
* a page far shorter than a typical page, suggesting an unread region;
* a split word or unfinished sentence at the end of a page that the next
  page does not continue;
* a quotation that is empty, never closes, or closes without opening;
* text that came out as symbols rather than words (an unclear scan).

For every hole it then checks the found scattered sheets: a sheet whose
words continue the text on either side of the hole is suggested as the
missing content, and a sheet already identified as a duplicate print of a
damaged page is suggested as its clean replacement.  Nothing is changed —
the report only says what it found and why, in plain language.
"""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Mapping, Sequence

from mdcs.continuity import (
    continues_previous,
    ends_unfinished,
    ends_with_joining_hyphen,
)
from mdcs.scattered import (
    DUPLICATE,
    BookPage,
    ScatteredProposal,
    load_book_pages,
    load_placements,
)
from mdcs.sequencing import (
    MIN_LINK_SCORE,
    link_score,
    link_signal,
    text_snippet,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from mdcs.core import ProjectStore

#: Text is definitely missing here.
GAP = "gap"
#: Something looks off and deserves a glance, but may just be noise.
CHECK = "check"

#: A page shorter than this share of the median page length is flagged...
_SHORT_PAGE_RATIO = 0.4
#: ...but only when a typical page is long enough for the ratio to mean
#: anything (title pages and part-openers are naturally short).
_SHORT_PAGE_MIN_MEDIAN = 80
#: Share of a page's words with no letters at all before the page is
#: reported as unclear symbols.
_SYMBOL_RATIO = 0.35
_SYMBOL_MIN_WORDS = 12
#: A closing paragraph shorter than this is page furniture, not prose, so
#: its missing full stop is not evidence of a broken sentence.
_MIN_PROSE_WORDS = 4
#: Unmatched quotation marks beyond this are summarised, not listed —
#: dozens usually mean reading noise, not dozens of lost passages.
_MAX_QUOTE_ISSUES = 6
_MAX_SUGGESTIONS = 3

# Straight quotes cannot show direction, so an empty straight pair only
# counts when it stands alone — `"a" "b"` is two quotations, not a hole.
_EMPTY_QUOTE = re.compile(r"[“«]\s*[”»]|(?<!\S)\"\s*\"(?!\S)")
_QUOTE_OPENERS = "“«"
_QUOTE_CLOSERS = "”»"
#: A line that is only a page number or divider, not book text.
_FURNITURE_LINE = re.compile(r"^[\s\d\-–—·.•*]*$")

ISSUE_TITLES = {
    "empty_page": "The page is empty",
    "short_page": "The page is unusually short",
    "flow_break": "The text breaks off",
    "empty_quote": "A quotation is empty",
    "open_quote": "A quotation never closes",
    "stray_quote": "A quotation closes without opening",
    "symbols": "The text came out as symbols",
    "unclear": "Unclear passages are marked",
}


@dataclass
class SheetSuggestion:
    """One found sheet that can fill (or replace) a reported hole."""

    page_id: str
    page_name: str
    reason: str
    already_placed: bool = False
    score: float = 0.0


@dataclass
class PageIssue:
    """One place where the book's text stops flowing."""

    book_page: int
    kind: str  # a key of ISSUE_TITLES
    severity: str  # GAP | CHECK
    description: str
    excerpt: str = ""
    #: Book text just before / after the hole, with reviewer-facing labels,
    #: used to test whether a sheet's words continue across it.
    before: str = ""
    before_label: str = ""
    after: str = ""
    after_label: str = ""
    #: Gap positions (after_book_page values) that would fill this hole.
    fill_gaps: tuple[int, ...] = ()
    suggestions: list[SheetSuggestion] = field(default_factory=list)


@dataclass
class SheetText:
    """A found sheet's transcription, as far as it exists today."""

    page_id: str
    page_name: str
    text: str


@dataclass
class BookFlowReport:
    """Every hole in the book's flow, with the sheets that can fill it."""

    page_count: int
    readable_count: int
    issues: list[PageIssue] = field(default_factory=list)

    @property
    def gaps(self) -> list[PageIssue]:
        return [issue for issue in self.issues if issue.severity == GAP]

    @property
    def checks(self) -> list[PageIssue]:
        return [issue for issue in self.issues if issue.severity == CHECK]

    @property
    def filled_gap_count(self) -> int:
        return sum(1 for issue in self.gaps if issue.suggestions)


def _flow_text(text: str) -> str:
    """Page text with leading/trailing page numbers and dividers removed."""
    lines = text.splitlines()
    while lines and _FURNITURE_LINE.match(lines[0]):
        lines.pop(0)
    while lines and _FURNITURE_LINE.match(lines[-1]):
        lines.pop()
    return "\n".join(lines).strip()


def _starts_lower(text: str) -> bool:
    for character in text.lstrip():
        if character.isalpha():
            return character.islower()
    return False


def _last_paragraph(text: str) -> str:
    parts = re.split(r"\n\s*\n", text.strip())
    return parts[-1].strip() if parts else ""


def _page_label(number: int) -> str:
    return f"book page {number}"


def _quote_balance_issues(book_pages: Sequence[BookPage]) -> list[PageIssue]:
    """Quotations that never close (or never open) anywhere in the book.

    A quotation may legitimately span several pages, so balance is checked
    over the whole book in order, not per page.
    """
    pages = [page for page in book_pages if page.text]
    open_stack: list[tuple[BookPage, int]] = []
    strays: list[tuple[BookPage, int]] = []
    for page in pages:
        for index, character in enumerate(page.text):
            if character in _QUOTE_OPENERS:
                open_stack.append((page, index))
            elif character in _QUOTE_CLOSERS:
                if open_stack:
                    open_stack.pop()
                else:
                    strays.append((page, index))

    by_number = {page.number: page for page in pages}
    numbers = sorted(by_number)

    def neighbour(number: int, step: int) -> BookPage | None:
        position = numbers.index(number) + step
        if 0 <= position < len(numbers):
            return by_number[numbers[position]]
        return None

    issues: list[PageIssue] = []
    for page, index in open_stack[:_MAX_QUOTE_ISSUES]:
        following = neighbour(page.number, 1)
        issues.append(
            PageIssue(
                book_page=page.number,
                kind="open_quote",
                severity=CHECK,
                description=(
                    f"A quotation opens on book page {page.number} but "
                    "never closes anywhere in the book — the rest of the "
                    "quoted words may be on a missing sheet."
                ),
                excerpt=text_snippet(page.text[index:]),
                before=page.text,
                before_label=_page_label(page.number),
                after=following.text if following else "",
                after_label=(
                    _page_label(following.number) if following else ""
                ),
                fill_gaps=(page.number,),
            )
        )
    for page, index in strays[:_MAX_QUOTE_ISSUES]:
        previous = neighbour(page.number, -1)
        issues.append(
            PageIssue(
                book_page=page.number,
                kind="stray_quote",
                severity=CHECK,
                description=(
                    f"A quotation closes on book page {page.number} but "
                    "never opened — its beginning may be on a missing "
                    "sheet before this page."
                ),
                excerpt=text_snippet(page.text[: index + 1], tail=True),
                before=previous.text if previous else "",
                before_label=(
                    _page_label(previous.number) if previous else ""
                ),
                after=page.text,
                after_label=_page_label(page.number),
                fill_gaps=(page.number - 1,),
            )
        )
    hidden = max(len(open_stack) - _MAX_QUOTE_ISSUES, 0) + max(
        len(strays) - _MAX_QUOTE_ISSUES, 0
    )
    if hidden and pages:
        issues.append(
            PageIssue(
                book_page=pages[-1].number,
                kind="stray_quote",
                severity=CHECK,
                description=(
                    f"Another {hidden} unmatched quotation mark(s) were "
                    "found across the book — that many usually means the "
                    "reader mistook other marks for quotes, not that many "
                    "lost passages."
                ),
            )
        )
    return issues


def find_page_issues(book_pages: Sequence[BookPage]) -> list[PageIssue]:
    """Walk the book in page order and report every break in its flow."""
    issues: list[PageIssue] = []
    readable = [page for page in book_pages if page.text]
    lengths = [len(page.words) for page in readable]
    median_length = statistics.median(lengths) if lengths else 0

    for position, page in enumerate(book_pages):
        previous = book_pages[position - 1] if position > 0 else None
        following = (
            book_pages[position + 1]
            if position + 1 < len(book_pages)
            else None
        )

        if not page.text:
            issues.append(
                PageIssue(
                    book_page=page.number,
                    kind="empty_page",
                    severity=GAP,
                    description=(
                        f"Book page {page.number} is empty — the reader "
                        "found no text on it. The page may be blank in the "
                        "scan, or its words may be on a found sheet."
                    ),
                    before=previous.text if previous else "",
                    before_label=(
                        _page_label(previous.number) if previous else ""
                    ),
                    after=following.text if following else "",
                    after_label=(
                        _page_label(following.number) if following else ""
                    ),
                    fill_gaps=(page.number - 1, page.number),
                )
            )
            continue

        words = page.text.split()
        letterless = sum(
            1
            for word in words
            if not any(character.isalpha() for character in word)
        )
        if (
            len(words) >= _SYMBOL_MIN_WORDS
            and letterless / len(words) >= _SYMBOL_RATIO
        ):
            issues.append(
                PageIssue(
                    book_page=page.number,
                    kind="symbols",
                    severity=CHECK,
                    description=(
                        f"On book page {page.number}, {letterless} of "
                        f"{len(words)} words came out as symbols or "
                        "numbers rather than letters — that part of the "
                        "scan may be unclear."
                    ),
                )
            )

        unclear_count = page.text.count("⟦unclear⟧")
        if unclear_count:
            issues.append(
                PageIssue(
                    book_page=page.number,
                    kind="unclear",
                    severity=CHECK,
                    description=(
                        f"Book page {page.number} has {unclear_count} "
                        "passage(s) marked ⟦unclear⟧ — the reader could "
                        "see writing there but not make it out."
                    ),
                )
            )

        if (
            median_length >= _SHORT_PAGE_MIN_MEDIAN
            and len(page.words) < median_length * _SHORT_PAGE_RATIO
        ):
            issues.append(
                PageIssue(
                    book_page=page.number,
                    kind="short_page",
                    severity=CHECK,
                    description=(
                        f"Book page {page.number} has only "
                        f"{len(page.words)} words where a typical page "
                        f"has about {int(median_length)} — part of the "
                        "page may not have been read, or it may simply be "
                        "a chapter ending."
                    ),
                )
            )

        for match in _EMPTY_QUOTE.finditer(page.text):
            issues.append(
                PageIssue(
                    book_page=page.number,
                    kind="empty_quote",
                    severity=GAP,
                    description=(
                        f"On book page {page.number}, a quotation opens "
                        "and closes with nothing inside — the quoted "
                        "words are missing here."
                    ),
                    excerpt=(
                        text_snippet(page.text[: match.start()], tail=True)
                        + " “ ” "
                        + text_snippet(page.text[match.end() :])
                    ).strip(),
                    before=page.text[: match.start()],
                    before_label=(
                        "the text just before the empty quotation on "
                        f"book page {page.number}"
                    ),
                    after=page.text[match.end() :],
                    after_label=(
                        "the text just after the empty quotation on "
                        f"book page {page.number}"
                    ),
                    fill_gaps=(page.number - 1, page.number),
                )
            )

        if following is not None and following.text:
            issues.extend(
                _flow_break_issues(page, following)
            )

    issues.extend(_quote_balance_issues(book_pages))
    issues.sort(key=lambda issue: (issue.book_page, issue.severity != GAP))
    return issues


def _flow_break_issues(
    page: BookPage, following: BookPage
) -> list[PageIssue]:
    """Whether the text at the end of ``page`` continues onto the next."""
    closing = _flow_text(page.text)
    opening = _flow_text(following.text)
    if not closing or not opening:
        return []
    shared = dict(
        before=page.text,
        before_label=_page_label(page.number),
        after=following.text,
        after_label=_page_label(following.number),
        fill_gaps=(page.number,),
    )
    if ends_with_joining_hyphen(closing):
        if _starts_lower(opening):
            return []  # the split word carries over — normal printing
        return [
            PageIssue(
                book_page=page.number,
                kind="flow_break",
                severity=GAP,
                description=(
                    f"Book page {page.number} ends with a word split in "
                    f"half, but book page {following.number} does not "
                    "begin with the rest of the word — the continuation "
                    "is missing between them."
                ),
                excerpt=(
                    text_snippet(closing, tail=True)
                    + "  ⟶  "
                    + text_snippet(opening)
                ),
                **shared,
            )
        ]
    if (
        ends_unfinished(closing)
        and len(_last_paragraph(closing).split()) >= _MIN_PROSE_WORDS
        and not continues_previous(closing, opening)
    ):
        return [
            PageIssue(
                book_page=page.number,
                kind="flow_break",
                severity=CHECK,
                description=(
                    f"Book page {page.number} ends mid-sentence and book "
                    f"page {following.number} starts a fresh sentence — "
                    "text may be missing between them, or the reader may "
                    "just have missed a full stop."
                ),
                excerpt=(
                    text_snippet(closing, tail=True)
                    + "  ⟶  "
                    + text_snippet(opening)
                ),
                **shared,
            )
        ]
    return []


def attach_sheet_suggestions(
    issues: Sequence[PageIssue],
    sheets: Sequence[SheetText],
    proposal: ScatteredProposal | None = None,
) -> None:
    """Test every found sheet against every hole and record the matches."""
    placements = proposal.placements if proposal is not None else []
    duplicates = {
        placement.duplicate_of_page: placement
        for placement in placements
        if placement.confidence == DUPLICATE
        and placement.duplicate_of_page is not None
    }
    placed_gaps: dict[int, list] = {}
    for placement in placements:
        if placement.include_in_book and placement.after_book_page is not None:
            placed_gaps.setdefault(placement.after_book_page, []).append(
                placement
            )

    def directional_link(closing: str, opening: str) -> float:
        # ``link_score`` scores a trailing hyphen without looking at the
        # other side; here every sheet is tested against every hole, so
        # the opening must actually start with a word fragment.
        score = link_score(closing, opening, False)
        if (
            score
            and ends_with_joining_hyphen(closing)
            and not _starts_lower(opening)
        ):
            return 0.0
        return score

    facts = []
    for sheet in sheets:
        text = sheet.text.strip()
        if not text:
            continue
        paragraphs = [
            part.strip()
            for part in re.split(r"\f|\n\s*\n", text)
            if part.strip()
        ]
        facts.append((sheet, paragraphs[0], paragraphs[-1]))

    for issue in issues:
        # A duplicate print of a damaged page is the cleanest fix of all.
        duplicate = duplicates.get(issue.book_page)
        if duplicate is not None and issue.kind in (
            "short_page",
            "symbols",
            "unclear",
        ):
            issue.suggestions.append(
                SheetSuggestion(
                    page_id=duplicate.page_id,
                    page_name=duplicate.page_name,
                    reason=(
                        "This sheet looks like a duplicate print of this "
                        "very page — its clearly-read words can replace "
                        "the unreadable parts."
                    ),
                    already_placed=False,
                    score=10.0,
                )
            )

        for gap in issue.fill_gaps:
            for placement in placed_gaps.get(gap, []):
                issue.suggestions.append(
                    SheetSuggestion(
                        page_id=placement.page_id,
                        page_name=placement.page_name,
                        reason=(
                            "Already placed in this gap by the placements "
                            "table above."
                        ),
                        already_placed=True,
                        score=9.0,
                    )
                )

        if not issue.before and not issue.after:
            continue
        suggested_ids = {s.page_id for s in issue.suggestions}
        for sheet, opening, closing in facts:
            if sheet.page_id in suggested_ids:
                continue
            incoming = (
                directional_link(issue.before, opening)
                if issue.before
                else 0.0
            )
            outgoing = (
                directional_link(closing, issue.after)
                if issue.after
                else 0.0
            )
            if incoming + outgoing < MIN_LINK_SCORE:
                continue
            reasons: list[str] = []
            if incoming:
                reasons.append(
                    link_signal(
                        issue.before, issue.before_label, incoming=True
                    )
                )
            if outgoing:
                reasons.append(
                    link_signal(closing, issue.after_label, incoming=False)
                )
            issue.suggestions.append(
                SheetSuggestion(
                    page_id=sheet.page_id,
                    page_name=sheet.page_name,
                    reason="; ".join(reasons),
                    score=incoming + outgoing,
                )
            )
        issue.suggestions.sort(key=lambda s: -s.score)
        del issue.suggestions[_MAX_SUGGESTIONS:]


def build_flow_report(
    book_pages: Sequence[BookPage],
    sheets: Sequence[SheetText] = (),
    proposal: ScatteredProposal | None = None,
) -> BookFlowReport:
    """The full book-flow report: every hole, with the sheets that fit."""
    issues = find_page_issues(book_pages)
    attach_sheet_suggestions(issues, sheets, proposal)
    return BookFlowReport(
        page_count=len(book_pages),
        readable_count=sum(1 for page in book_pages if page.text),
        issues=issues,
    )


def build_store_flow_report(
    store: "ProjectStore",
    book_pages: Sequence[BookPage] | None = None,
) -> BookFlowReport:
    """Build the flow report for the active batch's book and sheets."""
    if book_pages is None:
        book_pages = load_book_pages(store)
    sheets = [
        SheetText(
            page_id=str(page["id"]),
            page_name=str(page.get("original_name") or page["id"]),
            text=store.effective_text(page["id"]),
        )
        for page in store.pages()
    ]
    return build_flow_report(book_pages, sheets, load_placements(store))
