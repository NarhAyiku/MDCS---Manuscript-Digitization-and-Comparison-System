from __future__ import annotations

import io
import unittest
import zipfile

from mdcs.comparison_export import build_comparison_docx
from mdcs.page_alignment import align_reference_to_pages


def _pages(count: int) -> list[dict]:
    return [
        {"id": f"page-{index}", "order": index, "original_name": f"p{index}.jpg"}
        for index in range(1, count + 1)
    ]


class PageAlignmentTests(unittest.TestCase):
    def test_reference_is_split_at_page_boundaries(self) -> None:
        page_texts = [
            "the chief wore golden regalia during the festival",
            "every stool carries the spirit of the clan elders",
        ]
        reference = (
            "the chief wore golden regalia during the festival "
            "every stool carries the spirit of the clan elders"
        )
        alignments = align_reference_to_pages(
            _pages(2), page_texts, reference
        )
        self.assertEqual(len(alignments), 2)
        self.assertIn("golden regalia", alignments[0].reference_text)
        self.assertNotIn("stool", alignments[0].reference_text)
        self.assertIn("stool carries", alignments[1].reference_text)
        self.assertGreater(alignments[0].similarity, 95.0)

    def test_unmatched_front_matter_stays_with_first_page(self) -> None:
        page_texts = [
            "the chief wore golden regalia during the festival",
            "every stool carries the spirit of the clan elders",
        ]
        reference = (
            "CONTENTS Chapter One Chapter Two "
            "the chief wore golden regalia during the festival "
            "every stool carries the spirit of the clan elders"
        )
        alignments = align_reference_to_pages(
            _pages(2), page_texts, reference
        )
        self.assertIn("CONTENTS", alignments[0].reference_text)
        self.assertIn("golden regalia", alignments[0].reference_text)
        self.assertIn("stool carries", alignments[1].reference_text)

    def test_missing_words_still_land_on_the_right_page(self) -> None:
        page_texts = [
            "first part of the story about the river crossing",
            "second part of the story about the mountain shrine",
        ]
        reference = (
            "first part of the story about the river crossing and the "
            "canoe that was lost second part of the story about the "
            "mountain shrine"
        )
        alignments = align_reference_to_pages(
            _pages(2), page_texts, reference
        )
        self.assertIn("canoe that was lost", alignments[0].reference_text)
        self.assertTrue(
            alignments[1].reference_text.startswith("second part")
        )

    def test_empty_reference_gives_empty_slices(self) -> None:
        alignments = align_reference_to_pages(
            _pages(2), ["words on a page", "more words"], ""
        )
        self.assertEqual(
            [alignment.reference_text for alignment in alignments], ["", ""]
        )

    def test_page_count_mismatch_is_an_error(self) -> None:
        with self.assertRaises(ValueError):
            align_reference_to_pages(_pages(2), ["only one text"], "ref")


class ComparisonDocxTests(unittest.TestCase):
    def test_docx_contains_every_page_and_both_texts(self) -> None:
        alignments = align_reference_to_pages(
            _pages(2),
            [
                "the chief wore golden regalia",
                "every stool carries the spirit",
            ],
            "the chief wore shining regalia every stool carries the spirit",
        )
        payload = build_comparison_docx(alignments, {})
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            body = archive.read("word/document.xml").decode("utf-8")
        self.assertIn("p1.jpg", body)
        self.assertIn("p2.jpg", body)
        self.assertIn("golden", body)
        self.assertIn("shining", body)
        self.assertIn("stool carries the spirit", body)

    def test_docx_preserves_line_breaks_inside_a_page(self) -> None:
        alignments = align_reference_to_pages(
            _pages(1),
            ["line one\nline two"],
            "line one line two",
        )
        payload = build_comparison_docx(alignments, {})
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            body = archive.read("word/document.xml").decode("utf-8")
        self.assertIn("<w:br/>", body)
        self.assertNotIn("one\nline", body)


if __name__ == "__main__":
    unittest.main()
