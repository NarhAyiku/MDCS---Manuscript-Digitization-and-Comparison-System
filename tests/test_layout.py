from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from pydantic import ValidationError

from mdcs.core import OCRResult, ProjectDataError, ProjectStore
from mdcs.layout import (
    BlockReference,
    BoundingBox,
    EmphasisSpan,
    HeaderBlock,
    LayoutDocument,
    ManuscriptPageExtraction,
    OverlayFragment,
    ParagraphBlock,
    ReadableSuggestion,
    apply_document_edits,
    attach_readable_suggestions,
    character_error_rate,
    emphasised_runs,
    extraction_to_document,
    layout_from_plain_text,
    layout_to_plain_text,
)


def sample_png() -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (20, 20), "white").save(output, format="PNG")
    return output.getvalue()


def sample_extraction() -> ManuscriptPageExtraction:
    return ManuscriptPageExtraction(
        schema_version="1",
        page_number="7",
        page_number_position="bottom_center",
        detected_languages=["Akan", "English"],
        page_header=[
            HeaderBlock(
                text="ƆMAN",
                role="section",
                alignment="center",
                bounding_box=None,
                uncertainties=[],
                emphasis=[EmphasisSpan(text="ƆMAN", style="bold")],
            )
        ],
        body_paragraphs=[
            ParagraphBlock(
                text="Ɛ́yɛ ɔ́dɔ. Ŋŋ ⁷ ⁸",
                first_line_indent="yes",
                alignment="justify",
                bounding_box=None,
                uncertainties=[],
                emphasis=[EmphasisSpan(text="ɔ́dɔ", style="italic")],
            )
        ],
        special_passages=[],
        footnotes=[],
        reconstructed_overlay_fragments=[
            OverlayFragment(
                observed_fragment="torn",
                suggested_reconstruction="repaired words",
                evidence_basis="context_only",
                target=BlockReference(section="body_paragraphs", index=0),
                source_boxes=[],
                uncertainties=[],
                requires_human_review=True,
            )
        ],
        reading_order=[
            BlockReference(section="page_header", index=0),
            BlockReference(section="body_paragraphs", index=0),
        ],
        warnings=[],
    )


class LayoutModelTests(unittest.TestCase):
    def test_unicode_is_preserved_and_overlay_is_excluded_until_accepted(self) -> None:
        extraction = sample_extraction()
        document = extraction_to_document(
            extraction,
            page_id="page-1",
            source_sha256="a" * 64,
            model="test",
        )
        text = layout_to_plain_text(document)
        self.assertIn("ƆMAN", text)
        self.assertIn("Ɛ́yɛ ɔ́dɔ. Ŋŋ ⁷ ⁸", text)
        self.assertIn("\n\n7", text)
        self.assertNotIn("repaired words", text)
        page_number = next(
            block for block in document.blocks if block.kind == "page_number"
        )
        self.assertEqual(page_number.text, "7")

        overlay = next(block for block in document.blocks if block.reconstructed)
        corrected = apply_document_edits(
            document,
            {overlay.id: "accepted Ɛ text"},
            {overlay.id: True},
        )
        self.assertIn("accepted Ɛ text", layout_to_plain_text(corrected))

    def test_an_unreviewed_repair_is_rejected(self) -> None:
        """This one still refuses the page, and should.

        A reconstruction the reader invented and marked as needing no human
        eye is a claim about the manuscript that nobody checked — unlike a
        reading order or a bounding box, which are only ever about how the
        page is laid out. Those two used to be refused here as well and are
        now repaired; see ReadingOrderTests and BoundingBoxTests.
        """

        value = sample_extraction().model_dump(mode="json")
        value["reconstructed_overlay_fragments"][0][
            "requires_human_review"
        ] = False
        with self.assertRaises(ValidationError):
            ManuscriptPageExtraction.model_validate(value)

    def test_emphasis_alignment_and_folio_position_are_kept(self) -> None:
        document = extraction_to_document(
            sample_extraction(),
            page_id="page-1",
            source_sha256="a" * 64,
            model="test",
        )
        header = next(b for b in document.blocks if b.kind == "page_header")
        paragraph = next(
            b for b in document.blocks if b.kind == "body_paragraph"
        )
        folio = next(b for b in document.blocks if b.kind == "page_number")
        self.assertEqual(header.alignment, "center")
        self.assertEqual(header.emphasis[0].style, "bold")
        self.assertEqual(paragraph.alignment, "justify")
        self.assertEqual(paragraph.emphasis[0].text, "ɔ́dɔ")
        self.assertEqual(folio.style, "position:bottom_center")
        # A reading saved before the fields existed still validates, plain.
        old = document.model_dump(mode="json")
        for block in old["blocks"]:
            block.pop("emphasis", None)
            block.pop("alignment", None)
        revived = LayoutDocument.model_validate(old)
        self.assertEqual(revived.blocks[0].emphasis, [])
        self.assertIsNone(revived.blocks[0].alignment)

    def test_emphasised_runs_follow_the_spans_and_survive_edits(self) -> None:
        runs = emphasised_runs(
            "In the Sallah case the court, in Tuffuor v. Attorney-General, held.",
            [
                EmphasisSpan(text="Sallah", style="italic"),
                EmphasisSpan(text="Tuffuor v.  Attorney-General", style="italic"),
            ],
        )
        self.assertEqual(
            [(run.text, run.italic) for run in runs],
            [
                ("In the ", False),
                ("Sallah", True),
                (" case the court, in ", False),
                ("Tuffuor v. Attorney-General", True),
                (", held.", False),
            ],
        )
        # A span whose words were edited away styles nothing and loses nothing.
        runs = emphasised_runs(
            "Plain words only.", [EmphasisSpan(text="gone", style="bold")]
        )
        self.assertEqual([run.text for run in runs], ["Plain words only."])
        # Bold italic sets both.
        runs = emphasised_runs(
            "K.K.", [EmphasisSpan(text="K.K.", style="bold_italic")]
        )
        self.assertTrue(runs[0].bold and runs[0].italic)

    def test_character_error_rate_normalizes_combining_accents(self) -> None:
        self.assertEqual(character_error_rate("Ɛ\u0301", "Ɛ́"), 0.0)
        self.assertEqual(character_error_rate("abc", "axc"), 1 / 3)

    def test_readable_suggestions_survive_round_trip_but_not_plain_text(
        self,
    ) -> None:
        document = extraction_to_document(
            sample_extraction(),
            page_id="page-1",
            source_sha256="a" * 64,
            model="test",
        )
        target = next(block for block in document.blocks if not block.reconstructed)
        suggestion = ReadableSuggestion(
            id="suggestion-0001",
            block_id=target.id,
            proposed_text="Ɛ́yɛ Ɔdomankoma ɔ́dɔ. Ŋŋ ⁷ ⁸",
            proposed_label="(a)",
            category="uncertain_reading",
            evidence_basis="close_up_image",
            source_boxes=[
                BoundingBox(x=0.1, y=0.2, width=0.3, height=0.1)
            ],
            explanation="The close-up preserves the Akan characters.",
            requires_human_review=True,
        )

        attached = attach_readable_suggestions(document, [suggestion])
        restored = LayoutDocument.model_validate(
            attached.model_dump(mode="json")
        )

        self.assertEqual(restored.suggestions, [suggestion])
        self.assertNotIn("Ɔdomankoma", layout_to_plain_text(restored))
        self.assertEqual(
            [block.text for block in restored.blocks],
            [block.text for block in document.blocks],
        )

        edited = apply_document_edits(
            restored,
            {target.id: "Human correction"},
        )
        self.assertEqual(edited.suggestions, [suggestion])

    def test_invalid_readable_suggestion_target_and_review_flag_are_rejected(
        self,
    ) -> None:
        document = extraction_to_document(
            sample_extraction(),
            page_id="page-1",
            source_sha256="a" * 64,
            model="test",
        )
        value = {
            "id": "suggestion-0001",
            "block_id": "missing-block",
            "proposed_text": "candidate",
            "category": "visible_correction",
            "evidence_basis": "visible_image",
            "source_boxes": [],
            "explanation": "A proposed reading.",
            "requires_human_review": True,
        }
        suggestion = ReadableSuggestion.model_validate(value)
        with self.assertRaises(ValidationError):
            attach_readable_suggestions(document, [suggestion])

        value["requires_human_review"] = False
        with self.assertRaises(ValidationError):
            ReadableSuggestion.model_validate(value)

        overlay = next(block for block in document.blocks if block.reconstructed)
        value["block_id"] = overlay.id
        value["requires_human_review"] = True
        with self.assertRaises(ValidationError):
            attach_readable_suggestions(
                document,
                [ReadableSuggestion.model_validate(value)],
            )

    def test_duplicate_readable_suggestion_ids_are_rejected(self) -> None:
        document = layout_from_plain_text(
            page_id="page-1",
            source_sha256="a" * 64,
            text="visible words",
        )
        target = document.blocks[0]
        suggestion = ReadableSuggestion(
            id="same-id",
            block_id=target.id,
            proposed_text="first proposal",
            category="editorial_label",
            evidence_basis="model_inference",
            explanation="First proposal.",
        )
        duplicate = suggestion.model_copy(
            update={"proposed_text": "second proposal"}
        )
        with self.assertRaises(ValidationError):
            attach_readable_suggestions(document, [suggestion, duplicate])

    def test_layout_block_verification_fields_are_backward_compatible(
        self,
    ) -> None:
        document = layout_from_plain_text(
            page_id="page-1",
            source_sha256="a" * 64,
            text="visible words",
        )
        self.assertEqual(document.blocks[0].verification_status, "not_checked")
        self.assertIsNone(document.blocks[0].verification_note)


class BoundingBoxTests(unittest.TestCase):
    """A rectangle that overruns the page is trimmed, never fatal.

    Refusing it cost a page of a real book: page 280 of a 1,104-page volume
    came back with a footnote box four hundredths of a page below the
    bottom edge, the whole extraction was thrown away over it, and because
    a book with a gap in it is a draft, the other 1,103 pages were held
    back too (EL-150).
    """

    #: The box exactly as the reader returned it for that page.
    PAGE_280 = {"x": 0.216, "y": 0.97, "width": 0.623, "height": 0.068}

    def test_the_page_that_was_lost_is_read_now(self) -> None:
        """The regression, at the level the failure actually happened: a
        whole page, not a rectangle on its own."""

        value = sample_extraction().model_dump(mode="json")
        value["body_paragraphs"][0]["bounding_box"] = dict(self.PAGE_280)

        page = ManuscriptPageExtraction.model_validate(value)

        self.assertIn("ɔ́dɔ", page.body_paragraphs[0].text)
        box = page.body_paragraphs[0].bounding_box
        self.assertAlmostEqual(box.y + box.height, 1.0, places=9)
        self.assertAlmostEqual(box.height, 0.03, places=9)

    def test_everything_but_the_overrun_is_left_alone(self) -> None:
        """Trimming is not redrawing: only the side that overran moves."""

        box = BoundingBox(**self.PAGE_280)
        self.assertEqual((box.x, box.y, box.width), (0.216, 0.97, 0.623))

    def test_a_box_that_fits_is_untouched(self) -> None:
        for case in (
            {"x": 0.0, "y": 0.0, "width": 1.0, "height": 1.0},
            {"x": 0.2, "y": 0.3, "width": 0.4, "height": 0.4},
        ):
            with self.subTest(**case):
                box = BoundingBox(**case)
                self.assertEqual(box.width, case["width"])
                self.assertEqual(box.height, case["height"])

    def test_the_right_edge_is_trimmed_like_the_bottom(self) -> None:
        box = BoundingBox(x=0.8, y=0.1, width=0.5, height=0.2)
        self.assertAlmostEqual(box.width, 0.2, places=9)
        self.assertEqual(box.height, 0.2)

    def test_a_box_trimmed_away_is_nothing_rather_than_dust(self) -> None:
        """Subtracting floats leaves 5.5e-17 where nought belongs, and the
        facsimile planner skips a box only when a side is ``<= 0``. Dust
        would send it to set a paragraph in a rectangle a quintillionth of
        a page tall."""

        box = BoundingBox(x=1.0, y=1.0, width=0.2, height=0.2)
        self.assertEqual(box.width, 0.0)
        self.assertEqual(box.height, 0.0)

    def test_a_box_is_never_the_reason_a_reading_is_refused(self) -> None:
        """Whatever the reader says about the rectangle, the words stay."""

        for case in (
            {"x": 0.9, "y": 0.9, "width": 1.0, "height": 1.0},
            {"x": 0.0, "y": 0.999, "width": 0.5, "height": 0.5},
            dict(self.PAGE_280),
        ):
            with self.subTest(**case):
                value = sample_extraction().model_dump(mode="json")
                value["body_paragraphs"][0]["bounding_box"] = dict(case)
                page = ManuscriptPageExtraction.model_validate(value)
                box = page.body_paragraphs[0].bounding_box
                self.assertLessEqual(box.x + box.width, 1.0)
                self.assertLessEqual(box.y + box.height, 1.0)
                self.assertIn("ɔ́dɔ", page.body_paragraphs[0].text)


class ReadingOrderTests(unittest.TestCase):
    """The order blocks are read in is repaired, never fatal.

    Demanding it cost two pages of the sourcebook, 88 and 108, to "Reading
    order must include every extracted text block exactly once" — pages
    that had been read, whose list of what-comes-next was an entry short.
    All three pages this system has ever lost died in this class of check
    rather than on their photographs (EL-150, EL-151).
    """

    def page_with_order(self, order: list[dict]) -> ManuscriptPageExtraction:
        value = sample_extraction().model_dump(mode="json")
        value["reading_order"] = order
        return ManuscriptPageExtraction.model_validate(value)

    def every_block(self, page: ManuscriptPageExtraction) -> set:
        return {
            ("page_header", index) for index in range(len(page.page_header))
        } | {
            ("body_paragraphs", index)
            for index in range(len(page.body_paragraphs))
        }

    def order_of(self, page: ManuscriptPageExtraction) -> list:
        return [(ref.section, ref.index) for ref in page.reading_order]

    def test_a_block_the_order_forgot_is_added_rather_than_fatal(self) -> None:
        page = self.page_with_order([{"section": "page_header", "index": 0}])
        self.assertEqual(set(self.order_of(page)), self.every_block(page))
        self.assertIn("ɔ́dɔ", page.body_paragraphs[0].text)

    def test_a_block_named_twice_keeps_its_first_place(self) -> None:
        page = self.page_with_order(
            [
                {"section": "body_paragraphs", "index": 0},
                {"section": "page_header", "index": 0},
                {"section": "body_paragraphs", "index": 0},
            ]
        )
        self.assertEqual(
            self.order_of(page), [("body_paragraphs", 0), ("page_header", 0)]
        )

    def test_a_reference_to_nothing_is_dropped(self) -> None:
        """It would be an IndexError in `extraction_to_document` otherwise,
        which is a worse way to lose the page than the one being fixed."""

        page = self.page_with_order(
            [
                {"section": "page_header", "index": 0},
                {"section": "footnotes", "index": 9},
                {"section": "body_paragraphs", "index": 0},
            ]
        )
        self.assertEqual(set(self.order_of(page)), self.every_block(page))

    def test_an_empty_order_is_rebuilt_whole(self) -> None:
        page = self.page_with_order([])
        self.assertEqual(set(self.order_of(page)), self.every_block(page))

    def test_an_order_that_was_right_is_left_exactly_alone(self) -> None:
        page = self.page_with_order(
            [
                {"section": "page_header", "index": 0},
                {"section": "body_paragraphs", "index": 0},
            ]
        )
        self.assertEqual(
            self.order_of(page), [("page_header", 0), ("body_paragraphs", 0)]
        )
        self.assertEqual(page.warnings, [], "a sound page must say nothing")

    def test_a_repair_is_never_silent(self) -> None:
        """It can move a block — a forgotten paragraph is set after the
        ones that were remembered — so the page says so."""

        for order, expected in (
            ([{"section": "page_header", "index": 0}], "left out"),
            (
                [
                    {"section": "page_header", "index": 0},
                    {"section": "body_paragraphs", "index": 0},
                    {"section": "page_header", "index": 0},
                ],
                "named twice",
            ),
            (
                [
                    {"section": "page_header", "index": 0},
                    {"section": "body_paragraphs", "index": 0},
                    {"section": "footnotes", "index": 4},
                ],
                "not on the page",
            ),
        ):
            with self.subTest(expected):
                page = self.page_with_order(order)
                self.assertEqual(len(page.warnings), 1)
                self.assertIn(expected, page.warnings[0])

    def test_the_page_still_builds_and_keeps_every_word(self) -> None:
        """The level the failure happened at: a whole page, assembled."""

        page = self.page_with_order([{"section": "body_paragraphs", "index": 0}])
        document = extraction_to_document(
            page, page_id="p", source_sha256="0" * 64
        )
        text = layout_to_plain_text(document)
        self.assertIn("ɔ́dɔ", text)
        self.assertIn("ƆMAN", text)


class LayoutPersistenceTests(unittest.TestCase):
    def test_invalid_model_copy_cannot_replace_saved_layout(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ProjectStore(Path(directory) / "project")
            page = store.add_uploads([("page.png", sample_png())])["added"][0]
            baseline = layout_from_plain_text(
                page_id=page["id"],
                source_sha256=page["sha256"],
                text="last valid reading",
            )
            store.save_layout_extraction(baseline)
            invalid_block = baseline.blocks[0].model_copy(
                update={"verification_status": "obsolete_status"}
            )
            invalid_document = baseline.model_copy(
                update={"blocks": [invalid_block]}
            )

            with self.assertRaisesRegex(
                ProjectDataError,
                "existing saved version was left unchanged",
            ):
                store.save_layout_extraction(invalid_document)

            restored = store.load_layout_extraction(page["id"])
            self.assertIsNotNone(restored)
            self.assertEqual(restored.extraction_id, baseline.extraction_id)
            self.assertEqual(restored.blocks[0].text, "last valid reading")
            history = list(
                (store.layout_history_dir / "extracted" / page["id"]).glob(
                    "*.json"
                )
            )
            self.assertEqual(history, [])

    def test_structured_correction_updates_plain_text_and_survives_reopen(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ProjectStore(Path(directory) / "project")
            page = store.add_uploads([("page.png", sample_png())])["added"][0]
            store.save_ocr(
                page["id"],
                OCRResult("local words", 80.0, 2, []),
                {"language": "eng"},
            )
            baseline = layout_from_plain_text(
                page_id=page["id"],
                source_sha256=page["sha256"],
                text="Ɛ local words",
            )
            store.save_layout_extraction(baseline, {"provider": "local"})
            first_block = baseline.blocks[0]
            corrected = apply_document_edits(
                baseline,
                {first_block.id: "Ɔ corrected words"},
            )
            store.save_layout_correction(corrected)

            reopened = ProjectStore(Path(directory) / "project")
            self.assertEqual(
                reopened.effective_text(page["id"]),
                "Ɔ corrected words",
            )
            self.assertIsInstance(
                reopened.load_layout_correction(page["id"]),
                LayoutDocument,
            )
            self.assertFalse(reopened.layout_status(page["id"])["stale"])

    def test_new_extraction_preserves_and_marks_human_work_stale(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ProjectStore(Path(directory) / "project")
            page = store.add_uploads([("page.png", sample_png())])["added"][0]
            first = layout_from_plain_text(
                page_id=page["id"],
                source_sha256=page["sha256"],
                text="first reading",
            )
            store.save_layout_extraction(first)
            correction = apply_document_edits(
                first,
                {first.blocks[0].id: "human words"},
            )
            store.save_layout_correction(correction)
            second = layout_from_plain_text(
                page_id=page["id"],
                source_sha256=page["sha256"],
                text="different reading",
            )
            store.save_layout_extraction(second)

            self.assertEqual(store.effective_text(page["id"]), "human words")
            self.assertTrue(store.layout_status(page["id"])["stale"])
            self.assertEqual(
                layout_to_plain_text(
                    store.first_layout_extraction(page["id"])
                ),
                "first reading",
            )
            history = list(
                (store.layout_history_dir / "extracted" / page["id"]).glob(
                    "*.json"
                )
            )
            self.assertEqual(len(history), 1)


if __name__ == "__main__":
    unittest.main()


class PrintedLinesTests(unittest.TestCase):
    """The reader's printed lines travel with the block only when, joined,
    they are the block's text; otherwise the text alone is kept."""

    def test_lines_that_join_to_the_text_are_kept(self) -> None:
        from mdcs.layout import printed_lines, printed_lines_agree

        self.assertTrue(printed_lines_agree(["Further-", "more the law"], "Furthermore the law"))
        self.assertTrue(printed_lines_agree(["a well-", "known case"], "a well-known case"))
        self.assertFalse(printed_lines_agree(["Further-", "more the"], "Furthermore the law"))
        self.assertFalse(printed_lines_agree([], "anything"))
        self.assertEqual(printed_lines(["one", "  ", "two"], "one two"), ["one", "two"])
        self.assertIsNone(printed_lines(["one", "three"], "one two"))

    def test_the_conversion_carries_agreeing_lines_and_drops_the_rest(self) -> None:
        from mdcs.layout import (
            BlockReference,
            FootnoteBlock,
            ManuscriptPageExtraction,
            ParagraphBlock,
            extraction_to_document,
        )

        extraction = ManuscriptPageExtraction(
            schema_version="1",
            page_number=None,
            page_number_position="unknown",
            detected_languages=["en"],
            page_header=[],
            body_paragraphs=[
                ParagraphBlock(
                    text="Furthermore the law of Ghana", first_line_indent="no",
                    alignment="justify", bounding_box=None, uncertainties=[], emphasis=[],
                    lines=["Further-", "more the law of Ghana"],
                ),
                ParagraphBlock(
                    text="Other concerns of the Courts", first_line_indent="no",
                    alignment="justify", bounding_box=None, uncertainties=[], emphasis=[],
                    lines=["Other concerns", "of the Court"],
                ),
            ],
            special_passages=[],
            footnotes=[
                FootnoteBlock(
                    marker="1", text="See the Courts Act.", bounding_box=None,
                    uncertainties=[], emphasis=[], lines=["See the Courts Act."],
                )
            ],
            reconstructed_overlay_fragments=[],
            reading_order=[
                BlockReference(section="body_paragraphs", index=0),
                BlockReference(section="body_paragraphs", index=1),
                BlockReference(section="footnotes", index=0),
            ],
            warnings=[],
        )
        document = extraction_to_document(extraction, page_id="p", source_sha256="0" * 64)
        by_id = {block.id: block for block in document.blocks}
        self.assertEqual(by_id["body-paragraph-0001"].lines, ["Further-", "more the law of Ghana"])
        self.assertIsNone(by_id["body-paragraph-0002"].lines, "a line that lost a word is not kept")
        self.assertEqual(by_id["footnote-0001"].lines, ["See the Courts Act."])
        # A reading made before the field existed still validates, and so
        # does one stored with the field.
        again = LayoutDocument.model_validate(document.model_dump())
        self.assertEqual(again.blocks[0].lines, document.blocks[0].lines)
        self.assertIsNone(again.geometry)
