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

from mdcs.core import ProjectStore
from mdcs.layout import layout_from_plain_text
from mdcs.reading import pages_needing_reading, read_pages
from mdcs.vlm import VLMError

REPO_ROOT = Path(__file__).resolve().parent.parent


def _png_bytes(color: tuple[int, int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _fake_result(
    page: dict[str, object],
    text: str,
    *,
    source_sha256: str | None = None,
    provider: str = "openai",
):
    """A stand-in for one successful VLMProcessingResult."""

    class FakeResult:
        document = layout_from_plain_text(
            page_id=str(page["id"]),
            source_sha256=source_sha256 or str(page["sha256"]),
            text=text,
            provider=provider,
            model="gpt-5.6-sol",
        )
        verification_error = None

        @staticmethod
        def metadata() -> dict[str, object]:
            return {"provider": provider}

    return FakeResult()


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

    def test_default_scope_also_upgrades_legacy_offline_pages(self) -> None:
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

    def test_a_gemini_reading_counts_as_an_accurate_reading(self) -> None:
        self.store.save_layout_extraction(
            layout_from_plain_text(
                page_id=self.rough["id"],
                source_sha256=self.rough["sha256"],
                text="gemini text",
                provider="gemini",
                model="gemini-3.7-flash",
            )
        )
        selected = pages_needing_reading(self.store, scope="not-accurate")
        self.assertEqual(
            [page["id"] for page in selected], [self.unread["id"]]
        )


class ReadPagesEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory()
        self.store = ProjectStore(Path(self.temp_directory.name) / "project")
        self.settings = {
            "mode": "Enhanced grayscale",
            "scale": 2.0,
            "rotation": 0,
            "language": "auto",
        }

    def tearDown(self) -> None:
        self.temp_directory.cleanup()

    def test_ai_reading_saves_pages_and_reports_ordered_progress(self) -> None:
        pages = self.store.add_uploads(
            [
                ("one.png", _png_bytes((10, 10, 10))),
                ("two.png", _png_bytes((20, 20, 20))),
            ]
        )["added"]
        events: list[tuple[float, str | None]] = []
        saved: list[str] = []

        def fake_read(image_path, *, page_id, **kwargs):
            page = next(item for item in pages if item["id"] == page_id)
            return _fake_result(page, "AI text")

        with patch("mdcs.reading.process_manuscript_vlm", fake_read):
            result = read_pages(
                self.store,
                pages,
                self.settings,
                progress=lambda fraction, text: events.append(
                    (fraction, text)
                ),
                on_page_saved=lambda page: saved.append(page["id"]),
            )

        self.assertEqual(result.accurate_count, 2)
        self.assertEqual(result.failures, [])
        self.assertEqual(saved, [page["id"] for page in pages])
        for page in pages:
            status = self.store.layout_status(page["id"])
            self.assertTrue(status["has_reading"])
            self.assertEqual(status["provider"], "openai")
        fractions = [fraction for fraction, _ in events]
        self.assertEqual(fractions, sorted(fractions))
        self.assertEqual(fractions[-1], 1.0)

    def test_no_local_ocr_artifact_is_written(self) -> None:
        page = self.store.add_uploads(
            [("page.png", _png_bytes((30, 30, 30)))]
        )["added"][0]
        with patch(
            "mdcs.reading.process_manuscript_vlm",
            return_value=_fake_result(page, "AI text"),
        ):
            read_pages(self.store, [page], self.settings)
        self.assertFalse(self.store.ocr_path(page["id"]).exists())

    def test_the_selected_language_reaches_the_vision_request(self) -> None:
        page = self.store.add_uploads(
            [("page.png", _png_bytes((30, 30, 30)))]
        )["added"][0]
        with patch(
            "mdcs.reading.process_manuscript_vlm",
            return_value=_fake_result(page, "AI text"),
        ) as vlm_call:
            read_pages(
                self.store,
                [page],
                {**self.settings, "language": "akan_twi"},
            )
        self.assertEqual(
            vlm_call.call_args.kwargs["language_hint"], "akan_twi"
        )

    def test_accurate_reading_of_reencoded_upload_carries_manifest_identity(
        self,
    ) -> None:
        # A HEIC upload is stored re-encoded as JPEG, so the reading
        # pipeline's file hash differs from the manifest digest. The saved
        # extraction must still be accepted and carry the manifest identity
        # (regression: every converted page was rejected with "The
        # structured text does not match this page image.").
        import pillow_heif

        pillow_heif.register_heif_opener()
        buffer = io.BytesIO()
        Image.new("RGB", (16, 16), (60, 60, 60)).save(buffer, format="HEIF")
        page = self.store.add_uploads(
            [("photo.HEIC", buffer.getvalue())]
        )["added"][0]
        self.assertNotEqual(page["image_file"].rsplit(".", 1)[-1], "heic")

        stored_file_hash = "0" * 64  # deliberately not the manifest digest
        with patch(
            "mdcs.reading.process_manuscript_vlm",
            return_value=_fake_result(
                page, "Accurate AI text", source_sha256=stored_file_hash
            ),
        ):
            result = read_pages(self.store, [page], self.settings)

        self.assertEqual(result.failures, [])
        self.assertEqual(result.accurate_count, 1)
        status = self.store.layout_status(page["id"])
        self.assertEqual(status["provider"], "openai")
        document = self.store.load_layout_extraction(page["id"])
        self.assertEqual(document.source_sha256, page["sha256"])
        self.assertIn("Accurate AI text", document.blocks[0].text)

    def test_failure_keeps_previous_ai_reading(self) -> None:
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
                "mdcs.reading.process_manuscript_vlm",
                side_effect=VLMError("service unavailable"),
            ),
        ):
            result = read_pages(self.store, [page], self.settings)

        self.assertEqual(result.accurate_count, 0)
        self.assertEqual(len(result.failures), 1)
        self.assertIn("previous AI reading was kept", result.failures[0][1])
        status = self.store.layout_status(page["id"])
        self.assertEqual(status["provider"], "openai")
        document = self.store.load_layout_extraction(page["id"])
        self.assertIn("Existing AI reading", document.blocks[0].text)

    def test_a_failed_page_is_left_unread_rather_than_drafted(self) -> None:
        page = self.store.add_uploads(
            [("page.png", _png_bytes((30, 30, 30)))]
        )["added"][0]
        with (
            patch("mdcs.reading.time.sleep"),
            patch(
                "mdcs.reading.process_manuscript_vlm",
                side_effect=VLMError("service unavailable"),
            ),
        ):
            result = read_pages(self.store, [page], self.settings)

        self.assertEqual(result.accurate_count, 0)
        self.assertIn("left unread", result.failures[0][1])
        self.assertFalse(self.store.layout_status(page["id"])["has_reading"])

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
        with patch(
            "mdcs.reading.process_manuscript_vlm",
            side_effect=VLMRequestError(
                "The online page reconstruction request failed.",
                reason="RateLimitError: You have no credits remaining.",
                batch_fatal=True,
            ),
        ):
            result = read_pages(self.store, pages, self.settings)

        self.assertIsNotNone(result.abort_reason)
        self.assertIn("no credits remaining", result.abort_reason)
        # No page gets a draft written over it; every page stays unread and
        # can be read properly once the service is available again.
        self.assertEqual(len(result.failures), 3)
        unread = [
            page
            for page in pages
            if not self.store.layout_status(page["id"])["has_reading"]
        ]
        self.assertEqual(len(unread), 3)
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
                "mdcs.reading.process_manuscript_vlm",
                side_effect=VLMRequestError(
                    "The online page reconstruction request failed.",
                    reason="APITimeoutError: Request timed out.",
                    batch_fatal=False,
                ),
            ) as vlm_call,
        ):
            result = read_pages(self.store, pages, self.settings)

        self.assertIsNone(result.abort_reason)
        self.assertEqual(len(result.failures), 2)
        # Every page exhausted the full retry ladder before being given up.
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
        with (
            patch("mdcs.reading.time.sleep") as sleep,
            patch(
                "mdcs.reading.process_manuscript_vlm",
                side_effect=[
                    VLMRequestError(
                        "The online page reconstruction request failed.",
                        reason="APIConnectionError: Connection error.",
                        batch_fatal=False,
                    ),
                    _fake_result(page, "Accurate AI text"),
                ],
            ) as vlm_call,
        ):
            result = read_pages(self.store, [page], self.settings)

        self.assertEqual(result.accurate_count, 1)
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
                "mdcs.reading.process_manuscript_vlm",
                side_effect=VLMImageError("The image cannot be prepared."),
            ) as vlm_call,
        ):
            result = read_pages(self.store, [page], self.settings)

        self.assertEqual(len(result.failures), 1)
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
                "mdcs.reading.process_manuscript_vlm",
                side_effect=VLMRequestError(
                    "The online page reconstruction request failed.",
                    reason="AuthenticationError: invalid_api_key",
                    batch_fatal=True,
                ),
            ) as vlm_call,
        ):
            result = read_pages(self.store, [page], self.settings)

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

    def test_reading_refuses_to_run_without_consent_flag(self) -> None:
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

    def test_unconfigured_service_stops_before_any_page_is_touched(
        self,
    ) -> None:
        with patch.object(
            self.module,
            "vlm_diagnostics",
            return_value={"ready": False, "message": "No API key."},
        ):
            code, _, err = self._run("--send-to-ai")
        self.assertEqual(code, 2)
        self.assertIn("not configured", err)
        self.assertFalse(
            self.store.layout_status(self.page["id"])["has_reading"]
        )

    def test_authorized_run_reads_the_waiting_page_with_ai(self) -> None:
        with (
            patch.object(
                self.module,
                "vlm_diagnostics",
                return_value={
                    "ready": True,
                    "provider": "openai",
                    "message": "",
                    "fallback_providers": ["claude"],
                },
            ),
            patch(
                "mdcs.reading.process_manuscript_vlm",
                return_value=_fake_result(self.page, "AI text"),
            ),
        ):
            code, out, _ = self._run("--send-to-ai")

        self.assertEqual(code, 0)
        self.assertIn("full-detail AI", out)
        self.assertIn("1 of 1 page(s) with a reading", out)
        status = self.store.layout_status(self.page["id"])
        self.assertTrue(status["has_reading"])
        self.assertEqual(status["provider"], "openai")


if __name__ == "__main__":
    unittest.main()
