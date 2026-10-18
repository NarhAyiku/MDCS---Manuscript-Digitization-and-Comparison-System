"""Known-answer cases for the three newspaper scores (mdcs.film_score)."""

from __future__ import annotations

import unittest

from mdcs.alto_reference import Box
from mdcs.film_score import bag_of_words, block_scores, chunk_scores, locate_chunk, tokens


class TokensTest(unittest.TestCase):
    def test_tokens_drop_punctuation_markup_and_line_end_hyphens(self) -> None:
        self.assertEqual(
            tokens("The <i>Planet,</i> commo-\ntion ⟦unclear⟧ was \"caused.\""),
            ["the", "planet", "commotion", "was", "caused"],
        )


class BagOfWordsTest(unittest.TestCase):
    def test_identical_texts_score_one(self) -> None:
        score = bag_of_words("one two three", "three two one")
        self.assertEqual((score.precision, score.recall, score.f1), (1.0, 1.0, 1.0))

    def test_known_counts(self) -> None:
        # Hypothesis has 4 words, 3 of them in the reference's 6.
        score = bag_of_words("a b c zz", "a b c d e f")
        self.assertEqual(score.matched, 3)
        self.assertAlmostEqual(score.precision, 0.75)
        self.assertAlmostEqual(score.recall, 0.5)
        self.assertAlmostEqual(score.f1, 0.6)

    def test_repeated_words_count_as_a_multiset(self) -> None:
        score = bag_of_words("the the the", "the")
        self.assertEqual(score.matched, 1)
        self.assertAlmostEqual(score.precision, 1 / 3, places=3)

    def test_empty_sides(self) -> None:
        score = bag_of_words("", "a b")
        self.assertEqual((score.precision, score.recall, score.f1), (0.0, 0.0, 0.0))


class ChunkTest(unittest.TestCase):
    HYP = (
        "COLUMN TWO first. The second column starts here and runs on for a while "
        "about the weather in Richmond.\n\n"
        "COLUMN ONE text: the mayor spoke at the hall on Tuesday evening to a large crowd."
    )

    def test_a_chunk_is_found_wherever_it_lies(self) -> None:
        score = locate_chunk(self.HYP, "The mayor spoke at the hall on Tuesday evening to a large crowd.")
        self.assertTrue(score.found)
        self.assertEqual(score.recall, 1.0)
        self.assertEqual(score.precision, 1.0)

    def test_an_absent_chunk_is_not_found(self) -> None:
        score = locate_chunk(self.HYP, "Nothing of this sentence occurs anywhere in the page at all.")
        self.assertFalse(score.found)
        self.assertEqual(score.matched_chars, 0)

    def test_a_garbled_chunk_scores_its_characters(self) -> None:
        score = locate_chunk(self.HYP, "the mayor spoke at the hull on Tuesday evening to a large crowd")
        self.assertTrue(score.found)
        self.assertLess(score.recall, 1.0)
        self.assertGreater(score.recall, 0.9)

    def test_summary_is_order_free_and_coverage_counts_found_chunks(self) -> None:
        summary = chunk_scores(
            self.HYP,
            [
                ("c1", "The mayor spoke at the hall on Tuesday evening to a large crowd."),
                ("c2", "The second column starts here and runs on for a while about the weather in Richmond."),
                ("c3", "An item that was never read at all by anybody."),
            ],
        )
        self.assertEqual(summary.chunks_total, 3)
        self.assertEqual(summary.chunks_found, 2)
        self.assertAlmostEqual(summary.coverage, 2 / 3, places=3)
        self.assertEqual(summary.precision, 1.0)
        self.assertLess(summary.recall, 1.0)


class BlockTest(unittest.TestCase):
    LEFT = Box(0.05, 0.1, 0.4, 0.8)
    RIGHT = Box(0.55, 0.1, 0.4, 0.8)

    def test_exact_boxes_score_one(self) -> None:
        score = block_scores([("h1", self.LEFT), ("h2", self.RIGHT)], [("r1", self.LEFT), ("r2", self.RIGHT)])
        self.assertEqual(score.mean_best_iou, 1.0)
        self.assertEqual(score.matched_blocks, 2)
        self.assertEqual(score.fatal_merges, 0)

    def test_known_iou(self) -> None:
        # A box shifted right by half its width overlaps half: IoU 1/3.
        shifted = Box(0.25, 0.1, 0.4, 0.8)
        score = block_scores([("h1", shifted)], [("r1", self.LEFT)])
        self.assertAlmostEqual(score.mean_best_iou, 1 / 3, places=3)
        self.assertEqual(score.matched_blocks, 0)

    def test_a_block_across_two_columns_is_a_fatal_merge(self) -> None:
        both = Box(0.05, 0.1, 0.9, 0.8)
        score = block_scores([("h1", both)], [("r1", self.LEFT), ("r2", self.RIGHT)])
        self.assertEqual(score.fatal_merges, 1)
        self.assertEqual(score.merges[0].reference_ids, ["r1", "r2"])

    def test_two_blocks_one_above_the_other_are_not_a_column_merge(self) -> None:
        upper = Box(0.05, 0.1, 0.4, 0.4)
        lower = Box(0.05, 0.5, 0.4, 0.4)
        score = block_scores([("h1", self.LEFT)], [("r1", upper), ("r2", lower)])
        self.assertEqual(score.fatal_merges, 0)

    def test_a_sliver_of_the_second_column_is_not_a_merge(self) -> None:
        # Covers all of the left column and a tenth of the right: below 30 %.
        wide = Box(0.05, 0.1, 0.54, 0.8)
        score = block_scores([("h1", wide)], [("r1", self.LEFT), ("r2", self.RIGHT)])
        self.assertEqual(score.fatal_merges, 0)


if __name__ == "__main__":
    unittest.main()
