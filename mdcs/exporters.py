from __future__ import annotations

import html
import io
from pathlib import Path
from typing import Mapping, Sequence

from .review import ReviewSegment


BRAND_HEX = "#464836"


def text_bytes(text: str) -> bytes:
    return text.encode("utf-8")


def word_bytes(text: str, title: str = "Digitized Manuscript") -> bytes:
    try:
        from docx import Document
        from docx.enum.text import WD_BREAK
        from docx.shared import Inches, Pt, RGBColor
    except ImportError as exc:  # pragma: no cover - handled by readiness UI
        raise RuntimeError("Word export support is not installed.") from exc

    document = Document()
    document.core_properties.title = title
    section = document.sections[0]
    section.top_margin = Inches(0.8)
    section.bottom_margin = Inches(0.8)
    section.left_margin = Inches(0.85)
    section.right_margin = Inches(0.85)

    normal_style = document.styles["Normal"]
    normal_style.font.name = "Arial Unicode MS"
    normal_style.font.size = Pt(11)
    normal_style.font.color.rgb = RGBColor(32, 34, 30)

    heading = document.add_heading(title, level=0)
    heading.runs[0].font.name = "Arial Unicode MS"
    heading.runs[0].font.color.rgb = RGBColor(70, 72, 54)

    pages = text.split("\f")
    for page_index, page in enumerate(pages):
        if page_index:
            document.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        for paragraph in page.splitlines():
            if paragraph.strip():
                document.add_paragraph(paragraph)
            else:
                document.add_paragraph()

    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


def _unicode_font_path() -> Path | None:
    candidates = (
        Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
        Path("/Library/Fonts/Arial Unicode.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    )
    return next((path for path in candidates if path.exists()), None)


def pdf_bytes(text: str, title: str = "Digitized Manuscript") -> bytes:
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_CENTER
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import (
            PageBreak,
            Paragraph,
            SimpleDocTemplate,
            Spacer,
        )
    except ImportError as exc:  # pragma: no cover - handled by readiness UI
        raise RuntimeError("PDF export support is not installed.") from exc

    unicode_font = _unicode_font_path()
    if unicode_font is None:
        raise RuntimeError(
            "A Unicode font is required to export Ghanaian and phonetic "
            "characters as PDF."
        )
    try:
        pdfmetrics.registerFont(TTFont("MDCSUnicode", str(unicode_font)))
    except Exception as exc:
        raise RuntimeError(
            "The Unicode font could not be loaded. PDF export was stopped "
            "to avoid missing or substituted characters."
        ) from exc
    font_name = "MDCSUnicode"

    output = io.BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=22 * mm,
        leftMargin=22 * mm,
        topMargin=24 * mm,
        bottomMargin=22 * mm,
        title=title,
        author="Manuscript Digitization and Comparison System",
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "MDCS Title",
        parent=styles["Title"],
        fontName=font_name,
        fontSize=20,
        leading=25,
        textColor=colors.HexColor(BRAND_HEX),
        alignment=TA_CENTER,
        spaceAfter=16,
    )
    body_style = ParagraphStyle(
        "MDCS Body",
        parent=styles["BodyText"],
        fontName=font_name,
        fontSize=10.5,
        leading=16,
        textColor=colors.HexColor("#20221E"),
        spaceAfter=8,
    )

    story = [Paragraph(html.escape(title), title_style), Spacer(1, 5 * mm)]
    pages = text.split("\f")
    for page_index, page in enumerate(pages):
        if page_index:
            story.append(PageBreak())
        for paragraph in page.splitlines():
            if paragraph.strip():
                story.append(
                    Paragraph(
                        html.escape(paragraph).replace("\t", "&nbsp;" * 4),
                        body_style,
                    )
                )
            else:
                story.append(Spacer(1, 3 * mm))

    def add_page_number(canvas, doc) -> None:
        canvas.saveState()
        canvas.setFillColor(colors.HexColor("#777A71"))
        canvas.setFont(font_name, 8)
        canvas.drawCentredString(A4[0] / 2, 12 * mm, f"Page {doc.page}")
        canvas.restoreState()

    document.build(story, onFirstPage=add_page_number, onLaterPages=add_page_number)
    return output.getvalue()


def comparison_report_html(
    segments: Sequence[ReviewSegment],
    decisions: Mapping[str, str],
    title: str = "Manuscript Comparison Report",
) -> str:
    changes = [segment for segment in segments if segment.needs_decision]
    reviewed = sum(segment.id in decisions for segment in changes)
    rows: list[str] = []
    for index, segment in enumerate(changes, start=1):
        decision = {
            "reference": "Use published wording",
            "manuscript": "Keep manuscript wording",
        }.get(decisions.get(segment.id), "Not reviewed")
        rows.append(
            "<tr>"
            f"<td>{index}</td>"
            f"<td>{html.escape(segment.reference_text.strip() or 'No wording')}</td>"
            f"<td>{html.escape(segment.manuscript_text.strip() or 'No wording')}</td>"
            f"<td><strong>{decision}</strong></td>"
            "</tr>"
        )
    if not rows:
        rows.append(
            "<tr><td colspan='4'>The two texts match. No wording changes were found.</td></tr>"
        )
    return f"""<!doctype html>
<html lang="und" translate="no">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="google" content="notranslate">
<title>{html.escape(title)}</title>
<style>
body {{ color:#20221e; background:#fff; font:14px/1.55 "Noto Sans","DejaVu Sans","Arial Unicode MS",Arial,sans-serif; margin:0; }}
main {{ max-width:1200px; margin:auto; padding:32px; }}
h1 {{ color:{BRAND_HEX}; margin-bottom:6px; }}
.summary {{ color:#5d6158; margin-bottom:24px; }}
table {{ border-collapse:collapse; width:100%; table-layout:fixed; }}
th,td {{ border:1px solid #d8dad2; padding:10px; text-align:left; vertical-align:top; overflow-wrap:anywhere; }}
th {{ background:#eceee8; color:{BRAND_HEX}; }}
th:first-child,td:first-child {{ width:46px; }}
th:last-child,td:last-child {{ width:180px; }}
@media print {{ main {{ max-width:none; padding:0; }} tr {{ break-inside:avoid; }} }}
</style>
</head>
<body translate="no"><main translate="no">
<h1>{html.escape(title)}</h1>
<p class="summary">{len(changes)} differences · {reviewed} reviewed · {len(changes) - reviewed} remaining</p>
<table>
<thead><tr><th>No.</th><th>Published wording</th><th>Manuscript wording</th><th>Decision</th></tr></thead>
<tbody>{''.join(rows)}</tbody>
</table>
</main></body></html>"""
