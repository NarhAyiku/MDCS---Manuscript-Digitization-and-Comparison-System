from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from mdcs import connection_notice


def _script() -> str:
    """The script exactly as it is handed to the browser."""

    return connection_notice._script()


class ConnectionNoticeTests(unittest.TestCase):
    def test_the_visitor_never_reads_the_word_streamlit(self) -> None:
        """Naming the framework is the whole reason this rewrite exists."""

        self.assertNotIn("Streamlit", connection_notice._TITLE)
        self.assertNotIn("Streamlit", connection_notice._BODY)

    def test_the_replacement_does_not_blame_the_internet(self) -> None:
        """A local run has no network involved, so sending someone to check
        one costs them time on something that was never the cause."""

        self.assertNotIn("internet", connection_notice._BODY.lower())

    def test_every_wording_streamlit_can_show_is_matched(self) -> None:
        """Streamlit picks its wording from the host name, so a run on
        127.0.0.1 gets a different sentence from one on localhost."""

        self.assertIn(
            "Streamlit server is not responding",
            connection_notice._STREAMLIT_PHRASES,
        )
        self.assertIn(
            "Is Streamlit still running", connection_notice._STREAMLIT_PHRASES
        )

    def test_the_wording_reaches_the_script_as_encoded_values(self) -> None:
        """Encoding as JSON is what stops an apostrophe ending the script."""

        script = _script()
        self.assertIn(json.dumps(connection_notice._TITLE), script)
        self.assertIn(json.dumps(connection_notice._BODY), script)
        self.assertIn(
            json.dumps(list(connection_notice._STREAMLIT_PHRASES)), script
        )
        self.assertNotIn("__TITLE__", script)
        self.assertNotIn("__PHRASES__", script)

    def test_only_a_connection_dialog_is_rewritten(self) -> None:
        """Streamlit's dialogs share one test id, so the script matches on
        the text; any other dialog must be left exactly as it is."""

        script = _script()
        self.assertIn('data-testid="stDialog"', script)
        self.assertIn("if (!matches(dialog.textContent", script)

    def test_the_notice_is_installed_only_once_per_page(self) -> None:
        """A rerun builds this component again; a second observer on the
        same document would rewrite the same dialog twice."""

        self.assertIn("mdcs-connection-notice", _script())

    def test_the_notice_goes_through_the_current_embedding_api(self) -> None:
        """components.v1.html is deprecated; st.iframe replaces it."""

        with patch.object(connection_notice.st, "iframe") as iframe:
            connection_notice.render_connection_notice()

        iframe.assert_called_once()
        self.assertIn("stDialog", iframe.call_args[0][0])

    def test_an_older_streamlit_still_gets_the_notice(self) -> None:
        """st.iframe is recent; the predecessor is used when it is absent."""

        with patch.object(connection_notice.st, "iframe", None):
            with patch("streamlit.components.v1.html") as html:
                connection_notice.render_connection_notice()

        html.assert_called_once()

    def test_drawing_the_notice_never_stops_the_app(self) -> None:
        """It is cosmetic. A failure here must not cost anyone the page."""

        with patch.object(connection_notice, "_embed") as embed:
            embed.side_effect = RuntimeError("no browser")
            connection_notice.render_connection_notice()


if __name__ == "__main__":
    unittest.main()
