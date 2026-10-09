"""The splash: what shows between a click on a door and the workspace."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mdcs import splash  # noqa: E402
from mdcs.styles import BRAND_SERIF, palette  # noqa: E402


class ColoursTests(unittest.TestCase):
    """The splash is painted in the application's own colours, restated so
    the build scripts need not import the application; the two must agree."""

    def test_each_appearance_matches_the_application_palette(self) -> None:
        for name, dark in (("light", False), ("dark", True)):
            colours = palette(dark)
            with self.subTest(appearance=name):
                self.assertEqual(splash.PALETTE[name]["page"], colours["page"])
                self.assertEqual(splash.PALETTE[name]["text"], colours["text"])
                self.assertEqual(splash.PALETTE[name]["muted"], colours["muted"])

    def test_the_name_is_set_in_the_sidebars_serif(self) -> None:
        self.assertEqual(splash.SERIF, BRAND_SERIF)


class StylesheetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.css = splash.css()

    def test_it_covers_the_page_above_everything(self) -> None:
        self.assertRegex(self.css, r"#mdcs-splash\{[^}]*position:fixed;inset:0;z-index:2147483000")

    def test_dark_is_declared_for_a_choice_and_for_a_dark_machine(self) -> None:
        dark = splash.PALETTE["dark"]["page"]
        self.assertIn(f'html[data-theme="dark"] #mdcs-splash{{background:{dark}', self.css)
        self.assertIn(
            f'@media (prefers-color-scheme: dark){{html:not([data-theme="light"]) #mdcs-splash{{background:{dark}',
            self.css,
        )

    def test_light_is_the_default(self) -> None:
        light = splash.PALETTE["light"]["page"]
        first = self.css[: self.css.index("}")]
        self.assertIn(f"background:{light}", first)

    def test_it_leaves_by_fading(self) -> None:
        self.assertIn("#mdcs-splash.is-leaving{opacity:0;pointer-events:none}", self.css)
        self.assertIn("#mdcs-splash[hidden]{display:none}", self.css)

    def test_reduced_motion_stops_the_animation(self) -> None:
        query = "@media (prefers-reduced-motion: reduce)"
        self.assertIn(query, self.css)
        self.assertIn("animation:none", self.css[self.css.index(query) :])


class MarkupTests(unittest.TestCase):
    def test_it_carries_the_seal_and_the_name_and_nothing_of_the_framework(self) -> None:
        markup = splash.markup(hidden=False)
        self.assertIn('id="mdcs-splash"', markup)
        self.assertIn('class="mdcs-splash__mark"', markup)
        self.assertIn("<svg", markup)
        self.assertIn(">MDCS<", markup)
        self.assertIn("Manuscript Digitization", markup)
        self.assertNotIn("Streamlit", markup)

    def test_hidden_is_an_attribute_on_the_root(self) -> None:
        self.assertIn('aria-live="polite" hidden>', splash.markup(hidden=True))
        self.assertNotIn(" hidden>", splash.markup(hidden=False))

    def test_the_seals_gradient_id_cannot_clash_with_the_master_file(self) -> None:
        svg = splash.mark_svg()
        self.assertNotIn('id="tile"', svg)
        self.assertNotIn("url(#tile)", svg)
        if "mdcs-splash-tile" in svg:
            self.assertIn('id="mdcs-splash-tile"', svg)
            self.assertIn("url(#mdcs-splash-tile)", svg)

    def test_the_wording_names_each_product(self) -> None:
        self.assertIn("Manuscript Workspace", splash.WORDING["manuscript"])
        self.assertIn("E-Book Studio", splash.WORDING["ebook"])
        self.assertIn("MDCS", splash.WORDING[None])


class ScriptTests(unittest.TestCase):
    def test_the_shell_script_settles_the_appearance_from_the_shared_cookie(self) -> None:
        script = splash.shell_script()
        self.assertIn("mdcs-theme=(system|light|dark)", script)
        self.assertIn('root.setAttribute("data-theme",chosen)', script)

    def test_the_shell_script_waits_for_an_element_with_height(self) -> None:
        script = splash.shell_script()
        self.assertIn('[data-testid="stMain"] [data-testid="stElementContainer"]', script)
        self.assertIn('[data-testid="stSidebar"] [data-testid="stElementContainer"]', script)
        self.assertIn("offsetHeight>0", script)

    def test_the_shell_script_never_hides_a_dialog(self) -> None:
        self.assertIn('[role="dialog"]', splash.shell_script())

    def test_the_shell_script_gives_up_eventually(self) -> None:
        self.assertIn(f"setTimeout(leave,{splash.GIVE_UP_AFTER_MS})", splash.shell_script())
        self.assertGreaterEqual(splash.GIVE_UP_AFTER_MS, 10000)

    def test_both_scripts_name_the_product_the_address_names(self) -> None:
        for script in (splash.shell_script(), splash.site_script()):
            self.assertIn("get('app')", script)
            self.assertIn(repr(splash.WORDING["manuscript"]), script)
            self.assertIn(repr(splash.WORDING["ebook"]), script)

    def test_the_site_script_only_answers_a_plain_click_on_a_door(self) -> None:
        script = splash.site_script()
        self.assertIn("event.button!==0||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey", script)
        self.assertIn("""closest('a[href^="/?app="]')""", script)
        self.assertIn("splash.hidden=false", script)

    def test_the_site_script_hides_the_splash_again_on_a_cached_return(self) -> None:
        self.assertIn('"pageshow"', splash.site_script())
        self.assertIn("event.persisted)splash.hidden=true", splash.site_script())


class BuiltSiteTests(unittest.TestCase):
    """What the committed pages carry."""

    @classmethod
    def setUpClass(cls) -> None:
        site = ROOT / "site"
        cls.pages = {p: p.read_text(encoding="utf-8") for p in site.rglob("*.html")}
        cls.home = (site / "index.html").read_text(encoding="utf-8")

    def test_every_page_carries_the_splash_hidden_with_its_stylesheet(self) -> None:
        for path, markup in self.pages.items():
            with self.subTest(page=path.name):
                self.assertIn('id="mdcs-splash" role="status" aria-live="polite" hidden>', markup)
                self.assertIn("#mdcs-splash{position:fixed", markup)
                self.assertIn("""closest('a[href^="/?app="]')""", markup)

    def test_the_home_page_does_not_need_a_third_script(self) -> None:
        scripts = re.findall(r"<script\b[^>]*>", self.home)
        inline = [tag for tag in scripts if "application/ld+json" not in tag]
        self.assertEqual(len(inline), 2, scripts)


if __name__ == "__main__":
    unittest.main()
