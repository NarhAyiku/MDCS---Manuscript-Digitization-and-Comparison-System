"""A book names itself from its title page (EL-145).

The fixtures are the two real title pages — Volume Two, Part I and Part II
of one second edition — shortened to the blocks the layout reader filed,
with the box heights it reported. Both parts carry the same main title, so
the test that matters most is that the two yield different full names.
"""

from __future__ import annotations

import unittest

from mdcs.book_identity import (
    BookIdentity,
    book_identity,
    identity_from_items,
    title_case,
)
from mdcs.complete_book import (
    CHAPTER,
    PARAGRAPH,
    SPECIAL,
    BookDraft,
    BookPageEntry,
    PageItem,
)
from mdcs.complete_book_export import FILENAME_MAX, book_filename

MAIN_TITLE = "GYANDOH & GRIFFITHS’\nSOURCEBOOK OF THE\nCONSTITUTIONAL LAW OF GHANA"
DISPLAY_TITLE = "Gyandoh & Griffiths’ Sourcebook of the Constitutional Law of Ghana"


def _box(height: float) -> tuple[float, float, float, float]:
    return (0.3, 0.3, 0.4, height)


def part_one_title_page() -> list[PageItem]:
    """Sheet 2 of the Part I book: the title as one block, the rest filed
    as ``special_passage other``."""
    return [
        PageItem(CHAPTER, MAIN_TITLE, block_kind="page_header", role="title", box=_box(0.075)),
        PageItem(SPECIAL, "Second Edition", block_kind="special_passage", role="other", box=_box(0.018)),
        PageItem(SPECIAL, "Volume Two (Part I)", block_kind="special_passage", role="other", box=_box(0.017)),
        PageItem(SPECIAL, "Edited by\nKofi Kumado and S. O. Gyandoh Jr.", block_kind="special_passage", role="other", box=_box(0.034)),
        PageItem(SPECIAL, "This book may be cited as\n2 G & G 1 (2d)", block_kind="special_passage", role="other", box=_box(0.034)),
        PageItem(SPECIAL, "BLACK MASK LTD, 2010", block_kind="special_passage", role="other", box=_box(0.019)),
    ]


def part_two_title_page() -> list[PageItem]:
    """Sheet 1 of the Part II book: every line filed as ``page_header
    title``, so only the box heights tell the title from the edition."""
    return [
        PageItem(CHAPTER, MAIN_TITLE, block_kind="page_header", role="title", box=_box(0.075)),
        PageItem(CHAPTER, "Second Edition", block_kind="page_header", role="title", box=_box(0.018)),
        PageItem(CHAPTER, "Volume Two (Part II)", block_kind="page_header", role="title", box=_box(0.018)),
        PageItem(CHAPTER, "Edited by\nKofi Kumado and S. O. Gyandoh Jr.", block_kind="page_header", role="title", box=_box(0.036)),
        PageItem(CHAPTER, "This book may be cited as\n2 G & G 739 (2d)", block_kind="page_header", role="title", box=_box(0.035)),
        PageItem(CHAPTER, "BLACK MASK LTD, 2010", block_kind="page_header", role="title", box=_box(0.019)),
    ]


def part_one_cover() -> list[PageItem]:
    """Sheet 1 of the Part I book: the title as four blocks, one per line."""
    return [
        PageItem(CHAPTER, "GYANDOH & GRIFFITHS’", role="title", box=_box(0.042)),
        PageItem(CHAPTER, "SOURCEBOOK OF THE", role="title", box=_box(0.042)),
        PageItem(CHAPTER, "CONSTITUTIONAL", role="title", box=_box(0.042)),
        PageItem(CHAPTER, "LAW OF GHANA", role="title", box=_box(0.041)),
        PageItem(PARAGRAPH, "Edited by", box=_box(0.02)),
        PageItem(PARAGRAPH, "Kofi Kumado and S. O. Gyandoh Jr.", box=_box(0.021)),
    ]


def _entry(position: int, items: list[PageItem], **flags) -> BookPageEntry:
    entry = BookPageEntry(
        page_id=f"p{position}",
        name=f"p{position}.jpg",
        position=position,
        printed_number=None,
        display_number="",
        number_source="none",
        section="FRONT_MATTER",
        items=items,
        has_reading=True,
    )
    for name, value in flags.items():
        setattr(entry, name, value)
    return entry


class RealTitlePageTests(unittest.TestCase):
    def test_part_one(self) -> None:
        identity = identity_from_items(part_one_title_page(), source="title page")
        self.assertEqual(identity.display_title, DISPLAY_TITLE)
        self.assertEqual(identity.edition, "Second Edition")
        self.assertEqual(identity.volume, "Volume Two")
        self.assertEqual(identity.part, "Part I")
        self.assertEqual(identity.credit, "Edited by")
        self.assertEqual(identity.people, ["Kofi Kumado", "S. O. Gyandoh Jr."])
        self.assertEqual(identity.creator, "Kofi Kumado and S. O. Gyandoh Jr.")
        self.assertEqual(identity.citation, "2 G & G 1 (2d)")
        self.assertEqual((identity.publisher, identity.year), ("Black Mask Ltd", "2010"))
        self.assertEqual(
            identity.full_name,
            f"{DISPLAY_TITLE} — Second Edition — Volume Two, Part I",
        )

    def test_part_two_filed_entirely_as_title_blocks(self) -> None:
        identity = identity_from_items(part_two_title_page())
        self.assertEqual(identity.display_title, DISPLAY_TITLE)
        self.assertEqual(identity.part, "Part II")
        self.assertEqual(identity.citation, "2 G & G 739 (2d)")
        self.assertEqual(
            identity.full_name,
            f"{DISPLAY_TITLE} — Second Edition — Volume Two, Part II",
        )

    def test_the_two_parts_get_different_names(self) -> None:
        one = identity_from_items(part_one_title_page()).full_name
        two = identity_from_items(part_two_title_page()).full_name
        self.assertNotEqual(one, two)
        self.assertEqual(one.rsplit(" ", 1)[0], two.rsplit(" ", 1)[0])

    def test_a_cover_set_one_line_per_block_is_one_title(self) -> None:
        identity = identity_from_items(part_one_cover())
        self.assertEqual(identity.display_title, DISPLAY_TITLE)
        self.assertEqual(identity.people, ["Kofi Kumado", "S. O. Gyandoh Jr."])
        self.assertEqual(identity.full_name, DISPLAY_TITLE)  # no edition printed

    def test_volume_and_part_are_normalised(self) -> None:
        for printed, expected in (
            ("VOLUME TWO PART 1", "Volume Two, Part I"),
            ("Vol. 2, Part II", "Volume Two, Part II"),
            ("Volume II", "Volume Two"),
            ("Part Three", "Part III"),
        ):
            identity = identity_from_items(
                [PageItem(CHAPTER, "A TITLE", role="title"), PageItem(SPECIAL, printed)]
            )
            self.assertEqual(identity.volume_and_part, expected, printed)

    def test_edition_is_normalised(self) -> None:
        for printed, expected in (
            ("2nd Edition", "Second Edition"),
            ("SECOND EDITION", "Second Edition"),
            ("Third Revised Edition", "Third Edition"),
            ("Revised Edition", "Revised Edition"),
        ):
            identity = identity_from_items(
                [PageItem(CHAPTER, "A TITLE", role="title"), PageItem(SPECIAL, printed)]
            )
            self.assertEqual(identity.edition, expected, printed)

    def test_by_line_gives_the_author(self) -> None:
        identity = identity_from_items(
            [PageItem(CHAPTER, "AKAN MMEBUSƐM", role="title"), PageItem(PARAGRAPH, "by J. G. Christaller")]
        )
        self.assertEqual(identity.people, ["J. G. Christaller"])
        self.assertEqual(identity.display_title, "Akan Mmebusɛm")


class TitleCaseTests(unittest.TestCase):
    def test_shouting_capitals(self) -> None:
        self.assertEqual(
            title_case("GYANDOH & GRIFFITHS’ SOURCEBOOK OF THE CONSTITUTIONAL LAW OF GHANA"),
            DISPLAY_TITLE,
        )
        self.assertEqual(title_case("THE BOOK OF ITS OWN NAME"), "The Book of Its Own Name")
        self.assertEqual(title_case("A HISTORY OF THE GOLD COAST AND ASHANTI"), "A History of the Gold Coast and Ashanti")

    def test_initials_acronyms_and_apostrophes(self) -> None:
        self.assertEqual(title_case("S. O. GYANDOH & CO"), "S. O. Gyandoh & Co")
        self.assertEqual(title_case("O’BRIEN’S GUIDE"), "O’Brien’s Guide")
        self.assertEqual(title_case("2 G & G 739 (2d)"), "2 G & G 739 (2d)")

    def test_mixed_case_is_left_alone(self) -> None:
        for text in ("Volume Two (Part I)", "Akan Mmebusɛm", "The GNU Manual"):
            self.assertEqual(title_case(text), text)


class SourceOrderTests(unittest.TestCase):
    def test_title_page_first(self) -> None:
        draft = BookDraft(
            title="",
            author="",
            entries=[
                _entry(1, part_one_cover(), is_cover=True, cover_side="front"),
                _entry(2, part_one_title_page(), is_title_page=True),
            ],
        )
        identity = book_identity(draft)
        self.assertEqual(identity.source, "title page")
        self.assertEqual(identity.part, "Part I")

    def test_then_the_front_cover(self) -> None:
        entries = [
            _entry(1, part_one_cover(), is_cover=True, cover_side="front"),
            _entry(2, [PageItem(PARAGRAPH, "The text begins.")]),
        ]
        identity = book_identity(entries)
        self.assertEqual(identity.source, "front cover")
        self.assertEqual(identity.display_title, DISPLAY_TITLE)

    def test_then_the_first_sheet(self) -> None:
        entries = [
            _entry(1, [PageItem(CHAPTER, "KASA BI", role="title"), PageItem(PARAGRAPH, "Text.")]),
        ]
        identity = book_identity(entries)
        self.assertEqual(identity.source, "first sheet")
        self.assertEqual(identity.display_title, "Kasa Bi")

    def test_nothing_found_is_empty_so_the_typed_title_stands(self) -> None:
        identity = book_identity([_entry(1, [PageItem(PARAGRAPH, "Just text.")])])
        self.assertFalse(identity.found)
        self.assertEqual(identity.full_name, "")
        self.assertEqual(identity, BookIdentity())
        draft = BookDraft(title="Typed Name", author="", identity=identity)
        self.assertEqual(draft.full_name, "Typed Name")
        self.assertEqual(draft.display_title, "Typed Name")

    def test_a_typed_title_is_kept_as_typed(self) -> None:
        identity = identity_from_items(part_two_title_page())
        draft = BookDraft(title="My Name", author="", identity=identity, title_typed=True)
        self.assertEqual(draft.full_name, "My Name")
        untyped = BookDraft(title=identity.title, author="", identity=identity)
        self.assertEqual(untyped.display_title, DISPLAY_TITLE)
        self.assertTrue(untyped.full_name.endswith("Part II"))


class FilenameTests(unittest.TestCase):
    def test_keeps_the_books_own_punctuation(self) -> None:
        name = f"{DISPLAY_TITLE} — Second Edition — Volume Two, Part II"
        self.assertEqual(book_filename(name, "docx"), f"{name}.docx")

    def test_drops_only_what_file_systems_refuse(self) -> None:
        self.assertEqual(book_filename('a/b\\c:d*e?f"g<h>i|j', "pdf"), "abcdefghij.pdf")
        self.assertEqual(book_filename("Keep & ’ — , ( ) !", "pdf"), "Keep & ’ — , ( ) !.pdf")

    def test_caps_long_names_at_a_word(self) -> None:
        name = book_filename("word " * 60, "pdf")
        self.assertLessEqual(len(name), FILENAME_MAX + len(".pdf"))
        self.assertTrue(name.endswith("word.pdf"), name)

    def test_blank_falls_back(self) -> None:
        self.assertEqual(book_filename("  ", "docx"), "Complete Book.docx")


if __name__ == "__main__":
    unittest.main()
