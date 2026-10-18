"""Describing a batch for a repository and packing it (mdcs.deposit)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from mdcs import deposit
from mdcs.complete_book import BookDraft, load_book_settings, settings_path
from mdcs.core import ProjectStore
from mdcs.deposit import DepositMetadata


def _full() -> DepositMetadata:
    return DepositMetadata(
        title="Akan History & Custom",
        creators=["Ama Mensah", "Kofi Boateng"],
        date_issued="1952",
        language="ak",
        subjects=["History", "Ɔman"],
        description="A description with <angles> and Ɔ.",
        type="Text",
        publisher="Balme Library",
        rights="CC BY 4.0",
        identifier="https://example.org/handle/1",
    )


class MetadataTests(unittest.TestCase):
    def test_round_trips_through_json(self) -> None:
        metadata = _full()
        data = json.loads(json.dumps(metadata.to_dict(), ensure_ascii=False))
        self.assertEqual(DepositMetadata.from_dict(data), metadata)

    def test_malformed_fields_are_dropped_not_fatal(self) -> None:
        metadata = DepositMetadata.from_dict(
            {"title": 7, "creators": "Ama Mensah, , Kofi Boateng", "subjects": ["x", 3, ""], "nope": 1}
        )
        self.assertEqual(metadata.title, "")
        self.assertEqual(metadata.creators, ["Ama Mensah", "Kofi Boateng"])
        self.assertEqual(metadata.subjects, ["x", "3"])
        self.assertEqual(DepositMetadata.from_dict("junk"), DepositMetadata())

    def test_defaults_come_from_the_draft(self) -> None:
        metadata = DepositMetadata.from_draft(BookDraft(title="Measured", author="A. Author"))
        self.assertEqual(metadata.title, "Measured")
        self.assertEqual(metadata.creators, ["A. Author"])
        self.assertEqual(metadata.language, deposit.DEFAULT_LANGUAGE)
        self.assertEqual(metadata.type, deposit.DEFAULT_TYPE)
        self.assertTrue(DepositMetadata().is_empty)
        self.assertFalse(metadata.is_empty)

    def test_saved_with_the_batch_settings(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ProjectStore(Path(directory))
            batch = store.active_batch_id()
            self.assertIsNone(deposit.load_deposit_metadata(store, batch))
            deposit.save_deposit_metadata(store, batch, _full())
            self.assertEqual(deposit.load_deposit_metadata(store, batch), _full())
            saved = json.loads(settings_path(store, batch).read_text(encoding="utf-8"))
            self.assertEqual(saved["deposit"]["subjects"], ["History", "Ɔman"])
            # The other settings are untouched.
            self.assertEqual(load_book_settings(store, batch)["title"], "")


class DublinCoreTests(unittest.TestCase):
    def test_the_xml_is_simple_archive_format(self) -> None:
        xml = deposit.dublin_core_xml(_full())
        self.assertTrue(xml.startswith(b"<?xml version='1.0' encoding='UTF-8'?>"))
        root = ET.fromstring(xml)
        self.assertEqual(root.tag, "dublin_core")
        self.assertEqual(root.get("schema"), "dc")
        pairs = [(n.get("element"), n.get("qualifier"), n.text) for n in root.findall("dcvalue")]
        self.assertEqual(
            pairs,
            [
                ("title", "none", "Akan History & Custom"),
                ("contributor", "author", "Ama Mensah"),
                ("contributor", "author", "Kofi Boateng"),
                ("date", "issued", "1952"),
                ("language", "iso", "ak"),
                ("subject", "none", "History"),
                ("subject", "none", "Ɔman"),
                ("description", "abstract", "A description with <angles> and Ɔ."),
                ("type", "none", "Text"),
                ("publisher", "none", "Balme Library"),
                ("rights", "none", "CC BY 4.0"),
                ("identifier", "none", "https://example.org/handle/1"),
            ],
        )
        self.assertIn(b"&amp;", xml)
        self.assertIn("Ɔman".encode("utf-8"), xml)

    def test_empty_fields_write_nothing(self) -> None:
        root = ET.fromstring(deposit.dublin_core_xml(DepositMetadata(title="Only a title", language="", type="")))
        self.assertEqual(
            [(n.get("element"), n.text) for n in root.findall("dcvalue")],
            [("title", "Only a title")],
        )


class PackageTests(unittest.TestCase):
    def test_the_zip_holds_one_item_with_its_manifest(self) -> None:
        files = {"Book — photographs.pdf": b"%PDF-1", "Book.pdf": b"%PDF-2", "notes.txt": b"hi"}
        package = deposit.deposit_package_bytes(_full(), files)
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            names = archive.namelist()
            self.assertEqual(
                names,
                [
                    "item_001/dublin_core.xml",
                    "item_001/contents",
                    "item_001/Book — photographs.pdf",
                    "item_001/Book.pdf",
                    "item_001/notes.txt",
                ],
            )
            contents = archive.read("item_001/contents").decode("utf-8")
            self.assertEqual(
                contents.splitlines(),
                [
                    "Book — photographs.pdf\tbundle:ORIGINAL\tprimary:true",
                    "Book.pdf\tbundle:ORIGINAL",
                    "notes.txt\tbundle:ORIGINAL",
                ],
            )
            self.assertEqual(archive.read("item_001/Book.pdf"), b"%PDF-2")
            root = ET.fromstring(archive.read("item_001/dublin_core.xml"))
            self.assertEqual(root.find("dcvalue[@element='title']").text, "Akan History & Custom")
            self.assertEqual(archive.getinfo("item_001/Book.pdf").compress_type, zipfile.ZIP_STORED)
            self.assertEqual(archive.getinfo("item_001/notes.txt").compress_type, zipfile.ZIP_DEFLATED)

    def test_the_primary_can_be_named(self) -> None:
        package = deposit.deposit_package_bytes(
            DepositMetadata(title="t"), {"a.pdf": b"a", "b.pdf": b"b"}, primary="b.pdf"
        )
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            contents = archive.read("item_001/contents").decode("utf-8")
        self.assertIn("b.pdf\tbundle:ORIGINAL\tprimary:true", contents)
        self.assertNotIn("a.pdf\tbundle:ORIGINAL\tprimary:true", contents)

    def test_a_name_that_would_escape_or_collide_is_refused(self) -> None:
        for name in ("../x.pdf", "contents", "dublin_core.xml", ""):
            with self.assertRaises(ValueError):
                deposit.deposit_package_bytes(DepositMetadata(), {name: b""})

    def test_files_can_be_put_in_other_bundles(self) -> None:
        contents = deposit.contents_manifest(
            {"x.xml": b"", "a.pdf": b"", "b.pdf": b""}, bundles={"x.xml": "ALTO", "a.pdf": "TEXT"}
        ).decode("utf-8")
        self.assertEqual(
            contents.splitlines(),
            ["x.xml\tbundle:ALTO", "a.pdf\tbundle:TEXT", "b.pdf\tbundle:ORIGINAL\tprimary:true"],
            "the primary is the first PDF in ORIGINAL",
        )


class AltoPackageTests(unittest.TestCase):
    """The package with the reading of every page as ALTO and a METS."""

    def setUp(self) -> None:
        from PIL import Image

        from mdcs.layout import BoundingBox, LayoutBlock, LayoutDocument

        self._dir = tempfile.TemporaryDirectory()
        self.store = ProjectStore(Path(self._dir.name))
        self.batch = self.store.active_batch_id()

        def jpeg(size, orientation=None) -> bytes:
            buffer = io.BytesIO()
            kwargs = {}
            if orientation is not None:
                exif = Image.Exif()
                exif[0x0112] = orientation
                kwargs["exif"] = exif.tobytes()
            Image.new("RGB", size, (240, 236, 220)).save(buffer, format="JPEG", **kwargs)
            return buffer.getvalue()

        # The second photograph is landscape on disk and turned upright by
        # its camera's orientation tag: the frame the reading refers to.
        added = self.store.add_uploads(
            [("IMG_001.jpg", jpeg((300, 400))), ("IMG_002.jpg", jpeg((500, 250), orientation=6))]
        )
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
                    LayoutBlock(
                        id="body-paragraph-0001", kind="body_paragraph", order=0,
                        text="Ɔman no ho asɛm, searchable.",
                        bounding_box=BoundingBox(x=0.1, y=0.1, width=0.8, height=0.1),
                        lines=["Ɔman no ho asɛm,", "searchable."],
                    ),
                ],
            ),
            {"provider": "openai"},
        )

    def tearDown(self) -> None:
        self._dir.cleanup()

    def test_the_package_carries_alto_per_page_and_a_mets(self) -> None:
        from mdcs import alto
        from mdcs.complete_book import build_book_draft

        draft = build_book_draft(self.store, self.batch)
        files = {"Book — photographs.pdf": b"%PDF-1", "Book.pdf": b"%PDF-2"}
        package = deposit.deposit_package_with_alto(
            _full(), files, draft=draft, store_or_image_path_for=self.store, batch_id=self.batch
        )
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            names = archive.namelist()
            self.assertEqual(
                names,
                [
                    "item_001/dublin_core.xml",
                    "item_001/contents",
                    "item_001/Book — photographs.pdf",
                    "item_001/Book.pdf",
                    "item_001/0001.alto.xml",
                    "item_001/0002.alto.xml",
                    "item_001/mets.xml",
                ],
            )
            contents = archive.read("item_001/contents").decode("utf-8").splitlines()
            self.assertEqual(
                contents,
                [
                    "Book — photographs.pdf\tbundle:ORIGINAL\tprimary:true",
                    "Book.pdf\tbundle:ORIGINAL",
                    "0001.alto.xml\tbundle:ALTO",
                    "0002.alto.xml\tbundle:ALTO",
                    "mets.xml\tbundle:METADATA",
                ],
            )
            first = archive.read("item_001/0001.alto.xml")
            second = archive.read("item_001/0002.alto.xml")
            mets = archive.read("item_001/mets.xml")
        self.assertEqual(alto.validate_alto(first), [])
        self.assertEqual(alto.validate_alto(second), [])
        self.assertEqual(alto.validate_mets(mets), [])
        ns = {"a": alto.ALTO_NAMESPACES["4.4"]}
        page = ET.fromstring(first).find(".//a:Page", ns)
        self.assertEqual((page.get("WIDTH"), page.get("HEIGHT"), page.get("PHYSICAL_IMG_NR")), ("300", "400", "1"))
        self.assertEqual(
            ET.fromstring(first).findtext(".//a:sourceImageInformation/a:fileName", namespaces=ns), "IMG_001.jpg"
        )
        words = [s.get("CONTENT") for s in ET.fromstring(first).findall(".//a:String", ns)]
        self.assertEqual(words, ["Ɔman", "no", "ho", "asɛm,", "searchable."])
        self.assertEqual({b.get("LANG") for b in ET.fromstring(first).findall(".//a:TextBlock", ns)}, {"ak"})
        unread = ET.fromstring(second).find(".//a:Page", ns)
        self.assertEqual((unread.get("WIDTH"), unread.get("HEIGHT")), ("250", "500"), "turned upright")
        self.assertIsNone(ET.fromstring(second).find(".//a:String", ns), "no reading, no text")
        mets_ns = {"m": alto.METS_NAMESPACE}
        root = ET.fromstring(mets)
        self.assertEqual(root.get("OBJID"), self.batch)
        hrefs = [
            f.find("m:FLocat", mets_ns).get(f"{{{alto.XLINK_NAMESPACE}}}href")
            for f in root.findall(".//m:fileGrp[@USE='ocr']/m:file", mets_ns)
        ]
        self.assertEqual(hrefs, ["0001.alto.xml", "0002.alto.xml"])
        pdfs = [
            f.find("m:FLocat", mets_ns).get(f"{{{alto.XLINK_NAMESPACE}}}href")
            for f in root.findall(".//m:fileGrp[@USE='pdf']/m:file", mets_ns)
        ]
        self.assertEqual(pdfs, ["Book — photographs.pdf", "Book.pdf"])

    def test_alto_3_1_can_be_asked_for(self) -> None:
        from mdcs import alto
        from mdcs.complete_book import build_book_draft

        package = deposit.deposit_package_with_alto(
            _full(), {"Book.pdf": b"%PDF"}, draft=build_book_draft(self.store, self.batch),
            store_or_image_path_for=self.store, alto_version="3.1",
        )
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            first = archive.read("item_001/0001.alto.xml")
        self.assertEqual(alto.validate_alto(first, "3.1"), [])
        ns = {"a": alto.ALTO_NAMESPACES["3.1"]}
        self.assertEqual({b.get("LANG") for b in ET.fromstring(first).findall(".//a:TextBlock", ns)}, {"aka"})


if __name__ == "__main__":
    unittest.main()
