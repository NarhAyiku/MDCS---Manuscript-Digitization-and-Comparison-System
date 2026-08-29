"""The Manuscript Workspace shell: its sidebar, its batches, its pages.

This is one of MDCS's two products. It revives handwritten manuscripts and
compares them against a published edition.

It knows nothing about the E-Book Studio. There is no control here that
opens the studio, no studio batch in any list, and no studio value in
session state. The only way out is the home chooser, which is an exit
rather than a switch — the hub-and-spoke shape that keeps two unrelated
products from growing click paths into each other.
"""

from __future__ import annotations

import streamlit as st

from mdcs import batch_admin
from mdcs.auth import render_account_controls
from mdcs.core import PRODUCT_MANUSCRIPT, ProjectDataError, ProjectStore
from mdcs.pages import compare_review, export_page, import_review, overview
from mdcs.session import clear_batch_session, leave_for_home

NAVIGATION = (
    "Overview",
    "Import & Review",
    "Compare & Review",
    "Export",
)

_RENDERERS = {
    "Overview": overview.render,
    "Import & Review": import_review.render,
    "Compare & Review": compare_review.render,
    "Export": export_page.render,
}


def _brand() -> None:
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


def render(store: ProjectStore) -> None:
    """Draw the whole manuscript product for this run."""
    _brand()

    if st.sidebar.button(
        "← MDCS home",
        key="manuscript_leave_for_home",
        width="stretch",
        help=(
            "Leave the Manuscript Workspace and go back to the MDCS home "
            "page, where the two products are listed."
        ),
    ):
        leave_for_home()
        st.rerun()
    st.sidebar.divider()

    # This product only ever sees its own batches. It keeps at least one, so
    # there is always somewhere for an upload to go.
    batches = store.batches_for_product(PRODUCT_MANUSCRIPT)
    if not batches:
        store.create_batch(
            description="Your first manuscript batch. Rename it and describe "
            "what it holds."
        )
        batches = store.batches_for_product(PRODUCT_MANUSCRIPT)

    batch_ids = [batch["id"] for batch in batches]
    batch_by_id = {batch["id"]: batch for batch in batches}
    page_counts = {
        batch_id: len(store.pages(batch_id)) for batch_id in batch_ids
    }

    pending_batch_id = st.session_state.pop(
        "manuscript_pending_batch_selection", None
    )
    if pending_batch_id in batch_ids:
        st.session_state["active_batch_selector"] = pending_batch_id
    elif st.session_state.get("active_batch_selector") not in batch_ids:
        remembered = store.active_batch_id_for_product(PRODUCT_MANUSCRIPT)
        st.session_state["active_batch_selector"] = (
            remembered if remembered in batch_ids else batch_ids[0]
        )

    st.sidebar.caption("BATCH")
    selected_batch_id = st.sidebar.selectbox(
        "Current batch",
        batch_ids,
        key="active_batch_selector",
        format_func=lambda batch_id: (
            f"{batch_by_id[batch_id]['name']} · "
            f"{page_counts[batch_id]} "
            f"{'page' if page_counts[batch_id] == 1 else 'pages'}"
        ),
        label_visibility="collapsed",
        help=(
            "Only the selected batch appears in review, comparison, and "
            "downloads."
        ),
    )
    if selected_batch_id != store.active_batch_id():
        store.select_batch_for_product(
            PRODUCT_MANUSCRIPT, selected_batch_id
        )
        clear_batch_session(PRODUCT_MANUSCRIPT)
        st.rerun()

    selected_batch = batch_by_id[selected_batch_id]
    selected_page_count = page_counts[selected_batch_id]
    st.sidebar.caption(
        batch_admin.describe(
            store,
            selected_batch,
            noun="batch",
            page_count=selected_page_count,
        )
    )

    if st.sidebar.button(
        "＋ New Batch",
        width="stretch",
        help="Start a separate empty group of pages for upload and review.",
    ):
        batch = store.create_batch(
            description=(
                "A new manuscript batch. Rename it and describe which "
                "manuscript or group of pages it contains."
            )
        )
        clear_batch_session(PRODUCT_MANUSCRIPT)
        st.session_state["manuscript_pending_batch_selection"] = batch["id"]
        st.session_state["navigation"] = "Import & Review"
        st.rerun()

    def _notice(level: str, message: str) -> None:
        st.session_state["batch_notice"] = {
            "level": level,
            "message": message,
        }

    batch_admin.render_details_editor(
        store,
        selected_batch,
        container=st.sidebar,
        noun="batch",
        page_count=selected_page_count,
        on_saved=lambda: _notice(
            "success", f"{selected_batch['name']} was updated."
        ),
    )

    is_only_batch = len(batch_ids) == 1

    def _deleted(summary: dict) -> None:
        clear_batch_session(PRODUCT_MANUSCRIPT)
        st.session_state["manuscript_pending_batch_selection"] = summary[
            "active_batch_id"
        ]
        _notice(
            "success",
            f"{summary['batch']['name']} was deleted. Its "
            f"{summary['moved_artifact_count']} saved file(s) were kept in "
            f"{summary['recovery_dir'].name} under deleted_batches/.",
        )

    batch_admin.render_delete_control(
        store,
        selected_batch,
        container=st.sidebar,
        noun="batch",
        page_count=selected_page_count,
        product=PRODUCT_MANUSCRIPT,
        disabled=is_only_batch,
        disabled_help=(
            "The workspace always keeps one batch. Create another batch first."
        ),
        on_deleted=_deleted,
        on_error=lambda message: _notice("error", message),
    )

    batch_notice = st.session_state.pop("batch_notice", None)
    if batch_notice:
        if batch_notice["level"] == "success":
            st.sidebar.success(batch_notice["message"], icon="✅")
        else:
            st.sidebar.error(batch_notice["message"], icon="⚠️")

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
        help=(
            "Switch between a light and dark workspace. Manuscript images "
            "are never changed."
        ),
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

    try:
        _RENDERERS[section](store)
    except ProjectDataError as exc:
        st.error(str(exc))
        st.info(
            "The saved project file was left unchanged. Reload this page "
            "after restarting MDCS so the running app and the current data "
            "schema match. If the message remains, keep the project folder "
            "intact so its saved layout history can be recovered."
        )
