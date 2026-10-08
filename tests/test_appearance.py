"""One appearance for the site and the application, carried in a cookie."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from mdcs import appearance

APP_SCRIPT = str(Path(__file__).resolve().parent.parent / "app.py")


class ModeTests(unittest.TestCase):
    def test_the_cookie_names_the_mode_or_system_when_absent(self) -> None:
        self.assertEqual(appearance.mode_from_cookie({}), "System")
        self.assertEqual(appearance.mode_from_cookie({"mdcs-theme": "dark"}), "Dark")
        self.assertEqual(appearance.mode_from_cookie({"mdcs-theme": "LIGHT "}), "Light")
        self.assertEqual(appearance.mode_from_cookie({"mdcs-theme": "system"}), "System")
        self.assertEqual(appearance.mode_from_cookie({"mdcs-theme": "purple"}), "System")

    def test_light_and_dark_hold_whatever_the_machine_does(self) -> None:
        for machine_dark in (False, True):
            self.assertTrue(appearance.is_dark("Dark", machine_dark))
            self.assertFalse(appearance.is_dark("Light", machine_dark))
            self.assertEqual(appearance.is_dark("System", machine_dark), machine_dark)

    def test_the_cookie_script_sets_the_shared_cookie(self) -> None:
        with patch.object(appearance, "_secure", return_value=True):
            with patch("mdcs.browser_script.components.html") as embed:
                appearance.remember("Dark")
        script = embed.call_args[0][0]
        self.assertEqual(embed.call_args[1], {"height": 0})
        self.assertIn('"mdcs-theme" + "=" + "dark"', script)
        self.assertIn("path=/", script)
        self.assertIn("secure", script)


class InTheApplicationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = patch.dict(os.environ, {"MDCS_LOAD_DOTENV": "0"})
        self.env.start()
        self.project = tempfile.TemporaryDirectory()
        self.project_env = patch.dict(os.environ, {"MDCS_PROJECT_DIR": self.project.name})
        self.project_env.start()

    def tearDown(self) -> None:
        self.project_env.stop()
        self.project.cleanup()
        self.env.stop()

    def _app(self, product: str = "ebook") -> AppTest:
        app = AppTest.from_file(APP_SCRIPT, default_timeout=30)
        app.query_params["app"] = product
        return app.run()

    def test_the_control_offers_three_modes_and_starts_on_system(self) -> None:
        app = self._app()
        self.assertEqual(list(app.exception), [])
        control = app.sidebar.radio(key="theme_mode")
        self.assertEqual(list(control.options), ["System", "Light", "Dark"])
        self.assertEqual(control.value, "System")

    def test_choosing_dark_darkens_the_workspace_and_is_remembered(self) -> None:
        app = self._app("manuscript")
        app.sidebar.radio(key="theme_mode").set_value("Dark")
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertTrue(app.session_state["dark_mode"])
        app.sidebar.radio(key="theme_mode").set_value("Light")
        app.run()
        self.assertFalse(app.session_state["dark_mode"])

    def test_system_follows_the_machine(self) -> None:
        with patch.object(appearance, "system_prefers_dark", return_value=True):
            app = self._app()
            self.assertTrue(app.session_state["dark_mode"])
