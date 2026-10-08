"""The E-Book Studio shell: its sidebar, its e-books, its one page.

This is the other MDCS product. It takes photographs of a hard-copy book and
returns a finished e-book. It is not manuscript revival and shares none of
that work.

It knows nothing about the Manuscript Workspace. No manuscript batch appears
in any list here, no comparison or review chrome is drawn, and no control
opens the other product. The only way out is the home chooser.
"""

from __future__ import annotations

import streamlit as st

from mdcs import batch_admin
from mdcs.auth import render_account_controls
from mdcs.background_reading import background_read_status
from mdcs.complete_book import (
    BOOK_BATCH_KIND,
    new_book_description,
    new_book_name,
)
from mdcs.core import PRODUCT_EBOOK, ProjectDataError, ProjectStore
from mdcs.pages import cloud_pipeline, complete_book_page
from mdcs import appearance
from mdcs.home_link import home_link
from mdcs.session import clear_batch_session


def _brand() -> None:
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


#: The two ways this product can take a book in. They are not two
#: products: the same e-books come out of either. One does the work on this
#: server, the other sends the files straight to storage and reads the pages
#: on separate workers.
_VIEW_STUDIO = "studio"
_VIEW_CLOUD = "cloud"
_VIEW_LABELS = {
    _VIEW_STUDIO: "On this server",
    _VIEW_CLOUD: "In the cloud",
}


#: The order the two choices are offered in. The cloud comes second so the
#: familiar studio stays where people who know it expect to find it, but it
#: is what a configured deployment starts on — see ``_select_view``.
_VIEW_ORDER = (_VIEW_STUDIO, _VIEW_CLOUD)


def _select_view() -> str:
    """Ask which way of working the person wants, when there is a choice.

    Where the cloud pipeline is not configured there is no choice and no
    control: the studio is drawn exactly as it always was, and a deployment
    that never sets a bucket sees nothing new anywhere.

    Where it *is* configured, the cloud is the opening position. A deployment
    only has a bucket, a database and workers because someone went to the
    trouble of giving it them, and the studio's one-container reading is the
    thing they were bought to replace. Defaulting to the studio meant a long
    book could be halfway through the slow path before anyone noticed the
    radio, and nothing about that view announces which one it is. Streamlit
    honours ``ebook_view`` in session state ahead of ``index``, so this
    chooses the starting point only and never overrides a person's own pick.
    """
    from mdcs.cloud import cloud_pipeline_configured

    if not cloud_pipeline_configured():
        return _VIEW_STUDIO
    return st.sidebar.radio(
        "Where should this book be read?",
        _VIEW_ORDER,
        index=_VIEW_ORDER.index(_VIEW_CLOUD),
        format_func=lambda key: _VIEW_LABELS[key],
        key="ebook_view",
        help=(
            "In the cloud the files go straight to storage and the pages are "
            "read many at once, and you can close the tab while it happens. "
            "On this server they are uploaded through the app instead and "
            "read a few at a time."
        ),
    )


def _render_studio_sidebar(store: ProjectStore) -> list[dict]:
    """Draw the studio's own book list and controls, and return the books.

    Only the studio view has books in the project store. The cloud view's
    books live in the pipeline database and are listed on its own page,
    so drawing this list there would offer a person two lists of
    different books under one heading.
    """
    # Only this product's batches, ever.
    books = store.batches_for_product(PRODUCT_EBOOK)
    book_ids = {batch["id"] for batch in books}

    pending_batch_id = st.session_state.pop(
        "ebook_pending_batch_selection", None
    )
    if pending_batch_id in book_ids and pending_batch_id != store.active_batch_id():
        store.select_batch_for_product(PRODUCT_EBOOK, pending_batch_id)
        books = store.batches_for_product(PRODUCT_EBOOK)
        book_ids = {batch["id"] for batch in books}
    elif store.active_batch_id() not in book_ids:
        # Arriving fresh, or after the open book was deleted: reopen the book
        # this product last had open rather than whatever batch happens to be
        # active for the other product.
        remembered = store.active_batch_id_for_product(PRODUCT_EBOOK)
        if remembered in book_ids:
            store.select_batch_for_product(PRODUCT_EBOOK, remembered)

    st.sidebar.caption("YOUR E-BOOKS")
    active_id = store.active_batch_id()
    page_counts = {batch["id"]: len(store.pages(batch["id"])) for batch in books}
    if not books:
        st.sidebar.caption(
            "No e-books yet. Start one below and add the photographs."
        )
    for batch in books:
        count = page_counts[batch["id"]]
        page_word = "page" if count == 1 else "pages"
        icon = "📖" if batch["id"] == active_id else "📕"
        description = batch_admin.describe(
            store, batch, noun="e-book", page_count=count
        )
        if st.sidebar.button(
            f"{icon} {batch['name']} · {count} {page_word}",
            key=f"ebook_open_{batch['id']}",
            width="stretch",
            help=description,
        ):
            store.select_batch_for_product(PRODUCT_EBOOK, batch["id"])
            clear_batch_session(PRODUCT_EBOOK)
            st.rerun()
        st.sidebar.caption(description)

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
        store.create_batch(
            new_book_name(len(books)),
            kind=BOOK_BATCH_KIND,
            description=new_book_description(),
        )
        clear_batch_session(PRODUCT_EBOOK)
        st.rerun()

    def _notice(level: str, message: str) -> None:
        st.session_state["ebook_notice"] = {"level": level, "message": message}

    open_book = next(
        (batch for batch in books if batch["id"] == active_id), None
    )
    if open_book is not None:
        open_count = page_counts[open_book["id"]]
        reader_status = background_read_status(store.root, channel="ebook")
        book_is_being_read = bool(
            reader_status
            and reader_status.get("running")
            and reader_status.get("batch_id") == open_book["id"]
        )
        batch_admin.render_details_editor(
            store,
            open_book,
            container=st.sidebar,
            noun="e-book",
            page_count=open_count,
            on_saved=lambda: _notice(
                "success", f"{open_book['name']} was updated."
            ),
        )

        def _deleted(summary: dict) -> None:
            clear_batch_session(PRODUCT_EBOOK)
            _notice(
                "success",
                f"{summary['batch']['name']} was deleted. Its "
                f"{summary['moved_artifact_count']} saved file(s) were kept "
                f"in {summary['recovery_dir'].name} under deleted_batches/.",
            )

        batch_admin.render_delete_control(
            store,
            open_book,
            container=st.sidebar,
            noun="e-book",
            page_count=open_count,
            product=PRODUCT_EBOOK,
            disabled=book_is_being_read,
            disabled_help=(
                "Stop this e-book's background reading before deleting it."
            ),
            on_deleted=_deleted,
            on_error=lambda message: _notice("error", message),
        )

    notice = st.session_state.pop("ebook_notice", None)
    if notice:
        if notice["level"] == "success":
            st.sidebar.success(notice["message"], icon="✅")
        else:
            st.sidebar.error(notice["message"], icon="⚠️")

    return books


def render(store: ProjectStore) -> None:
    """Draw the whole E-Book Studio for this run."""
    _brand()

    st.sidebar.html(
        home_link(
            "← MDCS home",
            title="Leave the E-Book Studio for the MDCS home page, where the "
            "two products are listed.",
        )
    )
    st.sidebar.divider()

    view = _select_view()

    # The studio's book list belongs to the studio's own storage. The cloud
    # view lists its own books on its own page, and showing both at once
    # would be two lists of different books under one heading.
    #
    # No rule of its own above this: the cloud view draws no list, so a
    # divider here and the divider below it fenced off an empty band of
    # sidebar — two lines with nothing between them, which reads as
    # something that failed to load rather than as nothing to show.
    books = _render_studio_sidebar(store) if view == _VIEW_STUDIO else []

    st.sidebar.divider()
    appearance.render_control(what="studio")
    st.sidebar.divider()
    if view == _VIEW_STUDIO:
        book_word = "e-book" if len(books) == 1 else "e-books"
        st.sidebar.caption(f"{len(books)} {book_word} in the studio")
    render_account_controls()

    if view == _VIEW_CLOUD:
        cloud_pipeline.render(store)
        return

    try:
        complete_book_page.render(store)
    except ProjectDataError as exc:
        st.error(str(exc))
