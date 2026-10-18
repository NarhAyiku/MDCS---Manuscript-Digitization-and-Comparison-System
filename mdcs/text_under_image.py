"""The photographs of a batch as a PDF, with the reading hidden under them.

A repository wants two things from a digitised page: the page as it was
photographed, and text a search engine can read. A PDF "with a hidden
text layer" gives both in one file (``docs/LIBRARY_PLAN.md`` §2C.8): every
page of the PDF *is* the photograph, and the reading is drawn on top of
it in PDF text render mode 3 — the mode that draws nothing but still
places every glyph — so DSpace, Google Scholar and a reader's own
Find-in-page see the words where the photograph has them, while the eye
sees the photograph alone.

The words are put where the book planner puts them (``mdcs.page_facsimile``):
the same plan the finished pages follow, made with the photograph's own
proportions, so a line set line for line lands on its printed baseline,
spread by the same word spacing, and a flowed paragraph wraps at the same
size and measure the finished page gives it. The page's running header,
folio and footnotes go in too. A page with no reading gets the photograph
only: it is still part of the record.

Photographs are turned the way their camera recorded them, scaled to at
most :data:`MAX_EDGE` pixels on the long side and embedded as JPEG, so a
batch of 20 MB phone photographs makes a PDF a repository will take.
"""

from __future__ import annotations

import html
import io
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from mdcs.complete_book import BookDraft, BookPageEntry
from mdcs.complete_book_export import (
    _SERIF_FONT_CANDIDATES,
    _draft_characters,
    _plain_for_measuring,
    _raised_as_superscript,
    _registered_name,
)
from mdcs.page_facsimile import (
    PAGE_WIDTH,
    Measurer,
    PageLayout,
    PlacedBlock,
    plan_book,
)

if TYPE_CHECKING:
    from mdcs.deposit import DepositMetadata

#: The long edge a photograph is scaled to before it is embedded, and the
#: JPEG quality it is saved at. 2400 px across a 6¾ in page is about
#: 350 dpi, which reads well on screen and in print; the sourcebook's
#: 3000 × 4000 photographs come down to a megabyte or two each.
MAX_EDGE = 2400
JPEG_QUALITY = 82
#: PDF text render mode 3: neither filled nor stroked — invisible, but
#: present for selection, search and extraction.
INVISIBLE = 3

ImagePathFor = Callable[[str], "Path | None"]


@dataclass(frozen=True)
class _Photograph:
    """One page's photograph, ready to embed."""

    jpeg: bytes
    width: int
    height: int

    @property
    def aspect(self) -> float:
        return self.height / max(1, self.width)


def _photograph(path: Path) -> _Photograph | None:
    """The photograph turned upright, scaled and JPEG-encoded; None when it
    cannot be read (a page without a usable photograph is left out)."""
    try:
        from PIL import Image, ImageOps

        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source)
            image.thumbnail((MAX_EDGE, MAX_EDGE))
            image = image.convert("RGB")
            output = io.BytesIO()
            image.save(output, format="JPEG", quality=JPEG_QUALITY, optimize=True)
            return _Photograph(jpeg=output.getvalue(), width=image.width, height=image.height)
    except Exception:
        return None


def _image_path_for(store_or_resolver: Any) -> ImagePathFor:
    """A ``page_id → path`` resolver from a store or from a callable."""
    if hasattr(store_or_resolver, "raw_path"):
        store = store_or_resolver

        def from_store(page_id: str) -> Path | None:
            try:
                path = Path(store.raw_path(page_id))
            except Exception:
                return None
            return path if path.exists() else None

        return from_store
    if callable(store_or_resolver):
        return store_or_resolver
    raise TypeError("expected a ProjectStore or a page_id -> path callable")


def _fonts(required: set[str]) -> tuple[dict[tuple[bool, bool], str], Measurer]:
    """The faces the hidden text is set in, keyed by (bold, italic), and a
    measurer in them — the first serif candidate whose character map covers
    every character the book uses, as the finished pages choose theirs."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    def register(name: str, path: str) -> bool:
        if name in pdfmetrics.getRegisteredFontNames():
            return True
        if not path or not Path(path).exists():
            return False
        try:
            pdfmetrics.registerFont(TTFont(name, path))
            return True
        except Exception:
            return False

    for candidate in _SERIF_FONT_CANDIDATES:
        regular = _registered_name("MDCSHidden", candidate["regular"])
        if not register(regular, candidate["regular"]):
            continue
        try:
            char_map = pdfmetrics.getFont(regular).face.charToGlyph
        except Exception:
            continue
        if not all(ord(char) in char_map for char in required):
            continue
        faces = {(False, False): regular}
        for key, face in (
            ((True, False), "bold"),
            ((False, True), "italic"),
            ((True, True), "bold_italic"),
        ):
            name = f"{regular}{face}"
            faces[key] = name if register(name, candidate.get(face) or "") else regular
        if faces[(True, True)] == regular:
            faces[(True, True)] = faces[(True, False)]
        pdfmetrics.registerFontFamily(
            regular,
            normal=regular,
            bold=faces[(True, False)],
            italic=faces[(False, True)],
            boldItalic=faces[(True, True)],
        )

        def measure(text: str, size: float, bold: bool, italic: bool) -> float:
            return pdfmetrics.stringWidth(_plain_for_measuring(text), faces[(bold, italic)], size)

        return faces, measure
    raise RuntimeError("No font covers the characters of this batch's readings.")


def _runs_markup(runs, *, bold: bool = False, italic: bool = False) -> str:
    parts: list[str] = []
    for run in runs:
        piece = _raised_as_superscript(html.escape(run.text)).replace("\n", "<br/>")
        if run.italic or italic:
            piece = f"<i>{piece}</i>"
        if run.bold or bold:
            piece = f"<b>{piece}</b>"
        parts.append(piece)
    return "".join(parts)


def _layouts_by_photograph(
    draft: BookDraft,
    measure: Measurer,
    photographs: dict[str, _Photograph],
) -> dict[str, PageLayout]:
    """A layout per page, planned at its own photograph's proportions.

    The planner sets a whole book at one aspect; a batch photographed by
    one camera has one, so the plan is made once per distinct aspect and
    each page takes the plan made at its own.
    """
    groups: dict[float, list[str]] = {}
    for page_id, photo in photographs.items():
        groups.setdefault(round(photo.aspect, 4), []).append(page_id)
    layouts: dict[str, PageLayout] = {}
    for aspect, page_ids in groups.items():
        _, planned = plan_book(draft, measure, aspect=aspect)
        for page_id in page_ids:
            if page_id in planned:
                layouts[page_id] = planned[page_id]
    return layouts


def _set_invisible(canvas) -> None:
    """Put the canvas in render mode 3 until its state is restored.

    The text render mode (the ``Tr`` operator) is part of the PDF graphics
    state: set once on the canvas it holds for every text object drawn
    until ``restoreState`` — Paragraphs included, which never set a mode
    of their own. reportlab exposes the setter on text objects only, so
    the operator is written to the page directly when the canvas has
    none. The tests render the page and compare it, pixel for pixel, with
    the photograph alone.
    """
    setter = getattr(canvas, "setTextRenderMode", None)
    if setter is not None:
        setter(INVISIBLE)
        return
    canvas._textRenderMode = INVISIBLE
    canvas._code.append(f"{INVISIBLE} Tr")


def _draw_hidden_text(
    canvas,
    entry: BookPageEntry,
    layout: PageLayout,
    faces: dict[tuple[bool, bool], str],
    page_height: float,
) -> None:
    """Every block of the page, drawn invisibly where the plan puts it."""
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.platypus import Paragraph

    metrics = layout.metrics
    alignments = {"left": TA_LEFT, "center": TA_CENTER, "right": TA_RIGHT, "justify": TA_JUSTIFY}
    counter = {"n": 0}

    def font_for(bold: bool, italic: bool) -> str:
        return faces[(bold, italic)]

    def draw_printed(block: PlacedBlock) -> None:
        size = block.size
        for line in block.printed or []:
            natural = sum(
                pdfmetrics.stringWidth(
                    run.text, font_for(run.bold or block.bold, run.italic or block.italic), size
                )
                for run in line.runs
            )
            spaces = max(1, line.text.count(" "))
            text = canvas.beginText(
                metrics.left + block.x + line.x, page_height - block.top - line.baseline
            )
            text.setTextRenderMode(INVISIBLE)
            if line.justify and natural < line.width:
                text.setWordSpace((line.width - natural) / spaces)
            elif natural > line.width * 1.02 and line.width > 0:
                text.setHorizScale(100.0 * line.width / natural)
            for run in line.runs:
                text.setFont(font_for(run.bold or block.bold, run.italic or block.italic), size)
                text.textOut(run.text)
            canvas.drawText(text)

    def draw_index(block: PlacedBlock) -> None:
        baseline = page_height - block.top - block.size
        for line in block.index or []:
            words = line.text if not line.pages else f"{line.text} {line.pages}".strip()
            text = canvas.beginText(
                metrics.left + block.x + line.level * block.index_step, baseline
            )
            text.setTextRenderMode(INVISIBLE)
            text.setFont(font_for(line.bold or block.bold, block.italic), block.size)
            text.textOut(words)
            canvas.drawText(text)
            baseline -= block.leading

    def draw_flowed(block: PlacedBlock) -> None:
        counter["n"] += 1
        style = ParagraphStyle(
            f"Hidden{counter['n']}",
            fontName=faces[(False, False)],
            fontSize=block.size,
            leading=block.leading,
            alignment=alignments.get(block.align, TA_LEFT),
            firstLineIndent=block.first_indent,
            spaceBefore=0,
            spaceAfter=0,
            splitLongWords=1,
        )
        markup = _runs_markup(block.runs, bold=block.bold, italic=block.italic)
        if not markup.strip():
            return
        paragraph = Paragraph(markup, style)
        _, height = paragraph.wrapOn(canvas, max(block.width, 1.0), page_height)
        paragraph.drawOn(canvas, metrics.left + block.x, page_height - block.top - height)

    def draw_block(block: PlacedBlock) -> None:
        if block.printed:
            draw_printed(block)
        elif block.index:
            draw_index(block)
        else:
            draw_flowed(block)

    canvas.saveState()
    _set_invisible(canvas)
    header = layout.running_header
    header_baseline = page_height - (metrics.body_top - 1.5 * metrics.leading)
    if header is not None:
        draw_block(header)
        header_baseline = page_height - header.top - header.size
    for block in layout.blocks:
        draw_block(block)
    for note in layout.footnotes:
        draw_block(note)
    folio = entry.printed_label
    bare = entry.is_cover or entry.is_title_page or entry.is_copyright_page or entry.is_blank
    if folio and not bare:
        strip, _, side = str(layout.folio_position).partition("_")
        canvas.setFont(faces[(False, False)], metrics.body_size * 0.95)
        baseline = header_baseline if strip == "top" else 0.55 * metrics.bottom
        if side == "left":
            canvas.drawString(metrics.left, baseline, folio)
        elif side == "right":
            canvas.drawRightString(metrics.right, baseline, folio)
        else:
            canvas.drawCentredString(metrics.page_width / 2, baseline, folio)
    canvas.restoreState()


def text_under_image_pdf_bytes(
    draft: BookDraft,
    store_or_image_path_for: Any,
    page_map: dict[str, int] | None = None,
    *,
    metadata: "DepositMetadata | None" = None,
) -> bytes:
    """The batch's photographs as a PDF with the reading hidden under them.

    One PDF page per included page that has a photograph, in the book's
    order; the page is the photograph, at the photograph's proportions,
    and the reading is drawn invisibly where the planner sets it so the
    text can be selected, searched and extracted. ``store_or_image_path_for``
    is the batch's store (``raw_path`` is used) or a ``page_id → path``
    callable. ``page_map``, when given, is filled with each page's id and
    its zero-based PDF page. ``metadata`` sets the PDF's title, author and
    subject; without it the draft's title and author are used.
    """
    try:
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen.canvas import Canvas
    except ImportError as exc:  # pragma: no cover - handled by readiness UI
        raise RuntimeError("PDF export support is not installed.") from exc

    from mdcs.docx_apparatus import _RAISED

    image_path_for = _image_path_for(store_or_image_path_for)
    entries = draft.included_entries
    photographs: dict[str, _Photograph] = {}
    for entry in entries:
        path = image_path_for(entry.page_id)
        if path is None:
            continue
        photo = _photograph(Path(path))
        if photo is not None:
            photographs[entry.page_id] = photo

    required = {c for c in _draft_characters(draft) if c not in _RAISED}
    faces, measure = _fonts(required)
    layouts = _layouts_by_photograph(draft, measure, photographs)

    if metadata is not None:
        title = metadata.title or draft.display_title
        author = "; ".join(metadata.creators) or draft.author
        subject = metadata.description or f"Photographs of “{draft.full_name}”, with the reading under each page"
    else:
        title = draft.display_title
        author = draft.author
        subject = f"Photographs of “{draft.full_name}”, with the reading under each page"

    output = io.BytesIO()
    canvas = Canvas(output, pagesize=(PAGE_WIDTH, PAGE_WIDTH * 4 / 3), pageCompression=1)
    canvas.setTitle(title)
    canvas.setAuthor(author or "MDCS")
    canvas.setSubject(subject)
    canvas.setCreator("MDCS")
    index = 0
    for entry in entries:
        photo = photographs.get(entry.page_id)
        if photo is None:
            continue
        layout = layouts.get(entry.page_id)
        aspect = layout.metrics.aspect if layout is not None else photo.aspect
        page_width, page_height = PAGE_WIDTH, PAGE_WIDTH * aspect
        canvas.setPageSize((page_width, page_height))
        canvas.drawImage(
            ImageReader(io.BytesIO(photo.jpeg)), 0, 0, width=page_width, height=page_height
        )
        if layout is not None:
            _draw_hidden_text(canvas, entry, layout, faces, page_height)
        if page_map is not None:
            page_map[entry.page_id] = index
        canvas.showPage()
        index += 1
    if index == 0:
        # A batch without a single photograph still yields a valid file.
        canvas.setPageSize((PAGE_WIDTH, PAGE_WIDTH * 4 / 3))
        canvas.showPage()
    canvas.save()
    return output.getvalue()


def extracted_page_texts(pdf: bytes) -> list[str]:
    """The text a reader extracts from each page, in order — what a
    search engine or a repository indexer will see."""
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(pdf)
    texts: list[str] = []
    try:
        for page in document:
            textpage = page.get_textpage()
            try:
                texts.append(textpage.get_text_bounded())
            finally:
                textpage.close()
                page.close()
    finally:
        document.close()
    return texts


__all__ = [
    "INVISIBLE",
    "JPEG_QUALITY",
    "MAX_EDGE",
    "extracted_page_texts",
    "text_under_image_pdf_bytes",
]
