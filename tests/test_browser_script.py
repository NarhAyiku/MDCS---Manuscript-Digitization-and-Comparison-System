"""The one way a script reaches the visitor's page."""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from unittest.mock import patch

from mdcs import browser_script

ROOT = Path(__file__).resolve().parent.parent


class RunInBrowserTests(unittest.TestCase):
    def test_it_uses_the_zero_height_component_frame(self) -> None:
        with patch("mdcs.browser_script.components.html") as html:
            browser_script.run_in_browser("<script>1</script>")
        html.assert_called_once_with("<script>1</script>", height=0)

    def test_it_does_not_swallow_a_failure(self) -> None:
        with patch("mdcs.browser_script.components.html", side_effect=RuntimeError("no")):
            with self.assertRaises(RuntimeError):
                browser_script.run_in_browser("<script>1</script>")

    def test_nothing_in_mdcs_reaches_for_st_iframe_with_a_zero_height(self) -> None:
        """EL-149: st.iframe refuses height=0; an invisible script must go
        through run_in_browser. A visible embed with a real height (the
        diff view, the zoomable page) may still use st.iframe."""

        offenders = []
        for path in sorted((ROOT / "mdcs").rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            invisible = re.search(r"\bst\.iframe\((?:[^()]|\([^()]*\)){0,400}?height=0\b", text, re.S)
            if invisible or 'getattr(st, "iframe"' in text:
                offenders.append(path.name)
        self.assertEqual(offenders, [])
