from __future__ import annotations

import json
import os
import tempfile
import unittest
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image
from streamlit.testing.v1 import AppTest

from mdcs.core import OCRResult, ProjectStore
from mdcs.layout import (
    LayoutBlock,
    LayoutDocument,
    ReadableSuggestion,
    document_fingerprint,
)
from mdcs.vlm import VLMRequestError


def sample_png(color: str = "white") -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (80, 80), color).save(buffer, format="PNG")
    return buffer.getvalue()


class StreamlitSmokeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dotenv_patcher = patch.dict(
            os.environ,
            # These workspace tests start past the landing pages; the landing
            # itself is exercised in tests/test_landing.py.
            {"MDCS_LOAD_DOTENV": "0", "MDCS_SKIP_LANDING": "1"},
        )
        self.dotenv_patcher.start()

    def tearDown(self) -> None:
        self.dotenv_patcher.stop()

    def test_all_empty_project_sections_render_without_exceptions(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            with patch.dict(
                os.environ,
                {"MDCS_PROJECT_DIR": project_directory},
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()
                self.assertEqual(list(app.exception), [])
                self.assertEqual(app.title[0].value, "Overview")

                for section, title in {
                    "Import & Review": "Import & Review",
                    "Compare & Review": "Compare & Review",
                    "Export": "Export",
                }.items():
                    app.sidebar.radio[0].set_value(section)
                    app.run()
                    self.assertEqual(
                        list(app.exception),
                        [],
                        f"{section} raised an exception",
                    )
                    self.assertEqual(app.title[0].value, title)
                    if section == "Import & Review":
                        button_labels = {button.label for button in app.button}
                        self.assertIn("Read Accurately with AI", button_labels)
                        self.assertIn(
                            "Create Rough Local Draft",
                            button_labels,
                        )
                        self.assertTrue(
                            any(
                                warning.value.startswith(
                                    "Accurate reading is not configured"
                                )
                                for warning in app.warning
                            )
                        )
                        self.assertFalse(
                            any(
                                "OpenAI" in warning.value
                                for warning in app.warning
                            )
                        )

                app.session_state["pending_navigation"] = "Overview"
                app.run()
                self.assertEqual(app.sidebar.radio[0].value, "Overview")
                self.assertEqual(app.title[0].value, "Overview")
                app.sidebar.toggle[0].set_value(True)
                app.run()
                self.assertEqual(list(app.exception), [])
                self.assertTrue(app.sidebar.toggle[0].value)

    def test_overview_workflow_buttons_open_the_respective_pages(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            with patch.dict(
                os.environ,
                {"MDCS_PROJECT_DIR": project_directory},
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()
                destinations = {
                    "Import pages": "Import & Review",
                    "Check every character": "Import & Review",
                    "Compare versions": "Compare & Review",
                    "Download copies": "Export",
                }

                for label, destination in destinations.items():
                    app.sidebar.radio[0].set_value("Overview")
                    app.run()
                    workflow_button = next(
                        button
                        for button in app.button
                        if button.label == label
                    )
                    workflow_button.click()
                    app.run()
                    self.assertEqual(list(app.exception), [])
                    self.assertEqual(app.sidebar.radio[0].value, destination)
                    self.assertEqual(app.title[0].value, destination)

    def test_new_batch_starts_empty_and_can_switch_back_to_batch_one(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            original_page = store.add_uploads(
                [("existing.png", sample_png())]
            )["added"][0]
            with patch.dict(
                os.environ,
                {"MDCS_PROJECT_DIR": project_directory},
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()
                new_batch = next(
                    button
                    for button in app.sidebar.button
                    if button.label == "＋ New Batch"
                )
                new_batch.click()
                app.run()

                self.assertEqual(list(app.exception), [])
                self.assertEqual(app.title[0].value, "Import & Review")
                self.assertEqual(store.active_batch()["name"], "Batch 2")
                self.assertEqual(store.pages(), [])
                self.assertEqual(len(store.batches()), 2)

                app.sidebar.selectbox[0].set_value("batch-0001")
                app.run()

                self.assertEqual(list(app.exception), [])
                self.assertEqual(store.active_batch()["name"], "Batch 1")
                self.assertEqual(
                    [page["id"] for page in store.pages()],
                    [original_page["id"]],
                )

    def test_batch_deletion_is_confirmed_and_blocked_for_a_single_batch(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            kept_page = store.add_uploads([("kept.png", sample_png())])[
                "added"
            ][0]
            store.create_batch()
            doomed_page = store.add_uploads(
                [("doomed.png", sample_png("black"))]
            )["added"][0]
            doomed_raw = store.raw_path(doomed_page["id"])

            with patch.dict(
                os.environ,
                {"MDCS_PROJECT_DIR": project_directory},
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()
                self.assertEqual(list(app.exception), [])

                confirm = next(
                    button
                    for button in app.button
                    if button.label == "Delete this batch"
                )
                # The confirmation checkbox must be ticked first.
                confirm.click()
                app.run()
                self.assertEqual(list(app.exception), [])
                self.assertEqual(len(store.batches()), 2)
                self.assertTrue(doomed_raw.exists())

                checkbox = next(
                    box
                    for box in app.checkbox
                    if box.label == "I want to delete Batch 2"
                )
                checkbox.set_value(True)
                app.run()
                next(
                    button
                    for button in app.button
                    if button.label == "Delete this batch"
                ).click()
                app.run()

                self.assertEqual(list(app.exception), [])
                self.assertEqual(
                    [batch["id"] for batch in store.batches()],
                    ["batch-0001"],
                )
                self.assertEqual(store.active_batch_id(), "batch-0001")
                self.assertEqual(
                    [page["id"] for page in store.pages()],
                    [kept_page["id"]],
                )
                self.assertFalse(doomed_raw.exists())
                self.assertTrue(
                    any(
                        "Batch 2 was deleted" in message.value
                        for message in app.sidebar.success
                    )
                )
                recovered = list(store.deleted_batches_dir.glob("batch-0002-*"))
                self.assertEqual(len(recovered), 1)
                self.assertTrue(
                    (recovered[0] / "deleted_batch.json").exists()
                )

                # The last remaining batch survives a delete attempt. The
                # sidebar control is disabled in the browser, so this asserts
                # the store-level guard and its recoverable in-app error.
                next(
                    box
                    for box in app.checkbox
                    if box.label == "I want to delete Batch 1"
                ).set_value(True)
                app.run()
                next(
                    button
                    for button in app.button
                    if button.label == "Delete this batch"
                ).click()
                app.run()

                self.assertEqual(list(app.exception), [])
                self.assertEqual(
                    [batch["id"] for batch in store.batches()],
                    ["batch-0001"],
                )
                self.assertEqual(
                    [page["id"] for page in store.pages()],
                    [kept_page["id"]],
                )
                self.assertTrue(store.raw_path(kept_page["id"]).exists())
                self.assertTrue(
                    any(
                        "only batch" in message.value
                        for message in app.sidebar.error
                    )
                )

    def test_page_removal_is_confirmed_recoverable_and_restorable(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            page = store.add_uploads(
                [("mistake.png", sample_png())]
            )["added"][0]
            store.save_ocr(
                page["id"],
                OCRResult("Text to preserve", 90.0, 3, []),
                {"language": "eng"},
            )
            raw_path = store.raw_path(page["id"])
            with patch.dict(
                os.environ,
                {"MDCS_PROJECT_DIR": project_directory},
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()
                app.sidebar.radio[0].set_value("Import & Review")
                app.run()

                confirmation = next(
                    checkbox
                    for checkbox in app.checkbox
                    if checkbox.label.startswith("I want to remove ")
                )
                confirmation.set_value(True)
                app.run()
                remove_button = next(
                    button
                    for button in app.button
                    if button.label == "Remove this page"
                )
                self.assertFalse(remove_button.disabled)
                remove_button.click()
                app.run()

                self.assertEqual(list(app.exception), [])
                self.assertEqual(store.pages(), [])
                self.assertEqual(
                    [removed["id"] for removed in store.archived_pages()],
                    [page["id"]],
                )
                self.assertTrue(raw_path.exists())
                self.assertTrue(
                    any(
                        "Removed pages" in expander.label
                        for expander in app.expander
                    )
                )

                restore_app = AppTest.from_file(
                    "app.py",
                    default_timeout=30,
                ).run()
                restore_app.sidebar.radio[0].set_value("Import & Review")
                restore_app.run()
                restore_button = next(
                    button
                    for button in restore_app.button
                    if button.label == "Restore page"
                )
                restore_button.click()
                restore_app.run()

                self.assertEqual(list(restore_app.exception), [])
                self.assertEqual(
                    [restored["id"] for restored in store.pages()],
                    [page["id"]],
                )
                self.assertEqual(store.archived_pages(), [])
                self.assertTrue(raw_path.exists())

    def test_unread_upload_is_not_presented_as_a_rough_local_draft(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            store.add_uploads([("waiting.png", sample_png())])
            with patch.dict(
                os.environ,
                {"MDCS_PROJECT_DIR": project_directory},
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()
                app.sidebar.radio[0].set_value("Import & Review")
                app.run()

                self.assertEqual(list(app.exception), [])
                self.assertTrue(
                    any(
                        "Not read yet" in markdown.value
                        for markdown in app.markdown
                    )
                )
                self.assertTrue(
                    any(
                        "No text reading exists yet" in caption.value
                        for caption in app.caption
                    )
                )
                self.assertFalse(
                    any(
                        "still based on a rough local reading" in error.value
                        for error in app.error
                    )
                )
                self.assertFalse(
                    any(
                        expander.label.startswith("Technical page notes")
                        for expander in app.expander
                    )
                )
                button_labels = {button.label for button in app.button}
                self.assertIn("Read Accurately with AI", button_labels)
                self.assertIn("Create Rough Local Draft", button_labels)

    def test_unread_pages_are_missing_not_rough_in_compare_and_export(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            pages = store.add_uploads(
                [
                    ("read.png", sample_png()),
                    ("waiting.png", sample_png("gray")),
                ]
            )["added"]
            read_page, waiting_page = pages
            store.save_ocr(
                read_page["id"],
                OCRResult("Accurate page text", 90.0, 3, []),
                {"language": "eng"},
            )
            store.save_layout_extraction(
                LayoutDocument(
                    page_id=read_page["id"],
                    source_sha256=read_page["sha256"],
                    extraction_id="accurate-reading",
                    provider="openai",
                    model="gpt-test",
                    created_at="2026-07-27T00:00:00+00:00",
                    blocks=[
                        LayoutBlock(
                            id="body-paragraph-0001",
                            kind="body_paragraph",
                            order=0,
                            text="Accurate page text",
                        )
                    ],
                )
            )
            self.assertEqual(store.get_page(waiting_page["id"])["status"], "uploaded")

            with patch.dict(
                os.environ,
                {"MDCS_PROJECT_DIR": project_directory},
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()
                for section in ("Compare & Review", "Export"):
                    app.sidebar.radio[0].set_value(section)
                    app.run()
                    self.assertEqual(list(app.exception), [])
                    self.assertFalse(
                        any(
                            "rough local reader" in error.value
                            for error in app.error
                        )
                    )
                    self.assertTrue(
                        any(
                            warning.value.startswith("1")
                            and (
                                "do not yet have text" in warning.value
                                or "have no reading yet" in warning.value
                            )
                            for warning in app.warning
                        )
                    )

    def test_export_warns_when_printed_page_numbers_break_the_order(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            pages = store.add_uploads(
                [
                    ("second.png", sample_png()),
                    ("first.png", sample_png("gray")),
                ]
            )["added"]
            for page, printed_number, words in zip(
                pages, ("2", "1"), ("Later text.", "Earlier text.")
            ):
                store.save_ocr(
                    page["id"],
                    OCRResult(words, 90.0, 2, []),
                    {"language": "eng"},
                )
                store.save_layout_extraction(
                    LayoutDocument(
                        page_id=page["id"],
                        source_sha256=page["sha256"],
                        extraction_id=f"reading-{printed_number}",
                        provider="openai",
                        model="gpt-test",
                        created_at="2026-07-27T00:00:00+00:00",
                        blocks=[
                            LayoutBlock(
                                id="page-number-0001",
                                kind="page_number",
                                order=0,
                                text=printed_number,
                            ),
                            LayoutBlock(
                                id="body-paragraph-0001",
                                kind="body_paragraph",
                                order=1,
                                text=words,
                            ),
                        ],
                    )
                )

            with patch.dict(
                os.environ,
                {"MDCS_PROJECT_DIR": project_directory},
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()
                app.sidebar.radio[0].set_value("Export")
                app.run()
                self.assertEqual(list(app.exception), [])
                self.assertTrue(
                    any(
                        "printed page numbers that break the current batch "
                        "order" in warning.value
                        for warning in app.warning
                    )
                )

    def test_invalid_layout_is_reported_without_a_redacted_app_crash(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            page = store.add_uploads([("page-1.png", sample_png())])["added"][0]
            store.save_ocr(
                page["id"],
                OCRResult("Readable fallback", 80.0, 2, []),
                {"language": "eng"},
            )
            document = store.effective_layout(page["id"])
            store.save_layout_extraction(document)
            artifact = json.loads(
                store.layout_extracted_path(page["id"]).read_text(
                    encoding="utf-8"
                )
            )
            artifact["document"]["blocks"][0][
                "verification_status"
            ] = "obsolete_status"
            store.layout_extracted_path(page["id"]).write_text(
                json.dumps(artifact),
                encoding="utf-8",
            )

            with patch.dict(
                os.environ,
                {"MDCS_PROJECT_DIR": project_directory},
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()
                app.sidebar.radio[0].set_value("Import & Review")
                app.run()

                self.assertEqual(list(app.exception), [])
                self.assertTrue(
                    any(
                        "Cannot read the structured page data" in error.value
                        for error in app.error
                    )
                )
                self.assertTrue(
                    any(
                        "saved project file was left unchanged" in info.value
                        for info in app.info
                    )
                )

    def test_review_compare_and_export_render_with_project_data(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            page = store.add_uploads([("page-1.png", sample_png())])["added"][0]
            store.save_ocr(
                page["id"],
                OCRResult("Original manuscript words", 91.5, 3, []),
                {"language": "eng"},
            )

            with patch.dict(
                os.environ,
                {"MDCS_PROJECT_DIR": project_directory},
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()

                app.sidebar.radio[0].set_value("Import & Review")
                app.run()
                self.assertEqual(list(app.exception), [])
                rendered_markdown = {item.value for item in app.markdown}
                self.assertIn("### Original Image", rendered_markdown)
                self.assertIn("### Digitization Studio", rendered_markdown)
                studio = app.get("bidi_component")
                self.assertEqual(len(studio), 1)
                self.assertEqual(
                    studio[0].proto.component_name,
                    "mdcs_structured_document_editor",
                )
                app.text_area[0].set_value("Corrected manuscript words")
                save_button = next(
                    button
                    for button in app.button
                    if button.label == "Save Corrections"
                )
                save_button.click()
                app.run()
                self.assertEqual(list(app.exception), [])
                self.assertEqual(
                    store.effective_text(page["id"]),
                    "Corrected manuscript words",
                )

                app.sidebar.radio[0].set_value("Compare & Review")
                app.run()
                app.text_area[0].set_value("Published manuscript words")
                compare_button = next(
                    button for button in app.button if button.label == "Compare texts"
                )
                compare_button.click()
                app.run()
                self.assertEqual(list(app.exception), [])
                self.assertTrue(store.comparison_path.exists())

                keep_button = next(
                    button
                    for button in app.button
                    if button.label == "Keep manuscript wording"
                )
                keep_button.click()
                app.run()
                save_version = next(
                    button
                    for button in app.button
                    if button.label == "Save reviewed version"
                )
                save_version.click()
                app.run()
                self.assertEqual(list(app.exception), [])
                self.assertEqual(
                    store.load_reviewed_manuscript(),
                    "Corrected manuscript words",
                )

                app.sidebar.radio[0].set_value("Export")
                app.run()
                self.assertEqual(list(app.exception), [])
                self.assertGreaterEqual(len(app.get("download_button")), 4)

    def test_reprocess_refreshes_editor_without_overwriting_saved_work(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            page = store.add_uploads([("page-1.png", sample_png())])["added"][0]
            store.save_ocr(
                page["id"],
                OCRResult("First extracted text", 80.0, 3, []),
                {"language": "eng"},
            )
            store.save_correction(page["id"], "Saved human correction")

            with (
                patch.dict(
                    os.environ,
                    {"MDCS_PROJECT_DIR": project_directory},
                ),
                patch(
                    "mdcs.pages.import_review.runtime_diagnostics",
                    return_value={"ready": True},
                ),
                patch(
                    "mdcs.reading.run_tesseract_ocr",
                    return_value=OCRResult("Fresh extracted text", 92.0, 3, []),
                ),
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()
                app.sidebar.radio[0].set_value("Import & Review")
                app.run()

                self.assertEqual(list(app.exception), [])
                button_labels = {button.label for button in app.button}
                self.assertIn("Save Corrections", button_labels)
                self.assertIn("Rebuild Rough Draft", button_labels)
                app.text_area[0].set_value("Unsaved temporary edit")

                reprocess = next(
                    button
                    for button in app.button
                    if button.label == "Rebuild Rough Draft"
                )
                reprocess.click()
                app.run()

                self.assertEqual(list(app.exception), [])
                self.assertEqual(app.text_area[0].value, "Fresh extracted text")
                self.assertEqual(
                    store.effective_text(page["id"]),
                    "Saved human correction",
                )
                self.assertTrue(store.get_page(page["id"])["correction_stale"])
                self.assertTrue(store.cleaned_image_path(page["id"]).exists())

    def test_digitization_studio_submission_saves_an_atomic_document(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            page = store.add_uploads([("page-1.png", sample_png())])["added"][0]
            store.save_ocr(
                page["id"],
                OCRResult("Original Ɔ text", 88.0, 3, []),
                {"language": "eng"},
            )
            document = store.effective_layout(page["id"])
            component_key = (
                f"studio_editor_{page['id']}_{document.extraction_id}"
            )
            submission = {
                "nonce": "apptest-studio-save-1",
                "page_id": document.page_id,
                "extraction_id": document.extraction_id,
                "base_fingerprint": document_fingerprint(document),
                "blocks": [
                    {
                        "id": block.id,
                        "kind": block.kind,
                        "text": "Corrected Ɛ text",
                        "label": block.label or "",
                        "accepted": block.accepted,
                    }
                    for block in document.blocks
                ],
            }
            draft_submission = {
                **submission,
                "nonce": "draft-apptest-1",
                "blocks": [
                    {**block, "text": "Unsaved Ɛ draft"}
                    for block in submission["blocks"]
                ],
            }
            restored_submission = {
                **submission,
                "nonce": "draft-apptest-restored",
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

            with patch.dict(
                os.environ,
                {"MDCS_PROJECT_DIR": project_directory},
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()
                app.sidebar.radio[0].set_value("Import & Review")
                app.run()
                app.session_state[component_key] = {
                    "draft": draft_submission,
                    "submission": None,
                }
                app.run()

                self.assertEqual(app.text_area[0].value, "Unsaved Ɛ draft")
                self.assertEqual(
                    store.effective_text(page["id"]),
                    "Original Ɔ text",
                )
                app.session_state[component_key] = {
                    "draft": restored_submission,
                    "submission": None,
                }
                app.run()
                self.assertEqual(app.text_area[0].value, "Original Ɔ text")
                self.assertEqual(
                    store.effective_text(page["id"]),
                    "Original Ɔ text",
                )
                app.session_state[component_key] = {
                    "draft": draft_submission,
                    "submission": submission,
                }
                app.run()

                self.assertEqual(list(app.exception), [])
                self.assertEqual(
                    store.effective_text(page["id"]),
                    "Corrected Ɛ text",
                )
                self.assertTrue(
                    any(
                        "Corrections saved locally." in alert.value
                        for alert in app.success
                    )
                )
                self.assertFalse(
                    store.is_page_source_checked(page["id"])
                )
                source_check = next(
                    button
                    for button in app.button
                    if button.label
                    == "I checked every word and symbol against the photograph"
                )
                source_check.click()
                app.run()
                self.assertTrue(
                    store.is_page_source_checked(page["id"])
                )

    def test_structured_editor_palette_views_diff_and_downloads_render(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            page = store.add_uploads([("page-1.png", sample_png())])["added"][0]
            store.save_ocr(
                page["id"],
                OCRResult("LOCAL TEXT", 89.0, 2, []),
                {"language": "eng"},
            )
            document = LayoutDocument(
                page_id=page["id"],
                source_sha256=page["sha256"],
                extraction_id="structured-test",
                provider="openai",
                model="test-model",
                created_at="2026-07-25T00:00:00+00:00",
                blocks=[
                    LayoutBlock(
                        id="page-header-0001",
                        kind="page_header",
                        order=0,
                        text="AKAN HISTORY",
                    ),
                    LayoutBlock(
                        id="body-paragraph-0001",
                        kind="body_paragraph",
                        order=1,
                        text="Ɔman no ho asɛm.",
                    ),
                    LayoutBlock(
                        id="footnote-0001",
                        kind="footnote",
                        order=2,
                        text="Nkyerɛkyerɛmu.",
                        label="⁷",
                    ),
                ],
            )
            store.save_layout_extraction(document)

            with patch.dict(
                os.environ,
                {"MDCS_PROJECT_DIR": project_directory},
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()
                app.sidebar.radio[0].set_value("Import & Review")
                app.run()
                self.assertEqual(list(app.exception), [])

                # The three source renderings share one dropdown.
                source_view = next(
                    box for box in app.selectbox if box.label == "Image view"
                )
                self.assertEqual(
                    tuple(source_view.options),
                    (
                        "Original photo",
                        "Natural cleaned",
                        "High contrast",
                    ),
                )
                self.assertEqual(source_view.value, "Original photo")
                document_view = next(
                    radio for radio in app.radio if radio.label == "Document view"
                )
                self.assertEqual(
                    tuple(document_view.options),
                    ("Edit text", "Page preview"),
                )
                studio = app.get("bidi_component")
                self.assertEqual(len(studio), 1)
                studio_payload = json.loads(studio[0].proto.json)
                self.assertEqual(
                    [block["text"] for block in studio_payload["blocks"]],
                    [
                        "AKAN HISTORY",
                        "Ɔman no ho asɛm.",
                        "Nkyerɛkyerɛmu.",
                    ],
                )
                self.assertNotIn(".innerHTML", studio[0].proto.js_content)
                self.assertNotIn("Ɔman no ho asɛm.", studio[0].proto.js_content)
                self.assertNotIn("Ɔman no ho asɛm.", studio[0].proto.html_content)
                button_labels = {button.label for button in app.button}
                self.assertTrue(set(("Ɔ", "ɔ", "Ɛ", "ɛ", "Ŋ", "ŋ")) <= button_labels)
                self.assertIn("Compare with First Extraction", button_labels)
                self.assertEqual(len(app.text_area), 3)
                self.assertEqual(
                    [area.value for area in app.text_area],
                    [
                        "AKAN HISTORY",
                        "Ɔman no ho asɛm.",
                        "Nkyerɛkyerɛmu.",
                    ],
                )

                character_button = next(
                    button for button in app.button if button.label == "Ɛ"
                )
                character_button.click()
                app.run()
                self.assertTrue(app.text_area[0].value.endswith("Ɛ"))

                compare_button = next(
                    button
                    for button in app.button
                    if button.label == "Compare with First Extraction"
                )
                compare_button.click()
                app.run()
                self.assertTrue(
                    any(
                        metric.label == "Character difference rate"
                        for metric in app.metric
                    )
                )

                next(
                    box for box in app.selectbox if box.label == "Image view"
                ).set_value("High contrast")
                app.run()
                self.assertEqual(
                    next(
                        box
                        for box in app.selectbox
                        if box.label == "Image view"
                    ).value,
                    "High contrast",
                )
                document_view = next(
                    radio for radio in app.radio if radio.label == "Document view"
                )
                document_view.set_value("Page preview")
                app.run()
                self.assertIn(
                    "### AI Transcription Preview — Check the Source",
                    {item.value for item in app.markdown},
                )

                app.sidebar.radio[0].set_value("Export")
                app.run()
                download_labels = {
                    button.label for button in app.get("download_button")
                }
                self.assertIn("Download Formatted HTML", download_labels)
                self.assertIn("Download Clean Markdown", download_labels)
                self.assertIn("Download Book-style PDF", download_labels)

    def test_technical_page_notes_are_collapsed_into_one_section(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            page = store.add_uploads([("page-1.png", sample_png())])["added"][0]
            store.save_ocr(
                page["id"],
                OCRResult("Visible words", 84.0, 2, []),
                {"language": "eng"},
            )
            document = LayoutDocument(
                page_id=page["id"],
                source_sha256=page["sha256"],
                extraction_id="technical-notes-test",
                provider="openai",
                model="gpt-test",
                created_at="2026-07-27T00:00:00+00:00",
                warnings=[
                    "A layout observation.",
                    "A capture observation.",
                    "A layout observation.",
                ],
                blocks=[
                    LayoutBlock(
                        id="body-paragraph-0001",
                        kind="body_paragraph",
                        order=0,
                        text="Visible words",
                    )
                ],
            )
            store.save_layout_extraction(document)

            with patch.dict(
                os.environ,
                {"MDCS_PROJECT_DIR": project_directory},
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()
                app.sidebar.radio[0].set_value("Import & Review")
                app.run()

                self.assertEqual(list(app.exception), [])
                caption_values = [caption.value for caption in app.caption]
                self.assertTrue(
                    any(
                        "Technical page notes (2)" in value
                        for value in caption_values
                    )
                )
                self.assertIn("1. A layout observation.", caption_values)
                self.assertFalse(
                    any(
                        "A layout observation." in info.value
                        for info in app.info
                    )
                )

    def test_close_up_proposal_requires_use_then_save_and_crop_warning_renders(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            page = store.add_uploads([("page-1.png", sample_png())])["added"][0]
            store.save_ocr(
                page["id"],
                OCRResult(
                    "Whole page reading",
                    84.0,
                    3,
                    [],
                    [
                        {"left": 70, "top": 10, "width": 10, "height": 7},
                        {"left": 71, "top": 45, "width": 9, "height": 7},
                    ],
                ),
                {"language": "eng", "width": 80, "height": 80},
            )
            document = LayoutDocument(
                page_id=page["id"],
                source_sha256=page["sha256"],
                extraction_id="verified-test",
                provider="openai",
                model="gpt-test",
                created_at="2026-07-26T00:00:00+00:00",
                blocks=[
                    LayoutBlock(
                        id="body-paragraph-0001",
                        kind="body_paragraph",
                        order=0,
                        text="Whole page reading",
                        needs_review=True,
                        verification_status="disputed",
                    )
                ],
                suggestions=[
                    ReadableSuggestion(
                        id="crop-verification-test",
                        block_id="body-paragraph-0001",
                        proposed_text="Close-up Ɔ reading",
                        category="visible_correction",
                        evidence_basis="close_up_image",
                        explanation="The independent reading differs.",
                        requires_human_review=True,
                    )
                ],
            )
            store.save_layout_extraction(document)

            with patch.dict(
                os.environ,
                {"MDCS_PROJECT_DIR": project_directory},
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()
                app.sidebar.radio[0].set_value("Import & Review")
                app.run()

                self.assertEqual(list(app.exception), [])
                self.assertTrue(
                    any(
                        "Text may be cut off at the right edge" in warning.value
                        for warning in app.warning
                    )
                )
                use_proposal = next(
                    button
                    for button in app.button
                    if button.label == "Use this suggested reading"
                )
                use_proposal.click()
                app.run()

                self.assertEqual(app.text_area[0].value, "Close-up Ɔ reading")
                self.assertEqual(
                    store.effective_text(page["id"]),
                    "Whole page reading",
                )

                next(
                    button
                    for button in app.button
                    if button.label == "Save Corrections"
                ).click()
                app.run()
                self.assertEqual(
                    store.effective_text(page["id"]),
                    "Close-up Ɔ reading",
                )

    def test_primary_ai_button_uses_full_detail_reading(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            page = store.add_uploads([("page-1.png", sample_png())])["added"][0]
            online_document = LayoutDocument(
                page_id=page["id"],
                source_sha256=page["sha256"],
                extraction_id="online-result",
                provider="openai",
                model="gpt-test",
                created_at="2026-07-25T00:00:00+00:00",
                blocks=[
                    LayoutBlock(
                        id="body-paragraph-0001",
                        kind="body_paragraph",
                        order=0,
                        text="Ɛ online reconstruction",
                    )
                ],
            )
            online_result = SimpleNamespace(
                document=online_document,
                metadata=lambda: {"provider": "openai"},
            )

            with (
                patch.dict(
                    os.environ,
                    {"MDCS_PROJECT_DIR": project_directory},
                ),
                patch(
                    "mdcs.pages.import_review.runtime_diagnostics",
                    return_value={"ready": True},
                ),
                patch(
                    "mdcs.pages.import_review.vlm_diagnostics",
                    return_value={
                        "ready": True,
                        "message": "Ready",
                        "model": "gpt-test",
                    },
                ),
                patch(
                    "mdcs.reading.run_tesseract_ocr",
                    return_value=OCRResult("local baseline", 82.0, 2, []),
                ),
                patch(
                    "mdcs.reading.process_manuscript_vlm",
                    return_value=online_result,
                ) as online_call,
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()
                app.sidebar.radio[0].set_value("Import & Review")
                app.run()
                captions = [caption.value for caption in app.caption]
                self.assertTrue(
                    any(
                        "sent to the configured AI service" in caption
                        for caption in captions
                    )
                )
                self.assertFalse(
                    any("OpenAI" in caption for caption in captions)
                )
                accurate_read = next(
                    button
                    for button in app.button
                    if button.label == "Read Accurately with AI"
                )
                accurate_read.click()
                app.run()

                self.assertEqual(list(app.exception), [])
                online_call.assert_called_once()
                call = online_call.call_args.kwargs
                self.assertTrue(call["high_accuracy"])
                # Close-up crop verification is intentionally off: whole
                # pages are auto-straightened and read in one piece.
                self.assertFalse(call["verify_crops"])
                # Payloads are capped so oversized photographs cannot fail
                # whole batches with request errors (EL-046); the AI service
                # normalizes to ~1 MP on its side anyway.
                self.assertEqual(call["max_long_edge"], 2000)
                self.assertEqual(call["timeout_seconds"], 300.0)
                saved = store.load_layout_extraction(page["id"])
                self.assertIsNotNone(saved)
                self.assertEqual(saved.provider, "openai")
                self.assertEqual(
                    saved.blocks[0].text,
                    "Ɛ online reconstruction",
                )
                self.assertEqual(
                    store.effective_text(page["id"]),
                    "Ɛ online reconstruction",
                )

    def test_online_failure_keeps_successful_local_page_reading(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            page = store.add_uploads([("page-1.png", sample_png())])["added"][0]
            with (
                patch.dict(
                    os.environ,
                    {"MDCS_PROJECT_DIR": project_directory},
                ),
                patch(
                    "mdcs.pages.import_review.runtime_diagnostics",
                    return_value={"ready": True},
                ),
                patch(
                    "mdcs.pages.import_review.vlm_diagnostics",
                    return_value={
                        "ready": True,
                        "message": "Ready",
                        "model": "gpt-test",
                    },
                ),
                patch(
                    "mdcs.reading.run_tesseract_ocr",
                    return_value=OCRResult("safe local words", 81.0, 3, []),
                ),
                patch(
                    "mdcs.reading.process_manuscript_vlm",
                    side_effect=VLMRequestError("temporary online problem"),
                ),
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()
                app.sidebar.radio[0].set_value("Import & Review")
                app.run()
                next(
                    button
                    for button in app.button
                    if button.label == "Read Accurately with AI"
                ).click()
                app.run()

                self.assertEqual(list(app.exception), [])
                self.assertEqual(store.get_page(page["id"])["status"], "ocr_complete")
                saved = store.load_layout_extraction(page["id"])
                self.assertIsNotNone(saved)
                self.assertEqual(saved.provider, "local_tesseract")
                self.assertEqual(
                    store.effective_text(page["id"]),
                    "safe local words",
                )
                self.assertTrue(
                    any(
                        "accurate AI reading failed" in error.value
                        for error in app.error
                    )
                )
                metadata = store.layout_extraction_metadata(page["id"])
                self.assertEqual(metadata["requested_mode"], "accurate_ai")
                self.assertTrue(metadata["fallback_used"])

    def test_rough_local_button_never_calls_online_reader(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            page = store.add_uploads([("page-1.png", sample_png())])["added"][0]
            with (
                patch.dict(
                    os.environ,
                    {"MDCS_PROJECT_DIR": project_directory},
                ),
                patch(
                    "mdcs.pages.import_review.runtime_diagnostics",
                    return_value={"ready": True},
                ),
                patch(
                    "mdcs.pages.import_review.vlm_diagnostics",
                    return_value={
                        "ready": True,
                        "message": "Ready",
                        "model": "gpt-test",
                    },
                ),
                patch(
                    "mdcs.reading.run_tesseract_ocr",
                    return_value=OCRResult("rough local words", 78.0, 3, []),
                ),
                patch(
                    "mdcs.reading.process_manuscript_vlm",
                ) as online_call,
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()
                app.sidebar.radio[0].set_value("Import & Review")
                app.run()
                next(
                    button
                    for button in app.button
                    if button.label == "Create Rough Local Draft"
                ).click()
                app.run()

                self.assertEqual(list(app.exception), [])
                online_call.assert_not_called()
                saved = store.load_layout_extraction(page["id"])
                self.assertIsNotNone(saved)
                self.assertEqual(saved.provider, "local_tesseract")
                metadata = store.layout_extraction_metadata(page["id"])
                self.assertEqual(metadata["requested_mode"], "rough_local")
                self.assertFalse(metadata["fallback_used"])
                self.assertTrue(
                    any(
                        "offline backups" in warning.value
                        for warning in app.warning
                    )
                )
                self.assertTrue(
                    any(
                        "still based on a rough local reading" in error.value
                        for error in app.error
                    )
                )

    def test_failed_ai_reread_preserves_previous_ai_extraction(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            page = store.add_uploads([("page-1.png", sample_png())])["added"][0]
            store.save_ocr(
                page["id"],
                OCRResult("local backup", 80.0, 2, []),
                {"language": "eng"},
            )
            previous = LayoutDocument(
                page_id=page["id"],
                source_sha256=page["sha256"],
                extraction_id="trusted-ai-result",
                provider="openai",
                model="gpt-test",
                created_at="2026-07-26T00:00:00+00:00",
                blocks=[
                    LayoutBlock(
                        id="body-paragraph-0001",
                        kind="body_paragraph",
                        order=0,
                        text="Previous accurate Ɔ reading",
                    )
                ],
            )
            store.save_layout_extraction(previous, {"provider": "openai"})

            with (
                patch.dict(
                    os.environ,
                    {"MDCS_PROJECT_DIR": project_directory},
                ),
                patch(
                    "mdcs.pages.import_review.runtime_diagnostics",
                    return_value={"ready": True},
                ),
                patch(
                    "mdcs.pages.import_review.vlm_diagnostics",
                    return_value={
                        "ready": True,
                        "message": "Ready",
                        "model": "gpt-test",
                    },
                ),
                patch(
                    "mdcs.reading.run_tesseract_ocr",
                    return_value=OCRResult("new rough words", 70.0, 3, []),
                ),
                patch(
                    "mdcs.reading.process_manuscript_vlm",
                    side_effect=VLMRequestError("temporary online problem"),
                ),
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()
                app.sidebar.radio[0].set_value("Import & Review")
                app.run()
                next(
                    button
                    for button in app.button
                    if button.label == "Re-read Accurately with AI"
                ).click()
                app.run()

                self.assertEqual(list(app.exception), [])
                saved = store.load_layout_extraction(page["id"])
                self.assertIsNotNone(saved)
                self.assertEqual(saved.extraction_id, "trusted-ai-result")
                self.assertEqual(
                    saved.blocks[0].text,
                    "Previous accurate Ɔ reading",
                )
                self.assertTrue(
                    any(
                        "previous AI reading was kept" in error.value
                        for error in app.error
                    )
                )

    def test_rough_rebuild_requires_confirmation_before_replacing_ai(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            page = store.add_uploads([("page-1.png", sample_png())])["added"][0]
            store.save_ocr(
                page["id"],
                OCRResult("local backup", 80.0, 2, []),
                {"language": "eng"},
            )
            previous = LayoutDocument(
                page_id=page["id"],
                source_sha256=page["sha256"],
                extraction_id="protected-ai-result",
                provider="openai",
                model="gpt-test",
                created_at="2026-07-26T00:00:00+00:00",
                blocks=[
                    LayoutBlock(
                        id="body-paragraph-0001",
                        kind="body_paragraph",
                        order=0,
                        text="Protected Ɔ reading",
                    )
                ],
            )
            store.save_layout_extraction(previous, {"provider": "openai"})

            with (
                patch.dict(
                    os.environ,
                    {"MDCS_PROJECT_DIR": project_directory},
                ),
                patch(
                    "mdcs.pages.import_review.runtime_diagnostics",
                    return_value={"ready": True},
                ),
                patch(
                    "mdcs.pages.import_review.vlm_diagnostics",
                    return_value={
                        "ready": True,
                        "message": "Ready",
                        "model": "gpt-test",
                    },
                ),
                patch(
                    "mdcs.reading.run_tesseract_ocr",
                    return_value=OCRResult("replacement rough words", 70.0, 3, []),
                ) as local_reader,
            ):
                app = AppTest.from_file("app.py", default_timeout=30).run()
                app.sidebar.radio[0].set_value("Import & Review")
                app.run()

                rebuild = next(
                    button
                    for button in app.button
                    if button.label == "Rebuild Rough Draft"
                )
                self.assertTrue(rebuild.disabled)
                local_reader.assert_not_called()
                saved = store.load_layout_extraction(page["id"])
                self.assertIsNotNone(saved)
                self.assertEqual(saved.extraction_id, "protected-ai-result")

                confirmation = next(
                    checkbox
                    for checkbox in app.checkbox
                    if checkbox.label.startswith(
                        "Allow a rough local draft"
                    )
                )
                confirmation.set_value(True)
                app.run()
                rebuild = next(
                    button
                    for button in app.button
                    if button.label == "Rebuild Rough Draft"
                )
                self.assertFalse(rebuild.disabled)
                rebuild.click()
                app.run()

                self.assertEqual(list(app.exception), [])
                local_reader.assert_called_once()
                saved = store.load_layout_extraction(page["id"])
                self.assertIsNotNone(saved)
                self.assertEqual(saved.provider, "local_tesseract")


if __name__ == "__main__":
    unittest.main()
