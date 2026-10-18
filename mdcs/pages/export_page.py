from __future__ import annotations

import importlib.util

import streamlit as st

from mdcs.continuity import build_continuous_book, review_page_order
from mdcs.core import ProjectStore
from mdcs.exporters import (
    comparison_report_html,
    pdf_bytes,
    text_bytes,
    word_bytes,
)
from mdcs.layout import LayoutDocument, layout_to_plain_text
from mdcs.review import build_review_segments, text_fingerprint
from mdcs import scattered
from mdcs.sequencing import (
    CONFIDENT,
    LINKED,
    UNCERTAIN,
    SequencingProposal,
    propose_store_sequence,
)
from mdcs.structured_exports import (
    clean_markdown_bytes,
    formatted_html_bytes,
    formatted_pdf_bytes,
    structured_word_bytes,
)
from mdcs.ui import empty_state, page_header


@st.cache_data(show_spinner=False)
def _make_pdf(text: str, title: str) -> bytes:
    return pdf_bytes(text, title)


@st.cache_data(show_spinner=False)
def _make_word(text: str, title: str) -> bytes:
    return word_bytes(text, title)


def _load_documents(payloads: tuple[str, ...]) -> list[LayoutDocument]:
    return [LayoutDocument.model_validate_json(payload) for payload in payloads]


@st.cache_data(show_spinner=False)
def _make_structured_html(
    payloads: tuple[str, ...],
    title: str,
) -> bytes:
    return formatted_html_bytes(_load_documents(payloads), title)


@st.cache_data(show_spinner=False)
def _make_structured_markdown(
    payloads: tuple[str, ...],
    title: str,
) -> bytes:
    return clean_markdown_bytes(_load_documents(payloads), title)


@st.cache_data(show_spinner=False)
def _make_structured_pdf(
    payloads: tuple[str, ...],
    title: str,
) -> bytes:
    return formatted_pdf_bytes(_load_documents(payloads), title)


@st.cache_data(show_spinner=False)
def _make_structured_word(
    payloads: tuple[str, ...],
    title: str,
) -> bytes:
    return structured_word_bytes(_load_documents(payloads), title)


_PLACEMENT_LABELS = {
    CONFIDENT: "✓ Confident",
    LINKED: "→ Linked by continuity",
    UNCERTAIN: "⚠ Needs manual review",
}


def _render_intelligent_sequencing(
    store: ProjectStore,
    pages: list[dict],
    documents: list[LayoutDocument | None],
    title: str,
    pdf_ready: bool,
    word_ready: bool,
) -> None:
    """The Intelligent Book Sequencing panel and its final-book downloads."""
    st.markdown("### 🧠 Intelligent Book Sequencing")
    st.caption(
        "Reads the cleaned text of every page — its opening and closing "
        "sentences, chapter headings, printed page numbers, and the "
        "published book — and works out the order the pages should be "
        "bound in, instead of trusting the upload order. You review and "
        "correct the proposal before anything is reordered."
    )
    notice = st.session_state.pop("intelligent_sequence_notice", None)
    if notice:
        st.success(notice)
    sequence_key = f"intelligent_sequence_{store.active_batch_id()}"
    if st.button(
        "🧠 Intelligently Sequence Pages",
        type="primary",
        help=(
            "Analyzes what every page actually says and proposes the "
            "reading order. Nothing changes until you apply the proposal."
        ),
    ):
        with st.spinner(
            "Reading every page and matching it against the published book…"
        ):
            st.session_state[sequence_key] = propose_store_sequence(store)
    proposal = st.session_state.get(sequence_key)
    if isinstance(proposal, SequencingProposal) and (
        set(proposal.proposed_order) != {page["id"] for page in pages}
    ):
        # Pages were added or removed after the analysis ran.
        st.session_state.pop(sequence_key, None)
        proposal = None
    if not isinstance(proposal, SequencingProposal):
        return

    if not proposal.reference_used:
        st.info(
            "No published reference text is loaded (or too few pages match "
            "it), so this proposal relies on printed page numbers and "
            "sentence continuity alone. Adding the published book in "
            "Compare & Review makes the sequencing much stronger."
        )
    summary = st.columns(3)
    summary[0].metric("Confident", proposal.confident_count)
    summary[1].metric("Linked by continuity", proposal.linked_count)
    summary[2].metric("Needs manual review", proposal.uncertain_count)
    uncertain_names = [
        placement.page_name
        for placement in proposal.placements
        if placement.confidence == UNCERTAIN
    ]
    if uncertain_names:
        st.warning(
            f"{len(uncertain_names)} page(s) could not be placed with "
            "confidence and sit together at the end of the proposal for "
            f"manual review: {', '.join(uncertain_names)}. Type the right "
            "position into the Position column below to place them."
        )

    st.caption(
        "Every page is listed in its proposed reading order, with the "
        "evidence behind its position. To correct the proposal, edit the "
        "Position column — pages are bound in Position order."
    )
    rows = [
        {
            "Position": placement.proposed_position,
            "Page": placement.page_name,
            "Placement": _PLACEMENT_LABELS[placement.confidence],
            "Opens with": placement.opens_with,
            "Ends with": placement.ends_with,
            "Why it sits here": "; ".join(placement.signals),
        }
        for placement in proposal.placements
    ]
    edited = st.data_editor(
        rows,
        column_config={
            "Position": st.column_config.NumberColumn(
                "Position", min_value=1, step=1
            ),
        },
        disabled=[
            "Page",
            "Placement",
            "Opens with",
            "Ends with",
            "Why it sits here",
        ],
        hide_index=True,
        width="stretch",
        key=f"intelligent_sequence_editor_{store.active_batch_id()}",
    )

    def _position(row: dict, fallback: int) -> float:
        try:
            return float(row.get("Position"))
        except (TypeError, ValueError):
            return float(fallback)

    keyed = sorted(
        zip(edited, proposal.placements),
        key=lambda item: (
            _position(item[0], item[1].proposed_position),
            item[1].proposed_position,
        ),
    )
    corrected_order = [placement.page_id for _, placement in keyed]
    current_order = [page["id"] for page in pages]

    if corrected_order != current_order:
        if st.button(
            "Apply this sequence to the batch",
            help=(
                "Reorders the whole batch to the sequence above. Review, "
                "comparison, and every download then follow it. Nothing "
                "else about the pages changes."
            ),
        ):
            try:
                store.set_page_order(corrected_order)
            except ValueError:
                st.error(
                    "The batch changed while the proposal was open. Run "
                    "Intelligently Sequence Pages again."
                )
            else:
                st.session_state.pop(sequence_key, None)
                st.session_state.pop("page_alignment_cache", None)
                st.session_state["intelligent_sequence_notice"] = (
                    "The batch now follows the intelligent sequence."
                )
                st.rerun()
    else:
        st.success(
            "The batch already follows this sequence."
            + (
                " The flagged pages still deserve a manual check."
                if uncertain_names
                else ""
            )
        )

    st.markdown("#### 📖 Intelligent Sequenced Final Book")
    caption = (
        "Bound in the intelligent sequence shown above, including any "
        "corrections typed into the Position column: pages are connected "
        "into one continuous text, and paragraphs that continue across a "
        "page break are joined."
    )
    if uncertain_names:
        caption += (
            " Pages flagged for manual review are included at the end "
            "until they are placed."
        )
    st.caption(caption)
    page_by_id = {page["id"]: page for page in pages}
    document_by_id = {
        page["id"]: document for page, document in zip(pages, documents)
    }
    ordered_pages = [page_by_id[page_id] for page_id in corrected_order]
    ordered_documents = [
        document_by_id[page_id] for page_id in corrected_order
    ]
    sequenced_book = build_continuous_book(ordered_pages, ordered_documents)
    if not sequenced_book.text.strip():
        st.info(
            "None of the sequenced pages have readable text yet, so there "
            "is no final book to download."
        )
        return
    if sequenced_book.joins:
        st.caption(
            f"{len(sequenced_book.joins)} paragraph(s) that continue "
            "across a page break were joined so the book reads smoothly."
        )
    sequenced_title = f"{title} — Intelligent Sequence"
    word_column, pdf_column, txt_column = st.columns(3)
    if word_ready:
        word_column.download_button(
            "📖 Sequenced Final Book (Word)",
            _make_word(sequenced_book.text, sequenced_title),
            file_name="mdcs-intelligent-sequenced-book.docx",
            mime=(
                "application/vnd.openxmlformats-officedocument."
                "wordprocessingml.document"
            ),
            type="primary",
            width="stretch",
        )
    else:
        word_column.button(
            "📖 Sequenced Final Book (Word)",
            disabled=True,
            width="stretch",
        )
    if pdf_ready:
        pdf_column.download_button(
            "📖 Sequenced Final Book (PDF)",
            _make_pdf(sequenced_book.text, sequenced_title),
            file_name="mdcs-intelligent-sequenced-book.pdf",
            mime="application/pdf",
            type="primary",
            width="stretch",
        )
    else:
        pdf_column.button(
            "📖 Sequenced Final Book (PDF)",
            disabled=True,
            width="stretch",
        )
    txt_column.download_button(
        "📖 Sequenced Final Book (TXT)",
        text_bytes(sequenced_book.text),
        file_name="mdcs-intelligent-sequenced-book.txt",
        mime="text/plain",
        type="primary",
        width="stretch",
    )


def _render_scattered_letters(
    store: ProjectStore,
    title: str,
    pdf_ready: bool,
    word_ready: bool,
) -> None:
    """Downloads for the main book with the found sheets slotted in."""
    st.markdown("### 📄 Scattered letters")
    st.caption(
        "The complete main book with every found sheet inserted at its "
        "placed position. Split words at the seams are joined back "
        "together, and each sheet keeps its exact Twi text and styling."
    )
    proposal = scattered.load_placements(store)
    if proposal is None:
        st.info(
            "No placements are saved yet. In Import & Review, open the "
            "scattered sheets workspace, read the main book and the sheet "
            "photos, then select “Find placements”."
        )
        return
    book_pages = scattered.load_book_pages(store)
    if not any(page.text for page in book_pages):
        st.info(
            "The main book has no readable pages yet — read it in "
            "Import & Review first."
        )
        return
    stale_reasons = scattered.placements_stale(store, proposal)
    if stale_reasons:
        st.warning(
            "The saved placements may be out of date: "
            + "; ".join(stale_reasons)
            + ". Run “Find placements” again in Import & Review to "
            "refresh them before downloading."
        )
    summary = st.columns(3)
    summary[0].metric("Sheets placed", proposal.placed_count)
    summary[1].metric("Duplicates", proposal.duplicate_count)
    summary[2].metric("Need a decision", proposal.uncertain_count)

    included = proposal.included
    if included:
        st.caption(
            "Included in the book: "
            + "; ".join(
                f"{placement.page_name} — "
                f"{scattered.position_label(placement).lower()}"
                for placement in included
            )
            + "."
        )
    else:
        st.info(
            "No sheets are marked for inclusion yet, so the downloads "
            "below hold the main book alone. Tick “Include in book” in "
            "Import & Review to add a sheet."
        )

    page_ids = {page["id"] for page in store.pages()}
    sheet_texts = {
        placement.page_id: store.effective_text(placement.page_id)
        for placement in proposal.placements
        if placement.page_id in page_ids
    }
    sheet_documents = {
        placement.page_id: _final_layout(
            store.effective_layout(placement.page_id)
        )
        for placement in included
        if placement.page_id in page_ids
        and store.layout_status(placement.page_id)["has_reading"]
    }
    merged_text = scattered.merged_book_text(
        book_pages, proposal, sheet_texts
    )
    merged_documents = scattered.merged_book_documents(
        book_pages,
        proposal,
        sheet_documents,
        created_at=proposal.generated_at,
    )
    payloads = tuple(
        document.model_dump_json() for document in merged_documents
    )
    scattered_title = f"{title} — Complete Book"

    txt_column, word_column, pdf_column, report_column = st.columns(4)
    txt_column.download_button(
        "📄 Complete Book (TXT)",
        text_bytes(merged_text),
        file_name="mdcs-complete-book.txt",
        mime="text/plain",
        type="primary",
        width="stretch",
        key="scattered_txt_download",
    )
    if word_ready:
        word_column.download_button(
            "📄 Complete Book (Word)",
            _make_structured_word(payloads, scattered_title),
            file_name="mdcs-complete-book.docx",
            mime=(
                "application/vnd.openxmlformats-officedocument"
                ".wordprocessingml.document"
            ),
            type="primary",
            width="stretch",
            key="scattered_word_download",
        )
    else:
        word_column.button(
            "📄 Complete Book (Word)",
            disabled=True,
            width="stretch",
            key="scattered_word_disabled",
        )
    if pdf_ready:
        pdf_column.download_button(
            "📄 Complete Book (PDF)",
            _make_structured_pdf(payloads, scattered_title),
            file_name="mdcs-complete-book.pdf",
            mime="application/pdf",
            type="primary",
            width="stretch",
            key="scattered_pdf_download",
        )
    else:
        pdf_column.button(
            "📄 Complete Book (PDF)",
            disabled=True,
            width="stretch",
            key="scattered_pdf_disabled",
        )
    report_column.download_button(
        "🧾 Placement report (HTML)",
        scattered.placement_report_html(
            proposal, book_pages, sheet_texts, title
        ).encode("utf-8"),
        file_name="mdcs-scattered-placements.html",
        mime="text/html",
        width="stretch",
        key="scattered_report_download",
    )
    with st.expander("Preview the complete book text"):
        st.text(merged_text[:30_000])


def _render_finished_downloads(
    store: ProjectStore, title: str, *, pdf_ready: bool, word_ready: bool
) -> None:
    """The finished pages of the active batch, as PDF and as Word.

    Built by the same planner Import & Review shows them with, and only
    when asked for: a batch of hundreds of pages takes seconds to set.
    """
    from mdcs import finished_page
    from mdcs.complete_book_export import book_filename

    pdf_column, word_column, photo_column = st.columns(3)
    finished_pdf: bytes | None = None
    searchable_pdf: bytes | None = None
    try:
        if pdf_ready:
            copy = finished_page.build_finished_batch(store)
            finished_pdf = copy.pdf
            pdf_column.download_button(
                "Download finished pages (PDF)",
                copy.pdf,
                file_name=book_filename(title, "pdf"),
                mime="application/pdf",
                type="primary",
                width="stretch",
            )
            searchable_pdf = _searchable_photographs_pdf(store, copy.stamp)
            photo_column.download_button(
                "Download searchable photographs (PDF)",
                searchable_pdf,
                file_name=book_filename(f"{title} — photographs", "pdf"),
                mime="application/pdf",
                type="primary",
                width="stretch",
                help=(
                    "Every photograph as a page, with the reading hidden "
                    "under it so the text can be selected and searched."
                ),
            )
        else:
            pdf_column.button("Download finished pages (PDF)", disabled=True, width="stretch")
            photo_column.button(
                "Download searchable photographs (PDF)", disabled=True, width="stretch"
            )
        if word_ready:
            word_column.download_button(
                "Download finished pages (Word)",
                finished_page.finished_docx(store),
                file_name=book_filename(title, "docx"),
                mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                type="primary",
                width="stretch",
            )
        else:
            word_column.button("Download finished pages (Word)", disabled=True, width="stretch")
    except Exception as error:  # noqa: BLE001 - the other downloads stay available
        st.warning(
            "The finished pages could not be built from this batch's "
            f"readings ({type(error).__name__}). The copies below are still available."
        )
    _render_deposit(store, title, finished_pdf=finished_pdf, searchable_pdf=searchable_pdf)


def _searchable_photographs_pdf(store: ProjectStore, stamp: str) -> bytes:
    """The photographs with the reading under them, built once per state
    of the batch: the photographs are re-encoded, which takes a moment a
    page, so the copy is kept in the session until a reading changes."""
    from mdcs.complete_book import build_book_draft
    from mdcs.deposit import load_deposit_metadata
    from mdcs.text_under_image import text_under_image_pdf_bytes

    batch_id = store.active_batch_id()
    metadata = load_deposit_metadata(store, batch_id)
    key = ("searchable_photographs", batch_id, stamp, repr(metadata))
    cached = st.session_state.get("export_searchable_photographs")
    if cached and cached[0] == key:
        return cached[1]
    pdf = text_under_image_pdf_bytes(build_book_draft(store, batch_id), store, metadata=metadata)
    st.session_state["export_searchable_photographs"] = (key, pdf)
    return pdf


def _render_deposit(
    store: ProjectStore,
    title: str,
    *,
    finished_pdf: bytes | None,
    searchable_pdf: bytes | None,
) -> None:
    """Describe the batch for a repository and pack it for deposit.

    The description is saved with the batch's book settings; the package
    is a DSpace Simple Archive Format zip of the searchable photographs,
    the finished pages, ``dublin_core.xml``, an ALTO file per page and a
    ``mets.xml`` (``mdcs.alto``).
    """
    from mdcs.complete_book import build_book_draft
    from mdcs.complete_book_export import book_filename
    from mdcs.deposit import (
        DepositMetadata,
        deposit_package_with_alto,
        load_deposit_metadata,
        save_deposit_metadata,
        split_list,
    )

    batch_id = store.active_batch_id()
    with st.expander("Describe this batch for a repository", expanded=False):
        st.caption(
            "What the repository's item page will say about this batch — "
            "the title, who made it, when, and what it is about. Names "
            "and subjects are separated by commas."
        )
        saved = load_deposit_metadata(store, batch_id)
        current = saved or DepositMetadata.from_draft(build_book_draft(store, batch_id))
        prefix = f"deposit_{batch_id}_"
        left, right = st.columns(2)
        form_title = left.text_input("Title", value=current.title, key=f"{prefix}title")
        creators = right.text_input(
            "Creators", value=", ".join(current.creators), key=f"{prefix}creators"
        )
        date_issued = left.text_input(
            "Date issued", value=current.date_issued, key=f"{prefix}date",
            placeholder="YYYY or YYYY-MM-DD",
        )
        language = right.text_input(
            "Language (ISO code)", value=current.language, key=f"{prefix}language"
        )
        subjects = st.text_input(
            "Subjects", value=", ".join(current.subjects), key=f"{prefix}subjects"
        )
        description = st.text_area(
            "Description (abstract)", value=current.description, key=f"{prefix}description"
        )
        kind = left.text_input("Type", value=current.type, key=f"{prefix}type")
        publisher = right.text_input(
            "Publisher", value=current.publisher, key=f"{prefix}publisher"
        )
        rights = left.text_input("Rights", value=current.rights, key=f"{prefix}rights")
        identifier = right.text_input(
            "Identifier", value=current.identifier, key=f"{prefix}identifier"
        )
        typed = DepositMetadata(
            title=form_title.strip(),
            creators=split_list(creators),
            date_issued=date_issued.strip(),
            language=language.strip(),
            subjects=split_list(subjects),
            description=description.strip(),
            type=kind.strip(),
            publisher=publisher.strip(),
            rights=rights.strip(),
            identifier=identifier.strip(),
        )
        save_column, package_column = st.columns(2)
        if save_column.button("Save description", key=f"{prefix}save", width="stretch"):
            save_deposit_metadata(store, batch_id, typed)
            st.success("The description is saved with this batch.")
        if finished_pdf is not None and searchable_pdf is not None:
            photographs_name = book_filename(f"{title} — photographs", "pdf")
            files = {
                photographs_name: searchable_pdf,
                book_filename(title, "pdf"): finished_pdf,
            }
            package_column.download_button(
                "Download repository package (zip)",
                deposit_package_with_alto(
                    typed,
                    files,
                    draft=build_book_draft(store, batch_id),
                    store_or_image_path_for=store,
                    batch_id=batch_id,
                    primary=photographs_name,
                ),
                file_name=book_filename(f"{title} — repository package", "zip"),
                mime="application/zip",
                width="stretch",
                help=(
                    "A DSpace Simple Archive Format item: the searchable "
                    "photographs, the finished pages, dublin_core.xml, the "
                    "reading of every page as ALTO and a METS file."
                ),
            )
        else:
            package_column.button(
                "Download repository package (zip)", disabled=True, width="stretch"
            )


def _final_layout(document: LayoutDocument) -> LayoutDocument:
    """Exclude repair suggestions that the reviewer has not accepted."""
    return document.model_copy(
        update={
            "blocks": [
                block
                for block in document.blocks
                if not block.reconstructed or block.accepted
            ]
        }
    )


def render(store: ProjectStore) -> None:
    page_header(
        "Export",
        "Download the latest manuscript transcription and its comparison record.",
    )
    manuscript_text, missing_pages = store.compile_manuscript()
    pages = store.pages()
    missing_page_ids = set(missing_pages)
    unchecked_pages = [
        page
        for page in pages
        if (
            page["id"] not in missing_page_ids
            and not store.is_page_source_checked(page["id"])
        )
    ]
    rough_pages = [
        page
        for page in pages
        if (
            page["id"] not in missing_page_ids
            and store.layout_status(page["id"])["provider"] == "local_tesseract"
            and not store.is_page_source_checked(page["id"])
        )
    ]
    if not manuscript_text.strip():
        empty_state(
            "There is no text to download",
            "Import and read at least one manuscript page first.",
        )
        return

    reference_text = store.load_reference()
    reviewed_status = store.reviewed_manuscript_status(
        manuscript_text,
        reference_text,
    )
    documents = [
        store.effective_layout(page["id"])
        if store.layout_status(page["id"])["has_reading"]
        else None
        for page in pages
    ]
    continuous_book = build_continuous_book(pages, documents)
    order_review = review_page_order(pages, documents)
    if reviewed_status["exists"] and not reviewed_status["stale"]:
        export_text = store.load_reviewed_manuscript()
        source_name = "Reviewed version"
    else:
        # The continuous compilation connects the pages in order, removes
        # printed page numbers and repeated running headers from the flow,
        # joins paragraphs that continue across a page break, and gathers
        # footnotes as endnotes — one readable book instead of a stack of
        # page fragments.
        export_text = continuous_book.text or manuscript_text
        source_name = (
            "Source-checked pages"
            if not unchecked_pages
            else "Draft transcription"
        )

    if reviewed_status["exists"] and reviewed_status["stale"]:
        st.warning(
            "The saved comparison review is out of date because the manuscript "
            "or published text changed. Downloads will use the latest cleaned page text."
        )
    if unchecked_pages:
        st.warning(
            f"{len(unchecked_pages)} page(s) are not source-checked. Downloads "
            "are drafts until every word and symbol is checked against the "
            "photograph."
        )
    if rough_pages:
        st.error(
            f"{len(rough_pages)} page(s) still originate from the retired "
            "offline reader and may contain English-looking substitutions "
            "for Ghanaian or phonetic characters. Re-read them with AI in "
            "Import & Review."
        )
    if order_review.out_of_sequence_ids:
        st.warning(
            f"{len(order_review.out_of_sequence_ids)} page(s) carry printed "
            "page numbers that break the current batch order, so the "
            "exported book may not read in the right sequence. In Import & "
            "Review, open Organize or remove pages and use Sort pages by "
            "printed page number, then export again."
        )
    if missing_pages:
        st.warning(
            f"{len(missing_pages)} page(s) have no reading yet and are not "
            "included. Read them in Import & Review — the Read Accurately "
            "with AI button processes every waiting page — so the whole "
            "batch can be exported as one book."
        )

    title = st.text_input(
        "Manuscript title",
        value="Digitized Manuscript",
        key="export_title",
    )
    summary = st.columns(3)
    summary[0].metric("Version", source_name)
    summary[1].metric("Pages Included", len(pages) - len(missing_pages))
    summary[2].metric("Words", len(export_text.split()))

    pdf_ready = importlib.util.find_spec("reportlab") is not None
    word_ready = importlib.util.find_spec("docx") is not None
    if not pdf_ready or not word_ready:
        st.error(
            "PDF and Word downloads need one final setup step. "
            "TXT is still available."
        )

    _render_intelligent_sequencing(
        store, pages, documents, title, pdf_ready, word_ready
    )

    if scattered.is_scattered_batch(store.active_batch()):
        _render_scattered_letters(store, title, pdf_ready, word_ready)

    st.markdown("### Download transcription")
    if source_name != "Reviewed version":
        st.caption(
            "Pages are connected in order into one continuous text: "
            "printed page numbers and repeated running headers are left "
            "out of the flow, and footnotes are gathered at the end."
        )
        if continuous_book.joins:
            st.caption(
                f"{len(continuous_book.joins)} paragraph(s) that continue "
                "across a page break were joined so the book reads "
                "smoothly from page to page."
            )
    txt_column, pdf_column, word_column = st.columns(3)
    txt_column.download_button(
        "Download as TXT",
        text_bytes(export_text),
        file_name="mdcs-manuscript.txt",
        mime="text/plain",
        type="primary",
        width="stretch",
    )
    if pdf_ready:
        pdf_column.download_button(
            "Download as PDF",
            _make_pdf(export_text, title),
            file_name="mdcs-manuscript.pdf",
            mime="application/pdf",
            type="primary",
            width="stretch",
        )
    else:
        pdf_column.button("Download as PDF", disabled=True, width="stretch")
    if word_ready:
        word_column.download_button(
            "Download as Word",
            _make_word(export_text, title),
            file_name="mdcs-manuscript.docx",
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            type="primary",
            width="stretch",
        )
    else:
        word_column.button("Download as Word", disabled=True, width="stretch")

    structured_documents = []
    pending_repairs = 0
    for document in documents:
        if document is None:
            continue
        pending_repairs += sum(
            block.reconstructed and not block.accepted
            for block in document.blocks
        )
        final_document = _final_layout(document)
        if layout_to_plain_text(final_document).strip():
            structured_documents.append(final_document)

    st.markdown("### Download the finished pages")
    st.caption(
        "Each page set like its photograph — the book's own type size and "
        "leading, every block where the photograph has it, and every "
        "printed line at its own place when the reading carries its lines. "
        "This is the page shown under Finished page in Import & Review."
    )
    _render_finished_downloads(store, title, pdf_ready=pdf_ready, word_ready=word_ready)

    st.markdown("### Download reconstructed book")
    st.caption(
        "These copies keep headings, paragraphs, special passages, and "
        "footnotes in their book-like layout. The Word and PDF copies "
        "mirror each photographed page — one image per page, with its "
        "footnotes at the bottom of that same page."
    )
    if pending_repairs:
        st.info(
            f"{pending_repairs} reconstructed fragment(s) are still waiting "
            "for approval and will not be included in these downloads."
        )
    payloads = tuple(
        document.model_dump_json() for document in structured_documents
    )
    html_column, markdown_column, book_pdf_column, book_word_column = st.columns(4)
    html_column.download_button(
        "Download Formatted HTML",
        _make_structured_html(payloads, title),
        file_name="mdcs-reconstructed-book.html",
        mime="text/html",
        type="primary",
        width="stretch",
    )
    markdown_column.download_button(
        "Download Clean Markdown",
        _make_structured_markdown(payloads, title),
        file_name="mdcs-reconstructed-book.md",
        mime="text/markdown",
        type="primary",
        width="stretch",
    )
    if pdf_ready:
        book_pdf_column.download_button(
            "Download Book-style PDF",
            _make_structured_pdf(payloads, title),
            file_name="mdcs-reconstructed-book.pdf",
            mime="application/pdf",
            type="primary",
            width="stretch",
        )
    else:
        book_pdf_column.button(
            "Download Book-style PDF",
            disabled=True,
            width="stretch",
        )
    if word_ready:
        book_word_column.download_button(
            "Download Book-style Word",
            _make_structured_word(payloads, title),
            file_name="mdcs-reconstructed-book.docx",
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            type="primary",
            width="stretch",
        )
    else:
        book_word_column.button(
            "Download Book-style Word",
            disabled=True,
            width="stretch",
        )

    st.markdown("### Comparison report")
    artifact = store.load_comparison_review()
    current_comparison_id = text_fingerprint(manuscript_text, reference_text)
    comparison_is_current = bool(
        artifact and artifact.get("comparison_id") == current_comparison_id
    )
    if comparison_is_current and artifact:
        segments = build_review_segments(reference_text, manuscript_text)
        report = comparison_report_html(
            segments,
            artifact.get("decisions", {}),
        )
        st.download_button(
            "Download comparison report",
            report,
            file_name="mdcs-comparison-report.html",
            mime="text/html",
        )
    else:
        stored_report, _ = store.load_comparison()
        if stored_report and artifact:
            st.warning(
                "The existing comparison report is out of date. "
                "Run the comparison again to download a current report."
            )
        else:
            st.info(
                "A comparison report will be available after you compare the manuscript "
                "with the published book."
            )

    with st.expander("Preview the text being downloaded"):
        st.text(export_text[:30_000])
