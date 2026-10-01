"""Reading page order from the text, and showing what could not be read.

Two questions are settled here.

The first is how one sheet follows another. A printed page number is one
witness; the sentence running across the foot of one sheet onto the head of
the next is a second, independent one. On a photographed book the folio is
often the weaker witness — it sits at the very edge of the sheet, which is
where a hand-held photograph clips — so the two have to be able to correct
each other rather than one silently winning.

The second is what happens where the reader could not make out the words.
Nothing may be invented, and the gap must be impossible to miss during
review.
"""

from __future__ import annotations

import unittest

from mdcs.complete_book import (
    BODY,
    CHAPTER,
    FRONT_MATTER,
    PARAGRAPH,
    UNREADABLE_PLACEHOLDER,
    BookPageEntry,
    PageItem,
    _apply_continuity,
    _review_roman_folios,
    mark_unreadable,
)
from mdcs.continuity import (
    JOIN_BROKEN,
    JOIN_CLEAN,
    JOIN_CONTINUES,
    JOIN_UNKNOWN,
)


class PageBreakTests(unittest.TestCase):
    """What the text says about two sheets being consecutive."""

    def _kind(self, tail, head) -> str:
        from mdcs.continuity import classify_break_text

        return classify_break_text(tail, head).kind

    def test_a_sentence_carrying_over_says_the_sheets_are_consecutive(
        self,
    ) -> None:
        self.assertEqual(
            self._kind("he walked slowly", "down the road."), JOIN_CONTINUES
        )

    def test_a_word_split_by_a_hyphen_carries_over(self) -> None:
        self.assertEqual(
            self._kind("the constitu-", "tion of the state."), JOIN_CONTINUES
        )

    def test_a_finished_sentence_says_nothing_either_way(self) -> None:
        self.assertEqual(
            self._kind("It ended here.", "A new thing began."), JOIN_CLEAN
        )

    def test_an_interrupted_sentence_with_no_continuation_is_broken(
        self,
    ) -> None:
        self.assertEqual(
            self._kind("a full stop is missing here", "But This Starts Fresh."),
            JOIN_BROKEN,
        )

    def test_a_dangling_word_carries_over_even_onto_a_capital(self) -> None:
        """The case a lowercase-only rule gets wrong.

        "...Trusteeship Order in" / "Council 1949..." is one sentence, but
        the continuation opens on a proper noun. The last word of the first
        sheet is what settles it: "in" cannot end anything.
        """
        self.assertEqual(
            self._kind(
                "Amendment of the Trusteeship Order in",
                "Council 1949 Sections 7 and 8 also amended.",
            ),
            JOIN_CONTINUES,
        )

    def test_a_new_labelled_field_means_the_previous_one_had_ended(
        self,
    ) -> None:
        """Catalogues and statute books are written in labelled fields.

        They routinely end without a full stop, which would otherwise read
        as an interrupted sentence at nearly every page break.
        """
        self.assertEqual(
            self._kind(
                "Sources: Ordinances 1927",
                "Contents: Definition and regulations of the use of land.",
            ),
            JOIN_CLEAN,
        )

    def test_an_unread_or_headed_sheet_gives_no_verdict(self) -> None:
        self.assertEqual(self._kind(None, "anything"), JOIN_UNKNOWN)
        self.assertEqual(self._kind("anything", None), JOIN_UNKNOWN)


def _entry(
    position: int,
    *,
    name: str | None = None,
    printed: int | None = None,
    tail: str | None = None,
    head: str | None = None,
    blank: bool = False,
) -> BookPageEntry:
    from mdcs.complete_book import BODY, NUMBER_NONE

    return BookPageEntry(
        page_id=f"page-{position:04d}",
        name=name or f"sheet {position}",
        position=position,
        printed_number=printed,
        display_number="",
        number_source=NUMBER_NONE,
        section=BODY,
        flow_tail=tail,
        flow_head=head,
        is_blank=blank,
        has_reading=True,
    )


class ContinuityPassTests(unittest.TestCase):
    """How the two witnesses arbitrate each other across a whole book."""

    def test_a_carried_sentence_confirms_the_order_of_an_unnumbered_sheet(
        self,
    ) -> None:
        first = _entry(1, tail="the argument continues")
        second = _entry(2, head="onto the following sheet.")
        notices: list[str] = []

        _apply_continuity([first, second], notices)

        self.assertEqual(second.join_before, JOIN_CONTINUES)
        self.assertTrue(second.order_confirmed_by_text)
        self.assertEqual(notices, [])

    def test_a_folio_that_skips_while_the_text_runs_on_is_reported(
        self,
    ) -> None:
        """The valuable catch: the number is wrong, not the pages missing."""
        first = _entry(1, printed=132, tail="the section applies")
        second = _entry(2, printed=480, head="to every province.")
        notices: list[str] = []

        _apply_continuity([first, second], notices)

        self.assertEqual(len(notices), 1)
        self.assertIn("347 page(s) out", notices[0])
        self.assertIn("misread", notices[0])

    def test_an_interrupted_sentence_with_no_folios_suggests_a_missing_sheet(
        self,
    ) -> None:
        first = _entry(1, name="a.jpg", tail="the sentence breaks off")
        second = _entry(2, name="b.jpg", head="Something Else Entirely.")
        notices: list[str] = []

        _apply_continuity([first, second], notices)

        self.assertEqual(len(notices), 1)
        self.assertIn("may be missing", notices[0])
        self.assertIn("a.jpg → b.jpg", notices[0])

    def test_consecutive_folios_outrank_an_unpunctuated_line(self) -> None:
        """The folios agree, so this is a page note and not a book problem."""
        first = _entry(1, printed=25, tail="a line with no full stop")
        second = _entry(2, printed=26, head="Another line entirely.")
        notices: list[str] = []

        _apply_continuity([first, second], notices)

        self.assertEqual(len(notices), 1)
        self.assertIn("nothing is missing", notices[0])
        # The detail belongs on the sheet, where a reviewer will see it.
        self.assertTrue(
            any("does not carry it on" in w for w in second.warnings)
        )

    def test_a_blank_leaf_never_reads_as_an_interrupted_sentence(
        self,
    ) -> None:
        first = _entry(1, tail="text stops abruptly")
        blank = _entry(2, blank=True)
        third = _entry(3, head="New text begins.")
        notices: list[str] = []

        _apply_continuity([first, blank, third], notices)

        self.assertEqual(blank.join_before, JOIN_UNKNOWN)
        self.assertEqual(third.join_before, JOIN_UNKNOWN)
        self.assertEqual(notices, [])

    def test_many_unpunctuated_breaks_collapse_into_one_notice(self) -> None:
        entries = []
        for index in range(1, 13):
            entries.append(
                _entry(
                    index,
                    printed=index,
                    tail="ends without a stop",
                    head="Starts Fresh.",
                )
            )
        notices: list[str] = []

        _apply_continuity(entries, notices)

        self.assertEqual(len(notices), 1)
        self.assertIn("11 sheets end mid-sentence", notices[0])


class UnreadableTextTests(unittest.TestCase):
    """A hole in the page is shown as a hole, never quietly closed."""

    def test_an_unreadable_span_becomes_a_gap_the_reviewer_can_fill(
        self,
    ) -> None:
        text, count = mark_unreadable(
            "transmitted in any fo⟦unclear⟧ by any means"
        )
        self.assertEqual(count, 1)
        self.assertEqual(
            text, f"transmitted in any fo{UNREADABLE_PLACEHOLDER} by any means"
        )

    def test_every_span_is_counted(self) -> None:
        text, count = mark_unreadable("⟦unclear⟧ and ⟦ unclear ⟧ and ⟦UNCLEAR⟧")
        self.assertEqual(count, 3)
        self.assertNotIn("unclear", text)

    def test_text_with_nothing_missing_is_returned_unchanged(self) -> None:
        original = "An ordinary sentence, complete in itself."
        text, count = mark_unreadable(original)
        self.assertEqual(count, 0)
        self.assertEqual(text, original)

    def test_the_placeholder_is_a_bracketed_gap_not_a_word(self) -> None:
        """A word like "unclear" could survive into a final copy unnoticed."""
        self.assertTrue(UNREADABLE_PLACEHOLDER.startswith("["))
        self.assertTrue(UNREADABLE_PLACEHOLDER.endswith("]"))
        self.assertFalse(any(c.isalpha() for c in UNREADABLE_PLACEHOLDER))


def _numbered(
    position: int,
    number: int | None,
    numeral: str = "arabic",
    *,
    text: str = "",
    items: list[PageItem] | None = None,
    versus_at: int | None = None,
) -> BookPageEntry:
    from mdcs.complete_book import NUMBER_NONE

    return BookPageEntry(
        page_id=f"page-{position:04d}",
        name=f"sheet {position}",
        position=position,
        printed_number=number,
        display_number="",
        number_source=NUMBER_NONE,
        section=FRONT_MATTER if numeral == "roman" else BODY,
        printed_numeral=numeral,
        printed_text=text,
        items=items or [PageItem(PARAGRAPH, "body text")],
        versus_at=versus_at,
        versus_text="v" if versus_at is not None else "",
        has_reading=True,
    )


class RomanFolioReviewTests(unittest.TestCase):
    """A roman folio the neighbouring sheets contradict is given up.

    UAT 2026-10-01, cloud book a1159938, page 129: the "v" of "ALUWAH and
    Others v BARTLETT" was read as the folio and printed between 128 and
    130, and the case name lost its "v".
    """

    def _case_name_items(self) -> list[PageItem]:
        return [
            PageItem(CHAPTER, "ALUWAH and Others", role="title"),
            PageItem(
                CHAPTER,
                "BARTLETT (DISTRICT COMMISSIONER) and F. G. CROWTHER",
                role="title",
            ),
            PageItem(PARAGRAPH, "Appeal from the Divisional Court."),
        ]

    def test_a_versus_among_arabic_folios_goes_back_into_the_heading(
        self,
    ) -> None:
        aluwah = _numbered(
            2, 5, "roman", text="v", items=self._case_name_items(), versus_at=1
        )
        entries = [_numbered(1, 128), aluwah, _numbered(3, 130)]
        _review_roman_folios(entries)
        self.assertIsNone(aluwah.printed_number)
        self.assertEqual(aluwah.section, BODY)
        self.assertEqual(
            [item.text for item in aluwah.items][:3],
            [
                "ALUWAH and Others",
                "v",
                "BARTLETT (DISTRICT COMMISSIONER) and F. G. CROWTHER",
            ],
        )
        self.assertEqual(aluwah.items[1].kind, PARAGRAPH)
        self.assertTrue(any("case name" in w for w in aluwah.warnings))
        # Nothing is done to the arabic neighbours.
        self.assertEqual(entries[0].printed_number, 128)
        self.assertEqual(entries[2].printed_number, 130)

    def test_a_versus_shape_supported_by_roman_neighbours_is_a_folio(
        self,
    ) -> None:
        # Front matter: iv, then a page v with two capitalised headings.
        preface = _numbered(
            2,
            5,
            "roman",
            text="v",
            items=[
                PageItem(CHAPTER, "PREFACE", role="title"),
                PageItem(CHAPTER, "TO THE FIRST EDITION", role="section"),
            ],
            versus_at=1,
        )
        entries = [_numbered(1, 4, "roman", text="iv"), preface, _numbered(3, 1)]
        _review_roman_folios(entries)
        self.assertEqual(preface.printed_number, 5)
        self.assertEqual(preface.section, FRONT_MATTER)
        self.assertEqual(len(preface.items), 2)
        self.assertEqual(preface.warnings, [])

    def test_a_stray_roman_folio_between_arabic_ones_is_not_printed(
        self,
    ) -> None:
        stray = _numbered(2, 11, "roman", text="xi")
        entries = [_numbered(1, 120), stray, _numbered(3, 122)]
        _review_roman_folios(entries)
        self.assertIsNone(stray.printed_number)
        self.assertEqual(stray.section, BODY)
        warning = " ".join(stray.warnings)
        self.assertIn("“xi”", warning)
        self.assertIn("120", warning)
        self.assertIn("122", warning)
        # Its text was no versus line, so nothing is put into the page.
        self.assertEqual([item.text for item in stray.items], ["body text"])

    def test_the_one_roman_folio_of_a_short_front_matter_is_kept(self) -> None:
        # No roman neighbour to support it, no arabic sheet before it:
        # the ordinary case of a thin front matter, left exactly as read.
        only = _numbered(1, 3, "roman", text="iii")
        entries = [only, _numbered(2, 1), _numbered(3, 2)]
        _review_roman_folios(entries)
        self.assertEqual(only.printed_number, 3)
        self.assertEqual(only.section, FRONT_MATTER)
        self.assertEqual(only.warnings, [])

    def test_roman_folios_a_few_places_apart_support_each_other(self) -> None:
        # vii then x with one sheet between: a missing photograph, not a
        # misread folio. Both stay.
        first = _numbered(1, 7, "roman", text="vii")
        second = _numbered(3, 10, "roman", text="x")
        entries = [first, _numbered(2, None), second, _numbered(4, 1)]
        _review_roman_folios(entries)
        self.assertEqual((first.printed_number, second.printed_number), (7, 10))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
