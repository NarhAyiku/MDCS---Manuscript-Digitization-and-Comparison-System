from __future__ import annotations

import io
import subprocess
import sys
import threading
import unicodedata
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Sequence

import streamlit as st

from mdcs.background_reading import (
    background_read_status,
    dismiss_background_read,
    start_background_read,
    stop_background_read,
)
from mdcs.book_reading import (
    book_read_progress,
    book_read_status,
    dismiss_book_read,
    list_book_uploads,
    save_book_uploads,
    start_book_read,
    stop_book_read,
)
from mdcs.continuity import (
    PageOrderReview,
    continues_previous,
    first_flow_paragraph,
    last_flow_paragraph,
    review_store_page_order,
)
from mdcs.core import (
    MAX_UPLOAD_MEGABYTES,
    ProjectStore,
    ScannedReferenceError,
    decode_reference_upload,
    preprocess_image,
    runtime_diagnostics,
    tesseract_languages,
)
from mdcs.cross_check import pages_needing_cross_check
from mdcs.editor_component import apply_editor_submission, mount_editor
from mdcs.gap_map import (
    ISSUE_TITLES,
    PageIssue,
    build_store_flow_report,
)
from mdcs.facsimile import (
    render_character_diff_html,
    render_facsimile_html,
    render_zoomable_image_html,
)
from mdcs.layout import (
    ACCURATE_AI_PROVIDERS,
    LayoutBlock,
    LayoutDocument,
    apply_document_edits,
    character_error_rate,
    document_fingerprint,
    layout_to_plain_text,
)
from mdcs.missing_text import (
    gather_suggestion_context,
    suggest_missing_text,
)
from mdcs.reading import (
    ReadingBatchResult,
    ReadingMode,
    pages_needing_reading,
    read_pages,
)
from mdcs.reference_reading import scanned_document_page_count
from mdcs.scattered import (
    CONFIDENT,
    DUPLICATE,
    LINKED,
    UNCERTAIN,
    ScatteredProposal,
    ensure_scattered_batch,
    is_scattered_batch,
    load_book_pages,
    load_placements,
    placements_stale,
    position_label,
    propose_store_scattered_placements,
    save_placements,
)
from mdcs.ui import (
    empty_state,
    page_header,
    page_label,
    quality_display,
    status_label,
)
from mdcs.vlm import VLMError, vlm_diagnostics


GHANAIAN_CHARACTERS = (
    "Ɔ",
    "ɔ",
    "Ɛ",
    "ɛ",
    "Ɖ",
    "ɖ",
    "Ƒ",
    "ƒ",
    "Ɣ",
    "ɣ",
    "Ŋ",
    "ŋ",
    "Ɲ",
    "ɲ",
    "Ɛ́",
    "ɛ́",
    "Ɔ́",
    "ɔ́",
)
SOURCE_VIEW_MODES = (
    "Original photo",
    "Natural cleaned",
    "High contrast",
)
DOCUMENT_VIEW_MODES = ("Edit text", "Page preview")
# A reading run bigger than this leaves the Streamlit script thread. Any
# rerun — a click, a browser refresh, a code change — kills an inline loop
# mid-batch and strands the remaining pages, so large runs go to a detached
# background process instead.
BACKGROUND_READ_THRESHOLD = 8


def _reading_options() -> dict[str, Any]:
    with st.expander("Page reading options", expanded=False):
        st.caption(
            "These settings prepare the inspection images and the rough local "
            "backup. Change them only when a page is sideways, faded, or "
            "arranged unusually."
        )
        columns = st.columns(3)
        cleanup = columns[0].selectbox(
            "Image style",
            ["Balanced", "Strong contrast", "Black and white"],
            key="reading_cleanup",
        )
        layout = columns[1].selectbox(
            "Text arrangement",
            ["Automatic", "Normal page", "One column", "Scattered words"],
            key="reading_layout",
        )
        rotation = columns[2].selectbox(
            "Page direction",
            [0, 90, 180, 270],
            format_func=lambda value: (
                "Upright" if value == 0 else f"Turn {value}° clockwise"
            ),
            key="reading_rotation",
        )
        languages = [
            language
            for language in tesseract_languages()
            if language not in {"osd", "snum"}
        ]
        language = st.selectbox(
            "Rough-draft language pack",
            languages or ["eng"],
            format_func=lambda value: (
                "English (rough backup only)"
                if value == "eng"
                else value.upper()
            ),
            disabled=not languages,
            key="reading_language",
            help=(
                "This affects only the offline rough draft, not the accurate "
                "AI reading."
            ),
        )
        st.caption(
            "The local language pack is only an emergency draft. An English "
            "pack can replace or omit Ghanaian and phonetic characters; use "
            "the accurate AI action for source-faithful reading."
        )

    return {
        "mode": {
            "Balanced": "Enhanced grayscale",
            "Strong contrast": "Adaptive threshold",
            "Black and white": "Otsu threshold",
        }[cleanup],
        "scale": 2.0,
        "rotation": rotation,
        "language": language,
        "page_segmentation_mode": {
            "Automatic": 3,
            "Normal page": 6,
            "One column": 4,
            "Scattered words": 11,
        }[layout],
    }


def _clear_editor_state(page_id: str) -> None:
    prefixes = (
        f"layout_editor_{page_id}_",
        f"layout_label_{page_id}_",
        f"layout_accept_{page_id}_",
        f"akan_target_{page_id}_",
        f"studio_editor_{page_id}_",
        f"studio_submission_{page_id}_",
        f"studio_reset_{page_id}_",
    )
    for key in list(st.session_state):
        if any(str(key).startswith(prefix) for prefix in prefixes):
            del st.session_state[key]


# Foreground runs are capped at BACKGROUND_READ_THRESHOLD pages, so a small
# worker pool is enough to overlap the slow AI round-trips without
# saturating the laptop's CPU with image preparation.
FOREGROUND_READ_WORKERS = 4


def _read_pages(
    store: ProjectStore,
    pages: Sequence[dict[str, Any]],
    settings: dict[str, Any],
    *,
    reading_mode: ReadingMode,
    update_editors: bool = False,
    allow_rough_overwrite: bool = False,
) -> ReadingBatchResult:
    if not pages:
        return ReadingBatchResult()
    progress = st.progress(0, text="Preparing the first page…")

    # read_pages runs its callbacks on worker threads; Streamlit calls only
    # work there once the script-run context is attached to that thread.
    try:
        from streamlit.runtime.scriptrunner import (
            add_script_run_ctx,
            get_script_run_ctx,
        )

        script_ctx = get_script_run_ctx()
    except Exception:  # pragma: no cover - Streamlit internals moved
        add_script_run_ctx = None
        script_ctx = None

    def attach_ctx() -> None:
        if script_ctx is not None and add_script_run_ctx is not None:
            add_script_run_ctx(threading.current_thread(), script_ctx)

    def show_progress(fraction: float, text: str | None) -> None:
        attach_ctx()
        if text is None:
            progress.progress(fraction)
        else:
            progress.progress(fraction, text=text)

    def reset_editor(page: dict[str, Any]) -> None:
        attach_ctx()
        if update_editors:
            _clear_editor_state(page["id"])
            st.session_state[f"review_source_{page['id']}"] = "baseline"

    result = read_pages(
        store,
        pages,
        settings,
        reading_mode=reading_mode,
        allow_rough_overwrite=allow_rough_overwrite,
        progress=show_progress,
        on_page_saved=reset_editor,
        workers=min(FOREGROUND_READ_WORKERS, len(pages)),
    )
    progress.empty()
    return result


def _start_preparation_worker(store: ProjectStore) -> None:
    """Prepare the batch's inspection images in a detached background run.

    The worker is a separate process, so it keeps cleaning pages while the
    user navigates, and it survives browser reloads. It skips pages that
    are already prepared and exits immediately if another worker is
    running, so starting it after every import is safe.
    """
    app_root = Path(__file__).resolve().parents[2]
    script = app_root / "scripts" / "mdcs_preprocess_all.py"
    log_path = store.root / "preprocess_worker.log"
    try:
        with open(log_path, "ab") as log:
            subprocess.Popen(
                [
                    sys.executable,
                    str(script),
                    "--project",
                    str(store.root),
                    "--batch",
                    store.active_batch_id(),
                ],
                cwd=str(app_root),
                stdout=log,
                stderr=log,
                start_new_session=True,
            )
    except Exception:
        # Without the worker every view is still prepared on demand the
        # moment a page is opened, so a spawn failure costs nothing.
        pass


def _move_selected(page_ids: list[str], offset: int) -> None:
    current = st.session_state.get("selected_page_id")
    if current not in page_ids:
        st.session_state["selected_page_id"] = page_ids[0]
        return
    index = page_ids.index(current)
    st.session_state["selected_page_id"] = page_ids[
        max(0, min(len(page_ids) - 1, index + offset))
    ]


def _render_removed_pages(store: ProjectStore) -> None:
    removed_pages = store.archived_pages()
    if not removed_pages:
        return
    batch_id = store.active_batch_id()
    page_by_id = {page["id"]: page for page in removed_pages}
    with st.expander(
        f"Removed pages ({len(removed_pages)})",
        expanded=False,
    ):
        st.caption(
            "Removed pages are hidden from this batch, comparison, and "
            "downloads. Their source images and saved work remain on this "
            "computer and can be restored."
        )
        selected_page_id = st.selectbox(
            "Choose a removed page",
            list(page_by_id),
            format_func=lambda page_id: page_label(page_by_id[page_id]),
            key=f"removed_page_selector_{batch_id}",
        )
        if st.button(
            "Restore page",
            key=f"restore_page_{batch_id}",
        ):
            store.restore_page(selected_page_id)
            st.session_state["selected_page_id"] = selected_page_id
            st.session_state["import_review_notice"] = {
                "level": "success",
                "message": "The page was restored to this batch with its saved work.",
            }
            st.rerun()


@st.cache_data(show_spinner=False, max_entries=24)
def _browser_image(
    path_value: str,
    modified_ns: int,
    rotation: int,
) -> bytes:
    del modified_ns
    from PIL import Image, ImageOps

    path = Path(path_value)
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source)
        if rotation:
            image = image.rotate(-rotation, expand=True, fillcolor="white")
        if image.mode in {"RGBA", "LA"} or "transparency" in image.info:
            foreground = image.convert("RGBA")
            background = Image.new("RGBA", foreground.size, "white")
            image = Image.alpha_composite(background, foreground)
        image = image.convert("RGB")
        if max(image.size) > 2200:
            image.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=88, optimize=True)
        return output.getvalue()


def _editor_key(document: LayoutDocument, block: LayoutBlock) -> str:
    return (
        f"layout_editor_{document.page_id}_{document.extraction_id}_{block.id}"
    )


def _label_key(document: LayoutDocument, block: LayoutBlock) -> str:
    return (
        f"layout_label_{document.page_id}_{document.extraction_id}_{block.id}"
    )


def _accept_key(document: LayoutDocument, block: LayoutBlock) -> str:
    return (
        f"layout_accept_{document.page_id}_{document.extraction_id}_{block.id}"
    )


def _ensure_editor_state(document: LayoutDocument) -> None:
    for block in document.blocks:
        text_key = _editor_key(document, block)
        if text_key not in st.session_state:
            st.session_state[text_key] = block.text
        label_key = _label_key(document, block)
        if label_key not in st.session_state:
            st.session_state[label_key] = block.label or ""
        if block.reconstructed:
            accept_key = _accept_key(document, block)
            if accept_key not in st.session_state:
                st.session_state[accept_key] = block.accepted


def _sync_editor_state(document: LayoutDocument) -> None:
    """Make the native accessibility editor match a studio submission."""

    for block in document.blocks:
        st.session_state[_editor_key(document, block)] = block.text
        st.session_state[_label_key(document, block)] = block.label or ""
        if block.reconstructed:
            st.session_state[_accept_key(document, block)] = block.accepted


def _document_from_state(document: LayoutDocument) -> LayoutDocument:
    values = {
        block.id: str(st.session_state.get(_editor_key(document, block), block.text))
        for block in document.blocks
    }
    labels = {
        block.id: str(
            st.session_state.get(_label_key(document, block), block.label or "")
        )
        for block in document.blocks
    }
    accepted = {
        block.id: bool(
            st.session_state.get(_accept_key(document, block), block.accepted)
        )
        for block in document.blocks
        if block.reconstructed
    }
    return apply_document_edits(document, values, accepted, labels)


def _append_character(state_key: str, character: str) -> None:
    current = str(st.session_state.get(state_key, ""))
    st.session_state[state_key] = unicodedata.normalize("NFC", current + character)


def _use_readable_suggestion(
    state_key: str,
    proposed_text: str,
    label_key: str | None = None,
    proposed_label: str | None = None,
) -> None:
    """Place a proposal in the editor without saving or exporting it."""
    st.session_state[state_key] = unicodedata.normalize("NFC", proposed_text)
    if label_key is not None and proposed_label is not None:
        st.session_state[label_key] = unicodedata.normalize(
            "NFC",
            proposed_label,
        )


def _append_missing_text(state_key: str, text: str) -> None:
    """Append a suggested passage to the end of a section's editor text."""
    current = str(st.session_state.get(state_key, ""))
    joined = f"{current.rstrip()}\n\n{text}" if current.strip() else text
    st.session_state[state_key] = unicodedata.normalize("NFC", joined)


def _missing_text_key(page_id: str) -> str:
    return f"missing_text_{page_id}"


def _dismiss_missing_text(page_id: str) -> None:
    st.session_state.pop(_missing_text_key(page_id), None)


def _generate_missing_text(
    store: ProjectStore,
    page: dict[str, Any],
) -> bool:
    """Ask the AI service for missing-text proposals and keep them in
    session state until the reviewer dismisses them or the page is re-read.
    Returns False when the request failed (an error notice is queued)."""
    key = _missing_text_key(page["id"])
    with st.spinner(
        "Reading the footnotes, nearby pages, and the published reference "
        "to suggest the missing text…"
    ):
        try:
            context = gather_suggestion_context(store, page["id"])
            result = suggest_missing_text(context)
        except VLMError as exc:
            st.session_state.pop(key, None)
            st.session_state["import_review_notice"] = {
                "level": "error",
                "message": f"Missing-text suggestion failed: {exc}",
            }
            return False
    document = store.effective_layout(page["id"])
    st.session_state[key] = {
        "extraction_id": document.extraction_id,
        "provider": result.provider,
        "model": result.model,
        "page_has_missing_text": (
            result.suggestions.page_has_missing_text
        ),
        "summary": result.suggestions.summary,
        "proposals": [
            proposal.model_dump()
            for proposal in result.suggestions.proposals
        ],
    }
    return True


def _render_missing_text_panel(
    document: LayoutDocument,
    page: dict[str, Any],
) -> None:
    """Show AI missing-text proposals beside the current reading.

    Proposals live only in session state: the reviewer places one in the
    editor (then saves) or dismisses the panel. A re-read page invalidates
    them because they were built from the replaced reading."""
    key = _missing_text_key(page["id"])
    stored = st.session_state.get(key)
    if not isinstance(stored, Mapping):
        return
    if stored.get("extraction_id") != document.extraction_id:
        st.session_state.pop(key, None)
        return
    blocks_by_id = {block.id: block for block in document.blocks}
    indices: dict[str, int] = {}
    counts: dict[str, int] = {}
    for block in document.blocks:
        counts[block.kind] = counts.get(block.kind, 0) + 1
        indices[block.id] = counts[block.kind]
    proposals = list(stored.get("proposals", []))
    with st.container(border=True, key=f"missing_text_panel_{page['id']}"):
        st.markdown("### Suggested missing text")
        st.caption(
            "These are plausible reconstructions based on the footnotes, "
            "the surrounding pages, and the published reference. They are "
            "helpful ideas — not exact recoveries of the original wording. "
            "Nothing changes until you place a suggestion in the editor "
            "and press Save Corrections."
        )
        if not proposals:
            st.info(
                str(stored.get("summary", "")).strip()
                or "No missing main text was detected on this page."
            )
        elif str(stored.get("summary", "")).strip():
            st.caption(str(stored["summary"]).strip())
        confidence_names = {
            "low": "low confidence",
            "medium": "medium confidence",
            "high": "high confidence",
        }
        basis_names = {
            "footnote": "based on this page's footnotes",
            "reference_text": "based on the published reference",
            "surrounding_pages": "based on the surrounding pages",
            "combination": "based on several clues together",
        }
        for number, proposal in enumerate(proposals, start=1):
            target_id = proposal.get("target_block_id")
            target_block = blocks_by_id.get(target_id) if target_id else None
            with st.container(border=True):
                st.markdown(
                    f"**Suggestion {number}** · "
                    f"{basis_names.get(proposal.get('basis'), 'basis unknown')}"
                    " · "
                    f"{confidence_names.get(proposal.get('confidence'), 'unrated')}"
                )
                location = str(proposal.get("location", "")).strip()
                if location:
                    st.caption(f"Where it belongs: {location}")
                proposed_block_text = proposal.get("proposed_block_text")
                if target_block is not None and proposed_block_text:
                    editor_key = _editor_key(document, target_block)
                    current_text = str(
                        st.session_state.get(editor_key, target_block.text)
                    )
                    already_used = _same_reading(
                        current_text, str(proposed_block_text)
                    )
                    st.iframe(
                        render_character_diff_html(
                            current_text,
                            str(proposed_block_text),
                            dark_mode=bool(
                                st.session_state.get("dark_mode")
                            ),
                        ),
                        height=250,
                        width="stretch",
                    )
                    st.button(
                        (
                            "Suggestion is in the editor"
                            if already_used
                            else (
                                "Place in the "
                                f"{_block_name(target_block, indices[target_block.id])}"
                                " editor"
                            )
                        ),
                        key=f"place_missing_{page['id']}_{number}",
                        disabled=already_used,
                        on_click=_use_readable_suggestion,
                        args=(editor_key, str(proposed_block_text)),
                        width="stretch",
                    )
                missing_portion = str(
                    proposal.get("missing_text", "")
                ).strip()
                if missing_portion:
                    st.markdown("Suggested missing wording (copyable):")
                    st.code(missing_portion, language=None)
                if target_block is None and missing_portion and document.blocks:
                    ordered_ids = [
                        block.id
                        for block in sorted(
                            document.blocks,
                            key=lambda item: (item.order, item.id),
                        )
                    ]
                    suggested_after = proposal.get("insert_after_block_id")
                    if suggested_after in blocks_by_id:
                        st.caption(
                            "Most logical position: after the "
                            f"{_block_name(blocks_by_id[suggested_after], indices[suggested_after])}."
                        )
                        default_index = ordered_ids.index(suggested_after)
                    else:
                        default_index = 0
                    insert_target = st.selectbox(
                        "Section to receive this passage",
                        ordered_ids,
                        index=default_index,
                        key=f"missing_target_{page['id']}_{number}",
                        format_func=lambda block_id: _block_name(
                            blocks_by_id[block_id], indices[block_id]
                        ),
                    )
                    st.button(
                        "Append to the chosen section",
                        key=f"append_missing_{page['id']}_{number}",
                        on_click=_append_missing_text,
                        args=(
                            _editor_key(
                                document, blocks_by_id[insert_target]
                            ),
                            missing_portion,
                        ),
                        width="stretch",
                    )
                explanation = str(proposal.get("explanation", "")).strip()
                if explanation:
                    st.caption(explanation)
        st.button(
            "Dismiss suggestions",
            key=f"dismiss_missing_{page['id']}",
            on_click=_dismiss_missing_text,
            args=(page["id"],),
        )


def _same_reading(left: str, right: str) -> bool:
    left_value = " ".join(unicodedata.normalize("NFC", left).split())
    right_value = " ".join(unicodedata.normalize("NFC", right).split())
    return left_value == right_value


def _block_name(block: LayoutBlock, index: int) -> str:
    names = {
        "page_header": "Header",
        "page_number": "Printed page number",
        "body_paragraph": "Paragraph",
        "special_passage": "Special passage",
        "footnote": "Footnote",
        "overlay_fragment": "Reconstructed fragment",
    }
    suffix = f" · {block.label}" if block.label else ""
    return f"{names[block.kind]} {index}{suffix}"


def _render_zoomable_path(
    path: Path,
    *,
    name: str,
    rotation: int = 0,
    height: int = 920,
) -> None:
    image_bytes = _browser_image(
        str(path),
        path.stat().st_mtime_ns,
        rotation,
    )
    st.iframe(
        render_zoomable_image_html(
            image_bytes,
            mime_type="image/jpeg",
            alt_text=name,
            dark_frame=bool(st.session_state.get("dark_mode")),
        ),
        height=height,
        width="stretch",
    )


def _render_source_view(
    store: ProjectStore,
    page: dict[str, Any],
    source_mode: str,
    rotation: int,
) -> None:
    if source_mode == "Original photo":
        _render_zoomable_path(
            store.raw_path(page),
            name=f"Original photograph: {page['original_name']}",
            rotation=rotation,
        )
        return

    if source_mode == "Natural cleaned":
        path = store.cleaned_image_path(page["id"])
        description = "Natural cleaned photograph"
    else:
        path = store.processed_path(page["id"])
        description = "High-contrast inspection image"
    if not path.exists():
        # Reading runs also build these files, but a page should be
        # inspectable before anyone commits to a full reading pass.
        try:
            with st.spinner(f"Preparing the {description.lower()}…"):
                preprocess_image(
                    store.raw_path(page),
                    store.processed_path(page["id"]),
                    rotation=rotation,
                    preview_destination=store.cleaned_image_path(page["id"]),
                )
        except Exception as exc:
            empty_state(
                f"{description} not ready",
                f"The view could not be prepared: {exc}",
            )
            return
    _render_zoomable_path(
        path,
        name=f"{description}: {page['original_name']}",
    )


def _render_character_palette(document: LayoutDocument) -> None:
    if not document.blocks:
        return
    st.markdown("#### Ghanaian-language character bar")
    st.caption(
        "Choose a section, then press a character. It is added to the end of "
        "that section so you can move it to the right place."
    )
    options = [block.id for block in document.blocks]
    by_id = {block.id: block for block in document.blocks}
    indices: dict[str, int] = {}
    counts: dict[str, int] = {}
    for block in document.blocks:
        counts[block.kind] = counts.get(block.kind, 0) + 1
        indices[block.id] = counts[block.kind]
    target = st.selectbox(
        "Section to receive the character",
        options,
        key=f"akan_target_{document.page_id}_{document.extraction_id}",
        format_func=lambda block_id: _block_name(
            by_id[block_id], indices[block_id]
        ),
    )
    target_key = _editor_key(document, by_id[target])
    for row_start in range(0, len(GHANAIAN_CHARACTERS), 9):
        row = GHANAIAN_CHARACTERS[row_start : row_start + 9]
        columns = st.columns(len(row))
        for column, character in zip(columns, row):
            column.button(
                character,
                key=(
                    f"akan_button_{document.page_id}_"
                    f"{document.extraction_id}_{target}_"
                    f"{ord(character[0])}_{len(character)}"
                ),
                on_click=_append_character,
                args=(target_key, character),
                width="stretch",
            )


def _render_editor(document: LayoutDocument) -> None:
    suggestions_by_block: dict[str, list[Any]] = {}
    for suggestion in document.suggestions:
        suggestions_by_block.setdefault(suggestion.block_id, []).append(
            suggestion
        )
    heights = {
        "page_header": 100,
        "page_number": 80,
        "body_paragraph": 180,
        "special_passage": 165,
        "footnote": 135,
        "overlay_fragment": 150,
    }
    counts: dict[str, int] = {}
    ordered = sorted(document.blocks, key=lambda block: (block.order, block.id))
    for position, block in enumerate(ordered):
        counts[block.kind] = counts.get(block.kind, 0) + 1
        index = counts[block.kind]
        with st.container(
            key=(
                f"native_block_{block.kind}_{document.page_id}_"
                f"{document.extraction_id}_{block.id}"
            )
        ):
            st.markdown(f"**{_block_name(block, index)}**")
            if block.kind in {
                "special_passage",
                "footnote",
                "overlay_fragment",
            }:
                st.text_input(
                    "Label or footnote number",
                    key=_label_key(document, block),
                    label_visibility="visible",
                )
            st.text_area(
                f"Text for {_block_name(block, index)}",
                key=_editor_key(document, block),
                height=heights[block.kind],
                label_visibility="collapsed",
                placeholder="The extracted text will appear here.",
            )
            if block.verification_status == "confirmed":
                st.success("Checked twice: both readings agree.")
            elif block.verification_status == "disputed":
                st.warning(
                    "Two readings differ. Compare the proposal with the "
                    "photograph before using it."
                )
            elif block.verification_status == "unclear":
                st.warning(
                    "The close-up still has unclear characters. Please "
                    "check this section manually."
                )
            elif block.verification_status == "cropped_or_missing":
                st.warning(
                    "Part of this section is outside the photograph or "
                    "hidden. Retake the page or use a trusted reference."
                )
            for suggestion in suggestions_by_block.get(block.id, []):
                current_value = str(
                    st.session_state.get(
                        _editor_key(document, block),
                        block.text,
                    )
                )
                already_used = _same_reading(
                    current_value,
                    suggestion.proposed_text,
                )
                if suggestion.proposed_label is not None:
                    current_label = str(
                        st.session_state.get(
                            _label_key(document, block),
                            block.label or "",
                        )
                    )
                    already_used = (
                        already_used
                        and _same_reading(
                            current_label,
                            suggestion.proposed_label,
                        )
                    )
                with st.container(border=True):
                    st.markdown("**Proposed close-up reading**")
                    st.caption(
                        "This is not part of the final text unless you use "
                        "it and then press Save Corrections."
                    )
                    st.iframe(
                        render_character_diff_html(
                            block.text,
                            suggestion.proposed_text,
                            dark_mode=bool(
                                st.session_state.get("dark_mode")
                            ),
                        ),
                        height=250,
                        width="stretch",
                    )
                    st.caption(suggestion.explanation)
                    st.button(
                        (
                            "Suggestion is in the editor"
                            if already_used
                            else "Use this suggested reading"
                        ),
                        key=(
                            f"use_suggestion_{document.page_id}_"
                            f"{document.extraction_id}_{suggestion.id}"
                        ),
                        disabled=already_used,
                        on_click=_use_readable_suggestion,
                        args=(
                            _editor_key(document, block),
                            suggestion.proposed_text,
                            _label_key(document, block),
                            suggestion.proposed_label,
                        ),
                        width="stretch",
                    )
            if block.note:
                st.caption(f"Check: {block.note}")
            if block.verification_note:
                st.caption(block.verification_note)
            if block.reconstructed:
                st.checkbox(
                    "Accept and include this repaired fragment in the final text",
                    key=_accept_key(document, block),
                )
            if position < len(ordered) - 1:
                st.divider()


def _show_reading_result(result: ReadingBatchResult) -> None:
    if result.accurate_count:
        st.success(
            f"{result.accurate_count} page(s) received a full-detail AI "
            "reading and independent close-up check."
        )
    if result.rough_count:
        st.warning(
            f"{result.rough_count} rough local draft(s) were created. These "
            "are offline backups, not finished transcriptions."
        )
    for notice in result.notices:
        st.warning(notice)
    for filename, message in result.failures:
        st.error(f"{filename}: {message}")


def _render_background_read_panel(
    store: ProjectStore, status: dict[str, Any]
) -> None:
    pages = store.pages(status.get("batch_id"))
    total = len(pages)
    accurate = rough = done = 0
    for item in pages:
        page_status = store.layout_status(item["id"])
        if page_status["has_reading"]:
            done += 1
        if page_status["provider"] in ACCURATE_AI_PROVIDERS:
            accurate += 1
        elif page_status["provider"] == "local_tesseract":
            rough += 1
    accurate_mode = status.get("mode") == "accurate"
    breakdown = (
        f"{accurate} read accurately, {rough} rough draft(s), "
        f"{total - done} unread"
    )
    if status["running"]:
        st.info(
            f"A background reading run is working through this batch: "
            f"{done} of {total} pages have a reading so far "
            f"({breakdown}). It keeps going even if you close the browser "
            "or restart the app — finished pages appear below as they are "
            "saved."
        )
        if total:
            st.progress((accurate if accurate_mode else done) / total)
        if status.get("log_tail"):
            with st.expander("Reading progress log"):
                st.code("\n".join(status["log_tail"]), language=None)
        if st.button("Stop background reading", key="stop_background_read"):
            stop_background_read(store.root)
            st.rerun()
    else:
        st.success(
            f"The background reading run has finished: {done} of {total} "
            f"pages now have a reading ({breakdown})."
        )
        if accurate_mode and rough:
            st.warning(
                f"{rough} page(s) still hold only a rough local draft — "
                "the AI reading did not succeed for them. Use the "
                "“Re-read rough page(s) accurately with AI” button below "
                "to retry just those pages."
            )
        if status.get("log_tail"):
            with st.expander("Reading result log"):
                st.code("\n".join(status["log_tail"]), language=None)
        if st.button("Dismiss", key="dismiss_background_read"):
            dismiss_background_read(store.root)
            st.rerun()


_SCATTERED_CONFIDENCE_LABELS = {
    CONFIDENT: "✅ Placed with page-boundary evidence",
    LINKED: "🔗 Placed by matching text",
    UNCERTAIN: "❓ Needs your decision",
    DUPLICATE: "♻️ Duplicate of an existing book page",
}


def _classify_book_upload(filename: str, data: bytes) -> dict:
    """Text file, scanned pages, or unreadable — mirrors Compare & Review."""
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


def _render_scattered_book_status(store: ProjectStore, status: dict) -> None:
    progress = book_read_progress(store)
    done = progress["done"] if progress else 0
    total = progress["total"] if progress else 0
    if status["running"]:
        st.info(
            "MDCS is reading the main book on this computer — free, no AI "
            f"credits. {done} of {total} pages are done so far; every "
            "finished page is saved immediately."
        )
        if total:
            st.progress(done / total)
        if st.button(
            "Stop reading the main book", key="stop_scattered_book_read"
        ):
            stop_book_read(store.root)
            st.rerun()
        return
    if total and done >= total:
        st.success(
            f"The main book has been read: all {total} pages have text. "
            "You can now find the placements below."
        )
    else:
        st.warning(
            f"The book reading stopped partway: {done} of {total} pages "
            "have text. Everything read so far is saved — continue "
            "whenever you like."
        )
        if st.button(
            "Continue reading the main book",
            type="primary",
            key="resume_scattered_book_read",
        ):
            try:
                start_book_read(
                    store.root, batch_id=store.active_batch_id()
                )
            except RuntimeError as exc:
                st.error(str(exc))
                return
            st.rerun()
    if st.button("Dismiss", key="dismiss_scattered_book_read"):
        dismiss_book_read(store.root)
        st.rerun()


def _render_scattered_book_panel(store: ProjectStore) -> None:
    st.markdown("#### 📖 Main book")
    status = book_read_status(store.root)
    status_is_here = bool(
        status is not None
        and status.get("batch_id") == store.active_batch_id()
    )
    read_running = bool(status is not None and status["running"])
    if status_is_here:
        if read_running:

            @st.fragment(run_every="10s")
            def _live_scattered_book_panel() -> None:
                current = book_read_status(store.root)
                if current is None:
                    return
                if not current["running"]:
                    # The run just finished; refresh the whole page so the
                    # placement panel below sees the finished book.
                    st.rerun(scope="app")
                _render_scattered_book_status(store, current)

            _live_scattered_book_panel()
        else:
            _render_scattered_book_status(store, status)
    elif read_running:
        st.info(
            "The book reader is busy with another batch's book right now. "
            "Wait for it to finish before reading the main book here."
        )

    book_pages = load_book_pages(store)
    if book_pages and not read_running:
        readable = sum(1 for page in book_pages if page.text)
        st.caption(
            f"The main book is saved: {len(book_pages)} page(s), "
            f"{readable} with text. Uploading new files replaces it."
        )
    elif not book_pages and not list_book_uploads(store):
        st.caption(
            "Upload the full main book here — a PDF or the page photos. "
            "It is read page by page on this computer (free), so MDCS can "
            "say exactly which book page each found sheet falls after."
        )

    nonce = int(st.session_state.get("scattered_book_upload_nonce", 0))
    uploads = st.file_uploader(
        "Upload the main book (PDF or page images)",
        type=[
            "pdf",
            "jpg", "jpeg", "png", "tif", "tiff", "bmp", "webp",
            "heic", "heif", "avif", "gif",
        ],
        accept_multiple_files=True,
        key=f"scattered_book_uploads_{nonce}",
        help=(
            "Several files are combined in filename order. The book is "
            "read on this computer — no AI credits are used for it."
        ),
    )
    if not uploads:
        return
    ordered = sorted(uploads, key=lambda upload: upload.name.lower())
    items = [
        (upload, _classify_book_upload(upload.name, upload.getvalue()))
        for upload in ordered
    ]
    for upload, classification in items:
        if classification["kind"] == "error":
            st.error(f"{upload.name}: {classification['message']}")
    readable_items = [
        (upload, classification)
        for upload, classification in items
        if classification["kind"] != "error"
    ]
    if not readable_items:
        return
    text_only = all(
        classification["kind"] == "text"
        for _, classification in readable_items
    )
    if text_only:
        st.warning(
            "These files hold selectable text without page boundaries, so "
            "MDCS cannot say which printed page a sheet falls after. "
            "Upload the book as a scanned PDF or page photos instead."
        )
        return
    scanned_pages = sum(
        classification.get("page_count", 0)
        for _, classification in readable_items
        if classification["kind"] == "scanned"
    )
    if st.button(
        f"Save and read the main book ({scanned_pages} page(s), free)",
        type="primary",
        disabled=read_running,
        key="save_scattered_book",
        help=(
            "Saves the files into this workspace first, so a refresh never "
            "loses them, then reads every page on this computer."
        ),
    ):
        save_book_uploads(
            store,
            [
                (upload.name, upload.getvalue())
                for upload, _ in readable_items
            ],
        )
        try:
            start_book_read(store.root, batch_id=store.active_batch_id())
        except RuntimeError as exc:
            st.error(str(exc))
            return
        st.session_state["scattered_book_upload_nonce"] = nonce + 1
        st.rerun()


def _scattered_edited_value(value: Any) -> int | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN from a cleared cell
        return None
    return int(number)


def _render_scattered_placements(store: ProjectStore) -> None:
    st.markdown("#### 🧩 Where the sheets fall")
    notice = st.session_state.pop("scattered_notice", None)
    if notice:
        st.success(notice)
    book_pages = load_book_pages(store)
    readable_book = [page for page in book_pages if page.text]
    pages = store.pages()
    read_sheets = sum(
        1 for page in pages if store.effective_text(page["id"]).strip()
    )
    ready = bool(readable_book) and read_sheets > 0
    if not ready:
        missing: list[str] = []
        if not readable_book:
            missing.append("the main book needs to be uploaded and read")
        if not read_sheets:
            missing.append(
                "at least one sheet needs a reading (upload the sheet "
                "photos in the batch panel above and read them with AI)"
            )
        st.caption("Before placements can run: " + "; ".join(missing) + ".")
    if st.button(
        "🔍 Find placements",
        type="primary",
        disabled=not ready,
        key="find_scattered_placements",
        help=(
            "Matches every sheet's words against the whole book, then "
            "checks the page boundaries — a word split in half at the end "
            "of a book page that finishes at the start of a sheet is the "
            "strongest cue. Nothing is changed until you save."
        ),
    ):
        with st.spinner("Matching every sheet against the main book…"):
            proposal = propose_store_scattered_placements(store)
            save_placements(store, proposal)
            st.session_state["scattered_placement_proposal"] = proposal

    proposal = st.session_state.get("scattered_placement_proposal")
    if not isinstance(proposal, ScatteredProposal):
        proposal = load_placements(store)
        if proposal is not None:
            st.session_state["scattered_placement_proposal"] = proposal
    if not isinstance(proposal, ScatteredProposal):
        return

    stale_reasons = placements_stale(store, proposal)
    if stale_reasons:
        st.warning(
            "These placements may be out of date: "
            + "; ".join(stale_reasons)
            + ". Select “Find placements” again to refresh them."
        )

    summary = st.columns(3)
    summary[0].metric("Placed", proposal.placed_count)
    summary[1].metric("Duplicates", proposal.duplicate_count)
    summary[2].metric("Need a decision", proposal.uncertain_count)
    st.caption(
        "Every sheet is listed with the evidence behind its position. To "
        "correct one, edit the “Insert after book page” column (0 means "
        "before page 1) or untick “Include in book”, then save. The Twi "
        "text itself is never changed."
    )
    rows = [
        {
            "Sheet": placement.page_name,
            "Insert after book page": placement.after_book_page,
            "Include in book": placement.include_in_book,
            "Placement": _SCATTERED_CONFIDENCE_LABELS.get(
                placement.confidence, placement.confidence
            ),
            "Why it sits here": "; ".join(placement.signals),
        }
        for placement in proposal.placements
    ]
    edited = st.data_editor(
        rows,
        column_config={
            "Insert after book page": st.column_config.NumberColumn(
                "Insert after book page",
                min_value=0,
                max_value=max(proposal.book_page_count, 1),
                step=1,
            ),
            "Include in book": st.column_config.CheckboxColumn(
                "Include in book"
            ),
        },
        disabled=["Sheet", "Placement", "Why it sits here"],
        hide_index=True,
        width="stretch",
        key=f"scattered_placement_editor_{store.active_batch_id()}",
    )
    if st.button("Save these placements", key="save_scattered_placements"):
        changed = False
        for row, placement in zip(edited, proposal.placements):
            new_after = _scattered_edited_value(
                row.get("Insert after book page")
            )
            new_include = bool(row.get("Include in book"))
            if new_after != placement.after_book_page:
                placement.after_book_page = new_after
                placement.manual_override = True
                changed = True
            if new_include != placement.include_in_book:
                placement.include_in_book = new_include
                placement.manual_override = True
                changed = True
        save_placements(store, proposal)
        st.session_state["scattered_placement_proposal"] = proposal
        st.session_state["scattered_notice"] = (
            "The placements are saved."
            + (
                " The Export page's Scattered letters section now follows "
                "them."
                if changed
                else ""
            )
        )
        st.rerun()

    page_ids = {page["id"] for page in pages}
    st.markdown("##### Each sheet's Twi text")
    st.caption(
        "The text is exactly as transcribed — copy it with the button in "
        "the corner of each block, or open the sheet in the studio to "
        "correct it."
    )
    for placement in proposal.placements:
        with st.expander(
            f"{placement.page_name} — {position_label(placement)}"
        ):
            for signal in placement.signals:
                st.caption(f"• {signal}")
            text = (
                store.effective_text(placement.page_id)
                if placement.page_id in page_ids
                else ""
            )
            if text.strip():
                st.code(text, language=None)
            else:
                st.caption("No reading saved for this sheet yet.")
            if placement.page_id in page_ids and st.button(
                "Edit this sheet in the studio",
                key=f"edit_scattered_{placement.page_id}",
            ):
                st.session_state["selected_page_id"] = placement.page_id
                st.session_state["selected_page_backup"] = placement.page_id
                st.rerun()


def _issue_lines(issue: PageIssue) -> None:
    """One reported hole in the book's flow, in plain language."""
    st.write(issue.description)
    if issue.excerpt:
        st.code(issue.excerpt, language=None)
    if issue.suggestions:
        st.markdown("**Found sheets that can fill this:**")
        for suggestion in issue.suggestions:
            marker = "✅" if suggestion.already_placed else "🧩"
            st.caption(
                f"{marker} {suggestion.page_name} — {suggestion.reason}"
            )
    else:
        st.caption(
            "None of the found sheets matches this place yet — if the "
            "missing sheet turns up later, upload and read it, then "
            "check here again."
        )


def _render_book_flow_check(store: ProjectStore) -> None:
    st.markdown("#### 📖 Book flow check")
    report = build_store_flow_report(store)
    if not report.readable_count:
        st.caption(
            "Once the main book above is read, this check walks it page "
            "by page and points at every hole in the text."
        )
        return
    st.caption(
        "The whole book is read in page order, start to finish. Every "
        "place the text stops flowing — an empty page, a word or "
        "sentence that breaks off and never continues, an empty "
        "quotation — is listed below, together with any found sheet "
        "whose words fill that exact hole."
    )
    gaps = report.gaps
    checks = report.checks
    summary = st.columns(3)
    summary[0].metric("Book pages read", report.readable_count)
    summary[1].metric("Missing text found", len(gaps))
    summary[2].metric("Worth a look", len(checks))
    if not report.issues:
        st.success(
            f"The book reads continuously from page 1 to page "
            f"{report.page_count} — no empty sections, broken sentences, "
            "or empty quotations were found."
        )
        return
    for issue in gaps:
        title = ISSUE_TITLES.get(issue.kind, issue.kind)
        filled = " · a found sheet fits here" if issue.suggestions else ""
        with st.expander(
            f"Book page {issue.book_page} — {title}{filled}"
        ):
            _issue_lines(issue)
    if checks:
        with st.expander(
            f"Worth a look ({len(checks)}) — small oddities that may "
            "just be reading noise"
        ):
            for issue in checks:
                title = ISSUE_TITLES.get(issue.kind, issue.kind)
                st.markdown(f"**Book page {issue.book_page} — {title}**")
                _issue_lines(issue)
                st.divider()


def _render_scattered_sheets(store: ProjectStore) -> None:
    """The scattered sheets workspace, or the card that opens it."""
    if not is_scattered_batch(store.active_batch()):
        with st.container(border=True, key="scattered_intro_panel"):
            st.markdown("### 📄 Scattered sheets")
            st.caption(
                "Found loose prints from the manuscript? The scattered "
                "sheets workspace matches each found sheet against the "
                "full main book and works out exactly which page it falls "
                "after — using the split words and unfinished sentences "
                "at the page breaks as the cue. The complete book is then "
                "ready on the Export page."
            )
            if st.button(
                "Open the scattered sheets workspace",
                key="open_scattered_workspace",
            ):
                target = ensure_scattered_batch(store)
                st.session_state["pending_batch_selection"] = target["id"]
                st.rerun()
        return
    with st.container(border=True, key="scattered_panel"):
        st.markdown("### 📄 Scattered sheets")
        st.caption(
            "This is the scattered sheets workspace. Upload the found "
            "sheet photos in the batch panel above and read them with "
            "“Read Accurately with AI” — the Twi text is kept exactly as "
            "written, never translated. Then upload the main book below "
            "and let MDCS find where each sheet falls."
        )
        _render_scattered_book_panel(store)
        st.divider()
        _render_scattered_placements(store)
        st.divider()
        _render_book_flow_check(store)


def render(store: ProjectStore) -> None:
    page_header(
        "Import & Review",
        "Add page photographs, reconstruct the book layout, and correct each section.",
    )
    background_status = background_read_status(store.root)
    background_active = bool(
        background_status is not None and background_status["running"]
    )
    if background_status is not None:
        if background_active:

            @st.fragment(run_every="10s")
            def _live_background_panel() -> None:
                current = background_read_status(store.root)
                if current is None:
                    return
                if not current["running"]:
                    # The run just finished; refresh the whole page so the
                    # review list below picks up the new readings.
                    st.rerun(scope="app")
                _render_background_read_panel(store, current)

            _live_background_panel()
        else:
            _render_background_read_panel(store, background_status)
    local_diagnostics = runtime_diagnostics()
    online_diagnostics = vlm_diagnostics(high_accuracy=True)

    with st.container(border=True, key="batch_upload_panel"):
        st.markdown("### Batch image upload")
        st.caption(
            "Choose one or several page photographs — a whole folder of "
            "hundreds at once is fine. They will stay in the order shown."
        )
        # The uploader key is versioned so a finished import can retire the
        # widget instance; otherwise every uploaded byte stays pinned in
        # session memory for the rest of the session.
        uploader_nonce = int(st.session_state.get("batch_upload_nonce", 0))
        uploads = st.file_uploader(
            "Choose manuscript images",
            accept_multiple_files=True,
            help=(
                "Any image file works — JPG, PNG, HEIC, TIFF, and more — up "
                f"to {MAX_UPLOAD_MEGABYTES} MB each. Files that are not "
                "readable images are reported by name after import."
            ),
            key=f"batch_page_uploads_{uploader_nonce}",
        )
        import_clicked = st.button(
            (
                f"Add {len(uploads)} image(s) to this batch"
                if uploads
                else "Add images to this batch"
            ),
            disabled=not uploads,
            width="stretch",
            key="import_images_only",
            help=(
                "Saves the chosen photographs into this batch right away, "
                "without starting any reading. Reading can then be run "
                "whenever you are ready, including in smaller groups."
            ),
        )
        if import_clicked and uploads:
            total = len(uploads)
            progress = st.progress(
                0.0, text=f"Importing 0 of {total} image(s)…"
            )
            added_count = 0
            skipped_count = 0
            import_errors: list[dict[str, str]] = []
            first_added_id = None
            chunk_size = 20
            for start in range(0, total, chunk_size):
                chunk = uploads[start : start + chunk_size]
                result = store.add_uploads(
                    (upload.name, upload.getvalue()) for upload in chunk
                )
                added_count += len(result["added"])
                skipped_count += len(result["skipped"])
                import_errors.extend(result["errors"])
                if first_added_id is None and result["added"]:
                    first_added_id = result["added"][0]["id"]
                done = min(start + chunk_size, total)
                progress.progress(
                    done / total,
                    text=f"Importing {done} of {total} image(s)…",
                )
            progress.empty()
            if first_added_id:
                st.session_state["selected_page_id"] = first_added_id
            message = f"{added_count} image(s) imported into this batch."
            if added_count:
                _start_preparation_worker(store)
                message += (
                    " Image cleaning has started in the background; the "
                    "inspection views become available page by page."
                )
            if skipped_count:
                message += (
                    f" {skipped_count} duplicate(s) were already in the "
                    "project."
                )
            if import_errors:
                message += (
                    f" {len(import_errors)} file(s) could not be imported."
                )
            st.session_state["import_review_notice"] = {
                "level": "warning" if import_errors else "success",
                "message": message,
            }
            if import_errors:
                st.session_state["import_review_errors"] = import_errors
            st.session_state["batch_upload_nonce"] = uploader_nonce + 1
            st.rerun()
        waiting_pages = [
            page
            for page in store.pages()
            if page.get("status") in {"uploaded", "failed"}
        ]
        has_pages_to_read = bool(uploads or waiting_pages)
        accurate_ready = bool(online_diagnostics.get("ready", False))
        local_ready = bool(local_diagnostics.get("ready", False))
        # Only one reading action is offered up front: the one that actually
        # produces usable text here. The other stays reachable and explained
        # under "Other ways to read" instead of competing for the same click.
        accurate_button = {
            "label": "Read Accurately with AI",
            "disabled": not has_pages_to_read or not accurate_ready
            or not local_ready or background_active,
            "key": "read_accurately",
            "help": (
                "Creates a careful structured reading and keeps uncertain "
                "wording separate for review."
            ),
        }
        rough_button = {
            "label": "Create Rough Local Draft",
            "disabled": not has_pages_to_read or not local_ready
            or background_active,
            "key": "create_rough_local_draft",
            "help": (
                "Works offline, but usually needs substantial correction on "
                "dense, damaged, or Akan/Twi pages."
            ),
        }
        primary, secondary = (
            (accurate_button, rough_button)
            if accurate_ready
            else (rough_button, accurate_button)
        )
        primary_clicked = st.button(
            primary["label"],
            type="primary",
            disabled=primary["disabled"],
            width="stretch",
            key=primary["key"],
            help=primary["help"],
        )
        if accurate_ready:
            st.caption(
                "Accurate reading starts only when you press the button. "
                "Your pages are sent to the configured AI service, and "
                "uncertain wording stays separate for your review."
            )
        else:
            st.warning(
                "Accurate reading is not configured, so the rough local draft "
                "is the reading available here. It will need much more "
                "proofreading, especially for Ghanaian or phonetic characters."
            )
        with st.expander(
            "Other ways to read these pages",
            expanded=False,
        ):
            if accurate_ready:
                st.caption(
                    "**Create Rough Local Draft** reads the pages on this "
                    "computer with Tesseract. Nothing is sent anywhere, so it "
                    "is useful without internet or while the AI service is "
                    "unavailable. It frequently replaces Ghanaian or phonetic "
                    "characters with English-looking letters, so accurate "
                    "reading is the better first choice whenever it works."
                )
            else:
                st.caption(
                    "**Read Accurately with AI** stays unavailable until an "
                    "OpenAI API key is configured. See the README section "
                    "\"Accurate AI page reading\". It reads the page "
                    "structure far more reliably, including Ghanaian and "
                    "phonetic characters."
                )
            secondary_clicked = st.button(
                secondary["label"],
                disabled=secondary["disabled"],
                width="stretch",
                key=secondary["key"],
                help=secondary["help"],
            )
        accurate_clicked = (
            primary_clicked if accurate_ready else secondary_clicked
        )
        rough_clicked = (
            secondary_clicked if accurate_ready else primary_clicked
        )
        if waiting_pages:
            st.caption(
                f"{len(waiting_pages)} previously imported page(s) will also be processed."
            )
        settings = _reading_options()

        # Pages whose only reading is a rough local draft are invisible to
        # the batch buttons above (their status is already "ocr_complete"),
        # so they get their own recovery action.
        rough_only_pages = (
            [
                page
                for page in pages_needing_reading(store, scope="not-accurate")
                if store.layout_status(page["id"])["provider"]
                == "local_tesseract"
            ]
            if accurate_ready and local_ready and not background_active
            else []
        )
        if rough_only_pages:
            reread_rough_clicked = st.button(
                f"Re-read {len(rough_only_pages)} rough page(s) accurately "
                "with AI",
                key="reread_rough_pages",
                width="stretch",
                help=(
                    "Upgrades every page that only has a rough local draft "
                    "to a full-detail AI reading. Pages that already have "
                    "an accurate AI reading are left alone."
                ),
            )
            if reread_rough_clicked:
                if len(rough_only_pages) > BACKGROUND_READ_THRESHOLD:
                    start_background_read(
                        store.root,
                        batch_id=store.active_batch_id(),
                        mode="accurate",
                        language=str(settings.get("language", "eng")),
                        send_to_ai=True,
                    )
                    st.rerun()
                reading_result = _read_pages(
                    store,
                    rough_only_pages,
                    settings,
                    reading_mode="accurate_ai",
                    update_editors=True,
                )
                _show_reading_result(reading_result)

        if accurate_clicked or rough_clicked:
            reading_mode: ReadingMode = (
                "accurate_ai" if accurate_clicked else "rough_local"
            )
            result = (
                store.add_uploads(
                    (upload.name, upload.getvalue()) for upload in uploads
                )
                if uploads
                else {"added": [], "skipped": [], "errors": []}
            )
            added = result["added"]
            if added:
                st.session_state["selected_page_id"] = added[0]["id"]

            pages_to_process = [
                page
                for page in store.pages()
                if page.get("status") in {"uploaded", "failed"}
            ]
            if pages_to_process and local_diagnostics.get("ready", False):
                if len(pages_to_process) > BACKGROUND_READ_THRESHOLD:
                    # A run this size cannot live inside the script thread —
                    # any rerun would kill it partway. Hand it to a detached
                    # process and let the progress panel above track it.
                    start_background_read(
                        store.root,
                        batch_id=store.active_batch_id(),
                        mode=(
                            "accurate"
                            if reading_mode == "accurate_ai"
                            else "rough"
                        ),
                        language=str(settings.get("language", "eng")),
                        send_to_ai=reading_mode == "accurate_ai",
                    )
                    st.rerun()
                reading_result = _read_pages(
                    store,
                    pages_to_process,
                    settings,
                    reading_mode=reading_mode,
                    update_editors=True,
                )
                _show_reading_result(reading_result)
            elif pages_to_process:
                st.warning(
                    "Your pages were imported, but the local image-reading tools "
                    "need setup before the text can be prepared."
                )
            elif uploads and not result["errors"]:
                st.info("Those images are already in this project.")

            if result["skipped"]:
                st.info(
                    f"{len(result['skipped'])} duplicate image(s) were already in the project."
                )
            for error in result["errors"]:
                st.error(f"{error['name']}: {error['error']}")

    _render_scattered_sheets(store)
    _render_removed_pages(store)
    pages = store.pages()
    notice = st.session_state.pop("import_review_notice", None)
    if notice:
        message = str(notice.get("message", ""))
        if notice.get("level") == "error":
            st.error(message)
        elif notice.get("level") == "warning":
            st.warning(message)
        else:
            st.success(message)
    import_errors_pending = st.session_state.pop("import_review_errors", None)
    if import_errors_pending:
        for error in import_errors_pending:
            st.error(f"{error['name']}: {error['error']}")

    if not pages:
        empty_state(
            "No pages have been added",
            "Use the batch upload area above to choose manuscript photographs.",
        )
        return

    page_ids = [page["id"] for page in pages]
    page_by_id = {page["id"]: page for page in pages}
    # The page picker renders below the re-read buttons, so a rerun triggered
    # by those buttons ends the script before the picker is instantiated and
    # Streamlit then discards its widget state. This plain session key is
    # never tied to a widget, so it survives and restores the selection.
    selection_backup = st.session_state.get("selected_page_backup")
    if st.session_state.get("selected_page_id") not in page_ids:
        st.session_state["selected_page_id"] = (
            selection_backup if selection_backup in page_ids else page_ids[0]
        )
    st.session_state["selected_page_backup"] = st.session_state[
        "selected_page_id"
    ]

    st.markdown("### Review pages")
    page_statuses = {
        item["id"]: store.layout_status(item["id"]) for item in pages
    }
    unread_count = sum(
        1
        for item in pages
        if not page_statuses[item["id"]]["has_reading"]
    )
    rough_page_count = sum(
        1
        for item in pages
        if page_statuses[item["id"]]["provider"] == "local_tesseract"
    )
    if unread_count:
        st.caption(
            f"{len(pages) - unread_count} of {len(pages)} pages have a "
            f"reading. {unread_count} page(s) are still waiting — the "
            "**Read Accurately with AI** button above processes every "
            "waiting page in one run."
        )
    else:
        st.caption(f"All {len(pages)} pages in this batch have a reading.")
    if rough_page_count:
        st.caption(
            f"⚠ {rough_page_count} page(s) hold only a rough local draft "
            "(marked in the page list). The **Re-read rough page(s) "
            "accurately with AI** button above upgrades all of them in one "
            "run."
        )
    prepared_count = sum(
        1
        for item in pages
        if store.processed_path(item["id"]).exists()
        and store.cleaned_image_path(item["id"]).exists()
    )
    if prepared_count < len(pages):
        st.caption(
            f"{prepared_count} of {len(pages)} pages have their cleaned "
            "inspection images so far. Cleaning continues in the "
            "background, and any page you open is prepared on the spot."
        )
    # Selection lives in session state, so the page picker itself is rendered
    # further down, directly above the Digitization Studio, keeping Previous
    # and Next beside the workspace they change.
    selected_page_id = st.session_state["selected_page_id"]
    selected_index = page_ids.index(selected_page_id)

    page = store.get_page(selected_page_id)
    source_key = f"review_source_{page['id']}"
    review_source = st.session_state.get(source_key, "saved")
    document = (
        store.baseline_layout(page["id"])
        if review_source == "baseline"
        else store.effective_layout(page["id"])
    )
    studio_key = (
        f"studio_editor_{page['id']}_{document.extraction_id}"
    )
    studio_reset_key = (
        f"studio_reset_{page['id']}_{document.extraction_id}"
    )
    if st.session_state.pop(studio_reset_key, False):
        st.session_state.pop(studio_key, None)
    _ensure_editor_state(document)
    live_document = _document_from_state(document)
    studio_state = st.session_state.get(studio_key)
    draft_submission = (
        studio_state.get("draft")
        if isinstance(studio_state, Mapping)
        else None
    )
    if isinstance(draft_submission, Mapping):
        try:
            live_document, _ = apply_editor_submission(
                document,
                draft_submission,
            )
        except ValueError:
            if isinstance(studio_state, dict):
                studio_state["draft"] = None
        else:
            _sync_editor_state(live_document)

    layout_status = store.layout_status(page["id"])
    has_reading = bool(layout_status["has_reading"])
    page_is_source_checked = store.is_page_source_checked(page["id"])
    has_close_up_check = any(
        block.verification_status != "not_checked"
        for block in document.blocks
    )
    if not has_reading:
        source_name = "Not read yet"
    elif document.provider == "human_review":
        source_name = (
            "Saved edits · rough local source"
            if layout_status["provider"] == "local_tesseract"
            else "Saved edits · AI source"
        )
    elif (
        layout_status["provider"] in ACCURATE_AI_PROVIDERS
        and has_close_up_check
    ):
        source_name = "AI reading + close-up check"
    elif layout_status["provider"] in ACCURATE_AI_PROVIDERS:
        source_name = "AI page reading"
    elif layout_status["provider"] == "local_tesseract":
        source_name = "Rough local draft"
    else:
        source_name = "Saved reading"
    accurate_ready = bool(online_diagnostics.get("ready", False))
    local_ready = bool(local_diagnostics.get("ready", False))
    accurate_reread_label = (
        "Re-read Accurately with AI" if has_reading else "Read Accurately with AI"
    )
    rough_reread_label = (
        "Rebuild Rough Draft" if has_reading else "Create Rough Local Draft"
    )
    technical_notes = list(
        dict.fromkeys(
            note.strip()
            for note in document.warnings
            if note.strip()
        )
    )
    # The confirmation checkbox lives inside the popover, so its state is read
    # up front from session state; toggling it reruns the script before this
    # line executes again.
    replacing_ai_with_rough = (
        layout_status["provider"] not in ACCURATE_AI_PROVIDERS
        or bool(
            st.session_state.get(f"allow_rough_overwrite_{page['id']}", False)
        )
    )

    # One row holds the page status, the main reading actions, and the rarely
    # used tools, so the page picker below stays beside the Digitization
    # Studio instead of being pushed away by captions and expanders.
    status_row = st.columns([1.05, 1.4, 1.7, 1.55, 1.2])
    status_row[0].markdown(
        f'<span class="mdcs-pill">{status_label(page)}</span>',
        unsafe_allow_html=True,
    )
    status_row[1].markdown(
        f'<span class="mdcs-pill">{source_name}</span>',
        unsafe_allow_html=True,
    )
    accurate_reread_clicked = False
    rough_reread_clicked = False
    with status_row[2]:
        if accurate_ready:
            accurate_reread_clicked = st.button(
                accurate_reread_label,
                type="primary",
                disabled=not local_ready,
                key=f"accurate_reread_{page['id']}",
                width="stretch",
                help=(
                    "Reads only this page with the configured AI service. A "
                    "failed attempt never replaces the saved reading, and "
                    "human corrections are preserved."
                ),
            )
        else:
            rough_reread_clicked = st.button(
                rough_reread_label,
                type="primary",
                disabled=not local_ready or not replacing_ai_with_rough,
                key=f"rough_reread_{page['id']}",
                width="stretch",
                help=(
                    "Works offline but is less reliable for Ghanaian-language "
                    "characters."
                ),
            )
    suggest_clicked = status_row[3].button(
        "Suggest Missing Text",
        disabled=not has_reading or not accurate_ready,
        key=f"suggest_missing_{page['id']}",
        width="stretch",
        help=(
            "Uses this page's footnotes, the surrounding pages, and the "
            "published reference to suggest what missing or damaged main "
            "text could have said. The suggestion is an idea for review — "
            "it never changes the saved text by itself."
        ),
    )
    with status_row[4].popover("Page tools", width="stretch"):
        if layout_status["provider"] in ACCURATE_AI_PROVIDERS:
            st.caption(
                "AI readings are checked by section; review anything marked "
                "unclear or disputed."
            )
        elif layout_status["provider"] == "local_tesseract":
            st.caption(
                "Local reader score (not accuracy): "
                f"{quality_display(page.get('ocr_confidence'))}"
            )
        else:
            st.caption(
                "No text reading exists yet. Choose accurate reading or "
                "create a rough local draft."
            )
        st.caption(
            "Reading actions process only this page. A failed attempt never "
            "replaces the saved reading, and human corrections are preserved "
            "when a page is processed again."
        )
        if accurate_ready:
            st.caption(
                f"**{rough_reread_label}** reads this page offline with "
                "Tesseract. Use it when the AI service is unavailable. It is "
                "markedly less reliable for Ghanaian and phonetic characters, "
                "so replacing a saved AI reading needs the confirmation below."
            )
            if layout_status["provider"] in ACCURATE_AI_PROVIDERS:
                st.checkbox(
                    "Allow a rough local draft to replace this saved AI reading",
                    value=False,
                    key=f"allow_rough_overwrite_{page['id']}",
                    help=(
                        "The current AI result remains in project history, but "
                        "the rough draft would become the text shown in the "
                        "workspace."
                    ),
                )
                replacing_ai_with_rough = bool(
                    st.session_state.get(
                        f"allow_rough_overwrite_{page['id']}", False
                    )
                )
            rough_reread_clicked = st.button(
                rough_reread_label,
                disabled=not local_ready or not replacing_ai_with_rough,
                key=f"rough_reread_{page['id']}",
                width="stretch",
                help=(
                    "Works offline but is less reliable for Ghanaian-language "
                    "characters. Confirm replacement above when an AI reading "
                    "exists."
                ),
            )
        else:
            st.caption(
                "**Read Accurately with AI** stays unavailable until an "
                "OpenAI API key is configured. See the README section "
                "\"Accurate AI page reading\"."
            )
            accurate_reread_clicked = st.button(
                accurate_reread_label,
                disabled=True,
                key=f"accurate_reread_{page['id']}",
                width="stretch",
                help=(
                    "Processes this page with the configured AI service once a "
                    "key is available."
                ),
            )
            if layout_status["provider"] in ACCURATE_AI_PROVIDERS:
                st.checkbox(
                    "Allow a rough local draft to replace this saved AI reading",
                    value=False,
                    key=f"allow_rough_overwrite_{page['id']}",
                    help=(
                        "The current AI result remains in project history, but "
                        "the rough draft would become the text shown in the "
                        "workspace."
                    ),
                )
        if technical_notes:
            st.divider()
            st.caption(
                f"**Technical page notes ({len(technical_notes)})** — saved "
                "reading and layout observations for troubleshooting or later "
                "improvements. They do not change the transcription."
            )
            for index, note in enumerate(technical_notes, start=1):
                st.caption(f"{index}. {note}")

    if (
        layout_status["provider"] == "local_tesseract"
        and not page_is_source_checked
    ):
        st.error(
            "This page is still based on a rough local reading, not a literal "
            "transcription. It may replace Ghanaian or phonetic characters "
            "with English-looking text. Do not treat it as ready for copying, "
            "comparison, or final export until it has been read accurately or "
            "checked character by character against the photograph."
        )
    elif page_is_source_checked:
        st.success(
            "A reviewer marked this exact saved version as checked against "
            "the photograph. Any further edit or reread will remove that mark."
        )

    if accurate_reread_clicked or rough_reread_clicked:
        reread_mode: ReadingMode = (
            "accurate_ai" if accurate_reread_clicked else "rough_local"
        )
        reading_result = _read_pages(
            store,
            [page],
            settings,
            reading_mode=reread_mode,
            update_editors=True,
            allow_rough_overwrite=(
                reread_mode == "rough_local"
                and replacing_ai_with_rough
            ),
        )
        if reading_result.failures:
            st.session_state["import_review_notice"] = {
                "level": "error",
                "message": (
                    f"{reading_result.failures[0][0]}: "
                    f"{reading_result.failures[0][1]}"
                ),
            }
        elif reading_result.notices:
            st.session_state["import_review_notice"] = {
                "level": "warning",
                "message": reading_result.notices[0],
            }
        elif reading_result.accurate_count:
            st.session_state["import_review_notice"] = {
                "level": "success",
                "message": (
                    "This page was read again at full detail and checked in "
                    "close-up. Review any marked sections before saving."
                ),
            }
        elif reading_result.rough_count:
            st.session_state["import_review_notice"] = {
                "level": "warning",
                "message": (
                    "A new rough local draft was created. Expect substantial "
                    "proofreading before it is suitable for export."
                ),
            }
        st.rerun()

    if suggest_clicked:
        # On success the panel below shows the proposals in this same run;
        # on failure a rerun surfaces the queued error notice at the top.
        if not _generate_missing_text(store, page):
            st.rerun()

    clipped_edges = [
        str(edge)
        for edge in page.get("probable_clipped_edges", [])
        if str(edge) in {"left", "right", "top", "bottom"}
    ]
    if layout_status["stale"]:
        st.warning(
            "A newer page reading is available, but your saved corrections "
            "have been kept. Re-read the page, then check and save the fresh "
            "sections."
        )
    st.markdown("### Digitization Studio")
    st.caption(
        "The photograph is the authority. Keep every printed Ghanaian-language "
        "letter, phonetic symbol, mark, spelling, and phrase exactly as shown. "
        "Do not translate or make the wording sound more natural. Unreadable "
        "text stays ⟦unclear⟧. Save before changing pages or opening downloads."
    )
    cross_check_row = st.columns([1.1, 2.9], vertical_alignment="center")
    cross_check_clicked = cross_check_row[0].button(
        "Cross Check",
        key="cross_check_batch",
        width="stretch",
        disabled=not accurate_ready or not local_ready or background_active,
        help=(
            "One last check of the whole batch. Finding the problem pages "
            "is free; the AI service is paid only for pages that were not "
            "done well."
        ),
    )
    cross_check_row[1].caption(
        "Checks every page for free, then re-reads with AI only the pages "
        "not done well: unread pages, rough drafts, and pages whose text "
        "still shows ⟦unclear⟧ or flagged sections. Pages already done well "
        "— including every source-checked page — use no credit."
    )
    if cross_check_clicked:
        with st.spinner("Checking every page in this batch…"):
            cross_check_pages = pages_needing_cross_check(store)
        if not cross_check_pages:
            st.success(
                "Cross check complete: every page already has a clean "
                "accurate reading. No credit was used."
            )
        elif len(cross_check_pages) > BACKGROUND_READ_THRESHOLD:
            start_background_read(
                store.root,
                batch_id=store.active_batch_id(),
                mode="accurate",
                scope="cross-check",
                language=str(settings.get("language", "eng")),
                send_to_ai=True,
            )
            st.rerun()
        else:
            st.info(
                f"{len(cross_check_pages)} of {len(pages)} page(s) need "
                "another AI pass; the rest were left untouched."
            )
            cross_check_result = _read_pages(
                store,
                cross_check_pages,
                settings,
                reading_mode="accurate_ai",
                update_editors=True,
            )
            _show_reading_result(cross_check_result)
    # Reading-flow awareness: tell the reviewer when this page opens or
    # ends mid-paragraph, so a sentence broken by the page break is checked
    # against its other half and the export can join the two cleanly.
    if has_reading:
        current_first = first_flow_paragraph(document)
        current_last = last_flow_paragraph(document)
        if selected_index > 0 and current_first:
            previous_id = page_ids[selected_index - 1]
            if page_statuses[previous_id]["has_reading"]:
                previous_last = last_flow_paragraph(
                    store.effective_layout(previous_id)
                )
                if previous_last and continues_previous(
                    previous_last, current_first
                ):
                    st.caption(
                        "↪ The first paragraph appears to continue from the "
                        "previous page. The export joins the two halves into "
                        "one paragraph."
                    )
        if selected_index < len(page_ids) - 1 and current_last:
            next_id = page_ids[selected_index + 1]
            if page_statuses[next_id]["has_reading"]:
                next_first = first_flow_paragraph(
                    store.effective_layout(next_id)
                )
                if next_first and continues_previous(
                    current_last, next_first
                ):
                    st.caption(
                        "The last paragraph appears to continue onto the "
                        "next page ↪. The export joins the two halves into "
                        "one paragraph."
                    )
    original_column, document_column = st.columns(
        [0.38, 0.62],
        gap="large",
    )
    with original_column:
        with st.container(key="mdcs_source_pane"):
            st.markdown("### Original Image")
            # One dropdown instead of three side-by-side choices. The views are
            # alternative renderings of the same photograph, so they belong in a
            # single control rather than a row competing for attention.
            source_view = st.selectbox(
                "Image view",
                SOURCE_VIEW_MODES,
                key=f"source_view_{page['id']}",
                help=(
                    "Original photo is the source of truth. Natural cleaned "
                    "reduces shadows and stains. High contrast is a "
                    "black-and-white inspection view for faint letters. None "
                    "of them change the saved photograph."
                ),
            )
            st.caption(
                {
                    "Original photo": (
                        "The source photograph. Use the controls on the image "
                        "to zoom, rotate, or reset the view."
                    ),
                    "Natural cleaned": (
                        "Reduced shadows and stains, while keeping a natural "
                        "page appearance."
                    ),
                    "High contrast": (
                        "A black-and-white inspection view for faint letters."
                    ),
                }[source_view]
            )
            if clipped_edges:
                edge_names = ", ".join(clipped_edges)
                st.warning(
                    f"Text may be cut off at the {edge_names} edge of this "
                    "photo. Missing wording will stay unconfirmed. Retake the "
                    "page with the whole sheet visible for the best result."
                )
            _render_source_view(
                store,
                page,
                source_view,
                int(settings["rotation"]),
            )

    studio_result: Any | None = None
    with document_column:
        with st.container(key="mdcs_document_pane"):
            # The single navigation cluster for the whole page: view toggle,
            # the page dropdown (position + name + rough marker), and compact
            # previous/next arrows, all beside the document being reviewed.
            view_row = st.columns(
                [1.7, 2.4, 0.5, 0.5],
                vertical_alignment="bottom",
            )
            with view_row[0]:
                document_view = st.radio(
                    "Document view",
                    DOCUMENT_VIEW_MODES,
                    horizontal=True,
                    key=f"document_view_{page['id']}",
                )
            with view_row[1]:
                st.selectbox(
                    "Choose a page",
                    page_ids,
                    key="selected_page_id",
                    format_func=lambda page_id: (
                        f"Page {page_ids.index(page_id) + 1} of "
                        f"{len(page_ids)} · "
                        + page_label(
                            page_by_id[page_id],
                            rough=(
                                page_statuses[page_id]["provider"]
                                == "local_tesseract"
                            ),
                        )
                    ),
                    label_visibility="collapsed",
                )
            view_row[2].button(
                "←",
                disabled=selected_page_id == page_ids[0],
                on_click=_move_selected,
                args=(page_ids, -1),
                width="stretch",
                key="studio_previous",
                help="Previous page",
            )
            view_row[3].button(
                "→",
                disabled=selected_page_id == page_ids[-1],
                on_click=_move_selected,
                args=(page_ids, 1),
                width="stretch",
                key="studio_next",
                help="Next page",
            )
            if document_view == "Page preview":
                if page_is_source_checked:
                    preview_title = (
                        "### Cleaned Image — Source-Checked Text"
                    )
                elif not has_reading:
                    preview_title = "### Page Preview — Waiting to Be Read"
                elif layout_status["provider"] == "local_tesseract":
                    preview_title = "### Rough Draft Preview — Not Exact"
                else:
                    preview_title = (
                        "### AI Transcription Preview — Check the Source"
                    )
                st.markdown(preview_title)
                if has_reading:
                    st.caption(
                        "This book-like page is rendered from the same canonical "
                        "text used for copying, comparison, and export. It does "
                        "not translate, rewrite, or correct the wording. Switch "
                        "to Edit text to make source-checked corrections."
                    )
                else:
                    st.caption(
                        "No transcription exists for this page yet. Read it "
                        "accurately or create a rough local draft first."
                    )
                st.iframe(
                    render_facsimile_html(
                        live_document,
                        title=page["original_name"],
                        dark_frame=bool(st.session_state.get("dark_mode")),
                    ),
                    height=1000,
                    width="stretch",
                )
            else:
                studio_result = mount_editor(
                    document,
                    live_document,
                    page_name=page["original_name"],
                    dark_mode=bool(st.session_state.get("dark_mode")),
                    key=studio_key,
                )

    if studio_result is not None:
        submission = getattr(studio_result, "submission", None)
        incoming_nonce = (
            submission.get("nonce")
            if isinstance(submission, Mapping)
            else None
        )
        nonce_key = (
            f"studio_submission_{page['id']}_{document.extraction_id}"
        )
        if (
            isinstance(incoming_nonce, str)
            and incoming_nonce
            and st.session_state.get(nonce_key) != incoming_nonce
        ):
            st.session_state[nonce_key] = incoming_nonce
            try:
                saved_document, _ = apply_editor_submission(
                    document,
                    submission,
                )
            except ValueError as exc:
                st.error(
                    f"The editor draft could not be saved: {exc} "
                    "Your saved page was not changed."
                )
            else:
                store.save_layout_correction(
                    saved_document,
                    {"editor": "mdcs_digitization_studio_v2"},
                )
                _sync_editor_state(saved_document)
                st.session_state[studio_reset_key] = True
                st.session_state[source_key] = "saved"
                st.session_state["import_review_notice"] = {
                    "level": "success",
                    "message": (
                        "Corrections saved locally. Saving does not mark the "
                        "page source-checked."
                    ),
                }
                st.rerun()
        if getattr(studio_result, "compare", None):
            diff_key = f"show_baseline_diff_{page['id']}"
            st.session_state[diff_key] = not bool(
                st.session_state.get(diff_key, False)
            )
        if getattr(studio_result, "export", None):
            st.session_state["pending_navigation"] = "Export"
            st.rerun()

    _render_missing_text_panel(document, page)

    unsaved_page_changes = (
        document_fingerprint(live_document)
        != document_fingerprint(document)
    )
    with st.container(border=True, key=f"source_check_{page['id']}"):
        st.markdown("#### Confirm the source text")
        if page_is_source_checked:
            st.success(
                "This saved version is marked as checked word-for-word and "
                "symbol-for-symbol against the photograph."
            )
        else:
            st.caption(
                "Use this only after checking every word, Ghanaian-language "
                "letter, phonetic symbol, punctuation mark, footnote marker, "
                "and unclear span against the original photograph."
            )
            if st.button(
                "I checked every word and symbol against the photograph",
                type="primary",
                key=f"mark_source_checked_{page['id']}",
                disabled=(
                    not document.blocks
                    or unsaved_page_changes
                    or bool(clipped_edges)
                ),
                width="stretch",
                help=(
                    "Save any edits first. A page with text cut off by the "
                    "photograph cannot be certified as complete."
                    if clipped_edges
                    else "This certifies only the current saved page version."
                ),
            ):
                store.mark_page_source_checked(page["id"])
                st.session_state["import_review_notice"] = {
                    "level": "success",
                    "message": (
                        "This saved version is now marked source-checked. "
                        "Future edits or rereading will remove that mark."
                    ),
                }
                st.rerun()

    with st.expander(
        "Detailed section review and accessibility editor",
        expanded=False,
    ):
        st.caption(
            "Use this section-by-section editor if you prefer standard form "
            "controls, or to inspect close-up proposals and verification notes."
        )
        if has_close_up_check:
            verification_counts = {
                status: sum(
                    block.verification_status == status
                    for block in document.blocks
                )
                for status in (
                    "confirmed",
                    "disputed",
                    "unclear",
                    "cropped_or_missing",
                )
            }
            check_columns = st.columns(4)
            check_columns[0].metric(
                "Sections checked twice",
                verification_counts["confirmed"],
            )
            check_columns[1].metric(
                "Different readings",
                verification_counts["disputed"],
            )
            check_columns[2].metric(
                "Still unclear",
                verification_counts["unclear"],
            )
            check_columns[3].metric(
                "Missing from photo",
                verification_counts["cropped_or_missing"],
            )
        _render_character_palette(document)
        _render_editor(document)
        live_document = _document_from_state(document)

        actions = st.columns([1.15, 1.3, 1.4, 1.35])
        save_clicked = actions[0].button(
            "Save Corrections",
            type="primary",
            key=f"save_page_{page['id']}",
            disabled=not document.blocks,
            width="stretch",
        )
        suggest_editor_clicked = actions[1].button(
            "Suggest Missing Text",
            key=f"suggest_missing_editor_{page['id']}",
            disabled=not has_reading or not accurate_ready,
            width="stretch",
            help=(
                "Uses this page's footnotes, the surrounding pages, and the "
                "published reference to suggest what missing or damaged "
                "main text could have said."
            ),
        )
        compare_clicked = actions[2].button(
            "Compare with First Extraction",
            key=f"compare_baseline_{page['id']}",
            width="stretch",
        )
        changed = document_fingerprint(
            live_document
        ) != document_fingerprint(document)
        actions[3].caption(
            (
                "Unsaved changes"
                if changed
                else "Saved locally · source check is separate"
            )
        )

        if save_clicked:
            store.save_layout_correction(
                live_document,
                {"editor": "mdcs_accessibility_editor_v2"},
            )
            st.session_state[studio_reset_key] = True
            st.session_state[source_key] = "saved"
            st.session_state["import_review_notice"] = {
                "level": "success",
                "message": (
                    "Corrections saved locally. Saving does not mark the page "
                    "source-checked."
                ),
            }
            st.rerun()

        if compare_clicked:
            diff_key = f"show_baseline_diff_{page['id']}"
            st.session_state[diff_key] = not bool(
                st.session_state.get(diff_key, False)
            )

        if suggest_editor_clicked:
            # The suggestion panel renders above this expander, so a rerun
            # is needed either way: to show the fresh proposals or the
            # queued error notice.
            _generate_missing_text(store, page)
            st.rerun()

    if st.session_state.get(f"show_baseline_diff_{page['id']}", False):
        st.markdown("### Proofreading check")
        baseline = store.first_layout_extraction(page["id"])
        baseline_text = layout_to_plain_text(baseline)
        current_text = layout_to_plain_text(live_document)
        difference_rate = character_error_rate(
            current_text,
            baseline_text,
        )
        metric, explanation = st.columns([1, 3])
        metric.metric(
            "Character difference rate",
            f"{difference_rate * 100:.1f}%",
        )
        explanation.caption(
            "This shows how much the current corrected text differs from the "
            "first machine reading. A higher number is a reminder to check the "
            "changed wording against the photograph."
        )
        st.iframe(
            render_character_diff_html(
                baseline_text,
                current_text,
                dark_mode=bool(st.session_state.get("dark_mode")),
            ),
            height=430,
            width="stretch",
        )

    with st.expander("Organize or remove pages"):
        st.markdown("#### Check the page order")
        st.caption(
            "Photographs are often taken out of order. This check compares "
            "the batch order with the page numbers printed on the sheets, "
            "as read by the AI, and can sort the whole batch to match."
        )
        order_key = f"page_order_review_{store.active_batch_id()}"
        if st.button(
            "Check order against printed page numbers",
            key="check_page_order",
        ):
            with st.spinner("Reading the printed page numbers…"):
                st.session_state[order_key] = review_store_page_order(store)
        order_review = st.session_state.get(order_key)
        if (
            isinstance(order_review, PageOrderReview)
            and order_review.total != len(pages)
        ):
            # Pages were added or removed after the check ran.
            st.session_state.pop(order_key, None)
            order_review = None
        if isinstance(order_review, PageOrderReview):
            if not order_review.numbered_count:
                st.info(
                    "No printed page numbers have been read on these pages "
                    "yet, so the order cannot be checked. Accurate AI "
                    "readings capture the printed numbers."
                )
            elif not order_review.out_of_sequence_ids:
                st.success(
                    f"The printed page numbers ({order_review.numbered_count} "
                    f"of {order_review.total} pages carry one) follow the "
                    "current batch order."
                )
            else:
                st.warning(
                    f"{len(order_review.out_of_sequence_ids)} page(s) have "
                    "printed numbers that break the sequence, so the batch "
                    "is probably not in reading order."
                )
                if order_review.proposed_order and st.button(
                    "Sort pages by printed page number",
                    key="sort_pages_by_number",
                    help=(
                        "Reorders the whole batch so printed numbers run "
                        "low to high. Pages without a printed number stay "
                        "with the page they currently follow. Nothing else "
                        "about the pages changes."
                    ),
                ):
                    try:
                        store.set_page_order(order_review.proposed_order)
                    except ValueError:
                        st.session_state["import_review_notice"] = {
                            "level": "error",
                            "message": (
                                "The batch changed while the order check "
                                "was open. Run the check again."
                            ),
                        }
                    else:
                        st.session_state["import_review_notice"] = {
                            "level": "success",
                            "message": (
                                "The pages were sorted by their printed "
                                "page numbers."
                            ),
                        }
                    st.session_state.pop(order_key, None)
                    st.rerun()
        st.divider()
        st.markdown("#### Move or remove this page")
        st.caption("Move the selected page if the photographs are out of order.")
        move_up, move_down, _ = st.columns([1, 1, 4])
        if move_up.button(
            "Move page up",
            disabled=selected_index == 0,
            width="stretch",
        ):
            store.move_page(page["id"], -1)
            st.rerun()
        if move_down.button(
            "Move page down",
            disabled=selected_index == len(pages) - 1,
            width="stretch",
        ):
            store.move_page(page["id"], 1)
            st.rerun()
        st.divider()
        st.markdown("#### Remove this upload")
        st.caption(
            "Save any unfinished edits first. Removing hides this page from "
            "the batch, comparison, and downloads; it does not erase the "
            "source image or saved work."
        )
        remove_confirmed = st.checkbox(
            f"I want to remove {page['original_name']} from this batch",
            value=False,
            key=f"confirm_remove_{page['id']}",
        )
        if st.button(
            "Remove this page",
            disabled=not remove_confirmed,
            key=f"remove_page_{page['id']}",
        ):
            store.archive_page(page["id"])
            st.session_state["import_review_notice"] = {
                "level": "success",
                "message": (
                    "The page was removed from this batch. Its source and "
                    "saved work are still available under Removed pages."
                ),
            }
            st.rerun()
