# Facsimile typesetting research (2026-09-03)

Gathered with Agent Reach (Exa search, Jina reader, GitHub) by a research agent on 2026-09-03, for the change recorded in EL-112 to EL-114 and BUILD_STATUS step 14. Findings are as reported; URLs are the sources relied on.

# Facsimile typesetting research

## 1. Fonts

Liberation Serif 2.x is a re-licensed build of Croscore Tinos ("based on croscore fonts 1.21.0", ChangeLog 2012), so it keeps Tinos's Times New Roman metrics and extended glyph set under OFL 1.1. Measured on the vendored 2.1.5 files, all four faces: IPA Extensions 96/96, Combining Diacritical Marks 112/112, Latin Extended-B 208/208, every target letter (Ɛɛ Ɔɔ Ŋŋ Ɖɖ Ƒƒ Ɣɣ Ɲɲ ʃ ʒ ʔ) present, GPOS mark-positioning present, 2602 glyphs; advance widths equal Tinos on all 194 shared codepoints. The Tinos served by Google Fonts' CSS API is a Latin subset (235 glyphs, no IPA); full Tinos has 2573 glyphs (Fedora table).

DejaVu Serif has the letters but only 69/112 combining marks and is wide. STIX Two Text 2.13 (OFL, static TTFs) fails: 45/208 Latin Ext-B, missing capitals Ɔ Ɖ Ƒ Ɣ Ɲ. Noto Serif, Charis SIL and Gentium Plus (all OFL) cover the three blocks fully but are not Times-metric. TeX Gyre Termes is Type 1/CFF-OTF only (GFL); reportlab rejects CFF ("postscript outlines are not supported", ttfonts.py:247). OFL and Apache 2.0 both allow vendoring in a repo with the licence text and copyright notice alongside (OFL FAQ).

Recommendation: keep Liberation Serif 2.1.5, register all four faces, drop the DejaVu fallback; offer Charis SIL only for books not set in a Times-like face.

- https://github.com/liberationfonts/liberation-fonts
- https://fedoraproject.org/wiki/I18N/Liberation_vs_Croscore_fonts
- https://github.com/stipub/stixfonts · https://notofonts.github.io/noto-docs/specimen/NotoSerif/
- https://software.sil.org/charis/charset/ · https://software.sil.org/gentium/charset/
- https://www.ctan.org/pkg/tex-gyre-termes · https://openfontlicense.org/ofl-faq/

## 2. reportlab mechanics

Register four `TTFont`s, then `registerFontFamily('LiberationSerif', normal=, bold=, italic=, boldItalic=)`. The family key is lowercased and both the family and the regular face name map back to it, so `<b>`, `<i>` and `<font name=...>` pick the right file. Absolute placement: `w, h = p.wrap(boxW, boxH)` then `p.drawOn(canvas, x, pageH - top - h)`; `h` is `len(lines) * leading` (paragraph.py:1927-1934) and excludes spaceBefore/After. Paragraph markup has no letterspacing or small caps: `<font>/<span>` accept only size/face/name/color/backcolor (paraparser.py:267-282); `textTransform` is uppercase/lowercase/capitalize; `setCharSpace`/`setWordSpace`/`setHorizScale` exist only on canvas text objects. Fake small caps: uppercase inside `<font size>` at ~80%. reportlab 4.4+ has experimental HarfBuzz shaping (`pip install uharfbuzz`, `ParagraphStyle(shaping=1)`), which positions combining tone marks via GPOS; uharfbuzz is not in the venv.

Recommendation: wrap, compare `h` with the box, adjust, then draw; add uharfbuzz and enable shaping for tone-marked text.

- https://docs.reportlab.com/reportlab/userguide/ch3_fonts/
- https://docs.reportlab.com/reportlab/userguide/ch5_platypus/
- https://docs.reportlab.com/reportlab/userguide/ch6_paragraphs/
- https://docs.reportlab.com/releases/notes/whats-new-44/

## 3. Layout from boxes

Searchable-PDF tools hide their text and size it from line boxes: ocrmypdf sets `fontsize = (line height - |baseline intercept|) / cos(skew)` and stretches each word with `setHorizScale(100 * box_width / stringWidth)`; hocr-tools uses a fixed 8 pt invisible font plus horizontal scale; Tesseract uses its per-word fontsize (8 if zero) and a per-word `Tz` stretch into a GlyphLessFont; pdfbeads is a DjVu-style image PDF. Parsers do not derive type sizes: Marker only buckets heading line heights with KMeans; Surya returns line boxes; olmOCR and Nougat emit markdown without coordinates (olmOCR issue #30); Docling/MinerU emit labelled boxes. Document-wide medians appear in small projects: quasi's `dominant_size` fits each line (0.8 × box height, shrunk if the width overflows) and takes a book-wide character-weighted median ("a real book sets its body at one size"); Tlacuilo uses the median line height of multi-line blocks × 0.85. VLM boxes are unreliable: DocExplainerV0 found prompted boxes "far from ground truth" and a trained regressor still ~3× worse than OCR; Gemini is post-trained on a 0-1000 `box_2d` format and degrades on format changes, and users report scanned-page paragraph boxes offset by a constant. Layout-preserving translators fit text by reducing leading first (BabelDOC 1.5 → 1.4; PDFMathTranslate down to 1.0 in 0.05 steps), then scaling the font in 0.05 steps, and by widening the box into right-hand whitespace before shrinking; none tracks or condenses glyphs.

Recommendation: one body size per book = character-weighted median of per-block width fits in Liberation metrics; snap other blocks to ratio classes; use box tops for placement, not box heights for size; pad VLM boxes and snap to a grid; on overflow reduce leading, then size, in small steps.

- https://github.com/ocrmypdf/OCRmyPDF/blob/7bd0e43243a05e56a92d6b00fcaa3c826fb3cccd/src/ocrmypdf/hocrtransform.py
- https://github.com/tesseract-ocr/tesseract/blob/master/src/api/pdfrenderer.cpp
- https://github.com/datalab-to/marker/blob/6ae38895/marker/processors/sectionheader.py
- https://github.com/allenai/olmocr/issues/30
- https://github.com/giraphant/quasi · https://github.com/vicrodh/Tlacuilo
- https://arxiv.org/pdf/2509.10129 · https://news.ycombinator.com/item?id=44520292
- https://funstory-ai.github.io/BabelDOC/ImplementationDetails/Typesetting/Typesetting/

## 4. Prior art

No open-source tool produces a re-typeset, one-page-per-page facsimile e-book. Closest: gImageReader's hOCR "PDF" export rebuilds the page in a chosen font, optionally honouring OCR font sizes and homogenising line spacing, with graphic regions embedded (Tesseract-only GUI, word-level placement). PaddleOCR PP-Structure "layout recovery" writes DOCX and admits spacing and fonts "need to be further improved". docreconstruct (scan → editable DOCX/HTML) shares the "never invent text" rule and reports page fill compressed against the source. Unlimited-OCR's "Reconstructed PDF" shows visible text but reflows. ABBYY FineReader "Exact copy" is the commercial reference.

Recommendation: borrow gImageReader's honour-sizes/homogenise-spacing toggles and docreconstruct's ink-overlap QA score.

- https://github.com/manisandro/gImageReader/blob/master/data/manual.html.in
- https://github.com/PaddlePaddle/PaddleOCR/blob/main/ppstructure/recovery/README.md
- https://github.com/kayurachann/docreconstruct
- https://github.com/Krill99/unlimited-ocr-searchable-pdf-pinokio

## Pitfalls

- Google Fonts CSS API serves subsetted Tinos/Noto without IPA.
- No CFF `.otf` or variable-only fonts in reportlab; use static glyf TTFs.
- `drawOn` never clips: an over-tall paragraph overprints the next block.
- `wrap()` height omits spaceBefore/After; y is the paragraph's bottom edge.
- Escape `&` and `<`; register faces under ASCII names.
- Without shaping, combining marks sit at default offsets; install uharfbuzz.
- Never horizontally scale visible text; that trick is for invisible layers.
- Box height as font size inherits VLM jitter; size from width fits and the book median.

agent-reach check-update: 当前版本 v1.5.0 — 已是最新版本 (up to date).


---

# Publisher-grade, photograph-faithful pages — proposal (2026-10-01)

Research by a read-only agent during the first UAT (BUILD_STATUS step 22). Owner decisions taken the same day: faithful to the hard copy (emphasis as printed), plain folios in sequence, the cover reproduced from the photograph in colour and greyscale; trim and face stay photograph-faithful (6.75 × 9 in, Liberation Serif).

