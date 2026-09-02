from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Iterable

from mdcs.facsimile import layout_to_markdown, render_facsimile_html
from mdcs.layout import LayoutDocument, layout_to_plain_text


BRAND_HEX = "#464836"
PAPER_HEX = "#F5F0E4"
INK_HEX = "#292A23"
MUTED_HEX = "#6D6B60"

_BODY_PATTERN = re.compile(
    r"<body\b[^>]*>(?P<body>.*?)</body\s*>",
    flags=re.IGNORECASE | re.DOTALL,
)
_STYLE_PATTERN = re.compile(
    r"<style\b[^>]*>(?P<style>.*?)</style\s*>",
    flags=re.IGNORECASE | re.DOTALL,
)
_SCRIPT_PATTERN = re.compile(
    r"<script\b[^>]*>.*?</script\s*>",
    flags=re.IGNORECASE | re.DOTALL,
)
def _as_documents(documents: Iterable[LayoutDocument]) -> tuple[LayoutDocument, ...]:
    return tuple(documents)


def _facsimile_parts(document: LayoutDocument) -> tuple[list[str], str]:
    """Return renderer styles and body content from a fragment or full document."""
    rendered = render_facsimile_html(document, embedded=False)
    styles = [match.group("style") for match in _STYLE_PATTERN.finditer(rendered)]
    body_match = _BODY_PATTERN.search(rendered)
    body = body_match.group("body") if body_match else rendered
    # The downloadable facsimile is intentionally static. Interactive scripts used
    # by an in-app preview are unnecessary and can interfere with printing.
    body = _SCRIPT_PATTERN.sub("", body)
    return styles, body.strip()


def formatted_html(
    documents: Iterable[LayoutDocument],
    title: str = "Digitized Manuscript",
) -> str:
    """Build one self-contained, printable HTML document for all manuscript pages."""
    pages = _as_documents(documents)
    renderer_styles: list[str] = []
    rendered_pages: list[str] = []

    for index, document in enumerate(pages, start=1):
        page_styles, page_body = _facsimile_parts(document)
        renderer_styles.extend(page_styles)
        rendered_pages.append(
            '<section class="mdcs-export-page" '
            f'aria-label="Digitized manuscript page {index}">'
            f"{page_body}</section>"
        )

    if not rendered_pages:
        rendered_pages.append(
            '<section class="mdcs-export-page mdcs-export-empty">'
            "<p>No reconstructed pages are available.</p></section>"
        )

    unique_renderer_styles = "\n".join(dict.fromkeys(renderer_styles))
    safe_title = html.escape(title, quote=True)
    return f"""<!doctype html>
<html lang="und" translate="no">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="google" content="notranslate">
<title>{safe_title}</title>
<style>
{unique_renderer_styles}
:root {{
  color-scheme: light;
  --mdcs-brand: {BRAND_HEX};
  --mdcs-paper: {PAPER_HEX};
  --mdcs-ink: {INK_HEX};
  --mdcs-muted: {MUTED_HEX};
}}
* {{ box-sizing: border-box; }}
html {{ background: #E8E5DC; }}
body {{
  margin: 0;
  padding: 32px 18px;
  color: var(--mdcs-ink);
  background: #E8E5DC;
  font-family: "Noto Serif","Charis SIL","Doulos SIL","DejaVu Serif","Arial Unicode MS",Georgia,"Times New Roman",serif;
}}
.mdcs-export-book {{
  display: grid;
  justify-content: center;
  gap: 28px;
}}
.mdcs-export-page {{
  width: min(100%, 780px);
  min-height: 1040px;
  margin: 0 auto;
  overflow-wrap: anywhere;
  background: var(--mdcs-paper);
  box-shadow: 0 16px 45px rgba(38, 39, 31, .16);
}}
.mdcs-export-empty {{
  display: grid;
  place-items: center;
  padding: 48px;
  color: var(--mdcs-muted);
}}
@page {{
  size: A4;
  margin: 0;
}}
@media print {{
  html, body {{ background: #fff; }}
  body {{ padding: 0; }}
  .mdcs-export-book {{ display: block; }}
  .mdcs-export-page {{
    width: 210mm;
    min-height: 297mm;
    margin: 0;
    box-shadow: none;
    break-after: page;
    page-break-after: always;
  }}
  .mdcs-export-page:last-child {{
    break-after: auto;
    page-break-after: auto;
  }}
}}
</style>
</head>
<body>
<main class="mdcs-export-book" aria-label="{safe_title}" translate="no">
{''.join(rendered_pages)}
</main>
</body>
</html>
"""


def formatted_html_bytes(
    documents: Iterable[LayoutDocument],
    title: str = "Digitized Manuscript",
) -> bytes:
    return formatted_html(documents, title).encode("utf-8")


def clean_markdown(
    documents: Iterable[LayoutDocument],
    title: str | None = "Digitized Manuscript",
) -> str:
    """Build UTF-8 Markdown while retaining clear manuscript page boundaries."""
    pages = _as_documents(documents)
    sections: list[str] = []
    if title and title.strip():
        sections.append(f"# {' '.join(title.split())}")

    for page_number, document in enumerate(pages, start=1):
        page_markdown = layout_to_markdown(document).strip()
        if not page_markdown:
            page_markdown = layout_to_plain_text(document).strip()
        if page_number > 1:
            sections.append(f"<!-- Page {page_number} -->")
        if page_markdown:
            sections.append(page_markdown)

    return "\n\n".join(sections).rstrip() + "\n"


def clean_markdown_bytes(
    documents: Iterable[LayoutDocument],
    title: str | None = "Digitized Manuscript",
) -> bytes:
    return clean_markdown(documents, title).encode("utf-8")


def _unicode_font_paths() -> tuple[Path, Path, Path]:
    families = (
        (
            Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
            Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
            Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
        ),
        (
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf"),
        ),
        (
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf"),
        ),
        (
            Path("C:/Windows/Fonts/arial.ttf"),
            Path("C:/Windows/Fonts/arialbd.ttf"),
            Path("C:/Windows/Fonts/ariali.ttf"),
        ),
    )
    for regular, bold, italic in families:
        if regular.exists():
            return (
                regular,
                bold if bold.exists() else regular,
                italic if italic.exists() else regular,
            )
    # None of the named families is here. Before giving up, fall back to the
    # same search the book exporter uses, so an image that carries a Unicode
    # face under a path nobody listed still produces a PDF. Bold and italic
    # collapse onto the regular face; a book set in one weight is a far
    # smaller loss than no book at all.
    from mdcs.exporters import _unicode_font_path, missing_unicode_font_message

    found = _unicode_font_path()
    if found is not None:
        return (found, found, found)
    raise RuntimeError(missing_unicode_font_message())


def _register_unicode_fonts() -> tuple[str, str, str]:
    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
    except ImportError as exc:  # pragma: no cover - handled by the export page
        raise RuntimeError("PDF export support is not installed.") from exc

    regular_path, bold_path, italic_path = _unicode_font_paths()
    names = ("MDCSStructured", "MDCSStructuredBold", "MDCSStructuredItalic")
    registered = set(pdfmetrics.getRegisteredFontNames())
    for name, path in zip(names, (regular_path, bold_path, italic_path)):
        if name not in registered:
            pdfmetrics.registerFont(TTFont(name, str(path)))
    pdfmetrics.registerFontFamily(
        "MDCSStructured",
        normal=names[0],
        bold=names[1],
        italic=names[2],
        boldItalic=names[1],
    )
    return names


def _paragraph_markup(text: str) -> str:
    return html.escape(text, quote=False).replace("\t", "&nbsp;" * 4).replace(
        "\n", "<br/>"
    )


def _block_value(block: object, name: str, default: object = None) -> object:
    if isinstance(block, dict):
        return block.get(name, default)
    return getattr(block, name, default)


def _block_kind(block: object) -> str:
    raw = _block_value(block, "kind", "body_paragraph")
    value = getattr(raw, "value", raw)
    return str(value).strip().lower().replace("-", "_").replace(" ", "_")


def _ordered_blocks(document: LayoutDocument) -> list[object]:
    blocks = list(getattr(document, "blocks", ()) or ())

    def sort_key(item: tuple[int, object]) -> tuple[float, int]:
        index, block = item
        raw_order = _block_value(block, "order", index)
        try:
            return float(raw_order), index
        except (TypeError, ValueError):
            return float(index), index

    return [block for _, block in sorted(enumerate(blocks), key=sort_key)]


def formatted_pdf_bytes(
    documents: Iterable[LayoutDocument],
    title: str = "Digitized Manuscript",
) -> bytes:
    """Render structured manuscript pages to a book-like, Unicode-safe PDF."""
    try:
        import io

        from reportlab.lib import colors
        from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import (
            HRFlowable,
            PageBreak,
            Paragraph,
            SimpleDocTemplate,
            Spacer,
        )
    except ImportError as exc:  # pragma: no cover - handled by the export page
        raise RuntimeError("PDF export support is not installed.") from exc

    regular_font, bold_font, italic_font = _register_unicode_fonts()
    pages = _as_documents(documents)
    output = io.BytesIO()
    pdf = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=23 * mm,
        leftMargin=23 * mm,
        topMargin=23 * mm,
        bottomMargin=21 * mm,
        title=title,
        author="Manuscript Digitization and Comparison System",
    )

    title_style = ParagraphStyle(
        "MDCS Structured Title",
        fontName=bold_font,
        fontSize=15,
        leading=19,
        alignment=TA_CENTER,
        textColor=colors.HexColor(BRAND_HEX),
        spaceAfter=8,
    )
    heading_style = ParagraphStyle(
        "MDCS Structured Heading",
        fontName=bold_font,
        fontSize=11.5,
        leading=15,
        textColor=colors.HexColor(BRAND_HEX),
        spaceBefore=7,
        spaceAfter=5,
    )
    body_style = ParagraphStyle(
        "MDCS Structured Body",
        fontName=regular_font,
        fontSize=10.5,
        leading=15.5,
        alignment=TA_JUSTIFY,
        textColor=colors.HexColor(INK_HEX),
        firstLineIndent=5 * mm,
        spaceAfter=7,
    )
    quote_style = ParagraphStyle(
        "MDCS Structured Passage",
        fontName=italic_font,
        fontSize=10.25,
        leading=15,
        alignment=TA_LEFT,
        textColor=colors.HexColor(INK_HEX),
        leftIndent=12 * mm,
        rightIndent=7 * mm,
        spaceBefore=3,
        spaceAfter=8,
    )
    repair_style = ParagraphStyle(
        "MDCS Structured Repair",
        parent=quote_style,
        fontName=regular_font,
        textColor=colors.HexColor("#6A4511"),
        backColor=colors.HexColor("#FFF1CF"),
        borderColor=colors.HexColor("#A9782D"),
        borderWidth=0.6,
        borderPadding=7,
        spaceBefore=5,
        spaceAfter=8,
    )
    footnote_style = ParagraphStyle(
        "MDCS Structured Footnote",
        fontName=regular_font,
        fontSize=8,
        leading=11,
        textColor=colors.HexColor(MUTED_HEX),
        leftIndent=3 * mm,
        firstLineIndent=-3 * mm,
        spaceAfter=4,
    )
    empty_style = ParagraphStyle(
        "MDCS Structured Empty",
        fontName=italic_font,
        fontSize=10,
        leading=14,
        alignment=TA_CENTER,
        textColor=colors.HexColor(MUTED_HEX),
    )

    story: list[object] = []
    for page_index, document in enumerate(pages):
        if page_index:
            story.append(PageBreak())
        blocks = _ordered_blocks(document)
        flow_blocks = [
            block for block in blocks if _block_kind(block) != "footnote"
        ]
        footnotes = [
            block for block in blocks if _block_kind(block) == "footnote"
        ]
        heading_count = 0

        if not flow_blocks and not footnotes:
            plain_text = layout_to_plain_text(document).strip()
            if plain_text:
                story.append(
                    Paragraph(_paragraph_markup(plain_text), body_style)
                )
                continue
            story.append(
                Paragraph("No reconstructed text is available.", empty_style)
            )
            continue

        for block in flow_blocks:
            kind = _block_kind(block)
            text = str(_block_value(block, "text", "") or "")
            label = str(_block_value(block, "label", "") or "")
            markup = _paragraph_markup(text)
            label_markup = _paragraph_markup(label)
            if kind == "page_header":
                heading_count += 1
                story.append(
                    Paragraph(
                        markup,
                        title_style if heading_count == 1 else heading_style,
                    )
                )
            elif kind == "page_number":
                story.append(Paragraph(markup, footnote_style))
            elif kind == "special_passage":
                prefix = f"<b>{label_markup}</b>&nbsp; " if label_markup else ""
                story.append(Paragraph(f"{prefix}{markup}", quote_style))
            elif kind == "overlay_fragment":
                prefix = "<b>Reconstructed fragment — review needed</b>"
                if label_markup:
                    prefix += f" ({label_markup})"
                story.append(
                    Paragraph(f"{prefix}<br/>{markup}", repair_style)
                )
            else:
                story.append(Paragraph(markup, body_style))

        if footnotes:
            story.append(Spacer(1, 5 * mm))
            story.append(
                HRFlowable(
                    width="30%",
                    thickness=0.7,
                    color=colors.HexColor(BRAND_HEX),
                    hAlign="LEFT",
                    spaceAfter=5,
                )
            )
        for block in footnotes:
            marker = str(_block_value(block, "label", "") or "")
            text = str(_block_value(block, "text", "") or "")
            safe_marker = html.escape(marker, quote=False)
            story.append(
                Paragraph(
                    f"<super>{safe_marker}</super>&nbsp;"
                    f"{_paragraph_markup(text)}",
                    footnote_style,
                )
            )

    if not story:
        story.append(Paragraph("No reconstructed pages are available.", empty_style))

    def add_page_number(canvas, document) -> None:
        canvas.saveState()
        canvas.setFillColor(colors.HexColor(MUTED_HEX))
        canvas.setFont(regular_font, 8)
        canvas.drawCentredString(A4[0] / 2, 11 * mm, str(document.page))
        canvas.restoreState()

    pdf.build(
        story,
        onFirstPage=add_page_number,
        onLaterPages=add_page_number,
    )
    return output.getvalue()


# A photographed manuscript page holds roughly this many text lines; used to
# translate a normalized vertical gap between blocks into blank paragraphs.
_LINES_PER_PAGE = 40
# Cap the synthesized gap so approximated whitespace can never push a page's
# own footnotes past the page break onto the next Word page.
_MAX_GAP_LINES = 8


def _box_edges(block: object) -> tuple[float, float] | None:
    box = _block_value(block, "bounding_box")
    if box is None:
        return None
    top = _block_value(box, "y")
    height = _block_value(box, "height")
    try:
        top_value = float(top)
        height_value = float(height)
    except (TypeError, ValueError):
        return None
    return top_value, top_value + height_value


def _gap_blank_lines(previous_block: object, block: object) -> int:
    if previous_block is None:
        return 0
    previous_edges = _box_edges(previous_block)
    edges = _box_edges(block)
    if previous_edges is None or edges is None:
        return 0
    gap = edges[0] - previous_edges[1]
    # One line of the gap is already produced by the ordinary paragraph
    # transition, hence the -1.
    return max(0, min(int(gap * _LINES_PER_PAGE) - 1, _MAX_GAP_LINES))


def structured_word_bytes(
    documents: Iterable[LayoutDocument],
    title: str = "Digitized Manuscript",
) -> bytes:
    """Render structured pages to a docx that mirrors the photographed pages.

    One manuscript image becomes one Word page, in system order, keeping the
    running header, printed page number, body paragraphs, verse lines, and
    the page's own footnotes at the bottom of that same page.
    """
    try:
        import io

        from docx import Document
        from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_COLOR_INDEX
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Inches, Pt, RGBColor
    except ImportError as exc:  # pragma: no cover - handled by the export page
        raise RuntimeError("Word export support is not installed.") from exc

    brand = RGBColor(0x46, 0x48, 0x36)
    ink = RGBColor(0x29, 0x2A, 0x23)
    muted = RGBColor(0x6D, 0x6B, 0x60)

    doc = Document()
    doc.core_properties.title = title
    section = doc.sections[0]
    section.top_margin = Inches(0.8)
    section.bottom_margin = Inches(0.8)
    section.left_margin = Inches(0.85)
    section.right_margin = Inches(0.85)

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Arial Unicode MS"
    normal_style.font.size = Pt(11)
    normal_style.font.color.rgb = ink

    header_alignments = {
        "center": WD_ALIGN_PARAGRAPH.CENTER,
        "right": WD_ALIGN_PARAGRAPH.RIGHT,
        "left": WD_ALIGN_PARAGRAPH.LEFT,
    }

    def page_break() -> None:
        doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    def blank_lines(count: int) -> None:
        for _ in range(count):
            doc.add_paragraph()

    def add_footnote_rule() -> None:
        paragraph = doc.add_paragraph()
        # The rule spans only the left third of the text column, like the
        # printed footnote separator on the page.
        paragraph.paragraph_format.right_indent = Inches(4.6)
        properties = paragraph._p.get_or_add_pPr()
        borders = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        bottom.set(qn("w:val"), "single")
        bottom.set(qn("w:sz"), "6")
        bottom.set(qn("w:space"), "1")
        bottom.set(qn("w:color"), "464836")
        borders.append(bottom)
        properties.append(borders)

    def add_plain_lines(text: str) -> None:
        for line in text.splitlines():
            if line.strip():
                doc.add_paragraph(line)
            else:
                doc.add_paragraph()

    def add_empty_notice(message: str) -> None:
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run(message)
        run.italic = True
        run.font.color.rgb = muted

    pages = _as_documents(documents)
    for page_index, document in enumerate(pages):
        if page_index:
            page_break()
        blocks = _ordered_blocks(document)
        flow_blocks = [
            block for block in blocks if _block_kind(block) != "footnote"
        ]
        footnotes = [
            block for block in blocks if _block_kind(block) == "footnote"
        ]

        if not flow_blocks and not footnotes:
            plain_text = layout_to_plain_text(document).strip()
            if plain_text:
                add_plain_lines(plain_text)
            else:
                add_empty_notice("No reconstructed text is available.")
            continue

        previous_block: object = None
        for block in flow_blocks:
            blank_lines(_gap_blank_lines(previous_block, block))
            previous_block = block
            kind = _block_kind(block)
            text = str(_block_value(block, "text", "") or "")
            label = str(_block_value(block, "label", "") or "")
            role = str(_block_value(block, "role", "") or "").strip().lower()
            style = str(_block_value(block, "style", "") or "").strip().lower()

            if kind == "page_header":
                paragraph = doc.add_paragraph()
                if role == "running_header":
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    run = paragraph.add_run(text)
                    run.font.small_caps = True
                    run.font.size = Pt(9)
                    run.font.color.rgb = muted
                else:
                    if role in {"title", "chapter"}:
                        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    else:
                        paragraph.alignment = header_alignments.get(
                            style, WD_ALIGN_PARAGRAPH.LEFT
                        )
                    run = paragraph.add_run(text)
                    run.bold = True
                    run.font.size = (
                        Pt(13.5) if role in {"title", "chapter"} else Pt(12)
                    )
                    run.font.color.rgb = brand
            elif kind == "page_number":
                paragraph = doc.add_paragraph()
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                run = paragraph.add_run(text)
                run.font.size = Pt(8.5)
                run.font.color.rgb = muted
            elif kind == "special_passage":
                lines = text.split("\n")
                for line_index, line in enumerate(lines):
                    paragraph = doc.add_paragraph()
                    paragraph.paragraph_format.left_indent = Inches(0.5)
                    if line_index < len(lines) - 1:
                        paragraph.paragraph_format.space_after = Pt(0)
                    if line_index == 0 and label:
                        label_run = paragraph.add_run(f"{label}  ")
                        label_run.bold = True
                    run = paragraph.add_run(line)
                    run.italic = True
            elif kind == "overlay_fragment":
                paragraph = doc.add_paragraph()
                lead = "Reconstructed fragment — review needed"
                if label:
                    lead += f" ({label})"
                lead_run = paragraph.add_run(lead)
                lead_run.bold = True
                lead_run.font.highlight_color = WD_COLOR_INDEX.YELLOW
                lead_run.add_break(WD_BREAK.LINE)
                run = paragraph.add_run(text)
                run.font.highlight_color = WD_COLOR_INDEX.YELLOW
            else:
                paragraph = doc.add_paragraph(text)
                paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                if style == "first-line-indent:yes":
                    paragraph.paragraph_format.first_line_indent = Inches(0.25)

        if footnotes:
            if previous_block is not None:
                blank_lines(_gap_blank_lines(previous_block, footnotes[0]))
            add_footnote_rule()
        for block in footnotes:
            marker = str(_block_value(block, "label", "") or "")
            text = str(_block_value(block, "text", "") or "")
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.left_indent = Pt(12)
            paragraph.paragraph_format.first_line_indent = Pt(-12)
            if marker:
                marker_run = paragraph.add_run(marker)
                marker_run.font.superscript = True
                marker_run.font.size = Pt(9)
                marker_run.font.color.rgb = muted
                spacer_run = paragraph.add_run(" ")
                spacer_run.font.size = Pt(9)
            run = paragraph.add_run(text)
            run.font.size = Pt(9)
            run.font.color.rgb = muted

    if not pages:
        add_empty_notice("No reconstructed pages are available.")

    output = io.BytesIO()
    doc.save(output)
    return output.getvalue()


# Clear aliases for callers that prefer artifact-oriented naming.
structured_html_bytes = formatted_html_bytes
structured_markdown_bytes = clean_markdown_bytes
structured_pdf_bytes = formatted_pdf_bytes
facsimile_html_bytes = formatted_html_bytes
markdown_bytes = clean_markdown_bytes
facsimile_pdf_bytes = formatted_pdf_bytes
structured_docx_bytes = structured_word_bytes


__all__ = [
    "clean_markdown",
    "clean_markdown_bytes",
    "facsimile_html_bytes",
    "facsimile_pdf_bytes",
    "formatted_html",
    "formatted_html_bytes",
    "formatted_pdf_bytes",
    "markdown_bytes",
    "structured_html_bytes",
    "structured_markdown_bytes",
    "structured_pdf_bytes",
]
