from __future__ import annotations

import builtins
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from mdcs.cloud import documents
from mdcs.intake import UnreadableUpload, count_pages, expand_upload


def a_pdf(pages: int, directory: Path) -> Path:
    from reportlab.pdfgen import canvas

    target = directory / "book.pdf"
    document = canvas.Canvas(str(target))
    for number in range(pages):
        document.drawString(72, 720, f"Page {number + 1}")
        document.showPage()
    document.save()
    return target


def without_pymupdf():
    """Make the fast reader look absent so the fallback is exercised.

    Both readers ship in different deployments — PyMuPDF is AGPL and
    optional, pypdfium2 is always there — so both branches have to be
    covered on any machine, not only on one that happens to lack a library.
    """
    real_import = builtins.__import__

    def guarded(name, *arguments, **keywords):
        if name in {"pymupdf", "fitz"}:
            raise ImportError(f"{name} is not installed")
        return real_import(name, *arguments, **keywords)

    return patch.object(builtins, "__import__", guarded)


class ReaderAgreementTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_both_readers_count_the_same_pages(self) -> None:
        pdf = a_pdf(7, self.root)
        with_fast = documents.count_pages_in_file(pdf)
        with without_pymupdf():
            with_fallback = documents.count_pages_in_file(pdf)
        self.assertEqual(with_fast, 7)
        self.assertEqual(with_fallback, 7)

    def test_both_readers_render_the_page_that_was_asked_for(self) -> None:
        from PIL import Image

        pdf = a_pdf(3, self.root)
        fast = documents.render_page(pdf, 2)
        with without_pymupdf():
            fallback = documents.render_page(pdf, 2)
        for rendered in (fast, fallback):
            self.assertTrue(rendered.startswith(b"\x89PNG"))
            width, height = Image.open(io.BytesIO(rendered)).size
            # A4 at 300 DPI, within the rounding each reader does its own way.
            self.assertAlmostEqual(width, 2480, delta=8)
            self.assertAlmostEqual(height, 3508, delta=8)

    def test_a_page_past_the_end_is_refused_by_both(self) -> None:
        pdf = a_pdf(2, self.root)
        with self.assertRaises(UnreadableUpload):
            documents.render_page(pdf, 5)
        with without_pymupdf():
            with self.assertRaises(UnreadableUpload):
                documents.render_page(pdf, 5)


class FormatTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_a_pdf_is_recognised_by_its_bytes_not_its_name(self) -> None:
        pdf = a_pdf(1, self.root)
        renamed = self.root / "0003-upload"
        renamed.write_bytes(pdf.read_bytes())
        self.assertTrue(documents.is_pdf_file(renamed))
        self.assertEqual(documents.count_pages_in_file(renamed), 1)

    def test_a_photograph_is_one_page(self) -> None:
        from PIL import Image

        photo = self.root / "0000-upload"
        Image.new("RGB", (40, 60), "white").save(photo, format="JPEG")
        self.assertFalse(documents.is_pdf_file(photo))
        self.assertEqual(documents.count_pages_in_file(photo), 1)
        self.assertTrue(documents.render_page(photo).startswith(b"\x89PNG"))

    def test_a_sheet_feed_scan_is_one_page_per_frame(self) -> None:
        from PIL import Image

        scan = self.root / "scan.tiff"
        Image.new("RGB", (30, 40), "white").save(
            scan,
            save_all=True,
            append_images=[Image.new("RGB", (30, 40), "black")],
        )
        self.assertEqual(documents.count_pages_in_file(scan), 2)
        self.assertNotEqual(
            documents.render_page(scan, 0), documents.render_page(scan, 1)
        )

    def test_an_empty_object_holds_no_pages(self) -> None:
        empty = self.root / "empty"
        empty.write_bytes(b"")
        self.assertEqual(documents.count_pages_in_file(empty), 0)

    def test_junk_counts_as_one_page_and_fails_when_it_is_read(self) -> None:
        """The same rule as mdcs.intake: an unreadable file is reported by
        the code that can say why, not silently dropped while counting."""
        junk = self.root / "0001-upload"
        junk.write_bytes(b"this is not a document at all")
        self.assertEqual(documents.count_pages_in_file(junk), 1)
        with self.assertRaises(UnreadableUpload):
            documents.render_page(junk)

    def test_a_missing_file_is_a_named_failure(self) -> None:
        with self.assertRaises(UnreadableUpload):
            documents.render_page(self.root / "nothing-here")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()


def a_photograph(shade: int = 200, size=(1200, 1600)) -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", size, (shade, shade - 5, shade - 12)).save(
        buffer, format="JPEG"
    )
    return buffer.getvalue()


class ArchiveAgreementTests(unittest.TestCase):
    """The two pipelines must plan and read the same pages.

    ``mdcs.intake`` counts a book from bytes held in memory; this module
    counts the same book from a file in a bucket. If they disagree about
    what is inside an archive, a book is planned with one set of pages and
    read with another — which shows up as blank or duplicated sheets late,
    after the reading has been paid for.
    """

    def setUp(self) -> None:
        self.directory = Path(tempfile.mkdtemp())

    def tearDown(self) -> None:
        for path in self.directory.iterdir():
            path.unlink()
        self.directory.rmdir()

    def written(self, name: str, data: bytes) -> Path:
        target = self.directory / name
        target.write_bytes(data)
        return target

    def an_archive(self, members: dict[str, bytes]) -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as zipped:
            for name, data in members.items():
                zipped.writestr(name, data)
        return buffer.getvalue()

    def test_a_word_file_of_photographs_counts_the_same_in_both(self) -> None:
        data = self.an_archive(
            {
                "word/document.xml": b"<document/>",
                "word/media/image1.jpeg": a_photograph(210),
                "word/media/image2.jpeg": a_photograph(170),
            }
        )
        path = self.written("scan.docx", data)
        self.assertEqual(documents.count_pages_in_file(path), 2)
        self.assertEqual(count_pages("scan.docx", data), 2)

    def test_each_page_of_an_archive_renders_in_archive_order(self) -> None:
        from PIL import Image

        data = self.an_archive(
            {
                "a.jpg": a_photograph(210, size=(1200, 1600)),
                "b.jpg": a_photograph(170, size=(900, 1300)),
            }
        )
        path = self.written("book.zip", data)
        sizes = []
        for index in range(documents.count_pages_in_file(path)):
            with Image.open(io.BytesIO(documents.render_page(path, index))) as page:
                sizes.append(page.size)
        self.assertEqual(sizes, [(1200, 1600), (900, 1300)])

    def test_a_pdf_inside_an_archive_expands_in_both(self) -> None:
        pdf = a_pdf(3, self.directory).read_bytes()
        data = self.an_archive({"book/chapter.pdf": pdf, "book/cover.jpg": a_photograph()})
        path = self.written("book2.zip", data)
        self.assertEqual(documents.count_pages_in_file(path), 4)
        self.assertEqual(len(expand_upload("book2.zip", data)), 4)

    def test_a_page_past_the_end_of_an_archive_is_refused(self) -> None:
        data = self.an_archive({"a.jpg": a_photograph()})
        path = self.written("one.zip", data)
        with self.assertRaises(UnreadableUpload):
            documents.render_page(path, 3)

    def test_an_archive_of_no_pictures_holds_no_pages(self) -> None:
        path = self.written("notes.zip", self.an_archive({"notes.txt": b"words"}))
        self.assertEqual(documents.count_pages_in_file(path), 0)


class RawCameraFileTests(unittest.TestCase):
    """A raw file's embedded photograph is the page, in this pipeline too."""

    def setUp(self) -> None:
        self.directory = Path(tempfile.mkdtemp())

    def tearDown(self) -> None:
        for path in self.directory.iterdir():
            path.unlink()
        self.directory.rmdir()

    def test_the_photograph_inside_a_raw_file_renders(self) -> None:
        from PIL import Image

        target = self.directory / "IMG_0031.CR2"
        target.write_bytes(b"RAWX" + bytes(64) + a_photograph() + bytes(128))
        self.assertEqual(documents.count_pages_in_file(target), 1)
        with Image.open(io.BytesIO(documents.render_page(target, 0))) as page:
            self.assertEqual(page.size, (1200, 1600))
