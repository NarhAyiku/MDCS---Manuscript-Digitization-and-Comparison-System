# Beside the original with no difference: capture and reproduction research (2026-10-17)

Written for the owner's question after the reading research
([`PAGE_READING_RESEARCH.md`](PAGE_READING_RESEARCH.md)): how does anyone
produce a page that can be placed beside the original book with no difference,
and should the pages be photographed at all? Two research agents gathered the
outside evidence with Agent Reach (Exa, Jina reader, Wayback, GitHub, the ABBYY
and FADGI PDFs); the empirical half is the side-by-side and the line-for-line
prototype in `PAGE_READING_RESEARCH.md` §2b. Builds on
[`FACSIMILE_RESEARCH.md`](FACSIMILE_RESEARCH.md) (2026-09-03) and repeats none
of it. Facts are as reported; URLs are the sources relied on.

## 1. The honest answer in three sentences

Nobody re-typesets a printed page indistinguishably: every library and both
commercial products reserve "exact" or "virtually the same" for the
photograph itself, with the recognised text hidden underneath it. The closest
anyone gets to a visible re-typeset page is line-for-line placement from line
boxes in a substitute face, which is what the prototype does, and the only
mechanism that keeps the printed letterforms is Acrobat's ClearScan, which
vectorises the scanned glyphs into a synthetic font. So the finished book
should be two layers that share one coordinate frame: the flattened
photograph, and the typeset page set line-for-line on it, each judged against
the other, and the photograph must be captured flat and unsharpened for
either to be exact.

## 2. How the page is reproduced elsewhere

- **Image with hidden text is the library standard.** The Internet Archive's
  "facsimile" PDF is the page image, MRC-compressed, with the Tesseract hOCR
  text as a hidden searchable layer; wrong DPI in the hOCR gives "font sizes
  usually too large" in that layer. ABBYY FineReader's *Text under the page
  image* mode is the only one it describes as looking "virtually the same as
  the original"; its visible modes use predefined fonts (Times New Roman,
  Arial, Courier New) or Windows fonts. Acrobat offers *Searchable Image
  (Exact)* for "maximum fidelity" and *ClearScan*, which "synthesizes a new
  Type 3 font that closely approximates the original" over a low-resolution
  background. https://archive.org/developers/pdf.html ·
  https://github.com/internetarchive/archive-pdf-tools ·
  https://help.abbyy.com/assets/en-us/finereader/16/Users_Guide.pdf (pp. 305–309) ·
  https://web.archive.org/web/20121020015330/http://helpx.adobe.com/acrobat/using/scan-documents-pdf.html
- **Re-typesetting from line boxes.** hOCR gives each line a `bbox` and a
  baseline polynomial; Tesseract writes per-line `x_size`, `x_ascenders`,
  `x_descenders` and the baseline, but face and point size only on its legacy
  engine, and a maintainer's advice is to estimate size from the line's
  x-height. hocrjs is the one open tool that makes hOCR visible as typeset
  text: each word absolutely positioned, font size = box height, then the
  smaller of the height-fit and width-fit scale. Google Document AI returns
  per-token `fontSize`, `fontType`, `bold`, `italic`, `fontWeight`,
  `letterSpacing`. ABBYY's *Exact copy* is positioned text boxes in a
  substitute font with "Keep line breaks and hyphens" and "Shrink text on
  overflow". The scholarly name for what the owner wants is a *type facsimile*.
  https://github.com/kba/hocr-spec/blob/master/1.2/spec.md ·
  https://github.com/tesseract-ocr/tesseract/blob/main/src/api/hocrrenderer.cpp ·
  https://github.com/kba/hocrjs ·
  https://cloud.google.com/document-ai/docs/reference/rest/v1/Document ·
  https://support.abbyy.com/hc/en-us/articles/360021869519
- **Vision models cannot name a typeface.** On a 15-font benchmark the best
  model reaches about 30% (GPT-4o 24.7% zero-shot, 66.7% with a multiple-choice
  list); chain-of-thought and few-shot "provide minimal benefits". No source
  shows any GPT-5-class model estimating point size. Dedicated classifiers
  (DeepFont, Storia font-classify, mixfont Lens) work, but on open fonts: none
  has Monotype Times, Baskerville, Garamond or Plantin as a label, so they can
  only return the nearest open relative (Tinos / Liberation Serif, Libre
  Baskerville, EB Garamond). WhatTheFont and the Fontspring Matcherator publish
  no accuracy. https://arxiv.org/abs/2503.23768 ·
  https://github.com/Storia-AI/font-classify · https://github.com/mixfont/lens
- **Size, leading and measure come from line geometry.** Baseline-to-baseline
  gives leading; x-height gives size (Tesseract's FAQ: 10 pt at 300 dpi is about
  20 px x-height, "though this can vary dramatically from font to font");
  points = px × 72 ÷ dpi, and for a phone photograph dpi must be recovered from
  the page's trim size. Kraken's neural baseline segmenter handles curved
  lines on CPU (Apache-2.0). No tool reconstructs a page's typographic grid as
  one object. https://github.com/tesseract-ocr/tessdoc/blob/main/tess3/FAQ-Old.md ·
  https://github.com/mittagessen/kraken/blob/main/docs/user_guide/inference.rst
- **Dewarping.** On the DocUNet benchmark dewarping cuts character error from
  0.51 to 0.14–0.17. UVDoc (MIT) has the best structural similarity; DocTr++
  and DocScanner are not open-licensed; page-dewarp (MIT, CPU, cubic-sheet
  model) is the no-GPU option; OpenCV's four-point transform is for flat sheets
  only. Even the best dewarp of a curved phone photograph left 20% character
  error in DocTr's own paper; the Archivist project's verdict is "it's best to
  just capture nice flat pages". https://github.com/tanguymagne/UVDoc ·
  https://github.com/mzucker/page-dewarp · https://arxiv.org/abs/2110.12942 ·
  https://diybookscanner.org/archivist/
- **Measuring "no difference".** Dewarping papers use MS-SSIM, local and
  aligned distortion, and OCR edit distance against the flat scan; OCR-D
  scores segmentation by IoU-matched regions. No project scores a re-typeset
  page against its photograph; ink-mask overlap and text-line IoU are the
  obvious composites and have no published baseline, which is what the
  prototype's band scores (0.25 / 0.33 / 0.47) are: a relative indicator, not
  a standard. https://github.com/OCR-D/ocrd_segment/blob/master/ocrd_segment/evaluate.py

## 3. Photograph or scan?

**The standards.** FADGI (2023) for bound volumes: 3★ is at least 294 ppi
measured on a target, 4★ at least 396 ppi in colour; both demand sampling
efficiency above 80–90%, no sharpening halo (max modulation ≤1.05 / ≤1.02),
colour error ΔE2000 under 3.5 / 2, lightness uniformity within 3% / 1%, scale
error within 2% / 1%, and a TIFF, JPEG 2000 or PDF/A master with no HDR blend
and no retouching. It recommends planetary book scanners, cameras with cradles
and page-turners, and lists flatbed scanners as **not recommended** for bound
volumes. Metamorfoze 2.0 (April 2025) aligns to ISO 19264-1 and requires 300
ppi for anything A5 or larger, sampling efficiency ≥85%, distortion ≤2%.
https://www.digitizationguidelines.gov/guidelines/FADGITechnicalGuidelinesforDigitizingCulturalHeritageMaterials_ThirdEdition_05092023.pdf ·
https://www.metamorfoze.nl/sites/default/files/documents/Preservation%20Imaging%20Guidelines%20English%202.0,%20April%202025.pdf

**The phone.** An iPhone 17's 48 MP main camera gives, nominally, about 690
ppi on A4 and 975 ppi on A5 at 48 MP, 490 / 690 at the 24 MP default, 345 / 490
at 12 MP. Resolution is not the problem. The problems are everything else the
standards measure: the HEIF/JPEG output is sharpened and HDR-blended, which
fails the modulation and master-format rules outright; hand-held capture gives
perspective, curvature at the gutter, the hand's shadow and uneven light; and
the dual-lens frames already broke intake once (EL-161). ProRAW at 1× gives a
48 MP DNG with sharpening and HDR off, which is the only phone output that can
plausibly meet the 3★ numbers. Scanning apps (Adobe Scan Book mode, vFlat,
Apple Notes) crop, dewarp and enhance, and emit JPEG-in-PDF; none claims a
master-grade output. https://www.apple.com/iphone-17/specs/ ·
https://support.apple.com/en-us/HT211965 · https://www.vflat.com/ ·
https://www.adobe.com/devnet-docs/adobescan/ios/en/scan.html

**The alternatives.**

| Method | Cost (USD) | ppi | Pages/hour | Flat page? | Verdict for a page-perfect master |
|---|---|---|---|---|---|
| iPhone hand-held, Notes / vFlat / Adobe Scan | 0 | 345–690 nominal, sharpened | 200–600 | no, software dewarp | reading copies and OCR drafts only |
| iPhone on a copy stand, 48 MP ProRAW, two CRI>90 lamps, glass or weights, target in frame | 200–600 | 600+ nominal | 150–300 | yes, for sound bindings | the only phone route that can reach 3★-class numbers |
| Flatbed (Epson V600, Canon LiDE 400) | 100–300 | 300–600 real | 60–120 | gutter shadow and curl; stresses the spine | FADGI says not for bound volumes |
| Book-edge flatbed (Plustek OpticBook) | not verified | 300–600 | 100–150 | 6 mm edge reduces gutter loss | still presses the book |
| Overhead consumer (ScanSnap SV600 $795, CZUR ET24 Pro $629) | 600–800 | 218–285 / ~320 | ~1,800 claimed, 30 ppm measured | algorithmic flattening | below 300 ppi; CZUR clean to 6 pt, SV600 fails under 8–10 pt |
| DIY V-cradle (Archivist design + Pi Scan, two cameras) | parts + cameras | ~300 with 16 MP, more with better | 300–400 novice, 1,000+ expert | yes, glass V-platen | the practical route past a few books |
| Professional cradle scanners (Zeutschel, Qidenus, i2S, Bookeye) | quote only | 300–1,000, ISO 19264-1 certified | 1,000–2,500 | yes, motorised cradles | what a library buys |

https://www.pfu-us.ricoh.com/scanners/scansnap/sv600 · https://www.czur.com/product/et24pro ·
https://diybookscanner.org/archivist/ · https://github.com/Tenrec-Builders/pi-scan ·
https://www.zeutschel.de/en/produkte/os-c-scanner/ · https://www.qidenus.com/

**Deteriorating paper and microfilm.** Library of Congress care rules: never
press a book flat, never put glass on brittle or valuable pages, use a cradle,
limit light and heat (FADGI: no more than 2 °C rise for rare material); a
binding that opens less than 90° needs conservation review. Newspaper film is
scanned on a roll-film scanner at 300–400 dpi relative to the original page,
which at a 20× reduction means 6,000–8,000 dpi at the film; no phone and no
ordinary flatbed does that. https://www.loc.gov/preservation/care/scan.html ·
https://www.loc.gov/ndnp/guidelines/NDNP_202729TechNotes.pdf

**No source compares phone, flatbed and overhead on the same book with OCR
numbers.** The closest evidence is PCMag's font-size tests on the overhead
scanners, DocTr's 20% residual error on dewarped phone photographs, and the
Archivist team's verdict on software dewarp.

## 4. What to do

**For the owner's own books: photograph, but not hand-held and not as HEIF.**
Put the iPhone on a copy stand parallel to the page, shoot 48 MP ProRAW at 1×,
light from two sides with CRI>90 lamps, hold the page flat with a glass sheet
or weights on sound bindings only, put a colour and resolution target in the
first frame of each session, convert the DNG to TIFF with sharpening and HDR
off, and give MDCS those files. Hand-held app scans stay fine for reading
copies. Past a few books, build or buy a V-cradle. For the library's brittle
volumes and microfilm the answer is not a phone: FADGI 3–4★ cradle scanners
with session targets, and NDNP-style film scanning.

**For the product: two layers, one frame, measured against each other.**

1. Intake keeps the flattened photograph as a first-class output beside the
   typeset page, dewarped (UVDoc or page-dewarp; four-point only for flat
   sheets) and never sharpened; the typeset page is scored against it.
2. The reading returns, per line: text with italic, bold and small-caps marks,
   its block, the baseline (x0, y0, x1, y1), x-height, ascender and descender,
   left and right edges, a hyphen-at-end flag, and a confidence. OpenAI
   returns the words, marks and breaks; the local line detector (Tesseract
   hOCR today, Kraken baselines for curved or degraded pages) returns the
   geometry; they are aligned by text, as the prototype does.
3. Once per book: the face class, body size, leading, measure and margins are
   derived from the line geometry (size from x-height, leading from baseline
   pitch, dpi from the trim size), not asked of the model, which cannot name a
   face or a size.
4. Each printed line is set as one line at its photographed baseline, at the
   book's body size, stretched to the measure by word spacing; the fit rule is
   hocrjs's: the smaller of height-fit and width-fit, then shrink on overflow.
5. The face: Liberation Serif stays the Times-metric default; a font
   classifier over open fonts proposes the nearest relative per book and the
   owner confirms it. Keeping the printed letterforms themselves would need
   ClearScan-style glyph vectorisation, for which no open implementation was
   found.
6. The score beside each page: text-line IoU and ink overlap between the
   typeset page and the flattened photograph, reported per band so curvature
   and sizing faults are told apart, with the photograph's own CER against
   the human transcription as the text score.

This supersedes "the shape of the page" measures in `mdcs/fidelity.py` as the
fidelity target and replaces the facsimile planner's block anchoring with line
anchoring; the schema change is item 9 of `PAGE_READING_RESEARCH.md` §7.
