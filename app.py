from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

from mdcs.auth import render_account_controls, require_sign_in
from mdcs.complete_book import BOOK_BATCH_KIND
from mdcs.config import load_project_environment
from mdcs.core import ProjectDataError, ProjectStore
from mdcs.landing import render_landing, should_show_landing
from mdcs.pages import (
    compare_review,
    complete_book_page,
    export_page,
    import_review,
    overview,
)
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
# The app has two sides. The manuscript workspace revives handwritten
# manuscripts against a published edition; the E-Book Studio simply turns
# photographs of a hard-copy book into a downloadable e-book. Each side has
# its own sidebar and its own batches, and never mixes into the other.
APP_MODES = ("manuscript", "ebook")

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


def _clear_batch_session() -> None:
    """Drop transient controls that must never carry into another batch."""
    st.session_state["selected_page_id"] = None
    st.session_state["comparison_decisions"] = {}
    st.session_state["comparison_state_id"] = None
    for key in (
        "reference_text",
        "export_title",
        "import_review_notice",
        "import_review_errors",
        "page_alignment_cache",
        "comparison_docx",
        "scattered_placement_proposal",
        "scattered_notice",
    ):
        st.session_state.pop(key, None)
    st.session_state.pop("complete_book_files", None)
    # The uploader widget key is versioned; bumping the version retires the
    # old widget so chosen files never carry into another batch.
    st.session_state["batch_upload_nonce"] = (
        int(st.session_state.get("batch_upload_nonce", 0)) + 1
    )
    st.session_state["scattered_book_upload_nonce"] = (
        int(st.session_state.get("scattered_book_upload_nonce", 0)) + 1
    )
    st.session_state["complete_book_upload_nonce"] = (
        int(st.session_state.get("complete_book_upload_nonce", 0)) + 1
    )


state_defaults = {
    "navigation": "Overview",
    "app_mode": "manuscript",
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
pending_app_mode = st.session_state.pop("pending_app_mode", None)
if pending_app_mode in APP_MODES:
    # The landing's e-book entry (and any future deep link) chooses the side
    # of the app before either sidebar is built.
    st.session_state["app_mode"] = pending_app_mode

apply_theme(bool(st.session_state["dark_mode"]))

# New visitors see the three-page landing (About Us, Get Started, Preview)
# before any workspace chrome. Entering is a session choice, not an account:
# authentication and monetization will slot in here later without moving the
# workspace code below.
if should_show_landing():
    render_landing()
    st.stop()

# Past the landing, the workspace is private. With Supabase configured this
# asks for an account; MDCS_REQUIRE_AUTH=1 makes a missing configuration a
# closed door rather than an open one, which is what a hosted deployment
# needs. An unconfigured local run is unaffected.
if not require_sign_in():
    st.stop()

try:
    store = ProjectStore(PROJECT_DIR)
    batches = store.batches()
except ProjectDataError as exc:
    st.error(str(exc))
    st.stop()

# ---------------------------------------------------------------------------
# E-Book Studio: the standalone side that turns a hard-copy book into an
# e-book. It has its own sidebar (your e-books, new e-book, way back) and
# never shows the manuscript-comparison chrome.
if st.session_state["app_mode"] == "ebook":
    pending_batch_id = st.session_state.pop("pending_batch_selection", None)
    known_batch_ids = {batch["id"] for batch in batches}
    if (
        pending_batch_id in known_batch_ids
        and pending_batch_id != store.active_batch_id()
    ):
        store.select_batch(pending_batch_id)
        batches = store.batches()
    st.sidebar.markdown(
        """
        <div class="mdcs-brand">
          <span class="mdcs-brand__mark"></span>
          <span class="mdcs-brand__type">
            <strong>MDCS</strong>
            <em>E-Book Studio<br>Hard copy in · e-book out</em>
          </span>
        </div>
        """,
        unsafe_allow_html=True,
    )
    ebook_batches = [
        batch for batch in batches if batch.get("kind") == BOOK_BATCH_KIND
    ]
    st.sidebar.caption("YOUR E-BOOKS")
    active_id = store.active_batch_id()
    for batch in ebook_batches:
        count = len(store.pages(batch["id"]))
        page_word = "page" if count == 1 else "pages"
        icon = "📖" if batch["id"] == active_id else "📕"
        if st.sidebar.button(
            f"{icon} {batch['name']} · {count} {page_word}",
            key=f"ebook_open_{batch['id']}",
            width="stretch",
        ):
            store.select_batch(batch["id"])
            _clear_batch_session()
            st.rerun()
    if st.sidebar.button(
        "＋ New e-book",
        key="ebook_new_batch",
        type="primary",
        width="stretch",
        help=(
            "Start a new e-book: upload the photographs of another "
            "hard-copy book and download it as Word or PDF."
        ),
    ):
        number = len(ebook_batches) + 1
        name = "E-Book" if number == 1 else f"E-Book {number}"
        store.create_batch(name, kind=BOOK_BATCH_KIND)
        _clear_batch_session()
        st.rerun()
    st.sidebar.divider()
    if st.sidebar.button(
        "← Manuscript workspace",
        key="ebook_back_to_manuscripts",
        width="stretch",
        help="Return to the manuscript digitization and comparison side.",
    ):
        st.session_state["app_mode"] = "manuscript"
        st.rerun()
    st.sidebar.toggle(
        "Dark mode",
        key="dark_mode",
        help=(
            "Switch between a light and dark studio. Book photographs are "
            "never changed."
        ),
    )
    st.sidebar.divider()
    book_word = "e-book" if len(ebook_batches) == 1 else "e-books"
    st.sidebar.caption(f"{len(ebook_batches)} {book_word} in the studio")
    st.sidebar.caption("Saved locally on this computer")
    render_account_controls()
    try:
        complete_book_page.render(store)
    except ProjectDataError as exc:
        st.error(str(exc))
    st.stop()

# ---------------------------------------------------------------------------
# Manuscript workspace: the core compare-manuscripts side of the app.
st.sidebar.markdown(
    """
    <div class="mdcs-brand">
      <span class="mdcs-brand__mark"></span>
      <span class="mdcs-brand__type">
        <strong>MDCS</strong>
        <em>Manuscript Digitization<br>&amp; Comparison System</em>
      </span>
    </div>
    """,
    unsafe_allow_html=True,
)

# E-book batches belong to the studio side: they never appear in the
# manuscript batch selector, and the workspace always keeps at least one
# manuscript batch of its own.
manuscript_batches = [
    batch for batch in batches if batch.get("kind") != BOOK_BATCH_KIND
]
if not manuscript_batches:
    manuscript_batches = [store.create_batch()]
    batches = store.batches()

batch_ids = [batch["id"] for batch in manuscript_batches]
batch_by_id = {batch["id"]: batch for batch in manuscript_batches}
batch_page_counts = {
    batch_id: len(store.pages(batch_id))
    for batch_id in batch_ids
}
pending_batch_id = st.session_state.pop("pending_batch_selection", None)
if pending_batch_id in batch_ids:
    st.session_state["active_batch_selector"] = pending_batch_id
elif st.session_state.get("active_batch_selector") not in batch_ids:
    # Coming back from the E-Book Studio can leave an e-book batch active;
    # the manuscript side then falls back to its own first batch.
    active_id = store.active_batch_id()
    st.session_state["active_batch_selector"] = (
        active_id if active_id in batch_ids else batch_ids[0]
    )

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

selected_batch = batch_by_id[selected_batch_id]
selected_page_count = batch_page_counts[selected_batch_id]
is_only_batch = len(batch_ids) == 1
with st.sidebar.popover(
    "Delete Batch",
    width="stretch",
    disabled=is_only_batch,
    key="delete_batch_trigger",
    help=(
        "A project always keeps one batch. Create another batch first."
        if is_only_batch
        else f"Delete {selected_batch['name']} and its pages from the workspace."
    ),
):
    st.markdown(
        '<p class="mdcs-danger-note">Delete this batch</p>',
        unsafe_allow_html=True,
    )
    st.markdown(f"**{selected_batch['name']}**")
    page_word = "page" if selected_page_count == 1 else "pages"
    st.caption(
        f"{selected_page_count} {page_word} will leave review, comparison, "
        "and downloads together with this batch's reference text, "
        "comparison decisions, and reviewed manuscript."
    )
    st.caption(
        "The photographs, readings, corrections, history, and any ground-truth "
        "transcriptions are moved into a dated folder inside "
        "`deleted_batches/` in the project folder, so a mistake can still be "
        "recovered from disk. The app will not show them again."
    )
    delete_confirmed = st.checkbox(
        f"I want to delete {selected_batch['name']}",
        value=False,
        key=f"confirm_delete_batch_{selected_batch_id}",
    )
    delete_requested = st.button(
        "Delete this batch",
        type="primary",
        disabled=not delete_confirmed,
        key="delete_batch_confirm",
    )
    # The confirmation is re-checked here so a disabled control alone never
    # decides whether saved manuscript work leaves the workspace.
    if delete_requested and delete_confirmed:
        try:
            summary = store.delete_batch(selected_batch_id)
        except (ProjectDataError, KeyError) as exc:
            st.session_state["batch_notice"] = {
                "level": "error",
                "message": str(exc),
            }
        else:
            _clear_batch_session()
            st.session_state["pending_batch_selection"] = summary[
                "active_batch_id"
            ]
            st.session_state["batch_notice"] = {
                "level": "success",
                "message": (
                    f"{summary['batch']['name']} was deleted. Its "
                    f"{summary['moved_artifact_count']} saved file(s) were "
                    f"kept in {summary['recovery_dir'].name} under "
                    "deleted_batches/."
                ),
            }
        st.rerun()

batch_notice = st.session_state.pop("batch_notice", None)
if batch_notice:
    if batch_notice["level"] == "success":
        st.sidebar.success(batch_notice["message"], icon="✅")
    else:
        st.sidebar.error(batch_notice["message"], icon="⚠️")

st.sidebar.caption("E-BOOK STUDIO")
if st.sidebar.button(
    "📖 Hard copy book → e-book",
    key="open_ebook_studio",
    width="stretch",
    help=(
        "Open the E-Book Studio: upload photographs of a hard-copy book "
        "and download it as a finished e-book — Word or PDF. A separate "
        "side of the app; your manuscripts stay untouched here."
    ),
):
    st.session_state["app_mode"] = "ebook"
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
render_account_controls()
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
