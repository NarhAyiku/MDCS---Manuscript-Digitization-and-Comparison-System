"""Read a library's ALTO OCR as the reference a page reading is scored against.

The Library of Congress delivers one ALTO v3 file per newspaper page
(SCOUT_FILM_NEWSPAPER §1): a ``Page`` whose ``WIDTH`` and ``HEIGHT`` are in
``inch1200`` units — twelve-hundredths of an inch — holding ``TextBlock``
elements, each a column of ``TextLine`` and ``String`` elements with the
word in ``CONTENT`` and the OCR engine's confidence in ``WC``. Positions are
turned into pixels of whatever image is in hand by scaling against that
image's size, since the same page is served at several resolutions.

The reference is silver, not gold: Tesseract's own reading, with a
confidence on each word. :func:`reference_words` keeps only the words the
engine was sure of, so a disagreement counts against the reading under
test and not against the reference's own mistakes. A word hyphenated
across two lines is kept once, as the whole word the ALTO records in
``SUBS_CONTENT``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

try:  # lxml parses the 800 KB files in a fraction of the time
    from lxml import etree as _etree

    _LXML = True
except ImportError:  # pragma: no cover - exercised where lxml is absent
    import xml.etree.ElementTree as _etree  # type: ignore[no-redef]

    _LXML = False


@dataclass(frozen=True)
class Box:
    """A rectangle in pixels of the reference image: left, top, width, height."""

    x: float
    y: float
    width: float
    height: float

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def bottom(self) -> float:
        return self.y + self.height

    @property
    def area(self) -> float:
        return max(0.0, self.width) * max(0.0, self.height)

    def intersection(self, other: "Box") -> float:
        left = max(self.x, other.x)
        top = max(self.y, other.y)
        right = min(self.right, other.right)
        bottom = min(self.bottom, other.bottom)
        if right <= left or bottom <= top:
            return 0.0
        return (right - left) * (bottom - top)

    def iou(self, other: "Box") -> float:
        shared = self.intersection(other)
        union = self.area + other.area - shared
        return shared / union if union > 0 else 0.0

    def as_fractions(self, width: float, height: float) -> "Box":
        """The same box as fractions of an image of ``width`` × ``height``."""
        return Box(self.x / width, self.y / height, self.width / width, self.height / height)


@dataclass(frozen=True)
class ReferenceWord:
    text: str
    confidence: float
    box: Box
    #: "HypPart1" / "HypPart2" when the word is half of a hyphenated word.
    hyphen_part: str | None = None
    #: The whole word, when this is the first half of a hyphenated one.
    whole: str | None = None


@dataclass
class ReferenceBlock:
    id: str
    box: Box
    words: list[ReferenceWord] = field(default_factory=list)

    def text(self, min_confidence: float = 0.0) -> str:
        return " ".join(block_words(self.words, min_confidence))

    @property
    def mean_confidence(self) -> float:
        if not self.words:
            return 0.0
        return sum(word.confidence for word in self.words) / len(self.words)


@dataclass
class AltoReference:
    alto_width: float
    alto_height: float
    image_width: int
    image_height: int
    blocks: list[ReferenceBlock] = field(default_factory=list)

    @property
    def scale(self) -> float:
        """Pixels per ALTO unit, from the image's width against the Page's."""
        return self.image_width / self.alto_width if self.alto_width else 1.0

    @property
    def words(self) -> list[ReferenceWord]:
        return [word for block in self.blocks for word in block.words]


def block_words(words: list[ReferenceWord], min_confidence: float = 0.0) -> Iterator[str]:
    """The block's words as whole words, hyphenation undone.

    The second half of a hyphenated word is skipped; the first half yields
    the whole word the ALTO recorded for it. A half whose other half is
    missing is yielded as printed.
    """
    for word in words:
        if word.confidence < min_confidence:
            continue
        if word.hyphen_part == "HypPart1" and word.whole:
            yield word.whole
        elif word.hyphen_part == "HypPart2":
            continue
        elif word.text:
            yield word.text


def _local(tag: Any) -> str:
    tag = str(tag)
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _float(element: Any, name: str, default: float = 0.0) -> float:
    value = element.get(name)
    if value in (None, ""):
        return default
    try:
        return float(value)
    except ValueError:
        return default


def _parse(source: str | bytes | Path) -> Any:
    if isinstance(source, Path):
        data = source.read_bytes()
    elif isinstance(source, str) and not source.lstrip().startswith("<"):
        data = Path(source).read_bytes()
    elif isinstance(source, str):
        data = source.encode("utf-8")
    else:
        data = source
    if _LXML:
        parser = _etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)
        return _etree.fromstring(data, parser)
    return _etree.fromstring(data)


def parse_alto(
    source: str | bytes | Path, image_size: tuple[int, int]
) -> AltoReference:
    """The TextBlocks of an ALTO file, positioned in pixels of an image of
    ``image_size`` (width, height) showing the same page.

    ``source`` is a path, the XML text, or the XML bytes. Blocks keep the
    document's own order; a TextBlock without a Page to scale against is
    taken at its own units.
    """
    root = _parse(source)
    page = next((el for el in root.iter() if _local(el.tag) == "Page"), None)
    alto_width = _float(page, "WIDTH") if page is not None else 0.0
    alto_height = _float(page, "HEIGHT") if page is not None else 0.0
    image_width, image_height = int(image_size[0]), int(image_size[1])
    scale = image_width / alto_width if alto_width else 1.0

    def box_of(element: Any) -> Box:
        return Box(
            _float(element, "HPOS") * scale,
            _float(element, "VPOS") * scale,
            _float(element, "WIDTH") * scale,
            _float(element, "HEIGHT") * scale,
        )

    blocks: list[ReferenceBlock] = []
    for index, element in enumerate(el for el in root.iter() if _local(el.tag) == "TextBlock"):
        block = ReferenceBlock(element.get("ID") or f"block_{index}", box_of(element))
        for string in (el for el in element.iter() if _local(el.tag) == "String"):
            block.words.append(
                ReferenceWord(
                    text=string.get("CONTENT") or "",
                    confidence=_float(string, "WC", 0.0),
                    box=box_of(string),
                    hyphen_part=string.get("SUBS_TYPE") or None,
                    whole=string.get("SUBS_CONTENT") or None,
                )
            )
        blocks.append(block)
    return AltoReference(alto_width, alto_height, image_width, image_height, blocks)


def reference_words(alto: AltoReference, min_wc: float = 0.9) -> list[str]:
    """The reference's words the engine was at least ``min_wc`` sure of,
    in the order they appear, hyphenation undone."""
    return [word for block in alto.blocks for word in block_words(block.words, min_wc)]


def reference_text(alto: AltoReference, min_wc: float = 0.0) -> str:
    """The whole page as text, one block per paragraph."""
    return "\n\n".join(
        text for text in (block.text(min_wc) for block in alto.blocks) if text
    )


__all__ = [
    "AltoReference",
    "Box",
    "ReferenceBlock",
    "ReferenceWord",
    "block_words",
    "parse_alto",
    "reference_text",
    "reference_words",
]
