#!/usr/bin/env python3
"""Give the application's HTML shell MDCS's identity instead of the framework's.

Streamlit serves one static ``index.html`` and fills the page in afterwards
from JavaScript. ``st.set_page_config`` therefore sets the tab title only
*after* React has booted, which leaves the served document saying:

    <title>Streamlit</title>

That is what a crawler indexes, what a link preview in a chat window shows,
and what the browser tab reads while the 2.1 MB bundle downloads. The first
MDCS deployment shipped exactly that.

This script rewrites the installed shell in place. It runs in the Docker
build, after ``pip install`` and before the image is sealed, so the file it
edits belongs to the image rather than to anyone's checkout.

It is idempotent, and it fails loudly rather than silently doing nothing:
if a future Streamlit changes the shell so the anchors below are missing,
the build stops instead of quietly serving the framework's name again.

The shell also gains the MDCS splash (``mdcs.splash``): the seal and the
name, painted by the browser from the HTML itself before a byte of the
bundle has arrived, and taken down by a few lines of script once the
workspace has drawn its first element. Until it was there, a click on a
door of the home page showed the framework's grey placeholder on a
near-black page for the whole of the load.

And it rewrites the public home page, which the same image serves, so that
it prefetches the bundle the installed Streamlit will ask for. The site is
built and committed long before the image is, and ``requirements.txt`` does
not pin Streamlit, so the file names — content-hashed — are only known
here, where the installed copy can be read.

    python3 scripts/brand_app_shell.py [--check]
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from mdcs import splash  # noqa: E402

MARK_OPEN = "<!-- MDCS shell: begin -->"
MARK_CLOSE = "<!-- MDCS shell: end -->"
SPLASH_OPEN = "<!-- MDCS splash: begin -->"
SPLASH_CLOSE = "<!-- MDCS splash: end -->"
#: Where a public page asks for the prefetch links, and how the links it
#: was given are framed so a second run replaces rather than repeats them.
PREFETCH_SLOT = "<!-- MDCS app prefetch -->"
PREFETCH_OPEN = "<!-- MDCS app prefetch: begin -->"
PREFETCH_CLOSE = "<!-- MDCS app prefetch: end -->"

#: Kept identical to app.py's st.set_page_config(page_title=...) so the tab
#: does not change its name once the application finishes loading.
TITLE = "MDCS · Manuscript Digitization"
DESCRIPTION = (
    "The MDCS workspace: turn photographed pages into reviewed text, and "
    "printed books into ordered e-books. Requires an account."
)


def shell_path() -> Path:
    """Where Streamlit's static shell lives in this environment."""
    import streamlit

    return Path(streamlit.__file__).resolve().parent / "static" / "index.html"


def brand_block(origin: str) -> str:
    return f"""{MARK_OPEN}
    <meta name="description" content="{DESCRIPTION}" />
    <!-- The workspace is behind a sign-in. Indexing it can only ever
         produce a search result that leads to a login form, and the public
         pages that should rank are on the site, not in here. -->
    <meta name="robots" content="noindex, follow" />
    <link rel="canonical" href="{origin}/" />
    <meta property="og:type" content="website" />
    <meta property="og:site_name" content="MDCS" />
    <meta property="og:title" content="{TITLE}" />
    <meta property="og:description" content="{DESCRIPTION}" />
    <meta property="og:url" content="{origin}/" />
    <meta property="og:image" content="{origin}/assets/og-home.jpg" />
    <meta name="twitter:card" content="summary_large_image" />
    <meta name="twitter:title" content="{TITLE}" />
    <meta name="twitter:description" content="{DESCRIPTION}" />
    <meta name="twitter:image" content="{origin}/assets/og-home.jpg" />
    <meta name="theme-color" content="#464836" />
    {MARK_CLOSE}"""


def strip_previous(
    html: str,
    open_mark: str = MARK_OPEN,
    close_mark: str = MARK_CLOSE,
    leave: str = "\n\n    ",
) -> str:
    """Remove an earlier run's block, and the whitespace that framed it.

    Taking the surrounding whitespace too is what makes a second run a
    no-op. Leaving it behind and then re-inserting the block's own leading
    newlines grows a blank run in the file every time the image is built.
    ``leave`` is what stands where the block was.
    """
    while open_mark in html and close_mark in html:
        start = html.index(open_mark)
        end = html.index(close_mark) + len(close_mark)
        while start > 0 and html[start - 1] in " \t\n":
            start -= 1
        while end < len(html) and html[end] in " \t\n":
            end += 1
        html = html[:start] + leave + html[end:]
    return html


def splash_head() -> str:
    """The splash's stylesheet, plus two rules of the shell's own.

    The page itself is painted in the appearance's colour, so that the
    instant before the splash is laid out — and the instant after it has
    faded, before the application's stylesheet arrives — is never white or
    the framework's near-black. And the framework's placeholder is retired:
    with the seal in front of it, its grey bars would only ever show for
    the moment the seal is fading.
    """
    light, dark = splash.PALETTE["light"]["page"], splash.PALETTE["dark"]["page"]
    return (
        f"{SPLASH_OPEN}\n    <style>\n{splash.css()}\n"
        f"html,body{{background:{light}}}\n"
        f'html[data-theme="dark"],html[data-theme="dark"] body{{background:{dark}}}\n'
        f'@media (prefers-color-scheme: dark){{html:not([data-theme="light"]),html:not([data-theme="light"]) body{{background:{dark}}}}}\n'
        '[data-testid="stAppSkeleton"]{display:none !important}\n'
        f"    </style>\n    {SPLASH_CLOSE}"
    )


def splash_body() -> str:
    """The splash itself, first in the body so it is painted first, and
    the script that takes it down."""
    return (
        f"{SPLASH_OPEN}\n{splash.markup(hidden=False)}\n"
        f"<script>\n{splash.shell_script()}\n</script>\n{SPLASH_CLOSE}"
    )


def add_splash(html: str) -> str:
    """Put the splash into a shell, replacing an earlier run's copy."""
    html = strip_previous(html, SPLASH_OPEN, SPLASH_CLOSE, leave="\n")
    if "</head>" not in html or "<body>" not in html:
        raise SystemExit(
            "The application shell has no <head> or <body> to carry the "
            "splash. Streamlit's index.html has changed shape; update "
            "scripts/brand_app_shell.py before shipping, or the load will "
            "show the framework's placeholder again."
        )
    # Head: the style goes last, after the bundle's own stylesheet link, so
    # that nothing the framework ships can out-rank it.
    cut = html.index("</head>")
    html = (
        html[:cut].rstrip(" \t\n")
        + "\n\n    "
        + splash_head()
        + "\n  "
        + html[cut:]
    )
    # Body: the splash is the first child, before the framework's root.
    cut = html.index("<body>") + len("<body>")
    html = html[:cut] + "\n" + splash_body() + "\n" + html[cut:].lstrip(" \t\n")
    return html


def rebrand(html: str, origin: str) -> str:
    html = strip_previous(html)

    if "<title>" not in html or "</title>" not in html:
        raise SystemExit(
            "The application shell has no <title> to replace. Streamlit's "
            "index.html has changed shape; update scripts/brand_app_shell.py "
            "before shipping, or the tab will carry the framework's name."
        )

    start = html.index("<title>")
    end = html.index("</title>") + len("</title>")
    html = html[:start] + f"<title>{TITLE}</title>" + html[end:]

    # The favicon link is replaced too: until React boots, the tab shows
    # whatever this points at, and Streamlit points it at its own mark.
    html = html.replace('href="./favicon.png"', 'href="./favicon.png?v=mdcs"')

    # Insert by splitting rather than by replacing, so the whitespace that
    # follows the block is written here instead of inherited from whatever
    # the file happened to hold before.
    anchor = f"<title>{TITLE}</title>"
    cut = html.index(anchor) + len(anchor)
    html = (
        html[:cut]
        + "\n\n    "
        + brand_block(origin)
        + "\n\n    "
        + html[cut:].lstrip(" \t\n")
    )
    return add_splash(html)


# --- the public home page: prefetch what the shell will ask for -----------

#: The shell's own references to its bundle: the module script, the chunks
#: it preloads, and its stylesheet. Each is ``./static/...`` in the shell.
_SHELL_ASSET = re.compile(
    r"""<(?:script|link)\b[^>]*?\b(?:src|href)="\./(static/(?:js|css)/[^"]+)"[^>]*>"""
)


def shell_assets(shell_html: str) -> list[str]:
    """The bundle files a shell loads, in the order it names them."""
    seen: list[str] = []
    for match in _SHELL_ASSET.finditer(shell_html):
        path = "/" + match.group(1)
        if path not in seen:
            seen.append(path)
    return seen


def prefetch_block(assets: list[str]) -> str:
    """Prefetch links for the bundle, ``crossorigin`` like the shell's own
    requests — a prefetch made without it lands in a different cache slot
    and the shell's module request would miss it and download again."""
    lines = []
    for path in assets:
        kind = "style" if path.endswith(".css") else "script"
        lines.append(
            f'<link rel="prefetch" href="{path}" as="{kind}" crossorigin />'
        )
    body = "\n    ".join(lines)
    return f"{PREFETCH_OPEN}\n    {body}\n    {PREFETCH_CLOSE}"


def add_prefetch(page_html: str, shell_html: str) -> str:
    """Give a public page the prefetch links for this shell's bundle.

    A page without the slot is returned unchanged; one carrying an earlier
    run's links has them replaced, so the result does not depend on how
    many times the image has been built.
    """
    page_html = strip_previous(
        page_html, PREFETCH_OPEN, PREFETCH_CLOSE, leave="\n    " + PREFETCH_SLOT + "\n    "
    )
    if PREFETCH_SLOT not in page_html:
        return page_html
    assets = shell_assets(shell_html)
    if not assets:
        raise SystemExit(
            "The application shell names no bundle files. Streamlit's "
            "index.html has changed shape; update scripts/brand_app_shell.py."
        )
    return page_html.replace(PREFETCH_SLOT, prefetch_block(assets), 1)


def brand_site(site_dir: Path, shell_html: str) -> list[Path]:
    """Rewrite every public page carrying the slot. Returns what changed."""
    changed: list[Path] = []
    for path in sorted(site_dir.rglob("*.html")):
        original = path.read_text(encoding="utf-8")
        if PREFETCH_SLOT not in original and PREFETCH_OPEN not in original:
            continue
        updated = add_prefetch(original, shell_html)
        if updated != original:
            path.write_text(updated, encoding="utf-8")
            changed.append(path)
    return changed


def replace_favicon(static_dir: Path, repo_root: Path) -> bool:
    """Put the MDCS seal where the framework's own icon was."""
    source = repo_root / "assets" / "branding" / "mdcs_logo_128.png"
    target = static_dir / "favicon.png"
    if not source.exists() or not target.exists():
        return False
    if target.read_bytes() == source.read_bytes():
        return False
    shutil.copyfile(source, target)
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="report whether the shell is already branded; change nothing",
    )
    args = parser.parse_args(argv)

    repo_root = REPO_ROOT
    origin = os.environ.get("MDCS_SITE_APP_ORIGIN", "https://rose-scottman--mdcs.eu-west.modal.run")
    origin = origin.rstrip("/")
    site_dir = Path(os.environ.get("MDCS_SITE_DIR", repo_root / "site"))

    path = shell_path()
    original = path.read_text(encoding="utf-8")

    if args.check:
        branded = MARK_OPEN in original and f"<title>{TITLE}</title>" in original
        splashed = SPLASH_OPEN in original and 'id="mdcs-splash"' in original
        home = site_dir / "index.html"
        prefetching = home.exists() and PREFETCH_OPEN in home.read_text(
            encoding="utf-8"
        )
        print(
            f"{path}\n  branded: {branded}"
            f"\n  title:   {'MDCS' if branded else 'the framework default'}"
            f"\n  splash:  {splashed}"
            f"\n{home}\n  prefetch: {prefetching}"
        )
        return 0 if branded and splashed and prefetching else 1

    updated = rebrand(original, origin)
    if updated != original:
        path.write_text(updated, encoding="utf-8")
        print(f"Rebranded {path}")
    else:
        print(f"Already branded: {path}")

    if replace_favicon(path.parent, repo_root):
        print("Replaced the pre-boot favicon with the MDCS seal.")

    if site_dir.is_dir():
        for page in brand_site(site_dir, updated):
            print(f"Prefetching the bundle from {page}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
