from __future__ import annotations

import unittest

from mdcs.layout import LayoutBlock, LayoutDocument
from mdcs.sequencing import (
    CONFIDENT,
    LINKED,
    UNCERTAIN,
    propose_intelligent_sequence,
)


def _document(page_id: str, blocks: list[LayoutBlock]) -> LayoutDocument:
    return LayoutDocument(
        page_id=page_id,
        source_sha256="0" * 64,
        extraction_id=f"extraction-{page_id}",
        provider="openai",
        model="test-model",
        created_at="2026-07-31T00:00:00+00:00",
        blocks=blocks,
    )


def _paragraph(identifier: str, order: int, text: str) -> LayoutBlock:
    return LayoutBlock(
        id=identifier,
        kind="body_paragraph",
        order=order,
        text=text,
    )


def _page_number(identifier: str, order: int, number: int) -> LayoutBlock:
    return LayoutBlock(
        id=identifier,
        kind="page_number",
        order=order,
        text=str(number),
        role="printed_page_number",
    )


def _chapter(identifier: str, order: int, text: str) -> LayoutBlock:
    return LayoutBlock(
        id=identifier,
        kind="page_header",
        order=order,
        text=text,
        role="chapter",
    )


def _page(page_id: str, name: str) -> dict:
    return {"id": page_id, "original_name": name}


_SENTENCES = [
    (
        "When the first drums sounded across the river valley the elders "
        "of the town gathered slowly beneath the ancient silk cotton tree "
        "to hear the message."
    ),
    (
        "The messenger spoke of a great gathering in the north where every "
        "chief would bring gifts of gold cloth and kola to honour the new "
        "covenant."
    ),
    (
        "Before the moon had risen the young men had already packed the "
        "baskets and the long journey through the forest paths began in "
        "careful silence."
    ),
]


class ReferenceAnchoringTests(unittest.TestCase):
    def test_shuffled_pages_sort_by_position_in_the_reference(self) -> None:
        reference = " ".join(_SENTENCES)
        # Uploaded out of order: the book's third page first.
        pages = [_page("p3", "IMG_3"), _page("p1", "IMG_1"), _page("p2", "IMG_2")]
        texts = [_SENTENCES[2], _SENTENCES[0], _SENTENCES[1]]
        proposal = propose_intelligent_sequence(
            pages, texts, [None, None, None], reference
        )
        self.assertTrue(proposal.reference_used)
        self.assertEqual(proposal.proposed_order, ["p1", "p2", "p3"])
        self.assertEqual(proposal.confident_count, 3)
        self.assertTrue(proposal.changed)

    def test_matching_order_is_not_changed(self) -> None:
        reference = " ".join(_SENTENCES)
        pages = [_page("p1", "IMG_1"), _page("p2", "IMG_2"), _page("p3", "IMG_3")]
        proposal = propose_intelligent_sequence(
            pages, list(_SENTENCES), [None, None, None], reference
        )
        self.assertEqual(proposal.proposed_order, ["p1", "p2", "p3"])
        self.assertFalse(proposal.changed)

    def test_page_absent_from_reference_is_flagged_uncertain(self) -> None:
        reference = " ".join(_SENTENCES[:2])
        pages = [
            _page("stray", "IMG_9"),
            _page("p1", "IMG_1"),
            _page("p2", "IMG_2"),
        ]
        texts = [
            (
                "Completely different words about market prices and lorry "
                "timetables that appear nowhere inside the published book "
                "at all today."
            ),
            _SENTENCES[0],
            _SENTENCES[1],
        ]
        proposal = propose_intelligent_sequence(
            pages, texts, [None, None, None], reference
        )
        self.assertEqual(proposal.proposed_order, ["p1", "p2", "stray"])
        placement = proposal.placements[-1]
        self.assertEqual(placement.page_id, "stray")
        self.assertEqual(placement.confidence, UNCERTAIN)
        self.assertEqual(proposal.uncertain_count, 1)


class ContinuityLinkingTests(unittest.TestCase):
    def test_hyphen_split_page_slots_between_numbered_pages(self) -> None:
        pages = [
            _page("a", "IMG_A"),
            _page("c", "IMG_C"),
            _page("b", "IMG_B"),
        ]
        documents = [
            _document(
                "a",
                [
                    _page_number("a-num", 0, 14),
                    _paragraph("a-1", 1, "The elders began the sacred cere-"),
                ],
            ),
            _document(
                "c",
                [
                    _page_number("c-num", 0, 16),
                    _paragraph("c-1", 1, "Afterwards the town feasted."),
                ],
            ),
            _document(
                "b",
                [_paragraph("b-1", 0, "mony before the rains arrived.")],
            ),
        ]
        texts = [
            "The elders began the sacred cere-",
            "Afterwards the town feasted.",
            "mony before the rains arrived.",
        ]
        proposal = propose_intelligent_sequence(pages, texts, documents, "")
        self.assertEqual(proposal.proposed_order, ["a", "b", "c"])
        by_id = {item.page_id: item for item in proposal.placements}
        self.assertEqual(by_id["a"].confidence, CONFIDENT)
        self.assertEqual(by_id["b"].confidence, LINKED)
        self.assertIn("split at the end of IMG_A", by_id["b"].signals[0])

    def test_unplaced_pages_that_read_together_stay_together(self) -> None:
        # No reference and no printed numbers: nothing can be anchored,
        # but the hyphen still links the two halves of the word.
        pages = [
            _page("second", "IMG_2"),
            _page("first", "IMG_1"),
        ]
        texts = [
            "mony before the rains arrived.",
            "The elders began the sacred cere-",
        ]
        proposal = propose_intelligent_sequence(
            pages, texts, [None, None], ""
        )
        self.assertEqual(proposal.proposed_order, ["first", "second"])
        self.assertEqual(proposal.uncertain_count, 2)
        second = proposal.placements[1]
        self.assertIn("Reads continuously after IMG_1", second.signals[0])

    def test_chapter_opening_is_never_glued_to_a_sentence(self) -> None:
        pages = [_page("a", "IMG_A"), _page("b", "IMG_B")]
        documents = [
            None,
            _document(
                "b",
                [
                    _chapter("b-head", 0, "Chapter Two"),
                    _paragraph("b-1", 1, "the story continued quietly."),
                ],
            ),
        ]
        texts = [
            "The elders gathered at the palace and",
            "Chapter Two\n\nthe story continued quietly.",
        ]
        proposal = propose_intelligent_sequence(pages, texts, documents, "")
        self.assertEqual(proposal.uncertain_count, 2)
        by_id = {item.page_id: item for item in proposal.placements}
        self.assertIn("Chapter Two", " ".join(by_id["b"].signals))


class FallbackTests(unittest.TestCase):
    def test_printed_numbers_order_pages_without_a_reference(self) -> None:
        pages = [_page("b", "IMG_B"), _page("a", "IMG_A")]
        documents = [
            _document(
                "b",
                [
                    _page_number("b-num", 0, 8),
                    _paragraph("b-1", 1, "Later that season."),
                ],
            ),
            _document(
                "a",
                [
                    _page_number("a-num", 0, 3),
                    _paragraph("a-1", 1, "In the beginning."),
                ],
            ),
        ]
        proposal = propose_intelligent_sequence(
            pages,
            ["Later that season.", "In the beginning."],
            documents,
            "",
        )
        self.assertFalse(proposal.reference_used)
        self.assertEqual(proposal.proposed_order, ["a", "b"])
        self.assertEqual(proposal.confident_count, 2)

    def test_unread_page_is_flagged_for_reading(self) -> None:
        reference = " ".join(_SENTENCES)
        pages = [
            _page("p1", "IMG_1"),
            _page("blank", "IMG_X"),
            _page("p2", "IMG_2"),
        ]
        proposal = propose_intelligent_sequence(
            pages,
            [_SENTENCES[0], "", _SENTENCES[1]],
            [None, None, None],
            reference,
        )
        self.assertEqual(proposal.proposed_order, ["p1", "p2", "blank"])
        placement = proposal.placements[-1]
        self.assertEqual(placement.confidence, UNCERTAIN)
        self.assertIn("no readable text", placement.signals[0])

    def test_every_page_appears_exactly_once(self) -> None:
        reference = " ".join(_SENTENCES)
        pages = [
            _page("p2", "IMG_2"),
            _page("blank", "IMG_X"),
            _page("p1", "IMG_1"),
        ]
        proposal = propose_intelligent_sequence(
            pages,
            [_SENTENCES[1], "", _SENTENCES[0]],
            [None, None, None],
            reference,
        )
        self.assertEqual(
            sorted(proposal.proposed_order), ["blank", "p1", "p2"]
        )
        positions = [
            placement.proposed_position for placement in proposal.placements
        ]
        self.assertEqual(positions, [1, 2, 3])

    def test_mismatched_inputs_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            propose_intelligent_sequence(
                [_page("a", "A")], [], [None], ""
            )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
