"""E-Book Studio: a hard-copy book in, a finished e-book out.

This page is the whole of the app's second side. It is not manuscript
revival — no comparison, no published edition, no decisions about wording.
A person photographs a hard-copy book, uploads the pictures, and downloads
an e-book that mirrors the original.

The page walks one path with no detours: upload every photograph of the
book, let the high-accuracy AI reader work through them (in the background
for big books, so nothing is lost to a browser refresh), let the analysis
order and number the pages the way the original is numbered, then preview
the whole assembled book — title page, freshly generated contents, every
page — fix anything that needs fixing, and download the e-book as Word
or PDF.

Book photographs live in their own batch (kind ``complete_book``), so an
e-book never mixes into the manuscript-comparison workflow.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from mdcs.background_reading import (
    background_read_status,
    dismiss_background_read,
    start_background_read,
    stop_background_read,
)
from mdcs.complete_book import (
    NOTICE_HANDLED,
    NOTICE_RECORD,
    Notice,
    new_book_description,
    new_book_name,
    BOOK_BATCH_KIND,
    KIND_AUTO,
    KIND_BACK_COVER,
    KIND_BLANK,
    KIND_COPYRIGHT,
    KIND_FRONT_COVER,
    KIND_PAGE,
    KIND_TITLE,
    KIND_TOC,
    NUMBER_ESTIMATED,
    NUMBER_OVERRIDE,
    NUMBER_PRINTED,
    NUMBER_ROMAN,
    BookDraft,
    BookPageEntry,
    build_book_draft,
    load_book_settings,
    pages_fingerprint,
    save_book_settings,
)
from mdcs.complete_book_export import (
    book_filename,
    complete_book_docx_bytes,
    complete_book_pdf_bytes,
)
from mdcs import batch_admin
from mdcs.core import PRODUCT_EBOOK, ProjectStore
from mdcs.intake import count_pages
from mdcs.cost import (
    RATES_RECORDED_ON,
    estimate_run,
    format_cost_range,
    format_duration,
    format_time_range,
    measure_token_shape,
)
from mdcs.layout import ACCURATE_AI_PROVIDERS
from mdcs.reading import (
    default_reading_settings,
    pages_needing_reading,
    read_pages,
)
from mdcs.sequencing import propose_store_sequence
from mdcs.vlm import vlm_diagnostics

#: Reading runs bigger than this leave the script thread and run detached,
#: mirroring Import & Review, so a rerun cannot strand a half-read book.
BACKGROUND_READ_THRESHOLD = 8
#: Page previews are shown in groups so a 300-page book stays responsive.
PREVIEW_GROUP_SIZE = 20
BACKGROUND_CHANNEL = "ebook"
# Bumped whenever the finished files would come out differently, so a
# session that built them under the old rules does not hand them out.
_BOOK_EXPORT_EDITION = "facsimile-v3"

_NUMBER_SOURCE_LABELS = {
    NUMBER_PRINTED: "printed on the sheet",
    NUMBER_ESTIMATED: "estimated from its neighbours",
    NUMBER_ROMAN: "front matter (roman)",
    NUMBER_OVERRIDE: "set by you",
}

#: What a page is, as shown in the per-page selector. Order matters: it is
#: the order the options appear in.
_KIND_LABELS = {
    KIND_AUTO: "Recognise automatically",
    KIND_FRONT_COVER: "Front cover",
    KIND_BACK_COVER: "Back cover",
    KIND_TITLE: "Title page",
    KIND_COPYRIGHT: "Copyright / publication page",
    KIND_TOC: "Contents page",
    KIND_BLANK: "Blank sheet",
    KIND_PAGE: "Ordinary page",
}


@st.cache_data(show_spinner=False, ttl=300)
def _book_token_shape(
    project_root: str, model: str, page_ids: tuple[str, ...]
):
    """Reuse recent e-book measurements without re-reading every artifact."""
    return measure_token_shape(
        project_root,
        model,
        limit=1_000,
        page_ids=page_ids,
    )


def _render_reading_estimate(
    store: ProjectStore,
    diagnostics: dict[str, Any],
    *,
    batch_id: str,
    suggested_pages: int,
) -> None:
    """Show cost and duration before any page photograph is transmitted."""
    with st.expander("Plan the reading · cost and time", expanded=True):
        planned_pages = int(
            st.number_input(
                "How many pages will be read?",
                min_value=1,
                # A book is whatever length it is. This ceiling exists only
                # to catch a typo, not to say how long a book may be.
                max_value=20_000,
                value=max(1, min(int(suggested_pages), 5_000)),
                step=1,
                key=f"book_estimate_pages_{batch_id}",
                help=(
                    "Use the number of page photographs, including covers "
                    "and front matter. This calculation sends nothing."
                ),
            )
        )
        model = str(diagnostics.get("model") or "")
        book_page_ids = tuple(
            sorted(
                page["id"]
                for book in _book_batches(store)
                for page in store.pages(book["id"])
            )
        )
        shape = _book_token_shape(str(store.root), model, book_page_ids)
        estimate = estimate_run(
            planned_pages,
            model=model,
            workers=6,
            token_shape=shape,
        )

        columns = st.columns(3)
        columns[0].metric("Pages planned", f"{planned_pages:,}")
        if estimate.has_cost:
            columns[1].metric(
                "Typical reading cost",
                f"${estimate.typical_cost:,.2f}",
                help=(
                    "API balance estimate, not an invoice. Dense pages and "
                    "retries can cost more."
                ),
            )
        else:
            columns[1].metric("Typical reading cost", "Not available")
        columns[2].metric(
            "Typical reading time",
            format_duration(estimate.typical_seconds),
            help="Six pages are read concurrently during a large run.",
        )
        st.caption(
            f"Cost: {format_cost_range(estimate)}. Time: "
            f"{format_time_range(estimate)}. Keep at least the top of the "
            "cost range available so a dense page or retry cannot stop the "
            "book halfway through."
        )
        evidence = (
            f"{shape.sample_size} saved e-book page readings"
            if shape.source == "measured"
            else "the conservative MDCS pilot default"
        )
        st.caption(
            f"Basis: {evidence}; six parallel readers; price reference "
            f"checked {RATES_RECORDED_ON}. This is a planning estimate. It "
            "does not inspect or transmit the pages."
        )

        cost_line = format_cost_range(estimate)
        time_line = format_time_range(estimate)
        report = "\n".join(
            (
                "# MDCS E-Book Reading Estimate",
                "",
                f"- Pages planned: {planned_pages:,}",
                f"- Estimated API balance: {cost_line}",
                f"- Estimated elapsed time: {time_line}",
                "- Concurrent page readers: 6",
                f"- Evidence: {evidence}",
                f"- Price reference checked: {RATES_RECORDED_ON}",
                "",
                "This is a planning estimate, not an invoice or a promise. "
                "Dense pages, provider rate limits, failed photographs, and "
                "retries can increase cost or elapsed time. No page was "
                "transmitted to produce this report.",
            )
        )
        st.download_button(
            "Download estimate report",
            data=report,
            file_name="mdcs-ebook-reading-estimate.md",
            mime="text/markdown",
            key=f"book_estimate_download_{batch_id}",
        )


def _book_batches(store: ProjectStore) -> list[dict[str, Any]]:
    return store.batches_for_product(PRODUCT_EBOOK)


def _open_batch(batch_id: str) -> None:
    st.session_state["ebook_pending_batch_selection"] = batch_id
    st.rerun()


def _render_book_chooser(store: ProjectStore) -> None:
    """Shown until an e-book batch is active: open an e-book or start one."""
    st.markdown(
        "Bring photographs of every page of a hard-copy book — cover to "
        "cover, in any order, a thousand pages if you have them. Each page "
        "is read at full accuracy, the flow of the book is worked out, the "
        "pages are numbered exactly the way the original is numbered, the "
        "table of contents is rebuilt properly, and you download a "
        "finished e-book as Word or PDF that looks just like the book you "
        "photographed. You preview everything and can fix any page before "
        "downloading."
    )
    books = _book_batches(store)
    if books:
        st.markdown("#### Your e-books")
        # Every e-book says what it holds and when it was started, so a
        # shelf of them can be told apart without opening each one.
        for batch in books:
            page_count = len(store.pages(batch["id"]))
            page_word = "page" if page_count == 1 else "pages"
            with st.container(border=True):
                st.markdown(f"**{batch['name']}**")
                st.caption(
                    batch_admin.describe(
                        store, batch, noun="e-book", page_count=page_count
                    )
                )
                st.caption(
                    f"{page_count} {page_word} · started "
                    f"{batch_admin.format_created(batch)}"
                )
                if st.button(
                    f"📖 Open {batch['name']}",
                    key=f"open_book_{batch['id']}",
                    width="stretch",
                ):
                    store.select_batch_for_product(PRODUCT_EBOOK, batch["id"])
                    _open_batch(batch["id"])
    else:
        st.info(
            "You have no e-books yet. Start one below, then add the "
            "photographs of the book you want as a soft copy."
        )
    if st.button(
        "＋ Start a new e-book",
        key="start_new_book",
        type="primary",
        width="stretch",
    ):
        batch = store.create_batch(
            new_book_name(len(books)),
            kind=BOOK_BATCH_KIND,
            description=new_book_description(),
        )
        _open_batch(batch["id"])


def _read_inline(
    store: ProjectStore, pages: list[dict[str, Any]]
) -> None:
    """Read a small set of pages inside this script run, with progress."""
    progress = st.progress(0.0, text="Preparing the first page…")

    def update(fraction: float, text: str | None = None) -> None:
        progress.progress(
            min(1.0, max(0.0, fraction)), text=text or "Reading pages…"
        )

    result = read_pages(
        store,
        pages,
        default_reading_settings(),
        progress=update,
        workers=4,
    )
    progress.empty()
    if result.accurate_count:
        st.success(
            f"{result.accurate_count} page(s) were read at full accuracy."
        )
    for notice in result.notices:
        st.warning(notice)
    for name, message in result.failures:
        st.error(f"{name}: {message}")


def _render_background_panel(
    store: ProjectStore, status: dict[str, Any]
) -> None:
    pages = store.pages(status.get("batch_id"))
    total = len(pages)
    accurate = sum(
        store.layout_status(page["id"])["provider"] in ACCURATE_AI_PROVIDERS
        for page in pages
    )
    if status["running"]:
        st.info(
            f"The book is being read in the background: {accurate} of "
            f"{total} pages are done. Reading keeps going even if you "
            "close the browser or restart the app — come back any time."
        )
        if total:
            st.progress(accurate / total)
        if status.get("log_tail"):
            with st.expander("Reading progress log"):
                st.code("\n".join(status["log_tail"]), language=None)
        if st.button("Stop reading", key="book_stop_background_read"):
            stop_background_read(store.root, channel=BACKGROUND_CHANNEL)
            st.rerun()
        if st.button("Refresh progress", key="book_refresh_progress"):
            st.rerun()
    else:
        st.success(
            f"The background reading has finished: {accurate} of {total} "
            "pages have an accurate reading."
        )
        if accurate < total:
            st.warning(
                f"{total - accurate} page(s) do not have an accurate "
                "reading yet — use “Read the remaining pages” below to "
                "retry them."
            )
        if st.button("Dismiss", key="book_dismiss_background_read"):
            dismiss_background_read(store.root, channel=BACKGROUND_CHANNEL)
            st.rerun()


def _start_reading(store: ProjectStore, batch_id: str) -> None:
    pages = pages_needing_reading(
        store, batch_id=batch_id, scope="not-accurate"
    )
    if not pages:
        st.info("Every page already has an accurate reading.")
        return
    if len(pages) > BACKGROUND_READ_THRESHOLD:
        start_background_read(
            store.root,
            batch_id=batch_id,
            scope="not-accurate",
            channel=BACKGROUND_CHANNEL,
        )
        st.rerun()
        return
    _read_inline(store, pages)


def _auto_arrange(store: ProjectStore, batch_id: str) -> None:
    """Order the pages by their content once per set of photographs.

    Runs only when every page has an accurate reading, so the ordering
    signals (printed numbers, sentence flow) are trustworthy. Manual
    reordering afterwards is never overridden: the fingerprint records
    which set of photographs was already arranged.
    """
    pages = store.pages(batch_id)
    if not pages:
        return
    if any(
        store.layout_status(page["id"])["provider"]
        not in ACCURATE_AI_PROVIDERS
        for page in pages
    ):
        return
    settings = load_book_settings(store, batch_id)
    fingerprint = pages_fingerprint(pages)
    if settings.get("arranged_fingerprint") == fingerprint:
        return
    proposal = propose_store_sequence(store)
    settings["arranged_fingerprint"] = fingerprint
    save_book_settings(store, batch_id, settings)
    if proposal.changed:
        store.set_page_order(proposal.proposed_order)
        st.session_state["complete_book_notice"] = (
            "The pages were arranged by their content: "
            f"{proposal.confident_count} placed confidently, "
            f"{proposal.linked_count} linked by flowing sentences, "
            f"{proposal.uncertain_count} kept at the end for your review."
        )
        st.rerun()


def _save_details(store: ProjectStore, batch_id: str) -> None:
    settings = load_book_settings(store, batch_id)
    settings["title"] = str(
        st.session_state.get(f"book_title_{batch_id}", "")
    ).strip()
    settings["author"] = str(
        st.session_state.get(f"book_author_{batch_id}", "")
    ).strip()
    save_book_settings(store, batch_id, settings)


def _entry_label(entry: BookPageEntry) -> str:
    number = entry.display_number or "·"
    flags = []
    if entry.is_cover:
        flags.append(
            "🖼 front cover" if entry.cover_side == "front" else "🖼 back cover"
        )
    if entry.is_blank:
        flags.append("⬜ blank sheet")
    if entry.is_title_page:
        flags.append("title page")
    if entry.is_copyright_page:
        flags.append("copyright page")
    if entry.is_toc_page:
        flags.append("contents page")
    if entry.chapter_title:
        flags.append(entry.chapter_title[:40])
    detail = " · ".join(flags) if flags else entry.name
    mark = ""
    if entry.excluded:
        mark = " · ⛔ left out"
    elif entry.warnings:
        mark = " · ⚠️"
    return f"{entry.position}. Page {number} — {detail}{mark}"


def _render_page_preview(
    store: ProjectStore,
    batch_id: str,
    entry: BookPageEntry,
) -> None:
    image_column, text_column = st.columns((2, 3), gap="medium")
    with image_column:
        raw_path = store.raw_path(entry.page_id)
        if raw_path.exists():
            st.image(str(raw_path), width="stretch")
        st.caption(entry.name)
        move_left, move_right = st.columns(2)
        with move_left:
            if st.button(
                "↑ Move earlier",
                key=f"book_up_{entry.page_id}",
                width="stretch",
            ):
                store.move_page(entry.page_id, -1)
                st.rerun()
        with move_right:
            if st.button(
                "↓ Move later",
                key=f"book_down_{entry.page_id}",
                width="stretch",
            ):
                store.move_page(entry.page_id, 1)
                st.rerun()
    with text_column:
        for warning in entry.warnings:
            st.warning(warning)
        kinds = dict(load_book_settings(store, batch_id).get("kinds", {}))
        current_kind = str(kinds.get(entry.page_id, KIND_AUTO))
        if current_kind not in _KIND_LABELS:
            current_kind = KIND_AUTO
        kind_keys = list(_KIND_LABELS)
        chosen_label = st.selectbox(
            "This page is",
            list(_KIND_LABELS.values()),
            index=kind_keys.index(current_kind),
            key=f"book_kind_{entry.page_id}",
            help=(
                "Cover wording is typeset without the source photograph, "
                "blank sheets stay blank pages, and everything else keeps "
                "its text — correct the recognition here when it guesses "
                "wrong."
            ),
        )
        chosen_kind = kind_keys[
            list(_KIND_LABELS.values()).index(chosen_label)
        ]
        if chosen_kind != current_kind:
            settings = load_book_settings(store, batch_id)
            kinds = dict(settings.get("kinds", {}))
            if chosen_kind == KIND_AUTO:
                kinds.pop(entry.page_id, None)
            else:
                kinds[entry.page_id] = chosen_kind
            settings["kinds"] = kinds
            save_book_settings(store, batch_id, settings)
            st.rerun()
        if entry.is_cover:
            st.caption(
                "This is the source cover for checking. The finished Word "
                "and PDF files typeset its readable wording and do not "
                "include this photograph."
            )
        if entry.is_blank:
            st.caption(
                "This blank sheet stays a blank page in the soft copy — "
                "in place and counted, like the original."
            )
        if entry.is_copyright_page:
            st.caption(
                "This publication page stays in the front matter without "
                "a running head or visible page number."
            )
        source = _NUMBER_SOURCE_LABELS.get(entry.number_source)
        if entry.display_number and source:
            st.caption(f"Page number {entry.folio_label} — {source}.")
            if entry.folio_note:
                st.caption(entry.folio_note)
        edited = st.text_area(
            "Page text",
            value=entry.plain_text,
            key=f"book_text_{entry.page_id}",
            height=260,
            label_visibility="collapsed",
        )
        save_column, number_column, exclude_column = st.columns((2, 2, 2))
        with save_column:
            if st.button(
                "Save wording",
                key=f"book_save_text_{entry.page_id}",
                width="stretch",
                help=(
                    "Stores your corrected wording for this page. The "
                    "preview and the downloads use it immediately."
                ),
            ):
                store.save_correction(entry.page_id, edited)
                st.rerun()
        with number_column:
            override = st.text_input(
                "Page number",
                value=entry.display_number,
                key=f"book_number_{entry.page_id}",
                label_visibility="collapsed",
                placeholder="Page number",
            )
            if st.button(
                "Save number",
                key=f"book_save_number_{entry.page_id}",
                width="stretch",
                help=(
                    "Sets the page number the soft copy shows for this "
                    "page, exactly as you type it."
                ),
            ):
                settings = load_book_settings(store, batch_id)
                numbers = dict(settings.get("numbers", {}))
                if override.strip():
                    numbers[entry.page_id] = override.strip()
                else:
                    numbers.pop(entry.page_id, None)
                settings["numbers"] = numbers
                save_book_settings(store, batch_id, settings)
                st.rerun()
        with exclude_column:
            excluded = st.checkbox(
                "Leave out",
                value=entry.excluded,
                key=f"book_exclude_{entry.page_id}",
                help=(
                    "Keeps the photograph but leaves this page out of "
                    "the soft copy — for accidental shots or blank pages."
                ),
            )
            if excluded != entry.excluded:
                settings = load_book_settings(store, batch_id)
                left_out = set(settings.get("excluded", []))
                if excluded:
                    left_out.add(entry.page_id)
                else:
                    left_out.discard(entry.page_id)
                settings["excluded"] = sorted(left_out)
                save_book_settings(store, batch_id, settings)
                st.rerun()


def _render_downloads(
    store: ProjectStore, batch_id: str, draft: BookDraft
) -> None:
    st.markdown("### 4 · Download the e-book")
    st.caption(
        "The finished files are set as a bound book: trade-book pages, "
        "binding margins, readable serif type, chapter openings, running "
        "heads, folios, contents, and footnotes. Word stays editable; PDF "
        "is ready to read, share, or print."
    )
    settings = load_book_settings(store, batch_id)
    regenerate_toc = st.toggle(
        "Rebuild the table of contents",
        value=bool(settings.get("regenerate_toc", True)),
        key="book_regenerate_toc",
        help=(
            "On: the contents page is rebuilt in its place from the "
            "actual chapter headings, so its numbers always match. Off: "
            "the photographed contents page is reproduced word for "
            "word, exactly as provided."
        ),
    )
    if regenerate_toc != bool(settings.get("regenerate_toc", True)):
        settings["regenerate_toc"] = regenerate_toc
        save_book_settings(store, batch_id, settings)
        st.rerun()
    st.caption(
        "The finished edition contains clean typeset pages only. Source "
        "photographs stay in the studio for checking and are not placed in "
        "the Word or PDF download."
    )
    if draft.unread_count or draft.rough_count:
        st.warning(
            "Some pages are not accurately read yet — the downloads "
            "would carry gaps or rough text. Reading the remaining pages "
            "first is recommended."
        )
    if st.button(
        "Prepare the book files",
        key="book_prepare_files",
        type="primary",
        width="stretch",
    ):
        with st.spinner("Binding the soft copy…"):
            files: dict[str, Any] = {
                "title": draft.title,
                "edition": _BOOK_EXPORT_EDITION,
            }
            try:
                files["docx"] = complete_book_docx_bytes(draft)
            except RuntimeError as exc:
                files["docx_error"] = str(exc)
            try:
                files["pdf"] = complete_book_pdf_bytes(draft)
            except RuntimeError as exc:
                files["pdf_error"] = str(exc)
            st.session_state["complete_book_files"] = files
    files = st.session_state.get("complete_book_files")
    if files and files.get("edition") != _BOOK_EXPORT_EDITION:
        st.session_state.pop("complete_book_files", None)
        files = None
    if not files:
        return
    if files.get("title") != draft.title:
        st.caption(
            "The prepared files used an earlier title — prepare them "
            "again to pick up your latest changes."
        )
    word_column, pdf_column = st.columns(2)
    with word_column:
        if "docx" in files:
            st.download_button(
                "⬇️ Download as Word (.docx)",
                data=files["docx"],
                file_name=book_filename(files["title"], "docx"),
                mime=(
                    "application/vnd.openxmlformats-officedocument"
                    ".wordprocessingml.document"
                ),
                width="stretch",
                key="book_download_docx",
            )
        elif files.get("docx_error"):
            st.error(files["docx_error"])
    with pdf_column:
        if "pdf" in files:
            st.download_button(
                "⬇️ Download as PDF",
                data=files["pdf"],
                file_name=book_filename(files["title"], "pdf"),
                mime="application/pdf",
                width="stretch",
                key="book_download_pdf",
            )
        elif files.get("pdf_error"):
            st.error(files["pdf_error"])


def render(store: ProjectStore) -> None:
    st.title("E-Book Studio")
    st.markdown(
        '<p class="mdcs-subtitle">Turn your hard copy book into an '
        "e-book. Photographs of the book in — a finished, ordered, "
        "numbered e-book out, as Word or PDF. Preview everything and fix "
        "any page before downloading.</p>",
        unsafe_allow_html=True,
    )

    active = store.active_batch()
    if active.get("kind") != BOOK_BATCH_KIND:
        _render_book_chooser(store)
        return
    batch_id = active["id"]

    notice = st.session_state.pop("complete_book_notice", None)
    if notice:
        st.success(notice)

    # 1 · Upload ----------------------------------------------------------
    st.markdown("### 1 · Add the photographs")
    diagnostics = vlm_diagnostics(high_accuracy=True)
    nonce = int(st.session_state.get("complete_book_upload_nonce", 0))
    # No format filter and no list of formats: whatever the person has is
    # what they upload, and mdcs/intake.py works out what is inside it.
    uploads = st.file_uploader(
        "Choose the photographs of the book",
        accept_multiple_files=True,
        key=f"complete_book_uploads_{nonce}",
        help=(
            "Add the whole book at once. The order does not matter — the "
            "analysis arranges the pages by what they say."
        ),
    )
    if diagnostics["ready"]:
        consent = st.checkbox(
            "I authorize accurate reading of this e-book's page "
            "photographs.",
            key="complete_book_ai_consent",
            help=(
                "Reading starts only after you press the button below. "
                "The photographs stay in this e-book batch and the saved "
                "result remains yours to review."
            ),
        )
    else:
        consent = False
        st.error(
            f"{diagnostics['message']} The photographs can still be "
            "added now and read once the AI reader is set up."
        )
    stored_pages = store.pages(batch_id)
    stored_unread = pages_needing_reading(
        store, batch_id=batch_id, scope="not-accurate"
    )
    # One chosen file is not one page: a PDF or a multi-page scan can hold
    # the whole book. Only headers are read, so this stays cheap even for
    # several hundred files.
    chosen_pages = (
        sum(count_pages(upload.name, upload.getvalue()) for upload in uploads)
        if uploads
        else 0
    )
    suggested_pages = (
        chosen_pages + len(stored_unread)
        if uploads
        # With nothing chosen and nothing stored yet there is no page count
        # to work from, so the field opens on a round number the reader
        # replaces with their own. It is a starting point, not a limit.
        else len(stored_unread) or len(stored_pages) or 500
    )
    _render_reading_estimate(
        store,
        diagnostics,
        batch_id=batch_id,
        suggested_pages=suggested_pages,
    )
    reader_status_before_add = background_read_status(
        store.root, channel=BACKGROUND_CHANNEL
    )
    reader_busy = bool(
        reader_status_before_add and reader_status_before_add.get("running")
    )
    reader_busy_elsewhere = bool(
        reader_busy
        and reader_status_before_add.get("batch_id") != batch_id
    )
    if reader_busy_elsewhere:
        st.warning(
            "Another e-book is being read in the background. You can add "
            "these photographs now; their reading can start after that "
            "e-book finishes."
        )
    page_word = "page" if chosen_pages == 1 else "pages"
    add_clicked = st.button(
        (
            f"Add {chosen_pages:,} {page_word} and read the book"
            if uploads
            else "Add photographs and read the book"
        ),
        key="complete_book_add_and_read",
        type="primary",
        width="stretch",
        disabled=not uploads,
    )
    if add_clicked and uploads:
        total = len(uploads)
        progress = st.progress(0.0, text=f"Importing 0 of {total}…")
        added = 0
        skipped = 0
        errors: list[dict[str, str]] = []
        chunk_size = 20
        for start in range(0, total, chunk_size):
            chunk = uploads[start : start + chunk_size]
            result = store.add_uploads(
                (upload.name, upload.getvalue()) for upload in chunk
            )
            added += len(result["added"])
            skipped += len(result["skipped"])
            errors.extend(result["errors"])
            done = min(start + chunk_size, total)
            progress.progress(done / total, text=f"Importing {done} of {total}…")
        progress.empty()
        st.session_state["complete_book_upload_nonce"] = nonce + 1
        st.session_state.pop("complete_book_files", None)
        # One headline, then the detail. A book is hundreds of pages, so a
        # per-file line for each one would bury the number that matters.
        if added:
            page_word = "page" if added == 1 else "pages"
            st.success(f"{added:,} {page_word} added to this e-book.")
        if skipped:
            st.info(
                f"{skipped:,} page(s) were already in this e-book and were "
                "not added again."
            )
        if errors:
            trouble = "file" if len(errors) == 1 else "files"
            st.warning(
                f"{len(errors)} {trouble} held no pages and were left out. "
                "Everything else was added."
            )
            with st.expander(f"Which {trouble}"):
                for error in errors:
                    st.markdown(f"**{error['name']}** — {error['error']}")
        if consent and diagnostics["ready"] and not reader_busy:
            # Big books hand off to a detached background run (which
            # reruns immediately); small ones read right here so their
            # results stay visible.
            _start_reading(store, batch_id)
        elif added:
            st.info(
                "Reading has not started yet — use the reading control "
                "when the reader is available and authorized."
            )
            st.rerun()

    background_status = background_read_status(
        store.root, channel=BACKGROUND_CHANNEL
    )
    if background_status is not None and background_status.get(
        "batch_id"
    ) == batch_id:
        _render_background_panel(store, background_status)

    pages = store.pages(batch_id)
    if not pages:
        st.caption("The book has no photographs yet — add them above.")
        return

    # 2 · Read ------------------------------------------------------------
    unread = pages_needing_reading(
        store, batch_id=batch_id, scope="not-accurate"
    )
    background_running = bool(
        background_status
        and background_status.get("running")
        and background_status.get("batch_id") == batch_id
    )
    another_book_running = bool(
        background_status
        and background_status.get("running")
        and background_status.get("batch_id") != batch_id
    )
    st.markdown("### 2 · Reading")
    read_count = len(pages) - len(unread)
    st.caption(
        f"{read_count} of {len(pages)} pages have a full-accuracy reading."
    )
    if unread and not background_running:
        if st.button(
            f"Read the remaining {len(unread)} page(s) accurately",
            key="complete_book_read_remaining",
            width="stretch",
            disabled=(
                not (diagnostics["ready"] and consent)
                or another_book_running
            ),
            help=(
                "Runs the full-accuracy AI reading for every page that "
                "does not have one yet. Tick the consent box above first."
            ),
        ):
            _start_reading(store, batch_id)

    if unread or background_running:
        st.info(
            "The preview below fills in as pages are read. Come back to "
            "this section once reading has finished for the final result."
        )

    # 3 · Understand, preview, fix ---------------------------------------
    _auto_arrange(store, batch_id)
    draft = build_book_draft(store, batch_id)

    st.markdown("### 3 · Preview the book and fix anything")
    settings = load_book_settings(store, batch_id)
    detail_columns = st.columns(2)
    with detail_columns[0]:
        st.text_input(
            "Book title",
            value=settings.get("title") or draft.title,
            key=f"book_title_{batch_id}",
            on_change=_save_details,
            args=(store, batch_id),
        )
    with detail_columns[1]:
        st.text_input(
            "Author (optional)",
            value=settings.get("author") or draft.author,
            key=f"book_author_{batch_id}",
            on_change=_save_details,
            args=(store, batch_id),
        )

    metric_columns = st.columns(4)
    metric_columns[0].metric("Pages", len(draft.included_entries))
    metric_columns[1].metric("Chapters", draft.chapter_count)
    metric_columns[2].metric(
        "Numbered from the original",
        sum(
            entry.number_source == NUMBER_PRINTED
            for entry in draft.included_entries
        ),
    )
    metric_columns[3].metric("Pages needing attention", draft.attention_count)

    # Weighted as the cloud page weights them: a thing to look at is a
    # warning, a thing already dealt with is information, a count is a
    # caption. One list at one weight made them all read as alarms.
    for message in draft.notices:
        tier = Notice.tier_of(message)
        if tier == NOTICE_HANDLED:
            st.info(message)
        elif tier == NOTICE_RECORD:
            st.caption(message)
        else:
            st.warning(message)

    if st.button(
        "Arrange the pages by their content again",
        key="complete_book_rearrange",
        help=(
            "Re-runs the ordering analysis over every page — useful "
            "after re-reading pages or fixing text. Your manual moves "
            "are replaced by the new proposal."
        ),
    ):
        proposal = propose_store_sequence(store)
        if proposal.changed:
            store.set_page_order(proposal.proposed_order)
            st.session_state["complete_book_notice"] = (
                "The pages were re-arranged by their content: "
                f"{proposal.confident_count} placed confidently, "
                f"{proposal.linked_count} linked by flowing sentences, "
                f"{proposal.uncertain_count} kept at the end for review."
            )
        else:
            st.session_state["complete_book_notice"] = (
                "The pages already sit in the order the analysis proposes."
            )
        st.rerun()

    if draft.toc:
        with st.expander(
            f"Table of contents · {len(draft.toc)} entries", expanded=False
        ):
            st.caption(
                "Generated from the chapter headings found on the pages; "
                "the numbers are the original book's page numbers. It is "
                "rebuilt automatically as you fix pages."
            )
            st.table(
                [
                    {
                        "Heading": (
                            entry.title
                            if entry.level == 1
                            else f"    {entry.title}"
                        ),
                        "Page": entry.display_number or "—",
                    }
                    for entry in draft.toc
                ]
            )

    total_entries = len(draft.entries)
    if total_entries > PREVIEW_GROUP_SIZE:
        group_count = (
            total_entries + PREVIEW_GROUP_SIZE - 1
        ) // PREVIEW_GROUP_SIZE
        group_labels = [
            (
                f"Pages {index * PREVIEW_GROUP_SIZE + 1}–"
                f"{min((index + 1) * PREVIEW_GROUP_SIZE, total_entries)}"
            )
            for index in range(group_count)
        ]
        chosen = st.selectbox(
            "Show pages",
            group_labels,
            key="complete_book_preview_group",
        )
        group_index = group_labels.index(chosen)
        visible = draft.entries[
            group_index
            * PREVIEW_GROUP_SIZE : (group_index + 1)
            * PREVIEW_GROUP_SIZE
        ]
    else:
        visible = draft.entries
    for entry in visible:
        with st.expander(_entry_label(entry)):
            _render_page_preview(store, batch_id, entry)

    st.divider()
    _render_downloads(store, batch_id, draft)
