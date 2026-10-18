"""The photographs with the reading hidden under them (mdcs.text_under_image)."""

from __future__ import annotations

import io
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_page_facsimile import LINE_TEXTS, measured_page  # noqa: E402

from mdcs import text_under_image  # noqa: E402
from mdcs.complete_book import (  # noqa: E402
    BODY,
    NUMBER_PRINTED,
    PARAGRAPH,
    SECTION,
    BookPageEntry,
    PageItem,
    build_book_draft,
)
from mdcs.core import ProjectStore  # noqa: E402
from mdcs.deposit import DepositMetadata  # noqa: E402
from mdcs.layout import LayoutBlock, LayoutDocument  # noqa: E402

FLOWED = (
    "Flowed words here follow the printed ones and wrap at the measure "
    "of the block, as the finished page sets them."
)


def _words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9]+", text)


def _in_order(haystack: str, needles: list[str]) -> bool:
    """Every needle found after the one before it."""
    position = 0
    for needle in needles:
        found = haystack.find(needle, position)
        if found < 0:
            return False
        position = found + len(needle)
    return True


def _flat_jpeg(path: Path, size=(900, 1200), colour=(235, 230, 220), exif_orientation=None) -> None:
    image = Image.new("RGB", size, colour)
    kwargs = {}
    if exif_orientation is not None:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation
        kwargs["exif"] = exif.tobytes()
    image.save(path, "JPEG", **kwargs)


def _draft_with_three_pages():
    """The measured page with a heading and a flowed paragraph added, then
    a page with no reading, then a page that will have no photograph."""
    draft = measured_page()
    (entry,) = draft.entries
    entry.items.insert(
        0,
        PageItem(SECTION, "A Heading Above", role="section", box=(0.12, 0.12, 0.5, 0.03), alignment="left"),
    )
    entry.items.append(
        PageItem(
            PARAGRAPH, FLOWED, style="first-line-indent:yes", alignment="justify",
            box=(0.12, 0.45, 0.76, 0.05),
        )
    )
    entry.footnotes.append("A footnote under the page.")
    draft.entries.append(
        BookPageEntry(
            page_id="p2", name="sheet-2.jpg", position=2, printed_number=None,
            display_number="", number_source=NUMBER_PRINTED, section=BODY, has_reading=False,
        )
    )
    draft.entries.append(
        BookPageEntry(
            page_id="p3", name="sheet-3.jpg", position=3, printed_number=13,
            display_number="13", number_source=NUMBER_PRINTED, section=BODY,
            items=[PageItem(PARAGRAPH, "Never photographed.")], has_reading=True,
        )
    )
    return draft


def _pdf_pages(pdf: bytes):
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(pdf)
    try:
        return [page.get_size() for page in document]
    finally:
        document.close()


class TextUnderImageTests(unittest.TestCase):
    def setUp(self) -> None:
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name)
        _flat_jpeg(self.root / "p1.jpg")
        _flat_jpeg(self.root / "p2.jpg", size=(800, 1000))
        self.paths = {"p1": self.root / "p1.jpg", "p2": self.root / "p2.jpg"}

    def tearDown(self) -> None:
        self._dir.cleanup()

    def _resolver(self, page_id: str):
        return self.paths.get(page_id)

    def test_every_photographed_page_is_a_page_and_its_text_is_extractable(self) -> None:
        draft = _draft_with_three_pages()
        page_map: dict[str, int] = {}
        pdf = text_under_image.text_under_image_pdf_bytes(draft, self._resolver, page_map)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertEqual(page_map, {"p1": 0, "p2": 1}, "a page with no photograph is left out")
        sizes = _pdf_pages(pdf)
        self.assertEqual(len(sizes), 2)
        self.assertAlmostEqual(sizes[0][1] / sizes[0][0], 1200 / 900, places=3)
        self.assertAlmostEqual(sizes[1][1] / sizes[1][0], 1000 / 800, places=3)

        first, second = text_under_image.extracted_page_texts(pdf)
        # The heading, the printed lines, the flowed paragraph, the footnote
        # and the folio, word by word in reading order.
        expected = ["A Heading Above"]
        expected += [line.rstrip("-") for line in LINE_TEXTS]
        expected += _words(FLOWED) + ["A footnote under the page", "11"]
        self.assertTrue(_in_order(first, expected), first)
        self.assertEqual(second.strip(), "", "an unread page carries the photograph only")

    def test_the_text_is_invisible(self) -> None:
        """Rendered, the page is the flat photograph and nothing else."""
        from mdcs import fidelity

        pdf = text_under_image.text_under_image_pdf_bytes(_draft_with_three_pages(), self._resolver)
        rendered = fidelity.render_pdf_page(pdf, 0, scale=2.0)
        colours = rendered.getcolors(maxcolors=16)
        self.assertIsNotNone(colours, "more than a handful of colours: something was drawn")
        self.assertEqual(len(colours), 1, colours)

    def test_photographs_are_turned_upright_and_scaled_down(self) -> None:
        wide = self.root / "wide.jpg"
        _flat_jpeg(wide, size=(2600, 1300), exif_orientation=6)
        draft = measured_page()
        pdf = text_under_image.text_under_image_pdf_bytes(draft, lambda page_id: wide)
        (size,) = _pdf_pages(pdf)
        self.assertGreater(size[1], size[0], "the camera's rotation is applied: a portrait page")
        self.assertAlmostEqual(size[1] / size[0], 2.0, places=3)
        self.assertIn(b"/DCTDecode", pdf, "embedded as JPEG")
        self.assertIn(b"/Height 2400", pdf, "long edge brought down to MAX_EDGE")
        self.assertNotIn(b"/Height 2600", pdf)

    def test_metadata_sets_the_pdf_information(self) -> None:
        import pypdfium2 as pdfium

        metadata = DepositMetadata(
            title="Akan History", creators=["Ama Mensah", "Kofi Boateng"], description="About Ɔman."
        )
        pdf = text_under_image.text_under_image_pdf_bytes(
            measured_page(), self._resolver, metadata=metadata
        )
        document = pdfium.PdfDocument(pdf)
        try:
            self.assertEqual(document.get_metadata_value("Title"), "Akan History")
            self.assertEqual(document.get_metadata_value("Author"), "Ama Mensah; Kofi Boateng")
            self.assertEqual(document.get_metadata_value("Subject"), "About Ɔman.")
        finally:
            document.close()
        plain = text_under_image.text_under_image_pdf_bytes(measured_page(), self._resolver)
        document = pdfium.PdfDocument(plain)
        try:
            self.assertEqual(document.get_metadata_value("Title"), "Measured")
        finally:
            document.close()

    def test_a_batch_without_a_photograph_still_yields_a_file(self) -> None:
        pdf = text_under_image.text_under_image_pdf_bytes(measured_page(), lambda page_id: None)
        self.assertEqual(len(_pdf_pages(pdf)), 1)


class StoreTests(unittest.TestCase):
    """Built from a project store, the stored photographs are the pages."""

    def setUp(self) -> None:
        self._dir = tempfile.TemporaryDirectory()
        self.store = ProjectStore(Path(self._dir.name))
        self.batch = self.store.active_batch_id()
        def png(shade: int) -> bytes:
            buffer = io.BytesIO()
            Image.new("RGB", (300, 400), (240, 236, shade)).save(buffer, format="PNG")
            return buffer.getvalue()

        added = self.store.add_uploads([("IMG_001.png", png(228)), ("IMG_002.png", png(200))])
        self.assertEqual(added["errors"], [])
        self.read, self.unread = added["added"]
        self.store.save_layout_extraction(
            LayoutDocument(
                page_id=self.read["id"],
                source_sha256=self.read["sha256"],
                extraction_id="x",
                provider="openai",
                model="test-model",
                created_at="2026-10-18T00:00:00+00:00",
                blocks=[
                    LayoutBlock(id="body-paragraph-0001", kind="body_paragraph", order=0, text="Ɔman no ho asɛm, searchable."),
                ],
            ),
            {"provider": "openai"},
        )

    def tearDown(self) -> None:
        self._dir.cleanup()

    def test_the_store_resolves_the_photographs(self) -> None:
        draft = build_book_draft(self.store, self.batch)
        page_map: dict[str, int] = {}
        pdf = text_under_image.text_under_image_pdf_bytes(draft, self.store, page_map)
        self.assertEqual(page_map, {self.read["id"]: 0, self.unread["id"]: 1})
        texts = text_under_image.extracted_page_texts(pdf)
        self.assertIn("Ɔman no ho asɛm, searchable.", texts[0])
        self.assertEqual(texts[1].strip(), "")

    def test_the_export_page_offers_the_searchable_pdf_and_the_package(self) -> None:
        from streamlit.testing.v1 import AppTest

        app_script = str(Path(__file__).resolve().parent.parent / "app.py")
        with patch.dict(
            os.environ,
            {"MDCS_PROJECT_DIR": self._dir.name, "MDCS_LOAD_DOTENV": "0"},
        ):
            app = AppTest.from_file(app_script, default_timeout=60).run()
            app.sidebar.radio[0].set_value("Export")
            app.run()
            self.assertEqual(list(app.exception), [])
            labels = {button.label for button in app.get("download_button")}
            self.assertIn("Download finished pages (PDF)", labels)
            self.assertIn("Download searchable photographs (PDF)", labels)
            self.assertIn("Download repository package (zip)", labels)
            self.assertIn(
                "Describe this batch for a repository",
                {expander.label for expander in app.expander},
            )


if __name__ == "__main__":
    unittest.main()
