"""Align the outside (reference) document against individual manuscript pages.

The whole-document comparison is hard to review when the two texts are
long: one wall of highlights with no sense of where a page begins.  This
module cuts the reference document into per-page slices by finding, for
each manuscript page, the region of the reference text that matches it
best.  The Compare & Review page uses the slices for a page-by-page view,
and the Word export writes one section per page.

Alignment is anchor based: both texts are tokenised into words, a
``SequenceMatcher`` finds the matching word runs, and each page boundary
in the manuscript is mapped to the nearest matched position in the
reference.  Reference text that matches nothing (a book cover, a table of
contents) stays attached to the page slice it precedes, so no outside
wording is ever silently dropped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from mdcs.core import compare_texts

_WORD_PATTERN = re.compile(r"\S+")


@dataclass
class PageAlignment:
    page_id: str
    page_order: int
    page_name: str
    manuscript_text: str
    reference_text: str
    similarity: float


def _words_with_offsets(text: str) -> tuple[list[str], list[int], list[int]]:
    words: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    for match in _WORD_PATTERN.finditer(text):
        words.append(match.group().casefold())
        starts.append(match.start())
        ends.append(match.end())
    return words, starts, ends


def align_reference_to_pages(
    pages: list[dict],
    page_texts: list[str],
    reference_text: str,
) -> list[PageAlignment]:
    """Slice ``reference_text`` into one region per manuscript page.

    ``pages`` and ``page_texts`` run in page order.  Pages without text get
    an empty reference slice only when nothing in the reference maps to the
    space between their neighbours.
    """
    if len(pages) != len(page_texts):
        raise ValueError("Each page needs exactly one text.")
    if not pages:
        return []

    manuscript_words: list[str] = []
    page_word_starts: list[int] = []
    for text in page_texts:
        page_word_starts.append(len(manuscript_words))
        words, _, _ = _words_with_offsets(text)
        manuscript_words.extend(words)

    reference_words, ref_starts, ref_ends = _words_with_offsets(
        reference_text
    )

    matcher = SequenceMatcher(
        None, manuscript_words, reference_words, autojunk=False
    )
    blocks = [
        block for block in matcher.get_matching_blocks() if block.size > 0
    ]

    def reference_word_index(manuscript_index: int) -> int:
        """Reference word position matching a manuscript word position."""
        previous_end = 0
        for block in blocks:
            if manuscript_index < block.a:
                return previous_end
            if manuscript_index < block.a + block.size:
                return block.b + (manuscript_index - block.a)
            previous_end = block.b + block.size
        return previous_end

    boundaries: list[int] = []
    for start in page_word_starts:
        word_index = reference_word_index(start)
        char_index = (
            ref_starts[word_index]
            if word_index < len(ref_starts)
            else len(reference_text)
        )
        boundaries.append(char_index)
    # Boundaries must never move backwards even if matching is noisy.
    for index in range(1, len(boundaries)):
        boundaries[index] = max(boundaries[index], boundaries[index - 1])
    boundaries[0] = 0
    boundaries.append(len(reference_text))

    alignments: list[PageAlignment] = []
    for index, (page, text) in enumerate(zip(pages, page_texts)):
        slice_text = reference_text[
            boundaries[index] : boundaries[index + 1]
        ].strip()
        similarity = (
            compare_texts(slice_text, text).similarity
            if (slice_text or text.strip())
            else 100.0
        )
        alignments.append(
            PageAlignment(
                page_id=page["id"],
                page_order=int(page.get("order", index + 1)),
                page_name=str(
                    page.get("original_name") or f"Page {index + 1}"
                ),
                manuscript_text=text.strip(),
                reference_text=slice_text,
                similarity=similarity,
            )
        )
    return alignments
