"""The public site is generated, so these tests guard the generator.

Two kinds of check live here. The first is that ``site/`` — which is
committed, and which Render publishes without running a build — still
matches ``site_src/``. The second is that the qualities the site was built
for survive: one heading per page, a title and description that are the
page's own, alt text on every image, a canonical that points at the URL the
page is actually served from, and no trace of the framework's name in
anything a reader or a crawler sees.
"""

from __future__ import annotations

import html
import re
import sys
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import brand_app_shell  # noqa: E402
import build_site  # noqa: E402


class SiteBuildTests(unittest.TestCase):
    """site/ is committed output; it must never drift from its source."""

    def test_committed_site_matches_its_source(self) -> None:
        differences = build_site.check(build_site.build())
        self.assertEqual(
            differences,
            [],
            "site/ is out of date — run: python3 scripts/build_site.py",
        )

    def test_the_build_refuses_a_page_with_two_headings(self) -> None:
        pages = build_site.load_pages(
            {"page": [self._entry()]}
        )
        pages[0].body += "<h1>a second heading</h1>"
        reader = build_site._BodyReader()
        reader.feed(pages[0].body)
        reader.close()
        pages[0].fragment = reader.result
        problems = build_site.validate(pages, set())
        self.assertTrue(
            any("headings" in problem for problem in problems),
            f"a second <h1> should have been rejected; got {problems}",
        )

    def test_the_build_refuses_an_image_without_alt_text(self) -> None:
        page = build_site.load_pages({"page": [self._entry()]})[0]
        page.body = '<h1>Only one</h1><img src="/assets/logo.svg" />'
        reader = build_site._BodyReader()
        reader.feed(page.body)
        reader.close()
        page.fragment = reader.result
        problems = build_site.validate([page], set())
        self.assertTrue(
            any("alt" in problem for problem in problems),
            f"an image with no alt should have been rejected; got {problems}",
        )

    def test_the_build_refuses_a_link_that_goes_nowhere(self) -> None:
        page = build_site.load_pages({"page": [self._entry()]})[0]
        page.body = '<h1>Only one</h1><a href="/not-a-page/">go</a>'
        reader = build_site._BodyReader()
        reader.feed(page.body)
        reader.close()
        page.fragment = reader.result
        problems = build_site.validate([page], set())
        self.assertTrue(
            any("goes nowhere" in problem for problem in problems),
            f"a dangling internal link should have been rejected; got {problems}",
        )

    @staticmethod
    def _entry() -> dict:
        """A minimal, valid page entry that individual tests then spoil."""
        return {
            "slug": "how-it-works",
            "file": "how-it-works.html",
            "title": "A title that is comfortably long enough to pass",
            "description": (
                "A description written to sit inside the length a search "
                "result will actually display without being cut short."
            ),
            "h1": "",
            "og_image": "/assets/og-home.jpg",
            "og_image_alt": "A card.",
        }


class RenderedPageTests(unittest.TestCase):
    """What the committed HTML actually says."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.site = ROOT / "site"
        cls.pages = sorted(cls.site.rglob("*.html"))
        cls.html = {path: path.read_text(encoding="utf-8") for path in cls.pages}

    def test_there_are_pages_to_check(self) -> None:
        self.assertGreaterEqual(len(self.pages), 7)

    def test_every_page_has_exactly_one_heading(self) -> None:
        for path, markup in self.html.items():
            with self.subTest(page=path.name):
                self.assertEqual(len(re.findall(r"<h1[ >]", markup)), 1)

    def test_titles_and_descriptions_are_unique(self) -> None:
        titles, descriptions = [], []
        for markup in self.html.values():
            titles.append(re.search(r"<title>(.*?)</title>", markup).group(1))
            descriptions.append(
                re.search(r'name="description" content="(.*?)"', markup).group(1)
            )
        self.assertEqual(len(titles), len(set(titles)))
        self.assertEqual(len(descriptions), len(set(descriptions)))

    def test_every_image_has_alt_text(self) -> None:
        for path, markup in self.html.items():
            for tag in re.findall(r"<img\b[^>]*>", markup):
                with self.subTest(page=path.name, tag=tag[:60]):
                    self.assertIn("alt=", tag)

    def test_the_canonical_points_at_the_page_it_is_on(self) -> None:
        for path, markup in self.html.items():
            canonical = re.search(r'rel="canonical" href="([^"]+)"', markup).group(1)
            expected = path.relative_to(self.site).as_posix()
            expected = "/" if expected == "index.html" else "/" + expected
            expected = expected.replace("/index.html", "/")
            with self.subTest(page=path.name):
                self.assertTrue(
                    canonical.endswith(expected),
                    f"{path.name}: canonical {canonical} does not end with {expected}",
                )

    def test_the_framework_is_never_named_to_a_reader(self) -> None:
        for path, markup in self.html.items():
            with self.subTest(page=path.name):
                self.assertNotIn("streamlit", markup.lower())

    def test_the_404_is_not_offered_for_indexing(self) -> None:
        markup = (self.site / "404.html").read_text(encoding="utf-8")
        self.assertIn('content="noindex, follow"', markup)
        self.assertNotIn("/404", (self.site / "sitemap.xml").read_text())

    def test_the_sitemap_lists_every_public_page(self) -> None:
        sitemap = (self.site / "sitemap.xml").read_text(encoding="utf-8")
        listed = set(re.findall(r"<loc>(.*?)</loc>", sitemap))
        self.assertEqual(len(listed), 6)
        for url in listed:
            self.assertTrue(url.endswith("/"), f"{url} should be a directory URL")

    def test_robots_points_at_the_sitemap(self) -> None:
        robots = (self.site / "robots.txt").read_text(encoding="utf-8")
        self.assertIn("Sitemap: ", robots)
        self.assertIn("sitemap.xml", robots)

    def test_llms_txt_describes_the_products(self) -> None:
        text = (self.site / "llms.txt").read_text(encoding="utf-8")
        self.assertIn("Manuscript", text)
        self.assertIn("E-Book Studio", text)

    def test_the_faq_schema_repeats_the_visible_questions(self) -> None:
        markup = (self.site / "faq" / "index.html").read_text(encoding="utf-8")
        visible = [
            html.unescape(re.sub(r"<[^>]+>", "", heading)).strip()
            for heading in re.findall(r"<h2>(.*?)</h2>", markup, re.S)
        ]
        for question in visible:
            with self.subTest(question=question[:40]):
                self.assertIn(html.escape(question, quote=False), markup)

    def test_no_page_downloads_javascript(self) -> None:
        """The only scripts are the two short inline ones for the appearance
        switch, and the JSON-LD block, which is data. Nothing is fetched."""

        for path, markup in self.html.items():
            scripts = re.findall(r"<script\b[^>]*>", markup)
            with self.subTest(page=path.name):
                self.assertFalse(
                    any("src=" in tag for tag in scripts),
                    f"{path.name} downloads a script: {scripts}",
                )
                inline = [tag for tag in scripts if "application/ld+json" not in tag]
                self.assertEqual(len(inline), 2, scripts)


class TypefaceTests(unittest.TestCase):
    """The site ships its own serif so the Akan letters set everywhere.

    The faces are committed output of ``scripts/make_site_fonts.py``, which
    is the only place their coverage is checked (it needs fontTools). What
    is guarded here is the wiring: every face the stylesheet asks for is
    actually published, the one the page preloads is one of them, and the
    licence travels with them.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.site = ROOT / "site"
        cls.css = (cls.site / "assets" / "site.css").read_text(encoding="utf-8")
        cls.home = (cls.site / "index.html").read_text(encoding="utf-8")

    def _declared_faces(self) -> list[str]:
        return re.findall(r'url\("(/assets/fonts/[^"]+\.woff2)"\)', self.css)

    def test_the_stylesheet_declares_the_three_styles(self) -> None:
        faces = self._declared_faces()
        self.assertEqual(len(faces), 3, faces)
        for style in ("Regular", "Italic", "Bold"):
            self.assertTrue(any(style in face for face in faces), style)

    def test_every_declared_face_is_published(self) -> None:
        for face in self._declared_faces():
            with self.subTest(face=face):
                path = self.site / face.lstrip("/")
                self.assertTrue(path.is_file(), f"{face} is not in site/")
                # woff2 begins with the ASCII tag wOF2.
                self.assertEqual(path.read_bytes()[:4], b"wOF2")

    def test_the_preloaded_face_is_one_the_stylesheet_uses(self) -> None:
        preloads = re.findall(
            r'<link rel="preload" href="([^"]+)"\s+as="font"', self.home
        )
        self.assertEqual(len(preloads), 1, preloads)
        # The href carries a ?v= content version; the face is the path before it.
        self.assertIn(preloads[0].split("?", 1)[0], self._declared_faces())

    def test_the_licence_travels_with_the_faces(self) -> None:
        licence = self.site / "assets" / "fonts" / "LICENSE-CharisSIL.txt"
        self.assertTrue(licence.is_file())
        self.assertIn("SIL OPEN FONT LICENSE", licence.read_text(encoding="utf-8"))

    def test_the_body_is_set_in_the_shipped_serif(self) -> None:
        """System fonts differ by machine; the body must not depend on one."""

        body = re.search(r"\nbody \{(.*?)\n\}", self.css, re.S).group(1)
        self.assertIn("font-family: var(--serif)", body)
        self.assertIn('--serif: "Charis SIL"', self.css)


class OneOriginTests(unittest.TestCase):
    """The site and the application share one address, with no path between.

    Caddy serves ``site/`` and forwards the application's own requests to
    Streamlit from inside the one container (deploy/Caddyfile,
    deploy/start.sh): Streamlit's reserved prefixes, the two files its page
    loads from the root, and the root itself when the query names a product
    or carries a sign-in code. The proxy cannot run in a unit test, so what
    is guarded is the wiring the live checks in docs/WEBSITE.md then
    confirm — and, because the forwarded list is explicit, that it still
    covers every route the installed Streamlit reserves.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.site = ROOT / "site"
        cls.home = (cls.site / "index.html").read_text(encoding="utf-8")
        config = (ROOT / "site_src" / "pages.toml").read_text(encoding="utf-8")
        cls.origin = tomllib.loads(config)["site"]["app_origin"]
        cls.caddyfile = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
        cls.start = (ROOT / "deploy" / "start.sh").read_text(encoding="utf-8")
        cls.blueprint = (ROOT / "render.yaml").read_text(encoding="utf-8")
        cls.dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        match = re.search(r"^\s*@streamlit path (.+)$", cls.caddyfile, re.M)
        cls.forwarded = match.group(1).split() if match else []

    def test_the_pages_and_the_application_name_the_same_address(self) -> None:
        config = (ROOT / "site_src" / "pages.toml").read_text(encoding="utf-8")
        self.assertEqual(tomllib.loads(config)["site"]["origin"], self.origin)
        shell = (ROOT / "scripts" / "brand_app_shell.py").read_text(encoding="utf-8")
        self.assertIn(f'"MDCS_SITE_APP_ORIGIN", "{self.origin}"', shell)

    def test_the_two_doors_open_on_the_sign_in_with_the_product_chosen(self) -> None:
        self.assertIn('href="/?app=manuscript">Preserve a manuscript<', self.home)
        self.assertIn('href="/?app=ebook">Rebuild a printed book<', self.home)

    def test_every_page_opens_the_application_at_the_same_address(self) -> None:
        for path in sorted(self.site.rglob("*.html")):
            with self.subTest(page=path.name):
                markup = path.read_text(encoding="utf-8")
                self.assertIn(f'class="cta" href="{self.origin}/?app=manuscript"', markup)
                self.assertNotIn("/app/", markup)

    def test_a_link_into_the_application_is_a_link_to_the_root(self) -> None:
        site = {"origin": "https://mdcs.example", "app_origin": "https://mdcs.example"}
        self.assertEqual(build_site.app_path(site), "")
        # The home page has to exist for "/" to be a known target, as it
        # does on the real site.
        home = SiteBuildTests._entry()
        home.update(
            slug="",
            file="home.html",
            title="Another title that is comfortably long enough to pass",
            description=(
                "Another description written to sit inside the length a "
                "search result will display without being cut short."
            ),
        )
        pages = build_site.load_pages({"page": [home, SiteBuildTests._entry()]})
        # load_pages read the real home.html, whose links name pages this
        # two-page set does not have; the test is about the second page.
        pages[0].body = "<h1>Home</h1>"
        pages[1].body = (
            '<h1>Only one</h1><a href="/?app=ebook">in</a><a href="/elsewhere/">out</a>'
        )
        for page in pages:
            reader = build_site._BodyReader()
            reader.feed(page.body)
            reader.close()
            page.fragment = reader.result
        problems = build_site.validate(pages, set())
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("/elsewhere/", problems[0])

    def test_crawlers_are_kept_out_of_the_application(self) -> None:
        robots = (self.site / "robots.txt").read_text(encoding="utf-8")
        self.assertIn("Disallow: /*?app=", robots)
        self.assertIn("Disallow: /_stcore/", robots)

    def test_the_proxy_forwards_every_route_streamlit_reserves(self) -> None:
        """Read the prefixes from the installed Streamlit, not from memory."""

        from streamlit.web.server.starlette import starlette_routes as routes

        reserved = {
            getattr(routes, name)
            for name in dir(routes)
            if name.startswith("BASE_ROUTE_") and "/" not in getattr(routes, name)
        }
        self.assertGreaterEqual(len(reserved), 4, reserved)
        for prefix in sorted(reserved):
            with self.subTest(prefix=prefix):
                self.assertIn(f"/{prefix}/*", self.forwarded)

    def test_the_proxy_forwards_what_streamlits_page_loads_from_the_root(self) -> None:
        import streamlit

        index = (Path(streamlit.__file__).parent / "static" / "index.html").read_text(
            encoding="utf-8"
        )
        # A branded local shell (docs/WEBSITE.md) versions the favicon's
        # address; the file the proxy must forward is the path alone.
        for ref in set(re.findall(r'(?:src|href)="\./([^"/?]+)(?:\?[^"]*)?"', index)):
            with self.subTest(file=ref):
                self.assertIn(f"/{ref}", self.forwarded)

    def test_a_visit_that_wakes_the_container_waits_for_the_application(self) -> None:
        """EL-199: Caddy listens before Streamlit does, and answered 502."""

        proxied = self.caddyfile.count("reverse_proxy 127.0.0.1:8501")
        self.assertEqual(proxied, 2)
        self.assertEqual(self.caddyfile.count("\t\t\timport wait_for_app\n"), proxied)
        self.assertIn("lb_try_duration 60s", self.caddyfile)

    def test_the_root_is_the_application_only_when_the_query_says_so(self) -> None:
        self.assertIn("@app_at_root", self.caddyfile)
        for key in ("app", "code", "mdcs_auth", "token_hash"):
            self.assertIn("{query.%s}" % key, self.caddyfile)
        self.assertIn("handle @app_at_root {\n\t\treverse_proxy 127.0.0.1:8501", self.caddyfile)
        self.assertIn("root * /app/site", self.caddyfile)
        # Yesterday's /app/ bookmarks still open the application.
        self.assertIn("redir @old_app /?app=manuscript 302", self.caddyfile)
        # A wrong address is a real 404.
        self.assertIn("rewrite * /404.html", self.caddyfile)
        self.assertIn("status 404", self.caddyfile)

    def test_streamlit_runs_at_its_root_on_loopback_behind_the_proxy(self) -> None:
        self.assertNotIn("baseUrlPath", self.start)
        self.assertIn("--server.port=8501", self.start)
        self.assertIn("--server.address=127.0.0.1", self.start)
        self.assertIn("--server.disconnectedSessionTTL=7200", self.start)
        # Production never shows a traceback or an exception type (EL-155);
        # the local config keeps them for whoever is developing.
        self.assertIn("--client.showErrorDetails=none", self.start)
        self.assertIn("caddy run --config /app/deploy/Caddyfile", self.start)
        self.assertIn('CMD ["bash", "deploy/start.sh"]', self.dockerfile)
        self.assertIn("caddy validate --config deploy/Caddyfile", self.dockerfile)

    def test_the_image_carries_the_pages_it_serves(self) -> None:
        """EL-148: the build context once excluded site/ from the image."""

        ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
        ignored = {line.strip() for line in ignore.splitlines() if line.strip() and not line.startswith("#")}
        self.assertNotIn("site/", ignored)
        self.assertNotIn("site", ignored)
        self.assertIn("RUN test -f site/index.html", self.dockerfile)

    def test_the_blueprint_has_one_service_and_checks_health_at_the_root(self) -> None:
        services = re.findall(r"^  - type: (\w+)\n    name: (\S+)", self.blueprint, re.M)
        self.assertEqual(services, [("web", "mdcs")])
        self.assertIn("healthCheckPath: /_stcore/health", self.blueprint)
        self.assertIn("value: https://mdcs.onrender.com\n", self.blueprint)
        self.assertNotIn("/app/", self.blueprint)


class HomeIsCalmTests(unittest.TestCase):
    """The home page is one promise, two doors and three steps.

    By the owner's direction (2026-10-18) the page says one thing and offers
    two ways in. The trials, the shortcuts row, the page index and the
    duplicate buttons are gone, and nothing on the page is a box.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.home = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
        cls.css = (ROOT / "site" / "assets" / "site.css").read_text(encoding="utf-8")
        text = re.sub(r"<(script|style)\b.*?</\1>", " ", cls.home, flags=re.S | re.I)
        # The splash is carried hidden and shown only once a door is clicked;
        # its words are not words the page says.
        text = re.sub(r'<div id="mdcs-splash"[^>]*hidden>.*?\n</div>', " ", text, flags=re.S)
        cls.body = re.search(r"<body\b.*?</body>", text, re.S | re.I).group(0)
        cls.main = re.search(r"<main\b.*?</main>", cls.body, re.S).group(0)

    def test_the_two_doors_are_the_only_buttons_on_the_page(self) -> None:
        buttons = re.findall(r'<a class="button[^"]*" href="([^"]+)">([^<]+)<', self.main)
        self.assertEqual(
            buttons,
            [("/?app=manuscript", "Preserve a manuscript"), ("/?app=ebook", "Rebuild a printed book")],
        )
        # The masthead's "Open MDCS" is the only other way in.
        self.assertEqual(self.body.count("?app="), 3, self.body.count("?app="))

    def test_each_door_says_what_comes_back(self) -> None:
        doors = re.findall(r'<div class="door[^"]*">\s*<a class="button[^>]*>[^<]+</a>\s*<p>You get back', self.main)
        self.assertEqual(len(doors), 2)

    def test_the_page_is_a_promise_three_steps_and_nothing_else(self) -> None:
        self.assertEqual(re.findall(r"<h2>([^<]+)</h2>", self.main), ["How it works"])
        self.assertEqual(len(re.findall(r'<ol class="steps">', self.main)), 1)
        self.assertEqual(len(re.findall(r"<li>", self.main)), 3)
        for gone in ('class="index"', 'class="try"', 'class="shortcuts"', 'class="pills"', "&amp;go=", "<input", "<fieldset"):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, self.main)

    def test_the_home_page_says_little_and_plainly(self) -> None:
        words = html.unescape(re.sub(r"<[^>]+>", " ", self.body)).split()
        self.assertLessEqual(len(words), 320, len(words))
        plain = " ".join(words).lower()
        for jargon in ("canonical", "diplomatic", "pipeline", "extraction"):
            with self.subTest(jargon=jargon):
                self.assertNotIn(jargon, plain)

    def test_the_akan_letters_are_still_promised(self) -> None:
        self.assertIn("Ɔ, ɛ and ŋ", self.main)

    def test_the_masthead_holds_home_and_four_links(self) -> None:
        nav = re.search(r'<nav aria-label="Primary">.*?</nav>', self.home, re.S).group(0)
        self.assertEqual(
            re.findall(r">([^<]+)</a>", nav),
            ["Home", "Manuscript Workspace", "E-Book Studio", "How it works", "Questions"],
        )

    def test_the_stylesheet_stays_calm(self) -> None:
        # Hover changes colour; nothing lifts, and no door is a box.
        self.assertNotIn("translateY(-1px)", self.css)
        self.assertNotIn("translateY(-2px)", self.css)
        self.assertNotIn("border-inline-start: 3px", self.css)
        self.assertIn("--measure: 68ch;", self.css)


class AppearanceSwitchTests(unittest.TestCase):
    """A light/dark switch on every page, remembered in this browser only."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.site = ROOT / "site"
        cls.pages = {p: p.read_text(encoding="utf-8") for p in cls.site.rglob("*.html")}
        cls.css = (cls.site / "assets" / "site.css").read_text(encoding="utf-8")

    def test_every_page_has_the_switch_and_both_scripts(self) -> None:
        for path, markup in self.pages.items():
            with self.subTest(page=path.name):
                self.assertIn('<select class="theme__pick">', markup)
                self.assertEqual(
                    re.findall(r'<option value="(\w+)">(\w+)</option>', markup),
                    [("system", "System"), ("light", "Light"), ("dark", "Dark")],
                )
                # Applied in the head, before the stylesheet, so no flash.
                head = markup.split("</head>", 1)[0]
                # The cookie first (the application writes it too), then the
                # older localStorage value, before the stylesheet loads.
                self.assertIn("document.cookie.match(/(?:^|; )mdcs-theme=(system|light|dark)/)", head)
                self.assertLess(head.index("mdcs-theme="), head.index('href="/assets/site.css?v='))
                self.assertIn('document.cookie = "mdcs-theme=" + mode + "; path=/; max-age=31536000; samesite=lax"', markup)
                self.assertIn('root.removeAttribute("data-theme")', markup)

    def test_a_choice_wins_over_the_system_setting_both_ways(self) -> None:
        self.assertIn(':root:not([data-theme="light"]) {', self.css)
        self.assertIn(':root[data-theme="dark"] {', self.css)
        self.assertIn(':root[data-theme="light"] { color-scheme: light; }', self.css)
        # No colour lives only inside the dark blocks.
        for token in ("--paper", "--ink", "--rule", "--brand", "--on-brand", "--theme-sun", "--theme-moon", "--theme-turn"):
            with self.subTest(token=token):
                self.assertRegex(self.css, re.compile(r"^:root \{[^}]*" + re.escape(token) + ":", re.M))

    def test_the_switch_shows_the_other_appearances_glyph(self) -> None:
        self.assertIn(".theme__sun { display: var(--theme-sun); }", self.css)
        self.assertIn(".theme__moon { display: var(--theme-moon); }", self.css)


class VersionedAssetTests(unittest.TestCase):
    """Assets are cached for a year, so their URLs change when their bytes do."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.site = ROOT / "site"
        cls.pages = {p: p.read_text(encoding="utf-8") for p in cls.site.rglob("*.html")}
        cls.caddy = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")

    def test_the_stylesheet_href_carries_its_content_version(self) -> None:
        version = build_site.asset_version((self.site / "assets" / "site.css").read_bytes())
        for path, markup in self.pages.items():
            with self.subTest(page=path.name):
                self.assertEqual(re.findall(r'href="(/assets/site\.css[^"]*)"', markup), [f"/assets/site.css?v={version}"])

    def test_the_font_preload_carries_its_content_version(self) -> None:
        font = "CharisSIL-Regular.woff2"
        version = build_site.asset_version((self.site / "assets" / "fonts" / font).read_bytes())
        for path, markup in self.pages.items():
            if 'as="font"' not in markup:
                continue
            with self.subTest(page=path.name):
                self.assertIn(f'href="/assets/fonts/{font}?v={version}"', markup)

    def test_a_version_is_ten_lowercase_hex_characters(self) -> None:
        self.assertRegex(build_site.asset_version(b"x"), r"\A[0-9a-f]{10}\Z")

    def test_pages_are_revalidated_and_assets_are_immutable(self) -> None:
        self.assertIn("@page {", self.caddy)
        self.assertIn("not path /assets/*", self.caddy)
        self.assertIn('header @page Cache-Control "no-cache"', self.caddy)
        self.assertIn('header /assets/* Cache-Control "public, max-age=31536000, immutable"', self.caddy)


class MotionTests(unittest.TestCase):
    """Motion is an enhancement: the page is complete before any script runs."""

    @classmethod
    def setUpClass(cls) -> None:
        site = ROOT / "site"
        cls.css = (site / "assets" / "site.css").read_text(encoding="utf-8")
        cls.home = (site / "index.html").read_text(encoding="utf-8")
        cls.pages = {p: p.read_text(encoding="utf-8") for p in site.rglob("*.html")}

    def test_motion_tokens_live_on_root(self) -> None:
        root = re.search(r"^:root \{(.*?)\n\}", self.css, re.S | re.M).group(1)
        for token in ("--ease-out", "--ease-standard", "--dur-fast", "--dur", "--dur-slow"):
            with self.subTest(token=token):
                self.assertIn(token + ":", root)

    def test_reveal_rules(self) -> None:
        self.assertRegex(self.css, r"\.reveal \{[^}]*opacity: 0;[^}]*transform: translateY\(14px\)")
        self.assertRegex(self.css, r"\.reveal\.is-visible \{[^}]*opacity: 1;[^}]*transform: none;")
        self.assertIn("@keyframes rise", self.css)
        self.assertIn("@keyframes unveil", self.css)
        self.assertIn("transform-origin: left;", self.css)

    def test_masthead_theme_and_ready_rules(self) -> None:
        self.assertIn(".masthead.is-scrolled", self.css)
        self.assertIn("transform: rotate(var(--theme-turn))", self.css)
        self.assertIn("html.is-ready", self.css)

    def test_reduced_motion_shows_everything(self) -> None:
        query = "@media (prefers-reduced-motion: reduce)"
        self.assertIn(query, self.css)
        after = self.css[self.css.rindex(query):]
        self.assertIn(".reveal { opacity: 1; transform: none; transition: none; }", after)

    def test_no_page_ships_the_reveal_class_in_its_markup(self) -> None:
        for path, markup in self.pages.items():
            with self.subTest(page=path.name):
                self.assertNotIn('class="reveal"', markup)

    def test_the_end_of_body_script_drives_the_motion(self) -> None:
        tail = self.home.rsplit("<script", 1)[1]
        for needle in ("IntersectionObserver", '"is-visible"', '"is-scrolled"', '"is-ready"', "prefers-reduced-motion"):
            with self.subTest(needle=needle):
                self.assertIn(needle, tail)


class AppShellTests(unittest.TestCase):
    """The application's HTML shell, rewritten at image-build time."""

    SHELL = (
        "<!DOCTYPE html>\n<html lang='en'>\n  <head>\n"
        '    <link rel="shortcut icon" href="./favicon.png" />\n\n'
        "    <title>Streamlit</title>\n\n"
        "    <!-- initialize -->\n"
        '    <script type="module" crossorigin src="./static/js/index.AbC.js"></script>\n'
        '    <link rel="modulepreload" crossorigin href="./static/js/chunk.DeF.js">\n'
        '    <link rel="stylesheet" crossorigin href="./static/css/index.GhI.css">\n'
        "  </head>\n  <body>\n"
        "    <noscript>You need to enable JavaScript to run this app.</noscript>\n"
        '    <div id="root"></div>\n'
        "  </body>\n</html>\n"
    )

    def test_the_title_stops_naming_the_framework(self) -> None:
        result = brand_app_shell.rebrand(self.SHELL, "https://mdcs.test")
        self.assertIn(f"<title>{brand_app_shell.TITLE}</title>", result)
        self.assertNotIn("<title>Streamlit</title>", result)

    def test_the_shell_gains_a_description_and_a_social_card(self) -> None:
        result = brand_app_shell.rebrand(self.SHELL, "https://mdcs.test")
        self.assertIn('name="description"', result)
        self.assertIn('property="og:image"', result)
        self.assertIn('name="twitter:card"', result)

    def test_the_workspace_is_kept_out_of_search_results(self) -> None:
        result = brand_app_shell.rebrand(self.SHELL, "https://mdcs.test")
        self.assertIn('content="noindex, follow"', result)

    def test_running_it_twice_changes_nothing_the_second_time(self) -> None:
        once = brand_app_shell.rebrand(self.SHELL, "https://mdcs.test")
        twice = brand_app_shell.rebrand(once, "https://mdcs.test")
        self.assertEqual(once, twice)

    def test_it_refuses_a_shell_it_does_not_recognise(self) -> None:
        with self.assertRaises(SystemExit):
            brand_app_shell.rebrand("<html><head></head></html>", "https://mdcs.test")

    def test_it_refuses_a_shell_with_nowhere_to_put_the_splash(self) -> None:
        with self.assertRaises(SystemExit):
            brand_app_shell.rebrand(
                "<html><head><title>Streamlit</title></head></html>",
                "https://mdcs.test",
            )

    # --- the splash ---------------------------------------------------------

    def test_the_splash_is_the_first_thing_in_the_body(self) -> None:
        result = brand_app_shell.rebrand(self.SHELL, "https://mdcs.test")
        body = result[result.index("<body>") :]
        self.assertLess(body.index('id="mdcs-splash"'), body.index('id="root"'))
        self.assertNotIn(" hidden", body[: body.index('id="root"')])

    def test_the_splash_style_comes_after_the_frameworks_stylesheet(self) -> None:
        result = brand_app_shell.rebrand(self.SHELL, "https://mdcs.test")
        head = result[: result.index("</head>")]
        self.assertLess(head.index("index.GhI.css"), head.index("#mdcs-splash{"))
        self.assertIn('[data-testid="stAppSkeleton"]{display:none !important}', head)

    def test_the_shell_script_takes_the_splash_down_on_the_first_element(self) -> None:
        result = brand_app_shell.rebrand(self.SHELL, "https://mdcs.test")
        self.assertIn('[data-testid="stElementContainer"]', result)
        self.assertIn('[role="dialog"]', result)
        self.assertIn("mdcs-theme=(system|light|dark)", result)

    def test_the_splash_survives_a_second_run_once(self) -> None:
        once = brand_app_shell.rebrand(self.SHELL, "https://mdcs.test")
        twice = brand_app_shell.rebrand(once, "https://mdcs.test")
        self.assertEqual(once, twice)
        self.assertEqual(twice.count('id="mdcs-splash"'), 1)
        self.assertEqual(twice.count("#mdcs-splash{position:fixed"), 1)

    # --- the home page prefetches the bundle ----------------------------------

    PAGE = (
        "<!doctype html>\n<html>\n  <head>\n    <title>MDCS</title>\n"
        f"    {brand_app_shell.PREFETCH_SLOT}\n  </head>\n  <body></body>\n</html>\n"
    )

    def test_the_shells_bundle_files_are_read_in_order(self) -> None:
        self.assertEqual(
            brand_app_shell.shell_assets(self.SHELL),
            ["/static/js/index.AbC.js", "/static/js/chunk.DeF.js", "/static/css/index.GhI.css"],
        )

    def test_the_home_page_prefetches_every_file_the_shell_loads(self) -> None:
        result = brand_app_shell.add_prefetch(self.PAGE, self.SHELL)
        self.assertNotIn(brand_app_shell.PREFETCH_SLOT, result)
        self.assertIn(
            '<link rel="prefetch" href="/static/js/index.AbC.js" as="script" crossorigin />',
            result,
        )
        self.assertIn(
            '<link rel="prefetch" href="/static/js/chunk.DeF.js" as="script" crossorigin />',
            result,
        )
        self.assertIn(
            '<link rel="prefetch" href="/static/css/index.GhI.css" as="style" crossorigin />',
            result,
        )

    def test_a_rebuilt_image_replaces_the_links_rather_than_repeating_them(self) -> None:
        once = brand_app_shell.add_prefetch(self.PAGE, self.SHELL)
        newer = self.SHELL.replace("index.AbC.js", "index.XyZ.js")
        twice = brand_app_shell.add_prefetch(once, newer)
        self.assertEqual(twice.count('rel="prefetch"'), 3)
        self.assertIn("index.XyZ.js", twice)
        self.assertNotIn("index.AbC.js", twice)
        self.assertEqual(twice, brand_app_shell.add_prefetch(twice, newer))

    def test_a_page_without_the_slot_is_left_alone(self) -> None:
        page = self.PAGE.replace(brand_app_shell.PREFETCH_SLOT, "")
        self.assertEqual(brand_app_shell.add_prefetch(page, self.SHELL), page)

    def test_a_shell_naming_no_bundle_stops_the_build(self) -> None:
        with self.assertRaises(SystemExit):
            brand_app_shell.add_prefetch(self.PAGE, "<html><head></head></html>")

    def test_the_committed_home_page_carries_the_slot_and_the_others_do_not(self) -> None:
        site = ROOT / "site"
        self.assertIn(
            brand_app_shell.PREFETCH_SLOT, (site / "index.html").read_text(encoding="utf-8")
        )
        for path in site.rglob("*.html"):
            if path == site / "index.html":
                continue
            with self.subTest(page=path):
                self.assertNotIn(brand_app_shell.PREFETCH_SLOT, path.read_text(encoding="utf-8"))

    def test_the_installed_shell_is_one_this_script_understands(self) -> None:
        """Run against the real file, unchanged on disk, so a Streamlit
        upgrade that moves the anchors fails here before it fails the image."""
        shell = brand_app_shell.shell_path().read_text(encoding="utf-8")
        result = brand_app_shell.rebrand(shell, "https://mdcs.test")
        self.assertIn('id="mdcs-splash"', result)
        self.assertGreaterEqual(len(brand_app_shell.shell_assets(shell)), 2)


if __name__ == "__main__":
    unittest.main()
