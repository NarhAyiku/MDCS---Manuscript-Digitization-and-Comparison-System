from __future__ import annotations

import html
import math

import streamlit as st

from mdcs.core import (
    ProjectStore,
    compare_texts,
    decode_reference_upload,
)
from mdcs.review import (
    ReviewSegment,
    apply_review_decisions,
    build_review_segments,
    pending_segment_ids,
    text_fingerprint,
)
from mdcs.ui import empty_state, page_header


def _highlighted_text(
    segments: list[ReviewSegment],
    side: str,
) -> str:
    pieces: list[str] = []
    for segment in segments:
        raw = (
            segment.reference_text
            if side == "reference"
            else segment.manuscript_text
        )
        escaped = html.escape(raw or "No wording here")
        if segment.needs_decision:
            pieces.append(
                f'<mark title="Different wording" aria-label="Different wording">'
                f"{escaped}</mark>"
            )
        else:
            pieces.append(escaped)
    return f"""
    <style>
      .mdcs-compare-text {{
        white-space:pre-wrap; overflow-wrap:anywhere; line-height:1.65;
        min-height:260px; max-height:620px; overflow-y:auto;
        color:var(--mdcs-text);
        font-family:"Noto Serif","Charis SIL","Doulos SIL","DejaVu Serif",
          "Arial Unicode MS",inherit;
        font-size:.94rem;
      }}
      .mdcs-compare-text mark {{
        background:#E5C877; color:#25231A; border-radius:.2rem;
        padding:.08rem .15rem; box-decoration-break:clone;
        -webkit-box-decoration-break:clone;
      }}
    </style>
    <div class="mdcs-compare-text" translate="no">{''.join(pieces)}</div>
    """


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
            f"{len(rough_pages)} page(s) still originate from the rough local "
            "reader, which may replace Ghanaian or phonetic characters. Re-read "
            "them accurately or source-check them before accepting differences."
        )
    if missing_pages:
        st.warning(
            f"{len(missing_pages)} imported page(s) do not yet have text and are not included."
        )

    with st.container(border=True):
        st.markdown("#### Add the published book text")
        uploaded_reference = st.file_uploader(
            "Upload book text",
            type=["txt", "md", "docx"],
            help="You can upload a TXT, Markdown, or Word document, or paste the text below.",
        )
        if uploaded_reference and st.button("Load uploaded book text"):
            try:
                st.session_state["reference_text"] = decode_reference_upload(
                    uploaded_reference.name,
                    uploaded_reference.getvalue(),
                )
                st.success(f"Loaded {uploaded_reference.name}.")
            except ValueError as exc:
                st.error(str(exc))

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
        "Highlighted wording is different. The review cards below let you decide "
        "what goes into the final copy."
    )
    manuscript_column, reference_column = st.columns(2, gap="large")
    with manuscript_column:
        with st.container(border=True):
            st.markdown(
                '<p class="mdcs-section-label">Manuscript Transcription</p>',
                unsafe_allow_html=True,
            )
            st.html(_highlighted_text(segments, "manuscript"))
    with reference_column:
        with st.container(border=True):
            st.markdown(
                '<p class="mdcs-section-label">Published Book</p>',
                unsafe_allow_html=True,
            )
            st.html(_highlighted_text(segments, "reference"))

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
