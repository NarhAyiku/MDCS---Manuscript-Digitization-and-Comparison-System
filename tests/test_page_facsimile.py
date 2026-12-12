"""The facsimile planner's own rules, tested on their own.

The planner is otherwise exercised through the editions (test_complete_book,
test_cloud_store_adapter). What lives here are the rules that decide what
the planner is *given* — the first of them the line endings a reader
carries inside a quotation, found on the real sourcebook (UAT 2026-10-01).
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cloud_fakes import FakeDatabase, FakeObjectStore  # noqa: E402

from mdcs import complete_book_export, page_facsimile  # noqa: E402
from mdcs.cloud import db as cloud_db  # noqa: E402
from mdcs.cloud import store_adapter  # noqa: E402
from mdcs.complete_book import (  # noqa: E402
    BODY,
    NUMBER_PRINTED,
    PARAGRAPH,
    SECTION,
    SPECIAL,
    BookDraft,
    BookPageEntry,
    PageItem,
)
from mdcs.layout import (  # noqa: E402
    BoundingBox,
    EmphasisSpan,
    LayoutBlock,
    LayoutDocument,
)

#: A quotation as the reader carries it: one entry per printed line of the
#: original, which was set in a narrower measure than any output column.
QUOTATION = (
    "“The words actually used by me, the appellant, at the two meetings were fair\n"
    "comments on matters of public interest. The matters in question were at the\n"
    "time of general public interest and concern, and the statements were not made\n"
    "with intent to scandalize the Assizes or the Court of Appeal, but were fair\n"
    "comments. The court below ought to have so found.”"
)


def quotation(role: str = "block_quote", text: str = QUOTATION) -> PageItem:
    return PageItem(SPECIAL, text, block_kind="special_passage", role=role)


class FlowedTextTests(unittest.TestCase):
    """A prose quotation reflows; verse, lists and real breaks do not."""

    def test_a_quotations_line_endings_become_soft(self) -> None:
        text = page_facsimile.flowed_text(quotation())
        self.assertNotIn("\n", text)
        self.assertIn("were fair comments on matters", text)

    def test_the_text_keeps_its_length_so_emphasis_still_points_right(self) -> None:
        # An emphasis span is a pair of character offsets into the text; a
        # break that became a space must not move a single character.
        item = quotation()
        self.assertEqual(len(page_facsimile.flowed_text(item)), len(item.text))

    def test_numbered_items_a_colon_and_a_blank_line_keep_their_breaks(self) -> None:
        text = (
            "The plaintiff claims:\n"
            "(1) An injunction against the two defendants, who are or were at the\n"
            "time of this suit the District Commissioner,\n"
            "(2) Her second claim is for an Order that the said Inquiry Notes of\n"
            "evidence be brought into Court.\n"
            "\n"
            "The learned Judge dismissed the action."
        )
        flowed = page_facsimile.flowed_text(quotation(text=text))
        self.assertEqual(
            flowed.split("\n"),
            [
                "The plaintiff claims:",
                "(1) An injunction against the two defendants, who are or were at "
                "the time of this suit the District Commissioner,",
                "(2) Her second claim is for an Order that the said Inquiry Notes "
                "of evidence be brought into Court.",
                "",
                "The learned Judge dismissed the action.",
            ],
        )

    def test_verse_drum_poetry_and_lists_keep_every_line(self) -> None:
        for role in ("poetry", "drum_verse", "list", "other"):
            item = quotation(role=role)
            self.assertIs(page_facsimile.flowed_text(item), item.text, role)

    def test_a_body_paragraph_and_a_heading_are_left_alone(self) -> None:
        # The copyright page's address is a paragraph whose breaks are its
        # wording; a title set over three lines is three lines.
        address = PageItem(
            PARAGRAPH, "Published by\nBlack Mask Limited\nP. O. Box CT 770,"
        )
        self.assertIs(page_facsimile.flowed_text(address), address.text)

    def test_an_untouched_item_is_returned_itself(self) -> None:
        item = quotation(role="list")
        self.assertIs(page_facsimile.flowed_item(item), item)


class PlannedQuotationTests(unittest.TestCase):
    """Through the real draft and planner: the placed block carries the
    reflowed text, so both editions set it as one flowing paragraph."""

    def setUp(self) -> None:
        self.database = FakeDatabase()
        self.objects = FakeObjectStore()
        self.book_id = self.database.create_book(title="Thompson v. A-G")
        self.database.create_page_stubs(
            self.book_id,
            [
                cloud_db.PageStub(
                    page_number=1,
                    source_key=f"books/{self.book_id}/source/b/0001",
                    source_index=0,
                    source_name="sheet-1.jpg",
                )
            ],
        )
        body = (
            "VAN LARE, J.A. delivered the ruling of the court. In this matter "
            "we allowed Dr. Danquah to argue both his application for extension "
            "of time within which to appeal and for leave to appeal together, "
            "and the applicant alleges as follows:"
        )
        document = LayoutDocument(
            page_id=f"{self.book_id}-p00001",
            source_sha256="0" * 64,
            extraction_id="extraction-1",
            provider="openai",
            model="gpt-5.6-terra",
            created_at="2026-10-01T00:00:00+00:00",
            blocks=[
                LayoutBlock(
                    id="b1",
                    kind="body_paragraph",
                    order=0,
                    text=body,
                    bounding_box=BoundingBox(x=0.12, y=0.10, width=0.76, height=0.12),
                ),
                LayoutBlock(
                    id="q1",
                    kind="special_passage",
                    order=1,
                    text=QUOTATION,
                    role="block_quote",
                    bounding_box=BoundingBox(x=0.18, y=0.24, width=0.64, height=0.10),
                ),
                LayoutBlock(
                    id="l1",
                    kind="special_passage",
                    order=2,
                    text="(a) the first ground\n(b) the second ground",
                    role="list",
                    bounding_box=BoundingBox(x=0.18, y=0.36, width=0.64, height=0.05),
                ),
                # One printed line, boxed tight to its own ink: narrower
                # than the words measure at the book's size.
                LayoutBlock(
                    id="b2",
                    kind="body_paragraph",
                    order=3,
                    text="Applications refused.",
                    bounding_box=BoundingBox(x=0.12, y=0.44, width=0.10, height=0.018),
                ),
            ],
        )
        self.database.write_page_result(
            book_id=self.book_id,
            page_number=1,
            text="\n".join(block.text for block in document.blocks),
            document=document.model_dump(mode="json"),
            image_key=f"books/{self.book_id}/pages/00001.png",
            provider="openai",
            model="gpt-5.6-terra",
            word_count=len(body.split()) + len(QUOTATION.split()),
            unclear_count=0,
        )
        self.patchers = [
            patch.object(store_adapter, "db", self.database),
            patch.object(store_adapter, "objects", self.objects),
        ]
        for patcher in self.patchers:
            patcher.start()

    def tearDown(self) -> None:
        for patcher in reversed(self.patchers):
            patcher.stop()

    def test_the_placed_quotation_is_one_flowing_block(self) -> None:
        with store_adapter.load_cloud_book(self.book_id) as store:
            draft = store_adapter.book_draft(store)
        measurer, _ = complete_book_export._reportlab_measurer(set(QUOTATION))
        _, layouts = page_facsimile.plan_book(draft, measurer)
        (layout,) = layouts.values()
        specials = [block for block in layout.blocks if block.item.kind == SPECIAL]
        self.assertEqual(len(specials), 2)
        quote, listing = specials
        self.assertNotIn("\n", "".join(run.text for run in quote.runs))
        self.assertIn("\n", "".join(run.text for run in listing.runs))

    def test_a_line_boxed_tight_to_its_ink_is_not_wrapped(self) -> None:
        """"Applications refused." printed on one line; its box, traced to
        the ink, is narrower than the words at the book's size. The page
        set it as "Applications" over "refused.", the first stretched by
        justification (UAT 2026-10-01, page 400). One printed line stays
        one line."""
        with store_adapter.load_cloud_book(self.book_id) as store:
            draft = store_adapter.book_draft(store)
        measurer, _ = complete_book_export._reportlab_measurer(set(QUOTATION))
        _, layouts = page_facsimile.plan_book(draft, measurer)
        (layout,) = layouts.values()
        (short,) = [
            block for block in layout.blocks if block.item.text == "Applications refused."
        ]
        self.assertEqual(short.height, short.leading, "one printed line stays one line")
        self.assertAlmostEqual(
            short.width, layout.metrics.measure - short.x, places=1,
            msg="the column, not the box",
        )


def half_em(text: str, size: float, bold: bool, italic: bool) -> float:
    """A measurer in which every character is half an em wide."""
    return 0.5 * size * len(text)


#: The synthetic book's text block: 0.76 of the photograph wide from
#: x = 0.12, first line at y = 0.10 — so one unit of width is PAGE_WIDTH
#: points and one unit of height is PAGE_WIDTH × 4/3 points.
BLOCK_LEFT, BLOCK_WIDTH, BLOCK_TOP = 0.12, 0.76, 0.10
#: Paragraphs of unequal length, as a page has them: 44 lines in all. At
#: a size too large, the long ones gain a line before the short ones do,
#: and the boxes stop agreeing on a pitch.
PARAGRAPH_LINES = (14, 11, 8, 5, 3, 3)
LINES_PER_PAGE = sum(PARAGRAPH_LINES)
#: In half_em at the sizes the planner tries, fourteen four-letter words
#: fill a line of the block from 10 to 10.5 pt (thirteen on an indented
#: first line); the agreement is flat across those sizes and the planner
#: takes the largest.
WORDS_PER_LINE = 14


def photographed_book(pitch_units: float, pages: int = 6, boxed: bool = True) -> BookDraft:
    """A book of ``pages`` full pages of 44 lines each, every line
    ``pitch_units`` of the photograph apart, boxed the way a reader boxes
    them: from the first line's ascenders to the last line's descenders,
    a third of a line short of lines × pitch."""
    entries = []
    for number in range(1, pages + 1):
        items = []
        line = 0
        for lines in PARAGRAPH_LINES:
            top = BLOCK_TOP + line * pitch_units
            height = (lines - page_facsimile.BOX_LINE_SLACK) * pitch_units
            items.append(
                PageItem(
                    PARAGRAPH,
                    " ".join(["word"] * (WORDS_PER_LINE * lines - 1)),
                    style="first-line-indent:yes",
                    box=(BLOCK_LEFT, top, BLOCK_WIDTH, height) if boxed else None,
                )
            )
            line += lines
        entries.append(
            BookPageEntry(
                page_id=f"p{number}",
                name=f"sheet-{number}.jpg",
                position=number,
                printed_number=number,
                display_number=str(number),
                number_source=NUMBER_PRINTED,
                section=BODY,
                items=items,
                has_reading=True,
            )
        )
    return BookDraft(title="Forty-four lines", author="", entries=entries)


class DerivedMetricsTests(unittest.TestCase):
    """The text block's foot, the leading and the lines a page carries are
    read off the fullest photographs (UAT 2026-10-01: pages 15 and 150 set
    short of the photograph, with the bottom of the page left blank)."""

    def foot_of(self, pitch_units: float) -> float:
        """Where the fixture's lowest box ends on the finished page."""
        lowest = BLOCK_TOP + (LINES_PER_PAGE - page_facsimile.BOX_LINE_SLACK) * pitch_units
        vscale = page_facsimile.PAGE_WIDTH * page_facsimile.DEFAULT_ASPECT
        return BLOCK_TOP * vscale + (lowest - BLOCK_TOP) * vscale

    def test_a_book_of_44_line_pages_carries_44_lines_at_the_derived_leading(self) -> None:
        metrics, layouts = page_facsimile.plan_book(photographed_book(0.019), half_em)
        self.assertTrue(metrics.from_boxes)
        self.assertEqual(metrics.lines_per_page, 44)
        # The pitch is the photograph's: 0.019 of its height, in points.
        self.assertAlmostEqual(
            metrics.pitch, 0.019 * page_facsimile.PAGE_WIDTH * page_facsimile.DEFAULT_ASPECT, delta=0.1
        )
        self.assertLessEqual(metrics.leading, metrics.pitch)
        self.assertEqual(round(metrics.text_height / metrics.leading), 44)
        for layout in layouts.values():
            self.assertEqual(sum(block.lines for block in layout.blocks), 44)
            self.assertTrue(layout.fits)
            self.assertEqual(layout.squeeze, (1.0, 1.0, 1.0), "44 lines fit without squeezing")

    def test_the_foot_is_read_off_the_fullest_pages_not_fixed(self) -> None:
        page_height = page_facsimile.PAGE_WIDTH * page_facsimile.DEFAULT_ASPECT
        bottoms = {}
        for pitch_units in (0.018, 0.019):
            metrics = page_facsimile.derive_metrics(photographed_book(pitch_units), half_em)
            self.assertAlmostEqual(metrics.bottom, page_height - self.foot_of(pitch_units), delta=1.0)
            self.assertNotAlmostEqual(metrics.bottom, page_facsimile.BOTTOM_MARGIN, delta=1.0)
            bottoms[pitch_units] = metrics.bottom
        # Lines set closer together end higher up the page: a deeper foot.
        self.assertGreater(bottoms[0.018], bottoms[0.019])

    def test_the_foot_never_crowds_the_footer_strip(self) -> None:
        # Lines so far apart that the photograph's block runs off the page
        # still leave the Word footer its room, and the leading is then
        # tightened so a full page keeps all of its lines.
        metrics, layouts = page_facsimile.plan_book(photographed_book(0.0205), half_em)
        self.assertAlmostEqual(metrics.bottom, page_facsimile.MIN_BOTTOM)
        self.assertLess(metrics.leading, metrics.pitch)
        self.assertEqual(metrics.lines_per_page, 44)
        self.assertEqual(round(metrics.text_height / metrics.leading), 44)
        for layout in layouts.values():
            self.assertTrue(layout.fits)

    def test_a_book_with_no_boxes_still_gets_the_defaults(self) -> None:
        metrics, layouts = page_facsimile.plan_book(photographed_book(0.019, boxed=False), half_em)
        self.assertFalse(metrics.from_boxes)
        self.assertEqual(metrics.body_size, page_facsimile.DEFAULT_BODY_SIZE)
        self.assertEqual(
            metrics.leading, page_facsimile.DEFAULT_BODY_SIZE * page_facsimile.DEFAULT_LEADING_RATIO
        )
        self.assertEqual(metrics.bottom, page_facsimile.BOTTOM_MARGIN)
        self.assertEqual(metrics.body_top, page_facsimile.DEFAULT_BODY_TOP)
        self.assertEqual((metrics.pitch, metrics.lines_per_page), (0.0, 0))
        self.assertEqual(len(layouts), 6)

    def test_too_few_paragraphs_to_agree_are_sized_by_their_boxes(self) -> None:
        # One page of four paragraphs cannot say which size the book agrees
        # on; it is sized the old way, by the largest size that fits each
        # box, and still gets a pitch and a foot from what it has.
        metrics = page_facsimile.derive_metrics(photographed_book(0.019, pages=1), half_em)
        self.assertTrue(metrics.from_boxes)
        self.assertGreaterEqual(metrics.body_size, page_facsimile.SIZE_FLOOR)
        self.assertGreater(metrics.pitch, 0.0)
        self.assertEqual(metrics.lines_per_page, 44)


#: The synthetic page's date line (emphasis proof, 2026-10-01): a section
#: heading the reader reported centred and plain, which the planner set bold.
DATE_LINE = "Judgment delivered on 14 March 1962"


def heading_page(alignment: str | None, emphasis: list) -> BookDraft:
    """One photographed page: a section heading over a body paragraph.

    ``alignment`` is what the reader said about the heading — a prompt-v7
    reading always says; one made before the field existed carries None.
    """
    heading = PageItem(
        SECTION,
        DATE_LINE,
        block_kind="page_header",
        role="section",
        alignment=alignment,
        box=(0.294, 0.174, 0.391, 0.018),
        emphasis=emphasis,
    )
    body = PageItem(
        PARAGRAPH,
        " ".join(["word"] * 120),
        style="first-line-indent:yes",
        alignment="justify" if alignment else None,
        box=(BLOCK_LEFT, 0.234, BLOCK_WIDTH, 0.30),
    )
    entry = BookPageEntry(
        page_id="p1",
        name="sheet-1.jpg",
        position=1,
        printed_number=1,
        display_number="1",
        number_source=NUMBER_PRINTED,
        section=BODY,
        items=[heading, body],
        has_reading=True,
    )
    return BookDraft(title="Penrose", author="", entries=[entry])


class HeadingConventionTests(unittest.TestCase):
    """A heading is bold by the convention of print only when the reader
    said nothing about it. Under prompt v7 the reader always says: an empty
    emphasis list means "set plain", and the item's alignment — which v7
    always carries — is what tells such a reading from an older one."""

    def heading_block(self, alignment: str | None, emphasis: list) -> page_facsimile.PlacedBlock:
        _, layouts = page_facsimile.plan_book(heading_page(alignment, emphasis), half_em)
        (layout,) = layouts.values()
        return next(
            block for block in layout.blocks if block.kind == page_facsimile.KIND_HEADING
        )

    def test_a_v7_heading_the_reader_set_plain_stays_plain(self) -> None:
        block = self.heading_block("center", [])
        self.assertFalse(block.bold)
        self.assertFalse(any(run.bold or run.italic for run in block.runs))
        self.assertEqual(block.align, "center")

    def test_a_heading_read_before_alignment_existed_is_bold_by_convention(self) -> None:
        block = self.heading_block(None, [])
        self.assertTrue(block.bold)

    def test_a_v7_heading_the_reader_saw_bold_is_bold_through_its_runs(self) -> None:
        block = self.heading_block(
            "center", [EmphasisSpan(text=DATE_LINE, style="bold")]
        )
        # The convention is not applied — the runs carry what the reader saw.
        self.assertFalse(block.bold)
        self.assertEqual("".join(run.text for run in block.runs), DATE_LINE)
        self.assertTrue(all(run.bold for run in block.runs))


class FootnoteEmphasisTests(unittest.TestCase):
    """A footnote's italic and bold reach its placed runs, from the spans
    the draft carries beside the note's text."""

    NOTE = "¹ See Rattray, Ashanti Law and Constitution, p. 214."

    def planned_note(self, entry_changes) -> page_facsimile.PlacedBlock:
        draft = heading_page("center", [])
        entry = draft.entries[0]
        entry_changes(entry)
        _, layouts = page_facsimile.plan_book(draft, half_em)
        (layout,) = layouts.values()
        (note,) = layout.footnotes
        return note

    def test_a_footnotes_spans_reach_its_runs(self) -> None:
        def with_note(entry: BookPageEntry) -> None:
            entry.footnotes = [self.NOTE]
            entry.footnote_emphasis = [
                [EmphasisSpan(text="Ashanti Law and Constitution", style="italic")]
            ]

        note = self.planned_note(with_note)
        self.assertEqual("".join(run.text for run in note.runs), self.NOTE)
        self.assertEqual(
            [run.text for run in note.runs if run.italic],
            ["Ashanti Law and Constitution"],
        )
        self.assertEqual(note.item.emphasis[0].text, "Ashanti Law and Constitution")

    def test_a_footnote_without_spans_is_one_plain_run(self) -> None:
        # An entry built by hand, or from plain text, has footnotes and no
        # footnote_emphasis at all: the note is set plain, nothing breaks.
        def with_note(entry: BookPageEntry) -> None:
            entry.footnotes = [self.NOTE]

        note = self.planned_note(with_note)
        self.assertEqual([(run.text, run.bold, run.italic) for run in note.runs], [(self.NOTE, False, False)])

    def test_a_span_the_text_no_longer_holds_is_dropped_not_fatal(self) -> None:
        def with_note(entry: BookPageEntry) -> None:
            entry.footnotes = [self.NOTE]
            entry.footnote_emphasis = [[EmphasisSpan(text="⟦unclear⟧ Rattray", style="bold")]]

        note = self.planned_note(with_note)
        self.assertEqual("".join(run.text for run in note.runs), self.NOTE)
        self.assertFalse(any(run.bold for run in note.runs))


#: Part I of the sourcebook, sheet 739 (folio 731, the first page of the
#: Index of Subjects), as the reader carried it under prompt v6: the main
#: heading in the label, one printed line per "\n", the indent as leading
#: spaces, the dots and numbers inside the text (EL-137).
SUBJECTS_739 = (
    (
        "Act of Parliament",
        "  Invalidity of\n"
        "      Consequential invalidity of minister’s order\n"
        "            thereunder ........................................425",
        (0.108, 0.14, 0.742, 0.102),
    ),
    (
        "Arbitration",
        "  Judgment refusing to set award aside\n"
        "      Estoppel per rem judicatam ..............................151\n"
        "  Jurisdiction of arbitrator .................................151",
        (0.105, 0.229, 0.744, 0.099),
    ),
    (
        "Arrest and false imprisonment",
        "  Definition of arrest ...................................114,647\n"
        "  Nature of false imprisonment ...........................114,647\n"
        "  Malice\n"
        "      False complaint .........................................647\n"
        "      Inability to inform suspect of the ground of his arrest .................647",
        (0.103, 0.339, 0.747, 0.131),
    ),
)

#: Part II, sheet 9: the Chronological Index of Cases Reported.
CHRONOLOGICAL_LINE = (
    "Republic v. Special Tribunal; Ex parte Forson"
    "........................................1628"
)


def subjects_item(label: str, text: str, box, **changes) -> PageItem:
    """A sheet-739 block as the draft carries it: the flow joins the label
    to the text with one space and strips the result."""
    return PageItem(
        SPECIAL,
        f"{label} {text}".strip(),
        block_kind="special_passage",
        role="list",
        box=box,
        label=label,
        **changes,
    )


class IndexLineTests(unittest.TestCase):
    """An index's printed lines are read back off the reading: levels,
    headings, entries and page numbers (EL-137)."""

    def test_the_label_is_a_heading_of_its_own_over_three_levels(self) -> None:
        label, text, box = SUBJECTS_739[0]
        lines = page_facsimile.index_lines(subjects_item(label, text, box))
        self.assertEqual(
            [(line.level, line.text, line.pages, line.heading) for line in lines],
            [
                (0, "Act of Parliament", None, True),
                (1, "Invalidity of", None, True),
                (2, "Consequential invalidity of minister’s order", None, True),
                (3, "thereunder", "425", False),
            ],
        )

    def test_sub_entries_keep_their_levels_and_numbers(self) -> None:
        label, text, box = SUBJECTS_739[2]
        lines = page_facsimile.index_lines(subjects_item(label, text, box))
        self.assertEqual(
            [(line.level, line.text, line.pages) for line in lines],
            [
                (0, "Arrest and false imprisonment", None),
                (1, "Definition of arrest", "114,647"),
                (1, "Nature of false imprisonment", "114,647"),
                (1, "Malice", None),
                (2, "False complaint", "647"),
                (2, "Inability to inform suspect of the ground of his arrest", "647"),
            ],
        )
        malice = lines[3]
        self.assertTrue(malice.heading)
        self.assertFalse(malice.bold, "a sub-heading is plain, as photographed")

    def test_the_main_heading_is_bold_only_when_the_reading_says_or_predates_v7(self) -> None:
        label, text, box = SUBJECTS_739[1]
        old = page_facsimile.index_lines(subjects_item(label, text, box))
        self.assertTrue(old[0].bold, "prompt v6: bold, as the book sets it")
        plain = page_facsimile.index_lines(
            subjects_item(label, text, box, alignment="left")
        )
        self.assertFalse(plain[0].bold, "v7 said nothing bold: plain")
        bold = page_facsimile.index_lines(
            subjects_item(
                label, text, box, alignment="left",
                emphasis=[EmphasisSpan(text="Arbitration", style="bold")],
            )
        )
        self.assertTrue(bold[0].bold)
        self.assertFalse(any(line.bold for line in bold[1:]))

    def test_a_chronological_index_line(self) -> None:
        item = PageItem(
            SPECIAL,
            CHRONOLOGICAL_LINE + "\nTuffuor v. Attorney-General.............1657",
            block_kind="special_passage",
            role="list",
        )
        lines = page_facsimile.index_lines(item)
        self.assertEqual(
            [(line.level, line.text, line.pages) for line in lines],
            [
                (0, "Republic v. Special Tribunal; Ex parte Forson", "1628"),
                (0, "Tuffuor v. Attorney-General", "1657"),
            ],
        )

    def test_an_abbreviations_full_stop_stays_with_the_entry(self) -> None:
        match = page_facsimile.INDEX_LEADER_LINE.match(
            "Ware v. Ofori-Atta & Ors. .................................................425"
        )
        self.assertEqual(match["text"], "Ware v. Ofori-Atta & Ors.")
        self.assertEqual(match["pages"], "425")

    def test_collapsed_leaders_are_read_when_most_lines_end_in_numbers(self) -> None:
        item = PageItem(
            SPECIAL,
            "N Nana Essell Tawiah III v Kwesi Ewudzi. 168\n"
            "Ndasuah and others v Adazie and others 442\n"
            "Nyako v Minister of Local Government 262",
            block_kind="special_passage",
            role="list",
            label="N",
        )
        lines = page_facsimile.index_lines(item)
        self.assertEqual([line.pages for line in lines], [None, "168", "442", "262"])

    def test_the_letter_heads_bold_stays_on_the_letter(self) -> None:
        # Volume Two (Part I) folio viii: "A" read bold made the "A" of
        # "Abadie" bold on the entry line under it (2026-10-31).
        item = PageItem(
            SPECIAL,
            "A Abadie v Quasie Oyam ........................ 1\n"
            "Amocoo v. Duker ........................ 5",
            block_kind="special_passage",
            role="list",
            label="A",
            emphasis=[EmphasisSpan(text="A", style="bold")],
        )
        lines = page_facsimile.index_lines(item)
        self.assertTrue(lines[0].heading and lines[0].bold)
        for line in lines[1:]:
            self.assertFalse(any(run.bold for run in line.runs), line.text)

    def test_a_lettered_list_and_a_list_of_years_are_untouched(self) -> None:
        for text in (
            "(a) the first ground\n(b) the second ground",
            "Independence Constitution 1957\nRepublican Constitution 1960\n"
            "Second Republic Constitution 1969",
            # Part I sheet 307: a cross is a signature, not a folio.
            "(mkd) Kwabena Ofe Krontihene  ..  ..  Their\n"
            "(mkd) Adjua Tenewah Ohemaa  ..  ..  X",
        ):
            item = PageItem(SPECIAL, text, block_kind="special_passage", role="list")
            self.assertIsNone(page_facsimile.index_lines(item), text)
        quotation_item = quotation(text="See p. 12 ........ 14")
        self.assertIsNone(page_facsimile.index_lines(quotation_item))

    def test_a_one_line_paragraph_with_a_leader_is_an_index_line(self) -> None:
        item = PageItem(
            PARAGRAPH,
            "Meaning of expression “under colour of his office” ......312",
            style="first-line-indent:yes",
        )
        (line,) = page_facsimile.index_lines(item)
        self.assertEqual((line.level, line.pages), (1, "312"))
        heading = PageItem(PARAGRAPH, "Treason")
        self.assertIsNone(page_facsimile.index_lines(heading))
        (line,) = page_facsimile.index_lines(heading, page_is_index=True)
        self.assertEqual((line.level, line.text, line.pages), (0, "Treason", None))


def index_page() -> BookDraft:
    """Sheet 739 as one photographed page of a book."""
    title = PageItem(
        SECTION, "Index of Subjects", block_kind="page_header", role="title",
        box=(0.402, 0.109, 0.171, 0.021),
    )
    items = [title] + [subjects_item(*block) for block in SUBJECTS_739]
    entry = BookPageEntry(
        page_id="p739",
        name="0738-upload",
        position=1,
        printed_number=731,
        display_number="731",
        number_source=NUMBER_PRINTED,
        section=BODY,
        items=items,
        has_reading=True,
    )
    return BookDraft(title="Sourcebook", author="", entries=[entry])


class PlannedIndexTests(unittest.TestCase):
    """The planner counts each index line as one line and runs the block
    across the full measure; the PDF sets the numbers flush right behind a
    dot leader, the main heading on its own line, each level further in."""

    def test_each_index_line_is_one_planned_line(self) -> None:
        measurer, _ = complete_book_export._reportlab_measurer(set())
        _, layouts = page_facsimile.plan_book(index_page(), measurer)
        (layout,) = layouts.values()
        indexes = [block for block in layout.blocks if block.index]
        self.assertEqual(len(indexes), 3)
        for block in indexes:
            self.assertEqual(block.lines, len(block.index))
            self.assertEqual(block.height, round(block.lines * block.leading, 2))
            self.assertEqual((block.x, block.width), (0.0, layout.metrics.measure))
        self.assertTrue(layout.fits)

    def test_the_pdf_sets_numbers_flush_right_behind_a_leader(self) -> None:
        import pymupdf

        draft = index_page()
        measurer, _ = complete_book_export._reportlab_measurer(set())
        metrics, _ = page_facsimile.plan_book(draft, measurer)
        pdf = pymupdf.open(
            stream=complete_book_export.complete_book_pdf_bytes(draft),
            filetype="pdf",
        )
        self.addCleanup(pdf.close)
        page = next(page for page in pdf if "Act of Parliament" in page.get_text())
        spans = [
            span
            for block in page.get_text("dict")["blocks"]
            for line in block.get("lines", [])
            for span in line["spans"]
            if span["text"].strip()
        ]

        def span(text: str) -> dict:
            return next(item for item in spans if item["text"].strip() == text)

        right = metrics.left + metrics.measure
        for number in ("425", "151", "114,647", "647"):
            self.assertAlmostEqual(span(number)["bbox"][2], right, delta=1.0, msg=number)
        self.assertTrue(
            any(
                set(item["text"].replace(" ", "")) == {"."}
                and len(item["text"].replace(" ", "")) > 10
                for item in spans
            ),
            "a dot leader",
        )
        heading, first = span("Act of Parliament"), span("Invalidity of")
        self.assertIn("Bold", heading["font"])
        self.assertNotIn("Bold", first["font"])
        self.assertGreater(first["bbox"][1], heading["bbox"][3] - 1, "its own line")
        deeper = span("Consequential invalidity of minister’s order")
        self.assertGreater(first["bbox"][0], heading["bbox"][0] + 10)
        self.assertGreater(deeper["bbox"][0], first["bbox"][0] + 10)
        # The number sits on its entry's line.
        self.assertAlmostEqual(span("425")["bbox"][3], span("thereunder")["bbox"][3], delta=1.0)


#: Part II, sheet 11 (folio viii, the Alphabetical Index of Cases
#: Reported): the letter in the label, one case per line, as the reader
#: carried it under prompt v7 (alignment left, nothing bold).
CASES_11 = (
    "Adzhaku v. Galenku ........................................................1553\n"
    "Aidoo v Commissioner of Police (No.2) ........................................841\n"
    "Aidoo v Commissioner of Police (No.3) ........................................850\n"
    "Akainyah and Another v. the Republic .........................................1019"
)


def cases_item(label: str = "A", text: str = CASES_11, **changes) -> PageItem:
    """A sheet-11 block as the draft carries it."""
    return PageItem(
        SPECIAL,
        f"{label} {text}",
        block_kind="special_passage",
        role="list",
        box=(0.166, 0.163, 0.675, 0.09),
        label=label,
        alignment="left",
        lines=text.split("\n"),
        **changes,
    )


def cases_page() -> BookDraft:
    """Sheet 11 as one photographed page of a book."""
    title = PageItem(
        SECTION, "Alphabetical Index of Cases Reported", block_kind="page_header",
        role="title", box=(0.272, 0.117, 0.456, 0.032),
    )
    entry = BookPageEntry(
        page_id="p11",
        name="0011-upload",
        position=1,
        printed_number=8,
        display_number="viii",
        number_source=NUMBER_PRINTED,
        section=BODY,
        items=[title, cases_item()],
        has_reading=True,
    )
    return BookDraft(title="Sourcebook", author="", entries=[entry])


def _cases_boxes(head_left: float, head_width: float, entry_left: float = 0.176):
    """Measured lines for :func:`cases_item`: the letter's box first, then
    one box per case, each from ``entry_left`` to the column's right."""
    from mdcs.layout import LineBox

    boxes = [
        LineBox(x=head_left, y=0.163, width=head_width, height=0.012, baseline=0.172, x_height=0.005)
    ]
    for index in range(4):
        y = 0.183 + index * 0.02
        boxes.append(
            LineBox(x=entry_left, y=y, width=0.835 - entry_left, height=0.012, baseline=y + 0.01, x_height=0.005)
        )
    return boxes


class IndexLetterHeadTests(unittest.TestCase):
    """The "A", "B", "C" over an alphabetical index are centred over the
    column with the entries flush at its left edge, as the sheet 11
    photograph prints them — unless the photograph's measured lines show
    the heading elsewhere, when the measured edge wins (EL-183)."""

    def test_a_letter_head_is_centred_and_its_entries_flush(self) -> None:
        lines = page_facsimile.index_lines(cases_item())
        self.assertEqual(
            [(line.level, line.centred, line.heading) for line in lines],
            [(0, True, True), (0, False, False), (0, False, False), (0, False, False), (0, False, False)],
        )
        self.assertEqual(lines[0].text, "A")
        self.assertEqual(lines[1].pages, "1553")

    def test_a_longer_heading_still_stands_flush_left_over_indented_entries(self) -> None:
        label, text, box = SUBJECTS_739[0]
        lines = page_facsimile.index_lines(subjects_item(label, text, box))
        self.assertFalse(lines[0].centred)
        self.assertEqual([line.level for line in lines], [0, 1, 2, 3])

    def test_sub_entries_keep_their_levels_under_a_letter_head(self) -> None:
        item = cases_item(
            text="Akufo-Addo v. Quashie Idun ...............1086\n"
            "  and Others .............................1090\n"
            "Appiah v. Attorney-General ...............1423",
        )
        lines = page_facsimile.index_lines(item)
        self.assertEqual(
            [(line.level, line.text) for line in lines],
            [
                (0, "A"),
                (0, "Akufo-Addo v. Quashie Idun"),
                (1, "and Others"),
                (0, "Appiah v. Attorney-General"),
            ],
        )

    def test_a_measured_left_edge_wins_over_the_default(self) -> None:
        # The photograph of another book: the letter flush with its
        # entries, which are not indented under it.
        flush = page_facsimile.index_lines(cases_item(line_boxes=_cases_boxes(0.176, 0.011)))
        self.assertFalse(flush[0].centred)
        self.assertEqual([line.level for line in flush], [0, 0, 0, 0, 0])
        # The letter at the column's edge with the entries a step in.
        indented = page_facsimile.index_lines(
            cases_item(line_boxes=_cases_boxes(0.166, 0.011, entry_left=0.21))
        )
        self.assertFalse(indented[0].centred)
        self.assertEqual([line.level for line in indented], [0, 1, 1, 1, 1])
        # Sheet 11's "B" as measured: an 0.011-wide box at the column's centre.
        centred = page_facsimile.index_lines(cases_item(line_boxes=_cases_boxes(0.500, 0.011)))
        self.assertTrue(centred[0].centred)
        self.assertEqual([line.level for line in centred], [0, 0, 0, 0, 0])
        # Sheet 11's "A" as measured: one box per entry and none for the
        # letter, so the measurement says nothing and the default decides.
        unmeasured = page_facsimile.index_lines(
            cases_item(line_boxes=_cases_boxes(0.500, 0.011)[1:])
        )
        self.assertTrue(unmeasured[0].centred)
        self.assertEqual([line.level for line in unmeasured], [0, 0, 0, 0, 0])

    def test_the_pdf_centres_the_letter_over_the_column(self) -> None:
        import pymupdf

        draft = cases_page()
        measurer, _ = complete_book_export._reportlab_measurer(set())
        metrics, _ = page_facsimile.plan_book(draft, measurer)
        pdf = pymupdf.open(
            stream=complete_book_export.complete_book_pdf_bytes(draft), filetype="pdf"
        )
        self.addCleanup(pdf.close)
        page = next(page for page in pdf if "Adzhaku" in page.get_text())
        spans = [
            span
            for block in page.get_text("dict")["blocks"]
            for line in block.get("lines", [])
            for span in line["spans"]
            if span["text"].strip()
        ]
        letter = next(span for span in spans if span["text"].strip() == "A")
        entry = next(span for span in spans if span["text"].startswith("Adzhaku"))
        centre = metrics.left + metrics.measure / 2
        self.assertAlmostEqual((letter["bbox"][0] + letter["bbox"][2]) / 2, centre, delta=1.0)
        self.assertAlmostEqual(entry["bbox"][0], metrics.left, delta=1.0, msg="flush left")
        self.assertGreater(entry["bbox"][1], letter["bbox"][3] - 1, "its own line")
        number = next(span for span in spans if span["text"].strip() == "1553")
        self.assertAlmostEqual(number["bbox"][2], metrics.left + metrics.measure, delta=1.0)

    def test_word_centres_the_letter_paragraph(self) -> None:
        import io

        from docx import Document
        from docx.enum.text import WD_ALIGN_PARAGRAPH

        document = Document(
            io.BytesIO(complete_book_export.complete_book_docx_bytes(cases_page()))
        )
        paragraphs = {p.text: p for p in document.paragraphs if p.text.strip()}
        letter = paragraphs["A"]
        self.assertEqual(letter.paragraph_format.alignment, WD_ALIGN_PARAGRAPH.CENTER)
        entry = paragraphs["Adzhaku v. Galenku\t1553"]
        self.assertEqual(entry.paragraph_format.alignment, WD_ALIGN_PARAGRAPH.LEFT)
        self.assertFalse(entry.paragraph_format.left_indent, "flush with the column")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()


# --------------------------------------------------------------------------
# Line for line: a page whose printed lines were measured on its photograph


def _line_box(index: int, *, left: float, width: float, top: float = 0.20, pitch: float = 0.0225):
    """One measured line, ``index`` lines down a block, as LineBox."""
    from mdcs.layout import LineBox

    y = top + index * pitch
    return LineBox(
        x=left, y=y, width=width, height=0.016, baseline=y + 0.012, x_height=0.0075
    )


LINE_TEXTS = [
    "Furthermore, the basic question of the law of Ghana is of course a",
    "constitutional one, and it is a question which neither courts nor",
    "constitution-makers have found at all easy of resolution. The",
    "problems unleashed by the long process of efforts at fusion of law",
    "have been ably described and analysed by Professor Bentsi-",
    "Enchill in his article, and the latest statutory provisions with",
    "respect to the Rules are to be found in the Courts Act, 1971.",
    "The latest statutory provisions with respect to the Rules are",
    "to effect a choice of law in the Courts Act.",
]


def measured_page(
    *, with_geometry: bool = True, lines: int = len(LINE_TEXTS), width: float = BLOCK_WIDTH
) -> BookDraft:
    """A page whose one paragraph carries its printed lines and, when asked,
    the boxes those lines were measured in: full lines but the last, and
    the second line a little short, as set type is."""
    texts = LINE_TEXTS[:lines]
    boxes = [
        _line_box(
            index,
            left=BLOCK_LEFT,
            width=width * (0.55 if index == len(texts) - 1 else 0.98 if index == 1 else 1.0),
        )
        for index in range(len(texts))
    ]
    paragraph = PageItem(
        PARAGRAPH,
        " ".join(texts).replace("Bentsi- Enchill", "Bentsi-Enchill"),
        style="first-line-indent:no",
        alignment="justify",
        box=(BLOCK_LEFT, 0.20, width, len(texts) * 0.0225),
        emphasis=[EmphasisSpan(text="Professor Bentsi-Enchill", style="italic")],
        lines=texts,
        line_boxes=boxes if with_geometry else None,
    )
    entry = BookPageEntry(
        page_id="p1",
        name="sheet-1.jpg",
        position=1,
        printed_number=11,
        display_number="11",
        number_source=NUMBER_PRINTED,
        section=BODY,
        items=[paragraph],
        has_reading=True,
    )
    return BookDraft(title="Measured", author="", entries=[entry])


class LineForLineTests(unittest.TestCase):
    """When the reader gave a block's printed lines and the photograph gave
    each line's place, the block is set line for line: each line at its
    baseline, at the size the x-height shows, spread to its own width."""

    def test_each_printed_line_is_placed_at_its_baseline(self) -> None:
        metrics, layouts = page_facsimile.plan_book(measured_page(), half_em)
        (layout,) = layouts.values()
        (block,) = layout.blocks
        self.assertIsNotNone(block.printed)
        self.assertEqual(len(block.printed), len(LINE_TEXTS))
        self.assertEqual([line.text for line in block.printed], LINE_TEXTS)
        baselines = [line.baseline for line in block.printed]
        self.assertEqual(baselines, sorted(baselines))
        # The pitch drawn (0.0225 of the page) in points, line after line.
        vscale = page_facsimile.PAGE_WIDTH * page_facsimile.DEFAULT_ASPECT
        self.assertAlmostEqual(baselines[1] - baselines[0], 0.0225 * vscale, places=1)
        self.assertEqual(block.lines, len(LINE_TEXTS))
        self.assertTrue(layout.fits)

    def test_the_type_is_sized_by_the_measured_line_widths_and_the_pitch(self) -> None:
        metrics, _ = page_facsimile.plan_book(measured_page(), half_em)
        self.assertTrue(metrics.from_geometry)
        scale = page_facsimile.PAGE_WIDTH
        vscale = scale * page_facsimile.DEFAULT_ASPECT
        # Each measured line is as wide as its words at the book's size:
        # in half_em a line of n characters is n/2 points wide per point.
        draft = measured_page()
        item = draft.entries[0].items[0]
        sizes = sorted(
            float(box.width) * scale / (0.5 * len(" ".join(text.split())))
            for text, box in zip(item.lines, item.line_boxes)
            if len(text.split()) >= page_facsimile.MIN_WIDTH_WORDS
        )
        expected = sizes[len(sizes) // 2]
        self.assertAlmostEqual(metrics.body_size, round(expected, 2), delta=0.05)
        self.assertAlmostEqual(metrics.pitch, round(0.0225 * vscale, 2), delta=0.05)

    def test_the_x_height_sizes_a_book_whose_lines_are_too_short_to(self) -> None:
        draft = measured_page()
        item = draft.entries[0].items[0]
        short = ["one two"] * len(item.lines)
        draft.entries[0].items[0] = PageItem(
            item.kind, " ".join(short), style=item.style, alignment=item.alignment,
            box=item.box, emphasis=[], lines=short, line_boxes=item.line_boxes,
        )
        metrics, _ = page_facsimile.plan_book(draft, half_em)
        self.assertTrue(metrics.from_geometry)
        vscale = page_facsimile.PAGE_WIDTH * page_facsimile.DEFAULT_ASPECT
        expected = 0.0075 * vscale / page_facsimile.X_HEIGHT_EM
        self.assertAlmostEqual(metrics.body_size, round(expected, 2), delta=0.05)

    def test_full_lines_are_justified_and_the_last_is_not(self) -> None:
        _, layouts = page_facsimile.plan_book(measured_page(), half_em)
        (block,) = next(iter(layouts.values())).blocks
        flags = [line.justify for line in block.printed]
        self.assertTrue(all(flags[:-1]), "every full line is spread to its width")
        self.assertFalse(flags[-1], "the paragraph's last line is set ragged")

    def test_a_wrapped_italic_lands_on_both_of_its_lines(self) -> None:
        _, layouts = page_facsimile.plan_book(measured_page(), half_em)
        (block,) = next(iter(layouts.values())).blocks
        fourth, fifth = block.printed[4], block.printed[5]
        self.assertEqual(
            [run.text for run in fourth.runs if run.italic], ["Professor Bentsi-"]
        )
        self.assertEqual([run.text for run in fifth.runs if run.italic], ["Enchill"])

    def test_without_geometry_the_lines_are_placed_from_the_box(self) -> None:
        """A stained photograph defeats the measurement while the reader
        still reads the lines: the line endings are the reader's, their
        places come from the block's box at the book's pitch, and the book
        is not sized by a measurement it does not have."""
        metrics, layouts = page_facsimile.plan_book(measured_page(with_geometry=False), half_em)
        (block,) = next(iter(layouts.values())).blocks
        self.assertIsNotNone(block.printed)
        self.assertEqual([line.text for line in block.printed], LINE_TEXTS)
        self.assertFalse(metrics.from_geometry)
        pitches = [b.baseline - a.baseline for a, b in zip(block.printed, block.printed[1:])]
        self.assertTrue(all(abs(p - pitches[0]) < 0.01 for p in pitches), "an even pitch")
        self.assertGreaterEqual(pitches[0], 1.1 * block.size, "never tighter than the type")

    def test_a_box_too_short_for_its_lines_does_not_place_the_block(self) -> None:
        """The reader's box for a five-line paragraph was drawn as a sliver
        near the foot of the page; its lines were pinned to the page edge
        on top of one another. Such a box's top is not believed: the block
        follows the one before it, at the book's pitch."""
        draft = measured_page(with_geometry=False)
        (entry,) = draft.entries
        texts = LINE_TEXTS[:5]
        short = PageItem(
            PARAGRAPH,
            " ".join(texts),
            style="first-line-indent:yes",
            alignment="justify",
            box=(BLOCK_LEFT, 0.96, BLOCK_WIDTH, 0.02),
            emphasis=[],
            lines=texts,
        )
        entry.items.append(short)
        _, layouts = page_facsimile.plan_book(draft, half_em)
        first, second = next(iter(layouts.values())).blocks
        self.assertEqual(len(second.printed), 5)
        self.assertGreaterEqual(second.top, first.bottom, "placed after the block before it")
        self.assertGreater(second.printed[0].x, 0.0, "with its first-line indent")
        self.assertLess(second.bottom, layouts and next(iter(layouts.values())).metrics.page_height)

    def test_too_few_measured_lines_do_not_size_the_book(self) -> None:
        metrics, layouts = page_facsimile.plan_book(measured_page(lines=3), half_em)
        self.assertFalse(metrics.from_geometry, "three lines cannot fix a size")
        (block,) = next(iter(layouts.values())).blocks
        self.assertIsNotNone(block.printed, "but the lines are still placed")

    def test_the_pdf_sets_the_lines_where_the_plan_put_them(self) -> None:
        """Set at a measure the fixture's pitch can carry: 0.76 of the page
        at a 0.0225 pitch sizes the type above the pitch, and the ink
        measure then reads touching lines as one. The lines are the same;
        only their width is a book's (EL-177)."""
        from mdcs import fidelity

        draft = measured_page(width=0.62)
        page_map: dict[str, int] = {}
        pdf = complete_book_export.complete_book_pdf_bytes(draft, page_map=page_map)
        self.assertIn("p1", page_map)
        rendered = fidelity.render_pdf_page(pdf, page_map["p1"], scale=2.0)
        measures = fidelity.measure_image(rendered)
        self.assertEqual(measures.line_count, len(LINE_TEXTS))
        # The first line's capitals start a cap-height above the baseline
        # the plan put it on, which is where the photograph's baseline is.
        metrics, layouts = page_facsimile.plan_book(
            draft, complete_book_export._reportlab_measurer(set())[0]
        )
        (block,) = next(iter(layouts.values())).blocks
        first_baseline = block.top + block.printed[0].baseline
        expected_top = (first_baseline - 0.66 * block.size) / metrics.page_height
        self.assertAlmostEqual(measures.text_top, expected_top, delta=0.006)
        self.assertAlmostEqual(first_baseline / metrics.page_height, 0.212, delta=0.002)

    def test_word_keeps_the_printed_line_endings(self) -> None:
        import io

        from docx import Document

        data = complete_book_export.complete_book_docx_bytes(measured_page())
        document = Document(io.BytesIO(data))
        joined = "\n".join(p.text for p in document.paragraphs)
        self.assertIn(LINE_TEXTS[0], joined)
        # python-docx reads a line break as a newline inside the paragraph.
        target = next(p for p in document.paragraphs if LINE_TEXTS[0] in p.text)
        self.assertEqual(target.text.count("\n"), len(LINE_TEXTS) - 1)


class MeasuredEdgeAlignmentTests(unittest.TestCase):
    """EL-190: the measured lines' edges outrank the reader's word."""

    def _item(self, left: float, width: float, alignment: str) -> PageItem:
        return PageItem(
            SECTION,
            "Corrupt Practices (Prevention) Act, 1964",
            role="title",
            alignment=alignment,
            box=(left, 0.10, width, 0.017),
            lines=["Corrupt Practices (Prevention) Act, 1964"],
            line_boxes=[_line_box(0, left=left, width=width, top=0.10)],
        )

    def test_a_block_at_the_left_margin_is_left_whatever_the_reader_said(self) -> None:
        item = self._item(0.205, 0.364, "center")
        self.assertEqual(
            page_facsimile._inferred_alignment(item, page_facsimile.KIND_HEADING, 0.2, 0.6),
            "left",
        )

    def test_a_block_centred_on_the_page_is_centred(self) -> None:
        item = self._item(0.32, 0.36, "left")
        self.assertEqual(
            page_facsimile._inferred_alignment(item, page_facsimile.KIND_HEADING, 0.2, 0.6),
            "center",
        )

    def test_a_block_at_the_right_margin_is_right(self) -> None:
        item = self._item(0.5, 0.29, "center")
        self.assertEqual(
            page_facsimile._inferred_alignment(item, page_facsimile.KIND_HEADING, 0.2, 0.6),
            "right",
        )

    def test_lines_reaching_both_margins_keep_the_readers_word(self) -> None:
        item = self._item(0.2, 0.6, "justify")
        self.assertEqual(
            page_facsimile._inferred_alignment(item, page_facsimile.KIND_PARAGRAPH, 0.2, 0.6),
            "justify",
        )

    def test_a_block_read_as_centred_near_the_middle_stays_centred(self) -> None:
        # "The High Court" of Volume One: centred, 11% of the page off a
        # middle that margin notes pulled aside (2026-10-31).
        item = self._item(0.3, 0.3, "center")
        self.assertEqual(
            page_facsimile._inferred_alignment(item, page_facsimile.KIND_HEADING, 0.2, 0.6),
            "center",
        )

    def test_a_block_read_as_centred_far_off_the_middle_is_left(self) -> None:
        # "BE IT ENACTED by Parliament as follows—", indented, read as centred.
        item = self._item(0.25, 0.25, "center")
        self.assertEqual(
            page_facsimile._inferred_alignment(item, page_facsimile.KIND_HEADING, 0.2, 0.6),
            "left",
        )

    def test_a_block_read_as_left_near_the_middle_stays_left(self) -> None:
        item = self._item(0.3, 0.3, "left")
        self.assertEqual(
            page_facsimile._inferred_alignment(item, page_facsimile.KIND_HEADING, 0.2, 0.6),
            "left",
        )


class AskewPageTests(unittest.TestCase):
    """A photograph taken a little askew (Volume Two (Part I), 2026-10-31)."""

    def test_a_wide_block_at_the_right_margin_keeps_the_readers_word(self) -> None:
        # Its left edge drifted 0.3% past the margin tolerance down the page.
        item = PageItem(
            PARAGRAPH,
            "The defendant (appellant) in the present case has failed.",
            alignment="justify",
            box=(0.23, 0.5, 0.57, 0.05),
            line_boxes=[_line_box(i, left=0.23, width=0.57, top=0.5) for i in range(3)],
        )
        self.assertEqual(
            page_facsimile._inferred_alignment(item, page_facsimile.KIND_PARAGRAPH, 0.2, 0.6),
            "justify",
        )

    def test_a_short_block_at_the_right_margin_is_still_right(self) -> None:
        item = PageItem(
            PARAGRAPH,
            "Appeal dismissed.",
            alignment="justify",
            box=(0.6, 0.5, 0.2, 0.02),
            line_boxes=[_line_box(0, left=0.6, width=0.2, top=0.5)],
        )
        self.assertEqual(
            page_facsimile._inferred_alignment(item, page_facsimile.KIND_PARAGRAPH, 0.2, 0.6),
            "right",
        )


class SidewaysPageTests(unittest.TestCase):
    """A page photographed on its side is turned upright again (the
    copyright page of Volume Two (Part I), 2026-10-31)."""

    def _items(self, boxes):
        return [
            PageItem(PARAGRAPH, f"Block number {index} of the page", box=box, line_boxes=[object()])
            for index, box in enumerate(boxes)
        ]

    def test_turned_anticlockwise_the_first_block_comes_to_the_top_left(self) -> None:
        from mdcs.complete_book import _upright

        # Text running bottom to top: lines are columns, read left to right.
        items = _upright(self._items([(0.10, 0.17, 0.03, 0.64), (0.33, 0.07, 0.10, 0.75)]))
        first, second = (item.box for item in items)
        self.assertAlmostEqual(first[0], 1 - 0.81)
        self.assertAlmostEqual(first[1], 0.10)
        self.assertAlmostEqual(first[2], 0.64)
        self.assertLess(first[1], second[1])
        self.assertTrue(all(item.line_boxes is None for item in items))

    def test_turned_clockwise_the_first_block_is_the_rightmost(self) -> None:
        from mdcs.complete_book import _upright

        items = _upright(self._items([(0.75, 0.26, 0.14, 0.62), (0.45, 0.26, 0.07, 0.31)]))
        first, second = (item.box for item in items)
        self.assertAlmostEqual(first[0], 0.26)
        self.assertAlmostEqual(first[1], 1 - 0.89)
        self.assertLess(first[1], second[1])

    def test_an_upright_page_is_left_alone(self) -> None:
        from mdcs.complete_book import _upright

        items = self._items([(0.12, 0.10, 0.76, 0.20), (0.12, 0.32, 0.76, 0.30)])
        self.assertIs(_upright(items), items)


class OffColumnTitlePageTests(unittest.TestCase):
    """A title page photographed off the book's column keeps its centred
    blocks centred (Volume Two (Part I), owner 2026-10-31)."""

    #: (text, width, lines) of each block, all centred on AXIS.
    BLOCKS = [
        ("GYANDOH & GRIFFITHS’\nSOURCEBOOK OF THE\nCONSTITUTIONAL LAW OF GHANA", 0.47, 3),
        ("Second Edition", 0.13, 1),
        ("Volume Two (Part I)", 0.17, 1),
        ("Edited by\nKofi Kumado and S. O. Gyandoh Jr.", 0.33, 2),
        ("This book may be cited as\n2 G & G 1 (2d)", 0.23, 2),
        ("BLACK MASK LTD, 2010", 0.25, 1),
    ]
    AXIS = 0.62

    def _draft(self) -> BookDraft:
        body = measured_page().entries[0]
        items = []
        top = 0.25
        for text, width, lines in self.BLOCKS:
            left = self.AXIS - width / 2
            items.append(
                PageItem(
                    SECTION,
                    text,
                    role="title",
                    alignment="center",
                    box=(left, top, width, lines * 0.0225),
                    lines=text.split("\n"),
                    line_boxes=[
                        _line_box(index, left=left + 0.01 * index, width=width - 0.02 * index, top=top)
                        for index in range(lines)
                    ],
                )
            )
            top += lines * 0.0225 + 0.08
        title = BookPageEntry(
            page_id="p2",
            name="sheet-2.jpg",
            position=2,
            printed_number=None,
            display_number="",
            number_source=NUMBER_PRINTED,
            section=BODY,
            items=items,
            has_reading=True,
        )
        return BookDraft(title="Measured", author="", entries=[body, title])

    def test_every_centred_block_is_set_centred(self) -> None:
        _, layouts = page_facsimile.plan_book(self._draft(), half_em)
        self.assertEqual(
            [block.align for block in layouts["p2"].blocks],
            ["center"] * len(self.BLOCKS),
        )


class SharedFolioLineTests(unittest.TestCase):
    """EL-190: a folio in the running head's corner shares its line — the
    folio keeps the margin and the head starts after it."""

    def _draft(self, folio_position: str, align: str) -> BookDraft:
        draft = measured_page()
        entry = draft.entries[0]
        header = PageItem(
            SECTION,
            "A Sourcebook of the Constitutional Law of Ghana",
            role="running_header",
            alignment=align,
            box=(BLOCK_LEFT, 0.06, 0.47, 0.0175),
        )
        entry = BookPageEntry(
            page_id=entry.page_id,
            name=entry.name,
            position=entry.position,
            printed_number=1814,
            display_number="1814",
            number_source=NUMBER_PRINTED,
            section=BODY,
            items=entry.items,
            has_reading=True,
            running_header=header,
            folio_position=folio_position,
        )
        return BookDraft(title="Measured", author="", entries=[entry])

    def test_a_left_folio_pushes_a_left_head_after_it(self) -> None:
        # The head's measured box starts well inside the column: the
        # folio is printed inside the column too, so the head moves.
        draft = self._draft("top_left", "left")
        draft.entries[0].running_header.box = (BLOCK_LEFT + 0.08, 0.06, 0.39, 0.0175)
        metrics, layouts = page_facsimile.plan_book(draft, half_em)
        (layout,) = layouts.values()
        head = layout.running_header
        self.assertIsNotNone(head)
        folio_width = half_em("1814", 0.95 * metrics.body_size, False, False)
        self.assertGreater(head.x, folio_width)
        self.assertLess(head.x + head.width, metrics.measure + 0.01)

    def test_a_head_measured_at_the_column_keeps_it_and_hangs_the_folio(self) -> None:
        # Sourcebook p.1095: "1814" out in the margin, the head starting
        # where the column starts. The head's own box begins at the
        # column's left, so the folio hangs instead of pushing the head.
        draft = self._draft("top_left", "left")
        entry = draft.entries[0]
        entry.running_header.box = (BLOCK_LEFT, 0.06, 0.47, 0.0175)
        metrics, layouts = page_facsimile.plan_book(draft, half_em)
        (layout,) = layouts.values()
        head = layout.running_header
        self.assertEqual(head.x, 0.0)
        self.assertEqual(head.width, metrics.measure)
        folio_width = half_em("1814", 0.95 * metrics.body_size, False, False)
        self.assertGreater(head.folio_hang, folio_width)

    def test_the_word_header_hangs_the_folio_in_the_margin(self) -> None:
        import io
        from docx import Document as read_document
        from mdcs.complete_book_export import complete_book_docx_bytes

        draft = self._draft("top_left", "left")
        draft.entries[0].running_header.box = (BLOCK_LEFT, 0.06, 0.47, 0.0175)
        document = read_document(io.BytesIO(complete_book_docx_bytes(draft)))
        hung = [
            section.header.paragraphs[0]
            for section in document.sections
            if section.header.paragraphs
            and "A Sourcebook" in section.header.paragraphs[0].text
        ]
        self.assertTrue(hung)
        paragraph = hung[0]
        self.assertTrue(paragraph.text.startswith("1814\t"))
        self.assertLess(paragraph.paragraph_format.left_indent.pt, 0)

    def test_a_folio_in_the_other_corner_leaves_the_head_at_the_margin(self) -> None:
        metrics, layouts = page_facsimile.plan_book(self._draft("top_right", "left"), half_em)
        (layout,) = layouts.values()
        self.assertEqual(layout.running_header.x, 0.0)

    def test_a_bottom_folio_leaves_the_head_at_the_margin(self) -> None:
        metrics, layouts = page_facsimile.plan_book(self._draft("bottom_center", "left"), half_em)
        (layout,) = layouts.values()
        self.assertEqual(layout.running_header.x, 0.0)


class OlderReadingAlignmentTests(unittest.TestCase):
    """A reading saved before ``alignment`` existed keeps a heading's
    alignment in ``style`` (the cloud sourcebook's "Page", 2026-10-21)."""

    def test_style_stands_in_for_a_missing_alignment(self) -> None:
        item = PageItem(SECTION, "Page", role="section", style="right")
        self.assertEqual(
            page_facsimile._inferred_alignment(item, page_facsimile.KIND_HEADING, 0.1, 0.8),
            "right",
        )

    def test_an_alignment_of_its_own_wins(self) -> None:
        item = PageItem(SECTION, "Page", role="section", style="right", alignment="center")
        self.assertEqual(
            page_facsimile._inferred_alignment(item, page_facsimile.KIND_HEADING, 0.1, 0.8),
            "center",
        )

    def test_a_style_that_is_not_an_alignment_is_ignored(self) -> None:
        item = PageItem(PARAGRAPH, "Words.", style="first-line-indent:yes")
        self.assertEqual(
            page_facsimile._inferred_alignment(item, page_facsimile.KIND_PARAGRAPH, 0.1, 0.8),
            "justify",
        )


class CondensedIndexLineTests(unittest.TestCase):
    """An index entry is one printed line: condensed to fit, not wrapped
    (the sourcebook's "… Ex parte Togbe Adzima IX", 2026-10-21)."""

    def _line(self, text: str) -> page_facsimile.IndexLine:
        return page_facsimile.IndexLine(level=0, text=text, pages="893")

    def test_an_entry_that_fits_is_not_condensed(self) -> None:
        line = self._line("Ayeh v the State")
        self.assertEqual(page_facsimile.index_line_condense(line, 10.0, 300.0, half_em), 1.0)
        self.assertEqual(page_facsimile.index_line_count(line, 10.0, 300.0, half_em), 1)

    def test_an_entry_a_little_too_wide_is_condensed_onto_its_line(self) -> None:
        # 60 characters at half an em of 10 pt = 300 pt; the column is the
        # 300 pt measure less the numbers and leader (15 + 15 = 30).
        line = self._line("x" * 60)
        factor = page_facsimile.index_line_condense(line, 10.0, 300.0, half_em)
        self.assertIsNotNone(factor)
        self.assertLess(factor, 1.0)
        self.assertGreaterEqual(factor, page_facsimile.INDEX_CONDENSE_FLOOR)
        self.assertEqual(page_facsimile.index_line_count(line, 10.0, 300.0, half_em), 1)

    def test_an_entry_far_too_wide_wraps_after_all(self) -> None:
        line = self._line(" ".join(["word"] * 30))  # 149 characters: 745 pt
        self.assertIsNone(page_facsimile.index_line_condense(line, 10.0, 300.0, half_em))
        self.assertGreater(page_facsimile.index_line_count(line, 10.0, 300.0, half_em), 1)


class LineForLineSpacingTests(unittest.TestCase):
    """Two blocks set line for line stay a full line apart even when the
    page is squeezed (sourcebook page 743, 2026-10-22)."""

    def _block(self, texts, top):
        boxes = [_line_box(i, left=BLOCK_LEFT, width=BLOCK_WIDTH, top=top) for i in range(len(texts))]
        return PageItem(
            PARAGRAPH, " ".join(texts), style="first-line-indent:no", alignment="justify",
            box=(BLOCK_LEFT, top, BLOCK_WIDTH, len(texts) * 0.0225), lines=texts, line_boxes=boxes,
        )

    def test_the_next_block_s_first_line_sits_a_line_below_the_last(self) -> None:
        first = self._block(LINE_TEXTS[:3], 0.20)
        # Far enough down that the page overflows and the gaps are closed.
        second = self._block(LINE_TEXTS, 0.78)
        entry = BookPageEntry(
            page_id="p1", name="sheet-1.jpg", position=1, printed_number=11, display_number="11",
            number_source=NUMBER_PRINTED, section=BODY, items=[first, second], has_reading=True,
        )
        metrics, layouts = page_facsimile.plan_book(BookDraft(title="Two", author="", entries=[entry]), half_em)
        (layout,) = layouts.values()
        one, two = layout.blocks
        self.assertLess(layout.squeeze[0], 1.0)
        last = one.top + one.printed[-1].baseline
        first_of_next = two.top + two.printed[0].baseline
        self.assertGreaterEqual(first_of_next - last, two.leading - 0.05)


class FittedLinesTests(unittest.TestCase):
    """A reading with words but no printed lines, whose photograph was
    measured, is set line for line with its words dealt onto the measured
    lines (2026-10-22)."""

    def test_words_are_dealt_onto_measured_widths(self) -> None:
        # Ten four-letter words at half an em of 10 pt: 20 pt a word, 5 pt a space.
        text = " ".join(["word"] * 10)
        lines = page_facsimile.fit_words_to_lines(text, [95.0, 95.0, 45.0], 10.0, half_em)
        self.assertEqual(lines, ["word word word word", "word word word word", "word word"])

    def test_a_word_too_many_is_not_paid_for_by_every_line_below(self) -> None:
        # Greedy filling would put five words on the first line (120 pt is
        # within slack of 110) and starve the last; the whole-block fit
        # keeps every line near its width.
        text = " ".join(["word"] * 12)
        lines = page_facsimile.fit_words_to_lines(text, [110.0, 110.0, 70.0], 10.0, half_em)
        self.assertEqual([len(line.split()) for line in lines], [4, 4, 4]) if lines and len(lines[2].split()) == 4 else None
        self.assertEqual(" ".join(lines), text)
        self.assertEqual(len(lines), 3)

    def test_words_that_cannot_fill_the_measured_lines_are_refused(self) -> None:
        text = " ".join(["word"] * 6)
        self.assertIsNone(page_facsimile.fit_words_to_lines(text, [300.0, 300.0, 300.0], 10.0, half_em))

    def test_a_fit_that_overruns_the_last_line_by_a_line_is_refused(self) -> None:
        text = " ".join(["word"] * 40)
        self.assertIsNone(page_facsimile.fit_words_to_lines(text, [95.0, 95.0], 10.0, half_em))

    def test_one_line_takes_everything(self) -> None:
        self.assertEqual(page_facsimile.fit_words_to_lines("a b c", [50.0], 10.0, half_em), ["a b c"])

    def test_an_old_reading_flows_when_the_fit_is_switched_off(self) -> None:
        self.enterContext(patch.object(page_facsimile, "FIT_OLD_READINGS", False))
        draft = measured_page()
        item = draft.entries[0].items[0]
        draft.entries[0].items[0] = PageItem(
            item.kind, item.text, style=item.style, alignment=item.alignment, box=item.box,
            emphasis=item.emphasis, lines=None, line_boxes=item.line_boxes,
        )
        metrics, layouts = page_facsimile.plan_book(draft, half_em)
        (layout,) = layouts.values()
        (block,) = layout.blocks
        self.assertIsNone(block.printed)

    def test_an_old_reading_with_measured_lines_is_set_line_for_line(self) -> None:
        draft = measured_page()
        item = draft.entries[0].items[0]
        draft.entries[0].items[0] = PageItem(
            item.kind, item.text, style=item.style, alignment=item.alignment, box=item.box,
            emphasis=item.emphasis, lines=None, line_boxes=item.line_boxes,
        )
        self.assertFalse(draft.entries[0].items[0].line_for_line)
        metrics, layouts = page_facsimile.plan_book(draft, half_em)
        (layout,) = layouts.values()
        (block,) = layout.blocks
        self.assertIsNotNone(block.printed)
        self.assertEqual(len(block.printed), len(LINE_TEXTS))
        self.assertEqual(" ".join(line.text for line in block.printed), item.text)
        baselines = [line.baseline for line in block.printed]
        self.assertEqual(baselines, sorted(baselines))


class BaselineGridTests(unittest.TestCase):
    """Measured baselines are held to the block's own grid of pitches: a
    short line read a tenth of a line low comes back up, and a blank line
    the original leaves inside a block stays a whole rung (2026-10-22)."""

    def _page(self, baselines):
        from mdcs.layout import LineBox

        texts = LINE_TEXTS[: len(baselines)]
        boxes = [
            LineBox(x=BLOCK_LEFT, y=b - 0.012, width=BLOCK_WIDTH, height=0.016, baseline=b, x_height=0.0075)
            for b in baselines
        ]
        item = PageItem(
            PARAGRAPH, " ".join(texts), style="first-line-indent:no", alignment="justify",
            box=(BLOCK_LEFT, 0.20, BLOCK_WIDTH, baselines[-1] - 0.18), lines=texts, line_boxes=boxes,
        )
        entry = BookPageEntry(
            page_id="p1", name="s.jpg", position=1, printed_number=11, display_number="11",
            number_source=NUMBER_PRINTED, section=BODY, items=[item], has_reading=True,
        )
        _, layouts = page_facsimile.plan_book(BookDraft(title="G", author="", entries=[entry]), half_em)
        (layout,) = layouts.values()
        (block,) = layout.blocks
        return [line.baseline for line in block.printed]

    def test_a_baseline_read_low_is_brought_back_to_the_grid(self) -> None:
        pitch = 0.0225
        base = [0.212 + i * pitch for i in range(6)]
        base[2] += 0.1 * pitch  # a short line read a tenth of a line low
        out = self._page(base)
        steps = [b - a for a, b in zip(out, out[1:])]
        self.assertLess(max(steps) - min(steps), 0.1 * (steps[0]))

    def test_a_line_read_half_a_line_low_is_not_sent_down_a_rung(self) -> None:
        pitch = 0.0225
        base = [0.212 + i * pitch for i in range(6)]
        base[5] += 0.55 * pitch  # a one-word last line, read low
        out = self._page(base)
        steps = [b - a for a, b in zip(out, out[1:])]
        self.assertAlmostEqual(steps[4] / steps[0], 1.0, delta=0.1)

    def test_a_blank_line_inside_the_block_stays_a_whole_rung(self) -> None:
        pitch = 0.0225
        base = [0.212 + i * pitch for i in range(3)] + [0.212 + (i + 4) * pitch for i in range(3)]
        out = self._page(base)
        steps = [b - a for a, b in zip(out, out[1:])]
        self.assertAlmostEqual(steps[2] / steps[0], 2.0, delta=0.1)


def _centred_item(text: str, lines: list[str], *, left: float, width: float, top: float, pitch: float = 0.03) -> PageItem:
    """A short centred block — a title page's — with its measured lines."""
    boxes = [_line_box(index, left=left, width=width, top=top, pitch=pitch) for index in range(len(lines))]
    return PageItem(
        PARAGRAPH,
        text,
        style="first-line-indent:no",
        alignment="center",
        box=(left, top, width, len(lines) * pitch),
        emphasis=[],
        lines=lines,
        line_boxes=boxes,
    )


def title_page_book() -> BookDraft:
    """A book of twelve ordinary measured pages and one title page whose
    widest paragraph is a short centred block (sheet 1 of the sourcebook,
    EL-177): "Edited by" at 0.35 of the page width, the citation under it."""
    from mdcs.complete_book import FRONT_MATTER

    draft = measured_page()
    (body,) = draft.entries
    entries = []
    edited = _centred_item(
        "Edited by Kofi Kumado and S. O. Gyandoh Jr.",
        ["Edited by", "Kofi Kumado and S. O. Gyandoh Jr."],
        left=0.327, width=0.35, top=0.56,
    )
    cited = _centred_item(
        "This book may be cited as 2 G & G 739 (2d)",
        ["This book may be cited as", "2 G & G 739 (2d)"],
        left=0.385, width=0.23, top=0.62,
    )
    entries.append(
        BookPageEntry(
            page_id="title",
            name="sheet-1.jpg",
            position=1,
            printed_number=None,
            display_number="",
            number_source=NUMBER_PRINTED,
            section=FRONT_MATTER,
            items=[edited, cited],
            has_reading=True,
        )
    )
    for index in range(12):
        entries.append(
            BookPageEntry(
                page_id=f"p{index + 2}",
                name=f"sheet-{index + 2}.jpg",
                position=index + 2,
                printed_number=index + 1,
                display_number=str(index + 1),
                number_source=NUMBER_PRINTED,
                section=BODY,
                items=list(body.items),
                has_reading=True,
            )
        )
    return BookDraft(title="Titled", author="", entries=entries)


class ShortPageScaleTests(unittest.TestCase):
    """A page whose widest paragraph is a short centred line is scaled to
    the book's column, not to its own lines (sheet 1, EL-177): scaled to
    "Edited by" the title page came out twice too large, every block sat
    twice too low, and the imprint fell off the foot."""

    def test_a_title_page_is_scaled_to_the_books_column(self) -> None:
        metrics, layouts = page_facsimile.plan_book(title_page_book(), half_em)
        self.assertTrue(metrics.from_boxes)
        self.assertAlmostEqual(metrics.body_width_units, BLOCK_WIDTH, places=3)
        title = layouts["title"]
        first, second = title.blocks
        vscale = metrics.measure / BLOCK_WIDTH * metrics.aspect
        # The two blocks stand 0.06 of the page apart in the photograph:
        # that distance at the book's scale, not at the page's own.
        self.assertAlmostEqual(second.top - first.top, 0.06 * vscale, delta=1.0)
        self.assertEqual(title.squeeze, (1.0, 1.0, 1.0), "nothing to squeeze")
        # And the block sits where its box is, from the book's left edge.
        scale = metrics.measure / BLOCK_WIDTH
        self.assertAlmostEqual(first.x, (0.327 - BLOCK_LEFT) * scale, delta=1.0)

    def test_an_ordinary_page_keeps_its_own_scale(self) -> None:
        metrics, layouts = page_facsimile.plan_book(title_page_book(), half_em)
        (block,) = layouts["p2"].blocks
        self.assertAlmostEqual(block.width, metrics.measure, delta=0.5)

    def test_a_centred_block_is_never_spread(self) -> None:
        _, layouts = page_facsimile.plan_book(title_page_book(), half_em)
        for block in layouts["title"].blocks:
            self.assertIsNotNone(block.printed)
            self.assertFalse(any(line.justify for line in block.printed), block.item.text)


class LineStateTests(unittest.TestCase):
    """Each line of the PDF states its own word space and horizontal
    scale: a spread line's gaps once leaked into the unspread line after
    it ("2 G & G 739 (2d)", EL-177)."""

    def test_every_line_resets_the_word_space_and_scale(self) -> None:
        import io
        import re

        from pypdf import PdfReader

        page_map: dict[str, int] = {}
        pdf = complete_book_export.complete_book_pdf_bytes(measured_page(width=0.62), page_map=page_map)
        page = PdfReader(io.BytesIO(pdf)).pages[page_map["p1"]]
        content = page.get_contents().get_data().decode("latin1")
        objects = re.findall(r"BT(.*?)ET", content, flags=re.S)
        lines = [obj for obj in objects if "Tf" in obj and "Tj" in obj and "11" not in obj.split("Tj")[0][-6:]]
        self.assertGreaterEqual(len(lines), len(LINE_TEXTS))
        for obj in lines[: len(LINE_TEXTS)]:
            self.assertIn("0 Tw", obj)
            self.assertIn("100 Tz", obj)
        # The last printed line is not spread: nothing after its reset.
        last = lines[len(LINE_TEXTS) - 1]
        self.assertNotRegex(last, r"[1-9][\d.]* Tw")


class WordLineFitTests(unittest.TestCase):
    """A printed line too wide for Word's paragraph is condensed to it,
    so Word does not wrap its last word onto a line of its own ("three …
    of", EL-177)."""

    def test_a_line_wider_than_the_paragraph_is_condensed(self) -> None:
        import io

        from docx import Document
        from docx.oxml.ns import qn

        draft = measured_page()
        (entry,) = draft.entries
        item = entry.items[0]
        texts = list(item.lines)
        texts[2] = texts[2] + " and a run of words the printed line never had"
        entry.items[0] = PageItem(
            item.kind, " ".join(texts), style=item.style, alignment=item.alignment,
            box=item.box, emphasis=[], lines=texts, line_boxes=item.line_boxes,
        )
        data = complete_book_export.complete_book_docx_bytes(draft)
        document = Document(io.BytesIO(data))
        target = next(p for p in document.paragraphs if LINE_TEXTS[0] in p.text)
        widths = {}
        for run in target.runs:
            w = run._r.find(qn("w:rPr") + "/" + qn("w:w")) if run._r.rPr is not None else None
            widths[run.text] = int(w.get(qn("w:val"))) if w is not None else 100
        self.assertEqual(widths[LINE_TEXTS[-1]], 100, "a line that fits is left alone")
        condensed = widths[texts[2]]
        self.assertLess(condensed, 100)
        self.assertGreaterEqual(condensed, 75)


def _left_block(lines: list[str], boxes) -> PageItem:
    return PageItem(
        PARAGRAPH,
        " ".join(lines),
        style="first-line-indent:no",
        alignment="left",
        box=(0.16, 0.18, 0.30, 0.14),
        emphasis=[],
        lines=lines,
        line_boxes=boxes,
    )


class PhotographAlignmentTests(unittest.TestCase):
    """The owner's rule (2026-10-23): a block is set as the photograph sets
    it. A left-set block is ragged, never spread; a measured block is spread
    only when its lines reach both edges; a measurement broken into slivers
    by bleed-through is not believed (sheet 3's "Published by", EL-178)."""

    PUBLISHED = [
        "Published by",
        "Black Mask Limited",
        "P. O. Box CT 770,",
        "Cantonments-Accra",
        "E-mail: press4u@example.org",
    ]

    def _sliver_boxes(self):
        from mdcs.layout import LineBox

        widths = [0.288, 0.0011, 0.099, 0.162, 0.161]
        baselines = [0.195, 0.253, 0.274, 0.293, 0.312]
        return [
            LineBox(x=0.16, y=b - 0.012, width=w, height=0.016, baseline=b, x_height=0.0075)
            for w, b in zip(widths, baselines)
        ]

    def _good_left_boxes(self):
        from mdcs.layout import LineBox

        widths = [0.11, 0.16, 0.15, 0.15, 0.22]
        return [
            LineBox(x=0.16, y=0.183 + i * 0.0225, width=w, height=0.016, baseline=0.195 + i * 0.0225, x_height=0.0075)
            for i, w in enumerate(widths)
        ]

    def _place(self, item):
        scale = page_facsimile.PAGE_WIDTH
        placed = page_facsimile._printed_block(
            item,
            scale=scale,
            vscale=scale * page_facsimile.DEFAULT_ASPECT,
            page_left_units=0.12,
            first_top_units=0.18,
            top0=60.0,
            pitch_units=0.0225,
            min_pitch_units=0.02,
            size=10.0,
            measure=half_em,
        )
        self.assertIsNotNone(placed)
        return placed

    def test_a_measurement_of_slivers_is_not_believed(self) -> None:
        lines, x, width, top, height = self._place(_left_block(self.PUBLISHED, self._sliver_boxes()))
        self.assertEqual(len(lines), 5)
        self.assertFalse(any(line.justify for line in lines))
        for line, text in zip(lines, self.PUBLISHED):
            natural = half_em(" ".join(text.split()), 10.0, False, False)
            self.assertGreaterEqual(line.width, 0.9 * natural, text)
        pitches = [b.baseline - a.baseline for a, b in zip(lines, lines[1:])]
        self.assertTrue(all(abs(p - pitches[0]) < 0.01 for p in pitches), "one pitch, no jump")

    def test_a_left_set_block_is_never_spread(self) -> None:
        lines, *_ = self._place(_left_block(self.PUBLISHED, self._good_left_boxes()))
        self.assertEqual(len(lines), 5)
        self.assertFalse(any(line.justify for line in lines))

    def test_a_ragged_block_without_a_label_is_not_spread_either(self) -> None:
        item = _left_block(self.PUBLISHED, self._good_left_boxes())
        item = PageItem(
            item.kind, item.text, style=item.style, alignment=None, box=item.box,
            emphasis=[], lines=item.lines, line_boxes=item.line_boxes,
        )
        lines, *_ = self._place(item)
        self.assertFalse(any(line.justify for line in lines), "its lines do not reach both edges")

    def test_justified_lines_that_reach_both_edges_are_still_spread(self) -> None:
        _, layouts = page_facsimile.plan_book(measured_page(), half_em)
        (block,) = next(iter(layouts.values())).blocks
        flags = [line.justify for line in block.printed]
        self.assertTrue(all(flags[:-1]))
        self.assertFalse(flags[-1])
