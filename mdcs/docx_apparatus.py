"""The apparatus that separates a nice document from a publishable book.

A Word file can look right and still not *be* a book. Three things decide
that, and none of them are typography:

**A live contents field.** A contents page typed out as text is a picture of
a table of contents. Word's own ``TOC`` field is the real thing: it fills
itself from the heading styles, its entries are clickable, its page numbers
are correct after any edit, and it feeds the navigation pane a reader uses to
move around a 700-page book.

**Real footnotes.** A note set as a small paragraph at the bottom of a page is
a note that will not renumber when a note is inserted before it, will not
follow its reference if the text reflows, and will not survive being exported
to another format. Word keeps footnotes in a part of their own, tied to the
body by a reference mark, and does all of that automatically.

**Automatic pagination.** Hyphenation, widow control and Word's own page
numbering are what let the file be edited after MDCS has produced it without
the page furniture falling apart.

``python-docx`` 1.2 has no interface for any of this, so each is written here
against the underlying OOXML. This module is deliberately independent of any
one export: the E-Book Studio uses it now, and the manuscript export can be
brought onto the same apparatus without a second implementation.
"""

from __future__ import annotations

from typing import Any, Sequence

from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

_FOOTNOTES_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument"
    ".wordprocessingml.footnotes+xml"
)

#: Word reserves the first two ids for the rules it draws above a footnote
#: block, so the notes a book actually contains start at 2.
_SEPARATOR_ID = 0
_CONTINUATION_ID = 1
_FIRST_NOTE_ID = 2

_EMPTY_FOOTNOTES_XML = (
    '<w:footnotes %s>'
    '<w:footnote w:type="separator" w:id="0"><w:p><w:pPr>'
    '<w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>'
    '<w:r><w:separator/></w:r></w:p></w:footnote>'
    '<w:footnote w:type="continuationSeparator" w:id="1"><w:p><w:pPr>'
    '<w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>'
    '<w:r><w:continuationSeparator/></w:r></w:p></w:footnote>'
    "</w:footnotes>"
) % nsdecls("w")


def _element(tag: str, **attributes: str):
    """A ``w:``-namespaced element with ``w:``-namespaced attributes."""

    node = OxmlElement(f"w:{tag}")
    for name, value in attributes.items():
        node.set(qn(f"w:{name}"), value)
    return node


# --- Contents ---------------------------------------------------------------


def add_contents_field(
    paragraph: Any,
    *,
    levels: str = "1-3",
    placeholder: str = "The contents build when this document opens.",
) -> None:
    """Turn a paragraph into Word's own table-of-contents field.

    The field is marked dirty, which is what makes Word build it on open
    rather than leaving the reader to hunt for "Update field". Until then the
    placeholder stands in its place, so the page is never blank in a viewer
    that does not evaluate fields at all.
    """

    run = paragraph.add_run()
    run._r.append(_element("fldChar", fldCharType="begin", dirty="true"))

    instruction = OxmlElement("w:instrText")
    instruction.set(qn("xml:space"), "preserve")
    # \o builds from heading levels, \h makes every entry a hyperlink, \z
    # hides page numbers in web layout, \u uses the outline level.
    instruction.text = f' TOC \\o "{levels}" \\h \\z \\u '
    run._r.append(instruction)

    run._r.append(_element("fldChar", fldCharType="separate"))

    stand_in = paragraph.add_run(placeholder)
    stand_in.italic = True

    end = paragraph.add_run()
    end._r.append(_element("fldChar", fldCharType="end"))


def update_fields_on_open(document: Any) -> None:
    """Ask Word to refresh every field when the file is opened.

    Without this the contents page arrives empty and the reader has to know
    to rebuild it, which is exactly the manual step this export exists to
    remove.
    """

    settings = document.settings.element
    if settings.find(qn("w:updateFields")) is None:
        settings.append(_element("updateFields", val="true"))


# --- Footnotes --------------------------------------------------------------


class Footnotes:
    """Real Word footnotes, written into the document's footnotes part.

    One instance belongs to one document. ``add`` places a reference mark at
    the current position and files the note itself; Word numbers, positions
    and renumbers them from there on.
    """

    def __init__(self, document: Any) -> None:
        self._document = document
        self._part = _ensure_footnotes_part(document)
        self._next_id = _FIRST_NOTE_ID
        _ensure_footnote_styles(document)

    def add_at_marker(
        self,
        paragraph: Any,
        marker: str,
        text: str,
        runs: Sequence[Any] | None = None,
        *,
        keep_marker: bool = False,
    ) -> bool:
        """Replace ``marker`` inside ``paragraph`` with a real note reference.

        The reading already carries the printed marker in the body text, so
        appending a reference would leave two marks. Replacing it puts Word's
        own mark exactly where the original called the note, and Word takes
        over the numbering from there.

        Only the run holding the marker is rebuilt. Rebuilding the whole
        paragraph would delete the reference runs of any note already planted
        in it, which is how a page carrying two notes lost the first.

        ``runs`` — objects with ``text``, ``bold`` and ``italic``, as
        ``mdcs.layout.emphasised_runs`` returns — set the note's own italic
        and bold; see ``_file``.

        With ``keep_marker`` the reference and the note print the original's
        own marker — "13", not Word's running count — as a Word custom mark
        (``customMarkFollows``). A book reproduced page for page has to say
        what the page said: Word's count printed 37–51 on an END NOTES page
        whose original reads 1–15, and the sourcebook continues its numbers
        from one page to the next where a case runs on (EL-138).

        Returns ``False`` when the marker is not in this paragraph, leaving it
        untouched so the caller can fall back to attaching at the end.
        """

        if not marker:
            return False
        for run in paragraph.runs:
            if marker not in run.text:
                continue
            before, _, after = run.text.partition(marker)
            run.text = before
            mark = marker if keep_marker else None
            note_id = self._file(text, runs, mark=mark)
            reference = self._reference_element(note_id, mark=mark)
            run._r.addnext(reference)
            if after:
                tail = paragraph.add_run(after)
                reference.addnext(tail._r)
            return True
        return False

    def add(
        self,
        paragraph: Any,
        text: str,
        runs: Sequence[Any] | None = None,
        *,
        mark: str | None = None,
    ) -> int:
        """Attach a footnote to the end of ``paragraph``. Returns its id.

        ``mark``, when given, is printed instead of Word's number, as in
        ``add_at_marker(keep_marker=True)``.
        """

        note_id = self._file(text, runs, mark=mark)
        paragraph._p.append(self._reference_element(note_id, mark=mark))
        return note_id

    def _file(
        self,
        text: str,
        runs: Sequence[Any] | None = None,
        *,
        mark: str | None = None,
    ) -> int:
        """Put the note itself in the footnotes part. Returns its id.

        With ``runs``, the note is written one Word run per text run, each
        carrying ``<w:i/>`` or ``<w:b/>`` as the run says, so a note's
        italic case name is italic in the footnote too. Without them the
        whole note is one plain run, as before. The runs are used only when
        their text joins back to ``text``: a disagreement means the caller
        passed runs for another note, and the words must win over the
        styling (never lose a word to a stale span — the rule the emphasis
        model itself follows).
        """

        note_id = self._next_id
        self._next_id += 1

        note = _element("footnote", id=str(note_id))
        body = OxmlElement("w:p")
        properties = OxmlElement("w:pPr")
        properties.append(_element("pStyle", val="FootnoteText"))
        body.append(properties)

        # The mark that opens the note itself: Word's number, or the
        # original's own marker typed out when it is kept.
        mark_run = OxmlElement("w:r")
        mark_properties = OxmlElement("w:rPr")
        mark_properties.append(_element("rStyle", val="FootnoteReference"))
        mark_run.append(mark_properties)
        if mark:
            mark_run.append(_text_node(_plain_mark(mark)))
        else:
            mark_run.append(OxmlElement("w:footnoteRef"))
        body.append(mark_run)

        pieces: list[tuple[str, bool, bool]]
        if runs and "".join(str(run.text) for run in runs) == text:
            pieces = [
                (str(run.text), bool(run.bold), bool(run.italic))
                for run in runs
                if str(run.text)
            ]
        else:
            pieces = [(text, False, False)]
        for index, (piece, bold, italic) in enumerate(pieces):
            text_run = OxmlElement("w:r")
            if bold or italic:
                run_properties = OxmlElement("w:rPr")
                if bold:
                    run_properties.append(OxmlElement("w:b"))
                if italic:
                    run_properties.append(OxmlElement("w:i"))
                text_run.append(run_properties)
            text_node = OxmlElement("w:t")
            text_node.set(qn("xml:space"), "preserve")
            # The space that separates the note's number from its words.
            text_node.text = f" {piece}" if index == 0 else piece
            text_run.append(text_node)
            body.append(text_run)

        note.append(body)
        self._part.element.append(note)
        return note_id

    def _reference_element(self, note_id: int, *, mark: str | None = None):
        """The superscript mark in the body that calls note ``note_id``.

        With ``mark`` it is a custom mark: the reference says so, and the
        mark's text follows it in the same run, which is how Word writes one.
        """

        run = OxmlElement("w:r")
        properties = OxmlElement("w:rPr")
        properties.append(_element("rStyle", val="FootnoteReference"))
        run.append(properties)
        reference = _element("footnoteReference", id=str(note_id))
        if mark:
            reference.set(qn("w:customMarkFollows"), "1")
        run.append(reference)
        if mark:
            run.append(_text_node(_plain_mark(mark)))
        return run


def _text_node(text: str):
    node = OxmlElement("w:t")
    node.set(qn("xml:space"), "preserve")
    node.text = text
    return node


def _plain_mark(mark: str) -> str:
    """A marker as plain characters; the reference style raises it.

    "⁴¹" read as superscript glyphs is set as "41" in a superscript style,
    so it does not depend on the face carrying raised digits.
    """
    return "".join(_RAISED.get(character, character) for character in mark)


def restart_footnotes_each_page(section: Any) -> None:
    """Number this section's automatic footnotes from 1 on every page.

    A note whose printed marker was read keeps that marker (custom mark);
    this is the numbering for any note whose marker was not, so it starts
    where a printed page's notes start rather than continuing a count
    across the whole book (EL-138).
    """

    sect_pr = section._sectPr
    for existing in sect_pr.findall(qn("w:footnotePr")):
        sect_pr.remove(existing)
    properties = OxmlElement("w:footnotePr")
    properties.append(_element("numRestart", val="eachPage"))
    # The schema puts footnotePr straight after the header and footer
    # references and before everything else in a section's properties.
    references = (qn("w:headerReference"), qn("w:footerReference"))
    for child in sect_pr:
        if child.tag not in references:
            child.addprevious(properties)
            return
    sect_pr.append(properties)


class _FootnotesPart(Part):
    """The ``word/footnotes.xml`` part, which python-docx does not model."""

    def __init__(self, partname, content_type, element, package) -> None:
        self.element = element
        super().__init__(partname, content_type, b"", package)

    @property
    def blob(self) -> bytes:  # pragma: no cover - exercised through saving
        from lxml import etree

        return etree.tostring(
            self.element, xml_declaration=True, encoding="UTF-8", standalone=True
        )


def _ensure_footnotes_part(document: Any) -> _FootnotesPart:
    """The document's footnotes part, created and related on first use."""

    document_part = document.part
    for relationship in document_part.rels.values():
        if relationship.reltype == RT.FOOTNOTES:
            return relationship.target_part

    part = _FootnotesPart(
        PackURI("/word/footnotes.xml"),
        _FOOTNOTES_CONTENT_TYPE,
        parse_xml(_EMPTY_FOOTNOTES_XML),
        document_part.package,
    )
    document_part.relate_to(part, RT.FOOTNOTES)
    return part


def _ensure_footnote_styles(document: Any) -> None:
    """Word's own footnote styles, added when the template lacks them.

    They are latent in the default template, meaning named but not defined.
    A note referring to a style that does not exist is rendered at body size,
    which is the one thing a footnote must never look like.
    """

    from docx.enum.style import WD_STYLE_TYPE
    from docx.shared import Pt

    existing = {style.style_id for style in document.styles}

    if "FootnoteText" not in existing:
        style = document.styles.add_style(
            "Footnote Text", WD_STYLE_TYPE.PARAGRAPH
        )
        style.element.set(qn("w:styleId"), "FootnoteText")
        style.font.size = Pt(9)
        style.paragraph_format.space_after = Pt(0)
        style.paragraph_format.widow_control = True

    if "FootnoteReference" not in existing:
        reference = document.styles.add_style(
            "Footnote Reference", WD_STYLE_TYPE.CHARACTER
        )
        reference.element.set(qn("w:styleId"), "FootnoteReference")
        reference.font.superscript = True


# --- Pagination -------------------------------------------------------------


def enable_hyphenation(document: Any, *, zone_twips: int = 288) -> None:
    """Hyphenate automatically, the way a typeset book is set.

    Justified text without hyphenation opens rivers of white space between
    words — the single clearest sign that a document was generated rather
    than typeset. The zone is the ragged margin Word tolerates before it
    breaks a word; 0.2 in is a normal book setting.
    """

    settings = document.settings.element
    if settings.find(qn("w:autoHyphenation")) is None:
        settings.append(_element("autoHyphenation", val="true"))
    if settings.find(qn("w:hyphenationZone")) is None:
        settings.append(_element("hyphenationZone", val=str(zone_twips)))
    if settings.find(qn("w:doNotHyphenateCaps")) is None:
        settings.append(_element("doNotHyphenateCaps", val="true"))


#: The run-property children that follow ``w:w`` in the schema's order;
#: Word reads a run whose properties are out of order as damaged.
_AFTER_CHARACTER_WIDTH = (
    "w:kern", "w:position", "w:sz", "w:szCs", "w:highlight", "w:u", "w:effect",
    "w:bdr", "w:shd", "w:fitText", "w:vertAlign", "w:rtl", "w:cs", "w:em",
    "w:lang", "w:eastAsianLayout", "w:specVanish", "w:oMath",
)


def set_character_width(run: Any, percent: int) -> None:
    """Condense (or expand) a run's characters to ``percent`` of their
    width — Word's "Scale" under Font › Advanced, ``w:w``.

    A printed line that is a hair too wide for Word's paragraph width is
    condensed by a few per cent rather than letting Word wrap its last
    word onto a line of its own (EL-177). The element is placed in the
    schema's order among the run's properties.
    """

    value = int(max(1, min(600, percent)))
    rpr = run._r.get_or_add_rPr()
    for existing in rpr.findall(qn("w:w")):
        rpr.remove(existing)
    rpr.insert_element_before(_element("w", val=str(value)), *_AFTER_CHARACTER_WIDTH)


def start_on_recto(section: Any) -> None:
    """Open this section on a right-hand page, as printed chapters do.

    Word inserts the blank left-hand page itself when one is needed, so the
    chapter falls on a recto however the preceding text reflows.
    """

    section._sectPr.find(qn("w:type"))
    for existing in section._sectPr.findall(qn("w:type")):
        section._sectPr.remove(existing)
    # Section type must precede the page size in a valid sectPr.
    section._sectPr.insert(0, _element("type", val="oddPage"))


def set_kerning(style: Any, *, from_point: float = 8) -> None:
    """Kern from the given size up, which is what a typeface is drawn for."""

    from docx.shared import Pt

    element = style.element.get_or_add_rPr()
    for existing in element.findall(qn("w:kern")):
        element.remove(existing)
    element.append(_element("kern", val=str(int(Pt(from_point).twips / 10))))


# --- Internal navigation ----------------------------------------------------
#
# A live TOC field computes Word's own page numbers. That is right for a book
# Word paginates, and wrong for one that reproduces an original's pagination:
# the field would print "45" against a page whose printed folio reads "xii".
# Bookmarks give the contents page the half that matters — every entry
# clickable, and the navigation pane populated — while the numbers on the page
# stay the book's own.


def bookmark(paragraph: Any, name: str) -> None:
    """Mark a heading so a contents entry can point at it."""

    identifier = str(abs(hash(name)) % 1_000_000)
    start = _element("bookmarkStart", id=identifier, name=name)
    end = _element("bookmarkEnd", id=identifier)
    paragraph._p.insert(0, start)
    paragraph._p.append(end)


def add_internal_link(paragraph: Any, text: str, anchor: str) -> Any:
    """Add a run that jumps to ``anchor`` when clicked."""

    link = OxmlElement("w:hyperlink")
    link.set(qn("w:anchor"), anchor)
    run = OxmlElement("w:r")
    node = OxmlElement("w:t")
    node.set(qn("xml:space"), "preserve")
    node.text = text
    run.append(node)
    link.append(run)
    paragraph._p.append(link)
    from docx.text.run import Run

    return Run(run, paragraph)


def safe_anchor(text: str, index: int) -> str:
    """A bookmark name Word accepts: letters, digits and underscores only.

    The index keeps two identically titled chapters apart, which a book of
    numbered sections will certainly have.
    """

    cleaned = "".join(
        character if character.isalnum() else "_" for character in text
    )
    # Word requires a name starting with a letter, and caps them at 40 chars.
    return f"MDCS_{index}_{cleaned}"[:40]


# --- Typesetting ------------------------------------------------------------

#: Characters a reading carries as raised glyphs, and the plain characters
#: they are made of. Very few book faces carry the whole superscript range —
#: Times New Roman has ¹²³ but not ⁴-⁹ — so a page numbered above three
#: renders its marker as a missing glyph. Setting the plain character in a
#: raised run instead is what a typesetter does, reads identically, and can
#: never be missing from the font.
_RAISED = {
    "\u2070": "0", "\u00b9": "1", "\u00b2": "2", "\u00b3": "3",
    "\u2074": "4", "\u2075": "5", "\u2076": "6", "\u2077": "7",
    "\u2078": "8", "\u2079": "9", "\u207f": "n", "\u02b0": "h",
    "\u1d48": "d", "\u1d57": "t", "\u02e2": "s", "\u1d52": "o",
    "\u02b3": "r", "\u207a": "+", "\u207b": "\u2212",
}


def normalise_raised_characters(paragraph: Any) -> int:
    """Set raised characters as real superscript, not as exotic glyphs.

    Returns how many were converted. A run's other formatting is carried
    across, so an italic passage stays italic through the change.
    """

    converted = 0
    for run in list(paragraph.runs):
        text = run.text
        if not any(character in _RAISED for character in text):
            continue

        # Split the run into alternating plain and raised stretches, and
        # rebuild them in place so surrounding runs keep their position.
        pieces: list[tuple[str, bool]] = []
        for character in text:
            raised = character in _RAISED
            plain = _RAISED.get(character, character)
            if pieces and pieces[-1][1] == raised:
                pieces[-1] = (pieces[-1][0] + plain, raised)
            else:
                pieces.append((plain, raised))

        anchor = run._r
        for content, raised in pieces:
            new_run = paragraph.add_run(content)
            new_run.bold = run.bold
            new_run.italic = run.italic
            new_run.font.size = run.font.size
            new_run.font.name = run.font.name
            if raised:
                new_run.font.superscript = True
                converted += 1
            anchor.addnext(new_run._r)
            anchor = new_run._r
        run._r.getparent().remove(run._r)
    return converted


def set_language(document: Any, tag: str = "en-GB") -> None:
    """Tag the document's language.

    An untagged document is proofed against Word's default, which for a book
    of Ghanaian material means every other word is underlined as a spelling
    error, and hyphenation is applied by the wrong language's rules.
    """

    element = document.styles["Normal"].element.get_or_add_rPr()
    for existing in element.findall(qn("w:lang")):
        element.remove(existing)
    element.append(_element("lang", val=tag))


def enable_ligatures(style: Any) -> None:
    """Turn on the ligatures the typeface was drawn with.

    Without them "fi" and "fl" collide at book sizes, which is one of the
    quiet differences between a typeset page and a generated one.
    """

    element = style.element.get_or_add_rPr()
    for existing in element.findall(qn("w:ligatures")):
        element.remove(existing)
    element.append(_element("ligatures", val="standardContextual"))


def set_leading(style: Any, *, points: float) -> None:
    """Set the line spacing a book is read at.

    Word's single spacing is tight for an 11-point serif: lines crowd and the
    page greys. A book leads roughly a fifth over the type size.
    """

    from docx.shared import Pt

    style.paragraph_format.line_spacing = Pt(points)


def font_covering(characters: set[str], candidates: Any) -> str | None:
    """The first candidate whose file covers every character, by name.

    A Word file names a font rather than carrying it, so the reader's machine
    resolves it — but a face that cannot render this book *here* will not
    render it there either, and checking is what stops a book of Ghanaian
    material being set in a face with no ɛ in it.
    """

    from pathlib import Path

    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    needed = {ord(character) for character in characters}
    for name, path in candidates:
        if not Path(path).exists():
            continue
        try:
            internal = f"MDCSCoverage{abs(hash(name)) % 10000}"
            pdfmetrics.registerFont(TTFont(internal, path))
            covered = set(pdfmetrics.getFont(internal).face.charToGlyph)
        except Exception:
            continue
        if needed <= covered:
            return name
    return None


__all__ = [
    "Footnotes",
    "enable_ligatures",
    "font_covering",
    "normalise_raised_characters",
    "set_language",
    "set_leading",
    "add_contents_field",
    "add_internal_link",
    "bookmark",
    "enable_hyphenation",
    "safe_anchor",
    "set_kerning",
    "start_on_recto",
    "update_fields_on_open",
]
