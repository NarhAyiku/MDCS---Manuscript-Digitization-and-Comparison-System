"""The way out of the application is a link to the public home page."""

from __future__ import annotations

import unittest

from mdcs.home_link import HOME_PATH, home_link


class HomeLinkTests(unittest.TestCase):
    def test_it_is_a_plain_link_to_the_site_root(self) -> None:
        markup = home_link("← MDCS home")
        self.assertIn(f'href="{HOME_PATH}"', markup)
        self.assertNotIn("target=", markup)
        self.assertNotIn("<script", markup)

    def test_the_label_and_title_are_escaped(self) -> None:
        markup = home_link("<b>", title='a "quoted" hint')
        self.assertIn("&lt;b&gt;", markup)
        self.assertIn("&quot;quoted&quot;", markup)

    def test_the_two_surfaces_get_their_own_style(self) -> None:
        self.assertIn("mdcs-home-link--sidebar", home_link("x"))
        self.assertIn("mdcs-home-link--page", home_link("x", sidebar=False))
