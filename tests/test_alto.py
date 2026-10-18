"""A page's reading as ALTO and a batch as METS (mdcs.alto)."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from lxml import etree

from mdcs import alto
from mdcs.deposit import DepositMetadata
from mdcs.layout import (
    BoundingBox,
    EmphasisSpan,
    LayoutBlock,
    LayoutDocument,
    LineBox,
    PageGeometry,
)

WIDTH, HEIGHT = 900, 1200
LINES = [
    "The basic question of the law is of course a con-",
    "stitutional one, and it is a hard one.",
]
TEXT = "The basic question of the law is of course a constitutional one, and it is a hard one."
LINE_BOXES = [
    LineBox(x=0.1, y=0.20, width=0.80, height=0.02, baseline=0.215, x_height=0.01),
    LineBox(x=0.1, y=0.23, width=0.60, height=0.02, baseline=0.245, x_height=0.01),
]
FOOTNOTE = (
    "A footnote with several words that will be wrapped into lines by width "
    "alone because nothing measured it."
)


def _document(*, geometry: bool = True, line_boxes=None) -> LayoutDocument:
    boxes = LINE_BOXES if line_boxes is None else line_boxes
    return LayoutDocument(
        page_id="p1",
        source_sha256="x",
        extraction_id="e",
        provider="openai",
        model="m",
        created_at="2026-10-18T00:00:00+00:00",
        blocks=[
            LayoutBlock(
                id="footnote-0001", kind="footnote", order=2, label="1", text=FOOTNOTE,
                bounding_box=BoundingBox(x=0.1, y=0.8, width=0.8, height=0.06),
            ),
            LayoutBlock(
                id="body-paragraph-0001", kind="body_paragraph", order=1, text=TEXT,
                bounding_box=BoundingBox(x=0.1, y=0.2, width=0.8, height=0.05), lines=LINES,
                emphasis=[EmphasisSpan(text="of course", style="italic")],
            ),
            LayoutBlock(
                id="page-header-0001", kind="page_header", order=0, text="CHAPTER I",
                bounding_box=BoundingBox(x=0.3, y=0.1, width=0.4, height=0.03),
            ),
            LayoutBlock(
                id="body-paragraph-0002", kind="body_paragraph", order=3, text="Not accepted.",
                reconstructed=True, accepted=False,
            ),
        ],
        geometry=(
            PageGeometry(width=WIDTH, height=HEIGHT, lines={"body-paragraph-0001": boxes}, pitch=0.03)
            if geometry
            else None
        ),
    )


def _alto(version: str = "4.4", **kwargs) -> bytes:
    kwargs.setdefault("language", "ak")
    return alto.alto_xml(
        _document(), image_name="p1.jpg", image_width=WIDTH, image_height=HEIGHT, version=version, **kwargs
    )


def _ns(version: str) -> dict[str, str]:
    return {"a": alto.ALTO_NAMESPACES[version]}


def _strings(xml: bytes, version: str = "4.4") -> list:
    return etree.fromstring(xml).findall(".//a:String", _ns(version))


def _box(node) -> tuple[int, int, int, int]:
    return tuple(int(node.get(key)) for key in ("HPOS", "VPOS", "WIDTH", "HEIGHT"))


class SchemaTests(unittest.TestCase):
    def test_both_versions_validate_against_the_vendored_schemas(self) -> None:
        for version in alto.ALTO_VERSIONS:
            with self.subTest(version=version):
                xml = _alto(version, dpi=300 if version == "3.1" else None)
                self.assertEqual(alto.validate_alto(xml, version), [])
                root = etree.fromstring(xml)
                self.assertEqual(root.tag, f"{{{alto.ALTO_NAMESPACES[version]}}}alto")
                self.assertEqual(root.get("SCHEMAVERSION"), version)

    def test_an_invalid_file_is_reported(self) -> None:
        broken = _alto().replace(b"PHYSICAL_IMG_NR", b"PHYSICAL_NR")
        self.assertTrue(alto.validate_alto(broken))

    def test_the_schemas_resolve_offline(self) -> None:
        for name in ("alto-4-4.xsd", "alto-3-1.xsd", "mets.xsd", "xlink.xsd"):
            self.assertTrue((alto.SCHEMA_DIR / name).is_file(), name)
        self.assertIsNotNone(alto.alto_schema("4.4"))
        self.assertIsNotNone(alto.alto_schema("3.1"))
        self.assertIsNotNone(alto.mets_schema())


class ShapeTests(unittest.TestCase):
    def test_description_and_page_are_in_the_pixel_frame(self) -> None:
        root = etree.fromstring(_alto())
        ns = _ns("4.4")
        self.assertEqual(root.findtext("a:Description/a:MeasurementUnit", namespaces=ns), "pixel")
        self.assertEqual(
            root.findtext("a:Description/a:sourceImageInformation/a:fileName", namespaces=ns), "p1.jpg"
        )
        page = root.find(".//a:Page", ns)
        self.assertEqual(page.get("PHYSICAL_IMG_NR"), "1")
        self.assertEqual((page.get("WIDTH"), page.get("HEIGHT")), (str(WIDTH), str(HEIGHT)))
        print_space = root.find(".//a:PrintSpace", ns)
        self.assertEqual(_box(print_space), (0, 0, WIDTH, HEIGHT))

    def test_blocks_come_in_reading_order_with_their_boxes_scaled(self) -> None:
        blocks = etree.fromstring(_alto()).findall(".//a:TextBlock", _ns("4.4"))
        self.assertEqual(
            [b.get("ID") for b in blocks],
            ["B1_page-header-0001", "B1_body-paragraph-0001", "B1_footnote-0001"],
            "reading order, and the unaccepted reconstruction left out",
        )
        self.assertEqual(_box(blocks[0]), (270, 120, 360, 36))
        self.assertEqual(_box(blocks[1]), (90, 240, 720, 60))

    def test_lines_are_placed_from_the_measured_geometry(self) -> None:
        root = etree.fromstring(_alto())
        lines = root.findall(".//a:TextBlock[@ID='B1_body-paragraph-0001']/a:TextLine", _ns("4.4"))
        self.assertEqual(len(lines), 2)
        self.assertEqual(_box(lines[0]), (90, 240, 720, 24))
        self.assertEqual(_box(lines[1]), (90, 276, 540, 24), "the second line's own, shorter width")

    def test_lines_are_spaced_evenly_when_the_geometry_does_not_match(self) -> None:
        for document in (_document(geometry=False), _document(line_boxes=LINE_BOXES[:1])):
            xml = alto.alto_xml(document, image_name="p1.jpg", image_width=WIDTH, image_height=HEIGHT)
            self.assertEqual(alto.validate_alto(xml), [])
            lines = etree.fromstring(xml).findall(
                ".//a:TextBlock[@ID='B1_body-paragraph-0001']/a:TextLine", _ns("4.4")
            )
            self.assertEqual(len(lines), 2)
            self.assertEqual(_box(lines[0]), (90, 240, 720, 30))
            self.assertEqual(_box(lines[1])[:2], (90, 270))
            self.assertEqual(_box(lines[1])[3], 30)
            self.assertLess(_box(lines[1])[2], 720, "the shorter line is narrower")

    def test_a_block_without_lines_is_wrapped_so_nothing_is_lost(self) -> None:
        root = etree.fromstring(_alto())
        lines = root.findall(".//a:TextBlock[@ID='B1_footnote-0001']/a:TextLine", _ns("4.4"))
        self.assertGreater(len(lines), 1, "split into wrapped-looking lines")
        words = [s.get("CONTENT") for line in lines for s in line.findall("a:String", _ns("4.4"))]
        self.assertEqual(" ".join(words), f"1 {FOOTNOTE}", "the marker and every word")

    def test_a_word_broken_at_the_line_end_keeps_its_hyphen_and_its_whole(self) -> None:
        strings = _strings(_alto())
        by_content = {s.get("CONTENT"): s for s in strings}
        first, second = by_content["con"], by_content["stitutional"]
        self.assertEqual(first.get("SUBS_TYPE"), "HypPart1")
        self.assertEqual(second.get("SUBS_TYPE"), "HypPart2")
        self.assertEqual(first.get("SUBS_CONTENT"), "constitutional")
        self.assertEqual(second.get("SUBS_CONTENT"), "constitutional")
        line = first.getparent()
        hyp = line.find("a:HYP", _ns("4.4"))
        self.assertIsNotNone(hyp)
        self.assertEqual(hyp.get("CONTENT"), "-")
        self.assertEqual(line[-1], hyp, "the hyphen closes the line")
        self.assertGreaterEqual(_box(hyp)[0], _box(first)[0] + _box(first)[2])
        self.assertNotIn("con-", by_content)

    def test_strings_never_overlap_and_stay_inside_their_line(self) -> None:
        root = etree.fromstring(_alto())
        for line in root.findall(".//a:TextLine", _ns("4.4")):
            left, top, width, height = _box(line)
            edge = left
            for string in line.findall("a:String", _ns("4.4")):
                x, y, w, h = _box(string)
                self.assertGreaterEqual(x, edge, string.get("CONTENT"))
                self.assertGreaterEqual(w, 1)
                self.assertLessEqual(x + w, left + width, string.get("CONTENT"))
                self.assertEqual((y, h), (top, height))
                edge = x + w
            for sp in line.findall("a:SP", _ns("4.4")):
                self.assertGreaterEqual(int(sp.get("WIDTH")), 0)

    def test_words_share_the_line_by_character_count(self) -> None:
        strings = [s for s in _strings(_alto()) if s.getparent().get("ID") == "B1_body-paragraph-0001_L1"]
        the, basic = strings[0], strings[1]
        self.assertEqual(the.get("CONTENT"), "The")
        self.assertAlmostEqual(_box(basic)[2] / _box(the)[2], 5 / 3, delta=0.15)

    def test_emphasis_is_carried_as_style(self) -> None:
        styles = {s.get("CONTENT"): s.get("STYLE") for s in _strings(_alto())}
        self.assertEqual(styles["course"], "italics")
        self.assertIsNone(styles["basic"])

    def test_no_word_confidence_is_invented(self) -> None:
        self.assertNotIn(b"WC=", _alto())

    def test_language_codes_follow_the_version(self) -> None:
        for version, code in (("4.4", "ak"), ("3.1", "aka")):
            blocks = etree.fromstring(_alto(version)).findall(".//a:TextBlock", _ns(version))
            self.assertTrue(blocks)
            self.assertEqual({b.get("LANG") for b in blocks}, {code})
        self.assertEqual(alto.alto_language("ee", "3.1"), "ewe")
        self.assertEqual(alto.alto_language("gaa", "3.1"), "gaa")
        self.assertEqual(alto.alto_language("tw", "3.1"), "twi")
        self.assertEqual(alto.alto_language("en", "3.1"), "eng")
        self.assertEqual(alto.alto_language("eng", "4.4"), "en")
        self.assertEqual(alto.alto_language("twi", "4.4"), "tw")
        self.assertIsNone(alto.alto_language("", "4.4"))
        self.assertNotIn(b"LANG=", _alto(language=None))

    def test_inch1200_units_when_the_dpi_is_known(self) -> None:
        xml = _alto("3.1", dpi=300)
        root = etree.fromstring(xml)
        ns = _ns("3.1")
        self.assertEqual(root.findtext("a:Description/a:MeasurementUnit", namespaces=ns), "inch1200")
        page = root.find(".//a:Page", ns)
        self.assertEqual((page.get("WIDTH"), page.get("HEIGHT")), (str(WIDTH * 4), str(HEIGHT * 4)))
        block = root.find(".//a:TextBlock[@ID='B1_page-header-0001']", ns)
        self.assertEqual(_box(block), (270 * 4, 120 * 4, 360 * 4, 36 * 4))

    def test_a_page_without_text_is_still_a_page(self) -> None:
        document = _document().model_copy(update={"blocks": [], "geometry": None})
        xml = alto.alto_xml(document, image_name="p9.jpg", image_width=10, image_height=20, image_number=9)
        self.assertEqual(alto.validate_alto(xml), [])
        root = etree.fromstring(xml)
        self.assertEqual(root.find(".//a:Page", _ns("4.4")).get("PHYSICAL_IMG_NR"), "9")
        self.assertIsNone(root.find(".//a:PrintSpace", _ns("4.4")))

    def test_a_block_the_reader_did_not_place_keeps_its_words(self) -> None:
        document = _document().model_copy(
            update={
                "blocks": [LayoutBlock(id="page-number-0001", kind="page_number", order=0, text="11")],
                "geometry": None,
            }
        )
        xml = alto.alto_xml(document, image_name="p1.jpg", image_width=WIDTH, image_height=HEIGHT)
        self.assertEqual(alto.validate_alto(xml), [])
        (string,) = _strings(xml)
        self.assertEqual(string.get("CONTENT"), "11")

    def test_the_version_must_be_known(self) -> None:
        with self.assertRaises(ValueError):
            _alto("2.0")


class MetsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.metadata = DepositMetadata(
            title="Akan History & Custom",
            creators=["Ama Mensah", "Kofi Boateng"],
            date_issued="1952",
            language="ak",
            subjects=["History", "Ɔman"],
            description="About Ɔman.",
            publisher="Balme Library",
            rights="CC BY 4.0",
            identifier="https://example.org/handle/1",
        )
        self.pages = [
            alto.PageFiles(1, "IMG_001.jpg", "0001.alto.xml", "xi"),
            alto.PageFiles(2, "IMG_002.png", "0002.alto.xml", ""),
        ]
        self.xml = alto.mets_xml(
            self.metadata,
            self.pages,
            batch_id="batch-1",
            pdfs=["Book — photographs.pdf", "Book.pdf"],
            created=datetime(2026, 10, 18, 12, 0, tzinfo=timezone.utc),
        )
        self.ns = {"m": alto.METS_NAMESPACE, "mods": alto.MODS_NAMESPACE, "xlink": alto.XLINK_NAMESPACE}

    def test_validates_against_the_mets_schema(self) -> None:
        self.assertEqual(alto.validate_mets(self.xml), [])
        root = etree.fromstring(self.xml)
        self.assertEqual(root.get("OBJID"), "batch-1")
        self.assertEqual(root.get("LABEL"), "Akan History & Custom")
        self.assertEqual(root.find("m:metsHdr", self.ns).get("CREATEDATE"), "2026-10-18T12:00:00+00:00")

    def test_the_description_is_mods(self) -> None:
        mods = etree.fromstring(self.xml).find(".//m:dmdSec[@ID='DMD1']/m:mdWrap[@MDTYPE='MODS']/m:xmlData/mods:mods", self.ns)
        self.assertIsNotNone(mods)
        ns = self.ns
        self.assertEqual(mods.findtext("mods:titleInfo/mods:title", namespaces=ns), "Akan History & Custom")
        self.assertEqual(
            [n.findtext("mods:namePart", namespaces=ns) for n in mods.findall("mods:name", ns)],
            ["Ama Mensah", "Kofi Boateng"],
        )
        self.assertEqual(mods.findtext("mods:originInfo/mods:dateIssued", namespaces=ns), "1952")
        self.assertEqual(mods.findtext("mods:language/mods:languageTerm", namespaces=ns), "ak")
        self.assertEqual(
            [t.text for t in mods.findall("mods:subject/mods:topic", ns)], ["History", "Ɔman"]
        )
        self.assertEqual(mods.findtext("mods:abstract", namespaces=ns), "About Ɔman.")
        self.assertEqual(mods.findtext("mods:accessCondition", namespaces=ns), "CC BY 4.0")

    def test_the_files_and_the_page_map(self) -> None:
        root = etree.fromstring(self.xml)
        groups = {g.get("USE"): g for g in root.findall(".//m:fileSec/m:fileGrp", self.ns)}
        self.assertEqual(set(groups), {"image", "ocr", "pdf"})

        def hrefs(group):
            return [f.find("m:FLocat", self.ns).get(f"{{{alto.XLINK_NAMESPACE}}}href") for f in group]

        self.assertEqual(hrefs(groups["image"]), ["IMG_001.jpg", "IMG_002.png"])
        self.assertEqual(hrefs(groups["ocr"]), ["0001.alto.xml", "0002.alto.xml"])
        self.assertEqual(hrefs(groups["pdf"]), ["Book — photographs.pdf", "Book.pdf"])
        self.assertEqual(
            [f.get("MIMETYPE") for f in groups["image"]], ["image/jpeg", "image/png"]
        )
        book = root.find("m:structMap[@TYPE='physical']/m:div[@TYPE='book']", self.ns)
        self.assertEqual(book.get("DMDID"), "DMD1")
        self.assertEqual([f.get("FILEID") for f in book.findall("m:fptr", self.ns)], ["PDF1", "PDF2"])
        pages = book.findall("m:div[@TYPE='page']", self.ns)
        self.assertEqual([p.get("ORDER") for p in pages], ["1", "2"])
        self.assertEqual(pages[0].get("ORDERLABEL"), "xi")
        self.assertIsNone(pages[1].get("ORDERLABEL"))
        self.assertEqual(
            [f.get("FILEID") for f in pages[1].findall("m:fptr", self.ns)], ["IMG0002", "ALTO0002"]
        )
        file_ids = {f.get("ID") for f in root.findall(".//m:file", self.ns)}
        for pointer in root.findall(".//m:fptr", self.ns):
            self.assertIn(pointer.get("FILEID"), file_ids)

    def test_an_empty_description_still_validates(self) -> None:
        xml = alto.mets_xml(DepositMetadata(language="", type=""), [], batch_id="b")
        self.assertEqual(alto.validate_mets(xml), [])


if __name__ == "__main__":
    unittest.main()
