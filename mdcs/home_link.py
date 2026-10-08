"""The one way out of the application: a link to the public home page.

The application used to carry its own landing, and "home" meant that
chooser, kept in session state. The public site now holds the whole landing
at the same address, so home is a page, not a state, and leaving is a plain
navigation to ``/``.

It is a real anchor rendered with ``st.html``, not a button that runs a
script: Streamlit's component frames are sandboxed without
``allow-top-navigation``, so nothing inside the application may send the
browser elsewhere except a link the visitor follows. ``st.markdown`` would
also do, but it opens every link in a new tab, and home should replace the
workspace, not sit beside it.
"""

from __future__ import annotations

import html

HOME_PATH = "/"

_STYLE = """
<style>
  .mdcs-home-link {
    display: block;
    box-sizing: border-box;
    width: 100%;
    padding: 0.45rem 0.9rem;
    border-radius: 0.5rem;
    text-align: center;
    text-decoration: none;
    font-weight: 650;
    line-height: 1.4;
  }
  .mdcs-home-link--sidebar {
    background: rgba(255, 255, 255, 0.09);
    border: 1px solid rgba(255, 255, 255, 0.30);
    color: #F7F7F2;
  }
  .mdcs-home-link--sidebar:hover {
    background: rgba(255, 255, 255, 0.19);
    border-color: rgba(255, 255, 255, 0.48);
  }
  .mdcs-home-link--page {
    display: inline-block;
    width: auto;
    background: transparent;
    border: 1px solid var(--mdcs-border, #D8DAD2);
    color: inherit;
  }
  .mdcs-home-link--page:hover { background: var(--mdcs-surface-2, #ECEDE7); }
</style>
"""


def home_link(label: str, *, sidebar: bool = True, title: str | None = None) -> str:
    """Markup for a link to the public home page, for ``st.html``.

    ``sidebar`` styles it for the brand-coloured sidebar; otherwise for the
    page surface, as on the sign-in gate.
    """

    variant = "sidebar" if sidebar else "page"
    hint = f' title="{html.escape(title)}"' if title else ""
    return (
        _STYLE
        + f'<a class="mdcs-home-link mdcs-home-link--{variant}" '
        f'href="{HOME_PATH}"{hint}>{html.escape(label)}</a>'
    )
