# MDCS Build Status and Context Handoff

Last verified: **2026-07-29 (Africa/Accra)**

Current state: **pilot-capable local application; not production-ready**

This is the living handoff for future context windows. Update it after every
material change. Detailed failures and lessons belong in
[`ERROR_LEARNING.md`](ERROR_LEARNING.md).

## Where the build is now

MDCS has moved beyond a basic OCR MVP. It currently provides a working
local-first workflow for importing manuscript photographs, local Tesseract
reading, structured page reconstruction, section-level correction, comparison
with a published reference, and multi-format export.

The code is strongest as a **single-user pilot**. Its largest remaining risk is
not missing UI features; it is the absence of a representative, human-corrected
evaluation set proving that transcription and layout reconstruction are
accurate on the real manuscript.

### Build phases

| Phase | State | Meaning |
|---|---|---|
| 0. Local OCR MVP | Complete | Import, preprocess, Tesseract OCR, correction, comparison, and basic exports work. |
| 1. Structured reconstruction | Substantially implemented | Typed layout blocks, an explicit AI-first OpenAI vision action, independent close-up verification, review-only readable proposals, repair quarantine, layout editor, history, and book-style exports exist. |
| 2. Pilot validation | In progress but under-evidenced | The active Batch 5 contains 12 pages, but there is still no human ground-truth corpus or batch accuracy report. |
| 3. Production hardening | Not started | Multi-project storage, database/search, jobs, access control, recovery UI, monitoring, and deployment controls are deferred. |

## Implemented capability map

| Area | Current implementation | Verification or limitation |
|---|---|---|
| Page import | Ordered JPEG, PNG, TIFF, BMP, and WebP import with duplicate-content protection | Covered by core tests |
| Batch workspaces | The sidebar can create and select separate numbered batches. Each batch has its own page order, published reference, comparison decisions/report, reviewed manuscript, and export inputs. Existing manifests are treated as Batch 1 without moving files and gain the additive fields on their next manifest write | Migration, cross-batch duplicate-image handling, artifact isolation, switching, and empty-new-batch behavior are tested. This is batch separation inside one local project, not multi-project or multi-user management |
| Recoverable page removal | A confirmed **Remove this page** action hides a mistaken upload from review, comparison, and export. A collapsed **Removed pages** section restores it; source images, OCR, layouts, corrections, and history are not erased | Core file-preservation and Streamlit remove/restore interactions are tested. Permanent artifact deletion is intentionally not exposed |
| Recoverable batch deletion | A sidebar **Delete Batch** popover removes the selected batch after an explicit per-batch confirmation. `ProjectStore.delete_batch()` writes a `deleted_batch.json` record, then moves that batch's photographs, readings, corrections, text/layout history, ground truth, reference, comparison, and reviewed manuscript into `deleted_batches/<batch-id>-<timestamp>/`. Nothing is erased. The manifest is saved before any file moves, so an interrupted delete can only orphan files, never leave the manifest pointing at a missing photograph. The last remaining batch cannot be deleted, and deleting Batch 1 moves its root-level artifacts individually without touching the project root | Core tests cover file preservation, the recovery record, the Batch 1 root-safety case, the single-batch guard, and unknown IDs. A Streamlit test covers the confirmation gate, the success notice, and the recoverable error when the guard refuses. A live browser check confirmed one click deletes exactly one batch and that six later reruns delete nothing. The owner exercised the control on the real project on 2026-07-29, deleting nine empty batches in succession with no data loss, no crash, and correct reassignment of the active batch. The confirmation is re-checked in Python, so a disabled control alone never decides whether saved work leaves the workspace. Recovery is a manual file-system restore; no in-app undo exists |
| Workflow navigation | The four Overview workflow cards contain full-width actions that open Import & Review, Compare & Review, or Export through the scheduled-navigation boundary | All four destinations are covered by Streamlit interaction tests and a live browser check |
| Landing pages | `mdcs/landing.py` greets each new browser session with three swipeable pages — 1 · About Us, 2 · Get Started, 3 · Preview — before any workspace chrome renders. A numbered stepper, Back/Next, and Enter actions move between them; the workspace sidebar stays hidden until the visitor enters. Preview offers two self-contained try-it demos (fix a drafted line, decide a manuscript-vs-book difference) plus jump-in buttons that open Import & Review, Compare & Review, or Export directly through the scheduled-navigation boundary. There is deliberately no authentication or payment; the gate in `app.py` is the seam where sign-in and plans will slot in later. `MDCS_SKIP_LANDING=1` bypasses the landing for scripts and tests. The landing carries a hero over a softened 1825 Adinkra-cloth backdrop, framed public-domain page scans from Christaller's 1875 Twi grammar (`assets/landing/`, sources in its `ATTRIBUTION.md`), fade-up/hover animations gated behind `prefers-reduced-motion`, and an explicit "every language in the world — we started with three" message | Eight tests in `tests/test_landing.py` cover first-visit gating, stepper and Back/Next order, entering to Overview, Preview jump-in to Import & Review, the skip flag, and the presence of the landing image and logo assets. All were verified together with the whole suite (`.venv/bin/python -m unittest discover -s tests`, 307 tests, OK, 2026-08-08) plus a live Playwright browser check of all three pages, the hero logo, and the workspace sidebar. The landing shows once per browser session (session state), not once per person — there is no persistent "seen" record yet |
| Brand identity | `assets/branding/` holds the new MDCS mark: a cream scroll-wave curl inside a stamped ring on the app's olive tile, redrawn as a vector (`mdcs_logo.svg`) from the circled spiral medallions of the public-domain 1825 Adinkra cloth (`medallion_source.jpg` keeps the provenance crop; rules in the folder's `README.md`). PNG exports at 1024/512/128/64/32 with transparent rounded corners are generated from the SVG for app icons and future store listings. The sidebar lockup, landing hero, and the browser-tab icon (`st.set_page_config`) all use it, each falling back to the legacy book glyph or 📜 emoji when the asset is absent | Asset presence and the data-URI helper are covered by `tests/test_landing.py`; rendering was verified in a live browser check of the sidebar, hero, and tab icon on 2026-08-08. The design intentionally replaces the earlier open-book glyph |
| Local image processing | Rotation, grayscale enhancement, adaptive threshold, Otsu threshold, scaling, and a separate natural preview | Covered by image-processing tests |
| Local text reading | Tesseract text, word confidence, coordinate-only word boxes, settings, and derived images are persisted | Works locally; confidence is not ground-truth accuracy |
| Capture warning | Repeated, spatially independent OCR boxes touching one image edge trigger a text-free recapture warning | Crop-edge detection is tested; blur, glare, skew, and minimum text size are not yet assessed |
| Structured layout | Provider-neutral headings, body paragraphs, special passages, footnotes, and overlay fragments | Pydantic validation and persistence tests pass. The save boundary now revalidates complete serialized documents before replacing a readable artifact, and a structured-data mismatch is shown as a recoverable in-app error instead of an uncaught redacted Streamlit crash |
| Accurate AI reading | The primary explicit action uses the OpenAI Responses API, GPT-5.6 Sol, original-detail natural PNG, medium reasoning, `text.verbosity=high`, a strict structured schema, `store=False`, safe metadata, and an independent close-up pass. Prompt version `mdcs-layout-v5-occurrence-literal` treats the photograph as the sole authority, forbids Anglicization/translation/normalization, and requires every repeated term to be judged from its own printed glyphs | One explicitly authorized live page completed successfully. It proved the boundary and persistence path, but also exposed visible transcription errors and cannot be certified complete because the source photograph is cropped |
| Rough local draft | OpenCV/Tesseract remains available as a separately labelled offline backup. Its percentage is labelled as a local-reader score rather than accuracy, and persistent warnings explain that substantial proofreading may be required | Tested as an explicit action that never calls the online reader |
| Reading-action hierarchy | The two readers are no longer peer buttons. Both the upload panel and the per-page controls show exactly one primary action — whichever reader can actually produce text in the current configuration — and move the other into a collapsed **Other ways to read these pages** / **Other ways to read this page** section that states plainly what it does and when to reach for it. With a key configured, accurate AI reading is primary and the rough draft is the explained fallback; with no key, the rough draft becomes primary and the AI action sits disabled in the expander with a pointer to the README. The rough-draft overwrite confirmation moved into the same expander, so replacing a saved AI reading stays a deliberate two-step act | Covered by the existing Import & Review smoke test, which still finds both action labels and the not-configured warning. Verified in a browser on a throwaway project in dark mode. This is presentation only: no reading behaviour, consent boundary, or persistence path changed |
| Source image views | The three renderings of the page photograph (Original photo, Natural cleaned, High contrast) are a single **Image view** dropdown rather than a row of three radio choices, with the per-view explanation kept as a caption and a combined tooltip | A Streamlit test asserts the dropdown's options, default, and that switching to High contrast persists. Document view (Edit text / Page preview) intentionally stays a two-option radio |
| Whole-batch reading | The per-page reading loop now lives in the UI-independent `mdcs/reading.py`, shared by the Import & Review buttons and the new `scripts/mdcs_read_all.py`. The CLI selects `unread`, `not-accurate` (default: unread plus rough-only pages, leaving saved AI readings alone), or `all` pages, refuses accurate mode without the explicit `--send-to-ai` consent flag, isolates per-page failures, and reports remaining coverage. Import & Review shows “X of Y pages have a reading”, and Export directs unread pages back to reading. Re-running is idempotent: pages with an accurate reading are skipped by default | Nine dedicated tests cover scope selection, rough-draft persistence with ordered progress, preservation of a saved AI reading when a new accurate attempt fails, and the CLI list/consent-refusal/unknown-batch/rough paths. An authorized live run completed all seven waiting Batch 5 pages in one command. Reading remains a synchronous foreground process, not the durable Phase A job queue |
| Independent verification | Accurate mode locally crops up to 12 located blocks, re-reads them without the first-pass wording, and marks exact normalized agreement, disputes, uncertainty, or missing source. It verifies passage/footnote labels separately, preserves verse line boundaries, and treats Ghanaian/phonetic look-alikes such as `Ɔ/O`, `ɛ/e`, and `ŋ/n` as differences. A different visible reading now remains available as a review-only proposal even when the section is cropped; it never replaces canonical text automatically | Live re-verification of nine blocks produced one confirmation and eight cropped/missing review proposals. Model agreement and proposals are review signals, not accuracy. A section omitted entirely by the first pass still cannot receive a block crop |
| Human review | A two-pane Digitization Studio keeps a zoomable source photograph beside one continuous, structured document editor. It supports headers, printed page numbers, paragraphs, passages, footnotes, repaired-fragment choices, section-type changes, a broader Ghanaian/phonetic character palette, readable text-and-label proposals, draft reversion, first-extraction comparison, and a standard-controls accessibility editor in reading order. Browser spellcheck, autocorrect, autocapitalization, writing assistants, and translation are disabled in the primary editor | Saving edits and certifying source fidelity are now separate. Only the explicit “I checked every word and symbol against the photograph” action marks an unchanged page source-checked; later edits or rereading invalidate that fingerprint. Cropped pages cannot be certified complete |
| Repair safety | Overlay repairs and alternate close-up readings remain separate from canonical text and exports until a reviewer explicitly accepts/uses and saves them. The clean facsimile also omits unaccepted reconstructed wording by default | Enforced by schema, editor behavior, persistence, facsimile, and export tests |
| Published-text comparison | Exact, case-sensitive token alignment with per-difference decisions and a saved reviewed version. Canonically equivalent Unicode sequences compare equal, while case, punctuation, diacritics, and Ghanaian/phonetic characters remain significant | Works; alignment is whole-document rather than page/section aware. Compare shows a draft warning for pages that are not source-checked |
| Export | TXT, DOCX, plain PDF, HTML, Markdown, book-style PDF, and comparison HTML. Unicode-capable font stacks are used for HTML/editor views; PDF export now fails closed rather than silently falling back to a font that can drop glyphs | Covered by format, Unicode, fail-closed, and reopen tests. Cross-machine HTML/DOCX rendering still depends on an appropriate installed font because no font is bundled |
| Project package | Core can build a ZIP with manifest, quality report, page text, layouts, reference, and comparison | Tested in core but not exposed as a download in the current Export UI |
| Ground-truth evaluation | `mdcs/evaluation.py` stores human diplomatic transcriptions per page, scores every stored machine reading with CER, WER, and reading-order-aware block precision/recall/F1, and builds a deterministic JSON/Markdown comparison report. `scripts/mdcs_eval.py` provides `list`, `template`, `add`, and `report`. Provider latency is now recorded at the request boundary | The harness is tested and verified against the real project, which currently holds **zero** human transcriptions. Ground truth must be attributed to a person; the model rejects provider and OCR-engine names. It measures agreement with a transcription, not correctness of the manuscript |
| Search and scale | None | No SQLite/FTS index, background queue, multi-project manager, or automatic page mapping |

## Verified test and runtime state

### Canonical environment

Use `.venv/`.

```text
.venv/bin/python -m unittest discover -s tests -v
Ran 152 tests in 6.787s
OK
```

Verified 2026-07-29. The 152-test run includes the three batch-deletion core
tests and the batch-deletion Streamlit interaction test described in the
capability map above.

The passing run covered the app smoke tests, core storage, preprocessing,
capture-edge warnings, layout models and history, review-only readable
proposals, facsimile safety, review decisions, all export formats, the mocked
OpenAI boundary, independent crop verification, metadata privacy, explicit
project `.env` loading, the AI-first full-detail path, the local-only action,
visible fallback state, and preservation of an earlier AI extraction when a
retry fails. It also covers the local bidirectional editor's
JSON boundary, Unicode normalization, unknown/missing/duplicate-block
rejection, section-type validation, repaired-fragment acceptance, oversized
and invalid text rejection, session-only draft restoration, atomic save path,
scheduled page navigation, explicit accurate-versus-rough reading actions,
preservation of a previous AI extraction after a failed reread, and the
non-sensitive project `.env` loader boundary. It now also covers the literal
no-Anglicization prompt contract, extended Ghanaian/phonetic Unicode
round-trips, printed page-number retention, exact case-sensitive comparison,
passage line and label disputes, editor writing-assistant opt-outs, omission of
unaccepted repairs from clean facsimiles, Unicode-PDF fail-closed behavior, and
the saved-versus-source-checked state transition and invalidation rules. The
latest run additionally covers the current Responses API
`text.verbosity` request shape, occurrence-by-occurrence spelling guardrails,
review-only alternatives for cropped blocks, and confirmation before a rough
local rebuild can replace a saved AI extraction. It now also proves that an
invalid `model_copy(update=...)` result cannot replace the last valid layout
artifact and that invalid persisted structured data is reported in the app
without an uncaught Streamlit exception. The current run adds legacy
manifest-to-Batch-1 compatibility, page/order/reference/comparison isolation
between batches, reuse of the same source image in separate batches, new-batch
creation and switching, all four clickable workflow destinations, and
confirmed recoverable page removal with source-file preservation and restore.
It now also distinguishes a merely uploaded page from a genuine rough local
reading, suppresses rough-reading warnings and diagnostic notes until a
reading artifact exists, uses first-read action labels for unread pages, and
keeps missing pages out of rough/source-check warning counts in Compare and
Export.

The run also includes **9** reading-pipeline tests added with the shared
`mdcs/reading.py` engine and `scripts/mdcs_read_all.py`: batch scope
selection for unread, rough-only, and all pages; rough-draft persistence
with ordered progress callbacks; preservation of a saved AI reading when a
new accurate attempt fails; and the CLI's list, consent-refusal,
unknown-batch, and rough-mode paths. The Streamlit reading tests were
repointed to patch `mdcs.reading.run_tesseract_ocr` and
`mdcs.reading.process_manuscript_vlm` at their new home.

The latest run adds **30** evaluation tests: word error rate over exact
whitespace tokens, reading-order-aware block scoring, rejection of provider
and OCR-engine names in the transcriber field, refusal to attach a
transcription to a photograph with a different SHA-256, exclusion of
unaccepted reconstructed blocks from scores, omission of block metrics for
the structure-blind local reader, exclusion of human corrections from system
scoring, deterministic report output under input reordering, separation of
complete-capture from cropped aggregates, and the four disjoint page groups
that keep every page visible in the report.

### Evaluation harness state

`mdcs/evaluation.py` and `scripts/mdcs_eval.py` implement the measurement
half of the highest-priority milestone. Verified against the real local
project on 2026-07-29: `mdcs_eval.py list` correctly reported 13 pages, six
of which carry both a local Tesseract reading and a saved
`openai:gpt-5.6-sol` extraction, and `report` correctly reported **0** pages
with human ground truth and 13 awaiting transcription. No provider call was
made and no manuscript text was written.

Three deliberate constraints:

- ground truth is bound to one photograph by SHA-256, and a re-photographed
  page is reported as stale rather than scored;
- the local reader receives no block-detection score, because it does not
  classify page structure and a fabricated number would misrepresent it;
- cropped captures are aggregated separately from complete ones, because a
  cropped photograph caps achievable accuracy for every system equally.

The harness cannot produce the transcriptions themselves. Until a person
types them, every aggregate in the report is empty by construction.

The reported `ProjectDataError` at the layout-loading boundary is not
reproducible in a fresh canonical process: the active extraction and all 14
layout-history snapshots validate, and a fresh Streamlit AppTest run renders
Import & Review with zero exceptions. The available evidence is most
consistent with a long-running Streamlit process retaining an older strict
Pydantic schema while a newer process wrote the current artifact, although the
redacted traceback does not expose the underlying validation error and makes
that diagnosis an inference. MDCS now revalidates the full serialized
`LayoutDocument` before any save can replace an existing file. Page renderers
also catch `ProjectDataError`, preserve the project folder, and give a restart
and recovery message rather than falling through to Streamlit's redacted crash
screen.

On 2026-07-27, all **16** current structured-layout files—the active
extraction, one structured correction, and 14 extraction-history snapshots—
validated in `.venv`. A fresh Streamlit AppTest rendered Overview, Import &
Review, Compare & Review, and Export with zero exceptions and zero error
elements.

The active page's four saved reading/layout observations no longer render as
four full-width blue alerts. They appear in one collapsed **Technical page
notes (4)** section, remain available for troubleshooting, and do not change
persisted content. Actionable state remains prominent: the independent crop
warning beside the photograph is still visible. The regression test also
proves that duplicate technical notes are shown only once without rewriting
the stored artifact.

The first live browser refresh after that UI change still showed the four old
alerts because the existing Streamlit process had retained the prior imported
module. After confirming that the exact port-8501 listener belonged to this
MDCS workspace, it was stopped with `SIGTERM` and restarted with
`.venv/bin/streamlit run app.py --server.headless true --server.port 8501`.
A local headless-Chrome/CDP check of the replacement process found zero old
technical alerts, exactly one **Technical page notes (4)** section, confirmed
that section was collapsed, found the Digitization Studio, and found zero
rendered exceptions. The replacement server was left running on
`127.0.0.1:8501`.

The accurate-reading controls now use concise, vendor-neutral copy. The
primary workflow no longer names the provider or describes API-key storage,
response-storage requests, image-detail settings, or the internal second-pass
implementation. It retains the necessary consent boundary: accurate reading
starts only after the user presses the button, sends only the selected page to
the configured AI service, and keeps uncertain wording separate for review.
A live browser check confirmed that the concise disclosure is present, the old
caption and technical terms are absent, the Digitization Studio renders, and
there are zero rendered exceptions.

The Overview workflow is now actionable: **Import pages** and **Check every
character** open Import & Review, **Compare versions** opens Compare & Review,
and **Download copies** opens Export. The sidebar shows the selected batch and
offers **＋ New Batch**; creating one selects an empty numbered batch and opens
its upload workflow. Page, reference, comparison, reviewed-version, and export
inputs are selected through the active batch boundary, so switching batches
does not silently mix their texts or decisions.

Mistaken uploads can now be removed from a batch only after an explicit
per-page checkbox. This is a recoverable removal: the page disappears from the
active workflow and downloads, while every local source and derived artifact
remains in place. The collapsed **Removed pages** section can restore it with
its prior order and work. No permanent-delete control was added.

After restarting the actual port-8501 server, the local command
`node /private/tmp/mdcs_cdp_batch_workflow_check.mjs` verified at 1600 × 1200
that Batch 1 with one page and **＋ New Batch** are visible, all four workflow
buttons render, **Import pages** reaches Import & Review, the organizer exposes
a confirmation-gated remove action, document and viewport widths both equal
1600 pixels, and both checked pages have zero rendered exceptions. The check
did not press New Batch, confirm removal, upload an image, or call an external
service. A post-check manifest audit still found exactly one page, zero
archived pages, and no persisted batch fields; the compatibility layer
therefore has not rewritten or moved the active pilot data.

The page-reading result contract now uses one `ReadingBatchResult` object at
both batch and single-page call sites. A partially migrated revision attempted
to unpack that object as a legacy three-item tuple and raised the reported
`TypeError`. Both call paths now consume named result fields and are exercised
by Streamlit smoke tests.

An unread-page provenance defect is resolved. `layout_status()` previously
defaulted to `local_tesseract` whenever no structured extraction existed, so
an uploaded page with no OCR or layout artifact was labelled **Rough local
draft** and received a corruption warning. The status now carries an explicit
`has_reading` boundary. Unread pages show **Not read yet**, no technical note
or rough-reader error, and the first-use **Read Accurately with AI** /
**Create Rough Local Draft** actions. Compare and Export treat those pages as
missing rather than rough or source-checkable.

After restarting the port-8501 process, the local command
`node /private/tmp/mdcs_cdp_unread_state_check.mjs` selected the real unread
Page 5 in Batch 5 and confirmed **Waiting to be read**, **Not read yet**, the
two first-reading actions, no rough badge, no false rough-reading error, no
technical-note section, equal 1600-pixel page and viewport widths, and zero
rendered exceptions. The check pressed no reading action and sent no
manuscript data externally.

### Known environment drift

A second folder, `venv/`, is stale. Running the same suite there produced seven
test-module import errors because at least `pydantic` and `python-docx` were
missing. This is an environment-sync failure, not evidence that the 58 tested
behaviors are broken. Remove or rebuild the duplicate only after confirming it
is not being used by an active process.

### Framework and browser verification

The deprecated `st.components.v1.html` calls have been replaced with
`st.iframe`, and `requirements.txt` now requires Streamlit 1.60 or newer. The
canonical test run no longer emits the deprecated-embedding warning.

A headless-browser check at **1600 × 1200** exercised Import & Review in both
light and dark modes. It found no rendered error and no horizontal overflow.
The check also exposed a light-mode expander-header contrast defect; the shared
theme now explicitly styles `details` and `summary`, and the follow-up check
reported a white expander background with dark text in light mode and a dark
surface with light text in dark mode.

On 2026-07-26, a follow-up **1600 × 1200** headless-browser check loaded the
current Import & Review page after the new verification UI changes. It found
zero rendered errors, exactly matched the viewport and page scroll widths
(1600 pixels), and the light editor, page viewer, action row, and `#464836`
sidebar rendered without clipping. A page containing live proposals was
exercised through Streamlit's test harness rather than sent to a provider.

On 2026-07-26, a further **1600 × 1200** headless-browser check inspected the
AI-first controls against the active local project without pressing any page
reading action. It rendered **Read Accurately with AI** and **Create Rough
Local Draft** as distinct actions, labelled the persisted Tesseract result
**Rough local draft**, labelled its percentage **not accuracy**, and exposed
the explicit per-page accurate reread. The browser reported zero rendered
errors and equal 1600-pixel viewport and document widths in light mode. No
manuscript data was transmitted.

On 2026-07-26, the new Digitization Studio was exercised against a disposable
local project in a real headless Chrome session. At **1600 × 1200**, direct
typing created a session-only draft, the draft survived an image-view rerun,
Save Corrections persisted the complete validated page, the Akan/Twi bar
inserted `Ŋ` at the live caret, and Revert draft removed the temporary
character without undoing the saved text. Light and dark editor palettes
rendered with the intended `#464836` shell; the dark document measured
`rgb(32, 34, 30)` with `rgb(241, 242, 236)` text. At **390 × 844**, the source
and editor stacked at 358 pixels wide, sticky positioning was disabled, and
the page, studio, and toolbar reported no horizontal overflow. At
**1920 × 1200**, the toolbar stayed on one 57-pixel row with matched client and
scroll widths, Compare opened the first-extraction diff, and Export opened the
existing HTML, Markdown, and book-style PDF downloads without a rendered
error.

The editor uses Streamlit 1.60's locally registered Components v2 API; it adds
no third-party editor or runtime CDN. Static trusted HTML/CSS/JavaScript is
separate from manuscript JSON. Browser nodes are populated with plain-text DOM
properties, rich clipboard content is reduced to text, and arbitrary
formatting HTML is not canonicalized. The MVP supports semantic section
styling rather than arbitrary inline bold/italic runs; adding inline marks
would require a reviewed allowlisted data model, not saved browser HTML.

On 2026-07-26, a **1600 × 1200** headless-browser check loaded the persisted
live OpenAI extraction and its book-style preview. The browser reported zero
rendered errors and no horizontal overflow; the preview contained
`Ɔdomankoma`, the explicit `⟦unclear⟧` markers, and the same canonical block
text used by exports. It omitted the unaccepted displaced-strip fragment and
did not invent a “Drum Poetry Passages” heading. This check also exposed that
an unconfirmed rough rebuild could replace a saved AI extraction; the AI
artifact was restored from layout history and rough replacement now requires
an explicit confirmation.

On 2026-07-29, after the owner reported unreadable elements when switching
appearance (including the reopen-sidebar arrow disappearing in the light
appearance), a scripted **1600 × 1200** raw-CDP audit measured Import &
Review in both appearances against a disposable project on a separate port.
It computed WCAG contrast for every visible text node (with alpha-composited
backgrounds), for the header controls, and for the collapsed-sidebar expand
arrow, and it exercised collapse → expand and the appearance toggle live.
The audit confirmed the failure class — Streamlit themes its own chrome and
alert surfaces from the browser preference rather than the in-app toggle,
and an info alert measured **2.57:1** — and after the fix it reports **zero**
text-contrast failures in either appearance, the expand arrow at **15.9:1**
dark and **14.8:1** light, and the warning alert at **12.1:1 / 13.1:1**.
`apply_theme()` now restates the header buttons, expand/collapse controls,
status widget, alert surfaces (tinted per severity with ordinary page text),
sidebar toggle track, unselected sidebar radio rings, tooltips, and toasts
from the MDCS tokens; sets `color-scheme` so native widgets follow the
toggle; slightly deepens the light muted tone to `#5F6359` (≥ 4.5:1 on every
light surface); and adds a translucent blurred header, themed scrollbars,
and reduced-motion-respecting appearance transitions. The audit script is
reusable at `scratchpad/theme_audit/audit.mjs` in the session workspace and
its method is recorded in EL-044.

### Version control

The project is now a Git repository on `main`, with a public GitHub remote at
`https://github.com/NarhAyiku/MDCS---Manuscript-Digitization-and-Comparison-System`.
Local `main` tracks `origin/main`. The audited initial baseline commit
`326c0ef` was pushed and verified against the remote branch. The repository
excludes `.env`, `.streamlit/secrets.toml`, both virtual environments, Python
caches, and the private `manuscript_project/` working data.

## Active pilot evidence

As of 2026-07-31 (evening), the full-manuscript machine-reading campaign is
**complete**. Batch-0006 (the owner's 341-page photograph set) and Batch 5
(12 pages) both hold an accurate AI reading for every page:

- **batch-0006: 341 of 341** pages accurate (292 `openai:gpt-5.6-sol`, 49
  `claude` from the interim provider period), with the independent close-up
  check successful on **all 341**;
- **batch-0005: 12 of 12** pages accurate (`openai`), close-up checks now
  successful on all 12 after `scripts/mdcs_reverify.py` repaired the three
  EL-042 pages without re-buying their extractions — the retries produced
  real review signals (for example 3 disputed and 3 unclear close-ups on
  one page) rather than blanket confirmations;
- after the owner funded the OpenAI account and the provider fell back to
  OpenAI-first (no `MDCS_VLM_PROVIDER` set), the capped-payload runs
  completed 279 pages across two legs (~99 and 180 pages) with exactly
  **one** page failure — a reading-order `ValidationError` — which a single
  retry fixed. One mid-run silent process death (~37%, on battery) was
  restarted with no loss because every page commits as it lands;
- all rough fallbacks written by the EL-046 failed runs were replaced by
  accurate readings via the `not-accurate` re-selection.

Every page remains a **machine reading, not a verified transcription**:
0 pages are source-checked, the ground-truth corpus still holds zero human
transcriptions, and disputed/unclear close-up verdicts await reviewer
decisions in the app. The next milestone is unchanged: human diplomatic
transcriptions for the 10–20 page evaluation set, then CER/WER against
them.

### Earlier batch state (2026-07-29)

As of 2026-07-29 the local project contained two batches — Batch 1 (one
page) and Batch 5 (12 pages) — after the owner deleted nine empty batches
with the new recoverable control (EL-041).

Batch 5 is now fully read. After the user directed that every uploaded page
be transcribed toward the one-book goal, the seven waiting pages were
processed in one explicitly authorized
`scripts/mdcs_read_all.py --send-to-ai` run:

- **12 of 12** non-archived pages hold structured OpenAI `gpt-5.6-sol`
  readings (5 from earlier sessions, 7 from this run);
- the run completed with **zero failed pages**, **73,026** total tokens
  across the seven pages (whole-page plus any close-up usage), and
  whole-page latencies between **41.7 s** and **78.2 s**;
- the independent close-up check succeeded on nine pages and was
  unavailable on pages at order **3** (from an earlier session), **4**, and
  **5**, which the workspace flags for careful review (EL-042);
- the one-book exports build with **all 12 pages**: formatted HTML
  (30,854 bytes) and book-style PDF (57,921 bytes), **3,074** words in the
  compiled manuscript, **0** pages missing;
- **0** pages are source-checked, so Export still labels downloads a draft
  transcription.

The batch is therefore machine-complete but editorially a draft: no reading
has been measured against human ground truth, and the ground-truth corpus
still holds zero human transcriptions.

### Earlier Batch 1 pilot evidence

The earlier saved structured correction has the same block text, labels,
types, and repair-acceptance choices as the underlying AI extraction: zero of
10 blocks differ, all eight close-up alternatives remain review-only, and the
overlay reconstruction remains unaccepted. Saving this correction proves only
that it was persisted; it does not prove that a reviewer checked it against
the photograph.

The authorized live whole-page plus close-up run preserved the major block
structure and most visible Ghanaian orthography, stopped cropped lines with
`⟦unclear⟧`, and kept reconstructed tape wording out of canonical text.
The persisted whole-page artifact records prompt
`mdcs-layout-v4-literal`; the follow-up close-up artifact records
`mdcs-crop-verification-v4-occurrence-literal`, and the next full reread will
use the current `mdcs-layout-v5-occurrence-literal` contract.
However, source comparison found visible errors including `folklore` for
printed `folk-lore`, `Borebore` for body `Bɔrebɔre`, `Ɔboo` for `Ɔbɔɔ`,
`Kwawu` for `Kwawuo`, and `Ɔdomankoma` where footnote 8 deliberately prints
plain `Odomankoma`. The occurrence-aware close-up rerun proposed corrections
for the latter four classes without applying them. The page therefore remains
a candidate transcription, not a perfect or source-checked page.

The photograph cuts nearly every line at the right edge, has glare, and has
overlapping or displaced paper strips. Missing pixels cannot be recovered
reliably by any API. The capture warning correctly prevents completeness
certification; an uncropped recapture is required before the page can achieve
CER/WER 0 against a human-verified diplomatic transcript.

The displayed “Character difference rate” compares a human-edited page with
its first machine reading. That is a proofreading-change metric, not a true
CER score against verified ground truth.

## Environment and API state

Only variable names and presence were inspected; no secret value is recorded
here.

| Item | State | How to use it well |
|---|---|---|
| `OPENAI_API_KEY` in `.env` | Present and non-empty | `app.py` now calls a narrow `python-dotenv` helper at startup. Existing process variables win, values are never returned or logged, and `MDCS_LOAD_DOTENV=0` disables loading for tests or managed deployments. |
| `GEMINI_API_KEY` in `.env` | Present and non-empty | No Gemini SDK or provider adapter exists. The key currently does nothing in MDCS. |
| OpenAI Python package | Installed in `.venv` (`2.48.0` at verification) | The accurate page-reading boundary uses the Responses parse helper with structured Pydantic output. |
| `python-dotenv` | Installed in `.venv` (`1.2.2`) and declared in `requirements.txt` | Only the explicit project `.env` path is loaded; configuration tests cover opt-out and non-overwrite behavior. |
| Gemini Python SDK | Not installed | Do not add it only because a key exists; first create a provider-neutral benchmark and privacy/cost criteria. |
| `.streamlit/secrets.toml` | Not present | Still supported as an alternative private configuration path; the example file is included. |
| Secret ignore rules | Present | `.env` and `.streamlit/secrets.toml` are listed in `.gitignore`. |
| `.env` permissions | `-rw-r--r--` | Tighten to owner-only before treating this machine as a secure working environment. |

After the user explicitly authorized external manuscript transfer, the active
page was sent to OpenAI as one original-detail full-page image and then as nine
locally prepared close-up crops. The full medium-reasoning pipeline completed
and was persisted with response IDs, request fingerprints, token usage, and
consent scope but no key value. A later occurrence-aware close-up pass took
**63.38 seconds** and used **7,458 total tokens**, producing eight review-only
alternatives. The initial whole-page plus close-up run used **18,589 total
tokens** across both responses. An `xhigh` whole-page experiment was stopped
after more than eight minutes without a response and produced no candidate
artifact; `xhigh` is not suitable as the interactive default on this evidence.

The live run proves provider connectivity, strict structured parsing,
persistence, facsimile rendering, proposal quarantine, and export parity. It
does **not** prove exact transcription. The saved page remains unverified
against human ground truth and visibly contains source errors. The earlier
user-provided polished transcription remains a presentation example, not
ground truth for pixels missing from the photograph.

### API decision

- **Continue the existing OpenAI integration** on a small, explicitly
  authorized pilot, now using the measured medium-reasoning path. Measure
  transcription/layout quality, latency, and cost per page against human
  ground truth.
- **Keep Gemini as a benchmark candidate**, not a second hard-coded path. Add
  it only behind the same provider interface and compare it on identical
  ground-truth pages.
- **Defer additional cloud OCR APIs** until the evaluation set shows a specific
  failure that local OCR plus the current vision path cannot solve. More APIs
  will not restore cropped text or replace human verification.

## Highest-priority next milestone

Build a 10–20 page evaluation set representing clean, faded, skewed, damaged,
footnoted, and special-layout pages. For each page, preserve:

1. the original photograph and a capture-quality decision — **implemented**
   (`capture_decision` and `page_traits` on `GroundTruthPage`);
2. a human-verified diplomatic transcription — **storage implemented, no
   transcription written yet**;
3. expected page blocks and reading order — **implemented**
   (`expected_blocks`);
4. local Tesseract output — **already stored and scored**;
5. authorized provider outputs with model, prompt, cost, and latency
   metadata — **implemented**; latency is now measured at the request
   boundary, and token usage was already persisted;
6. CER, WER, block-detection accuracy, review time, and failure notes —
   **CER, WER, and block precision/recall/F1 implemented**; review time and
   structured failure notes are not yet captured.

The measurement half is done: `scripts/mdcs_eval.py report` produces a
deterministic JSON/Markdown comparison of local OCR against each stored
provider reading, excluding unaccepted reconstructed wording exactly as
exports do.

The milestone is **not** complete. It now blocks on human work that no code
can substitute for: typing 10–20 diplomatic transcriptions. The next
concrete step is to choose the pages, recapture any that are cropped, and
run `template` → fill → `add` for each.

## Proposed bulk-processing architecture

The repository now includes
[`bulk_processing_architecture.md`](../bulk_processing_architecture.md), a
reality-checked design for processing hundreds of pages without tying work to
a Streamlit script run. This is **architecture only**; no background worker,
SQLite job queue, Gemini adapter, or new renderer was implemented by that
document.

The design keeps the existing `ProjectStore`, strict layout models, local OCR
fallback, review-only repairs, and Unicode-safe exporters. It proposes a
separate supervised worker, a SQLite orchestration store with task leases and
idempotency fingerprints, explicit batch consent and budget snapshots,
provider-neutral OpenAI/Gemini adapters, risk-prioritized human review, and
draft versus publication export gates.

The supplied Gemini/`ThreadPoolExecutor` prototype was not added. Its thread
pool would still block the calling Streamlit run, its claimed bounding boxes
are absent from its schema, its claimed cleaning and headless rendering stages
do not exist, TIFF bytes are mislabeled as JPEG, reconstructed tape text can
enter canonical output, and OCR strings are interpolated into remote-dependent
HTML without escaping. The architecture records the safe replacement for each
issue.

## Prioritized backlog

### P0 — do before adding broad features

1. Choose one environment (`.venv`), add a lightweight doctor check, and remove
   duplicate-environment ambiguity.
2. Tighten the local `.env` file from `0644` to owner-only permissions after
   confirming no other local account or service relies on its current mode.
3. Extend the implemented repeated-edge crop warning with validated blur,
   glare, skew, and minimum-readable-text checks.
4. Surface stored low-confidence word boxes directly over the page viewer.
5. ~~Add ground-truth CER/WER and layout evaluation across the pilot set.~~
   The harness exists and is tested; **write the transcriptions**. Nothing
   about accuracy can be claimed until this is done.
6. Expand the completed one-page authorized OpenAI check to a cost-limited
   10–20 page pilot with human-verified diplomatic transcripts.
7. Expose the evaluation set in the Streamlit UI so transcriptions can be
   typed beside the photograph instead of edited as JSON files.

### P1 — after accuracy is measurable

1. Align reference text hierarchically by page/section before token-level diffs.
2. Expose the tested full project ZIP as a backup download and define restore
   validation.
3. Create a provider interface and benchmark Gemini only if it can improve a
   measured failure mode.
4. Add per-page quality triage and “review next riskiest page.”
5. Define a release/tag policy and perform a clean-clone recovery check from
   GitHub before treating the remote as a tested restore path.

### P2 — scale and production work

- Implement Phase A of the proposed bulk architecture: SQLite job state, a
  separate local worker, cancellation, task leases, and restart recovery;
- SQLite full-text search;
- multi-project management;
- provider-neutral background processing and resumable jobs;
- encrypted storage, authentication, roles, and audit events;
- automated backups and restore drills;
- deployment monitoring and provider-budget controls;
- EPUB and automatic page-to-reference mapping.

## Resume checklist for the next context window

1. Read this file and `ERROR_LEARNING.md`.
2. Inspect the current source/artifacts instead of assuming this snapshot is
   still exact.
3. Activate `.venv` and run the canonical test command.
4. Pick the first unresolved P0 item relevant to the user’s request.
5. Update this handoff and append any reusable lesson before finishing.
