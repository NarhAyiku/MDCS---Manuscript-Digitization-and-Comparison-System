from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mdcs.config import load_project_environment


class ProjectEnvironmentTests(unittest.TestCase):
    def test_explicit_dotenv_file_is_loaded_without_returning_values(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            environment_file = Path(directory) / ".env"
            environment_file.write_text(
                "OPENAI_API_KEY=placeholder-from-file\n",
                encoding="utf-8",
            )
            with patch.dict(os.environ, {}, clear=True):
                loaded = load_project_environment(environment_file)

                self.assertIs(loaded, True)
                self.assertEqual(
                    os.environ.get("OPENAI_API_KEY"),
                    "placeholder-from-file",
                )

    def test_existing_process_value_is_not_replaced(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            environment_file = Path(directory) / ".env"
            environment_file.write_text(
                "OPENAI_API_KEY=placeholder-from-file\n",
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {"OPENAI_API_KEY": "placeholder-from-process"},
                clear=True,
            ):
                load_project_environment(environment_file)

                self.assertEqual(
                    os.environ.get("OPENAI_API_KEY"),
                    "placeholder-from-process",
                )

    def test_missing_or_disabled_file_is_a_safe_no_op(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            environment_file = Path(directory) / ".env"
            environment_file.write_text(
                "OPENAI_API_KEY=placeholder-from-file\n",
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {"MDCS_LOAD_DOTENV": "0"},
                clear=True,
            ):
                self.assertFalse(load_project_environment(environment_file))
                self.assertNotIn("OPENAI_API_KEY", os.environ)

            self.assertFalse(
                load_project_environment(Path(directory) / "missing.env")
            )


if __name__ == "__main__":
    unittest.main()
