"""Intelligent Book Sequencing: order pages by what they actually say.

Photographs of a manuscript rarely arrive in reading order, and printed
page numbers are missing or misread often enough that sorting by them is
not sufficient.  This module reads the cleaned text of every page and
proposes the order the book should be bound in, using four content
signals:

1. **The published reference book.**  Each page's words are matched
   against the reference text; a page whose words are found concentrated
   around one region of the book is anchored to that region, and anchored
   pages sort by where in the book they land.
2. **Printed page numbers**, read from the sheet by the AI service, slot
   unanchored pages between their anchored neighbours.
3. **Sentence continuity across page breaks.**  A page whose opening
   completes a word hyphenated at the end of another page, or continues
   that page's unfinished sentence, is linked directly after it.
4. **Chapter structure.**  A page that opens with a chapter or title
   heading is never glued onto the middle of another page's sentence.

Every proposed position carries a confidence level and a plain-language
explanation, so the reviewer can see exactly why a page sits where it
does, correct it, and only then bind the final book.  Pages the analysis
cannot place are kept together at the end and flagged for manual review —
they are never silently dropped or silently trusted.

Nothing here changes any saved page text or the stored order; a proposal
is only applied when the reviewer accepts it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import TYPE_CHECKING, Sequence

from mdcs.continuity import (
    continues_previous,
    ends_with_joining_hyphen,
    page_flow,
    printed_page_number,
)
from mdcs.layout import LayoutDocument

if TYPE_CHECKING:  # pragma: no cover - typing only
    from mdcs.core import ProjectStore

#: Matched word runs shorter than this are coincidence, not shared text.
_MIN_ANCHOR_RUN = 3
#: An anchor needs at least this many matched words in total.
_MIN_ANCHOR_WORDS = 10
#: ...and they must cover this share of the page's words.
_MIN_ANCHOR_COVERAGE = 0.30
#: The reference must be a real text, not a stray sentence.
_MIN_REFERENCE_WORDS = 20
#: Continuity link strengths.  A hyphen-split word is near-certain; an
#: unfinished sentence flowing into a lowercase start is strong.
_HYPHEN_LINK = 3.0
_SENTENCE_LINK = 2.0
#: A page is only placed by continuity when its best gap reaches this.
_MIN_LINK_SCORE = 2.0
#: Words shown from a page's opening and closing in the review table.
_SNIPPET_WORDS = 8

CONFIDENT = "confident"
LINKED = "linked"
UNCERTAIN = "uncertain"

_WORD_PATTERN = re.compile(r"\S+")
_PARAGRAPH_SPLIT = re.compile(r"\f|\n\s*\n")


def _words(text: str) -> list[str]:
    return [match.group().casefold() for match in _WORD_PATTERN.finditer(text)]


def _snippet(text: str, *, tail: bool = False) -> str:
    words = text.split()
    if not words:
        return ""
    if len(words) <= _SNIPPET_WORDS:
        return " ".join(words)
    if tail:
        return "… " + " ".join(words[-_SNIPPET_WORDS:])
    return " ".join(words[:_SNIPPET_WORDS]) + " …"


@dataclass
class _PageFacts:
    """Everything the sequencer knows about one page."""

    page: dict
    index: int  # position in the current batch order, 0-based
    name: str
    has_text: bool
    word_count: int = 0
    opening: str = ""
    closing: str = ""
    opens_chapter: bool = False
    chapter_title: str | None = None
    printed_number: int | None = None
    anchor_center: float | None = None
    anchor_coverage: float = 0.0
    anchor_matched: int = 0


@dataclass
class _Placed:
    facts: _PageFacts
    confidence: str
    signals: list[str] = field(default_factory=list)


@dataclass
class PagePlacement:
    """One page's proposed position, with the evidence behind it."""

    page_id: str
    page_name: str
    current_position: int  # 1-based position in the batch today
    proposed_position: int  # 1-based position in the proposal
    confidence: str  # CONFIDENT | LINKED | UNCERTAIN
    signals: list[str] = field(default_factory=list)
    opens_with: str = ""
    ends_with: str = ""


@dataclass
class SequencingProposal:
    """A reviewed-before-applied ordering of the whole batch."""

    placements: list[PagePlacement] = field(default_factory=list)
    reference_used: bool = False

    @property
    def proposed_order(self) -> list[str]:
        return [placement.page_id for placement in self.placements]

    @property
    def confident_count(self) -> int:
        return self._count(CONFIDENT)

    @property
    def linked_count(self) -> int:
        return self._count(LINKED)

    @property
    def uncertain_count(self) -> int:
        return self._count(UNCERTAIN)

    @property
    def changed(self) -> bool:
        current = sorted(
            self.placements, key=lambda item: item.current_position
        )
        return [placement.page_id for placement in current] != (
            self.proposed_order
        )

    def _count(self, confidence: str) -> int:
        return sum(
            placement.confidence == confidence
            for placement in self.placements
        )


def _text_paragraphs(text: str) -> list[str]:
    return [
        part.strip()
        for part in _PARAGRAPH_SPLIT.split(text)
        if part.strip()
    ]


def _page_facts(
    page: dict,
    index: int,
    text: str,
    document: LayoutDocument | None,
) -> _PageFacts:
    facts = _PageFacts(
        page=page,
        index=index,
        name=str(page.get("original_name") or f"Page {index + 1}"),
        has_text=bool(text.strip()),
        word_count=len(text.split()),
    )
    if document is not None:
        facts.printed_number = printed_page_number(document)
        flow, _ = page_flow(document)
        if flow:
            facts.opening = flow[0].text
            facts.closing = flow[-1].text
            facts.opens_chapter = flow[0].chapter_start
            if facts.opens_chapter:
                facts.chapter_title = flow[0].text
            return facts
    paragraphs = _text_paragraphs(text)
    if paragraphs:
        facts.opening = paragraphs[0]
        facts.closing = paragraphs[-1]
    return facts


def _reference_anchor(
    page_words: Sequence[str],
    reference_words: Sequence[str],
    *,
    matcher: SequenceMatcher | None = None,
) -> tuple[float, float, int] | None:
    """Where in the reference this page's words concentrate.

    Returns ``(center, coverage, matched)`` — the matched-word-weighted
    centre position in the reference, the share of the page's words that
    matched, and the matched word count — or None when the page shares too
    little text with the reference to anchor.

    Pass a prepared ``matcher`` whose second sequence is already
    ``reference_words`` to reuse its index across many pages; the
    reference is indexed once instead of once per page.
    """
    if not page_words or not reference_words:
        return None
    if matcher is None:
        matcher = SequenceMatcher(
            None, list(page_words), list(reference_words), autojunk=False
        )
    else:
        matcher.set_seq1(list(page_words))
    blocks = [
        block
        for block in matcher.get_matching_blocks()
        if block.size >= _MIN_ANCHOR_RUN
    ]
    matched = sum(block.size for block in blocks)
    if matched < _MIN_ANCHOR_WORDS:
        return None
    center = (
        sum((block.b + block.size / 2.0) * block.size for block in blocks)
        / matched
    )
    coverage = matched / len(page_words)
    return center, coverage, matched


def _link_score(closing: str, opening: str, opens_chapter: bool) -> float:
    """How strongly ``opening`` reads as the continuation of ``closing``."""
    if not closing or not opening or opens_chapter:
        return 0.0
    if ends_with_joining_hyphen(closing):
        return _HYPHEN_LINK
    if continues_previous(closing, opening):
        return _SENTENCE_LINK
    return 0.0


def _link_signal(closing: str, other_name: str, *, incoming: bool) -> str:
    if ends_with_joining_hyphen(closing):
        if incoming:
            return (
                "Opens with the second half of a word split at the end "
                f"of {other_name}"
            )
        return (
            "Ends with a word split in half that finishes at the start "
            f"of {other_name}"
        )
    if incoming:
        return (
            "Its first sentence continues the unfinished sentence at the "
            f"end of {other_name}"
        )
    return (
        "Its last sentence is unfinished and continues at the start "
        f"of {other_name}"
    )


def _insert_by_printed_number(
    sequence: list[_Placed],
    facts: _PageFacts,
) -> int | None:
    """Gap index where this page's printed number fits, or None."""
    numbered = [
        (index, placed.facts.printed_number)
        for index, placed in enumerate(sequence)
        if placed.facts.printed_number is not None
    ]
    if not numbered or facts.printed_number is None:
        return None
    position = numbered[0][0]  # before the first numbered page by default
    for index, number in numbered:
        if number <= facts.printed_number:
            position = index + 1
    return position


def _insert_by_continuity(
    sequence: list[_Placed],
    facts: _PageFacts,
) -> tuple[int, float, list[str]] | None:
    """Best gap for this page judged by sentence continuity, or None."""
    best: tuple[int, float, list[str]] | None = None
    for gap in range(len(sequence) + 1):
        previous = sequence[gap - 1] if gap > 0 else None
        following = sequence[gap] if gap < len(sequence) else None
        score = 0.0
        signals: list[str] = []
        if previous is not None:
            incoming = _link_score(
                previous.facts.closing, facts.opening, facts.opens_chapter
            )
            if incoming:
                score += incoming
                signals.append(
                    _link_signal(
                        previous.facts.closing,
                        previous.facts.name,
                        incoming=True,
                    )
                )
        if following is not None:
            outgoing = _link_score(
                facts.closing,
                following.facts.opening,
                following.facts.opens_chapter,
            )
            if outgoing:
                score += outgoing
                signals.append(
                    _link_signal(
                        facts.closing, following.facts.name, incoming=False
                    )
                )
        if score >= _MIN_LINK_SCORE and (best is None or score > best[1]):
            best = (gap, score, signals)
    return best


def _chain_leftovers(leftovers: list[_PageFacts]) -> list[list[_PageFacts]]:
    """Group unplaced pages that clearly read into one another.

    Pages that belong together stay together even when the whole group
    cannot be anchored anywhere in the book.  Greedy strongest-link
    chaining: each page gets at most one predecessor and one successor,
    and no loops.
    """
    candidates: list[tuple[float, int, int]] = []
    for a_index, a in enumerate(leftovers):
        for b_index, b in enumerate(leftovers):
            if a_index == b_index:
                continue
            score = _link_score(a.closing, b.opening, b.opens_chapter)
            if score >= _MIN_LINK_SCORE:
                candidates.append((score, a_index, b_index))
    candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
    successor: dict[int, int] = {}
    predecessor: dict[int, int] = {}
    for _, a_index, b_index in candidates:
        if a_index in successor or b_index in predecessor:
            continue
        cursor = b_index  # following the chain from b must never reach a
        cycles = False
        while cursor in successor:
            cursor = successor[cursor]
            if cursor == a_index:
                cycles = True
                break
        if cycles:
            continue
        successor[a_index] = b_index
        predecessor[b_index] = a_index
    chains: list[list[_PageFacts]] = []
    for index in range(len(leftovers)):
        if index in predecessor:
            continue
        chain = [leftovers[index]]
        cursor = index
        while cursor in successor:
            cursor = successor[cursor]
            chain.append(leftovers[cursor])
        chains.append(chain)
    chains.sort(key=lambda chain: min(facts.index for facts in chain))
    return chains


def propose_intelligent_sequence(
    pages: Sequence[dict],
    page_texts: Sequence[str],
    documents: Sequence[LayoutDocument | None],
    reference_text: str,
) -> SequencingProposal:
    """Propose a content-driven order for the batch.

    ``pages``, ``page_texts``, and ``documents`` run in the current batch
    order; ``reference_text`` may be empty when no published book has been
    provided.  The proposal always contains every page: pages the
    analysis cannot place confidently are appended at the end, marked
    uncertain, so the reviewer decides where they belong.
    """
    if not (len(pages) == len(page_texts) == len(documents)):
        raise ValueError(
            "Each page needs exactly one text and one document (or None)."
        )

    all_facts = [
        _page_facts(page, index, text, document)
        for index, (page, text, document) in enumerate(
            zip(pages, page_texts, documents)
        )
    ]
    readable = [facts for facts in all_facts if facts.has_text]
    unreadable = [facts for facts in all_facts if not facts.has_text]

    reference_words = _words(reference_text or "")
    reference_used = False
    if len(reference_words) >= _MIN_REFERENCE_WORDS:
        for facts, text in zip(all_facts, page_texts):
            if not facts.has_text:
                continue
            anchor = _reference_anchor(_words(text), reference_words)
            if anchor is not None:
                facts.anchor_center, facts.anchor_coverage, (
                    facts.anchor_matched
                ) = anchor

    sequence: list[_Placed] = []
    remaining: list[_PageFacts] = []

    # 1. Backbone: pages anchored in the published book, in book order.
    anchored = [
        facts
        for facts in readable
        if facts.anchor_center is not None
        and facts.anchor_coverage >= _MIN_ANCHOR_COVERAGE
    ]
    if len(anchored) >= 2:
        reference_used = True
        for facts in sorted(
            anchored, key=lambda item: (item.anchor_center, item.index)
        ):
            signals = [
                f"{facts.anchor_coverage:.0%} of its words were found "
                "together in one region of the published book, and the "
                "pages are ordered by where in the book they match"
            ]
            if facts.opens_chapter and facts.chapter_title:
                signals.append(f"Opens the heading “{facts.chapter_title}”")
            if facts.printed_number is not None:
                signals.append(
                    f"Carries printed page number {facts.printed_number}"
                )
            sequence.append(_Placed(facts, CONFIDENT, signals))
        remaining = [facts for facts in readable if facts not in anchored]
    else:
        # No usable reference: fall back to printed page numbers.
        numbered = [
            facts for facts in readable if facts.printed_number is not None
        ]
        if len(numbered) >= 2:
            for facts in sorted(
                numbered, key=lambda item: (item.printed_number, item.index)
            ):
                sequence.append(
                    _Placed(
                        facts,
                        CONFIDENT,
                        [
                            "Carries printed page number "
                            f"{facts.printed_number}"
                        ],
                    )
                )
            remaining = [
                facts for facts in readable if facts not in numbered
            ]
        else:
            remaining = list(readable)

    # 2. Slot unanchored pages by their printed page number.
    for facts in [item for item in remaining if item.printed_number is not None]:
        position = _insert_by_printed_number(sequence, facts)
        if position is None:
            continue
        sequence.insert(
            position,
            _Placed(
                facts,
                LINKED,
                [
                    f"Printed page number {facts.printed_number} places it "
                    "between its numbered neighbours"
                ],
            ),
        )
        remaining.remove(facts)

    # 3. Slot the rest where sentences visibly continue across the break.
    #    Repeat until stable: a page may link onto one placed in an
    #    earlier pass.
    progress = True
    while progress and remaining:
        progress = False
        for facts in list(remaining):
            found = _insert_by_continuity(sequence, facts)
            if found is None:
                continue
            gap, _, signals = found
            sequence.insert(gap, _Placed(facts, LINKED, signals))
            remaining.remove(facts)
            progress = True

    # 4. Whatever is left cannot be placed with confidence.  Keep pages
    #    that read into one another together, and flag everything for
    #    manual review.
    uncertain: list[_Placed] = []
    for chain in _chain_leftovers(remaining):
        for position, facts in enumerate(chain):
            signals: list[str] = []
            if position > 0:
                signals.append(
                    "Reads continuously after "
                    f"{chain[position - 1].name}, but the group could not "
                    "be anchored anywhere in the book"
                )
            else:
                signals.append(
                    "No confident match in the published book, no printed "
                    "page number, and no sentence continues into or out "
                    "of a placed page"
                )
            if facts.opens_chapter and facts.chapter_title:
                signals.append(f"Opens the heading “{facts.chapter_title}”")
            uncertain.append(_Placed(facts, UNCERTAIN, signals))
    for facts in sorted(unreadable, key=lambda item: item.index):
        uncertain.append(
            _Placed(
                facts,
                UNCERTAIN,
                [
                    "The page has no readable text yet — read it in "
                    "Import & Review first"
                ],
            )
        )

    proposal = SequencingProposal(reference_used=reference_used)
    for position, placed in enumerate(sequence + uncertain, start=1):
        proposal.placements.append(
            PagePlacement(
                page_id=placed.facts.page["id"],
                page_name=placed.facts.name,
                current_position=placed.facts.index + 1,
                proposed_position=position,
                confidence=placed.confidence,
                signals=placed.signals,
                opens_with=_snippet(placed.facts.opening),
                ends_with=_snippet(placed.facts.closing, tail=True),
            )
        )
    return proposal


# Public names for the placement primitives, shared with the scattered
# sheets feature (mdcs/scattered.py).
reference_anchor = _reference_anchor
link_score = _link_score
link_signal = _link_signal
text_words = _words
page_facts = _page_facts
text_snippet = _snippet
chain_page_facts = _chain_leftovers
PageFacts = _PageFacts
MIN_ANCHOR_RUN = _MIN_ANCHOR_RUN
MIN_ANCHOR_COVERAGE = _MIN_ANCHOR_COVERAGE
MIN_LINK_SCORE = _MIN_LINK_SCORE


def propose_store_sequence(store: "ProjectStore") -> SequencingProposal:
    """Run Intelligent Book Sequencing over the active batch."""
    pages = store.pages()
    documents: list[LayoutDocument | None] = []
    texts: list[str] = []
    for page in pages:
        if store.layout_status(page["id"])["has_reading"]:
            documents.append(store.effective_layout(page["id"]))
        else:
            documents.append(None)
        texts.append(store.effective_text(page["id"]))
    return propose_intelligent_sequence(
        pages, texts, documents, store.load_reference()
    )
