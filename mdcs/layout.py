from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Annotated, Any, Iterable, Literal, Mapping, Sequence

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


SCHEMA_VERSION = "1"
LOCAL_LAYOUT_VERSION = 1
#: Providers whose saved readings count as accurate AI transcriptions, as
#: opposed to rough local drafts or human-only edits. Kept in step with
#: ``mdcs.vlm.VLM_PROVIDERS``; this module stays import-light on purpose.
ACCURATE_AI_PROVIDERS = frozenset(
    {"openrouter", "openai", "claude", "gemini", "inhouse"}
)
Unit = Annotated[float, Field(ge=0, le=1)]
BlockKind = Literal[
    "page_header",
    "page_number",
    "body_paragraph",
    "special_passage",
    "footnote",
    "overlay_fragment",
]
SuggestionCategory = Literal[
    "visible_correction",
    "uncertain_reading",
    "contextual_repair",
    "editorial_label",
]
SuggestionEvidence = Literal[
    "visible_image",
    "close_up_image",
    "second_photo",
    "published_reference",
    "model_inference",
]
VerificationStatus = Literal[
    "not_checked",
    "confirmed",
    "disputed",
    "unclear",
    "cropped_or_missing",
]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_unicode(value: Any) -> Any:
    """Normalize persisted text without changing spelling or punctuation."""
    if isinstance(value, str):
        normalized = unicodedata.normalize("NFC", value)
        if "\x00" in normalized:
            raise ValueError("Text cannot contain a NUL character.")
        if "\ufffd" in normalized:
            raise ValueError("Text contains an invalid replacement character.")
        return normalized
    if isinstance(value, list):
        return [_clean_unicode(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_clean_unicode(item) for item in value)
    if isinstance(value, dict):
        return {key: _clean_unicode(item) for key, item in value.items()}
    return value


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("*", mode="before", check_fields=False)
    @classmethod
    def normalize_unicode(cls, value: Any) -> Any:
        return _clean_unicode(value)


#: Below this, a trimmed side is no side at all. Subtracting floats leaves
#: dust — a box starting exactly at the page edge trims to 5.5e-17 rather
#: than to nought — and dust is worse than zero here, because the facsimile
#: planner skips a box with no area (``box_height <= 0``) and would
#: otherwise try to set a paragraph in a rectangle a quintillionth of a
#: page tall.
_NO_SIDE_LEFT = 1e-9


def _trimmed(start: float, length: float) -> float:
    """``length``, cut back so the side ends at the page edge at the latest."""

    overshoot = start + length - 1.0
    if overshoot <= 0:
        return length
    remaining = length - overshoot
    return remaining if remaining > _NO_SIDE_LEFT else 0.0


class BoundingBox(StrictModel):
    """Where on the photograph a block was seen, in fractions of the page.

    Trimmed to the page rather than refused when it overruns it. The box is
    a placement hint — where to draw the text on the facsimile page, and
    where to crop for a close second look — and nothing in the reading
    depends on it: the words are in the block, not in the rectangle.

    Refusing cost a page of a real book. Page 280 of a 1,104-page volume
    came back with a footnote box ending at y 0.97 + height 0.068 = 1.038,
    four hundredths of a page past the bottom edge, and the whole
    extraction was thrown away over it — every paragraph of a page that had
    been read perfectly well — which left a gap in the book and, because a
    book with a gap is a draft, held back the other 1,103 pages too
    (EL-150). A reader describing the last line above the page edge will
    overrun it as a matter of course, and the only sane reading of "this
    text sits at the very bottom" is the bottom.

    Trimming is also what the rest of the code already does with these
    numbers: ``mdcs.vlm`` clamps the same box to the image when it crops,
    and the facsimile planner drops a box with no area left and falls back
    to the book's own measurements, so a box trimmed to nothing costs
    placement and never text.
    """

    x: Unit
    y: Unit
    width: Unit
    height: Unit

    @model_validator(mode="after")
    def stays_inside_page(self) -> "BoundingBox":
        self.width = _trimmed(self.x, self.width)
        self.height = _trimmed(self.y, self.height)
        return self


class UncertainSpan(StrictModel):
    visible_text: str
    reason: Literal[
        "blur",
        "occlusion",
        "tape",
        "tear",
        "glare",
        "cut_off",
        "ambiguous_glyph",
        "other",
    ]
    alternatives: list[str]
    bounding_box: BoundingBox | None


EmphasisStyle = Literal["italic", "bold", "bold_italic"]
Alignment = Literal["justify", "left", "center", "right", "unknown"]
FolioPosition = Literal[
    "top_left",
    "top_center",
    "top_right",
    "bottom_left",
    "bottom_center",
    "bottom_right",
    "unknown",
]


class EmphasisSpan(StrictModel):
    """A fragment of a block printed in italic or bold.

    The block's text stays plain; the span names the exact printed fragment
    and how it is set. A span whose fragment cannot be found in the text is
    ignored at render time, so an edit to the text can never lose a word to
    a stale span, and no markup ever enters the text itself.
    """

    text: str
    style: EmphasisStyle


class HeaderBlock(StrictModel):
    text: str
    role: Literal["title", "chapter", "section", "running_header"]
    alignment: Literal["left", "center", "right", "unknown"]
    bounding_box: BoundingBox | None
    uncertainties: list[UncertainSpan]
    emphasis: list[EmphasisSpan]


class ParagraphBlock(StrictModel):
    text: str
    first_line_indent: Literal["yes", "no", "unknown"]
    alignment: Alignment
    bounding_box: BoundingBox | None
    uncertainties: list[UncertainSpan]
    emphasis: list[EmphasisSpan]
    #: The paragraph as printed, one string per printed line, in order,
    #: each copied as set — a word split by a hyphen at the line's end
    #: keeps its hyphen here, though ``text`` joins it. Empty on a reading
    #: made before the field existed; the finished page is then set from
    #: ``text`` alone, by the book's measurements.
    lines: list[str] = Field(default_factory=list)


class SpecialPassageBlock(StrictModel):
    passage_type: Literal[
        "drum_verse",
        "poetry",
        "block_quote",
        "list",
        "other",
    ]
    label: str | None
    lines: list[str]
    alignment: Literal["left", "center", "right", "unknown"]
    bounding_box: BoundingBox | None
    uncertainties: list[UncertainSpan]
    emphasis: list[EmphasisSpan]


class FootnoteBlock(StrictModel):
    marker: str
    text: str
    bounding_box: BoundingBox | None
    uncertainties: list[UncertainSpan]
    emphasis: list[EmphasisSpan]
    #: The note as printed, one string per printed line (see ParagraphBlock).
    lines: list[str] = Field(default_factory=list)


class BlockReference(StrictModel):
    section: Literal[
        "page_header",
        "body_paragraphs",
        "special_passages",
        "footnotes",
    ]
    index: Annotated[int, Field(ge=0)]


class OverlayFragment(StrictModel):
    observed_fragment: str
    suggested_reconstruction: str | None
    evidence_basis: Literal[
        "visible_overlap",
        "direct_continuity",
        "context_only",
        "none",
    ]
    target: BlockReference | None
    source_boxes: list[BoundingBox]
    uncertainties: list[UncertainSpan]
    requires_human_review: bool

    @model_validator(mode="after")
    def must_require_review(self) -> "OverlayFragment":
        if not self.requires_human_review:
            raise ValueError("Reconstructed fragments must require human review.")
        return self


def _reading_order_note(dangling: int, repeated: int, missing: int) -> str:
    """Say what had to be put right, in the page's own warnings.

    A repair nobody is told about is indistinguishable from a reading that
    was right the first time, and this one can move a block: a paragraph
    the order forgot is set after the ones it remembered.
    """
    parts = []
    if missing:
        parts.append(
            f"{missing} block{'' if missing == 1 else 's'} the reading order "
            "left out, added at the end"
        )
    if repeated:
        parts.append(
            f"{repeated} block{'' if repeated == 1 else 's'} named twice, "
            "kept once"
        )
    if dangling:
        parts.append(
            f"{dangling} reference{'' if dangling == 1 else 's'} to a block "
            "that is not on the page, dropped"
        )
    return "The reading order was completed: " + "; ".join(parts) + "."


class ManuscriptPageExtraction(StrictModel):
    """Exact structured response expected from the page-reading service."""

    schema_version: Literal["1"]
    page_number: str | None
    page_number_position: FolioPosition
    detected_languages: list[str]
    page_header: list[HeaderBlock]
    body_paragraphs: list[ParagraphBlock]
    special_passages: list[SpecialPassageBlock]
    footnotes: list[FootnoteBlock]
    reconstructed_overlay_fragments: list[OverlayFragment]
    reading_order: list[BlockReference]
    warnings: list[str]

    @model_validator(mode="after")
    def validate_reading_order(self) -> "ManuscriptPageExtraction":
        """Make the reading order cover every block exactly once.

        It used to demand that instead, and refuse the page otherwise —
        which lost two real pages of the sourcebook (88 and 108) to
        "Reading order must include every extracted text block exactly
        once". Those pages were read; only the list saying what order to
        put the blocks in was short of an entry.

        Demanding it was already a contradiction. The next function to
        touch this, ``extraction_to_document``, appends any block the
        order forgot — in this same canonical order — so the pipeline was
        written to tolerate the very thing the schema was throwing pages
        away for. All three of the pages this system has ever lost died in
        this class of check rather than on their photographs (EL-151).

        The order is a presentation hint; the words are in the blocks. So
        a reference to a block that does not exist is dropped (it would
        otherwise be an IndexError downstream), a block named twice keeps
        its first mention (it would otherwise be set twice), and a block
        the order forgot is added at the end. What the page cannot do is
        lose a block: after this, the order is exactly the set of blocks,
        which is the invariant the rest of the code wanted all along —
        now guaranteed rather than demanded.
        """
        counts = {
            "page_header": len(self.page_header),
            "body_paragraphs": len(self.body_paragraphs),
            "special_passages": len(self.special_passages),
            "footnotes": len(self.footnotes),
        }
        kept: list[BlockReference] = []
        seen: set[tuple[str, int]] = set()
        dangling = 0
        repeated = 0
        for reference in self.reading_order:
            identity = (reference.section, reference.index)
            if reference.index >= counts[reference.section]:
                dangling += 1
                continue
            if identity in seen:
                repeated += 1
                continue
            seen.add(identity)
            kept.append(reference)

        missing = [
            BlockReference(section=section, index=index)
            for section, count in counts.items()
            for index in range(count)
            if (section, index) not in seen
        ]
        if not (dangling or repeated or missing):
            return self

        self.reading_order = kept + missing
        self.warnings = list(self.warnings) + [
            _reading_order_note(dangling, repeated, len(missing))
        ]
        for fragment in self.reconstructed_overlay_fragments:
            if fragment.target is None:
                continue
            if fragment.target.index >= counts[fragment.target.section]:
                raise ValueError("A reconstructed fragment points to a missing block.")
        return self


class LayoutBlock(StrictModel):
    """Provider-neutral editable block used by the interface and exporters."""

    id: str
    kind: BlockKind
    order: Annotated[int, Field(ge=0)]
    text: str
    label: str | None = None
    role: str | None = None
    style: str | None = None
    #: How the block is set on the printed page, as the reader saw it:
    #: justify, left, center, right, or unknown. None on readings made
    #: before the field existed.
    alignment: str | None = None
    bounding_box: BoundingBox | None = None
    #: Fragments of ``text`` printed in italic or bold. Empty on readings
    #: made before the field existed, which render as plain text.
    emphasis: list[EmphasisSpan] = Field(default_factory=list)
    #: The block as printed, one string per printed line, when the reader
    #: reported them and they agree with ``text`` (``printed_lines_agree``).
    #: None on readings made before the field existed, and on a block
    #: whose reported lines did not add up to its text.
    lines: list[str] | None = None
    needs_review: bool = False
    reconstructed: bool = False
    accepted: bool = True
    note: str | None = None
    verification_status: VerificationStatus = "not_checked"
    verification_note: str | None = None


class ReadableSuggestion(StrictModel):
    """A proposed readable edition change kept outside canonical text."""

    id: Annotated[str, Field(min_length=1)]
    block_id: Annotated[str, Field(min_length=1)]
    proposed_text: str
    proposed_label: str | None = None
    category: SuggestionCategory
    evidence_basis: SuggestionEvidence
    source_boxes: list[BoundingBox] = Field(default_factory=list)
    explanation: Annotated[str, Field(min_length=1)]
    requires_human_review: bool = True

    @model_validator(mode="after")
    def must_require_review(self) -> "ReadableSuggestion":
        if not self.requires_human_review:
            raise ValueError("Readable suggestions must require human review.")
        return self


class LineBox(StrictModel):
    """Where one printed line sits on the photograph, in fractions of it.

    ``x``, ``y``, ``width`` and ``height`` bound the line's ink; ``baseline``
    is the row the letters stand on and ``x_height`` the height of their
    small letters, both as fractions of the page's height. These are
    measured from the photograph itself (``mdcs.line_geometry``), not
    asked of the reader, because the reader's boxes are placement hints and
    a line's baseline and x-height are what set its type.
    """

    x: Unit
    y: Unit
    width: Unit
    height: Unit
    baseline: Unit
    x_height: Unit


class PageGeometry(StrictModel):
    """The printed lines of a page, measured on the photograph it was read from.

    ``lines`` maps a block's id to the line boxes found inside its bounding
    box, top to bottom. ``x_height`` and ``pitch`` are the page's medians —
    the small-letter height and the baseline-to-baseline distance, as
    fractions of the page's height — from which the book's type size and
    leading are derived. ``width`` and ``height`` are the measured image's
    pixels, kept so a later measurement can tell whether it saw the same
    frame.
    """

    width: Annotated[int, Field(ge=1)]
    height: Annotated[int, Field(ge=1)]
    lines: dict[str, list[LineBox]] = Field(default_factory=dict)
    x_height: Unit | None = None
    pitch: Unit | None = None
    #: How the lines were found (``mdcs.line_geometry.GEOMETRY_METHOD``);
    #: None on a measurement made before the field existed, which the
    #: preparation measures again.
    method: str | None = None


class LayoutDocument(StrictModel):
    schema_version: Literal[1] = 1
    page_id: str
    source_sha256: str
    extraction_id: str
    source_extraction_id: str | None = None
    provider: str
    model: str
    created_at: str
    warnings: list[str] = Field(default_factory=list)
    blocks: list[LayoutBlock] = Field(default_factory=list)
    suggestions: list[ReadableSuggestion] = Field(default_factory=list)
    #: The printed lines measured on the photograph, when the reading was
    #: made with the photograph in hand. None on older readings, and on a
    #: reading whose photograph could not be measured; the finished page
    #: is then set by the book's measurements rather than line for line.
    geometry: PageGeometry | None = None
    #: Which version of the reader's instructions produced this reading
    #: (``mdcs.vlm.VLM_PROMPT_VERSION`` at the time). None on a reading made
    #: before the reader recorded it, which is treated as behind the
    #: current reader: nothing can tell what it was taught (EL-185).
    prompt_version: str | None = None

    @model_validator(mode="after")
    def validate_blocks(self) -> "LayoutDocument":
        identifiers = [block.id for block in self.blocks]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("Layout block identifiers must be unique.")
        suggestion_identifiers = [
            suggestion.id for suggestion in self.suggestions
        ]
        if len(suggestion_identifiers) != len(set(suggestion_identifiers)):
            raise ValueError("Readable suggestion identifiers must be unique.")
        blocks_by_id = {block.id: block for block in self.blocks}
        for suggestion in self.suggestions:
            target = blocks_by_id.get(suggestion.block_id)
            if target is None:
                raise ValueError(
                    "A readable suggestion points to a missing layout block."
                )
            if target.reconstructed:
                raise ValueError(
                    "Readable suggestions cannot target reconstructed blocks."
                )
        return self


SECTION_TO_KIND: dict[str, BlockKind] = {
    "page_header": "page_header",
    "body_paragraphs": "body_paragraph",
    "special_passages": "special_passage",
    "footnotes": "footnote",
}


def _uncertainty_note(items: Iterable[UncertainSpan]) -> str | None:
    descriptions = []
    for item in items:
        visible = item.visible_text.strip() or "unclear text"
        descriptions.append(f"{visible} ({item.reason.replace('_', ' ')})")
    return "; ".join(descriptions) or None


def _extraction_fingerprint(
    extraction: ManuscriptPageExtraction,
    source_sha256: str,
    provider: str,
    model: str,
) -> str:
    payload = {
        "source_sha256": source_sha256,
        "provider": provider,
        "model": model,
        "layout": extraction.model_dump(mode="json"),
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


#: Hyphens a printer uses to break a word at a line's end.
_LINE_END_HYPHENS = "-‐­"


def _letters_only(text: str) -> str:
    """The text with every space and hyphen removed, for comparing lines
    with the prose they were joined into."""
    return re.sub(r"[\s" + re.escape(_LINE_END_HYPHENS) + "]+", "", text)


def printed_lines_agree(lines: Sequence[str], text: str) -> bool:
    """True when the printed lines, joined, are the block's text.

    Spaces and hyphens are ignored on both sides, because that is exactly
    what joining lines changes: a wrap becomes a space, and a word broken
    at the line's end loses its hyphen. Everything else must match letter
    for letter, so a reader that dropped or invented a line in one of the
    two tellings cannot pass its lines off as the text.
    """
    if not lines or not any(line.strip() for line in lines):
        return False
    return _letters_only("".join(lines)) == _letters_only(text)


def join_printed_lines(lines: Sequence[str]) -> str:
    """The prose the printed lines make: a wrap becomes a space, and a
    word broken at a line's end — a hyphen before a lower-case start — is
    joined back without its hyphen. The editor applies the same rule in
    the browser, so a line edited there and the text saved here agree."""
    text = ""
    for line in lines:
        piece = line.strip()
        if not piece:
            continue
        if not text:
            text = piece
        elif text[-1] in _LINE_END_HYPHENS and piece[:1].islower():
            text = text[:-1] + piece
        else:
            text = text + " " + piece
    return text


def printed_lines(lines: Sequence[str], text: str) -> list[str] | None:
    """The reader's printed lines when they agree with its text, else None."""
    kept = [line.rstrip() for line in lines if line.strip()]
    return kept if printed_lines_agree(kept, text) else None


def keep_agreeing_lines(document: "LayoutDocument") -> "LayoutDocument":
    """The document with each block's printed lines kept only where they
    still add up to its text.

    A reading stored before a block's text was rewritten whole may carry
    lines that no longer make that text; read back, they are dropped, so
    ``printed_lines(block.lines, block.text)`` holds for every block that
    carries lines and the finished page is never set from a telling the
    person corrected away.
    """
    changed = False
    blocks = []
    for block in document.blocks:
        kept = printed_lines(block.lines, block.text) if block.lines else None
        if kept != block.lines:
            changed = True
            blocks.append(block.model_copy(update={"lines": kept}))
        else:
            blocks.append(block)
    return document.model_copy(update={"blocks": blocks}) if changed else document


def extraction_to_document(
    extraction: ManuscriptPageExtraction,
    *,
    page_id: str,
    source_sha256: str,
    provider: str = "openai",
    model: str = "unknown",
    created_at: str | None = None,
    prompt_version: str | None = None,
) -> LayoutDocument:
    """Convert an API response to stable, locally editable blocks.

    ``prompt_version`` names the reader instructions that produced the
    extraction, so the stored reading can later be told from one made
    under older instructions.
    """

    section_values: dict[str, list[Any]] = {
        "page_header": extraction.page_header,
        "body_paragraphs": extraction.body_paragraphs,
        "special_passages": extraction.special_passages,
        "footnotes": extraction.footnotes,
    }
    ordered_references = list(extraction.reading_order)
    referenced = {
        (reference.section, reference.index) for reference in ordered_references
    }
    for section, values in section_values.items():
        for index in range(len(values)):
            if (section, index) not in referenced:
                ordered_references.append(
                    BlockReference(section=section, index=index)
                )

    blocks: list[LayoutBlock] = []
    reference_ids: dict[tuple[str, int], str] = {}
    counters: dict[BlockKind, int] = {
        "page_header": 0,
        "page_number": 0,
        "body_paragraph": 0,
        "special_passage": 0,
        "footnote": 0,
        "overlay_fragment": 0,
    }
    for order, reference in enumerate(ordered_references):
        item = section_values[reference.section][reference.index]
        kind = SECTION_TO_KIND[reference.section]
        counters[kind] += 1
        identifier = f"{kind.replace('_', '-')}-{counters[kind]:04d}"
        alignment: str | None = None
        printed: list[str] | None = None
        if isinstance(item, HeaderBlock):
            text = item.text
            label = None
            role = item.role
            style = item.alignment
            alignment = item.alignment
        elif isinstance(item, ParagraphBlock):
            text = item.text
            label = None
            role = None
            style = f"first-line-indent:{item.first_line_indent}"
            alignment = item.alignment
            printed = printed_lines(item.lines, text)
        elif isinstance(item, SpecialPassageBlock):
            text = "\n".join(item.lines)
            label = item.label
            role = item.passage_type
            style = None
            alignment = item.alignment
            printed = [line for line in item.lines if line.strip()] or None
        else:
            text = item.text
            label = item.marker
            role = None
            style = None
            printed = printed_lines(item.lines, text)
        blocks.append(
            LayoutBlock(
                id=identifier,
                kind=kind,
                order=order,
                text=text,
                label=label,
                role=role,
                style=style,
                alignment=alignment,
                bounding_box=item.bounding_box,
                emphasis=list(item.emphasis),
                lines=printed,
                needs_review=bool(item.uncertainties),
                reconstructed=False,
                accepted=True,
                note=_uncertainty_note(item.uncertainties),
            )
        )
        reference_ids[(reference.section, reference.index)] = identifier

    if extraction.page_number and extraction.page_number.strip():
        counters["page_number"] += 1
        blocks.append(
            LayoutBlock(
                id=f"page-number-{counters['page_number']:04d}",
                kind="page_number",
                order=len(blocks),
                text=extraction.page_number,
                role="printed_page_number",
                style=f"position:{extraction.page_number_position}",
                reconstructed=False,
                accepted=True,
            )
        )

    overlay_groups: dict[str, list[LayoutBlock]] = {}
    unplaced_overlays: list[LayoutBlock] = []
    for fragment in extraction.reconstructed_overlay_fragments:
        counters["overlay_fragment"] += 1
        target = (
            f"{fragment.target.section} {fragment.target.index + 1}"
            if fragment.target
            else "unplaced"
        )
        proposed = fragment.suggested_reconstruction or fragment.observed_fragment
        note_parts = [
            f"Evidence: {fragment.evidence_basis.replace('_', ' ')}",
            f"Suggested location: {target}",
        ]
        uncertainty = _uncertainty_note(fragment.uncertainties)
        if uncertainty:
            note_parts.append(uncertainty)
        overlay_block = LayoutBlock(
            id=f"overlay-fragment-{counters['overlay_fragment']:04d}",
            kind="overlay_fragment",
            order=len(blocks) + counters["overlay_fragment"],
            text=proposed,
            label="Reconstructed fragment",
            role="repair_suggestion",
            style=None,
            bounding_box=(
                fragment.source_boxes[0] if fragment.source_boxes else None
            ),
            needs_review=True,
            reconstructed=True,
            accepted=False,
            note=" · ".join(note_parts),
        )
        target_id = (
            reference_ids.get(
                (fragment.target.section, fragment.target.index)
            )
            if fragment.target
            else None
        )
        if target_id:
            overlay_groups.setdefault(target_id, []).append(overlay_block)
        else:
            unplaced_overlays.append(overlay_block)

    arranged_blocks: list[LayoutBlock] = []
    for block in blocks:
        arranged_blocks.append(block)
        arranged_blocks.extend(overlay_groups.get(block.id, []))
    arranged_blocks.extend(unplaced_overlays)
    blocks = [
        block.model_copy(update={"order": order})
        for order, block in enumerate(arranged_blocks)
    ]

    return LayoutDocument(
        page_id=page_id,
        source_sha256=source_sha256,
        extraction_id=_extraction_fingerprint(
            extraction, source_sha256, provider, model
        ),
        source_extraction_id=None,
        provider=provider,
        model=model,
        created_at=created_at or _utc_now(),
        warnings=extraction.warnings,
        blocks=blocks,
        prompt_version=prompt_version,
    )


def layout_from_plain_text(
    *,
    page_id: str,
    source_sha256: str,
    text: str,
    provider: str = "local_tesseract",
    model: str = "tesseract",
    warning: str | None = None,
) -> LayoutDocument:
    """Create a conservative block layout from the existing local text."""

    normalized = _clean_unicode(text).strip()
    paragraphs = [
        part.strip()
        for part in re.split(r"\n[ \t]*\n+", normalized)
        if part.strip()
    ]
    if not paragraphs and normalized:
        paragraphs = [normalized]

    blocks: list[LayoutBlock] = []
    if paragraphs:
        first_lines = paragraphs[0].splitlines()
        first_line = first_lines[0].strip() if first_lines else ""
        letters = [character for character in first_line if character.isalpha()]
        looks_like_header = bool(
            first_line
            and len(first_line) <= 120
            and letters
            and all(character.isupper() for character in letters)
        )
        if looks_like_header:
            blocks.append(
                LayoutBlock(
                    id="page-header-0001",
                    kind="page_header",
                    order=0,
                    text=first_line,
                    role="section",
                )
            )
            remainder = "\n".join(first_lines[1:]).strip()
            paragraphs = ([remainder] if remainder else []) + paragraphs[1:]

    for index, paragraph in enumerate(paragraphs, start=1):
        blocks.append(
            LayoutBlock(
                id=f"body-paragraph-{index:04d}",
                kind="body_paragraph",
                order=len(blocks),
                text=paragraph,
                style="first-line-indent:unknown",
            )
        )

    warnings = [warning] if warning else []
    fingerprint_payload = {
        "page_id": page_id,
        "source_sha256": source_sha256,
        "provider": provider,
        "model": model,
        "blocks": [block.model_dump(mode="json") for block in blocks],
    }
    extraction_id = hashlib.sha256(
        json.dumps(
            fingerprint_payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return LayoutDocument(
        page_id=page_id,
        source_sha256=source_sha256,
        extraction_id=extraction_id,
        source_extraction_id=None,
        provider=provider,
        model=model,
        created_at=_utc_now(),
        warnings=warnings,
        blocks=blocks,
    )


def block_display_text(block: LayoutBlock) -> str:
    if block.kind == "footnote" and block.label:
        return f"{block.label} {block.text}".strip()
    if block.kind == "special_passage" and block.label:
        return f"{block.label} {block.text}".strip()
    return block.text


@dataclass(frozen=True)
class TextRun:
    """A stretch of a block's text with one setting: plain, italic, bold."""

    text: str
    bold: bool = False
    italic: bool = False


def _span_pattern(fragment: str) -> "re.Pattern[str] | None":
    words = fragment.split()
    if not words:
        return None
    return re.compile(r"\s+".join(re.escape(word) for word in words))


def emphasised_runs(
    text: str, emphasis: Iterable[EmphasisSpan]
) -> list[TextRun]:
    """Split ``text`` into runs according to its emphasis spans.

    Spans are matched in order, each searched for after the previous
    match, tolerant of the whitespace differences a line wrap introduces. A
    span that cannot be found is skipped: the words are always kept, only
    the styling is lost. Plain text with no spans is one plain run.
    """
    runs: list[TextRun] = []
    cursor = 0
    for span in emphasis:
        pattern = _span_pattern(span.text)
        if pattern is None:
            continue
        match = pattern.search(text, cursor)
        if match is None:
            # Out of order, or the text was edited: try once from the top.
            match = pattern.search(text)
            if match is None or match.start() < cursor:
                continue
        if match.start() > cursor:
            runs.append(TextRun(text[cursor : match.start()]))
        runs.append(
            TextRun(
                match.group(),
                bold=span.style in ("bold", "bold_italic"),
                italic=span.style in ("italic", "bold_italic"),
            )
        )
        cursor = match.end()
    if cursor < len(text):
        runs.append(TextRun(text[cursor:]))
    return runs or [TextRun(text)]


def layout_to_plain_text(
    document: LayoutDocument,
    *,
    include_unaccepted: bool = False,
) -> str:
    values = []
    for block in sorted(document.blocks, key=lambda item: (item.order, item.id)):
        if block.reconstructed and not block.accepted and not include_unaccepted:
            continue
        value = block_display_text(block).strip()
        if value:
            values.append(value)
    return "\n\n".join(values)


def document_fingerprint(document: LayoutDocument) -> str:
    payload = {
        "page_id": document.page_id,
        "source_sha256": document.source_sha256,
        "blocks": [
            block.model_dump(mode="json")
            for block in sorted(
                document.blocks, key=lambda item: (item.order, item.id)
            )
        ],
    }
    return hashlib.sha256(
        json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def attach_readable_suggestions(
    document: LayoutDocument,
    suggestions: Iterable[ReadableSuggestion],
) -> LayoutDocument:
    """Attach review-only proposals without changing canonical block text."""

    payload = document.model_dump(mode="json")
    payload["suggestions"] = [
        suggestion.model_dump(mode="json") for suggestion in suggestions
    ]
    return LayoutDocument.model_validate(payload)


def apply_document_edits(
    document: LayoutDocument,
    values: Mapping[str, str],
    accepted: Mapping[str, bool] | None = None,
    labels: Mapping[str, str] | None = None,
) -> LayoutDocument:
    accepted_values = accepted or {}
    label_values = labels or {}
    blocks = []
    for block in document.blocks:
        updates: dict[str, Any] = {}
        if block.id in values:
            updates["text"] = _clean_unicode(values[block.id])
        if block.id in label_values:
            label = _clean_unicode(label_values[block.id]).strip()
            updates["label"] = label or None
        if block.reconstructed and block.id in accepted_values:
            updates["accepted"] = bool(accepted_values[block.id])
        blocks.append(block.model_copy(update=updates))
    return document.model_copy(
        update={
            "source_extraction_id": (
                document.source_extraction_id or document.extraction_id
            ),
            "provider": "human_review",
            "created_at": _utc_now(),
            "blocks": blocks,
        }
    )


def grouped_blocks(
    document: LayoutDocument,
) -> dict[BlockKind, list[LayoutBlock]]:
    result: dict[BlockKind, list[LayoutBlock]] = {
        "page_header": [],
        "page_number": [],
        "body_paragraph": [],
        "special_passage": [],
        "footnote": [],
        "overlay_fragment": [],
    }
    for block in sorted(document.blocks, key=lambda item: (item.order, item.id)):
        result[block.kind].append(block)
    return result


def _cer_text(value: str, collapse_whitespace: bool) -> str:
    normalized = unicodedata.normalize("NFC", value)
    if collapse_whitespace:
        normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized


def character_error_rate(
    reference: str,
    hypothesis: str,
    *,
    collapse_whitespace: bool = True,
) -> float:
    """Levenshtein distance divided by the human reference length."""

    expected = _cer_text(reference, collapse_whitespace)
    observed = _cer_text(hypothesis, collapse_whitespace)
    if not expected:
        return 0.0 if not observed else float(len(observed))

    previous = list(range(len(observed) + 1))
    for row, expected_character in enumerate(expected, start=1):
        current = [row]
        for column, observed_character in enumerate(observed, start=1):
            substitution = previous[column - 1] + (
                expected_character != observed_character
            )
            insertion = current[column - 1] + 1
            deletion = previous[column] + 1
            current.append(min(substitution, insertion, deletion))
        previous = current
    return previous[-1] / len(expected)
