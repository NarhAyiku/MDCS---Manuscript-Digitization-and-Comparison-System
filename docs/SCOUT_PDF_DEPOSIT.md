# Scout report: text-under-image PDF, DSpace deposit, ALTO and METS (2026-10-18)

Gathered by the `scout-pdf-deposit` agent with Agent Reach (Exa, Jina, GitHub)
for the programme in [`PROGRAMME.md`](PROGRAMME.md). Facts as reported; URLs
are the sources relied on. Raw fetches were kept in the window's scratch
directory only.

## 1. Text under the page image

All three reference renderers use the same PDF mechanism: the page image as
an XObject, then text in render mode 3 (`BT 3 Tr`), one `Tz` horizontal
scale per word so the invisible word spans exactly the printed one.

- **Tesseract `pdfrenderer.cpp`**: one CIDFontType2 "GlyphLessFont"
  (`pdf.ttf`, Apache-2.0) with every CID mapped to glyph 0, `DW 500`;
  per word `Tf`, `Tz = 2 × 100 × word_pt / (size × nchars)`, UTF-16BE `TJ`;
  `x_pt = x_px × 72 / ppi`, `y_pt = page_h − y_px × 72 / ppi`.
  https://github.com/tesseract-ocr/tesseract/blob/main/src/api/pdfrenderer.cpp
- **Internet Archive `archive-pdf-tools`** (AGPL-3.0): a Python port of the
  above; font size falls back to line height; takes the hOCR dpi separately
  from the output dpi — a wrong hOCR dpi is the "font sizes too large" note.
  https://github.com/internetarchive/archive-pdf-tools
- **OCRmyPDF 17.13** (MPL-2.0): renders on fpdf2 in `TextMode.INVISIBLE`;
  `pt = px × 72 / dpi`; `font_size = line height + baseline intercept`
  (floor 0.8 × height); per-word `Tz`; **one `BT…ET` per line, because
  poppler does not carry `Tz` across `BT/ET`**. Glyphless font `Occulta.ttf`
  (Apache-2.0). https://github.com/ocrmypdf/OCRmyPDF
- **The reportlab recipe** exists in `hocr-tools/hocr-pdf`: register a TTF,
  `drawImage` the page at `px × 72 / dpi`, per line `beginText`,
  `setTextRenderMode(3)`, `setTextOrigin(x, page_h − baseline)`,
  `setHorizScale(100 × box_width / stringWidth)`, `textLine`.
  https://github.com/ocropus/hocr-tools/blob/master/hocr-pdf
- **pikepdf 10.17** (MPL-2.0, wheels bundle qpdf): `open_metadata()` writes
  XMP and keeps Info in sync; `pikepdf.pdfa` (`pikepdf[pdfa]`, pure Python)
  prepares, checks and saves PDF/A-1b/2b/3b — a validator, not a converter:
  no colour conversion or font embedding, and it refuses Type 3 fonts, JPX
  images, OCProperties, patterns. Keep page images JPEG or Flate.
  https://pikepdf.readthedocs.io/en/latest/topics/pdfa.html
- **Debian slim**: reportlab, pikepdf[pdfa], lxml are wheel installs; only
  Ghostscript would need apt, and it is not needed on this route.

## 2. DSpace deposit (UGSpace is DSpace 9.3)

- **Simple Archive Format**: one directory per item — `dublin_core.xml`
  (`<dcvalue element="date" qualifier="issued">`), optional
  `metadata_<schema>.xml`, `contents` (one file per line with `bundle:`,
  `permissions:`, `description:`, `primary:true`, and since 7.2 `iiif-*`),
  optional `license`. Imported by `dspace import -z file.zip` or the admin
  UI "Import → Batch Import (ZIP)"; the zip holds the item directories
  directly; keep the mapfile (`-r` replaces, `-d` deletes). Every field
  must exist in the instance's registry.
  https://wiki.lyrasis.org/display/DSDOC9x/Importing+and+Exporting+Items+via+Simple+Archive+Format
- **REST (7–10)**: login with CSRF → bearer JWT (30 min);
  `POST /api/submission/workspaceitems?owningCollection=…`; `PATCH` the
  form sections; multipart file upload; `POST /api/workflow/workflowitems`
  with the workspace item URL. Admin shortcut `POST /api/core/items`
  bypasses workflow. Python: `dspace-rest-client` 0.1.20 (BSD-3,
  the-library-code/dspace-rest-python, pushed 2026-06).
  https://github.com/DSpace/RestContract
- **SWORDv2**: off by default on the server; the Python client is dormant.
  Not recommended.
- **Required by the default form**: `dc.title`, `dc.date.issued` (ISO-8601,
  at least the year, never the upload date), `dc.type`; Publication entities
  also `dc.contributor.author`.
- **Google Scholar tags are hard-coded in DSpace 7+** (`head-tag.service.ts`):
  `citation_title ← dc.title`, `citation_author ← dc.contributor.author`,
  `citation_publication_date ← dc.date.issued`…, `citation_keywords ←
  dc.subject`, `citation_pdf_url ← the ORIGINAL bundle's primary bitstream`.
  So the searchable PDF must be `primary:true`. Scholar skips files over
  5 MB and sends scanned pages without text to Book Search.
  https://scholar.google.com/intl/en/scholar/inclusion.html

**Recommendation**: library batch imports → SAF zip, one item per
discoverable unit, the searchable PDF primary, ALTO/METS in a `bundle:ALTO`.
Direct deposit from the app → REST workspace item → workflow item with
`dspace-rest-client` under a submitter account.

## 3. ALTO 4.x and METS

- ALTO 4.4 is current (namespace `http://www.loc.gov/standards/alto/ns-v4#`);
  `MeasurementUnit` required (`pixel | mm10 | inch1200`);
  `Page/@PHYSICAL_IMG_NR`, `String/@CONTENT` required; `TextBlock/@LANG` is
  BCP 47 (`ak`, `ee`, `gaa`, `tw`). https://www.loc.gov/standards/alto/
- **NDNP OCR profile v1.20** accepts ALTO 2.0–3.1 only; `inch1200`
  (= px × 1200 / dpi); `sourceImageInformation/fileName`; String
  `HPOS/VPOS/WIDTH/HEIGHT` required and never overlapping; text column by
  column; non-English at `TextBlock` in ISO 639-2 alpha-3 (`aka`, `ewe`,
  `gaa`, `twi`); one ALTO per page image matching its dimensions and skew.
  NDNP PDF: one page, 150 dpi grayscale JPEG, text behind image, no
  annotations. https://www.loc.gov/ndnp/guidelines/NDNP_202628TechNotes.pdf
- **METS**: NDNP issue METS, MODS per issue and page, MIX + PREMIS per file,
  a `fileGrp` per page, a `structMap`. Sample:
  https://chroniclingamerica.loc.gov/data/batches/dlc_harry_ver01/data/sn82016187/00211102366/1898111001/1898111001_1.xml
  Validator: LoC DVV 2.3.1 (binaries); JHOVE has no ALTO module.
- **Python**: no maintained ALTO writer; readers only (`alto-tools`,
  `alto-xml`); `ocrd-models` is PAGE-XML; HTRflow has a Jinja ALTO 4.4
  template (EUPL). Write ALTO and METS with `lxml` and validate against the
  vendored XSDs (`alto-4-4.xsd`, `alto-3-1.xsd`, `mets.xsd`).

Minimal valid ALTO 4.4 (pixels at the image's own resolution):

```xml
<alto xmlns="http://www.loc.gov/standards/alto/ns-v4#">
  <Description><MeasurementUnit>pixel</MeasurementUnit>
    <sourceImageInformation><fileName>0001.jpg</fileName></sourceImageInformation></Description>
  <Layout><Page ID="P1" PHYSICAL_IMG_NR="1" WIDTH="2480" HEIGHT="3508">
    <PrintSpace HPOS="0" VPOS="0" WIDTH="2480" HEIGHT="3508">
      <TextBlock ID="B1" HPOS="200" VPOS="300" WIDTH="900" HEIGHT="60" LANG="ak">
        <TextLine ID="L1" HPOS="200" VPOS="300" WIDTH="900" HEIGHT="60">
          <String ID="S1" HPOS="200" VPOS="300" WIDTH="240" HEIGHT="60" CONTENT="Ɔkyerɛ" WC="0.93"/>
          <SP HPOS="440" VPOS="300" WIDTH="20"/>
          <String ID="S2" HPOS="460" VPOS="300" WIDTH="200" HEIGHT="60" CONTENT="kwan" WC="0.98"/>
        </TextLine></TextBlock></PrintSpace></Page></Layout></alto>
```

## 4. End-to-end projects

None does reading JSON → ALTO + searchable PDF + DSpace SAF. Closest: LoC
`ndnp-open-ocr` (Tesseract → ALTO + PDF, AWS-shaped), KB
`create_searchable_pdf` (ALTO → hOCR → `hocr-pdf`), `impresso-text-acquisition`
(the reverse).

## Recommended approach for MDCS

- Libraries: `reportlab` (present), `pikepdf[pdfa]>=10.17` for XMP/Info and
  PDF/A-2b, `lxml>=6` for ALTO, METS, `dublin_core.xml` and XSD validation,
  `dspace-rest-client` only for direct deposit. No fpdf2, Ghostscript, Java
  or apt packages.
- The text layer and ALTO belong in the **photograph's pixel frame**: use the
  measured line boxes (`PageGeometry.lines`, fractions of the prepared image)
  and the image's pixel size; split a line's width over its words by
  character count; one `BT…ET` per line; font size from the line height.
  Dpi relative to the original is plan item A3; until it is known, ALTO in
  `pixel` units is valid.
- Pitfalls: a wrong dpi scales every glyph; `Tz` lost across `BT/ET`; never
  write a word twice or overlapping Strings; keep images JPEG/Flate for
  PDF/A; `dc.date.issued` ISO-8601; ALTO `LANG` BCP 47 for 4.x, ISO 639-2
  alpha-3 for NDNP's 3.1; NDNP takes ALTO ≤ 3.1, so keep the version a
  switch; Scholar ignores PDFs over 5 MB; the PDF must be the primary
  bitstream.
- Not found: DSpace's `dc.language.iso` vocabulary spelling; a JHOVE ALTO
  module; confirmation that reportlab passes JPEG through as DCTDecode.
