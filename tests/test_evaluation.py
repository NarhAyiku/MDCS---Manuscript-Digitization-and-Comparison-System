from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from pydantic import ValidationError

from mdcs.core import OCRResult, ProjectDataError, ProjectStore
from mdcs.evaluation import (
    ExpectedBlock,
    GroundTruthPage,
    REQUIRED_PAGE_TRAITS,
    block_detection_score,
    build_report,
    document_reading,
    evaluate_reading,
    format_report_markdown,
    local_reading,
    word_error_rate,
)
from mdcs.layout import LayoutBlock, LayoutDocument


def _image_bytes(color: str = "white") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (40, 60), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _upload(name: str, data: bytes) -> tuple[str, bytes]:
    return (name, data)


def _ground_truth(page_id: str, sha256: str, **overrides) -> GroundTruthPage:
    payload = {
        "page_id": page_id,
        "source_sha256": sha256,
        "transcriber": "Benjamin Ayiku Narh",
        "verified_at": "2026-07-29",
        "capture_decision": "complete",
        "page_traits": ["clean", "footnoted"],
        "diplomatic_text": "Ɔdomankoma bɔɔ adeɛ\n\n8 Odomankoma",
        "expected_blocks": [
            {"kind": "body_paragraph", "text": "Ɔdomankoma bɔɔ adeɛ"},
            {"kind": "footnote", "text": "Odomankoma", "label": "8"},
        ],
    }
    payload.update(overrides)
    return GroundTruthPage.model_validate(payload)


def _document(page_id: str, sha256: str, blocks) -> LayoutDocument:
    return LayoutDocument(
        page_id=page_id,
        source_sha256=sha256,
        extraction_id="extraction-1",
        provider="openai",
        model="gpt-5.6-sol",
        created_at="2026-07-29T00:00:00+00:00",
        blocks=blocks,
    )


class WordErrorRateTests(unittest.TestCase):
    def test_identical_text_scores_zero(self) -> None:
        self.assertEqual(word_error_rate("Ɔbɔɔ adeɛ", "Ɔbɔɔ adeɛ"), 0.0)

    def test_one_substitution_in_four_words(self) -> None:
        self.assertAlmostEqual(
            word_error_rate("a b c d", "a b x d"),
            0.25,
        )

    def test_ghanaian_lookalikes_are_errors(self) -> None:
        self.assertGreater(word_error_rate("Ɔboɔ", "Oboo"), 0.0)

    def test_empty_reference_reports_inserted_words(self) -> None:
        self.assertEqual(word_error_rate("", "two words"), 2.0)
        self.assertEqual(word_error_rate("", ""), 0.0)


class BlockDetectionTests(unittest.TestCase):
    def test_exact_match_scores_one(self) -> None:
        score = block_detection_score(
            ["page_header", "body_paragraph"],
            ["page_header", "body_paragraph"],
        )
        self.assertEqual(score.f1, 1.0)
        self.assertEqual(score.matched_count, 2)

    def test_wrong_reading_order_is_penalised(self) -> None:
        score = block_detection_score(
            ["page_header", "body_paragraph", "footnote"],
            ["footnote", "body_paragraph", "page_header"],
        )
        self.assertLess(score.f1, 1.0)

    def test_missing_block_lowers_recall_only(self) -> None:
        score = block_detection_score(
            ["page_header", "body_paragraph", "footnote"],
            ["page_header", "body_paragraph"],
        )
        self.assertEqual(score.precision, 1.0)
        self.assertAlmostEqual(score.recall, 2 / 3)


class GroundTruthModelTests(unittest.TestCase):
    def test_machine_transcriber_is_rejected(self) -> None:
        for name in ("OpenAI", "gpt-5.6-sol", "tesseract", "the AI", "Claude"):
            with self.subTest(name=name):
                with self.assertRaises(ValidationError):
                    _ground_truth("page-1", "a" * 64, transcriber=name)

    def test_human_transcriber_is_accepted(self) -> None:
        truth = _ground_truth("page-1", "a" * 64)
        self.assertEqual(truth.transcriber, "Benjamin Ayiku Narh")
        self.assertTrue(truth.capture_complete)

    def test_unknown_field_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            _ground_truth("page-1", "a" * 64, confidence=0.9)

    def test_cropped_capture_is_not_complete(self) -> None:
        truth = _ground_truth(
            "page-1", "a" * 64, capture_decision="cropped"
        )
        self.assertFalse(truth.capture_complete)


class EvaluateReadingTests(unittest.TestCase):
    def test_perfect_ai_reading_scores_zero_error(self) -> None:
        sha = "a" * 64
        truth = _ground_truth("page-1", sha)
        document = _document(
            "page-1",
            sha,
            [
                LayoutBlock(
                    id="b1",
                    kind="body_paragraph",
                    order=0,
                    text="Ɔdomankoma bɔɔ adeɛ",
                ),
                LayoutBlock(
                    id="b2",
                    kind="footnote",
                    order=1,
                    text="Odomankoma",
                    label="8",
                ),
            ],
        )
        result = evaluate_reading(
            truth,
            document_reading(document, system="openai:gpt-5.6-sol"),
        )
        self.assertEqual(result.cer, 0.0)
        self.assertEqual(result.wer, 0.0)
        self.assertEqual(result.block_f1, 1.0)
        self.assertEqual(result.expected_blocks, 2)

    def test_local_reader_gets_no_block_score(self) -> None:
        truth = _ground_truth("page-1", "a" * 64)
        result = evaluate_reading(
            truth,
            local_reading("Odomankoma boo ade"),
        )
        self.assertIsNone(result.block_f1)
        self.assertIsNone(result.expected_blocks)
        self.assertGreater(result.cer, 0.0)

    def test_unaccepted_repair_is_excluded_from_the_score(self) -> None:
        sha = "a" * 64
        truth = _ground_truth(
            "page-1",
            sha,
            diplomatic_text="Real text",
            expected_blocks=[{"kind": "body_paragraph", "text": "Real text"}],
        )
        document = _document(
            "page-1",
            sha,
            [
                LayoutBlock(
                    id="b1", kind="body_paragraph", order=0, text="Real text"
                ),
                LayoutBlock(
                    id="b2",
                    kind="overlay_fragment",
                    order=1,
                    text="Invented wording",
                    reconstructed=True,
                    accepted=False,
                ),
            ],
        )
        result = evaluate_reading(
            truth, document_reading(document, system="openai:gpt-5.6-sol")
        )
        self.assertEqual(result.cer, 0.0)
        self.assertEqual(result.observed_blocks, 1)

    def test_provider_metadata_is_carried_into_the_row(self) -> None:
        sha = "a" * 64
        truth = _ground_truth("page-1", sha)
        document = _document(
            "page-1",
            sha,
            [
                LayoutBlock(
                    id="b1", kind="body_paragraph", order=0, text="text"
                )
            ],
        )
        reading = document_reading(
            document,
            system="openai:gpt-5.6-sol",
            metadata={
                "prompt_version": "mdcs-layout-v5-occurrence-literal",
                "usage": {"total_tokens": 4075},
                "latency_seconds": 12.5,
            },
        )
        result = evaluate_reading(truth, reading)
        self.assertEqual(result.total_tokens, 4075)
        self.assertEqual(result.latency_seconds, 12.5)
        self.assertEqual(
            result.prompt_version, "mdcs-layout-v5-occurrence-literal"
        )


class ReportTests(unittest.TestCase):
    def _rows(self):
        sha = "a" * 64
        complete = _ground_truth("page-1", sha)
        cropped = _ground_truth(
            "page-2",
            sha,
            capture_decision="cropped",
            page_traits=["damaged"],
        )
        document = _document(
            "page-1",
            sha,
            [
                LayoutBlock(
                    id="b1",
                    kind="body_paragraph",
                    order=0,
                    text="Ɔdomankoma bɔɔ adeɛ",
                ),
                LayoutBlock(
                    id="b2",
                    kind="footnote",
                    order=1,
                    text="Odomankoma",
                    label="8",
                ),
            ],
        )
        reading = document_reading(document, system="openai:gpt-5.6-sol")
        return [
            evaluate_reading(complete, reading),
            evaluate_reading(cropped, reading),
            evaluate_reading(complete, local_reading("Odomankoma boo ade")),
        ]

    def test_report_separates_complete_captures(self) -> None:
        report = build_report(self._rows(), target_page_count=10)
        ai = report["systems"]["openai:gpt-5.6-sol"]
        self.assertEqual(ai["all_pages"]["pages"], 2)
        self.assertEqual(ai["complete_capture_only"]["pages"], 1)
        self.assertEqual(ai["complete_capture_only"]["mean_cer"], 0.0)

    def test_report_flags_an_unrepresentative_set(self) -> None:
        report = build_report(self._rows(), target_page_count=10)
        coverage = report["coverage"]
        self.assertFalse(coverage["meets_target"])
        self.assertFalse(coverage["representative"])
        self.assertIn("faded", coverage["missing_traits"])
        self.assertIn("clean", coverage["covered_traits"])

    def test_report_is_deterministic(self) -> None:
        rows = self._rows()
        first = json.dumps(build_report(rows), sort_keys=True)
        second = json.dumps(build_report(list(reversed(rows))), sort_keys=True)
        self.assertEqual(first, second)

    def test_local_reader_has_no_aggregate_block_score(self) -> None:
        report = build_report(self._rows())
        local = report["systems"]["local_tesseract"]["all_pages"]
        self.assertIsNone(local["mean_block_f1"])
        self.assertEqual(local["block_scored_pages"], 0)

    def test_markdown_report_states_its_limits(self) -> None:
        text = format_report_markdown(build_report(self._rows()))
        self.assertIn("MDCS transcription evaluation report", text)
        self.assertIn("local_tesseract", text)
        self.assertIn("cannot reach zero error", text)

    def test_required_traits_match_the_milestone(self) -> None:
        self.assertEqual(
            set(REQUIRED_PAGE_TRAITS),
            {
                "clean",
                "faded",
                "skewed",
                "damaged",
                "footnoted",
                "special_layout",
            },
        )


class StoreEvaluationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.store = ProjectStore(Path(self._temp.name) / "project")
        self.store.add_uploads([_upload("page.png", _image_bytes())])
        self.page = self.store.pages()[0]

    def test_save_and_load_round_trip(self) -> None:
        truth = _ground_truth(self.page["id"], self.page["sha256"])
        self.store.save_ground_truth(truth)
        loaded = self.store.load_ground_truth(self.page["id"])
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.diplomatic_text, truth.diplomatic_text)
        self.assertEqual(
            self.store.ground_truth_page_ids(), [self.page["id"]]
        )

    def test_transcription_for_a_different_image_is_rejected(self) -> None:
        truth = _ground_truth(self.page["id"], "b" * 64)
        with self.assertRaises(ValueError):
            self.store.save_ground_truth(truth)
        self.assertIsNone(self.store.load_ground_truth(self.page["id"]))

    def test_corrupt_ground_truth_is_a_project_data_error(self) -> None:
        self.store.ground_truth_path(self.page["id"]).write_text(
            "{not json", encoding="utf-8"
        )
        with self.assertRaises(ProjectDataError):
            self.store.load_ground_truth(self.page["id"])

    def test_pages_without_ground_truth_are_listed(self) -> None:
        report = self.store.build_evaluation_report()
        waiting = report["coverage"]["pages_without_ground_truth"]
        self.assertEqual(len(waiting), 1)
        self.assertEqual(waiting[0]["page_id"], self.page["id"])
        self.assertEqual(report["coverage"]["evaluated_pages"], 0)

    def test_transcribed_but_unread_page_stays_visible(self) -> None:
        page_id = self.page["id"]
        self.store.save_ground_truth(
            _ground_truth(page_id, self.page["sha256"])
        )
        report = self.store.build_evaluation_report()
        coverage = report["coverage"]
        # It counts toward the corpus but is not claimed as scored.
        self.assertEqual(coverage["ground_truth_pages"], 1)
        self.assertEqual(coverage["evaluated_pages"], 0)
        self.assertEqual(
            [
                entry["page_id"]
                for entry in coverage["ground_truth_without_machine_reading"]
            ],
            [page_id],
        )
        self.assertEqual(coverage["pages_without_ground_truth"], [])
        # Its traits still count toward a representative evaluation set.
        self.assertIn("clean", coverage["covered_traits"])
        self.assertIn("footnoted", coverage["covered_traits"])

    def test_every_page_appears_in_exactly_one_group(self) -> None:
        page_id = self.page["id"]
        self.store.save_ground_truth(
            _ground_truth(page_id, self.page["sha256"])
        )
        groups = self.store.evaluate_pages()
        listed = [
            entry["page_id"]
            for key in ("stale", "missing", "unread")
            for entry in groups[key]
        ]
        self.assertEqual(listed, [page_id])

    def test_stale_ground_truth_is_reported_not_scored(self) -> None:
        page_id = self.page["id"]
        truth = _ground_truth(page_id, self.page["sha256"])
        self.store.save_ground_truth(truth)
        # Simulate a re-photographed page.
        self.store._update_page(page_id, sha256="c" * 64)
        report = self.store.build_evaluation_report()
        self.assertEqual(len(report["coverage"]["stale_ground_truth"]), 1)
        self.assertEqual(report["coverage"]["evaluated_pages"], 0)

    def test_stored_readings_are_scored_against_ground_truth(self) -> None:
        page_id = self.page["id"]
        sha = self.page["sha256"]
        self.store.save_ground_truth(_ground_truth(page_id, sha))
        self.store.save_ocr(
            page_id,
            OCRResult(
                text="Odomankoma boo ade\n\n8 Odomankoma",
                confidence=70.0,
                word_count=5,
                low_confidence_words=[],
            ),
            settings={"width": 40, "height": 60},
        )
        self.store.save_layout_extraction(
            _document(
                page_id,
                sha,
                [
                    LayoutBlock(
                        id="b1",
                        kind="body_paragraph",
                        order=0,
                        text="Ɔdomankoma bɔɔ adeɛ",
                    ),
                    LayoutBlock(
                        id="b2",
                        kind="footnote",
                        order=1,
                        text="Odomankoma",
                        label="8",
                    ),
                ],
            ),
            metadata={"usage": {"total_tokens": 4075}},
        )
        report = self.store.save_evaluation_report()
        self.assertEqual(report["coverage"]["evaluated_pages"], 1)
        systems = report["systems"]
        self.assertEqual(
            systems["openai:gpt-5.6-sol"]["all_pages"]["mean_cer"], 0.0
        )
        self.assertGreater(
            systems["local_tesseract"]["all_pages"]["mean_cer"], 0.0
        )
        self.assertTrue(self.store.evaluation_report_path("json").exists())
        self.assertTrue(self.store.evaluation_report_path("md").exists())

    def test_human_correction_is_not_scored_as_a_system(self) -> None:
        page_id = self.page["id"]
        sha = self.page["sha256"]
        self.store.save_ground_truth(_ground_truth(page_id, sha))
        self.store.save_layout_correction(
            _document(
                page_id,
                sha,
                [
                    LayoutBlock(
                        id="b1",
                        kind="body_paragraph",
                        order=0,
                        text="Ɔdomankoma bɔɔ adeɛ",
                    )
                ],
            ).model_copy(update={"provider": "human_review"})
        )
        report = self.store.build_evaluation_report()
        self.assertNotIn("human_review", json.dumps(report["systems"]))


if __name__ == "__main__":
    unittest.main()
