#!/usr/bin/env python3
"""Build the public MDCS site from ``site_src/`` into ``site/``.

The site is plain HTML and one stylesheet. It downloads no JavaScript and
carries two short inline scripts, the appearance switch and the scroll
reveal. That is the point: the Streamlit application loads roughly 2.1 MB of
JavaScript before it can draw anything, and a person deciding whether MDCS is
for them should not have to download an application to read a paragraph.

This script is also the site's linter, and it refuses to write output when
any of the following is true. Each check exists because it is a defect a
reader can see:

* two pages share a title, or share a meta description;
* a page has anything other than exactly one ``<h1>``;
* a title or description is missing, or outside the length search engines
  will actually display;
* an ``<img>`` has no ``alt`` text (decorative images must say ``alt=""``);
* an internal link points at a page or asset that will not exist;
* placeholder text survived into the output.

Run ``python3 scripts/build_site.py --check`` to verify that the committed
``site/`` matches ``site_src/`` without writing anything; ``tests/`` runs
exactly that, so generated output can never drift from its source.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import shutil
import sys
import tomllib
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "site_src"
OUT = ROOT / "site"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mdcs import splash  # noqa: E402  (the moment between a door and the workspace)

#: Where the image build writes the prefetch links for the application's
#: bundle (scripts/brand_app_shell.py). Only the home page carries it: that
#: is the page with the doors, and the bundle is two megabytes a visitor to
#: the privacy notice has no reason to fetch.
APP_PREFETCH_SLOT = "<!-- MDCS app prefetch -->"

#: Text that means somebody stopped writing and never came back. The build
#: fails on any of it. "Streamlit" is on the list because the framework's
#: own name reaching a reader is the exact defect this project set out to
#: fix: the served <title> said "Streamlit" for the whole of the first
#: deployment.
PLACEHOLDERS = (
    "lorem ipsum",
    "todo",
    "fixme",
    "tbd",
    "coming soon",
    "placeholder",
    "your company",
    "your name here",
    "coming-soon",
    "vite + react",
    "create react app",
    "coming soon!",
    "streamlit",
    "example.com",
    "insert ",
    "xxx",
)

#: A title longer than this is truncated in results; shorter than this and
#: the page is not saying what it is.
TITLE_RANGE = (20, 65)
DESCRIPTION_RANGE = (70, 165)


class Problem(Exception):
    """A defect that must stop the build."""


# ---------------------------------------------------------------------------
# Parsing the fragments
# ---------------------------------------------------------------------------


@dataclass
class Fragment:
    """What the validator learned by walking one page body."""

    h1_count: int = 0
    images_without_alt: list[str] = field(default_factory=list)
    internal_links: list[str] = field(default_factory=list)
    faq: list[tuple[str, str]] = field(default_factory=list)


class _BodyReader(HTMLParser):
    """Walks a page body, collecting everything the build checks.

    A parser rather than a regular expression: ``alt`` may be quoted either
    way, attributes may be reordered, and an ``<img>`` inside a comment is
    not an image. Getting that wrong would mean shipping the defect the
    check exists to catch.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.result = Fragment()
        self._faq_depth: int | None = None
        self._capture: list[str] | None = None
        self._current_question: str | None = None
        self._answer: list[str] = []
        self._depth = 0

    # -- structure ---------------------------------------------------------
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key: (value or "") for key, value in attrs}
        self._depth += 1

        if tag == "h1":
            self.result.h1_count += 1

        if tag == "img":
            # A missing attribute and an empty one are different: alt="" is
            # a decision that the image is decorative, and is allowed.
            if "alt" not in attributes:
                self.result.images_without_alt.append(attributes.get("src", "?"))

        if tag == "a":
            href = attributes.get("href", "")
            if href and not href.startswith(
                ("http://", "https://", "mailto:", "tel:", "#")
            ):
                self.result.internal_links.append(href)

        if tag == "section" and "faq-item" in attributes.get("class", ""):
            self._faq_depth = self._depth
            self._current_question = None
            self._answer = []
        elif self._faq_depth is not None:
            if tag == "h2" and self._current_question is None:
                self._capture = []
            elif tag == "p" and self._current_question is not None:
                self._capture = self._answer

    def handle_endtag(self, tag: str) -> None:
        if tag == "h2" and self._capture is not None and self._current_question is None:
            self._current_question = "".join(self._capture).strip()
            self._capture = None
        elif tag == "p" and self._capture is self._answer:
            self._answer.append(" ")
            self._capture = None
        elif tag == "section" and self._faq_depth == self._depth:
            question = (self._current_question or "").strip()
            answer = re.sub(r"\s+", " ", "".join(self._answer)).strip()
            if question and answer:
                self.result.faq.append((question, answer))
            self._faq_depth = None
        self._depth -= 1

    def handle_data(self, data: str) -> None:
        if self._capture is not None:
            self._capture.append(data)


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------


@dataclass
class Page:
    slug: str
    file: str
    title: str
    description: str
    h1: str
    og_image: str
    og_image_alt: str
    schema: str = "page"
    nav: str = ""
    breadcrumb: str = ""
    priority: str = "0.5"
    listed: bool = True
    noindex: bool = False
    body: str = ""
    fragment: Fragment = field(default_factory=Fragment)

    @property
    def path(self) -> str:
        """The URL this page is actually served at.

        Directory-style with a trailing slash, except the root and the 404,
        which is a file the host serves for addresses that match nothing.
        Deriving it here rather than assuming a shape is what keeps the
        canonical tag pointing at a URL that exists.
        """
        if self.slug == "404":
            return "/404.html"
        return "/" if not self.slug else f"/{self.slug}/"

    @property
    def output_file(self) -> Path:
        if self.slug == "404":
            return OUT / "404.html"
        if not self.slug:
            return OUT / "index.html"
        return OUT / self.slug / "index.html"


def load_pages(config: dict) -> list[Page]:
    pages: list[Page] = []
    for entry in config["page"]:
        body_path = SRC / "pages" / entry["file"]
        if not body_path.exists():
            raise Problem(f"{entry['file']} is listed in pages.toml but does not exist")
        page = Page(
            slug=entry["slug"],
            file=entry["file"],
            title=entry["title"],
            description=entry["description"],
            h1=entry["h1"],
            og_image=entry["og_image"],
            og_image_alt=entry["og_image_alt"],
            schema=entry.get("schema", "page"),
            nav=entry.get("nav", ""),
            breadcrumb=entry.get("breadcrumb", ""),
            priority=entry.get("priority", "0.5"),
            listed=entry.get("listed", True),
            noindex=entry.get("noindex", False),
            body=body_path.read_text(encoding="utf-8").strip(),
        )
        reader = _BodyReader()
        reader.feed(page.body)
        reader.close()
        page.fragment = reader.result
        pages.append(page)
    return pages


# ---------------------------------------------------------------------------
# Structured data
# ---------------------------------------------------------------------------


def _organization(site: dict) -> dict:
    return {
        "@type": "Organization",
        "@id": f"{site['origin']}/#organization",
        "name": site["name"],
        "alternateName": site["full_name"],
        "url": f"{site['origin']}/",
        "logo": {
            "@type": "ImageObject",
            "url": f"{site['origin']}/assets/logo-512.png",
            "width": 512,
            "height": 512,
        },
    }


def structured_data(page: Page, site: dict) -> list[dict]:
    """The JSON-LD for one page.

    Only claims that the visible page also makes. There is deliberately no
    LocalBusiness, no AggregateRating and no Review here: MDCS has no
    premises to send anyone to and no ratings to report, and structured
    data that describes a business which does not exist is a false
    statement made to a search engine.
    """
    origin = site["origin"]
    url = f"{origin}{page.path}"
    graph: list[dict] = []

    if page.schema == "home":
        graph.append(_organization(site))
        graph.append(
            {
                "@type": "WebSite",
                "@id": f"{origin}/#website",
                "url": f"{origin}/",
                "name": site["name"],
                "description": page.description,
                "publisher": {"@id": f"{origin}/#organization"},
                "inLanguage": site["locale"],
            }
        )
    else:
        graph.append(
            {
                "@type": "WebPage",
                "@id": f"{url}#webpage",
                "url": url,
                "name": page.title,
                "description": page.description,
                "isPartOf": {"@id": f"{origin}/#website"},
                "inLanguage": site["locale"],
            }
        )

    if page.schema == "product":
        graph.append(
            {
                "@type": "SoftwareApplication",
                "@id": f"{url}#software",
                "name": f"MDCS {page.breadcrumb}",
                "applicationCategory": "BusinessApplication",
                "applicationSubCategory": "Document digitisation",
                "operatingSystem": "Any modern web browser",
                "url": url,
                "description": page.description,
                "publisher": {"@id": f"{origin}/#organization"},
            }
        )

    if page.schema == "faq" and page.fragment.faq:
        graph.append(
            {
                "@type": "FAQPage",
                "@id": f"{url}#faq",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": question,
                        "acceptedAnswer": {"@type": "Answer", "text": answer},
                    }
                    for question, answer in page.fragment.faq
                ],
            }
        )

    if page.breadcrumb:
        graph.append(
            {
                "@type": "BreadcrumbList",
                "@id": f"{url}#breadcrumbs",
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": 1,
                        "name": "Home",
                        "item": f"{origin}/",
                    },
                    {
                        "@type": "ListItem",
                        "position": 2,
                        "name": page.breadcrumb,
                        "item": url,
                    },
                ],
            }
        )

    return graph


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def render_nav(page: Page, pages: list[Page]) -> str:
    items = []
    for other in pages:
        if not other.listed or not other.nav:
            continue
        current = other.slug == page.slug
        aria = ' aria-current="page"' if current else ""
        items.append(
            f'<li><a href="{other.path}"{aria}>{html.escape(other.nav)}</a></li>'
        )
    return "\n          ".join(items)


def render_breadcrumbs(page: Page) -> str:
    if not page.breadcrumb:
        return ""
    return (
        '\n      <nav class="crumbs" aria-label="Breadcrumb">\n'
        "        <ol>\n"
        '          <li><a href="/">Home</a></li>\n'
        f'          <li aria-current="page">{html.escape(page.breadcrumb)}</li>\n'
        "        </ol>\n"
        "      </nav>"
    )


def asset_version(payload: bytes) -> str:
    """Ten hex characters of the SHA-1 of an asset, for its ``?v=`` address.

    Assets are cached for a year, so a changed file needs a changed address.
    """
    return hashlib.sha1(payload).hexdigest()[:10]


def render_page(
    page: Page,
    pages: list[Page],
    site: dict,
    versions: dict[str, str] | None = None,
) -> str:
    versions = versions or {}
    css_href = "/assets/site.css"
    if "/assets/site.css" in versions:
        css_href += "?v=" + versions["/assets/site.css"]
    font_href = "/assets/fonts/CharisSIL-Regular.woff2"
    if font_href in versions:
        font_href += "?v=" + versions[font_href]
    origin = site["origin"]
    url = f"{origin}{page.path}"
    graph = structured_data(page, site)
    json_ld = json.dumps(
        {"@context": "https://schema.org", "@graph": graph},
        indent=2,
        ensure_ascii=False,
    )
    robots = (
        "noindex, follow"
        if page.noindex
        else "index, follow, max-image-preview:large"
    )
    body = page.body
    contact = site.get("contact", "").strip()
    if "<!--contact-->" in body:
        body = body.replace(
            "<!--contact-->",
            (
                f'<p>Write to <a href="mailto:{html.escape(contact)}">'
                f"{html.escape(contact)}</a> and MDCS will answer.</p>"
                if contact
                else ""
            ),
        )

    analytics = site.get("analytics", "").strip()
    analytics_block = f"\n    {analytics}" if analytics else ""

    # The doors into the application are on the home page, so that is the
    # page that may prefetch what the application's shell will ask for.
    # The links themselves are written when the image is built, the only
    # time the installed Streamlit's file names are known.
    prefetch_block = f"\n    {APP_PREFETCH_SLOT}" if page.slug == "" else ""
    splash_style = splash.css()
    splash_markup = splash.markup(hidden=True)
    splash_script = splash.site_script()

    return f"""<!doctype html>
<html lang="{site['locale']}">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />

    <title>{html.escape(page.title)}</title>
    <meta name="description" content="{html.escape(page.description)}" />
    <link rel="canonical" href="{url}" />
    <meta name="robots" content="{robots}" />

    <meta property="og:type" content="website" />
    <meta property="og:site_name" content="{html.escape(site['name'])}" />
    <meta property="og:title" content="{html.escape(page.title)}" />
    <meta property="og:description" content="{html.escape(page.description)}" />
    <meta property="og:url" content="{url}" />
    <meta property="og:locale" content="en_GB" />
    <meta property="og:image" content="{origin}{page.og_image}" />
    <meta property="og:image:width" content="1200" />
    <meta property="og:image:height" content="630" />
    <meta property="og:image:alt" content="{html.escape(page.og_image_alt)}" />
    <meta name="twitter:card" content="summary_large_image" />
    <meta name="twitter:title" content="{html.escape(page.title)}" />
    <meta name="twitter:description" content="{html.escape(page.description)}" />
    <meta name="twitter:image" content="{origin}{page.og_image}" />
    <meta name="twitter:image:alt" content="{html.escape(page.og_image_alt)}" />

    <link rel="icon" href="/favicon.ico" sizes="32x32" />
    <link rel="icon" href="/favicon.svg" type="image/svg+xml" />
    <link rel="apple-touch-icon" href="/apple-touch-icon.png" />
    <link rel="manifest" href="/site.webmanifest" />
    <meta name="theme-color" content="#464836" media="(prefers-color-scheme: light)" />
    <meta name="theme-color" content="#171915" media="(prefers-color-scheme: dark)" />

    <link rel="preload" href="{font_href}"
          as="font" type="font/woff2" crossorigin />
    <script>
      /* The appearance this visitor chose — here or in the application,
         which shares the cookie — applied before the first paint so the
         page never flashes the other one. "System", or no choice, leaves
         the stylesheet following the machine's setting. */
      try {{
        var found = document.cookie.match(/(?:^|; )mdcs-theme=(system|light|dark)/);
        var chosen = found ? found[1] : null;
        if (!chosen) {{
          var older = localStorage.getItem("mdcs-theme");
          if (older === "dark" || older === "light") {{ chosen = older; }}
        }}
        if (chosen === "dark" || chosen === "light") {{
          document.documentElement.setAttribute("data-theme", chosen);
        }}
      }} catch (error) {{}}
    </script>
    <link rel="stylesheet" href="{css_href}" />
    <style>
      /* The splash shown the instant a door into the application is
         clicked: the same seal, name and colours the application's own
         shell paints next, so the hand-over between the two documents is
         invisible (mdcs/splash.py). */
{splash_style}
    </style>
    <script type="application/ld+json">
{json_ld}
    </script>{analytics_block}{prefetch_block}
  </head>
  <body>
    <a class="skip" href="#main">Skip to content</a>
{splash_markup}

    <header class="masthead">
      <a class="brand" href="/">
        <img src="/assets/logo.svg" width="34" height="34"
             alt="The MDCS seal: a bound codex inside a ring of Adinkra marks." />
        <span><strong>MDCS</strong><em>{html.escape(site['full_name'])}</em></span>
      </a>
      <nav aria-label="Primary">
        <ul>
          {render_nav(page, pages)}
        </ul>
      </nav>
      <label class="theme" title="Appearance: System follows this machine; Light and Dark hold one appearance">
        <span class="theme__glyph" aria-hidden="true">
          <svg class="theme__sun" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4.2"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1"/></svg>
          <svg class="theme__moon" viewBox="0 0 24 24"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/></svg>
        </span>
        <span class="visually-hidden">Appearance</span>
        <select class="theme__pick">
          <option value="system">System</option>
          <option value="light">Light</option>
          <option value="dark">Dark</option>
        </select>
      </label>
      <a class="cta" href="{site['app_origin']}/?app=manuscript">Open MDCS</a>
    </header>
{render_breadcrumbs(page)}
    <main id="main">
{body}
    </main>

    <footer class="colophon">
      <div>
        <strong>MDCS</strong>
        <p>{html.escape(site['full_name'])}. Two independent products for old
        pages: one that preserves a manuscript, one that rebuilds a printed
        book.</p>
      </div>
      <nav aria-label="Footer">
        <ul>
          <li><a href="/manuscript-workspace/">Manuscript Workspace</a></li>
          <li><a href="/ebook-studio/">E-Book Studio</a></li>
          <li><a href="/how-it-works/">How it works</a></li>
          <li><a href="/faq/">Questions</a></li>
          <li><a href="/privacy/">Privacy</a></li>
        </ul>
      </nav>
      <p class="fine">Page images from J. G. Christaller,
      <cite>A Grammar of the Asante and Fante Language called Tshi
      (Chwee, Twi)</cite>, Basel 1875 — public domain.</p>
    </footer>
    <script>
      /* The appearance control in the masthead: System, Light or Dark. The
         choice is a cookie this site and the application both read; nothing
         is sent anywhere else. */
      (function () {{
        var root = document.documentElement;
        var pick = document.querySelector(".theme__pick");
        function stored() {{
          var found = document.cookie.match(/(?:^|; )mdcs-theme=(system|light|dark)/);
          if (found) return found[1];
          try {{
            var older = localStorage.getItem("mdcs-theme");
            if (older === "dark" || older === "light") return older;
          }} catch (error) {{}}
          return "system";
        }}
        function apply(mode) {{
          if (mode === "dark" || mode === "light") root.setAttribute("data-theme", mode);
          else root.removeAttribute("data-theme");
        }}
        function remember(mode) {{
          var secure = location.protocol === "https:" ? "; secure" : "";
          document.cookie = "mdcs-theme=" + mode + "; path=/; max-age=31536000; samesite=lax" + secure;
          try {{ localStorage.setItem("mdcs-theme", mode); }} catch (error) {{}}
        }}
        if (pick) {{
          pick.value = stored();
          pick.addEventListener("change", function () {{
            apply(pick.value);
            remember(pick.value);
          }});
        }}
        /* Motion: allow colour transitions after first paint, reveal sections
           as they scroll in, and mark the masthead once the page has moved.
           Without script, or with reduced motion, everything just shows. */
        window.requestAnimationFrame(function () {{
          window.requestAnimationFrame(function () {{
            root.classList.add("is-ready");
          }});
        }});
        var items = document.querySelectorAll(
          "main > section, .door, .card, .steps li, .faq-item, .index");
        var counts = new Map();
        var reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        var observer = null;
        if (!reduced && "IntersectionObserver" in window) {{
          observer = new IntersectionObserver(function (entries) {{
            entries.forEach(function (entry) {{
              if (!entry.isIntersecting) return;
              entry.target.classList.add("is-visible");
              observer.unobserve(entry.target);
            }});
          }}, {{ threshold: 0.12, rootMargin: "0px 0px -8% 0px" }});
        }}
        Array.prototype.forEach.call(items, function (el) {{
          var index = counts.get(el.parentNode) || 0;
          counts.set(el.parentNode, index + 1);
          el.classList.add("reveal");
          el.style.setProperty("--i", String(index));
          if (observer) observer.observe(el);
          else el.classList.add("is-visible");
        }});
        var masthead = document.querySelector(".masthead");
        function scrolled() {{
          if (masthead) masthead.classList.toggle("is-scrolled", window.scrollY > 8);
        }}
        window.addEventListener("scroll", scrolled, {{ passive: true }});
        scrolled();
        /* The splash: shown on a plain click on a door into the
           application, hidden again if the browser comes back here from
           its cache (mdcs/splash.py). */
        {splash_script}
      }})();
    </script>
  </body>
</html>
"""


# ---------------------------------------------------------------------------
# Generated text files
# ---------------------------------------------------------------------------


def render_sitemap(pages: list[Page], site: dict) -> str:
    entries = "\n".join(
        f"  <url>\n"
        f"    <loc>{site['origin']}{page.path}</loc>\n"
        f"    <priority>{page.priority}</priority>\n"
        f"  </url>"
        for page in pages
        if page.listed and not page.noindex
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{entries}\n"
        "</urlset>\n"
    )


def render_robots(site: dict) -> str:
    return f"""# The public MDCS site is open to crawlers. The application behind it is
# not: every workspace URL is behind a sign-in, so indexing one would only
# ever produce a search result that leads to a login form.
User-agent: *
Allow: /
Disallow: /404.html
Disallow: /*?app=
Disallow: /_stcore/

Sitemap: {site['origin']}/sitemap.xml
"""


def render_llms(pages: list[Page], site: dict) -> str:
    lines = [
        f"# {site['name']} — {site['full_name']}",
        "",
        "> MDCS turns photographs of old pages into text you can trust. It is",
        "> two independent products sharing one sign-in: the Manuscript",
        "> Workspace, for pages where the exact wording, spelling and marks",
        "> matter and must be compared against a published edition; and the",
        "> E-Book Studio, for turning a photographed hard-copy book into an",
        "> ordered Word or PDF e-book.",
        "",
        "Pages are read by an AI vision service, and only when a person asks",
        "for a reading. Nothing is transmitted on its own, a failed reading",
        "writes nothing, and the final wording is always reviewed by a human",
        "before it is used. Source alphabets are preserved rather than",
        "flattened to English.",
        "",
        "## Pages",
        "",
    ]
    for page in pages:
        if not page.listed:
            continue
        label = page.nav or page.h1
        lines.append(f"- [{label}]({site['origin']}{page.path}): {page.description}")
    lines += [
        "",
        "## Notes",
        "",
        f"- The application itself is at {site['app_origin']}/ and requires an account.",
        "- MDCS is software, not a local business: it has no premises, no",
        "  opening hours and no walk-in service.",
        "",
    ]
    return "\n".join(lines)


def render_manifest(site: dict) -> str:
    return (
        json.dumps(
            {
                "name": f"{site['name']} — {site['full_name']}",
                "short_name": site["name"],
                "start_url": "/",
                "display": "standalone",
                "background_color": "#F6F6F2",
                "theme_color": "#464836",
                "icons": [
                    {
                        "src": "/assets/logo-192.png",
                        "sizes": "192x192",
                        "type": "image/png",
                    },
                    {
                        "src": "/assets/logo-512.png",
                        "sizes": "512x512",
                        "type": "image/png",
                    },
                ],
            },
            indent=2,
        )
        + "\n"
    )


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def _plain(markup: str) -> str:
    """Visible text of a fragment, with tags, entities and wrapping removed."""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", markup))).strip()


def app_path(site: dict) -> str:
    """The application's path on the site's own origin, or "" if none.

    Empty when the application answers at the site's own root (the current
    arrangement: a link into it is ``/?app=…``, and ``/`` is a known page)
    or on another host. Non-empty only if it is ever moved under a prefix
    again, in which case links under that prefix are accepted here.
    """

    origin = site["origin"].rstrip("/")
    app = site["app_origin"].rstrip("/")
    if app.startswith(origin + "/"):
        return app[len(origin):]
    return ""


def validate(pages: list[Page], assets: set[str], app_path: str = "") -> list[str]:
    problems: list[str] = []
    known_paths = {page.path for page in pages}

    seen_titles: dict[str, str] = {}
    seen_descriptions: dict[str, str] = {}

    for page in pages:
        where = page.file

        if page.h1 and _plain(page.h1) not in _plain(page.body):
            problems.append(
                f"{where}: the h1 in pages.toml is not the heading on the page"
            )

        if page.fragment.h1_count != 1:
            problems.append(
                f"{where}: has {page.fragment.h1_count} <h1> headings; every page "
                "needs exactly one"
            )

        for src in page.fragment.images_without_alt:
            problems.append(
                f"{where}: <img src=\"{src}\"> has no alt attribute "
                '(use alt="" only if it is decorative)'
            )

        low, high = TITLE_RANGE
        if not low <= len(page.title) <= high:
            problems.append(
                f"{where}: title is {len(page.title)} characters; keep it between "
                f"{low} and {high}"
            )
        low, high = DESCRIPTION_RANGE
        if not low <= len(page.description) <= high:
            problems.append(
                f"{where}: description is {len(page.description)} characters; keep "
                f"it between {low} and {high}"
            )

        if page.title in seen_titles:
            problems.append(
                f"{where}: title duplicates {seen_titles[page.title]} — every page "
                "needs its own"
            )
        seen_titles[page.title] = where
        if page.description in seen_descriptions:
            problems.append(
                f"{where}: description duplicates {seen_descriptions[page.description]}"
            )
        seen_descriptions[page.description] = where

        for href in page.fragment.internal_links:
            target = href.split("#", 1)[0].split("?", 1)[0]
            if not target:
                continue
            if target in known_paths or target in assets:
                continue
            if app_path and (target == app_path or target.startswith(app_path + "/")):
                continue
            problems.append(f"{where}: internal link {href} goes nowhere")

        haystack = f"{page.title} {page.description} {page.body}".lower()
        for token in PLACEHOLDERS:
            if token in haystack:
                problems.append(f"{where}: placeholder text {token!r} reached the page")

    return problems


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------


def build() -> dict[str, str | bytes]:
    """Render every output file in memory. Nothing is written here."""
    config = tomllib.loads((SRC / "pages.toml").read_text(encoding="utf-8"))
    site = dict(config["site"])
    site["origin"] = os.environ.get("MDCS_SITE_ORIGIN", site["origin"]).rstrip("/")
    site["app_origin"] = os.environ.get(
        "MDCS_SITE_APP_ORIGIN", site["app_origin"]
    ).rstrip("/")
    site["analytics"] = os.environ.get("MDCS_SITE_ANALYTICS", site.get("analytics", ""))

    pages = load_pages(config)

    static_dir = SRC / "static"
    assets: dict[str, bytes] = {}
    if static_dir.is_dir():
        for path in sorted(static_dir.rglob("*")):
            if path.is_file() and not path.name.startswith("."):
                assets["/" + path.relative_to(static_dir).as_posix()] = (
                    path.read_bytes()
                )

    problems = validate(pages, set(assets), app_path(site))
    if problems:
        raise Problem("\n".join(f"  - {line}" for line in problems))

    versions = {
        name: asset_version(payload)
        for name, payload in assets.items()
        if name in ("/assets/site.css", "/assets/fonts/CharisSIL-Regular.woff2")
    }
    files: dict[str, str | bytes] = {}
    for page in pages:
        files[page.output_file.relative_to(OUT).as_posix()] = render_page(
            page, pages, site, versions
        )
    files["sitemap.xml"] = render_sitemap(pages, site)
    files["robots.txt"] = render_robots(site)
    files["llms.txt"] = render_llms(pages, site)
    files["site.webmanifest"] = render_manifest(site)
    for name, payload in assets.items():
        files[name.lstrip("/")] = payload
    return files


def write(files: dict[str, str | bytes]) -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    for name, payload in files.items():
        target = OUT / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(payload, bytes):
            target.write_bytes(payload)
        else:
            target.write_text(payload, encoding="utf-8")


def check(files: dict[str, str | bytes]) -> list[str]:
    """Compare rendered output with what is committed in ``site/``."""
    differences: list[str] = []
    for name, payload in files.items():
        target = OUT / name
        if not target.exists():
            differences.append(f"missing from site/: {name}")
            continue
        actual = target.read_bytes()
        expected = payload if isinstance(payload, bytes) else payload.encode("utf-8")
        if actual != expected:
            differences.append(f"stale in site/: {name}")
    if OUT.exists():
        for path in OUT.rglob("*"):
            if path.is_file():
                name = path.relative_to(OUT).as_posix()
                if name not in files:
                    differences.append(f"orphan in site/: {name}")
    return differences


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify the committed site/ matches site_src/ without writing",
    )
    args = parser.parse_args(argv)

    try:
        files = build()
    except Problem as exc:
        print("The site was not built. Fix these first:\n", file=sys.stderr)
        print(exc, file=sys.stderr)
        return 1

    if args.check:
        differences = check(files)
        if differences:
            print("site/ is out of date. Run: python3 scripts/build_site.py")
            for line in differences:
                print(f"  - {line}")
            return 1
        print(f"site/ is up to date ({len(files)} files).")
        return 0

    write(files)
    pages = sum(1 for name in files if name.endswith(".html"))
    print(f"Built {pages} pages and {len(files) - pages} other files into site/.")

    config = tomllib.loads((SRC / "pages.toml").read_text(encoding="utf-8"))
    site = config["site"]
    outstanding = []
    if not site.get("contact", "").strip():
        outstanding.append(
            "site.contact is empty, so the privacy page carries no address to "
            "write to. Set it before the site is public."
        )
    origin = os.environ.get("MDCS_SITE_ORIGIN", site["origin"])
    if "onrender.com" in origin or "modal.run" in origin:
        outstanding.append(
            "site.origin is still the host's own subdomain. Point a custom "
            "domain here and change that one line."
        )
    for line in outstanding:
        print(f"  note: {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
