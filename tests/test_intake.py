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
import zipfile

from PIL import Image

from mdcs.core import ProjectStore
from mdcs.intake import (
    MAX_RENDERED_EDGE,
    MIN_CONTAINER_IMAGE_EDGE,
    UnreadableUpload,
    count_pages,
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


def photograph(shade: int = 200, size=(1200, 1600), fmt: str = "JPEG") -> bytes:
    """A picture the size a phone actually takes, so it reads as a page."""
    image = Image.new("RGB", size, (shade, shade - 5, shade - 12))
    image.putpixel((7, 9), (0, 0, 0))
    return encode(image, fmt)


def archive(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zipped:
        for name, data in members.items():
            zipped.writestr(name, data)
    return buffer.getvalue()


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

    def test_a_damaged_archive_says_so_by_name(self) -> None:
        message = self._message("pages.zip", b"PK\x03\x04" + b"\x00" * 200)
        self.assertIn("pages.zip", message)
        self.assertIn("archive", message.lower())

    def test_an_archive_with_no_pictures_in_it_says_so(self) -> None:
        message = self._message("notes.zip", archive({"notes.txt": b"words"}))
        self.assertIn("notes.zip", message)

    def test_a_drawing_in_text_form_is_named_for_what_it_is(self) -> None:
        message = self._message(
            "plate.svg",
            b'<svg xmlns="http://www.w3.org/2000/svg"><rect/></svg>',
        )
        self.assertIn("drawing", message.lower())

    def test_no_refusal_recites_a_list_of_formats(self) -> None:
        """The owner's rule: never advertise which extensions are allowed."""
        cases = [
            ("notes.txt", b"plain words here\n" * 30),
            ("pages.zip", b"PK\x03\x04" + b"\x00" * 200),
            ("notes.zip", archive({"notes.txt": b"words"})),
            ("plate.svg", b'<svg xmlns="http://www.w3.org/2000/svg"/>'),
            ("junk.bin", bytes(range(256)) * 4),
        ]
        for name, data in cases:
            with self.subTest(name=name):
                message = self._message(name, data)
                lowered = message.lower()
                for banned in ("jpg", "jpeg", "png", "tiff", "webp", "bmp"):
                    self.assertNotIn(banned, lowered)
                self.assertIn(name, message)


class FrameMeaningTests(unittest.TestCase):
    """A frame is a sheet of paper only where a frame means a sheet.

    A scanner writes one frame per sheet. Everything else that has frames
    means something else by them, and counting those as pages puts sheets
    in a book that were never in the book — and pays to read them.
    """

    def test_a_scanners_multi_page_tiff_is_still_one_page_per_sheet(self) -> None:
        data = multi_page("TIFF", 4)
        self.assertEqual(len(expand_upload("flatbed.tiff", data)), 4)
        self.assertEqual(count_pages("flatbed.tiff", data), 4)

    def test_a_dual_camera_phone_photograph_is_one_page(self) -> None:
        """An MPO is what a phone with two lenses writes: one picture."""
        data = multi_page("MPO", 2)
        self.assertEqual(len(expand_upload("IMG_4410.jpg", data)), 1)
        self.assertEqual(count_pages("IMG_4410.jpg", data), 1)

    def test_an_animation_is_one_page(self) -> None:
        for fmt, name in (("GIF", "scan.gif"), ("WEBP", "scan.webp")):
            with self.subTest(fmt=fmt):
                data = multi_page(fmt, 3)
                self.assertEqual(len(expand_upload(name, data)), 1)
                self.assertEqual(count_pages(name, data), 1)


class RawCameraFileTests(unittest.TestCase):
    """A camera's raw file carries the photograph inside it."""

    def raw_file(self) -> bytes:
        """A container nothing installed here can open, holding a JPEG.

        This is the shape of every raw file that matters — CR2, NEF, ARW,
        DNG — without shipping a camera's file into the repository: bytes
        no decoder claims, wrapped around a full-size preview JPEG.
        """
        return b"RAWX" + bytes(64) + photograph() + bytes(128)

    def test_the_photograph_inside_becomes_the_page(self) -> None:
        pages = expand_upload("IMG_0031.CR2", self.raw_file())
        self.assertEqual(len(pages), 1)
        with Image.open(io.BytesIO(pages[0].data)) as opened:
            self.assertEqual(opened.size, (1200, 1600))

    def test_its_identity_is_the_file_the_person_uploaded(self) -> None:
        data = self.raw_file()
        page = expand_upload("IMG_0031.CR2", data)[0]
        self.assertEqual(page.digest, hashlib.sha256(data).hexdigest())

    def test_a_file_with_no_photograph_in_it_is_still_refused(self) -> None:
        with self.assertRaises(UnreadableUpload):
            expand_upload("IMG_0031.CR2", b"RAWX" + bytes(4096))


class ArchiveTests(unittest.TestCase):
    """A Word file or a zip of photographs is a book, not a refusal."""

    def word_file(self) -> bytes:
        return archive(
            {
                "[Content_Types].xml": b"<Types/>",
                "word/document.xml": b"<document/>",
                "word/media/image1.jpeg": photograph(210),
                "word/media/image2.jpeg": photograph(180),
                "word/media/bullet.png": encode(
                    Image.new("RGB", (16, 16), (0, 0, 0)), "PNG"
                ),
            }
        )

    def test_the_photographs_inside_a_word_file_become_pages(self) -> None:
        data = self.word_file()
        pages = expand_upload("scan.docx", data)
        self.assertEqual(len(pages), 2)
        self.assertEqual(count_pages("scan.docx", data), 2)

    def test_what_word_put_there_itself_is_not_a_page(self) -> None:
        """A bullet or a logo is smaller than any photograph of a page."""
        pages = expand_upload("scan.docx", self.word_file())
        for page in pages:
            with Image.open(io.BytesIO(page.data)) as opened:
                self.assertGreaterEqual(max(opened.size), MIN_CONTAINER_IMAGE_EDGE)

    def test_a_pdf_inside_an_archive_expands_to_its_own_pages(self) -> None:
        data = archive(
            {
                "book/chapter.pdf": multi_page("PDF", 3),
                "book/cover.jpg": photograph(),
            }
        )
        pages = expand_upload("book.zip", data)
        self.assertEqual(len(pages), 4)
        self.assertEqual(count_pages("book.zip", data), 4)

    def test_pages_arrive_in_archive_order(self) -> None:
        pages = expand_upload("scan.docx", self.word_file())
        self.assertEqual(
            [page.name for page in pages],
            ["scan \u00b7 image1.jpeg", "scan \u00b7 image2.jpeg"],
        )

    def test_the_same_archive_uploaded_twice_repeats_its_identities(self) -> None:
        data = self.word_file()
        first = [page.digest for page in expand_upload("scan.docx", data)]
        second = [page.digest for page in expand_upload("scan.docx", data)]
        self.assertEqual(first, second)

    def test_two_identical_photographs_inside_stay_two_pages(self) -> None:
        same = photograph(190)
        data = archive({"a.jpg": same, "b.jpg": same})
        pages = expand_upload("blanks.zip", data)
        self.assertEqual(len(pages), 2)
        self.assertNotEqual(pages[0].digest, pages[1].digest)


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
