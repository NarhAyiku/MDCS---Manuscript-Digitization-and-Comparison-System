"""The reader must silently retry a failed page on the other AI service."""

from __future__ import annotations

import unittest
from unittest import mock

import mdcs.vlm as vlm


class ProviderFallbackTests(unittest.TestCase):
    def test_openai_failure_retries_on_claude(self) -> None:
        calls: list[str] = []

        def failing_openai(image_path, **kwargs):
            calls.append("openai")
            raise vlm.VLMRequestError("service unavailable")

        def working_claude(image_path, **kwargs):
            calls.append("claude")
            return mock.sentinel.claude_result

        with (
            mock.patch.object(vlm, "_process_manuscript_openai", failing_openai),
            mock.patch.object(vlm, "_process_manuscript_claude", working_claude),
            mock.patch.object(vlm, "_provider_is_configured", return_value=True),
            mock.patch.object(vlm, "select_vlm_provider", return_value="openai"),
        ):
            result = vlm.process_manuscript_vlm("page.jpg")
        self.assertEqual(calls, ["openai", "claude"])
        self.assertIs(result, mock.sentinel.claude_result)

    def test_both_failing_surfaces_the_first_error(self) -> None:
        def failing(image_path, **kwargs):
            raise vlm.VLMRequestError("down")

        with (
            mock.patch.object(vlm, "_process_manuscript_openai", failing),
            mock.patch.object(vlm, "_process_manuscript_claude", failing),
            mock.patch.object(vlm, "_provider_is_configured", return_value=True),
            mock.patch.object(vlm, "select_vlm_provider", return_value="openai"),
        ):
            with self.assertRaises(vlm.VLMRequestError):
                vlm.process_manuscript_vlm("page.jpg")

    def test_no_retry_when_other_service_is_not_configured(self) -> None:
        calls: list[str] = []

        def failing_openai(image_path, **kwargs):
            calls.append("openai")
            raise vlm.VLMRequestError("service unavailable")

        with (
            mock.patch.object(vlm, "_process_manuscript_openai", failing_openai),
            mock.patch.object(vlm, "_provider_is_configured", return_value=False),
            mock.patch.object(vlm, "select_vlm_provider", return_value="openai"),
        ):
            with self.assertRaises(vlm.VLMRequestError):
                vlm.process_manuscript_vlm("page.jpg")
        self.assertEqual(calls, ["openai"])

    def test_bad_photograph_is_not_retried(self) -> None:
        calls: list[str] = []

        def image_error(image_path, **kwargs):
            calls.append("openai")
            raise vlm.VLMImageError("The manuscript image does not exist.")

        with (
            mock.patch.object(vlm, "_process_manuscript_openai", image_error),
            mock.patch.object(vlm, "_provider_is_configured", return_value=True),
            mock.patch.object(vlm, "select_vlm_provider", return_value="openai"),
        ):
            with self.assertRaises(vlm.VLMImageError):
                vlm.process_manuscript_vlm("page.jpg")
        self.assertEqual(calls, ["openai"])


if __name__ == "__main__":
    unittest.main()
