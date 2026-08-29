"""Scattered sheets: place newly-found loose pages inside the main book.

Loose printed sheets from the manuscript sometimes go missing and turn up
later.  This module works out where each found sheet belongs in the full
"main book" that has already been uploaded and read page by page:

1. **Anchoring.**  The sheet's words are matched against the whole book;
   where they concentrate tells us roughly which book page the sheet
   belongs near.  A sheet whose words are almost entirely found on one
   existing book page is reported as a *duplicate print* of that page,
   not missing text.
2. **Page-boundary evidence.**  The decisive cue is a word split at a
   page break: a book page ending "abo-" whose missing continuation
   "fra…" opens the sheet, or an unfinished sentence flowing into the
   sheet's lowercase opening.  The same test runs on the sheet's own
   ending against the following book page.
3. **Chains.**  Sheets that read continuously into one another are kept
   together and inserted as a group.

Matching compares casefolded words only; the stored Twi text is never
altered, normalised, or translated.  Every placement carries a confidence
level and plain-language evidence, is saved to disk for the Export page,
and can be overridden by the reviewer.
"""

from __future__ import annotations

import html
import json
import re
from bisect import bisect_right
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import TYPE_CHECKING, Mapping, Sequence

from mdcs.book_reading import load_book_manifest
from mdcs.continuity import (
    continues_previous,
    ends_with_joining_hyphen,
    merge_continuation,
)
from mdcs.layout import LayoutBlock, LayoutDocument
from mdcs.review import text_fingerprint
from mdcs.sequencing import (
    MIN_ANCHOR_RUN,
    MIN_LINK_SCORE,
    PageFacts,
    chain_page_facts,
    link_score,
    link_signal,
    page_facts,
    reference_anchor,
    text_snippet,
    text_words,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from mdcs.core import ProjectStore

SCATTERED_BATCH_KIND = "scattered"
SCATTERED_BATCH_NAME = "Scattered sheets"
PLACEMENTS_FILENAME = "scattered_placements.json"
PLACEMENTS_SCHEMA_VERSION = 1

CONFIDENT = "confident"
LINKED = "linked"
UNCERTAIN = "uncertain"
DUPLICATE = "duplicate"

#: A sheet counts as a duplicate print when this share of its words is
#: found in the book...
_DUPLICATE_COVERAGE = 0.60
#: ...with this share of the matches concentrated on a single book page.
_DUPLICATE_PAGE_SHARE = 0.50
#: An anchor below duplicate strength still places a sheet when it covers
#: this share of the sheet's words.
_MIN_PLACEMENT_COVERAGE = 0.10

_PARAGRAPH_SPLIT = re.compile(r"\f|\n\s*\n")


# --------------------------------------------------------------------------
# The scattered batch
# --------------------------------------------------------------------------


def is_scattered_batch(batch: Mapping | None) -> bool:
    return bool(batch) and batch.get("kind") == SCATTERED_BATCH_KIND


def find_scattered_batch(store: "ProjectStore") -> dict | None:
    for batch in store.batches():
        if is_scattered_batch(batch):
            return batch
    return None


def ensure_scattered_batch(store: "ProjectStore") -> dict:
    """Return the scattered-sheets batch, creating (and selecting) it once."""
    existing = find_scattered_batch(store)
    if existing is not None:
        return existing
    return store.create_batch(SCATTERED_BATCH_NAME, kind=SCATTERED_BATCH_KIND)


# --------------------------------------------------------------------------
# The main book, page by page
# --------------------------------------------------------------------------


@dataclass
class BookPage:
    """One page of the main book with its position in the word stream."""

    number: int  # 1-based printed sequence in the scanned book
    text: str
    words: list[str] = field(default_factory=list)
    start_word: int = 0


def book_fingerprint(store: "ProjectStore") -> str:
    manifest = load_book_manifest(store)
    if not manifest:
        return ""
    return str(manifest.get("fingerprint") or "")


def load_book_pages(store: "ProjectStore") -> list[BookPage]:
    """Read the main book's per-page text produced by the book reader.

    Only scanned uploads have page boundaries; text-file uploads are
    skipped because they cannot say which page a sheet falls after.
    """
    manifest = load_book_manifest(store)
    if not manifest:
        return []
    pages: list[BookPage] = []
    offset = 0
    for entry in manifest.get("files", []):
        if entry.get("kind") != "scanned":
            continue
        start = int(entry.get("start_page", 1))
        count = int(entry.get("page_count", 0))
        for number in range(start, start + count):
            path = store.reference_source_dir / f"page_{number:03d}.txt"
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                text = ""
            words = text_words(text)
            pages.append(
                BookPage(
                    number=number,
                    text=text.strip(),
                    words=words,
                    start_word=offset,
                )
            )
            offset += len(words)
    pages.sort(key=lambda page: page.number)
    return pages


# --------------------------------------------------------------------------
# Placements
# --------------------------------------------------------------------------


@dataclass
class SheetPlacement:
    """Where one found sheet belongs in the main book, with the evidence."""

    page_id: str
    page_name: str
    after_book_page: int | None  # 0 = before page 1; None = unplaced
    confidence: str  # confident | linked | uncertain | duplicate
    duplicate_of_page: int | None = None
    anchor_center_page: float | None = None
    anchor_coverage: float = 0.0
    anchor_matched: int = 0
    chain_id: int | None = None
    chain_position: int = 0
    include_in_book: bool = True
    manual_override: bool = False
    signals: list[str] = field(default_factory=list)
    opens_with: str = ""
    ends_with: str = ""
    text_fingerprint: str = ""


@dataclass
class ScatteredProposal:
    """A reviewed-before-applied set of sheet placements."""

    placements: list[SheetPlacement] = field(default_factory=list)
    book_page_count: int = 0
    book_fingerprint: str = ""
    generated_at: str = ""

    def _count(self, confidence: str) -> int:
        return sum(
            placement.confidence == confidence
            for placement in self.placements
        )

    @property
    def placed_count(self) -> int:
        return self._count(CONFIDENT) + self._count(LINKED)

    @property
    def duplicate_count(self) -> int:
        return self._count(DUPLICATE)

    @property
    def uncertain_count(self) -> int:
        return self._count(UNCERTAIN)

    @property
    def included(self) -> list[SheetPlacement]:
        return [
            placement
            for placement in self.placements
            if placement.include_in_book
            and placement.after_book_page is not None
        ]


def position_label(placement: SheetPlacement) -> str:
    """Reviewer-facing description of one placement."""
    if placement.confidence == DUPLICATE:
        return f"Duplicate print of book page {placement.duplicate_of_page}"
    if placement.after_book_page is None:
        return "Not placed yet"
    if placement.after_book_page == 0:
        return "Before book page 1"
    return f"After book page {placement.after_book_page}"


def _matched_page_counts(
    matcher: SequenceMatcher,
    book_pages: Sequence[BookPage],
    offsets: Sequence[int],
) -> dict[int, int]:
    """Matched-word counts per book page for the matcher's current sheet."""
    counts: dict[int, int] = {}
    for block in matcher.get_matching_blocks():
        if block.size < MIN_ANCHOR_RUN:
            continue
        position = block.b
        remaining = block.size
        while remaining > 0:
            page_index = min(
                bisect_right(offsets, position) - 1, len(book_pages) - 1
            )
            page = book_pages[page_index]
            page_end = page.start_word + len(page.words)
            taken = min(remaining, max(page_end - position, 1))
            counts[page.number] = counts.get(page.number, 0) + taken
            position += taken
            remaining -= taken
    return counts


def _gap_evidence(
    book_pages: Sequence[BookPage],
    gap: int,
    facts: PageFacts,
) -> tuple[float, list[str]]:
    """Two-sided continuity score for inserting the sheet at ``gap``.

    ``gap`` is a list position: 0 = before the first book page, ``i`` =
    between book pages ``i-1`` and ``i``, ``len(book_pages)`` = after the
    last page.
    """
    score = 0.0
    signals: list[str] = []
    previous = book_pages[gap - 1] if gap > 0 else None
    following = book_pages[gap] if gap < len(book_pages) else None
    if previous is not None and previous.text:
        incoming = link_score(previous.text, facts.opening, facts.opens_chapter)
        if incoming:
            score += incoming
            signals.append(
                link_signal(
                    previous.text,
                    f"book page {previous.number}",
                    incoming=True,
                )
            )
    if following is not None and following.text:
        outgoing = link_score(facts.closing, following.text, False)
        if outgoing:
            score += outgoing
            signals.append(
                link_signal(
                    facts.closing,
                    f"book page {following.number}",
                    incoming=False,
                )
            )
    return score, signals


def _gap_to_after_page(book_pages: Sequence[BookPage], gap: int) -> int:
    return book_pages[gap - 1].number if gap > 0 else 0


def propose_scattered_placements(
    sheets: Sequence[dict],
    sheet_texts: Sequence[str],
    sheet_documents: Sequence[LayoutDocument | None],
    book_pages: Sequence[BookPage],
    *,
    book_fingerprint: str = "",
    generated_at: str = "",
) -> ScatteredProposal:
    """Work out where each found sheet belongs in the main book.

    ``sheets``, ``sheet_texts`` and ``sheet_documents`` run in the current
    batch order.  Every sheet appears in the result: sheets the analysis
    cannot place are marked uncertain and left out of the merged book
    until the reviewer decides.
    """
    if not (len(sheets) == len(sheet_texts) == len(sheet_documents)):
        raise ValueError(
            "Each sheet needs exactly one text and one document (or None)."
        )
    if not book_pages:
        raise ValueError(
            "The main book has no readable pages yet. Read the book first."
        )

    all_book_words: list[str] = []
    offsets: list[int] = []
    for page in book_pages:
        offsets.append(page.start_word)
        all_book_words.extend(page.words)
    matcher = SequenceMatcher(None, [], all_book_words, autojunk=False)

    all_facts = [
        page_facts(sheet, index, text, document)
        for index, (sheet, text, document) in enumerate(
            zip(sheets, sheet_texts, sheet_documents)
        )
    ]

    placements: dict[int, SheetPlacement] = {}
    for facts, text in zip(all_facts, sheet_texts):
        placement = SheetPlacement(
            page_id=str(facts.page["id"]),
            page_name=facts.name,
            after_book_page=None,
            confidence=UNCERTAIN,
            include_in_book=False,
            opens_with=text_snippet(facts.opening),
            ends_with=text_snippet(facts.closing, tail=True),
            text_fingerprint=text_fingerprint(text),
        )
        placements[facts.index] = placement

        if not facts.has_text:
            placement.signals.append(
                "The sheet has no AI reading yet — read it in the batch "
                "panel above first"
            )
            continue

        words = text_words(text)
        anchor = reference_anchor(words, all_book_words, matcher=matcher)
        if anchor is not None:
            center, coverage, matched = anchor
            page_index = min(
                bisect_right(offsets, center) - 1, len(book_pages) - 1
            )
            page = book_pages[page_index]
            fraction = (center - page.start_word) / max(len(page.words), 1)
            placement.anchor_center_page = page.number + min(
                max(fraction, 0.0), 1.0
            )
            placement.anchor_coverage = coverage
            placement.anchor_matched = matched

            page_counts = _matched_page_counts(matcher, book_pages, offsets)
            top_page, top_count = max(
                page_counts.items(), key=lambda item: item[1], default=(0, 0)
            )
            if (
                coverage >= _DUPLICATE_COVERAGE
                and matched > 0
                and top_count / matched >= _DUPLICATE_PAGE_SHARE
            ):
                placement.confidence = DUPLICATE
                placement.duplicate_of_page = top_page
                placement.after_book_page = top_page
                placement.include_in_book = False
                placement.signals.append(
                    f"{coverage:.0%} of the sheet's words already appear in "
                    f"the book, concentrated on book page {top_page} — this "
                    "sheet looks like a print of that page, not missing text"
                )
                continue

            if coverage >= _MIN_PLACEMENT_COVERAGE:
                # Try the gaps around the anchored region for boundary
                # evidence; the anchor alone still places the sheet.
                nearest_gap = page_index + (1 if fraction >= 0.5 else 0)
                candidates = {
                    gap
                    for gap in range(page_index - 1, page_index + 3)
                    if 0 <= gap <= len(book_pages)
                }
                candidates.add(nearest_gap)
                best_gap, best_score, best_signals = nearest_gap, 0.0, []
                for gap in sorted(candidates):
                    score, signals = _gap_evidence(book_pages, gap, facts)
                    if score > best_score:
                        best_gap, best_score, best_signals = gap, score, signals
                anchor_signal = (
                    f"{coverage:.0%} of its words were found together around "
                    f"book page {page.number}"
                )
                if best_score >= MIN_LINK_SCORE:
                    placement.confidence = CONFIDENT
                    placement.after_book_page = _gap_to_after_page(
                        book_pages, best_gap
                    )
                    placement.signals = [anchor_signal, *best_signals]
                else:
                    placement.confidence = LINKED
                    placement.after_book_page = _gap_to_after_page(
                        book_pages, nearest_gap
                    )
                    placement.signals = [anchor_signal]
                placement.include_in_book = True
                continue

        # No anchor: the sheet's text is genuinely missing from the book.
        # The page-boundary cue alone must place it.
        best: tuple[int, float, list[str]] | None = None
        for gap in range(len(book_pages) + 1):
            score, signals = _gap_evidence(book_pages, gap, facts)
            if score >= MIN_LINK_SCORE and (best is None or score > best[1]):
                best = (gap, score, signals)
        if best is not None:
            gap, _, signals = best
            placement.confidence = LINKED
            placement.after_book_page = _gap_to_after_page(book_pages, gap)
            placement.include_in_book = True
            placement.signals = [
                "Its text is not found in the book — this is missing "
                "content placed by how the sentences continue",
                *signals,
            ]
        else:
            placement.signals.append(
                "No region of the book matches this sheet's words, and no "
                "sentence continues into or out of a book page"
            )

    # Keep sheets that read continuously into one another together: a
    # chain adopts the position of its best-placed member.
    chain_id = 0
    for chain in chain_page_facts(
        [facts for facts in all_facts if facts.has_text]
    ):
        if len(chain) < 2:
            continue
        members = [placements[facts.index] for facts in chain]
        anchor_member = next(
            (m for m in members if m.confidence == CONFIDENT),
            next((m for m in members if m.confidence == LINKED), None),
        )
        if anchor_member is None or anchor_member.after_book_page is None:
            continue
        for position, (facts, member) in enumerate(zip(chain, members)):
            member.chain_id = chain_id
            member.chain_position = position
            if member.confidence == DUPLICATE:
                continue
            member.after_book_page = anchor_member.after_book_page
            member.include_in_book = True
            if member is not anchor_member:
                if member.confidence == UNCERTAIN:
                    member.confidence = LINKED
                previous_name = (
                    chain[position - 1].name if position > 0 else chain[1].name
                )
                member.signals.append(
                    f"Reads continuously with sheet {previous_name}, so the "
                    "group is inserted together"
                )
        chain_id += 1

    proposal = ScatteredProposal(
        placements=list(placements[index] for index in sorted(placements)),
        book_page_count=len(book_pages),
        book_fingerprint=book_fingerprint,
        generated_at=generated_at,
    )
    return proposal


def propose_store_scattered_placements(
    store: "ProjectStore",
) -> ScatteredProposal:
    """Run scattered-sheet placement over the active batch and its book."""
    from mdcs.core import utc_now

    sheets = store.pages()
    documents: list[LayoutDocument | None] = []
    texts: list[str] = []
    for sheet in sheets:
        if store.layout_status(sheet["id"])["has_reading"]:
            documents.append(store.effective_layout(sheet["id"]))
        else:
            documents.append(None)
        texts.append(store.effective_text(sheet["id"]))
    return propose_scattered_placements(
        sheets,
        texts,
        documents,
        load_book_pages(store),
        book_fingerprint=book_fingerprint(store),
        generated_at=utc_now(),
    )


# --------------------------------------------------------------------------
# Persistence
# --------------------------------------------------------------------------


def _placements_path(store: "ProjectStore") -> Path:
    return (
        store.batch_workspace(store.active_batch_id()) / PLACEMENTS_FILENAME
    )


def save_placements(
    store: "ProjectStore", proposal: ScatteredProposal
) -> Path:
    path = _placements_path(store)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": PLACEMENTS_SCHEMA_VERSION,
        "generated_at": proposal.generated_at,
        "book_fingerprint": proposal.book_fingerprint,
        "book_page_count": proposal.book_page_count,
        "placements": [asdict(p) for p in proposal.placements],
    }
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary.replace(path)
    return path


def load_placements(store: "ProjectStore") -> ScatteredProposal | None:
    path = _placements_path(store)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    placements = []
    valid_fields = {f for f in SheetPlacement.__dataclass_fields__}
    for record in payload.get("placements", []):
        if not isinstance(record, dict):
            continue
        try:
            placements.append(
                SheetPlacement(
                    **{k: v for k, v in record.items() if k in valid_fields}
                )
            )
        except TypeError:
            continue
    return ScatteredProposal(
        placements=placements,
        book_page_count=int(payload.get("book_page_count", 0)),
        book_fingerprint=str(payload.get("book_fingerprint", "")),
        generated_at=str(payload.get("generated_at", "")),
    )


def placements_stale(
    store: "ProjectStore", proposal: ScatteredProposal
) -> list[str]:
    """Reasons the saved placements no longer match what is on disk."""
    reasons: list[str] = []
    current_book = book_fingerprint(store)
    if proposal.book_fingerprint and current_book != proposal.book_fingerprint:
        reasons.append(
            "The main book has been re-uploaded or re-read since these "
            "placements were made"
        )
    known_ids = {page["id"] for page in store.pages()}
    for placement in proposal.placements:
        if placement.page_id not in known_ids:
            reasons.append(
                f"Sheet {placement.page_name} is no longer in the batch"
            )
            continue
        current = text_fingerprint(store.effective_text(placement.page_id))
        if placement.text_fingerprint and current != placement.text_fingerprint:
            reasons.append(
                f"Sheet {placement.page_name} was edited after placement"
            )
    new_ids = known_ids - {p.page_id for p in proposal.placements}
    if new_ids:
        reasons.append(
            f"{len(new_ids)} new sheet(s) were added after these placements"
        )
    return reasons


# --------------------------------------------------------------------------
# Building the complete book
# --------------------------------------------------------------------------


@dataclass
class MergeItem:
    kind: str  # "book" | "sheet"
    book_page: BookPage | None = None
    placement: SheetPlacement | None = None


def merge_order(
    book_pages: Sequence[BookPage],
    proposal: ScatteredProposal,
) -> list[MergeItem]:
    """Book pages in order with included sheets slotted into their gaps."""
    by_gap: dict[int, list[SheetPlacement]] = {}
    for placement in proposal.included:
        by_gap.setdefault(placement.after_book_page, []).append(placement)
    for group in by_gap.values():
        group.sort(
            key=lambda p: (
                p.chain_id if p.chain_id is not None else 1_000_000,
                p.chain_position,
                p.anchor_center_page
                if p.anchor_center_page is not None
                else float("inf"),
                p.page_name,
            )
        )
    items: list[MergeItem] = []
    for placement in by_gap.get(0, []):
        items.append(MergeItem(kind="sheet", placement=placement))
    for page in book_pages:
        items.append(MergeItem(kind="book", book_page=page))
        for placement in by_gap.get(page.number, []):
            items.append(MergeItem(kind="sheet", placement=placement))
    return items


def merged_book_text(
    book_pages: Sequence[BookPage],
    proposal: ScatteredProposal,
    sheet_texts: Mapping[str, str],
) -> str:
    """The complete book as plain text, healing split words at the seams.

    Seams between two original book pages are left exactly as the book
    reader produced them; only where a sheet is inserted is a split word
    or unfinished sentence joined back together.
    """
    result = ""
    previous_kind: str | None = None
    for item in merge_order(book_pages, proposal):
        if item.kind == "book":
            text = item.book_page.text
        else:
            text = str(sheet_texts.get(item.placement.page_id, "")).strip()
        if not text:
            previous_kind = item.kind
            continue
        if not result:
            result = text
        elif "sheet" in (item.kind, previous_kind) and continues_previous(
            result, text
        ):
            result = merge_continuation(result, text)
        else:
            result = f"{result}\n\n{text}"
        previous_kind = item.kind
    return result


def _paragraphs(text: str) -> list[str]:
    return [
        part.strip() for part in _PARAGRAPH_SPLIT.split(text) if part.strip()
    ]


def _book_page_document(page: BookPage, created_at: str) -> LayoutDocument:
    identifier = f"book-page-{page.number:03d}"
    blocks = [
        LayoutBlock(
            id=f"{identifier}-b{index:03d}",
            kind="body_paragraph",
            order=index,
            text=paragraph,
        )
        for index, paragraph in enumerate(_paragraphs(page.text))
    ]
    return LayoutDocument(
        page_id=identifier,
        source_sha256="",
        extraction_id=identifier,
        provider="local_book_ocr",
        model="apple_vision/tesseract",
        created_at=created_at,
        blocks=blocks,
    )


def merged_book_documents(
    book_pages: Sequence[BookPage],
    proposal: ScatteredProposal,
    sheet_documents: Mapping[str, LayoutDocument],
    *,
    created_at: str = "",
) -> list[LayoutDocument]:
    """The complete book as layout documents for the Word/PDF exporters.

    Book pages become plain paragraph documents; each sheet keeps its real
    reviewed layout so Twi styling such as italics survives into the
    exported file.  Sheets whose documents are missing are skipped —
    callers pass only reviewed layouts.
    """
    documents: list[LayoutDocument] = []
    for item in merge_order(book_pages, proposal):
        if item.kind == "book":
            documents.append(_book_page_document(item.book_page, created_at))
        else:
            document = sheet_documents.get(item.placement.page_id)
            if document is not None:
                documents.append(document)
    return documents


# --------------------------------------------------------------------------
# Placement report
# --------------------------------------------------------------------------

_CONFIDENCE_LABELS = {
    CONFIDENT: "Placed with page-boundary evidence",
    LINKED: "Placed by matching text",
    UNCERTAIN: "Needs a manual decision",
    DUPLICATE: "Duplicate print of an existing page",
}


def _seam_preview(
    placement: SheetPlacement, book_pages: Sequence[BookPage]
) -> list[str]:
    """The text either side of the sheet's insertion point."""
    if placement.after_book_page is None:
        return []
    pages_by_number = {page.number: page for page in book_pages}
    lines: list[str] = []
    previous = pages_by_number.get(placement.after_book_page)
    if previous is not None and previous.text:
        lines.append(
            f"Book page {previous.number} ends: "
            f"{text_snippet(previous.text, tail=True)}"
        )
    if placement.opens_with:
        lines.append(f"The sheet opens: {placement.opens_with}")
    if placement.ends_with:
        lines.append(f"The sheet ends: {placement.ends_with}")
    following = pages_by_number.get(placement.after_book_page + 1)
    if following is not None and following.text:
        lines.append(
            f"Book page {following.number} opens: "
            f"{text_snippet(following.text)}"
        )
    return lines


def placement_report_html(
    proposal: ScatteredProposal,
    book_pages: Sequence[BookPage],
    sheet_texts: Mapping[str, str],
    title: str,
) -> str:
    """A self-contained report of where every sheet was placed and why."""

    def esc(value: str) -> str:
        return html.escape(str(value), quote=True)

    sections: list[str] = []
    for placement in proposal.placements:
        evidence = "".join(
            f"<li>{esc(signal)}</li>" for signal in placement.signals
        )
        seam = "".join(
            f"<p class='seam'>{esc(line)}</p>"
            for line in _seam_preview(placement, book_pages)
        )
        sheet_text = str(sheet_texts.get(placement.page_id, "")).strip()
        text_block = (
            f"<details><summary>Full sheet text</summary>"
            f"<pre>{esc(sheet_text)}</pre></details>"
            if sheet_text
            else "<p class='seam'>No reading saved for this sheet yet.</p>"
        )
        sections.append(
            "<section class='sheet'>"
            f"<h2>{esc(placement.page_name)}</h2>"
            f"<p class='position'>{esc(position_label(placement))} · "
            f"{esc(_CONFIDENCE_LABELS.get(placement.confidence, placement.confidence))}"
            "</p>"
            + (f"<ul>{evidence}</ul>" if evidence else "")
            + seam
            + text_block
            + "</section>"
        )

    summary = (
        f"{len(proposal.placements)} sheet(s) · "
        f"{proposal.placed_count} placed · "
        f"{proposal.duplicate_count} duplicate(s) · "
        f"{proposal.uncertain_count} needing a manual decision · "
        f"main book has {proposal.book_page_count} page(s)"
    )
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        f"<title>{esc(title)} — Scattered sheet placements</title>"
        "<style>"
        "body{font-family:Georgia,serif;max-width:52rem;margin:2rem auto;"
        "padding:0 1rem;color:#222;line-height:1.5}"
        "h1{font-size:1.5rem} h2{font-size:1.1rem;margin-bottom:0.2rem}"
        ".summary{color:#555}"
        ".sheet{border-top:1px solid #ccc;padding:1rem 0}"
        ".position{font-weight:bold;margin-top:0}"
        ".seam{color:#555;font-style:italic;margin:0.2rem 0}"
        "pre{white-space:pre-wrap;background:#f6f4ef;padding:0.8rem;"
        "border-radius:6px}"
        "</style></head><body>"
        f"<h1>{esc(title)} — Scattered sheet placements</h1>"
        f"<p class='summary'>{esc(summary)}"
        + (
            f" · generated {esc(proposal.generated_at)}"
            if proposal.generated_at
            else ""
        )
        + "</p>"
        + "".join(sections)
        + "</body></html>"
    )
