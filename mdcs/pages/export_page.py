from __future__ import annotations

import importlib.util

import streamlit as st

from mdcs.core import ProjectStore
from mdcs.exporters import (
    comparison_report_html,
    pdf_bytes,
    text_bytes,
    word_bytes,
)
from mdcs.layout import LayoutDocument, layout_to_plain_text
from mdcs.review import build_review_segments, text_fingerprint
from mdcs.structured_exports import (
    clean_markdown_bytes,
    formatted_html_bytes,
    formatted_pdf_bytes,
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
    if reviewed_status["exists"] and not reviewed_status["stale"]:
        export_text = store.load_reviewed_manuscript()
        source_name = "Reviewed version"
    else:
        export_text = manuscript_text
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
            f"{len(rough_pages)} page(s) still originate from the rough local "
            "reader and may contain English-looking substitutions for Ghanaian "
            "or phonetic characters."
        )
    if missing_pages:
        st.warning(
            f"{len(missing_pages)} page(s) have no text and are not included."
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

    st.markdown("### Download transcription")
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
    for page in pages:
        document = store.effective_layout(page["id"])
        pending_repairs += sum(
            block.reconstructed and not block.accepted
            for block in document.blocks
        )
        final_document = _final_layout(document)
        if layout_to_plain_text(final_document).strip():
            structured_documents.append(final_document)

    st.markdown("### Download reconstructed book")
    st.caption(
        "These copies keep headings, paragraphs, special passages, and "
        "footnotes in their book-like layout."
    )
    if pending_repairs:
        st.info(
            f"{pending_repairs} reconstructed fragment(s) are still waiting "
            "for approval and will not be included in these downloads."
        )
    payloads = tuple(
        document.model_dump_json() for document in structured_documents
    )
    html_column, markdown_column, book_pdf_column = st.columns(3)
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
