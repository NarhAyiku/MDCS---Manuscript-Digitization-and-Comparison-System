# Scout report: acceptance gates, CPU dewarping and binarisation, an in-house reader on Modal (2026-10-18)

Gathered by the `scout-gate-dewarp-inhouse` agent with Agent Reach for the
programme in [`PROGRAMME.md`](PROGRAMME.md); timings measured on this Mac
(Python 3.11, numpy 2.4, OpenCV 4.13). Facts as reported; URLs are the
sources relied on. Builds on `PAGE_READING_RESEARCH.md` §7 and
`PAGE_FACSIMILE_RESEARCH.md` §2.

## 1. Acceptance gate and two-reader disagreement

What production pipelines check, from their code:

- **olmOCR** `pipeline.py`: a page is invalid when `finish_reason != "stop"`
  or the tokens exceed the model's context; retries climb a temperature
  ladder [0.1, 0.1, 0.2, 0.3, 0.5, 0.8, 0.9, 1.0] with rotation feedback;
  a document fails when more than 1 in 250 pages fail.
  `repeatdetect.py`: for n = 1..5 count how many times the trailing n-gram
  repeats contiguously backwards; the bench fails a page above 30 repeats;
  zero alphanumeric characters means blank. Its data filter rejects text
  with under 50 % alphabetic characters.
  https://github.com/allenai/olmocr/blob/main/olmocr/pipeline.py ·
  https://github.com/allenai/olmocr/blob/main/olmocr/repeatdetect.py
- **Nougat** `postprocessing.py`: `truncate_repetitions(min_len=30)` finds
  the longest repeating tail and keeps one copy; a decoding-time stopping
  rule on logit variance needs a self-hosted model.
- **Marker/Surya**: a DistilBERT "garbled text" classifier, trusted only on
  blocks of 50+ characters; a page is re-read when over half its blocks are
  bad. https://github.com/datalab-to/marker/blob/master/marker/builders/line.py
- **Quality bands** (Holley, NLA): good 98–99 %, average 90–98 %, poor
  below 90 %. OCR-D defines CER on NFC grapheme clusters and names
  rapidfuzz. https://ocr-d.de/en/spec/ocrd_eval.html
- **Normalisation by the model** has no production check anywhere; three
  2025–26 papers document VLMs silently modernising spelling and swapping
  named entities at CERs that look fine. The implementable signal is to
  pair the VLM with a non-language-model reader and diff.
  https://arxiv.org/abs/2607.24077 · https://arxiv.org/abs/2602.14524
- **Alignment speed** on a 3,000-character pair: rapidfuzz Levenshtein
  0.26–0.37 ms, `editops` 0.35 ms; jiwer 0.75 ms (it wraps rapidfuzz).

Recommended gate order: truncation; repetition (olmOCR's detector, >30
trailing repeats, plus Nougat's truncation test); blank by ink mask before
any model call; length against ink (characters predicted from line width
over half the x-height, calibrated on ground truth, reject beyond 35 %
off, or line count beyond 15 % off); alphabetic share under 0.50;
two-reader CER green ≤ 0.02, amber to 0.10 (to a person), red above (retry
first), with a capitalised-token diff so "Mae→Mac" is caught at any CER.
`rapidfuzz>=3.14` is the one package worth adding.

*Integrator's note:* `build-gate` (PR #66) shipped before this report with
simpler thresholds (three consecutive repeats of a 20+ character line;
45 characters per measured line; the existing CER helper). The olmOCR
repeat detector, the ink-width length model and the capitalised-token diff
are the tuning to apply once the twenty ground-truth pages exist.

## 2. Dewarp and binarise on CPU

- **page-dewarp**: the maintained fork lmmx/page-dewarp (MIT, PyPI 0.3.4)
  needs scipy, sympy, matplotlib and non-headless OpenCV (~150 MB) and took
  13.7 s on a 12 MP page here; optional JAX claims 11×. Not for the
  measuring path. https://github.com/lmmx/page-dewarp
- **OpenCV-only curvature correction** is Leptonica's documented method:
  text-line centres, a least-squares *quadratic* fit per long line (higher
  orders amplify outliers), a vertical disparity field interpolated from
  the fits, applied with `cv2.remap`; horizontal disparity from the
  top/bottom difference. About forty lines on top of `line_geometry`'s own
  lines. http://www.leptonica.org/dewarping.html
- **Binarisation**: Sauvola with two `cv2.boxFilter` passes measured
  0.08 s on 12 MP (scikit-image 0.32 s; Otsu 0.006 s); OpenCV's
  `ximgproc` variants are only in the contrib package. sbb_binarize needs
  TensorFlow and 148 MB of weights; DocEnTr has no licence. No primary
  source gives CER deltas for VLM readers on binarised versus raw
  photographs, and Tesseract's guidance only says Otsu is poor on uneven
  backgrounds. https://github.com/qurator-spk/sbb_binarization

Recommended: Sauvola (window ≈ 2.5 × x-height, k 0.2–0.3) replaces the
percentile ink mask *for line measurement only*; dewarp by the quadratic
baseline remap, run before measuring lines; never binarise before a VLM
read — send the dewarped photograph. page-dewarp only as an opt-in for
the facsimile route.

## 3. An in-house reader on Modal

| Reader | Licence | Size | olmOCR-bench | Output |
|---|---|---|---|---|
| Surya 2 (`surya-ocr` 0.22) | code Apache-2.0; weights OpenRAIL-M, free under $5M revenue or for research | 0.69B, 1.4 GB; vLLM or llama.cpp on CPU | 83.3 | blocks with label, html, bbox, confidence, reading order; per-line boxes from detection |
| dots.mocr (`rednote-hilab/dots.mocr`) | MIT | 3.0B, ~6 GB bf16; vLLM ≥ 0.11 | 83.9 | one JSON list of `{bbox, category, text}` in reading order |
| olmOCR 2 | Apache-2.0 | 8.3B | 77.4 | markdown, no boxes |

Modal patterns: Modal's `doc_ocr_jobs.py` (Marker on an L40S, weights in
a Volume) and `vllm_inference.py` (`vllm serve` under `@modal.enter`, HF
cache on a Volume, `scaledown_window` 15 min). Containers boot in about a
second; model load is tens of seconds and not snapshot-able. GPU rates:
L4 $0.80/h, L40S $1.95/h, A100-80 $2.50/h, H100 $3.95/h.
https://github.com/modal-labs/modal-examples

Recommended: **dots.mocr first** (MIT, boxes + category + text, fits an
L4), Surya 2 second, olmOCR 2 as the text-quality reference. Mapping:
`category` → block kind; `bbox` in the sent pixel frame → block box; lines
from `line_geometry` inside each box; the same gate over `finish_reason`
and text. Expected cost at 1 page/s on an L4: $0.22 per 1,000 pages; a
five-minute idle window costs $0.07 per wake; weights download once into
the Volume.
