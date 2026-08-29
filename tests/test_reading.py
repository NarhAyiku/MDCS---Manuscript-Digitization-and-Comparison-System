from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from mdcs.core import OCRResult, ProjectStore
from mdcs.layout import layout_from_plain_text
from mdcs.reading import pages_needing_reading, read_pages
from mdcs.vlm import VLMError

REPO_ROOT = Path(__file__).resolve().parent.parent


def _png_bytes(color: tuple[int, int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _load_read_all_module():
    spec = importlib.util.spec_from_file_location(
        "mdcs_read_all",
        REPO_ROOT / "scripts" / "mdcs_read_all.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ReadingSelectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory()
        self.store = ProjectStore(Path(self.temp_directory.name) / "project")
        added = self.store.add_uploads(
            [
                ("unread.png", _png_bytes((255, 0, 0))),
                ("rough.png", _png_bytes((0, 255, 0))),
                ("accurate.png", _png_bytes((0, 0, 255))),
            ]
        )["added"]
        self.unread, self.rough, self.accurate = added
        self.store.save_layout_extraction(
            layout_from_plain_text(
                page_id=self.rough["id"],
                source_sha256=self.rough["sha256"],
                text="rough draft text",
            )
        )
        self.store.save_layout_extraction(
            layout_from_plain_text(
                page_id=self.accurate["id"],
                source_sha256=self.accurate["sha256"],
                text="accurate ai text",
                provider="openai",
                model="gpt-5.6-sol",
            )
        )

    def tearDown(self) -> None:
        self.temp_directory.cleanup()

    def test_unread_scope_selects_only_pages_without_any_reading(self) -> None:
        selected = pages_needing_reading(self.store, scope="unread")
        self.assertEqual(
            [page["id"] for page in selected],
            [self.unread["id"]],
        )

    def test_default_scope_also_upgrades_rough_only_pages(self) -> None:
        selected = pages_needing_reading(self.store, scope="not-accurate")
        self.assertEqual(
            [page["id"] for page in selected],
            [self.unread["id"], self.rough["id"]],
        )

    def test_all_scope_selects_every_batch_page_in_order(self) -> None:
        selected = pages_needing_reading(self.store, scope="all")
        self.assertEqual(
            [page["id"] for page in selected],
            [self.unread["id"], self.rough["id"], self.accurate["id"]],
        )


class ReadPagesEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory()
        self.store = ProjectStore(Path(self.temp_directory.name) / "project")
        self.settings = {
            "mode": "Enhanced grayscale",
            "scale": 2.0,
            "rotation": 0,
            "language": "eng",
            "page_segmentation_mode": 3,
        }

    def tearDown(self) -> None:
        self.temp_directory.cleanup()

    def test_rough_mode_saves_drafts_and_reports_ordered_progress(self) -> None:
        pages = self.store.add_uploads(
            [
                ("one.png", _png_bytes((10, 10, 10))),
                ("two.png", _png_bytes((20, 20, 20))),
            ]
        )["added"]
        events: list[tuple[float, str | None]] = []
        saved: list[str] = []
        with patch(
            "mdcs.reading.run_tesseract_ocr",
            return_value=OCRResult("Draft text", 75.0, 2, []),
        ):
            result = read_pages(
                self.store,
                pages,
                self.settings,
                reading_mode="rough_local",
                progress=lambda fraction, text: events.append((fraction, text)),
                on_page_saved=lambda page: saved.append(page["id"]),
            )

        self.assertEqual(result.rough_count, 2)
        self.assertEqual(result.failures, [])
        self.assertEqual(saved, [page["id"] for page in pages])
        for page in pages:
            status = self.store.layout_status(page["id"])
            self.assertTrue(status["has_reading"])
            self.assertEqual(status["provider"], "local_tesseract")
        fractions = [fraction for fraction, _ in events]
        self.assertEqual(fractions, sorted(fractions))
        self.assertEqual(fractions[-1], 1.0)

    def test_accurate_reading_of_reencoded_upload_carries_manifest_identity(
        self,
    ) -> None:
        # A HEIC upload is stored re-encoded as JPEG, so the reading
        # pipeline's file hash differs from the manifest digest. The saved
        # extraction must still be accepted and carry the manifest identity
        # (regression: every converted page was rejected with "The
        # structured text does not match this page image." and fell back
        # to a rough draft).
        import pillow_heif

        pillow_heif.register_heif_opener()
        buffer = io.BytesIO()
        Image.new("RGB", (16, 16), (60, 60, 60)).save(buffer, format="HEIF")
        page = self.store.add_uploads(
            [("photo.HEIC", buffer.getvalue())]
        )["added"][0]
        self.assertNotEqual(page["image_file"].rsplit(".", 1)[-1], "heic")

        stored_file_hash = "0" * 64  # deliberately not the manifest digest

        class FakeResult:
            document = layout_from_plain_text(
                page_id=page["id"],
                source_sha256=stored_file_hash,
                text="Accurate AI text",
                provider="openai",
                model="gpt-5.6-sol",
            )

            @staticmethod
            def metadata() -> dict[str, object]:
                return {"provider": "openai"}

        with (
            patch(
                "mdcs.reading.run_tesseract_ocr",
                return_value=OCRResult("Local fallback", 50.0, 2, []),
            ),
            patch(
                "mdcs.reading.process_manuscript_vlm",
                return_value=FakeResult(),
            ),
        ):
            result = read_pages(
                self.store,
                [page],
                self.settings,
                reading_mode="accurate_ai",
            )

        self.assertEqual(result.failures, [])
        self.assertEqual(result.accurate_count, 1)
        status = self.store.layout_status(page["id"])
        self.assertEqual(status["provider"], "openai")
        document = self.store.load_layout_extraction(page["id"])
        self.assertEqual(document.source_sha256, page["sha256"])
        self.assertIn("Accurate AI text", document.blocks[0].text)

    def test_accurate_failure_keeps_previous_ai_reading(self) -> None:
        page = self.store.add_uploads(
            [("page.png", _png_bytes((30, 30, 30)))]
        )["added"][0]
        self.store.save_layout_extraction(
            layout_from_plain_text(
                page_id=page["id"],
                source_sha256=page["sha256"],
                text="Existing AI reading",
                provider="openai",
                model="gpt-5.6-sol",
            )
        )
        with (
            patch("mdcs.reading.time.sleep"),
            patch(
                "mdcs.reading.run_tesseract_ocr",
                return_value=OCRResult("Local fallback", 50.0, 2, []),
            ),
            patch(
                "mdcs.reading.process_manuscript_vlm",
                side_effect=VLMError("service unavailable"),
            ),
        ):
            result = read_pages(
                self.store,
                [page],
                self.settings,
                reading_mode="accurate_ai",
            )

        self.assertEqual(result.accurate_count, 0)
        self.assertEqual(len(result.failures), 1)
        status = self.store.layout_status(page["id"])
        self.assertEqual(status["provider"], "openai")
        document = self.store.load_layout_extraction(page["id"])
        self.assertIn("Existing AI reading", document.blocks[0].text)

    def test_batch_fatal_ai_failure_stops_the_run_and_leaves_pages_unread(
        self,
    ) -> None:
        from mdcs.vlm import VLMRequestError

        pages = self.store.add_uploads(
            [
                ("first.png", _png_bytes((30, 30, 30))),
                ("second.png", _png_bytes((40, 40, 40))),
                ("third.png", _png_bytes((50, 50, 50))),
            ]
        )["added"]
        with (
            patch(
                "mdcs.reading.run_tesseract_ocr",
                return_value=OCRResult("Local fallback", 50.0, 2, []),
            ),
            patch(
                "mdcs.reading.process_manuscript_vlm",
                side_effect=VLMRequestError(
                    "The online page reconstruction request failed.",
                    reason="RateLimitError: You have no credits remaining.",
                    batch_fatal=True,
                ),
            ),
        ):
            result = read_pages(
                self.store,
                pages,
                self.settings,
                reading_mode="accurate_ai",
            )

        self.assertIsNotNone(result.abort_reason)
        self.assertIn("no credits remaining", result.abort_reason)
        # The page that hit the failure keeps its rough fallback so no work
        # is lost, but the pages behind it stay unread rather than being
        # flooded with garbled drafts.
        self.assertEqual(result.fallback_count, 1)
        self.assertEqual(len(result.failures), 3)
        unread = [
            page
            for page in pages
            if not self.store.layout_status(page["id"])["has_reading"]
        ]
        self.assertEqual(len(unread), 2)
        failure_messages = "\n".join(message for _, message in result.failures)
        self.assertIn("no credits remaining", failure_messages)

    def test_transient_ai_failure_does_not_stop_the_run(self) -> None:
        from mdcs.vlm import VLMRequestError

        pages = self.store.add_uploads(
            [
                ("first.png", _png_bytes((30, 30, 30))),
                ("second.png", _png_bytes((40, 40, 40))),
            ]
        )["added"]
        with (
            patch("mdcs.reading.time.sleep") as sleep,
            patch(
                "mdcs.reading.run_tesseract_ocr",
                return_value=OCRResult("Local fallback", 50.0, 2, []),
            ),
            patch(
                "mdcs.reading.process_manuscript_vlm",
                side_effect=VLMRequestError(
                    "The online page reconstruction request failed.",
                    reason="APITimeoutError: Request timed out.",
                    batch_fatal=False,
                ),
            ) as vlm_call,
        ):
            result = read_pages(
                self.store,
                pages,
                self.settings,
                reading_mode="accurate_ai",
            )

        self.assertIsNone(result.abort_reason)
        self.assertEqual(result.fallback_count, 2)
        # Every page exhausted the full retry ladder before falling back.
        from mdcs.reading import _AI_ATTEMPTS_PER_PAGE

        self.assertEqual(
            vlm_call.call_count, len(pages) * _AI_ATTEMPTS_PER_PAGE
        )
        self.assertEqual(
            sleep.call_count, len(pages) * (_AI_ATTEMPTS_PER_PAGE - 1)
        )

    def test_transient_failure_recovers_on_retry(self) -> None:
        from mdcs.vlm import VLMRequestError

        page = self.store.add_uploads(
            [("page.png", _png_bytes((30, 30, 30)))]
        )["added"][0]

        class FakeResult:
            document = layout_from_plain_text(
                page_id=page["id"],
                source_sha256=page["sha256"],
                text="Accurate AI text",
                provider="openai",
                model="gpt-5.6-sol",
            )

            @staticmethod
            def metadata() -> dict[str, object]:
                return {"provider": "openai"}

        with (
            patch("mdcs.reading.time.sleep") as sleep,
            patch(
                "mdcs.reading.run_tesseract_ocr",
                return_value=OCRResult("Local fallback", 50.0, 2, []),
            ),
            patch(
                "mdcs.reading.process_manuscript_vlm",
                side_effect=[
                    VLMRequestError(
                        "The online page reconstruction request failed.",
                        reason="APIConnectionError: Connection error.",
                        batch_fatal=False,
                    ),
                    FakeResult(),
                ],
            ) as vlm_call,
        ):
            result = read_pages(
                self.store,
                [page],
                self.settings,
                reading_mode="accurate_ai",
            )

        self.assertEqual(result.accurate_count, 1)
        self.assertEqual(result.fallback_count, 0)
        self.assertEqual(result.failures, [])
        self.assertEqual(vlm_call.call_count, 2)
        self.assertEqual(sleep.call_count, 1)
        status = self.store.layout_status(page["id"])
        self.assertEqual(status["provider"], "openai")

    def test_unusable_image_failure_is_not_retried(self) -> None:
        from mdcs.vlm import VLMImageError

        page = self.store.add_uploads(
            [("page.png", _png_bytes((30, 30, 30)))]
        )["added"][0]
        with (
            patch("mdcs.reading.time.sleep") as sleep,
            patch(
                "mdcs.reading.run_tesseract_ocr",
                return_value=OCRResult("Local fallback", 50.0, 2, []),
            ),
            patch(
                "mdcs.reading.process_manuscript_vlm",
                side_effect=VLMImageError("The image cannot be prepared."),
            ) as vlm_call,
        ):
            result = read_pages(
                self.store,
                [page],
                self.settings,
                reading_mode="accurate_ai",
            )

        self.assertEqual(result.fallback_count, 1)
        self.assertEqual(vlm_call.call_count, 1)
        self.assertEqual(sleep.call_count, 0)

    def test_batch_fatal_failure_is_not_retried(self) -> None:
        from mdcs.vlm import VLMRequestError

        page = self.store.add_uploads(
            [("page.png", _png_bytes((30, 30, 30)))]
        )["added"][0]
        with (
            patch("mdcs.reading.time.sleep") as sleep,
            patch(
                "mdcs.reading.run_tesseract_ocr",
                return_value=OCRResult("Local fallback", 50.0, 2, []),
            ),
            patch(
                "mdcs.reading.process_manuscript_vlm",
                side_effect=VLMRequestError(
                    "The online page reconstruction request failed.",
                    reason="AuthenticationError: invalid_api_key",
                    batch_fatal=True,
                ),
            ) as vlm_call,
        ):
            result = read_pages(
                self.store,
                [page],
                self.settings,
                reading_mode="accurate_ai",
            )

        self.assertIsNotNone(result.abort_reason)
        self.assertEqual(vlm_call.call_count, 1)
        self.assertEqual(sleep.call_count, 0)


class ReadAllScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory()
        self.project_dir = Path(self.temp_directory.name) / "project"
        self.store = ProjectStore(self.project_dir)
        self.page = self.store.add_uploads(
            [("waiting.png", _png_bytes((40, 40, 40)))]
        )["added"][0]
        self.module = _load_read_all_module()
        self.environ_patcher = patch.dict(
            os.environ,
            {"MDCS_LOAD_DOTENV": "0"},
        )
        self.environ_patcher.start()

    def tearDown(self) -> None:
        self.environ_patcher.stop()
        self.temp_directory.cleanup()

    def _run(self, *argv: str) -> tuple[int, str, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            code = self.module.main([f"--project={self.project_dir}", *argv])
        return code, stdout.getvalue(), stderr.getvalue()

    def test_list_mode_reports_pages_without_processing(self) -> None:
        code, out, _ = self._run("--list")
        self.assertEqual(code, 0)
        self.assertIn("waiting.png", out)
        self.assertIn("no reading yet", out)
        self.assertFalse(
            self.store.layout_status(self.page["id"])["has_reading"]
        )

    def test_accurate_mode_refuses_to_run_without_consent_flag(self) -> None:
        code, _, err = self._run()
        self.assertEqual(code, 2)
        self.assertIn("--send-to-ai", err)
        self.assertFalse(
            self.store.layout_status(self.page["id"])["has_reading"]
        )

    def test_unknown_batch_is_rejected(self) -> None:
        code, _, err = self._run("--batch", "batch-9999", "--list")
        self.assertEqual(code, 2)
        self.assertIn("Unknown batch", err)

    def test_rough_mode_processes_the_waiting_page(self) -> None:
        with (
            patch.object(
                self.module,
                "runtime_diagnostics",
                return_value={"ready": True},
            ),
            patch(
                "mdcs.reading.run_tesseract_ocr",
                return_value=OCRResult("Rough text", 60.0, 2, []),
            ),
        ):
            code, out, _ = self._run("--mode", "rough")

        self.assertEqual(code, 0)
        self.assertIn("1 rough local draft", out)
        self.assertIn("1 of 1 page(s) with a reading", out)
        status = self.store.layout_status(self.page["id"])
        self.assertTrue(status["has_reading"])
        self.assertEqual(status["provider"], "local_tesseract")


if __name__ == "__main__":
    unittest.main()
