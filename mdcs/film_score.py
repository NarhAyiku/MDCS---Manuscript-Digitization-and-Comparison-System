"""Score a page reading against a library's reference OCR, three ways.

A newspaper page defeats the plain character error rate: a reading that
has every word right but emits the seven columns in another order scores
as a near-total failure, and a CER cannot tell that from garbled type
(SCOUT_FILM_NEWSPAPER §4). Three order-free measures are used instead.

* **Bag of words** (OCR-D's definition): the reading's words and the
  reference's as multisets; precision, recall and F1 of their overlap.
* **Chunk alignment**, after ``chunk_eval.py`` of "Reading the Archive by
  Machine": each reference block is looked for anywhere in the reading
  and scored for characters within the span it is found in, so reading
  order costs nothing and recognition costs everything. ``coverage`` is
  the share of blocks found at all.
* **Block geometry**: each reference block's best IoU with the reading's
  boxes, and the count of *fatal column merges* — a reading block that
  covers a good part of two reference blocks standing in different
  columns, which is the one error a library treats as fatal
  (LIBRARY_PLAN §2B).

Only the standard library is used (``difflib``); ``rapidfuzz`` is not a
dependency of MDCS.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
from typing import Iterable, Sequence

from mdcs.alto_reference import Box

_PUNCTUATION = re.compile(r"^[^\w]+|[^\w]+$", re.UNICODE)
_HYPHEN_BREAK = re.compile(r"(\w)[-­‐]\s*\n\s*(\w)")
_MARKUP = re.compile(r"</?[ib]>|⟦unclear⟧|\[unclear\]")


def normalise_text(text: str) -> str:
    """Lower-cased NFC text, markup gone, hyphenated line ends joined,
    whitespace collapsed to single spaces."""
    text = unicodedata.normalize("NFC", text)
    text = _MARKUP.sub(" ", text)
    text = _HYPHEN_BREAK.sub(r"\1\2", text)
    text = text.lower()
    return re.sub(r"\s+", " ", text).strip()


def tokens(text: str | Iterable[str]) -> list[str]:
    """Words for the bag: normalised, punctuation stripped from the ends."""
    if not isinstance(text, str):
        text = " ".join(text)
    words = []
    for raw in normalise_text(text).split():
        word = _PUNCTUATION.sub("", raw)
        if word:
            words.append(word)
    return words


# ---------------------------------------------------------------- bag of words


@dataclass
class BagOfWords:
    precision: float
    recall: float
    f1: float
    hypothesis_words: int
    reference_words: int
    matched: int


def _f1(precision: float, recall: float) -> float:
    return 2 * precision * recall / (precision + recall) if precision + recall else 0.0


def bag_of_words(hypothesis: str | Iterable[str], reference: str | Iterable[str]) -> BagOfWords:
    """Multiset precision, recall and F1 of the words, order ignored."""
    hyp = Counter(tokens(hypothesis))
    ref = Counter(tokens(reference))
    matched = sum((hyp & ref).values())
    hyp_total = sum(hyp.values())
    ref_total = sum(ref.values())
    precision = matched / hyp_total if hyp_total else 0.0
    recall = matched / ref_total if ref_total else 0.0
    return BagOfWords(
        round(precision, 4), round(recall, 4), round(_f1(precision, recall), 4),
        hyp_total, ref_total, matched,
    )


# ------------------------------------------------------------- chunk alignment


@dataclass
class ChunkScore:
    chunk_id: str
    reference_chars: int
    matched_chars: int
    span_chars: int
    precision: float
    recall: float
    f1: float
    found: bool
    #: Where in the hypothesis the chunk was found (character offsets),
    #: None when it was not.
    span: tuple[int, int] | None = None


@dataclass
class ChunkSummary:
    precision: float
    recall: float
    f1: float
    coverage: float
    chunks_found: int
    chunks_total: int
    reference_chars: int
    matched_chars: int
    chunks: list[ChunkScore] = field(default_factory=list)

    def as_dict(self, *, with_chunks: bool = False) -> dict:
        data = asdict(self)
        if not with_chunks:
            data.pop("chunks")
        return data


#: A run of matching characters shorter than this is coincidence between
#: two English texts, not recognition, and is not credited.
MIN_MATCH_RUN = 3
#: An anchor needs this many of the chunk's n-grams to agree on it; a
#: single shared n-gram is a common phrase, not the chunk.
MIN_ANCHOR_VOTES = 2
#: Chunks of this many words or fewer (a headline, a date line) may be
#: anchored on single words, since they have no n-grams to speak of.
SHORT_CHUNK_WORDS = 3


def _anchor(
    chunk_words: list[str], index: dict[tuple[str, ...], list[int]], n: int, min_votes: int
) -> int | None:
    """The hypothesis word at which the chunk most plausibly starts, by
    votes from the chunk's word n-grams; None when too few agree."""
    votes: Counter[int] = Counter()
    for i in range(len(chunk_words) - n + 1):
        gram = tuple(chunk_words[i:i + n])
        for j in index.get(gram, ()):
            votes[j - i] += 1
    if not votes:
        return None
    best = max(votes.values())
    if best < min_votes:
        return None
    return min(start for start, count in votes.items() if count == best)


def locate_chunk(
    hypothesis: str, chunk: str, *, found_threshold: float = 0.5, chunk_id: str = ""
) -> ChunkScore:
    """Find ``chunk`` anywhere in ``hypothesis`` and score its characters.

    The chunk is anchored by its word trigrams (bigrams, then single
    words, when it is too short or too garbled for trigrams), a window of
    the hypothesis around the anchor is aligned to the chunk with
    ``difflib``, and the matched characters are counted within the span
    of the window they fall in: precision against that span, recall
    against the chunk.
    """
    hyp_norm = normalise_text(hypothesis)
    chunk_norm = normalise_text(chunk)
    ref_chars = len(chunk_norm)
    if not ref_chars:
        return ChunkScore(chunk_id, 0, 0, 0, 0.0, 0.0, 0.0, False)
    hyp_words = hyp_norm.split()
    chunk_words = chunk_norm.split()
    offsets = []
    position = 0
    for word in hyp_words:
        offsets.append(position)
        position += len(word) + 1
    start = None
    short = len(chunk_words) <= SHORT_CHUNK_WORDS
    for n in (3, 2, 1):
        if len(chunk_words) < n or (n == 1 and not short):
            continue
        index: dict[tuple[str, ...], list[int]] = defaultdict(list)
        for j in range(len(hyp_words) - n + 1):
            index[tuple(hyp_words[j:j + n])].append(j)
        min_votes = 1 if short else MIN_ANCHOR_VOTES
        start = _anchor(chunk_words, index, n, min_votes)
        if start is not None:
            break
    if start is None or not hyp_words:
        return ChunkScore(chunk_id, ref_chars, 0, 0, 0.0, 0.0, 0.0, False)
    slack = max(2, len(chunk_words) // 10)
    first = max(0, start - slack)
    last = min(len(hyp_words), start + len(chunk_words) + slack)
    window_start = offsets[first]
    window_end = offsets[last - 1] + len(hyp_words[last - 1])
    window = hyp_norm[window_start:window_end]
    matcher = SequenceMatcher(None, window, chunk_norm, autojunk=False)
    blocks = [b for b in matcher.get_matching_blocks() if b.size >= MIN_MATCH_RUN]
    matched = sum(b.size for b in blocks)
    if not blocks or matched == 0:
        return ChunkScore(chunk_id, ref_chars, 0, 0, 0.0, 0.0, 0.0, False)
    span_from = window_start + blocks[0].a
    span_to = window_start + blocks[-1].a + blocks[-1].size
    span_chars = span_to - span_from
    precision = matched / span_chars if span_chars else 0.0
    recall = matched / ref_chars
    return ChunkScore(
        chunk_id, ref_chars, matched, span_chars,
        round(precision, 4), round(recall, 4), round(_f1(precision, recall), 4),
        recall >= found_threshold, (span_from, span_to),
    )


def chunk_scores(
    hypothesis: str,
    chunks: Sequence[tuple[str, str]],
    *,
    found_threshold: float = 0.5,
) -> ChunkSummary:
    """Score every ``(id, text)`` reference chunk against the hypothesis.

    Precision and recall are character-weighted over all chunks; coverage
    is the share of chunks found (recall at least ``found_threshold``).
    """
    scored = [
        locate_chunk(hypothesis, text, found_threshold=found_threshold, chunk_id=chunk_id)
        for chunk_id, text in chunks
    ]
    ref_chars = sum(s.reference_chars for s in scored)
    matched = sum(s.matched_chars for s in scored)
    span = sum(s.span_chars for s in scored)
    precision = matched / span if span else 0.0
    recall = matched / ref_chars if ref_chars else 0.0
    found = sum(1 for s in scored if s.found)
    return ChunkSummary(
        round(precision, 4), round(recall, 4), round(_f1(precision, recall), 4),
        round(found / len(scored), 4) if scored else 0.0,
        found, len(scored), ref_chars, matched, scored,
    )


# ---------------------------------------------------------------- block boxes


@dataclass
class BlockMerge:
    block_id: str
    reference_ids: list[str]


@dataclass
class BlockScore:
    mean_best_iou: float
    matched_blocks: int
    reference_blocks: int
    hypothesis_blocks: int
    fatal_merges: int
    merges: list[BlockMerge] = field(default_factory=list)
    best_iou: dict[str, float] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


def _horizontally_apart(a: Box, b: Box) -> bool:
    return a.right <= b.x or b.right <= a.x


def block_scores(
    hypothesis: Sequence[tuple[str, Box]],
    reference: Sequence[tuple[str, Box]],
    *,
    overlap: float = 0.3,
    match_iou: float = 0.5,
) -> BlockScore:
    """IoU of the reading's boxes against the reference's, both in the
    same units (fractions of the page), and the fatal column merges.

    A reading block is a fatal merge when it covers at least ``overlap``
    of the area of each of two reference blocks whose horizontal ranges
    do not overlap — two blocks in different columns read as one.
    """
    best: dict[str, float] = {}
    for ref_id, ref_box in reference:
        best[ref_id] = max((hyp_box.iou(ref_box) for _, hyp_box in hypothesis), default=0.0)
    merges = []
    for hyp_id, hyp_box in hypothesis:
        covered = [
            (ref_id, ref_box)
            for ref_id, ref_box in reference
            if ref_box.area > 0 and hyp_box.intersection(ref_box) >= overlap * ref_box.area
        ]
        apart = False
        for i in range(len(covered)):
            for j in range(i + 1, len(covered)):
                if _horizontally_apart(covered[i][1], covered[j][1]):
                    apart = True
                    break
            if apart:
                break
        if apart:
            merges.append(BlockMerge(hyp_id, [ref_id for ref_id, _ in covered]))
    mean_iou = sum(best.values()) / len(best) if best else 0.0
    return BlockScore(
        round(mean_iou, 4),
        sum(1 for value in best.values() if value >= match_iou),
        len(reference),
        len(hypothesis),
        len(merges),
        merges,
        {key: round(value, 4) for key, value in best.items()},
    )


__all__ = [
    "BagOfWords",
    "BlockMerge",
    "BlockScore",
    "ChunkScore",
    "ChunkSummary",
    "bag_of_words",
    "block_scores",
    "chunk_scores",
    "locate_chunk",
    "normalise_text",
    "tokens",
]
