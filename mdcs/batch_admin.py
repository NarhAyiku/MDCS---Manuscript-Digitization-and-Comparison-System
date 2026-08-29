"""Naming, describing, and deleting a batch.

Both products keep their work in batches — a manuscript batch, an e-book —
and both need the same three things: a batch should say what it is, it
should be renameable, and it should be removable without fear. This module
holds that machinery once.

Sharing this code is not a link between the products. Nothing here knows
which product it is rendering for: the caller passes the batch and the words
to use, and every control is keyed by the batch it acts on. A control
rendered by one product can only ever reach that product's own batch,
because the caller only ever passes batches from
``ProjectStore.batches_for_product``.

The delete control follows the shape the GOV.UK Design System recommends for
a destructive action: a normal control opens the confirmation, and the
committing button states the outcome in words rather than relying on its
colour. It is a two-step confirmation rather than a type-the-name gate,
because the deletion is recoverable — nothing is erased, the batch's files
are moved into ``deleted_batches/`` — and reserving heavy friction for
genuinely irreversible actions is what keeps it meaningful.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable

import streamlit as st

from mdcs.core import (
    MAX_BATCH_DESCRIPTION,
    ProjectDataError,
    ProjectStore,
)


def format_created(batch: dict[str, Any]) -> str:
    """The batch's creation date, written the way a person writes a date."""
    raw = batch.get("created_at")
    if not isinstance(raw, str):
        return "date unknown"
    try:
        created = datetime.fromisoformat(raw)
    except ValueError:
        return "date unknown"
    return created.strftime("%-d %b %Y")


def default_description(batch: dict[str, Any], page_count: int, noun: str) -> str:
    """What to show for a batch nobody has described yet.

    An older batch predates descriptions entirely, and a brand-new one has
    not been described because it has just been made. Neither should read as
    an empty hole, so both get a factual sentence built from what is known.
    """
    page_word = "page" if page_count == 1 else "pages"
    if not page_count:
        return f"Empty {noun} started {format_created(batch)}."
    return (
        f"{page_count} {page_word}, started {format_created(batch)}. "
        "Add a description to say what this is."
    )


def describe(
    store: ProjectStore,
    batch: dict[str, Any],
    *,
    noun: str,
    page_count: int | None = None,
) -> str:
    """The batch's description, or a factual stand-in when it has none."""
    description = batch.get("description")
    if isinstance(description, str) and description.strip():
        return description
    if page_count is None:
        page_count = len(store.pages(batch["id"]))
    return default_description(batch, page_count, noun)


def summary_line(
    batch: dict[str, Any], page_count: int, *, noun: str = "batch"
) -> str:
    """The one-line fact strip under a batch's name."""
    page_word = "page" if page_count == 1 else "pages"
    return f"{page_count} {page_word} · started {format_created(batch)}"


def render_details_editor(
    store: ProjectStore,
    batch: dict[str, Any],
    *,
    container: Any,
    noun: str,
    page_count: int,
    on_saved: Callable[[], None] | None = None,
) -> None:
    """A popover for renaming a batch and writing what it holds."""
    with container.popover(
        f"Rename or describe this {noun}",
        width="stretch",
        help=f"Give this {noun} a name and a description you will recognise later.",
    ):
        st.caption(summary_line(batch, page_count, noun=noun))
        with st.form(f"batch_details_form_{batch['id']}", border=False):
            name = st.text_input(
                "Name",
                value=str(batch.get("name", "")),
                max_chars=80,
                key=f"batch_name_input_{batch['id']}",
            )
            description = st.text_area(
                "Description",
                value=str(batch.get("description", "") or ""),
                max_chars=MAX_BATCH_DESCRIPTION,
                height=110,
                key=f"batch_description_input_{batch['id']}",
                help=(
                    "What is in here — which book, which manuscript, which "
                    "part of it, who it is for. Shown wherever this "
                    f"{noun} is listed."
                ),
                placeholder=(
                    "Twi hymnal, 1932 printing — front cover to page 214, "
                    "photographed 12 August."
                ),
            )
            if st.form_submit_button("Save", type="primary"):
                try:
                    store.update_batch(
                        batch["id"], name=name, description=description
                    )
                except (ProjectDataError, KeyError) as exc:
                    st.error(str(exc))
                else:
                    if on_saved is not None:
                        on_saved()
                    st.rerun()


def render_delete_control(
    store: ProjectStore,
    batch: dict[str, Any],
    *,
    container: Any,
    noun: str,
    page_count: int,
    product: str,
    disabled: bool = False,
    disabled_help: str | None = None,
    on_deleted: Callable[[dict[str, Any]], None] | None = None,
    on_error: Callable[[str], None] | None = None,
) -> None:
    """A two-step, recoverable delete for one batch.

    The confirmation names the batch and says exactly what leaves with it.
    The confirmation is re-checked in Python before the store is called, so
    a disabled control alone never decides whether saved work leaves the
    workspace.
    """
    page_word = "page" if page_count == 1 else "pages"
    with container.popover(
        f"Delete this {noun}",
        width="stretch",
        disabled=disabled,
        key=f"delete_batch_trigger_{batch['id']}",
        help=(
            disabled_help
            if disabled and disabled_help
            else f"Remove {batch['name']} from the workspace."
        ),
    ):
        st.markdown(
            f'<p class="mdcs-danger-note">Delete this {noun}</p>',
            unsafe_allow_html=True,
        )
        st.markdown(f"**{batch['name']}**")
        st.caption(describe(store, batch, noun=noun, page_count=page_count))
        st.caption(
            f"{page_count} {page_word} will leave the workspace together "
            f"with this {noun}'s readings, corrections, and downloads."
        )
        st.caption(
            "Nothing is erased. The photographs, readings, corrections, "
            "history, and any ground-truth transcriptions are moved into a "
            "dated folder inside `deleted_batches/` in the project folder, "
            "so a mistake can still be recovered from disk. The app will not "
            "show them again."
        )
        confirmed = st.checkbox(
            f"I want to delete {batch['name']}",
            value=False,
            key=f"confirm_delete_batch_{batch['id']}",
        )
        requested = st.button(
            f"Delete {batch['name']} and its {page_count} {page_word}",
            type="primary",
            disabled=not confirmed,
            key=f"delete_batch_confirm_{batch['id']}",
        )
        if requested and confirmed:
            try:
                summary = store.delete_batch(batch["id"], product=product)
            except (ProjectDataError, KeyError) as exc:
                if on_error is not None:
                    on_error(str(exc))
            else:
                if on_deleted is not None:
                    on_deleted(summary)
            st.rerun()
