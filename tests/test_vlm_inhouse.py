"""The in-house reader (dots.mocr on Modal) as the fourth page-reading service."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image

import mdcs.vlm as vlm
from mdcs.layout import ACCURATE_AI_PROVIDERS
from mdcs.vlm import (
    DEFAULT_INHOUSE_READER_APP,
    INHOUSE_PROMPT_VERSION,
    INHOUSE_READER_MODEL,
    VLMConfigurationError,
    VLMIncompleteResponseError,
    VLMParseError,
    VLMRequestError,
    process_manuscript_vlm,
    select_inhouse_reader_app,
    select_vlm_fallback_providers,
    select_vlm_provider,
    vlm_diagnostics,
)

#: Every variable the selection rules read, blanked, so a developer's own
#: keys never decide a test.
_NO_CONFIGURATION = {
    "OPENAI_API_KEY": "",
    "ANTHROPIC_API_KEY": "",
    "GEMINI_API_KEY": "",
    "GOOGLE_API_KEY": "",
    "MDCS_VLM_PROVIDER": "",
    "MDCS_VLM_FALLBACK_PROVIDERS": "",
    "MDCS_INHOUSE_READER_APP": "",
    "MDCS_READING_GATE": "",
}

FRAME = (400, 600)


def canned_dots_response(page_id: str = "page-7") -> dict:
    """What the deployed reader answers for a small printed page."""
    return {
        "page_id": page_id,
        "blocks": [
            {"bbox": [160, 20, 240, 40], "category": "Page-header", "text": "12"},
            {"bbox": [40, 60, 360, 100], "category": "Title", "text": "# Chapter One"},
            {
                "bbox": [40, 120, 360, 300],
                "category": "Text",
                "text": "The first line of the para-\ngraph and the **second** line.",
            },
            {"bbox": [40, 310, 360, 400], "category": "Picture", "text": ""},
            {"bbox": [60, 410, 340, 440], "category": "List-item", "text": "1. An item"},
            {"bbox": [40, 450, 360, 500], "category": "Table", "text": "<table></table>"},
            {"bbox": [40, 520, 360, 560], "category": "Footnote", "text": "1 A note on the text."},
        ],
        "finish_reason": "stop",
        "width": FRAME[0],
        "height": FRAME[1],
        "model": "dots.mocr",
        "model_name": INHOUSE_READER_MODEL,
        "prompt_version": INHOUSE_PROMPT_VERSION,
        "prompt_sha256": "c" * 64,
        "response_id": "chatcmpl-test",
        "parse_error": None,
        "usage": {"input_tokens": 900, "output_tokens": 120, "generation_seconds": 1.5},
    }


class FakeReader:
    """Stands in for ``modal.Cls.from_name(app, "DotsReader")()``."""

    def __init__(self, response=None, *, error: Exception | None = None) -> None:
        self.calls: list[tuple[bytes, str]] = []
        self._response = response
        self._error = error
        self.read_page = SimpleNamespace(remote=self._remote)

    def _remote(self, jpeg: bytes, page_id: str):
        self.calls.append((jpeg, page_id))
        if self._error is not None:
            raise self._error
        return self._response


def sample_page(directory: str) -> Path:
    path = Path(directory) / "page.jpg"
    Image.new("RGB", (40, 60), (242, 238, 220)).save(path)
    return path


class ProviderSelectionTests(unittest.TestCase):
    def test_the_in_house_reader_is_a_supported_provider(self) -> None:
        self.assertIn("inhouse", vlm.VLM_PROVIDERS)
        self.assertIn("inhouse", ACCURATE_AI_PROVIDERS)

    def test_explicit_choice_wins(self) -> None:
        with mock.patch.dict(os.environ, {**_NO_CONFIGURATION, "MDCS_VLM_PROVIDER": "inhouse"}):
            self.assertEqual(select_vlm_provider(secrets={}), "inhouse")
        with mock.patch.dict(os.environ, _NO_CONFIGURATION):
            self.assertEqual(select_vlm_provider("inhouse", secrets={}), "inhouse")

    def test_chosen_when_no_key_but_a_reader_app_is_named(self) -> None:
        with mock.patch.dict(
            os.environ, {**_NO_CONFIGURATION, "MDCS_INHOUSE_READER_APP": "mdcs-reader"}
        ):
            self.assertEqual(select_vlm_provider(secrets={}), "inhouse")

    def test_a_key_still_wins_over_the_reader_app(self) -> None:
        with mock.patch.dict(
            os.environ,
            {
                **_NO_CONFIGURATION,
                "GEMINI_API_KEY": "AIza-test",
                "MDCS_INHOUSE_READER_APP": "mdcs-reader",
            },
        ):
            self.assertEqual(select_vlm_provider(secrets={}), "gemini")

    def test_nothing_configured_still_defaults_to_openai(self) -> None:
        with mock.patch.dict(os.environ, _NO_CONFIGURATION):
            self.assertEqual(select_vlm_provider(secrets={}), "openai")

    def test_reader_app_name_defaults_and_is_overridable(self) -> None:
        with mock.patch.dict(os.environ, _NO_CONFIGURATION):
            self.assertEqual(select_inhouse_reader_app(), DEFAULT_INHOUSE_READER_APP)
            self.assertEqual(select_inhouse_reader_app(" custom "), "custom")
            self.assertFalse(vlm.inhouse_reader_configured())
        with mock.patch.dict(os.environ, {"MDCS_INHOUSE_READER_APP": "my-reader"}):
            self.assertEqual(select_inhouse_reader_app(), "my-reader")
            self.assertTrue(vlm.inhouse_reader_configured())

    def test_the_reader_is_a_fallback_only_when_named(self) -> None:
        with mock.patch.dict(os.environ, _NO_CONFIGURATION):
            self.assertFalse(vlm._provider_is_configured("inhouse", secrets={}))
            self.assertNotIn(
                "inhouse", select_vlm_fallback_providers("openai", secrets={})
            )
        with mock.patch.dict(
            os.environ, {**_NO_CONFIGURATION, "MDCS_INHOUSE_READER_APP": "mdcs-reader"}
        ):
            self.assertTrue(vlm._provider_is_configured("inhouse", secrets={}))
            self.assertIn(
                "inhouse", select_vlm_fallback_providers("openai", secrets={})
            )

    def test_diagnostics_name_the_reader_app(self) -> None:
        with mock.patch.dict(
            os.environ,
            {
                **_NO_CONFIGURATION,
                "MDCS_VLM_PROVIDER": "inhouse",
                "MDCS_INHOUSE_READER_APP": "mdcs-reader",
            },
        ):
            report = vlm_diagnostics(secrets={})
        self.assertEqual(report["provider"], "inhouse")
        self.assertEqual(report["model"], INHOUSE_READER_MODEL)
        self.assertEqual(report["inhouse_reader_app"], "mdcs-reader")
        self.assertTrue(report["ready"])
        self.assertIn("modal deploy mdcs/cloud/reader_app.py", report["message"])


class ReadingTests(unittest.TestCase):
    def _read(self, reader: FakeReader, **kwargs):
        with tempfile.TemporaryDirectory() as directory:
            source = sample_page(directory)
            with mock.patch.dict(os.environ, _NO_CONFIGURATION):
                return process_manuscript_vlm(
                    source, client=reader, provider="inhouse", page_id="page-7", **kwargs
                )

    def test_dots_blocks_become_the_page(self) -> None:
        reader = FakeReader(canned_dots_response())
        with (
            mock.patch.object(
                vlm, "_with_line_geometry", wraps=vlm._with_line_geometry
            ) as geometry,
            mock.patch.object(
                vlm, "_gated_reading", wraps=vlm._gated_reading
            ) as gate,
        ):
            result = self._read(reader)

        # The reader was sent a JPEG of the prepared page, under the page's name.
        (jpeg, page_id), = reader.calls
        self.assertTrue(jpeg.startswith(b"\xff\xd8"))
        self.assertEqual(page_id, "page-7")

        self.assertEqual(result.provider, "inhouse")
        self.assertEqual(result.prompt_version, "dots-mocr-v1")
        self.assertEqual(result.prompt_sha256, "c" * 64)
        self.assertEqual(result.model_requested, INHOUSE_READER_MODEL)
        self.assertEqual(result.model_returned, INHOUSE_READER_MODEL)
        self.assertEqual(result.response_id, "chatcmpl-test")
        self.assertIn("modal_call_seconds", result.usage)
        self.assertEqual(result.usage["input_tokens"], 900)
        self.assertEqual(result.usage["blocks_returned"], 7)
        self.assertEqual(result.usage["blocks_dropped"], 2)

        document = result.document
        self.assertEqual(document.provider, "inhouse")
        kinds = [(block.kind, block.text) for block in document.blocks]
        self.assertEqual(
            kinds,
            [
                ("page_header", "Chapter One"),
                ("body_paragraph", "The first line of the paragraph and the second line."),
                ("body_paragraph", "1. An item"),
                ("footnote", "A note on the text."),
                ("page_number", "12"),
            ],
        )
        title, paragraph, item, footnote, folio = document.blocks
        self.assertEqual(title.role, "title")
        self.assertEqual(
            paragraph.lines,
            ["The first line of the para-", "graph and the second line."],
        )
        self.assertIsNone(item.lines)
        self.assertEqual(footnote.label, "1")
        self.assertEqual(folio.style, "position:top_center")
        self.assertEqual([block.order for block in document.blocks], [0, 1, 2, 3, 4])

        # Pixels in the reader's frame become fractions of the page.
        box = paragraph.bounding_box
        self.assertAlmostEqual(box.x, 40 / FRAME[0])
        self.assertAlmostEqual(box.y, 120 / FRAME[1])
        self.assertAlmostEqual(box.width, 320 / FRAME[0])
        self.assertAlmostEqual(box.height, 180 / FRAME[1])

        warnings = " ".join(document.warnings)
        self.assertIn("1 picture", warnings)
        self.assertIn("1 table", warnings)

        geometry.assert_called_once()
        gate.assert_called_once()
        self.assertIn("findings", result.reading_gate)

    def test_a_cut_short_reply_is_an_incomplete_response(self) -> None:
        response = canned_dots_response()
        response["finish_reason"] = "length"
        with self.assertRaises(VLMIncompleteResponseError):
            self._read(FakeReader(response), reasoning_effort="high")

    def test_an_unreadable_reply_is_a_parse_error(self) -> None:
        response = canned_dots_response()
        response["blocks"] = []
        response["parse_error"] = "The reader's reply was not JSON"
        with self.assertRaises(VLMParseError):
            self._read(FakeReader(response))

    def test_a_connection_failure_is_a_request_error(self) -> None:
        with self.assertRaises(VLMRequestError) as caught:
            self._read(FakeReader(error=ConnectionError("reader unreachable")))
        self.assertIn("reader unreachable", str(caught.exception))
        self.assertFalse(caught.exception.batch_fatal)

    def test_a_missing_modal_package_is_a_configuration_error(self) -> None:
        with mock.patch.dict(sys.modules, {"modal": None}):
            with self.assertRaises(VLMConfigurationError):
                vlm._inhouse_reader("mdcs-reader")


class FailoverTests(unittest.TestCase):
    def test_a_failed_in_house_reading_is_retried_on_openai(self) -> None:
        calls: list[str] = []

        def failing_inhouse(image_path, **kwargs):
            calls.append("inhouse")
            raise VLMRequestError(
                "The in-house reader request failed.",
                reason="ConnectionError: reader unreachable",
            )

        def working_openai(image_path, **kwargs):
            calls.append("openai")
            return mock.sentinel.openai_result

        with (
            mock.patch.dict(os.environ, _NO_CONFIGURATION),
            mock.patch.object(vlm, "_process_manuscript_inhouse", failing_inhouse),
            mock.patch.object(vlm, "_process_manuscript_openai", working_openai),
            mock.patch.object(vlm, "_provider_is_configured", return_value=True),
            mock.patch.object(vlm, "select_vlm_provider", return_value="inhouse"),
        ):
            result = process_manuscript_vlm("page.jpg")
        self.assertEqual(calls, ["inhouse", "openai"])
        self.assertIs(result, mock.sentinel.openai_result)


if __name__ == "__main__":
    unittest.main()
