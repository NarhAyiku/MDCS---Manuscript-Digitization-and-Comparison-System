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


if __name__ == "__main__":
    unittest.main()
