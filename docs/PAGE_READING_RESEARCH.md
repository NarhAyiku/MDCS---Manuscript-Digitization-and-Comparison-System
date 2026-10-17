# Page-reading research: how the AI readers read a page, and what MDCS copies (2026-10-17)

Written after the demo to the University of Ghana library team (notes in §1).
The owner's instruction: find out how ChatGPT, Gemini, Claude and the strongest
open readers would read a book page, put the same page through them and record
the output, and copy the mechanics that make the result precise — same letters
as the original, paragraphs that run across pages kept whole, type and emphasis
as printed.

Four research agents gathered the outside evidence with Agent Reach (Exa search,
Jina reader, GitHub); their full reports with every URL are summarised in §3–§6.
The empirical half (§2) was run from this repository with
`scripts/mdcs_reader_probe.py`; every raw output is kept under
`manuscript_project/evaluation/reader_probe/` (local, not in git). Findings are
as reported; URLs are the sources relied on.

## 1. The meeting notes against the code

| Said at the demo | What is true in the repository today |
|---|---|
| "Incorrect API key provided" because the key had been removed | The live service holds a Google key under `OPENAI_API_KEY`; `select_vlm_provider` picks OpenAI whenever that variable is set, so OpenAI rejected a Google key. Fixed on PR #52 (`fix/key-belongs-to-its-service`, EL-162), open and mergeable, not yet merged. |
| "Runs open source and in-house, not relying on Claude, OpenAI or Gemini" | Not true. Every page is read by OpenAI by default with Claude and Gemini as failover (`mdcs/vlm.py`, README §configuration). Tesseract exists only as a legacy local path; nothing writes it any more. Of the 1,435 stored page readings in the local project, 1,254 are `gpt-5.6-terra`, 124 `gpt-5.6-sol`, 49 `claude-opus-5`, and 8 are Tesseract readings left from before the AI switch (batch-0010 pages 0108 and 0341–0346, batch-0014 page 0001; confidence 37–50; the text is gibberish and was never re-read). On 2026-10-17 the Gemini key answered `402 RESOURCE_EXHAUSTED` (prepaid credits depleted), so the configured failover is dead. §7 says what would make the in-house claim true. |
| "Converts manuscripts to black and white so AI can extract words" | The AI readers receive a straightened natural-colour photograph. Grayscale, adaptive and Otsu thresholds exist only in the legacy local-OCR path (`core.py`). The literature below says to keep it that way: binarisation helps classical OCR a little and can hurt vision models. |
| "Errors will point to the specific problem" | True for the framework and connection errors since EL-155, and for the key error once PR #52 merges (it names the variable to move, never the key). Upload failures still need the same treatment (§7, item 13). |
| Newspapers on film → PDF → OCR that "misses text" | Intake renders every PDF page to a 300 dpi image and reads from pixels, ignoring any existing text layer, which is right for re-reading bad OCR. But the schema knows six block kinds built for a book page (running header, page number, body paragraph, special passage, footnote, overlay fragment); nothing for a headline, column, caption, article or continuation. No two-up frame splitting, no polarity handling, no ALTO/METS, no issue-level metadata. §5 lists what a newspaper pipeline must add. |
| "Would UGSpace content be retrievable via ChatGPT?" | Yes, to the extent it is indexed by Bing and Google: UGSpace (DSpace 9.3) is already crawlable, and nothing AI-specific is needed. One defect found on their side. §6. |

## 2. The probe: the same page through every reader

**Method.** Four pages from the owner's own book, chosen for difficulty, sent as
3072 px JPEGs: a cropped phone photograph with a human-corrected reading
(`page-0001`, 576×1280, the only page with any human reference), a clean dense
prose page (`b0010-0010`, 545 words), a paste-up page of text strips on acetate
over a wood table with italic terms (`b0007-0003`), and a two-column
"name : description" list page under acetate with a hand shadow (`b0014-0001`).
Readers: `gpt-5.6-terra` (MDCS default), `gpt-5.6-sol` (MDCS accurate), `gpt-6-sol`
(newest on the key), local Tesseract 5.5.3, and the reading MDCS had stored.
Two prompts per model: *naive* ("Transcribe this page exactly as printed", what a
person types into ChatGPT) and *mdcs* (the production `EXTRACTION_INSTRUCTIONS`
asking for plain text with printed line breaks and `<i>`/`<b>` marks). Reasoning
effort medium, `detail: high`, 16k output tokens.

**Not run, and why.** Gemini (`402`, prepaid credits depleted). Claude (no
`ANTHROPIC_API_KEY` in the local `.env`; the live service has used Claude for 49
pages). ChatGPT the product (its `*-chat-latest` models are not on this key, and
per §3 the consumer app reads PDFs from the text layer only, so a scan uploaded
as a PDF is never looked at; image uploads use the same models probed here).

**Results** (characters exclude whitespace; CER/WER only where a human reading
exists; latency in seconds).

| Page | Reader · prompt | chars | words | ⟦unclear⟧ | italic | CER vs human | WER | s |
|---|---|---|---|---|---|---|---|---|
| 0001 cropped | human-corrected (reference) | 2508 | 425 | 36 | — | — | — | — |
| | gpt-6-sol · mdcs | 2463 | 432 | 30 | 4 | **0.071** | 0.134 | 20 |
| | gpt-5.6-terra · mdcs | 2412 | 433 | 19 | 4 | 0.104 | 0.174 | 39 |
| | gpt-5.6-sol · mdcs | 2201 | 428 | 1 | 9 | 0.149 | 0.155 | 26 |
| | gpt-5.6-sol · naive | 2371 | 447 | 0 | — | 0.157 | 0.228 | 59 |
| | gpt-5.6-terra · naive | 2315 | 441 | 0 | — | 0.162 | 0.238 | 30 |
| | gpt-6-sol · naive | 2308 | 445 | 0 | — | 0.192 | 0.245 | 24 |
| | Tesseract 5.5.3 | 1502 | 304 | 0 | — | 0.446 | 0.539 | 1 |
| b0010 clean prose | stored (terra, schema) | 2748 | 544 | 0 | — | | | |
| | all three OpenAI · mdcs | 2747 | 545 | 0 | 5 | | | 12–22 |
| | all three OpenAI · naive | 2747–2759 | 543–545 | 0 | — | | | 19–32 |
| | Tesseract 5.5.3 | 2745 | 539 | 0 | — | | | 3 |
| b0007 paste-up, italics | stored (terra, schema) | 1467 | 307 | 0 | — | | | |
| | three OpenAI · mdcs | 1485–1486 | 312 | 0 | 8–9 | | | 14–17 |
| | three OpenAI · naive | 1485–1513 | 312–313 | 0 | — | | | 19–30 |
| | Tesseract 5.5.3 | 283 | 76 | 0 | — | | | 1 |
| b0014 two-column list | stored (**Tesseract**, gibberish) | 1230 | 345 | 0 | — | | | |
| | three OpenAI · mdcs | 1581–1589 | 329–334 | 0–1 | 10 | | | 19–50 |
| | three OpenAI · naive | 1591–1624 | 331–336 | 0 | — | | | 21–58 |
| | Tesseract 5.5.3 | 28 | 9 | 0 | — | | | 1 |

Agreement between the three OpenAI models, as CER between each pair:

| Page | mdcs prompt | naive prompt |
|---|---|---|
| b0010 clean | 0.00 / 0.00 / 0.00 % | 0.09 / 0.30 / 0.40 % |
| b0007 paste-up | 0.06 / 0.22 / 0.28 % | 0.06 / 1.78 / 1.84 % |
| b0014 two-column | 0.68 / 3.88 / 4.54 % | 2.31 / 4.27 / 5.88 % |
| 0001 cropped | 5.4 / 9.7 / 10.2 % | 4.2 / 11.1 / 11.8 % |

**What the probe shows.**

1. **On a clean printed page the letter count is already conserved.** Three
   models and Tesseract land within 0.1% of the same 2,747 characters and agree
   to 0.00% CER under the production prompt. The "100 letters in, 100 letters
   out" rule is met there today; every difference lives on damaged, cropped or
   oddly laid-out pages.
2. **The prompt matters more than the model.** On the cropped page the naive
   prompt produced zero `⟦unclear⟧` marks from every model: each one completed
   the cut-off words from context (the human reference has 36 unclear spans).
   The production prompt made the same models mark 1–30 spans and cut CER
   against the human reading from 16–19% to 7–15%. Inter-model agreement is
   also tighter under the production prompt on every page.
3. **Emphasis is recoverable and consistent.** All three models returned the
   same italic fragments on b0007 (seven, checked against the photograph; terra
   added one false positive, "Patom") and the same ten italic labels on b0014.
   The typeface requirement is met at fragment level by the current prompt.
4. **Layout kinds are the gap, not reading.** On the two-column list the naive
   output kept labels and descriptions side by side with hanging indents; the
   production schema has no kind for that, so the label becomes its own block
   and the facsimile loses the table shape. Paragraph counts on that page ranged
   from 3 to 23 across readers for the same text, which is a schema problem,
   not an OCR problem.
5. **`gpt-6-sol` was the most faithful and the fastest** on these four pages
   (best CER on the cropped page, 12–37 s). Four pages are not a basis for
   changing the default; they are a basis for running the probe on twenty.
6. **Eight stored readings are Tesseract gibberish** and the one probed (b0014)
   is a page the AI readers read almost perfectly. They need re-reading.
7. **Line counts cannot be checked today** because stored readings join printed
   lines into paragraphs (the human reference has 16 "lines", the plain-text
   readings 43). A line-for-line check needs line breaks in the schema (§7, 9).
8. **Nothing here is accuracy.** With one cropped human-corrected page, the
   probe measures agreement and conservation, not truth. P0 backlog item 5
   (type 10–20 ground-truth pages) is still the gate on any accuracy claim.

Rerun with every vendor once the keys are in place:

    .venv/bin/python scripts/mdcs_reader_probe.py run --pages <ids> \
        --openai gpt-5.6-terra,gpt-5.6-sol,gpt-6-sol --gemini gemini-3.7-flash,gemini-pro-latest
    .venv/bin/python scripts/mdcs_reader_probe.py report

## 2b. Beside the photograph: what the finished page looks like today, and the line-for-line route

The owner's standard is a page that can be placed beside the original with no
difference. Rendering the current facsimile of two probe pages beside their
photographs (`manuscript_project/evaluation/reader_probe/line_for_line/*.side.jpg`)
shows where today's output departs from that standard, and it is not the words:

- every line is re-wrapped at the facsimile's own measure, so no line ends
  where the printed line ends;
- italics are absent on pages read before prompt v7 (the stored readings
  carry no emphasis, though a fresh reading returns it exactly);
- block paragraphs with a blank line between them come out as indented
  paragraphs without the space;
- on the paste-up page the strips' vertical positions are lost and the text
  is packed into the top three-quarters of the page.

A prototype of the other route, `scripts/mdcs_line_for_line.py`, was run on the
clean page: the photograph is perspective-corrected (OpenCV page quad), local
Tesseract supplies each printed line's box, baseline and x-height, OpenAI's
line-broken reading with `<i>`/`<b>` marks is aligned to those boxes by text
similarity, and each printed line is set as one line of Liberation Serif at
the photographed baseline, at one body size per page (the median x-height),
stretched by word spacing to the photographed measure. 36 of 39 lines aligned;
a 50% overlay (`*.lfl.overlay.jpg`) shows the lower two-thirds of the typeset
page sitting on the printed lines, italics included. The top third drifts
because the photographed page is curved, so the printed lines rise to the
right while the typeset lines are straight. Ink overlap against the photograph
by horizontal band: top third 0.25, middle 0.33, bottom 0.47; row-profile
correlation 0.63 against 0.51 for the current facsimile. Two conclusions: the
line-for-line page is reachable with what OpenAI already returns plus a local
line detector, and the remaining difference is the capture (curvature, which
needs a flat page or dewarping) and the typeface (Liberation Serif's glyphs
are not the book's), not the reading. The capture and reproduction research
that follows from this is in [`PAGE_FACSIMILE_RESEARCH.md`](PAGE_FACSIMILE_RESEARCH.md).

## 3. How the frontier vendors read a page

**OpenAI.** Images are cut into 32×32 px patches; `detail:"high"` fits the image
in 2048×2048 and ≤2,500 patches, `"original"` keeps native size, and the docs
say to use `original` for OCR. MDCS sends `high`, so a 12 MP photograph is
downscaled before the model sees it. A PDF sent to the Responses API is turned
into both its text layer and a page image. The OCR cookbook says multimodal
models "compress layout, simplify whitespace, line breaks", recommends
`text.verbosity:"high"`, a 0..999 grid for boxes, and giving the model a tool
to zoom and crop because that is "more reliable and repeatable than a
single-pass vision call". Structured outputs with `strict:true` JSON schema;
no native boxes or font attributes. **ChatGPT the product** (Free/Plus/Pro/Team)
reads PDFs by text extraction only; a scanned PDF fails with "No text could be
extracted"; only Enterprise has visual retrieval.
https://developers.openai.com/api/docs/guides/images-vision ·
https://developers.openai.com/cookbook/examples/multimodal/document_and_multimodal_understanding_tips ·
https://help.openai.com/en/articles/8555545-uploading-files-and-audio-to-chatgpt

**Google Gemini.** Images are tiled into 768×768 tiles at 258 tokens each;
Gemini 3/4 expose `media_resolution` (low 280, medium 560, high 1120 tokens,
ultra_high 2240). PDFs: native text extracted free plus page images; Google
says quality "saturates at medium" for standard documents. Boxes come back as
`box_2d = [ymin, xmin, ymax, xmax]` on a 0–1000 grid. **Document AI Enterprise
OCR** (classical, not the LLM) is the only vendor API that returns per-word
`bold`, `italic`, `fontSize`, `fontType`, `handwritten` and a reading order.
https://ai.google.dev/gemini-api/docs/image-understanding ·
https://ai.google.dev/gemini-api/docs/document-processing ·
https://docs.cloud.google.com/document-ai/docs/enterprise-document-ocr

**Anthropic Claude.** 28×28 px patches; standard tier 1568 px long edge, high
resolution tier 2576 px / 4784 tokens (MDCS already caps at 2576). An A4 page at
130 dpi is silently downsized on the standard tier and coordinates come back in
the resized frame, so pre-resize. PDFs: 600 pages, each page sent as image plus
extracted text. Structured outputs strip `minLength/maxLength`, so character
counts must be checked client-side. Truncation is explicit as
`stop_reason:"max_tokens"`. The claude.ai app looks at page images only up to
100 pages. https://platform.claude.com/docs/en/build-with-claude/vision ·
https://platform.claude.com/docs/en/build-with-claude/pdf-support ·
https://platform.claude.com/docs/en/build-with-claude/structured-outputs

**Mistral OCR 4.1** returns per page `markdown`, image boxes, and with
`include_blocks` typed blocks (text, title, list, table, header, footer,
caption…) in reading order with word/block confidence; $4 per 1,000 pages;
claims olmOCR-Bench 85.2. No font or emphasis attributes.
https://docs.mistral.ai/capabilities/document_ai/basic_ocr

**DeepSeek-OCR 2** (Apache) compresses a page to 144–256 visual tokens per tile
and emits markdown with `<|grounding|>` boxes; independent olmOCR-Bench 75.7,
old scans 33.3. https://github.com/deepseek-ai/DeepSeek-OCR-2

**Measured accuracy and failure modes.**
- olmOCR-Bench (third-party reproduction): GPT-5.4 81.0 overall but 43.9 on old
  scans; Gemini 3 Pro 77.7 / 43.7; Claude Opus 4.6 74.1 / 20.5. Every frontier
  model scores under 50 on old scans. https://benchmarking.nanonets.com/benchmarks/olmocr
- Historical gold set 1612–1921: Gemini 3.5 Flash 2.15% CER on early-modern
  print with 0.40% hallucination (0.36% modernisation, 0.04% fabrication);
  Tesseract 20.9%. On a four-column 1878 page Gemini read 99% of the text but
  with precision 80 from over-reading; olmOCR 2 collapsed with fabricated place
  names. "The dangerous error is the fluent, plausible misreading."
  https://working-papers-in-critical-search.github.io/paper-004-ocr-benchmark/
- DAISY, 317-page PDF, five runs each: Gemini's real errors were silent
  normalisation (theme→them, Mae→Mac); an explicit verbatim clause cut them
  from 4 to 0–2 per run but never reliably to zero; Mistral OCR hallucinated the
  same place name in 5/5 runs; a Docling+Claude pipeline paraphrased synonyms
  and changed ~260 quotation marks per run.
  https://daisy.org/activities/projects/ai-special-interest-group/can-a-vision-llm-faithfully-transcribe-two-million-words/
- HKUST (1940s newspapers): reasoning-heavy models "fabricate historically
  plausible but textually non-existent narratives" when they lose the thread at
  a column break. https://library.hkust.edu.hk/news-events/news/cognitive-gap-archive-benchmarking-multimodal-llms-1940s-chinese-newspapers
- Two-page spreads: no vendor documents them; one practitioner found a
  composite image made the model loop and fabricate, and now asks for a
  `<split-position>` then reads each half.
  https://github.com/Embassy-of-the-Free-Mind/sourcelibrary-v2/blob/main/.claude/docs/multi-leaf-scan-splitting.md

## 4. The self-hostable readers

| System | Licence | Size, hardware | Output | Boxes / order / emphasis | Bench (olmOCR-Bench; old scans) | Fidelity guard |
|---|---|---|---|---|---|---|
| olmOCR 2 (Ai2) | Apache-2.0 all of it | 8.3B, ≥12 GB GPU, <$200 per 1M pages | Markdown | no boxes; order; no emphasis | 82.4; 47.7 | unit-test RLVR, blank-page fix, retries |
| Chandra 2 (Datalab) | code Apache; weights OpenRAIL-M (<$2M revenue) | 5.3B, H100 ≈ $0.0007/page | MD/HTML/JSON blocks+bbox | boxes, types, order | 85.8; 51.1 | layout-aware decode; no invention on blank page |
| Surya 2 + Marker | code Apache; weights OpenRAIL-M (<$5M) | 686M, CPU/Apple Silicon or L4 | JSON blocks (label, bbox, html) | boxes, labels, order, line detector, html emphasis | 83.3 | separate OCR-error-detection model |
| dots.mocr | MIT | 3.0B, one GPU | JSON `[bbox, category, text]` | boxes, types, order | 83.9; 48.2; best OmniDocBench order | none |
| PaddleOCR-VL-1.5 | Apache-2.0 | 0.9B, CPU wheels | JSON + MD | boxes, types, order | OmniDocBench 94.5 | two-stage detector→recogniser |
| GLM-OCR | MIT | 1.3B | MD, JSON | boxes via PP-DocLayout | OmniDocBench 94.6 | none documented |
| MinerU 2.5/4 | own licence | 1.2B, CPU tier | MD + JSON | boxes, types, order | 75.2 | none |
| Docling + Granite 258M | MIT / Apache | 258M, CPU | DocTags, JSON, MD, HTML | boxes, labels, order | — | grammar-constrained |
| Infinity-Parser2-Pro | Apache-2.0 | 35B MoE | MD/HTML | order | 87.6 (highest open) | RL on verifiable rewards |
| Kraken + eScriptorium | Apache / MIT | tens of MB, CPU | ALTO, PAGE, hOCR | baselines, regions, order | 98.6% char acc in-domain | one line of text per detected baseline |
| Transkribus | proprietary, credits | cloud | PAGE, ALTO, TEI | baselines, regions | needs 5k words print / 10k per hand to train | line segmentation then recognition |
| Tesseract 5 | Apache-2.0 | CPU | txt, hOCR, ALTO, PDF | word/line boxes | microfilm CER 20.9 mean | empty on blank page |

Microfilm-scanned typewritten archive (Gardella et al. 2026, all run locally):
mean / median CER — Surya 8.9 / 4.0, MinerU 9.4 / 4.2, dots.mocr 10.4 / 4.5,
Chandra 13.2 / 4.4, PaddleOCR-VL 12.1 / 6.0, DeepSeek-OCR 22.5 / 6.2, Tesseract
20.9 / 11.9. Means are far above medians because some pages are half-read or
fall into repetition loops: VLM failure is bimodal.

Three to try first for an in-house provider: **Surya 2** (runs on CPU, returns
blocks with boxes and html emphasis, ships an error detector; licence must be
checked for a university deployment), **dots.mocr** (MIT, native JSON that maps
onto the MDCS block schema, best reading-order score), **olmOCR 2** (fully open
stack whose fidelity guard is documented and reproducible; its benchmark
harness is the right thing to score the others with). The only project found
that enforces "every line in the image gets exactly one line of text" with a
VLM is DocWorkflow (YOLO layout → Kraken baselines → VLM per line → ALTO).
https://github.com/allenai/olmocr · https://github.com/datalab-to/surya ·
https://github.com/rednote-hilab/dots.ocr · https://github.com/TheoMoins/DocWorkflow ·
https://arxiv.org/abs/2607.24077

## 5. Newspapers from microfilm: what the libraries do

- **Library of Congress NDNP (2026 guidelines):** scan a second-generation
  duplicate negative at 8-bit grayscale, 300–400 dpi *relative to the original
  newspaper* (so the film reduction ratio must be known); uncompressed TIFF
  master; split two-up frames into one file per page; deskew over 3°; crop and
  deskew *before* OCR so ALTO coordinates match the delivered image; derivatives
  JPEG 2000 and a per-page "PDF image with hidden text"; one ALTO XML per page
  with word boxes, column-by-column reading order and per-block language; METS
  per issue and reel; no OCR engine or accuracy threshold mandated. In 2025 LoC
  began re-OCRing old batches with an open Tesseract pipeline (NDNP-Open-OCR,
  244,946 pages so far). https://www.loc.gov/ndnp/guidelines/NDNP_202628TechNotes.pdf ·
  https://blogs.loc.gov/headlinesandheroes/2025/04/ocr-reprocessing/
- **Trove** is article-level (human zoning) and crowd-corrected: 524 million
  lines corrected. Holley's accuracy bands: good 98–99%, average 90–98%, poor
  under 90% character accuracy; grayscale vs bitonal input gave 94.0 vs 93.8%.
  https://www.dlib.org/dlib/march09/holley/03holley.html
- **Europeana Newspapers** refined 10 M pages with ABBYY; the ground-truth set
  (600 pages, PAGE XML, 99.95% target) treats a merge across columns as a
  non-allowable error. FineReader scored 78.9% for keyword search but 55.8% for
  access via structure. https://primaresearch.org/www/assets/papers/ICDAR2015_Clausner_ENPDataset.pdf
- **Germany (DFG, OCR-D, Zeitungsportal):** 300 dpi 8-bit TIFF masters,
  METS/MODS, full text as ALTO only; OCR-D workflow binarise → crop → deskew →
  segment → recognise → evaluate (dinglehopper). https://ocr-d.de/en/workflows
- **University of Ghana** already scanned Daily Graphic, The Chronicle,
  Ghanaian Times and the Evening News 1950–57 from microfilm in 2011; CRL
  holds 40+ African titles 1800–1922 on film. No African programme publishes
  OCR/ALTO specifications. https://www.crl.edu/wna-african-newspapers
- **Preprocessing evidence is mixed:** Otsu beat Sauvola on microfilm-derived
  newspapers by ~13% and despeckling hurt; OCRing several thresholds and
  merging recovered 2.7% of missed tokens; lossless vs lossy masters made no
  WER difference. Tesseract 5's `thresholding_method` 1/2 and SBB's neural
  binariser are the current tools. https://www.mayagupta.org/publications/OCRbinarisationJacobsonGuptaGarcia.pdf
- **Layout:** on rectilinear newspapers recursive XY-cut still orders columns
  best (96.2%); modular detector pipelines beat VLMs on newspapers (PereStruct
  F1 0.904 vs Qwen VLM ROUGE-L 0.49, the VLM "merging adjacent articles or
  splitting single articles"); Transkribus's main newspaper error was "column
  crossings". https://arxiv.org/html/2606.07661
- **LLM post-correction** can cut CER by half on British newspapers and can
  also raise it (OCR-D GT 14.9→17.7%) and invent people ("Mr. Miller"); a 2026
  Swiss pipeline gates it with a per-segment benefit predictor and a reject
  classifier, routing under 5% to humans; multimodal correction (model sees the
  image) reached 0.84% CER. No library runs LLM correction in production.
  https://dl.acm.org/doi/pdf/10.1145/3820755.3832797
- **Frontier models on newspapers:** on Fraktur pages Claude Sonnet 4, GPT-4o,
  Gemini and DeepSeek all exceeded CER 0.25 and were dropped; on cropped
  British newspaper lines Gemini 3.5 Flash reached 0.57% CER but refused or
  truncated 4 of 100 early-modern pages. https://aclanthology.org/2026.pressmint-1.7.pdf

**Ten things a newspaper/microfilm pipeline must do that the book pipeline does
not:** recover scale from the film reduction ratio; normalise polarity and
density per reel; split two-up frames; deskew and crop before reading and keep
coordinates on the delivered image; segment columns with over-segmentation
preferred and cross-column merges treated as fatal; emit column-wise reading
order and article zones with continuations; deliver ALTO per page, METS per
issue, JP2 and text-under-image PDF; evaluate with order-invariant metrics and
keep a 99.5% microfilm-grade ground truth; gate any LLM correction; carry
issue-level structure (title, ISO date, edition, page sequence, identifiers).

## 6. Discoverability: the answer for the library

UGSpace runs DSpace 9.3. Observed 2026-10-17 by anonymous GET: server-side
rendering works for OAI-SearchBot, ClaudeBot, PerplexityBot and Googlebot user
agents; the sitemap lists 27,937 items; item pages carry Highwire `citation_*`
and Dublin Core tags, the abstract as `description`, and the bitstream link;
Signposting and OAI-PMH are live; `robots.txt` is the stock template and blocks
none of the AI crawlers; a TEXT bundle exists, so Tika full-text extraction is
running. ChatGPT search draws on Bing's index plus OAI-SearchBot, Google's AI
Mode uses the normal Google index, Claude uses Brave; so an item is findable in
ChatGPT exactly to the extent it is indexed by Bing and Google. AI answers cite
the HTML item page, not the PDF (0.3–0.4% of citations are PDFs); the PDF's text
layer is what makes the item rank and lets Google Scholar and DSpace's own
search find words inside it. `llms.txt` is used by nobody (Google, June 2025).
One defect found: every `http://ugspace.ug.edu.gh/handle/…` link, which UGSpace
itself advertises as `citation_abstract_html_url` and Signposting `cite-as`,
redirects to the malformed host `ugspace.ug.edu.ghhandle` (missing slash in the
Apache http→https rule). https://developers.openai.com/api/docs/bots ·
https://wiki.lyrasis.org/display/DSDOC9x/Search+Engine+Optimization ·
https://scholar.google.com/intl/en/scholar/inclusion.html ·
https://www.parse.gl/research/how-often-ai-cites-pdfs

What MDCS must output for a DSpace item to be found: one deposit per
discoverable unit (thesis, issue or article); a PDF whose text can be selected
(embedded OCR text layer, no cover page, under 5 MB where Scholar matters);
Dublin Core with title, one author per value, issued date, abstract, language,
subjects, type; ALTO/METS for preservation and IIIF, not for search.

## 7. Mechanics to copy into MDCS, ranked by evidence, mapped to the code

1. **A per-page acceptance gate** (olmOCR, Berrutti, OpenOCR). Reject a reading
   when the response is incomplete (`incomplete_details` / `stop_reason`
   `max_tokens`), when the output repeats itself, when the page's ink says text
   is present and the reading is short, or when the character count is far from
   what the ink projection predicts. `mdcs/fidelity.py` already measures lines
   and ink density of the photograph; the gate reuses it before the reading is
   saved. This is the "100 letters in, 100 letters out" rule made mechanical.
2. **Two-reader disagreement as the review signal** (Consensus Entropy, CVPR
   2026: +42% F1 over a judge model). The probe shows agreement under the
   production prompt is 0.00–0.3% on good pages and 4–10% on bad ones; a second
   reader on every page, or only on gate-flagged pages, and a CER threshold
   routes pages to the person. Today's crop verification is a weaker form of
   this; the second whole-page reader is cheaper to reason about.
3. **Retry ladder on gate failure** (olmOCR: temperature 0.1 → 1.0, rotation,
   resolution). MDCS retries on another provider; it should first retry on the
   same provider at a different resolution and effort.
4. **Keep the verbatim contract and add the two clauses with evidence**: the
   olmOCR line "preserve any sentences that come from the previous page, or
   continue onto the next page, exactly as they are", and DAISY's explicit list
   of the only permitted changes (rejoin end-of-line hyphens; nothing else).
   Add a named-entity and orthography diff to the evaluation, because CER does
   not see "Mae→Mac".
5. **Paragraph continuation flags in the schema**: `continues_from_previous`
   and `continues_on_next` on body paragraphs, set by the model from the page
   (no terminal punctuation, hyphen at the foot, indent absent at the head), and
   used by `continuity.py` instead of its punctuation heuristic alone. That is
   the "first paragraph has five pages" requirement.
6. **Send enough pixels.** OpenAI documents `detail:"original"` for OCR; MDCS
   sends `high` (2048 px cap). Gemini: `media_resolution` high for images.
   Claude: pre-resize to 2576 and read coordinates in that frame.
7. **Split spreads before reading** (gutter detection, then two reads) instead
   of asking for "left page then right page" in one call.
8. **Layout kinds the material needs.** A two-column definition list for pages
   like b0014; for newspapers headline, column, caption, article, continuation
   and masthead, with XY-cut reading order from boxes and over-segmentation
   preferred (ENP metric: a merge across columns is fatal).
9. **Printed line breaks in the schema** (Kraken, DocWorkflow, TrOCR studies:
   one output line per detected line). Keep `lines[]` for body paragraphs as
   well as verse, so the facsimile can set line-for-line, the line count can be
   checked against the ink projection, and hyphenation stays as printed. The
   joined paragraph is derived, not stored.
10. **Blank and illegible pages are explicit.** Ink-density pre-check before any
    model call; `⟦unclear⟧` stays mandatory; no model is asked to read a page
    with no ink.
11. **Ground truth first.** Twenty pages typed beside the photograph (P0 item
    5), bound by SHA-256 as the harness already does, with olmOCR-Bench-style
    unit tests (text present, header absent, sentence order) generated from
    them so every change to prompt or schema is scored, not asserted.
12. **A fourth provider that runs in-house.** Surya 2 or dots.mocr on a Modal
    L4 (~$0.80/h) behind the existing provider interface, scored by the probe
    and the unit tests; olmOCR 2 as the reference. For degraded microfilm,
    the line-segmenter-then-VLM route (DocWorkflow) is the evidence-backed
    option. Until this exists, the "open source and in-house" sentence must
    not be repeated to the library.
13. **Upload failures in the EL-155 voice**: what went wrong, what to do, no
    codes; and a page for problems the person cannot fix.
14. **Newspaper deliverables**: ALTO per page, METS per issue, PDF with hidden
    text, Dublin Core per item, two-up splitting and polarity in intake.

## 8. Order of work

1. Merge PR #52; put credit on the Gemini key; add an Anthropic key to the
   probe environment; rerun the probe so all three vendors are on the record.
2. Type the ground truth for the four probe pages and sixteen more, including
   the library's microfilm pages when they arrive (P0 item 5). Nothing about
   accuracy can be claimed before this.
3. Build items 1, 2, 5 (gate, second reader, continuation flags) and measure
   them with the probe and the harness. Re-read the eight Tesseract pages.
4. Items 9 and 8 for books (line breaks, definition list), then the facsimile
   sets line-for-line.
5. Item 12: Surya 2 and dots.mocr on Modal, scored the same way.
6. Items 8 and 14 for newspapers, once the library's film-scanned PDFs exist.
