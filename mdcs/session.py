"""Which product the browser is in, and keeping their state apart.

MDCS ships two products from one deployment: the Manuscript Workspace and
the E-Book Studio. They share a codebase and a sign-in; they share nothing
else. This module owns the two mechanisms that make that true:

**Routing.** The product lives in the address bar (``?app=manuscript`` /
``?app=ebook``), not in a hidden session flag. A URL is bookmarkable,
survives a reload, and is visible — an invisible mode is exactly the state
that lets somebody act on the wrong product without noticing.

**State separation.** Everything a product remembers between reruns lives
under its own key. Leaving a product drops its whole namespace in one move,
so a value cannot survive into the other product because somebody forgot to
add it to a list of things to clear.

Neither product may import the other's shell. This module is deliberately
the only place that knows both exist.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from mdcs.core import PRODUCT_EBOOK, PRODUCT_MANUSCRIPT, PRODUCTS

#: The address-bar key naming the product.
QUERY_KEY = "app"

#: Where each product's remembered values live in ``st.session_state``.
_NAMESPACE_KEY = "product_state"

PRODUCT_LABELS = {
    PRODUCT_MANUSCRIPT: "Manuscript Workspace",
    PRODUCT_EBOOK: "E-Book Studio",
}


def _namespaces() -> dict[str, dict[str, Any]]:
    store = st.session_state.get(_NAMESPACE_KEY)
    if not isinstance(store, dict):
        store = {}
        st.session_state[_NAMESPACE_KEY] = store
    return store


def product_state(product: str) -> dict[str, Any]:
    """One product's private slice of session state."""
    namespaces = _namespaces()
    slice_ = namespaces.get(product)
    if not isinstance(slice_, dict):
        slice_ = {}
        namespaces[product] = slice_
    return slice_


def clear_product_state(product: str) -> None:
    """Forget everything one product remembered.

    Called when leaving a product and when switching to another batch inside
    it. Widget values are keyed separately by Streamlit and are retired by
    bumping the upload nonces below.
    """
    _namespaces().pop(product, None)


def clear_all_product_state() -> None:
    """Forget both products. Used when returning to the home chooser."""
    st.session_state[_NAMESPACE_KEY] = {}


#: The review stages the public home page's "Manuscript shortcuts" link to,
#: as ``/?app=manuscript&go=export``: the short name in the address, and the
#: sidebar entry it opens (mdcs.shell_manuscript.NAVIGATION).
STAGE_KEY = "go"
STAGE_LINKS = {
    "import": "Import & Review",
    "compare": "Compare & Review",
    "export": "Export",
}


def read_stage_from_url() -> str | None:
    """The review stage a link asked for, taken out of the address.

    Read once and removed: left in place, every rerun would pin the sidebar
    to that stage and nobody could leave it. A value that names no stage is
    removed too and ignored.
    """
    try:
        requested = st.query_params.get(STAGE_KEY)
    except Exception:  # pragma: no cover - no browser context
        return None
    if requested is None:
        return None
    if isinstance(requested, list):
        requested = requested[0] if requested else None
    try:
        del st.query_params[STAGE_KEY]
    except Exception:  # pragma: no cover - no browser context
        pass
    return STAGE_LINKS.get(requested)


def read_product_from_url() -> str | None:
    """The product named in the address bar, if it names a real one."""
    try:
        requested = st.query_params.get(QUERY_KEY)
    except Exception:  # pragma: no cover - no browser context
        return None
    if isinstance(requested, list):
        requested = requested[0] if requested else None
    return requested if requested in PRODUCTS else None


def write_product_to_url(product: str) -> None:
    """Put the current product in the address bar so the URL is the route."""
    try:
        if st.query_params.get(QUERY_KEY) != product:
            st.query_params[QUERY_KEY] = product
    except Exception:  # pragma: no cover - no browser context
        pass


def clear_product_from_url() -> None:
    """Drop the product from the address bar when returning to the hub."""
    try:
        if QUERY_KEY in st.query_params:
            del st.query_params[QUERY_KEY]
    except Exception:  # pragma: no cover - no browser context
        pass


def clear_batch_session(product: str) -> None:
    """Drop transient controls that must never carry into another batch.

    The product's whole namespace goes, and the file-uploader widgets are
    retired by bumping their nonce: a keyed uploader otherwise keeps the
    files chosen for the previous batch.
    """
    clear_product_state(product)
    for nonce in (
        "batch_upload_nonce",
        "scattered_book_upload_nonce",
        "complete_book_upload_nonce",
    ):
        st.session_state[nonce] = int(st.session_state.get(nonce, 0)) + 1
    # These are read by page modules straight from session_state rather than
    # through a namespace; they are cleared here until those modules move
    # onto the namespace as well.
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
        "complete_book_files",
    ):
        st.session_state.pop(key, None)


def leave_for_home() -> None:
    """Return to the product chooser, forgetting both products' state.

    The chooser is the only crossing point between the two products: there
    is no control anywhere that takes a person from one straight into the
    other. Leaving is therefore always an exit, never a switch.
    """
    clear_all_product_state()
    clear_batch_session(PRODUCT_MANUSCRIPT)
    clear_batch_session(PRODUCT_EBOOK)
    clear_product_from_url()
    st.session_state["workspace_entered"] = False
    st.session_state.pop("app_mode", None)
