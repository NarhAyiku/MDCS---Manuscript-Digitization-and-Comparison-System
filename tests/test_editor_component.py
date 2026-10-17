from __future__ import annotations

import unittest

from mdcs.editor_component import (
    MAX_BLOCK_CHARACTERS,
    _EDITOR_CSS,
    _EDITOR_HTML,
    _EDITOR_JS,
    apply_editor_submission,
    editor_data,
)
from mdcs.layout import (
    LayoutBlock,
    LayoutDocument,
    ReadableSuggestion,
    document_fingerprint,
)


def sample_document() -> LayoutDocument:
    return LayoutDocument(
        page_id="page-0001",
        source_sha256="a" * 64,
        extraction_id="extraction-0001",
        provider="openai",
        model="test-model",
        created_at="2026-07-26T00:00:00+00:00",
        blocks=[
            LayoutBlock(
                id="heading",
                kind="page_header",
                order=0,
                text="COSMOLOGY AND RELIGION",
            ),
            LayoutBlock(
                id="paragraph",
                kind="body_paragraph",
                order=1,
                text="Ɔdomankoma created things.",
            ),
            LayoutBlock(
                id="repair",
                kind="overlay_fragment",
                order=2,
                text="Possible repaired wording",
                reconstructed=True,
                needs_review=True,
                accepted=False,
            ),
        ],
        suggestions=[
            ReadableSuggestion(
                id="suggestion-1",
                block_id="paragraph",
                proposed_text="Ɔdomankoma bɔɔ adeɛ.",
                proposed_label="(a)",
                category="visible_correction",
                evidence_basis="close_up_image",
                explanation="A second close-up reading differs.",
            )
        ],
    )


def submission_for(document: LayoutDocument) -> dict[str, object]:
    return {
        "nonce": "save-1",
        "page_id": document.page_id,
        "extraction_id": document.extraction_id,
        "base_fingerprint": document_fingerprint(document),
        "blocks": [
            {
                "id": block.id,
                "kind": block.kind,
                "text": block.text,
                "label": block.label or "",
                "accepted": block.accepted,
            }
            for block in document.blocks
        ],
    }


class EditorDataTests(unittest.TestCase):
    def test_editor_data_keeps_content_as_json_data(self) -> None:
        document = sample_document()
        unsafe = '<img src=x onerror="globalThis.mdcsXss=1"> Ɛyɛ'
        draft = document.model_copy(
            update={
                "blocks": [
                    block.model_copy(
                        update={"text": unsafe if block.id == "paragraph" else block.text}
                    )
                    for block in document.blocks
                ]
            }
        )

        payload = editor_data(
            document,
            draft,
            page_name="page <one>.png",
            dark_mode=True,
        )

        paragraph = next(
            block for block in payload["blocks"] if block["id"] == "paragraph"
        )
        self.assertEqual(paragraph["text"], unsafe)
        self.assertTrue(payload["darkMode"])
        self.assertTrue(payload["serverDirty"])
        self.assertNotIn(unsafe, _EDITOR_HTML)
        self.assertNotIn(unsafe, _EDITOR_JS)
        self.assertNotIn(".innerHTML", _EDITOR_JS)
        self.assertIn("textContent", _EDITOR_JS)

    def test_suggestions_stay_separate_from_canonical_text(self) -> None:
        document = sample_document()
        payload = editor_data(
            document,
            document,
            page_name="page.png",
            dark_mode=False,
        )
        paragraph = next(
            block for block in payload["blocks"] if block["id"] == "paragraph"
        )
        self.assertEqual(paragraph["text"], "Ɔdomankoma created things.")
        self.assertEqual(
            paragraph["suggestions"][0]["text"],
            "Ɔdomankoma bɔɔ adeɛ.",
        )
        self.assertEqual(paragraph["suggestions"][0]["label"], "(a)")

    def test_editor_disables_language_rewriting_and_supports_extended_glyphs(
        self,
    ) -> None:
        for setting in (
            'setAttribute("spellcheck", "false")',
            'setAttribute("autocorrect", "off")',
            'setAttribute("autocapitalize", "off")',
            'setAttribute("translate", "no")',
            'setAttribute("writingsuggestions", "false")',
            'setAttribute("data-gramm", "false")',
        ):
            self.assertIn(setting, _EDITOR_JS)
        self.assertNotIn("editable.spellcheck = true", _EDITOR_JS)
        for character in ("Ɔ", "Ɛ", "Ɖ", "ɖ", "Ƒ", "ƒ", "Ɣ", "ɣ", "Ŋ", "ɲ"):
            self.assertIn(character, _EDITOR_JS)
        self.assertIn("flex-wrap:wrap", _EDITOR_CSS)


class EditorSubmissionTests(unittest.TestCase):
    def test_valid_submission_updates_text_type_label_and_repair_choice(self) -> None:
        document = sample_document()
        submission = submission_for(document)
        blocks = submission["blocks"]
        assert isinstance(blocks, list)
        blocks[1] = {
            **blocks[1],
            "text": "Cafe\u0301 Ɛyɛ",  # decomposed input is normalized
            "kind": "special_passage",
            "label": "(a)",
        }
        blocks[2] = {**blocks[2], "accepted": True}

        updated, nonce = apply_editor_submission(document, submission)

        self.assertEqual(nonce, "save-1")
        paragraph = next(block for block in updated.blocks if block.id == "paragraph")
        repair = next(block for block in updated.blocks if block.id == "repair")
        self.assertEqual(paragraph.text, "Café Ɛyɛ")
        self.assertEqual(paragraph.kind, "special_passage")
        self.assertEqual(paragraph.label, "(a)")
        self.assertTrue(repair.accepted)
        self.assertEqual(updated.provider, "human_review")
        self.assertEqual(
            updated.source_extraction_id,
            document.extraction_id,
        )

    def test_submission_preserves_precomposed_twi_characters(self) -> None:
        document = sample_document()
        submission = submission_for(document)
        blocks = submission["blocks"]
        assert isinstance(blocks, list)
        literal = "Ɔ̀dɔ̃ ɛ̄ ŋ ɖ ɣ ɲ ʃ ʒ ʔ n̩ kʷ t͡ʃ ⁷⁸ “—”"
        blocks[1] = {**blocks[1], "text": literal}

        updated, _ = apply_editor_submission(document, submission)

        self.assertEqual(updated.blocks[1].text, literal)

    def test_unknown_missing_and_duplicate_sections_are_rejected(self) -> None:
        document = sample_document()
        unknown = submission_for(document)
        unknown_blocks = unknown["blocks"]
        assert isinstance(unknown_blocks, list)
        unknown_blocks[0] = {**unknown_blocks[0], "id": "not-a-real-section"}
        with self.assertRaisesRegex(ValueError, "unknown section"):
            apply_editor_submission(document, unknown)

        missing = submission_for(document)
        missing_blocks = missing["blocks"]
        assert isinstance(missing_blocks, list)
        missing["blocks"] = missing_blocks[:-1]
        with self.assertRaisesRegex(ValueError, "missing a document section"):
            apply_editor_submission(document, missing)

        duplicate = submission_for(document)
        duplicate_blocks = duplicate["blocks"]
        assert isinstance(duplicate_blocks, list)
        duplicate_blocks[1] = {**duplicate_blocks[0]}
        with self.assertRaisesRegex(ValueError, "repeats a document section"):
            apply_editor_submission(document, duplicate)

    def test_stale_page_and_invalid_repair_type_are_rejected(self) -> None:
        document = sample_document()
        stale = submission_for(document)
        stale["base_fingerprint"] = "stale"
        with self.assertRaisesRegex(ValueError, "changed while"):
            apply_editor_submission(document, stale)

        changed_repair = submission_for(document)
        changed_blocks = changed_repair["blocks"]
        assert isinstance(changed_blocks, list)
        changed_blocks[2] = {
            **changed_blocks[2],
            "kind": "body_paragraph",
        }
        with self.assertRaisesRegex(ValueError, "repaired fragment"):
            apply_editor_submission(document, changed_repair)

    def test_invalid_and_oversized_text_is_rejected(self) -> None:
        document = sample_document()
        invalid = submission_for(document)
        invalid_blocks = invalid["blocks"]
        assert isinstance(invalid_blocks, list)
        invalid_blocks[1] = {**invalid_blocks[1], "text": "bad\x00text"}
        with self.assertRaisesRegex(ValueError, "invalid character"):
            apply_editor_submission(document, invalid)

        oversized = submission_for(document)
        oversized_blocks = oversized["blocks"]
        assert isinstance(oversized_blocks, list)
        oversized_blocks[1] = {
            **oversized_blocks[1],
            "text": "x" * (MAX_BLOCK_CHARACTERS + 1),
        }
        with self.assertRaisesRegex(ValueError, "too long"):
            apply_editor_submission(document, oversized)


if __name__ == "__main__":
    unittest.main()


class PrintedLineEditingTests(unittest.TestCase):
    """The editor shows a block's printed lines and edits them line by
    line; the text saved is what the lines make, so the two cannot
    disagree and the printed line endings survive the edit."""

    def test_the_payload_carries_lines_emphasis_and_setting(self) -> None:
        from mdcs.layout import EmphasisSpan

        document = sample_document()
        blocks = [
            block.model_copy(
                update={
                    "lines": ["Ɔman no ho asɛm,", "and more."],
                    "text": "Ɔman no ho asɛm, and more.",
                    "emphasis": [EmphasisSpan(text="asɛm", style="italic")],
                    "style": "first-line-indent:yes",
                    "alignment": "justify",
                }
            )
            if block.id == "paragraph"
            else block
            for block in document.blocks
        ]
        document = document.model_copy(update={"blocks": blocks})
        data = editor_data(document, document, page_name="p", dark_mode=False)
        paragraph = next(block for block in data["blocks"] if block["id"] == "paragraph")
        self.assertEqual(paragraph["lines"], ["Ɔman no ho asɛm,", "and more."])
        self.assertEqual(paragraph["emphasis"], [{"text": "asɛm", "style": "italic"}])
        self.assertTrue(paragraph["firstLineIndent"])
        self.assertEqual(paragraph["alignment"], "justify")
        heading = next(block for block in data["blocks"] if block["id"] != "paragraph")
        self.assertIsNone(heading["lines"])

    def test_lines_sent_back_become_the_text_and_are_kept(self) -> None:
        document = sample_document()
        submission = submission_for(document)
        blocks = submission["blocks"]
        assert isinstance(blocks, list)
        blocks[1] = {
            **blocks[1],
            "kind": "body_paragraph",
            "text": "stale text the browser also sent",
            "lines": ["The elders gath-", "ered beneath the tree,", "  ", "and spoke."],
        }
        updated, _ = apply_editor_submission(document, submission)
        paragraph = next(block for block in updated.blocks if block.id == "paragraph")
        self.assertEqual(paragraph.text, "The elders gathered beneath the tree, and spoke.")
        self.assertEqual(
            paragraph.lines, ["The elders gath-", "ered beneath the tree,", "and spoke."]
        )

    def test_a_passage_keeps_its_lines_as_its_text(self) -> None:
        document = sample_document()
        submission = submission_for(document)
        blocks = submission["blocks"]
        assert isinstance(blocks, list)
        blocks[1] = {
            **blocks[1],
            "kind": "special_passage",
            "lines": ["Line one", "Line two"],
        }
        updated, _ = apply_editor_submission(document, submission)
        paragraph = next(block for block in updated.blocks if block.id == "paragraph")
        self.assertEqual(paragraph.text, "Line one\nLine two")
        self.assertEqual(paragraph.lines, ["Line one", "Line two"])

    def test_a_block_edited_whole_drops_lines_it_no_longer_matches(self) -> None:
        document = sample_document()
        blocks = [
            block.model_copy(update={"lines": [block.text]}) if block.id == "paragraph" else block
            for block in document.blocks
        ]
        document = document.model_copy(update={"blocks": blocks})
        submission = submission_for(document)
        raw = submission["blocks"]
        assert isinstance(raw, list)
        raw[1] = {**raw[1], "text": "An entirely different sentence.", "lines": None}
        updated, _ = apply_editor_submission(document, submission)
        paragraph = next(block for block in updated.blocks if block.id == "paragraph")
        self.assertEqual(paragraph.text, "An entirely different sentence.")
        self.assertIsNone(paragraph.lines)

    def test_join_printed_lines_matches_the_browser_rule(self) -> None:
        from mdcs.layout import join_printed_lines

        self.assertEqual(join_printed_lines(["arti-", "cles for the", "Akwasidae."]), "articles for the Akwasidae.")
        self.assertEqual(join_printed_lines(["a well-", "Known case"]), "a well- Known case")
        self.assertEqual(join_printed_lines(["", "one", "  ", "two"]), "one two")
