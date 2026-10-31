"""Downloadable e-books of a complete book, set to look like its photographs.

The Word and PDF exports follow the render plan the engine builds
(:func:`mdcs.complete_book.build_render_plan`), which sequences the e-book
the way books are made: the cover first, then every source sheet in order —
title page, blank leaves, contents, body — and the back cover last.

**The cover is the photograph.** A book's cover is artwork, not text, and
the owner asked for the book as it is in the hard copy (2026-10-01): "If you
can produce the actual colour of the book just as given in the hard copy,
do that", and a black-and-white version besides. So a recognised front or
back cover whose photograph can be fetched is reproduced across the whole
page — in colour as shot (``cover="colour"``) or in greyscale
(``cover="greyscale"``) — scaled to at most :data:`COVER_MAX_EDGE` pixels
and JPEG-compressed, since the stored page photographs run to 20 MB each.
The cover's readable wording is typeset only when no photograph is
available. Every other source photograph remains review evidence and is not
part of the finished edition.

**Each output page is set the way its photograph shows it.** The reader
returns, for every block on a page, where it sits, how it is aligned, and
which fragments are printed in italic or bold. :mod:`mdcs.page_facsimile`
turns those observations into a page plan — the book's one type size and
leading derived from its own paragraphs, every block placed relative to the
page's first block, headings sized from their own width, set-off passages
aligned as printed — and both formats follow that plan line for line. So a
page keeps the space its original has, at the size its original has, with
its emphasis, on one page; and nothing appears on it that the photograph
does not show. The page's own running header is reproduced where it prints
it and its page number where it prints it; no running head is composed from
the book's title and no page is renumbered.

Folios carry the number the original prints, roman in the front matter and
arabic in the body, plainly. A page whose number the reader could not read
prints the number its neighbours give it, with no question mark and no note
— "if you are following a page number, 1, 2, 3, 4, 5, just follow the
order" (owner, 2026-10-01). The doubt is not lost: the review surfaces keep
``folio_label`` ("424?") and the sheet's warnings; the finished pages print
``printed_label``. Covers, title pages, the copyright page and blank leaves
carry no folio at all.

The **PDF** additionally carries bookmarks (an outline of the chapters) and
a clickable table of contents, so it navigates like a real e-book. The
table of contents is either rebuilt in place — clean entries with the
original page numbers — or, when the reviewer prefers, the photographed
contents page is reproduced word for word.

Fonts: the PDF is set in Liberation Serif, which MDCS carries, so every
machine breaks lines identically. It is metrically identical to Times New
Roman — the face most printed books of this kind are set in — and covers
the Ghanaian and phonetic letters. Each candidate face is still *verified,
character by character, against the characters the book actually uses*
before it is committed to. The Word file names Times New Roman, the
metric twin, so its lines fall where the PDF's do.
"""

from __future__ import annotations

import html
import io
import math
import re

#: Moved whenever the finished book would come out differently from the
#: same readings — so a copy prepared in the cloud before the change is
#: stale (``mdcs.cloud.db.content_stamp_from``) and is built again.
FINISHED_BOOK_VERSION = "2026-10-31a"

#: A printed line is condensed in Word when its natural width exceeds this
#: share of the paragraph's width: the last few points are Word's own
#: rounding, and a line that just fits in the measurer wraps in Word.
WORD_LINE_FIT = 0.98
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
from mdcs.layout import emphasised_runs
from mdcs.page_facsimile import (
    Measurer,
    PageLayout,
    PlacedBlock,
    flowed_text,
    index_line_condense,
    index_line_reserve,
    plan_book,
)

INK_RGB = (26, 26, 26)
MUTED_HEX = "#6B6E66"
#: The face the Word file names. Word substitutes per character when one is
#: missing, and Times New Roman covers the Ghanaian and phonetic range
#: (verified against its character map). It is also the metric twin of the
#: Liberation Serif the PDF is set in, so the two editions break their lines
#: in the same places.
_SERIF_FONT_NAME = "Times New Roman"
_SANS_FONT_NAME = "Arial"

#: Serif candidates for the PDF, tried in order. Each is only accepted
#: after its character map is checked against the book's own text.
#:
#: Liberation Serif comes first, and it is carried in the repository, so the
#: same face is used on every machine. It is metrically identical to Times
#: New Roman — every line breaks where Times would break it — and covers the
#: Ghanaian and phonetic letters. The alternative was found the hard way:
#: the server had no Times and fell to DejaVu Serif, which is 28% wider, so
#: pages that fitted on a laptop ran onto a second page in the cloud and
#: every folio after them changed sides.
_SERIF_FONT_CANDIDATES = (
    {
        "regular": str(
            exporters.VENDORED_FONT_DIRECTORY / "LiberationSerif-Regular.ttf"
        ),
        "bold": str(exporters.VENDORED_FONT_DIRECTORY / "LiberationSerif-Bold.ttf"),
        "italic": str(
            exporters.VENDORED_FONT_DIRECTORY / "LiberationSerif-Italic.ttf"
        ),
        "bold_italic": str(
            exporters.VENDORED_FONT_DIRECTORY / "LiberationSerif-BoldItalic.ttf"
        ),
    },
    {
        "regular": "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
        "bold": "/System/Library/Fonts/Supplemental/Times New Roman Bold.ttf",
        "italic": (
            "/System/Library/Fonts/Supplemental/Times New Roman Italic.ttf"
        ),
        "bold_italic": (
            "/System/Library/Fonts/Supplemental/Times New Roman Bold Italic.ttf"
        ),
    },
    {
        "regular": "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        "bold": "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "italic": "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
        "bold_italic": (
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-BoldItalic.ttf"
        ),
    },
    # Last: the DejaVu faces MDCS also carries, for a book whose characters
    # Liberation cannot spell.
    {
        "regular": str(exporters.VENDORED_FONT_DIRECTORY / "DejaVuSerif.ttf"),
        "bold": str(exporters.VENDORED_FONT_DIRECTORY / "DejaVuSerif-Bold.ttf"),
        "italic": str(
            exporters.VENDORED_FONT_DIRECTORY / "DejaVuSerif-Italic.ttf"
        ),
        "bold_italic": "",
    },
)

#: Proofing and hyphenation language for the finished book. Ghanaian English
#: follows British spelling, and the tag also stops Word hyphenating by
#: American rules.
_BOOK_LANGUAGE = "en-GB"

_BLANK_NOTE = "This page is blank in the original book."

#: The contents page in Word, set as the PDF's ``TocLine`` sets it: 10.5pt
#: type on a 15pt line with 3pt between entries, and the gap the PDF leaves
#: under the title. Inherited spacing made Word's contents four pages longer
#: than the PDF's (EL-138).
_TOC_SIZE = 10.5
_TOC_LEADING = 15.0
_TOC_ENTRY_GAP = 3.0
_TOC_GAP_AFTER_TITLE = 18.0


def _word_footer_distance(metrics) -> float:
    """Where Word's footer (the folio) sits above the page's bottom edge.

    Word lets body text run down to whichever is higher: the bottom margin,
    or the top of the footer. The page plan lets a page's last line run up
    to half a line past the book's margin, and Word's line box for that line
    reaches about a sixth of a line further than the PDF's ink — so the
    footer's top sits two thirds of a line below the book's margin, and the
    folio, on its single-spaced line, lands where the PDF prints it to
    within a point or two. Measured on Part I in Word itself: 845 pages
    against the PDF's 767 before, no page run on after (EL-138).
    """
    folio_line = 1.15 * 0.95 * metrics.body_size
    return max(
        0.25 * metrics.bottom,
        metrics.bottom - (2.0 / 3.0) * metrics.leading - folio_line,
    )

#: Page furniture modes, deciding what the header and footer carry.
_MODE_DISPLAY = "display"  # covers, title pages, edition notice: nothing
_MODE_BLANK = "blank"  # blank leaves: nothing (a folio here reads amateur)
_MODE_NORMAL = "normal"  # the page's own running header and folio, if any

ImagePathResolver = Callable[[str], Path | None]

#: How the cover photograph is reproduced in the finished files.
COVER_COLOUR = "colour"
COVER_GREYSCALE = "greyscale"
COVER_OPTIONS = (COVER_COLOUR, COVER_GREYSCALE)

#: The longest edge a cover photograph is scaled to before it is embedded,
#: and the JPEG quality it is saved at. The stored page photographs are
#: 12–21 MB PNGs; one of those on the first page would make the download
#: heavier than the whole rest of the book, for no gain a reader can see.
#: 2000 px is the same cap the readers work from (EL-046).
COVER_MAX_EDGE = 2000
COVER_JPEG_QUALITY = 85


def _check_cover_option(cover: str) -> str:
    if cover not in COVER_OPTIONS:
        raise ValueError(
            f"cover must be one of {', '.join(COVER_OPTIONS)}; got {cover!r}."
        )
    return cover


def _cover_image(path: Path, cover: str) -> io.BytesIO | None:
    """The cover photograph as a JPEG ready to embed, or None.

    The photograph is turned the way its camera recorded it, scaled down to
    ``COVER_MAX_EDGE`` on its long side (never up), and saved as a JPEG —
    in colour, or in a single grey channel for the black-and-white edition,
    so the PDF's image object is genuinely greyscale (``DeviceGray``) rather
    than three equal colour channels. A photograph that cannot be opened is
    reported as None and the caller typesets the cover instead; an
    unembeddable file must not sink the book (the same rule the page
    photographs follow).
    """
    try:
        from PIL import Image, ImageOps

        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source)
            image.thumbnail((COVER_MAX_EDGE, COVER_MAX_EDGE))
            image = image.convert("L" if cover == COVER_GREYSCALE else "RGB")
            output = io.BytesIO()
            image.save(
                output,
                format="JPEG",
                quality=COVER_JPEG_QUALITY,
                optimize=True,
            )
    except Exception:
        return None
    output.seek(0)
    return output


#: The characters a download name cannot carry. Windows refuses these nine
#: in any file name; macOS and Linux allow all but "/" but a browser saving
#: a download applies the strictest set so the same book downloads under
#: the same name everywhere. Control characters go with them. Everything
#: else — spaces, "&", the printed apostrophe, an em dash, a comma, a
#: bracket — is kept, because the point of the name is that it reads like
#: the book's own title page (EL-145).
_UNSAFE_IN_FILENAME = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')

#: Where a very long name is cut. Windows paths are limited to 260
#: characters all told, and a name has to leave room for the folder it is
#: saved in, "-draft" and the extension.
FILENAME_MAX = 120


def book_filename(title: str, extension: str) -> str:
    """The download's name: the book's own name, made safe for a file.

    Until 2026-10-08 this was a lower-case hyphenated slug cut at sixty
    characters, which turned "Gyandoh & Griffiths’ Sourcebook of the
    Constitutional Law of Ghana — Second Edition — Volume Two, Part II"
    into ``gyandoh-griffiths-sourcebook-of-the-constitutional-law-of-gh``
    and made Part I and Part II the same file. The owner asked for the
    actual names of the books so that nobody has to rename the files and
    make mistakes (EL-145). So: capitals, spaces and punctuation stay;
    only the characters no file system or browser will take are dropped;
    runs of space are collapsed; and a name longer than ``FILENAME_MAX``
    is cut at a word so it does not end mid-word.
    """
    name = _UNSAFE_IN_FILENAME.sub("", title or "")
    name = " ".join(name.split()).strip(" .")
    if len(name) > FILENAME_MAX:
        cut = name[:FILENAME_MAX]
        at_word = cut.rfind(" ")
        name = (cut[:at_word] if at_word > FILENAME_MAX // 2 else cut).rstrip(" .,;:—-")
    return f"{name or 'Complete Book'}.{extension}"


def _unread_placeholder(entry: BookPageEntry) -> str:
    # Worded for both places a book is read — the studio and the cloud
    # pipeline — so neither sends its reader to the other's controls.
    return (
        "[This page has no reading yet. Its photograph is "
        f"{entry.name}; read it and export the book again.]"
    )


def _edition_notice_lines(draft: BookDraft) -> list[str]:
    """The verso-of-title edition notice, the way printed books carry it."""
    lines = [draft.display_title]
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
        # A number is the whole number: "13 (1938) 4 W.A.C.A." is note 13,
        # not note 1 reading "3 (1938)…", which is what 62 of Part I's 112
        # Word footnotes said until 2026-10-07 (EL-138).
        if character in _FOOTNOTE_MARKS or (
            character.isdigit()
            and (not marker or (marker.isascii() and marker.isdigit()))
        ):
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


def _raised_as_superscript(escaped: str) -> str:
    """Set raised characters in paragraph markup as real superscript.

    A reading carries footnote calls and ordinals as raised glyphs — ⁰, ⁴,
    ⁿ — and very few book faces carry the whole range: Liberation Serif has
    ¹²³ and ⁴-⁹ but not ⁰. Left as glyphs they would either be missing from
    the page or, worse, push the whole book onto a face that has them. On
    the real 747-page sourcebook that is exactly what happened: twenty
    superscript zeros chose DejaVu Serif for every page, 28% wider, and the
    type shrank to fit (EL-112 by another door). A typesetter sets the plain
    character raised instead, which reads identically and can never be
    missing. ``escaped`` is already HTML-escaped paragraph markup.
    """
    from mdcs.docx_apparatus import _RAISED

    pieces: list[str] = []
    raised: list[str] = []

    def flush() -> None:
        if raised:
            pieces.append(f"<super>{''.join(raised)}</super>")
            raised.clear()

    for character in escaped:
        plain = _RAISED.get(character)
        if plain is None:
            flush()
            pieces.append(character)
        else:
            raised.append(html.escape(plain))
    flush()
    return "".join(pieces)


def _plain_for_measuring(text: str) -> str:
    """The text a raised-character run is measured as.

    Superscript is set smaller than the plain character, so measuring the
    plain one errs on the wide side — a line is never planned tighter than
    it will print.
    """
    from mdcs.docx_apparatus import _RAISED

    return "".join(_RAISED.get(character, character) for character in text)


def _registered_name(prefix: str, path: str) -> str:
    """The name a font file is registered with reportlab under.

    reportlab keeps the first font registered under a name for the life of
    the process, so the name has to identify the *file*, never the
    candidate's position in the list. Naming by position let a test that
    narrowed the candidates to DejaVu register it as candidate 0 — and
    every Liberation book drawn afterwards in that process was measured and
    set in DejaVu under Liberation's name, the 28%-wider face EL-112 is
    about, with no error anywhere. The stem is unique across the faces MDCS
    carries and the system paths it looks in.
    """
    return f"{prefix}-{Path(path).stem}"


def _draft_characters(draft: BookDraft) -> set[str]:
    """Every character the finished book must be able to print."""
    pieces: list[str] = [
        draft.title, draft.display_title, draft.author, _BLANK_NOTE
    ]
    for entry in draft.entries:
        pieces.append(entry.name)
        pieces.append(entry.display_number)
        pieces.append(entry.printed_label)
        pieces.extend(item.text for item in entry.items)
        pieces.extend(entry.footnotes)
        if entry.running_header is not None:
            pieces.append(entry.running_header.text)
    for toc_entry in draft.toc:
        pieces.append(toc_entry.title)
        pieces.append(toc_entry.display_number)
    characters = set("".join(pieces))
    characters.update("0123456789ivxlcdm—–-[]().,;:’“”?")
    return {char for char in characters if ord(char) >= 0x20}


def _photographed_layout(entry: BookPageEntry) -> bool:
    """Whether the page carries the boxes a facsimile is set from."""
    return any(item.box is not None for item in entry.items)


def _planned_layout(entry: BookPageEntry, layout: PageLayout) -> bool:
    """Whether the page is set from the planner's layout.

    A photographed page always is. A page read with no boxes at all used
    to be set by convention, which has no notion of a page's length: the
    one such sheet of the owner's sourcebook (page 1603) ran onto a
    second page while every other sheet kept to one (2026-10-22). The
    planner squeezes such a page like any other, so its layout is used
    whenever it fits; title pages and covers keep their centred setting.
    """
    if _photographed_layout(entry):
        return True
    if entry.is_title_page or entry.is_cover:
        return False
    return bool(layout.fits and layout.blocks)


def _fallback_measurer() -> Measurer:
    """Width by average character width, for a machine with no reportlab.

    Times-metric faces average about half an em per character in running
    text, a little more in bold. The Word export only uses this to space
    blocks, so a small error moves a paragraph a point or two, not a word.
    """

    def measure(text: str, size: float, bold: bool, italic: bool) -> float:
        factor = 0.53 if bold else 0.5
        return len(text) * size * factor

    return measure


def _reportlab_measurer(required: set[str]) -> tuple[Measurer, str]:
    """A measurer in the face the PDF is set in, and that face's name.

    Both editions plan their pages with the same metrics so their lines
    fall in the same places. When reportlab is not installed the Word
    export still builds, spaced by the average-width fallback.
    """
    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
    except ImportError:
        return _fallback_measurer(), ""
    from mdcs.docx_apparatus import _RAISED

    # The same rule as the face the PDF draws in: a raised footnote mark
    # ("⁰") is set by other means and must not decide the face. One such
    # character in a 1,104-page book sent the planner to DejaVu Serif,
    # 28% wider than the Liberation Serif the pages were drawn in, so
    # every line count was planned in one face and set in another
    # (EL-174, 2026-10-22).
    required = {character for character in required if character not in _RAISED}
    for candidate in _SERIF_FONT_CANDIDATES:
        if not Path(candidate["regular"]).exists():
            continue
        name = _registered_name("MDCSMeasure", candidate["regular"])
        try:
            if name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(name, candidate["regular"]))
            char_map = pdfmetrics.getFont(name).face.charToGlyph
        except Exception:
            continue
        if not all(ord(char) in char_map for char in required):
            continue
        faces = {(False, False): name}
        for key, face in (
            ((True, False), "bold"),
            ((False, True), "italic"),
            ((True, True), "bold_italic"),
        ):
            path = candidate.get(face) or ""
            face_name = f"{name}{face}"
            if path and Path(path).exists():
                try:
                    if face_name not in pdfmetrics.getRegisteredFontNames():
                        pdfmetrics.registerFont(TTFont(face_name, path))
                    faces[key] = face_name
                    continue
                except Exception:
                    pass
            faces[key] = faces.get((key[0], False), name) if key[1] else name

        def measure(text: str, size: float, bold: bool, italic: bool) -> float:
            return pdfmetrics.stringWidth(text, faces[(bold, italic)], size)

        return measure, name
    return _fallback_measurer(), ""


# --------------------------------------------------------------------------
def flowing_gap(gap: float, block_height: float, frame: float) -> float:
    """The space a running-on page may leave before a block.

    A page the planner could not keep to one page is set as a story that
    runs on, with the plan's gaps as spacers. A gap is measured from the
    photograph, and on such a page a block's planned top can lie beyond
    the frame — E-Book 4's page 121 asked for a 1,083 pt spacer in a 535 pt
    frame, which platypus can never place, and the whole book failed
    (EL-171). The gap is bounded so that it and the block fit the frame
    together; a block taller than the frame on its own is split by its
    paragraph, and gets no gap at all.
    """
    return max(0.0, min(gap, frame - block_height))


# Page furniture: what the header and footer of every output page carry


@dataclass
class _Furniture:
    """How one output page is furnished and aligned."""

    mode: str = _MODE_NORMAL
    #: The plain folio the page prints (``BookPageEntry.printed_label``).
    #: There is deliberately no note here: the deliverable prints numbers,
    #: and the review carries the doubt.
    folio: str = ""
    folio_position: str = "bottom_center"
    #: The running header the page itself prints, placed; None when the
    #: page prints none. Nothing is ever composed from the book's title.
    header: PlacedBlock | None = None
    vertical: str = "top"  # "top" | "center" | "bottom"


def _furniture_plan(
    draft: BookDraft,
    plan: list[RenderPage],
    layouts: dict[str, PageLayout] | None = None,
) -> list[_Furniture]:
    """Furnish each page with exactly what its photograph shows.

    The folio is the number the original book prints on that page, where
    the original prints it — or, where none could be read, the number its
    neighbours give it, printed just as plainly. A running header appears
    only when the sheet itself carries one, and reads what that one reads.
    Covers, title pages, the edition notice, and blank leaves stay
    completely bare.
    """
    layouts = layouts or {}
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
            furniture.append(_Furniture(_MODE_NORMAL))
            continue
        if page.kind == RENDER_BLANK:
            furniture.append(_Furniture(_MODE_BLANK, vertical="center"))
            continue
        if entry.is_title_page:
            furniture.append(_Furniture(_MODE_DISPLAY, vertical="center"))
            continue
        if entry.is_copyright_page:
            furniture.append(_Furniture(_MODE_DISPLAY))
            continue
        layout = layouts.get(entry.page_id)
        furniture.append(
            _Furniture(
                _MODE_NORMAL,
                folio=entry.printed_label,
                folio_position=(
                    layout.folio_position if layout is not None else "bottom_center"
                ),
                header=layout.running_header if layout is not None else None,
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
    cover: str = COVER_COLOUR,
) -> bytes:
    """The Word edition.

    ``image_path_for`` resolves a page's photograph. With
    ``include_images`` false (the finished edition) it is consulted for the
    covers alone, which are reproduced as photographs across the whole page
    when one resolves; ``cover`` chooses colour or greyscale for them. With
    ``include_images`` true every page's photograph follows its text, the
    programmatic proof mode.
    """
    _check_cover_option(cover)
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
        from docx.shared import Emu, Inches, Pt, RGBColor
    except ImportError as exc:  # pragma: no cover - handled by readiness UI
        raise RuntimeError("Word export support is not installed.") from exc

    from mdcs.docx_apparatus import (
        Footnotes,
        add_internal_link,
        bookmark,
        enable_hyphenation,
        enable_ligatures,
        normalise_raised_characters,
        restart_footnotes_each_page,
        safe_anchor,
        set_character_width,
        set_kerning,
        set_language,
        set_leading,
    )

    ink = RGBColor(*INK_RGB)
    muted = RGBColor(107, 110, 102)
    serif_name = _SERIF_FONT_NAME

    # Raised characters are set as real superscript further down, so they are
    # not among the characters the face has to carry.
    from mdcs.docx_apparatus import _RAISED

    required = {
        character
        for character in _draft_characters(draft)
        if character not in _RAISED
    }
    measurer, _ = _reportlab_measurer(required)
    metrics, layouts = plan_book(draft, measurer)

    document = Document()
    # The file's own properties — what Word's File > Info and a library
    # catalogue show — carry the book's name as its title page gives it:
    # the title in title case, the editors as the creator, and the full
    # name with edition, volume and part as the subject (EL-145).
    document.core_properties.title = draft.display_title
    if draft.author:
        document.core_properties.author = draft.author
    if draft.full_name and draft.full_name != draft.display_title:
        document.core_properties.subject = draft.full_name

    # The page keeps the photograph's proportions and the book's own text
    # block; the header and footer strips sit where the original's running
    # header and folio sit.
    first_section = document.sections[0]
    first_section.page_width = Emu(int(metrics.page_width * 12700))
    first_section.page_height = Emu(int(metrics.page_height * 12700))
    first_section.header_distance = Inches(0.35)
    first_section.footer_distance = Pt(_word_footer_distance(metrics))
    text_width = Pt(metrics.measure)

    def set_margins(section, *, bleed: bool, flowing: bool = False) -> None:
        """The book's margins — or none, for a page that is one photograph.

        Set on every section rather than once, because a new section clones
        the one before it: a zero-margin cover would otherwise hand its
        margins to the title page behind it.

        ``flowing`` is for the generated contents, which runs over as many
        pages as it needs: the PDF's frame stops at the book's own margin,
        so Word's must too, or Word fits an entry more on every page.
        """
        if bleed:
            section.top_margin = section.bottom_margin = Pt(0)
            section.left_margin = section.right_margin = Pt(0)
            return
        section.top_margin = Pt(metrics.body_top)
        # One line lower than the PDF's margin. The page plan accepts a page
        # whose last line runs up to half a line past the margin, and the
        # PDF draws it there; Word treats the margin as a wall and carried
        # that one line onto a page of its own — 71 extra pages in Part I
        # (EL-138). The folio's footer, not this margin, now bounds the text.
        section.bottom_margin = Pt(
            metrics.bottom
            if flowing
            else max(0.0, metrics.bottom - metrics.leading)
        )
        section.footer_distance = Pt(_word_footer_distance(metrics))
        section.left_margin = Pt(metrics.left)
        section.right_margin = Pt(metrics.page_width - metrics.right)

    normal = document.styles["Normal"]
    normal.font.name = serif_name
    normal.font.size = Pt(metrics.body_size)
    normal.font.color.rgb = ink
    # The default template gives every paragraph 10pt after and 1.15 line
    # spacing. Every paragraph written without a style of its own — the
    # contents entries, centred lines, the blank-page note — inherited it,
    # and the contents alone ran four pages longer than the PDF's (EL-138).
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.line_spacing = 1.0

    body_style = document.styles.add_style(
        "MDCS Book Body", WD_STYLE_TYPE.PARAGRAPH
    )
    body_style.base_style = document.styles["Normal"]
    body_style.font.name = serif_name
    body_style.font.size = Pt(metrics.body_size)
    body_style.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    body_style.paragraph_format.first_line_indent = Pt(0)
    body_style.paragraph_format.space_after = Pt(0)
    # A page is one page: no line may move to keep a widow company.
    body_style.paragraph_format.widow_control = False

    # Justified text without hyphenation opens rivers of white space between
    # words, which is the clearest sign a book was generated rather than
    # typeset. Kerning is what the typeface was drawn to be read with.
    enable_hyphenation(document)
    set_kerning(normal)
    set_kerning(body_style)
    enable_ligatures(normal)
    enable_ligatures(body_style)
    set_leading(body_style, points=metrics.leading)
    # Untagged, a book of Ghanaian material is proofed against Word's default
    # and underlined as misspelled almost throughout.
    set_language(document, _BOOK_LANGUAGE)
    # No "update fields on open": the book carries no field (its contents
    # is typed out against the printed folios), and the flag made Word ask
    # "This document contains fields that may refer to other files" every
    # time the file was opened — a question the book's author should never
    # be put (EL-138).

    # Real Word footnotes, kept in a part of their own, so they renumber and
    # follow their reference instead of sitting as small text at a page foot.
    notes = Footnotes(document)
    # The notes are set as the page plan sets them (``page_facsimile``:
    # 0.85 of the body's size and leading), on an exact line. Left to the
    # template they inherited 1.15 spacing and a full page of notes ran on
    # to the next (EL-138).
    for style in document.styles:
        if style.style_id == "FootnoteText":
            style.font.name = serif_name
            style.font.size = Pt(round(metrics.body_size * 0.85, 2))
            style.paragraph_format.space_before = Pt(0)
            style.paragraph_format.space_after = Pt(0)
            style.paragraph_format.line_spacing = Pt(round(metrics.leading * 0.85, 2))

    alignments = {
        "left": WD_ALIGN_PARAGRAPH.LEFT,
        "center": WD_ALIGN_PARAGRAPH.CENTER,
        "right": WD_ALIGN_PARAGRAPH.RIGHT,
        "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
    }

    def set_vertical(section, value: str) -> None:
        sect_pr = section._sectPr
        for element in sect_pr.findall(qn("w:vAlign")):
            sect_pr.remove(element)
        if value != "top":
            v_align = OxmlElement("w:vAlign")
            v_align.set(qn("w:val"), value)
            sect_pr.append(v_align)

    def styled_run(
        paragraph,
        text: str,
        *,
        size: float,
        bold: bool = False,
        italic: bool = False,
        color=None,
        width_percent: int = 100,
    ):
        run = paragraph.add_run(text)
        run.font.name = serif_name
        run.font.size = Pt(size)
        run.font.bold = bool(bold)
        run.font.italic = bool(italic)
        run.font.color.rgb = color if color is not None else ink
        if width_percent != 100:
            set_character_width(run, width_percent)
        return run

    def write_strip(
        container,
        *,
        left: PlacedBlock | str | None = None,
        center: PlacedBlock | str | None = None,
        right: PlacedBlock | str | None = None,
        hang: float = 0.0,
    ) -> None:
        """One header or footer line with a left, centre and right slot.

        ``hang`` (points) pulls the line's start that far into the left
        margin, where a folio that shares the running head's line is
        printed; the head itself then starts at the column (EL-190).
        """
        paragraph = container.paragraphs[0]
        paragraph.text = ""
        for run in list(paragraph.runs):
            run._element.getparent().remove(run._element)
        for extra in container.paragraphs[1:]:
            extra._element.getparent().remove(extra._element)
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
        stops = paragraph.paragraph_format.tab_stops
        if hang > 0:
            paragraph.paragraph_format.left_indent = Pt(-hang)
            stops.add_tab_stop(Pt(hang), WD_TAB_ALIGNMENT.LEFT)
        stops.add_tab_stop(Pt(metrics.measure / 2 + hang), WD_TAB_ALIGNMENT.CENTER)
        stops.add_tab_stop(Pt(metrics.measure + hang), WD_TAB_ALIGNMENT.RIGHT)

        def slot(content) -> None:
            if content is None:
                return
            if isinstance(content, list):
                for index, part in enumerate(content):
                    if index:
                        if hang > 0:
                            paragraph.add_run("\t")
                        else:
                            styled_run(paragraph, "    ", size=metrics.body_size * 0.95)
                    slot(part)
                return
            if isinstance(content, str):
                styled_run(paragraph, content, size=metrics.body_size * 0.95)
                return
            for run in content.runs:
                styled_run(
                    paragraph,
                    " ".join(run.text.split()),
                    size=content.size,
                    bold=run.bold or content.bold,
                    italic=run.italic or content.italic,
                )

        slot(left)
        paragraph.add_run("\t")
        slot(center)
        paragraph.add_run("\t")
        slot(right)

    def furnish(section, spec: _Furniture) -> None:
        set_vertical(section, spec.vertical)
        # The running header stands where the photograph shows it, as in
        # the PDF — but never so low that its line reaches the text block,
        # which would make Word push the page's first line down.
        # A folio alone in the top strip sits on the PDF's baseline for it,
        # a line and a half above the text.
        header_top = (
            metrics.body_top - 1.5 * metrics.leading - 0.9 * metrics.body_size
        )
        if spec.mode == _MODE_NORMAL and spec.header is not None:
            header_top = min(
                spec.header.top,
                metrics.body_top - 1.2 * spec.header.size,
            )
        section.header_distance = Pt(max(0.0, header_top))
        head: dict[str, object] = {"left": None, "center": None, "right": None}
        foot: dict[str, object] = {"left": None, "center": None, "right": None}
        if spec.mode == _MODE_NORMAL:
            if spec.header is not None:
                head[spec.header.align if spec.header.align in head else "center"] = (
                    spec.header
                )
            if spec.folio:
                strip, _, side = spec.folio_position.partition("_")
                target = head if strip == "top" else foot
                side = side if side in target else "center"
                if target[side] is None:
                    target[side] = spec.folio
                elif side == "left":
                    # The folio shares its corner with the running header
                    # and the printed page sets them on one line, folio
                    # first at the margin (EL-190).
                    target[side] = [spec.folio, target[side]]
                else:
                    target[side] = [target[side], spec.folio]
        hang = 0.0
        if (
            spec.mode == _MODE_NORMAL
            and spec.header is not None
            and isinstance(head["left"], list)
        ):
            hang = float(getattr(spec.header, "folio_hang", 0.0) or 0.0)
        for strip in (section.header, section.even_page_header):
            # A freshly added section clones the previous one's strips;
            # relink and unlink so this page gets strips of its own
            # instead of overwriting the shared ones.
            strip.is_linked_to_previous = True
            strip.is_linked_to_previous = False
            write_strip(
                strip,
                left=head["left"],
                center=head["center"],
                right=head["right"],
                hang=hang,
            )
        for strip in (section.footer, section.even_page_footer):
            strip.is_linked_to_previous = True
            strip.is_linked_to_previous = False
            write_strip(
                strip,
                left=foot["left"],
                center=foot["center"],
                right=foot["right"],
            )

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

    def add_cover_photo(photo: io.BytesIO) -> None:
        """The cover photograph across the whole page, nothing else on it.

        The section has no margins, so the picture is fitted to the page
        itself — less one line, because Word ends a section with a
        paragraph of its own and a picture the full page height would push
        that paragraph, and the title page with it, one page later.
        """
        from PIL import Image

        with Image.open(photo) as opened:
            width, height = opened.size
        photo.seek(0)
        fit_width = metrics.page_width
        fit_height = metrics.page_height - metrics.leading - 2
        scale = min(fit_width / max(1, width), fit_height / max(1, height))
        document.add_picture(
            photo,
            width=Pt(width * scale),
            height=Pt(height * scale),
        )
        picture_paragraph = document.paragraphs[-1]
        picture_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        picture_paragraph.paragraph_format.space_before = Pt(0)
        picture_paragraph.paragraph_format.space_after = Pt(0)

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
        styled_run(
            paragraph, text, size=size, bold=bold, italic=italic, color=color
        )
        return paragraph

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

    def render_generated_title() -> None:
        centered_line(draft.display_title, size=28, bold=True, space_before=18)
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
        # "Contents", or the chronological index of cases it stands in for
        # when the photographs missed that index (EL-135).
        styled_heading(draft.toc_title, 1, center=True)
        document.add_paragraph().paragraph_format.space_after = Pt(
            _TOC_GAP_AFTER_TITLE
        )
        for entry in draft.toc:
            paragraph = document.add_paragraph()
            # Set as the PDF sets a contents line (``TocLine``): 10.5pt type
            # on 15pt, and 3pt between entries, so both editions give the
            # contents the same number of pages (EL-138). An entry is never
            # split over two pages: the PDF's line cannot be, and a title
            # broken across a page turn is hard to read.
            fmt = paragraph.paragraph_format
            fmt.keep_together = True
            fmt.space_before = Pt(0)
            fmt.space_after = Pt(_TOC_ENTRY_GAP)
            fmt.line_spacing = Pt(_TOC_LEADING)
            fmt.tab_stops.add_tab_stop(
                text_width, WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS
            )
            if entry.level > 1:
                paragraph.paragraph_format.left_indent = Inches(0.3)
            # The title wraps short of the number's column, as the PDF's
            # does (its width less the number and 0.4in); the tab stop past
            # the right indent still carries the leader and the number.
            # Wrapping across the full measure gave long case names fewer
            # lines than the PDF's, and the contents a page fewer.
            number = entry.display_number or "—"
            fmt.right_indent = Pt(
                measurer(number, _TOC_SIZE, False, False) + 0.4 * 72
            )
            anchor = anchors.get(entry.target)
            if anchor:
                title_part = add_internal_link(paragraph, entry.title, anchor)
            else:
                title_part = paragraph.add_run(entry.title)
            title_part.font.name = serif_name
            title_part.font.size = Pt(_TOC_SIZE)
            if entry.level == 1:
                title_part.font.bold = True
            paragraph.add_run("\t").font.size = Pt(_TOC_SIZE)
            number_part = paragraph.add_run(number)
            number_part.font.name = serif_name
            number_part.font.size = Pt(_TOC_SIZE)
            number_part.font.color.rgb = muted

    def render_blank_note() -> None:
        note = document.add_paragraph()
        note.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = note.add_run(_BLANK_NOTE)
        run.font.italic = True
        run.font.size = Pt(8.5)
        run.font.color.rgb = muted

    def add_block(block: PlacedBlock, *, space_before: float):
        """One placed block as a Word paragraph, set as the plan says."""
        item = block.item
        heading_level = (
            1 if item.kind == CHAPTER else 2 if item.kind == SECTION else 0
        )
        if heading_level:
            paragraph = document.add_paragraph(style=f"Heading {heading_level}")
            anchor = anchors.get(item.text)
            if anchor:
                bookmark(paragraph, anchor)
        else:
            paragraph = document.add_paragraph(style=body_style)
        fmt = paragraph.paragraph_format
        fmt.alignment = alignments.get(block.align, WD_ALIGN_PARAGRAPH.LEFT)
        fmt.left_indent = Pt(block.x)
        fmt.right_indent = Pt(max(0.0, metrics.measure - block.x - block.width))
        fmt.first_line_indent = Pt(block.first_indent)
        fmt.space_before = Pt(max(0.0, space_before))
        fmt.space_after = Pt(0)
        fmt.line_spacing = Pt(block.leading)
        fmt.keep_with_next = False
        fmt.keep_together = False
        fmt.widow_control = False
        if block.printed:
            # Word cannot place a line at a baseline, but it can keep the
            # printed line endings: each line's runs, then a line break,
            # so the paragraph reads line for line as the photograph does.
            # A printed line that would not fit Word's paragraph width is
            # condensed to it first (character width scaling, as the PDF
            # condenses with its horizontal scale): otherwise Word wraps
            # the last word onto a line of its own before the break, and
            # a justified paragraph then spreads the orphan across the
            # measure ("three … of", EL-177).
            for position, line in enumerate(block.printed):
                available = block.width - (block.first_indent if position == 0 else 0.0)
                natural = sum(
                    measurer(
                        run.text,
                        block.size,
                        bool(run.bold or block.bold),
                        bool(run.italic or block.italic),
                    )
                    for run in line.runs
                )
                width_percent = 100
                if available > 0 and natural > WORD_LINE_FIT * available:
                    width_percent = max(
                        75, int(math.floor(100.0 * WORD_LINE_FIT * available / natural))
                    )
                for run in line.runs:
                    styled_run(
                        paragraph,
                        run.text,
                        size=block.size,
                        bold=run.bold or block.bold,
                        italic=run.italic or block.italic,
                        width_percent=width_percent,
                    )
                if position < len(block.printed) - 1:
                    paragraph.add_run().add_break()
            return paragraph
        for run in block.runs:
            styled_run(
                paragraph,
                run.text,
                size=block.size,
                bold=run.bold or block.bold,
                italic=run.italic or block.italic,
            )
        return paragraph

    def add_index_block(block: PlacedBlock, *, space_before: float) -> list:
        """An index block as Word paragraphs, one per printed line.

        Each is indented by its level and carries one right-aligned tab
        stop with a dot leader at the text block's right edge; a line with
        numbers is written "entry<TAB>numbers". So Word draws the leader
        and keeps the numbers flush right however the owner edits the
        entry — which is how a typesetter builds an index in Word, and why
        the reader's own dots are not copied into the text (EL-137). The
        right indent keeps a wrapped entry clear of the numbers' column
        and hangs it under its own indent; the tab stop beyond the right
        indent still takes the numbers, as in Word's own contents styles.
        A letter head is a centred paragraph over the column (EL-183).
        """
        paragraphs = []
        for number, line in enumerate(block.index or []):
            paragraph = document.add_paragraph(style=body_style)
            fmt = paragraph.paragraph_format
            fmt.alignment = (
                WD_ALIGN_PARAGRAPH.CENTER if line.centred else WD_ALIGN_PARAGRAPH.LEFT
            )
            fmt.left_indent = Pt(line.level * block.index_step)
            fmt.right_indent = Pt(
                index_line_reserve(line.pages, block.size, measurer)
            )
            fmt.first_line_indent = Pt(0)
            fmt.space_before = Pt(max(0.0, space_before) if number == 0 else 0.0)
            fmt.space_after = Pt(0)
            fmt.line_spacing = Pt(block.leading)
            fmt.keep_with_next = line.heading
            fmt.keep_together = False
            fmt.widow_control = False
            fmt.tab_stops.add_tab_stop(
                Pt(metrics.measure), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS
            )
            # An entry the face sets wider than its column is condensed to
            # its one printed line, as the PDF sets it (index_line_condense):
            # Word's character scale, so the owner can still edit the words.
            condense = index_line_condense(line, block.size, metrics.measure, measurer)
            for run in line.runs:
                written = styled_run(
                    paragraph,
                    run.text,
                    size=block.size,
                    bold=run.bold or line.bold,
                    italic=run.italic,
                )
                if condense is not None and condense < 1.0:
                    scale = OxmlElement("w:w")
                    scale.set(qn("w:val"), str(int(round(condense * 100))))
                    written._element.get_or_add_rPr().append(scale)
            if line.pages:
                styled_run(paragraph, "\t" + line.pages, size=block.size)
            paragraphs.append(paragraph)
        return paragraphs

    def render_facsimile(entry: BookPageEntry, layout: PageLayout) -> list:
        body_paragraphs: list = []
        cursor = metrics.body_top
        for block in layout.blocks:
            if block.index:
                body_paragraphs.extend(
                    add_index_block(block, space_before=block.top - cursor)
                )
                cursor = block.bottom
                continue
            paragraph = add_block(block, space_before=block.top - cursor)
            cursor = block.bottom
            if block.item.kind not in (CHAPTER, SECTION):
                body_paragraphs.append(paragraph)
        return body_paragraphs

    def render_conventional(entry: BookPageEntry) -> list:
        """A page read before boxes existed: set by convention, in order."""
        center = entry.is_title_page or entry.is_cover
        flush_next = True
        body_paragraphs: list = []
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
                styled_run(paragraph, flowed_text(item), size=metrics.body_size)
            else:
                for line in item.text.splitlines() or [""]:
                    paragraph = document.add_paragraph(line, style=body_style)
                    if flush_next or not item.first_line_indent:
                        paragraph.paragraph_format.first_line_indent = Pt(0)
                    else:
                        paragraph.paragraph_format.first_line_indent = Pt(
                            1.5 * metrics.body_size
                        )
                    if not item.first_line_indent and not flush_next:
                        paragraph.paragraph_format.space_before = Pt(
                            0.5 * metrics.leading
                        )
                    body_paragraphs.append(paragraph)
                    flush_next = False
        return body_paragraphs

    def render_page(entry: BookPageEntry) -> None:
        body_paragraphs: list = []
        if not entry.has_reading:
            placeholder = document.add_paragraph()
            run = placeholder.add_run(_unread_placeholder(entry))
            run.font.italic = True
            run.font.color.rgb = muted
        layout = layouts.get(entry.page_id)
        if layout is not None and _planned_layout(entry, layout):
            body_paragraphs = render_facsimile(entry, layout)
        else:
            body_paragraphs = render_conventional(entry)
        for note_index, footnote in enumerate(entry.footnotes):
            marker, note_text = _split_footnote_marker(footnote)
            if not note_text:
                continue
            # The note's italic and bold, split into runs against the text
            # without its marker — the spans name fragments and are found
            # by search, so dropping the marker costs nothing. Written as
            # one plain run until the emphasis proof of 2026-10-01 showed
            # the notes roman while the body kept its italics.
            note_runs = emphasised_runs(
                note_text, entry.footnote_emphasis_at(note_index)
            )
            # Planted where the original called it when the marker can be
            # found; otherwise attached to the last paragraph of this page,
            # which is the page Word will foot the note on either way.
            #
            # Either way the note prints the original's own marker, not
            # Word's running count (EL-138).
            placed = False
            for paragraph in body_paragraphs:
                if notes.add_at_marker(
                    paragraph, marker, note_text, note_runs, keep_marker=True
                ):
                    placed = True
                    break
            if not placed:
                if not body_paragraphs:
                    # A page with notes and no text of its own: one quiet
                    # paragraph carries all their references. A paragraph
                    # per note pushed a page of notes onto a second page.
                    holder = document.add_paragraph()
                    holder.paragraph_format.space_after = Pt(0)
                    holder.paragraph_format.line_spacing = Pt(metrics.leading)
                    body_paragraphs.append(holder)
                notes.add(
                    body_paragraphs[-1], note_text, note_runs, mark=marker or None
                )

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

    furniture = _furniture_plan(draft, plan, layouts)
    for index, (page, spec) in enumerate(zip(plan, furniture)):
        section = (
            first_section
            if index == 0
            else document.add_section(WD_SECTION.NEW_PAGE)
        )
        cover_photo: io.BytesIO | None = None
        if page.kind == RENDER_COVER and page.entry is not None:
            # The cover is the one page whose photograph the finished
            # edition carries, whether or not the proof mode is on.
            photo = _resolve_image(image_path_for, page.entry.page_id)
            if photo is not None:
                cover_photo = _cover_image(photo, cover)
        set_margins(
            section,
            bleed=cover_photo is not None,
            flowing=page.kind == RENDER_GENERATED_TOC,
        )
        furnish(section, spec)
        restart_footnotes_each_page(section)
        if page.kind == RENDER_COVER and page.entry is not None:
            if cover_photo is not None:
                add_cover_photo(cover_photo)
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
    cover: str = COVER_COLOUR,
    page_map: dict[str, int] | None = None,
) -> bytes:
    """The PDF edition; the parameters mean what they mean for Word.

    ``page_map``, when given, is filled with each included page's id and
    the zero-based PDF page it was set on, so a finished page can be
    rendered and measured against its photograph.
    """
    _check_cover_option(cover)
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import inch
        from reportlab.lib.utils import ImageReader, simpleSplit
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
    # ever substituted or dropped. Raised characters are set as real
    # superscript, so they are not among the characters the face has to
    # carry — the same rule the Word edition applies.
    from mdcs.docx_apparatus import _RAISED

    required = {
        character
        for character in _draft_characters(draft)
        if character not in _RAISED
    }
    body_font = bold_font = italic_font = bold_italic_font = ""
    # Each candidate is registered under its own name. reportlab keeps the
    # first font registered under a name for the life of the process — a
    # later registration under the same name changes the file that is
    # embedded but not the widths the text is measured with — so reusing
    # one name across candidates would, the moment a book needed the second
    # candidate, measure its text with the first candidate's metrics.
    for candidate in _SERIF_FONT_CANDIDATES:
        if not Path(candidate["regular"]).exists():
            continue
        regular_name = _registered_name("MDCSBookSerif", candidate["regular"])
        if not register(regular_name, candidate["regular"]):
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
        bold_italic_path = candidate.get("bold_italic") or ""
        bold_italic_font = (
            f"{regular_name}BoldItalic"
            if bold_italic_path
            and Path(bold_italic_path).exists()
            and register(f"{regular_name}BoldItalic", bold_italic_path)
            else bold_font
        )
        break
    # The serif sets the book; only the characters it lacks are set in
    # the Unicode-safe face, glyph by glyph. Until 2026-10-24 one such
    # character cost the whole book its serif, its bold and its italic:
    # two "⟦unclear⟧" markers in running heads set the 757-page Volume
    # One in DejaVu Sans regular from cover to cover (EL-192).
    uncovered: set[str] = set()
    fallback_font = ""
    if body_font:
        uncovered = {
            char for char in required if not covers(body_font, {char})
        }
    if not body_font or uncovered:
        if not register("MDCSBookUnicode", str(unicode_font)):
            raise RuntimeError(
                "The Unicode font could not be loaded. PDF export was "
                "stopped to avoid missing or substituted characters."
            )
        fallback_font = "MDCSBookUnicode"
    if not body_font:
        body_font = bold_font = italic_font = bold_italic_font = fallback_font
        uncovered = set()

    def with_fallback_markup(escaped_text: str) -> str:
        """Paragraph markup with each uncovered character in the fallback face."""
        if not uncovered:
            return escaped_text
        return "".join(
            f'<font name="{fallback_font}">{char}</font>' if char in uncovered else char
            for char in escaped_text
        )

    def font_segments(text: str, font_name: str) -> list[tuple[str, str]]:
        """``text`` cut into (segment, font) pairs for a text object."""
        if not uncovered or not any(char in uncovered for char in text):
            return [(text, font_name)]
        segments: list[tuple[str, str]] = []
        for char in text:
            name = fallback_font if char in uncovered else font_name
            if segments and segments[-1][1] == name:
                segments[-1] = (segments[-1][0] + char, name)
            else:
                segments.append((char, name))
        return segments
    # <b> and <i> inside a paragraph resolve through the family, so an
    # italic case name is set in the italic face and not faked.
    pdfmetrics.registerFontFamily(
        body_font,
        normal=body_font,
        bold=bold_font,
        italic=italic_font,
        boldItalic=bold_italic_font,
    )

    def font_for(bold: bool, italic: bool) -> str:
        if bold and italic:
            return bold_italic_font
        if bold:
            return bold_font
        if italic:
            return italic_font
        return body_font

    def measurer(text: str, size: float, bold: bool, italic: bool) -> float:
        return pdfmetrics.stringWidth(
            _plain_for_measuring(text), font_for(bold, italic), size
        )

    metrics, layouts = plan_book(draft, measurer)

    ink = colors.HexColor("#1A1A1A")
    muted = colors.HexColor(MUTED_HEX)

    # The page keeps the photograph's proportions; the text block is the
    # book's own, read off its pages. One frame serves every page.
    page_width, page_height = metrics.page_width, metrics.page_height
    frame_width = metrics.measure
    frame_height = metrics.text_height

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
        fontSize=metrics.body_size,
        leading=metrics.leading,
        alignment=TA_JUSTIFY,
        firstLineIndent=0,
        textColor=ink,
        spaceAfter=0,
    )
    body_centered = ParagraphStyle(
        "BookBodyCentered",
        parent=body_style,
        alignment=TA_CENTER,
    )
    special_style = ParagraphStyle(
        "BookSpecial",
        parent=body_style,
        leftIndent=0.3 * inch,
        spaceBefore=4,
        spaceAfter=4,
    )
    footnote_style = ParagraphStyle(
        "BookFootnote",
        parent=body_style,
        fontSize=8.5,
        leading=11.5,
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
    alignments = {
        "left": TA_LEFT,
        "center": TA_CENTER,
        "right": TA_RIGHT,
        "justify": TA_JUSTIFY,
    }

    def escaped(text: str) -> str:
        return with_fallback_markup(
            _raised_as_superscript(html.escape(text)).replace("\n", "<br/>")
        )

    def runs_markup(runs, *, bold: bool = False, italic: bool = False) -> str:
        """Text runs as paragraph markup: emphasis, never markers.

        ``bold`` and ``italic`` apply to every run, on top of its own.
        """
        parts: list[str] = []
        for run in runs:
            piece = escaped(run.text)
            if run.italic or italic:
                piece = f"<i>{piece}</i>"
            if run.bold or bold:
                piece = f"<b>{piece}</b>"
            parts.append(piece)
        return "".join(parts)

    def markup(block: PlacedBlock) -> str:
        """The placed block's runs as paragraph markup."""
        return runs_markup(block.runs, bold=block.bold, italic=block.italic)

    style_counter = {"n": 0}

    def paragraph_for(block: PlacedBlock) -> Paragraph:
        style_counter["n"] += 1
        style = ParagraphStyle(
            f"Placed{style_counter['n']}",
            fontName=body_font,
            fontSize=block.size,
            leading=block.leading,
            alignment=alignments.get(block.align, TA_LEFT),
            firstLineIndent=block.first_indent,
            textColor=ink,
            spaceBefore=0,
            spaceAfter=0,
            splitLongWords=1,
        )
        return Paragraph(markup(block), style)

    class IndexBlock(Flowable):
        """An index block, set line by line the way the book prints it.

        Each line is indented by its level; its entry wraps, hanging under
        its own indent, in the column left of its numbers; a dot leader runs
        from the end of the entry's last line to the numbers, which stand
        flush with the text block's right edge (EL-137). A Paragraph cannot
        set a right-aligned number behind a leader, and the reader's own
        dots and spaces — collapsed by the Paragraph — were why the numbers
        of the real Index of Subjects sat ragged after the entries (owner's
        review 2026-10-07). The leader's dots are set right-aligned against
        the numbers, so they line up from one line to the next as printed
        dots do. The entries wrap at the same width the planner counted
        (``index_line_count``), so the plan's line count is what is drawn.
        A letter head ("A", "B", …) is set centred over the block, as the
        Alphabetical Index prints it (EL-183).
        """

        def __init__(self, block: PlacedBlock):
            Flowable.__init__(self)
            self.block = block
            self.parts: list[tuple] = []

        def wrap(self, available_width, available_height):
            block = self.block
            self.width = block.width
            self.parts = []
            total = 0.0
            for line in block.index or []:
                indent = line.level * block.index_step
                reserve = index_line_reserve(line.pages, block.size, measurer)
                column = max(block.width - indent - reserve, 0.25 * block.width)
                paragraph = None
                count = 1
                last_width = 0.0
                # The entry is drawn on one line, condensed where the face
                # sets it wider than its column (index_line_condense); only
                # an entry too wide for that is wrapped by a Paragraph.
                condense = index_line_condense(line, block.size, block.width, measurer)
                if line.text and condense is not None:
                    last_width = (
                        measurer(" ".join(line.text.split()), block.size, line.bold, False)
                        * condense
                    )
                    if line.centred:
                        indent = max(0.0, (block.width - last_width) / 2)
                elif line.text:
                    style_counter["n"] += 1
                    paragraph = Paragraph(
                        runs_markup(line.runs, bold=line.bold),
                        ParagraphStyle(
                            f"Index{style_counter['n']}",
                            fontName=body_font,
                            fontSize=block.size,
                            leading=block.leading,
                            alignment=TA_CENTER if line.centred else TA_LEFT,
                            textColor=ink,
                            spaceBefore=0,
                            spaceAfter=0,
                            splitLongWords=1,
                        ),
                    )
                    _, height = paragraph.wrap(column, page_height)
                    count = max(1, int(round(height / block.leading)))
                    widths = paragraph.getActualLineWidths0()
                    last_width = widths[-1] if widths else 0.0
                self.parts.append((line, indent, paragraph, count, last_width, condense))
                total += count * block.leading
            self.height = total
            return (block.width, total)

        def draw(self):
            canvas = self.canv
            block = self.block
            size = block.size
            dot = pdfmetrics.stringWidth(".", body_font, size)
            pitch = dot + 0.15 * size
            top = self.height
            for line, indent, paragraph, count, last_width, condense in self.parts:
                height = count * block.leading
                # reportlab's first baseline sits one font size below the
                # paragraph's top, each further one a leading lower.
                baseline = top - size - (count - 1) * block.leading
                if paragraph is not None:
                    paragraph.drawOn(canvas, indent, top - height)
                elif line.text and condense is not None:
                    canvas.saveState()
                    canvas.setFillColor(ink)
                    text = canvas.beginText(indent, baseline)
                    text.setHorizScale(condense * 100.0)
                    for run in line.runs:
                        text.setFont(_run_font(run.bold or line.bold, run.italic), size)
                        text.textOut(" ".join(run.text.split()) if run.text.strip() else run.text)
                    canvas.drawText(text)
                    canvas.restoreState()
                if line.pages:
                    canvas.saveState()
                    canvas.setFillColor(ink)
                    canvas.setFont(body_font, size)
                    canvas.drawRightString(block.width, baseline, line.pages)
                    numbers = pdfmetrics.stringWidth(line.pages, body_font, size)
                    end = block.width - numbers - 0.3 * size
                    start = indent + last_width + (0.3 * size if line.text else 0.0)
                    dots = int((end - start) // pitch) if end > start else 0
                    if dots > 0:
                        text = canvas.beginText(end - dots * pitch + (pitch - dot), baseline)
                        text.setFont(body_font, size)
                        text.setCharSpace(pitch - dot)
                        text.textOut("." * dots)
                        canvas.drawText(text)
                    canvas.restoreState()
                top -= height

    class LineForLineBlock(Flowable):
        """A block set line for line, each printed line at its baseline.

        The plan (``PlacedBlock.printed``) carries every line's place from
        the photograph's measured geometry; nothing is wrapped here. A line
        the original set full measure is spread to its measured width by
        word spacing, as a compositor justifies; a line the face sets wider
        than the original is condensed to fit, so no line runs past where
        the photograph's does. The block's height is the plan's, so the
        page painter's accounting is unchanged.
        """

        def __init__(self, block: PlacedBlock):
            Flowable.__init__(self)
            self.block = block
            self.width = block.width
            self.height = block.height

        def wrap(self, available_width, available_height):
            return (self.block.width, self.block.height)

        def draw(self):
            canvas = self.canv
            block = self.block
            size = block.size
            canvas.saveState()
            canvas.setFillColor(ink)
            for line in block.printed or []:
                natural = sum(
                    pdfmetrics.stringWidth(segment, font_name, size)
                    for run in line.runs
                    for segment, font_name in font_segments(
                        run.text,
                        _run_font(run.bold or block.bold, run.italic or block.italic),
                    )
                )
                spaces = max(1, line.text.count(" "))
                text = canvas.beginText(line.x, self.height - line.baseline)
                # Word space and horizontal scale are graphics state: set
                # for one spread line they persist into the next text
                # object until the block's restoreState, so an unspread
                # line after a spread one came out with its gaps ("2 G & G
                # 739 (2d)" under "This book may be cited as", EL-177).
                # Every line states its own.
                text.setWordSpace(0)
                text.setHorizScale(100)
                if line.justify and natural < line.width:
                    text.setWordSpace((line.width - natural) / spaces)
                elif natural > line.width * 1.02 and line.width > 0:
                    # Never narrower than three quarters: a line that far
                    # over its measured width is a wrong line, and a
                    # sliver of type is worse than a line a little long.
                    text.setHorizScale(max(75.0, 100.0 * line.width / natural))
                for run in line.runs:
                    run_font = _run_font(run.bold or block.bold, run.italic or block.italic)
                    for segment, font_name in font_segments(run.text, run_font):
                        text.setFont(font_name, size)
                        text.textOut(segment)
                canvas.drawText(text)
            canvas.restoreState()

    def _run_font(bold: bool, italic: bool) -> str:
        if bold and italic:
            return bold_italic_font
        if bold:
            return bold_font
        if italic:
            return italic_font
        return body_font

    def block_flowable(block: PlacedBlock):
        """The flowable that sets one placed block."""
        if block.index:
            return IndexBlock(block)
        if block.printed:
            return LineForLineBlock(block)
        return paragraph_for(block)

    # ---- page furniture -------------------------------------------------
    # The story tells the page painter what the current page carries; a
    # page that overflows keeps its furniture on the continuation, which
    # is exactly what a reader expects.
    state = {
        "mode": _MODE_DISPLAY,
        "folio": "",
        "folio_position": "bottom_center",
        "header": None,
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
            state["folio_position"] = self.spec.folio_position
            state["header"] = self.spec.header

    class Anchor(Flowable):
        """A named destination, and optionally a bookmark in the outline.

        A page's own anchor also records which PDF page it landed on, in
        ``page_map`` (page id → zero-based PDF page), which is how the
        finished page is found again to be measured against its photograph
        (``mdcs.fidelity``).
        """

        def __init__(
            self,
            key: str,
            title: str | None = None,
            level: int = 0,
            *,
            page_id: str | None = None,
        ):
            Flowable.__init__(self)
            self.key = key
            self.title = title
            self.level = level
            self.page_id = page_id

        def wrap(self, available_width, available_height):
            return (0, 0)

        def draw(self):
            self.canv.bookmarkPage(self.key)
            if self.page_id is not None and page_map is not None:
                page_map[self.page_id] = self.canv.getPageNumber() - 1
            if self.title:
                self.canv.addOutlineEntry(
                    self.title, self.key, level=self.level, closed=False
                )

    def paint_furniture(canvas, doc) -> None:
        # Only what the photograph shows: the page's running header and
        # its folio. The note that once sat under an estimated folio
        # ("Original page number unclear · …", EL-107) is gone from the
        # finished pages at the owner's instruction; the review keeps it.
        mode = state["mode"]
        if mode in (_MODE_DISPLAY, _MODE_BLANK):
            return
        canvas.saveState()
        header: PlacedBlock | None = state["header"]
        header_baseline = page_height - (metrics.body_top - 1.5 * metrics.leading)
        if header is not None:
            paragraph = paragraph_for(header)
            _, height = paragraph.wrapOn(canvas, header.width, page_height)
            paragraph.drawOn(
                canvas,
                metrics.left + header.x,
                page_height - header.top - height,
            )
            header_baseline = page_height - header.top - header.size
        folio = state["folio"]
        if folio:
            strip, _, side = str(state["folio_position"]).partition("_")
            canvas.setFillColor(ink)
            canvas.setFont(body_font, metrics.body_size * 0.95)
            baseline = (
                header_baseline if strip == "top" else 0.55 * metrics.bottom
            )
            # A folio that shares the head's line may hang in the margin,
            # where the page prints it (EL-190).
            hang = float(getattr(header, "folio_hang", 0.0) or 0.0) if strip == "top" else 0.0
            if side == "left":
                canvas.drawString(max(metrics.left - hang, 0.2 * inch), baseline, folio)
            elif side == "right":
                canvas.drawRightString(min(metrics.right + hang, page_width - 0.2 * inch), baseline, folio)
            else:
                canvas.drawCentredString(page_width / 2, baseline, folio)
        canvas.restoreState()

    class CoverPhoto(Flowable):
        """The cover photograph, filling the page edge to edge.

        It claims the whole text frame — so nothing else can share the
        page — and then draws past the frame's margins to the page's own
        edges, proportions kept and centred: a photograph a shade taller
        or wider than the page gets a thin even band, never a crop that
        takes the title off the top. The frame has no padding, so the
        flowable's origin is the frame's corner and the page's corner is
        one margin away in each direction.
        """

        def __init__(self, reader):
            Flowable.__init__(self)
            self.reader = reader
            self.width = frame_width
            self.height = frame_height

        def wrap(self, available_width, available_height):
            self.width, self.height = available_width, available_height
            return (available_width, available_height)

        def draw(self):
            self.canv.drawImage(
                self.reader,
                -metrics.left,
                -metrics.bottom,
                width=page_width,
                height=page_height,
                preserveAspectRatio=True,
                anchor="c",
            )

    class FacsimilePage(Flowable):
        """One photographed page, every block drawn where its plan puts it.

        It claims the whole text frame, so the page break that follows it
        is the only thing that can end the page, and draws each block at
        its planned distance from the top: the plan already guarantees the
        blocks do not overlap and the last one ends above the foot.
        """

        def __init__(self, layout: PageLayout):
            Flowable.__init__(self)
            self.layout = layout
            self.width = frame_width
            self.height = frame_height

        def wrap(self, available_width, available_height):
            self.height = available_height
            return (available_width, available_height)

        def draw(self):
            canvas = self.canv
            top_of_frame = self.height
            # reportlab never clips: a paragraph that wraps one line longer
            # than the plan measured would print over the block below it.
            # The plan's line counts and reportlab's agree in practice, but
            # a run that does differ pushes everything after it down by
            # exactly the difference rather than overprinting.
            shift = 0.0
            for block in self.layout.blocks:
                paragraph = block_flowable(block)
                _, height = paragraph.wrapOn(canvas, block.width, page_height)
                top = block.top + shift
                y = top_of_frame - (top - metrics.body_top) - height
                paragraph.drawOn(canvas, block.x, y)
                shift = max(shift, (top + height) - block.bottom)
            if self.layout.footnotes:
                rule_y = top_of_frame - (
                    (self.layout.footnote_rule_top or 0.0) + shift - metrics.body_top
                )
                canvas.saveState()
                canvas.setStrokeColor(ink)
                canvas.setLineWidth(0.5)
                canvas.line(0, rule_y, 1.3 * inch, rule_y)
                canvas.restoreState()
                for note in self.layout.footnotes:
                    paragraph = paragraph_for(note)
                    _, height = paragraph.wrapOn(canvas, note.width, page_height)
                    y = top_of_frame - (note.top + shift - metrics.body_top) - height
                    paragraph.drawOn(canvas, note.x, y)

    def flowing_page(layout: PageLayout) -> list:
        """The blocks in order with their spacing, for a page that cannot
        be kept to one page even at the tightest setting: it runs on."""
        flowables: list = []
        cursor = metrics.body_top
        for block in layout.blocks:
            gap = flowing_gap(block.top - cursor, block.height, metrics.text_height)
            if gap > 0.5:
                flowables.append(Spacer(1, gap))
            flowables.append(block_flowable(block))
            cursor = block.bottom
        if layout.footnotes:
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
            for note in layout.footnotes:
                flowables.append(paragraph_for(note))
        return flowables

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

    def heading_anchors(entry: BookPageEntry) -> list:
        """Outline entries for the page's chapter and section headings."""
        nonlocal outline_ready
        flowables: list = []
        if entry.is_title_page or entry.is_cover:
            # Title-page lines are the book's name, edition and imprint,
            # not chapters; they stay out of the outline (EL-085).
            return flowables
        for index, item in enumerate(entry.items):
            if item.kind == CHAPTER:
                title = " ".join(item.text.split())
                flowables.append(Anchor(f"ch-{entry.page_id}", title, level=0))
                outline_ready = True
            elif item.kind == SECTION and outline_ready:
                flowables.append(
                    Anchor(
                        f"sc-{entry.page_id}-{index}",
                        " ".join(item.text.split()),
                        level=1,
                    )
                )
        return flowables

    def render_conventional(entry: BookPageEntry) -> list:
        """A page read before boxes existed: set by convention, in order."""
        center = entry.is_title_page or entry.is_cover
        flowables: list = []
        flush_next = True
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
                flowables.append(Paragraph(escaped(item.text), heading1_style))
                flush_next = True
            elif item.kind == SECTION:
                flowables.append(
                    Paragraph(
                        escaped(item.text),
                        heading2_centered if center else heading2_style,
                    )
                )
                flush_next = True
            elif item.kind == SPECIAL:
                flowables.append(
                    Paragraph(escaped(flowed_text(item)), special_style)
                )
            else:
                if center:
                    style = body_centered
                else:
                    style = ParagraphStyle(
                        f"Conventional{entry.page_id}-{item_index}",
                        parent=body_style,
                        firstLineIndent=(
                            0
                            if flush_next or not item.first_line_indent
                            else 1.5 * metrics.body_size
                        ),
                        spaceBefore=(
                            0.5 * metrics.leading
                            if not item.first_line_indent and not flush_next
                            else 0
                        ),
                    )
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
            for note_index, footnote in enumerate(entry.footnotes):
                # A note keeps its own italic and bold on this path too; the
                # facsimile path gets them through the planner's runs.
                note_runs = emphasised_runs(
                    footnote, entry.footnote_emphasis_at(note_index)
                )
                flowables.append(
                    Paragraph(runs_markup(note_runs), footnote_style)
                )
        return flowables

    def render_page(entry: BookPageEntry) -> list:
        flowables: list = [Anchor(f"pg-{entry.page_id}", page_id=entry.page_id)]
        if not entry.has_reading:
            flowables.append(
                Paragraph(escaped(_unread_placeholder(entry)), footnote_style)
            )
        flowables.extend(heading_anchors(entry))
        layout = layouts.get(entry.page_id)
        if layout is not None and _planned_layout(entry, layout):
            if layout.fits:
                flowables.append(FacsimilePage(layout))
            else:
                flowables.extend(flowing_page(layout))
        else:
            flowables.extend(render_conventional(entry))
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
    furniture = _furniture_plan(draft, plan, layouts)
    for index, (page, spec) in enumerate(zip(plan, furniture)):
        story.append(SetFurniture(spec))
        if page.kind == RENDER_COVER and page.entry is not None:
            # The cover is the one page whose photograph the finished
            # edition carries, whether or not the proof mode is on.
            photo = _resolve_image(image_path_for, page.entry.page_id)
            cover_photo = (
                _cover_image(photo, cover) if photo is not None else None
            )
            if cover_photo is not None:
                side = page.entry.cover_side or "front"
                story.append(
                    Anchor(f"cover-{side}", f"{side.title()} cover")
                )
                story.append(CoverPhoto(ImageReader(cover_photo)))
            elif (
                not page.entry.items
                and page.entry.cover_side != "back"
            ):
                side = page.entry.cover_side or "front"
                story.append(
                    Anchor(f"cover-{side}", f"{side.title()} cover")
                )
                story.append(Spacer(1, 2.3 * inch))
                story.append(Paragraph(escaped(draft.display_title), title_style))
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
            story.append(Paragraph(escaped(draft.display_title), title_style))
            if draft.author:
                story.append(Spacer(1, 0.25 * inch))
                story.append(Paragraph(escaped(draft.author), author_style))
        elif page.kind == RENDER_GENERATED_COPYRIGHT:
            # The verso of the title page: a quiet edition notice at the
            # foot, the way printed books carry their copyright page.
            story.append(Spacer(1, frame_height - 1.6 * inch))
            for line in _edition_notice_lines(draft):
                if not line:
                    story.append(Spacer(1, 0.12 * inch))
                    continue
                story.append(Paragraph(escaped(line), notice_style))
        elif page.kind == RENDER_GENERATED_TOC:
            story.append(Anchor("contents", draft.toc_title))
            story.append(Spacer(1, 0.5 * inch))
            story.append(Paragraph(escaped(draft.toc_title), heading1_style))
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
        title=draft.display_title,
        author=draft.author or "MDCS E-Book Studio",
        subject=f"Digital edition of “{draft.full_name}”, page for page",
        creator="MDCS · E-Book Studio",
        # reportlab opens every page in its base font (Helvetica) before
        # the first flowable sets the book's face, and that one unembedded
        # standard font then appears in every page's resources — a
        # print-house or KDP font check fails a book over it. Opening in
        # the embedded serif leaves no reference to a font that is not
        # in the file (EL-186).
        initialFontName=body_font,
    )
    frame = Frame(
        metrics.left,
        metrics.bottom,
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
    "COVER_COLOUR",
    "COVER_GREYSCALE",
    "COVER_MAX_EDGE",
    "COVER_OPTIONS",
    "book_filename",
    "complete_book_docx_bytes",
    "complete_book_pdf_bytes",
]
