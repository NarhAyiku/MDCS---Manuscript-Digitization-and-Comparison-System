"""Measuring the printed lines of pages read before the measuring existed."""

from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_line_geometry import LINES, drawn_page, paragraph  # noqa: E402

from mdcs.cloud import geometry_backfill  # noqa: E402
from mdcs.layout import LayoutDocument  # noqa: E402


def _document(block) -> LayoutDocument:
    return LayoutDocument(
        page_id="b-p00001", source_sha256="0" * 64, extraction_id="x", provider="openai",
        model="old", created_at="2026-10-06T00:00:00+00:00", blocks=[block],
    )


class BackfillTests(unittest.TestCase):
    def setUp(self) -> None:
        image, _, box = drawn_page()
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        self.png = buffer.getvalue()
        self.document = _document(paragraph(box))

    def test_an_old_reading_with_boxes_needs_measuring(self) -> None:
        self.assertTrue(geometry_backfill.needs_geometry(self.document))
        from mdcs.layout import PageGeometry

        from mdcs.line_geometry import GEOMETRY_METHOD

        older = self.document.model_copy(update={"geometry": PageGeometry(width=1500, height=2000)})
        current = self.document.model_copy(update={"geometry": PageGeometry(width=1800, height=2400, method=GEOMETRY_METHOD)})
        self.assertTrue(geometry_backfill.needs_geometry(older), "measured before the method was named")
        self.assertFalse(geometry_backfill.needs_geometry(current))
        self.assertFalse(geometry_backfill.needs_geometry(_document(paragraph(None))))
        self.assertFalse(geometry_backfill.needs_geometry(None))

    def test_the_measured_lines_are_written_back(self) -> None:
        rows = [{"page_number": 1, "image_key": "pages/1.png", "document": self.document.model_dump(mode="json")}]
        saved: list = []
        report = geometry_backfill.backfill_book_geometry(
            "b", rows=rows, fetch=lambda key: self.png, save=lambda book, number, doc: saved.append((book, number, doc))
        )
        self.assertEqual(report.measured, 1)
        self.assertEqual(saved[0][:2], ("b", 1))
        measured = LayoutDocument.model_validate(saved[0][2])
        self.assertIsNotNone(measured.geometry)
        self.assertEqual(len(measured.geometry.lines["body-paragraph-0001"]), len(LINES))
        self.assertFalse(geometry_backfill.needs_geometry(measured))

    def test_a_measured_page_and_a_missing_image_are_counted_not_failed(self) -> None:
        rows = [
            {"page_number": 1, "image_key": "", "document": self.document.model_dump(mode="json")},
            {"page_number": 2, "image_key": "pages/2.png", "document": None},
        ]
        report = geometry_backfill.backfill_book_geometry("b", rows=rows, fetch=lambda key: None, save=lambda *a: None)
        self.assertEqual((report.measured, report.unmeasurable, report.failed), (0, 1, []))
        self.assertIn("could not be measured", report.summary())

    def test_a_page_that_raises_is_reported_and_the_rest_go_on(self) -> None:
        rows = [{"page_number": n, "image_key": "k", "document": self.document.model_dump(mode="json")} for n in (1, 2)]
        calls = {"n": 0}

        def fetch(key):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("bucket away")
            return self.png

        report = geometry_backfill.backfill_book_geometry("b", rows=rows, fetch=fetch, save=lambda *a: None)
        self.assertEqual(report.measured, 1)
        self.assertEqual(len(report.failed), 1)
        self.assertIn("bucket away", report.failed[0])


if __name__ == "__main__":
    unittest.main()
