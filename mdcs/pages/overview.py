from __future__ import annotations

import html
import importlib.util
import os

import streamlit as st

from mdcs.background_reading import background_read_status
from mdcs.core import ProjectStore, runtime_diagnostics
from mdcs.ui import page_header, quality_display, status_label
from mdcs.vlm import vlm_diagnostics


def render(store: ProjectStore) -> None:
    page_header(
        "Overview",
        "A simple view of your manuscript project and what to do next.",
    )
    # While a detached reading run is writing pages, the metrics and the
    # per-page table refresh themselves; a static render would freeze at
    # whatever the counts were when the page was opened.
    background = background_read_status(store.root)
    refresh_every = (
        "10s" if background and background.get("running") else None
    )

    @st.fragment(run_every=refresh_every)
    def project_metrics() -> None:
        pages = store.pages()
        processed = [
            page
            for page in pages
            if page.get("status") in {"ocr_complete", "reviewed"}
        ]
        source_checked = [
            page for page in pages if store.is_page_source_checked(page["id"])
        ]
        quality_values = [
            float(page["ocr_confidence"])
            for page in processed
            if isinstance(page.get("ocr_confidence"), (int, float))
        ]
        average_quality = (
            sum(quality_values) / len(quality_values)
            if quality_values
            else None
        )

        metrics = st.columns(4)
        metrics[0].metric("Pages Imported", len(pages))
        metrics[1].metric("Pages Processed", len(processed))
        metrics[2].metric("Pages Source-Checked", len(source_checked))
        metrics[3].metric(
            "Average Text Quality", quality_display(average_quality)
        )
        current = background_read_status(store.root)
        if current and current.get("running"):
            st.caption(
                "A background reading run is active — these numbers "
                "update automatically."
            )

    project_metrics()

    st.markdown("### Your workflow")
    step_columns = st.columns(4)
    steps = (
        (
            "1",
            "Import pages",
            "Add photographs in the correct reading order.",
            "Import & Review",
        ),
        (
            "2",
            "Check every character",
            "Match each word, symbol, and mark to the photograph.",
            "Import & Review",
        ),
        (
            "3",
            "Compare versions",
            "Review wording against the published book.",
            "Compare & Review",
        ),
        (
            "4",
            "Download copies",
            "Save the final text as TXT, PDF, or Word.",
            "Export",
        ),
    )
    for column, (number, title, message, destination) in zip(
        step_columns,
        steps,
    ):
        with column.container(
            border=True,
            key=f"workflow_step_{number}",
        ):
            st.markdown(
                f'<div class="mdcs-step-number">{number}</div>',
                unsafe_allow_html=True,
            )
            if st.button(
                title,
                key=f"open_workflow_step_{number}",
                width="stretch",
                help=f"Open {destination}.",
            ):
                st.session_state["pending_navigation"] = destination
                st.rerun()
            st.caption(message)

    st.markdown("### System readiness")
    diagnostics = runtime_diagnostics()
    online = vlm_diagnostics()
    export_ready = (
        importlib.util.find_spec("reportlab") is not None
        and importlib.util.find_spec("docx") is not None
    )
    storage_ready = os.access(store.root, os.W_OK)
    readiness_columns = st.columns(4)
    readiness = (
        (
            "Image reading",
            diagnostics["ready"],
            "Ready to read page images",
            "The image-reading tools need setup",
        ),
        (
            "Page reconstruction",
            online["ready"],
            "Advanced book-layout reading is ready",
            "Local reading works; add an API key for advanced reconstruction",
        ),
        (
            "Local saving",
            storage_ready,
            "Changes are being saved locally",
            "The project folder cannot be written to",
        ),
        (
            "Downloads",
            export_ready,
            "TXT, PDF, and Word are ready",
            "PDF and Word support need setup",
        ),
    )
    for column, (title, ready, ready_text, not_ready_text) in zip(
        readiness_columns, readiness
    ):
        mark = "✓" if ready else "!"
        message = ready_text if ready else not_ready_text
        column.markdown(
            f"""
            <div class="mdcs-ready">
              <span class="mdcs-pill">{mark} {title}</span>
              <p style="margin:.75rem 0 0;color:var(--mdcs-muted)">{message}</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

    if not store.pages():
        st.info("Begin with 3–5 sample pages on the Import & Review page.")
        return

    @st.fragment(run_every=refresh_every)
    def page_progress_table() -> None:
        pages = store.pages()
        st.markdown("### Page progress")
        rows = "".join(
            "<tr>"
            f"<td>{int(page['order'])}</td>"
            f"<td>{html.escape(page['original_name'])}</td>"
            f"<td>{html.escape(status_label(page))}</td>"
            f"<td>{html.escape(quality_display(page.get('ocr_confidence')))}</td>"
            "</tr>"
            for page in pages
        )
        st.html(
            f"""
            <style>
              .mdcs-progress-table {{
                border-collapse:separate;border-spacing:0;width:100%;
                border:1px solid var(--mdcs-border);border-radius:.8rem;
                overflow:hidden;background:var(--mdcs-surface);
              }}
              .mdcs-progress-table th,.mdcs-progress-table td {{
                padding:.7rem .8rem;text-align:left;
                border-bottom:1px solid var(--mdcs-border);
                color:var(--mdcs-text);
              }}
              .mdcs-progress-table th {{
                color:var(--mdcs-muted);font-size:.82rem;font-weight:700;
                background:var(--mdcs-surface-alt);
              }}
              .mdcs-progress-table tr:last-child td {{border-bottom:0;}}
            </style>
            <table class="mdcs-progress-table">
              <thead><tr><th>Page</th><th>Image</th><th>Progress</th><th>Text quality</th></tr></thead>
              <tbody>{rows}</tbody>
            </table>
            """
        )

    page_progress_table()
