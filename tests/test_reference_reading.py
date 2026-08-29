from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mdcs.layout import layout_from_plain_text
from mdcs.reference_reading import (
    pdf_page_count,
    rasterize_pdf,
    read_scanned_document,
    read_scanned_documents,
    scanned_document_page_count,
)
from mdcs.vlm import VLMError


def _scanned_pdf(page_count: int = 2) -> bytes:
    """A PDF whose pages contain only drawings, no text layer."""
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(200, 200))
    for _ in range(page_count):
        pdf.rect(20, 20, 160, 160)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def _fake_vlm_result(text: str):
    document = layout_from_plain_text(
        page_id="reference-test",
        source_sha256="0" * 64,
        text=text,
    )
    result = mock.Mock()
    result.document = document
    result.provider = "openai"
    return result


class ReferenceReadingTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.work_dir = Path(self._tmp.name) / "reference_source"
        self.addCleanup(self._tmp.cleanup)

    def test_pdf_page_count(self) -> None:
        self.assertEqual(pdf_page_count(_scanned_pdf(3)), 3)
        self.assertEqual(
            scanned_document_page_count("book.pdf", _scanned_pdf(3)), 3
        )
        self.assertEqual(
            scanned_document_page_count("photo.jpg", b"\xff\xd8\xff rest"), 1
        )

    def test_rasterize_pdf_writes_one_png_per_page(self) -> None:
        paths = rasterize_pdf(_scanned_pdf(2), self.work_dir)
        self.assertEqual(
            [path.name for path in paths],
            ["page_001.png", "page_002.png"],
        )
        for path in paths:
            self.assertTrue(path.exists())

    def test_read_scanned_document_uses_ai_reader(self) -> None:
        with mock.patch(
            "mdcs.reference_reading.process_manuscript_vlm",
            side_effect=[
                _fake_vlm_result("First page words"),
                _fake_vlm_result("Second page words"),
            ],
        ) as vlm:
            result = read_scanned_document(
                "book.pdf", _scanned_pdf(2), work_dir=self.work_dir
            )
        self.assertEqual(vlm.call_count, 2)
        self.assertEqual(result.text, "First page words\n\nSecond page words")
        self.assertEqual(
            [page.provider for page in result.pages], ["openai", "openai"]
        )
        self.assertEqual(result.fallback_pages, [])
        provenance = result.provenance("book.pdf")
        self.assertEqual(provenance["source_name"], "book.pdf")
        self.assertEqual(provenance["page_count"], 2)

    def test_failed_ai_page_is_reported_never_replaced_with_a_draft(
        self,
    ) -> None:
        with mock.patch(
            "mdcs.reference_reading.process_manuscript_vlm",
            side_effect=[
                _fake_vlm_result("Good page"),
                VLMError("service unavailable"),
                VLMError("service unavailable"),
                VLMError("service unavailable"),
            ],
        ) as vlm, mock.patch("mdcs.reference_reading.time.sleep"):
            result = read_scanned_document(
                "book.pdf", _scanned_pdf(2), work_dir=self.work_dir
            )
        self.assertEqual(vlm.call_count, 4)
        # The good page still contributes; the failed one is absent from
        # the text rather than represented by a guess.
        self.assertEqual(result.text, "Good page")
        self.assertEqual(result.fallback_pages, [])
        self.assertEqual([number for number, _ in result.failures], [2])
        self.assertIn("service unavailable", result.failures[0][1])

    def test_transient_ai_failure_recovers_on_retry(self) -> None:
        with mock.patch(
            "mdcs.reference_reading.process_manuscript_vlm",
            side_effect=[
                VLMError("rate limited"),
                _fake_vlm_result("Recovered page"),
            ],
        ) as vlm, mock.patch("mdcs.reference_reading.time.sleep"):
            result = read_scanned_document(
                "book.pdf", _scanned_pdf(1), work_dir=self.work_dir
            )
        self.assertEqual(vlm.call_count, 2)
        self.assertEqual(result.text, "Recovered page")
        self.assertEqual(result.fallback_pages, [])

    def test_one_unreadable_page_does_not_lose_the_rest(self) -> None:
        with mock.patch(
            "mdcs.reference_reading.process_manuscript_vlm",
            side_effect=[
                VLMError("no api key"),
                VLMError("no api key"),
                VLMError("no api key"),
                _fake_vlm_result("Second page"),
            ],
        ), mock.patch("mdcs.reference_reading.time.sleep"):
            result = read_scanned_document(
                "book.pdf", _scanned_pdf(2), work_dir=self.work_dir
            )
        self.assertEqual(result.text, "Second page")
        self.assertEqual(len(result.failures), 1)
        self.assertEqual(result.failures[0][0], 1)

    def test_the_named_language_reaches_the_vision_request(self) -> None:
        with mock.patch(
            "mdcs.reference_reading.process_manuscript_vlm",
            return_value=_fake_vlm_result("A page"),
        ) as vlm:
            read_scanned_document(
                "book.pdf",
                _scanned_pdf(1),
                work_dir=self.work_dir,
                language="ewe",
            )
        self.assertEqual(vlm.call_args.kwargs["language_hint"], "ewe")

    def test_multiple_documents_read_as_one_continuous_text(self) -> None:
        with mock.patch(
            "mdcs.reference_reading.process_manuscript_vlm",
            side_effect=[
                _fake_vlm_result("First book page"),
                _fake_vlm_result("Second book page"),
                _fake_vlm_result("Third book page"),
            ],
        ) as vlm:
            result = read_scanned_documents(
                [
                    ("first.pdf", _scanned_pdf(2)),
                    ("second.pdf", _scanned_pdf(1)),
                ],
                work_dir=self.work_dir,
            )
        self.assertEqual(vlm.call_count, 3)
        self.assertEqual(
            result.text,
            "First book page\n\nSecond book page\n\nThird book page",
        )
        self.assertEqual(
            [page.page_number for page in result.pages], [1, 2, 3]
        )
        self.assertEqual(
            [page.source_name for page in result.pages],
            ["first.pdf", "first.pdf", "second.pdf"],
        )
        self.assertEqual(
            result.text_for_source("first.pdf"),
            "First book page\n\nSecond book page",
        )
        self.assertEqual(
            result.text_for_source("second.pdf"), "Third book page"
        )
        provenance = result.provenance("first.pdf + second.pdf")
        self.assertEqual(provenance["page_count"], 3)
        self.assertEqual(
            provenance["pages"][2]["source_name"], "second.pdf"
        )

    def test_single_photo_is_read_as_one_page(self) -> None:
        from PIL import Image

        buffer = io.BytesIO()
        Image.new("RGB", (60, 60), "white").save(buffer, format="PNG")
        with mock.patch(
            "mdcs.reference_reading.process_manuscript_vlm",
            return_value=_fake_vlm_result("Photo words"),
        ) as vlm:
            result = read_scanned_document(
                "photo.png", buffer.getvalue(), work_dir=self.work_dir
            )
        self.assertEqual(vlm.call_count, 1)
        self.assertEqual(result.text, "Photo words")


if __name__ == "__main__":
    unittest.main()
