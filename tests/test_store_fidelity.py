"""The cloud store's half of measuring pages against their photographs."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from mdcs.cloud import store_adapter
from mdcs.layout import EmphasisSpan, LayoutBlock, LayoutDocument


def _document(blocks: list[LayoutBlock]) -> LayoutDocument:
    return LayoutDocument(
        page_id="book-p00042",
        source_sha256="0" * 64,
        extraction_id="x",
        provider="openai",
        model="m",
        created_at="2026-10-08T00:00:00+00:00",
        blocks=blocks,
    )


class PageNumberTests(unittest.TestCase):
    def test_the_page_number_is_read_from_the_id(self) -> None:
        self.assertEqual(store_adapter.page_number_of("book-p00042"), 42)
        self.assertEqual(store_adapter.page_number_of("a-b-c-p01797"), 1797)
        self.assertIsNone(store_adapter.page_number_of("p1"))
        self.assertIsNone(store_adapter.page_number_of("book-pxyz"))


class StructurePairTests(unittest.TestCase):
    def test_the_reading_is_the_photographs_witness(self) -> None:
        document = _document(
            [
                LayoutBlock(id="h", kind="page_header", order=0, text="BOAMPONG v. ABOAGYE", role="running_header"),
                LayoutBlock(id="n", kind="page_number", order=1, text="1797", role="printed_page_number"),
                LayoutBlock(
                    id="b", kind="body_paragraph", order=2, text="in the palace or dwabrem",
                    emphasis=[EmphasisSpan(text="dwabrem", style="italic")],
                ),
                LayoutBlock(id="f1", kind="footnote", order=3, text="1 A note.", label="1"),
                LayoutBlock(id="f2", kind="footnote", order=4, text="2 Another.", label="2"),
            ]
        )
        entry = SimpleNamespace(
            footnotes=["1 A note."],
            footnote_emphasis=[[]],
            items=[SimpleNamespace(emphasis=[EmphasisSpan(text="dwabrem", style="italic")])],
            running_header=None,
            printed_number=1797,
        )
        pairs = store_adapter._structure_pairs(document, entry)
        self.assertEqual(pairs["footnotes"], (2, 1))
        self.assertEqual(pairs["emphasis"], (1, 1))
        self.assertEqual(pairs["running_head"], (True, False))
        self.assertEqual(pairs["folio"], (True, True))

    def test_no_reading_means_nothing_to_hold_the_page_to(self) -> None:
        self.assertEqual(store_adapter._structure_pairs(None, SimpleNamespace()), {})
