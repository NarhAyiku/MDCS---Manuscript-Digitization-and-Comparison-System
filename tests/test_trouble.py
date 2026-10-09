"""What a person sees when MDCS itself goes wrong (EL-155)."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from streamlit.runtime.scriptrunner_utils.exceptions import StopException

from mdcs import trouble


class ReferenceTests(unittest.TestCase):
    def test_a_reference_is_short_and_cannot_be_misread(self) -> None:
        for _ in range(200):
            ref = trouble.reference()
            self.assertEqual(len(ref), 4)
            for letter in "0O1I":
                self.assertNotIn(letter, ref)


class RecordTests(unittest.TestCase):
    def test_the_whole_traceback_goes_to_the_log_under_the_reference(self) -> None:
        try:
            raise RuntimeError('column "fidelity" does not exist')
        except RuntimeError as exc:
            with self.assertLogs("mdcs.trouble", level="ERROR") as log:
                ref = trouble.record(exc)
        joined = "\n".join(log.output)
        self.assertIn(f"[reference {ref}]", joined)
        self.assertIn("RuntimeError", joined)
        self.assertIn('column "fidelity" does not exist', joined)
        self.assertIn("Traceback", joined)


class DrawOrReportTests(unittest.TestCase):
    def test_an_error_is_logged_and_the_person_sees_the_apology(self) -> None:
        def draw() -> None:
            raise ValueError("psycopg.errors.UndefinedColumn")

        with patch.object(trouble, "render") as render, self.assertLogs(
            "mdcs.trouble", level="ERROR"
        ):
            trouble.draw_or_report(draw)
        render.assert_called_once()
        ref = render.call_args[0][0]
        self.assertEqual(len(ref), 4)

    def test_streamlit_s_own_control_flow_passes_straight_through(self) -> None:
        # st.stop() and st.rerun() are BaseExceptions the runtime must see.
        def stop() -> None:
            raise StopException()

        with patch.object(trouble, "render") as render:
            with self.assertRaises(StopException):
                trouble.draw_or_report(stop)
        render.assert_not_called()

    def test_a_page_that_draws_is_left_alone(self) -> None:
        drawn: list[str] = []
        with patch.object(trouble, "render") as render:
            trouble.draw_or_report(drawn.append, "page")
        self.assertEqual(drawn, ["page"])
        render.assert_not_called()


class WordingTests(unittest.TestCase):
    def test_the_apology_says_sorry_what_is_safe_and_what_to_do(self) -> None:
        text = f"{trouble.TITLE} {trouble.BODY}"
        self.assertIn("Sorry", text)
        self.assertIn("Nothing you uploaded or read is lost", text)
        self.assertIn("Try again", text)
        self.assertIn("quote the reference", text)
        for banned in ("Streamlit", "traceback", "Traceback", "500", "502", "exception"):
            self.assertNotIn(banned, text)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
