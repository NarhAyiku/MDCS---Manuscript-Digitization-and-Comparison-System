from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from mdcs.pages import complete_book_page

#: The application entry point, as an absolute path.
#:
#: ``AppTest.from_file("app.py")`` resolved against the working directory
#: until Streamlit 1.63 and resolves against the file that calls it from
#: 1.63 onwards — which is this one, in ``tests/``, where there is no
#: ``app.py``. Either way a suite whose result depends on the interpreter's
#: working directory is one nobody can trust (EL-117).
APP_SCRIPT = str(Path(__file__).resolve().parent.parent / "app.py")




class EbookStudioTests(unittest.TestCase):
    """E-Book Studio has its own route, state, batches, and controls."""

    def setUp(self) -> None:
        self.env_patcher = patch.dict(
            os.environ,
            {"MDCS_LOAD_DOTENV": "0"},
        )
        self.env_patcher.start()
        self.project_directory = tempfile.TemporaryDirectory()
        self.project_patcher = patch.dict(
            os.environ,
            {"MDCS_PROJECT_DIR": self.project_directory.name},
        )
        self.project_patcher.start()

    def tearDown(self) -> None:
        self.project_patcher.stop()
        self.project_directory.cleanup()
        self.env_patcher.stop()

    def _app(self, product: str = "ebook") -> AppTest:
        app = AppTest.from_file(APP_SCRIPT, default_timeout=30)
        app.query_params["app"] = product
        return app.run()

    def test_ebook_url_opens_only_the_studio(self) -> None:
        app = self._app()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.title[0].value, "E-Book Studio")
        self.assertEqual(app.query_params.get("app"), ["ebook"])
        # The only radio is the appearance control; no product switch.
        self.assertEqual([radio.key for radio in app.sidebar.radio], ["theme_mode"])
        self.assertEqual(len(app.sidebar.selectbox), 0)
        sidebar_keys = {button.key for button in app.sidebar.button}
        self.assertNotIn("open_ebook_studio", sidebar_keys)
        self.assertNotIn("ebook_back_to_manuscripts", sidebar_keys)
        self.assertNotIn("ebook_leave_for_home", sidebar_keys)

    def test_manuscript_url_has_no_ebook_switch(self) -> None:
        app = self._app("manuscript")
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.title[0].value, "Overview")
        self.assertEqual(app.query_params.get("app"), ["manuscript"])
        sidebar_keys = {button.key for button in app.sidebar.button}
        self.assertNotIn("open_ebook_studio", sidebar_keys)
        self.assertNotIn("manuscript_leave_for_home", sidebar_keys)

    def test_the_application_has_no_chooser_of_its_own(self) -> None:
        """The public home page is the chooser; an address naming no product
        opens the first product's workspace rather than a second landing."""

        app = AppTest.from_file(APP_SCRIPT, default_timeout=30).run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.title[0].value, "Overview")
        self.assertNotIn("Choose your path", [t.value for t in app.title])

    def test_starting_an_ebook_creates_its_own_described_batch(self) -> None:
        app = self._app()
        app.button(key="start_new_book").click()
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.title[0].value, "E-Book Studio")
        markdown_text = " ".join(str(block.value) for block in app.markdown)
        self.assertIn("Add the photographs", markdown_text)
        self.assertIn(
            "Typical reading cost", {metric.label for metric in app.metric}
        )
        self.assertIn(
            "Typical reading time", {metric.label for metric in app.metric}
        )
        self.assertTrue(
            any(
                button.label == "Download estimate report"
                for button in app.download_button
            )
        )

        from mdcs.core import ProjectStore

        store = ProjectStore(self.project_directory.name)
        active = store.active_batch()
        self.assertEqual(active.get("kind"), "complete_book")
        self.assertEqual(active.get("name"), "E-Book")
        self.assertTrue(active.get("description"))

    def test_sidebar_new_ebook_button_creates_a_batch(self) -> None:
        app = self._app()
        app.sidebar.button(key="ebook_new_batch").click()
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.title[0].value, "E-Book Studio")

        from mdcs.core import ProjectStore

        store = ProjectStore(self.project_directory.name)
        active = store.active_batch()
        self.assertEqual(active.get("kind"), "complete_book")
        self.assertEqual(active.get("name"), "E-Book")

    def test_ebook_batches_never_enter_the_manuscript_product(self) -> None:
        ebook_app = self._app()
        ebook_app.button(key="start_new_book").click()
        ebook_app.run()

        manuscript_app = self._app("manuscript")
        self.assertEqual(list(manuscript_app.exception), [])
        self.assertEqual(manuscript_app.title[0].value, "Overview")

        from mdcs.core import ProjectStore

        store = ProjectStore(self.project_directory.name)
        ebook_ids = {
            batch["id"]
            for batch in store.batches()
            if batch.get("kind") == "complete_book"
        }
        self.assertTrue(ebook_ids)
        selector_options = set(manuscript_app.sidebar.selectbox[0].options)
        self.assertFalse(ebook_ids & selector_options)
        self.assertNotIn(store.active_batch_id(), ebook_ids)

    def test_ebook_can_be_deleted_without_touching_manuscripts(self) -> None:
        app = self._app()
        app.button(key="start_new_book").click()
        app.run()

        from mdcs.core import ProjectStore

        store = ProjectStore(self.project_directory.name)
        ebook_id = store.active_batch_id()
        app.checkbox(key=f"confirm_delete_batch_{ebook_id}").set_value(True)
        app.run()
        app.button(key=f"delete_batch_confirm_{ebook_id}").click()
        app.run()

        self.assertEqual(list(app.exception), [])
        self.assertEqual(store.batches_for_product("ebook"), [])
        self.assertEqual(len(store.batches_for_product("manuscript")), 1)
        self.assertTrue(list(store.deleted_batches_dir.glob(f"{ebook_id}-*")))


class EbookReadingStartTests(unittest.TestCase):
    def test_large_book_uses_the_ebook_background_channel(self) -> None:
        pages = [
            {"id": f"page-{number}", "original_name": f"{number}.jpg"}
            for number in range(9)
        ]
        store = SimpleNamespace(root=Path("/tmp/mdcs-test-project"))
        with patch.object(
            complete_book_page,
            "pages_needing_reading",
            return_value=pages,
        ), patch.object(
            complete_book_page, "start_background_read"
        ) as start, patch.object(complete_book_page.st, "rerun"):
            complete_book_page._start_reading(store, "batch-0042")

        start.assert_called_once_with(
            store.root,
            batch_id="batch-0042",
            scope="not-accurate",
            channel="ebook",
        )


class ReadingLocationDefaultTests(unittest.TestCase):
    """A deployment that can read in the cloud opens on the cloud.

    The studio and the cloud produce the same e-book, so the choice is only
    ever about where the work happens — and a person who has not touched the
    radio cannot tell from the page which one they are on. That makes the
    default the whole of the decision for most books.
    """

    def test_the_cloud_is_the_opening_choice_when_it_is_configured(self) -> None:
        from mdcs import shell_ebook

        recorded: dict = {}

        def radio(label, options, **kwargs):
            recorded["label"] = label
            recorded["options"] = tuple(options)
            recorded["index"] = kwargs.get("index")
            return tuple(options)[kwargs.get("index", 0)]

        fake_st = SimpleNamespace(sidebar=SimpleNamespace(radio=radio))
        with patch.object(shell_ebook, "st", fake_st), patch(
            "mdcs.cloud.cloud_pipeline_configured", return_value=True
        ):
            self.assertEqual(shell_ebook._select_view(), shell_ebook._VIEW_CLOUD)

        self.assertEqual(
            recorded["options"],
            (shell_ebook._VIEW_STUDIO, shell_ebook._VIEW_CLOUD),
        )
        self.assertEqual(
            recorded["index"],
            recorded["options"].index(shell_ebook._VIEW_CLOUD),
        )

    def test_without_the_cloud_there_is_no_choice_to_make(self) -> None:
        from mdcs import shell_ebook

        def radio(*args, **kwargs):  # pragma: no cover - must never run
            raise AssertionError("a deployment without a bucket drew a radio")

        fake_st = SimpleNamespace(sidebar=SimpleNamespace(radio=radio))
        with patch.object(shell_ebook, "st", fake_st), patch(
            "mdcs.cloud.cloud_pipeline_configured", return_value=False
        ):
            self.assertEqual(shell_ebook._select_view(), shell_ebook._VIEW_STUDIO)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
