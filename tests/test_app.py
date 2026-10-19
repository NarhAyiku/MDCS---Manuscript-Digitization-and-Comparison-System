from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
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

#: The application entry point, as an absolute path.
#:
#: ``AppTest.from_file("app.py")`` resolved against the working directory
#: until Streamlit 1.63 and resolves against the file that calls it from
#: 1.63 onwards — which is this one, in ``tests/``, where there is no
#: ``app.py``. Either way a suite whose result depends on the interpreter's
#: working directory is one nobody can trust (EL-117).
APP_SCRIPT = str(Path(__file__).resolve().parent.parent / "app.py")

#: The Overview page is headed by the open batch's name, not the word
#: "Overview"; a fresh project has exactly one batch, named by the store.
OVERVIEW_TITLE = "Batch 1"




def sample_png(color: str = "white") -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (80, 80), color).save(buffer, format="PNG")
    return buffer.getvalue()


class StreamlitSmokeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dotenv_patcher = patch.dict(
            os.environ,
            {"MDCS_LOAD_DOTENV": "0"},
        )
        self.dotenv_patcher.start()

    def tearDown(self) -> None:
        self.dotenv_patcher.stop()

    def test_a_shortcut_in_the_address_opens_that_stage_once(self) -> None:
        """The home page's "Manuscript shortcuts" link as /?app=manuscript&go=export."""

        with tempfile.TemporaryDirectory() as project_directory:
            with patch.dict(os.environ, {"MDCS_PROJECT_DIR": project_directory}):
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30)
                app.query_params["app"] = "manuscript"
                app.query_params["go"] = "export"
                app.run()
                self.assertEqual(list(app.exception), [])
                self.assertEqual(app.title[0].value, "Export")
                # Taken out of the address once read, so the sidebar is free
                # again on the next run.
                self.assertNotIn("go", app.query_params)
                app.sidebar.radio[0].set_value("Overview")
                app.run()
                self.assertEqual(app.title[0].value, OVERVIEW_TITLE)

    def test_an_error_inside_a_page_is_an_apology_with_a_reference(self) -> None:
        """Not a traceback. The owner read psycopg.errors.UndefinedColumn
        where their book should have been (EL-154); from now on the detail
        is in the log under a reference and the person sees one calm
        sentence with that reference (EL-155)."""

        from mdcs import shell_manuscript, trouble

        def explode(store) -> None:
            raise RuntimeError('column "fidelity" does not exist')

        with tempfile.TemporaryDirectory() as project_directory:
            with patch.dict(os.environ, {"MDCS_PROJECT_DIR": project_directory}):
                with patch.object(shell_manuscript, "render", explode):
                    with self.assertLogs("mdcs.trouble", level="ERROR") as log:
                        app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()
        self.assertEqual(list(app.exception), [])
        shown = " ".join(element.value for element in app.error)
        self.assertIn(trouble.TITLE, shown)
        self.assertIn("Nothing you uploaded or read is lost", shown)
        for leak in ("RuntimeError", "Traceback", "fidelity", "psycopg"):
            self.assertNotIn(leak, shown)
        reference = shown.rsplit("(", 1)[1].rstrip(").")
        self.assertEqual(len(reference), 4)
        self.assertIn(f"[reference {reference}]", "\n".join(log.output))
        self.assertIn('column "fidelity" does not exist', "\n".join(log.output))
        self.assertIn(trouble.TRY_AGAIN, [button.label for button in app.button])

    def test_a_shortcut_naming_no_stage_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            with patch.dict(os.environ, {"MDCS_PROJECT_DIR": project_directory}):
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30)
                app.query_params["go"] = "nowhere"
                app.run()
                self.assertEqual(list(app.exception), [])
                self.assertEqual(app.title[0].value, OVERVIEW_TITLE)
                self.assertNotIn("go", app.query_params)

    def test_all_empty_project_sections_render_without_exceptions(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            with patch.dict(
                os.environ,
                {"MDCS_PROJECT_DIR": project_directory},
            ):
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()
                self.assertEqual(list(app.exception), [])
                self.assertEqual(app.title[0].value, OVERVIEW_TITLE)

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
                        self.assertIn("Read Pages with AI", button_labels)
                        # The retired offline reader must not be offered.
                        self.assertNotIn(
                            "Create Rough Local Draft",
                            button_labels,
                        )
                        self.assertTrue(
                            any(
                                warning.value.startswith(
                                    "Page reading is unavailable"
                                )
                                for warning in app.warning
                            )
                        )

                app.session_state["pending_navigation"] = "Overview"
                app.run()
                self.assertEqual(app.sidebar.radio[0].value, "Overview")
                self.assertEqual(app.title[0].value, OVERVIEW_TITLE)
                # The appearance control is three-way now (mdcs.appearance).
                app.sidebar.radio(key="theme_mode").set_value("Dark")
                app.run()
                self.assertEqual(list(app.exception), [])
                self.assertTrue(app.session_state["dark_mode"])

    def test_overview_offers_one_next_step_that_opens_its_page(self) -> None:
        """The Overview is one sentence and one primary button: the next
        step for the batch as it stands. An empty batch imports; unread
        pages are read; read pages are reviewed; a checked batch downloads.
        The quiet links beside it open the other pages."""

        def next_step(app: AppTest):
            return app.button(key="overview_next_step")

        with tempfile.TemporaryDirectory() as project_directory:
            with patch.dict(
                os.environ,
                {"MDCS_PROJECT_DIR": project_directory},
            ):
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()
                self.assertEqual(next_step(app).label, "Import pages")
                self.assertTrue(
                    any(
                        "No pages yet" in block.value for block in app.markdown
                    )
                )
                next_step(app).click()
                app.run()
                self.assertEqual(list(app.exception), [])
                self.assertEqual(app.title[0].value, "Import & Review")

                store = ProjectStore(project_directory)
                page = store.add_uploads([("one.png", sample_png())])["added"][0]
                app.sidebar.radio[0].set_value("Overview")
                app.run()
                self.assertEqual(next_step(app).label, "Read with AI")
                self.assertTrue(
                    any(
                        "1 page imported, 1 still to read, 0 checked "
                        "against the photograph" in block.value
                        for block in app.markdown
                    )
                )
                quiet = {
                    "Compare with the book": "Compare & Review",
                    "Download": "Export",
                }
                for label, destination in quiet.items():
                    app.sidebar.radio[0].set_value("Overview")
                    app.run()
                    link = next(
                        button for button in app.button if button.label == label
                    )
                    link.click()
                    app.run()
                    self.assertEqual(list(app.exception), [])
                    self.assertEqual(app.title[0].value, destination)

                store.save_ocr(
                    page["id"],
                    OCRResult("A line of text.", 90.0, 4, []),
                    {"language": "eng"},
                )
                app.sidebar.radio[0].set_value("Overview")
                app.run()
                self.assertEqual(next_step(app).label, "Review pages")

                store.mark_page_source_checked(page["id"])
                app.sidebar.radio[0].set_value("Overview")
                app.run()
                self.assertEqual(next_step(app).label, "Download")
                next_step(app).click()
                app.run()
                self.assertEqual(list(app.exception), [])
                self.assertEqual(app.title[0].value, "Export")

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
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()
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
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()
                self.assertEqual(list(app.exception), [])

                # The confirmation checkbox must be ticked first: until it
                # is, the commit button is not merely ignored, it is not
                # offered. (AppTest will not simulate a click on a disabled
                # widget, so the unticked state is asserted rather than
                # clicked through. The commit button names the batch and
                # its page count, so it is addressed by key.)
                self.assertTrue(
                    app.button(key="delete_batch_confirm_batch-0002").disabled
                )
                self.assertEqual(len(store.batches()), 2)
                self.assertTrue(doomed_raw.exists())

                checkbox = next(
                    box
                    for box in app.checkbox
                    if box.label == "I want to delete Batch 2"
                )
                checkbox.set_value(True)
                app.run()
                app.button(key="delete_batch_confirm_batch-0002").click()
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
                app.button(key="delete_batch_confirm_batch-0001").click()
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
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()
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
                    APP_SCRIPT,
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

    def test_unread_upload_is_not_presented_as_a_finished_reading(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            store.add_uploads([("waiting.png", sample_png())])
            with patch.dict(
                os.environ,
                {"MDCS_PROJECT_DIR": project_directory},
            ):
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()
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
                        "retired offline reader" in error.value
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
                self.assertIn("Read Pages with AI", button_labels)
                self.assertNotIn("Create Rough Local Draft", button_labels)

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
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()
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
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()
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
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()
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
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()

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
                # The value has to reach the server before the button it
                # enables can be pressed.
                app.text_area[0].set_value("Published manuscript words")
                app.run()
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

            fresh = LayoutDocument(
                page_id=page["id"],
                source_sha256=page["sha256"],
                extraction_id="fresh-ai-result",
                provider="openai",
                model="gpt-test",
                created_at="2026-07-26T00:00:00+00:00",
                blocks=[
                    LayoutBlock(
                        id="body-paragraph-0001",
                        kind="body_paragraph",
                        order=0,
                        text="Fresh extracted text",
                    )
                ],
            )
            with (
                patch.dict(
                    os.environ,
                    {"MDCS_PROJECT_DIR": project_directory},
                ),
                patch(
                    "mdcs.pages.import_review.vlm_diagnostics",
                    return_value={
                        "ready": True,
                        "message": "Ready",
                        "model": "gpt-test",
                        "provider": "openai",
                        "fallback_providers": [],
                    },
                ),
                patch(
                    "mdcs.reading.process_manuscript_vlm",
                    return_value=SimpleNamespace(
                        document=fresh,
                        metadata=lambda: {"provider": "openai"},
                        verification_error=None,
                    ),
                ),
            ):
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()
                app.sidebar.radio[0].set_value("Import & Review")
                app.run()

                self.assertEqual(list(app.exception), [])
                button_labels = {button.label for button in app.button}
                self.assertIn("Save Corrections", button_labels)
                self.assertIn("Re-read with AI", button_labels)
                app.text_area[0].set_value("Unsaved temporary edit")

                reprocess = next(
                    button
                    for button in app.button
                    if button.label == "Re-read with AI"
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
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()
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
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()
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
                    ("Edit text", "Finished page"),
                )
                # The finished page: the batch set by the book's planner,
                # shown beside the photograph with its fidelity notes.
                document_view.set_value("Finished page")
                app.run()
                self.assertEqual(list(app.exception), [])
                self.assertTrue(
                    any("Finished Page" in block.value for block in app.markdown),
                    "the finished page view is headed",
                )
                self.assertTrue(
                    any(
                        "Set by the book's measurements" in caption.value
                        or "Set line for line" in caption.value
                        for caption in app.caption
                    ),
                    "the caption says how the page was set",
                )
                document_view = next(
                    radio for radio in app.radio if radio.label == "Document view"
                )
                document_view.set_value("Edit text")
                app.run()
                self.assertEqual(list(app.exception), [])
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
                self.assertEqual(len(app.main.text_area), 3)
                self.assertEqual(
                    [area.value for area in app.main.text_area],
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
                document_view.set_value("Finished page")
                app.run()
                self.assertIn(
                    "### Finished Page — Set Like the Photograph",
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
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()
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
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()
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
                verification_error=None,
            )

            with (
                patch.dict(
                    os.environ,
                    {"MDCS_PROJECT_DIR": project_directory},
                ),
                patch(
                    "mdcs.pages.import_review.vlm_diagnostics",
                    return_value={
                        "ready": True,
                        "message": "Ready",
                        "model": "gpt-test",
                        "provider": "openai",
                        "fallback_providers": [],
                    },
                ),
                patch(
                    "mdcs.reading.process_manuscript_vlm",
                    return_value=online_result,
                ) as online_call,
            ):
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()
                app.sidebar.radio[0].set_value("Import & Review")
                app.run()
                captions = [caption.value for caption in app.caption]
                self.assertTrue(
                    any(
                        "Your pages are sent to OpenAI" in caption
                        for caption in captions
                    )
                )
                accurate_read = next(
                    button
                    for button in app.button
                    if button.label == "Read Pages with AI"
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

    def test_online_failure_leaves_the_page_unread_without_a_draft(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            store = ProjectStore(project_directory)
            page = store.add_uploads([("page-1.png", sample_png())])["added"][0]
            with (
                patch.dict(
                    os.environ,
                    {"MDCS_PROJECT_DIR": project_directory},
                ),
                patch(
                    "mdcs.pages.import_review.vlm_diagnostics",
                    return_value={
                        "ready": True,
                        "message": "Ready",
                        "model": "gpt-test",
                        "provider": "openai",
                        "fallback_providers": [],
                    },
                ),
                patch("mdcs.reading.time.sleep"),
                patch(
                    "mdcs.reading.process_manuscript_vlm",
                    side_effect=VLMRequestError("temporary online problem"),
                ),
            ):
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()
                app.sidebar.radio[0].set_value("Import & Review")
                app.run()
                next(
                    button
                    for button in app.button
                    if button.label == "Read Pages with AI"
                ).click()
                app.run()

                self.assertEqual(list(app.exception), [])
                self.assertEqual(
                    store.get_page(page["id"])["status"], "failed"
                )
                self.assertIsNone(store.load_layout_extraction(page["id"]))
                self.assertFalse(
                    store.layout_status(page["id"])["has_reading"]
                )
                self.assertTrue(
                    any(
                        "The AI reading failed" in error.value
                        for error in app.error
                    )
                )
                self.assertTrue(
                    any(
                        "left unread" in error.value for error in app.error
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
                    "mdcs.pages.import_review.vlm_diagnostics",
                    return_value={
                        "ready": True,
                        "message": "Ready",
                        "model": "gpt-test",
                        "provider": "openai",
                        "fallback_providers": [],
                    },
                ),
                patch("mdcs.reading.time.sleep"),
                patch(
                    "mdcs.reading.process_manuscript_vlm",
                    side_effect=VLMRequestError("temporary online problem"),
                ),
            ):
                app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()
                app.sidebar.radio[0].set_value("Import & Review")
                app.run()
                next(
                    button
                    for button in app.button
                    if button.label == "Re-read with AI"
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


class AccountWorkspaceTests(unittest.TestCase):
    """A signed-in account works in a directory of its own (EL-066).

    The gate and the user are faked at the module ``app.py`` imports them
    from, the way the cloud page tests fake ``current_user``; the store
    root is then read off the disk, where ``ProjectStore`` creates its
    directories on first use.
    """

    VISITOR = {"id": "0a9b8c7d-6e5f-4a3b-2c1d-0e9f8a7b6c5d", "email": "v@example.org"}
    OWNER = {"id": "6f1d2c3b-4a5e-4f60-9b71-8c2d3e4f5a6b", "email": "owner@example.org"}

    def setUp(self) -> None:
        self.dotenv_patcher = patch.dict(
            os.environ,
            {"MDCS_LOAD_DOTENV": "0", "MDCS_WORKSPACE_OWNER": self.OWNER["id"]},
        )
        self.dotenv_patcher.start()

    def tearDown(self) -> None:
        self.dotenv_patcher.stop()

    def run_signed_in_as(self, user, project_directory: str) -> AppTest:
        from mdcs import auth

        with (
            patch.dict(os.environ, {"MDCS_PROJECT_DIR": project_directory}),
            patch.object(auth, "require_sign_in", lambda: True),
            patch.object(auth, "current_user", lambda: dict(user) if user else None),
        ):
            return AppTest.from_file(APP_SCRIPT, default_timeout=30).run()

    def test_a_signed_in_visitor_works_under_their_own_account_directory(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            root = Path(project_directory)
            # Something the owner left in the shared root before accounts
            # were separated: the visitor must not see it.
            ProjectStore(root).create_batch("The owner's letters")

            app = self.run_signed_in_as(self.VISITOR, project_directory)
            self.assertEqual(list(app.exception), [])
            self.assertEqual(app.title[0].value, OVERVIEW_TITLE)

            account_root = root / "accounts" / self.VISITOR["id"]
            self.assertTrue((account_root / "images" / "raw").is_dir())
            self.assertNotIn(
                "The owner's letters",
                {batch["name"] for batch in ProjectStore(account_root).batches()},
            )
            shown = " ".join(
                element.value for element in app.markdown
            ) + " ".join(element.value for element in app.caption)
            self.assertNotIn("The owner's letters", shown)

    def test_the_owner_keeps_the_project_directory(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            root = Path(project_directory)
            ProjectStore(root).create_batch("The owner's letters")

            app = self.run_signed_in_as(self.OWNER, project_directory)
            self.assertEqual(list(app.exception), [])
            self.assertFalse((root / "accounts").exists())
            self.assertIn(
                "The owner's letters",
                {batch["name"] for batch in ProjectStore(root).batches()},
            )

    def test_an_account_without_a_usable_id_is_refused_calmly(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            root = Path(project_directory)
            app = self.run_signed_in_as({"id": "../escape", "email": "x@example.org"}, project_directory)
            self.assertEqual(list(app.exception), [])
            shown = " ".join(element.value for element in app.error)
            self.assertIn("could not open a workspace", shown)
            self.assertNotIn("../escape", shown)
            # Nothing was created anywhere — not in the root, not outside it.
            self.assertFalse((root / "accounts").exists())
            self.assertFalse((root / "images").exists())
            self.assertEqual(list(app.title), [])

    def test_with_no_account_service_the_project_directory_is_used(self) -> None:
        with tempfile.TemporaryDirectory() as project_directory:
            root = Path(project_directory)
            app = self.run_signed_in_as(None, project_directory)
            self.assertEqual(list(app.exception), [])
            self.assertTrue((root / "images" / "raw").is_dir())
            self.assertFalse((root / "accounts").exists())

if __name__ == "__main__":
    unittest.main()
