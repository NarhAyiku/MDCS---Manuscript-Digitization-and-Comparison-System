"""The reader must silently retry a failed page on the other AI services."""

from __future__ import annotations

import unittest
from unittest import mock

import mdcs.vlm as vlm


class ProviderFallbackTests(unittest.TestCase):
    """With every service configured the chain runs in ``VLM_PROVIDERS``
    order: OpenRouter (the OpenAI path under its own name) comes first."""

    def test_openai_failure_retries_on_claude(self) -> None:
        calls: list[str] = []

        def failing_openai(image_path, **kwargs):
            calls.append(kwargs.get("provider_name", "openai"))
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
        self.assertEqual(calls, ["openai", "openrouter", "claude"])
        self.assertIs(result, mock.sentinel.claude_result)

    def test_claude_failure_falls_through_to_gemini(self) -> None:
        calls: list[str] = []

        def failing(name):
            def call(image_path, **kwargs):
                calls.append(kwargs.get("provider_name", name))
                raise vlm.VLMRequestError(f"{name} is down")

            return call

        def working_gemini(image_path, **kwargs):
            calls.append("gemini")
            return mock.sentinel.gemini_result

        with (
            mock.patch.object(
                vlm, "_process_manuscript_openai", failing("openai")
            ),
            mock.patch.object(
                vlm, "_process_manuscript_claude", failing("claude")
            ),
            mock.patch.object(vlm, "_process_manuscript_gemini", working_gemini),
            mock.patch.object(vlm, "_provider_is_configured", return_value=True),
            mock.patch.object(vlm, "select_vlm_provider", return_value="openai"),
        ):
            result = vlm.process_manuscript_vlm("page.jpg")
        self.assertEqual(calls, ["openai", "openrouter", "claude", "gemini"])
        self.assertIs(result, mock.sentinel.gemini_result)

    def test_the_configured_order_decides_which_service_is_tried_first(
        self,
    ) -> None:
        calls: list[str] = []

        def failing_openai(image_path, **kwargs):
            calls.append("openai")
            raise vlm.VLMRequestError("service unavailable")

        def working_gemini(image_path, **kwargs):
            calls.append("gemini")
            return mock.sentinel.gemini_result

        with (
            mock.patch.dict(
                vlm.os.environ, {"MDCS_VLM_FALLBACK_PROVIDERS": "gemini"}
            ),
            mock.patch.object(vlm, "_process_manuscript_openai", failing_openai),
            mock.patch.object(vlm, "_process_manuscript_gemini", working_gemini),
            mock.patch.object(vlm, "_provider_is_configured", return_value=True),
            mock.patch.object(vlm, "select_vlm_provider", return_value="openai"),
        ):
            result = vlm.process_manuscript_vlm("page.jpg")
        self.assertEqual(calls, ["openai", "gemini"])
        self.assertIs(result, mock.sentinel.gemini_result)

    def test_failover_can_be_switched_off(self) -> None:
        calls: list[str] = []

        def failing_openai(image_path, **kwargs):
            calls.append("openai")
            raise vlm.VLMRequestError("service unavailable")

        with (
            mock.patch.dict(
                vlm.os.environ, {"MDCS_VLM_FALLBACK_PROVIDERS": "none"}
            ),
            mock.patch.object(vlm, "_process_manuscript_openai", failing_openai),
            mock.patch.object(vlm, "_provider_is_configured", return_value=True),
            mock.patch.object(vlm, "select_vlm_provider", return_value="openai"),
        ):
            with self.assertRaises(vlm.VLMRequestError):
                vlm.process_manuscript_vlm("page.jpg")
        self.assertEqual(calls, ["openai"])

    def test_all_failing_surfaces_the_first_error(self) -> None:
        def failing(image_path, **kwargs):
            raise vlm.VLMRequestError("down")

        def later_failure(image_path, **kwargs):
            raise vlm.VLMParseError("a less useful error")

        with (
            mock.patch.object(vlm, "_process_manuscript_openai", failing),
            mock.patch.object(vlm, "_process_manuscript_claude", later_failure),
            mock.patch.object(vlm, "_process_manuscript_gemini", later_failure),
            mock.patch.object(vlm, "_provider_is_configured", return_value=True),
            mock.patch.object(vlm, "select_vlm_provider", return_value="openai"),
        ):
            with self.assertRaises(vlm.VLMRequestError):
                vlm.process_manuscript_vlm("page.jpg")

    def test_no_retry_when_no_other_service_is_configured(self) -> None:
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
