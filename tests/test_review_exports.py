from __future__ import annotations

import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from docx import Document

from mdcs.core import ProjectStore
from mdcs.exporters import (
    comparison_report_html,
    pdf_bytes,
    text_bytes,
    word_bytes,
)
from mdcs.review import (
    apply_review_decisions,
    build_review_segments,
    pending_segment_ids,
)


class ComparisonDecisionTests(unittest.TestCase):
    def test_comparison_is_case_and_special_character_sensitive(self) -> None:
        segments = build_review_segments(
            "Ɔ ɛ ŋ",
            "ɔ e n",
        )

        self.assertTrue(any(segment.needs_decision for segment in segments))

    def test_comparison_treats_canonically_equivalent_accents_as_same(
        self,
    ) -> None:
        segments = build_review_segments("Cafe\u0301 Ɛ\u0301", "Café Ɛ́")

        self.assertFalse(any(segment.needs_decision for segment in segments))

    def test_selected_replacement_changes_only_the_matching_span(self) -> None:
        manuscript = "The old phrase appears. The old phrase appears again."
        reference = "The new phrase appears. The old phrase appears again."
        segments = build_review_segments(reference, manuscript)
        changes = [segment for segment in segments if segment.needs_decision]
        self.assertEqual(len(changes), 1)

        final_text = apply_review_decisions(
            segments,
            {changes[0].id: "reference"},
        )

        self.assertEqual(
            final_text,
            "The new phrase appears. The old phrase appears again.",
        )

    def test_insert_delete_and_keep_choices_preserve_exact_text(self) -> None:
        manuscript = "First line.\nManuscript-only words.\nLast line."
        reference = "First line.\nPublished-only words.\nLast line."
        segments = build_review_segments(reference, manuscript)
        changes = [segment for segment in segments if segment.needs_decision]
        self.assertGreaterEqual(len(changes), 1)
        decisions = {segment.id: "manuscript" for segment in changes}
        self.assertEqual(
            apply_review_decisions(segments, decisions),
            manuscript,
        )

    def test_pending_decisions_are_reported_and_required(self) -> None:
        segments = build_review_segments("Book text", "Manuscript text")
        self.assertTrue(pending_segment_ids(segments, {}))
        with self.assertRaises(ValueError):
            apply_review_decisions(segments, {})

    def test_comparison_report_escapes_user_text(self) -> None:
        segments = build_review_segments("<script>alert</script>", "safe")
        changes = [segment for segment in segments if segment.needs_decision]
        report = comparison_report_html(
            segments,
            {segment.id: "reference" for segment in changes},
        )
        self.assertIn("&lt;script&gt;", report)
        self.assertNotIn("<script>alert", report)


class ReviewedVersionTests(unittest.TestCase):
    def test_comparison_choices_survive_a_new_store_instance(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            first_store = ProjectStore(project)
            first_store.save_comparison_review(
                "Manuscript text",
                "Published text",
                {"change-1": "reference", "change-2": "manuscript"},
            )
            reopened = ProjectStore(project).load_comparison_review()
            self.assertIsNotNone(reopened)
            self.assertEqual(
                reopened["decisions"],
                {"change-1": "reference", "change-2": "manuscript"},
            )

    def test_reviewed_version_becomes_stale_when_source_changes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ProjectStore(Path(directory) / "project")
            store.save_comparison_review(
                "Manuscript text",
                "Published text",
                {"change": "reference"},
            )
            store.save_reviewed_manuscript(
                "Final text",
                "Manuscript text",
                "Published text",
                {"change": "reference"},
            )
            current = store.reviewed_manuscript_status(
                "Manuscript text",
                "Published text",
            )
            changed = store.reviewed_manuscript_status(
                "Changed manuscript",
                "Published text",
            )
            self.assertTrue(current["exists"])
            self.assertFalse(current["stale"])
            self.assertTrue(changed["stale"])

    def test_reviewed_version_becomes_stale_when_a_decision_changes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ProjectStore(Path(directory) / "project")
            store.save_comparison_review(
                "Manuscript text",
                "Published text",
                {"change": "reference"},
            )
            store.save_reviewed_manuscript(
                "Published text",
                "Manuscript text",
                "Published text",
                {"change": "reference"},
            )
            store.save_comparison_review(
                "Manuscript text",
                "Published text",
                {"change": "manuscript"},
            )
            status = store.reviewed_manuscript_status(
                "Manuscript text",
                "Published text",
            )
            self.assertTrue(status["stale"])


class ExportTests(unittest.TestCase):
    SAMPLE = "A clean manuscript with Ɛ, Ɔ, Ŋ and a curly apostrophe ’.\n\nSecond paragraph."

    def test_txt_is_utf8(self) -> None:
        self.assertEqual(text_bytes(self.SAMPLE).decode("utf-8"), self.SAMPLE)

    def test_word_document_can_be_reopened(self) -> None:
        data = word_bytes(self.SAMPLE, "Test Manuscript")
        document = Document(io.BytesIO(data))
        all_text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        self.assertIn("Test Manuscript", all_text)
        self.assertIn("Ɛ, Ɔ, Ŋ", all_text)

    def test_pdf_has_valid_header_and_unicode_font(self) -> None:
        data = pdf_bytes(self.SAMPLE, "Test Manuscript")
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertGreater(len(data), 1_000)

    def test_pdf_fails_closed_when_unicode_font_is_unavailable(self) -> None:
        from unittest.mock import patch

        with (
            patch("mdcs.exporters._unicode_font_path", return_value=None),
            self.assertRaisesRegex(RuntimeError, "Unicode font"),
        ):
            pdf_bytes("Ɔ ɛ ŋ ɖ ɣ ɲ ʃ ʒ ʔ")

    def test_the_font_search_looks_past_one_hard_coded_path(self) -> None:
        """The failing runtime had no font at any of the four paths the
        exporter knew. The search now sweeps the font directories a base
        image actually uses (EL-098)."""
        from mdcs.exporters import _FONT_DIRECTORIES, _UNICODE_FONT_NAMES

        self.assertIn("/usr/share/fonts", _FONT_DIRECTORIES)
        self.assertIn("DejaVuSans.ttf", _UNICODE_FONT_NAMES)
        # A Debian image installs the DejaVu fonts under a versioned
        # subdirectory, which is why the sweep is recursive.
        self.assertGreater(len(_FONT_DIRECTORIES), 1)

    def test_a_named_font_wins_over_the_search(self) -> None:
        import os
        import tempfile
        from unittest.mock import patch

        from mdcs.exporters import _unicode_font_path

        with tempfile.TemporaryDirectory() as folder:
            named = Path(folder) / "Whatever.ttf"
            named.write_bytes(b"not really a font, but it is a file")
            with patch.dict(os.environ, {"MDCS_UNICODE_FONT": str(named)}):
                self.assertEqual(_unicode_font_path(), named)

    def test_a_named_font_that_is_not_there_falls_back_to_the_search(
        self,
    ) -> None:
        import os
        from unittest.mock import patch

        from mdcs.exporters import _unicode_font_path

        with patch.dict(
            os.environ, {"MDCS_UNICODE_FONT": "/no/such/font.ttf"}
        ):
            # This machine has one; the point is that a bad override does
            # not turn a working export into a failing one.
            self.assertIsNotNone(_unicode_font_path())

    def test_the_font_failure_says_what_to_do_about_it(self) -> None:
        from mdcs.exporters import missing_unicode_font_message

        message = missing_unicode_font_message()
        self.assertIn("fonts-dejavu", message)
        self.assertIn("MDCS_UNICODE_FONT", message)
        # And it says the Word edition is unharmed, because the reader's
        # next question is whether the whole book is lost.
        self.assertIn("Word", message)

    def test_word_file_is_a_valid_openxml_zip(self) -> None:
        data = word_bytes("Page one.\fPage two.")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertIn("word/document.xml", archive.namelist())


if __name__ == "__main__":
    unittest.main()
