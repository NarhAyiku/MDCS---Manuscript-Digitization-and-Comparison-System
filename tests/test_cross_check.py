from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from mdcs.core import ProjectStore
from mdcs.cross_check import (
    cross_check_reasons,
    pages_needing_cross_check,
)
from mdcs.layout import layout_from_plain_text
from mdcs.reading import pages_needing_reading


def _png_bytes(color: tuple[int, int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _ai_layout(page: dict, text: str):
    return layout_from_plain_text(
        page_id=page["id"],
        source_sha256=page["sha256"],
        text=text,
        provider="openai",
        model="gpt-5.6-sol",
    )


class CrossCheckSelectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory()
        self.store = ProjectStore(Path(self.temp_directory.name) / "project")
        added = self.store.add_uploads(
            [
                ("clean.png", _png_bytes((10, 10, 10))),
                ("unread.png", _png_bytes((20, 20, 20))),
                ("rough.png", _png_bytes((30, 30, 30))),
                ("unclear.png", _png_bytes((40, 40, 40))),
                ("disputed.png", _png_bytes((50, 50, 50))),
                ("check_failed.png", _png_bytes((60, 60, 60))),
                ("corrected.png", _png_bytes((70, 70, 70))),
                ("certified.png", _png_bytes((80, 80, 80))),
            ]
        )["added"]
        (
            self.clean,
            self.unread,
            self.rough,
            self.unclear,
            self.disputed,
            self.check_failed,
            self.corrected,
            self.certified,
        ) = added

        self.store.save_layout_extraction(
            _ai_layout(self.clean, "A clean accurate reading."),
            {"provider": "openai"},
        )
        # self.unread receives no reading at all.
        self.store.save_layout_extraction(
            layout_from_plain_text(
                page_id=self.rough["id"],
                source_sha256=self.rough["sha256"],
                text="Rough local draft only.",
            ),
            {"provider": "local_tesseract"},
        )
        self.store.save_layout_extraction(
            _ai_layout(self.unclear, "The word ⟦unclear⟧ was unreadable."),
            {"provider": "openai"},
        )
        disputed_document = _ai_layout(self.disputed, "A contested passage.")
        disputed_document = disputed_document.model_copy(
            update={
                "blocks": [
                    block.model_copy(
                        update={"verification_status": "disputed"}
                    )
                    for block in disputed_document.blocks
                ]
            }
        )
        self.store.save_layout_extraction(
            disputed_document,
            {"provider": "openai"},
        )
        self.store.save_layout_extraction(
            _ai_layout(self.check_failed, "The check never ran."),
            {
                "provider": "openai",
                "verification": {"error": "APITimeoutError", "crop_count": 0},
            },
        )
        # An AI reading with unclear text whose saved human correction
        # resolved it: the page was done well and must not be selected.
        self.store.save_layout_extraction(
            _ai_layout(self.corrected, "Partly ⟦unclear⟧ at first."),
            {"provider": "openai"},
        )
        extraction = self.store.load_layout_extraction(self.corrected["id"])
        self.store.save_layout_correction(
            extraction.model_copy(
                update={
                    "provider": "human_review",
                    "source_extraction_id": extraction.extraction_id,
                    "blocks": [
                        block.model_copy(
                            update={"text": "Partly readable at first."}
                        )
                        for block in extraction.blocks
                    ],
                }
            ),
            {"editor": "test"},
        )
        # A rough draft the reviewer certified against the photograph:
        # source-checked pages never spend credit, whatever their provider.
        self.store.save_layout_extraction(
            layout_from_plain_text(
                page_id=self.certified["id"],
                source_sha256=self.certified["sha256"],
                text="Checked by hand against the photo.",
            ),
            {"provider": "local_tesseract"},
        )
        self.store.mark_page_source_checked(self.certified["id"])

    def tearDown(self) -> None:
        self.temp_directory.cleanup()

    def test_selects_only_pages_not_done_well_in_page_order(self) -> None:
        selected = pages_needing_cross_check(self.store)
        self.assertEqual(
            [page["id"] for page in selected],
            [
                self.unread["id"],
                self.rough["id"],
                self.unclear["id"],
                self.disputed["id"],
                self.check_failed["id"],
            ],
        )

    def test_reasons_name_each_kind_of_problem(self) -> None:
        self.assertEqual(cross_check_reasons(self.store, self.clean["id"]), [])
        self.assertEqual(
            cross_check_reasons(self.store, self.unread["id"]),
            ["it has not been read yet"],
        )
        self.assertEqual(
            cross_check_reasons(self.store, self.rough["id"]),
            ["its only reading is an old offline draft"],
        )
        self.assertIn(
            "⟦unclear⟧",
            cross_check_reasons(self.store, self.unclear["id"])[0],
        )
        self.assertIn(
            "flagged by the close-up check",
            cross_check_reasons(self.store, self.disputed["id"])[0],
        )
        self.assertEqual(
            cross_check_reasons(self.store, self.check_failed["id"]),
            ["its independent close-up check failed"],
        )

    def test_human_correction_that_resolved_unclear_text_clears_the_page(
        self,
    ) -> None:
        self.assertEqual(
            cross_check_reasons(self.store, self.corrected["id"]), []
        )

    def test_source_checked_pages_are_never_selected(self) -> None:
        self.assertEqual(
            cross_check_reasons(self.store, self.certified["id"]), []
        )

    def test_reading_scope_cross_check_uses_the_same_selection(self) -> None:
        self.assertEqual(
            [
                page["id"]
                for page in pages_needing_reading(
                    self.store, scope="cross-check"
                )
            ],
            [page["id"] for page in pages_needing_cross_check(self.store)],
        )


if __name__ == "__main__":
    unittest.main()
