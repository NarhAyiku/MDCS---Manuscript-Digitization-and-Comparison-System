"""The one way the server runs a script in the visitor's browser.

Three things in MDCS need a few lines of JavaScript on the page: setting
the sign-in cookie (``mdcs.auth_sessions``), setting the appearance cookie
(``mdcs.appearance``), and rewording Streamlit's connection dialog
(``mdcs.connection_notice``). Streamlit's server cannot touch the page, so
each hands its script to a zero-height component frame, which is
same-origin with the page and may reach ``window.parent.document``.

They used to do this three times over, each preferring ``st.iframe`` when
it existed and falling back to ``components.v1.html`` when it did not — and
each wrapped in ``except Exception: pass``. ``st.iframe`` arrived in
Streamlit 1.63 and refuses ``height=0`` with ``StreamlitInvalidHeightError``,
so from the first image built on 1.63 onward every one of those scripts
raised, was swallowed, and never ran: the sign-in cookie never reached a
browser, which is why every page load was a fresh sign-in (EL-149).

``components.v1.html`` with ``height=0`` is the route that was proved in a
real browser; it is the only route here, and nothing is swallowed.
"""

from __future__ import annotations

import streamlit.components.v1 as components


def run_in_browser(script: str) -> None:
    """Run ``script`` (a ``<script>`` block) in the visitor's page, invisibly.

    Raises whatever Streamlit raises: a caller that wants to shrug must do
    so visibly, in its own code, not in here.
    """

    components.html(script, height=0)
