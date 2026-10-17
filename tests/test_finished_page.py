"""The finished page of a manuscript batch beside its photograph (mdcs.finished_page)."""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from mdcs import finished_page
from mdcs.core import ProjectStore
from mdcs.layout import (
    BoundingBox,
    LayoutBlock,
    LayoutDocument,
    LineBox,
    PageGeometry,
)


def _png_bytes(seed: int) -> bytes:
    image = Image.new("RGB", (120, 160), (240, 236, 228))
    pixels = image.load()
    for y in range(20, 140, 12):
        for x in range(10, 110):
            pixels[x, y] = (30 + seed % 20, 28, 24)
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _document(page: dict, blocks: list[LayoutBlock], geometry=None) -> LayoutDocument:
    return LayoutDocument(
        page_id=page["id"],
        source_sha256=page["sha256"],
        extraction_id=f"extraction-{page['id']}",
        provider="openai",
        model="test-model",
        created_at="2026-10-17T00:00:00+00:00",
        blocks=blocks,
        geometry=geometry,
    )


class FinishedPageTests(unittest.TestCase):
    def setUp(self) -> None:
        self._dir = tempfile.TemporaryDirectory()
        self.store = ProjectStore(Path(self._dir.name))
        self.batch = self.store.active_batch_id()
        added = self.store.add_uploads([("IMG_001.png", _png_bytes(1)), ("IMG_002.png", _png_bytes(2))])
        self.assertEqual(added["errors"], [])
        self.read, self.unread = added["added"]
        self.store.save_layout_extraction(
            _document(
                self.read,
                [
                    LayoutBlock(
                        id="body-paragraph-0001", kind="body_paragraph", order=0,
                        text="The elders gathered beneath the silk cotton tree to hear the message.",
                        bounding_box=BoundingBox(x=0.1, y=0.2, width=0.8, height=0.1),
                    )
                ],
            ),
            {"provider": "openai"},
        )

    def tearDown(self) -> None:
        self._dir.cleanup()

    def test_the_read_page_is_in_the_finished_copy_as_an_image(self) -> None:
        copy = finished_page.build_finished_batch(self.store, self.batch)
        self.assertTrue(copy.has(self.read["id"]))
        png = copy.page_png(self.read["id"])
        self.assertIsNotNone(png)
        self.assertTrue(png.startswith(b"\x89PNG"))
        # An unread page is still in the book, as its placeholder sheet, so
        # the finished copy keeps the book's page count (EL-106).
        self.assertTrue(copy.has(self.unread["id"]))
        self.assertIsNone(copy.page_png("no-such-page"))
        self.assertTrue(finished_page.finished_docx(self.store, self.batch).startswith(b"PK"))

    def test_the_stamp_changes_when_the_reading_does(self) -> None:
        before = finished_page.batch_stamp(self.store, self.batch)
        self.store.save_layout_extraction(
            _document(
                self.read,
                [LayoutBlock(id="body-paragraph-0001", kind="body_paragraph", order=0, text="A different reading.")],
            ),
            {"provider": "openai"},
        )
        after = finished_page.batch_stamp(self.store, self.batch)
        self.assertNotEqual(before, after)
        self.assertEqual(after, finished_page.batch_stamp(self.store, self.batch), "and is stable otherwise")

    def test_a_reading_sets_lines_only_with_lines_and_matching_geometry(self) -> None:
        block = LayoutBlock(
            id="body-paragraph-0001", kind="body_paragraph", order=0,
            text="one two three", lines=["one two", "three"],
        )
        plain = _document(self.read, [block])
        self.assertFalse(finished_page.reading_sets_lines(plain))
        boxes = [
            LineBox(x=0.1, y=0.2 + i * 0.02, width=0.8, height=0.015, baseline=0.212 + i * 0.02, x_height=0.007)
            for i in range(2)
        ]
        measured = _document(
            self.read, [block],
            geometry=PageGeometry(width=100, height=140, lines={"body-paragraph-0001": boxes}),
        )
        self.assertTrue(finished_page.reading_sets_lines(measured))
        short = measured.model_copy(update={"geometry": PageGeometry(width=100, height=140, lines={"body-paragraph-0001": boxes[:1]})})
        self.assertFalse(finished_page.reading_sets_lines(short), "a count that disagrees sets nothing")

    def test_the_page_is_measured_against_its_photograph(self) -> None:
        copy = finished_page.build_finished_batch(self.store, self.batch)
        png = copy.page_png(self.read["id"])
        result = finished_page.page_fidelity(self.store, self.read, png)
        self.assertIsNotNone(result)
        self.assertIsInstance(result.score, int)


if __name__ == "__main__":
    unittest.main()
