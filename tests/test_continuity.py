from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from mdcs.continuity import (
    build_continuous_book,
    continues_previous,
    first_flow_paragraph,
    footnote_text,
    last_flow_paragraph,
    merge_continuation,
    page_flow,
    page_footnote_blocks,
    printed_folio,
    printed_page_number,
    roman_to_int,
    review_page_order,
    review_store_page_order,
    versus_line,
)
from mdcs.core import ProjectStore
from mdcs.layout import EmphasisSpan, LayoutBlock, LayoutDocument


def _document(page_id: str, blocks: list[LayoutBlock]) -> LayoutDocument:
    return LayoutDocument(
        page_id=page_id,
        source_sha256="0" * 64,
        extraction_id=f"extraction-{page_id}",
        provider="openai",
        model="test-model",
        created_at="2026-07-31T00:00:00+00:00",
        blocks=blocks,
    )


def _paragraph(identifier: str, order: int, text: str) -> LayoutBlock:
    return LayoutBlock(
        id=identifier,
        kind="body_paragraph",
        order=order,
        text=text,
    )


def _page(page_id: str, name: str) -> dict:
    return {"id": page_id, "original_name": name}


class FootnoteBlockTests(unittest.TestCase):
    """``page_footnote_blocks`` walks beside ``page_flow``'s footnotes: same
    filter, same order, same count — so the draft can keep a note's
    emphasis spans next to its text (emphasis proof, 2026-10-01)."""

    def test_footnote_blocks_walk_beside_the_flows_footnotes(self) -> None:
        document = _document(
            "p1",
            [
                _paragraph("p", 0, "Body text."),
                LayoutBlock(
                    id="f2",
                    kind="footnote",
                    order=2,
                    text="Second note",
                    label="²",
                    emphasis=[EmphasisSpan(text="Second", style="italic")],
                ),
                LayoutBlock(
                    id="f1", kind="footnote", order=1, text="First note", label="¹"
                ),
                LayoutBlock(
                    id="f3",
                    kind="footnote",
                    order=3,
                    text="Dropped",
                    label="³",
                    reconstructed=True,
                    accepted=False,
                ),
            ],
        )
        flow, footnotes = page_flow(document)
        blocks = page_footnote_blocks(document)
        self.assertEqual(footnotes, ["¹ First note", "² Second note"])
        self.assertEqual([footnote_text(block) for block in blocks], footnotes)
        self.assertEqual([len(block.emphasis) for block in blocks], [0, 1])
        self.assertEqual([item.text for item in flow], ["Body text."])


    def test_an_index_blocks_first_indent_is_kept(self) -> None:
        """EL-137: Part I's Index of Subjects carries its levels as leading
        spaces; a continuation block opening at level one must keep them,
        while the trailing end and an all-space block are still trimmed."""
        document = _document(
            "p1",
            [
                LayoutBlock(
                    id="s",
                    kind="special_passage",
                    order=0,
                    role="list",
                    text="      Consequential invalidity of minister’s order\n"
                    "            thereunder ............ 425  \n",
                ),
                _paragraph("blank", 1, "   \n  "),
                LayoutBlock(
                    id="l",
                    kind="special_passage",
                    order=2,
                    role="list",
                    label="Arbitration",
                    text="  Judgment refusing to set award aside",
                ),
            ],
        )
        flow, _ = page_flow(document)
        self.assertEqual(
            [item.text for item in flow],
            [
                "      Consequential invalidity of minister’s order\n"
                "            thereunder ............ 425",
                "Arbitration   Judgment refusing to set award aside",
            ],
        )


class ContinuationHeuristicTests(unittest.TestCase):
    def test_hyphen_break_is_a_continuation(self) -> None:
        self.assertTrue(
            continues_previous("the sacred drum-", "ming ceremony began")
        )

    def test_unfinished_sentence_with_lowercase_start_continues(self) -> None:
        self.assertTrue(
            continues_previous(
                "The elders gathered at the palace and",
                "spoke until dawn.",
            )
        )

    def test_terminal_punctuation_ends_the_paragraph(self) -> None:
        self.assertFalse(
            continues_previous(
                "The elders gathered at the palace.",
                "the next morning was quiet",
            )
        )

    def test_uppercase_start_is_a_new_paragraph(self) -> None:
        self.assertFalse(
            continues_previous(
                "The elders gathered at the palace and",
                "Nana rose to speak.",
            )
        )

    def test_lowercase_ghanaian_character_continues(self) -> None:
        self.assertTrue(
            continues_previous("Ɔhene no kasa kyerɛɛ", "ɔmanfo no nyinaa.")
        )

    def test_hyphen_merge_repairs_the_word(self) -> None:
        self.assertEqual(
            merge_continuation("the sacred drum-", "ming ceremony"),
            "the sacred drumming ceremony",
        )

    def test_sentence_merge_uses_one_space(self) -> None:
        self.assertEqual(
            merge_continuation("palace and", "spoke until dawn."),
            "palace and spoke until dawn.",
        )


class BuildContinuousBookTests(unittest.TestCase):
    def test_paragraph_continuing_across_pages_is_joined(self) -> None:
        pages = [_page("p1", "one.jpg"), _page("p2", "two.jpg")]
        documents = [
            _document(
                "p1", [_paragraph("body-paragraph-0001", 0, "He spoke of the drum-")]
            ),
            _document(
                "p2",
                [_paragraph("body-paragraph-0001", 0, "ming and the dance.")],
            ),
        ]
        book = build_continuous_book(pages, documents)
        self.assertIn("He spoke of the drumming and the dance.", book.text)
        self.assertEqual(len(book.joins), 1)
        self.assertTrue(book.joins[0].hyphenated)
        self.assertEqual(book.joins[0].previous_page_id, "p1")
        self.assertEqual(book.joins[0].next_page_id, "p2")

    def test_finished_paragraphs_stay_separate(self) -> None:
        pages = [_page("p1", "one.jpg"), _page("p2", "two.jpg")]
        documents = [
            _document("p1", [_paragraph("body-paragraph-0001", 0, "First page.")]),
            _document("p2", [_paragraph("body-paragraph-0001", 0, "Second page.")]),
        ]
        book = build_continuous_book(pages, documents)
        self.assertEqual(book.text, "First page.\n\nSecond page.")
        self.assertEqual(book.joins, [])

    def test_page_numbers_and_running_headers_leave_the_flow(self) -> None:
        blocks = [
            LayoutBlock(
                id="page-header-0001",
                kind="page_header",
                order=0,
                text="ASANTE HISTORY",
                role="running_header",
            ),
            _paragraph("body-paragraph-0001", 1, "The story continues."),
            LayoutBlock(
                id="page-number-0001",
                kind="page_number",
                order=2,
                text="23",
                role="printed_page_number",
            ),
        ]
        book = build_continuous_book(
            [_page("p1", "one.jpg")], [_document("p1", blocks)]
        )
        self.assertEqual(book.text, "The story continues.")

    def test_chapter_headers_are_kept_and_block_merging(self) -> None:
        pages = [_page("p1", "one.jpg"), _page("p2", "two.jpg")]
        documents = [
            _document(
                "p1",
                [_paragraph("body-paragraph-0001", 0, "the chapter ended and")],
            ),
            _document(
                "p2",
                [
                    LayoutBlock(
                        id="page-header-0001",
                        kind="page_header",
                        order=0,
                        text="CHAPTER TWO",
                        role="chapter",
                    ),
                    _paragraph("body-paragraph-0001", 1, "a new tale began."),
                ],
            ),
        ]
        book = build_continuous_book(pages, documents)
        self.assertIn("CHAPTER TWO", book.text)
        self.assertEqual(book.joins, [])

    def test_footnotes_become_endnotes_with_page_names(self) -> None:
        blocks = [
            _paragraph("body-paragraph-0001", 0, "Main text."),
            LayoutBlock(
                id="footnote-0001",
                kind="footnote",
                order=1,
                text="See the royal archives.",
                label="1",
            ),
        ]
        book = build_continuous_book(
            [_page("p1", "one.jpg")], [_document("p1", blocks)]
        )
        self.assertEqual(book.footnote_count, 1)
        self.assertIn("Footnotes", book.text)
        self.assertIn("[one.jpg] 1 See the royal archives.", book.text)
        self.assertTrue(book.text.startswith("Main text."))

    def test_missing_page_breaks_the_join_and_is_reported(self) -> None:
        pages = [
            _page("p1", "one.jpg"),
            _page("p2", "two.jpg"),
            _page("p3", "three.jpg"),
        ]
        documents = [
            _document(
                "p1", [_paragraph("body-paragraph-0001", 0, "cut off mid-")]
            ),
            None,
            _document(
                "p3", [_paragraph("body-paragraph-0001", 0, "sentence here.")]
            ),
        ]
        book = build_continuous_book(pages, documents)
        self.assertEqual(book.missing_page_ids, ["p2"])
        self.assertEqual(book.joins, [])
        self.assertIn("cut off mid-", book.text)
        self.assertIn("sentence here.", book.text)

    def test_unaccepted_reconstructions_are_excluded(self) -> None:
        blocks = [
            _paragraph("body-paragraph-0001", 0, "Certain text."),
            LayoutBlock(
                id="overlay-fragment-0001",
                kind="overlay_fragment",
                order=1,
                text="guessed repair",
                reconstructed=True,
                accepted=False,
            ),
        ]
        book = build_continuous_book(
            [_page("p1", "one.jpg")], [_document("p1", blocks)]
        )
        self.assertEqual(book.text, "Certain text.")

    def test_mismatched_lengths_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            build_continuous_book([_page("p1", "one.jpg")], [])

    def test_chapter_headings_start_a_new_exported_page(self) -> None:
        pages = [_page("p1", "one.jpg"), _page("p2", "two.jpg")]
        documents = [
            _document(
                "p1", [_paragraph("body-paragraph-0001", 0, "The end of one.")]
            ),
            _document(
                "p2",
                [
                    LayoutBlock(
                        id="page-header-0001",
                        kind="page_header",
                        order=0,
                        text="CHAPTER TWO",
                        role="chapter",
                    ),
                    _paragraph("body-paragraph-0001", 1, "A new tale began."),
                ],
            ),
        ]
        book = build_continuous_book(pages, documents)
        self.assertIn("\fCHAPTER TWO", book.text)

    def test_endnotes_start_on_their_own_page(self) -> None:
        blocks = [
            _paragraph("body-paragraph-0001", 0, "Main text."),
            LayoutBlock(
                id="footnote-0001",
                kind="footnote",
                order=1,
                text="A note.",
                label="1",
            ),
        ]
        book = build_continuous_book(
            [_page("p1", "one.jpg")], [_document("p1", blocks)]
        )
        self.assertIn("\fFootnotes", book.text)


class FlowParagraphTests(unittest.TestCase):
    def test_first_and_last_body_paragraphs_are_exposed(self) -> None:
        document = _document(
            "p1",
            [
                _paragraph("body-paragraph-0001", 0, "Opening words and"),
                _paragraph("body-paragraph-0002", 1, "closing words."),
            ],
        )
        self.assertEqual(first_flow_paragraph(document), "Opening words and")
        self.assertEqual(last_flow_paragraph(document), "closing words.")

    def test_a_heading_first_means_no_continuation_entry(self) -> None:
        document = _document(
            "p1",
            [
                LayoutBlock(
                    id="page-header-0001",
                    kind="page_header",
                    order=0,
                    text="CHAPTER ONE",
                    role="chapter",
                ),
                _paragraph("body-paragraph-0001", 1, "body text"),
            ],
        )
        self.assertIsNone(first_flow_paragraph(document))
        self.assertEqual(last_flow_paragraph(document), "body text")


def _numbered_document(page_id: str, printed: str | None) -> LayoutDocument:
    blocks = [_paragraph("body-paragraph-0001", 0, f"text of {page_id}")]
    if printed is not None:
        blocks.append(
            LayoutBlock(
                id="page-number-0001",
                kind="page_number",
                order=1,
                text=printed,
                role="printed_page_number",
            )
        )
    return _document(page_id, blocks)


class PrintedPageNumberTests(unittest.TestCase):
    def test_digits_are_parsed_from_the_printed_number(self) -> None:
        self.assertEqual(
            printed_page_number(_numbered_document("p1", "p. 23")), 23
        )

    def test_pages_without_a_number_return_none(self) -> None:
        self.assertIsNone(printed_page_number(_numbered_document("p1", None)))
        self.assertIsNone(printed_page_number(None))
        self.assertIsNone(
            printed_page_number(_numbered_document("p1", "unnumbered"))
        )


class ReviewPageOrderTests(unittest.TestCase):

    def test_roman_folios_are_read_but_never_order_the_body(self) -> None:
        for text, value, printed in (
            ("vii", 7, "vii"),
            ("XV", 15, "XV"),
            ("p. xii", 12, "xii"),
            ("[iv]", 4, "iv"),
            ("- ix -", 9, "ix"),
        ):
            folio = printed_folio(_numbered_document("p1", text))
            self.assertIsNotNone(folio, text)
            self.assertEqual((folio.number, folio.numeral, folio.text), (value, "roman", printed))
            # The body-ordering value stays arabic-only.
            self.assertIsNone(printed_page_number(_numbered_document("p1", text)))
        arabic = printed_folio(_numbered_document("p1", "p. 23"))
        self.assertEqual((arabic.number, arabic.numeral), (23, "arabic"))
        # Words that happen to be spelt in roman letters are not folios.
        for word in ("mix", "did", "civil", "mm", "unnumbered", ""):
            self.assertIsNone(roman_to_int(word), word)
            self.assertIsNone(printed_folio(_numbered_document("p1", word)), word)

    def test_in_sequence_numbers_are_accepted(self) -> None:
        pages = [_page("p1", "a.jpg"), _page("p2", "b.jpg")]
        documents = [
            _numbered_document("p1", "1"),
            _numbered_document("p2", "2"),
        ]
        review = review_page_order(pages, documents)
        self.assertEqual(review.numbered_count, 2)
        self.assertEqual(review.out_of_sequence_ids, [])
        self.assertIsNone(review.proposed_order)

    def test_out_of_sequence_pages_are_flagged_and_sorted(self) -> None:
        pages = [
            _page("p1", "a.jpg"),
            _page("p2", "b.jpg"),
            _page("p3", "c.jpg"),
            _page("p4", "d.jpg"),
        ]
        documents = [
            _numbered_document("p1", "1"),
            _numbered_document("p2", "3"),
            _numbered_document("p3", "2"),
            _numbered_document("p4", None),
        ]
        review = review_page_order(pages, documents)
        self.assertEqual(review.out_of_sequence_ids, ["p3"])
        # The unnumbered page travels with the numbered page it follows.
        self.assertEqual(review.proposed_order, ["p1", "p3", "p4", "p2"])

    def test_without_numbers_nothing_is_proposed(self) -> None:
        pages = [_page("p1", "a.jpg"), _page("p2", "b.jpg")]
        documents = [
            _numbered_document("p1", None),
            _numbered_document("p2", None),
        ]
        review = review_page_order(pages, documents)
        self.assertEqual(review.numbered_count, 0)
        self.assertEqual(review.out_of_sequence_ids, [])
        self.assertIsNone(review.proposed_order)


def _png_bytes(color: tuple[int, int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), color).save(buffer, format="PNG")
    return buffer.getvalue()


class StorePageOrderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory()
        self.store = ProjectStore(
            Path(self.temp_directory.name) / "project"
        )
        added = self.store.add_uploads(
            [
                ("a.png", _png_bytes((255, 0, 0))),
                ("b.png", _png_bytes((0, 255, 0))),
                ("c.png", _png_bytes((0, 0, 255))),
            ]
        )["added"]
        printed = {"a.png": "1", "b.png": "3", "c.png": "2"}
        for page in added:
            document = _numbered_document(
                page["id"], printed[page["original_name"]]
            )
            self.store.save_layout_extraction(
                document.model_copy(
                    update={"source_sha256": page["sha256"]}
                )
            )

    def tearDown(self) -> None:
        self.temp_directory.cleanup()

    def test_review_and_sort_restore_the_printed_sequence(self) -> None:
        review = review_store_page_order(self.store)
        self.assertEqual(review.numbered_count, 3)
        self.assertTrue(review.out_of_sequence_ids)
        self.assertIsNotNone(review.proposed_order)
        self.store.set_page_order(review.proposed_order)
        numbers = [
            printed_page_number(
                self.store.effective_layout(page["id"])
            )
            for page in self.store.pages()
        ]
        self.assertEqual(numbers, [1, 2, 3])

    def test_set_page_order_rejects_a_stale_page_list(self) -> None:
        with self.assertRaises(ValueError):
            self.store.set_page_order(["only-one-page"])


def _case_name_document(
    page_id: str,
    number_text: str | None,
    number_order: int,
    *,
    second_party: str = "BARTLETT (DISTRICT COMMISSIONER) and F. G. CROWTHER",
) -> LayoutDocument:
    """Page 129 of cloud book a1159938 as the reader returned it."""
    blocks = [
        LayoutBlock(
            id="h1", kind="page_header", order=0, text="ALUWAH and Others",
            role="title",
        ),
        LayoutBlock(
            id="h2", kind="page_header", order=2, text=second_party, role="title"
        ),
        _paragraph("p1", 3, "Appeal from the judgment of the Divisional Court."),
    ]
    if number_text is not None:
        blocks.append(
            LayoutBlock(
                id="n1",
                kind="page_number",
                order=number_order,
                text=number_text,
                role="printed_page_number",
            )
        )
    return _document(page_id, blocks)


class VersusLineTests(unittest.TestCase):
    """The "v" of a case name filed as the printed page number.

    UAT 2026-10-01, cloud book a1159938: "ALUWAH and Others / v / BARTLETT
    (DISTRICT COMMISSIONER) and F. G. CROWTHER" came back with the "v" as
    the folio, and the finished book printed page "v" between 128 and 130.
    """

    def test_a_lone_v_between_two_party_headings_is_the_versus(self) -> None:
        found = versus_line(_case_name_document("p129", "v", 1))
        self.assertIsNotNone(found)
        self.assertEqual(found.text, "v")
        # Belongs before the second party, which is flow item 1.
        self.assertEqual(found.flow_index, 1)

    def test_the_block_is_found_wherever_the_layout_put_its_order(self) -> None:
        # mdcs.layout appends the page-number block after everything else,
        # so its order says nothing about where the line sits on the sheet.
        found = versus_line(_case_name_document("p129", "v", 4))
        self.assertIsNotNone(found)
        self.assertEqual(found.flow_index, 1)

    def test_every_spelling_of_versus_is_recognised(self) -> None:
        for text in ("V", "v.", "vs", "vs.", "-v-"):
            found = versus_line(_case_name_document("p129", text, 1))
            self.assertIsNotNone(found, text)
            self.assertEqual(found.text, text)

    def test_a_real_roman_folio_is_not_a_versus(self) -> None:
        self.assertIsNone(versus_line(_case_name_document("p7", "vii", 1)))
        self.assertIsNone(versus_line(_case_name_document("p7", "23", 1)))
        self.assertIsNone(versus_line(_case_name_document("p7", None, 1)))
        self.assertIsNone(versus_line(None))

    def test_a_v_needs_two_capitalised_headings_around_it(self) -> None:
        # One heading only: there is no pair for the "v" to sit between.
        single = _document(
            "p5",
            [
                LayoutBlock(
                    id="h1", kind="page_header", order=0, text="PREFACE",
                    role="title",
                ),
                _paragraph("p1", 1, "This book collects the cases."),
                LayoutBlock(
                    id="n1", kind="page_number", order=2, text="v",
                    role="printed_page_number",
                ),
            ],
        )
        self.assertIsNone(versus_line(single))
        # A second heading that does not start with a capital is not a
        # party's name.
        self.assertIsNone(
            versus_line(
                _case_name_document("p5", "v", 1, second_party="and another")
            )
        )

    def test_the_folio_parser_itself_still_reads_v_as_five(self) -> None:
        # Whether a "v" is a folio or a versus is settled against the
        # neighbouring sheets, in mdcs.complete_book; the parse is honest.
        folio = printed_folio(_case_name_document("p129", "v", 1))
        self.assertEqual((folio.number, folio.numeral), (5, "roman"))


if __name__ == "__main__":
    unittest.main()
