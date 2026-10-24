"""Ground-truth evaluation for manuscript transcription and layout.

This module answers one question the rest of MDCS cannot: how close is a
machine reading to a human-verified diplomatic transcription of the same
photograph?

Three rules shape the design.

1. Ground truth is human work. It is never derived from a machine reading,
   and the model refuses provider names in the transcriber field.
2. Ground truth is bound to one photograph by SHA-256. If the source image
   changes, the stored transcription is reported as stale rather than scored.
3. A metric that cannot be measured honestly is reported as ``None``. Local
   Tesseract does not detect block kinds, so it receives no block score
   instead of a fabricated one.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from typing import Annotated, Any, Literal, Mapping, Sequence

from pydantic import Field, model_validator

from .layout import (
    BlockKind,
    LayoutDocument,
    StrictModel,
    block_display_text,
    character_error_rate,
    layout_to_plain_text,
)


REPORT_VERSION = 1

#: Traits the evaluation set must cover before it can be called
#: representative. Taken from the build milestone.
REQUIRED_PAGE_TRAITS: tuple[str, ...] = (
    "clean",
    "faded",
    "skewed",
    "damaged",
    "footnoted",
    "special_layout",
)

PageTrait = Literal[
    "clean",
    "faded",
    "skewed",
    "damaged",
    "footnoted",
    "special_layout",
]

CaptureDecision = Literal["complete", "cropped", "unreadable_region"]

LOCAL_SYSTEM = "local_tesseract"

#: Names that must never appear as a human transcriber. Ground truth
#: produced by one of these is not ground truth.
_MACHINE_NAMES = {
    "openai",
    "openrouter",
    "gpt",
    "gpt-5",
    "gpt-5.6-sol",
    "gemini",
    "google",
    "anthropic",
    "claude",
    "inhouse",
    "dots.mocr",
    "tesseract",
    "local_tesseract",
    "ocr",
    "mdcs",
    "ai",
    "model",
    "machine",
}

_WORD_PATTERN = re.compile(r"\S+", re.UNICODE)


class ExpectedBlock(StrictModel):
    """One block a correct reading of the page must produce, in order."""

    kind: BlockKind
    text: str
    label: str | None = None


class GroundTruthPage(StrictModel):
    """A human-verified diplomatic transcription of one photograph."""

    schema_version: Literal[1] = 1
    page_id: Annotated[str, Field(min_length=1)]
    source_sha256: Annotated[str, Field(min_length=64, max_length=64)]
    transcriber: Annotated[str, Field(min_length=2)]
    verified_at: Annotated[str, Field(min_length=4)]
    capture_decision: CaptureDecision
    page_traits: list[PageTrait] = Field(default_factory=list)
    diplomatic_text: Annotated[str, Field(min_length=1)]
    expected_blocks: list[ExpectedBlock] = Field(default_factory=list)
    notes: str | None = None

    @model_validator(mode="after")
    def transcriber_must_be_human(self) -> "GroundTruthPage":
        name = self.transcriber.strip().lower()
        if not name:
            raise ValueError("A ground-truth page needs a human transcriber.")
        tokens = set(re.split(r"[\s_\-/.,:;()]+", name)) | {name}
        if tokens & _MACHINE_NAMES:
            raise ValueError(
                "Ground truth must be attributed to the person who verified "
                "it against the photograph, not to a model or OCR engine."
            )
        return self

    @property
    def capture_complete(self) -> bool:
        return self.capture_decision == "complete"


def _words(text: str) -> list[str]:
    return _WORD_PATTERN.findall(unicodedata.normalize("NFC", text))


def _levenshtein(expected: Sequence[Any], observed: Sequence[Any]) -> int:
    previous = list(range(len(observed) + 1))
    for row, expected_item in enumerate(expected, start=1):
        current = [row]
        for column, observed_item in enumerate(observed, start=1):
            current.append(
                min(
                    previous[column - 1] + (expected_item != observed_item),
                    current[column - 1] + 1,
                    previous[column] + 1,
                )
            )
        previous = current
    return previous[-1]


def word_error_rate(reference: str, hypothesis: str) -> float:
    """Word-level Levenshtein distance divided by the reference word count.

    Words are whitespace-separated and compared exactly. Case, punctuation,
    and Ghanaian/phonetic characters stay significant, matching the rest of
    MDCS.
    """

    expected = _words(reference)
    observed = _words(hypothesis)
    if not expected:
        return 0.0 if not observed else float(len(observed))
    return _levenshtein(expected, observed) / len(expected)


@dataclass(frozen=True)
class BlockScore:
    """Reading-order-aware agreement between expected and observed blocks."""

    expected_count: int
    observed_count: int
    matched_count: int
    precision: float
    recall: float
    f1: float


def block_detection_score(
    expected_kinds: Sequence[str],
    observed_kinds: Sequence[str],
) -> BlockScore:
    """Align two block-kind sequences and score detection and order together.

    A sequence alignment is used rather than a multiset count so that a
    reading which finds the right blocks in the wrong order is penalised.
    """

    matcher = SequenceMatcher(None, list(expected_kinds), list(observed_kinds))
    matched = sum(block.size for block in matcher.get_matching_blocks())
    precision = matched / len(observed_kinds) if observed_kinds else 0.0
    recall = matched / len(expected_kinds) if expected_kinds else 0.0
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision + recall
        else 0.0
    )
    return BlockScore(
        expected_count=len(expected_kinds),
        observed_count=len(observed_kinds),
        matched_count=matched,
        precision=precision,
        recall=recall,
        f1=f1,
    )


@dataclass(frozen=True)
class SystemReading:
    """One system's canonical reading of a page, ready for scoring."""

    system: str
    text: str
    block_kinds: tuple[str, ...] | None
    model: str | None = None
    prompt_version: str | None = None
    total_tokens: int | None = None
    latency_seconds: float | None = None


def expected_block_text(block: ExpectedBlock) -> str:
    if block.kind in {"footnote", "special_passage"} and block.label:
        return f"{block.label} {block.text}".strip()
    return block.text


def ground_truth_block_kinds(page: GroundTruthPage) -> tuple[str, ...] | None:
    if not page.expected_blocks:
        return None
    return tuple(block.kind for block in page.expected_blocks)


def document_reading(
    document: LayoutDocument,
    *,
    system: str,
    metadata: Mapping[str, Any] | None = None,
) -> SystemReading:
    """Build a scorable reading from a structured layout document.

    Unaccepted reconstructed blocks are excluded, exactly as they are in
    exports and the clean facsimile, so the score reflects what MDCS would
    actually publish.
    """

    metadata = dict(metadata or {})
    blocks = [
        block
        for block in sorted(
            document.blocks, key=lambda item: (item.order, item.id)
        )
        if not (block.reconstructed and not block.accepted)
        and block_display_text(block).strip()
    ]
    usage = metadata.get("usage")
    total_tokens = (
        usage.get("total_tokens") if isinstance(usage, Mapping) else None
    )
    latency = metadata.get("latency_seconds")
    return SystemReading(
        system=system,
        text=layout_to_plain_text(document),
        block_kinds=tuple(block.kind for block in blocks),
        model=document.model,
        prompt_version=metadata.get("prompt_version"),
        total_tokens=total_tokens if isinstance(total_tokens, int) else None,
        latency_seconds=(
            float(latency) if isinstance(latency, (int, float)) else None
        ),
    )


def local_reading(text: str) -> SystemReading:
    """Local Tesseract output.

    ``block_kinds`` is ``None`` because the local reader does not classify
    page structure. Scoring it against expected blocks would invent a
    capability it does not have.
    """

    return SystemReading(
        system=LOCAL_SYSTEM,
        text=text,
        block_kinds=None,
        model="tesseract",
    )


@dataclass(frozen=True)
class PageSystemEvaluation:
    """Scores for one system on one page."""

    page_id: str
    system: str
    model: str | None
    prompt_version: str | None
    capture_decision: str
    capture_complete: bool
    page_traits: tuple[str, ...]
    reference_characters: int
    reference_words: int
    cer: float
    wer: float
    block_precision: float | None
    block_recall: float | None
    block_f1: float | None
    expected_blocks: int | None
    observed_blocks: int | None
    total_tokens: int | None
    latency_seconds: float | None

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["page_traits"] = list(self.page_traits)
        return payload


def evaluate_reading(
    truth: GroundTruthPage,
    reading: SystemReading,
) -> PageSystemEvaluation:
    """Score one system's reading against a human transcription."""

    expected_kinds = ground_truth_block_kinds(truth)
    score = (
        block_detection_score(expected_kinds, reading.block_kinds)
        if expected_kinds is not None and reading.block_kinds is not None
        else None
    )
    return PageSystemEvaluation(
        page_id=truth.page_id,
        system=reading.system,
        model=reading.model,
        prompt_version=reading.prompt_version,
        capture_decision=truth.capture_decision,
        capture_complete=truth.capture_complete,
        page_traits=tuple(truth.page_traits),
        reference_characters=len(
            unicodedata.normalize("NFC", truth.diplomatic_text)
        ),
        reference_words=len(_words(truth.diplomatic_text)),
        cer=character_error_rate(truth.diplomatic_text, reading.text),
        wer=word_error_rate(truth.diplomatic_text, reading.text),
        block_precision=score.precision if score else None,
        block_recall=score.recall if score else None,
        block_f1=score.f1 if score else None,
        expected_blocks=score.expected_count if score else None,
        observed_blocks=score.observed_count if score else None,
        total_tokens=reading.total_tokens,
        latency_seconds=reading.latency_seconds,
    )


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _aggregate(rows: Sequence[PageSystemEvaluation]) -> dict[str, Any]:
    block_f1 = [row.block_f1 for row in rows if row.block_f1 is not None]
    tokens = [row.total_tokens for row in rows if row.total_tokens is not None]
    latencies = [
        row.latency_seconds for row in rows if row.latency_seconds is not None
    ]
    return {
        "pages": len(rows),
        "mean_cer": _mean([row.cer for row in rows]),
        "mean_wer": _mean([row.wer for row in rows]),
        "mean_block_f1": _mean(block_f1),
        "block_scored_pages": len(block_f1),
        "total_tokens": sum(tokens) if tokens else None,
        "mean_latency_seconds": _mean(latencies),
    }


def build_report(
    evaluations: Sequence[PageSystemEvaluation],
    *,
    stale_pages: Sequence[Mapping[str, Any]] = (),
    unevaluated_pages: Sequence[Mapping[str, Any]] = (),
    unread_pages: Sequence[Mapping[str, Any]] = (),
    target_page_count: int = 10,
) -> dict[str, Any]:
    """Assemble a deterministic comparison report.

    The same inputs always produce the same output: no timestamp, no
    randomness, no dictionary-order dependence. Callers that want a
    generation time add it outside the report body.
    """

    rows = sorted(evaluations, key=lambda row: (row.page_id, row.system))
    systems = sorted({row.system for row in rows})

    per_system: dict[str, Any] = {}
    for system in systems:
        system_rows = [row for row in rows if row.system == system]
        complete_rows = [row for row in system_rows if row.capture_complete]
        per_system[system] = {
            "all_pages": _aggregate(system_rows),
            # A cropped photograph caps achievable accuracy, so the
            # complete-capture subset is the only fair provider comparison.
            "complete_capture_only": _aggregate(complete_rows),
        }

    scored_pages = sorted({row.page_id for row in rows})
    # Representativeness is a property of the transcriptions collected, not
    # of which ones a machine happens to have read.
    covered_traits = sorted(
        {trait for row in rows for trait in row.page_traits}
        | {
            trait
            for entry in unread_pages
            for trait in entry.get("page_traits", ())
        }
    )
    missing_traits = [
        trait for trait in REQUIRED_PAGE_TRAITS if trait not in covered_traits
    ]
    complete_pages = sorted(
        {row.page_id for row in rows if row.capture_complete}
    )

    # A page can hold a human transcription and still be unscorable because
    # nothing has read it yet. Counting it as evaluated would overstate the
    # corpus; dropping it silently would hide finished transcription work.
    unread = [dict(entry) for entry in unread_pages]
    ground_truth_pages = len(scored_pages) + len(unread)

    return {
        "report_version": REPORT_VERSION,
        "coverage": {
            "target_page_count": target_page_count,
            "ground_truth_pages": ground_truth_pages,
            "evaluated_pages": len(scored_pages),
            "complete_capture_pages": len(complete_pages),
            "cropped_or_unreadable_pages": len(scored_pages)
            - len(complete_pages),
            "meets_target": ground_truth_pages >= target_page_count,
            "covered_traits": covered_traits,
            "missing_traits": missing_traits,
            "representative": not missing_traits
            and ground_truth_pages >= target_page_count,
            "pages_without_ground_truth": [
                dict(entry) for entry in unevaluated_pages
            ],
            "ground_truth_without_machine_reading": unread,
            "stale_ground_truth": [dict(entry) for entry in stale_pages],
        },
        "systems": per_system,
        "pages": [row.to_dict() for row in rows],
    }


def _format_rate(value: float | None) -> str:
    return "—" if value is None else f"{value:.4f}"


def _format_count(value: int | float | None) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.2f}"
    return f"{value:,}"


def format_report_markdown(report: Mapping[str, Any]) -> str:
    """Render a report as a readable Markdown document."""

    coverage = report["coverage"]
    lines = [
        "# MDCS transcription evaluation report",
        "",
        f"Report version: {report['report_version']}",
        "",
        "## Coverage",
        "",
        f"- Pages with human ground truth: "
        f"**{coverage['ground_truth_pages']}** "
        f"(target {coverage['target_page_count']})",
        f"- Pages actually scored: **{coverage['evaluated_pages']}**",
        f"- Complete captures: **{coverage['complete_capture_pages']}**; "
        f"cropped or unreadable: "
        f"**{coverage['cropped_or_unreadable_pages']}**",
        f"- Traits covered: "
        f"{', '.join(coverage['covered_traits']) or 'none'}",
        f"- Traits missing: "
        f"{', '.join(coverage['missing_traits']) or 'none'}",
        f"- Representative evaluation set: "
        f"**{'yes' if coverage['representative'] else 'no'}**",
    ]
    if coverage["ground_truth_without_machine_reading"]:
        lines.append(
            f"- Transcribed but never read by any system: "
            f"**{len(coverage['ground_truth_without_machine_reading'])}** "
            f"page(s)"
        )
    if coverage["stale_ground_truth"]:
        lines.append(
            f"- Stale ground truth (image changed): "
            f"**{len(coverage['stale_ground_truth'])}** page(s)"
        )
    if coverage["pages_without_ground_truth"]:
        lines.append(
            f"- Pages awaiting a human transcription: "
            f"**{len(coverage['pages_without_ground_truth'])}**"
        )

    lines += [
        "",
        "## System comparison",
        "",
        "Lower CER and WER are better; higher block F1 is better. Block "
        "scores are omitted for readers that do not detect page structure.",
        "",
        "| System | Scope | Pages | Mean CER | Mean WER | Mean block F1 | "
        "Total tokens | Mean latency (s) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for system in sorted(report["systems"]):
        scopes = report["systems"][system]
        for scope_key, scope_label in (
            ("all_pages", "all pages"),
            ("complete_capture_only", "complete captures"),
        ):
            scope = scopes[scope_key]
            lines.append(
                f"| {system} | {scope_label} | {scope['pages']} | "
                f"{_format_rate(scope['mean_cer'])} | "
                f"{_format_rate(scope['mean_wer'])} | "
                f"{_format_rate(scope['mean_block_f1'])} | "
                f"{_format_count(scope['total_tokens'])} | "
                f"{_format_count(scope['mean_latency_seconds'])} |"
            )

    lines += [
        "",
        "## Per-page results",
        "",
        "| Page | System | Capture | CER | WER | Block F1 | "
        "Expected blocks | Observed blocks |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in report["pages"]:
        lines.append(
            f"| {row['page_id']} | {row['system']} | "
            f"{row['capture_decision']} | {_format_rate(row['cer'])} | "
            f"{_format_rate(row['wer'])} | "
            f"{_format_rate(row['block_f1'])} | "
            f"{_format_count(row['expected_blocks'])} | "
            f"{_format_count(row['observed_blocks'])} |"
        )

    lines += [
        "",
        "## How to read this",
        "",
        "These numbers compare machine readings with human diplomatic "
        "transcriptions of the same photographs. They are not a claim that "
        "the manuscript is correctly digitized: a page can score well and "
        "still be wrong where the photograph is cropped, and a page marked "
        "`cropped` cannot reach zero error by any method.",
        "",
    ]
    return "\n".join(lines)
