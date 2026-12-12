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

from datetime import datetime, timezone
from typing import Any, Mapping

import streamlit as st

from mdcs.auth import auth_configured, current_user
from mdcs.cloud import (
    cloud_pipeline_status,
    db,
    ingest,
    library,
    progress_view,
    store_adapter,
    uploader,
)
from mdcs.complete_book import INLINE_NAMED, Notice
from mdcs.cost import REREAD_USD_PER_PAGE, format_usd, reread_estimate_usd
from mdcs.visitor_errors import explain
from mdcs.vlm import (
    PAGE_LANGUAGE_LABELS,
    PAGE_LANGUAGES,
    VLM_PROMPT_VERSION,
    vlm_diagnostics,
)

#: Where the open book's id lives between reruns. Kept in session state
#: rather than in the address bar because a book id is not a thing a person
#: should be handed to paste around: it is the only thing needed to read a
#: book's pages, and this page is behind the sign-in gate for that reason.
_OPEN_BOOK = "cloud_open_book_id"
_UPLOAD_PAYLOAD = "cloud_upload_payload"
#: Set while a person is finishing an upload that stopped part-way, from
#: "Add missing pages": the folder chosen again in any shape, the stored
#: files skipped, the missing ones sent to their own places (EL-144).
_FILLING = "cloud_filling_{}"
#: Set while this browser is adding files to a book that already has pages.
#: Formatted with the book id, because two books open in two tabs must not
#: share the answer.
_ADDING_TO = "cloud_adding_to_{}"
_PREPARED_BOOK = "cloud_prepared_book_files"
#: The last book-ready PDF this session had, with the stamp it was built
#: for, kept after a correction drops ``_PREPARED_BOOK`` so the viewer can
#: go on showing the finished page — marked as prepared before the
#: correction — while the workers build the new copy (EL-160). One book at a
#: time: a different book's copy replaces it, and leaving the open book
#: drops it, so a session never holds two books' PDFs.
_LAST_FINISHED = "cloud_last_finished_copy"
#: What the assembler noticed about a finished book, per book id, with the
#: book's ``updated_at`` it was true for. Building it is the whole assembly
#: — about a minute on a 750-sheet book — and this page is redrawn on every
#: poll, so the answer is kept until the book changes (EL-123).
_REVIEW = "cloud_review_{}"
#: Whether the person has confirmed, on this book, that they read the review
#: and looked at the pages it names. A checkbox key, so Streamlit keeps it;
#: forgotten with the prepared files whenever the book changes underneath it.
_SIGNED_OFF = "cloud_sign_off_{}"
#: The two download buttons. Word is named for what it is for, because the
#: book's author revises the next edition in it and a PDF cannot be edited;
#: the PDF is named as the copy to read or print (owner review, 2026-10-07).
WORD_DOWNLOAD_LABEL = "Download for editing (Word)"
PDF_DOWNLOAD_LABEL = "Download to read or print (PDF)"
#: The last answer "Check what reached storage" gave, per book. Kept across
#: the rerun the button causes, and dropped once it has been acted on.
_CHECKED = "cloud_upload_checked_{}"
_BOOK_EXPORT_EDITION = "typeset-v2-no-photographs"
#: A sentence for the top of the page on the next draw — the outcome of a
#: deletion, which happens on one draw and is read on the next.
_NOTICE = "cloud_notice"

#: Whether this process has made sure the database has the page-correction
#: columns. Checked once, on the first draw of a configured page, rather
#: than on every poll of every viewer.
_SCHEMA_READY = False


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


def _belongs_to_visitor(book: Mapping[str, Any]) -> bool:
    """Whether the signed-in account owns the book; true without accounts."""
    owner = _owner_id()
    return owner is None or str(book.get("owner_id") or "") == owner


def _ensure_correction_columns() -> None:
    """Give an older database the columns a correction is saved in.

    The statement is a no-op where they already exist. A database that
    cannot be altered from here is reported, with the manual step named,
    and the page is drawn anyway: everything but correcting a page still
    works without the columns... until a query selects one, so the notice
    is a warning rather than a caption.
    """
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return
    try:
        db.ensure_correction_columns()
        # And the column a book's own title is kept in (EL-145), by the same
        # route: one idempotent statement, run once per process.
        db.ensure_title_columns()
        # And the two the page-fidelity scores are kept in. The function
        # shipped with the scores (PR #31) and nothing called it, so the
        # first finished book drawn on the live database crashed on
        # `fidelity` being an undefined column (EL-154).
        db.ensure_fidelity_columns()
        # And the column the workers record the prepared files in
        # (EL-158), before the page reads it: EL-154 is what happens when
        # a column reaches the code and not the database.
        db.ensure_prepared_columns()
    except Exception as exc:
        st.warning(
            "The database could not be checked for the page-correction, "
            f"book-title and page-fidelity columns: {explain(exc)} Run "
            "mdcs/cloud/schema.sql against it once; until then, the page "
            "viewer, corrections, the book's own name and the page scores "
            "may fail."
        )
        return
    _SCHEMA_READY = True


def _show_notice() -> None:
    notice = st.session_state.pop(_NOTICE, None)
    if not isinstance(notice, dict):
        return
    if notice.get("level") == "error":
        st.error(str(notice.get("message") or ""))
    else:
        st.success(str(notice.get("message") or ""))


def _forget_prepared(book_id: str) -> None:
    """Drop the prepared files, the review, and the sign-off for one book.

    The three travel together on purpose. A correction, a retry, or more
    pages change the book the files would be built from, and every one of
    those also changes what the review would say and makes a tick given
    for the old review meaningless. Forgetting the files alone would leave
    the page offering yesterday's notes and yesterday's confirmation over
    today's book.
    """
    for key in (
        _PREPARED_BOOK,
        _REVIEW.format(book_id),
        _SIGNED_OFF.format(book_id),
    ):
        st.session_state.pop(key, None)


def _on_page_changed(book_id: str) -> None:
    """A page was corrected or a correction set aside.

    The prepared edition, the review and the tick are forgotten as before.
    Then the workers are asked to build the files again, once (EL-158): the
    correction has already changed the book's content stamp, so the stored
    files are stale by themselves; this is only the request. A deployment
    without Modal is told "unavailable" and keeps its button; a request
    that cannot be made must not cost the person the correction they just
    saved, so nothing here is allowed to raise into the viewer.
    """
    _forget_prepared(book_id)
    try:
        store_adapter.request_preparation(book_id)
    except Exception:
        pass


def _forget_open_book(book_id: str) -> None:
    """Drop everything this browser remembers about one book."""
    _forget_prepared(book_id)
    for key in (
        _OPEN_BOOK,
        _UPLOAD_PAYLOAD,
        _LAST_FINISHED,
        _CHECKED.format(book_id),
        _ADDING_TO.format(book_id),
    ):
        st.session_state.pop(key, None)
    progress_view.forget_reader(book_id)


def _notice(level: str, message: str) -> None:
    st.session_state[_NOTICE] = {"level": level, "message": message}


def _remove_book(book_id: str) -> bool:
    """Remove a book the visitor owns, and leave a sentence for the next draw.

    Returns whether the book is gone. Every refusal is an explicit return
    rather than a rerun, so the outcome cannot depend on ``st.rerun``
    raising to stop the function — which is what it does in the app and
    exactly what it does not do under a test that stubs it.

    The owner is checked here and not only in the listing. The listing is
    already filtered to the visitor's books, but the id that reaches this
    function came from a widget, and a widget's value is the browser's to
    set. On a deployment without accounts there is no owner to check.
    """
    try:
        book = db.get_book(book_id)
    except Exception as exc:
        _notice("error", f"The book library did not answer: {explain(exc)}")
        return False
    if book is None:
        _notice("error", "That book is not in the pipeline any more.")
        _forget_open_book(book_id)
        return False
    if not _belongs_to_visitor(book):
        _notice(
            "error",
            "That book belongs to another account and was left alone.",
        )
        return False
    try:
        removed = library.remove_book(book_id)
    except Exception as exc:
        _notice(
            "error",
            f"{book.get('title') or 'The book'} could not be deleted: {explain(exc)} "
            "It is still in the pipeline and can be deleted again.",
        )
        return False
    page_word = "page" if removed.pages == 1 else "pages"
    file_word = "file" if removed.objects_removed == 1 else "files"
    _notice(
        "success",
        f"{removed.title} was deleted, with its {removed.pages:,} "
        f"{page_word} and {removed.objects_removed:,} stored {file_word}.",
    )
    _forget_open_book(book_id)
    return True


def _delete_book(book_id: str) -> None:
    """What the delete control calls: remove, then redraw with the outcome."""
    _remove_book(book_id)
    st.rerun()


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
            placeholder="Leave blank to use the name on the title page",
            help=(
                "Once the book is read, MDCS takes its name — title, "
                "edition, volume and part — from the book's own title page. "
                "Type a name only if you want the files called something "
                "else."
            ),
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
            title=title.strip() or db.UNTITLED_CLOUD_BOOK,
            owner_id=_owner_id(),
            language=language,
        )
    except Exception as exc:
        st.error(f"The book could not be started: {explain(exc)}")
        return
    st.session_state[_OPEN_BOOK] = session.book_id
    st.session_state[_UPLOAD_PAYLOAD] = session.as_payload()
    if not diagnostics["ready"]:
        st.warning(
            f"{diagnostics['message']} The files can be sent now and read "
            "once the AI reader is set up."
        )
    st.rerun()


def _upload_gaps(book: dict) -> ingest.UploadGaps | None:
    """What the bucket holds against what the selection promised, or None.

    ``None`` when storage cannot be read: the page then says nothing rather
    than calling a book interrupted on no evidence.
    """
    try:
        return ingest.upload_gaps(
            str(book["id"]), str(book.get("upload_batch") or "")
        )
    except Exception:
        return None


def _interrupted_upload(
    book: dict, *, include_live: bool = False
) -> ingest.UploadGaps | None:
    """A known browser selection whose numbered slots are not all stored.

    A stale heartbeat by itself is not an error — the tab may have slept —
    but it still carries the number of files the person selected. That
    durable target is what prevents a partial book from being called finished
    after a long browser pause (EL-109). Places the person chose to carry on
    without are not counted (EL-144).
    """
    gaps = _upload_gaps(book)
    if gaps is None or gaps.expected is None or not gaps.missing:
        return None
    if gaps.live and not include_live:
        return None
    return gaps


def _missing_label(count: int) -> str:
    return f"{count:,} missing page" + ("" if count == 1 else "s")


def _render_add_missing_button(book: dict, *, help_text: str) -> None:
    """The one way back into an interrupted upload (EL-144).

    The owner's words: click "Add missing pages", choose what you have, and
    the system skips what is there and sends what is not — so whoever is
    operating the site never has to start over after the internet cuts out.
    """
    if st.button(
        "Add missing pages",
        key=f"cloud_finish_{book['id']}",
        type="primary",
        help=help_text,
    ):
        st.session_state[_FILLING.format(book["id"])] = True
        st.session_state.pop(_UPLOAD_PAYLOAD, None)
        st.rerun()


def _render_carry_on(book: dict, gaps: ingest.UploadGaps | None) -> None:
    """Let the book go on without the files that are still missing (EL-144).

    Offered only when some promised files are still not in storage and no
    browser is sending. It is the person's explicit choice, recorded in the
    bucket, and it waives only the places missing at this moment; without
    it the server keeps refusing to bind a short book (EL-109, EL-127).
    """
    if gaps is None or not gaps.missing or gaps.live:
        return
    label = _missing_label(len(gaps.missing))
    if st.button(
        f"Carry on without the {label}",
        key=f"cloud_carry_on_{book['id']}",
        help=(
            "The book goes on to be read with the pages that are in storage. "
            "The finished book will say which printed page numbers are "
            "missing, and you can still add them later with “Add missing "
            "pages”."
        ),
    ):
        try:
            waived = ingest.carry_on_without_missing(
                str(book["id"]), str(book.get("upload_batch") or "")
            )
        except Exception as exc:
            st.error(
                "The book could not be carried on: "
                f"{ingest.refusal_sentence(exc)}"
            )
            return
        st.session_state.pop(_FILLING.format(book["id"]), None)
        st.session_state.pop(_UPLOAD_PAYLOAD, None)
        st.session_state.pop(_CHECKED.format(book["id"]), None)
        _forget_prepared(str(book["id"]))
        _notice(
            "success",
            f"Carrying on without {_missing_label(waived)}. The book goes on "
            "with the pages that are in storage.",
        )
        st.rerun()


def _render_upload_step(
    book: dict, *, continuing: bool = False, filling: bool = False
) -> None:
    # An upload that stopped part-way is finished the same way whether the
    # book was still waiting for it or had already been planned from what
    # arrived: "Add missing pages", which opens the fill panel.
    interrupted = None if (continuing or filling) else _interrupted_upload(book)
    if interrupted is not None:
        st.markdown("### 2 · Send the files")
        expected = int(interrupted.expected or 0)
        st.warning(
            f"The earlier upload stopped with {interrupted.stored:,} of "
            f"{expected:,} numbered file places stored. This book has not "
            "started reading and nothing partial will be presented as "
            "finished.",
            icon="⏸️",
        )
        _render_add_missing_button(
            book,
            help_text=(
                "Choose the folder again — all of it, part of it, or with "
                "extra photographs. What is already in storage is skipped; "
                "only what is missing is sent."
            ),
        )
        _render_carry_on(book, interrupted)
        _render_upload_check(book)
        return
    fill = filling
    payload = st.session_state.get(_UPLOAD_PAYLOAD)
    if (
        not payload
        or payload.get("book_id") != str(book["id"])
        or bool(payload.get("fill")) != fill
    ):
        # The destinations were minted for a different book or a different
        # purpose, or this browser has been restarted since. Fresh ones cost
        # nothing: signing is local arithmetic, and the previous set stays
        # valid until it expires.
        try:
            payload = ingest.open_upload_destinations(
                str(book["id"]),
                str(book.get("upload_batch") or ""),
                continuing=continuing,
                fill=fill,
            )
        except Exception as exc:
            st.error(f"Upload links could not be made: {explain(exc)}")
            return
        st.session_state[_UPLOAD_PAYLOAD] = payload
    if filling:
        stored = len(payload.get("stored") or {})
        expected = int(payload.get("expected") or 0)
        st.markdown("### Add missing pages")
        if payload.get("manifest"):
            # Every visit recorded its files by name and size, so any
            # selection can be matched file by file (EL-144).
            uploader.render_uploader(
                payload,
                headline="Choose the folder again — all of it or only part",
                subline=(
                    f"{stored:,} file(s) are already in storage and are "
                    "skipped. Each file that did not arrive goes back to its "
                    "own place. A photograph that was not in the upload "
                    "before is added after the others and goes into the book "
                    "where its printed page number says."
                ),
            )
            st.caption(
                "Files are recognised by their name and size, so you can "
                "choose the whole folder, just the missing photographs, or "
                "the folder with extra ones. A photograph saved again with "
                "a different size counts as a new one."
            )
        else:
            # A book uploaded before the panel kept a list of its files has
            # nothing to match a file's name against, so it keeps the
            # position-based fill: the identical set, first to last.
            uploader.render_uploader(
                payload,
                headline="Choose the whole set again, first file to last",
                subline=(
                    f"{stored:,} of {expected:,} are already in storage and "
                    "are not sent again; the missing ones go to their own "
                    "places. Once everything is there the book is numbered "
                    "by the order of the file names, and nothing already "
                    "read is read again."
                ),
            )
            st.caption(
                "This book was sent before the system kept a list of file "
                "names, so the panel checks that this is the same set: the "
                "same number of files, and the same file at every place "
                "already stored. A different set is refused rather than "
                "mixed in."
            )
        _render_carry_on(book, _interrupted_upload(book))
        _render_upload_check(book)
        return
    if continuing:
        st.markdown("### Add more pages to this book")
        uploader.render_uploader(
            payload,
            headline="Add the pages that are still missing",
            subline=(
                "Each page goes into the book where its printed page "
                "number says — page 373 between 372 and 405. A page with "
                "no page number in view goes at the end. Nothing already "
                "read is read again."
            ),
        )
        st.caption(
            f"These files go in from page {int(payload.get('first_slot', 0)) + 1:,} "
            "onwards. Reading picks them up on its own once they have all "
            "arrived."
        )
        _render_upload_check(book)
        return
    st.markdown("### 2 · Send the files")
    uploader.render_uploader(payload)
    st.caption(
        "Leave this panel on screen until it says every file is stored — "
        "the files are sent from this tab, so closing it stops the ones "
        "that have not gone yet. Once they are all stored, the reading "
        "carries on without you and you can close the tab."
    )
    _render_upload_check(book)


def _render_upload_check(book: dict) -> None:
    """Ask the bucket, now, whether every numbered place has arrived.

    Owner direction (2026-09-11): a way to check again that all the pages
    went up, so the ones that failed get another chance. Everything else on
    this page answers that question as a side effect of something else —
    the progress view when it happens to be drawn, the panel's own summary
    while it is on screen and for exactly as long as it is — and none of it
    can be *asked*. A file that failed because this device could not read
    the photograph off its disk often goes through on the next attempt, so
    asking again is a real answer and not only reassurance.

    It reports and does not act. Every way of sending the missing files is
    already on this page — the panel above is the one that fills them —
    and a second route to it would be one that could be pressed while the
    browser is still sending, tearing the running panel off the page along
    with everything queued inside it, which is the fault this whole
    section of the app exists to have fixed (EL-097).

    The check reads the bucket and nothing else: it cannot lose a file and
    it cannot start a reading. It costs one listing.
    """
    key = _CHECKED.format(book["id"])
    if st.button(
        "Check what reached storage",
        key=f"cloud_check_{book['id']}",
        help=(
            "Lists the files in storage right now and names any numbered "
            "place that is still empty. Nothing is sent, moved or read."
        ),
    ):
        try:
            st.session_state[key] = ingest.upload_gaps(
                str(book["id"]), str(book.get("upload_batch") or "")
            )
        except Exception as exc:
            st.session_state.pop(key, None)
            st.error(f"Storage could not be read: {ingest.refusal_sentence(exc)}")
    gaps = st.session_state.get(key)
    if gaps is None:
        return
    if gaps.expected is None:
        st.info(
            f"{gaps.stored:,} file(s) are in storage. This upload did not "
            "record how many were chosen, so there is no total to check "
            "them against.",
            icon="📦",
        )
        return
    if gaps.complete:
        st.success(
            f"All {gaps.expected:,} file places are filled. Nothing is "
            "missing.",
            icon="✅",
        )
        return
    st.warning(
        f"{gaps.stored:,} of {gaps.expected:,} file places are filled. "
        f"{len(gaps.missing):,} still empty — page "
        f"{ingest.describe_slots(gaps.missing)}.",
        icon="📄",
    )
    if gaps.live:
        st.caption(
            "The browser is still sending, so this is a picture of a moving "
            "thing. Check again when the panel above says it has finished."
        )
        return
    st.caption(
        "Checking again is worth doing: a file the browser could not read "
        "off this device at the time often goes through on the next "
        "attempt. To send the empty places, press “Add missing pages” and "
        "choose the folder again — everything already in storage is left "
        "where it is, and every file returns to its own numbered place. If "
        "that button is not on the page, reload this page and it will be."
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
        ingest.start_inspection_or_record(str(book["id"]))
    except Exception as exc:
        # The reason is on the book as well as in this notice: a warning
        # lives for one draw of the page, and whoever comes back to this
        # book — in an hour, in another tab — needs to be able to see why
        # it stopped (EL-115).
        st.warning(
            "The files already in storage could not be added first: "
            f"{ingest.refusal_sentence(exc)}"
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
    one = len(late) == 1
    st.warning(
        f"{len(late):,} {'file' if one else 'files'} you sent "
        f"{'is' if one else 'are'} in storage but not in this book yet. "
        f"{'It arrived' if one else 'They arrived'} after its pages had "
        "been counted. Adding "
        f"{'it' if one else 'them'} keeps every page already read exactly "
        "as it is.",
        icon="📄",
    )
    if st.button(
        f"Add {'that page' if one else f'those {len(late):,} pages'} "
        "to the book",
        key=f"cloud_reinspect_{book['id']}",
        type="primary",
    ):
        try:
            db.set_book_status(str(book["id"]), "inspecting")
            ingest.start_inspection_or_record(str(book["id"]))
        except Exception as exc:
            st.error(f"They could not be added: {ingest.refusal_sentence(exc)}")
        else:
            _forget_prepared(str(book["id"]))
            st.rerun()
    return True


def _render_incomplete_finished_book(
    book: dict,
) -> ingest.UploadGaps | None:
    """Block a partial book from presenting itself as book-ready.

    Returns the gaps when the book is blocked. A book whose missing places
    were all waived by "Carry on without the missing pages" is not blocked,
    but is still told it can add them (EL-144).
    """
    gaps = _upload_gaps(book)
    filling = bool(st.session_state.get(_FILLING.format(book["id"])))
    interrupted = (
        gaps
        if gaps is not None and gaps.expected is not None and gaps.missing
        else None
    )
    if interrupted is None:
        if gaps is not None and gaps.waived and not filling:
            st.info(
                f"This book was carried on without "
                f"{_missing_label(len(gaps.waived))} from the original "
                "upload. If you find them, add them here and they go to "
                "their own places.",
                icon="📄",
            )
            _render_add_missing_button(
                book,
                help_text=(
                    "Choose the folder again, or only the missing "
                    "photographs. What is already in storage is skipped."
                ),
            )
        return None
    expected = int(interrupted.expected or 0)
    st.error(
        f"This upload stopped after {interrupted.stored:,} of {expected:,} "
        "numbered file places reached storage. The pages shown below are "
        "only a partial book, so Word and PDF downloads are hidden.",
        icon="📕",
    )
    if filling:
        return interrupted
    # Finishing in place, not starting over: the pages already read keep
    # their readings and move to make room, so nothing is paid for twice.
    _render_add_missing_button(
        book,
        help_text=(
            "Choose the folder again — all of it, part of it, or with extra "
            "photographs. What is already in storage is not sent again; "
            "what is missing goes to its own place; the pages already read "
            "keep their readings."
        ),
    )
    _render_carry_on(book, interrupted)
    st.caption(
        "Or delete this book and start again with the full set. Adding the "
        "missing pages keeps the pages already read; starting again reads "
        "them a second time."
    )
    _render_upload_check(book)
    return interrupted


def _book_review(book: dict) -> store_adapter.ReviewSummary | None:
    """What the assembler noticed about this book, built once per version.

    The review is the assembly: the same ``build_book_draft`` the exports
    run, reduced to its notices and counts. On the owner's 747-sheet book
    that is about a minute, and this page is redrawn on every poll while
    somebody watches it, so the answer is kept in session state against the
    book's ``updated_at`` and rebuilt only when that moves. The spinner is
    therefore seen once per version of the book, not on every redraw.

    A review that cannot be built is reported here and the caller offers
    nothing. The export would fail on the same rows for the same reason;
    saying so before the button is pressed is the honest order, and it is
    also what "double-check before handing over" has to mean when the check
    itself cannot be made (EL-123).
    """
    key = _REVIEW.format(book["id"])
    stamp = str(book.get("updated_at") or "")
    cached = st.session_state.get(key)
    if (
        isinstance(cached, dict)
        and cached.get("stamp") == stamp
        and isinstance(cached.get("summary"), store_adapter.ReviewSummary)
    ):
        return cached["summary"]
    with st.spinner("Checking the book before it is offered…"):
        try:
            summary = store_adapter.book_review(str(book["id"]))
        except Exception as exc:
            st.error(
                "The book could not be built, so it has not been checked "
                f"and is not offered for download: {explain(exc)}"
            )
            return None
    st.session_state[key] = {"stamp": stamp, "summary": summary}
    # A new review voids a tick given to the old one. The widget below is
    # drawn after this point, so clearing its key here is what makes the
    # box come back unticked.
    st.session_state.pop(_SIGNED_OFF.format(book["id"]), None)
    return summary


def _known_review(book: dict) -> store_adapter.ReviewSummary | None:
    """The review already built for this version of the book, or nothing.

    Never builds one. The viewer under the book wants the book's order,
    which rides on the review (``ReviewSummary.order``); when the review is
    not there yet the viewer walks the sheets in sheet order and says so,
    rather than making a person wait a minute to turn a page (EL-157).
    """
    cached = st.session_state.get(_REVIEW.format(book["id"]))
    if (
        isinstance(cached, dict)
        and cached.get("stamp") == str(book.get("updated_at") or "")
        and isinstance(cached.get("summary"), store_adapter.ReviewSummary)
    ):
        return cached["summary"]
    return None


#: How many of the sheets with a note are named on the page. Enough to find
#: the first few in the viewer and judge what kind of notes they are; the
#: rest are in the viewer, one page at a time, which is where they belong.
_NAMED_PAGES = 5

#: The tick that releases the files. One label whatever the review found,
#: so the help text that points at it stays true.
SIGN_OFF_LABEL = "I have read these notes and checked the pages they name"


def _render_notice_list(notices: list[str]) -> None:
    """Each notice as a bullet, with its full list beneath when the
    sentence names only the first few — eleven pairs of repeated
    photographs are a list, not a clause."""
    for notice in notices:
        st.markdown(f"- {notice}")
        details = Notice.details_of(notice)
        if len(details) > INLINE_NAMED:
            st.caption("All of them: " + "; ".join(details) + ".")


def _render_review(
    book: dict, review: store_adapter.ReviewSummary, *, sheets: int
) -> bool:
    """Show what the assembler noticed, weighted, and ask the person to confirm.

    Returns whether the box is ticked. The wording is deliberately a
    ledger — what was found, how many, where — and not a verdict. The reader
    cannot check its own work; what it can do is say where it was unsure,
    and the tick is the person saying they looked.

    Weighted, because one flat list was not read. On the owner's
    1,104-sheet sourcebook it ran to eleven bullets at one size, two of
    them the same fact twice, with "nothing is missing" beside "a
    photograph may be missing". Now: one line of counts; the things that
    need eyes, open; the things MDCS dealt with, folded away with their
    full lists; the counts that are only for the record, in small type.
    """
    st.markdown("#### Before you download")
    to_check = review.to_check
    handled = review.handled
    noted = len(review.warned_pages)

    summary = [f"{sheets:,} sheets"]
    summary.append(
        f"**{len(to_check)} thing{'s' if len(to_check) != 1 else ''} to check**"
        if to_check
        else "**nothing to check**"
    )
    if handled:
        summary.append(f"{len(handled)} handled for you")
    if review.unreadable_places:
        one = review.unreadable_places == 1
        summary.append(
            f"{review.unreadable_places:,} {'place' if one else 'places'} "
            "marked [...]"
        )
    if noted:
        summary.append(f"notes on {noted:,} sheet{'s' if noted != 1 else ''}")
    st.markdown(" · ".join(summary))

    if to_check:
        st.markdown("**Needs your eyes**")
        _render_notice_list(to_check)
    else:
        st.success(
            "Nothing needs your eyes: every page was read, the numbering "
            "runs, and no photograph looks to be missing.",
            icon="✅",
        )

    if handled:
        with st.expander(f"Handled for you ({len(handled)}) — undo any that was wrong"):
            _render_notice_list(handled)

    record = list(review.for_record)
    if review.warned_pages:
        shown = review.warned_pages[:_NAMED_PAGES]
        named = "; ".join(f"{where} — “{words}”" for where, words in shown)
        lead = "It is" if noted == 1 else f"The first {len(shown)} are"
        record.append(
            f"The reader left a note on {noted:,} of the {sheets:,} sheets. "
            f"{lead}: {named}."
        )
    if record:
        st.caption("For the record: " + " ".join(record))

    signed_off = st.checkbox(
        SIGN_OFF_LABEL,
        key=_SIGNED_OFF.format(book["id"]),
        help=(
            "This is your confirmation, not MDCS's — the reader cannot "
            "check its own work. Until it is ticked the files are not "
            "handed over, and once it is they are named as the finished "
            "edition rather than as a draft."
        ),
    )
    if review.failed_pages:
        st.caption(
            "Pages that could not be read keep these files a draft, "
            "whatever is ticked. Use “Try the pages that could not be read "
            "again” below, or correct them in the viewer, then prepare the "
            "files again."
        )
    if review.pages_behind_reader:
        count = len(review.pages_behind_reader)
        st.caption(
            f"{count:,} {'page' if count == 1 else 'pages'} read by an "
            "older reader keep these files a draft, whatever is ticked. "
            "Use “Read those pages again” under the progress counters, "
            "then prepare the files again."
        )
    return bool(signed_off)


#: The button that renames a book to what its title page says (EL-145).
USE_DETECTED_NAME = "Use this name"


def _finished_copy(book: dict) -> progress_view.FinishedCopy | None:
    """The book-ready PDF the viewer shows the finished pages from (EL-160).

    The copy in hand — stored by the workers or built in this browser — is
    the one shown, and is remembered under ``_LAST_FINISHED``. When a
    correction has dropped it (``_forget_prepared``) or the stamp has moved
    under it (``_offer_stored_files``), the remembered copy is handed over
    marked stale, so the page a person just corrected keeps its finished
    rendering beside the photograph, with a line saying a new copy is on
    its way, instead of falling back to bare text.

    A fresh session has nothing remembered, and the workers' last copy —
    built for an older version of the book, after a re-read moved the
    stamp — used to be left in the bucket unshown (EL-182). It is fetched
    once here, PDF and page map only, and shown marked stale until the
    build for the book as it is now lands in ``_PREPARED_BOOK``. The
    attempt is remembered under ``_LAST_FINISHED`` with the stamp it was
    made for, so a missing file is not looked for on every rerun.
    """
    book_id = str(book["id"])
    prepared = st.session_state.get(_PREPARED_BOOK)
    if (
        isinstance(prepared, dict)
        and prepared.get("book_id") == book_id
        and prepared.get("pdf")
        and prepared.get("pdf_pages")
    ):
        copy = progress_view.FinishedCopy(
            pdf=prepared["pdf"],
            pdf_pages=dict(prepared["pdf_pages"]),
            stale=False,
            stamp=str(prepared.get("stamp") or ""),
        )
        st.session_state[_LAST_FINISHED] = {"book_id": book_id, "copy": copy}
        return copy
    held = st.session_state.get(_LAST_FINISHED)
    looked_for = None
    if isinstance(held, dict) and held.get("book_id") == book_id:
        copy = held.get("copy")
        if isinstance(copy, progress_view.FinishedCopy):
            return copy._replace(stale=True)
        looked_for = held.get("stamp")
    return _stored_stale_copy(book_id, looked_for=looked_for)


def _stored_stale_copy(
    book_id: str, *, looked_for: str | None
) -> progress_view.FinishedCopy | None:
    """The workers' stored copy for an older version of the book, fetched
    once into the session and handed over marked stale (EL-182).

    ``looked_for`` is the record stamp a previous rerun already tried and
    found nothing for; the same record is not fetched twice. A record for
    the book as it is now is not this function's business —
    ``_offer_stored_files`` puts that copy in ``_PREPARED_BOOK`` — and a
    record without a PDF, or no record, leaves the viewer as it was.
    """
    try:
        state = store_adapter.preparation_state(book_id)
    except Exception:
        return None
    record = state.record or {}
    stamp = str(record.get("stamp") or "")
    if not record.get("pdf_key") or not record.get("built_at"):
        return None
    if stamp == state.stamp or (looked_for is not None and stamp == looked_for):
        return None
    files = None
    try:
        # The viewer needs the PDF and its page map, not the Word file: the
        # record is handed over without its docx key so only those two are
        # fetched, through the same door the download section uses.
        files = store_adapter.stored_prepared_files({**record, "docx_key": None})
    except Exception:
        files = None
    copy = None
    if files is not None and files.pdf and files.pdf_pages:
        copy = progress_view.FinishedCopy(
            pdf=files.pdf,
            pdf_pages=dict(files.pdf_pages),
            stale=True,
            stamp=stamp,
        )
    st.session_state[_LAST_FINISHED] = {"book_id": book_id, "copy": copy, "stamp": stamp}
    return copy


def _render_fidelity(book: dict) -> dict[int, dict]:
    """How the finished pages measure up against their photographs, in one
    line, with the pages below the line one click away.

    Returns the scores it read (sheet → payload), so the viewer below can
    stop at the low ones and show each page's score beneath its finished
    rendering without asking the database a second time.

    The owner's question — does the page that comes out look like the page
    that went in? — answered page by page with a number and a sentence
    (``mdcs.fidelity``), not asserted. The check needs the prepared PDF,
    because the finished page is measured from a rendering of it; the
    results are kept on the pages' rows, so a book checked once shows its
    scores on every later visit.

    This section used to carry a page dropdown and its own photograph /
    finished-page pair. The viewer under the book is that pair now, for
    every page as it is turned to (EL-160), so the dropdown went: the page
    being looked at is the page being judged, and a flagged page named
    here is a button that turns the viewer to it.
    """

    from mdcs import fidelity

    book_id = str(book["id"])
    prepared = st.session_state.get(_PREPARED_BOOK)
    pdf = prepared.get("pdf") if prepared and prepared.get("book_id") == book_id else None
    pdf_pages = (prepared or {}).get("pdf_pages") or {}
    # A database that cannot answer — the columns missing, the connection
    # gone — costs this section, not the page. The review above it and the
    # downloads are what the person came for (EL-154).
    try:
        stored = db.page_fidelity(book_id)
    except Exception as exc:
        st.caption(
            "The page scores could not be read from the database: "
            f"{explain(exc)}"
        )
        return {}

    st.markdown("### Pages beside their photographs")
    if pdf and pdf_pages:
        st.caption(
            "Each finished page is measured against the photograph it was "
            "read from: how many lines it carries, where its text starts "
            "and ends, its margins, its density, its footnotes and italics. "
            "A page scores out of 100 and says in words what differs."
        )
        if st.button(
            "Check every page against its photograph",
            key="cloud_fidelity_run",
            help="Fetches each page's photograph once and measures it beside "
            "the finished page. A long book takes a minute or two.",
        ):
            bar = st.progress(0.0, text="Measuring the pages…")

            def tick(done: int, total: int) -> None:
                bar.progress(
                    done / max(1, total), text=f"Measured {done} of {total} pages"
                )

            try:
                summary = store_adapter.cloud_book_fidelity(
                    book_id, pdf=pdf, pdf_pages=pdf_pages, progress=tick
                )
            except Exception as exc:
                bar.empty()
                st.error(f"The pages could not be checked: {explain(exc)}")
                return stored
            bar.empty()
            stored = db.page_fidelity(book_id)
            st.success(
                f"{len(summary.pages):,} pages measured; "
                f"{len(summary.flagged):,} below {fidelity.FLAG_BELOW}."
            )
    elif not stored:
        st.caption(
            "Prepare the book-ready files first. Then every finished page "
            "can be measured against the photograph it was read from."
        )
        return {}

    if not stored:
        return {}

    numbers = sorted(stored)
    scores = [int(stored[n].get("score", 0)) for n in numbers]
    flagged = [n for n in numbers if int(stored[n].get("score", 0)) < fidelity.FLAG_BELOW]
    mean = sum(scores) / len(scores)
    line = (
        f"{len(numbers):,} pages measured · average score {mean:.0f} of 100 · "
        f"{len(flagged):,} below {fidelity.FLAG_BELOW}"
    )
    if flagged:
        shown = ", ".join(
            str(stored[n].get("printed_number") or n) for n in flagged[:_NAMED_PAGES]
        )
        more = len(flagged) - min(len(flagged), _NAMED_PAGES)
        line += f": pages {shown}" + (f" and {more} more" if more > 0 else "")
    st.caption(line)

    if flagged:
        # One button per flagged page, as many as the line names. Each sets
        # the viewer's own chosen page, so there is one place the current
        # page lives (progress_view.go_to_sheet).
        named = flagged[:_NAMED_PAGES]
        columns = st.columns(len(named))
        for column, number in zip(columns, named):
            printed = stored[number].get("printed_number")
            column.button(
                f"Page {printed if printed is not None else number}",
                key=f"cloud_fidelity_go_{book_id}_{number}",
                width="stretch",
                help=(
                    f"{int(stored[number].get('score', 0))} of 100. Shows "
                    "this page beside its photograph in the viewer below."
                ),
                on_click=progress_view.go_to_sheet,
                args=(book_id, number),
            )
    return stored


def _low_scoring(scores: dict[int, dict]) -> frozenset[int]:
    """The sheets whose finished page scored below the fidelity line."""
    from mdcs import fidelity

    return frozenset(
        number
        for number, payload in scores.items()
        if int(payload.get("score", 0)) < fidelity.FLAG_BELOW
    )


def _render_book_name(book: dict) -> None:
    """Let a finished book be called what its title page calls it (EL-145).

    The owner asked that the files download under the book's real name,
    read from the photographs, so nobody renames them by hand and gets a
    part wrong. ``finish_book`` names the book the moment it completes; this
    is the same step for a book that finished before that existed, and the
    place where a name the owner typed meets the name the pages give.

    Three cases. Nothing was found: say nothing. The title was blank: the
    pages' name was adopted and the page is redrawn under it. The owner
    typed a name and the pages say another: show the pages' name and a
    button, and leave the typed one alone until the button is pressed. The
    files take whichever name the book has when they are downloaded.
    """
    book_id = str(book["id"])
    title = str(book.get("title") or "")
    try:
        detected = db.detected_title(book_id)
        if detected is None:
            renamed_to, detected = store_adapter.name_book_from_pages(book_id)
            if renamed_to != title:
                _notice(
                    "info",
                    f"The book named itself from its title page: {renamed_to}",
                )
                st.rerun()
    except Exception as exc:
        st.caption(f"The book's own title page could not be checked: {explain(exc)}")
        return
    if not detected or detected == title:
        return
    st.info(
        f"The book names itself: **{detected}** — that is what its title "
        f"page says. It is filed here as “{title}”. Use the book's own name "
        "and the files will download under it."
    )
    if st.button(
        USE_DETECTED_NAME,
        key=f"cloud_use_detected_name_{book_id}",
        help="Renames this book to the name on its title page.",
    ):
        try:
            db.set_book_title(book_id, detected)
        except Exception as exc:
            st.error(f"The book could not be renamed: {explain(exc)}")
            return
        _forget_prepared(book_id)
        _notice("info", f"The book is now called {detected}.")
        st.rerun()


def _as_prepared(
    book: dict, files: store_adapter.CloudBookFiles, *, source: str, stamp: str = ""
) -> dict:
    """The session's copy of the finished files, however they were made."""
    return {
        "book_id": str(book["id"]),
        "edition": _BOOK_EXPORT_EDITION,
        "title": files.title,
        "docx": files.docx,
        "pdf": files.pdf,
        "docx_error": files.docx_error,
        "pdf_error": files.pdf_error,
        "pdf_pages": dict(files.pdf_pages),
        "source": source,
        "stamp": stamp,
    }


def _minutes_ago(moment) -> str:
    """"less than a minute ago", "1 minute ago", "12 minutes ago"."""
    then = store_adapter._moment(moment)
    seconds = (datetime.now(timezone.utc) - then).total_seconds() if then else 0.0
    minutes = int(max(0.0, seconds) // 60)
    if minutes < 1:
        return "less than a minute ago"
    return f"{minutes} minute{'' if minutes == 1 else 's'} ago"


def _offer_stored_files(book: dict) -> bool:
    """Put the files the workers built into the session, if they fit the
    book as it is now, and say whether the Prepare button is still needed.

    The book is prepared without a button (EL-158): when the reading ends
    the workers build the Word and PDF files and the page map and keep
    them beside the photographs. A visit finds a record whose stamp equals
    the book's current content stamp, fetches the files once into this
    session, and offers them — no build, no button. While a build is in
    progress the page says so, with the button kept as a way to have the
    files now instead. A record for an older version of the book, or none
    at all, asks the workers for one build and keeps the button too. Where
    Modal is not configured, or the database cannot say, this is exactly
    the page it always was.
    """
    book_id = str(book["id"])
    try:
        state = store_adapter.preparation_state(book_id)
    except Exception:
        # A database without the column, or one that will not answer: the
        # section this page has always drawn, not an error over the book.
        return True
    held = st.session_state.get(_PREPARED_BOOK)
    if (
        isinstance(held, dict)
        and held.get("book_id") == book_id
        and held.get("edition") == _BOOK_EXPORT_EDITION
        and held.get("source") == "stored"
    ):
        if held.get("stamp") == state.stamp:
            return False
        # The book changed underneath a copy this session fetched — a
        # correction saved in another browser, a rename. A stored copy
        # carries the stamp it was built for precisely so that this can be
        # seen; the stale files are dropped here rather than offered.
        # (Files built in this session carry no stamp and are forgotten by
        # the correction that changes the book, as they always were.)
        st.session_state.pop(_PREPARED_BOOK, None)
    if state.status == "ready" and state.record is not None:
        record = state.record
        files = None
        if record.get("docx_key") or record.get("pdf_key"):
            with st.spinner("Fetching the prepared files…"):
                try:
                    files = store_adapter.stored_prepared_files(record)
                except Exception:
                    files = None
        if files is not None:
            st.session_state[_PREPARED_BOOK] = _as_prepared(
                book, files, source="stored", stamp=state.stamp
            )
            st.caption(
                "These files were prepared by the workers when the reading "
                f"finished, {_minutes_ago(record.get('built_at'))}. A "
                "correction has them prepared again."
            )
            return False
        # A finished build with nothing to show for it: say why, and let
        # the person build here instead.
        reason = record.get("docx_error") or record.get("pdf_error")
        if reason:
            st.warning(
                "The workers could not prepare the files when the reading "
                f"finished: {reason} You can prepare them here instead."
            )
        return True
    if state.status == "building":
        st.info(
            "The book-ready files are being prepared (started "
            f"{_minutes_ago(state.building_since)}). They will be offered "
            "here as soon as they are ready; the page checks on each "
            "refresh. To have them now, prepare them in this browser "
            "instead."
        )
        return True
    # Nothing recorded for the book as it is now: ask the workers once.
    # The answer decides what to say, and the button stays either way.
    try:
        asked = store_adapter.request_preparation(book_id)
    except Exception:
        asked = "unavailable"
    if asked == "started":
        st.info(
            "The book-ready files are being prepared by the workers. They "
            "will be offered here as soon as they are ready; the page "
            "checks on each refresh. To have them now, prepare them in "
            "this browser instead."
        )
    elif asked == "failed":
        try:
            reason = (db.prepared_record(book_id) or {}).get("request_error")
        except Exception:
            reason = ""
        st.caption(
            "The workers could not be asked to prepare the files: "
            f"{reason or 'no reason was recorded.'}"
        )
    return True


def _render_reading_currency(book: Mapping[str, Any], progress: db.BookProgress) -> None:
    """Say which read pages an older reader read, and offer to read them again.

    Drawn under the progress counters of a finished book. Every reading
    fix since 2026-10-06 — italics, alignment, printed lines — reached only
    the pages read after it, because the pipeline never reads a page that
    has a reading (EL-185). The count comes from the stored readings'
    ``prompt_version``; the price is the flat measured figure in
    ``mdcs.cost``; and nothing is read until the button is pressed. The
    pages keep their present reading until a new one is written over it.
    """
    if str(book.get("status") or "") not in {"failed", "complete"}:
        return
    book_id = str(book["id"])
    try:
        behind = db.pages_behind_reader(book_id, VLM_PROMPT_VERSION)
    except Exception as exc:
        st.caption(
            "Whether every page was read by the current reader could not "
            f"be checked: {explain(exc)}"
        )
        return
    if not behind:
        return
    count = len(behind)
    one = count == 1
    st.caption(
        f"{count:,} {'page was' if one else 'pages were'} read before the "
        "reader learned italics, alignment and printed lines "
        f"(reader {VLM_PROMPT_VERSION}). Re-reading "
        f"{'it' if one else 'them'} costs about "
        f"{format_usd(reread_estimate_usd(count))} at the current reader's "
        f"measured rate ({format_usd(REREAD_USD_PER_PAGE)} a page). "
        f"{'Its' if one else 'Their'} present reading stays on the page "
        "until the new one is written."
    )
    if st.button(
        f"Read {'that page' if one else f'those {count:,} pages'} again",
        key=f"cloud_reread_{book_id}",
        help=(
            "Sends only these pages back to the reader. Pages already read "
            "by the current reader are not read over, and a page whose "
            "re-read fails keeps the reading it has."
        ),
    ):
        try:
            db.requeue_pages(book_id, behind)
            db.set_book_status(book_id, "ready", error=None)
        except Exception as exc:
            st.error(f"The pages could not be sent back to the reader: {explain(exc)}")
        else:
            _forget_prepared(book_id)
            st.rerun(scope="app")


def _render_download(book: dict) -> None:
    """Offer the finished e-book, built from the rows the workers wrote.

    Nothing is assembled until the button is pressed. Building the Word file
    reads every page's structured reading out of the database, and a book of
    several hundred pages is not work to do on every poll of a page somebody
    is only watching.

    Between the book finishing and the files leaving there is now a
    double-check, in three parts. The assembler's own notices and counts are
    shown under "Before you download"; the downloads stay disabled until the
    person ticks that they read them; and until that tick — or for as long
    as any page has no reading — the files are named ``-draft`` so a file
    found later says for itself what it is (EL-123).
    """
    try:
        progress = db.book_progress(str(book["id"]))
    except Exception as exc:
        st.error(f"The book library did not answer: {explain(exc)}")
        return
    if not progress.done:
        return

    _render_book_name(book)
    st.markdown("### Your book-ready edition")
    st.caption(
        "MDCS sets this as a bound book: trade-book pages, readable serif "
        "type, binding margins, chapter openings, running heads, folios, "
        "contents, and footnotes. Covers and publication pages keep their "
        "proper place. The Word file is the one to edit; the PDF is ready "
        "to read, share, or print."
    )
    if progress.failed:
        one = progress.failed == 1
        st.caption(
            f"{progress.failed:,} {'page' if one else 'pages'} could not be "
            f"read. {'It stays' if one else 'They stay'} in the book as "
            f"{'a marked gap' if one else 'marked gaps'} rather than being "
            "left out, so the page numbering still matches the original."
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
        "inside the Word or PDF edition. Wherever the reader could not make "
        "out a word, the book shows [...] in its place; correct any page "
        "in the viewer below and prepare the files again to have your "
        "wording instead."
    )
    review = _book_review(book)
    if review is None:
        return
    signed_off = _render_review(book, review, sheets=progress.total)
    offer_button = _offer_stored_files(book)
    if offer_button and st.button(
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
                st.error(f"The e-book could not be built: {explain(exc)}")
                return
        st.session_state[_PREPARED_BOOK] = _as_prepared(book, files, source="built")

    prepared = st.session_state.get(_PREPARED_BOOK)
    if (
        not prepared
        or prepared.get("book_id") != str(book["id"])
        or prepared.get("edition") != _BOOK_EXPORT_EDITION
    ):
        return

    # The name is decided at the moment of download, not when the files
    # were built: ticking the box renames them from draft to edition without
    # a rebuild, and unticking it names them a draft again. A book with an
    # unread page is a draft whatever is ticked.
    final = signed_off and not review.draft_only

    def _name(extension: str) -> str:
        return store_adapter.export_filename(
            str(prepared["title"]), extension, signed_off=final
        )

    if signed_off:
        help_text = (
            f"Saved as {_name('docx')} and {_name('pdf')}."
            if final
            else (
                f"Saved as {_name('docx')} and {_name('pdf')}: a draft, "
                "because pages are still unread or were read by an older "
                "reader."
            )
        )
    else:
        help_text = (
            f"Tick “{SIGN_OFF_LABEL}” under “Before you download” first. "
            "The files are not handed over until the notes have been read."
        )

    # Word is the edition the owner works in. The book's author revises it
    # for the next edition, and a PDF cannot be edited without retyping it,
    # so the Word file comes first and is the primary button; the PDF is a
    # fixed copy for reading and printing. Both stay behind the same tick
    # and carry the same -draft rule (EL-123).
    st.caption(
        "Revise the book in the Word file. The PDF is a fixed copy for "
        "reading, sharing and printing, and cannot be edited."
    )

    # One edition failing must not take the other down with it. They are
    # built by different machinery — Word names a font and PDF has to embed
    # one — so a server missing a Unicode font can produce a perfect Word
    # book and no PDF, and used to hand over neither (EL-098). They are
    # stacked rather than set side by side, so the order says which is
    # which on a narrow screen too.
    if prepared.get("docx"):
        st.download_button(
            WORD_DOWNLOAD_LABEL,
            data=prepared["docx"],
            file_name=_name("docx"),
            mime=(
                "application/vnd.openxmlformats-officedocument"
                ".wordprocessingml.document"
            ),
            key=f"cloud_download_docx_{book['id']}",
            type="primary",
            width="stretch",
            disabled=not signed_off,
            help=help_text,
        )
    else:
        st.error(
            "The Word edition could not be built: "
            f"{prepared.get('docx_error') or 'no reason was recorded.'}"
        )
    if prepared.get("pdf"):
        st.download_button(
            PDF_DOWNLOAD_LABEL,
            data=prepared["pdf"],
            file_name=_name("pdf"),
            mime="application/pdf",
            key=f"cloud_download_pdf_{book['id']}",
            type="secondary",
            width="stretch",
            disabled=not signed_off,
            help=help_text,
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

    _ensure_correction_columns()
    _show_notice()
    diagnostics = vlm_diagnostics(high_accuracy=True)
    open_book_id = st.session_state.get(_OPEN_BOOK)
    try:
        book = db.get_book(str(open_book_id)) if open_book_id else None
    except Exception as exc:
        st.error(f"The book library did not answer: {explain(exc)}")
        if st.button("Try the book library again", type="primary"):
            st.rerun()
        return
    if book is not None and not _belongs_to_visitor(book):
        # The list only offers the visitor's own books; this is the same
        # rule at the door, so no other way of naming a book opens it.
        book = None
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
            st.error(f"The pipeline could not be reached: {explain(exc)}")
            return
        progress_view.render_book_list(
            books, on_open=_open, on_delete=_delete_book
        )
        return

    header, remove, action = st.columns([4, 1, 1])
    with header:
        st.markdown(f"### {book.get('title') or 'Untitled book'}")
    progress_view.render_delete_control(
        book, on_delete=_delete_book, container=remove, key_prefix="cloud_open"
    )
    with action:
        if st.button("← All books", key="cloud_back", width="stretch"):
            st.session_state.pop(_OPEN_BOOK, None)
            _forget_prepared(str(book["id"]))
            st.session_state.pop(_LAST_FINISHED, None)
            st.session_state.pop(_ADDING_TO.format(book["id"]), None)
            st.session_state.pop(_FILLING.format(book["id"]), None)
            st.rerun()

    status = str(book.get("status") or "")
    adding = bool(st.session_state.get(_ADDING_TO.format(book["id"])))
    filling = bool(st.session_state.get(_FILLING.format(book["id"])))
    if filling and status not in {"failed", "complete", "awaiting_upload"}:
        # The missing files arrived and the book is being planned or read
        # again; the fill panel has done its work. A book still waiting for
        # its upload keeps the panel "Add missing pages" opened (EL-144).
        st.session_state.pop(_FILLING.format(book["id"]), None)
        filling = False

    # The uploader is drawn first and always in the same place, whatever the
    # book's state. That is not a layout preference: this panel is an iframe
    # holding the person's chosen files, and Streamlit destroys an iframe
    # that stops being drawn. Removing it the moment the book's status
    # changed is what cut a 700-file upload off at 82 (EL-097).
    if status == "awaiting_upload":
        _render_upload_step(book, filling=filling)
        st.divider()
    elif adding:
        _render_upload_step(book, continuing=True)
        st.divider()
    elif filling:
        _render_upload_step(book, filling=True)
        st.divider()

    # Once a book is terminal, put the action the person came for above the
    # page-by-page inspection strip. On a long book the download should not
    # be hidden below the viewer after progress reaches 100%.
    incomplete = None
    scores: dict[int, dict] = {}
    if status in {"failed", "complete"}:
        incomplete = (
            None if adding else _render_incomplete_finished_book(book)
        )
        if incomplete is None:
            _render_missing_pages_notice(book)
        if incomplete is None and not adding and st.button(
            "Add more pages to this book",
            key=f"cloud_add_more_{book['id']}",
            help=(
                "For pages that were never photographed, a book "
                "photographed in more than one sitting, or one whose "
                "upload was interrupted. The new pages go in by their "
                "printed page numbers."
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
        if incomplete is None:
            _render_download(book)
            scores = _render_fidelity(book)
        st.divider()

    # A correction changes the book the download would be built from, so a
    # prepared edition is forgotten the moment one is saved or set aside.
    # The finished book is walked in the order the review found — cover
    # first — and "Next page to check" also stops at the sheets whose
    # finished page scored below the line (EL-157).
    review = _known_review(book)
    # The book-ready PDF, when the page has one, so each sheet is shown as
    # the finished book sets it beside its photograph (EL-160). Only a
    # finished book has one; a book being read is handed nothing and its
    # strip is drawn as before, with nothing rendered on the poll.
    finished = (
        _finished_copy(book)
        if status in {"failed", "complete"} and incomplete is None
        else None
    )
    progress_view.render_book_dashboard(
        str(book["id"]),
        advance=incomplete is None,
        keep_live=adding or filling,
        on_page_changed=lambda: _on_page_changed(str(book["id"])),
        order=review.order if review is not None else None,
        flagged_pages=_low_scoring(scores),
        finished=finished,
        scores=scores,
        under_counters=(
            _render_reading_currency
            if status in {"failed", "complete"} and incomplete is None
            else None
        ),
    )

    if incomplete is None and str(book.get("status")) in {"failed", "complete"}:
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
                st.error(f"The book could not be restarted: {explain(exc)}")
            else:
                _forget_prepared(str(book["id"]))
                st.rerun()


__all__ = ["USE_DETECTED_NAME", "render"]
