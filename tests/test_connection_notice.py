from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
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
        self.assertIn('var kind = kindOf(dialog.textContent || "");', script)
        self.assertIn("if (!kind) { return; }", script)

    def test_the_notice_is_installed_only_once_per_page(self) -> None:
        """A rerun builds this component again; a second observer on the
        same document would rewrite the same dialog twice."""

        self.assertIn("mdcs-connection-notice", _script())

    def test_the_script_runs_through_the_zero_height_component_frame(self) -> None:
        """The one route proved to run a script in the page (EL-149)."""

        with patch("mdcs.browser_script.components.html") as html:
            connection_notice.render_connection_notice()

        html.assert_called_once()
        self.assertIn("stDialog", html.call_args[0][0])
        self.assertEqual(html.call_args[1], {"height": 0})

    def test_a_failed_retry_during_a_deploy_is_told_apart_from_an_outage(
        self,
    ) -> None:
        """The owner saw "Connection error — Connection failed with status
        502" while MDCS was redeploying (2026-10-09). It is Streamlit
        retrying, not the server gone, and it clears by itself (EL-155)."""

        self.assertIn(
            "Connection failed with status", connection_notice._RECONNECT_PHRASES
        )
        for wording in (
            connection_notice._RECONNECT_TITLE,
            connection_notice._RECONNECT_BODY,
        ):
            self.assertNotIn("Streamlit", wording)
            self.assertNotIn("502", wording)
            self.assertNotIn("status", wording)
        self.assertIn("Nothing is lost", connection_notice._RECONNECT_BODY)
        script = _script()
        self.assertIn(json.dumps(connection_notice._RECONNECT_TITLE), script)
        self.assertIn(json.dumps(connection_notice._RECONNECT_BODY), script)
        self.assertNotIn("__RECONNECT", script)
        self.assertNotIn("__RELOAD_AFTER__", script)

    def test_a_reconnect_offers_reload_only_after_a_real_wait(self) -> None:
        """Streamlit takes the box down itself once the link is back, and
        a deploy hands over in seconds; a button that flashes up and
        vanishes is noise. An outage still gets the button at once."""

        self.assertGreaterEqual(connection_notice._RELOAD_AFTER_SECONDS, 30)
        self.assertLessEqual(connection_notice._RELOAD_AFTER_SECONDS, 180)
        script = _script()
        self.assertIn('if (kind === "reconnect") {', script)
        self.assertIn("setTimeout(function () {", script)
        self.assertIn("if (doc.contains(dialog)) { addReload(dialog); }", script)

    def test_the_outage_wording_still_wins_where_both_boxes_share_a_title(
        self,
    ) -> None:
        """Both of Streamlit's boxes are titled "Connection error"; only the
        sentence is matched, and the outage sentence is asked first."""

        self.assertNotIn("Connection error", connection_notice._RECONNECT_PHRASES)
        script = _script()
        self.assertLess(
            script.index('if (anyOf(text, PHRASES)) { return "outage"; }'),
            script.index('if (anyOf(text, RECONNECT_PHRASES)) { return "reconnect"; }'),
        )

    @unittest.skipIf(shutil.which("node") is None, "node is not installed")
    def test_the_matcher_sorts_the_three_cases_as_the_browser_will(self) -> None:
        """The actual shipped function, run: outage, reconnect, neither."""

        script = _script()
        start = script.index("var PHRASES = ")
        end = script.index("function rewrite(dialog) {")
        source = script[start:end]
        probe = (
            source
            + """
const cases = [
  "Connection error Streamlit server is not responding. Are you connected to the internet?",
  'Connection error Connection failed with status 502, and response "".',
  "Delete this book? Its uploaded files leave storage with it.",
];
console.log(JSON.stringify(cases.map(kindOf)));
"""
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "probe.js"
            path.write_text(probe, encoding="utf-8")
            result = subprocess.run(
                ["node", str(path)], capture_output=True, text=True, timeout=60, check=True
            )
        self.assertEqual(json.loads(result.stdout), ["outage", "reconnect", None])

    def test_drawing_the_notice_never_stops_the_app(self) -> None:
        """It is cosmetic. A failure here must not cost anyone the page."""

        with patch.object(connection_notice, "_embed") as embed:
            embed.side_effect = RuntimeError("no browser")
            connection_notice.render_connection_notice()


if __name__ == "__main__":
    unittest.main()
