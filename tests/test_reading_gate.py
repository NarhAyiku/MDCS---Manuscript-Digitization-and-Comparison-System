"""The acceptance gate on a page reading, and the second reader.

Each check is exercised on a small document; the gate's place in the
provider paths is exercised through the OpenAI path with a fake client,
and the retry-then-failover ladder through the same provider fakes the
failover tests use.
"""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image, ImageDraw

import mdcs.vlm as vlm
from mdcs.core import ProjectStore
from mdcs.layout import LayoutBlock, LayoutDocument, layout_from_plain_text
from mdcs.reading import other_openai_model, read_pages
from mdcs.reading_gate import (
    CHARACTERS_PER_LINE,
    ReadingRejected,
    annotate_second_reading,
    assess_reading,
    reading_gate_enabled,
    second_reader_threshold,
    second_reading_disagreement,
)

PROSE = (
    "The river rose over the low fields in the night, and by morning the "
    "road to the mill was under water as far as the chapel."
)
PROSE_2 = (
    "Nobody had thought to move the hay, and the carts stood where they "
    "were left, up to their axles."
)
PROSE_3 = "By noon the water had gone down and the road was mud."


def _block(
    identifier: str,
    text: str,
    *,
    kind: str = "body_paragraph",
    order: int = 0,
    lines: list[str] | None = None,
) -> LayoutBlock:
    return LayoutBlock(id=identifier, kind=kind, order=order, text=text, lines=lines)


def _document(blocks: list[LayoutBlock]) -> LayoutDocument:
    return LayoutDocument(
        page_id="page-1",
        source_sha256="a" * 64,
        extraction_id="extraction-1",
        provider="openai",
        model="test-model",
        created_at="2026-10-18T00:00:00+00:00",
        blocks=blocks,
    )


def _lined_image(line_count: int, size: tuple[int, int] = (400, 600)) -> Image.Image:
    """A page photograph with ``line_count`` bars of ink across it."""
    image = Image.new("RGB", size, (242, 238, 220))
    draw = ImageDraw.Draw(image)
    pitch = (size[1] - 120) // max(line_count, 1)
    for index in range(line_count):
        top = 60 + index * pitch
        draw.rectangle([60, top, 340, top + 10], fill=(20, 20, 20))
    return image


def _png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _names(findings) -> list[str]:
    return [item.name for item in findings]


class TruncationTests(unittest.TestCase):
    def test_an_incomplete_response_is_rejected(self) -> None:
        document = _document([_block("body-0001", PROSE, lines=[PROSE])])
        with self.assertRaises(ReadingRejected) as caught:
            assess_reading(document, incomplete=True)
        self.assertEqual(_names(caught.exception.findings), ["truncated"])
        self.assertIn("stopped before the end", str(caught.exception))

    def test_a_complete_clean_reading_passes_untouched(self) -> None:
        document = _document([_block("body-0001", PROSE, lines=[PROSE])])
        verdict = assess_reading(document, incomplete=False)
        self.assertEqual(verdict.findings, ())
        self.assertEqual(verdict.document, document)
        self.assertIsNone(verdict.line_count)
        self.assertEqual(verdict.character_count, len(PROSE))


class RepetitionTests(unittest.TestCase):
    def test_a_sentence_repeated_three_times_is_rejected(self) -> None:
        sentence = "The road to the mill was under water. "
        document = _document([_block("body-0001", (sentence * 3).strip())])
        with self.assertRaises(ReadingRejected) as caught:
            assess_reading(document, incomplete=False)
        finding = caught.exception.findings[0]
        self.assertEqual(finding.name, "repetition")
        self.assertEqual(finding.severity, "hard")
        self.assertEqual(finding.block_ids, ("body-0001",))

    def test_the_same_printed_line_three_times_is_rejected(self) -> None:
        line = "Once upon a time in the valley"
        document = _document(
            [_block("body-0001", " ".join([line] * 3), lines=[line] * 3)]
        )
        with self.assertRaises(ReadingRejected):
            assess_reading(document, incomplete=False)

    def test_a_block_that_is_one_piece_repeated_is_rejected(self) -> None:
        document = _document([_block("body-0001", "abcdefghij " * 4)])
        with self.assertRaises(ReadingRejected):
            assess_reading(document, incomplete=False)

    def test_the_same_line_across_three_blocks_names_them_all(self) -> None:
        line = "Chorus: sing it once again now"
        document = _document(
            [_block(f"body-000{index}", line, order=index) for index in range(1, 4)]
        )
        with self.assertRaises(ReadingRejected) as caught:
            assess_reading(document, incomplete=False)
        self.assertEqual(
            caught.exception.findings[0].block_ids,
            ("body-0001", "body-0002", "body-0003"),
        )

    def test_twice_is_not_a_loop_and_short_refrains_pass(self) -> None:
        document = _document(
            [
                _block("body-0001", "Oh, oh, oh, oh, oh, oh, oh, oh, oh!"),
                _block("body-0002", PROSE + " " + PROSE, order=1),
                _block("special-0001", "* * * * * * * * * * * *", kind="special_passage", order=2),
            ]
        )
        verdict = assess_reading(document, incomplete=False)
        self.assertNotIn("repetition", _names(verdict.findings))


class InkTests(unittest.TestCase):
    def test_an_empty_reading_of_an_inked_page_is_rejected(self) -> None:
        with self.assertRaises(ReadingRejected) as caught:
            assess_reading(_document([]), incomplete=False, image=_lined_image(6))
        self.assertEqual(_names(caught.exception.findings), ["empty_on_ink"])
        self.assertIn("6 lines", str(caught.exception))

    def test_an_empty_reading_of_a_nearly_blank_page_is_kept(self) -> None:
        # Two measured lines are below the floor of three: a page with a
        # running header and a page number, or a stray mark, is not a
        # failed reading. The gate says it is short instead.
        verdict = assess_reading(_document([]), incomplete=False, image=_lined_image(2))
        self.assertEqual(_names(verdict.findings), ["short_for_ink"])

    def test_png_bytes_measure_the_same_as_an_image(self) -> None:
        with self.assertRaises(ReadingRejected):
            assess_reading(
                _document([]), incomplete=False, image=_png_bytes(_lined_image(5))
            )

    def test_a_short_reading_is_kept_and_marked(self) -> None:
        document = _document(
            [
                _block("header-0001", "Chapter One", kind="page_header"),
                _block(
                    "body-0001",
                    "Only a few words.",
                    order=1,
                    lines=["Only a few words."],
                ),
            ]
        )
        verdict = assess_reading(document, incomplete=False, image=_lined_image(10))
        self.assertEqual(_names(verdict.findings), ["short_for_ink"])
        self.assertEqual(verdict.line_count, 10)
        self.assertEqual(len(verdict.document.warnings), 1)
        self.assertIn("about 10 lines", verdict.document.warnings[0])
        self.assertIn("Check it against the photograph", verdict.document.warnings[0])
        self.assertTrue(all(block.needs_review for block in verdict.document.blocks))
        # The original is untouched and the metadata carries no text.
        self.assertFalse(document.blocks[0].needs_review)
        self.assertNotIn("Only a few words", str(verdict.to_dict()))
        self.assertEqual(verdict.to_dict()["measured_line_count"], 10)

    def test_a_reading_of_the_expected_length_is_not_short(self) -> None:
        line_count = 4
        text = (PROSE + " " + PROSE_2)[: CHARACTERS_PER_LINE * line_count]
        document = _document([_block("body-0001", text, lines=[text])])
        verdict = assess_reading(
            document, incomplete=False, image=_lined_image(line_count)
        )
        self.assertEqual(verdict.findings, ())

    def test_an_unmeasurable_image_skips_the_ink_checks(self) -> None:
        verdict = assess_reading(_document([]), incomplete=False, image=b"not a png")
        self.assertIsNone(verdict.line_count)
        self.assertEqual(verdict.findings, ())


class PrintedLinesTests(unittest.TestCase):
    def test_most_paragraphs_without_agreeing_lines_is_a_soft_finding(self) -> None:
        document = _document(
            [
                _block("body-0001", PROSE),
                _block("body-0002", PROSE_2, order=1),
                _block("body-0003", PROSE_3, order=2, lines=[PROSE_3]),
            ]
        )
        verdict = assess_reading(document, incomplete=False)
        self.assertEqual(_names(verdict.findings), ["lines_disagree"])
        self.assertEqual(verdict.findings[0].block_ids, ("body-0001", "body-0002"))
        self.assertIn("2 of 3 paragraphs", verdict.document.warnings[0])
        marked = [block.id for block in verdict.document.blocks if block.needs_review]
        self.assertEqual(marked, ["body-0001", "body-0002"])

    def test_half_or_fewer_is_not_reported(self) -> None:
        document = _document(
            [
                _block("body-0001", PROSE),
                _block("body-0002", PROSE_2, order=1, lines=[PROSE_2]),
            ]
        )
        verdict = assess_reading(document, incomplete=False)
        self.assertEqual(verdict.findings, ())

    def test_the_readers_own_reply_decides_when_it_is_given(self) -> None:
        # The document alone would count all three (no printed lines kept);
        # the reply shows only one paragraph's lines failed to add up.
        extraction = SimpleNamespace(
            body_paragraphs=[
                SimpleNamespace(text="Hello there, world", lines=["Hello", "there,", "world"]),
                SimpleNamespace(text="Second paragraph", lines=["Second", "chapter"]),
                SimpleNamespace(text="Third paragraph", lines=[]),
            ]
        )
        document = _document(
            [
                _block("body-0001", "Hello there, world"),
                _block("body-0002", "Second paragraph", order=1),
                _block("body-0003", "Third paragraph", order=2),
            ]
        )
        verdict = assess_reading(document, incomplete=False, extraction=extraction)
        self.assertEqual(verdict.findings, ())

        extraction.body_paragraphs[0].lines = ["Hello", "world"]
        verdict = assess_reading(document, incomplete=False, extraction=extraction)
        self.assertEqual(_names(verdict.findings), ["lines_disagree"])
        self.assertEqual(verdict.findings[0].block_ids, ("body-0001", "body-0002"))


class SwitchTests(unittest.TestCase):
    def test_the_gate_is_on_unless_switched_off(self) -> None:
        with mock.patch.dict(os.environ, {"MDCS_READING_GATE": ""}):
            self.assertTrue(reading_gate_enabled())
        with mock.patch.dict(os.environ, {"MDCS_READING_GATE": "off"}):
            self.assertFalse(reading_gate_enabled())

    def test_the_second_reader_threshold_defaults_and_parses(self) -> None:
        with mock.patch.dict(os.environ, {"MDCS_SECOND_READER_THRESHOLD": ""}):
            self.assertEqual(second_reader_threshold(), 0.02)
        with mock.patch.dict(os.environ, {"MDCS_SECOND_READER_THRESHOLD": "0.05"}):
            self.assertEqual(second_reader_threshold(), 0.05)
        with mock.patch.dict(os.environ, {"MDCS_SECOND_READER_THRESHOLD": "lots"}):
            self.assertEqual(second_reader_threshold(), 0.02)


# --- the gate inside the provider paths --------------------------------------


class _Extraction:
    """The reader's reply as the OpenAI path sees it: one paragraph of text."""

    def __init__(self, text: str) -> None:
        self.text = text

    @classmethod
    def model_json_schema(cls) -> dict:
        return {"type": "object", "properties": {"text": {"type": "string"}}}


def _document_layout_api():
    def convert(
        extraction, *, page_id, source_sha256, provider, model, prompt_version=None
    ):
        document = _document([_block("body-0001", extraction.text)])
        return document.model_copy(
            update={
                "page_id": page_id,
                "source_sha256": source_sha256,
                "provider": provider,
                "model": model,
                "prompt_version": prompt_version,
            }
        )

    return _Extraction, LayoutDocument, convert


def _response(text: str, *, status: str = "completed") -> SimpleNamespace:
    return SimpleNamespace(
        status=status,
        incomplete_details=SimpleNamespace(reason="max_output_tokens"),
        output_parsed=_Extraction(text) if status == "completed" else None,
        output=[],
        id="resp_1",
        model=vlm.DEFAULT_VLM_MODEL,
        usage={"input_tokens": 1, "output_tokens": 1},
    )


class ProviderPathTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.source = Path(self.directory.name) / "page.png"
        Image.new("RGB", (40, 20), (242, 238, 220)).save(self.source)

    def tearDown(self) -> None:
        self.directory.cleanup()

    def _client(self, *responses):
        return SimpleNamespace(
            responses=SimpleNamespace(parse=mock.Mock(side_effect=list(responses)))
        )

    def test_a_clean_reading_passes_through_with_its_verdict(self) -> None:
        client = self._client(_response(PROSE))
        with mock.patch("mdcs.vlm._layout_api", side_effect=_document_layout_api):
            result = vlm.process_manuscript_vlm(self.source, client=client)
        self.assertEqual(result.document.blocks[0].text, PROSE)
        self.assertEqual(result.metadata()["reading_gate"]["measured_line_count"], 0)
        self.assertEqual(client.responses.parse.call_count, 1)

    def test_a_looping_reading_is_retried_at_high_effort_then_fails(self) -> None:
        looping = ("The road to the mill was under water. " * 3).strip()
        client = self._client(_response(looping), _response(looping))
        with mock.patch("mdcs.vlm._layout_api", side_effect=_document_layout_api):
            with self.assertRaises(vlm.VLMReadingRejectedError) as caught:
                vlm.process_manuscript_vlm(self.source, client=client)
        self.assertEqual(caught.exception.findings[0]["name"], "repetition")
        calls = client.responses.parse.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0].kwargs["reasoning"], {"effort": "low"})
        self.assertEqual(calls[1].kwargs["reasoning"], {"effort": "high"})

    def test_the_high_effort_retry_can_save_the_page(self) -> None:
        looping = ("The road to the mill was under water. " * 3).strip()
        client = self._client(_response(looping), _response(PROSE))
        with mock.patch("mdcs.vlm._layout_api", side_effect=_document_layout_api):
            result = vlm.process_manuscript_vlm(self.source, client=client)
        self.assertEqual(result.document.blocks[0].text, PROSE)
        self.assertEqual(result.reasoning_effort, "high")
        gate = result.metadata()["reading_gate"]
        self.assertTrue(gate["retried_at_high_effort"])
        self.assertIn("repeats", gate["first_attempt"])

    def test_an_incomplete_response_is_retried_once_then_surfaced(self) -> None:
        client = self._client(
            _response("", status="incomplete"), _response("", status="incomplete")
        )
        with mock.patch("mdcs.vlm._layout_api", side_effect=_document_layout_api):
            with self.assertRaises(vlm.VLMIncompleteResponseError):
                vlm.process_manuscript_vlm(self.source, client=client)
        self.assertEqual(client.responses.parse.call_count, 2)

    def test_switched_off_the_gate_lets_a_looping_reading_through(self) -> None:
        looping = ("The road to the mill was under water. " * 3).strip()
        client = self._client(_response(looping))
        with (
            mock.patch.dict(os.environ, {"MDCS_READING_GATE": "off"}),
            mock.patch("mdcs.vlm._layout_api", side_effect=_document_layout_api),
        ):
            result = vlm.process_manuscript_vlm(self.source, client=client)
        self.assertEqual(result.document.blocks[0].text, looping)
        self.assertEqual(result.metadata()["reading_gate"], {})


class RetryLadderTests(unittest.TestCase):
    """One retry on the same service at high effort, then the other services."""

    def _fakes(self, calls: list[tuple[str, str]], *, openai_rejects: int):
        remaining = {"openai": openai_rejects}

        def openai(image_path, **kwargs):
            # The same path serves OpenRouter under its own name; here that
            # host is down, so the ladder is seen reaching Claude.
            name = kwargs.get("provider_name", "openai")
            calls.append((name, kwargs["reasoning_effort"]))
            if name == "openrouter":
                raise vlm.VLMRequestError("openrouter is down")
            if remaining["openai"] > 0:
                remaining["openai"] -= 1
                raise vlm.VLMReadingRejectedError("The reading repeats itself.")
            return mock.sentinel.openai_result

        def claude(image_path, **kwargs):
            calls.append(("claude", kwargs["reasoning_effort"]))
            return mock.sentinel.claude_result

        return openai, claude

    def _run(self, calls, *, openai_rejects, environ=None):
        openai, claude = self._fakes(calls, openai_rejects=openai_rejects)
        with (
            mock.patch.dict(vlm.os.environ, environ or {}),
            mock.patch.object(vlm, "_process_manuscript_openai", openai),
            mock.patch.object(vlm, "_process_manuscript_claude", claude),
            mock.patch.object(vlm, "_provider_is_configured", return_value=True),
            mock.patch.object(vlm, "select_vlm_provider", return_value="openai"),
        ):
            return vlm.process_manuscript_vlm("page.jpg", high_accuracy=True)

    def test_rejected_twice_the_page_goes_to_the_next_service(self) -> None:
        calls: list[tuple[str, str]] = []
        result = self._run(calls, openai_rejects=2)
        self.assertEqual(
            calls,
            [
                ("openai", "medium"),
                ("openai", "high"),
                ("openrouter", "medium"),
                ("claude", "medium"),
            ],
        )
        self.assertIs(result, mock.sentinel.claude_result)

    def test_the_retry_at_high_effort_is_enough_when_it_passes(self) -> None:
        calls: list[tuple[str, str]] = []
        result = self._run(calls, openai_rejects=1)
        self.assertEqual(calls, [("openai", "medium"), ("openai", "high")])
        self.assertIs(result, mock.sentinel.openai_result)

    def test_with_the_gate_off_there_is_no_high_effort_retry(self) -> None:
        calls: list[tuple[str, str]] = []
        result = self._run(
            calls, openai_rejects=2, environ={"MDCS_READING_GATE": "off"}
        )
        self.assertEqual(
            calls,
            [("openai", "medium"), ("openrouter", "medium"), ("claude", "medium")],
        )
        self.assertIs(result, mock.sentinel.claude_result)

    def test_with_failover_off_the_first_verdict_is_surfaced(self) -> None:
        calls: list[tuple[str, str]] = []
        with self.assertRaises(vlm.VLMReadingRejectedError):
            self._run(
                calls, openai_rejects=2, environ={"MDCS_VLM_FALLBACK_PROVIDERS": "none"}
            )
        self.assertEqual(calls, [("openai", "medium"), ("openai", "high")])


# --- the second reader -------------------------------------------------------


class DisagreementTests(unittest.TestCase):
    def test_identical_readings_do_not_differ(self) -> None:
        self.assertEqual(second_reading_disagreement(PROSE, PROSE), 0.0)

    def test_whitespace_does_not_count(self) -> None:
        self.assertEqual(
            second_reading_disagreement(PROSE, PROSE.replace(" ", "\n  ")), 0.0
        )

    def test_one_character_in_a_hundred(self) -> None:
        primary = "a" * 100
        self.assertEqual(second_reading_disagreement(primary, primary[:-1] + "b"), 0.01)

    def test_an_empty_reading_against_text_differs_entirely(self) -> None:
        self.assertEqual(second_reading_disagreement(PROSE, ""), 1.0)
        self.assertEqual(second_reading_disagreement("", ""), 0.0)

    def test_very_long_readings_are_still_compared(self) -> None:
        primary = ("word " * 1200).strip()
        secondary = primary.replace("word", "ward", 60)
        rate = second_reading_disagreement(primary, secondary)
        self.assertGreater(rate, 0.0)
        self.assertLess(rate, 0.05)

    def test_the_other_openai_model_is_the_one_not_used(self) -> None:
        with mock.patch.dict(
            os.environ, {"MDCS_VLM_MODEL": "", "MDCS_HIGH_ACCURACY_VLM_MODEL": ""}
        ):
            self.assertEqual(
                other_openai_model(vlm.HIGH_ACCURACY_VLM_MODEL), vlm.DEFAULT_VLM_MODEL
            )
            self.assertEqual(
                other_openai_model(vlm.DEFAULT_VLM_MODEL), vlm.HIGH_ACCURACY_VLM_MODEL
            )
            self.assertEqual(other_openai_model(None), vlm.HIGH_ACCURACY_VLM_MODEL)


class AnnotationTests(unittest.TestCase):
    def test_below_the_threshold_nothing_changes(self) -> None:
        document = _document([_block("body-0001", PROSE)])
        annotated, flagged = annotate_second_reading(document, rate=0.01, threshold=0.02)
        self.assertFalse(flagged)
        self.assertEqual(annotated, document)

    def test_above_the_threshold_the_page_is_marked_in_plain_words(self) -> None:
        document = _document(
            [
                _block("header-0001", "Chapter One", kind="page_header"),
                _block("body-0001", PROSE, order=1),
                _block("body-0002", PROSE_2, order=2),
            ]
        )
        annotated, flagged = annotate_second_reading(document, rate=0.047, threshold=0.02)
        self.assertTrue(flagged)
        self.assertEqual(
            annotated.warnings,
            ["Two readings of this page differ by 4.7% — check it against the photograph."],
        )
        marked = [block.id for block in annotated.blocks if block.needs_review]
        self.assertEqual(marked, ["body-0001", "body-0002"])


def _fake_result(page: dict, text: str, *, model: str):
    class FakeResult:
        document = layout_from_plain_text(
            page_id=str(page["id"]),
            source_sha256=str(page["sha256"]),
            text=text,
            provider="openai",
            model=model,
        )
        model_requested = model
        model_returned = model
        verification_error = None

        @staticmethod
        def metadata() -> dict:
            return {"provider": "openai", "model_requested": model}

    return FakeResult()


class SecondReaderInBatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.store = ProjectStore(Path(self.directory.name) / "project")
        self.page = self.store.add_uploads(
            [("page.png", _png_bytes(Image.new("RGB", (4, 4), (30, 30, 30))))]
        )["added"][0]
        self.settings = {
            "mode": "Enhanced grayscale",
            "scale": 2.0,
            "rotation": 0,
            "language": "auto",
        }
        self.environ = mock.patch.dict(
            os.environ,
            {
                "MDCS_SECOND_READER": "1",
                "MDCS_SECOND_READER_THRESHOLD": "",
                "MDCS_VLM_MODEL": "",
                "MDCS_HIGH_ACCURACY_VLM_MODEL": "",
            },
        )
        self.environ.start()

    def tearDown(self) -> None:
        self.environ.stop()
        self.directory.cleanup()

    def _reader(self, first_text: str, second):
        calls: list[dict] = []

        def read(image_path, **kwargs):
            calls.append(kwargs)
            if kwargs.get("model") is None:
                return _fake_result(self.page, first_text, model=vlm.HIGH_ACCURACY_VLM_MODEL)
            if isinstance(second, Exception):
                raise second
            return _fake_result(self.page, second, model=kwargs["model"])

        return read, calls

    def test_disagreeing_readings_mark_the_page_and_keep_the_first(self) -> None:
        second_text = PROSE.replace("river", "raven").replace("chapel", "church")
        read, calls = self._reader(PROSE, second_text)
        with mock.patch("mdcs.reading.process_manuscript_vlm", read):
            result = read_pages(self.store, [self.page], self.settings)

        self.assertEqual(result.accurate_count, 1)
        self.assertEqual(result.failures, [])
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1]["provider"], "openai")
        self.assertEqual(calls[1]["model"], vlm.DEFAULT_VLM_MODEL)
        self.assertEqual(calls[1]["language_hint"], "auto")

        saved = self.store.load_layout_extraction(self.page["id"])
        body = [block for block in saved.blocks if block.kind == "body_paragraph"]
        self.assertEqual([block.text for block in body], [PROSE])
        self.assertTrue(all(block.needs_review for block in body))
        self.assertEqual(len(saved.warnings), 1)
        self.assertRegex(
            saved.warnings[0],
            r"^Two readings of this page differ by \d+\.\d% — check it against the photograph\.$",
        )

        metadata = self.store.layout_extraction_metadata(self.page["id"])
        second = metadata["second_reader"]
        self.assertEqual(second["model"], vlm.DEFAULT_VLM_MODEL)
        self.assertGreater(second["disagreement"], 0.02)
        self.assertEqual(second["threshold"], 0.02)
        self.assertTrue(second["flagged"])
        self.assertIsNone(second["error"])
        self.assertNotIn("raven", str(metadata))

    def test_agreeing_readings_leave_the_page_unmarked(self) -> None:
        read, calls = self._reader(PROSE, PROSE)
        with mock.patch("mdcs.reading.process_manuscript_vlm", read):
            read_pages(self.store, [self.page], self.settings)
        saved = self.store.load_layout_extraction(self.page["id"])
        self.assertEqual(saved.warnings, [])
        self.assertFalse(any(block.needs_review for block in saved.blocks))
        second = self.store.layout_extraction_metadata(self.page["id"])["second_reader"]
        self.assertEqual(second["disagreement"], 0.0)
        self.assertFalse(second["flagged"])

    def test_a_failed_second_reading_keeps_the_first_and_says_so(self) -> None:
        read, calls = self._reader(PROSE, vlm.VLMRequestError("service unavailable"))
        with mock.patch("mdcs.reading.process_manuscript_vlm", read):
            result = read_pages(self.store, [self.page], self.settings)
        self.assertEqual(result.accurate_count, 1)
        self.assertEqual(result.failures, [])
        self.assertEqual(len(result.notices), 1)
        self.assertIn("second reading could not be made", result.notices[0])
        saved = self.store.load_layout_extraction(self.page["id"])
        self.assertEqual(saved.warnings, [])
        second = self.store.layout_extraction_metadata(self.page["id"])["second_reader"]
        self.assertIsNone(second["disagreement"])
        self.assertIn("service unavailable", second["error"])

    def test_the_second_reader_is_off_unless_asked_for(self) -> None:
        read, calls = self._reader(PROSE, PROSE)
        with (
            mock.patch.dict(os.environ, {"MDCS_SECOND_READER": ""}),
            mock.patch("mdcs.reading.process_manuscript_vlm", read),
        ):
            read_pages(self.store, [self.page], self.settings)
        self.assertEqual(len(calls), 1)
        metadata = self.store.layout_extraction_metadata(self.page["id"])
        self.assertNotIn("second_reader", metadata)


if __name__ == "__main__":
    unittest.main()
