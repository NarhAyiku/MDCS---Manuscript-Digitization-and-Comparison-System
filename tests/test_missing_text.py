from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from mdcs.core import ProjectStore
from mdcs.layout import LayoutBlock, LayoutDocument
from mdcs.missing_text import (
    MissingTextProposal,
    MissingTextSuggestions,
    SuggestionContext,
    gather_suggestion_context,
    suggest_missing_text,
)
from mdcs.vlm import VLMConfigurationError, VLMParseError


def _png_bytes(color: tuple[int, int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _document(
    page_id: str,
    source_sha256: str,
    blocks: list[LayoutBlock],
) -> LayoutDocument:
    return LayoutDocument(
        page_id=page_id,
        source_sha256=source_sha256,
        extraction_id=f"extraction-{page_id}",
        provider="openai",
        model="test-model",
        created_at="2026-07-31T00:00:00+00:00",
        blocks=blocks,
    )


class GatherSuggestionContextTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory()
        self.store = ProjectStore(
            Path(self.temp_directory.name) / "project"
        )
        added = self.store.add_uploads(
            [
                ("one.png", _png_bytes((255, 0, 0))),
                ("two.png", _png_bytes((0, 255, 0))),
                ("three.png", _png_bytes((0, 0, 255))),
            ]
        )["added"]
        self.first, self.middle, self.last = added
        self.store.save_layout_extraction(
            _document(
                self.first["id"],
                self.first["sha256"],
                [
                    LayoutBlock(
                        id="body-paragraph-0001",
                        kind="body_paragraph",
                        order=0,
                        text="alpha beta gamma",
                    )
                ],
            )
        )
        self.store.save_layout_extraction(
            _document(
                self.middle["id"],
                self.middle["sha256"],
                [
                    LayoutBlock(
                        id="body-paragraph-0001",
                        kind="body_paragraph",
                        order=0,
                        text="delta epsilon zeta",
                        needs_review=True,
                        note="tape (occlusion)",
                    ),
                    LayoutBlock(
                        id="footnote-0001",
                        kind="footnote",
                        order=1,
                        text="quoting the lost passage",
                        label="1",
                    ),
                ],
            )
        )
        self.store.save_layout_extraction(
            _document(
                self.last["id"],
                self.last["sha256"],
                [
                    LayoutBlock(
                        id="body-paragraph-0001",
                        kind="body_paragraph",
                        order=0,
                        text="eta theta iota",
                    ),
                    LayoutBlock(
                        id="footnote-0001",
                        kind="footnote",
                        order=1,
                        text="a note on the next page",
                        label="2",
                    ),
                ],
            )
        )

    def tearDown(self) -> None:
        self.temp_directory.cleanup()

    def test_context_collects_page_neighbours_and_footnotes(self) -> None:
        context = gather_suggestion_context(self.store, self.middle["id"])
        self.assertEqual(context.page_name, "two.png")
        self.assertIn("body-paragraph-0001", context.block_ids)
        self.assertIn("footnote-0001", context.block_ids)
        self.assertEqual(
            context.footnotes, ["1 quoting the lost passage"]
        )
        self.assertIn("alpha beta gamma", context.previous_page_text)
        self.assertIn("eta theta iota", context.next_page_text)
        self.assertEqual(
            context.neighbour_footnotes,
            ["(three.png) 2 a note on the next page"],
        )
        # Damage flags travel with the block line so the model knows where
        # text was lost.
        damaged_line = next(
            line
            for line in context.block_lines
            if line.startswith("[body-paragraph-0001]")
        )
        self.assertIn("tape (occlusion)", damaged_line)

    def test_reference_slice_matches_the_selected_page(self) -> None:
        self.store.save_reference(
            "alpha beta gamma delta epsilon zeta eta theta iota"
        )
        context = gather_suggestion_context(self.store, self.middle["id"])
        self.assertIsNotNone(context.reference_slice)
        self.assertIn("delta", context.reference_slice)

    def test_without_reference_the_slice_is_absent(self) -> None:
        context = gather_suggestion_context(self.store, self.middle["id"])
        self.assertIsNone(context.reference_slice)

    def test_unknown_page_is_rejected(self) -> None:
        with self.assertRaises(KeyError):
            gather_suggestion_context(self.store, "missing-page")


def _context() -> SuggestionContext:
    return SuggestionContext(
        page_id="p2",
        page_name="two.png",
        block_lines=[
            "[body-paragraph-0001] (body_paragraph) delta ⟦unclear⟧ zeta",
            "[footnote-0001] (footnote) 1 quoting the lost passage",
        ],
        block_ids=["body-paragraph-0001", "footnote-0001"],
        footnotes=["1 quoting the lost passage"],
    )


def _suggestions() -> MissingTextSuggestions:
    return MissingTextSuggestions(
        page_has_missing_text=True,
        proposals=[
            MissingTextProposal(
                target_block_id="body-paragraph-0001",
                location="middle of the paragraph",
                missing_text="epsilon",
                proposed_block_text="delta epsilon zeta",
                basis="footnote",
                confidence="medium",
                explanation="The footnote quotes the missing word.",
            ),
            MissingTextProposal(
                target_block_id="not-a-real-block",
                insert_after_block_id="body-paragraph-0001",
                location="after the paragraph",
                missing_text="a lost sentence",
                proposed_block_text="whatever",
                basis="reference_text",
                confidence="low",
                explanation="Based on the published edition.",
            ),
            MissingTextProposal(
                insert_after_block_id="not-a-real-block",
                location="somewhere",
                missing_text="another lost sentence",
                basis="surrounding_pages",
                confidence="low",
                explanation="Based on the next page.",
            ),
        ],
        summary="One damaged word and one lost sentence.",
    )


class SuggestMissingTextTests(unittest.TestCase):
    def test_openai_path_returns_validated_proposals(self) -> None:
        captured: dict = {}

        class _Responses:
            def parse(self, **kwargs):
                captured.update(kwargs)
                return SimpleNamespace(
                    status="completed",
                    output_parsed=_suggestions(),
                    model="returned-model",
                )

        client = SimpleNamespace(responses=_Responses())
        result = suggest_missing_text(
            _context(), provider="openai", client=client
        )
        self.assertEqual(result.provider, "openai")
        self.assertEqual(result.model, "returned-model")
        self.assertEqual(len(result.suggestions.proposals), 3)
        # A hallucinated block id is stripped so the editor never
        # mis-targets a section, while a valid insertion point is kept.
        second = result.suggestions.proposals[1]
        self.assertIsNone(second.target_block_id)
        self.assertIsNone(second.proposed_block_text)
        self.assertEqual(
            second.insert_after_block_id, "body-paragraph-0001"
        )
        third = result.suggestions.proposals[2]
        self.assertIsNone(third.insert_after_block_id)
        user_message = captured["input"][1]["content"]
        self.assertIn("quoting the lost passage", user_message)
        self.assertIn("body-paragraph-0001", user_message)

    def test_claude_path_parses_json_response(self) -> None:
        payload = json.dumps(_suggestions().model_dump())

        class _Messages:
            def create(self, **kwargs):
                return SimpleNamespace(
                    stop_reason="end_turn",
                    content=[SimpleNamespace(type="text", text=payload)],
                    model="claude-test",
                )

        client = SimpleNamespace(messages=_Messages())
        result = suggest_missing_text(
            _context(), provider="claude", client=client
        )
        self.assertEqual(result.provider, "claude")
        self.assertEqual(result.model, "claude-test")
        self.assertEqual(len(result.suggestions.proposals), 3)

    def test_claude_invalid_json_fails_after_retries(self) -> None:
        calls = {"count": 0}

        class _Messages:
            def create(self, **kwargs):
                calls["count"] += 1
                return SimpleNamespace(
                    stop_reason="end_turn",
                    content=[
                        SimpleNamespace(type="text", text="not json at all")
                    ],
                    model="claude-test",
                )

        client = SimpleNamespace(messages=_Messages())
        with self.assertRaises(VLMParseError):
            suggest_missing_text(
                _context(), provider="claude", client=client
            )
        self.assertEqual(calls["count"], 3)

    def test_unread_page_is_rejected_before_any_request(self) -> None:
        empty = SuggestionContext(page_id="p1", page_name="one.png")
        with self.assertRaises(VLMConfigurationError):
            suggest_missing_text(empty, provider="openai", client=object())


if __name__ == "__main__":
    unittest.main()
