from __future__ import annotations

import html
import math

import streamlit as st

from mdcs.book_reading import (
    book_read_progress,
    book_read_status,
    clear_book_files,
    dismiss_book_read,
    list_book_uploads,
    save_book_uploads,
    start_book_read,
    stop_book_read,
)
from mdcs.core import (
    ProjectStore,
    ScannedReferenceError,
    compare_texts,
    decode_reference_upload,
)
from mdcs.comparison_export import build_comparison_docx
from mdcs.page_alignment import align_reference_to_pages
from mdcs.reference_reading import scanned_document_page_count
from mdcs.review import (
    ReviewSegment,
    apply_review_decisions,
    build_review_segments,
    pending_segment_ids,
    text_fingerprint,
)
from mdcs.natural_order import natural_sorted
from mdcs.ui import empty_state, page_header


_SHEET_CSS = """
<style>
  /* Every colour here is a theme token. This sheet used to be a fixed
     parchment, pale paper with near-black ink, which is right on the
     cream page and is a white slab in the dark appearance, where it does
     not dim, does not match the panels beside it, and glares. The four
     marks keep their meanings (pending, gone, added, settled) by taking
     the same tinted status surfaces the alerts use, so the text on them
     can stay ordinary body text and read at full contrast either way. */
  .mdcs-sheet-heading {
    font-size:.72rem;font-weight:800;letter-spacing:.08em;
    text-transform:uppercase;color:var(--mdcs-muted);
    margin:0 0 .45rem .15rem;
  }
  .mdcs-sheet {
    background:var(--mdcs-surface);color:var(--mdcs-text);
    border:1px solid var(--mdcs-border);border-radius:.65rem;
    box-shadow:0 2px 10px var(--mdcs-shadow);
    padding:1.25rem 1.45rem;
    min-height:280px;max-height:640px;overflow-y:auto;
    white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.85;
    font-family:"Noto Serif","Charis SIL","Doulos SIL","DejaVu Serif",
      "Arial Unicode MS",serif;
    font-size:.95rem;
  }
  .mdcs-sheet mark.mdcs-pending {
    background:var(--mdcs-warning-tint);color:var(--mdcs-text);
    box-shadow:inset 0 0 0 1px var(--mdcs-warning-edge);
    border-radius:.2rem;
    padding:.06rem .14rem;box-decoration-break:clone;
    -webkit-box-decoration-break:clone;
  }
  .mdcs-sheet del.mdcs-removed {
    background:var(--mdcs-danger-tint);color:var(--mdcs-text);
    text-decoration:line-through;
    text-decoration-color:var(--mdcs-danger);
    border-radius:.2rem;padding:.06rem .1rem;
    box-decoration-break:clone;-webkit-box-decoration-break:clone;
  }
  .mdcs-sheet ins.mdcs-added {
    background:var(--mdcs-success-tint);color:var(--mdcs-text);
    text-decoration:underline;
    text-decoration-color:var(--mdcs-success);
    text-underline-offset:.16em;
    border-radius:.2rem;padding:.06rem .1rem;
    box-decoration-break:clone;-webkit-box-decoration-break:clone;
  }
  .mdcs-sheet span.mdcs-kept {
    text-decoration:underline dotted var(--mdcs-info);
    text-underline-offset:.2em;
  }
  .mdcs-sheet span.mdcs-settled {
    background:var(--mdcs-info-tint);border-radius:.2rem;
    padding:.06rem .1rem;
    box-decoration-break:clone;-webkit-box-decoration-break:clone;
  }
  .mdcs-sheet .mdcs-gap {opacity:.8;font-size:.85em;}
</style>
"""


def _content_key(segment: ReviewSegment) -> tuple[str, str, str]:
    return (
        segment.kind,
        segment.reference_text.strip(),
        segment.manuscript_text.strip(),
    )


def _segment_decision(
    segment: ReviewSegment,
    decisions: dict[str, str] | None,
    decision_lookup: dict[tuple[str, str, str], str] | None,
) -> str | None:
    if decisions:
        choice = decisions.get(segment.id)
        if choice in {"reference", "manuscript"}:
            return choice
    if decision_lookup:
        return decision_lookup.get(_content_key(segment))
    return None


def _manuscript_piece(segment: ReviewSegment, decision: str | None) -> str:
    manuscript = html.escape(segment.manuscript_text)
    reference = html.escape(segment.reference_text)
    if not segment.needs_decision:
        return manuscript
    if decision == "reference":
        parts: list[str] = []
        if segment.manuscript_text:
            parts.append(
                '<del class="mdcs-removed" '
                'title="Manuscript wording replaced with the book’s">'
                f"{manuscript}</del>"
            )
        if segment.reference_text:
            parts.append(
                '<ins class="mdcs-added" '
                'title="Wording brought in from the book">'
                f"{reference}</ins>"
            )
        return "".join(parts)
    if decision == "manuscript":
        if not segment.manuscript_text:
            return ""
        return (
            '<span class="mdcs-kept" '
            'title="Manuscript wording kept after review">'
            f"{manuscript}</span>"
        )
    if not segment.manuscript_text:
        return (
            '<mark class="mdcs-pending mdcs-gap" '
            'title="The book has wording here that the manuscript does not">'
            "⟨the book has extra wording here⟩</mark>"
        )
    return (
        f'<mark class="mdcs-pending" title="Still to review">{manuscript}</mark>'
    )


def _reference_piece(segment: ReviewSegment, decision: str | None) -> str:
    reference = html.escape(segment.reference_text)
    if not segment.needs_decision:
        return reference
    if decision in {"reference", "manuscript"}:
        if not segment.reference_text:
            return ""
        return (
            '<span class="mdcs-settled" title="Already reviewed">'
            f"{reference}</span>"
        )
    if not segment.reference_text:
        return (
            '<mark class="mdcs-pending mdcs-gap" '
            'title="The manuscript has wording here that the book does not">'
            "⟨no wording here in the book⟩</mark>"
        )
    return (
        f'<mark class="mdcs-pending" title="Still to review">{reference}</mark>'
    )


def _sheet_html(
    title: str,
    segments: list[ReviewSegment],
    side: str,
    decisions: dict[str, str] | None = None,
    decision_lookup: dict[tuple[str, str, str], str] | None = None,
) -> str:
    pieces: list[str] = []
    for segment in segments:
        decision = _segment_decision(segment, decisions, decision_lookup)
        pieces.append(
            _manuscript_piece(segment, decision)
            if side == "manuscript"
            else _reference_piece(segment, decision)
        )
    body = "".join(pieces)
    if not body.strip():
        body = html.escape("No wording here")
    return f"""
    {_SHEET_CSS}
    <div class="mdcs-sheet-heading">{html.escape(title)}</div>
    <div class="mdcs-sheet" translate="no">{body}</div>
    """


def _comparison_legend() -> None:
    st.html(
        """
        <style>
          .mdcs-legend {
            display:flex;flex-wrap:wrap;gap:.5rem 1.2rem;
            font-size:.8rem;color:var(--mdcs-muted);
            margin:.1rem 0 .55rem;align-items:center;
          }
          .mdcs-legend > span {white-space:nowrap;}
          /* The same five meanings as the sheet, from the same tokens.
             These were fixed pastels with dark ink, so in the dark
             appearance the legend floated as pale chips on a near-black
             page while the sheet beside it had already changed. */
          .mdcs-chip {
            border-radius:.2rem;padding:.03rem .3rem;
            color:var(--mdcs-text);text-decoration:none;
          }
          .mdcs-chip-pending {
            background:var(--mdcs-warning-tint);
            box-shadow:inset 0 0 0 1px var(--mdcs-warning-edge);
          }
          .mdcs-chip-removed {
            background:var(--mdcs-danger-tint);
            text-decoration:line-through;
            text-decoration-color:var(--mdcs-danger);
          }
          .mdcs-chip-added {
            background:var(--mdcs-success-tint);
            text-decoration:underline;
            text-decoration-color:var(--mdcs-success);
            text-underline-offset:.16em;
          }
          .mdcs-chip-kept {
            background:var(--mdcs-surface);
            text-decoration:underline dotted var(--mdcs-info);
            text-underline-offset:.2em;
          }
          .mdcs-chip-settled {background:var(--mdcs-info-tint);}
        </style>
        <div class="mdcs-legend">
          <span><mark class="mdcs-chip mdcs-chip-pending">wording</mark>
            still to review</span>
          <span><del class="mdcs-chip mdcs-chip-removed">wording</del>
            replaced with the book’s</span>
          <span><ins class="mdcs-chip mdcs-chip-added">wording</ins>
            brought in from the book</span>
          <span><span class="mdcs-chip mdcs-chip-kept">wording</span>
            kept as transcribed</span>
          <span><span class="mdcs-chip mdcs-chip-settled">wording</span>
            book side, already reviewed</span>
        </div>
        """
    )


def _wording_box(label: str, text: str) -> None:
    escaped = html.escape(text.strip() or "No wording here")
    st.html(
        f"""
        <div style="
          background:var(--mdcs-surface-alt);
          border:1px solid var(--mdcs-border);
          border-radius:.65rem;padding:.75rem .85rem;min-height:84px;">
          <div style="font-size:.72rem;font-weight:800;letter-spacing:.07em;
               text-transform:uppercase;color:var(--mdcs-muted);margin-bottom:.35rem;">
            {html.escape(label)}
          </div>
          <div translate="no" style="white-space:pre-wrap;overflow-wrap:anywhere;
               color:var(--mdcs-text);line-height:1.55;
               font-family:'Noto Serif','Charis SIL','Doulos SIL',
               'DejaVu Serif','Arial Unicode MS',serif;">{escaped}</div>
        </div>
        """
    )


@st.cache_data(show_spinner=False, max_entries=64)
def _classify_reference_upload(filename: str, data: bytes) -> dict:
    """Decide how an uploaded reference file should be loaded.

    Returns ``{"kind": "text", "text": …}`` when the file already holds
    text, ``{"kind": "scanned", "page_count": …}`` when it needs the AI
    reader, and ``{"kind": "error", "message": …}`` otherwise.
    """
    try:
        return {
            "kind": "text",
            "text": decode_reference_upload(filename, data),
        }
    except ScannedReferenceError:
        try:
            page_count = scanned_document_page_count(filename, data)
        except ValueError as exc:
            return {"kind": "error", "message": str(exc)}
        return {"kind": "scanned", "page_count": page_count}
    except ValueError as exc:
        return {"kind": "error", "message": str(exc)}


def _reading_minutes(page_count: int) -> str:
    """A friendly AI reading estimate (~12 s per page, six at a time)."""
    minutes = max(1, round(page_count * 12 / 6 / 60))
    return f"about {minutes} minute{'s' if minutes != 1 else ''}"


def _start_book_read(store: ProjectStore) -> None:
    try:
        start_book_read(store.root, batch_id=store.active_batch_id())
    except RuntimeError as exc:
        st.error(str(exc))
        return
    st.rerun()


def _render_book_read_panel(store: ProjectStore, status: dict) -> None:
    """Progress for the AI book reading, straight from disk."""
    progress = book_read_progress(store)
    done = progress["done"] if progress else 0
    total = progress["total"] if progress else 0
    if status["running"]:
        st.info(
            f"MDCS is reading the book with the AI vision service. {done} "
            f"of {total} pages are done so far. Every finished page is "
            "saved immediately, so you can refresh, close the browser, or "
            "shut the computer down; the reading continues (or resumes) "
            "where it stopped."
        )
        if total:
            st.progress(done / total)
        if status.get("log_tail"):
            with st.expander("Reading progress log"):
                st.code("\n".join(status["log_tail"]), language=None)
        if st.button("Stop reading the book", key="stop_book_read"):
            stop_book_read(store.root)
            st.rerun()
        return
    if total and done >= total:
        saved_text = store.load_reference()
        if saved_text.strip() and not st.session_state.get(
            "reference_text", ""
        ).strip():
            st.session_state["reference_text"] = saved_text
        st.success(
            f"The book has been read: all {total} pages now have text, "
            "saved on this computer. The text is in the box below — select "
            "“Compare texts” when you are ready."
        )
        if saved_text.strip() and st.session_state.get(
            "reference_text", ""
        ).strip() != saved_text.strip():
            if st.button(
                "Put the book text in the box below",
                key="load_book_text_into_box",
            ):
                st.session_state["reference_text"] = saved_text
                st.rerun()
        provenance = store.load_reference_provenance() or {}
        failures = provenance.get("failures") or []
        if failures:
            details = "; ".join(
                f"page {entry.get('page_number')}: {entry.get('message')}"
                for entry in failures
                if isinstance(entry, dict)
            )
            st.warning(
                f"{len(failures)} page(s) could not be read and are missing "
                f"from the text. ({details})"
            )
        if st.button("Dismiss", key="dismiss_book_read"):
            dismiss_book_read(store.root)
            st.rerun()
        return
    st.warning(
        f"The book reading stopped partway: {done} of {total} pages have "
        "text. Everything done so far is saved — continue whenever you like."
    )
    if status.get("log_tail"):
        with st.expander("Reading progress log"):
            st.code("\n".join(status["log_tail"]), language=None)
    resume_column, dismiss_column = st.columns([1.6, 1])
    if resume_column.button(
        "Continue reading the book", type="primary", key="resume_book_read"
    ):
        _start_book_read(store)
    if dismiss_column.button("Dismiss", key="dismiss_partial_book_read"):
        dismiss_book_read(store.root)
        st.rerun()


def _render_saved_book(store: ProjectStore) -> None:
    """The book files already saved in MDCS, with resume controls."""
    saved_uploads = list_book_uploads(store)
    if not saved_uploads:
        return
    progress = book_read_progress(store)
    file_word = "file" if len(saved_uploads) == 1 else "files"
    summary = (
        f"{len(saved_uploads)} book {file_word} saved in MDCS: "
        f"{', '.join(path.name for path in saved_uploads)}."
    )
    if progress:
        summary += (
            f" {progress['done']} of {progress['total']} pages have "
            "saved text."
        )
    st.caption(summary)
    unread = (
        progress["total"] - progress["done"] if progress else None
    )
    if unread == 0:
        return
    read_column, clear_column = st.columns([1.6, 1])
    label = (
        "Continue reading the saved book with AI"
        if progress and progress["done"]
        else "Read the saved book with AI"
    )
    if read_column.button(label, type="primary", key="read_saved_book"):
        _start_book_read(store)
    if clear_column.button("Remove the saved book", key="clear_saved_book"):
        clear_book_files(store)
        st.rerun()


def _page_alignments(store: ProjectStore, reference_text: str, state_id: str):
    """Per-page alignments, computed once per comparison and kept in session."""
    cache = st.session_state.get("page_alignment_cache")
    if cache and cache.get("state_id") == state_id:
        return cache["alignments"], cache["pages_by_id"]
    pages = [
        page
        for page in store.pages()
        if store.effective_text(page["id"]).strip()
    ]
    texts = [store.effective_text(page["id"]) for page in pages]
    alignments = align_reference_to_pages(pages, texts, reference_text)
    pages_by_id = {page["id"]: page for page in pages}
    st.session_state["page_alignment_cache"] = {
        "state_id": state_id,
        "alignments": alignments,
        "pages_by_id": pages_by_id,
    }
    return alignments, pages_by_id


def _page_image_path(store: ProjectStore, page: dict):
    cleaned = store.cleaned_image_path(page["id"])
    return cleaned if cleaned.exists() else store.raw_path(page)


def _render_page_by_page(
    store: ProjectStore,
    reference_text: str,
    state_id: str,
    decision_lookup: dict[tuple[str, str, str], str],
) -> None:
    alignments, pages_by_id = _page_alignments(
        store, reference_text, state_id
    )
    if not alignments:
        st.info("There are no pages with text to show yet.")
        return

    selected = st.selectbox(
        "Page",
        list(range(len(alignments))),
        format_func=lambda index: (
            f"Page {alignments[index].page_order} · "
            f"{alignments[index].page_name} · "
            f"{alignments[index].similarity:.1f}% match"
        ),
    )
    alignment = alignments[selected]
    page = pages_by_id[alignment.page_id]
    page_segments = build_review_segments(
        alignment.reference_text, alignment.manuscript_text
    )

    image_column, text_column = st.columns([1, 1.6], gap="large")
    with image_column:
        with st.container(border=True):
            st.markdown(
                '<p class="mdcs-section-label">Manuscript Page</p>',
                unsafe_allow_html=True,
            )
            image_path = _page_image_path(store, page)
            if image_path.exists():
                st.image(str(image_path), width="stretch")
            else:
                st.caption("The page image is not available.")
    with text_column:
        st.html(
            _sheet_html(
                "Manuscript Transcription — with your changes",
                page_segments,
                "manuscript",
                decision_lookup=decision_lookup,
            )
        )
        if alignment.reference_text:
            st.html(
                _sheet_html(
                    "Imported Book Text (matching part)",
                    page_segments,
                    "reference",
                    decision_lookup=decision_lookup,
                )
            )
        else:
            st.caption(
                "No part of the outside document lines up with this page."
            )

    _render_word_export(store, reference_text, state_id)


def _render_word_export(
    store: ProjectStore, reference_text: str, state_id: str
) -> None:
    export_cache = st.session_state.get("comparison_docx")
    have_current = bool(
        export_cache and export_cache.get("state_id") == state_id
    )
    columns = st.columns([1.4, 2.6])
    if columns[0].button(
        "Prepare Word comparison",
        help=(
            "Builds a Word document with every page: the page image, the "
            "manuscript transcription, and the matching outside text, with "
            "differing wording highlighted."
        ),
        width="stretch",
    ):
        with st.spinner("Building the Word document…"):
            alignments, pages_by_id = _page_alignments(
                store, reference_text, state_id
            )
            image_paths = {
                alignment.page_id: _page_image_path(
                    store, pages_by_id[alignment.page_id]
                )
                for alignment in alignments
            }
            payload = build_comparison_docx(alignments, image_paths)
            st.session_state["comparison_docx"] = {
                "state_id": state_id,
                "bytes": payload,
            }
            have_current = True
            export_cache = st.session_state["comparison_docx"]
    if have_current:
        columns[1].download_button(
            "Download page-by-page comparison (Word)",
            data=export_cache["bytes"],
            file_name="page_by_page_comparison.docx",
            mime=(
                "application/vnd.openxmlformats-officedocument."
                "wordprocessingml.document"
            ),
            width="stretch",
        )


def _save_decisions(
    store: ProjectStore,
    manuscript_text: str,
    reference_text: str,
    decisions: dict[str, str],
) -> None:
    store.save_comparison_review(manuscript_text, reference_text, decisions)
    st.session_state["comparison_decisions"] = decisions.copy()
    st.session_state["comparison_state_id"] = text_fingerprint(
        manuscript_text, reference_text
    )


def render(store: ProjectStore) -> None:
    page_header(
        "Compare & Review",
        "Compare the manuscript transcription with the published book and "
        "choose which wording belongs in the comparison edition.",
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
            "There is no manuscript transcription yet",
            "Import and read at least one page before comparing versions.",
        )
        return
    if unchecked_pages:
        st.warning(
            f"{len(unchecked_pages)} page(s) have not been explicitly checked "
            "word-for-word and symbol-for-symbol against their photographs. "
            "Comparison can continue, but treat the manuscript side as a draft."
        )
    if rough_pages:
        st.error(
            f"{len(rough_pages)} page(s) still originate from the retired "
            "offline reader, which may replace Ghanaian or phonetic "
            "characters. Re-read them with AI or source-check them before "
            "accepting differences."
        )
    if missing_pages:
        st.warning(
            f"{len(missing_pages)} imported page(s) do not yet have text and are not included."
        )

    book_status = book_read_status(store.root)
    if book_status is not None and book_status.get(
        "batch_id"
    ) != store.active_batch_id():
        book_status = None
    book_read_running = bool(book_status and book_status["running"])

    with st.container(border=True):
        st.markdown("#### Add the published book text")
        if book_status is not None:
            if book_read_running:

                @st.fragment(run_every="5s")
                def _live_book_read_panel() -> None:
                    current = book_read_status(store.root)
                    if current is None:
                        return
                    if not current["running"]:
                        # The run just finished; refresh the whole page so
                        # the text box below picks up the saved book text.
                        st.rerun(scope="app")
                    _render_book_read_panel(store, current)

                _live_book_read_panel()
            else:
                _render_book_read_panel(store, book_status)
        else:
            _render_saved_book(store)
        # No format filter: a published edition arrives as a document, a
        # PDF, or photographs of its pages, and which one it is gets worked
        # out from the file rather than from a list the person must match.
        uploaded_references = st.file_uploader(
            "Upload book files",
            accept_multiple_files=True,
            help=(
                "Upload the published edition — a document, or photographs "
                "of its pages — or paste the text below. Several files are "
                "combined in filename order. Pictures of pages are read by "
                "the AI vision service and saved into MDCS so a refresh "
                "never loses them."
            ),
        )
        if uploaded_references:
            ordered = natural_sorted(
                uploaded_references, key=lambda upload: upload.name
            )
            items = [
                (
                    upload,
                    _classify_reference_upload(
                        upload.name, upload.getvalue()
                    ),
                )
                for upload in ordered
            ]
            unreadable = [
                (upload.name, classification["message"])
                for upload, classification in items
                if classification["kind"] == "error"
            ]
            readable = [
                (upload, classification)
                for upload, classification in items
                if classification["kind"] != "error"
            ]
            for name, message in unreadable:
                st.error(f"{name}: {message}")
            if readable:
                scanned_page_count = sum(
                    classification["page_count"]
                    for _, classification in readable
                    if classification["kind"] == "scanned"
                )
                text_file_count = sum(
                    1
                    for _, classification in readable
                    if classification["kind"] == "text"
                )
                parts: list[str] = []
                if text_file_count:
                    file_word = "file" if text_file_count == 1 else "files"
                    parts.append(
                        f"{text_file_count} {file_word} with selectable text"
                    )
                if scanned_page_count:
                    page_word = (
                        "page" if scanned_page_count == 1 else "pages"
                    )
                    parts.append(
                        f"{scanned_page_count} scanned {page_word} that MDCS "
                        "will read with the AI vision service, "
                        f"{_reading_minutes(scanned_page_count)}"
                    )
                file_word = "file" if len(readable) == 1 else "files"
                st.info(
                    f"{len(readable)} {file_word} ready, combined in "
                    f"filename order: {' and '.join(parts)}."
                )
                if scanned_page_count:
                    if st.button(
                        "Save the book & start reading with AI",
                        type="primary",
                        disabled=book_read_running,
                        help=(
                            "The files are saved into MDCS first, so they "
                            "are never lost to a refresh. Every page's text "
                            "is saved the moment it is read."
                        ),
                    ):
                        save_book_uploads(
                            store,
                            [
                                (upload.name, upload.getvalue())
                                for upload, _ in readable
                            ],
                        )
                        _start_book_read(store)
                elif st.button("Load the book text", type="primary"):
                    save_book_uploads(
                        store,
                        [
                            (upload.name, upload.getvalue())
                            for upload, _ in readable
                        ],
                    )
                    combined = "\n\n".join(
                        classification["text"].strip()
                        for _, classification in readable
                        if classification["kind"] == "text"
                    ).strip()
                    st.session_state["reference_text"] = combined
                    st.success(
                        "The text is in the box below — check it, then "
                        "select “Compare texts”."
                    )

        if "reference_text" not in st.session_state:
            st.session_state["reference_text"] = store.load_reference()
        reference_text = st.text_area(
            "Paste published book text",
            height=220,
            key="reference_text",
            placeholder="Paste the matching published text here…",
        )
        compare_clicked = st.button(
            "Compare texts",
            type="primary",
            disabled=not reference_text.strip(),
        )

    current_id = text_fingerprint(manuscript_text, reference_text)
    artifact = store.load_comparison_review()
    artifact_is_current = bool(
        artifact and artifact.get("comparison_id") == current_id
    )

    if compare_clicked:
        with st.spinner("Comparing the two versions…"):
            report = compare_texts(reference_text, manuscript_text)
            store.save_reference(reference_text)
            store.save_comparison(report)
            decisions = (
                dict(artifact.get("decisions", {}))
                if artifact_is_current and artifact
                else {}
            )
            artifact = store.save_comparison_review(
                manuscript_text,
                reference_text,
                decisions,
            )
            artifact_is_current = True
            st.session_state["comparison_state_id"] = current_id
            st.session_state["comparison_decisions"] = decisions
        st.success("The comparison is ready to review.")

    if not artifact_is_current:
        if artifact:
            st.warning(
                "The manuscript or published text has changed. Compare the texts "
                "again before reviewing differences."
            )
        else:
            st.info("Select “Compare texts” to begin reviewing differences.")
        return

    segments = build_review_segments(reference_text, manuscript_text)
    changes = [segment for segment in segments if segment.needs_decision]
    if st.session_state.get("comparison_state_id") != current_id:
        st.session_state["comparison_state_id"] = current_id
        st.session_state["comparison_decisions"] = dict(
            artifact.get("decisions", {})
        )
    decisions: dict[str, str] = st.session_state["comparison_decisions"]
    valid_ids = {segment.id for segment in changes}
    decisions = {
        key: value
        for key, value in decisions.items()
        if key in valid_ids and value in {"reference", "manuscript"}
    }
    pending = pending_segment_ids(segments, decisions)
    reviewed_count = len(changes) - len(pending)
    similarity = compare_texts(reference_text, manuscript_text).similarity

    stat_columns = st.columns(4)
    stat_columns[0].metric("Text Match", f"{similarity:.1f}%")
    stat_columns[1].metric("Differences", len(changes))
    stat_columns[2].metric("Reviewed", reviewed_count)
    stat_columns[3].metric("Remaining", len(pending))

    st.markdown("### Side-by-side comparison")
    st.caption(
        "The imported book text sits on its own sheet, and the manuscript "
        "transcription on another. Every change you accept shows up on the "
        "transcription sheet, so you can always tell what came from where."
    )
    _comparison_legend()
    decision_lookup = {
        _content_key(segment): decisions[segment.id]
        for segment in changes
        if segment.id in decisions
    }
    comparison_view = st.radio(
        "Comparison view",
        ["Page by page", "Whole document"],
        horizontal=True,
        label_visibility="collapsed",
    )
    if comparison_view == "Page by page":
        _render_page_by_page(
            store, reference_text, current_id, decision_lookup
        )
    else:
        reference_column, manuscript_column = st.columns(2, gap="large")
        with reference_column:
            st.html(
                _sheet_html(
                    "Imported Book Text",
                    segments,
                    "reference",
                    decisions=decisions,
                )
            )
        with manuscript_column:
            st.html(
                _sheet_html(
                    "Manuscript Transcription — with your changes",
                    segments,
                    "manuscript",
                    decisions=decisions,
                )
            )

    st.markdown("### Review differences")
    st.caption(
        "“Use published wording” changes the final copy. "
        "“Keep manuscript wording” leaves the transcription unchanged."
    )
    if not changes:
        st.success("The two texts match. There are no wording choices to make.")
    else:
        bulk_use_book, bulk_keep, filter_column = st.columns([1.2, 1.2, 2])
        if bulk_use_book.button(
            "Use book wording for all remaining",
            disabled=not pending,
            width="stretch",
        ):
            for segment_id in pending:
                decisions[segment_id] = "reference"
            _save_decisions(
                store, manuscript_text, reference_text, decisions
            )
            st.rerun()
        if bulk_keep.button(
            "Keep manuscript wording for all remaining",
            disabled=not pending,
            width="stretch",
        ):
            for segment_id in pending:
                decisions[segment_id] = "manuscript"
            _save_decisions(
                store, manuscript_text, reference_text, decisions
            )
            st.rerun()
        view_filter = filter_column.selectbox(
            "Show",
            ["All differences", "Waiting for review", "Already reviewed"],
            label_visibility="collapsed",
        )

        visible_changes = [
            segment
            for segment in changes
            if view_filter == "All differences"
            or (
                view_filter == "Waiting for review"
                and segment.id not in decisions
            )
            or (
                view_filter == "Already reviewed"
                and segment.id in decisions
            )
        ]
        page_size = 20
        page_count = max(1, math.ceil(len(visible_changes) / page_size))
        review_page = (
            st.selectbox(
                "Difference page",
                list(range(page_count)),
                format_func=lambda value: f"Review page {value + 1} of {page_count}",
            )
            if page_count > 1
            else 0
        )
        start = review_page * page_size
        displayed = visible_changes[start : start + page_size]

        for segment in displayed:
            change_number = changes.index(segment) + 1
            decision = decisions.get(segment.id)
            decision_text = {
                "reference": "Using published wording",
                "manuscript": "Keeping manuscript wording",
            }.get(decision, "Waiting for review")
            with st.container(border=True):
                heading, state = st.columns([3, 1])
                heading.markdown(f"**Difference {change_number}**")
                state.markdown(
                    f'<span class="mdcs-pill">{decision_text}</span>',
                    unsafe_allow_html=True,
                )
                book_column, manuscript_column = st.columns(2, gap="medium")
                with book_column:
                    _wording_box("Published wording", segment.reference_text)
                with manuscript_column:
                    _wording_box("Manuscript wording", segment.manuscript_text)
                use_book, keep_manuscript, _ = st.columns([1, 1, 2])
                if use_book.button(
                    "Use published wording",
                    type="primary" if decision == "reference" else "secondary",
                    key=f"use_reference_{current_id}_{segment.id}",
                    width="stretch",
                ):
                    decisions[segment.id] = "reference"
                    _save_decisions(
                        store, manuscript_text, reference_text, decisions
                    )
                    st.rerun()
                if keep_manuscript.button(
                    "Keep manuscript wording",
                    type="primary" if decision == "manuscript" else "secondary",
                    key=f"use_manuscript_{current_id}_{segment.id}",
                    width="stretch",
                ):
                    decisions[segment.id] = "manuscript"
                    _save_decisions(
                        store, manuscript_text, reference_text, decisions
                    )
                    st.rerun()

    st.divider()
    if pending:
        st.warning(
            f"Review the remaining {len(pending)} difference(s) before saving the final version."
        )
    if st.button(
        "Save reviewed version",
        type="primary",
        disabled=bool(pending),
        width="stretch",
    ):
        final_text = apply_review_decisions(segments, decisions)
        store.save_reviewed_manuscript(
            final_text,
            manuscript_text,
            reference_text,
            decisions,
        )
        st.success("The reviewed version is saved and ready to export.")

    reviewed_status = store.reviewed_manuscript_status(
        manuscript_text,
        reference_text,
    )
    if reviewed_status["exists"] and not reviewed_status["stale"]:
        st.success("A current reviewed version is ready for download.")
    elif reviewed_status["exists"] and reviewed_status["stale"] and not pending:
        st.info(
            "A wording choice changed after the last save. "
            "Save the reviewed version again to update the downloads."
        )
