# Scout report: simulating the library's microfilm newspapers (2026-10-18)

Gathered by the `scout-film-newspaper` agent with Agent Reach for the
programme in [`PROGRAMME.md`](PROGRAMME.md). Facts as reported; URLs are the
sources relied on. Builds on `PAGE_READING_RESEARCH.md` §5.

## 1. Chronicling America through the loc.gov API

- Since 2025-08-04 the collection is reachable only through the loc.gov API;
  legacy URLs redirect. https://www.loc.gov/apis/additional-apis/chronicling-america-api/
- Search returns issues; `resources[0].segments` is the page count. Facet
  `subject_ethnicity:african+american` holds 68,397 pages (Savannah Tribune,
  Cleveland Gazette, Broad Ax, Appeal, Richmond Planet, Freeman…). No Gold
  Coast title exists; African-American titles are the closest analogue.
- Page files, verified pattern (Richmond Planet 1890-01-04, sp=1 → `0016`):
  JP2 `https://tile.loc.gov/storage-services/service/ndnp/vi/batch_vi_yes_ver04/data/sn84025841/00175032290/1890010401/0016.jp2`
  (9894×12661 px); ALTO at the same path `.xml`; JPEG via IIIF
  `https://tile.loc.gov/image-services/iiif/service:ndnp:vi:batch_vi_yes_ver04:data:sn84025841:00175032290:1890010401:0016/full/pct:25/0/default.jpg`;
  plain text via
  `https://tile.loc.gov/text-services/word-coordinates-service?segment=/service/ndnp/vi/batch_vi_yes_ver04/data/sn84025841/00175032290/1890010401/0016.xml&format=alto_xml&full_text=1`.
- Access: `www.loc.gov` JSON answers plain curl with a Cloudflare challenge
  (works through r.jina.ai or a browser); `tile.loc.gov` JP2, ALTO, IIIF JPEG
  and text services answer curl directly; the PDF returns 403. Limits
  without a key: JSON API 20/min, tile services 150/min, an hour's block on
  excess. Rights: US newspapers over 95 years old are public domain.
  https://www.loc.gov/apis/json-and-yaml/working-within-limits/
- **The reference OCR is silver, not gold**: the Planet's ALTO is
  `ndnp-open-ocr 1.2.0` / Tesseract 5.4.1 (2026-07), ALTO v3, `inch1200`,
  `Page WIDTH=29684` for a 9894 px image (400 dpi; px = alto × img_width /
  Page.WIDTH), 4,240 Strings each with `WC`. LoC's pipeline:
  https://github.com/LibraryOfCongress/ndnp-open-ocr (CC0).
- **Raw two-up frames: none public.** NDNP batches are split before
  delivery; Internet Archive's `sim_raw_scans` is access-restricted; its
  `la_caleagle_reel19` (California Eagle 1938, 657 uncropped frames, one
  page per frame, 1.25 GB) serves uncropped-frame tests only. Two-up must
  be synthesised.

## 2. Frame preprocessing on CPU

- ScanTailor CLI (`--layout=2 --deskew=auto`) is a C++ build with no
  Homebrew formula; ScanTailor Advanced has no CLI. OCR-D processors
  (`ocrd-anybaseocr-crop`, `ocrd-cis-ocropy-*`, `ocrd-olena-binarize`) need
  the OCR-D METS workspace and, for olena, a C++ build: take the
  algorithms, not the framework. https://ocr-d.de/en/workflows
- Lightweight route: `deskew` (MIT, https://github.com/sbrunner/deskew) plus
  OpenCV; eynollah also exposes enhance/binarise/crop/deskew flags.
- No tool found for microfilm polarity or per-reel density: heuristics —
  negative when the Otsu-dark fraction exceeds 0.5 (text is a minority of a
  page) → invert; per-reel stretch from the pooled 1st/99th percentiles;
  gutter = the deepest minimum of the column-sum profile within the central
  30 % after inversion.

## 3. Column and block segmentation on CPU

| Tool | Classes | Licence | CPU |
|---|---|---|---|
| eynollah 0.9.2 (`pip install eynollah`, models on HF `SBB/*`) | PAGE-XML; page border, text region, text line, header, image, separator, marginalia, initial, table; column classifier; heuristic reading order | Apache-2.0 | "can be slow"; no figure published |
| LayoutParser + Newspaper Navigator | Photograph, Illustration, Map, Comics, Cartoon, Headline, Advertisement — no text or column class; detectron2; stale | Apache-2.0 | not measured |
| Docling heron (RT-DETRv2) | 17 DocLayNet classes, no column/headline/ad | MIT / Apache-2.0 | ~0.3–0.6 s/page |
| PaddleOCR PP-DocLayout-S/M/L | 23 classes incl. doc title, paragraph title, text, figure caption, table | Apache-2.0 | 18–500 ms |

None has a column class; all need recursive XY-cut on top. Canonical
numpy XY-cut (~60 lines) is vendored in Unstructured
`unstructured/partition/utils/xycut.py` (Apache-2.0); also MinerU, RapidDoc.

## 4. Evaluation

- OCR-D spec: normalised CER/WER; **bag-of-words error** (order and
  segmentation independent); flexible character accuracy (Clausner 2020);
  reading-order score; region IoU, which cannot tell over- from
  under-segmentation. https://ocr-d.de/en/spec/ocrd_eval.html
- `dinglehopper` (Apache-2.0): CER/WER from ALTO/PAGE/text. ocrevalUAtion
  (Java). "Reading the Archive by Machine" `benchmark/chunk_eval.py`:
  gold paragraph chunks matched anywhere in the output with
  `rapidfuzz.fuzz.partial_ratio_alignment` → character precision/recall/F1
  and coverage; "much of the error was reading order, not recognition".
  https://github.com/Working-Papers-in-Critical-Search/paper-004-ocr-benchmark

## The simulation plan

Ten public-domain pages, all African-American titles. Path prefix
`tile.loc.gov/storage-services/service/ndnp/` + path + `.jp2|.xml`; IIIF
prefix `tile.loc.gov/image-services/iiif/service:ndnp:` + path with `:`.

1. Richmond Planet 1890-01-04 p1 — `vi/batch_vi_yes_ver04/data/sn84025841/00175032290/1890010401/0016` — 7 columns; fold crease with flare.
2. Same issue p2 — `…/0017` — dark right margin, curved film edge.
3. Washington Bee 1910-01-01 p1 — `dlc/batch_dlc_foxtrot_ver02/data/sn84025891/100493895/1910010101/0525` — 6 columns + photo, clean control.
4. Same issue p5 — `…/0529` — advertisement-heavy.
5. The Broad Ax 1900-01-06 p1 — `iune/batch_iune_charlie_ver01/data/sn84024055/00280761023/1900010601/0585` — 6 columns + photo, dark corner.
6. Same issue p2 — `…/0586` — 7 dense columns, uneven density.
7. The Appeal 1900-01-06 p1 — `mnhi/batch_mnhi_effie_ver01/data/sn83016810/00280768017/1900010601/0002` — black film border, "Defective Page" stamp.
8. Same issue p3 — `…/0004` — illustrations, same stamp.
9. The Colored American 1900-01-06 p1 — `dlc/batch_dlc_chester_ver02/data/sn83027091/00211103528/1900010601/0054` — 4 columns, illustrated masthead.
10. Iowa State Bystander 1900-01-05 p4 — `iahi/batch_iahi_ames_ver01/data/sn83025186/00202198399/1900010501/0740` — torn dark bottom edge. (Its p1 `…/0737` is nearly blank: a reject-gate test.)

Download at ≤ 150 requests/min with a contact User-Agent: the IIIF JPEG at
`pct:50` (~200 dpi) and the ALTO. **Degrade**: composite two pages onto a
black two-up frame with a 3 % gutter, ±1–3° skew, invert to negative, a
per-reel gamma shift, mild blur; keep the clean page as the control.
**Measure**: gutter error and polarity/skew recovery; bag-of-words
recall/precision and chunk F1 against the ALTO's words with `WC ≥ 0.9`;
block IoU against ALTO TextBlocks after the `inch1200` conversion, any MDCS
block spanning two ALTO blocks in different columns counted as a fatal
merge; the clean-versus-degraded delta per step.

## Tools to adopt

`opencv-python-headless` and `numpy` for split, polarity, density, deskew
and crop in-house; `eynollah` (Apache-2.0) for regions and column count
when a detector is needed; the vendored XY-cut; `dinglehopper` for CER/WER;
a ~100-line in-house scorer with `rapidfuzz` (MIT) for bag-of-words, chunk
F1 and block IoU. Not adopted: LayoutParser/Newspaper Navigator, the OCR-D
framework, ocrd-olena.
