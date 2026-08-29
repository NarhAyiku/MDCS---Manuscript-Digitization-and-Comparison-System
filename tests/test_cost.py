"""The reading-cost and reading-time estimator.

The estimate decides whether somebody funds an account before starting a
400-page book, so the things worth testing are its honesty rather than its
precision: that it measures rather than guesses when it can, that it says so
when it cannot, that it never invents a price for a model whose rate is
unknown, and that it always reports a range.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mdcs.cost import (
    FALLBACK_INPUT_TOKENS,
    FALLBACK_OUTPUT_TOKENS,
    TokenShape,
    estimate_run,
    format_cost_range,
    format_duration,
    measure_token_shape,
    model_rates,
    parse_rate_overrides,
    seconds_per_page,
)


def _artifact(model: str, input_tokens: int, output_tokens: int) -> dict:
    """A saved reading shaped the way the reader writes one."""
    return {
        "artifact_version": 1,
        "document": {"page_id": "page-0001", "model": model},
        "metadata": {
            "model_returned": model,
            "usage": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
            },
        },
    }


class TokenShapeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.extracted = self.root / "layout" / "extracted"
        self.extracted.mkdir(parents=True)

    def tearDown(self) -> None:
        self.directory.cleanup()

    def _write(self, name: str, payload: dict) -> None:
        (self.extracted / name).write_text(
            json.dumps(payload), encoding="utf-8"
        )

    def test_it_measures_this_projects_own_readings(self) -> None:
        for index, tokens in enumerate([(5000, 2000), (6000, 2200), (7000, 2400)]):
            self._write(f"page-{index:04d}.json", _artifact("m", *tokens))
        shape = measure_token_shape(self.root, "m")
        self.assertEqual(shape.source, "measured")
        self.assertEqual(shape.sample_size, 3)
        self.assertEqual(shape.input_tokens, 6000)
        self.assertEqual(shape.output_tokens, 2200)

    def test_another_models_readings_are_not_counted(self) -> None:
        self._write("a.json", _artifact("other", 9_000, 9_000))
        shape = measure_token_shape(self.root, "m")
        self.assertEqual(shape.source, "default")
        self.assertEqual(shape.input_tokens, FALLBACK_INPUT_TOKENS)
        self.assertEqual(shape.output_tokens, FALLBACK_OUTPUT_TOKENS)

    def test_an_unreadable_artifact_is_skipped_not_fatal(self) -> None:
        self._write("good.json", _artifact("m", 5_000, 2_000))
        (self.extracted / "broken.json").write_text("{not json", encoding="utf-8")
        shape = measure_token_shape(self.root, "m")
        self.assertEqual(shape.sample_size, 1)

    def test_a_project_with_no_readings_yet_still_gets_an_estimate(
        self,
    ) -> None:
        shape = measure_token_shape(self.root, "m")
        self.assertEqual(shape.source, "default")
        self.assertEqual(shape.sample_size, 0)

    def test_measurement_can_be_limited_to_ebook_page_ids(self) -> None:
        self._write("ebook-page.json", _artifact("m", 6_000, 1_800))
        self._write("manuscript-page.json", _artifact("m", 6_000, 4_000))

        shape = measure_token_shape(
            self.root, "m", page_ids=("ebook-page",)
        )

        self.assertEqual(shape.sample_size, 1)
        self.assertEqual(shape.output_tokens, 1_800)


class RateTests(unittest.TestCase):
    def test_overrides_are_parsed_and_a_typo_is_skipped(self) -> None:
        parsed = parse_rate_overrides("a:2/12, b:5/30, broken, c:x/y")
        self.assertEqual(parsed, {"a": (2.0, 12.0), "b": (5.0, 30.0)})
        self.assertEqual(parse_rate_overrides(None), {})

    def test_an_override_wins_over_the_recorded_default(self) -> None:
        with patch.dict(
            os.environ, {"MDCS_MODEL_RATES": "gpt-5.6-terra:1/2"}
        ):
            self.assertEqual(model_rates("gpt-5.6-terra"), (1.0, 2.0))
        self.assertEqual(model_rates("gpt-5.6-terra"), (2.0, 12.0))

    def test_an_unknown_model_has_no_rate(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MDCS_MODEL_RATES", None)
            self.assertIsNone(model_rates("a-model-nobody-priced"))


class EstimateTests(unittest.TestCase):
    def _shape(self) -> TokenShape:
        return TokenShape(6_000, 2_000, 100, "measured")

    def test_cost_follows_the_measured_tokens_and_the_rate(self) -> None:
        with patch.dict(os.environ, {"MDCS_MODEL_RATES": "m:2/12"}):
            estimate = estimate_run(
                400, model="m", token_shape=self._shape(), workers=6
            )
        # (6000 * $2 + 2000 * $12) per million, times 400 pages.
        self.assertAlmostEqual(estimate.typical_cost, 14.40, places=2)
        self.assertAlmostEqual(estimate.cost_per_page, 0.036, places=4)

    def test_every_estimate_is_a_range_that_brackets_the_typical(
        self,
    ) -> None:
        with patch.dict(os.environ, {"MDCS_MODEL_RATES": "m:2/12"}):
            estimate = estimate_run(
                400, model="m", token_shape=self._shape(), workers=6
            )
        self.assertLess(estimate.low_cost, estimate.typical_cost)
        self.assertGreater(estimate.high_cost, estimate.typical_cost)
        self.assertLessEqual(estimate.low_seconds, estimate.typical_seconds)
        self.assertGreater(estimate.high_seconds, estimate.typical_seconds)

    def test_an_unpriced_model_reports_no_price_rather_than_a_guess(
        self,
    ) -> None:
        os.environ.pop("MDCS_MODEL_RATES", None)
        estimate = estimate_run(
            400,
            model="a-model-nobody-priced",
            token_shape=self._shape(),
            workers=6,
        )
        self.assertFalse(estimate.has_cost)
        self.assertIsNone(estimate.typical_cost)
        self.assertIsNone(estimate.cost_per_page)
        self.assertIn("No price is recorded", format_cost_range(estimate))
        # The time estimate does not depend on price and is still given.
        self.assertGreater(estimate.typical_seconds, 0)

    def test_no_pages_costs_nothing_and_takes_no_time(self) -> None:
        with patch.dict(os.environ, {"MDCS_MODEL_RATES": "m:2/12"}):
            estimate = estimate_run(
                0, model="m", token_shape=self._shape(), workers=6
            )
        self.assertEqual(estimate.typical_cost, 0.0)
        self.assertEqual(estimate.typical_seconds, 0.0)
        self.assertIsNone(estimate.cost_per_page)

    def test_more_workers_never_read_a_page_more_slowly(self) -> None:
        rates = [seconds_per_page(workers) for workers in (1, 2, 4, 6, 8)]
        self.assertEqual(rates, sorted(rates, reverse=True))
        self.assertGreaterEqual(seconds_per_page(64), 1.0)
        self.assertEqual(seconds_per_page(0), seconds_per_page(1))


class FormattingTests(unittest.TestCase):
    def test_a_duration_is_written_the_way_a_person_reads_one(self) -> None:
        self.assertEqual(format_duration(45), "45 seconds")
        self.assertEqual(format_duration(600), "10 minutes")
        # Minutes stay minutes up to an hour and a half: "75 minutes" is
        # easier to act on than "1 hour 15 minutes" when planning a run.
        self.assertEqual(format_duration(3_600), "60 minutes")
        self.assertEqual(format_duration(7_200), "2 hours")
        self.assertEqual(format_duration(9_000), "2 hours 30 minutes")
        self.assertEqual(format_duration(-5), "0 seconds")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
