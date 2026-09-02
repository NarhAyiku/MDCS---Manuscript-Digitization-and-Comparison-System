"""The cloud pipeline page: send a book, then watch it being read.

This is the whole of the offloaded path in one screen, in the order a person
actually experiences it.

1. **Name the book.** One field and a language. Pressing the button writes
   the parent record and mints the upload destinations; nothing has been
   sent yet.
2. **Send the files.** They go from this browser straight to storage. The
   Streamlit process never holds them, which is the difference between this
   page and the studio's own uploader.
3. **Watch.** The panel below polls the database. It also nudges the book to
   its next stage while somebody is looking at it, so a deployment with no
   scheduler still finishes a book that was left alone.

The page draws nothing at all when the pipeline is not configured, beyond a
short note naming the missing variable. A deployment that has not adopted
this loses nothing by having the file present.
"""

from __future__ import annotations

import streamlit as st

from mdcs.auth import auth_configured, current_user
from mdcs.cloud import (
    cloud_pipeline_status,
    db,
    ingest,
    progress_view,
    store_adapter,
    uploader,
)
from mdcs.vlm import PAGE_LANGUAGE_LABELS, PAGE_LANGUAGES, vlm_diagnostics

#: Where the open book's id lives between reruns. Kept in session state
#: rather than in the address bar because a book id is not a thing a person
#: should be handed to paste around: it is the only thing needed to read a
#: book's pages, and this page is behind the sign-in gate for that reason.
_OPEN_BOOK = "cloud_open_book_id"
_UPLOAD_PAYLOAD = "cloud_upload_payload"
#: Set while this browser is adding files to a book that already has pages.
#: Formatted with the book id, because two books open in two tabs must not
#: share the answer.
_ADDING_TO = "cloud_adding_to_{}"
_PREPARED_BOOK = "cloud_prepared_book_files"
_BOOK_EXPORT_EDITION = "typeset-v2-no-photographs"


#: What to filter the book list by when this deployment has accounts but
#: this visitor has no usable identity. ``db.list_books`` takes ``None`` to
#: mean "every book, whoever owns it" — which is right for a laptop with no
#: sign-in and exactly wrong here, where it would show one person's
#: manuscripts to another. A value no book can carry shows nothing instead,
#: which is the safe direction to fail in.
_NOBODY = "00000000-0000-0000-0000-000000000000"


def _owner_id() -> str | None:
    """The signed-in account's id, or a filter that matches no book.

    ``None`` is returned only where there are no accounts at all. On a
    deployment with sign-in configured, an absent or malformed identity is
    a fault, and a fault must not widen what somebody can see.
    """
    user = current_user()
    identifier = (user or {}).get("id")
    if identifier:
        return str(identifier)
    return _NOBODY if auth_configured() else None


def _render_setup_notice(status: dict[str, bool | str]) -> None:
    st.info(
        f"{status['message']} Until then, books are added and read on this "
        "server in the usual way.",
        icon="☁️",
    )
    with st.expander("What the cloud pipeline changes"):
        st.markdown(
            "- Photographs and PDFs go from the browser **straight to "
            "storage**, so a large book no longer has to fit through this "
            "server's memory.\n"
            "- Pages are read **many at once** on separate workers rather "
            "than a few at a time here.\n"
            "- Progress is a live view **anyone signed in can open**, from "
            "any device, while the reading continues without them."
        )


def _render_new_book(diagnostics: dict) -> None:
    st.markdown("### 1 · Start a book")
    with st.form("cloud_new_book", clear_on_submit=False):
        title = st.text_input(
            "What is this book called?",
            placeholder="The title on the cover",
        )
        language = st.selectbox(
            "What language are the pages in?",
            list(PAGE_LANGUAGES),
            format_func=lambda key: PAGE_LANGUAGE_LABELS[key],
            help=(
                "Naming the language keeps its own alphabet intact. Left "
                "to detect, a Ghanaian page can be flattened into English "
                "spellings."
            ),
        )
        submitted = st.form_submit_button(
            "Create it and get an upload link",
            type="primary",
            width="stretch",
        )
    if not submitted:
        return
    try:
        session = ingest.open_upload(
            title=title.strip() or "Untitled book",
            owner_id=_owner_id(),
            language=language,
        )
    except Exception as exc:
        st.error(f"The book could not be started: {exc}")
        return
    st.session_state[_OPEN_BOOK] = session.book_id
    st.session_state[_UPLOAD_PAYLOAD] = session.as_payload()
    if not diagnostics["ready"]:
        st.warning(
            f"{diagnostics['message']} The files can be sent now and read "
            "once the AI reader is set up."
        )
    st.rerun()


def _render_upload_step(book: dict, *, continuing: bool = False) -> None:
    payload = st.session_state.get(_UPLOAD_PAYLOAD)
    if not payload or payload.get("book_id") != str(book["id"]):
        # The destinations were minted for a different book, or this browser
        # has been restarted since. Fresh ones cost nothing: signing is local
        # arithmetic, and the previous set stays valid until it expires.
        try:
            payload = ingest.open_upload_destinations(
                str(book["id"]),
                str(book.get("upload_batch") or ""),
                continuing=continuing,
            )
        except Exception as exc:
            st.error(f"Upload links could not be made: {exc}")
            return
        st.session_state[_UPLOAD_PAYLOAD] = payload
    if continuing:
        st.markdown("### Add more pages to this book")
        uploader.render_uploader(
            payload,
            headline="Add the pages that are still missing",
            subline=(
                "They are added after the pages this book already has, in "
                "the order their file names run. Nothing already read is "
                "read again."
            ),
        )
        st.caption(
            f"These files go in from page {int(payload.get('first_slot', 0)) + 1:,} "
            "onwards. Reading picks them up on its own once they have all "
            "arrived."
        )
        return
    st.markdown("### 2 · Send the files")
    uploader.render_uploader(payload)
    st.caption(
        "Leave this panel on screen until it says every file is stored — "
        "the files are sent from this tab, so closing it stops the ones "
        "that have not gone yet. Once they are all stored, the reading "
        "carries on without you and you can close the tab."
    )


def _absorb_late_arrivals(book: dict) -> None:
    """Plan any stored-but-unplanned sources before more files are added.

    Quiet on purpose: it does nothing at all for a healthy book, and for an
    unhealthy one it does the same thing the notice above offers by hand.
    A failure here is not worth stopping the upload the person came to
    start — the sweep in ``advance_book`` will reach the same objects.
    """
    try:
        if not ingest.unplanned_sources(str(book["id"])):
            return
        db.set_book_status(str(book["id"]), "inspecting")
        ingest.start_inspection(str(book["id"]))
    except Exception as exc:
        st.warning(
            f"The files already in storage could not be added first: {exc} "
            "They will be picked up once this upload finishes."
        )


def _render_missing_pages_notice(book: dict) -> bool:
    """Say so when the bucket holds files this book has no pages for.

    A book whose count is wrong looks exactly like a book whose count is
    right — 45 pages, all read, nothing failed. The only way to know is to
    compare what was stored against what was planned, so the page does that
    comparison rather than leaving it to be discovered in the finished
    Word file.
    """
    try:
        late = ingest.unplanned_sources(str(book["id"]))
    except Exception:
        return False
    if not late:
        return False
    st.warning(
        f"{len(late):,} file(s) you sent are in storage but are not in this "
        "book yet. They arrived after its pages had been counted. Adding "
        "them keeps every page already read exactly as it is.",
        icon="📄",
    )
    if st.button(
        f"Add those {len(late):,} page(s) to the book",
        key=f"cloud_reinspect_{book['id']}",
        type="primary",
    ):
        try:
            db.set_book_status(str(book["id"]), "inspecting")
            ingest.start_inspection(str(book["id"]))
        except Exception as exc:
            st.error(f"They could not be added: {exc}")
        else:
            st.session_state.pop(_PREPARED_BOOK, None)
            st.rerun()
    return True


def _render_download(book: dict) -> None:
    """Offer the finished e-book, built from the rows the workers wrote.

    Nothing is assembled until the button is pressed. Building the Word file
    reads every page's structured reading out of the database, and a book of
    several hundred pages is not work to do on every poll of a page somebody
    is only watching.
    """
    try:
        progress = db.book_progress(str(book["id"]))
    except Exception as exc:
        st.error(f"The book library did not answer: {exc}")
        return
    if not progress.done:
        return

    st.markdown("### Your book-ready edition")
    st.caption(
        "MDCS sets this as a bound book: trade-book pages, readable serif "
        "type, binding margins, chapter openings, running heads, folios, "
        "contents, and footnotes. Covers and publication pages keep their "
        "proper place. Word is editable; PDF is ready to read, share, or "
        "print."
    )
    if progress.failed:
        st.caption(
            f"{progress.failed:,} page(s) could not be read. They stay in "
            "the book as marked gaps rather than being left out of it, so "
            "the page numbering still matches the original."
        )
    if progress.review_blocks:
        page_word = "page" if progress.review_pages == 1 else "pages"
        section_word = (
            "text section" if progress.review_blocks == 1 else "text sections"
        )
        st.warning(
            f"The reader marked {progress.review_blocks:,} {section_word} "
            "for review "
            f"across {progress.review_pages:,} {page_word}. The book layout "
            "is ready, but uncertain words remain visibly marked so none are "
            "invented. Check those sections against the photographs before "
            "calling the text publication-final."
        )
    st.caption(
        "The finished files contain clean typeset pages only. Source "
        "photographs remain available here for checking and are not placed "
        "inside the Word or PDF edition."
    )
    if st.button(
        "Prepare the book-ready files",
        key=f"cloud_build_docx_{book['id']}",
        type="primary",
        width="stretch",
        help=(
            "Assembles the whole book once and produces both Word and PDF."
        ),
    ):
        with st.spinner("Binding the soft copy…"):
            try:
                files = store_adapter.cloud_book_exports(str(book["id"]))
            except Exception as exc:
                st.error(f"The e-book could not be built: {exc}")
                return
        st.session_state[_PREPARED_BOOK] = {
            "book_id": str(book["id"]),
            "edition": _BOOK_EXPORT_EDITION,
            "title": files.title,
            "docx": files.docx,
            "pdf": files.pdf,
            "docx_error": files.docx_error,
            "pdf_error": files.pdf_error,
        }

    prepared = st.session_state.get(_PREPARED_BOOK)
    if (
        not prepared
        or prepared.get("book_id") != str(book["id"])
        or prepared.get("edition") != _BOOK_EXPORT_EDITION
    ):
        return

    from mdcs.complete_book_export import book_filename

    # One edition failing must not take the other down with it. They are
    # built by different machinery — Word names a font and PDF has to embed
    # one — so a server missing a Unicode font can produce a perfect Word
    # book and no PDF, and used to hand over neither (EL-098).
    word_column, pdf_column = st.columns(2)
    with word_column:
        if prepared.get("docx"):
            st.download_button(
                "Download as Word (.docx)",
                data=prepared["docx"],
                file_name=book_filename(str(prepared["title"]), "docx"),
                mime=(
                    "application/vnd.openxmlformats-officedocument"
                    ".wordprocessingml.document"
                ),
                key=f"cloud_download_docx_{book['id']}",
                width="stretch",
            )
        else:
            st.error(
                "The Word edition could not be built: "
                f"{prepared.get('docx_error') or 'no reason was recorded.'}"
            )
    with pdf_column:
        if prepared.get("pdf"):
            st.download_button(
                "Download as PDF",
                data=prepared["pdf"],
                file_name=book_filename(str(prepared["title"]), "pdf"),
                mime="application/pdf",
                key=f"cloud_download_pdf_{book['id']}",
                width="stretch",
            )
        else:
            st.error(
                "The PDF edition could not be built: "
                f"{prepared.get('pdf_error') or 'no reason was recorded.'}"
            )


def render(store=None) -> None:
    """Draw the cloud pipeline page.

    ``store`` is accepted and ignored. This product's work does not live in
    the project store, and taking the argument keeps the page callable from
    the same shells as every other page rather than making it a special case.
    """
    st.title("Cloud reading")
    st.markdown(
        '<p class="mdcs-subtitle">Send a whole book straight to storage '
        "and have its pages read many at a time. Watch the count climb, and "
        "read each page as it arrives.</p>",
        unsafe_allow_html=True,
    )

    status = cloud_pipeline_status()
    if not status["ready"]:
        _render_setup_notice(status)
        return

    diagnostics = vlm_diagnostics(high_accuracy=True)
    open_book_id = st.session_state.get(_OPEN_BOOK)
    try:
        book = db.get_book(str(open_book_id)) if open_book_id else None
    except Exception as exc:
        st.error(f"The book library did not answer: {exc}")
        if st.button("Try the book library again", type="primary"):
            st.rerun()
        return
    if open_book_id and book is None:
        st.session_state.pop(_OPEN_BOOK, None)
        st.session_state.pop(_UPLOAD_PAYLOAD, None)

    if book is None:
        _render_new_book(diagnostics)
        st.divider()
        st.markdown("### Books in the pipeline")

        def _open(book_id: str) -> None:
            st.session_state[_OPEN_BOOK] = book_id
            st.rerun()

        try:
            books = db.list_books(owner_id=_owner_id(), limit=25)
        except Exception as exc:
            st.error(f"The pipeline could not be reached: {exc}")
            return
        progress_view.render_book_list(books, on_open=_open)
        return

    header, action = st.columns([4, 1])
    with header:
        st.markdown(f"### {book.get('title') or 'Untitled book'}")
    with action:
        if st.button("← All books", key="cloud_back", width="stretch"):
            st.session_state.pop(_OPEN_BOOK, None)
            st.session_state.pop(_PREPARED_BOOK, None)
            st.session_state.pop(_ADDING_TO.format(book["id"]), None)
            st.rerun()

    status = str(book.get("status") or "")
    adding = bool(st.session_state.get(_ADDING_TO.format(book["id"])))

    # The uploader is drawn first and always in the same place, whatever the
    # book's state. That is not a layout preference: this panel is an iframe
    # holding the person's chosen files, and Streamlit destroys an iframe
    # that stops being drawn. Removing it the moment the book's status
    # changed is what cut a 700-file upload off at 82 (EL-097).
    if status == "awaiting_upload":
        _render_upload_step(book)
        st.divider()
    elif adding:
        _render_upload_step(book, continuing=True)
        st.divider()

    # Once a book is terminal, put the action the person came for above the
    # page-by-page inspection strip. On a long book the download should not
    # be hidden below the viewer after progress reaches 100%.
    if status in {"failed", "complete"}:
        _render_missing_pages_notice(book)
        if not adding and st.button(
            "Add more pages to this book",
            key=f"cloud_add_more_{book['id']}",
            help=(
                "For a book photographed in more than one sitting, or one "
                "whose upload was interrupted."
            ),
        ):
            # Fold in anything already stored but unplanned *first*. Page
            # numbers continue after the pages a book has, so a source that
            # is planned later than one it was stored before ends up behind
            # it. Inspecting the strays now — while the new files are still
            # being chosen, let alone sent — keeps the book in the order the
            # slots say it should be in.
            _absorb_late_arrivals(book)
            st.session_state[_ADDING_TO.format(book["id"])] = True
            st.session_state.pop(_UPLOAD_PAYLOAD, None)
            st.rerun()
        _render_download(book)
        st.divider()

    progress_view.render_book_dashboard(str(book["id"]), keep_live=adding)

    if str(book.get("status")) in {"failed", "complete"}:
        st.divider()
        if st.button(
            "Try the pages that could not be read again",
            key="cloud_retry",
            help=(
                "Only pages with no reading are attempted. A page that was "
                "read is never read over."
            ),
        ):
            try:
                db.set_book_status(str(book["id"]), "ready", error=None)
            except Exception as exc:
                st.error(f"The book could not be restarted: {exc}")
            else:
                st.session_state.pop(_PREPARED_BOOK, None)
                st.rerun()


__all__ = ["render"]
