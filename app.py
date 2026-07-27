from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

from mdcs.config import load_project_environment
from mdcs.core import ProjectDataError, ProjectStore
from mdcs.pages import compare_review, export_page, import_review, overview
from mdcs.styles import apply_theme


APP_ROOT = Path(__file__).resolve().parent
load_project_environment(APP_ROOT / ".env")
PROJECT_DIR = Path(os.environ.get("MDCS_PROJECT_DIR", "manuscript_project"))
NAVIGATION = (
    "Overview",
    "Import & Review",
    "Compare & Review",
    "Export",
)

st.set_page_config(
    page_title="MDCS · Manuscript Digitization",
    page_icon="📜",
    layout="wide",
    initial_sidebar_state="expanded",
)


def _browser_prefers_dark() -> bool:
    try:
        return st.context.theme.type == "dark"
    except Exception:
        return False


def _clear_batch_session() -> None:
    """Drop transient controls that must never carry into another batch."""
    st.session_state["selected_page_id"] = None
    st.session_state["comparison_decisions"] = {}
    st.session_state["comparison_state_id"] = None
    for key in (
        "reference_text",
        "export_title",
        "batch_page_uploads",
        "import_review_notice",
    ):
        st.session_state.pop(key, None)


state_defaults = {
    "navigation": "Overview",
    "dark_mode": _browser_prefers_dark(),
    "selected_page_id": None,
    "comparison_decisions": {},
    "comparison_state_id": None,
}
for key, value in state_defaults.items():
    if key not in st.session_state:
        st.session_state[key] = value

pending_navigation = st.session_state.pop("pending_navigation", None)
if pending_navigation in NAVIGATION:
    # Page actions run after the sidebar radio has already been instantiated.
    # They schedule navigation for the next run so the keyed widget is updated
    # only before it is created.
    st.session_state["navigation"] = pending_navigation

apply_theme(bool(st.session_state["dark_mode"]))

try:
    store = ProjectStore(PROJECT_DIR)
    batches = store.batches()
except ProjectDataError as exc:
    st.error(str(exc))
    st.stop()

st.sidebar.markdown(
    """
    <div class="mdcs-logo">
      <strong>MDCS</strong>
      <span>Manuscript Digitization<br>and Comparison System</span>
    </div>
    """,
    unsafe_allow_html=True,
)

batch_ids = [batch["id"] for batch in batches]
batch_by_id = {batch["id"]: batch for batch in batches}
batch_page_counts = {
    batch_id: len(store.pages(batch_id))
    for batch_id in batch_ids
}
pending_batch_id = st.session_state.pop("pending_batch_selection", None)
if pending_batch_id in batch_ids:
    st.session_state["active_batch_selector"] = pending_batch_id
elif st.session_state.get("active_batch_selector") not in batch_ids:
    st.session_state["active_batch_selector"] = store.active_batch_id()

st.sidebar.caption("BATCH")
selected_batch_id = st.sidebar.selectbox(
    "Current batch",
    batch_ids,
    key="active_batch_selector",
    format_func=lambda batch_id: (
        f"{batch_by_id[batch_id]['name']} · "
        f"{batch_page_counts[batch_id]} "
        f"{'page' if batch_page_counts[batch_id] == 1 else 'pages'}"
    ),
    label_visibility="collapsed",
    help="Only the selected batch appears in review, comparison, and downloads.",
)
if selected_batch_id != store.active_batch_id():
    store.select_batch(selected_batch_id)
    _clear_batch_session()
    st.rerun()

if st.sidebar.button(
    "＋ New Batch",
    width="stretch",
    help="Start a separate empty group of pages for upload and review.",
):
    batch = store.create_batch()
    _clear_batch_session()
    st.session_state["pending_batch_selection"] = batch["id"]
    st.session_state["navigation"] = "Import & Review"
    st.rerun()

st.sidebar.caption("WORKSPACE")
section = st.sidebar.radio(
    "Main navigation",
    NAVIGATION,
    key="navigation",
    label_visibility="collapsed",
)
st.sidebar.divider()
st.sidebar.toggle(
    "Dark mode",
    key="dark_mode",
    help="Switch between a light and dark workspace. Manuscript images are never changed.",
)
st.sidebar.caption(
    f"{'Dark' if st.session_state['dark_mode'] else 'Light'} appearance"
)
st.sidebar.divider()
pages = store.pages()
reviewed_count = sum(bool(page.get("source_checked")) for page in pages)
page_word = "page" if len(pages) == 1 else "pages"
reviewed_word = "page" if reviewed_count == 1 else "pages"
st.sidebar.caption(f"{len(pages)} {page_word} imported")
st.sidebar.caption(f"{reviewed_count} {reviewed_word} source-checked")
st.sidebar.caption("Saved locally on this computer")

renderers = {
    "Overview": overview.render,
    "Import & Review": import_review.render,
    "Compare & Review": compare_review.render,
    "Export": export_page.render,
}
try:
    renderers[section](store)
except ProjectDataError as exc:
    st.error(str(exc))
    st.info(
        "The saved project file was left unchanged. Reload this page after "
        "restarting MDCS so the running app and the current data schema match. "
        "If the message remains, keep the project folder intact so its saved "
        "layout history can be recovered."
    )
