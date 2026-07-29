from __future__ import annotations

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

from mdcs.core import (
    OCRResult,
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

    def test_cleaned_preview_has_a_separate_derived_image_path(self) -> None:
        self.assertTrue(self.store.cleaned_images_dir.is_dir())
        self.assertEqual(
            self.store.cleaned_image_path("page-0001-example"),
            self.store.root / "images" / "cleaned" / "page-0001-example.png",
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


if __name__ == "__main__":
    unittest.main()
