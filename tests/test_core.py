from __future__ import annotations

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

from mdcs.core import (
    EBOOK_BATCH_KIND,
    MAX_IMAGE_BYTES,
    MAX_UPLOAD_MEGABYTES,
    OCRResult,
    PRODUCT_EBOOK,
    PRODUCT_MANUSCRIPT,
    ProjectDataError,
    ProjectStore,
    assess_capture_quality,
    compare_texts,
    decode_reference_upload,
    preprocess_image,
    safe_display_name,
)


def png_bytes(color: tuple[int, int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), color).save(buffer, format="PNG")
    return buffer.getvalue()


def heic_bytes(color: tuple[int, int, int], size: tuple[int, int]) -> bytes:
    import pillow_heif

    pillow_heif.register_heif_opener()
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="HEIF")
    return buffer.getvalue()


class ProjectStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory()
        self.store = ProjectStore(Path(self.temp_directory.name) / "project")

    def tearDown(self) -> None:
        self.temp_directory.cleanup()

    def _add_three_pages(self) -> list[dict]:
        result = self.store.add_uploads(
            [
                ("page_1.png", png_bytes((255, 0, 0))),
                ("page_2.png", png_bytes((0, 255, 0))),
                ("page_10.png", png_bytes((0, 0, 255))),
            ]
        )
        self.assertEqual(result["errors"], [])
        return result["added"]

    def test_product_guards_reject_cross_product_open_and_delete(self) -> None:
        manuscript_id = self.store.active_batch_id()
        ebook = self.store.create_batch(
            "Book", kind=EBOOK_BATCH_KIND, description="Printed book"
        )

        self.assertEqual(
            [batch["id"] for batch in self.store.batches_for_product(
                PRODUCT_MANUSCRIPT
            )],
            [manuscript_id],
        )
        self.assertEqual(
            [batch["id"] for batch in self.store.batches_for_product(
                PRODUCT_EBOOK
            )],
            [ebook["id"]],
        )
        with self.assertRaises(ProjectDataError):
            self.store.select_batch_for_product(
                PRODUCT_MANUSCRIPT, ebook["id"]
            )
        with self.assertRaises(ProjectDataError):
            self.store.delete_batch(
                ebook["id"], product=PRODUCT_MANUSCRIPT
            )
        self.assertEqual(len(self.store.batches()), 2)

    def test_each_product_remembers_its_own_open_batch(self) -> None:
        first_manuscript = self.store.active_batch_id()
        second_manuscript = self.store.create_batch("Second manuscript")
        ebook = self.store.create_batch("Book", kind=EBOOK_BATCH_KIND)

        self.store.select_batch_for_product(
            PRODUCT_MANUSCRIPT, first_manuscript
        )
        self.assertEqual(
            self.store.active_batch_id_for_product(PRODUCT_EBOOK),
            ebook["id"],
        )
        self.store.select_batch_for_product(PRODUCT_EBOOK, ebook["id"])
        self.assertEqual(
            self.store.active_batch_id_for_product(PRODUCT_MANUSCRIPT),
            first_manuscript,
        )
        self.assertNotEqual(second_manuscript["id"], first_manuscript)

    def test_cleaned_preview_has_a_separate_derived_image_path(self) -> None:
        self.assertTrue(self.store.cleaned_images_dir.is_dir())
        self.assertEqual(
            self.store.cleaned_image_path("page-0001-example"),
            self.store.root / "images" / "cleaned" / "page-0001-example.jpg",
        )

    def test_uploads_keep_explicit_order_and_skip_duplicate_content(self) -> None:
        pages = self._add_three_pages()
        self.assertEqual([page["original_name"] for page in pages], [
            "page_1.png",
            "page_2.png",
            "page_10.png",
        ])
        duplicate = self.store.add_uploads(
            [("renamed.png", png_bytes((0, 255, 0)))]
        )
        self.assertEqual(duplicate["added"], [])
        self.assertEqual(duplicate["skipped"], ["renamed.png"])

    def test_iphone_heic_upload_is_stored_as_jpeg(self) -> None:
        photo = heic_bytes((180, 160, 120), (40, 30))
        result = self.store.add_uploads([("IMG_2497.HEIC", photo)])
        self.assertEqual(result["errors"], [])
        page = result["added"][0]
        self.assertTrue(page["image_file"].endswith(".jpg"))
        stored = self.store.raw_dir / page["image_file"]
        with Image.open(stored) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertEqual(image.size, (page["width"], page["height"]))
        # Re-uploading the same HEIC file must still count as a duplicate
        # even though the stored bytes are the converted JPEG.
        duplicate = self.store.add_uploads([("IMG_2497 copy.HEIC", photo)])
        self.assertEqual(duplicate["added"], [])
        self.assertEqual(duplicate["skipped"], ["IMG_2497 copy.HEIC"])

    def test_dual_lens_phone_photograph_is_one_page_stored_as_jpeg(self) -> None:
        """An iPhone's JPEG carries the other lens as a second frame (MPO).

        It is one photograph of one page, and the manuscript product used
        to refuse it as a multi-page file (EL-161).
        """
        first = Image.new("RGB", (60, 80), (200, 195, 188))
        second = Image.new("RGB", (30, 40), (90, 90, 90))
        buffer = io.BytesIO()
        first.save(buffer, format="MPO", save_all=True, append_images=[second])
        photo = buffer.getvalue()
        with Image.open(io.BytesIO(photo)) as opened:
            self.assertEqual(opened.format, "MPO")
            self.assertEqual(opened.n_frames, 2)

        result = self.store.add_uploads([("IMG_3008.jpeg", photo)])

        self.assertEqual(result["errors"], [])
        self.assertEqual(len(result["added"]), 1)
        page = result["added"][0]
        self.assertTrue(page["image_file"].endswith(".jpg"))
        with Image.open(self.store.raw_dir / page["image_file"]) as stored:
            self.assertEqual(stored.format, "JPEG")
            self.assertEqual(stored.size, (60, 80))
            self.assertEqual((page["width"], page["height"]), (60, 80))

    def test_unread_upload_is_distinct_from_a_rough_local_reading(self) -> None:
        page = self.store.add_uploads(
            [("waiting.png", png_bytes((20, 30, 40)))]
        )["added"][0]

        unread_status = self.store.layout_status(page["id"])

        self.assertFalse(unread_status["has_reading"])
        self.assertIsNone(unread_status["provider"])
        self.assertIsNone(unread_status["model"])
        self.assertEqual(self.store.baseline_layout(page["id"]).warnings, [])

        self.store.save_ocr(
            page["id"],
            OCRResult("rough local words", 72.0, 3, []),
            {"language": "eng"},
        )
        rough_status = self.store.layout_status(page["id"])

        self.assertTrue(rough_status["has_reading"])
        self.assertEqual(rough_status["provider"], "local_tesseract")
        self.assertEqual(rough_status["model"], "tesseract")
        self.assertEqual(len(self.store.baseline_layout(page["id"]).warnings), 1)

    def test_correction_falls_back_per_page_without_omitting_others(self) -> None:
        pages = self._add_three_pages()
        for index, page in enumerate(pages, start=1):
            self.store.save_ocr(
                page["id"],
                OCRResult(f"raw text {index}", 90.0, 3, []),
                {"language": "eng"},
            )
        self.store.save_correction(pages[1]["id"], "corrected text two")

        compiled, missing = self.store.compile_manuscript()

        self.assertEqual(missing, [])
        self.assertIn("raw text 1", compiled)
        self.assertIn("corrected text two", compiled)
        self.assertIn("raw text 3", compiled)
        self.assertNotIn("raw text 2", compiled)
        self.assertLess(compiled.index("raw text 1"), compiled.index("corrected text two"))
        self.assertLess(compiled.index("corrected text two"), compiled.index("raw text 3"))

    def test_move_page_changes_manifest_order(self) -> None:
        pages = self._add_three_pages()
        self.assertTrue(self.store.move_page(pages[2]["id"], -1))
        self.assertEqual(
            [page["original_name"] for page in self.store.pages()],
            ["page_1.png", "page_10.png", "page_2.png"],
        )

    def test_legacy_manifest_becomes_batch_one_without_moving_pages(self) -> None:
        page = self._add_three_pages()[0]
        legacy_manifest = json.loads(
            self.store.manifest_path.read_text(encoding="utf-8")
        )
        legacy_manifest.pop("active_batch_id")
        legacy_manifest.pop("batches")
        for record in legacy_manifest["pages"]:
            record.pop("batch_id")
        self.store.manifest_path.write_text(
            json.dumps(legacy_manifest),
            encoding="utf-8",
        )

        migrated = self.store.load_manifest()

        self.assertEqual(migrated["active_batch_id"], "batch-0001")
        self.assertEqual(migrated["batches"][0]["name"], "Batch 1")
        self.assertEqual(
            next(
                record
                for record in migrated["pages"]
                if record["id"] == page["id"]
            )["batch_id"],
            "batch-0001",
        )
        self.assertTrue(self.store.raw_path(page["id"]).exists())
        self.store.create_batch()
        persisted = json.loads(
            self.store.manifest_path.read_text(encoding="utf-8")
        )
        self.assertEqual(persisted["active_batch_id"], "batch-0002")
        self.assertEqual(len(persisted["batches"]), 2)
        self.assertEqual(persisted["pages"][0]["batch_id"], "batch-0001")

    def test_batches_isolate_pages_order_and_comparison_artifacts(self) -> None:
        first_page = self.store.add_uploads(
            [("first.png", png_bytes((255, 0, 0)))]
        )["added"][0]
        self.store.save_ocr(
            first_page["id"],
            OCRResult("first batch text", 90.0, 3, []),
            {"language": "eng"},
        )
        self.store.save_reference("first reference")
        self.store.save_comparison(
            compare_texts("first reference", "first batch text")
        )
        first_reference_path = self.store.reference_path
        first_comparison_path = self.store.comparison_path

        second_batch = self.store.create_batch()

        self.assertEqual(second_batch["name"], "Batch 2")
        self.assertEqual(self.store.pages(), [])
        self.assertEqual(self.store.load_reference(), "")
        self.assertEqual(self.store.load_comparison(), ("", None))
        self.assertNotEqual(self.store.reference_path, first_reference_path)
        self.assertNotEqual(self.store.comparison_path, first_comparison_path)
        second_page = self.store.add_uploads(
            [("same-image-in-new-batch.png", png_bytes((255, 0, 0)))]
        )["added"][0]
        self.assertNotEqual(second_page["id"], first_page["id"])
        self.store.save_ocr(
            second_page["id"],
            OCRResult("second batch text", 91.0, 3, []),
            {"language": "eng"},
        )
        self.store.save_reference("second reference")
        compiled, missing = self.store.compile_manuscript()
        self.assertEqual(missing, [])
        self.assertEqual(compiled, "second batch text")
        self.assertEqual(second_page["order"], 1)

        self.store.select_batch("batch-0001")

        self.assertEqual(
            [page["id"] for page in self.store.pages()],
            [first_page["id"]],
        )
        self.assertEqual(self.store.load_reference(), "first reference")
        self.assertTrue(self.store.load_comparison()[0])
        compiled, missing = self.store.compile_manuscript()
        self.assertEqual(missing, [])
        self.assertEqual(compiled, "first batch text")

    def test_deleted_batch_leaves_the_workspace_but_keeps_its_files(
        self,
    ) -> None:
        kept_page = self.store.add_uploads(
            [("kept.png", png_bytes((255, 0, 0)))]
        )["added"][0]
        self.store.save_reference("first reference")

        self.store.create_batch()
        doomed_page = self.store.add_uploads(
            [("doomed.png", png_bytes((0, 255, 0)))]
        )["added"][0]
        self.store.save_ocr(
            doomed_page["id"],
            OCRResult("second batch text", 91.0, 3, []),
            {"language": "eng"},
        )
        self.store.save_correction(doomed_page["id"], "corrected wording")
        self.store.save_reference("second reference")
        self.store.save_comparison(
            compare_texts("second reference", "second batch text")
        )
        doomed_raw = self.store.raw_path(doomed_page["id"])
        doomed_corrected = self.store.corrected_path(doomed_page["id"])
        doomed_workspace = self.store.batch_workspace("batch-0002")
        original_image_bytes = doomed_raw.read_bytes()
        self.assertTrue(doomed_raw.exists())
        self.assertTrue(doomed_workspace.is_dir())

        summary = self.store.delete_batch("batch-0002")

        self.assertEqual(summary["batch"]["name"], "Batch 2")
        self.assertEqual(summary["page_count"], 1)
        self.assertEqual(summary["active_batch_id"], "batch-0001")
        self.assertGreater(summary["moved_artifact_count"], 0)

        # The batch and its pages are gone from the live workspace.
        self.assertEqual(
            [batch["id"] for batch in self.store.batches()],
            ["batch-0001"],
        )
        self.assertEqual(self.store.active_batch_id(), "batch-0001")
        with self.assertRaises(KeyError):
            self.store.get_page(doomed_page["id"])
        self.assertFalse(doomed_raw.exists())
        self.assertFalse(doomed_corrected.exists())
        self.assertFalse(doomed_workspace.exists())

        # The remaining batch is untouched.
        self.assertEqual(
            [page["id"] for page in self.store.pages()],
            [kept_page["id"]],
        )
        self.assertEqual(self.store.load_reference(), "first reference")
        self.assertTrue(self.store.raw_path(kept_page["id"]).exists())

        # Everything deleted is still recoverable from the project folder.
        recovery_dir = summary["recovery_dir"]
        self.assertTrue(recovery_dir.is_dir())
        self.assertEqual(recovery_dir.parent, self.store.deleted_batches_dir)
        record = json.loads(
            (recovery_dir / "deleted_batch.json").read_text(encoding="utf-8")
        )
        self.assertEqual(record["batch"]["id"], "batch-0002")
        self.assertEqual(
            [page["id"] for page in record["pages"]],
            [doomed_page["id"]],
        )
        recovered_image = (
            recovery_dir / "images" / "raw" / doomed_page["image_file"]
        )
        self.assertEqual(recovered_image.read_bytes(), original_image_bytes)
        self.assertEqual(
            (
                recovery_dir
                / "text"
                / "corrected"
                / f"{doomed_page['id']}.txt"
            ).read_text(encoding="utf-8"),
            "corrected wording",
        )
        self.assertTrue(
            (recovery_dir / "batches" / "batch-0002" / "reference.txt").exists()
        )

    def test_the_only_batch_cannot_be_deleted_and_unknown_ids_are_rejected(
        self,
    ) -> None:
        page = self.store.add_uploads(
            [("only.png", png_bytes((7, 8, 9)))]
        )["added"][0]

        with self.assertRaises(ProjectDataError):
            self.store.delete_batch("batch-0001")
        with self.assertRaises(KeyError):
            self.store.delete_batch("batch-9999")

        self.assertEqual(
            [batch["id"] for batch in self.store.batches()],
            ["batch-0001"],
        )
        self.assertEqual(
            [record["id"] for record in self.store.pages()],
            [page["id"]],
        )
        self.assertTrue(self.store.raw_path(page["id"]).exists())
        self.assertFalse(self.store.deleted_batches_dir.exists())

    def test_deleting_batch_one_keeps_the_project_root_and_its_directories(
        self,
    ) -> None:
        first_page = self.store.add_uploads(
            [("first.png", png_bytes((1, 2, 3)))]
        )["added"][0]
        self.store.save_reference("batch one reference")
        first_reference_path = self.store.reference_path
        self.assertEqual(first_reference_path.parent, self.store.root)

        self.store.create_batch()
        second_page = self.store.add_uploads(
            [("second.png", png_bytes((9, 9, 9)))]
        )["added"][0]

        summary = self.store.delete_batch("batch-0001")

        self.assertEqual(summary["active_batch_id"], "batch-0002")
        self.assertTrue(self.store.root.is_dir())
        self.assertTrue(self.store.raw_dir.is_dir())
        self.assertTrue(self.store.manifest_path.exists())
        self.assertFalse(first_reference_path.exists())
        self.assertEqual(
            [record["id"] for record in self.store.pages()],
            [second_page["id"]],
        )
        self.assertTrue(self.store.raw_path(second_page["id"]).exists())
        self.assertEqual(
            (summary["recovery_dir"] / "reference.txt").read_text(
                encoding="utf-8"
            ),
            "batch one reference",
        )
        self.assertTrue(
            (
                summary["recovery_dir"]
                / "images"
                / "raw"
                / first_page["image_file"]
            ).exists()
        )

    def test_removed_page_is_hidden_and_can_be_restored_without_file_loss(
        self,
    ) -> None:
        page = self.store.add_uploads(
            [("mistake.png", png_bytes((10, 20, 30)))]
        )["added"][0]
        raw_path = self.store.raw_path(page["id"])
        original_bytes = raw_path.read_bytes()

        self.store.archive_page(page["id"])

        self.assertEqual(self.store.pages(), [])
        self.assertEqual(
            [record["id"] for record in self.store.archived_pages()],
            [page["id"]],
        )
        self.assertTrue(raw_path.exists())
        self.assertEqual(raw_path.read_bytes(), original_bytes)

        self.store.restore_page(page["id"])

        self.assertEqual(
            [record["id"] for record in self.store.pages()],
            [page["id"]],
        )
        self.assertEqual(self.store.archived_pages(), [])

    def test_reprocessing_marks_existing_correction_stale(self) -> None:
        page = self._add_three_pages()[0]
        first = OCRResult("old OCR", 80.0, 2, [])
        self.store.save_ocr(page["id"], first, {"language": "eng"})
        self.store.save_correction(page["id"], "human correction")
        second = OCRResult("new OCR", 95.0, 2, [])
        self.store.save_ocr(page["id"], second, {"language": "eng"})

        refreshed = self.store.get_page(page["id"])
        self.assertTrue(refreshed["correction_stale"])
        self.assertEqual(self.store.effective_text(page["id"]), "human correction")

    def test_source_check_is_explicit_and_invalidated_by_edits_or_rereading(
        self,
    ) -> None:
        page = self._add_three_pages()[0]
        self.store.save_ocr(
            page["id"],
            OCRResult("rough Odomankoma", 82.0, 2, []),
            {"language": "eng"},
        )
        self.store.save_correction(page["id"], "Ɔdomankoma bɔɔ adeɛ.")

        self.assertFalse(self.store.is_page_source_checked(page["id"]))
        self.store.mark_page_source_checked(page["id"])
        self.assertTrue(self.store.is_page_source_checked(page["id"]))
        self.assertTrue(self.store.get_page(page["id"])["source_checked"])

        self.store.save_correction(page["id"], "Ɔdomankoma bɔɔ adeɛ. ⁷")
        self.assertFalse(self.store.is_page_source_checked(page["id"]))

        self.store.mark_page_source_checked(page["id"])
        self.store.save_ocr(
            page["id"],
            OCRResult("new rough text", 85.0, 3, []),
            {"language": "eng"},
        )
        self.assertFalse(self.store.is_page_source_checked(page["id"]))

    def test_export_package_has_manifest_quality_and_per_page_text(self) -> None:
        page = self._add_three_pages()[0]
        self.store.save_ocr(
            page["id"],
            OCRResult("exported text", 88.0, 2, []),
            {"language": "eng"},
        )
        package = self.store.build_export_package()
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            names = set(archive.namelist())
            self.assertIn("manuscript.txt", names)
            self.assertIn("quality_report.csv", names)
            self.assertIn("project.json", names)
            self.assertIn("pages/0001.txt", names)
            manifest = json.loads(archive.read("project.json"))
            self.assertEqual(manifest["schema_version"], 1)


class HelperTests(unittest.TestCase):
    def test_capture_quality_flags_repeated_right_edge_contacts(self) -> None:
        assessment = assess_capture_quality(
            [
                {
                    "text": "PRIVATEWORD",
                    "left": 964,
                    "top": 120,
                    "width": 36,
                    "height": 22,
                },
                {"left": 958, "top": 188, "width": 42, "height": 21},
                {"left": 140, "top": 250, "width": 80, "height": 20},
            ],
            image_width=1000,
            image_height=1400,
        )

        self.assertEqual(assessment.status, "warning")
        self.assertEqual(assessment.edge_contact_counts["right"], 2)
        self.assertEqual(assessment.probable_clipped_edges, ("right",))
        payload = assessment.to_dict()
        self.assertEqual(payload["warning_count"], 1)
        self.assertNotIn("PRIVATEWORD", json.dumps(payload))

    def test_capture_quality_does_not_warn_for_one_boundary_token(self) -> None:
        assessment = assess_capture_quality(
            [
                {
                    "text": "7",
                    "left": 492,
                    "top": 1378,
                    "width": 16,
                    "height": 22,
                },
                {"left": 140, "top": 250, "width": 80, "height": 20},
            ],
            image_width=1000,
            image_height=1400,
        )

        self.assertEqual(assessment.status, "clear")
        self.assertEqual(assessment.edge_contact_counts["bottom"], 1)
        self.assertEqual(assessment.probable_clipped_edges, ())
        self.assertEqual(assessment.warnings, ())

    def test_preprocess_image_reduces_uneven_lighting_and_keeps_text(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.png"
            destination = Path(directory) / "cleaned.png"
            preview = Path(directory) / "natural-preview.png"
            image = Image.new("L", (240, 120))
            image.putdata(
                [
                    int(120 + (110 * x / 239))
                    for _y in range(120)
                    for x in range(240)
                ]
            )
            drawing = ImageDraw.Draw(image)
            drawing.line((20, 50, 220, 50), fill=20, width=2)
            drawing.line((20, 75, 180, 75), fill=30, width=2)
            image.save(source)

            settings = preprocess_image(
                source,
                destination,
                preview_destination=preview,
            )

            self.assertTrue(destination.exists())
            self.assertTrue(preview.exists())
            self.assertEqual(settings["mode"], "Enhanced grayscale")
            self.assertEqual(settings["requested_scale"], 2.0)
            self.assertEqual((settings["width"], settings["height"]), (480, 240))
            with Image.open(destination) as cleaned:
                self.assertEqual(cleaned.mode, "L")
                darkest, brightest = cleaned.getextrema()
                self.assertLess(darkest, 80)
                self.assertGreater(brightest, 180)
            with Image.open(preview) as natural_preview:
                self.assertEqual(natural_preview.mode, "RGB")
                self.assertEqual(natural_preview.size, (240, 120))

    def test_preprocess_image_validates_options_and_rotates(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.png"
            destination = Path(directory) / "cleaned.png"
            Image.new("RGB", (40, 20), "white").save(source)

            settings = preprocess_image(
                source,
                destination,
                mode="Otsu threshold",
                scale=1,
                rotation=90,
            )
            self.assertEqual((settings["width"], settings["height"]), (20, 40))

            with self.assertRaises(ValueError):
                preprocess_image(source, destination, mode="Unknown")
            with self.assertRaises(ValueError):
                preprocess_image(source, destination, rotation=45)
            with self.assertRaises(ValueError):
                preprocess_image(source, destination, scale=0)

    def test_safe_display_name_removes_path_and_control_characters(self) -> None:
        self.assertEqual(
            safe_display_name("../unsafe/\x00 manuscript.png"),
            "manuscript.png",
        )

    def test_comparison_reports_insertions_and_escapes_html(self) -> None:
        result = compare_texts(
            "The <old> manuscript",
            "The <very old> manuscript",
        )
        self.assertGreater(result.matching_words, 0)
        self.assertGreater(result.manuscript_only_words, 0)
        self.assertIn("&lt;", result.html)
        self.assertNotIn("<very", result.html)

    def test_exact_comparison_is_one_hundred_percent(self) -> None:
        result = compare_texts("same words", "same words")
        self.assertEqual(result.similarity, 100.0)
        self.assertEqual(result.reference_only_words, 0)
        self.assertEqual(result.manuscript_only_words, 0)

    def test_docx_reference_extraction(self) -> None:
        document_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
        <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
          <w:body>
            <w:p><w:r><w:t>First paragraph</w:t></w:r></w:p>
            <w:p><w:r><w:t>Second paragraph</w:t></w:r></w:p>
          </w:body>
        </w:document>"""
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("word/document.xml", document_xml)
        extracted = decode_reference_upload("reference.docx", buffer.getvalue())
        self.assertEqual(extracted, "First paragraph\nSecond paragraph")

    def test_pdf_reference_extraction(self) -> None:
        from pypdf import PdfWriter

        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        buffer = io.BytesIO()
        writer.write(buffer)
        with self.assertRaises(ValueError) as caught:
            decode_reference_upload("reference.pdf", buffer.getvalue())
        self.assertIn("No selectable text", str(caught.exception))

    def test_pdf_reference_extraction_with_text(self) -> None:
        from reportlab.pdfgen import canvas

        buffer = io.BytesIO()
        pdf = canvas.Canvas(buffer)
        pdf.drawString(72, 720, "First page words")
        pdf.showPage()
        pdf.drawString(72, 720, "Second page words")
        pdf.save()
        extracted = decode_reference_upload("reference.pdf", buffer.getvalue())
        self.assertIn("First page words", extracted)
        self.assertIn("Second page words", extracted)

    def test_upload_limit_matches_the_streamlit_server_limit(self) -> None:
        """The dropzone advertises the server limit, so the two must agree.

        A smaller in-app cap silently promises an upload size that is then
        rejected, which is how the "50MB per file" hint outlived the real
        limit once already.
        """
        config = (
            Path(__file__).resolve().parent.parent
            / ".streamlit"
            / "config.toml"
        ).read_text(encoding="utf-8")
        declared = next(
            int(line.split("=", 1)[1].strip())
            for line in config.splitlines()
            if line.strip().startswith("maxUploadSize")
        )
        self.assertEqual(declared, MAX_UPLOAD_MEGABYTES)
        self.assertEqual(
            MAX_IMAGE_BYTES,
            MAX_UPLOAD_MEGABYTES * 1024 * 1024,
        )

    def test_oversized_image_is_refused_with_the_real_limit(self) -> None:
        oversized = b"\xff\xd8\xff" + b"0" * MAX_IMAGE_BYTES
        with tempfile.TemporaryDirectory() as temp_directory:
            store = ProjectStore(Path(temp_directory) / "project")
            result = store.add_uploads([("huge.jpg", oversized)])

        self.assertEqual(result["added"], [])
        self.assertEqual(len(result["errors"]), 1)
        self.assertIn(
            f"{MAX_UPLOAD_MEGABYTES} MB",
            result["errors"][0]["error"],
        )


if __name__ == "__main__":
    unittest.main()
