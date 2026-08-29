from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


class LandingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env_patcher = patch.dict(
            os.environ,
            {"MDCS_LOAD_DOTENV": "0", "MDCS_SKIP_LANDING": "0"},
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

    def test_landing_shows_first_and_hides_the_workspace(self) -> None:
        app = AppTest.from_file("app.py", default_timeout=30).run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.title[0].value, "What we do")
        # The workspace sidebar (batch selector, navigation radio) must not
        # exist before the visitor enters.
        self.assertEqual(len(app.sidebar.radio), 0)
        self.assertEqual(len(app.sidebar.selectbox), 0)

    def test_stepper_reaches_every_landing_page(self) -> None:
        app = AppTest.from_file("app.py", default_timeout=30).run()
        for index, title in enumerate(
            ("What we do", "How it works", "Try it")
        ):
            app.button(key=f"landing_step_{index}").click()
            app.run()
            self.assertEqual(list(app.exception), [])
            self.assertEqual(app.title[0].value, title)

    def test_next_and_back_walk_the_three_pages_in_order(self) -> None:
        app = AppTest.from_file("app.py", default_timeout=30).run()
        app.button(key="landing_next").click()
        app.run()
        self.assertEqual(app.title[0].value, "How it works")
        app.button(key="landing_next").click()
        app.run()
        self.assertEqual(app.title[0].value, "Try it")
        app.button(key="landing_back").click()
        app.run()
        self.assertEqual(app.title[0].value, "How it works")

    def test_enter_button_opens_the_workspace(self) -> None:
        app = AppTest.from_file("app.py", default_timeout=30).run()
        app.button(key="landing_step_2").click()
        app.run()
        app.button(key="landing_enter").click()
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.title[0].value, "Overview")
        self.assertEqual(len(app.sidebar.radio), 1)

    def test_preview_jump_lands_on_the_chosen_section(self) -> None:
        app = AppTest.from_file("app.py", default_timeout=30).run()
        app.button(key="landing_step_2").click()
        app.run()
        app.button(key="landing_try_import").click()
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.title[0].value, "Import & Review")

    def test_corner_button_opens_the_ebook_studio(self) -> None:
        app = AppTest.from_file("app.py", default_timeout=30).run()
        app.button(key="landing_ebook_entry").click()
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.title[0].value, "E-Book Studio")
        # The studio side shows no manuscript navigation.
        self.assertEqual(len(app.sidebar.radio), 0)

    def test_first_panel_doors_open_both_sides_of_the_app(self) -> None:
        # The opening panel offers one door per job. A visitor must reach
        # either side without walking the stepper first.
        app = AppTest.from_file("app.py", default_timeout=30).run()
        app.button(key="landing_door_ebook").click()
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.title[0].value, "E-Book Studio")

        app = AppTest.from_file("app.py", default_timeout=30).run()
        app.button(key="landing_door_manuscript").click()
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.title[0].value, "Overview")

    def test_landing_images_ship_with_the_repository(self) -> None:
        from mdcs.landing import _asset_uri

        for name in (
            "title_1875.jpg",
            "alphabet_1875.jpg",
            "adinkra_1825.jpg",
        ):
            uri = _asset_uri(name)
            self.assertIsNotNone(uri, f"{name} is missing from assets/landing")
            self.assertTrue(uri.startswith("data:image/jpeg;base64,"))

    def test_brand_logo_ships_with_the_repository(self) -> None:
        from mdcs.styles import _BRANDING, brand_logo_uri

        uri = brand_logo_uri()
        self.assertIsNotNone(uri, "mdcs_logo.svg is missing from assets/branding")
        self.assertTrue(uri.startswith("data:image/svg+xml;base64,"))
        for size in (1024, 512, 128, 64, 32):
            self.assertTrue(
                (_BRANDING / f"mdcs_logo_{size}.png").exists(),
                f"mdcs_logo_{size}.png is missing from assets/branding",
            )

    def test_skip_flag_goes_straight_to_the_workspace(self) -> None:
        with patch.dict(os.environ, {"MDCS_SKIP_LANDING": "1"}):
            app = AppTest.from_file("app.py", default_timeout=30).run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.title[0].value, "Overview")


if __name__ == "__main__":
    unittest.main()
