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

    python3 scripts/brand_app_shell.py [--check]
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

MARK_OPEN = "<!-- MDCS shell: begin -->"
MARK_CLOSE = "<!-- MDCS shell: end -->"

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


def strip_previous(html: str) -> str:
    """Remove an earlier run's block, and the whitespace that framed it.

    Taking the surrounding whitespace too is what makes a second run a
    no-op. Leaving it behind and then re-inserting the block's own leading
    newlines grows a blank run in the file every time the image is built.
    """
    while MARK_OPEN in html and MARK_CLOSE in html:
        start = html.index(MARK_OPEN)
        end = html.index(MARK_CLOSE) + len(MARK_CLOSE)
        while start > 0 and html[start - 1] in " \t\n":
            start -= 1
        while end < len(html) and html[end] in " \t\n":
            end += 1
        html = html[:start] + "\n\n    " + html[end:]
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
    return (
        html[:cut]
        + "\n\n    "
        + brand_block(origin)
        + "\n\n    "
        + html[cut:].lstrip(" \t\n")
    )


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

    repo_root = Path(__file__).resolve().parent.parent
    origin = os.environ.get("MDCS_SITE_APP_ORIGIN", "https://mdcs.onrender.com/app")
    origin = origin.rstrip("/")

    path = shell_path()
    original = path.read_text(encoding="utf-8")

    if args.check:
        branded = MARK_OPEN in original and f"<title>{TITLE}</title>" in original
        print(
            f"{path}\n  branded: {branded}"
            f"\n  title:   {'MDCS' if branded else 'the framework default'}"
        )
        return 0 if branded else 1

    updated = rebrand(original, origin)
    if updated != original:
        path.write_text(updated, encoding="utf-8")
        print(f"Rebranded {path}")
    else:
        print(f"Already branded: {path}")

    if replace_favicon(path.parent, repo_root):
        print("Replaced the pre-boot favicon with the MDCS seal.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
