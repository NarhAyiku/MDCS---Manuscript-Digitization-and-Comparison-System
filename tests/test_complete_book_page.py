from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


class EbookStudioTests(unittest.TestCase):
    """The E-Book Studio is its own side of the app: a hard-copy book in,
    an e-book out — separate from the manuscript workspace."""

    def setUp(self) -> None:
        self.env_patcher = patch.dict(
            os.environ,
            {"MDCS_LOAD_DOTENV": "0", "MDCS_SKIP_LANDING": "1"},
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

    def _app(self) -> AppTest:
        return AppTest.from_file("app.py", default_timeout=30).run()

    def _enter_studio(self, app: AppTest) -> AppTest:
        app.sidebar.button(key="open_ebook_studio").click()
        app.run()
        return app

    def test_sidebar_entry_opens_the_studio(self) -> None:
        app = self._app()
        self.assertEqual(list(app.exception), [])
        self._enter_studio(app)
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.title[0].value, "E-Book Studio")
        # The studio replaces the manuscript chrome entirely: no navigation
        # radio, no batch selector.
        self.assertEqual(len(app.sidebar.radio), 0)
        self.assertEqual(len(app.sidebar.selectbox), 0)

    def test_back_button_returns_to_the_manuscript_workspace(self) -> None:
        app = self._enter_studio(self._app())
        app.sidebar.button(key="ebook_back_to_manuscripts").click()
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.title[0].value, "Overview")
        self.assertEqual(len(app.sidebar.radio), 1)

    def test_starting_an_ebook_creates_its_own_batch(self) -> None:
        app = self._enter_studio(self._app())
        app.button(key="start_new_book").click()
        app.run()
        self.assertEqual(list(app.exception), [])
        # The dedicated e-book batch is active and the upload step is shown.
        self.assertEqual(app.title[0].value, "E-Book Studio")
        markdown_text = " ".join(
            str(block.value) for block in app.markdown
        )
        self.assertIn("Add the photographs", markdown_text)

        from mdcs.core import ProjectStore

        store = ProjectStore(self.project_directory.name)
        active = store.active_batch()
        self.assertEqual(active.get("kind"), "complete_book")
        self.assertEqual(active.get("name"), "E-Book")

    def test_sidebar_new_ebook_button_creates_a_batch(self) -> None:
        app = self._enter_studio(self._app())
        app.sidebar.button(key="ebook_new_batch").click()
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.title[0].value, "E-Book Studio")

        from mdcs.core import ProjectStore

        store = ProjectStore(self.project_directory.name)
        active = store.active_batch()
        self.assertEqual(active.get("kind"), "complete_book")
        self.assertEqual(active.get("name"), "E-Book")

    def test_ebook_batches_stay_out_of_the_manuscript_selector(self) -> None:
        app = self._enter_studio(self._app())
        app.button(key="start_new_book").click()
        app.run()
        app.sidebar.button(key="ebook_back_to_manuscripts").click()
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.title[0].value, "Overview")

        from mdcs.core import ProjectStore

        store = ProjectStore(self.project_directory.name)
        ebook_ids = {
            batch["id"]
            for batch in store.batches()
            if batch.get("kind") == "complete_book"
        }
        self.assertTrue(ebook_ids)
        selector_options = set(app.sidebar.selectbox[0].options)
        self.assertFalse(ebook_ids & selector_options)
        # The manuscript side made its own batch active again.
        self.assertNotIn(store.active_batch_id(), ebook_ids)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
