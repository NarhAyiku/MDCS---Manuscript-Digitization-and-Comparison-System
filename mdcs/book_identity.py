"""What a book calls itself, read off its own title page.

The owner's request (2026-10-08, EL-144): "When naming the book, look at the
name of the book inside the photographs and use that to name the book. When
we are downloading it, we get the actual names of the book, so that we do
not have to rename it and make mistakes."

The two real books this was built against are two parts of one edition.
Their title pages read, line by line::

    GYANDOH & GRIFFITHS’                   GYANDOH & GRIFFITHS’
    SOURCEBOOK OF THE                      SOURCEBOOK OF THE
    CONSTITUTIONAL LAW OF GHANA            CONSTITUTIONAL LAW OF GHANA
    Second Edition                         Second Edition
    Volume Two (Part I)                    Volume Two (Part II)
    Edited by                              Edited by
    Kofi Kumado and S. O. Gyandoh Jr.      Kofi Kumado and S. O. Gyandoh Jr.
    This book may be cited as              This book may be cited as
    2 G & G 1 (2d)                         2 G & G 739 (2d)
    BLACK MASK LTD, 2010                   BLACK MASK LTD, 2010

The assembler already found the main title on both — and found the *same*
title on both, so both parts downloaded under one name and the edition,
volume and part were lost. This module reads the rest of the page: the
edition, the volume and part, who edited it, who published it and when,
and puts them together into a name that tells the two apart.

Everything here is rule-based on the blocks the layout reader already
produced. Nothing is sent to a provider; a book's title is not a question
worth another model call per book, and a rule can be tested against the
two real pages exactly (EL-004: a provider's confidence is not accuracy).
The reader's output is still untrusted — every field is a regular
expression match over text it returned, and a line that matches nothing is
simply not used.

How the lines are told apart, in order of trust:

* the **main title** is the title-role block (or run of blocks) with the
  tallest box on the page. The reader sometimes files one printed title as
  three blocks, one per printed line, and sometimes as one block with
  newlines in it; both covers above are the same title. Blocks whose box is
  nearly as tall as the tallest and that sit at the top of the page are
  part of the title; a much shorter title-role block ("Second Edition" on
  the Part II page was filed with role ``title``) is not;
* **edition**, **volume** and **part** by regular expression, normalised so
  that "2nd Edition", "SECOND EDITION" and "Second Edition" are one thing
  and "Volume Two (Part II)" and "VOLUME TWO PART 2" are one thing;
* **people** from an "Edited by" / "By" / "Compiled by" line, including a
  name on the line after the credit;
* **publisher and year** from a trailing "PUBLISHER, 2010" line.

Shouting capitals are set in title case for the name a person sees, with
the small words of English left lower, "&" kept, initials like "S. O."
kept, and the printed apostrophe kept. The title *as printed* is kept
beside it for anything that must match the page.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

#: Number words a title page uses, with the roman and arabic forms they
#: are normalised from. Twelve is plenty: no book this is for runs longer.
_NUMBER_WORDS = (
    "one", "two", "three", "four", "five", "six",
    "seven", "eight", "nine", "ten", "eleven", "twelve",
)
_ROMAN = ("i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii")
_ORDINAL_WORDS = (
    "first", "second", "third", "fourth", "fifth", "sixth",
    "seventh", "eighth", "ninth", "tenth", "eleventh", "twelfth",
)


def _number_index(token: str) -> int | None:
    """``"two"``, ``"II"`` and ``"2"`` all give 1 (zero-based); else None."""
    low = token.strip().strip(".").casefold()
    if low in _NUMBER_WORDS:
        return _NUMBER_WORDS.index(low)
    if low in _ROMAN:
        return _ROMAN.index(low)
    if low in _ORDINAL_WORDS:
        return _ORDINAL_WORDS.index(low)
    if low.isdigit() and 1 <= int(low) <= len(_NUMBER_WORDS):
        return int(low) - 1
    stripped = re.sub(r"(st|nd|rd|th)$", "", low)
    if stripped.isdigit() and 1 <= int(stripped) <= len(_ORDINAL_WORDS):
        return int(stripped) - 1
    return None


_NUMBER_TOKEN = r"([A-Za-z]+|\d{1,2}(?:st|nd|rd|th)?)"
EDITION_RE = re.compile(
    r"\b" + _NUMBER_TOKEN + r"\s+(?:revised\s+)?(?:edition|ed\.)\b"
    r"|\b(revised|new|enlarged|abridged)\s+edition\b",
    re.IGNORECASE,
)
VOLUME_RE = re.compile(
    r"\b(?:volume|vol\.?)\s*" + _NUMBER_TOKEN + r"\b", re.IGNORECASE
)
PART_RE = re.compile(r"\bpart\s*" + _NUMBER_TOKEN + r"\b", re.IGNORECASE)
CREDIT_RE = re.compile(
    r"^(edited|translated|compiled|revised|selected|collected|written)\s+by\b"
    r"|^by\b",
    re.IGNORECASE,
)
IMPRINT_RE = re.compile(r"^(.*?\S)\s*,?\s*((?:1[6-9]|20)\d{2})\.?$")
IMPRINT_WORDS = re.compile(
    r"\b(ltd|limited|press|publishers?|publishing|books|house|company|co\.|inc)\b",
    re.IGNORECASE,
)
CITATION_RE = re.compile(r"^this\s+(book|work|volume)\s+may\s+be\s+cited\s+as", re.IGNORECASE)
COPYRIGHT_RE = re.compile(r"^(copyright|©|isbn|all rights reserved|printed by|published by)", re.IGNORECASE)

#: Words left in lower case inside a title-cased title. The first and last
#: words are always capitalised, as a title page would set them.
_SMALL_WORDS = frozenset(
    "a an and as at but by for from in nor of on or per the to vs via with".split()
)

#: A block sits in the title run when its box is at least this fraction of
#: the tallest title-role box on the page. Lines of one printed title are
#: set in one size (0.042/0.042/0.042/0.041 on the real cover); the edition
#: line under it is less than half the height.
_TITLE_RUN_HEIGHT = 0.8


@dataclass
class BookIdentity:
    """The book's own account of itself, read off one page.

    ``title`` is as printed (whitespace joined), ``display_title`` is the
    same in title case. ``volume`` is "Volume Two", ``part`` is "Part II",
    ``edition`` is "Second Edition". ``people`` are the names on the credit
    line in the order printed; ``credit`` is the verb before them ("Edited
    by"). ``source`` says which sheet the fields came from.
    """

    title: str = ""
    display_title: str = ""
    subtitle: str = ""
    edition: str = ""
    volume: str = ""
    part: str = ""
    credit: str = ""
    people: list[str] = field(default_factory=list)
    citation: str = ""
    publisher: str = ""
    year: str = ""
    source: str = ""  # "title page" | "front cover" | "first sheet" | ""

    @property
    def found(self) -> bool:
        return bool(self.title)

    @property
    def volume_and_part(self) -> str:
        """``"Volume Two, Part II"`` — whichever of the two were printed."""
        return ", ".join(piece for piece in (self.volume, self.part) if piece)

    @property
    def full_name(self) -> str:
        """The name that tells this book from its sisters on a shelf.

        The title, then the edition, then the volume and part, joined with
        em dashes: "Gyandoh & Griffiths’ Sourcebook of the Constitutional
        Law of Ghana — Second Edition — Volume Two, Part II". Only what the
        page printed goes in, so a book with no edition gets no " — ".
        """
        if not self.display_title:
            return ""
        pieces = [self.display_title]
        if self.subtitle:
            pieces[0] = f"{self.display_title}: {self.subtitle}"
        for piece in (self.edition, self.volume_and_part):
            if piece:
                pieces.append(piece)
        return " — ".join(pieces)

    @property
    def creator(self) -> str:
        """Who the files say made the book: the editors or authors."""
        return " and ".join(self.people) if self.people else ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "display_title": self.display_title,
            "subtitle": self.subtitle,
            "edition": self.edition,
            "volume": self.volume,
            "part": self.part,
            "credit": self.credit,
            "people": list(self.people),
            "citation": self.citation,
            "publisher": self.publisher,
            "year": self.year,
            "source": self.source,
            "full_name": self.full_name,
        }


# --------------------------------------------------------------------------
# Case


def is_shouting(text: str) -> bool:
    """Whether a line is set in capitals throughout, as cover titles are."""
    letters = [character for character in text if character.isalpha()]
    if len(letters) < 2:
        return False
    upper = sum(character.isupper() for character in letters)
    return upper / len(letters) >= 0.9


def _cap_word(word: str) -> str:
    """One shouting word in title case; initials and acronyms left alone.

    "GRIFFITHS’" → "Griffiths’"; "S.", "O." and single letters stay; a word
    with a digit in it ("2d") is a citation, not a word; "O’BRIEN" → "O’Brien".
    """
    core = word.strip("()[]\"“”‘’'.,:;!?&")
    if not core:
        return word
    if len(core) == 1 or any(character.isdigit() for character in core):
        return word
    if "." in core:  # S.O. — initials
        return word

    def cap(piece: str) -> str:
        return piece[:1].upper() + piece[1:].lower() if piece else piece

    # Capitalise after an apostrophe only in the O’Brien shape — a single
    # letter before it — so "GRIFFITHS’S" keeps its possessive lower.
    parts = re.split(r"([’'\-])", word)
    out: list[str] = []
    for index, piece in enumerate(parts):
        if index % 2 == 1:
            out.append(piece)
            continue
        previous_word = parts[index - 2] if index >= 2 else None
        separator = parts[index - 1] if index >= 1 else ""
        if separator in ("’", "'") and not (previous_word and len(previous_word.strip("()")) == 1):
            out.append(piece.lower())
        else:
            out.append(cap(piece))
    return "".join(out)


def title_case(text: str) -> str:
    """Set a shouting line in title case; leave a mixed-case line alone.

    "GYANDOH & GRIFFITHS’ SOURCEBOOK OF THE CONSTITUTIONAL LAW OF GHANA"
    becomes "Gyandoh & Griffiths’ Sourcebook of the Constitutional Law of
    Ghana". A line the printer already set in mixed case ("Volume Two
    (Part I)") is what it is: the only wrong thing to do to it is guess.
    """
    text = " ".join(text.split())
    if not is_shouting(text):
        return text
    words = text.split(" ")
    out: list[str] = []
    for index, word in enumerate(words):
        bare = word.strip("()[]\"“”‘’'.,:;!?").casefold()
        first_or_last = index == 0 or index == len(words) - 1
        follows_colon = index > 0 and words[index - 1].endswith((":", "—", "-"))
        if bare in _SMALL_WORDS and not first_or_last and not follows_colon:
            out.append(word.lower())
        else:
            out.append(_cap_word(word))
    return " ".join(out)


# --------------------------------------------------------------------------
# Lines


def _lines(items: Iterable[Any]) -> list[tuple[str, Any]]:
    """Each printed line of a page with the block it came from.

    A block with newlines in it is several printed lines of one setting
    ("Edited by\\nKofi Kumado ..."); each line is judged on its own and the
    block is kept so its box can be read.
    """
    lines: list[tuple[str, Any]] = []
    for item in items:
        text = getattr(item, "text", "") or ""
        for line in text.split("\n"):
            clean = " ".join(line.split())
            if clean:
                lines.append((clean, item))
    return lines


def _normalise_edition(match: re.Match) -> str:
    token = match.group(1) or match.group(2)
    index = _number_index(token)
    if index is not None:
        return f"{_ORDINAL_WORDS[index].capitalize()} Edition"
    return f"{token.capitalize()} Edition"


def _normalise_volume(match: re.Match) -> str:
    index = _number_index(match.group(1))
    if index is None:
        return f"Volume {match.group(1).strip()}"
    return f"Volume {_NUMBER_WORDS[index].capitalize()}"


def _normalise_part(match: re.Match) -> str:
    index = _number_index(match.group(1))
    if index is None:
        return f"Part {match.group(1).strip()}"
    return f"Part {_ROMAN[index].upper()}"


def _is_metadata_line(line: str) -> bool:
    return bool(
        EDITION_RE.search(line)
        or VOLUME_RE.search(line)
        or PART_RE.search(line)
        or CREDIT_RE.search(line)
        or CITATION_RE.search(line)
        or COPYRIGHT_RE.search(line)
        or (IMPRINT_RE.match(line) and IMPRINT_WORDS.search(line))
    )


def _box_height(item: Any) -> float:
    box = getattr(item, "box", None)
    if not box or len(box) < 4:
        return 0.0
    try:
        return float(box[3])
    except (TypeError, ValueError):
        return 0.0


def _is_title_role(item: Any) -> bool:
    return (
        getattr(item, "kind", None) == "chapter"
        and (getattr(item, "role", None) or "title") == "title"
    ) or getattr(item, "role", None) == "title"


def _main_title_blocks(items: Sequence[Any]) -> list[Any]:
    """The block or run of blocks that carries the main title.

    Title-role blocks whose every line is metadata (an edition line filed
    as ``title``) are left out. Of the rest, the tallest box sets the
    measure: blocks at least ``_TITLE_RUN_HEIGHT`` of it, in page order and
    without a shorter block between them, are one printed title. Without
    boxes — a reading made before the reader reported them — every
    remaining title-role block is taken.
    """
    candidates = [
        item
        for item in items
        if _is_title_role(item)
        and (getattr(item, "text", "") or "").strip()
        and not all(_is_metadata_line(line) for line, _ in _lines([item]))
    ]
    if not candidates:
        return []
    tallest = max(_box_height(item) for item in candidates)
    if tallest <= 0:
        return candidates
    run: list[Any] = []
    for item in candidates:
        if _box_height(item) >= tallest * _TITLE_RUN_HEIGHT:
            run.append(item)
        elif run:
            break
    return run


def identity_from_items(items: Sequence[Any], *, source: str = "") -> BookIdentity:
    """Read one page's blocks into a :class:`BookIdentity`."""
    identity = BookIdentity(source=source)
    title_blocks = _main_title_blocks(items)
    if title_blocks:
        printed = " ".join(
            " ".join((getattr(item, "text", "") or "").split())
            for item in title_blocks
        )
        identity.title = printed
        identity.display_title = title_case(printed)

    title_ids = {id(item) for item in title_blocks}
    pending_credit: str | None = None
    subtitle_lines: list[str] = []
    all_lines = _lines(items)
    for position, (line, item) in enumerate(all_lines):
        if id(item) in title_ids:
            continue
        if pending_credit is not None:
            identity.credit = pending_credit
            identity.people = _split_people(line)
            pending_credit = None
            continue
        credit = CREDIT_RE.match(line)
        if credit:
            verb = line[: credit.end()]
            rest = line[credit.end():].strip(" :,—-")
            if rest:
                identity.credit = verb
                identity.people = _split_people(rest)
            else:
                pending_credit = verb
            continue
        edition = EDITION_RE.search(line)
        volume = VOLUME_RE.search(line)
        part = PART_RE.search(line)
        if edition and not identity.edition:
            identity.edition = _normalise_edition(edition)
        if volume and not identity.volume:
            identity.volume = _normalise_volume(volume)
        if part and not identity.part:
            identity.part = _normalise_part(part)
        if edition or volume or part:
            continue
        if CITATION_RE.match(line):
            # The citation form is on the next line, or after the words.
            after = line[CITATION_RE.match(line).end():].strip(" :")
            if after:
                identity.citation = after
            elif position + 1 < len(all_lines):
                identity.citation = all_lines[position + 1][0]
            continue
        if identity.citation and line == identity.citation:
            continue
        imprint = IMPRINT_RE.match(line)
        if imprint and (IMPRINT_WORDS.search(line) or position >= len(all_lines) - 2):
            identity.publisher = title_case(imprint.group(1).strip(" ,"))
            identity.year = imprint.group(2)
            continue
        if COPYRIGHT_RE.match(line):
            continue
        if _is_title_role(item) and identity.title and not subtitle_lines:
            # A smaller title-role block under the main title, not metadata:
            # the subtitle or the series line.
            subtitle_lines.append(title_case(line))
    identity.subtitle = " ".join(subtitle_lines)
    return identity


def _split_people(text: str) -> list[str]:
    """``"Kofi Kumado and S. O. Gyandoh Jr."`` → the two names."""
    text = text.strip().rstrip(".") if not re.search(r"\b(Jr|Sr|Snr|Jnr)\.$", text.strip()) else text.strip()
    parts = re.split(r"\s*(?:,|;|\band\b|&)\s*", text)
    return [part.strip() for part in parts if part.strip()]


# --------------------------------------------------------------------------
# Which sheet to read


def _candidate_sheets(entries: Sequence[Any]) -> list[tuple[str, Any]]:
    """The title page, then the front cover, then the first sheet with text.

    The title page is the authority: it is the one page a publisher sets
    to say what the book is. The front cover usually agrees but often omits
    the volume. The first sheet is the last resort for a book photographed
    without either.
    """
    found: list[tuple[str, Any]] = []
    for entry in entries:
        if getattr(entry, "excluded", False):
            continue
        if getattr(entry, "is_title_page", False):
            found.append(("title page", entry))
            break
    for entry in entries:
        if getattr(entry, "excluded", False):
            continue
        if getattr(entry, "is_cover", False) and getattr(entry, "cover_side", None) == "front":
            found.append(("front cover", entry))
            break
    for entry in entries:
        if getattr(entry, "excluded", False) or not getattr(entry, "items", None):
            continue
        if all(entry is not seen for _, seen in found):
            found.append(("first sheet", entry))
        break
    return found


def book_identity(draft_or_entries: Any) -> BookIdentity:
    """What the book calls itself, from its own pages.

    Takes a ``BookDraft`` or a sequence of ``BookPageEntry``. The title
    page is read first; when it yields no title, the front cover; then the
    first sheet that has any text. The result is empty — ``found`` is
    False — when none of them carries a title-role block, so a caller can
    fall back to the name a person typed.
    """
    entries = getattr(draft_or_entries, "entries", draft_or_entries) or ()
    for source, entry in _candidate_sheets(list(entries)):
        identity = identity_from_items(list(getattr(entry, "items", ()) or ()), source=source)
        if identity.found:
            return identity
    return BookIdentity()


__all__ = [
    "BookIdentity",
    "book_identity",
    "identity_from_items",
    "is_shouting",
    "title_case",
]
