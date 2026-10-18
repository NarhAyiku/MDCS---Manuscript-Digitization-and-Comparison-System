"""A page's reading as ALTO, and a batch as METS, for a repository.

A library that takes a digitised book wants the text of each page as
*ALTO* — the Library of Congress's XML for "analyzed layout and text":
every block, line and word of the page with the rectangle of the
photograph it was read from — and a *METS* file naming the files of the
item and how they hang together: which photograph, which ALTO and which
PDF belong to which page, with the item's description as MODS
(``docs/SCOUT_PDF_DEPOSIT.md`` §3).

The coordinates are in the photograph's own pixel frame: the reader's
block boxes and the measured line boxes (``mdcs.line_geometry``) are
fractions of the prepared image, which shows the same frame as the
photograph turned the way its camera recorded it, so they are multiplied
by the photograph's pixel size and nothing else. A word's box is its
share of the line's width by character count — the lines are measured on
the photograph, the words are not — so the boxes are placement, not
measurement, and ``WC`` (word confidence) is never written: the reading
has no per-word confidence that would mean anything.

Two ALTO versions are written. 4.4 is current (BCP 47 language tags,
``pixel`` units). 3.1 is what the NDNP profile accepts (ISO 639-2 language
codes, ``inch1200`` units when the dpi is known); the version is a switch
so a batch can be delivered either way. Both are validated against the
schemas vendored under ``assets/schemas/`` with ``lxml``, offline.

The METS written here is a plain one: a MODS ``dmdSec``, a ``fileSec``
with image, OCR and PDF groups, and a physical ``structMap`` of pages.
The full NDNP profile — MIX technical metadata and PREMIS events per file,
MODS per page, the issue-level ``mets:mets`` attributes — is a later step;
so is packing the photographs themselves, which the METS names but the
package does not carry, because the searchable PDF already holds them.
"""

from __future__ import annotations

import math
import re
import textwrap
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

from lxml import etree

from mdcs.layout import (
    _LINE_END_HYPHENS,
    LayoutBlock,
    LayoutDocument,
    LineBox,
    block_display_text,
    emphasised_runs,
)

if TYPE_CHECKING:
    from mdcs.deposit import DepositMetadata

ALTO_VERSIONS = ("4.4", "3.1")
ALTO_NAMESPACES = {
    "4.4": "http://www.loc.gov/standards/alto/ns-v4#",
    "3.1": "http://www.loc.gov/standards/alto/ns-v3#",
}
ALTO_SCHEMA_URLS = {
    "4.4": "http://www.loc.gov/standards/alto/v4/alto-4-4.xsd",
    "3.1": "http://www.loc.gov/standards/alto/v3/alto-3-1.xsd",
}
METS_NAMESPACE = "http://www.loc.gov/METS/"
METS_SCHEMA_URL = "http://www.loc.gov/standards/mets/mets.xsd"
MODS_NAMESPACE = "http://www.loc.gov/mods/v3"
XLINK_NAMESPACE = "http://www.w3.org/1999/xlink"
XSI_NAMESPACE = "http://www.w3.org/2001/XMLSchema-instance"

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "assets" / "schemas"
#: The ``schemaLocation`` URLs the vendored schemas import, and the file
#: here that answers each. The resolver never goes to the network.
_SCHEMA_FILES = {
    "http://www.loc.gov/standards/xlink/xlink.xsd": "xlink.xsd",
    "http://www.w3.org/1999/xlink.xsd": "xlink.xsd",
}

#: Languages as the batch's description names them (ISO 639-1 where one
#: exists, as DSpace's ``dc.language.iso`` is filled), to the ISO 639-2
#: code ALTO 3.1 under NDNP wants. Ghanaian languages first; a code not
#: listed is written as it was given.
ISO_639_2 = {
    "ak": "aka",
    "ee": "ewe",
    "gaa": "gaa",
    "tw": "twi",
    "fat": "fat",
    "ha": "hau",
    "dag": "dag",
    "en": "eng",
    "fr": "fra",
    "de": "deu",
    "la": "lat",
    "ar": "ara",
}
#: The way back, for a description that already uses three-letter codes.
BCP_47 = {three: two for two, three in ISO_639_2.items()}

#: How many printed lines a page is taken to carry when nothing measured
#: it: the pitch a block without printed lines is split into.
ASSUMED_LINES_PER_PAGE = 40
#: Block kinds whose label (a footnote's marker, a passage's heading) is
#: printed before the text and belongs in the first line.
LABELLED_KINDS = frozenset({"footnote", "special_passage"})


def alto_language(code: str | None, version: str) -> str | None:
    """The language code the ALTO version wants, or None for none."""
    code = (code or "").strip()
    if not code:
        return None
    lower = code.lower()
    if version == "3.1":
        return ISO_639_2.get(lower, lower)
    return BCP_47.get(lower, lower)


# --------------------------------------------------------------------------
# Placement in the pixel frame


@dataclass(frozen=True)
class _Box:
    x: int
    y: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.x + self.width

    @property
    def bottom(self) -> int:
        return self.y + self.height


def _pixel_box(
    x: float, y: float, width: float, height: float, image_width: int, image_height: int
) -> _Box:
    """A box of fractions as pixels, kept inside the image."""
    left = min(max(0, round(x * image_width)), max(0, image_width - 1))
    top = min(max(0, round(y * image_height)), max(0, image_height - 1))
    right = min(image_width, max(left + 1, round((x + width) * image_width)))
    bottom = min(image_height, max(top + 1, round((y + height) * image_height)))
    return _Box(left, top, max(1, right - left), max(1, bottom - top))


@dataclass(frozen=True)
class _Word:
    content: str
    box: _Box
    #: Set on a word broken at the line's end: the whole word, and whether
    #: this is its first or second part.
    whole: str | None = None
    part: int = 0
    bold: bool = False
    italic: bool = False


@dataclass(frozen=True)
class _Line:
    box: _Box
    words: list[_Word]
    hyphen: _Box | None = None


def _block_lines(block: LayoutBlock) -> list[str]:
    """The block's printed lines, with its label on the first; or, for a
    block that reported none, its text in one piece."""
    if block.lines:
        lines = [line.strip() for line in block.lines if line.strip()]
    else:
        lines = [block_display_text(block).strip()]
    if block.lines and block.kind in LABELLED_KINDS and block.label:
        lines[0] = f"{block.label} {lines[0]}".strip()
    return [line for line in lines if line]


def _wrapped(text: str, line_count: int) -> list[str]:
    """``text`` cut into about ``line_count`` wrapped-looking lines."""
    text = " ".join(text.split())
    if not text:
        return []
    width = max(8, math.ceil(len(text) / max(1, line_count)))
    return textwrap.wrap(text, width=width, break_long_words=False, break_on_hyphens=False) or [text]


def _line_boxes_from_geometry(
    boxes: Sequence[LineBox], image_width: int, image_height: int
) -> list[_Box]:
    return [_pixel_box(b.x, b.y, b.width, b.height, image_width, image_height) for b in boxes]


def _line_boxes_evenly(block_box: _Box, texts: Sequence[str]) -> list[_Box]:
    """Lines spaced evenly down the block's box, each as wide as its
    share of the longest line's characters."""
    count = len(texts)
    longest = max((len(t) for t in texts), default=1) or 1
    pitch = block_box.height / count
    result = []
    for index, text in enumerate(texts):
        top = block_box.y + round(index * pitch)
        bottom = block_box.y + round((index + 1) * pitch)
        width = max(1, round(block_box.width * min(1.0, len(text) / longest)))
        result.append(_Box(block_box.x, top, width, max(1, bottom - top)))
    return result


def _style_runs(text: str, block: LayoutBlock) -> list[tuple[int, int, bool, bool]]:
    runs = []
    cursor = 0
    for run in emphasised_runs(text, block.emphasis):
        runs.append((cursor, cursor + len(run.text), run.bold, run.italic))
        cursor += len(run.text)
    return runs


def _place_words(
    texts: Sequence[str], boxes: Sequence[_Box], block: LayoutBlock
) -> list[_Line]:
    """Every word of every line in its box: the line's width shared out by
    character count, the boxes laid end to end so none overlaps the next,
    and a word broken at a line's end joined to its other half."""
    styles = _style_runs(block.text, block)
    cursor = 0

    def style_of(content: str) -> tuple[bool, bool]:
        nonlocal cursor
        found = block.text.find(content, cursor)
        if found < 0:
            return (False, False)
        cursor = found + len(content)
        for start, end, bold, italic in styles:
            if start <= found < end:
                return (bold, italic)
        return (False, False)

    lines: list[_Line] = []
    carried: str | None = None  # the first half of a word broken at the line end
    for index, (text, box) in enumerate(zip(texts, boxes)):
        words = text.split()
        if not words:
            continue
        next_words = texts[index + 1].split() if index + 1 < len(texts) else []
        hyphenated = (
            bool(next_words)
            and words[-1][-1:] in _LINE_END_HYPHENS
            and len(words[-1]) > 1
            and next_words[0][:1].islower()
        )
        units = sum(len(word) for word in words) + (len(words) - 1)
        if hyphenated:
            units -= 1  # the hyphen takes its own box
        unit = box.width / max(1, units + (1 if hyphenated else 0))
        placed: list[_Word] = []
        edge = box.x
        consumed = 0
        hyphen_box: _Box | None = None
        for position, word in enumerate(words):
            content = word
            whole: str | None = None
            part = 0
            if hyphenated and position == len(words) - 1:
                content = word[:-1]
                whole = content + next_words[0]
                part = 1
            elif position == 0 and carried is not None:
                whole = carried + word
                part = 2
            start = max(edge, box.x + round(consumed * unit))
            consumed += len(content)
            end = max(start + 1, box.x + round(consumed * unit))
            end = min(end, box.right) if start < box.right else start + 1
            bold, italic = style_of(content)
            placed.append(
                _Word(content, _Box(start, box.y, end - start, box.height), whole, part, bold, italic)
            )
            edge = end
            consumed += 1  # the space, or the hyphen, after the word
        if hyphenated:
            width = max(1, min(round(unit), box.right - edge) if box.right > edge else 1)
            hyphen_box = _Box(edge, box.y, width, box.height)
        lines.append(_Line(box, placed, hyphen_box))
        carried = placed[-1].content if hyphenated else None
    return lines


def _placed_block(
    block: LayoutBlock,
    document: LayoutDocument,
    image_width: int,
    image_height: int,
) -> tuple[_Box, list[_Line]]:
    if block.bounding_box is not None:
        bb = block.bounding_box
        box = _pixel_box(bb.x, bb.y, bb.width, bb.height, image_width, image_height)
    else:
        # A block the reader did not place is still text of the page: it
        # is given the page, so every word keeps a box.
        box = _Box(0, 0, image_width, image_height)
    texts = _block_lines(block)
    measured = document.geometry.lines.get(block.id, []) if document.geometry else []
    if block.lines and measured and len(measured) == len(texts):
        boxes = _line_boxes_from_geometry(measured, image_width, image_height)
    else:
        if not block.lines and texts:
            pitch = document.geometry.pitch if document.geometry else None
            line_height = (pitch or 1.0 / ASSUMED_LINES_PER_PAGE) * image_height
            count = max(1, round(box.height / max(1.0, line_height)))
            texts = _wrapped(texts[0], count)
        boxes = _line_boxes_evenly(box, texts) if texts else []
    return box, _place_words(texts, boxes, block)


# --------------------------------------------------------------------------
# ALTO


def _ncname(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]", "_", value)
    return cleaned if re.match(r"[A-Za-z_]", cleaned) else f"b_{cleaned}"


def _included(document: LayoutDocument) -> list[LayoutBlock]:
    return [
        block
        for block in sorted(document.blocks, key=lambda item: (item.order, item.id))
        if (block.accepted or not block.reconstructed) and block.text.strip()
    ]


def alto_xml(
    document: LayoutDocument,
    *,
    image_name: str,
    image_width: int,
    image_height: int,
    version: str = "4.4",
    language: str | None = None,
    dpi: float | None = None,
    image_number: int = 1,
    printed_number: str | None = None,
) -> bytes:
    """One page's reading as ALTO, in the photograph's pixel frame.

    ``image_width`` and ``image_height`` are the photograph's pixels, turned
    the way its camera recorded it — the frame the block and line boxes
    are fractions of. Blocks become ``TextBlock``s in reading order, each
    printed line a ``TextLine`` placed from the measured geometry when it
    matches the lines (otherwise evenly down the block's box), each word
    a ``String``. A word broken at a line's end keeps its ``HYP`` and is
    joined to its other half through ``SUBS_CONTENT``. Reconstructed
    blocks the reviewer has not accepted are left out, as everywhere.

    ``version`` is ``"4.4"`` or ``"3.1"``; ``language`` the batch's code
    (converted for the version); ``dpi``, when known, switches the units
    to ``inch1200`` as NDNP wants, else everything is in pixels.
    """
    if version not in ALTO_VERSIONS:
        raise ValueError(f"ALTO version must be one of {ALTO_VERSIONS}, not {version!r}")
    if image_width < 1 or image_height < 1:
        raise ValueError("The image must have a positive size.")
    ns = ALTO_NAMESPACES[version]
    scale = 1200.0 / dpi if dpi else 1.0

    def px(value: int) -> str:
        return str(int(round(value * scale)))

    def el(parent, tag, **attributes):
        node = etree.SubElement(parent, f"{{{ns}}}{tag}")
        for key, value in attributes.items():
            if value is not None:
                node.set(key, str(value))
        return node

    def place(node, box: _Box) -> None:
        node.set("HPOS", px(box.x))
        node.set("VPOS", px(box.y))
        node.set("WIDTH", px(box.width))
        node.set("HEIGHT", px(box.height))

    root = etree.Element(
        f"{{{ns}}}alto",
        nsmap={None: ns, "xsi": XSI_NAMESPACE, "xlink": XLINK_NAMESPACE},
        attrib={f"{{{XSI_NAMESPACE}}}schemaLocation": f"{ns} {ALTO_SCHEMA_URLS[version]}"},
    )
    root.set("SCHEMAVERSION", version)
    description = el(root, "Description")
    el(description, "MeasurementUnit").text = "inch1200" if dpi else "pixel"
    source = el(description, "sourceImageInformation")
    el(source, "fileName").text = image_name
    step = f"Read by {document.provider} ({document.model}); edited in MDCS."
    if version == "3.1":
        processing = el(description, "OCRProcessing", ID="OCR1")
        processing_step = el(processing, "ocrProcessingStep")
        el(processing_step, "processingStepDescription").text = step
        software = el(processing_step, "processingSoftware")
        el(software, "softwareName").text = "MDCS"
    else:
        processing = el(description, "Processing", ID="OCR1")
        el(processing, "processingStepDescription").text = step
        software = el(processing, "processingSoftware")
        el(software, "softwareName").text = "MDCS"

    lang = alto_language(language, version)
    layout = el(root, "Layout")
    page = el(
        layout,
        "Page",
        ID=f"P{image_number}",
        PHYSICAL_IMG_NR=image_number,
        PRINTED_IMG_NR=printed_number or None,
        WIDTH=px(image_width),
        HEIGHT=px(image_height),
        PROCESSING="OCR1",
    )
    blocks = _included(document)
    if not blocks:
        return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)
    print_space = el(page, "PrintSpace", ID=f"PS{image_number}")
    place(print_space, _Box(0, 0, image_width, image_height))
    for index, block in enumerate(blocks, start=1):
        box, lines = _placed_block(block, document, image_width, image_height)
        if not lines:
            continue
        block_id = _ncname(f"B{image_number}_{block.id}")
        text_block = el(print_space, "TextBlock", ID=block_id, LANG=lang)
        place(text_block, box)
        for line_index, line in enumerate(lines, start=1):
            text_line = el(text_block, "TextLine", ID=f"{block_id}_L{line_index}")
            place(text_line, line.box)
            for word_index, word in enumerate(line.words, start=1):
                if word_index > 1:
                    previous = line.words[word_index - 2].box
                    sp = el(text_line, "SP")
                    sp.set("HPOS", px(previous.right))
                    sp.set("VPOS", px(line.box.y))
                    sp.set("WIDTH", px(max(0, word.box.x - previous.right)))
                style = " ".join(
                    name for name, on in (("bold", word.bold), ("italics", word.italic)) if on
                )
                string = el(
                    text_line,
                    "String",
                    ID=f"{block_id}_L{line_index}_S{word_index}",
                    CONTENT=word.content,
                    STYLE=style or None,
                    SUBS_TYPE=f"HypPart{word.part}" if word.part else None,
                    SUBS_CONTENT=word.whole,
                )
                place(string, word.box)
            if line.hyphen is not None:
                hyp = el(text_line, "HYP", CONTENT="-")
                place(hyp, line.hyphen)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)


# --------------------------------------------------------------------------
# METS


@dataclass(frozen=True)
class PageFiles:
    """The files of one page of the item, as the METS names them."""

    number: int  # 1-based, the page's place in the item and the PDF
    image: str  # the photograph's file name
    alto: str  # the ALTO file's name in the package
    label: str = ""  # the printed folio, when the page has one


_MIME_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".heic": "image/heic",
    ".heif": "image/heif",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
    ".xml": "text/xml",
}


def _mime(name: str) -> str:
    return _MIME_TYPES.get(Path(name).suffix.lower(), "application/octet-stream")


def _mods(metadata: "DepositMetadata"):
    """The description as MODS, for the ``dmdSec``."""

    def el(parent, tag, text=None, **attributes):
        node = etree.SubElement(parent, f"{{{MODS_NAMESPACE}}}{tag}", **attributes)
        if text is not None:
            node.text = text
        return node

    mods = etree.Element(f"{{{MODS_NAMESPACE}}}mods", nsmap={"mods": MODS_NAMESPACE})
    mods.set("version", "3.7")
    if metadata.title:
        el(el(mods, "titleInfo"), "title", metadata.title)
    for creator in metadata.creators:
        name = el(mods, "name")
        el(name, "namePart", creator)
        el(el(name, "role"), "roleTerm", "creator", type="text")
    el(mods, "typeOfResource", "text")
    if metadata.date_issued or metadata.publisher:
        origin = el(mods, "originInfo")
        if metadata.publisher:
            el(origin, "publisher", metadata.publisher)
        if metadata.date_issued:
            date = el(origin, "dateIssued", metadata.date_issued)
            if re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", metadata.date_issued):
                date.set("encoding", "w3cdtf")
    if metadata.language:
        el(el(mods, "language"), "languageTerm", metadata.language, type="code", authority="rfc5646")
    for subject in metadata.subjects:
        el(el(mods, "subject"), "topic", subject)
    if metadata.description:
        el(mods, "abstract", metadata.description)
    if metadata.identifier:
        el(mods, "identifier", metadata.identifier)
    if metadata.rights:
        el(mods, "accessCondition", metadata.rights, type="use and reproduction")
    if metadata.type:
        el(mods, "genre", metadata.type)
    return mods


def mets_xml(
    metadata: "DepositMetadata",
    pages: Sequence[PageFiles],
    *,
    batch_id: str,
    pdfs: Sequence[str] = (),
    created: datetime | None = None,
) -> bytes:
    """The item as METS: its description as MODS, its files in ``image``,
    ``ocr`` and ``pdf`` groups, and a physical map of its pages.

    ``pdfs`` names the item's PDF files (the searchable photographs first);
    they belong to the item as a whole, so the book's ``div`` points at
    them and each page's ``div`` at its photograph and its ALTO.
    """
    created = created or datetime.now(timezone.utc)
    ns = METS_NAMESPACE

    def el(parent, tag, **attributes):
        node = etree.SubElement(parent, f"{{{ns}}}{tag}")
        for key, value in attributes.items():
            if value is not None and value != "":
                node.set(key, str(value))
        return node

    root = etree.Element(
        f"{{{ns}}}mets",
        nsmap={"mets": ns, "mods": MODS_NAMESPACE, "xlink": XLINK_NAMESPACE, "xsi": XSI_NAMESPACE},
        attrib={f"{{{XSI_NAMESPACE}}}schemaLocation": f"{ns} {METS_SCHEMA_URL}"},
    )
    root.set("OBJID", batch_id)
    if metadata.title:
        root.set("LABEL", metadata.title)
    root.set("TYPE", "book")
    header = el(root, "metsHdr", CREATEDATE=created.replace(microsecond=0).isoformat())
    agent = el(header, "agent", ROLE="CREATOR", TYPE="OTHER", OTHERTYPE="SOFTWARE")
    el(agent, "name").text = "MDCS"

    dmd = el(root, "dmdSec", ID="DMD1")
    wrap = el(dmd, "mdWrap", MDTYPE="MODS", MIMETYPE="text/xml")
    el(wrap, "xmlData").append(_mods(metadata))

    file_sec = el(root, "fileSec")
    images = el(file_sec, "fileGrp", USE="image")
    ocr = el(file_sec, "fileGrp", USE="ocr")
    pdf_group = el(file_sec, "fileGrp", USE="pdf")

    def add_file(group, file_id: str, name: str):
        node = el(group, "file", ID=file_id, MIMETYPE=_mime(name))
        locator = el(node, "FLocat", LOCTYPE="URL")
        locator.set(f"{{{XLINK_NAMESPACE}}}href", name)
        return node

    for page in pages:
        add_file(images, f"IMG{page.number:04d}", page.image)
        add_file(ocr, f"ALTO{page.number:04d}", page.alto)
    pdf_ids = []
    for index, name in enumerate(pdfs, start=1):
        pdf_ids.append(f"PDF{index}")
        add_file(pdf_group, pdf_ids[-1], name)

    struct = el(root, "structMap", TYPE="physical")
    book = el(struct, "div", TYPE="book", DMDID="DMD1", LABEL=metadata.title or None)
    for pdf_id in pdf_ids:
        el(book, "fptr", FILEID=pdf_id)
    for page in pages:
        div = el(
            book, "div", TYPE="page", ORDER=page.number, ORDERLABEL=page.label or None
        )
        el(div, "fptr", FILEID=f"IMG{page.number:04d}")
        el(div, "fptr", FILEID=f"ALTO{page.number:04d}")
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)


# --------------------------------------------------------------------------
# Validation against the vendored schemas


class _VendoredSchemas(etree.Resolver):
    """Answers the schemas' ``schemaLocation`` imports from ``assets/schemas``."""

    def resolve(self, url, pubid, context):
        name = _SCHEMA_FILES.get(url)
        if name is None:
            return None
        return self.resolve_filename(str(SCHEMA_DIR / name), context)


def _schema(file_name: str) -> etree.XMLSchema:
    parser = etree.XMLParser(no_network=True)
    parser.resolvers.add(_VendoredSchemas())
    return etree.XMLSchema(etree.parse(str(SCHEMA_DIR / file_name), parser))


@lru_cache(maxsize=None)
def alto_schema(version: str = "4.4") -> etree.XMLSchema:
    if version not in ALTO_VERSIONS:
        raise ValueError(f"ALTO version must be one of {ALTO_VERSIONS}, not {version!r}")
    return _schema(f"alto-{version.replace('.', '-')}.xsd")


@lru_cache(maxsize=None)
def mets_schema() -> etree.XMLSchema:
    return _schema("mets.xsd")


def validate_alto(xml: bytes, version: str = "4.4") -> list[str]:
    """The schema errors in an ALTO file; empty when it is valid."""
    schema = alto_schema(version)
    schema.validate(etree.fromstring(xml))
    return [str(error) for error in schema.error_log]


def validate_mets(xml: bytes) -> list[str]:
    """The schema errors in a METS file; empty when it is valid. The MODS
    inside it is checked for well-formedness only (``processContents``
    is lax and no MODS schema is vendored)."""
    schema = mets_schema()
    schema.validate(etree.fromstring(xml))
    return [str(error) for error in schema.error_log]


__all__ = [
    "ALTO_NAMESPACES",
    "ALTO_VERSIONS",
    "ISO_639_2",
    "METS_NAMESPACE",
    "MODS_NAMESPACE",
    "PageFiles",
    "SCHEMA_DIR",
    "alto_language",
    "alto_schema",
    "alto_xml",
    "mets_schema",
    "mets_xml",
    "validate_alto",
    "validate_mets",
]
