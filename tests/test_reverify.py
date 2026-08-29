from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from mdcs.core import ProjectStore
from mdcs.layout import layout_from_plain_text
from mdcs.reverify import (
    pages_needing_reverify,
    reverify_page,
    verification_error,
)
from mdcs.vlm import VLMRequestError


def _png_bytes(color: tuple[int, int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _fake_verification(document):
    return SimpleNamespace(
        document=document,
        report=None,
        model_requested="gpt-5.6-sol",
        model_returned="gpt-5.6-sol",
        reasoning_effort="medium",
        image_detail="original",
        response_id="resp-verify-1",
        request_fingerprint="fp-1",
        prompt_version="mdcs-crop-verification-v4-occurrence-literal",
        prompt_sha256="p" * 64,
        schema_sha256="s" * 64,
        usage={"total_tokens": 321},
        crop_sha256=("c" * 64, "d" * 64),
        summary={"confirmed": 2},
    )


class ReverifyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory()
        self.store = ProjectStore(Path(self.temp_directory.name) / "project")
        added = self.store.add_uploads(
            [
                ("verified.png", _png_bytes((10, 10, 10))),
                ("failed.png", _png_bytes((20, 20, 20))),
                ("rough.png", _png_bytes((30, 30, 30))),
            ]
        )["added"]
        self.verified, self.failed, self.rough = added

        self.store.save_layout_extraction(
            layout_from_plain_text(
                page_id=self.verified["id"],
                source_sha256=self.verified["sha256"],
                text="Verified page",
                provider="openai",
                model="gpt-5.6-sol",
            ),
            {"provider": "openai", "verification": {"error": None, "crop_count": 3}},
        )
        self.store.save_layout_extraction(
            layout_from_plain_text(
                page_id=self.failed["id"],
                source_sha256=self.failed["sha256"],
                text="Flagged page",
                provider="openai",
                model="gpt-5.6-sol",
            ),
            {
                "provider": "openai",
                "model_requested": "gpt-5.6-sol",
                "reasoning_effort": "medium",
                "image_detail": "original",
                "image_settings": {"rotation": 0},
                "verification": {
                    "error": "The independent close-up verification request failed (APITimeoutError).",
                    "crop_count": 0,
                },
            },
        )
        self.store.save_layout_extraction(
            layout_from_plain_text(
                page_id=self.rough["id"],
                source_sha256=self.rough["sha256"],
                text="Rough page",
            )
        )

    def tearDown(self) -> None:
        self.temp_directory.cleanup()

    def test_selection_only_includes_ai_pages_with_failed_checks(self) -> None:
        selected = pages_needing_reverify(self.store)
        self.assertEqual(
            [page["id"] for page in selected],
            [self.failed["id"]],
        )
        self.assertIsNone(verification_error(self.store, self.verified["id"]))
        self.assertIn(
            "APITimeoutError",
            verification_error(self.store, self.failed["id"]),
        )

    def test_successful_retry_updates_only_the_verification_record(self) -> None:
        before = self.store.load_layout_extraction(self.failed["id"])
        outcome = reverify_page(
            self.store,
            self.failed["id"],
            verify=lambda *args, **kwargs: _fake_verification(before),
        )

        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["crop_count"], 2)
        raw = json.loads(
            self.store.layout_extracted_path(self.failed["id"]).read_text()
        )
        verification = raw["metadata"]["verification"]
        self.assertIsNone(verification["error"])
        self.assertEqual(verification["crop_count"], 2)
        self.assertTrue(verification["retried"])
        self.assertEqual(verification["summary"], {"confirmed": 2})
        after = self.store.load_layout_extraction(self.failed["id"])
        self.assertEqual(after.blocks[0].text, before.blocks[0].text)
        self.assertEqual(pages_needing_reverify(self.store), [])

    def test_failed_retry_leaves_the_saved_artifact_untouched(self) -> None:
        original = self.store.layout_extracted_path(self.failed["id"]).read_text()
        calls = []

        def failing_verify(*args, **kwargs):
            calls.append(1)
            raise VLMRequestError("still down")

        outcome = reverify_page(
            self.store,
            self.failed["id"],
            attempts=2,
            verify=failing_verify,
        )

        self.assertFalse(outcome["ok"])
        self.assertEqual(len(calls), 2)
        self.assertIn("still down", outcome["error"])
        self.assertEqual(
            self.store.layout_extracted_path(self.failed["id"]).read_text(),
            original,
        )
        self.assertEqual(
            [page["id"] for page in pages_needing_reverify(self.store)],
            [self.failed["id"]],
        )

    def test_page_without_ai_reading_is_rejected(self) -> None:
        outcome = reverify_page(
            self.store,
            self.rough["id"],
            verify=lambda *args, **kwargs: self.fail("must not be called"),
        )
        self.assertFalse(outcome["ok"])
        self.assertIn("no saved AI reading", outcome["error"])


class ReverifyScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        import importlib.util

        self.temp_directory = tempfile.TemporaryDirectory()
        self.project_dir = Path(self.temp_directory.name) / "project"
        self.store = ProjectStore(self.project_dir)
        page = self.store.add_uploads(
            [("flagged.png", _png_bytes((40, 40, 40)))]
        )["added"][0]
        self.store.save_layout_extraction(
            layout_from_plain_text(
                page_id=page["id"],
                source_sha256=page["sha256"],
                text="Flagged page",
                provider="openai",
                model="gpt-5.6-sol",
            ),
            {
                "provider": "openai",
                "verification": {"error": "failed", "crop_count": 0},
            },
        )
        self.page = page
        spec = importlib.util.spec_from_file_location(
            "mdcs_reverify",
            Path(__file__).resolve().parent.parent / "scripts" / "mdcs_reverify.py",
        )
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        import os

        self.environ_patcher = patch.dict(os.environ, {"MDCS_LOAD_DOTENV": "0"})
        self.environ_patcher.start()

    def tearDown(self) -> None:
        self.environ_patcher.stop()
        self.temp_directory.cleanup()

    def _run(self, *argv: str) -> tuple[int, str, str]:
        import contextlib

        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            code = self.module.main([f"--project={self.project_dir}", *argv])
        return code, stdout.getvalue(), stderr.getvalue()

    def test_list_reports_flagged_pages_without_contacting_the_service(self) -> None:
        code, out, _ = self._run("--list")
        self.assertEqual(code, 0)
        self.assertIn("flagged.png", out)

    def test_refuses_to_run_without_consent_flag(self) -> None:
        code, _, err = self._run()
        self.assertEqual(code, 2)
        self.assertIn("--send-to-ai", err)


if __name__ == "__main__":
    unittest.main()
