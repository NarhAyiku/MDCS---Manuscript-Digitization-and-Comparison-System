"""Build an editable Word document of the page-by-page comparison.

One section per manuscript page: the cleaned page image, the manuscript
transcription, and the matching slice of the outside document, with the
wording that differs highlighted in both texts.  The reviewer can then
work through the comparison — or hand it to someone else — in an ordinary
word processor.
"""

from __future__ import annotations

import io
from pathlib import Path

from mdcs.page_alignment import PageAlignment
from mdcs.review import build_review_segments

_IMAGE_MAX_WIDTH_INCHES = 6.0
_IMAGE_MAX_PIXEL_WIDTH = 1400


def _add_highlighted_text(document, label: str, pieces: list[tuple[str, bool]]) -> None:
    from docx.enum.text import WD_BREAK, WD_COLOR_INDEX

    label_paragraph = document.add_paragraph()
    label_run = label_paragraph.add_run(label)
    label_run.bold = True
    body = document.add_paragraph()
    for text, is_different in pieces:
        if not text:
            continue
        run = body.add_run()
        # Newlines inside a run's text are silently dropped by Word, so each
        # one must become an explicit line break.
        for part_index, part in enumerate(text.split("\n")):
            if part_index:
                run.add_break(WD_BREAK.LINE)
            if part:
                run.add_text(part)
        if is_different:
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW


def _shrunk_image_stream(image_path: Path) -> io.BytesIO | None:
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        with Image.open(image_path) as image:
            rgb = image.convert("RGB")
            if rgb.width > _IMAGE_MAX_PIXEL_WIDTH:
                height = round(
                    rgb.height * _IMAGE_MAX_PIXEL_WIDTH / rgb.width
                )
                rgb = rgb.resize(
                    (_IMAGE_MAX_PIXEL_WIDTH, height), Image.LANCZOS
                )
            stream = io.BytesIO()
            rgb.save(stream, format="JPEG", quality=82)
            stream.seek(0)
            return stream
    except OSError:
        return None


def build_comparison_docx(
    alignments: list[PageAlignment],
    image_paths: dict[str, Path],
    title: str = "Page-by-page comparison",
) -> bytes:
    """Return the bytes of a .docx comparing every page with its slice."""
    from docx import Document
    from docx.shared import Inches, Pt

    document = Document()
    document.add_heading(title, level=0)
    document.add_paragraph(
        "Yellow wording differs between the manuscript transcription and "
        "the outside document. Wording without highlight matches on both "
        "sides."
    )

    for alignment in alignments:
        document.add_heading(
            f"Page {alignment.page_order} · {alignment.page_name} · "
            f"{alignment.similarity:.1f}% match",
            level=1,
        )

        image_path = image_paths.get(alignment.page_id)
        if image_path is not None and Path(image_path).exists():
            stream = _shrunk_image_stream(Path(image_path))
            if stream is not None:
                document.add_picture(
                    stream, width=Inches(_IMAGE_MAX_WIDTH_INCHES)
                )

        segments = build_review_segments(
            alignment.reference_text, alignment.manuscript_text
        )
        manuscript_pieces = [
            (segment.manuscript_text, segment.needs_decision)
            for segment in segments
        ]
        reference_pieces = [
            (segment.reference_text, segment.needs_decision)
            for segment in segments
        ]
        _add_highlighted_text(
            document, "Manuscript transcription", manuscript_pieces
        )
        _add_highlighted_text(
            document, "Outside document", reference_pieces
        )
        document.add_page_break()

    footer = document.add_paragraph()
    footer_run = footer.add_run("Produced by MDCS Compare & Review.")
    footer_run.font.size = Pt(8)

    stream = io.BytesIO()
    document.save(stream)
    return stream.getvalue()
