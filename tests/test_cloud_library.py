"""What a person may do to a book the pipeline has read.

Two things: correct a page's text, and delete a book. Both act on the
fakes' *state* — the row a correction lands in, the objects a deletion
removes — rather than on the calls made on the way, so a test here fails
when the wrong thing is left behind, not when the code is rearranged.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cloud_fakes import FakeDatabase, FakeObjectStore  # noqa: E402

from mdcs.cloud import db as cloud_db  # noqa: E402
from mdcs.cloud import library, objects  # noqa: E402
from mdcs.layout import (  # noqa: E402
    LayoutBlock,
    LayoutDocument,
    layout_to_plain_text,
)

FIXED = "Ɔdomankoma Nyankopɔn nyinaa."
STILL_UNCLEAR = "Ɔdomankoma ⟦unclear⟧ nyinaa!"


def a_reading(book_id: str, number: int = 1) -> LayoutDocument:
    """A page with a heading, two paragraphs, a footnote and a folio.

    The second paragraph carries the reader's mark, and a note about what
    it could see, which is what the editor has to show.
    """
    return LayoutDocument(
        page_id=f"{book_id}-p{number:05d}",
        source_sha256="0" * 64,
        extraction_id=f"extraction-{number}",
        provider="openai",
        model="gpt-5.6-terra",
        created_at="2026-08-30T00:00:00+00:00",
        blocks=[
            LayoutBlock(
                id="h1",
                kind="page_header",
                order=0,
                text="ASƐM A ƐDI KAN",
                role="chapter",
            ),
            LayoutBlock(
                id="p1",
                kind="body_paragraph",
                order=1,
                text="Nkyerɛkyerɛmu a ɛdi kan.",
            ),
            LayoutBlock(
                id="p2",
                kind="body_paragraph",
                order=2,
                text="Ɔdomankoma ⟦unclear⟧ nyinaa.",
                needs_review=True,
                note="ankoma (blur)",
            ),
            LayoutBlock(
                id="f1",
                kind="footnote",
                order=3,
                text="Ɛfa Twi kasa ho.",
                label="1",
            ),
            LayoutBlock(id="n1", kind="page_number", order=4, text="12"),
        ],
    )


class LibraryCase(unittest.TestCase):
    """One book of two pages: one read with a gap in it, one that failed."""

    def setUp(self) -> None:
        self.database = FakeDatabase()
        self.store = FakeObjectStore()
        self.book_id = self.database.create_book(title="Kasa Bi")
        self.database.create_page_stubs(
            self.book_id,
            [
                cloud_db.PageStub(
                    page_number=number,
                    source_key=objects.source_key(
                        self.book_id, "b", number - 1, "sheet.jpg"
                    ),
                    source_index=0,
                )
                for number in (1, 2)
            ],
        )
        self.reading = a_reading(self.book_id)
        self.database.write_page_result(
            book_id=self.book_id,
            page_number=1,
            text=layout_to_plain_text(self.reading),
            document=self.reading.model_dump(mode="json"),
            image_key=objects.page_image_key(self.book_id, 1),
            provider="openai",
            model="gpt-5.6-terra",
            word_count=9,
            unclear_count=1,
        )
        self.database.write_page_failure(
            book_id=self.book_id, page_number=2, error="refused"
        )
        self.database.set_book_status(self.book_id, "complete", total_pages=2)
        self.patchers = [
            patch.object(library, "db", self.database),
            patch.object(library, "objects", self.store),
        ]
        for patcher in self.patchers:
            patcher.start()

    def tearDown(self) -> None:
        for patcher in reversed(self.patchers):
            patcher.stop()

    def row(self, number: int = 1) -> dict:
        return self.database.pages[(self.book_id, number)]


class EditableBlocksTests(LibraryCase):
    def test_blocks_come_in_reading_order_with_plain_titles(self) -> None:
        blocks = library.editable_blocks(self.reading)
        self.assertEqual(
            [block.title for block in blocks],
            ["Heading", "Paragraph 1", "Paragraph 2", "Footnote", "Page number"],
        )
        self.assertEqual(
            [block.id for block in blocks], ["h1", "p1", "p2", "f1", "n1"]
        )

    def test_the_reader_s_mark_and_note_travel_with_the_block(self) -> None:
        marked = [b for b in library.editable_blocks(self.reading) if b.needs_review]
        self.assertEqual([b.id for b in marked], ["p2"])
        self.assertEqual(marked[0].note, "ankoma (blur)")

    def test_an_unaccepted_reconstruction_is_not_offered(self) -> None:
        document = self.reading.model_copy(
            update={
                "blocks": self.reading.blocks
                + [
                    LayoutBlock(
                        id="r1",
                        kind="overlay_fragment",
                        order=5,
                        text="a guess",
                        reconstructed=True,
                        accepted=False,
                    )
                ]
            }
        )
        self.assertNotIn(
            "r1", [block.id for block in library.editable_blocks(document)]
        )


class BuildCorrectionTests(LibraryCase):
    def block(self, document: LayoutDocument, block_id: str) -> LayoutBlock:
        return next(block for block in document.blocks if block.id == block_id)

    def test_filling_the_gap_clears_the_mark(self) -> None:
        corrected = library.build_correction(self.reading, {"p2": FIXED})
        fixed = self.block(corrected, "p2")
        self.assertEqual(fixed.text, FIXED)
        self.assertFalse(fixed.needs_review)
        self.assertEqual(library.unclear_blocks(corrected), 0)
        self.assertEqual(corrected.provider, "human_review")
        self.assertEqual(corrected.source_extraction_id, "extraction-1")

    def test_a_gap_left_in_place_keeps_the_mark(self) -> None:
        corrected = library.build_correction(self.reading, {"p2": STILL_UNCLEAR})
        self.assertTrue(self.block(corrected, "p2").needs_review)
        self.assertEqual(library.unclear_blocks(corrected), 1)

    def test_an_untouched_marked_block_keeps_its_mark(self) -> None:
        corrected = library.build_correction(self.reading, {"p1": "Changed."})
        self.assertTrue(self.block(corrected, "p2").needs_review)
        self.assertEqual(self.block(corrected, "p1").text, "Changed.")

    def test_confirming_a_block_clears_the_mark_without_changing_words(
        self,
    ) -> None:
        corrected = library.build_correction(
            self.reading, {}, confirmed=["p2"]
        )
        confirmed = self.block(corrected, "p2")
        self.assertEqual(confirmed.text, self.block(self.reading, "p2").text)
        self.assertFalse(confirmed.needs_review)
        self.assertEqual(confirmed.verification_status, "confirmed")

    def test_the_structure_of_the_page_survives(self) -> None:
        corrected = library.build_correction(self.reading, {"p2": FIXED})
        self.assertEqual(
            [(block.kind, block.label) for block in corrected.blocks],
            [(block.kind, block.label) for block in self.reading.blocks],
        )

    def test_a_second_visit_builds_on_the_first(self) -> None:
        first = library.build_correction(self.reading, {"p1": "First fix."})
        second = library.build_correction(
            self.reading, {"p2": FIXED}, previous=first
        )
        self.assertEqual(self.block(second, "p1").text, "First fix.")
        self.assertEqual(self.block(second, "p2").text, FIXED)
        self.assertEqual(second.source_extraction_id, "extraction-1")

    def test_a_section_the_page_does_not_have_is_refused(self) -> None:
        with self.assertRaises(library.CorrectionError) as caught:
            library.build_correction(self.reading, {"zz": "x"})
        self.assertIn("zz", str(caught.exception))


class SaveCorrectionTests(LibraryCase):
    def test_saving_writes_the_correction_beside_the_reading(self) -> None:
        outcome = library.save_page_correction(self.book_id, 1, {"p2": FIXED})
        row = self.row()
        self.assertTrue(outcome.changed)
        self.assertIn(FIXED, str(row["corrected_text"]))
        self.assertIsNotNone(row["correction"])
        self.assertIsNotNone(row["corrected_at"])
        # The reader's own columns are exactly as the worker left them.
        self.assertEqual(row["document"], self.reading.model_dump(mode="json"))
        self.assertEqual(row["text"], layout_to_plain_text(self.reading))
        self.assertEqual(row["provider"], "openai")

    def test_the_review_count_follows_the_correction(self) -> None:
        self.assertEqual(self.database.book_progress(self.book_id).review_blocks, 1)
        library.save_page_correction(self.book_id, 1, {"p2": FIXED})
        progress = self.database.book_progress(self.book_id)
        self.assertEqual(progress.review_blocks, 0)
        self.assertEqual(progress.review_pages, 0)

    def test_a_gap_left_in_place_still_counts(self) -> None:
        outcome = library.save_page_correction(
            self.book_id, 1, {"p2": STILL_UNCLEAR}
        )
        self.assertEqual(outcome.unclear_count, 1)
        self.assertEqual(self.row()["unclear_count"], 1)

    def test_typing_nothing_new_writes_nothing(self) -> None:
        unchanged = {block.id: block.text for block in self.reading.blocks}
        outcome = library.save_page_correction(self.book_id, 1, unchanged)
        self.assertFalse(outcome.changed)
        self.assertIsNone(self.row()["correction"])
        self.assertEqual(self.row()["unclear_count"], 1)

    def test_a_second_save_keeps_the_first_fix(self) -> None:
        library.save_page_correction(self.book_id, 1, {"p1": "First fix."})
        library.save_page_correction(self.book_id, 1, {"p2": FIXED})
        text = str(self.row()["corrected_text"])
        self.assertIn("First fix.", text)
        self.assertIn(FIXED, text)

    def test_a_failed_page_cannot_be_corrected(self) -> None:
        with self.assertRaises(library.CorrectionError) as caught:
            library.save_page_correction(self.book_id, 2, {"p1": "x"})
        self.assertIn("no reading", str(caught.exception))
        self.assertIsNone(self.row(2)["correction"])

    def test_a_page_that_is_gone_says_so(self) -> None:
        with self.assertRaises(library.CorrectionError):
            library.save_page_correction(self.book_id, 9, {"p1": "x"})

    def test_a_reading_that_cannot_be_read_back_is_named_not_dropped(
        self,
    ) -> None:
        self.row()["document"] = "{not json"
        with self.assertRaises(library.CorrectionError) as caught:
            library.save_page_correction(self.book_id, 1, {"p1": "x"})
        self.assertIn("JSON", str(caught.exception))


class DiscardCorrectionTests(LibraryCase):
    def test_discarding_brings_the_reader_s_text_and_count_back(self) -> None:
        library.save_page_correction(self.book_id, 1, {"p2": FIXED})
        restored = library.discard_page_correction(self.book_id, 1)
        row = self.row()
        self.assertEqual(restored, 1)
        self.assertIsNone(row["correction"])
        self.assertIsNone(row["corrected_text"])
        self.assertIsNone(row["corrected_at"])
        self.assertEqual(row["unclear_count"], 1)
        self.assertEqual(self.database.book_progress(self.book_id).review_blocks, 1)

    def test_discarding_nothing_is_quiet(self) -> None:
        before = dict(self.row())
        self.assertEqual(library.discard_page_correction(self.book_id, 1), 1)
        self.assertEqual(self.row(), before)

    def test_discarding_on_a_page_that_is_gone_says_so(self) -> None:
        with self.assertRaises(library.CorrectionError):
            library.discard_page_correction(self.book_id, 9)


class RemoveBookTests(LibraryCase):
    def setUp(self) -> None:
        super().setUp()
        self.other_id = self.database.create_book(title="Another")
        self.mine = [
            objects.source_key(self.book_id, "b", 0, "sheet.jpg"),
            objects.page_image_key(self.book_id, 1),
            objects.upload_marker_key(self.book_id, "visit", "done"),
        ]
        for key in self.mine:
            self.store.put(key, b"x")
        self.theirs = objects.source_key(self.other_id, "b", 0, "sheet.jpg")
        self.store.put(self.theirs, b"y")

    def test_removing_a_book_takes_its_rows_and_its_files(self) -> None:
        removed = library.remove_book(self.book_id)
        self.assertEqual(removed.title, "Kasa Bi")
        self.assertEqual(removed.pages, 2)
        self.assertEqual(removed.objects_removed, 3)
        self.assertNotIn(self.book_id, self.database.books)
        self.assertEqual(
            [key for key in self.database.pages if key[0] == self.book_id], []
        )
        for key in self.mine:
            self.assertNotIn(key, self.store.contents)

    def test_another_book_is_untouched(self) -> None:
        library.remove_book(self.book_id)
        self.assertIn(self.other_id, self.database.books)
        self.assertIn(self.theirs, self.store.contents)

    def test_only_the_book_s_own_directory_is_cleared(self) -> None:
        library.remove_book(self.book_id)
        self.assertEqual(self.store.deleted_prefixes, [f"books/{self.book_id}/"])

    def test_a_bucket_that_refuses_leaves_the_book_listed(self) -> None:
        def refuse(prefix: str, **_) -> int:
            raise objects.ObjectStoreError("the bucket said no")

        with patch.object(self.store, "delete_prefix", refuse):
            with self.assertRaises(objects.ObjectStoreError):
                library.remove_book(self.book_id)
        self.assertIn(self.book_id, self.database.books)
        self.assertIn((self.book_id, 1), self.database.pages)
        for key in self.mine:
            self.assertIn(key, self.store.contents)

    def test_an_unknown_book_is_refused(self) -> None:
        with self.assertRaises(library.LibraryError):
            library.remove_book("book-999")


class PrintedLineCorrectionTests(LibraryCase):
    """A block the reader gave the printed lines of is corrected line by
    line, and the finished page is set from the corrected lines."""

    LINES = ["Nkyerɛkyerɛmu a ɛdi kan, na ɛkyerɛ", "nea ɔkyerɛ-", "kyerɛfo no ka."]
    PASSAGE = ["Ɔdomankoma,", "Nyankopɔn."]

    def setUp(self) -> None:
        super().setUp()
        from mdcs.layout import join_printed_lines

        self.reading = self.reading.model_copy(
            update={
                "blocks": [
                    block.model_copy(
                        update={
                            "text": join_printed_lines(self.LINES),
                            "lines": list(self.LINES),
                        }
                    )
                    if block.id == "p1"
                    else block
                    for block in self.reading.blocks
                ]
                + [
                    LayoutBlock(
                        id="s1",
                        kind="special_passage",
                        order=5,
                        text="\n".join(self.PASSAGE),
                        lines=list(self.PASSAGE),
                        role="verse",
                    )
                ]
            }
        )
        self.row()["document"] = self.reading.model_dump(mode="json")

    def corrected_block(self, block_id: str):
        reading, correction = library.page_documents(self.row())
        self.assertIsNotNone(correction)
        return next(block for block in correction.blocks if block.id == block_id)

    def test_the_editor_offers_the_lines_one_per_line(self) -> None:
        blocks = {b.id: b for b in library.editable_blocks(self.reading)}
        self.assertEqual(blocks["p1"].lines, self.LINES)
        self.assertEqual(blocks["p1"].lines_text, "\n".join(self.LINES))
        self.assertIsNone(blocks["p2"].lines)
        self.assertEqual(blocks["p2"].lines_text, blocks["p2"].text)

    def test_a_line_corrected_is_saved_as_lines_and_read_back_line_for_line(
        self,
    ) -> None:
        from types import SimpleNamespace

        from mdcs.complete_book import _item_from_block
        from mdcs.layout import join_printed_lines, printed_lines

        fixed = [self.LINES[0], "nea ɔkyerɛ-", "kyerɛfo no kae."]
        # The box as the viewer hands it over: one string, a line per line,
        # with a blank line that is dropped.
        outcome = library.save_page_correction(
            self.book_id, 1, {}, lines={"p1": "\n".join(fixed) + "\n\n"}
        )
        self.assertTrue(outcome.changed)
        block = self.corrected_block("p1")
        self.assertEqual(block.lines, fixed)
        self.assertEqual(block.text, join_printed_lines(fixed))
        self.assertEqual(block.text, "Nkyerɛkyerɛmu a ɛdi kan, na ɛkyerɛ nea ɔkyerɛkyerɛfo no kae.")
        self.assertEqual(printed_lines(block.lines, block.text), block.lines)
        self.assertIn(block.text, str(self.row()["corrected_text"]))

        item = _item_from_block("PARAGRAPH", block.text, block)
        self.assertEqual(item.lines, fixed)
        geometry = SimpleNamespace(lines={"p1": [object(), object(), object()]})
        placed = _item_from_block("PARAGRAPH", block.text, block, geometry)
        self.assertTrue(placed.line_for_line)

    def test_the_same_lines_again_write_nothing(self) -> None:
        outcome = library.save_page_correction(
            self.book_id, 1, {}, lines={"p1": "\n".join(self.LINES)}
        )
        self.assertFalse(outcome.changed)
        self.assertIsNone(self.row()["correction"])

    def test_a_changed_line_count_is_allowed(self) -> None:
        four = ["Nkyerɛkyerɛmu a ɛdi", "kan, na ɛkyerɛ", "nea ɔkyerɛ-", "kyerɛfo no ka."]
        library.save_page_correction(self.book_id, 1, {}, lines={"p1": four})
        block = self.corrected_block("p1")
        self.assertEqual(block.lines, four)
        # The same prose, broken differently: the text is unchanged.
        self.assertEqual(block.text, self.reading.blocks[1].text)

    def test_a_set_off_passage_keeps_its_lines_as_lines(self) -> None:
        library.save_page_correction(
            self.book_id, 1, {}, lines={"s1": ["Ɔdomankoma,", "Nyankopɔn!"]}
        )
        block = self.corrected_block("s1")
        self.assertEqual(block.text, "Ɔdomankoma,\nNyankopɔn!")
        self.assertEqual(block.lines, ["Ɔdomankoma,", "Nyankopɔn!"])

    def test_a_block_rewritten_whole_loses_lines_that_no_longer_add_up(
        self,
    ) -> None:
        from mdcs.complete_book import _item_from_block

        library.save_page_correction(self.book_id, 1, {"p1": "Rewritten whole."})
        block = self.corrected_block("p1")
        self.assertEqual(block.text, "Rewritten whole.")
        self.assertIsNone(block.lines)
        self.assertIsNone(_item_from_block("PARAGRAPH", block.text, block).lines)

    def test_a_block_left_alone_keeps_its_lines(self) -> None:
        library.save_page_correction(self.book_id, 1, {"p2": FIXED})
        self.assertEqual(self.corrected_block("p1").lines, self.LINES)

    def test_stale_lines_in_storage_are_dropped_on_the_way_back(self) -> None:
        library.save_page_correction(self.book_id, 1, {"p2": FIXED})
        stored = self.row()["correction"]
        for block in stored["blocks"]:
            if block["id"] == "p1":
                block["lines"] = ["Some other", "telling entirely."]
        block = self.corrected_block("p1")
        self.assertIsNone(block.lines)
        self.assertIsNone(
            next(b for b in library.editable_blocks(
                library.page_documents(self.row())[1]
            ) if b.id == "p1").lines
        )

    def test_a_line_block_the_page_does_not_have_is_refused(self) -> None:
        with self.assertRaises(library.CorrectionError) as caught:
            library.build_correction(self.reading, {}, lines={"zz": ["x"]})
        self.assertIn("zz", str(caught.exception))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
