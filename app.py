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

from mdcs import shell_ebook, shell_manuscript, trouble
from mdcs.appearance import start_session as start_appearance
from mdcs.auth import (
    auth_configured,
    current_user,
    handle_auth_return,
    require_sign_in,
)
from mdcs.config import load_project_environment
from mdcs.connection_notice import render_connection_notice
from mdcs.core import PRODUCT_EBOOK, PRODUCT_MANUSCRIPT, PRODUCTS
from mdcs.core import ProjectDataError, ProjectStore
from mdcs.session import (
    read_product_from_url,
    read_stage_from_url,
    write_product_to_url,
)
from mdcs.styles import apply_theme
from mdcs.workspace import workspace_root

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


state_defaults = {
    "navigation": "Overview",
    "app_mode": PRODUCT_MANUSCRIPT,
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
# The address bar decides, so each product has its own link, survives a
# reload, and can be bookmarked. A mode kept only in session state would be
# invisible, and an invisible mode is what lets somebody act on the wrong
# product. The public home page is where a product is chosen; the
# application no longer carries a chooser of its own.
from_url = read_product_from_url()
if from_url is not None:
    st.session_state["app_mode"] = from_url

product = st.session_state["app_mode"]
if product not in PRODUCTS:
    product = st.session_state["app_mode"] = PRODUCT_MANUSCRIPT

# The appearance — System, Light or Dark — is the visitor's one choice for
# the public pages and the application alike, carried in a cookie both can
# read (mdcs.appearance). It is settled here, before anything is drawn.
start_appearance()
apply_theme(bool(st.session_state["dark_mode"]))

# Streamlit's own "server is not responding" dialog names a framework the
# owner of a book has no reason to know, so MDCS rewords it. This installs a
# browser-side observer, because the dialog appears exactly when Python has
# stopped answering and can no longer render anything itself.
render_connection_notice()

# A browser coming back from Google, or from a password-recovery email,
# arrives at the site root carrying a one-time code, and the proxy hands that
# request to the application. The round trip is finished here, before the
# gate decides what to show.
if auth_configured():
    handle_auth_return()

# The workspace is private. With Supabase configured this
# asks for an account; MDCS_REQUIRE_AUTH=1 makes a missing configuration a
# closed door rather than an open one, which is what a hosted deployment
# needs. An unconfigured local run is unaffected.
if not require_sign_in():
    st.stop()

write_product_to_url(product)

# Each account works in a directory of its own. The gate has been passed, so
# current_user() is this visitor: None on a local run with no account
# service (the project directory, as ever), the owner named by
# MDCS_WORKSPACE_OWNER (the project directory, so the pages that were there
# before accounts were separated stay with the person they belong to), or
# anyone else (accounts/<id> under it). An account whose id cannot be used
# is refused here, calmly, rather than placed in a shared root (EL-066).
try:
    store = ProjectStore(workspace_root(PROJECT_DIR, current_user()))
except ProjectDataError as exc:
    st.error(str(exc))
    st.stop()

# Exactly one product is drawn. Neither shell can reach the other: this is
# the only branch in the app that names both.
#
# Drawn through ``trouble.draw_or_report``: an error anywhere below this
# line is written to the log under a reference and the person sees one calm
# sentence with that reference, not a traceback (EL-155).
if product == PRODUCT_EBOOK:
    trouble.draw_or_report(shell_ebook.render, store)
else:
    trouble.draw_or_report(shell_manuscript.render, store)
