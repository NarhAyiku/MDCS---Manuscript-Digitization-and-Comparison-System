from __future__ import annotations

import re
import unittest
from unittest.mock import patch

from mdcs import styles


def _css(dark: bool) -> str:
    """The stylesheet exactly as the browser is given it."""

    written: list[str] = []
    with patch.object(styles.st, "markdown", lambda body, **kw: written.append(body)):
        styles.apply_theme(dark)
    return "\n".join(written)


def _rule(css: str, selector: str) -> str:
    """The declarations of the first rule whose selector list holds ``selector``."""

    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        if selector in match.group(1):
            return match.group(2)
    raise AssertionError(f"no rule for {selector!r}")


class PopoverTriggerTests(unittest.TestCase):
    """A book's delete control sits in the main column beside its title.

    It is a popover trigger, not an ``stButton``, so none of the button
    rules reach it: unstyled it took the theme's dark primary for its
    background and kept the page's near-black text for its label, and drew
    a solid dark patch with an invisible word in it.
    """

    def test_the_trigger_is_drawn_on_the_page_surface(self) -> None:
        for dark in (False, True):
            with self.subTest(dark=dark):
                css = _css(dark)
                rule = _rule(
                    css,
                    '[data-testid="stMainBlockContainer"] '
                    '[data-testid="stPopover"] button',
                )
                self.assertIn("background:var(--mdcs-surface)", rule)
                self.assertIn("color:var(--mdcs-text)", rule)

    def test_its_label_is_never_left_to_inherit(self) -> None:
        """The invisible word is the failure, so the child rule is the fix."""

        for dark in (False, True):
            with self.subTest(dark=dark):
                rule = _rule(
                    _css(dark),
                    '[data-testid="stMainBlockContainer"] '
                    '[data-testid="stPopover"] button *',
                )
                self.assertIn("color:var(--mdcs-text)", rule)

    def test_deleting_turns_dangerous_only_under_the_hand(self) -> None:
        """Quiet until reached for, unmistakable once it is."""

        for dark in (False, True):
            with self.subTest(dark=dark):
                rule = _rule(_css(dark), 'button[aria-expanded="true"]')
                self.assertIn("color:var(--mdcs-danger)", rule)


class ProgressRailTests(unittest.TestCase):
    """A book that has not been counted yet is at nought, and an unstyled
    rail drew its empty track dark — so "Counting the pages…" sat above a
    bar that looked completely full."""

    def test_the_empty_track_is_a_quiet_surface(self) -> None:
        for dark in (False, True):
            with self.subTest(dark=dark):
                rule = _rule(_css(dark), '[data-testid="stProgressBarTrack"]')
                self.assertIn("background:var(--mdcs-surface-alt)", rule)

    def test_only_the_read_part_carries_the_accent(self) -> None:
        for dark in (False, True):
            with self.subTest(dark=dark):
                rule = _rule(
                    _css(dark), '[data-testid="stProgressBarTrack"] > div'
                )
                self.assertIn("background:var(--mdcs-accent)", rule)

    def test_the_accent_is_not_a_shade_of_its_own_background(self) -> None:
        """The brand olive is the dark page's own colour; a fill drawn in it
        would be invisible exactly where progress matters most."""

        self.assertIn("--mdcs-accent: #464836;", _css(False))
        self.assertIn("--mdcs-accent: #A6AC80;", _css(True))


class StreamlitDomTests(unittest.TestCase):
    """The selectors are only worth anything if they name the elements
    Streamlit actually draws. The first attempt at the rail targeted a
    BaseWeb progress bar, which this Streamlit does not render at all: the
    rule was valid CSS that matched nothing. These are the test ids read
    out of the installed frontend bundle.
    """

    def test_the_selectors_name_live_streamlit_test_ids(self) -> None:
        css = _css(False)
        for test_id in (
            "stMainBlockContainer",
            "stPopoverButton",
            "stProgressBarTrack",
        ):
            with self.subTest(test_id=test_id):
                self.assertIn(f'[data-testid="{test_id}"]', css)

    def test_no_rule_waits_for_a_baseweb_progress_bar(self) -> None:
        self.assertNotIn('data-baseweb="progress-bar"', _css(False))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
