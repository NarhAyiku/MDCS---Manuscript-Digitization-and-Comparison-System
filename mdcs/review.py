from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Mapping, Sequence


SIGNIFICANT_PATTERN = re.compile(
    r"\w+(?:['’\-]\w+)*|[^\w\s]",
    re.UNICODE,
)


@dataclass(frozen=True)
class ReviewSegment:
    id: str
    kind: str
    reference_text: str
    manuscript_text: str

    @property
    def needs_decision(self) -> bool:
        return self.kind != "same"


def text_fingerprint(*texts: str) -> str:
    digest = hashlib.sha256()
    for text in texts:
        digest.update(unicodedata.normalize("NFC", text).encode("utf-8"))
        digest.update(b"\x00")
    return digest.hexdigest()


def _split_units(text: str) -> list[tuple[str, str]]:
    text = unicodedata.normalize("NFC", text)
    if not text:
        return []
    matches = list(SIGNIFICANT_PATTERN.finditer(text))
    if not matches:
        return [(text, "")]
    units: list[tuple[str, str]] = []
    for index, match in enumerate(matches):
        start = 0 if index == 0 else match.start()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        raw = text[start:end]
        normalized = match.group()
        units.append((raw, normalized))
    return units


def build_review_segments(
    reference_text: str,
    manuscript_text: str,
) -> list[ReviewSegment]:
    """Align sentence/line-sized units for human accept-or-keep decisions."""
    reference_units = _split_units(reference_text)
    manuscript_units = _split_units(manuscript_text)
    matcher = SequenceMatcher(
        None,
        [unit[1] for unit in reference_units],
        [unit[1] for unit in manuscript_units],
        autojunk=max(len(reference_units), len(manuscript_units)) > 50_000,
    )

    segments: list[ReviewSegment] = []
    for index, (tag, ref_start, ref_end, man_start, man_end) in enumerate(
        matcher.get_opcodes()
    ):
        reference_slice = "".join(
            unit[0] for unit in reference_units[ref_start:ref_end]
        )
        manuscript_slice = "".join(
            unit[0] for unit in manuscript_units[man_start:man_end]
        )
        kind = {
            "equal": "same",
            "replace": "different",
            "delete": "book_only",
            "insert": "manuscript_only",
        }[tag]
        segment_id = text_fingerprint(
            str(index),
            kind,
            reference_slice,
            manuscript_slice,
        )[:16]
        segments.append(
            ReviewSegment(
                id=segment_id,
                kind=kind,
                reference_text=reference_slice,
                manuscript_text=manuscript_slice,
            )
        )
    return segments


def pending_segment_ids(
    segments: Sequence[ReviewSegment],
    decisions: Mapping[str, str],
) -> list[str]:
    return [
        segment.id
        for segment in segments
        if segment.needs_decision
        and decisions.get(segment.id) not in {"reference", "manuscript"}
    ]


def apply_review_decisions(
    segments: Sequence[ReviewSegment],
    decisions: Mapping[str, str],
    *,
    require_all: bool = True,
) -> str:
    pieces: list[str] = []
    pending = pending_segment_ids(segments, decisions)
    if require_all and pending:
        raise ValueError(f"{len(pending)} comparison decision(s) are unfinished.")

    for segment in segments:
        if not segment.needs_decision:
            pieces.append(segment.manuscript_text)
            continue
        choice = decisions.get(segment.id, "manuscript")
        pieces.append(
            segment.reference_text
            if choice == "reference"
            else segment.manuscript_text
        )
    return "".join(pieces)
