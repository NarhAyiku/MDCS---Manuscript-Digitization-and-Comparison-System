"""MDCS entry point: sign in, choose a product, hand over to its shell.

MDCS ships two separate products from one deployment:

- the **Manuscript Workspace**, which revives handwritten manuscripts and
  compares them with a published edition; and
- the **E-Book Studio**, which turns photographs of a hard-copy book into a
  downloadable e-book.

They are not two halves of one workflow. They share a sign-in, a theme, and
a storage layer, and nothing else: separate sidebars, separate batches,
separate session state, separate URLs. Neither product contains a control
that opens the other. Moving between them is an exit to this file's home
chooser and a fresh entry — the hub-and-spoke shape — so there is no click
path that carries a person, or a leftover value, from one into the other.

This file is the only place that knows both products exist. It resolves
which one the browser is asking for, then draws exactly that one.
"""

from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

from mdcs import shell_ebook, shell_manuscript
from mdcs.auth import auth_configured, handle_auth_return, require_sign_in
from mdcs.config import load_project_environment
from mdcs.connection_notice import render_connection_notice
from mdcs.core import PRODUCT_EBOOK, PRODUCT_MANUSCRIPT, PRODUCTS
from mdcs.core import ProjectDataError, ProjectStore
from mdcs.landing import render_landing, should_show_landing
from mdcs.session import (
    read_product_from_url,
    read_stage_from_url,
    write_product_to_url,
)
from mdcs.styles import apply_theme

APP_ROOT = Path(__file__).resolve().parent
load_project_environment(APP_ROOT / ".env")
PROJECT_DIR = Path(os.environ.get("MDCS_PROJECT_DIR", "manuscript_project"))

# The seal logo doubles as the browser-tab icon once its asset exists; a
# partial checkout still gets the scroll emoji rather than a broken icon.
_TAB_ICON = APP_ROOT / "assets" / "branding" / "mdcs_logo_128.png"
st.set_page_config(
    page_title="MDCS · Manuscript Digitization",
    page_icon=str(_TAB_ICON) if _TAB_ICON.exists() else "📜",
    layout="wide",
    initial_sidebar_state="expanded",
)


def _browser_prefers_dark() -> bool:
    try:
        return st.context.theme.type == "dark"
    except Exception:
        return False


state_defaults = {
    "navigation": "Overview",
    "app_mode": PRODUCT_MANUSCRIPT,
    "dark_mode": _browser_prefers_dark(),
    "selected_page_id": None,
    "comparison_decisions": {},
    "comparison_state_id": None,
}
for key, value in state_defaults.items():
    if key not in st.session_state:
        st.session_state[key] = value

# The public home page's "Manuscript shortcuts" name a stage in the address
# (/?app=manuscript&go=export). It is taken up here, before the gate, so the
# first run after sign-in opens that stage; the address is cleaned as it is
# read, or every rerun would re-apply it.
requested_stage = read_stage_from_url()
if requested_stage is not None:
    st.session_state["pending_navigation"] = requested_stage

pending_navigation = st.session_state.pop("pending_navigation", None)
if pending_navigation in shell_manuscript.NAVIGATION:
    # Page actions run after the sidebar radio has already been instantiated.
    # They schedule navigation for the next run so the keyed widget is updated
    # only before it is created.
    st.session_state["navigation"] = pending_navigation

# --- Which product is this? -------------------------------------------------
# The landing's two doors set pending_app_mode. Otherwise the address bar
# decides, so each product has its own link, survives a reload, and can be
# bookmarked. A mode kept only in session state would be invisible, and an
# invisible mode is what lets somebody act on the wrong product.
pending_app_mode = st.session_state.pop("pending_app_mode", None)
if pending_app_mode in PRODUCTS:
    st.session_state["app_mode"] = pending_app_mode
else:
    from_url = read_product_from_url()
    if from_url is not None:
        st.session_state["app_mode"] = from_url
        # A link straight to a product is a deliberate entry, so it skips the
        # chooser rather than bouncing through it.
        st.session_state["workspace_entered"] = True

product = st.session_state["app_mode"]
if product not in PRODUCTS:
    product = st.session_state["app_mode"] = PRODUCT_MANUSCRIPT

apply_theme(bool(st.session_state["dark_mode"]))

# Streamlit's own "server is not responding" dialog names a framework the
# owner of a book has no reason to know, so MDCS rewords it. This installs a
# browser-side observer, because the dialog appears exactly when Python has
# stopped answering and can no longer render anything itself.
render_connection_notice()

# A browser coming back from Google, or from a password-recovery email,
# arrives at the site root carrying a one-time code. That round trip has to be
# finished before the landing check, or somebody who has just approved Google
# is dropped onto a marketing page as though nothing happened.
returning_from_auth = auth_configured() and handle_auth_return()

# New visitors see the three-panel landing (Choose a path, See the process,
# Try the review) before any workspace chrome. It is also the home chooser
# both products exit to, and the only place the two are named together.
if should_show_landing() and not returning_from_auth:
    render_landing()
    st.stop()

# Past the landing, the workspace is private. With Supabase configured this
# asks for an account; MDCS_REQUIRE_AUTH=1 makes a missing configuration a
# closed door rather than an open one, which is what a hosted deployment
# needs. An unconfigured local run is unaffected.
if not require_sign_in():
    st.stop()

write_product_to_url(product)

try:
    store = ProjectStore(PROJECT_DIR)
except ProjectDataError as exc:
    st.error(str(exc))
    st.stop()

# Exactly one product is drawn. Neither shell can reach the other: this is
# the only branch in the app that names both.
if product == PRODUCT_EBOOK:
    shell_ebook.render(store)
else:
    shell_manuscript.render(store)
