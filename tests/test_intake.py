"""Whatever a person uploads becomes pages.

The contract these tests hold in place is that a person never has to know
what MDCS accepts. They upload the file they have — an iPhone photograph, a
scanner's multi-page TIFF, a PDF of the whole book, a file with no extension
at all — and it becomes pages. The only failure a person should ever see is
for a file that genuinely holds no pages, and that message must say what to
do next rather than list permitted formats.
"""

from __future__ import annotations

import hashlib
import io
import tempfile
import unittest

from PIL import Image

from mdcs.core import ProjectStore
from mdcs.intake import (
    MAX_RENDERED_EDGE,
    UnreadableUpload,
    expand_upload,
    looks_like_pdf,
)


def sample_page(label: str = "page", size=(320, 440)) -> Image.Image:
    image = Image.new("RGB", size, (250, 248, 240))
    image.putpixel((5, 5), (10, 10, 10))
    return image


def encode(image: Image.Image, fmt: str, **kwargs) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=fmt, **kwargs)
    return buffer.getvalue()


def multi_page(fmt: str, count: int) -> bytes:
    pages = [sample_page(f"p{index}") for index in range(count)]
    return encode(pages[0], fmt, save_all=True, append_images=pages[1:])


class SinglePhotographTests(unittest.TestCase):
    """The ordinary case: one photograph, one page, untouched."""

    def test_a_photograph_passes_through_byte_for_byte(self) -> None:
        data = encode(sample_page(), "JPEG")
        pages = expand_upload("IMG_4021.JPG", data)
        self.assertEqual(len(pages), 1)
        self.assertEqual(pages[0].name, "IMG_4021.JPG")
        # Identical bytes, and the hash of the uploaded file, keep the
        # duplicate check working on the file the person actually uploaded.
        self.assertIs(pages[0].data, data)
        self.assertEqual(
            pages[0].digest, hashlib.sha256(data).hexdigest()
        )

    def test_formats_a_phone_or_scanner_produces_all_open(self) -> None:
        for fmt, name in (
            ("PNG", "screenshot.png"),
            ("WEBP", "android.webp"),
            ("BMP", "scan.bmp"),
            ("GIF", "old.gif"),
            ("TIFF", "flatbed.tif"),
        ):
            with self.subTest(fmt=fmt):
                pages = expand_upload(name, encode(sample_page(), fmt))
                self.assertEqual(len(pages), 1)

    def test_an_iphone_heic_photograph_opens(self) -> None:
        try:
            import pillow_heif

            pillow_heif.register_heif_opener()
        except ImportError:  # pragma: no cover - dependency is pinned
            self.skipTest("pillow-heif is not installed")
        data = encode(sample_page(), "HEIF")
        pages = expand_upload("IMG_4021.HEIC", data)
        self.assertEqual(len(pages), 1)


class NameIsNotTheFileTests(unittest.TestCase):
    """What a file is comes from its bytes, never from what it is called."""

    def test_a_file_with_no_extension_still_opens(self) -> None:
        pages = expand_upload("IMG_0031", encode(sample_page(), "JPEG"))
        self.assertEqual(len(pages), 1)

    def test_a_pdf_named_jpg_is_still_read_as_a_pdf(self) -> None:
        pages = expand_upload("actually_a_pdf.jpg", multi_page("PDF", 3))
        self.assertEqual(len(pages), 3)

    def test_a_jpeg_named_pdf_is_still_read_as_a_photograph(self) -> None:
        pages = expand_upload("mislabelled.pdf", encode(sample_page(), "JPEG"))
        self.assertEqual(len(pages), 1)

    def test_looks_like_pdf_reads_the_bytes(self) -> None:
        self.assertTrue(looks_like_pdf(b"%PDF-1.7\n..."))
        self.assertTrue(looks_like_pdf(b"   \n%PDF-1.4"))
        self.assertFalse(looks_like_pdf(b"\xff\xd8\xff"))


class MultiPageUploadTests(unittest.TestCase):
    """One file can hold a whole book."""

    def test_a_pdf_becomes_one_page_per_page_in_order(self) -> None:
        pages = expand_upload("book.pdf", multi_page("PDF", 5))
        self.assertEqual(len(pages), 5)
        names = [page.name for page in pages]
        self.assertEqual(names, sorted(names))
        self.assertIn("page 001", names[0])
        self.assertIn("page 005", names[4])
        for page in pages:
            with Image.open(io.BytesIO(page.data)) as image:
                self.assertEqual(image.format, "PNG")

    def test_a_multi_page_scan_becomes_one_page_per_sheet(self) -> None:
        pages = expand_upload("flatbed.tiff", multi_page("TIFF", 4))
        self.assertEqual(len(pages), 4)
        self.assertIn("page 001", pages[0].name)

    def test_identical_pages_inside_one_file_stay_separate_pages(
        self,
    ) -> None:
        """Two blank leaves render to the same pixels — both are sheets.

        Deduplicating on pixels alone would silently drop the second one,
        and the e-book is meant to reproduce the book as photographed.
        """
        pages = expand_upload("book.pdf", multi_page("PDF", 4))
        rendered = {page.data for page in pages}
        self.assertEqual(len(rendered), 1, "fixture pages should be identical")
        self.assertEqual(len({page.digest for page in pages}), 4)

    def test_the_same_file_uploaded_twice_repeats_its_identities(
        self,
    ) -> None:
        data = multi_page("PDF", 3)
        first = [page.digest for page in expand_upload("book.pdf", data)]
        second = [page.digest for page in expand_upload("book.pdf", data)]
        self.assertEqual(first, second)

    def test_an_extracted_page_is_named_after_the_file_it_came_from(
        self,
    ) -> None:
        pages = expand_upload("Twi hymnal.pdf", multi_page("PDF", 2))
        self.assertTrue(all("Twi hymnal" in page.name for page in pages))

    def test_a_giant_page_is_rendered_within_a_bounded_size(self) -> None:
        """A poster-sized or malformed page must not exhaust memory."""
        buffer = io.BytesIO()
        # A low stated resolution makes Pillow write an enormous page box.
        sample_page(size=(400, 560)).save(buffer, format="PDF", resolution=4)
        pages = expand_upload("poster.pdf", buffer.getvalue())
        with Image.open(io.BytesIO(pages[0].data)) as image:
            self.assertLessEqual(max(image.size), MAX_RENDERED_EDGE)


class UnreadableFileTests(unittest.TestCase):
    """A refusal explains the file, and never lists permitted formats."""

    def _message(self, name: str, data: bytes) -> str:
        with self.assertRaises(UnreadableUpload) as raised:
            expand_upload(name, data)
        return str(raised.exception)

    def test_an_empty_file_is_refused(self) -> None:
        self.assertIn("empty", self._message("nothing.jpg", b"").lower())

    def test_a_text_file_is_named_as_text(self) -> None:
        message = self._message("notes.txt", b"my notes about the book\n" * 30)
        self.assertIn("text", message.lower())

    def test_a_zip_or_office_file_says_to_unzip_it(self) -> None:
        message = self._message("pages.zip", b"PK\x03\x04" + b"\x00" * 200)
        self.assertIn("unzip", message.lower())

    def test_no_refusal_recites_a_list_of_formats(self) -> None:
        """The owner's rule: never advertise which extensions are allowed."""
        cases = [
            ("notes.txt", b"plain words here\n" * 30),
            ("pages.zip", b"PK\x03\x04" + b"\x00" * 200),
            ("junk.bin", bytes(range(256)) * 4),
        ]
        for name, data in cases:
            with self.subTest(name=name):
                message = self._message(name, data)
                lowered = message.lower()
                for banned in ("jpg", "jpeg", "png", "tiff", "webp", "bmp"):
                    self.assertNotIn(banned, lowered)
                self.assertIn(name, message)


class StoreIntegrationTests(unittest.TestCase):
    """The store turns one upload into as many pages as it holds."""

    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.store = ProjectStore(self.directory.name)

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_a_pdf_upload_becomes_ordered_pages_in_the_batch(self) -> None:
        result = self.store.add_uploads([("book.pdf", multi_page("PDF", 3))])
        self.assertEqual(len(result["added"]), 3)
        self.assertEqual(result["errors"], [])
        self.assertEqual(
            [page["order"] for page in result["added"]], [1, 2, 3]
        )
        for page in result["added"]:
            self.assertTrue(self.store.raw_path(page["id"]).exists())

    def test_re_uploading_the_same_pdf_adds_nothing(self) -> None:
        data = multi_page("PDF", 3)
        self.store.add_uploads([("book.pdf", data)])
        again = self.store.add_uploads([("book.pdf", data)])
        self.assertEqual(again["added"], [])
        self.assertEqual(len(again["skipped"]), 3)

    def test_one_unusable_file_does_not_stop_the_others(self) -> None:
        result = self.store.add_uploads(
            [
                ("good.jpg", encode(sample_page(), "JPEG")),
                ("notes.txt", b"words and words\n" * 30),
                ("book.pdf", multi_page("PDF", 2)),
            ]
        )
        self.assertEqual(len(result["added"]), 3)
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(result["errors"][0]["name"], "notes.txt")

    def test_mixed_formats_import_together_in_upload_order(self) -> None:
        result = self.store.add_uploads(
            [
                ("a.png", encode(sample_page(), "PNG")),
                ("b.webp", encode(sample_page((321, 441)), "WEBP")),
                ("c", encode(sample_page((322, 442)), "JPEG")),
            ]
        )
        self.assertEqual(len(result["added"]), 3)
        self.assertEqual(result["errors"], [])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
