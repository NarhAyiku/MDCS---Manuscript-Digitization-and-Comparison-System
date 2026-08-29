from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mdcs.core import ProjectStore
from mdcs.layout import LayoutBlock, LayoutDocument
from mdcs.scattered import (
    CONFIDENT,
    DUPLICATE,
    LINKED,
    UNCERTAIN,
    BookPage,
    ensure_scattered_batch,
    find_scattered_batch,
    is_scattered_batch,
    load_placements,
    merged_book_documents,
    merged_book_text,
    placement_report_html,
    placements_stale,
    position_label,
    propose_scattered_placements,
    save_placements,
)
from mdcs.sequencing import text_words


def _document(page_id: str, blocks: list[LayoutBlock]) -> LayoutDocument:
    return LayoutDocument(
        page_id=page_id,
        source_sha256="0" * 64,
        extraction_id=f"extraction-{page_id}",
        provider="openai",
        model="test-model",
        created_at="2026-08-08T00:00:00+00:00",
        blocks=blocks,
    )


def _paragraph(identifier: str, order: int, text: str, **extra) -> LayoutBlock:
    return LayoutBlock(
        id=identifier,
        kind="body_paragraph",
        order=order,
        text=text,
        **extra,
    )


def _chapter(identifier: str, order: int, text: str) -> LayoutBlock:
    return LayoutBlock(
        id=identifier,
        kind="page_header",
        order=order,
        text=text,
        role="chapter",
    )


def _sheet(page_id: str, name: str) -> dict:
    return {"id": page_id, "original_name": name}


def _book(texts: list[str]) -> list[BookPage]:
    pages: list[BookPage] = []
    offset = 0
    for number, text in enumerate(texts, start=1):
        words = text_words(text)
        pages.append(
            BookPage(
                number=number,
                text=text.strip(),
                words=words,
                start_word=offset,
            )
        )
        offset += len(words)
    return pages


# Twi-flavoured book text with distinct regions so anchoring is unambiguous.
_BOOK_TEXTS = [
    (
        "Ɔkyerɛkyerɛni no de anigye kaa asɛm no kyerɛɛ mmofra no nyinaa "
        "wɔ asɔredan no mu na wɔn nyinaa tiee no komm."
    ),
    (
        "Ɛda koro bi na abofra ketewa bi nantew faa kwan tenten no so "
        "kɔɔ nsu no ho na ɔhunuu nneɛma a ɛyɛ nwonwa wɔ hɔ."
    ),
    (
        "Mpanyimfo no hyiaa wɔ dua kɛse no ase na wɔdwenee ɔman no ho "
        "nsɛm bebree ho ansa na ade rebɛsa."
    ),
    (
        "Akwantu no baa awiei no na obiara de ahotɔ san kɔɔ ne fie na "
        "wɔkae saa da no nsɛm daa nyinaa."
    ),
]


class PlacementTests(unittest.TestCase):
    def test_anchor_places_sheet_near_its_book_region(self) -> None:
        # The sheet repeats part of page 3 and adds new words: it anchors
        # around page 3 but is not a duplicate.
        sheet_text = (
            "Mpanyimfo no hyiaa wɔ dua kɛse no ase na wɔdwenee ɔman no ho "
            "nsɛm foforo pii ka ho asɛm foforo bebree a wɔanka da"
        )
        proposal = propose_scattered_placements(
            [_sheet("sheet-1", "IMG_1")],
            [sheet_text],
            [None],
            _book(_BOOK_TEXTS),
        )
        placement = proposal.placements[0]
        self.assertIn(placement.confidence, (CONFIDENT, LINKED))
        self.assertIn(placement.after_book_page, (2, 3))
        self.assertTrue(placement.include_in_book)
        self.assertGreater(placement.anchor_coverage, 0.0)

    def test_duplicate_sheet_detected_and_excluded(self) -> None:
        proposal = propose_scattered_placements(
            [_sheet("sheet-1", "IMG_1")],
            [_BOOK_TEXTS[1]],
            [None],
            _book(_BOOK_TEXTS),
        )
        placement = proposal.placements[0]
        self.assertEqual(placement.confidence, DUPLICATE)
        self.assertEqual(placement.duplicate_of_page, 2)
        self.assertFalse(placement.include_in_book)
        self.assertIn("print of that page", " ".join(placement.signals))

    def test_hyphen_split_places_missing_sheet(self) -> None:
        # Book page 2 ends mid-word; the missing sheet opens with the rest
        # of the word and itself ends mid-word, completed by page 3.
        book = _book(
            [
                _BOOK_TEXTS[0],
                _BOOK_TEXTS[1].rstrip(".") + " na ɔkaa sɛ adwu-",
                "yɛfoɔ no bɛba ɔkyena. " + _BOOK_TEXTS[2],
                _BOOK_TEXTS[3],
            ]
        )
        sheet_text = (
            "ma no yɛ den dodo ma mmofra no. Wɔn nyinaa gye too mu sɛ adɛn "
            "nti na wɔbɛyɛ saa adwuma no ɔkwan foforo so wɔ afe foforo mu "
            "ansa na wɔakɔ. Nanso ɔpanyin baako kaa sɛ wɔnhwɛ adwu-"
        )
        proposal = propose_scattered_placements(
            [_sheet("sheet-1", "IMG_1")],
            [sheet_text],
            [None],
            book,
        )
        placement = proposal.placements[0]
        self.assertEqual(placement.after_book_page, 2)
        self.assertIn(placement.confidence, (CONFIDENT, LINKED))
        self.assertTrue(placement.include_in_book)
        self.assertTrue(
            any("split" in signal for signal in placement.signals),
            placement.signals,
        )

    def test_chapter_opening_sheet_not_glued_mid_sentence(self) -> None:
        book = _book(
            [
                _BOOK_TEXTS[0],
                _BOOK_TEXTS[1].rstrip(".") + " na ɔkaa sɛ adwu-",
                _BOOK_TEXTS[2],
            ]
        )
        document = _document(
            "sheet-1",
            [
                _chapter("chapter", 0, "Ti 12"),
                _paragraph(
                    "para",
                    1,
                    "Asɛm foforo koraa a ɛnni book no mu baabiara na ɛka "
                    "nnipa foforo ho nsɛm a wɔnnim wɔn.",
                ),
            ],
        )
        text = "Ti 12\n\n" + document.blocks[1].text
        proposal = propose_scattered_placements(
            [_sheet("sheet-1", "IMG_1")],
            [text],
            [document],
            book,
        )
        placement = proposal.placements[0]
        # The hyphen gap after page 2 must not capture a chapter opening.
        self.assertNotEqual(placement.after_book_page, 2)

    def test_unplaceable_sheet_uncertain_and_excluded(self) -> None:
        proposal = propose_scattered_placements(
            [_sheet("sheet-1", "IMG_1")],
            [
                "Nsɛm foforo koraa a ɛne nhoma no nni abusuabɔ biara na "
                "ɛnkasa book no ho hwee koraa da."
            ],
            [None],
            _book(_BOOK_TEXTS),
        )
        placement = proposal.placements[0]
        self.assertEqual(placement.confidence, UNCERTAIN)
        self.assertIsNone(placement.after_book_page)
        self.assertFalse(placement.include_in_book)

    def test_unread_sheet_flagged(self) -> None:
        proposal = propose_scattered_placements(
            [_sheet("sheet-1", "IMG_1")],
            [""],
            [None],
            _book(_BOOK_TEXTS),
        )
        placement = proposal.placements[0]
        self.assertEqual(placement.confidence, UNCERTAIN)
        self.assertIn("no AI reading", " ".join(placement.signals))

    def test_chained_sheets_insert_as_group(self) -> None:
        # Sheet A anchors to the book; sheet B is unknown text but reads
        # continuously after sheet A, so it joins A's position.
        sheet_a = (
            "Ɛda koro bi na abofra ketewa bi nantew faa kwan tenten no so "
            "kɔɔ nsu no ho na ɔhunuu nneɛma foforo pii ka ho na ɔfaa adwene "
            "sɛ ɔbɛkɔ akɔhwɛ deɛ ɛwɔ nsu no akyi no nyinaa ansa na wasan "
            "aba efie wɔ anwummerɛ no mu na ɔkaa ne maame sɛ mepɛ"
        )
        sheet_b = (
            "sɛ mekɔ bio ɔkyena anɔpa ntɛm ara na makɔhwɛ mmoa no a wɔwɔ "
            "hɔ no bio ansa na adekyeɛ."
        )
        proposal = propose_scattered_placements(
            [_sheet("sheet-a", "IMG_A"), _sheet("sheet-b", "IMG_B")],
            [sheet_a, sheet_b],
            [None, None],
            _book(_BOOK_TEXTS),
        )
        first, second = proposal.placements
        self.assertIsNotNone(first.after_book_page)
        self.assertEqual(second.after_book_page, first.after_book_page)
        self.assertEqual(first.chain_id, second.chain_id)
        self.assertLess(first.chain_position, second.chain_position)
        self.assertTrue(second.include_in_book)


class MergeTests(unittest.TestCase):
    def test_merged_text_heals_hyphen_seams(self) -> None:
        book = _book(
            [
                "Mmofra no kenkan nhoma no yiye na wɔkaa sɛ abo-",
                "hemaa no bɛba ɔkyena anɔpa.",
            ]
        )
        sheet_text = "fra no nyinaa ani gyee ho yiye. Afei wɔsee sɛ ɔ-"
        proposal = propose_scattered_placements(
            [_sheet("sheet-1", "IMG_1")],
            [sheet_text],
            [None],
            book,
        )
        placement = proposal.placements[0]
        self.assertEqual(placement.after_book_page, 1)
        merged = merged_book_text(book, proposal, {"sheet-1": sheet_text})
        self.assertIn("abofra no nyinaa", merged)
        self.assertIn("ɔhemaa no bɛba", merged)
        self.assertNotIn("abo-", merged)

    def test_book_only_seams_left_untouched(self) -> None:
        book = _book(
            [
                "Asɛm no kɔɔ so ara na wɔkaa bebree faa ho na wɔn nyinaa",
                "tee aseɛ yiye ansa na wɔkɔeɛ.",
            ]
        )
        proposal = propose_scattered_placements(
            [_sheet("sheet-1", "IMG_1")],
            [""],
            [None],
            book,
        )
        merged = merged_book_text(book, proposal, {})
        # No sheet involved: the two book pages stay separate paragraphs.
        self.assertIn("nyinaa\n\ntee", merged)

    def test_merged_documents_preserve_sheet_italics(self) -> None:
        book = _book(_BOOK_TEXTS[:2])
        sheet_document = _document(
            "sheet-1",
            [
                _paragraph(
                    "para", 0, "Nsɛm a wɔatwerɛ no italic mu.", style="italic"
                )
            ],
        )
        proposal = propose_scattered_placements(
            [_sheet("sheet-1", "IMG_1")],
            [_BOOK_TEXTS[0]],  # duplicate → excluded
            [sheet_document],
            book,
        )
        proposal.placements[0].confidence = LINKED
        proposal.placements[0].include_in_book = True
        proposal.placements[0].after_book_page = 1
        documents = merged_book_documents(
            book,
            proposal,
            {"sheet-1": sheet_document},
            created_at="2026-08-08T00:00:00+00:00",
        )
        self.assertEqual(len(documents), 3)
        sheet_doc = documents[1]
        self.assertEqual(sheet_doc.blocks[0].style, "italic")
        self.assertEqual(
            sheet_doc.blocks[0].text, "Nsɛm a wɔatwerɛ no italic mu."
        )
        self.assertEqual(documents[0].provider, "local_book_ocr")

    def test_report_html_contains_placements_and_text(self) -> None:
        book = _book(_BOOK_TEXTS)
        sheet_text = _BOOK_TEXTS[1]
        proposal = propose_scattered_placements(
            [_sheet("sheet-1", "IMG_1")],
            [sheet_text],
            [None],
            book,
        )
        report = placement_report_html(
            proposal, book, {"sheet-1": sheet_text}, "Nwoma Kɛseɛ"
        )
        self.assertIn("Nwoma Kɛseɛ", report)
        self.assertIn("IMG_1", report)
        self.assertIn("Duplicate print", report)
        self.assertIn("abofra ketewa", report)


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = ProjectStore(Path(self._tmp.name))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_ensure_scattered_batch_idempotent_and_kind_survives(self) -> None:
        self.assertIsNone(find_scattered_batch(self.store))
        first = ensure_scattered_batch(self.store)
        self.assertTrue(is_scattered_batch(first))
        second = ensure_scattered_batch(self.store)
        self.assertEqual(first["id"], second["id"])
        reloaded = ProjectStore(Path(self._tmp.name))
        found = find_scattered_batch(reloaded)
        self.assertIsNotNone(found)
        self.assertEqual(found["id"], first["id"])
        self.assertEqual(found["name"], "Scattered sheets")

    def test_placements_roundtrip_and_staleness(self) -> None:
        ensure_scattered_batch(self.store)
        book = _book(_BOOK_TEXTS)
        proposal = propose_scattered_placements(
            [_sheet("missing-sheet", "IMG_1")],
            [_BOOK_TEXTS[1]],
            [None],
            book,
            book_fingerprint="abc123",
            generated_at="2026-08-08T00:00:00+00:00",
        )
        save_placements(self.store, proposal)
        loaded = load_placements(self.store)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.book_fingerprint, "abc123")
        self.assertEqual(len(loaded.placements), 1)
        self.assertEqual(loaded.placements[0].confidence, DUPLICATE)
        self.assertEqual(loaded.placements[0].duplicate_of_page, 2)
        # The placed sheet is not a page of the store's batch, and the
        # store has no book manifest: both show up as staleness reasons.
        reasons = placements_stale(self.store, loaded)
        self.assertTrue(
            any("no longer in the batch" in reason for reason in reasons)
        )

    def test_position_labels(self) -> None:
        book = _book(_BOOK_TEXTS)
        proposal = propose_scattered_placements(
            [_sheet("s1", "IMG_1"), _sheet("s2", "IMG_2")],
            [_BOOK_TEXTS[1], ""],
            [None, None],
            book,
        )
        self.assertEqual(
            position_label(proposal.placements[0]),
            "Duplicate print of book page 2",
        )
        self.assertEqual(
            position_label(proposal.placements[1]), "Not placed yet"
        )


if __name__ == "__main__":
    unittest.main()
