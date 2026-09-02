"""Downloadable e-books of a complete book, set like a printed book.

The Word and PDF exports follow the render plan the engine builds
(:func:`mdcs.complete_book.build_render_plan`), which sequences the e-book
the way books are made: a clean typeset cover first, then every source sheet
in order — title page, blank leaves, contents, body — and the back cover
last. Source photographs remain review evidence and are not part of the
finished edition.

Both files follow the conventions professional book interiors follow
(Chicago Manual of Style structure; trade-press layout practice):

- **Trim size**: pages are 6 × 9 inches — the standard US trade book —
  not office A4/Letter sheets.
- **Folios** (page numbers) carry the number the original book prints:
  roman numerals through the front matter, arabic numbers through the
  body.  Display pages (covers, the title page, the edition notice) and
  blank leaves carry no folio at all — a blank page with a page number
  is the classic sign of an amateur layout.
- **Running heads** alternate the way a spread reads: the book title on
  left-hand (verso) pages, the current chapter on right-hand (recto)
  pages.  They are suppressed on chapter openings (which take a centred
  *drop folio* at the foot instead), on contents pages, and on every
  display and blank page.
- **Body text** is set in a serif book face, justified, with a
  first-line indent and no space between paragraphs; the paragraph that
  opens a page or follows a heading starts flush, the way books set
  their openings.  Chapter openings take a drop of white space, and the
  chapter title is centred.
- **Display pages** — covers, the title page, blank leaves — are centred
  on the page, and blank leaves of the original stay blank (and
  counted) with only a small note saying so.
- A generated title page is followed by a generated **edition notice**
  on its verso, the way printed books carry their copyright page.
- The **PDF** additionally carries bookmarks (an outline of the
  chapters) and a clickable table of contents, so it navigates like a
  real e-book.

The table of contents is either rebuilt in place — clean entries with the
original page numbers — or, when the reviewer prefers, the photographed
contents page is reproduced word for word.

Fonts: the PDF prefers a serif book face (Times New Roman or DejaVu
Serif) and *verifies, character by character, that the face covers every
character the book actually uses* — Ghanaian and phonetic letters
included — before committing to it; otherwise it falls back to the
Unicode-safe face the rest of MDCS uses, so a Ɔ is never substituted or
dropped.  The Word file names the same faces and lets Word's own font
substitution guard the rare missing glyph.
"""

from __future__ import annotations

import html
import io
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable

from mdcs.complete_book import (
    CHAPTER,
    RENDER_BLANK,
    RENDER_COVER,
    RENDER_GENERATED_COPYRIGHT,
    RENDER_GENERATED_TITLE,
    RENDER_GENERATED_TOC,
    RENDER_PAGE,
    SECTION,
    SPECIAL,
    BookDraft,
    BookPageEntry,
    RenderPage,
    build_render_plan,
)
# Imported as a module, not as two names. Binding the functions here would
# freeze whatever `mdcs.exporters` held at import time, and this module is
# imported lazily — inside the export call — so "at import time" is
# whenever the first book in a process happens to be built.
from mdcs import exporters

INK_RGB = (26, 26, 26)
MUTED_HEX = "#6B6E66"
#: Word names its faces; Word substitutes per character when one is
#: missing, so a serif book face is safe there. Times New Roman covers
#: the Ghanaian and phonetic range (verified against its character map).
_SERIF_FONT_NAME = "Times New Roman"
_SANS_FONT_NAME = "Arial"

#: Serif candidates for the PDF, tried in order. Each is only accepted
#: after its character map is checked against the book's own text.
_SERIF_FONT_CANDIDATES = (
    {
        "regular": "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
        "bold": "/System/Library/Fonts/Supplemental/Times New Roman Bold.ttf",
        "italic": (
            "/System/Library/Fonts/Supplemental/Times New Roman Italic.ttf"
        ),
    },
    {
        "regular": "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        "bold": "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "italic": "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
    },
    # Last, and always present: the faces MDCS carries. A book set in these
    # is a properly typeset book — regular, bold and italic — rather than
    # the single-weight fallback a machine with no fonts would otherwise
    # get.
    {
        "regular": str(exporters.VENDORED_FONT_DIRECTORY / "DejaVuSerif.ttf"),
        "bold": str(exporters.VENDORED_FONT_DIRECTORY / "DejaVuSerif-Bold.ttf"),
        "italic": str(
            exporters.VENDORED_FONT_DIRECTORY / "DejaVuSerif-Italic.ttf"
        ),
    },
)

#: Faces to set the Word book in, best first. Each is named as Word knows it
#: and paired with a local file so its coverage can actually be checked. A
#: handsome face that cannot render this book's characters is not a candidate:
#: Georgia and Palatino, for instance, have no ɛ, which is not a compromise a
#: book of Ghanaian material can make.
_WORD_SERIF_CANDIDATES = (
    ("Cambria", "/System/Library/Fonts/Supplemental/Cambria.ttc"),
    ("Palatino Linotype", "/System/Library/Fonts/Palatino.ttc"),
    ("Georgia", "/System/Library/Fonts/Supplemental/Georgia.ttf"),
    ("Times New Roman", "/System/Library/Fonts/Supplemental/Times New Roman.ttf"),
)

#: Proofing and hyphenation language for the finished book. Ghanaian English
#: follows British spelling, and the tag also stops Word hyphenating by
#: American rules.
_BOOK_LANGUAGE = "en-GB"

_BLANK_NOTE = "This page is blank in the original book."

#: Page furniture modes, deciding what the header and footer carry.
_MODE_DISPLAY = "display"  # covers, title pages, edition notice: nothing
_MODE_BLANK = "blank"  # blank leaves: nothing (a folio here reads amateur)
_MODE_OPENER = "opener"  # chapter openings, contents: drop folio only
_MODE_NORMAL = "normal"  # running head + folio

ImagePathResolver = Callable[[str], Path | None]


def book_filename(title: str, extension: str) -> str:
    """A tidy download filename derived from the book title."""
    slug = re.sub(r"[^\w\s-]", "", title, flags=re.UNICODE).strip()
    slug = re.sub(r"[\s_-]+", "-", slug).strip("-").lower() or "complete-book"
    return f"{slug[:60]}.{extension}"


def _unread_placeholder(entry: BookPageEntry) -> str:
    # Worded for both places a book is read — the studio and the cloud
    # pipeline — so neither sends its reader to the other's controls.
    return (
        "[This page has no reading yet. Its photograph is "
        f"{entry.name}; read it and export the book again.]"
    )


def _edition_notice_lines(draft: BookDraft) -> list[str]:
    """The verso-of-title edition notice, the way printed books carry it."""
    lines = [draft.title]
    if draft.author:
        lines.append(draft.author)
    lines.append("")
    lines.append(
        "This digital edition was produced from photographs of the "
        f"original hard-copy book, {date.today().year}."
    )
    lines.append("The pagination mirrors the original, page for page.")
    lines.append("Made with MDCS · E-Book Studio")
    return lines


#: The marks a printed footnote is called by, in the order they are tried.
#: Superscript digits come first because that is what the reader carries.
_FOOTNOTE_MARKS = "¹²³⁴⁵⁶⁷⁸⁹⁰*†‡§¶"

_TITLE_PAGE_EDITION = re.compile(
    r"^(?:(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|"
    r"tenth|\d+(?:st|nd|rd|th))\s+edition\b|(?:volume|vol\.?|part)\b)",
    re.IGNORECASE,
)
_TITLE_PAGE_CREDIT = re.compile(
    r"^(?:edited|translated|compiled|revised)\s+by\b|^by\b",
    re.IGNORECASE,
)
_TITLE_PAGE_IMPRINT = re.compile(
    r"^(?:this book may be cited|published by|printed by|isbn\b|copyright\b)"
    r"|\b(?:ltd\.?|limited|press|publishers?)\b.*\b(?:19|20)\d{2}\b",
    re.IGNORECASE,
)


def _title_page_line_roles(items: list) -> list[str]:
    """Give a photographed title page a restrained typographic hierarchy."""
    roles: list[str] = []
    metadata_started = False
    for item in items:
        text = " ".join(item.text.split())
        if _TITLE_PAGE_EDITION.search(text):
            role = "edition"
            metadata_started = True
        elif _TITLE_PAGE_CREDIT.search(text):
            role = "credit"
            metadata_started = True
        elif _TITLE_PAGE_IMPRINT.search(text):
            role = "imprint"
            metadata_started = True
        elif metadata_started:
            role = "imprint"
        elif item.kind in (CHAPTER, SECTION):
            role = "title"
        else:
            role = "credit"
        roles.append(role)
    return roles


def _split_footnote_marker(footnote: str) -> tuple[str, str]:
    """Separate a note's printed marker from the note itself.

    A reading keeps the marker at the head of the note ("¹ Rattray, p. 214")
    and again in the body where the note is called. Knowing the marker is what
    lets the reference be planted where the original put it, rather than
    appended to whatever paragraph happens to be last.
    """

    text = footnote.strip()
    if not text:
        return "", ""
    marker = ""
    for character in text:
        if character in _FOOTNOTE_MARKS or (character.isdigit() and not marker):
            marker += character
            continue
        break
    if not marker:
        return "", text
    remainder = text[len(marker) :].lstrip(" .)]")
    return marker, remainder or text


def _resolve_image(
    image_path_for: ImagePathResolver | None, page_id: str
) -> Path | None:
    if image_path_for is None:
        return None
    path = image_path_for(page_id)
    if path is not None and Path(path).exists():
        return Path(path)
    return None


def _draft_characters(draft: BookDraft) -> set[str]:
    """Every character the finished book must be able to print."""
    pieces: list[str] = [draft.title, draft.author, _BLANK_NOTE]
    for entry in draft.entries:
        pieces.append(entry.name)
        pieces.append(entry.display_number)
        pieces.append(entry.folio_label)
        pieces.append(entry.folio_note)
        pieces.extend(item.text for item in entry.items)
        pieces.extend(entry.footnotes)
    for toc_entry in draft.toc:
        pieces.append(toc_entry.title)
        pieces.append(toc_entry.display_number)
    characters = set("".join(pieces))
    characters.update("0123456789ivxlcdm—–-[]().,;:’“”")
    return {char for char in characters if ord(char) >= 0x20}


# --------------------------------------------------------------------------
# Page furniture: what the header and footer of every output page carry


@dataclass
class _Furniture:
    """How one output page is furnished and aligned."""

    mode: str = _MODE_NORMAL
    folio: str = ""
    folio_note: str = ""
    chapter: str = ""  # the chapter a recto running head shows
    vertical: str = "top"  # "top" | "center" | "bottom"


def _furniture_plan(
    draft: BookDraft, plan: list[RenderPage]
) -> list[_Furniture]:
    """Set the folios and running heads the way books set them.

    The folio is the number the original book prints on that page.
    Covers, title pages, the edition notice, and blank leaves stay
    completely bare.  Chapter openings and contents pages suppress the
    running head and take a centred drop folio at the foot.  Every other
    page carries the running head — the book title on verso pages, the
    current chapter on recto pages — with the folio beside it at the
    outer margin.
    """
    current_chapter = ""
    furniture: list[_Furniture] = []
    for page in plan:
        entry = page.entry
        if page.kind in (RENDER_COVER, RENDER_GENERATED_TITLE):
            furniture.append(_Furniture(_MODE_DISPLAY, vertical="center"))
            continue
        if page.kind == RENDER_GENERATED_COPYRIGHT:
            furniture.append(_Furniture(_MODE_DISPLAY, vertical="bottom"))
            continue
        if page.kind == RENDER_GENERATED_TOC or entry is None:
            furniture.append(_Furniture(_MODE_OPENER))
            continue
        if page.kind == RENDER_BLANK:
            furniture.append(_Furniture(_MODE_BLANK, vertical="center"))
            continue
        opener = any(item.kind == CHAPTER for item in entry.items)
        if opener and entry.chapter_title:
            current_chapter = " ".join(entry.chapter_title.split())
        if entry.is_title_page:
            furniture.append(_Furniture(_MODE_DISPLAY, vertical="center"))
            continue
        if entry.is_copyright_page:
            furniture.append(_Furniture(_MODE_DISPLAY))
            continue
        if opener or entry.is_toc_page or not entry.display_number:
            furniture.append(
                _Furniture(
                    _MODE_OPENER,
                    folio=entry.folio_label,
                    folio_note=entry.folio_note,
                    chapter=current_chapter,
                )
            )
            continue
        furniture.append(
            _Furniture(
                _MODE_NORMAL,
                folio=entry.folio_label,
                folio_note=entry.folio_note,
                chapter=current_chapter,
            )
        )
    return furniture


# --------------------------------------------------------------------------
# Word


def complete_book_docx_bytes(
    draft: BookDraft,
    *,
    include_images: bool = False,
    image_path_for: ImagePathResolver | None = None,
) -> bytes:
    try:
        from docx import Document
        from docx.enum.section import WD_SECTION
        from docx.enum.style import WD_STYLE_TYPE
        from docx.enum.text import (
            WD_ALIGN_PARAGRAPH,
            WD_BREAK,
            WD_TAB_ALIGNMENT,
            WD_TAB_LEADER,
        )
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Inches, Pt, RGBColor
    except ImportError as exc:  # pragma: no cover - handled by readiness UI
        raise RuntimeError("Word export support is not installed.") from exc

    from mdcs.docx_apparatus import (
        Footnotes,
        add_internal_link,
        bookmark,
        enable_hyphenation,
        enable_ligatures,
        font_covering,
        normalise_raised_characters,
        safe_anchor,
        set_kerning,
        set_language,
        set_leading,
        start_on_recto,
        update_fields_on_open,
    )

    ink = RGBColor(*INK_RGB)
    muted = RGBColor(107, 110, 102)

    # Raised characters are set as real superscript further down, so they are
    # not among the characters the face has to carry.
    from mdcs.docx_apparatus import _RAISED

    required = {
        character
        for character in _draft_characters(draft)
        if character not in _RAISED
    }
    # On a host with none of these font files — the Linux container, for
    # instance — no candidate can be verified and the export falls back to
    # Times New Roman, which is both the safest name to put in a Word file and
    # the face with the widest coverage of this material anyway. Choosing a
    # face must never be able to stop a book being built.
    try:
        serif_name = (
            font_covering(required, _WORD_SERIF_CANDIDATES) or _SERIF_FONT_NAME
        )
    except Exception:
        serif_name = _SERIF_FONT_NAME

    document = Document()
    document.core_properties.title = draft.title
    if draft.author:
        document.core_properties.author = draft.author

    # Trade trim and mirrored margins: 6 × 9 in pages, the inner margin
    # (toward the spine) a little larger than the outer, the way bound
    # books are set. Verso and recto get their own running heads.
    settings_element = document.settings.element
    if settings_element.find(qn("w:mirrorMargins")) is None:
        settings_element.append(OxmlElement("w:mirrorMargins"))
    document.settings.odd_and_even_pages_header_footer = True
    first_section = document.sections[0]
    first_section.page_width = Inches(6)
    first_section.page_height = Inches(9)
    first_section.top_margin = Inches(0.75)
    first_section.bottom_margin = Inches(0.85)
    first_section.left_margin = Inches(0.85)  # inner (spine) margin
    first_section.right_margin = Inches(0.7)  # outer margin
    text_width = Inches(6) - Inches(0.85) - Inches(0.7)

    normal = document.styles["Normal"]
    normal.font.name = serif_name
    normal.font.size = Pt(11)
    normal.font.color.rgb = ink

    # Body paragraphs are set the way books set them: justified, a
    # first-line indent, no space between paragraphs; openings after a
    # heading start flush instead.
    body_style = document.styles.add_style(
        "MDCS Book Body", WD_STYLE_TYPE.PARAGRAPH
    )
    body_style.base_style = document.styles["Normal"]
    body_style.font.name = serif_name
    body_style.font.size = Pt(11)
    body_style.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    body_style.paragraph_format.first_line_indent = Inches(0.3)
    body_style.paragraph_format.space_after = Pt(0)
    body_style.paragraph_format.widow_control = True

    # Justified text without hyphenation opens rivers of white space between
    # words, which is the clearest sign a book was generated rather than
    # typeset. Kerning is what the typeface was drawn to be read with.
    enable_hyphenation(document)
    set_kerning(normal)
    set_kerning(body_style)
    enable_ligatures(normal)
    enable_ligatures(body_style)
    # Word's single spacing crowds an 11-point serif and greys the page; a
    # book leads roughly a fifth over the type size.
    set_leading(body_style, points=13.4)
    # Untagged, a book of Ghanaian material is proofed against Word's default
    # and underlined as misspelled almost throughout.
    set_language(document, _BOOK_LANGUAGE)
    update_fields_on_open(document)

    # Real Word footnotes, kept in a part of their own, so they renumber and
    # follow their reference instead of sitting as small text at a page foot.
    notes = Footnotes(document)


    def set_vertical(section, value: str) -> None:
        sect_pr = section._sectPr
        for element in sect_pr.findall(qn("w:vAlign")):
            sect_pr.remove(element)
        if value != "top":
            v_align = OxmlElement("w:vAlign")
            v_align.set(qn("w:val"), value)
            sect_pr.append(v_align)

    def write_strip(
        container,
        text: str,
        *,
        small_caps: bool = False,
        note: str = "",
    ):
        paragraph = container.paragraphs[0]
        paragraph.text = ""
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if text:
            run = paragraph.add_run(text)
            # Running heads are set apart from the body: a small sans
            # face in small caps, the way trade interiors set them.
            run.font.name = _SANS_FONT_NAME if small_caps else serif_name
            run.font.size = Pt(8 if small_caps else 9)
            run.font.color.rgb = muted
            run.font.small_caps = small_caps
        if note:
            paragraph.add_run().add_break()
            note_run = paragraph.add_run(note)
            note_run.font.name = _SANS_FONT_NAME
            note_run.font.size = Pt(7)
            note_run.font.italic = True
            note_run.font.color.rgb = muted

    book_head = " ".join(draft.title.split())

    def furnish(section, spec: _Furniture) -> None:
        set_vertical(section, spec.vertical)
        if spec.mode == _MODE_NORMAL:
            # Verso (even) pages head the book title; recto (odd) pages
            # head the current chapter. Word applies the right one by
            # physical page parity. The folio sits centred at the foot.
            odd_head = spec.chapter or book_head
            even_head = book_head
            folio = spec.folio
        elif spec.mode == _MODE_OPENER:
            # Chapter openings and contents pages: no running head, a
            # centred drop folio at the foot.
            odd_head = even_head = ""
            folio = spec.folio
        else:  # display and blank pages stay completely bare
            odd_head = even_head = ""
            folio = ""
        for strip, text, caps, note in (
            (section.header, odd_head, True, ""),
            (section.even_page_header, even_head, True, ""),
            (section.footer, folio, False, spec.folio_note),
            (section.even_page_footer, folio, False, spec.folio_note),
        ):
            # A freshly added section clones the previous one's strips;
            # relink and unlink so this page gets strips of its own
            # instead of overwriting the shared ones.
            strip.is_linked_to_previous = True
            strip.is_linked_to_previous = False
            write_strip(strip, text, small_caps=caps, note=note)

    def styled_heading(text: str, level: int, *, center: bool = False):
        heading = document.add_heading(text, level=level)
        anchor = anchors.get(text)
        if anchor:
            bookmark(heading, anchor)
        if center:
            heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for run in heading.runs:
            run.font.name = serif_name
            run.font.color.rgb = ink
            run.font.size = Pt(16 if level == 1 else 12.5)
        return heading

    def page_break() -> None:
        document.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    def add_photo(path: Path, caption: str | None) -> None:
        try:
            document.add_picture(str(path), width=text_width)
            document.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        except Exception:
            # An unembeddable image (HEIC without conversion, a truncated
            # file) must not sink the whole book.
            return
        if caption:
            caption_paragraph = document.add_paragraph()
            caption_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = caption_paragraph.add_run(caption)
            run.font.name = _SANS_FONT_NAME
            run.font.size = Pt(8)
            run.font.color.rgb = muted

    def centered_line(
        text: str,
        *,
        size: float,
        bold: bool = False,
        italic: bool = False,
        color=None,
        space_before: float = 0,
    ):
        paragraph = document.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if space_before:
            paragraph.paragraph_format.space_before = Pt(space_before)
        run = paragraph.add_run(text)
        run.font.name = serif_name
        run.font.size = Pt(size)
        run.font.bold = bold
        run.font.italic = italic
        run.font.color.rgb = color if color is not None else ink
        return paragraph

    def render_generated_title() -> None:
        centered_line(draft.title, size=28, bold=True, space_before=18)
        if draft.author:
            centered_line(draft.author, size=14, space_before=14)

    def render_edition_notice() -> None:
        # The verso of the title page: a quiet, small edition notice at
        # the foot, the way printed books carry their copyright page.
        for line in _edition_notice_lines(draft):
            if not line:
                document.add_paragraph()
                continue
            centered_line(line, size=8.5, color=muted)

    def render_generated_toc() -> None:
        styled_heading("Contents", 1, center=True)
        document.add_paragraph()
        for entry in draft.toc:
            paragraph = document.add_paragraph()
            paragraph.paragraph_format.tab_stops.add_tab_stop(
                text_width, WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS
            )
            if entry.level > 1:
                paragraph.paragraph_format.left_indent = Inches(0.3)
            anchor = anchors.get(entry.target)
            if anchor:
                title_part = add_internal_link(paragraph, entry.title, anchor)
            else:
                title_part = paragraph.add_run(entry.title)
            title_part.font.name = serif_name
            if entry.level == 1:
                title_part.font.bold = True
            paragraph.add_run("\t")
            number_part = paragraph.add_run(entry.display_number or "—")
            number_part.font.name = serif_name
            number_part.font.color.rgb = muted

    def render_blank_note() -> None:
        note = document.add_paragraph()
        note.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = note.add_run(_BLANK_NOTE)
        run.font.italic = True
        run.font.size = Pt(8.5)
        run.font.color.rgb = muted

    def render_page(entry: BookPageEntry) -> None:
        # A photographed title page keeps its own wording, centred the way
        # title pages are set.
        center = entry.is_title_page or entry.is_cover
        # The paragraph that opens a page (often a continuation) or
        # follows a heading starts flush, the way books set openings.
        flush_next = True
        opens_with_chapter = bool(
            entry.items and entry.items[0].kind == CHAPTER
        )
        if opens_with_chapter and not center:
            # A chapter opening takes a drop of white space before the
            # title, the way printed chapters open partway down the page.
            drop = document.add_paragraph()
            drop.paragraph_format.space_after = Pt(60)
        body_paragraphs: list = []
        if not entry.has_reading:
            placeholder = document.add_paragraph()
            run = placeholder.add_run(_unread_placeholder(entry))
            run.font.italic = True
            run.font.color.rgb = muted
        title_roles = _title_page_line_roles(entry.items) if center else []
        for item_index, item in enumerate(entry.items):
            if center:
                role = title_roles[item_index]
                if role == "title":
                    centered_line(
                        item.text,
                        size=19,
                        bold=True,
                        space_before=8 if item_index else 0,
                    )
                elif role == "edition":
                    centered_line(
                        item.text, size=12.5, bold=True, space_before=10
                    )
                elif role == "credit":
                    centered_line(item.text, size=11, space_before=9)
                else:
                    centered_line(item.text, size=9.5, space_before=7)
                continue
            if item.kind == CHAPTER:
                styled_heading(item.text, 1, center=True)
                flush_next = True
            elif item.kind == SECTION:
                styled_heading(item.text, 2, center=center)
                flush_next = True
            elif item.kind == SPECIAL:
                paragraph = document.add_paragraph()
                paragraph.paragraph_format.left_indent = Inches(0.3)
                run = paragraph.add_run(item.text)
                run.font.italic = True
            else:
                for line in item.text.splitlines() or [""]:
                    if center:
                        paragraph = document.add_paragraph(line)
                        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    else:
                        paragraph = document.add_paragraph(
                            line, style=body_style
                        )
                        if flush_next:
                            paragraph.paragraph_format.first_line_indent = (
                                Inches(0)
                            )
                        body_paragraphs.append(paragraph)
                    flush_next = False
        for footnote in entry.footnotes:
            marker, note_text = _split_footnote_marker(footnote)
            if not note_text:
                continue
            # Planted where the original called it when the marker can be
            # found; otherwise attached to the last paragraph of this page,
            # which is the page Word will foot the note on either way.
            placed = False
            for paragraph in body_paragraphs:
                if notes.add_at_marker(paragraph, marker, note_text):
                    placed = True
                    break
            if not placed:
                target = (
                    body_paragraphs[-1]
                    if body_paragraphs
                    else document.add_paragraph()
                )
                notes.add(target, note_text)

        if include_images:
            photo = _resolve_image(image_path_for, entry.page_id)
            if photo is not None:
                page_break()
                add_photo(
                    photo,
                    "Photograph of original page "
                    f"{entry.display_number or entry.name}",
                )

    plan = build_render_plan(draft)

    # Every contents entry points at its heading. The numbers on the contents
    # page stay the book's own printed folios, so a live TOC field is the
    # wrong tool here: it would print Word's page count against them.
    #
    # Only a title that is actually set as a heading can be linked to. An
    # anchor for a title that never becomes one leaves a contents entry that
    # looks clickable and does nothing, which is worse than plain text.
    rendered_headings = {
        item.text
        for page in plan
        if page.entry is not None
        for item in page.entry.items
        if item.kind in (CHAPTER, SECTION)
    }
    anchors = {
        entry.target: safe_anchor(entry.target, index)
        for index, entry in enumerate(draft.toc)
        if entry.target in rendered_headings
    }

    furniture = _furniture_plan(draft, plan)
    for index, (page, spec) in enumerate(zip(plan, furniture)):
        section = (
            first_section
            if index == 0
            else document.add_section(WD_SECTION.NEW_PAGE)
        )
        furnish(section, spec)
        if (
            index
            and page.entry is not None
            and page.entry.items
            and page.entry.items[0].kind == CHAPTER
        ):
            # Word inserts the blank verso itself when one is needed, so the
            # chapter falls on a recto however the preceding text reflows.
            start_on_recto(section)
        if page.kind == RENDER_COVER and page.entry is not None:
            photo = (
                _resolve_image(image_path_for, page.entry.page_id)
                if include_images
                else None
            )
            if photo is not None:
                add_photo(photo, None)
            elif (
                not page.entry.items
                and page.entry.cover_side != "back"
            ):
                # Artwork-only covers have no readable wording of their
                # own. Removing the source photograph must not turn the
                # finished book's first page into an unexplained blank.
                render_generated_title()
            else:
                # No usable photograph: fall back to the cover's own text
                # so the page is never silently empty.
                render_page(page.entry)
        elif page.kind == RENDER_GENERATED_TITLE:
            render_generated_title()
        elif page.kind == RENDER_GENERATED_COPYRIGHT:
            render_edition_notice()
        elif page.kind == RENDER_GENERATED_TOC:
            render_generated_toc()
        elif page.kind == RENDER_BLANK and page.entry is not None:
            # A blank leaf of the original: reproduced blank, with only a
            # small note in the middle of the page and no furniture at
            # all — exactly how printed books leave their blanks.
            render_blank_note()
        elif page.entry is not None:
            render_page(page.entry)

    # Whatever raised characters the footnotes did not claim are set as real
    # superscript, so none of them depends on the face carrying an exotic
    # glyph. This is a whole-document pass rather than a per-page one because
    # raised characters turn up in headings and centred lines as well as in
    # body text, and it runs last so a marker that became a footnote
    # reference is already gone. A reference run carries no text, so it is
    # skipped rather than rebuilt.
    for paragraph in document.paragraphs:
        normalise_raised_characters(paragraph)

    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


# --------------------------------------------------------------------------
# PDF


def complete_book_pdf_bytes(
    draft: BookDraft,
    *,
    include_images: bool = False,
    image_path_for: ImagePathResolver | None = None,
) -> bytes:
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import inch
        from reportlab.lib.utils import simpleSplit
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import (
            BaseDocTemplate,
            Flowable,
            Frame,
            HRFlowable,
            Image as PdfImage,
            PageBreak,
            PageTemplate,
            Paragraph,
            Spacer,
        )
    except ImportError as exc:  # pragma: no cover - handled by readiness UI
        raise RuntimeError("PDF export support is not installed.") from exc

    unicode_font = exporters._unicode_font_path()
    if unicode_font is None:
        raise RuntimeError(exporters.missing_unicode_font_message())

    def register(name: str, path: str) -> bool:
        try:
            pdfmetrics.registerFont(TTFont(name, path))
            return True
        except Exception:
            return False

    def covers(font_name: str, characters: set[str]) -> bool:
        try:
            char_map = pdfmetrics.getFont(font_name).face.charToGlyph
        except Exception:
            return False
        return all(ord(char) in char_map for char in characters)

    # A book is set in a serif face — but only one whose character map
    # covers every character this book actually uses. Otherwise the
    # Unicode-safe face steps in for everything, so no Ɔ, ɛ, or ŋ is
    # ever substituted or dropped.
    required = _draft_characters(draft)
    body_font = bold_font = italic_font = ""
    # Each candidate is registered under its own name. reportlab keeps the
    # first font registered under a name for the life of the process — a
    # later registration under the same name changes the file that is
    # embedded but not the widths the text is measured with — so reusing
    # one name across candidates would, the moment a book needed the second
    # candidate, measure its text with the first candidate's metrics.
    for index, candidate in enumerate(_SERIF_FONT_CANDIDATES):
        if not Path(candidate["regular"]).exists():
            continue
        regular_name = f"MDCSBookSerif{index}"
        if not register(regular_name, candidate["regular"]):
            continue
        if not covers(regular_name, required):
            continue
        body_font = regular_name
        bold_font = (
            f"{regular_name}Bold"
            if Path(candidate["bold"]).exists()
            and register(f"{regular_name}Bold", candidate["bold"])
            else body_font
        )
        italic_font = (
            f"{regular_name}Italic"
            if Path(candidate["italic"]).exists()
            and register(f"{regular_name}Italic", candidate["italic"])
            else body_font
        )
        break
    if not body_font:
        if not register("MDCSBookUnicode", str(unicode_font)):
            raise RuntimeError(
                "The Unicode font could not be loaded. PDF export was "
                "stopped to avoid missing or substituted characters."
            )
        body_font = bold_font = italic_font = "MDCSBookUnicode"

    ink = colors.HexColor("#1A1A1A")
    muted = colors.HexColor(MUTED_HEX)

    # 6 × 9 in trade trim. The text block sits inside book margins; the
    # running head lives above it and the folio below.
    page_width, page_height = 6 * inch, 9 * inch
    margin_outer = 0.75 * inch
    frame_bottom = 0.8 * inch
    frame_top_offset = 0.85 * inch
    frame_width = page_width - 2 * margin_outer
    frame_height = page_height - frame_bottom - frame_top_offset

    title_style = ParagraphStyle(
        "BookTitle",
        fontName=bold_font,
        fontSize=24,
        leading=30,
        alignment=TA_CENTER,
        textColor=ink,
        spaceAfter=14,
    )
    author_style = ParagraphStyle(
        "BookAuthor",
        fontName=body_font,
        fontSize=13,
        leading=17,
        alignment=TA_CENTER,
        textColor=ink,
    )
    title_page_primary_style = ParagraphStyle(
        "BookTitlePagePrimary",
        parent=title_style,
        fontSize=19,
        leading=24,
        spaceBefore=6,
        spaceAfter=4,
    )
    title_page_edition_style = ParagraphStyle(
        "BookTitlePageEdition",
        parent=author_style,
        fontName=bold_font,
        fontSize=12.5,
        leading=17,
        spaceBefore=10,
        spaceAfter=2,
    )
    title_page_credit_style = ParagraphStyle(
        "BookTitlePageCredit",
        parent=author_style,
        fontSize=11,
        leading=15,
        spaceBefore=8,
        spaceAfter=1,
    )
    title_page_imprint_style = ParagraphStyle(
        "BookTitlePageImprint",
        parent=author_style,
        fontSize=9.5,
        leading=13,
        spaceBefore=6,
        spaceAfter=0,
    )
    caption_style = ParagraphStyle(
        "BookCaption",
        fontName=body_font,
        fontSize=8,
        leading=11,
        alignment=TA_CENTER,
        textColor=muted,
    )
    notice_style = ParagraphStyle(
        "BookNotice",
        fontName=body_font,
        fontSize=8.5,
        leading=13,
        alignment=TA_CENTER,
        textColor=muted,
    )
    heading1_style = ParagraphStyle(
        "BookHeading1",
        fontName=bold_font,
        fontSize=16,
        leading=21,
        alignment=TA_CENTER,
        textColor=ink,
        spaceBefore=6,
        spaceAfter=14,
    )
    heading2_style = ParagraphStyle(
        "BookHeading2",
        fontName=bold_font,
        fontSize=12,
        leading=16,
        textColor=ink,
        spaceBefore=10,
        spaceAfter=6,
    )
    heading2_centered = ParagraphStyle(
        "BookHeading2Centered",
        parent=heading2_style,
        alignment=TA_CENTER,
    )
    body_style = ParagraphStyle(
        "BookBody",
        fontName=body_font,
        fontSize=10.5,
        leading=14.5,
        alignment=TA_JUSTIFY,
        firstLineIndent=16,
        textColor=ink,
        spaceAfter=0,
        # A single line of a paragraph stranded at the foot or head of a
        # page is the mark of an unset book. The paragraph moves instead.
        allowWidows=0,
        allowOrphans=0,
    )
    body_opening = ParagraphStyle(
        "BookBodyOpening",
        parent=body_style,
        firstLineIndent=0,
    )
    body_centered = ParagraphStyle(
        "BookBodyCentered",
        parent=body_style,
        alignment=TA_CENTER,
        firstLineIndent=0,
    )
    special_style = ParagraphStyle(
        "BookSpecial",
        parent=body_style,
        fontName=italic_font,
        firstLineIndent=0,
        leftIndent=0.3 * inch,
        spaceBefore=4,
        spaceAfter=4,
    )
    footnote_style = ParagraphStyle(
        "BookFootnote",
        parent=body_style,
        fontSize=8.5,
        leading=11.5,
        firstLineIndent=0,
        spaceAfter=3,
    )
    blank_note_style = ParagraphStyle(
        "BookBlankNote",
        fontName=italic_font,
        fontSize=8.5,
        leading=12,
        alignment=TA_CENTER,
        textColor=muted,
    )

    def escaped(text: str) -> str:
        return html.escape(text).replace("\n", "<br/>")

    # ---- page furniture -------------------------------------------------
    # The story tells the page painter what the current page carries; a
    # page that overflows keeps its furniture on the continuation, which
    # is exactly what a reader expects.
    book_head = " ".join(draft.title.split())
    state = {
        "mode": _MODE_DISPLAY,
        "folio": "",
        "folio_note": "",
        "chapter": "",
    }

    class SetFurniture(Flowable):
        def __init__(self, spec: _Furniture):
            Flowable.__init__(self)
            self.spec = spec

        def wrap(self, available_width, available_height):
            return (0, 0)

        def draw(self):
            state["mode"] = self.spec.mode
            state["folio"] = self.spec.folio
            state["folio_note"] = self.spec.folio_note
            state["chapter"] = self.spec.chapter

    class Anchor(Flowable):
        """A named destination, and optionally a bookmark in the outline."""

        def __init__(self, key: str, title: str | None = None, level: int = 0):
            Flowable.__init__(self)
            self.key = key
            self.title = title
            self.level = level

        def wrap(self, available_width, available_height):
            return (0, 0)

        def draw(self):
            self.canv.bookmarkPage(self.key)
            if self.title:
                self.canv.addOutlineEntry(
                    self.title, self.key, level=self.level, closed=False
                )

    def draw_note(canvas, text: str, baseline: float) -> None:
        """The small italic note under a doubtful folio, always whole.

        A note wider than the text block is set a size smaller, and one
        that is still too wide is wrapped, growing upward from the
        baseline. The alternative — centring it and letting the page edge
        take the ends — leaves a reader half a sentence (EL-107).
        """
        available = page_width - 2 * margin_outer
        lines = [text]
        size = 7.0
        for size in (7.0, 6.5, 6.0):
            if pdfmetrics.stringWidth(text, italic_font, size) <= available:
                break
        else:
            lines = simpleSplit(text, italic_font, size, available) or [text]
        canvas.setFont(italic_font, size)
        leading = size + 1.5
        for offset, line in enumerate(reversed(lines)):
            canvas.drawCentredString(
                page_width / 2, baseline + offset * leading, line
            )

    def paint_furniture(canvas, doc) -> None:
        mode = state["mode"]
        if mode in (_MODE_DISPLAY, _MODE_BLANK):
            return
        canvas.saveState()
        canvas.setFillColor(muted)
        folio = state["folio"]
        folio_note = state["folio_note"]
        if mode == _MODE_OPENER:
            # A chapter opening carries only a centred drop folio.
            if folio:
                canvas.setFont(body_font, 9)
                canvas.drawCentredString(page_width / 2, 0.45 * inch, folio)
            if folio_note:
                draw_note(canvas, folio_note, 0.24 * inch)
            canvas.restoreState()
            return
        # Normal pages: the running head sits at the top — the book
        # title on verso (left-hand) pages, the current chapter on recto
        # (right-hand) pages — with the folio at the outer margin on the
        # same line, the layout trade books use.
        recto = canvas.getPageNumber() % 2 == 1
        head = (state["chapter"] or book_head) if recto else book_head
        head = head.upper()
        head_y = page_height - 0.55 * inch
        canvas.setFont(body_font, 8)
        text_object = canvas.beginText()
        text_object.setFont(body_font, 8)
        text_object.setCharSpace(0.8)
        head_width = pdfmetrics.stringWidth(head, body_font, 8)
        head_width += 0.8 * max(0, len(head) - 1)
        text_object.setTextOrigin((page_width - head_width) / 2, head_y)
        text_object.textOut(head)
        canvas.drawText(text_object)
        if folio:
            canvas.setFont(body_font, 9)
            if recto:
                canvas.drawRightString(
                    page_width - margin_outer, head_y, folio
                )
            else:
                canvas.drawString(margin_outer, head_y, folio)
        if folio_note:
            draw_note(canvas, folio_note, 0.32 * inch)
        canvas.restoreState()

    def photo_flowable(path: Path) -> PdfImage | None:
        try:
            from PIL import Image as PILImage

            with PILImage.open(path) as source:
                width, height = source.size
            display_width = frame_width
            display_height = display_width * height / max(1, width)
            if display_height > frame_height - 0.4 * inch:
                display_height = frame_height - 0.4 * inch
                display_width = display_height * width / max(1, height)
            return PdfImage(
                str(path), width=display_width, height=display_height
            )
        except Exception:
            return None

    class TocLine(Flowable):
        """One contents entry: title, a dotted leader, the folio; linked.

        The dots are drawn at a fixed pitch from the folio's edge, so they
        line up down the page the way a typeset contents does, and the
        whole line is a link to its page. A title too long for the line
        wraps, and the leader follows its last line.
        """

        def __init__(self, entry, width: float):
            Flowable.__init__(self)
            self.entry = entry
            self.size = 10.5
            self.leading = 15.0
            self.font = bold_font if entry.level == 1 else body_font
            self.indent = 0.3 * inch if entry.level > 1 else 0.0
            self.number = entry.display_number or "—"
            self.number_width = pdfmetrics.stringWidth(
                self.number, body_font, self.size
            )
            available = width - self.indent - self.number_width - 0.4 * inch
            self.lines = simpleSplit(
                " ".join(entry.title.split()), self.font, self.size, available
            ) or [""]
            # Flowable's own width and height, which platypus reads.
            self.width = width
            self.height = self.leading * len(self.lines) + 3

        def wrap(self, available_width, available_height):
            return (self.width, self.height)

        def draw(self):
            canvas = self.canv
            y = self.height - self.leading + 4
            number_x = self.width - self.number_width
            last = len(self.lines) - 1
            for index, line in enumerate(self.lines):
                canvas.setFillColor(ink)
                canvas.setFont(self.font, self.size)
                canvas.drawString(self.indent, y, line)
                if index == last:
                    line_end = self.indent + pdfmetrics.stringWidth(
                        line, self.font, self.size
                    )
                    canvas.setFont(body_font, self.size)
                    canvas.setFillColor(muted)
                    x = number_x - 0.1 * inch
                    while x > line_end + 0.1 * inch:
                        canvas.drawString(x, y, ".")
                        x -= 3.4
                    canvas.setFillColor(ink)
                    canvas.drawRightString(self.width, y, self.number)
                y -= self.leading
            canvas.linkRect(
                "",
                f"pg-{self.entry.page_id}",
                (0, 0, self.width, self.height),
                relative=1,
                thickness=0,
            )

    outline_ready = False

    def render_page(entry: BookPageEntry) -> list:
        nonlocal outline_ready
        center = entry.is_title_page or entry.is_cover
        flowables: list = [Anchor(f"pg-{entry.page_id}")]
        flush_next = True
        if (
            entry.items
            and entry.items[0].kind == CHAPTER
            and not center
        ):
            # A chapter opening takes a drop of white space before the
            # title, the way printed chapters open partway down the page.
            flowables.append(Spacer(1, 1.1 * inch))
        if not entry.has_reading:
            flowables.append(
                Paragraph(
                    escaped(_unread_placeholder(entry)), footnote_style
                )
            )
        title_roles = _title_page_line_roles(entry.items) if center else []
        if center:
            flowables.append(Spacer(1, 0.65 * inch))
        for item_index, item in enumerate(entry.items):
            if center:
                role = title_roles[item_index]
                style = {
                    "title": title_page_primary_style,
                    "edition": title_page_edition_style,
                    "credit": title_page_credit_style,
                    "imprint": title_page_imprint_style,
                }[role]
                flowables.append(Paragraph(escaped(item.text), style))
                continue
            if item.kind == CHAPTER:
                title = " ".join(item.text.split())
                flowables.append(
                    Anchor(f"ch-{entry.page_id}", title, level=0)
                )
                outline_ready = True
                flowables.append(
                    Paragraph(escaped(item.text), heading1_style)
                )
                flush_next = True
            elif item.kind == SECTION:
                if outline_ready:
                    flowables.append(
                        Anchor(
                            f"sc-{entry.page_id}-{len(flowables)}",
                            " ".join(item.text.split()),
                            level=1,
                        )
                    )
                flowables.append(
                    Paragraph(
                        escaped(item.text),
                        heading2_centered if center else heading2_style,
                    )
                )
                flush_next = True
            elif item.kind == SPECIAL:
                flowables.append(
                    Paragraph(escaped(item.text), special_style)
                )
            else:
                if center:
                    style = body_centered
                elif flush_next:
                    style = body_opening
                else:
                    style = body_style
                flowables.append(Paragraph(escaped(item.text), style))
                flush_next = False
        if entry.footnotes:
            # A short rule, as printed books separate their notes — not a
            # row of dashes, which reads as a typed stand-in for one.
            flowables.append(Spacer(1, 0.12 * inch))
            flowables.append(
                HRFlowable(
                    width=1.3 * inch,
                    thickness=0.5,
                    color=ink,
                    hAlign="LEFT",
                    spaceBefore=0,
                    spaceAfter=5,
                )
            )
            for footnote in entry.footnotes:
                flowables.append(
                    Paragraph(escaped(footnote), footnote_style)
                )
        if include_images:
            photo = _resolve_image(image_path_for, entry.page_id)
            if photo is not None:
                image = photo_flowable(photo)
                if image is not None:
                    flowables.append(PageBreak())
                    flowables.append(image)
                    flowables.append(
                        Paragraph(
                            "Photograph of original page "
                            + html.escape(
                                entry.display_number or entry.name
                            ),
                            caption_style,
                        )
                    )
        return flowables

    story: list = []
    plan = build_render_plan(draft)
    furniture = _furniture_plan(draft, plan)
    for index, (page, spec) in enumerate(zip(plan, furniture)):
        story.append(SetFurniture(spec))
        if page.kind == RENDER_COVER and page.entry is not None:
            photo = (
                _resolve_image(image_path_for, page.entry.page_id)
                if include_images
                else None
            )
            image = photo_flowable(photo) if photo is not None else None
            if image is not None:
                side = page.entry.cover_side or "front"
                story.append(
                    Anchor(f"cover-{side}", f"{side.title()} cover")
                )
                story.append(image)
            elif (
                not page.entry.items
                and page.entry.cover_side != "back"
            ):
                side = page.entry.cover_side or "front"
                story.append(
                    Anchor(f"cover-{side}", f"{side.title()} cover")
                )
                story.append(Spacer(1, 2.3 * inch))
                story.append(Paragraph(escaped(draft.title), title_style))
                if draft.author:
                    story.append(Spacer(1, 0.25 * inch))
                    story.append(
                        Paragraph(escaped(draft.author), author_style)
                    )
            else:
                story.extend(render_page(page.entry))
        elif page.kind == RENDER_GENERATED_TITLE:
            story.append(Anchor("title-page", "Title page"))
            story.append(Spacer(1, 2.3 * inch))
            story.append(Paragraph(escaped(draft.title), title_style))
            if draft.author:
                story.append(Spacer(1, 0.25 * inch))
                story.append(Paragraph(escaped(draft.author), author_style))
        elif page.kind == RENDER_GENERATED_COPYRIGHT:
            # The verso of the title page: a quiet edition notice at the
            # foot, the way printed books carry their copyright page.
            story.append(Spacer(1, 6.2 * inch))
            for line in _edition_notice_lines(draft):
                if not line:
                    story.append(Spacer(1, 0.12 * inch))
                    continue
                story.append(Paragraph(escaped(line), notice_style))
        elif page.kind == RENDER_GENERATED_TOC:
            story.append(Anchor("contents", "Contents"))
            story.append(Spacer(1, 0.5 * inch))
            story.append(Paragraph("Contents", heading1_style))
            story.append(Spacer(1, 0.25 * inch))
            # Each entry links to its page, so the contents navigate.
            for entry in draft.toc:
                story.append(TocLine(entry, frame_width))
        elif page.kind == RENDER_BLANK and page.entry is not None:
            # A blank leaf of the original: reproduced blank, with only a
            # small note in the middle of the page and no furniture at
            # all — exactly how printed books leave their blanks.
            story.append(Spacer(1, 3.4 * inch))
            story.append(Paragraph(_BLANK_NOTE, blank_note_style))
        elif page.entry is not None:
            story.extend(render_page(page.entry))
        if index < len(plan) - 1:
            story.append(PageBreak())

    output = io.BytesIO()
    pdf = BaseDocTemplate(
        output,
        pagesize=(page_width, page_height),
        title=draft.title,
        author=draft.author or "MDCS E-Book Studio",
        subject=f"Digital edition of “{draft.title}”, page for page",
        creator="MDCS · E-Book Studio",
    )
    frame = Frame(
        margin_outer,
        frame_bottom,
        frame_width,
        frame_height,
        leftPadding=0,
        rightPadding=0,
        topPadding=0,
        bottomPadding=0,
        id="book",
    )
    pdf.addPageTemplates(
        [
            PageTemplate(
                id="book", frames=[frame], onPageEnd=paint_furniture
            )
        ]
    )
    pdf.build(story)
    return output.getvalue()


__all__ = [
    "book_filename",
    "complete_book_docx_bytes",
    "complete_book_pdf_bytes",
]
