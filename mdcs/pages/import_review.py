from __future__ import annotations

import io
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Sequence

import streamlit as st

from mdcs.core import (
    ProjectStore,
    preprocess_image,
    runtime_diagnostics,
    run_tesseract_ocr,
    tesseract_languages,
)
from mdcs.editor_component import apply_editor_submission, mount_editor
from mdcs.facsimile import (
    render_character_diff_html,
    render_facsimile_html,
    render_zoomable_image_html,
)
from mdcs.layout import (
    LayoutBlock,
    LayoutDocument,
    apply_document_edits,
    character_error_rate,
    document_fingerprint,
    layout_from_plain_text,
    layout_to_plain_text,
)
from mdcs.ui import (
    empty_state,
    page_header,
    page_label,
    quality_display,
    status_label,
)
from mdcs.vlm import (
    VLMError,
    process_manuscript_vlm,
    vlm_diagnostics,
)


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
ReadingMode = Literal["accurate_ai", "rough_local"]


@dataclass
class ReadingBatchResult:
    accurate_count: int = 0
    rough_count: int = 0
    fallback_count: int = 0
    failures: list[tuple[str, str]] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)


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


def _read_pages(
    store: ProjectStore,
    pages: Sequence[dict[str, Any]],
    settings: dict[str, Any],
    *,
    reading_mode: ReadingMode,
    update_editors: bool = False,
    allow_rough_overwrite: bool = False,
) -> ReadingBatchResult:
    result = ReadingBatchResult()
    if not pages:
        return result
    progress = st.progress(0, text="Preparing the first page…")

    for index, page in enumerate(pages, start=1):
        progress.progress(
            (index - 1) / len(pages),
            text=f"Improving page {index} of {len(pages)}…",
        )
        try:
            previous_document = store.load_layout_extraction(page["id"])
            if (
                reading_mode == "rough_local"
                and previous_document is not None
                and previous_document.provider == "openai"
                and not allow_rough_overwrite
            ):
                result.notices.append(
                    f"{page['original_name']}: the existing AI reading was "
                    "kept. Confirm replacement before rebuilding a rough "
                    "local draft."
                )
                progress.progress(index / len(pages))
                continue
            image_settings = preprocess_image(
                store.raw_path(page),
                store.processed_path(page["id"]),
                mode=settings["mode"],
                scale=settings["scale"],
                rotation=settings["rotation"],
                preview_destination=store.cleaned_image_path(page["id"]),
            )
            local_result = run_tesseract_ocr(
                store.processed_path(page["id"]),
                language=settings["language"],
                page_segmentation_mode=settings["page_segmentation_mode"],
            )
            store.save_ocr(
                page["id"],
                local_result,
                {
                    **image_settings,
                    "language": settings["language"],
                    "page_segmentation_mode": settings[
                        "page_segmentation_mode"
                    ],
                },
            )

            local_warning = (
                "Rough local draft: this reading is only an offline backup. "
                "Expect mistakes in punctuation, Akan/Twi characters, line "
                "order, and damaged areas."
            )
            document = layout_from_plain_text(
                page_id=page["id"],
                source_sha256=page["sha256"],
                text=local_result.text,
                warning=local_warning,
            )
            metadata: dict[str, Any] = {
                "provider": "local_tesseract",
                "image_settings": image_settings,
                "requested_mode": reading_mode,
                "fallback_used": False,
            }
            save_document = True
            reading_succeeded = reading_mode == "rough_local"

            if reading_mode == "accurate_ai":
                progress.progress(
                    (index - 0.35) / len(pages),
                    text=(
                        f"Reading page {index} of {len(pages)} at full "
                        "detail, then checking close-ups…"
                    ),
                )
                try:
                    online_result = process_manuscript_vlm(
                        store.raw_path(page),
                        page_id=page["id"],
                        high_accuracy=True,
                        rotation=settings["rotation"],
                        max_long_edge=None,
                        verify_crops=True,
                    )
                    document = online_result.document
                    metadata = online_result.metadata()
                    metadata.update(
                        {
                            "requested_mode": reading_mode,
                            "fallback_used": False,
                        }
                    )
                    reading_succeeded = True
                    if getattr(online_result, "verification_error", None):
                        result.notices.append(
                            f"{page['original_name']}: the whole-page "
                            "AI reading succeeded, but the independent "
                            "close-up check was unavailable. The page is "
                            "marked for careful review."
                        )
                except VLMError as exc:
                    reading_succeeded = False
                    if (
                        previous_document is not None
                        and previous_document.provider == "openai"
                    ):
                        save_document = False
                        result.failures.append(
                            (
                                page["original_name"],
                                "The accurate AI reading failed. The previous "
                                "AI reading was kept; no rough draft replaced it.",
                            )
                        )
                    else:
                        metadata.update(
                            {
                                "requested_mode": reading_mode,
                                "fallback_used": True,
                                "ai_error_type": exc.__class__.__name__,
                            }
                        )
                        document = document.model_copy(
                            update={
                                "warnings": [
                                    *document.warnings,
                                    "Accurate AI reading failed. The text shown "
                                    "is a rough local fallback and should not be "
                                    "treated as a finished transcription.",
                                ]
                            }
                        )
                        result.fallback_count += 1
                        result.failures.append(
                            (
                                page["original_name"],
                                "The accurate AI reading failed. A rough local "
                                "fallback is shown so work is not lost; retry "
                                "the accurate reading before proofreading it.",
                            )
                        )

            if save_document:
                store.save_layout_extraction(document, metadata)
                if update_editors:
                    _clear_editor_state(page["id"])
                    st.session_state[f"review_source_{page['id']}"] = "baseline"

            if reading_succeeded:
                if reading_mode == "accurate_ai":
                    result.accurate_count += 1
                else:
                    result.rough_count += 1
        except Exception as exc:
            message = str(exc) or exc.__class__.__name__
            store.record_ocr_failure(page["id"], message)
            result.failures.append((page["original_name"], message))
        progress.progress(index / len(pages))
    progress.empty()
    return result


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
        empty_state(
            f"{description} not ready",
            "Read the page accurately or create a rough local draft to prepare this view.",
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


def render(store: ProjectStore) -> None:
    page_header(
        "Import & Review",
        "Add page photographs, reconstruct the book layout, and correct each section.",
    )
    local_diagnostics = runtime_diagnostics()
    online_diagnostics = vlm_diagnostics(high_accuracy=True)

    with st.container(border=True, key="batch_upload_panel"):
        st.markdown("### Batch image upload")
        st.caption(
            "Choose one or several page photographs. They will stay in the order shown."
        )
        uploads = st.file_uploader(
            "Choose manuscript images",
            type=["jpg", "jpeg", "png", "tif", "tiff", "bmp", "webp"],
            accept_multiple_files=True,
            help="Single-page image files up to 50 MB each.",
            key="batch_page_uploads",
        )
        waiting_pages = [
            page
            for page in store.pages()
            if page.get("status") in {"uploaded", "failed"}
        ]
        has_pages_to_read = bool(uploads or waiting_pages)
        action_columns = st.columns([1.7, 1])
        accurate_clicked = action_columns[0].button(
            "Read Accurately with AI",
            type="primary",
            disabled=(
                not has_pages_to_read
                or not online_diagnostics.get("ready", False)
                or not local_diagnostics.get("ready", False)
            ),
            width="stretch",
            key="read_accurately",
            help=(
                "Creates a careful structured reading and keeps uncertain "
                "wording separate for review."
            ),
        )
        rough_clicked = action_columns[1].button(
            "Create Rough Local Draft",
            disabled=(
                not has_pages_to_read
                or not local_diagnostics.get("ready", False)
            ),
            width="stretch",
            key="create_rough_local_draft",
            help=(
                "Works offline, but usually needs substantial correction on "
                "dense, damaged, or Akan/Twi pages."
            ),
        )
        if online_diagnostics.get("ready", False):
            st.caption(
                "Accurate reading starts only when you press the button. "
                "The selected page is sent to the configured AI service, and "
                "uncertain wording stays separate for your review."
            )
        else:
            st.warning(
                "Accurate reading is not configured. The rough local draft remains "
                "available, but it will need much more proofreading."
            )
        if waiting_pages:
            st.caption(
                f"{len(waiting_pages)} previously imported page(s) will also be processed."
            )
        settings = _reading_options()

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

    if not pages:
        empty_state(
            "No pages have been added",
            "Use the batch upload area above to choose manuscript photographs.",
        )
        return

    page_ids = [page["id"] for page in pages]
    page_by_id = {page["id"]: page for page in pages}
    if st.session_state.get("selected_page_id") not in page_ids:
        st.session_state["selected_page_id"] = page_ids[0]

    st.markdown("### Review pages")
    previous, selector, next_page, counter = st.columns([0.8, 4.2, 0.8, 1.2])
    previous.button(
        "← Previous",
        disabled=st.session_state["selected_page_id"] == page_ids[0],
        on_click=_move_selected,
        args=(page_ids, -1),
        width="stretch",
    )
    selected_page_id = selector.selectbox(
        "Choose a page",
        page_ids,
        key="selected_page_id",
        format_func=lambda page_id: page_label(page_by_id[page_id]),
        label_visibility="collapsed",
    )
    next_page.button(
        "Next →",
        disabled=st.session_state["selected_page_id"] == page_ids[-1],
        on_click=_move_selected,
        args=(page_ids, 1),
        width="stretch",
    )
    selected_index = page_ids.index(selected_page_id)
    counter.markdown(
        f'<span class="mdcs-pill">Page {selected_index + 1} of {len(page_ids)}</span>',
        unsafe_allow_html=True,
    )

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
    elif layout_status["provider"] == "openai" and has_close_up_check:
        source_name = "AI reading + close-up check"
    elif layout_status["provider"] == "openai":
        source_name = "AI page reading"
    elif layout_status["provider"] == "local_tesseract":
        source_name = "Rough local draft"
    else:
        source_name = "Saved reading"
    badges = st.columns([1.05, 1.55, 1.65, 2.75])
    badges[0].markdown(
        f'<span class="mdcs-pill">{status_label(page)}</span>',
        unsafe_allow_html=True,
    )
    badges[1].markdown(
        f'<span class="mdcs-pill">{source_name}</span>',
        unsafe_allow_html=True,
    )
    if layout_status["provider"] == "openai":
        badges[2].caption(
            "AI readings are checked by section; review anything marked "
            "unclear or disputed."
        )
    elif layout_status["provider"] == "local_tesseract":
        badges[2].caption(
            "Local reader score (not accuracy): "
            f"{quality_display(page.get('ocr_confidence'))}"
        )
    else:
        badges[2].caption(
            "No text reading exists yet. Choose accurate reading or create a "
            "rough local draft."
        )
    badges[3].caption(
        "Human corrections are preserved when a page is processed again."
    )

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

    replacing_ai_with_rough = layout_status["provider"] != "openai"
    if layout_status["provider"] == "openai":
        replacing_ai_with_rough = st.checkbox(
            "Allow a rough local draft to replace this saved AI reading",
            value=False,
            key=f"allow_rough_overwrite_{page['id']}",
            help=(
                "The current AI result remains in project history, but the "
                "rough draft would become the text shown in the workspace."
            ),
        )

    reread_actions = st.columns([1.7, 1, 2.2])
    accurate_reread_clicked = reread_actions[0].button(
        (
            "Re-read Accurately with AI"
            if has_reading
            else "Read Accurately with AI"
        ),
        type="primary",
        disabled=(
            not online_diagnostics.get("ready", False)
            or not local_diagnostics.get("ready", False)
        ),
        key=f"accurate_reread_{page['id']}",
        width="stretch",
        help=(
            "Processes this page with the configured AI service. Any "
            "different reading remains a review suggestion."
        ),
    )
    rough_reread_clicked = reread_actions[1].button(
        "Rebuild Rough Draft" if has_reading else "Create Rough Local Draft",
        disabled=(
            not local_diagnostics.get("ready", False)
            or not replacing_ai_with_rough
        ),
        key=f"rough_reread_{page['id']}",
        width="stretch",
        help=(
            "Works offline but is less reliable for Ghanaian-language "
            "characters. Confirm replacement above when an AI reading exists."
        ),
    )
    reread_actions[2].caption(
        "Only this page is processed when you choose accurate reading. A failed "
        "attempt will not replace the saved reading with a rough draft."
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
    technical_notes = list(
        dict.fromkeys(
            note.strip()
            for note in document.warnings
            if note.strip()
        )
    )
    if technical_notes:
        with st.expander(
            f"Technical page notes ({len(technical_notes)})",
            expanded=False,
        ):
            st.caption(
                "Saved reading and layout observations for troubleshooting "
                "or later improvements. They do not change the transcription."
            )
            for index, note in enumerate(technical_notes, start=1):
                st.caption(f"{index}. {note}")

    st.markdown("### Digitization Studio")
    st.caption(
        "The photograph is the authority. Keep every printed Ghanaian-language "
        "letter, phonetic symbol, mark, spelling, and phrase exactly as shown. "
        "Do not translate or make the wording sound more natural. Unreadable "
        "text stays ⟦unclear⟧. Save before changing pages or opening downloads."
    )
    original_column, document_column = st.columns(
        [0.38, 0.62],
        gap="large",
    )
    with original_column:
        with st.container(key="mdcs_source_pane"):
            st.markdown("### Original Image")
            source_view = st.radio(
                "Source view",
                SOURCE_VIEW_MODES,
                horizontal=True,
                key=f"source_view_{page['id']}",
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
            document_view = st.radio(
                "Document view",
                DOCUMENT_VIEW_MODES,
                horizontal=True,
                key=f"document_view_{page['id']}",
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

        actions = st.columns([1.15, 1.4, 2])
        save_clicked = actions[0].button(
            "Save Corrections",
            type="primary",
            key=f"save_page_{page['id']}",
            disabled=not document.blocks,
            width="stretch",
        )
        compare_clicked = actions[1].button(
            "Compare with First Extraction",
            key=f"compare_baseline_{page['id']}",
            width="stretch",
        )
        changed = document_fingerprint(
            live_document
        ) != document_fingerprint(document)
        actions[2].caption(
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
