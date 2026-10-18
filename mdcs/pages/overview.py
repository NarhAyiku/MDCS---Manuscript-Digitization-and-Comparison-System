"""The Manuscript Workspace's first page: where this batch stands, and the
one thing to do next.

One heading (the batch's name), one sentence of standing, one primary
button for the next step, and at most two quiet links. Readiness and the
page-by-page table are there for whoever wants them, folded away.
"""

from __future__ import annotations

import html
import importlib.util
import os
from typing import Any

import streamlit as st

from mdcs.background_reading import background_read_status
from mdcs.core import ProjectStore
from mdcs.ui import quality_display, status_label
from mdcs.vlm import vlm_diagnostics

_READ_STATUSES = {"ocr_complete", "reviewed"}


def _standing(store: ProjectStore) -> dict[str, Any]:
    """Count the batch once: imported, still to read, checked."""
    pages = store.pages()
    unread = [
        page for page in pages if page.get("status") not in _READ_STATUSES
    ]
    checked = [
        page for page in pages if store.is_page_source_checked(page["id"])
    ]
    return {
        "pages": pages,
        "total": len(pages),
        "unread": len(unread),
        "checked": len(checked),
    }


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _sentence(standing: dict[str, Any]) -> str:
    total = standing["total"]
    if not total:
        return "No pages yet. Start by importing the photographs."
    parts = [f"{_plural(total, 'page')} imported"]
    unread = standing["unread"]
    parts.append(f"{unread} still to read" if unread else "all read")
    parts.append(f"{standing['checked']} checked against the photograph")
    return ", ".join(parts) + "."


def _next_step(standing: dict[str, Any]) -> tuple[str, str]:
    """The one button: its label and the page it opens."""
    if not standing["total"]:
        return "Import pages", "Import & Review"
    if standing["unread"]:
        return "Read with AI", "Import & Review"
    if standing["checked"] < standing["total"]:
        return "Review pages", "Import & Review"
    return "Download", "Export"


def _quiet_links(primary: tuple[str, str]) -> list[tuple[str, str]]:
    """At most two secondary links, never repeating the primary."""
    candidates = (
        ("Compare with the book", "Compare & Review"),
        ("Download", "Export"),
        ("Review pages", "Import & Review"),
    )
    return [
        link for link in candidates if link[1] != primary[1]
    ][:2]


def _go(destination: str) -> None:
    st.session_state["pending_navigation"] = destination
    st.rerun()


def _render_readiness(store: ProjectStore) -> None:
    online = vlm_diagnostics()
    export_ready = (
        importlib.util.find_spec("reportlab") is not None
        and importlib.util.find_spec("docx") is not None
    )
    storage_ready = os.access(store.root, os.W_OK)
    rows = (
        (
            "Page reading",
            online["ready"],
            f"pages are read by {online['provider']}",
            "add an API key for an AI vision service",
        ),
        (
            "Backup reader",
            bool(online.get("fallback_providers")),
            "a failed page is retried on another service",
            "one service only; a failure has no backup",
        ),
        (
            "Saving",
            storage_ready,
            "changes are saved",
            "the project folder cannot be written to",
        ),
        (
            "Downloads",
            export_ready,
            "TXT, PDF and Word are ready",
            "PDF and Word need setup",
        ),
    )
    with st.expander("Is everything set up?", expanded=False):
        for title, ready, ready_text, not_ready_text in rows:
            mark = "✓" if ready else "!"
            st.markdown(
                f"{mark} **{title}** — {ready_text if ready else not_ready_text}"
            )


def _progress_table(pages: list[dict[str, Any]]) -> None:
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


def render(store: ProjectStore) -> None:
    batch = store.active_batch()
    standing = _standing(store)

    # While a background reading run is writing pages, the sentence and the
    # table refresh themselves; the buttons are settled once per page load.
    background = background_read_status(store.root)
    refresh_every = (
        "10s" if background and background.get("running") else None
    )

    st.markdown(
        '<p class="mdcs-eyebrow">Manuscript workspace</p>',
        unsafe_allow_html=True,
    )
    st.title(str(batch["name"]))

    @st.fragment(run_every=refresh_every)
    def sentence() -> None:
        now = _standing(store)
        st.markdown(
            f'<p class="mdcs-subtitle">{html.escape(_sentence(now))}</p>',
            unsafe_allow_html=True,
        )
        current = background_read_status(store.root)
        if current and current.get("running"):
            st.caption("Pages are being read — this updates on its own.")

    sentence()

    primary = _next_step(standing)
    columns = st.columns((2, 1, 1, 2))
    with columns[0]:
        if st.button(
            primary[0],
            key="overview_next_step",
            type="primary",
            width="stretch",
        ):
            _go(primary[1])
    if standing["total"]:
        for column, (label, destination) in zip(
            columns[1:3], _quiet_links(primary)
        ):
            with column:
                if st.button(
                    label,
                    key=f"overview_link_{destination}",
                    type="tertiary",
                    width="stretch",
                ):
                    _go(destination)

    _render_readiness(store)

    if not standing["total"]:
        return

    @st.fragment(run_every=refresh_every)
    def every_page() -> None:
        pages = store.pages()
        with st.expander(
            f"Every page · {_plural(len(pages), 'page')}", expanded=False
        ):
            _progress_table(pages)

    every_page()
