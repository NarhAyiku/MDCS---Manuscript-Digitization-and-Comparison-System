from __future__ import annotations

import html
import io
import os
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


#: The font MDCS carries itself, used when the machine has none of its own.
#:
#: A PDF embeds the glyphs it draws, so this is a property of the machine
#: doing the export and not of the book. A reader only found the old path
#: lookup was incomplete after finishing a book and being told a Unicode
#: font was required, with no edition handed over (EL-098).
#: Installing one in the image fixes that image; carrying one fixes every
#: image, including the next base image somebody moves to. DejaVu is
#: redistributable — see assets/fonts/LICENSE-DejaVu.txt — and covers the
#: Ghanaian and phonetic range in all three weights the book is set in.
VENDORED_FONT_DIRECTORY = Path(__file__).resolve().parent.parent / "assets" / "fonts"

#: Where a Unicode face may be found, in the order they are preferred.
#:
#: This used to be four hard-coded file paths, two of which were the same
#: path typed twice. The affected export found none of them and failed with
#: "A Unicode font is required," without saying which file was expected
#: (EL-098). The list is now a search: named files first, then any of the
#: known family file names inside any of the known font directories, so a
#: base image that puts DejaVu somewhere slightly different still works.
_UNICODE_FONT_FILES = (
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/local/share/fonts/DejaVuSans.ttf",
)

#: Directories swept for :data:`_UNICODE_FONT_NAMES` when none of the exact
#: paths above exists.
_FONT_DIRECTORIES = (
    "/usr/share/fonts",
    "/usr/local/share/fonts",
    "/Library/Fonts",
    "/System/Library/Fonts/Supplemental",
)

#: File names that carry the Ghanaian and phonetic range, best first.
_UNICODE_FONT_NAMES = (
    "DejaVuSans.ttf",
    "DejaVuSerif.ttf",
    "FreeSerif.ttf",
    "FreeSans.ttf",
    "NotoSans-Regular.ttf",
    "LiberationSans-Regular.ttf",
)


#: The four faces the finished PDF is set in (``complete_book_export``),
#: all carried in the repository so every machine draws the same book.
BOOK_SERIF_FILES = (
    "LiberationSerif-Regular.ttf",
    "LiberationSerif-Bold.ttf",
    "LiberationSerif-Italic.ttf",
    "LiberationSerif-BoldItalic.ttf",
)


def book_fonts_missing() -> list[str]:
    """The carried book faces this machine does *not* have, by file name.

    Empty where the deployment is whole. A worker image built without
    ``assets/fonts`` still draws a PDF — the candidate list falls through to
    DejaVu Serif, 28% wider, and every page breaks in a different place
    (EL-112, EL-124). That fallback is right for a laptop and wrong for a
    file nobody is watching being made, so a build that is going to be
    stored for people to download checks this first and records the fault
    instead of shipping the wrong book.
    """
    return [name for name in BOOK_SERIF_FILES if not (VENDORED_FONT_DIRECTORY / name).is_file()]


def vendored_font(name: str = "DejaVuSerif.ttf") -> Path | None:
    """One of the font files shipped with MDCS, if it is still there."""
    candidate = VENDORED_FONT_DIRECTORY / name
    return candidate if candidate.is_file() else None


def unicode_font_search_paths() -> tuple[str, ...]:
    """Everything :func:`_unicode_font_path` would look at, in order.

    Exposed so a failure can say where it looked rather than only that it
    failed, and so ``scripts/mdcs_doctor.py`` can report the same list
    before anybody discovers the gap by losing a finished book to it.
    """
    override = (os.environ.get("MDCS_UNICODE_FONT") or "").strip()
    return (
        ((override,) if override else ())
        + _UNICODE_FONT_FILES
        + tuple(
            f"{directory}/**/{name}"
            for directory in _FONT_DIRECTORIES
            for name in _UNICODE_FONT_NAMES
        )
        + (str(VENDORED_FONT_DIRECTORY / "DejaVuSerif.ttf"),)
    )


def _unicode_font_path() -> Path | None:
    """A font file covering the Ghanaian and phonetic range, or ``None``.

    ``MDCS_UNICODE_FONT`` names one explicitly and wins outright, which is
    the escape hatch for an image whose fonts live somewhere this does not
    think to look.
    """
    override = (os.environ.get("MDCS_UNICODE_FONT") or "").strip()
    if override and Path(override).is_file():
        return Path(override)
    for candidate in _UNICODE_FONT_FILES:
        if Path(candidate).is_file():
            return Path(candidate)
    for directory in _FONT_DIRECTORIES:
        root = Path(directory)
        if not root.is_dir():
            continue
        for name in _UNICODE_FONT_NAMES:
            found = next(root.rglob(name), None)
            if found is not None:
                return found
    # Nothing installed. MDCS carries its own rather than failing, so a PDF
    # can be drawn on a machine with no fonts at all.
    return vendored_font()


def missing_unicode_font_message() -> str:
    """What to say, and what to do about it, when no such font is installed.

    A message that only states the requirement leaves the reader with a
    finished book and nothing to act on. This one names the fix.
    """
    return (
        "A Unicode font is required to export Ghanaian and phonetic "
        "characters as PDF, and none could be found — not even the one "
        f"MDCS carries at {VENDORED_FONT_DIRECTORY}, which suggests it was "
        "left out of this deployment. Restore it, install the DejaVu fonts "
        "(on Debian or Ubuntu: apt-get install fonts-dejavu-core "
        "fonts-dejavu-extra), or set MDCS_UNICODE_FONT to the full path of "
        "a font file that covers them. The Word edition does not need one "
        "and is unaffected."
    )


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
        raise RuntimeError(missing_unicode_font_message())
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
