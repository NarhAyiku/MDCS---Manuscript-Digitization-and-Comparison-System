# Book-production research: why the finished pages are still wrong, what the market does, and how MDCS reads cheaper and publishes with a gate (2026-10-23)

Written for the owner after three questions on 2026-10-23: why the finished
pages are "very distorted" (sheet 1 of the sourcebook beside its photograph,
and four pages of the Word file), whether MDCS "has what it takes" to reach a
finished book in every format, and how to be better and cheaper than the free
and paid tools another assistant listed. The owner asked for a deep dive with
agents. Six ran in parallel: a read-only audit of this codebase against a
publishing checklist, a diagnosis of the title page with a local render, and
four web researches with Agent Reach (Jina reader, GitHub, WebSearch): hosted
read prices, open-source document readers, the listed tools and the
professional comparators, and the typesetting and validation stack. Every
price and claim below was read on 2026-10-23 from the source named; items the
agents could not confirm are marked *unverified*.

The short version:

1. **The distortion is five defects in the exporter, not in the readings or
   the geometry pass.** Three are in the PDF page builder (the title page is
   scaled from its own short lines, the justify flag ignores centred text, and
   ReportLab's word spacing leaks from a justified line into the next). Two
   are in the Word writer (it never tells Word not to stretch a line that
   ends in a manual break, and it never checks that a printed line fits
   Word's text width). Each is a small, testable change. §1.
2. **MDCS does more than any tool in the list, and the checklist shows what
   is missing.** Nobody else promises a finished typeset edition with the
   original's lines and folios. What everybody else has and MDCS lacks: a
   searchable PDF with the photograph kept, line and word boxes in a standard
   file, a confidence-driven verify loop, scan clean-up, EPUB, and an
   automated check of the exported file. §2, §4.
3. **Reading can cost one-tenth of today.** The paid read is $34–38 per
   1,104-page book at list price. Gemini 3.8 Flash on Batch or Flex reads the
   same book for about $4.77; a two-pass design (Haiku 5.5 Batch, then the
   flagged pages on a stronger model) for about $3. Open-weight readers on
   Modal GPUs cost $0.40–$2 per thousand pages of compute and now beat the
   big hosted models on the public document benchmark, but none documents
   bold/italic and none names Akan or Ga; both must be measured on MDCS
   pages before trusting them. §3.
4. **A real quality gate is three to four engineer-weeks** on top of what
   exists (fidelity scores, the notice ledger, the draft naming): three
   stored states, a dozen checks with named tools, and platform specs from
   KDP, IngramSpark, Apple and Google. §5. The plan is in §6.

Nothing in the repository was changed by this research except this file and
the three records. The fix branch `fix/prepare-record-before-scores` (EL-176)
is unchanged and still uncommitted.

---

## 1. Why the finished pages are wrong today

### 1.1 The title page in the PDF (sheet 1, score 19 of 100)

The diagnosis agent pulled sheet 1's reading and geometry from the database
(read-only), rendered the page locally with the code on `origin/main`
(`fcf2ee1`) and the book's own metrics, and got the identical score payload
the owner saw (19; 11 lines against 12; text top at 41 % of the page). So the
viewer shows the current code's deterministic output, not an old build: the
page's `fidelity_at` is 06:09 GMT today, written by the worker the owner
started at 06:04.

**The reading and the geometry are right.** Six blocks, every one centred and
bold, with bounding boxes; ten measured lines (method `column-2026-10-22`)
one per printed line, at the right heights (title at 25–30 % of the page,
imprint at 89 %), all short (8–36 % of the page width).

**Cause, shared by all three symptoms: the page is scaled from its own
paragraphs.** In `page_facsimile._layout_pass` the page's horizontal unit is
the widest *body paragraph* on the page. On a title page that is the
two-line "Edited by" block, 0.35 of the page width, instead of the book's
column of 0.687. The scale comes out about twice too large and every
distance on the page is doubled.

- *Block too low.* The title's role maps to CHAPTER, so the page "opens a
  chapter" and takes an opening drop of (0.254 − 0.101) × the doubled
  vertical scale = 195 pt, clamped to the maximum. The block starts at 40 %
  of the page. With the book's scale the drop is 99 pt and the block starts
  at 25.4 %, where the photograph has it. The doubled scale also pushes the
  imprint below the foot of the page, so the squeeze closes every gap, which
  is why the blocks are jammed together.
- *Short centred lines spread.* Two defects. `_printed_block` sets the
  justify flag from width share alone and ignores `alignment == "center"`,
  so "This book may be cited as" (the wider of its two lines, and not the
  last) is justified to 220 pt with 21 pt word gaps. Then
  `LineForLineBlock.draw` calls `setWordSpace` only on justified lines and
  never resets it; the PDF word-space operator persists across text objects
  until the block's `restoreState`, so "2 G & G 739 (2d)", planned
  unjustified, inherits the 21 pt gaps. The same leak hits the last line of
  every justified paragraph in the book. `PlacedBlock.align` is also
  ignored by `LineForLineBlock`, so centred lines sit at their measured x
  times the wrong scale.
- *11 lines against 12.* The title heading is sized to its box width at the
  doubled scale (458 pt), hits the heading ceiling, and wraps to four lines
  at the real measure ("CONSTITUTIONAL LAW OF / GHANA"). Headings are kept
  out of line-for-line setting by a guard even though the geometry carries
  the title's three line boxes. The photograph's "12" is an artefact of
  `fidelity.measure_image`: the dark page edges and show-through are
  counted as ink rows; the photograph has ten text lines.

**Smallest fixes (not implemented):**

1. `page_facsimile._layout_pass` (and `_running_header`, which takes the
   same values): when the metrics come from boxes and the page's widest
   body-paragraph box is well under the book's column (say below 0.6 of
   `metrics.body_width_units`), use the book's `body_width_units` and
   `body_left_units`. Test: a draft of a dozen normal pages plus the sheet-1
   fixture; assert the first block's top ≈ 0.254 of the page, the imprint
   ≈ 0.89, no squeeze, title on three lines. Fixes (a), most of (b), and (c).
2. `page_facsimile._printed_block`: no justify flag for a block whose
   alignment is centre or right. Test: a centred two-line item yields no
   `PlacedLine.justify`.
3. `complete_book_export.LineForLineBlock.draw`: reset word space and
   horizontal scale on every line that is not spread (or save and restore
   state per line). Test: a justified first line and plain second line; the
   second text object carries `0 Tw`.
4. Optional: let headings with line boxes through the line-for-line guard.

### 1.2 The Word file (four pages the owner opened)

Two systematic faults, both in the Word writer, visible on every page the
owner showed ("the", "together", "lows:", "sence", "ie," and "two" alone on a
line; "three … of" spread across the measure; "This book may be cited as"
spread on the title page).

- **Tail words dropped onto their own line.** The writer sets every printed
  line's runs and ends it with a manual line break (`add_break()`), so the
  paragraph reads line for line. It never checks that the line fits Word's
  text width. The PDF side squeezes a long line; Word cannot, so a line that
  Word's Times New Roman sets a hair wider than the exporter measured wraps
  its last word before the break.
- **Lines stretched to the full width.** Word justifies a line that ends in
  a manual break unless the document carries the compatibility setting
  `w:doNotExpandShiftReturn`. The writer never emits it; nothing in
  `docx_apparatus.py` names it.

**Smallest fixes:** write the compatibility setting into `settings.xml`
beside the hyphenation and ligature settings already there; before writing a
printed block, measure each line with the same measurer the PDF uses and
reduce the block's size or condense its character spacing until every line
fits with a margin. One test builds a page with a long printed line and
asserts the XML carries the flag and the block was sized to fit.

The title page, the copyright page and the index pages in the Word file set
correctly. The page count changing in Word's status bar is Word still
paginating, not a fault.

### 1.3 Why no download since noon on 2026-10-22

Separate from the formatting: the Modal worker is cut off at thirty minutes
while scoring, and the record that tells the page where the files are is
written last (EL-176). Every Prepare of the sourcebook since 2026-10-22
morning ended that way, including the two started this morning. The fix is
written and tested on `fix/prepare-record-before-scores`, uncommitted. And
282 of the book's 1,104 pages were never read: every failure is OpenAI
"insufficient_quota", last tried 18:52 GMT on 2026-10-22. They enter the
book as marked gaps.

---

## 2. What MDCS does and does not do, against the publishing checklist

The audit agent checked every item in code before counting it. Modules in
play: `mdcs/vlm.py` (reading), `mdcs/layout.py` (schema),
`mdcs/complete_book.py` and `mdcs/complete_book_export.py` (assembly and
typesetting), `mdcs/page_facsimile.py` and `mdcs/line_geometry.py`
(line-for-line), `mdcs/fidelity.py` (scores), `mdcs/cloud/store_adapter.py`
(prepare, review ledger), `mdcs/cloud/db.py` and `schema.sql`.

| # | Area | Status | What exists / what is missing |
|---|---|---|---|
| 1 | Character styles | Partly | Bold, italic, bold italic read and set; Ɛ Ɔ ŋ named in the prompt, NFC normalised, font coverage checked glyph by glyph; superscripts kept. No underline, strikethrough, small caps or subscript in the schema. |
| 2 | Paragraph styles | Partly | Four heading roles reduced to two Word levels; left/centre/right/justify; first-line indent; verse, lists, block quotes; hanging indent only on index pages. No drop caps. |
| 3 | Text flow | Partly, strong | Line for line from measured lines; hyphen rebuilt; cut-off and occlusion flagged; overflow squeezed. Dashes only a prompt instruction; no overlap check. |
| 4 | Page layout | Partly | Folios as printed with roman repair; running heads; blanks kept; footnotes real in Word, at the foot in PDF; contents rebuilt with links. Page is 6.75 in × photo aspect, not a trim size; no gutter, no recto starts (`start_on_recto` exists, unused), no columns. |
| 5 | Complex content | Not | No figure, image, table or equation block kind; only the cover photograph is placed; PDF footnote calls not linked. |
| 6 | Book structure | Partly | Cover, title, copyright, contents, index, endnotes, blank detected; manual type override. No half title, dedication, preface, appendix or bibliography types. |
| 7 | Integrity | Partly, strong | ⟦unclear⟧ → [...]; no invention rules; repeated photographs left out; continuity notices; case titles and "v." lines repaired; reading and correction stored apart. A correction keeps only `corrected_at`, no editor, and overwrites the last. |
| 8 | Consistency | Partly | One face and size; contents linked to set headings. No cross-reference linking, no consistency report. |
| 9 | Metadata | Partly | Title, edition, volume, people, publisher, year read from the title page; title/author/subject embedded. No ISBN, rights, date or language fields; language hard-coded en-GB; PDF author falls back to "MDCS E-Book Studio"; a generated edition notice. |
| 10 | Export quality | Partly | Real text, Liberation Serif subsets embedded, outline, internal links. No EPUB, no reopen-and-check of the exported file, no text round-trip, no page-count check. |
| 11 | Print readiness | Not | No trim size, bleed, ICC, PDF/X or cover spread. |
| 12 | Accessibility | Partly, weak | Word headings and language tag. PDF untagged, no /Lang, no alt text, no PDF/UA. |
| 13 | Rights and security | Partly | Sign-in gate, owner scoping, row-level security, signed links. No rights record, no publication status; private only when `MDCS_REQUIRE_AUTH` is set. |
| 14 | Quality gate | Partly | Notice ledger by weight, sign-off tick, `-draft` names, 0–100 fidelity per page with structure counts. No stored outcome; the tick lives in the browser session; fidelity plays no part in sign-off; nothing validates the file. |
| 15 | Cost and providers | Partly | OpenAI default with Claude and Gemini failover; rates for two OpenAI models only; token usage returned by the worker but not stored per page; the only free reader is legacy Tesseract, unused. |

**Ten most valuable missing pieces, ranked for a publisher** (module where
each would live): a stored publication gate (`mdcs/quality_gate.py`, a
column on `mdcs_books`, hooked into `review_of` and `prepare_and_store`);
figures and tables as block kinds (`layout.BlockKind`, the prompt,
`page_facsimile`, the exporter); checking the exported file (a new
`export_check.py` called from `prepare_and_store`); an editable metadata
record with no invented fallbacks (`book_identity.py`, `mdcs_books`, the
two property writers); EPUB 3 export (`complete_book_epub.py`); a correction
audit trail (`mdcs_page_revisions`); a print-ready PDF (trim, mirrored
margins, recto starts, PDF/X, cover spread); accessibility (tagged PDF needs
a post-process or another engine; /Lang from `mdcs_books.language`); more
character styles; per-page cost stored and a free local reader as a `vlm.py`
provider.

---

## 3. Reading cheaper

### 3.1 What today's read costs, and why

`gpt-5.6-terra` is $2 in / $12 out per million tokens
(platform.openai.com/docs/models/gpt-5.6-terra). OpenAI tokenises images as
32 px patches × 1.2: `detail: high` caps at 3,000 tokens ($0.031 a page);
`detail: original` on a 2,000 × 2,800 photograph is about 6,650 tokens
($0.038). The measured $0.037 matches `original`. Dropping to `high` saves
about a fifth on terra alone, at a legibility risk worth one test.

### 3.2 Hosted options, ranked (per page = image tokens + 400 prompt in, 2,000 out; USD; sources on each vendor's pricing page, read 2026-10-23)

| Provider / model | $ per 1,000 pages | 1,104-page book | Notes |
|---|---|---|---|
| Alibaba qwen-vl-ocr | 0.53 | 0.58 | OCR-tuned, plain text; Singapore region; formatting JSON doubtful |
| OpenAI gpt-6-luna, Batch/Flex | 0.67 | 0.74 | nano class; untested on dense formatting |
| Claude Haiku 5.5, Batch | 0.76 | 0.84 | strong structured JSON; 28 px patches, cap 4,784 tokens |
| OpenAI gpt-6-luna, standard | 1.34 | 1.48 | |
| Claude Haiku 5.5, standard | 1.52 | 1.68 | 1,000 RPM once past the Evaluation tier |
| Gemini 3.1 Flash-Lite, Batch | 1.69 | 1.87 | fixed 1,120 tokens per image |
| DeepInfra Qwen3-VL-235B | 2.14 | 2.36 | best open-weight document VLM, hosted |
| **Gemini 3.8 Flash, Batch/Flex** | **4.32** | **4.77** | flagship Flash; Flex keeps the synchronous call shape |
| Gemini 3.8 Flash, standard | 8.64 | 9.54 | price doubles on 2027-01-01 |
| Claude Sonnet 5.5, Batch | 15.18 | 16.76 | terra class or better on formatting |
| gpt-5.6-terra, Batch/Flex | 15.40 | 17.00 | today's quality, no prompt change |
| **gpt-5.6-terra, standard** | **30.80** | **34.00** | today (38 per 1,000 at `original` detail) |
| Claude Sonnet 5.5, standard | 30.37 | 33.53 | |
| Claude Opus 5.5 | 60.74 | 67.05 | 30.37 on Batch |

Document-AI services per 1,000 pages: Mistral OCR 4.1 $4 (markdown in
reading order; bold/italic undocumented); Google Document AI OCR $1.50 plus
$6 for the font-style add-on, Layout Parser $10; Azure Read about $1.50,
Layout $10, font add-on $6; AWS Textract $1.50 (no emphasis); LlamaParse Fast
$1.25 with 10,000 free credits a month; Reducto $10; Unstructured $15. None
returns MDCS's schema (uncertain-word markers, columns, footnotes as JSON);
they can serve as a first pass or as a text hint beside the image.

Limits that matter for 1,104 pages in an hour (about 19 requests a minute):
OpenAI's Build tier ($5 bought) allows 5,000 RPM; Gemini Tier 1's binding
limit is a $10 spend cap per rolling ten minutes (fine for Flash-Lite, pace a
3.8 Flash book over fifteen minutes); Anthropic allows 1,000 RPM after the
Evaluation tier. Gemini's free tier is about 20 requests a day for 3.8 Flash
(*unverified*), useless for books.

Prepaid mechanics: OpenAI minimum $5, refuses with `insufficient_quota` at
zero (the 282 failed pages); Gemini minimum $5, HTTP 402 at zero; Anthropic
prepaid, refuses at zero; Alibaba gives 1M free tokens per model for 90 days
in Singapore, about 200 pages. Free allowances that cover a book: LlamaParse
10,000 credits a month, Unstructured 10,000 pages once, Reducto $150 once,
Google Document AI 1,000 pages a month.

### 3.3 Open-source readers (OmniDocBench v1.6 "Overall" from the benchmark README, read 2026-10-23; the benchmark does not score bold/italic)

Four open-weight models under 1.3B parameters now beat Gemini 3 Pro (92.91)
and GPT-5.2 (86.59): TeleOCR 96.91, OvisOCR2 96.47, PaddleOCR-VL-1.6 96.34,
MinerU2.5-Pro 95.75.

| Model | Score | Output | Geometry | Emphasis | Licence | Notes |
|---|---|---|---|---|---|---|
| PaddleOCR-VL-1.6 (0.9B) | 96.34 | Markdown + JSON with title, paragraph, footnote, header/footer, table labels, reading order, column merge | block rect/quad/poly; "spotting" task gives line boxes | undocumented | Apache-2.0 | 109 languages claimed, list unpublished; released 2026-05-28; 91.5k stars |
| MinerU 4.0 + 2.5-Pro (1.2B) | 95.75 | Markdown, HTML, DOCX, EPUB, PDF, content list with bbox; re-lays a PDF into original block positions | block | undocumented | Apache-based "MinerU Open Source License" since 2026-04-18 | hybrid backend with effort levels; pushed 2026-10-23; 82.3k stars |
| GLM-OCR (0.9B) | 95.22 | Markdown + JSON | block | undocumented | MIT | fastest measured; fine-tuning guide |
| OvisOCR2 / TeleOCR | 96.47 / 96.91 | Markdown only | none | undocumented | Apache-2.0 | weeks old; no throughput published |
| Marker + Surya 2 | 78.44 | HTML/JSON block tree with `<i>`, `<b>`, superscripts, footnotes, headers | per-line bbox, polygon, confidence | **documented** | code Apache; weights OpenRAIL-M, free under $5M revenue | OCR-error detector; built-in escalation to a paid model; Modal example; pushed 2026-10-22 |
| olmOCR 2 (7B) | 85.74 | clean Markdown, strips headers and footers | none | undocumented | Apache-2.0 | loses folios; slowing |
| DeepSeek-OCR 2, dots.ocr, MonkeyOCR | 90.25, 90.77, 88.57 | Markdown / JSON | block | undocumented | MIT / MIT / Apache | |
| Tesseract 5 | — | hOCR, ALTO | word and line boxes | none (LSTM has no font detection) | Apache-2.0 | no Akan, Twi or Ga training data |
| Kraken | — | ALTO, PAGE with baselines | line | none | Apache-2.0 | trainable |

Modal GPU prices per second (modal.com/pricing): T4 $0.000164, L4
$0.000222, A10 $0.000306, A100-80GB $0.000694, H100 $0.001097; CPU
$0.0000131 per core-second; the Starter plan carries $30 of credit a month.
Cost per 1,000 pages on an A100 at measured throughput (PDF rate / photo
rate): PaddleOCR-VL $0.55 / $1.95; MinerU2.5-Pro $0.72 / $4.20; GLM-OCR
$0.41 / $1.13. Against $37 today: 18–90× cheaper, before Modal's credit.

Two gaps MDCS must measure itself before trusting any of them: word-level
bold and italic (documented only in the Datalab stack), and Ɛ/E, Ɔ/O, ŋ/n
(no candidate names a Ghanaian language). MDCS already holds a corpus of
pages read by the paid model with emphasis marked; that is training data for
a small line-crop emphasis classifier if the open reader lacks it.

### 3.4 The recommended design: free first pass, paid only where needed

Published evidence for the pattern: Marker escalates garbled pages and
low-confidence tables to a paid model; Surya ships an OCR-error detector;
MinerU's hybrid backend trades 0.13 benchmark points for 35–220 % speed; a
May 2026 production paper (arXiv 2605.18818) routes 4 % of pages to Claude
and cuts cost about tenfold.

For MDCS: Surya (or PP-OCRv5) line detection for geometry, PaddleOCR-VL-1.6
for text and structure, on a Modal A100, aligned by box overlap to rebuild
line breaks; route a page to the paid model when line or layout confidence
is low, when two local readers disagree beyond a threshold, when a table or
footnote block is detected, when the dictionary miss rate on Twi/Ewe/Ga
words is high, or when detected and recognised line counts differ. At 10 %
escalation a 1,104-page book costs about $0.60 local plus $4 paid.

Three steps, cheapest first, each needing the owner's yes to the money:

1. **Now, hosted:** switch the cloud reader to Gemini 3.8 Flash on Flex (or
   Batch) after a 30-page side-by-side against terra on italics, footnotes
   and a two-column page. $4.77 a book instead of $34. Fallback at today's
   quality: terra on Batch/Flex, $17, no prompt change.
2. **Next, two-pass hosted:** Haiku 5.5 Batch for every page, the flagged
   15 % re-read on 3.8 Flash or terra Batch. About $3 a book.
3. **Then, local:** the open reader on Modal for every page, paid reads
   only for routed pages. Under $5 a book, falling as routing improves.

---

## 4. What the market does

### 4.1 The sixteen free tools, verified

None produces a typeset Word or PDF that matches the original line for line.
Twelve give an invisible text layer behind the scan or reflowed text; FileFlow
and EVB Viewer give a reflowed DOCX. Two names are parked domains (PanPDF,
Parafree). Canva has no OCR of scanned PDFs (Grab Text is Pro-only and for
images). The tools that could take 1,100 pages at no cost run in the browser
or offline (PDF24, EVB Viewer desktop, BentoPDF, Stayput, OpenDocScan;
TaimurTools at five runs a day) and give only a searchable PDF.

| Tool | Output | Limits | Where the file goes | Worth copying |
|---|---|---|---|---|
| PDF24 OCR | searchable PDF or PDF/A, deskewed, joined | none stated | upload (DE), deleted in 1 h; Tesseract-like | PDF/A + deskew + join in one pass |
| Google Docs OCR | reflowed Doc; keeps bold/italic/line breaks, loses lists, tables, columns, footnotes | 2 MB | upload | the honest statement of what survives |
| Adobe Acrobat online | editable DOCX; footnotes, headers, columns "in most cases" | daily cap; Pro $19.99/mo | upload | footnote and header reconstruction |
| EVB Viewer | searchable PDF, DOCX in columns | browser 16 MB; desktop unlimited | offline; Tesseract best; MIT; MCP server | scan clean-up (deskew, despeckle, binarise, split spreads) and an agent surface |
| FileFlow | DOCX from reviewed text | 500 pages a job, 20 a recognition | in-browser | photograph beside recognised text with correction; refuses a stale export after a page changes |
| Stayput, TaimurTools, BentoPDF, OpenDocScan | searchable PDF | device memory; 5 runs/day (Taimur) | in-browser Tesseract.js / WASM | live "no upload" counter; camera-page straightening |
| PDFella, OnlineOCR.cc, FormsPal, OCR.space | searchable PDF / DOCX / XLSX | 100 MB; 20 pages a task; 10 pages a file, 20 a day; 3 PDF pages free API | upload | table-aware OCR; word-coordinate API |

### 4.2 The professional comparators

| Product | What it does | Side-by-side | Line fidelity | Price |
|---|---|---|---|---|
| ABBYY FineReader PDF 16 | DOCX "Exact copy" with "Keep line breaks and hyphens"; Verify Text steps through low-confidence characters | image, text and zoom panes; click a word to see it | nearest cousin, but per-document desktop work; exact copy is positioned text boxes | $99/yr; Mac $69/yr; Hot Folder 5,000 pages/month |
| Transkribus | line is the atomic unit; PAGE XML, ALTO, TEI, DOCX; Text-Image Matching aligns an existing transcription to the lines | image beside the line being edited | native line fidelity in the transcription, not in a typeset edition | 1 credit a page; Scholar €99/yr for 900; 1,100 pages ≈ 1,375 credits |
| Acrobat Pro | searchable image, exact, editable; suspects loop | suspects | no | $239.88/yr |
| Internet Archive | Tesseract since 2020; hOCR with word confidence, chOCR, text PDF, EPUB, auto-detected printed folios as JSON | image with text layer | no | free |
| HathiTrust | one TIFF/JP2 per page plus one UTF-8 text file per page; coordinate OCR optional | | no | |
| Mathpix | DOCX and LaTeX; "line breaks and alignment preserved"; page breaks | none | the only commercial API advertising line-break preservation | from $0.002 an image |
| Infinite Library Bindery (2026) | scan to editable manuscript, original kept beside for checking, re-typeset to a new trim | yes | deliberately discards the original layout | free to start |
| Distributed Proofreaders | keeps line breaks during proofing only, to compare with the image, then rewraps | the classic model | no | free |

### 4.3 What nobody else does, and what everybody does

**Only MDCS:** a finished typeset edition rather than a searchable scan or a
transcription; line-for-line and page-for-page fidelity as the promise, with
the folio where printed; photographs as the native input for whole books;
the photograph beside the *typeset* page, not beside raw OCR text; 700 to
2,000 pages as one job.

**Everybody else, not MDCS:** a searchable PDF or PDF/A with the photograph
kept and an invisible text layer; word and line boxes with confidence in a
standard file (hOCR, ALTO, PAGE); low-confidence highlighting and a verify
loop; scan clean-up before recognition; a plain per-tool statement of where
the file goes; skipping pages already read and refusing a stale export;
printed folios detected as data; TXT, hOCR, ALTO, TEI and EPUB exports;
aligning an existing transcription to the images; an API or MCP surface.

### 4.4 Formats the Ghanaian and African market already ingests

Laws.Africa digitises legislation into Akoma Ntoso XML and publishes HTML,
EPUB and print PDF through Indigo, keeping the scanned gazette as the linked
source document; Gazettes.Africa lists Ghana; GhaLII publishes judgments,
legislation and gazettes with the Judicial Service and an offline Pocket
Law. The Attorney-General urged the Council for Law Reporting to go fully
digital on 2022-03-14; the Ghana Law Reports are sold through LexisNexis
South Africa; DennisLaw, Judy Legal and DataCenta are the commercial
databases. No source describes anyone digitising the printed GLR volumes
page-faithfully (*unverified gap*; a market MDCS could own). Libraries and
archives (HathiTrust, Internet Archive, the British Library's Endangered
Archives Programme, which funded PRAAD Tamale and the Nzema judicial
records) expect TIFF masters, per-page UTF-8 text, hOCR or ALTO, and PDF/A.
UGSpace runs DSpace; no published standard found.

So beside the typeset DOCX and PDF, MDCS should be able to hand a library
the photographs as masters plus per-page text, hOCR or ALTO and PDF/A, and
hand a legal publisher the source-scan PDF plus structured text ready for
HTML or Akoma Ntoso.

---

## 5. The quality gate and the export stack

### 5.1 Engines (sources: each project's docs, read 2026-10-23)

MDCS already does the hard part: ReportLab draws every measured line at an
exact baseline with word-space and horizontal-scale justification, embeds
TrueType subsets and verifies glyph coverage. What it cannot do: tagged PDF
(ReportLab Plus only, £1,728/yr), PDF/A, PDF/X. Options: fpdf2 (LGPL,
`text(x, y)` per baseline, PDF/A-1B to 4F enforced at construction, no
tagging yet); Typst (Apache, tagged by default, PDF/A and PDF/UA-1,
`pip install typst`, a 34 MB wheel, a `.typ` with `place()` per line);
WeasyPrint (BSD, every PDF/A, UA and X variant, "not guaranteed valid");
Ghostscript as a post-process (AGPL, PDF/A level b only, aborts on
non-compliance); Prince (proprietary, from about $2,000/yr server). Keep
ReportLab for the page-exact PDF and add a conformance path by Ghostscript
or an fpdf2 port for archival exports; spike Typst, do not rewrite.

EPUB: EbookLib is AGPL (a licence decision), pandoc and calibre are GPL
subprocesses; writing the EPUB 3 package directly with `zipfile` and `lxml`,
one XHTML per source page with `epub:type="pagebreak"` carrying the printed
folio, is small and avoids AGPL.

### 5.2 Validators

veraPDF (PDF/A 1a–4f and PDF/UA-1/2; Java; `verapdf -f 2u --format json`);
pikepdf `check_pdf_syntax()` in-process (MPL); qpdf `--check`; pdfcpu
validate (structure only); poppler `pdffonts` (embedded and ToUnicode
columns) and `pdftotext`; EPUBCheck 5.4.0 (Java); Ace by DAISY 1.4.6 (Node
20 and Chromium); LibreOffice headless `--convert-to pdf` as a Word
round-trip; jiwer 4.0.0 and dinglehopper 0.11.0 for CER and WER. JHOVE is
not fit for this. Java, Node and Chromium belong in one separate Modal
"validation" image.

### 5.3 Platform specifications (read 2026-10-23)

- **Amazon KDP:** page size equals trim (plus 0.125 in width and 0.25 in
  height with bleed); bleed 0.125 in; all fonts embedded, preferably fully;
  images 300 DPI; text at least 7 pt; remove crop marks, bookmarks,
  annotations and metadata; no encryption; up to 650 MB. E-book as EPUB,
  KPF or DOCX, checked in Kindle Previewer.
- **IngramSpark:** PDF/X-1a:2001 or PDF/X-3:2002; every font embedded or the
  file is rejected; 0.125 in bleed on three edges; 0.5 in safety; 300 ppi;
  grayscale for black-and-white, CMYK under 240 % ink; one PDF, no spreads;
  EPUB passed through EpubCheck, under 100 MB.
- **Apple Books:** must pass the latest EPUBCheck; EPUB 3.3; TOC mandatory.
- **Google Play Books:** PDF accepted (bookmarks become the TOC) or EPUB
  validated by EpubCheck with a cover image.

### 5.4 Gate design

Three outcomes, derived from per-page and per-file results, never set by
hand; a re-read or a re-export invalidates them. Results persist as a
`QualityReport` JSON per export with tool versions and timestamps.

- **Processing:** any page unread, any export missing, any check not run.
- **Review Required:** every export exists and parses, but a warning stands
  or a page is below threshold. The reviewer sees the page, the photograph
  and the note.
- **Ready to Publish:** every hard check passes and every page meets the
  soft thresholds, with a saved sign-off recording who and when.

| Check | Tool | Hard fail | Soft | Effort |
|---|---|---|---|---|
| PDF syntax | pikepdf; optional qpdf | any issue | | 0.5 d |
| Fonts embedded and Unicode-mapped | pikepdf font dicts or pdffonts | any not embedded or no ToUnicode | subset vs full | 1 d |
| Page size and count | pypdf MediaBox = trim ±0.5 pt; count = photographs (owner rule 2026-10-21) | off-size or count mismatch | odd count | 0.5 d |
| KDP forbidden content | pikepdf: no annotations, encryption, JavaScript; print variant without outline, e-book with | encrypted or annotated | | 1 d |
| Searchable text | pdftotext per page; CER vs reading after NFC | > 2 % | 0.5–2 % | 1 d |
| Round-trip OCR | Tesseract on a 300-dpi render; CER vs reading | > 10 % | 3–10 % | 2 d |
| Line fidelity | existing `fidelity.py` plus per-line baseline deltas from `line_geometry.py` | line count off by 2 or score < 50 | 50–85, or a line more than 0.4 pitch off | 1–2 d |
| Visual diff | SSIM on deskewed, binarised page vs render, relative to the book median | advisory | 2 MAD below median | 1 d |
| DOCX | zip + lxml sanity; LibreOffice round-trip page and line counts vs the PDF | fails to open or page count differs | line count differs on ≤ 2 % of pages | 2 d |
| EPUB | EPUBCheck 0 errors; Ace 0 violations; accessibility metadata; pagebreaks = folios | EPUBCheck error | Ace moderate | 3 d incl. generator |
| PDF/A (archive) | veraPDF after Ghostscript or fpdf2 | non-compliant | | 3–5 d |
| PDF/X-1a (print) | Ghostscript + OutputIntent; pikepdf checks it | missing OutputIntent, RGB in a B&W book | | 3 d, or target KDP only |
| Metadata | title, author, language, ISBN if print; PDF Info + XMP; EPUB dc:* | missing title or language | missing ISBN | 0.5 d |

About three to four engineer-weeks for a credible "Ready to Publish" against
KDP, Google Play and Apple, with PDF/X-1a for IngramSpark later. Practice
borrowed from: EPUB Accessibility 1.1 (W3C), PDF/UA-2 (ISO 14289-2:2024),
PKP's OMP production stage (formats "Awaiting Approval" → approve →
schedule), Getty's Quire (EPUBCheck and PDF accessibility before "Final
Pages").

---

## 6. The plan, in order

Each step is a feature branch with tests, left uncommitted for the owner's
"commit", merged by the owner, Modal redeployed from a clean export.

1. **Unblock the download (today).** Commit `fix/prepare-record-before-scores`
   (EL-176) and redeploy; or the hand-written record for the stored files
   with the owner's explicit yes. No money.
2. **Fix the five exporter defects (§1).** PDF: page scale from the book's
   column on short-line pages; justify flag honours centre and right; word
   space reset per line. Word: `doNotExpandShiftReturn`; printed lines fitted
   to Word's width. About two days with tests. Bump `FINISHED_BOOK_VERSION`.
   No money.
3. **Fill the 282 gaps and cut the read price (§3).** The owner adds credit
   where chosen. Cheapest path: $5 on Gemini, a 30-page side-by-side of 3.8
   Flash Flex against terra, then re-read the 282 pages on the winner (about
   $1.20 on Flash, about $10 on terra). Store token usage and cost per page
   while touching the worker.
4. **Add what everybody has (§4.3), cheapest first.** Searchable PDF/A with
   the photographs and an invisible text layer from the readings; hOCR or
   ALTO from the measured lines; per-page TXT; EPUB 3 written directly.
   About a week.
5. **Build the gate (§5.4).** Export checks first (syntax, fonts, size,
   count, searchable text), then the stored three-state outcome with a
   saved sign-off, then DOCX round-trip, EPUB validation, PDF/A. Three to
   four weeks.
6. **Free local reading (§3.4).** PaddleOCR-VL-1.6 plus Surya on a Modal
   A100 behind a `vlm.py` provider; measure bold/italic and Ɛ Ɔ ŋ on 50 MDCS
   pages; route by confidence. Two to three weeks; GPU time cents per book;
   Modal's $30 monthly credit covers the trials.
7. **Later:** figures and tables as block kinds; metadata record; correction
   audit trail; print-ready PDF/X and cover spread; tagged PDF.

Decisions only the owner can make: money on any provider (every amount above
is stated so a plain yes can be given); the AGPL question for Ghostscript and
EbookLib (the repository already records the same decision for PyMuPDF); the
OpenRAIL-M licence if the Datalab weights are used.

---

## 7. Sources

Audit and diagnosis: this repository at `origin/main` `fcf2ee1` and the
working tree; the sourcebook's page 1 reading, geometry and fidelity rows
read from the database on 2026-10-23; local render and photograph kept in
the session scratchpad.

Prices: platform.openai.com/docs/pricing and /docs/models/gpt-5.6-terra;
ai.google.dev/gemini-api/docs/pricing (page dated 2026-10-22) and
/docs/flex-inference; docs.anthropic.com/en/docs/about-claude/pricing and
/en/api/rate-limits; docs.mistral.ai/inference/pricing;
api-docs.deepseek.com/quick_start/pricing; alibabacloud.com/help/en/
model-studio/model-pricing; deepinfra.com/pricing; console.groq.com/docs/
models; docs.x.ai/developers/pricing; cloud.google.com/document-ai/pricing;
prices.azure.com retail API; aws.amazon.com/textract/pricing;
developers.llamaindex.ai/llamaparse/general/pricing; reducto.ai/pricing;
unstructured.io/pricing; chunkr.ai/pricing.

Open readers: github.com/opendatalab/OmniDocBench (v1.6 leaderboard);
huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6 and paddleocr.ai docs; arXiv
2601.21957, 2509.22186, 2603.10910, 2603.13398, 2605.18818; MinerU changelog
and output docs (opendatalab.github.io/MinerU); huggingface.co/zai-org/
GLM-OCR; huggingface.co/ATH-MaaS/OvisOCR2; huggingface.co/XingChen-AGI/
TeleOCR; github.com/datalab-to/marker and /surya and /chandra; Docling and
granite-docling cards; olmOCR, dots.ocr, MonkeyOCR READMEs; DeepSeek-OCR-2
card; tessdata_best listing; pypi.org/pypi/kraken; modal.com/pricing.

Tools and comparators: tools.pdf24.org; support.google.com/drive/answer/
176692; adobe.com/acrobat/online; taimurtools.com; github.com/evb0110/
evb-viewer; pdfella.com; stayput.dev; bentopdf.com; opendocscan.com;
fileflow-tools.com; onlineocr.cc; formspal.com/ocr; ocr.space;
pdf.abbyy.com/pricing and help.abbyy.com FineReader 16 guide;
transkribus.org/pricing and help.transkribus.org; adobe.com/acrobat/pricing;
tungstenautomation.com/products/omnipage; irislink.com;
archive.org/developers/ocr.html; hathitrust.org technical requirements;
mathpix.com/pricing and changelog; infinitelibrary.ai; pgdp.net;
docs.laws.africa; laws.africa/open-law-technology; gazettes.africa/about;
ghalii.org/about; graphic.com.gh (2022-03-14 report); nyulawglobal.org/
globalex/ghana1.html; eap.bl.uk/project/EAP541 and EAP722; loc.gov/standards/
alto.

Stack and gate: docs.reportlab.com/pdf-accessibility and reportlab.com/
pricing; py-pdf.github.io/fpdf2/pdfa.html; typst.app/docs/reference/pdf and
pypi.org/project/typst; doc.courtbouillon.org/weasyprint; ghostscript.
readthedocs.io VectorDevices; princexml.com/doc/prince-output and /purchase;
docs.verapdf.org/cli/validation; qpdf.readthedocs.io; pikepdf.readthedocs.io;
pdfcpu.io/core/validate; github.com/w3c/epubcheck; daisy.github.io/ace;
learn.microsoft.com Open XML validation; help.libreoffice.org start
parameters; pypi.org/project/jiwer; github.com/qurator-spk/dinglehopper;
kdp.amazon.com help G202145060, G201834180, G200634390; ingramspark.com
file-creation-guide.pdf and help article 5281134605709; itunespartner.apple.
com/books/support/9-prepare-book; support.google.com/books/partner/answer/
3424254; w3.org/TR/epub-a11y-11; iso.org/standard/82278.html;
docs.pkp.sfu.ca/learning-omp/en/production; quire.getty.edu/docs-v1;
ocr-d.de/en/spec/ocrd_eval; scikit-image SSIM docs; archive.org hOCR docs;
emop.tamu.edu AAAI 2015 paper.
