"""Set each page of a book the way its photograph shows it.

The reader returns, for every block on a page, a bounding box in units of
the photograph (0..1 of its width and height), an alignment, a first-line
indent and the fragments printed in italic or bold. This module turns those
observations into a page plan the Word and PDF exports both follow, so the
finished page keeps the photograph's spacing, its relative type sizes, its
alignment and its emphasis — one photographed page per output page, and
nothing on the page that the photograph does not show.

Two ideas keep it honest and steady:

- **The book's type is one size.** A photographed paragraph fixes the size
  its words were set in, but every box carries a little noise. So the body
  size is the one at which the book's paragraphs *agree* on a single line
  pitch — the size whose line counts, box by box, divide the box heights
  most evenly — and the leading, the text block's foot and the lines a full
  page carries are read off the fullest pages, not guessed per block.
  Headings take their size from their own width. A page then reads like
  its neighbours, which is what a printed book does.
- **Positions are anchored, not trusted blindly.** Photographs are framed
  differently from one sheet to the next, so a block's top is taken relative
  to the page's own first block, scaled by the page's own text width, and a
  block is never allowed to start above the one before it. White space the
  original leaves — before a heading, above a signature — survives; a
  camera's framing does not move the text.

Everything here is pure: it measures text through a caller-supplied
function and never touches reportlab or python-docx, so it can be tested
against numbers and reused by any renderer.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Mapping, Sequence

from mdcs.complete_book import (
    CHAPTER,
    PARAGRAPH,
    SECTION,
    SPECIAL,
    BookDraft,
    BookPageEntry,
    PageItem,
)
from mdcs.layout import TextRun, emphasised_runs

#: ``measure(text, size, bold, italic)`` → width in points.
Measurer = Callable[[str, float, bool, bool], float]

INCH = 72.0
#: Photographs of pages are portrait phone frames unless told otherwise.
#: The cloud path does not store the photograph's dimensions, so this is
#: what a book is set to there; the real sourcebook's pages are 3000 × 4000
#: (measured 2026-10-01), so for it the assumption is exact.
DEFAULT_ASPECT = 4 / 3
#: The finished page keeps the photograph's proportions: 6¾ × 9 in at 4:3.
PAGE_WIDTH = 6.75 * INCH
MIN_MARGIN = 0.5 * INCH
#: The foot of a book with no full pages to read it off. A book that has
#: them gets the foot its photographs show, between these bounds: the
#: lower one is what the Word edition's footer strip needs (0.3 in footer
#: distance plus one line of folio — below it Word pushes the text up and
#: a full page spills), the upper one keeps a loosely boxed book readable.
BOTTOM_MARGIN = 0.6 * INCH
MIN_BOTTOM = 0.5 * INCH
MAX_BOTTOM = 1.25 * INCH
#: What a book with no boxes at all is set in.
DEFAULT_BODY_SIZE = 10.5
DEFAULT_LEADING_RATIO = 1.25
DEFAULT_BODY_TOP = 1.0 * INCH
SIZE_FLOOR = 6.5
SIZE_CEILING = 16.0
#: How much bigger than the body a heading or a passage may be set when its
#: size comes from its own box — and, when it has no box, how much bigger
#: each heading role is by convention.
HEADING_RANGE = (1.0, 2.4)
RUNNING_HEAD_RANGE = (0.7, 1.1)
#: The gap between a folio and the running head that shares its line.
FOLIO_GAP_EM = 1.6
HEADING_SCALE = {"title": 1.6, "chapter": 1.4, "section": 1.15}
#: Paragraphs shorter than this are too small to fix a type size reliably.
FIT_MIN_WORDS = 25
#: A reader's box traces the ink of a paragraph: from the first line's
#: ascenders to the last line's descenders. That is a third of a line
#: short of ``lines × pitch`` (measured on the real sourcebook: boxes of
#: 2, 7, 12, 8 and 3 lines came to 1.8, 6.7, 11.6, 7.5 and 2.7 pitches).
BOX_LINE_SLACK = 0.33
#: Fewer paragraphs than this cannot say which size they agree on; the
#: body is then sized the old way, by the largest size that fits each box.
AGREEMENT_MIN_PARAGRAPHS = 12
#: Liberation Serif's x-height as a fraction of its em (459/1000, measured
#: on the vendored face). A photographed x-height in points over this is
#: the size the book is set in, which is the measurement that replaces
#: fitting words into boxes once the pages carry line geometry.
X_HEIGHT_EM = 0.459
#: Fewer measured lines than this, across the book, and the x-heights are
#: not trusted to size it; the boxes are used instead.
MIN_GEOMETRY_LINES = 8
#: A measured line at least this share as wide as its block's widest line
#: was set full measure, and is justified to its own width.
FULL_LINE_SHARE = 0.9

#: A page whose widest body paragraph is narrower than this share of the
#: book's column is scaled to the column, not to its own lines (EL-177).
SHORT_PAGE_SHARE = 0.6
#: More than this many are strided through evenly: a thousand paragraphs
#: spread over a book settle its size as surely as every one, in a third
#: of the time (2,485 paragraphs took 6 s a plan; each edition plans once).
AGREEMENT_MAX_PARAGRAPHS = 1000
#: Sizes whose spread of pitches is within this of the tightest are all
#: "agreed"; the largest of them is taken. The minimum is a shallow one —
#: on the real sourcebook 10.5 and 10.75 pt lay within 2% of each other
#: whichever paragraphs were sampled — and a photograph's hyphenated,
#: justified lines carry more than an unhyphenated setting does at the
#: same size, so the smaller sizes only look tighter.
AGREEMENT_TOLERANCE = 1.15
SIZE_STEP = 0.25
#: Leading over size, for a book that reads like a book.
LEADING_RANGE = (1.1, 1.45)
#: A page that carries fewer lines than this is not a full page, and says
#: nothing about where the text block's foot is.
FULL_PAGE_MIN_LINES = 20
#: A heading's width fixes its size only when the heading is long enough
#: for the box's slack to be small beside it: readers draw a short block's
#: box a third too wide, and "K.K." would come out half as big again.
WIDTH_FIT_MIN_CHARACTERS = 12
#: A block that starts within this share of the measure from the left edge
#: is flush left: camera drift moves boxes a few points, indents do not.
FLUSH_TOLERANCE = 0.05
#: A measured line starting within this share of its block's width from
#: the block's left edge is set flush: the photograph's lines are read a
#: pixel or two apart, a first-line indent is a tenth of the measure.
LINE_FLUSH_TOLERANCE = 0.015
#: How far, as a share of the block's pitch, a measured baseline may
#: stand off the block's own grid of baselines before it is held to it.
BASELINE_GRID_TOLERANCE = 0.04
#: A measured baseline this close to a later rung of its block's grid is
#: taken to stand on it: the original left a blank line.
BLANK_LINE_TOLERANCE = 0.15
#: How far the first block of a page may be squeezed towards the top and
#: its gaps closed before the type itself is touched, and how far the type
#: may then be reduced, when a page would otherwise run onto a second one.
SQUEEZE_STEPS: tuple[tuple[float, float, float], ...] = (
    (1.0, 1.0, 1.0),
    (0.75, 1.0, 1.0),
    (0.5, 1.0, 1.0),
    (0.25, 1.0, 1.0),
    (0.0, 1.0, 1.0),
    (0.0, 0.94, 1.0),
    (0.0, 0.9, 0.96),
    (0.0, 0.88, 0.92),
)
#: A heading that opens a chapter may sit this far down the page at most.
MAX_OPENING_DROP = 0.3
FOLIO_POSITIONS = (
    "top_left",
    "top_center",
    "top_right",
    "bottom_left",
    "bottom_center",
    "bottom_right",
)
DEFAULT_FOLIO_POSITION = "bottom_center"

KIND_HEADING = "heading"
KIND_PARAGRAPH = "paragraph"
KIND_SPECIAL = "special"


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def _weighted_median(pairs: Sequence[tuple[float, float]]) -> float:
    """The median of values weighted by the second element of each pair."""
    ordered = sorted(pairs)
    total = sum(weight for _, weight in ordered)
    running = 0.0
    for value, weight in ordered:
        running += weight
        if running >= total / 2:
            return value
    return ordered[-1][0]


@dataclass(frozen=True)
class BookMetrics:
    """The dimensions one book is set to, derived once from its pages."""

    page_width: float
    page_height: float
    left: float  # left edge of the text block, from the page edge
    measure: float  # width of the text block
    body_top: float  # top of an ordinary page's first line, from the top
    bottom: float  # bottom margin
    body_size: float
    leading: float
    aspect: float  # photograph height / width
    body_left_units: float
    body_width_units: float
    first_top_units: float
    from_boxes: bool  # False when the book carried no boxes at all
    #: The line pitch the photographs show, in points of the finished page,
    #: and the lines a full page of the original carries. The leading is
    #: the pitch unless that many lines will not fit the text block, in
    #: which case it is tightened just enough that they do.
    pitch: float = 0.0
    lines_per_page: int = 0
    #: True when the body size and pitch were read off measured lines
    #: (x-height and baseline pitch) rather than fitted to boxes.
    from_geometry: bool = False

    @property
    def right(self) -> float:
        return self.left + self.measure

    @property
    def text_height(self) -> float:
        return self.page_height - self.body_top - self.bottom

    @property
    def leading_ratio(self) -> float:
        return self.leading / self.body_size


@dataclass
class PlacedLine:
    """One printed line, set where the photograph has it.

    ``x`` is from the block's left edge, ``baseline`` from the block's top,
    both in points; ``width`` is the line's measured width, which a line
    set full measure (``justify``) is spread to by word spacing, and which
    a line the face sets wider than the original is condensed to.
    """

    runs: list[TextRun]
    x: float
    baseline: float
    width: float
    justify: bool

    @property
    def text(self) -> str:
        return "".join(run.text for run in self.runs)


@dataclass
class PlacedBlock:
    """One block, sized and placed on the finished page."""

    item: PageItem
    kind: str  # KIND_HEADING | KIND_PARAGRAPH | KIND_SPECIAL
    x: float  # from the text block's left edge
    width: float
    top: float  # from the page's top edge
    height: float
    size: float
    leading: float
    align: str  # left | center | right | justify
    first_indent: float
    runs: list[TextRun]
    bold: bool = False  # block-wide, on top of the runs' own emphasis
    italic: bool = False
    lines: int = 1
    #: Set when the block is an index (EL-137): each printed line with its
    #: level and page numbers. The renderers then set these lines — indent,
    #: entry, dot leader, numbers flush right — instead of ``runs``, and
    #: ``lines`` counts what they take, so the page plan stays honest.
    index: list[IndexLine] | None = None
    #: Set when the block is set line for line: each printed line with its
    #: place, from the photograph's measured geometry. The renderers then
    #: draw these lines at their baselines instead of flowing ``runs``.
    printed: list[PlacedLine] | None = None
    #: A running head only: how far (points) left of the margin the folio
    #: that shares its line hangs, 0 when the folio sits at the margin and
    #: the head starts after it (EL-190).
    folio_hang: float = 0.0

    @property
    def index_step(self) -> float:
        """One index level's indent, in points."""
        return round(INDEX_LEVEL_EM * self.size, 2)

    @property
    def bottom(self) -> float:
        return self.top + self.height

    @property
    def text(self) -> str:
        return self.item.text


@dataclass
class PageLayout:
    """Every block of one page, placed; plus the furniture the page prints."""

    metrics: BookMetrics
    blocks: list[PlacedBlock] = field(default_factory=list)
    running_header: PlacedBlock | None = None
    folio_position: str = DEFAULT_FOLIO_POSITION
    footnotes: list[PlacedBlock] = field(default_factory=list)
    footnote_rule_top: float | None = None
    fits: bool = True
    #: (gap, leading, size) factors this page needed to stay one page.
    squeeze: tuple[float, float, float] = (1.0, 1.0, 1.0)

    @property
    def bottom(self) -> float:
        tops = [block.bottom for block in self.blocks] + [
            note.bottom for note in self.footnotes
        ]
        return max(tops) if tops else self.metrics.body_top


# --------------------------------------------------------------------------
# Measuring


#: Passage types whose lines are prose: the reader's line breaks in them
#: are the photograph's line endings, not the author's.
_PROSE_PASSAGES = frozenset({"block_quote"})

#: A line that keeps its own line even inside prose: a numbered or lettered
#: item — (1), (a), (iv), 1., a) — or a bulleted one. These are where a
#: statute or a pleading starts a new sub-paragraph, and running them
#: together would read as one sentence.
_KEEPS_ITS_LINE = re.compile(
    r"^\s*(?:\(\s*[0-9]{1,3}\s*\)|\(\s*[a-z]{1,4}\s*\)|[0-9]{1,3}[.)]|[•*\-–—])\s*",
    re.IGNORECASE,
)


def flowed_text(item: PageItem) -> str:
    """The item's text with the photograph's line endings made soft.

    The reader transcribes a block quotation line by line, so its text
    carries a break wherever the printed line ended. Those breaks are
    evidence of the original's measure, not of its wording: set in a
    column of a different width — every output column is — honouring each
    one as a hard break leaves a stub of two words on a line of its own,
    then a full line, then another stub. On the real sourcebook that was
    every quotation ("…at the two meetings were fair / comments on matters
    of public interest…"). A typesetter reflows prose to the measure and
    keeps a hard break only where the author put one: a new numbered or
    lettered item, a line that introduces one with a colon, or a blank
    line between paragraphs. Verse, drum poetry and lists keep every
    line, because there the break is the text.

    A break that goes becomes one space, so the text keeps its length and
    every emphasis span still points at the same characters.
    """
    if (
        item.kind != SPECIAL
        or (item.role or "") not in _PROSE_PASSAGES
        or "\n" not in item.text
    ):
        return item.text
    lines = item.text.split("\n")
    pieces = [lines[0]]
    for previous, line in zip(lines, lines[1:]):
        keeps = (
            not previous.strip()
            or not line.strip()
            or previous.rstrip().endswith(":")
            or _KEEPS_ITS_LINE.match(line) is not None
        )
        pieces.append(("\n" if keeps else " ") + line)
    return "".join(pieces)


def flowed_item(item: PageItem) -> PageItem:
    """``item`` with its prose line endings made soft, or itself."""
    text = flowed_text(item)
    return item if text is item.text else replace(item, text=text)


# --------------------------------------------------------------------------
# Index lines (EL-137)
#
# An index page — the Index of Subjects, the Alphabetical and Chronological
# Indexes of Cases, a photographed contents page — is not prose and not a
# plain list. Each printed line is an entry at an indent level, a dot leader
# and the page numbers set flush right; a main heading stands on a line of
# its own above its sub-entries. The reader carries such a page as
# ``special_passage`` role ``list`` blocks (sometimes as one-line body
# paragraphs), one printed line per "\n", the indent as leading spaces and
# the dots and numbers inside the text; the main heading goes in the
# block's ``label``. Set as a list, all of that was lost on the real
# sourcebook (owner's review 2026-10-07, Part I folio 731): the label was
# glued to the first sub-entry ("Act of Parliament Invalidity of") because
# the flow joins label and text with a space and strips the text, the
# Paragraph renderer collapsed the leading spaces so the 2–3 levels went
# flat, and the numbers sat after ragged runs of the reader's dots instead
# of at the right margin. The lines below are what the editions set
# instead: an indent per level, the entry, a leader to the margin, the
# numbers flush right — and in Word a right tab stop with a dot leader, so
# the owner can edit an entry and the numbers stay put.
#
# Recognition is keyed on the shape of the lines, never on a page's name:
# continuation pages carry no "Index" heading at all.

#: The page numbers an index line ends with: arabic or lower-case roman,
#: lists of them ("114,647", "223, 230, 249", "414,420,458,&466") and
#: ranges. Upper case is left out on purpose: a list of signatories on the
#: real sourcebook (Part I sheet 307) ends "(mkd) … ..  ..  X", the mark of
#: a man who signed with a cross, and that is no folio.
_INDEX_PAGES = r"(?P<pages>[0-9ivxlc]+(?:[ \t]*[,&–-][ \t]*&?[ \t]*[0-9ivxlc]+)*)"

#: An entry, a leader — three or more dots, an ellipsis character, or
#: spaced dots after whitespace — and the numbers. A leader must start
#: with whitespace or three dots together, so the full stop of "Ors." stays
#: with the entry rather than being taken for the first dot of the leader.
INDEX_LEADER_LINE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<text>.*?)"
    r"(?:[ \t]*(?:\.{3,}|…)|[ \t]+[.…·])[.…· \t]*"
    + _INDEX_PAGES
    + r"[ \t]*$"
)

#: The same line after the reader collapsed its leader to a space
#: ("Kwow Mensah v Ambah Kitsi 111"). Only arabic numbers: a lone roman
#: "i" or "c" at a line's end is a word far more often than a folio.
_COLLAPSED_INDEX_LINE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<text>.*?\S)[ \t]+"
    r"(?P<pages>[0-9]{1,4}(?:[ \t]*,[ \t]*[0-9]{1,4})*)[ \t]*$"
)

#: How many lines must end in page numbers, and what share of the block,
#: before a list whose leaders were collapsed is read as an index. Three
#: lines in five keeps a short numbered schedule ("Act 1960 ... section 12")
#: from being mistaken for one; a run of years is excluded outright.
_COLLAPSED_MIN_LINES = 3
_COLLAPSED_MIN_SHARE = 0.6

#: One indent level, in ems of the block's type: what the photograph of
#: folio 731 shows between "Act of Parliament", "Invalidity of" and
#: "Consequential invalidity…".
INDEX_LEVEL_EM = 1.5
#: Room kept between an entry and its page numbers for at least a short
#: leader, in ems.
INDEX_LEADER_MIN_EM = 1.5
#: How narrow an index entry may be set, as a share of its natural width,
#: to keep to the one line the original printed it on; narrower than this
#: it wraps instead.
INDEX_CONDENSE_FLOOR = 0.8
#: A paragraph longer than this is prose even on an index page.
_INDEX_HEADING_MAX_CHARACTERS = 120
#: Leading spaces this close together are one level: a reader's count of
#: an indent drifts by a space from one line to the next.
_INDENT_CLUSTER = 1
#: A label this short is a letter head — the "A", "B", "C" over an
#: alphabetical index — which the book centres over the column with the
#: entries flush at the column's left edge (Part II sheet 11, EL-183).
INDEX_LETTER_HEAD_MAX_CHARACTERS = 2
#: A measured heading whose centre is within this share of the column's
#: width of the column's centre was centred over it.
_HEAD_CENTRE_SHARE = 0.1
#: Entries that start this share of the column's width right of their
#: heading are indented under it; nearer than this they are flush with it
#: (half an index level on the sourcebook's measure).
_HEAD_INDENT_SHARE = 0.025


@dataclass(frozen=True)
class IndexLine:
    """One printed line of an index page.

    ``pages`` is None for a line that carries no numbers: a heading (when
    deeper lines follow) or the first half of a wrapped entry. ``runs`` are
    the entry's own emphasis; ``bold`` applies on top of them.
    """

    level: int
    text: str
    pages: str | None = None
    heading: bool = False
    bold: bool = False
    runs: tuple[TextRun, ...] = ()
    #: Set centred over the index's column, as the book sets a letter head.
    centred: bool = False


def _is_year_list(pages: Sequence[str]) -> bool:
    numbers = [int(n) for value in pages for n in re.findall(r"[0-9]+", value)]
    return bool(numbers) and all(1800 <= n <= 2099 for n in numbers)


def _parsed_index_lines(
    lines: Sequence[str], *, page_is_index: bool = False
) -> list[tuple[int, str, str | None]] | None:
    """``(leading spaces, entry, pages)`` per line when the lines are an
    index, or None.

    Leader lines decide it: one is enough, because nothing else in a book
    ends in a run of dots and a number. Without any, the collapsed shape is
    accepted only for a block most of whose lines end in numbers and none
    of which opens like a numbered or lettered item. On a page that is an
    index already (``page_is_index``) a short block needs only half its
    lines numbered: Part I's sheet 6 carries the letter L's two cases,
    leaders collapsed, between longer letters that qualify on their own.
    """
    strict = [INDEX_LEADER_LINE.match(line) for line in lines]
    if any(match is not None for match in strict):
        parsed: list[tuple[int, str, str | None]] = []
        for line, match in zip(lines, strict):
            if match is not None:
                parsed.append(
                    (
                        len(match["indent"].expandtabs(4)),
                        match["text"].strip(),
                        " ".join(match["pages"].split()),
                    )
                )
            else:
                stripped = line.lstrip(" \t")
                parsed.append(
                    (len(line[: len(line) - len(stripped)].expandtabs(4)), stripped.strip(), None)
                )
        return parsed
    nonblank = [line for line in lines if line.strip()]
    if not nonblank or any(_KEEPS_ITS_LINE.match(line) for line in nonblank):
        return None
    loose = [_COLLAPSED_INDEX_LINE.match(line) for line in lines]
    numbered = [match for match in loose if match is not None]
    minimum, share = (1, 0.5) if page_is_index else (
        _COLLAPSED_MIN_LINES,
        _COLLAPSED_MIN_SHARE,
    )
    if (
        len(numbered) < minimum
        or len(numbered) < share * len(nonblank)
        or _is_year_list([match["pages"] for match in numbered])
    ):
        return None
    parsed = []
    for line, match in zip(lines, loose):
        if match is not None:
            parsed.append(
                (len(match["indent"].expandtabs(4)), match["text"].strip(), match["pages"])
            )
        else:
            stripped = line.lstrip(" \t")
            parsed.append((len(line[: len(line) - len(stripped)].expandtabs(4)), stripped.strip(), None))
    return parsed


def _indent_levels(indents: Sequence[int]) -> dict[int, int]:
    """Each distinct count of leading spaces → its level, 0 for the least.

    Counts within ``_INDENT_CLUSTER`` of the one before are the same level.
    """
    levels: dict[int, int] = {}
    level = -1
    previous: int | None = None
    for indent in sorted(set(indents)):
        if previous is None or indent - previous > _INDENT_CLUSTER:
            level += 1
        levels[indent] = level
        previous = indent
    return levels


def _label_and_body(item: PageItem) -> tuple[str | None, str]:
    """The block's label and its own text, taken apart again.

    The flow joins a passage's label to its text with one space
    (``block_display_text``), which is how "Act of Parliament" came to sit
    on the line of "Invalidity of". The label is the index's main heading,
    so it is lifted back onto a line of its own, and the space the join
    added is dropped so the first line keeps its own indent.
    """
    label = (item.label or "").strip()
    text = item.text
    if label and text.startswith(label) and (
        len(text) == len(label) or text[len(label)] in " \t\n"
    ):
        rest = text[len(label):]
        if rest.startswith(" "):
            rest = rest[1:]
        return label, rest
    return None, text


def _label_bold(item: PageItem, label: str) -> bool:
    """Whether an index's main heading is set bold.

    The reading decides when it says: a span over the label's words. A
    reading made before prompt v7 says nothing about emphasis — it is told
    by its missing alignment, the same test the headings use — and there
    the label is bold, because that is how the book sets an index's main
    heading (photograph of Part I folio 731: "Act of Parliament",
    "Arbitration", … bold over plain sub-entries). Kept to the label: a
    sub-heading such as "Malice" is plain in the same photograph.
    """
    if item.emphasis:
        position = 0
        for run in emphasised_runs(item.text, item.emphasis):
            if position >= len(label):
                break
            if run.bold and run.text.strip():
                return True
            position += len(run.text)
        return False
    return item.alignment is None


def _measured_label_placement(
    item: PageItem,
    entries: Sequence[tuple[int, str, str | None]],
    levels: Mapping[int, int],
) -> tuple[bool, int] | None:
    """``(centred, offset)`` for the label as the photograph shows it, or
    None when the photograph does not show it.

    The measurement speaks only when it found one line more than the
    entries — the label's own line, first. Its box is then set against
    the column the entries' top-level boxes span: a heading whose centre
    is the column's, and which does not itself start at the column's
    edge, was centred; any other starts where it was measured, and the
    entries are indented under it only when they start a clear step to
    its right. Sheet 11's "B" and "F" were measured so; its "A" was not
    (twelve boxes for twelve entries), and the default decides there.
    """
    boxes = item.line_boxes or []
    if len(boxes) != len(entries) + 1:
        return None
    head, rest = boxes[0], boxes[1:]
    lefts = [
        float(box.x)
        for box, (indent, _, _) in zip(rest, entries)
        if levels[indent] == 0
    ]
    rights = [float(box.x) + float(box.width) for box in rest]
    if not lefts or not rights:
        return None
    left, right = _median(lefts), _median(rights)
    width = right - left
    if width <= 0:
        return None
    head_left = float(head.x)
    head_centre = head_left + float(head.width) / 2
    if (
        abs(head_centre - (left + right) / 2) <= _HEAD_CENTRE_SHARE * width
        and head_left - left > _HEAD_INDENT_SHARE * width
    ):
        return True, 0
    return False, (1 if left - head_left > _HEAD_INDENT_SHARE * width else 0)


def _label_placement(
    item: PageItem,
    label: str,
    entries: Sequence[tuple[int, str, str | None]],
    levels: Mapping[int, int],
) -> tuple[bool, int]:
    """Whether the label is centred over the column, and the level its
    entries are moved in by.

    The photograph decides when its measured lines show the label
    (:func:`_measured_label_placement`). Otherwise a letter head — a label
    of at most ``INDEX_LETTER_HEAD_MAX_CHARACTERS`` — is centred with its
    entries flush at the column's left edge, as the Alphabetical Index
    prints "A", "B", "C" (EL-183); a longer heading such as "Act of
    Parliament" stands flush left with its entries one level under it
    (Part I folio 731, EL-137).
    """
    measured = _measured_label_placement(item, entries, levels)
    if measured is not None:
        return measured
    if len(label) <= INDEX_LETTER_HEAD_MAX_CHARACTERS and " " not in label:
        return True, 0
    return False, 1


def index_lines(
    item: PageItem, *, page_is_index: bool = False
) -> list[IndexLine] | None:
    """The block set as index lines, or None when it is not an index.

    A set-off passage (any but a prose quotation) whose lines carry leaders
    is one; so is a single-line body paragraph that does — the reader
    sometimes boxes each line of an index page as its own paragraph (Part
    I's sheet 740), and then the first-line indent it reports is the line's
    level. On such a page (``page_is_index``, decided by the page's other
    blocks) a one-line paragraph without numbers is an index line too — a
    heading such as "Treason" or "Habeas Corpus" — so it takes its level
    from the same indent rather than from where its box happened to start.
    """
    if item.kind == SPECIAL and (item.role or "") not in _PROSE_PASSAGES:
        label, body = _label_and_body(item)
        lines = body.split("\n")
        parsed = _parsed_index_lines(lines, page_is_index=page_is_index)
        if parsed is None:
            return None
        nonblank = [entry for entry in parsed if entry[1] or entry[2]]
        levels = _indent_levels([indent for indent, _, _ in nonblank])
        centred, offset = (
            _label_placement(item, label, nonblank, levels) if label else (False, 0)
        )
        result: list[IndexLine] = []
        if label:
            result.append(
                IndexLine(
                    level=0,
                    text=label,
                    heading=True,
                    bold=_label_bold(item, label),
                    runs=tuple(emphasised_runs(label, item.emphasis)),
                    centred=centred,
                )
            )
        # The label's own emphasis stays on the label: the letter head "A",
        # read bold, also made the "A" of "Abadie v Quasie Oyam" bold on
        # every entry line under it (Volume Two (Part I), 2026-10-31).
        entry_emphasis = [
            span
            for span in item.emphasis or []
            if not label or " ".join(str(getattr(span, "text", "")).split()) != label
        ]
        for index, (indent, text, pages) in enumerate(nonblank):
            level = levels[indent] + offset
            following = nonblank[index + 1] if index + 1 < len(nonblank) else None
            heading = (
                pages is None
                and following is not None
                and levels[following[0]] + offset > level
            )
            result.append(
                IndexLine(
                    level=level,
                    text=text,
                    pages=pages,
                    heading=heading,
                    runs=tuple(emphasised_runs(text, entry_emphasis)),
                )
            )
        return result
    if item.kind == PARAGRAPH and "\n" not in item.text.strip():
        match = INDEX_LEADER_LINE.match(item.text.strip())
        if match is None:
            if not page_is_index or len(item.text) > _INDEX_HEADING_MAX_CHARACTERS:
                return None
            text = item.text.strip()
            return [
                IndexLine(
                    level=1 if item.first_line_indent else 0,
                    text=text,
                    runs=tuple(emphasised_runs(text, item.emphasis)),
                )
            ]
        text = match["text"].strip()
        return [
            IndexLine(
                level=1 if item.first_line_indent else 0,
                text=text,
                pages=" ".join(match["pages"].split()),
                runs=tuple(emphasised_runs(text, item.emphasis)),
            )
        ]
    return None


def index_line_reserve(pages: str | None, size: float, measure: Measurer) -> float:
    """The width an index line keeps clear at its right for its numbers
    and a short leader; nothing for a line without numbers."""
    if not pages:
        return 0.0
    return measure(pages, size, False, False) + INDEX_LEADER_MIN_EM * size


def index_line_column(
    line: IndexLine, size: float, width: float, measure: Measurer
) -> float:
    """The column an index entry is set in: the measure less its indent
    and the room its numbers and leader keep."""
    available = width - line.level * INDEX_LEVEL_EM * size - index_line_reserve(
        line.pages, size, measure
    )
    return max(available, 0.25 * width)


def index_line_condense(
    line: IndexLine, size: float, width: float, measure: Measurer
) -> float | None:
    """How far an entry is condensed to stay on its one printed line.

    Every index line the reader gives is one printed line of the original
    — a wrapped entry arrives as two lines, the second carrying the
    numbers. Where the face sets the entry wider than its column, so that
    it would wrap, the entry is condensed instead, down to
    ``INDEX_CONDENSE_FLOOR``; the owner's sourcebook put "… Ex parte Togbe
    Adzima IX" on one line and the finished page put "IX" on a line of
    its own (2026-10-21). Returns 1.0 when the entry fits as set, the
    factor when condensing keeps it on one line, and None when it would
    have to be condensed further than is legible and wraps after all.
    """
    if not line.text:
        return 1.0
    column = index_line_column(line, size, width, measure)
    natural = measure(" ".join(line.text.split()), size, line.bold, False)
    if natural <= column:
        return 1.0
    factor = column / natural
    if factor >= INDEX_CONDENSE_FLOOR:
        return round(factor, 4)
    return None


def index_line_count(
    line: IndexLine, size: float, width: float, measure: Measurer
) -> int:
    """The lines one index entry takes: one, condensed to fit if need be
    (:func:`index_line_condense`); only an entry too wide for that wraps,
    hanging under its own indent, in the column left of its numbers."""
    if not line.text:
        return 1
    if index_line_condense(line, size, width, measure) is not None:
        return 1
    return count_lines(
        line.text, size, index_line_column(line, size, width, measure), measure, bold=line.bold
    )


def count_lines(
    text: str,
    size: float,
    width: float,
    measure: Measurer,
    *,
    bold: bool = False,
    italic: bool = False,
    first_indent: float = 0.0,
) -> int:
    """How many lines ``text`` takes at ``size`` in a column ``width`` wide.

    Greedy word wrapping, the way both renderers wrap; a word wider than
    the column takes a line of its own; explicit newlines always break.
    """
    if width <= 0:
        return max(1, len(text.splitlines()) or 1)
    space = measure(" ", size, bold, italic)
    lines = 0
    for raw_line in text.split("\n"):
        words = raw_line.split()
        if not words:
            lines += 1
            continue
        available = width - (first_indent if lines == 0 else 0.0)
        current = 0.0
        lines += 1
        for word in words:
            word_width = measure(word, size, bold, italic)
            if current == 0.0:
                current = word_width
            elif current + space + word_width <= available:
                current += space + word_width
            else:
                lines += 1
                available = width
                current = word_width
    return max(1, lines)


def fit_size(
    text: str,
    box_width: float,
    box_height: float,
    measure: Measurer,
    *,
    bold: bool = False,
    italic: bool = False,
    leading_ratio: float = 1.2,
) -> tuple[float, float] | None:
    """The largest size at which ``text`` wraps into a box, and its leading.

    Returns ``(size, leading)`` with the leading read off the box — its
    height over the lines the text takes at that size — or None when even
    the smallest size will not fit.
    """
    if box_width <= 0 or box_height <= 0 or not text.strip():
        return None
    size = SIZE_CEILING
    while size >= SIZE_FLOOR:
        lines = count_lines(
            text, size, box_width, measure, bold=bold, italic=italic
        )
        if lines * leading_ratio * size <= box_height:
            return size, box_height / lines
        size -= 0.25
    return None


def width_fit_size(
    text: str,
    box_width: float,
    measure: Measurer,
    *,
    bold: bool = False,
    italic: bool = False,
) -> float | None:
    """The size at which the widest line of ``text`` spans ``box_width``."""
    widest = 0.0
    for line in text.split("\n"):
        line = " ".join(line.split())
        if line:
            widest = max(widest, measure(line, 1.0, bold, italic))
    if widest <= 0 or box_width <= 0:
        return None
    return box_width / widest


# --------------------------------------------------------------------------
# Book metrics


def _layout_pages(draft: BookDraft) -> list[BookPageEntry]:
    return [
        entry
        for entry in draft.included_entries
        if entry.has_reading
        and not entry.is_cover
        and not entry.is_blank
        and entry.items
    ]


def _body_paragraphs(entry: BookPageEntry) -> list[PageItem]:
    return [
        item
        for item in entry.items
        if item.kind == PARAGRAPH and item.box is not None
    ]


def derive_metrics(
    draft: BookDraft,
    measure: Measurer,
    *,
    aspect: float = DEFAULT_ASPECT,
) -> BookMetrics:
    """Read the book's text block, type size and leading off its pages."""
    page_width = PAGE_WIDTH
    page_height = page_width * aspect
    pages = _layout_pages(draft)
    widths: list[float] = []
    lefts: list[float] = []
    tops: list[float] = []
    for entry in pages:
        paragraphs = _body_paragraphs(entry)
        if paragraphs:
            widths.append(max(item.box[2] for item in paragraphs))
            lefts.append(min(item.box[0] for item in paragraphs))
        boxed = [item for item in entry.items if item.box is not None]
        if boxed:
            tops.append(min(item.box[1] for item in boxed))
    if not widths:
        measure_width = page_width - 2 * 0.9 * INCH
        return BookMetrics(
            page_width=page_width,
            page_height=page_height,
            left=0.9 * INCH,
            measure=measure_width,
            body_top=DEFAULT_BODY_TOP,
            bottom=BOTTOM_MARGIN,
            body_size=DEFAULT_BODY_SIZE,
            leading=DEFAULT_BODY_SIZE * DEFAULT_LEADING_RATIO,
            aspect=aspect,
            body_left_units=0.9 * INCH / page_width,
            body_width_units=measure_width / page_width,
            first_top_units=DEFAULT_BODY_TOP / page_height,
            from_boxes=False,
        )
    width_units = _median(widths)
    left_units = _median(lefts)
    top_units = _median(tops) if tops else DEFAULT_BODY_TOP / page_height
    measure_width = _clamp(
        width_units * page_width, 0.5 * page_width, page_width - 2 * MIN_MARGIN
    )
    left = _clamp(
        left_units * page_width, MIN_MARGIN, page_width - MIN_MARGIN - measure_width
    )
    body_top = _clamp(top_units * page_height, 0.5 * INCH, 1.8 * INCH)

    # Each page is scaled by its own body width, the way layout_page scales
    # it, so a sheet photographed from closer and one from further away
    # bear witness in the same points. Vertically the photograph is
    # ``aspect`` times as tall as it is wide.
    witnesses: list[_Witness] = []
    for entry in pages:
        paragraphs = _body_paragraphs(entry)
        if not paragraphs:
            continue
        scale = measure_width / max(max(item.box[2] for item in paragraphs), 1e-6)
        for item in paragraphs:
            words = len(item.text.split())
            if words < FIT_MIN_WORDS or item.box[2] <= 0 or item.box[3] <= 0:
                continue
            witnesses.append(
                _Witness(
                    text=item.text,
                    width=item.box[2] * scale,
                    height=item.box[3] * scale * aspect,
                    words=words,
                    indent=item.first_line_indent,
                )
            )
    agreed = (
        _agreed_size(witnesses, measure)
        if len(witnesses) >= AGREEMENT_MIN_PARAGRAPHS
        else None
    )
    if agreed is not None:
        body_size, pitch = agreed
    else:
        body_size = _fitted_size(witnesses, measure)
        pitch = _pitch_at(witnesses, body_size, measure)
    body_size = _clamp(body_size, SIZE_FLOOR, SIZE_CEILING)
    if pitch is None:
        pitch = body_size * DEFAULT_LEADING_RATIO
    pitch = _clamp(pitch, LEADING_RANGE[0] * body_size, LEADING_RANGE[1] * body_size)

    # Pages that carry measured lines say the size and the pitch outright:
    # the x-height of the small letters, and the distance from one
    # baseline to the next, in the same points the boxes bear witness in.
    # Those replace the fit, which could only ever say "a size at which
    # these words fill this box".
    from_geometry = False
    measured = _measured_type(pages, measure_width, aspect, measure)
    if measured is not None:
        geometry_size, geometry_pitch = measured
        body_size = _clamp(geometry_size, SIZE_FLOOR, SIZE_CEILING)
        if geometry_pitch is not None:
            pitch = _clamp(
                geometry_pitch, LEADING_RANGE[0] * body_size, LEADING_RANGE[1] * body_size
            )
        from_geometry = True

    # The foot of the text block, and the lines a full page carries, from
    # the fullest pages: where their lowest body block ends when their
    # first block sits at the book's body top, as layout_page will place it.
    bottom = BOTTOM_MARGIN
    lines_per_page = 0
    leading = pitch
    fullest = _fullest_pages(pages, measure_width, aspect, pitch, body_top)
    if fullest:
        foot = _median([foot for _, foot in fullest])
        bottom = _clamp(page_height - foot, MIN_BOTTOM, MAX_BOTTOM)
        lines_per_page = max(1, int(round((foot - body_top) / pitch + BOX_LINE_SLACK)))
        # The page cannot always hold the photograph's block and a margin
        # too: then the leading is tightened just enough that a full page
        # still carries every one of its lines.
        leading = _clamp(
            min(pitch, (page_height - bottom - body_top) / lines_per_page),
            LEADING_RANGE[0] * body_size,
            LEADING_RANGE[1] * body_size,
        )
    return BookMetrics(
        page_width=page_width,
        page_height=page_height,
        left=left,
        measure=measure_width,
        body_top=body_top,
        bottom=round(bottom, 2),
        body_size=round(body_size, 2),
        leading=round(leading, 2),
        aspect=aspect,
        body_left_units=left_units,
        body_width_units=width_units,
        first_top_units=top_units,
        from_boxes=True,
        pitch=round(pitch, 2),
        lines_per_page=lines_per_page,
        from_geometry=from_geometry,
    )


#: A measured line bears witness to the type size by its width only when
#: it carries at least this many words: a line of one or two words is as
#: wide as its word spacing happened to leave it.
MIN_WIDTH_WORDS = 4


def _measured_type(
    pages: Sequence[BookPageEntry],
    measure_width: float,
    aspect: float,
    measure: Measurer | None = None,
) -> tuple[float, float | None] | None:
    """The body size and baseline pitch the measured lines show, in points.

    Each page is scaled by its own body width, as the boxes are, so pages
    photographed from different distances agree. None when fewer than
    ``MIN_GEOMETRY_LINES`` lines were measured in the whole book.

    The size is the one at which the reader's words of a measured line
    are as wide as the line was measured — the size the finished line
    must be set at to sit on the photograph's line without condensing.
    Sizing by the x-height alone overshot it by a sixth on the owner's
    sourcebook (11.7 pt for a book typeset in 10 pt Times), so that
    every line set line for line was condensed to fit, and the words of
    an older reading could not be fitted to its lines at all (EL-175,
    2026-10-22). The x-height sizes a book whose lines carry no words.
    """
    x_heights: list[float] = []
    pitches: list[float] = []
    by_width: list[float] = []
    for entry in pages:
        paragraphs = _body_paragraphs(entry)
        if not paragraphs:
            continue
        scale = measure_width / max(max(item.box[2] for item in paragraphs), 1e-6)
        vscale = scale * aspect
        for item in entry.items:
            # Only a measurement the reader's own line count confirms bears
            # witness: on a stained or shadowed page the ink measurement
            # finds fewer, taller "lines" than were printed, and those
            # would size the book by the stains.
            if not item.line_for_line:
                continue
            boxes = item.line_boxes or []
            x_heights.extend(float(box.x_height) * vscale for box in boxes)
            for before, after in zip(boxes, boxes[1:]):
                step = (float(after.baseline) - float(before.baseline)) * vscale
                if step > 0:
                    pitches.append(step)
            if measure is None or _kind_of(item) != KIND_PARAGRAPH:
                continue
            for text, box in zip(item.lines or [], boxes):
                words = " ".join(text.split())
                if len(words.split()) < MIN_WIDTH_WORDS:
                    continue
                at_one_point = measure(words, 1.0, False, False)
                if at_one_point > 0:
                    by_width.append(float(box.width) * scale / at_one_point)
    if len(x_heights) < MIN_GEOMETRY_LINES:
        return None
    if len(by_width) >= MIN_GEOMETRY_LINES:
        size = _median(by_width)
    else:
        size = _median(x_heights) / X_HEIGHT_EM
    pitch = _median(pitches) if pitches else None
    return size, pitch


@dataclass(frozen=True)
class _Witness:
    """One body paragraph with its box, in points of the finished page."""

    text: str
    width: float
    height: float
    words: int
    indent: bool

    def lines(self, size: float, measure: Measurer) -> int:
        return count_lines(
            self.text,
            size,
            self.width,
            measure,
            first_indent=round(1.5 * size, 2) if self.indent else 0.0,
        )

    def pitch(self, lines: int) -> float:
        """The line pitch this box implies, were the text set on ``lines``."""
        return self.height / max(lines - BOX_LINE_SLACK, 0.5)


def _spread(pairs: Sequence[tuple[float, float]]) -> tuple[float, float]:
    """The weighted median of the values and their weighted spread about it."""
    centre = _weighted_median(pairs)
    return centre, _weighted_median([(abs(value - centre), weight) for value, weight in pairs])


def _agreed_size(
    witnesses: Sequence[_Witness], measure: Measurer
) -> tuple[float, float] | None:
    """The body size the paragraphs agree on, and the pitch they agree to.

    At the size the book was really set in, every paragraph's lines divide
    its box into the same pitch. Too large a size gives the long
    paragraphs an extra line and their pitch drops; too small takes one
    away and it rises; the spread of pitches across the book is least at
    the truth. The spread is a weighted median absolute deviation of the
    log pitch, so it does not care what the pitch is — nor, therefore,
    what the photograph's aspect was taken to be — only whether the
    paragraphs agree. Measured against the width fits of lines read off
    the real sourcebook's photographs, it lands within half a point.
    """
    stride = max(1, -(-len(witnesses) // AGREEMENT_MAX_PARAGRAPHS))
    witnesses = witnesses[::stride]
    candidates: list[tuple[float, float, float]] = []
    size = SIZE_CEILING
    while size >= SIZE_FLOOR - 1e-9:
        pairs = [
            (math.log(witness.pitch(witness.lines(size, measure))), float(witness.words))
            for witness in witnesses
        ]
        centre, spread = _spread(pairs)
        pitch = math.exp(centre)
        if LEADING_RANGE[0] <= pitch / size <= LEADING_RANGE[1]:
            candidates.append((spread, size, pitch))
        size -= SIZE_STEP
    if not candidates:
        return None
    tightest = min(spread for spread, _, _ in candidates)
    _, size, pitch = max(
        (candidate for candidate in candidates if candidate[0] <= tightest * AGREEMENT_TOLERANCE + 1e-9),
        key=lambda candidate: candidate[1],
    )
    return size, pitch


def _fitted_size(witnesses: Sequence[_Witness], measure: Measurer) -> float:
    """The old measure of a book too short to agree on a size: the weighted
    median of the largest size at which each paragraph fits its box."""
    fits: list[tuple[float, float]] = []
    for witness in witnesses:
        result = fit_size(witness.text, witness.width, witness.height, measure)
        if result is not None:
            fits.append((result[0], float(witness.words)))
    return _weighted_median(fits) if fits else DEFAULT_BODY_SIZE


def _pitch_at(
    witnesses: Sequence[_Witness], size: float, measure: Measurer
) -> float | None:
    """The weighted median pitch the boxes imply at ``size``."""
    pairs = [
        (witness.pitch(witness.lines(size, measure)), float(witness.words))
        for witness in witnesses
    ]
    return _weighted_median(pairs) if pairs else None


def _fullest_pages(
    pages: Sequence[BookPageEntry],
    measure_width: float,
    aspect: float,
    pitch: float,
    body_top: float,
) -> list[tuple[int, float]]:
    """``(lines, foot)`` of the pages that carry the most lines.

    A page's lines are what its boxes hold at the book's pitch; its foot
    is where its lowest body block ends once its first block is placed at
    the body top, in points of the finished page. The fullest tenth of
    the pages (and any within a line of them) speak for the text block;
    a page of fewer than FULL_PAGE_MIN_LINES lines never does.
    """
    measured: list[tuple[int, float]] = []
    for entry in pages:
        paragraphs = _body_paragraphs(entry)
        boxed = [item for item in entry.items if item.box is not None]
        if not paragraphs or not boxed:
            continue
        scale = measure_width / max(max(item.box[2] for item in paragraphs), 1e-6)
        vscale = scale * aspect
        lines = 0
        for item in boxed:
            if item.kind == PARAGRAPH:
                lines += _box_lines(item.box[3] * vscale, pitch)
            else:
                lines += item.text.count("\n") + 1
        first_top = min(item.box[1] for item in boxed)
        lowest = max(item.box[1] + item.box[3] for item in paragraphs)
        measured.append((lines, body_top + (lowest - first_top) * vscale))
    counts = sorted(lines for lines, _ in measured)
    if not counts:
        return []
    threshold = max(counts[int(0.9 * len(counts))] - 1, FULL_PAGE_MIN_LINES)
    return [(lines, foot) for lines, foot in measured if lines >= threshold]


def _box_lines(height: float, pitch: float) -> int:
    """How many lines a box ``height`` points tall holds at ``pitch``."""
    return max(1, int(round(height / max(pitch, 1e-6) + BOX_LINE_SLACK)))


# --------------------------------------------------------------------------
# One page


def _kind_of(item: PageItem) -> str:
    if item.kind in (CHAPTER, SECTION):
        return KIND_HEADING
    if item.kind == SPECIAL:
        return KIND_SPECIAL
    return KIND_PARAGRAPH


#: How close to a margin (a share of the page's width) a measured block's
#: edge must come to count as reaching it.
EDGE_SHARE = 0.03
#: How far from the page's centre a measured block's centre may sit and
#: still be a centred block.
CENTRE_SHARE = 0.04
#: How far it may sit when the reader saw it centred. Margin notes and
#: loose boxes pull a measured page's middle off its column: the centred
#: "The High Court" of Volume One sits 11% of the page from it, where the
#: indented "BE IT ENACTED", read as centred, sits 16% (2026-10-31).
READER_CENTRE_SHARE = 0.12
#: How much of the page's width a block must span to be a wide block,
#: never set right.
WIDE_SHARE = 0.75


def _alignment_from_edges(
    item: PageItem, page_left: float, page_width: float
) -> str | None:
    """Left, right or centre from the measured lines' edges; None when the
    block was not measured or its lines reach both margins."""
    boxes = item.line_boxes or []
    if not boxes or page_width <= 0:
        return None
    try:
        block_left = min(float(box.x) for box in boxes)
        block_right = max(float(box.x) + float(box.width) for box in boxes)
    except (AttributeError, TypeError, ValueError):
        return None
    at_left = block_left <= page_left + EDGE_SHARE * page_width
    at_right = block_right >= page_left + page_width - EDGE_SHARE * page_width
    if at_left and at_right:
        return None
    if at_left:
        return "left"
    if at_right:
        # A block across most of the page is not set right: on a page
        # photographed a little askew its left edge drifts in down the
        # page, and an index entry three lines deep in Volume Two (Part I)
        # missed the left margin by 0.3% and was set flush right
        # (2026-10-31). The reader's word decides it, as for a block that
        # reaches both margins.
        if block_right - block_left >= WIDE_SHARE * page_width:
            return None
        return "right"
    centre = (block_left + block_right) / 2
    off_centre = abs(centre - (page_left + page_width / 2))
    if off_centre < CENTRE_SHARE * page_width:
        return "center"
    # Clear of both margins and near the middle, the photograph does not
    # contradict a reader who saw the block centred: the title page of
    # Volume Two (Part I), photographed a little off its column, set every
    # centred block left (owner, 2026-10-31).
    if (
        (item.alignment or "").lower() == "center"
        and off_centre < READER_CENTRE_SHARE * page_width
    ):
        return "center"
    return "left"


def _inferred_alignment(
    item: PageItem,
    kind: str,
    page_left: float,
    page_width: float,
) -> str:
    """Where the block sits on the page, from its own box when it has one.

    The photograph outranks the reader's word (owner's rule, 2026-10-23):
    when the block's printed lines were measured, their edges say where
    it sits — a block that starts at the left margin and stops short of
    the right one is set left however the reader labelled it (the
    sourcebook's "Corrupt Practices (Prevention) Act, 1964", read as
    centred, EL-190). Only a block whose lines reach both margins keeps
    the reader's word, which there decides between justified and left.
    """
    from_edges = _alignment_from_edges(item, page_left, page_width)
    if from_edges is not None:
        return from_edges
    explicit = (item.alignment or "").lower()
    if explicit not in ("left", "center", "right", "justify"):
        # A reading saved before ``alignment`` existed carries a heading's
        # alignment in ``style`` alone ("right", "center"): the cloud
        # sourcebook's "Page" column head, set right in the photograph,
        # came out centred and bold (owner, 2026-10-21).
        explicit = (item.style or "").lower()
    if explicit in ("left", "center", "right", "justify"):
        if explicit == "justify" and kind != KIND_PARAGRAPH:
            return "left"
        return explicit
    if item.box is not None and page_width > 0:
        x, _, width, _ = item.box
        centre = x + width / 2
        page_centre = page_left + page_width / 2
        if width < 0.85 * page_width and abs(centre - page_centre) < 0.04:
            return "center"
        if (
            x + width > page_left + page_width - 0.03
            and x > page_left + 0.2 * page_width
        ):
            return "right"
    if kind == KIND_HEADING:
        return "center"
    if kind == KIND_PARAGRAPH:
        return "justify"
    return "left"


def _block_size(
    item: PageItem,
    kind: str,
    metrics: BookMetrics,
    scale: float,
    measure: Measurer,
    *,
    bold: bool,
    italic: bool,
) -> float:
    body = metrics.body_size
    if kind != KIND_HEADING:
        # Paragraphs and set-off passages are the body's size. A passage's
        # own box is too short a witness to size it by (see
        # WIDTH_FIT_MIN_CHARACTERS); its alignment and emphasis are what
        # distinguish it, and those the reader reports directly.
        return body
    low, high = HEADING_RANGE
    if item.box is not None:
        box_width = item.box[2] * scale
        box_height = item.box[3] * scale * metrics.aspect
        by_width = (
            width_fit_size(
                item.text, box_width, measure, bold=bold, italic=italic
            )
            if len(" ".join(item.text.split())) >= WIDTH_FIT_MIN_CHARACTERS
            else None
        )
        if by_width is not None:
            candidate = _clamp(by_width, low * body, high * body)
            # A heading that wrapped in the original spans the measure
            # whatever its size, so its width says nothing; fall through
            # to the box's height for those.
            if (
                count_lines(
                    item.text, candidate, box_width, measure, bold=bold, italic=italic
                )
                == len(item.text.split("\n"))
            ):
                return round(candidate, 2)
        fitted = fit_size(
            item.text, box_width, box_height, measure, bold=bold, italic=italic
        )
        if fitted is not None:
            return round(_clamp(fitted[0], low * body, high * body), 2)
    if kind == KIND_HEADING:
        return round(body * HEADING_SCALE.get(item.role or "", 1.15), 2)
    return body


def _printed_lines(item: PageItem, vscale: float, leading: float) -> int:
    """How many lines the original printed this block on, from its box.

    The box's height in points over the leading, rounded; never fewer than
    one, and never fewer than the hard breaks the text carries.
    """
    if item.box is None:
        return max(1, item.text.count("\n") + 1)
    by_height = int(round(item.box[3] * vscale / max(leading, 1e-6)))
    return max(1, by_height, item.text.count("\n") + 1)


def _line_runs(line: str, emphasis: Sequence) -> list[TextRun]:
    """The runs of one printed line, from the block's emphasis spans.

    A span names a fragment of the whole block; a fragment that wraps —
    "Des Bordes v. Des Bordes" broken after "v." — is on no single line.
    So a span that is not found whole in the line is tried as the longest
    run of its words that ends the line, then the longest that opens it,
    which is how a wrapped italic lands on both of its lines.
    """
    found: list = []
    for span in emphasis:
        fragment = " ".join(str(getattr(span, "text", "")).split())
        if not fragment:
            continue
        # Where the fragment may have been broken by a wrap: at a space, or
        # just after a hyphen inside a word ("Bentsi-" | "Enchill").
        breaks = sorted(
            {index for index, char in enumerate(fragment) if char == " "}
            | {index + 1 for index, char in enumerate(fragment) if char in "-‐" and 0 < index < len(fragment) - 1},
            reverse=True,
        )
        candidates: list[tuple[str, str]] = [(fragment, "whole")]
        for index in breaks:
            candidates.append((fragment[:index].strip(), "end"))
            candidates.append((fragment[index:].strip(), "start"))
        for candidate, where in candidates:
            if not candidate:
                continue
            pattern = r"\s+".join(re.escape(word) for word in candidate.split())
            match = re.search(pattern, line)
            if match is None:
                continue
            if where == "end" and line[match.end():].strip():
                continue
            if where == "start" and line[: match.start()].strip():
                continue
            found.append(span.model_copy(update={"text": match.group()}))
            break
    # Spans are matched in order of position so emphasised_runs walks them.
    found.sort(key=lambda span: line.find(span.text))
    return emphasised_runs(line, found)


@dataclass(frozen=True)
class _SyntheticLine:
    """A line placed from the block's box rather than measured: the same
    fields as LineBox, without its bounds, so a box the reader drew too
    low can run past the frame and be brought back by the page."""

    x: float
    y: float
    width: float
    height: float
    baseline: float
    x_height: float


#: A measured line narrower than this share of its own words' natural width
#: is a sliver, not a line (EL-178).
SLIVER_SHARE = 0.6

#: A line within this many ems of the block's edge reaches it (the owner's
#: alignment rule, 2026-10-23): spread only the lines that reach both.
EDGE_EM = 1.0


def _measurement_is_slivers(
    texts: Sequence[str], boxes: Sequence[Any], scale: float, size: float, measure: Measurer
) -> bool:
    """True when any measured line is far narrower than the words it holds."""
    for text, box in zip(texts, boxes):
        words = " ".join(str(text).split())
        if not words:
            continue
        natural = measure(words, size, False, False)
        if natural > 0 and float(box.width) * scale < SLIVER_SHARE * natural:
            return True
    return False


def _lines_reach_both_edges(
    boxes: Sequence[Any], block_left: float, block_right: float, scale: float, size: float
) -> bool:
    """True when every line but the last starts at the block's left edge and
    ends at its right edge, within an em: the mark of justified type.
    A one-line block cannot show it and is not spread."""
    full = list(boxes[:-1])
    if not full:
        return False
    slack = EDGE_EM * size
    for box in full:
        left = (float(box.x) - block_left) * scale
        right = (block_right - (float(box.x) + float(box.width))) * scale
        if left > slack or right > slack:
            return False
    return True


def _synthetic_line_boxes(
    item: PageItem, pitch_units: float, min_pitch_units: float = 0.0
) -> tuple[list, bool]:
    """Line boxes for a block whose lines the reader gave but the photograph
    did not yield: the lines spaced evenly down the block's own box.

    A stained or shadowed photograph defeats the ink measurement while the
    reader still reads the lines; the printed line endings are then the
    reader's, and their places come from the box. The box traces the ink
    from the first line's ascenders to the last line's descenders, a third
    of a pitch short of ``lines × pitch`` (BOX_LINE_SLACK), so the pitch is
    the box's height over that — unless the book's own pitch is known and
    fits, in which case the lines keep the book's rhythm.
    """
    texts = item.lines or []
    if not texts or item.box is None:
        return [], False
    x, y, width, height = item.box
    count = len(texts)
    # The book's own pitch when it is known; the box's height over the
    # lines otherwise. Never tighter than the type can be set without the
    # lines touching — a reader's box drawn too short must not crush them.
    pitch = pitch_units if pitch_units > 0 else height / max(count - BOX_LINE_SLACK, 1.0)
    pitch = max(pitch, min_pitch_units)
    # A box that cannot hold half its lines at that pitch was drawn wrong
    # — too low, too short — and its top is not believed: the block then
    # follows the block before it, as a flowed block would.
    trusted = height >= 0.5 * max(count - BOX_LINE_SLACK, 1.0) * pitch
    line_height = pitch * (1 - 0.1)
    boxes = []
    for index in range(count):
        top = y + index * pitch
        boxes.append(
            _SyntheticLine(
                x=x, y=top, width=width, height=line_height,
                baseline=top + 0.72 * pitch, x_height=0.3 * pitch,
            )
        )
    return boxes, trusted


#: How far a fitted line may differ from its measured width, as a share
#: of that width, before the fit is refused and the block flows instead:
#: a reader's words dealt onto the wrong number of lines, or a measured
#: line that merged two, would otherwise be condensed into a sliver.
FIT_TOLERANCE = 0.2
#: Whether a reading with no printed lines is fitted onto measured lines.
#: On since the book is sized by its measured line widths and the lines
#: are found over the whole column: on the owner's sourcebook 24 blocks
#: of 27 fitted at the book's size with no condensing (2026-10-22). Off,
#: such a reading flows at the book's measure as before.
FIT_OLD_READINGS = True


def fit_words_to_lines(
    text: str,
    widths: Sequence[float],
    size: float,
    measure: Measurer,
    *,
    bold: bool = False,
    italic: bool = False,
) -> list[str] | None:
    """The words of ``text`` laid on the measured lines, one string per line.

    For a reading that carries the words of a block but not its printed
    lines, the photograph still shows where every line sits and how wide
    it is. The words are broken into exactly as many lines as were
    measured, choosing the breaks that bring every line closest to its
    measured width — the whole block at once, not line by line, so a word
    too many on one line is not paid for by every line below it. A fit in
    which any line differs from its measured width by more than
    ``FIT_TOLERANCE`` is refused, and the block flows as before; a wrong
    break then moves a word, never a line.

    Returns None when there is nothing to fit, or the fit is refused.
    """
    words = " ".join(text.split()).split(" ") if text and text.strip() else []
    count = len(widths)
    if not words or count == 0:
        return None
    if count == 1:
        return [" ".join(words)]
    if len(words) < count:
        return None
    space = measure(" ", size, bold, italic)
    word_widths = [measure(word, size, bold, italic) for word in words]
    # Prefix sums: the width of words[i:j] is run(i, j).
    prefix = [0.0]
    for width in word_widths:
        prefix.append(prefix[-1] + width)

    def run(i: int, j: int) -> float:
        return prefix[j] - prefix[i] + space * (j - i - 1)

    def cost(i: int, j: int, target: float) -> float:
        deviation = (run(i, j) - target) / max(target, 1.0)
        return deviation * deviation

    total = len(words)
    infinity = float("inf")
    # best[k][j]: the least cost of setting words[:j] on the first k lines,
    # and where line k began. Only splits that leave at least one word for
    # every remaining line are considered.
    best = [[infinity] * (total + 1) for _ in range(count + 1)]
    back = [[0] * (total + 1) for _ in range(count + 1)]
    best[0][0] = 0.0
    for k in range(1, count + 1):
        target = float(widths[k - 1])
        remaining = count - k
        for j in range(k, total - remaining + 1):
            lowest = infinity
            origin = 0
            # Walk the possible starts of line k backwards from j; a line
            # far wider than its target cannot improve, so stop there.
            i = j - 1
            while i >= k - 1:
                here = best[k - 1][i]
                if here < infinity:
                    width = run(i, j)
                    candidate = here + cost(i, j, target)
                    if candidate < lowest:
                        lowest = candidate
                        origin = i
                    if width > target * 2.0:
                        break
                i -= 1
            best[k][j] = lowest
            back[k][j] = origin
    if best[count][total] == infinity:
        return None
    bounds = [total]
    j = total
    for k in range(count, 0, -1):
        j = back[k][j]
        bounds.append(j)
    bounds.reverse()
    lines: list[str] = []
    for k in range(count):
        i, j = bounds[k], bounds[k + 1]
        if j <= i:
            return None
        target = float(widths[k])
        if abs(run(i, j) - target) > FIT_TOLERANCE * max(target, 1.0):
            return None
        lines.append(" ".join(words[i:j]))
    return lines


def _printed_block(
    item: PageItem,
    *,
    scale: float,
    vscale: float,
    page_left_units: float,
    first_top_units: float,
    top0: float,
    pitch_units: float = 0.0,
    min_pitch_units: float = 0.0,
    size: float = DEFAULT_BODY_SIZE,
    measure: Measurer | None = None,
) -> tuple[list[PlacedLine], float, float, float | None, float] | None:
    """The block's printed lines placed, with the block's x, width, top and
    height in points; None when the item carries no printed lines.

    The places come from the photograph's measured lines when they agree
    with the reader's lines in count, and from the block's box otherwise:
    the line endings are the reader's either way, so no line is ever
    re-wrapped past where the original ends it. A block whose reading has
    no printed lines but whose photograph was measured gets its words
    dealt onto the measured lines (``fit_words_to_lines``), so an older
    reading is set line for line too — the line endings are then fitted,
    not read, and a wrong one moves a word, never a line.
    """
    texts = item.lines or []
    measured = bool(item.line_for_line)
    if FIT_OLD_READINGS and not texts and item.line_boxes and measure is not None and item.text.strip():
        fitted = fit_words_to_lines(
            item.text,
            [float(box.width) * scale for box in item.line_boxes],
            size,
            measure,
        )
        if fitted is not None:
            texts = fitted
            measured = True
    if not texts:
        return None
    trusted = True
    if measured:
        boxes = item.line_boxes or []
        if measure is not None and _measurement_is_slivers(texts, boxes, scale, size, measure):
            # A measured line narrower than its own words is not that
            # line: bleed-through or the binding shadow broke the ink
            # into slivers (sheet 3's "Published by", EL-178). Such a
            # measurement places words on top of one another and condenses
            # the rest to nothing; the block is set from its box instead,
            # at the book's pitch, as before the photograph was measured.
            boxes, trusted = _synthetic_line_boxes(item, pitch_units, min_pitch_units)
            measured = False
    else:
        boxes, trusted = _synthetic_line_boxes(item, pitch_units, min_pitch_units)
    if not boxes:
        return None
    lefts = [float(box.x) for box in boxes]
    rights = [float(box.x) + float(box.width) for box in boxes]
    block_left = min(lefts)
    block_right = max(rights)
    widest = max(float(box.width) for box in boxes)
    x_block = _clamp((block_left - page_left_units) * scale, 0.0, 0.6 * PAGE_WIDTH)
    top: float | None = top0 + (float(boxes[0].y) - first_top_units) * vscale
    bottom = top0 + (
        max(float(box.y) + float(box.height) for box in boxes) - first_top_units
    ) * vscale
    height = max(bottom - top, 1.0)
    if not trusted:
        # The box's top is not believed (see _synthetic_line_boxes); the
        # caller places the block after the one before it.
        top = None
    # Lines placed from the box, not measured, keep the paragraph's own
    # first-line indent, which the box cannot show.
    indent = 1.5 * size if (not measured and item.first_line_indent) else 0.0
    lines: list[PlacedLine] = []
    # A centred or right-set block is never spread: its wider line is still
    # a short line, and spreading it to its width opens word gaps across a
    # title page ("This book may be cited as", EL-177).
    explicit = (item.alignment or "").lower()
    if explicit not in ("left", "center", "right", "justify"):
        explicit = (item.style or "").lower()
    # The owner's rule (2026-10-23): a block is set as the photograph sets
    # it. A block the reader set left is ragged and never spread; and a
    # measured block is spread only when its lines reach both edges of the
    # block — a ragged block's lines all start at the left and end where
    # they end, and a width heuristic must not turn that into justified
    # type (sheet 3's "Published by", EL-178).
    spreadable = explicit not in ("center", "right", "left")
    if spreadable and measured:
        spreadable = _lines_reach_both_edges(boxes, block_left, block_right, scale, size)
    for index, (text, box) in enumerate(zip(texts, boxes)):
        last = index == len(boxes) - 1
        full = spreadable and float(box.width) >= FULL_LINE_SHARE * widest and not last
        x = (float(box.x) - block_left) * scale + (indent if index == 0 else 0.0)
        width_pt = float(box.width) * scale - (indent if index == 0 else 0.0)
        if measured and 0.0 < x < LINE_FLUSH_TOLERANCE * (block_right - block_left) * scale:
            # A measured line that starts a hair in from the block's edge
            # is flush with it: the hair is the measurement's, not the
            # printer's. A paragraph's own indent is several times wider.
            width_pt += x
            x = 0.0
        lines.append(
            PlacedLine(
                runs=_line_runs(text, item.emphasis),
                x=round(x, 2),
                baseline=round((float(box.baseline) - float(boxes[0].y)) * vscale, 2),
                width=round(max(width_pt, 1.0), 2),
                justify=full,
            )
        )
    if measured and len(lines) > 2:
        # The printed lines of a block stand at one pitch. A measured
        # baseline read off a short line's few letters can sit a fraction
        # of a line out (page 869's "of a second degree felony."), so each
        # baseline is held to within ``BASELINE_GRID_TOLERANCE`` of the
        # block's own grid: the median pitch, through the median offset.
        steps = sorted(after.baseline - before.baseline for before, after in zip(lines, lines[1:]))
        pitch = steps[len(steps) // 2]
        if pitch > 0:
            # Each baseline is held to the nearest rung of the grid, not
            # to its own index, so a blank line the original leaves
            # inside a block — a verse break, a list's gap — stays a
            # whole rung and is not closed up.
            # The grid's origin: every baseline folded onto the first
            # line's rung (a blank line inside the block is a rung, not an
            # offset), the median taken.
            first = lines[0].baseline
            folded = sorted(
                line.baseline - round((line.baseline - first) / pitch) * pitch for line in lines
            )
            origin = folded[len(folded) // 2]
            allowance = BASELINE_GRID_TOLERANCE * pitch
            rung = -1
            for line in lines:
                # The line after the one before, unless the measurement
                # puts it squarely on a later rung — a real blank line.
                # A one-word line read half a line low must not be sent
                # down a rung by that error.
                expected = rung + 1
                nearest = round((line.baseline - origin) / pitch)
                squarely = abs(line.baseline - (origin + nearest * pitch)) <= BLANK_LINE_TOLERANCE * pitch
                rung = nearest if (nearest > expected and squarely) else expected
                on_grid = origin + rung * pitch
                line.baseline = round(min(max(line.baseline, on_grid - allowance), on_grid + allowance), 2)
            height = max(height, lines[-1].baseline + 0.3 * pitch)
    width = (block_right - block_left) * scale
    return lines, x_block, width, top, height


def _default_gap(previous: PlacedBlock | None, kind: str, item: PageItem, leading: float) -> float:
    """Space before a block that has no box to place it by."""
    if previous is None:
        return 0.0
    if kind == KIND_HEADING:
        return leading
    if kind == KIND_PARAGRAPH and previous.kind == KIND_PARAGRAPH:
        return 0.0 if item.first_line_indent else 0.5 * leading
    return 0.5 * leading


def layout_page(
    entry: BookPageEntry, metrics: BookMetrics, measure: Measurer
) -> PageLayout:
    """Place every block of one page the way its photograph shows it.

    A page is one page. When the blocks as measured would run past the
    foot — a dense sheet, a box drawn generously — the white space between
    blocks is closed first, then the leading tightened, then the type
    reduced a little, in that order, and only as far as needed. Splitting a
    photographed page over two output pages is the last resort, taken only
    when even the tightest setting overflows.
    """
    layout = _layout_pass(entry, metrics, measure, SQUEEZE_STEPS[0])
    for step in SQUEEZE_STEPS[1:]:
        if layout.fits:
            break
        layout = _layout_pass(entry, metrics, measure, step)
    if not layout.fits and any(block.printed for block in layout.blocks):
        _compress_to_page(layout)
    return layout


def _compress_to_page(layout: PageLayout) -> None:
    """Keep a page of printed lines on one sheet by closing it up evenly.

    A page whose lines are set where the photograph has them is never run
    on to a second sheet — that would re-wrap exactly the lines it kept.
    When even the tightest setting leaves the foot below the page, every
    block's distance from the first block's top, and every line's place
    within its block, is scaled by the same factor, so the page keeps its
    proportions and ends on the sheet.
    """
    metrics = layout.metrics
    if not layout.blocks:
        return
    top0 = min(block.top for block in layout.blocks)
    foot = max(block.bottom for block in layout.blocks)
    if layout.footnotes:
        foot = max(foot, max(note.bottom for note in layout.footnotes))
    room = metrics.page_height - 0.25 * INCH - top0
    span = foot - top0
    if span <= 0 or room <= 0 or span <= room:
        layout.fits = True
        return
    factor = room / span
    for block in layout.blocks:
        block.top = round(top0 + (block.top - top0) * factor, 2)
        block.height = round(block.height * factor, 2)
        if block.printed:
            for line in block.printed:
                line.baseline = round(line.baseline * factor, 2)
        if factor < 0.9:
            block.size = round(block.size * max(factor, 0.75), 2)
            block.leading = round(block.leading * factor, 2)
    for note in layout.footnotes:
        note.top = round(top0 + (note.top - top0) * factor, 2)
    if layout.footnote_rule_top is not None:
        layout.footnote_rule_top = round(top0 + (layout.footnote_rule_top - top0) * factor, 2)
    layout.fits = True


def _layout_pass(
    entry: BookPageEntry,
    metrics: BookMetrics,
    measure: Measurer,
    squeeze: tuple[float, float, float],
) -> PageLayout:
    gap_factor, leading_factor, size_factor = squeeze
    layout = PageLayout(metrics=metrics, squeeze=squeeze)
    items = [flowed_item(item) for item in entry.items]
    # A page is an index when any of its blocks is one on its own; its
    # shorter blocks are then read in that light (EL-137).
    page_is_index = any(
        index_lines(item) is not None for item in items if _kind_of(item) != KIND_HEADING
    )
    paragraphs = _body_paragraphs(entry)
    boxed = [item for item in items if item.box is not None]
    page_width_units = (
        max(item.box[2] for item in paragraphs)
        if paragraphs
        else metrics.body_width_units
    )
    page_left_units = (
        min(item.box[0] for item in paragraphs)
        if paragraphs
        else (min(item.box[0] for item in boxed) if boxed else metrics.body_left_units)
    )
    if (
        paragraphs
        and metrics.from_boxes
        and page_width_units < SHORT_PAGE_SHARE * metrics.body_width_units
    ):
        # A page whose widest paragraph is a short centred line — a title
        # page's "Edited by", a dedication — is not a narrow column: scaled
        # to its own lines the page comes out twice too large, every block
        # sits twice too low and the imprint falls off the foot (sheet 1 of
        # the sourcebook, EL-177). Such a page is scaled to the book's
        # column, where its measured lines then land where the photograph
        # has them.
        page_width_units = metrics.body_width_units
        page_left_units = metrics.body_left_units
    # A page with no body paragraph is judged between its own outermost
    # blocks. It places them from its leftmost one but had only the book's
    # width beside it, and on the title page of Volume Two (Part I) that
    # pair put the page's middle a sixth of the page right of its six
    # centred blocks, and every one came out set left (owner, 2026-10-31).
    align_left_units, align_width_units = page_left_units, page_width_units
    if not paragraphs and boxed:
        align_left_units = min(item.box[0] for item in boxed)
        align_width_units = (
            max(item.box[0] + item.box[2] for item in boxed) - align_left_units
        )
    scale = metrics.measure / max(page_width_units, 1e-6)
    vscale = scale * metrics.aspect
    first_top_units = min(item.box[1] for item in boxed) if boxed else None

    top0 = metrics.body_top
    opens_chapter = bool(items) and items[0].kind == CHAPTER
    if opens_chapter and first_top_units is not None and metrics.from_boxes:
        drop = (first_top_units - metrics.first_top_units) * vscale
        top0 += _clamp(drop, 0.0, MAX_OPENING_DROP * metrics.page_height)

    cursor = top0
    previous: PlacedBlock | None = None
    for item in items:
        kind = _kind_of(item)
        runs = emphasised_runs(item.text, item.emphasis)
        emphasised = any(run.bold or run.italic for run in runs)
        # A heading is bold by the convention of print only when the reader
        # said nothing about how it is set. Under prompt v7 the reader
        # reports every block's emphasis, and an empty list is a statement
        # — "set plain" — not silence: the synthetic page's date line
        # (role=section, alignment=center, emphasis=[]) came out bold
        # because an empty list was taken for "the reader did not say"
        # (emphasis proof, 2026-10-01). What tells a v7 reading from an
        # older one at the item is the alignment: v7 always carries one,
        # and a reading made before the field existed carries None. So the
        # convention applies only to a heading with no alignment; with one,
        # the runs alone decide, and plain stays plain.
        bold = kind == KIND_HEADING and not emphasised and item.alignment is None
        italic = False
        # Measured as it is drawn: a heading whose emphasis makes it wholly
        # bold is as wide as bold type, whatever the block-wide flag says.
        heavy = bold or (
            kind == KIND_HEADING and bool(runs) and all(run.bold for run in runs)
        )
        size = round(
            _block_size(
                item, kind, metrics, scale, measure, bold=heavy, italic=italic
            )
            * size_factor,
            2,
        )
        leading = round(
            (
                metrics.leading
                if kind == KIND_PARAGRAPH
                else size * metrics.leading_ratio
            )
            * leading_factor
            * (size_factor if kind == KIND_PARAGRAPH else 1.0),
            2,
        )
        align = _inferred_alignment(item, kind, align_left_units, align_width_units)
        x, width = 0.0, metrics.measure
        index = (
            index_lines(item, page_is_index=page_is_index)
            if kind != KIND_HEADING
            else None
        )
        if index is not None:
            # An index runs the full measure: its numbers stand at the text
            # block's right edge, wherever the reader's box ended (EL-137).
            align = "left"
        elif align in ("left", "justify") and item.box is not None:
            x = _clamp((item.box[0] - page_left_units) * scale, 0.0, 0.6 * metrics.measure)
            if x < FLUSH_TOLERANCE * metrics.measure:
                x = 0.0
            width = min(item.box[2] * scale, metrics.measure - x)
            if width >= 0.85 * (metrics.measure - x):
                width = metrics.measure - x
            width = max(width, 0.25 * metrics.measure)
        first_indent = (
            round(1.5 * size, 2)
            if kind == KIND_PARAGRAPH
            and item.first_line_indent
            and align != "center"
            and index is None
            else 0.0
        )
        if index is not None:
            lines = sum(index_line_count(line, size, width, measure) for line in index)
        else:
            lines = count_lines(
                item.text, size, width, measure, bold=heavy, italic=italic, first_indent=first_indent
            )
        if (
            index is None
            and kind != KIND_HEADING
            and item.box is not None
            and width < metrics.measure - x
            and lines > _printed_lines(item, vscale, leading)
        ):
            # The box says how many lines the original printed. When the
            # text at the book's size needs more lines than that in the
            # box's width, the box is a tight tracing of a short line —
            # "Applications refused." boxed to its own ink — not a narrow
            # measure, and wrapping it would print "Applications" on one
            # line and "refused." on the next, with the first stretched
            # across the box by justification. The column is what the
            # original gave such a line, so it gets the column.
            width = metrics.measure - x
            lines = count_lines(
                item.text, size, width, measure, bold=bold, italic=italic, first_indent=first_indent
            )
        if (
            kind == KIND_HEADING
            and "\n" not in item.text
            and lines > 1
            and item.box is not None
            and _printed_lines(item, vscale, leading) == 1
        ):
            # A heading the original set on one line stays on one line: it
            # takes the whole measure, and if it still wraps there, the
            # type comes down to the size at which it fits, never below
            # the body's.
            x = 0.0
            width = metrics.measure
            # Measured as it is drawn: a heading whose emphasis makes it
            # bold is wider than its plain text.
            heavy = bold or (bool(runs) and all(run.bold for run in runs))
            lines = count_lines(item.text, size, width, measure, bold=heavy, italic=italic)
            if lines > 1:
                fitted = width_fit_size(item.text, width, measure, bold=heavy, italic=italic)
                if fitted is not None:
                    size = round(max(min(size, fitted), metrics.body_size * size_factor), 2)
                    leading = round(size * metrics.leading_ratio * leading_factor, 2)
                    lines = count_lines(item.text, size, width, measure, bold=heavy, italic=italic)
        height = lines * leading
        printed: list[PlacedLine] | None = None
        placed = (
            _printed_block(
                item,
                scale=scale,
                vscale=vscale,
                page_left_units=page_left_units,
                first_top_units=first_top_units,
                top0=top0,
                pitch_units=(
                    (leading / vscale) if vscale else 0.0
                ),
                min_pitch_units=(LEADING_RANGE[0] * size / vscale) if vscale else 0.0,
                size=size,
                measure=measure,
            )
            if index is None and kind != KIND_HEADING and first_top_units is not None
            else None
        )
        if placed is not None:
            # The photograph says where every line of this block sits, so
            # the block is set line for line: its lines at their baselines,
            # at the book's size, each spread or condensed to its own
            # measured width. Nothing is wrapped and nothing is counted.
            printed, x, width, top, height = placed
            lines = len(printed)
            if top is None:
                top = cursor + _default_gap(previous, kind, item, leading)
            x, width, top, height = round(x, 2), round(width, 2), top, round(height, 2)
            first_indent = 0.0
        elif item.box is not None and first_top_units is not None:
            top = top0 + (item.box[1] - first_top_units) * vscale
        else:
            top = cursor + _default_gap(previous, kind, item, leading)
        if previous is not None:
            # Closing the gaps keeps a sliver so paragraphs stay distinct.
            floor = cursor + (0.0 if item.first_line_indent else 0.15 * leading)
            top = floor + max(0.0, top - floor) * gap_factor
        top = max(top, cursor)
        if printed and previous is not None:
            # A block set line for line meets the block before it baseline
            # to baseline: a measured line box ends at its ink, so a
            # measured block's bottom is its last baseline, not a line
            # below it, and closing the gap between the blocks would set
            # this block's first line on top of the last line before it
            # (sourcebook pages 743 and 1464, 2026-10-22). The first
            # baseline of this block stays a full line below the last
            # baseline of the one before — read off its lines when it was
            # set line for line, and a descender above its bottom when it
            # was flowed.
            if previous.printed:
                last_baseline = previous.top + previous.printed[-1].baseline
            else:
                last_baseline = previous.bottom - 0.3 * previous.leading
            top = max(top, last_baseline + leading - printed[0].baseline)
        block = PlacedBlock(
            item=item,
            kind=kind,
            x=round(x, 2),
            width=round(width, 2),
            top=round(top, 2),
            height=round(height, 2),
            size=size,
            leading=leading,
            align=align,
            first_indent=first_indent,
            runs=runs,
            bold=bold,
            italic=italic,
            lines=lines,
            index=index,
            printed=printed,
        )
        layout.blocks.append(block)
        cursor = block.bottom
        previous = block

    layout.running_header = _running_header(
        entry, metrics, scale, vscale, first_top_units, top0, page_left_units, page_width_units, measure
    )
    layout.folio_position = (
        entry.folio_position
        if entry.folio_position in FOLIO_POSITIONS
        else DEFAULT_FOLIO_POSITION
    )

    if entry.footnotes:
        note_size = round(metrics.body_size * 0.85, 2)
        note_leading = round(metrics.leading * 0.85, 2)
        notes: list[PlacedBlock] = []
        total = 0.0
        for index, footnote in enumerate(entry.footnotes):
            # The note's own italic and bold, carried beside the text by
            # the draft (BookPageEntry.footnote_emphasis). Passing an empty
            # list here was where a note's italic case name went roman in
            # both editions while the body kept its own (emphasis proof,
            # 2026-10-01).
            spans = entry.footnote_emphasis_at(index)
            runs = emphasised_runs(footnote, spans)
            lines = count_lines(footnote, note_size, metrics.measure, measure)
            height = lines * note_leading
            notes.append(
                PlacedBlock(
                    item=PageItem(
                        PARAGRAPH,
                        footnote,
                        block_kind="footnote",
                        emphasis=list(spans),
                    ),
                    kind=KIND_PARAGRAPH,
                    x=0.0,
                    width=metrics.measure,
                    top=0.0,
                    height=round(height, 2),
                    size=note_size,
                    leading=note_leading,
                    align="justify",
                    first_indent=0.0,
                    runs=runs,
                    lines=lines,
                )
            )
            total += height
        rule_gap = 0.5 * metrics.leading
        # Notes sit at the foot of the page, as printed — unless the text
        # reaches down to them, in which case they follow it.
        top = metrics.page_height - metrics.bottom - total
        top = max(top, cursor + rule_gap)
        layout.footnote_rule_top = round(top - 0.3 * rule_gap, 2)
        for note in notes:
            note.top = round(top, 2)
            top += note.height
        layout.footnotes = notes
        cursor = top

    layout.fits = cursor <= metrics.page_height - metrics.bottom + 0.5 * metrics.leading
    if not layout.fits and any(block.printed for block in layout.blocks):
        # A page with lines set where its photograph has them sits where
        # the photograph sits; it fits whenever its last line is on the
        # page, whatever the book's derived foot says, because the
        # photograph is the authority. Running such a page on to a second
        # sheet would re-wrap exactly the lines this kept.
        layout.fits = cursor <= metrics.page_height - 0.25 * INCH
    return layout


def _box_starts_at_column(
    item: PageItem, side: str, page_left: float, page_width: float
) -> bool:
    """True when the head's measured box begins at the column's own edge
    on ``side`` — the folio that shares its line is then outside it."""
    box = item.box
    if box is None or page_width <= 0:
        return False
    try:
        x, _, width, _ = (float(value) for value in box)
    except (TypeError, ValueError):
        return False
    if side == "left":
        return abs(x - page_left) <= EDGE_SHARE * page_width
    return abs((x + width) - (page_left + page_width)) <= EDGE_SHARE * page_width


def _running_header(
    entry: BookPageEntry,
    metrics: BookMetrics,
    scale: float,
    vscale: float,
    first_top_units: float | None,
    top0: float,
    page_left_units: float,
    page_width_units: float,
    measure: Measurer,
) -> PlacedBlock | None:
    item = entry.running_header
    if item is None or not item.text.strip():
        return None
    runs = emphasised_runs(item.text, item.emphasis)
    low, high = RUNNING_HEAD_RANGE
    size = round(0.9 * metrics.body_size, 2)
    if item.box is not None:
        by_width = width_fit_size(item.text, item.box[2] * scale, measure)
        if by_width is not None:
            size = round(_clamp(by_width, low * metrics.body_size, high * metrics.body_size), 2)
    leading = round(size * metrics.leading_ratio, 2)
    align = _inferred_alignment(item, KIND_HEADING, page_left_units, page_width_units)
    if align == "justify":
        align = "center"
    if item.box is not None and first_top_units is not None:
        top = top0 - (first_top_units - item.box[1]) * vscale
    else:
        top = top0 - 2 * metrics.leading
    top = _clamp(top, 0.3 * INCH, top0 - 1.3 * metrics.leading)
    # A folio printed in the same corner of the top strip shares the
    # header's line, as the verso pages of the sourcebook print "1814  A
    # Sourcebook of …": the folio keeps the margin and the header starts
    # after it (EL-190). The PDF paints the folio at the margin itself.
    x = 0.0
    width = metrics.measure
    hang = 0.0
    folio = str(getattr(entry, "printed_label", "") or "").strip()
    strip, _, side = str(getattr(entry, "folio_position", "") or "").partition("_")
    if folio and strip == "top" and side == align and side in ("left", "right"):
        folio_size = round(0.95 * metrics.body_size, 2)
        room = measure(folio, folio_size, False, False) + FOLIO_GAP_EM * size
        if _box_starts_at_column(item, side, page_left_units, page_width_units):
            # The head's own measured box starts at the column's edge, so
            # the folio is printed out in the margin: the head keeps the
            # column and the folio hangs beside it.
            hang = round(room, 2)
        else:
            width = max(metrics.measure - room, 0.3 * metrics.measure)
            if side == "left":
                x = round(room, 2)
    lines = count_lines(item.text, size, width, measure)
    return PlacedBlock(
        item=item,
        kind=KIND_HEADING,
        x=x,
        width=round(width, 2),
        folio_hang=hang,
        top=round(top, 2),
        height=round(lines * leading, 2),
        size=size,
        leading=leading,
        align=align,
        first_indent=0.0,
        runs=runs,
        lines=lines,
    )


def plan_book(
    draft: BookDraft, measure: Measurer, *, aspect: float = DEFAULT_ASPECT
) -> tuple[BookMetrics, dict[str, PageLayout]]:
    """Metrics for the book and a layout for every page that has a reading."""
    metrics = derive_metrics(draft, measure, aspect=aspect)
    layouts = {
        entry.page_id: layout_page(entry, metrics, measure)
        for entry in draft.included_entries
        if entry.has_reading
    }
    return metrics, layouts


__all__ = [
    "BookMetrics",
    "DEFAULT_FOLIO_POSITION",
    "FOLIO_POSITIONS",
    "KIND_HEADING",
    "KIND_PARAGRAPH",
    "KIND_SPECIAL",
    "INDEX_LEVEL_EM",
    "IndexLine",
    "Measurer",
    "PageLayout",
    "PlacedBlock",
    "PlacedLine",
    "count_lines",
    "derive_metrics",
    "fit_size",
    "index_line_count",
    "index_line_reserve",
    "index_lines",
    "layout_page",
    "plan_book",
    "width_fit_size",
]
