"""The gate a page reading passes before it is saved, and the second reader.

A vision model reads a page into a :class:`~mdcs.layout.LayoutDocument`.
Until now any well-formed response was saved; this module asks whether the
reading is plausibly *the page*. The checks come from what the document
readers that are measured in public do — olmOCR, Berrutti, OpenOCR — and
are recorded in ``docs/PAGE_READING_RESEARCH.md`` §7, items 1 to 3:

1. **The acceptance gate** (:func:`assess_reading`). A reading that the
   provider cut short, that repeats itself, or that is empty while the
   photograph plainly carries lines of text is *rejected*: that raises
   :class:`ReadingRejected`, which ``mdcs.vlm`` turns into a provider
   failure so the same service is tried once more at high reasoning
   effort and then the other services, exactly as for a dropped request.
   A reading that is merely short for the ink on the page, or whose
   paragraphs' printed lines mostly fail to add up to their text, is
   *kept*, with a warning on the page in plain words and ``needs_review``
   on the blocks concerned.
2. **The second reader** (:func:`second_reading_disagreement`,
   :func:`annotate_second_reading`). Two independent readings of the same
   page agree to within a fraction of a per cent on a good page and
   disagree by several per cent on a bad one, so their character error
   rate against each other is the review signal: above a threshold the
   page is marked for a person. The second reading is never saved as the
   page's text; only the rate and the model are kept.

The photograph is measured with ``mdcs.fidelity.measure_image`` — the
same ink projection the finished page is judged by — so "the page carries
text" is a measurement, not a guess. Nothing here calls a provider; that
stays in ``mdcs.vlm`` and ``mdcs.reading``.
"""

from __future__ import annotations

import difflib
import os
import re
from dataclasses import dataclass
from typing import Any, Literal, Sequence

from mdcs.layout import (
    LayoutBlock,
    LayoutDocument,
    character_error_rate,
    printed_lines_agree,
)

Severity = Literal["hard", "soft"]

#: How many characters one printed line of a book page carries, by and
#: large: a set line of ordinary prose runs to 40–55 characters including
#: spaces, and the pages read so far sit in that band. The expectation for
#: a page is this times the lines the photograph's ink projection counts;
#: it is a yardstick for "far too little text", not a measure of accuracy.
CHARACTERS_PER_LINE = 45

#: A reading with fewer characters than this fraction of the expectation is
#: short for the ink on the page.
SHORT_FRACTION = 0.40

#: An empty reading of a photograph with at least this many measured lines
#: is a failed reading, not a blank page.
EMPTY_LINE_FLOOR = 3

#: A line or sentence at least this long, seen this many times in a row,
#: is a reader that has started to loop.
REPEAT_MIN_CHARACTERS = 20
REPEAT_MIN_COUNT = 3

#: When more than this share of a page's body paragraphs reported printed
#: lines that do not add up to their text, the page is marked for review.
LINES_DISAGREE_SHARE = 0.5

#: Two readings of a page that differ by more than this character error
#: rate send the page to a person. The probe measured 0.00–0.3 % between
#: readings of good pages and 4–10 % on bad ones; 2 % sits between.
SECOND_READER_DEFAULT_THRESHOLD = 0.02

#: Beyond this many cells the exact edit distance is replaced by an
#: estimate, so a runaway reading cannot hold up the batch.
_EXACT_CER_CELL_LIMIT = 16_000_000

_TEXT_KINDS = frozenset(
    {"page_header", "body_paragraph", "special_passage", "footnote", "page_number"}
)
_SENTENCE_END = re.compile(r"(?<=[.!?;:])\s+")


@dataclass(frozen=True)
class GateFinding:
    """One thing the gate found: what, how serious, and which blocks."""

    name: str
    severity: Severity
    message: str
    block_ids: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "severity": self.severity,
            "message": self.message,
            "block_ids": list(self.block_ids),
        }


@dataclass(frozen=True)
class GateVerdict:
    """The gate's answer for one reading that was not rejected.

    ``document`` carries the soft findings as warnings and review marks;
    ``findings`` lists them; ``line_count`` is what the photograph's ink
    measured (None when no image was given or it could not be measured).
    """

    document: LayoutDocument
    findings: tuple[GateFinding, ...] = ()
    line_count: int | None = None
    character_count: int = 0

    @property
    def soft(self) -> tuple[GateFinding, ...]:
        return tuple(item for item in self.findings if item.severity == "soft")

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe, with no manuscript text: for the reading's metadata."""
        return {
            "findings": [item.to_dict() for item in self.findings],
            "measured_line_count": self.line_count,
            "character_count": self.character_count,
        }


class ReadingRejected(RuntimeError):
    """The gate found a hard failure: the reading must not be saved."""

    def __init__(self, findings: Sequence[GateFinding]) -> None:
        self.findings = tuple(findings)
        hard = [item for item in self.findings if item.severity == "hard"]
        super().__init__(
            " ".join(item.message for item in hard) or "The reading was rejected."
        )


# --- configuration ----------------------------------------------------------


def reading_gate_enabled() -> bool:
    """``MDCS_READING_GATE`` is on unless set to ``off`` (or ``0``/``no``)."""
    value = (os.environ.get("MDCS_READING_GATE") or "").strip().lower()
    return value not in {"off", "0", "no", "false"}


def second_reader_enabled() -> bool:
    """``MDCS_SECOND_READER=1`` reads every page twice."""
    value = (os.environ.get("MDCS_SECOND_READER") or "").strip().lower()
    return value in {"1", "on", "yes", "true"}


def second_reader_threshold() -> float:
    """``MDCS_SECOND_READER_THRESHOLD`` as a rate; the default is 0.02."""
    raw = (os.environ.get("MDCS_SECOND_READER_THRESHOLD") or "").strip()
    try:
        value = float(raw) if raw else SECOND_READER_DEFAULT_THRESHOLD
    except ValueError:
        return SECOND_READER_DEFAULT_THRESHOLD
    return value if value >= 0 else SECOND_READER_DEFAULT_THRESHOLD


# --- the checks -------------------------------------------------------------


def _collapsed(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _text_blocks(document: LayoutDocument) -> list[LayoutBlock]:
    """The blocks that are the page's own text, in reading order."""
    return [
        block
        for block in sorted(document.blocks, key=lambda item: (item.order, item.id))
        if block.kind in _TEXT_KINDS and not block.reconstructed
    ]


def _repeated_run(units: Sequence[str]) -> str | None:
    """The first unit long enough that recurs enough times in a row."""
    run = 1
    for previous, current in zip(units, units[1:]):
        run = run + 1 if current and current == previous else 1
        if run >= REPEAT_MIN_COUNT and len(current) >= REPEAT_MIN_CHARACTERS:
            return current
    return None


def _is_whole_repetition(text: str) -> bool:
    """True when the text is one piece repeated three or more times over.

    The piece must carry a letter or digit: a row of asterisks or dashes is
    an ornament a printer set on purpose, not a reader looping.
    """
    if len(text) < REPEAT_MIN_CHARACTERS:
        return False
    # "abc abc abc" is periodic only once a separator is appended, so both
    # spellings are tried.
    for candidate in (text, text + " "):
        period = (candidate + candidate).find(candidate, 1)
        if 0 < period < len(candidate):
            unit = candidate[:period]
            if len(candidate) // period >= REPEAT_MIN_COUNT and any(
                character.isalnum() for character in unit
            ):
                return True
    return False


def _repetition_findings(blocks: Sequence[LayoutBlock]) -> list[GateFinding]:
    """A hard finding when the reading loops, naming the blocks that do."""
    looping: list[str] = []
    page_lines: list[tuple[str, str]] = []
    for block in blocks:
        text = _collapsed(block.text)
        lines = [
            _collapsed(line)
            for line in (block.lines or (block.text or "").split("\n"))
        ]
        lines = [line for line in lines if line]
        page_lines.extend((block.id, line) for line in lines)
        sentences = [
            _collapsed(part) for part in _SENTENCE_END.split(block.text or "")
        ]
        if (
            _repeated_run(lines)
            or _repeated_run([part for part in sentences if part])
            or _is_whole_repetition(text)
        ):
            looping.append(block.id)
    if not looping:
        # A loop can also run across blocks: the same line, or the same
        # whole paragraph, given three times over as separate blocks.
        unit = _repeated_run([line for _, line in page_lines])
        if unit is not None:
            looping = sorted({block_id for block_id, line in page_lines if line == unit})
        else:
            unit = _repeated_run([_collapsed(block.text) for block in blocks])
            if unit is None:
                return []
            looping = [block.id for block in blocks if _collapsed(block.text) == unit]
    return [
        GateFinding(
            name="repetition",
            severity="hard",
            message=(
                "The reading repeats the same line or sentence three or more "
                "times in a row, which is a reader that lost its place, not "
                "the page."
            ),
            block_ids=tuple(looping),
        )
    ]


def measured_line_count(image: Any) -> int | None:
    """How many lines of text the photograph's ink shows, or None.

    ``image`` is the PNG bytes the reader saw or a PIL image. A photograph
    that cannot be measured yields None and the ink checks are skipped:
    measurement is a yardstick for the gate, never a failure of its own.
    """
    if image is None:
        return None
    try:
        from mdcs.fidelity import measure_bytes, measure_image

        if isinstance(image, (bytes, bytearray)):
            return measure_bytes(bytes(image)).line_count
        return measure_image(image).line_count
    except Exception:  # noqa: BLE001 - the measurement is an aid, not a gate
        return None


def _disagreeing_paragraphs(
    document: LayoutDocument, extraction: Any
) -> tuple[list[str], int]:
    """Body paragraphs whose printed lines did not add up, and how many there are.

    With the reader's own ``extraction`` the answer is exact: a paragraph
    whose reported ``lines`` fail :func:`printed_lines_agree` against its
    text. From the document alone — where disagreeing lines were already
    dropped by ``extraction_to_document`` — a body paragraph with no
    printed lines is counted, because the current prompt asks for them
    on every paragraph.
    """
    body = [block for block in document.blocks if block.kind == "body_paragraph"]
    paragraphs = getattr(extraction, "body_paragraphs", None)
    if paragraphs is not None:
        disagreeing_texts: list[str] = []
        for item in paragraphs:
            lines = list(getattr(item, "lines", None) or [])
            text = getattr(item, "text", "")
            if lines and not printed_lines_agree(lines, text):
                disagreeing_texts.append(text)
        affected = [
            block.id for block in body if block.text in disagreeing_texts
        ]
        return affected, len(body)
    return [block.id for block in body if block.lines is None], len(body)


def assess_reading(
    document: LayoutDocument,
    *,
    incomplete: bool,
    image: Any = None,
    extraction: Any = None,
) -> GateVerdict:
    """Judge one reading of a page.

    ``incomplete`` is what the provider said: an OpenAI response whose
    status is not ``completed``, a Claude reply stopped at ``max_tokens``,
    a Gemini candidate that did not finish with ``STOP``. ``image`` is the
    prepared photograph (PNG bytes or a PIL image) the reader saw, for the
    ink checks; ``extraction`` is the reader's raw structured reply, which
    makes the printed-lines check exact.

    Raises :class:`ReadingRejected` on a hard finding. Otherwise returns a
    :class:`GateVerdict` whose document carries the soft findings.
    """
    findings: list[GateFinding] = []
    if incomplete:
        findings.append(
            GateFinding(
                name="truncated",
                severity="hard",
                message="The reader stopped before the end of the page.",
            )
        )

    blocks = _text_blocks(document)
    findings.extend(_repetition_findings(blocks))

    character_count = sum(len(_collapsed(block.text)) for block in blocks)
    line_count = measured_line_count(image)
    if line_count is not None:
        expected = CHARACTERS_PER_LINE * line_count
        if character_count == 0 and line_count >= EMPTY_LINE_FLOOR:
            findings.append(
                GateFinding(
                    name="empty_on_ink",
                    severity="hard",
                    message=(
                        "The reading is empty, but the photograph shows about "
                        f"{line_count} lines of text."
                    ),
                )
            )
        elif line_count > 0 and character_count < SHORT_FRACTION * expected:
            findings.append(
                GateFinding(
                    name="short_for_ink",
                    severity="soft",
                    message=(
                        "The reading looks short for the page: the photograph "
                        f"shows about {line_count} lines of text, and the "
                        f"reading has {character_count} characters, under "
                        f"{int(SHORT_FRACTION * 100)}% of what that many lines "
                        "usually carry. Check it against the photograph."
                    ),
                    block_ids=tuple(block.id for block in blocks),
                )
            )

    affected, body_count = _disagreeing_paragraphs(document, extraction)
    if body_count and len(affected) > LINES_DISAGREE_SHARE * body_count:
        findings.append(
            GateFinding(
                name="lines_disagree",
                severity="soft",
                message=(
                    f"In {len(affected)} of {body_count} paragraphs the printed "
                    "lines the reader reported do not add up to the paragraph's "
                    "text. Those paragraphs are marked for review."
                ),
                block_ids=tuple(affected),
            )
        )

    if any(item.severity == "hard" for item in findings):
        raise ReadingRejected(findings)

    return GateVerdict(
        document=_with_soft_findings(document, findings),
        findings=tuple(findings),
        line_count=line_count,
        character_count=character_count,
    )


def _with_soft_findings(
    document: LayoutDocument, findings: Sequence[GateFinding]
) -> LayoutDocument:
    """The document with each finding as a warning and its blocks marked."""
    if not findings:
        return document
    flagged = {block_id for item in findings for block_id in item.block_ids}
    blocks = [
        block.model_copy(update={"needs_review": True})
        if block.id in flagged and not block.needs_review
        else block
        for block in document.blocks
    ]
    warnings = list(document.warnings) + [
        item.message for item in findings if item.message not in document.warnings
    ]
    return document.model_copy(update={"warnings": warnings, "blocks": blocks})


# --- the second reader ------------------------------------------------------


def second_reading_disagreement(primary_text: str, secondary_text: str) -> float:
    """How far two readings of one page differ: character error rate, 0–1.

    The texts are compared with whitespace collapsed, the primary reading
    as the reference. Above a size the exact edit distance would take
    seconds per page, so a difflib estimate stands in; it is close for the
    small differences that matter here.
    """
    reference = _collapsed(primary_text)
    hypothesis = _collapsed(secondary_text)
    if not reference and not hypothesis:
        return 0.0
    if not reference or not hypothesis:
        return 1.0
    if len(reference) * len(hypothesis) <= _EXACT_CER_CELL_LIMIT:
        rate = character_error_rate(reference, hypothesis)
    else:
        matcher = difflib.SequenceMatcher(None, reference, hypothesis, autojunk=False)
        rate = 1.0 - matcher.ratio()
    return round(min(max(rate, 0.0), 1.0), 4)


def second_reading_warning(rate: float) -> str:
    return (
        f"Two readings of this page differ by {rate * 100:.1f}% — check it "
        "against the photograph."
    )


def annotate_second_reading(
    document: LayoutDocument, *, rate: float, threshold: float
) -> tuple[LayoutDocument, bool]:
    """Mark the page when the two readings disagree beyond ``threshold``.

    Returns the document and whether it was flagged. Above the threshold
    the warning is added and every body paragraph is marked for review;
    the document's text is never changed.
    """
    if rate <= threshold:
        return document, False
    warning = second_reading_warning(rate)
    blocks = [
        block.model_copy(update={"needs_review": True})
        if block.kind == "body_paragraph" and not block.needs_review
        else block
        for block in document.blocks
    ]
    warnings = list(document.warnings)
    if warning not in warnings:
        warnings.append(warning)
    return document.model_copy(update={"warnings": warnings, "blocks": blocks}), True


__all__ = [
    "CHARACTERS_PER_LINE",
    "SHORT_FRACTION",
    "EMPTY_LINE_FLOOR",
    "REPEAT_MIN_CHARACTERS",
    "REPEAT_MIN_COUNT",
    "LINES_DISAGREE_SHARE",
    "SECOND_READER_DEFAULT_THRESHOLD",
    "GateFinding",
    "GateVerdict",
    "ReadingRejected",
    "reading_gate_enabled",
    "second_reader_enabled",
    "second_reader_threshold",
    "measured_line_count",
    "assess_reading",
    "second_reading_disagreement",
    "second_reading_warning",
    "annotate_second_reading",
]
