from __future__ import annotations

from typing import Any

import streamlit as st


def status_label(page: dict[str, Any]) -> str:
    if page.get("source_checked"):
        return "Source checked"
    labels = {
        "uploaded": "Waiting to be read",
        "ocr_complete": "Text ready",
        "reviewed": "Edits saved",
        "failed": "Needs attention",
    }
    return labels.get(page.get("status"), "Not started")


def quality_label(value: float | int | None) -> str:
    if value is None:
        return "Not ready"
    if value >= 90:
        return "Excellent"
    if value >= 80:
        return "Good"
    if value >= 65:
        return "Fair"
    return "Needs review"


def quality_display(value: float | int | None) -> str:
    if value is None:
        return "—"
    return f"{float(value):.0f}% · {quality_label(value)}"


def page_label(page: dict[str, Any], *, rough: bool = False) -> str:
    status = status_label(page)
    if rough and not page.get("source_checked"):
        status = "⚠ Old offline draft — needs an AI re-read"
    return (
        f"Page {int(page['order']):03d} · {page['original_name']} · "
        f"{status}"
    )


def page_header(title: str, subtitle: str) -> None:
    st.markdown('<p class="mdcs-eyebrow">Manuscript workspace</p>', unsafe_allow_html=True)
    st.title(title)
    st.markdown(f'<p class="mdcs-subtitle">{subtitle}</p>', unsafe_allow_html=True)


def empty_state(title: str, message: str) -> None:
    st.markdown(
        f"""
        <div class="mdcs-empty">
          <div class="mdcs-empty-mark">▤</div>
          <h3>{title}</h3>
          <p>{message}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
