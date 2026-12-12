# MDCS Error and Learning Ledger

Last reviewed: **2026-10-09 (Africa/Accra)** — EL-156 added (the blank dark page after a door was the browser's wait, not the script's; a ready hook on DOMContentLoaded waits for the whole bundle); **2026-10-08 (Africa/Accra)** — EL-153 added (the review page said everything at one weight, twice, and `str()` erased the notice tiers); EL-152 added (a column declared only in an alter block is one the schema guard cannot see); **2026-10-08 (Africa/Accra)** — EL-151 added (all three pages ever lost died in the schema; the reading order is now repaired, not demanded); **2026-10-08 (Africa/Accra)** — EL-150 added (a bounding box 3.8% past the page edge threw away a read page, and a book with a gap is a draft); **2026-10-08 (Africa/Accra)** — EL-149 added (the sign-in cookie never reached a browser: st.iframe refuses height=0 and the error was swallowed); **2026-10-08 (Africa/Accra)** — EL-148 added (.dockerignore still excluded site/ from the image); **2026-10-08 (Africa/Accra)** — EL-146 and EL-147 added (render.yaml is live configuration; a binary copied from another image carried a capability Render refuses); **2026-10-08 (Africa/Accra)** — EL-143 added (the site's type was never tested where the alphabet lives); **2026-10-01 (Africa/Accra)** — EL-123 to EL-127 added from the first user-acceptance test of the finished book (747-page sourcebook, cloud book a1159938): downloads offered with no check; the whole book set in the wrong face by 62 characters; index pages deleted as contents and a *versus* read as a folio; quotations and short lines broken by honoured line endings; an upload that could never complete after a re-selection, and a give-up that never ended. Earlier: **2026-09-30 (Africa/Accra)** — EL-122 added and EL-067 resolved (a password reset and a Google sign-in each depended on state the round trip does not carry); EL-121 added (a hard refresh was a sign-out, because Streamlit keys a session to a socket); EL-119 and EL-120 added (an unreadable photograph reads as a dropped connection; an iframe asks the OS for the appearance), EL-117 closed; EL-118 added earlier: the lifted ceiling let 738 of 757 pages read in ten minutes, then cancelled the rest mid-flight; EL-115 to EL-117 added earlier the same day Earlier: **2026-10-09 (Africa/Accra)** — EL-155 added (the person saw the framework's traceback and its 502 dialog; now one calm message with a reference, and a reconnecting notice); EL-154 added (the fidelity columns were never created on the live database, and the whole finished-book page crashed with the section that read them); **2026-10-08 (Africa/Accra)** — EL-153 added (the review page said everything at one weight, twice, and `str()` erased the notice tiers); EL-152 added (a column declared only in an alter block is one the schema guard cannot see); **2026-10-08 (Africa/Accra)** — EL-151 added (all three pages ever lost died in the schema; the reading order is now repaired, not demanded); **2026-10-08 (Africa/Accra)** — EL-150 added (a bounding box 3.8% past the page edge threw away a read page, and a book with a gap is a draft); **2026-10-08 (Africa/Accra)** — EL-149 added (the sign-in cookie never reached a browser: st.iframe refuses height=0 and the error was swallowed); **2026-10-08 (Africa/Accra)** — EL-148 added (.dockerignore still excluded site/ from the image); **2026-10-08 (Africa/Accra)** — EL-146 and EL-147 added (render.yaml is live configuration; a binary copied from another image carried a capability Render refuses); **2026-10-08 (Africa/Accra)** — EL-143 added (the site's type was never tested where the alphabet lives); **2026-10-01 (Africa/Accra)** — EL-123 to EL-127 added from the first user-acceptance test of the finished book (747-page sourcebook, cloud book a1159938): downloads offered with no check; the whole book set in the wrong face by 62 characters; index pages deleted as contents and a *versus* read as a folio; quotations and short lines broken by honoured line endings; an upload that could never complete after a re-selection, and a give-up that never ended. Earlier: **2026-09-30 (Africa/Accra)** — EL-122 added and EL-067 resolved (a password reset and a Google sign-in each depended on state the round trip does not carry); EL-121 added (a hard refresh was a sign-out, because Streamlit keys a session to a socket); EL-119 and EL-120 added (an unreadable photograph reads as a dropped connection; an iframe asks the OS for the appearance), EL-117 closed; EL-118 added earlier: the lifted ceiling let 738 of 757 pages read in ten minutes, then cancelled the rest mid-flight; EL-115 to EL-117 added earlier the same day

This is an append-only record of failures and reusable lessons. It exists so a
new context window does not repeat old mistakes or mistake confidence for
evidence.

## Entry format

Every new entry must include:

- a stable `EL-###` identifier and date;
- status: `Open`, `Mitigated`, `Resolved`, or `Superseded`;
- the observation and its evidence;
- the reusable lesson;
- the prevention or next verification step.

Never include API-key values, unrestricted provider responses, or private
manuscript text. Do not delete resolved entries; append a dated resolution.

---

## EL-001 — Duplicate Python environments can create false code failures

- **Date:** 2026-07-25
- **Status:** Open
- **Area:** Dependencies and testing
- **Observation:** `venv/bin/python -m unittest discover -s tests -v` failed
  while importing all seven test modules. At least `pydantic` and
  `python-docx` were missing.
- **Evidence:** The identical command under `.venv/bin/python` ran 56 tests
  successfully. `.venv` contains Pydantic 2.13.4 and OpenAI 2.48.0.
- **Learning:** A red test command is not automatically a product regression.
  First establish which interpreter and dependency set ran it.
- **Prevention / next check:** Treat `.venv` as canonical, add a doctor command
  that reports the interpreter and required imports, then safely remove or
  rebuild `venv/`.

## EL-002 — A populated `.env` file does not configure this app

- **Date:** 2026-07-25
- **Status:** Open
- **Area:** Configuration
- **Observation:** `.env` contains non-empty `OPENAI_API_KEY` and
  `GEMINI_API_KEY` entries, but `vlm_diagnostics(secrets={})` reports the
  OpenAI service is not configured in the running process.
- **Evidence:** `python-dotenv` is not installed, and `mdcs/vlm.py` resolves the
  OpenAI key only from an explicit argument, `os.environ`, or Streamlit
  secrets.
- **Learning:** Credential presence, credential validity, SDK installation, and
  application wiring are four separate states.
- **Prevention / next check:** Choose one documented path: private Streamlit
  secrets, shell-exported environment variables, or a tested dotenv loader.
  Add a non-sensitive readiness test that never returns the key.

## EL-003 — Ignoring a secret file is necessary but not sufficient

- **Date:** 2026-07-25
- **Status:** Open
- **Area:** Security
- **Observation:** `.env` and `.streamlit/secrets.toml` are correctly ignored,
  but the current `.env` mode is `-rw-r--r--`.
- **Evidence:** Local filesystem metadata and `.gitignore`.
- **Learning:** Version-control exclusion prevents one leak path; local read
  permissions, terminal output, logs, screenshots, backups, and external API
  requests remain separate risks.
- **Prevention / next check:** Restrict secret files to the owner, keep values
  out of docs/tests/logs, rotate any key exposed elsewhere, and add a
  pre-commit secret scan after version control exists.
- **Follow-up 2026-10-01 (Claude, onboarding audit):** `stat` now shows
  `.env`, `.env.backup-20260829` and `.env.backup-20260830` at `-rw-------`
  (owner-only); the permission half is done. Still open: no pre-commit secret
  scan. The repository was public until 2026-10-09 (EL-038); it is private now.

## EL-004 — OCR confidence is not transcription accuracy

- **Date:** 2026-07-25
- **Status:** Open
- **Area:** Quality measurement
- **Observation:** The active page reports 84.28 mean Tesseract confidence,
  439 words, and 67 low-confidence words. The Overview labels the aggregate as
  “Average Text Quality.”
- **Evidence:** The persisted OCR artifact and Overview implementation.
- **Learning:** Engine self-confidence can rise while spelling, punctuation,
  diacritics, reading order, or segmentation remain wrong. It must not support
  an accuracy claim.
- **Prevention / next check:** Rename or explain the metric as OCR confidence,
  then add human-ground-truth CER, WER, and layout metrics.

## EL-005 — Missing source pixels cannot be repaired by a better API

- **Date:** 2026-07-25
- **Status:** Open
- **Area:** Capture quality
- **Observation:** The active 576 × 1280 photograph visibly cuts off text along
  the right edge.
- **Evidence:** Visual inspection of the persisted raw image.
- **Learning:** OCR and vision models may guess plausible continuations, but
  they cannot provide reliable diplomatic transcription for content that was
  never captured.
- **Prevention / next check:** Add pre-OCR crop/blur/glare/skew checks and ask
  for a recapture before extraction. Any possible repair must remain a
  separately reviewed suggestion.

## EL-006 — Collected quality evidence has little value if reviewers cannot see it

- **Date:** 2026-07-25
- **Status:** Open
- **Area:** Review UX
- **Observation:** OCR persists low-confidence words and bounding boxes, but
  the current review UI does not consume `low_confidence_words`.
- **Evidence:** The field is produced and stored in `mdcs/core.py`; repository
  search finds no page/UI use.
- **Learning:** A count does not tell the reviewer where the risky text is.
- **Prevention / next check:** Overlay clickable risk boxes on the zoomable
  source, connect each box to editable text, and let reviewers clear or
  confirm each item.

## EL-007 — Plain OCR text is not enough to recover page structure

- **Date:** 2026-07-25
- **Status:** Open
- **Area:** Layout reconstruction
- **Observation:** The active page visibly includes a header, ordinary
  paragraphs, a numbered special passage, and footnotes. Its local fallback
  layout contains only one header and one body paragraph.
- **Evidence:** Visual inspection and the persisted local layout artifact.
- **Learning:** Inferring book structure from a flat OCR string and blank lines
  loses semantic regions even when many words are readable.
- **Prevention / next check:** Evaluate region-aware local segmentation and the
  structured vision path against expected block labels and reading order.

## EL-008 — Mocked provider tests do not prove live manuscript quality

- **Date:** 2026-07-25
- **Status:** Open
- **Area:** External API validation
- **Observation:** OpenAI request construction, validation, refusals,
  incompleteness, metadata, and model selection are well tested with injected
  fake clients. The active project extraction is still local Tesseract.
- **Evidence:** `tests/test_vlm.py`, the 56-test run, and the active layout
  metadata.
- **Learning:** Boundary tests prove our code’s contract; they do not prove
  credentials, model availability, latency, cost, or transcription quality on
  real pages.
- **Prevention / next check:** With explicit permission, run a small
  cost-limited pilot on representative pages and compare against human ground
  truth. Never silently send manuscript data.

## EL-009 — Generative repairs must never silently enter canonical text

- **Date:** 2026-07-25
- **Status:** Mitigated
- **Area:** Text integrity
- **Observation:** Damaged, taped, or cropped text invites a vision model to
  produce plausible but unsupported wording.
- **Evidence:** The extraction prompt, schema, layout conversion, editor, and
  exporters all model reconstructed fragments separately. The schema requires
  human review, and final exports omit unaccepted repairs.
- **Learning:** Reconstruction is an editorial proposal, not transcription.
- **Prevention / next check:** Preserve this invariant in every future provider
  and export. Add regression tests whenever block or export logic changes.

## EL-010 — Passing tests can still reveal a dated framework dependency

- **Date:** 2026-07-25
- **Status:** Open
- **Area:** Framework compatibility
- **Observation:** All 56 tests pass, but Streamlit repeatedly warns that
  `st.components.v1.html` should be replaced with `st.iframe`; the warning’s
  stated removal date is already past.
- **Evidence:** Streamlit smoke-test output and calls in the review UI.
- **Learning:** Warnings are forward-failure signals and must be tracked even
  when the suite is green.
- **Prevention / next check:** Migrate each embedded viewer/diff to the
  supported API, visually verify sizing and scrolling, and require a clean
  smoke-test warning baseline.

## EL-011 — Whole-document token alignment can create cascading review errors

- **Date:** 2026-07-25
- **Status:** Open
- **Area:** Reference comparison
- **Observation:** `build_review_segments` runs one `SequenceMatcher` over the
  full reference and manuscript token streams.
- **Evidence:** `mdcs/review.py`.
- **Learning:** A missing/reordered page or repeated phrase can shift alignment
  far beyond the true difference and make per-segment choices misleading.
- **Prevention / next check:** Map page and section boundaries first, then align
  within each mapped region. Add repeated-paragraph, missing-page, and
  reordered-page tests.

## EL-012 — A backup capability is incomplete until a user can use and restore it

- **Date:** 2026-07-25
- **Status:** Open
- **Area:** Recovery
- **Observation:** `ProjectStore.build_export_package()` creates and tests a
  useful ZIP, but the Export page does not expose that package, and there is no
  restore path.
- **Evidence:** Core and export-page source plus
  `test_export_package_has_manifest_quality_and_per_page_text`.
- **Learning:** Internal serialization is not yet a recovery workflow.
- **Prevention / next check:** Add an explicit project-backup download, define
  a versioned restore validator, and perform a restore drill on a copied
  project before calling backup complete.

## EL-013 — Local files without version control are not a durable build history

- **Date:** 2026-07-25
- **Status:** Open
- **Area:** Change safety
- **Observation:** `git rev-parse --show-toplevel` reports that the MDCS
  directory is not a Git repository.
- **Evidence:** Git diagnostic run from the project root.
- **Learning:** Context documents explain state, but they do not provide diffs,
  rollback, branches, or protection from accidental overwrites.
- **Prevention / next check:** After auditing ignore rules and secrets,
  initialize a private repository or place MDCS under an existing private
  repository. Commit a known-good baseline with the 56-test result.

## EL-014 — Framework warnings can identify real compatibility debt before tests fail

- **Date:** 2026-07-25
- **Status:** Resolved
- **Area:** Framework compatibility
- **Observation:** The passing suite repeatedly warned that
  `st.components.v1.html` was deprecated and named a removal date that had
  already passed.
- **Evidence:** The review UI now uses Streamlit 1.60 `st.iframe` for the
  zoomable source, facsimile, and character diff. The canonical 58-test run
  completed without the deprecated-embedding warning.
- **Learning:** A clean assertion result is only one compatibility signal.
  Actionable framework warnings need an owner and a verification step.
- **Prevention / next check:** Keep Streamlit's minimum supported version
  aligned with APIs used by the app, and treat new deprecation warnings as
  regression findings. This entry resolves the implementation debt recorded
  in EL-010 without removing that historical entry.

## EL-015 — Theme correctness requires checking component internals in a real browser

- **Date:** 2026-07-25
- **Status:** Resolved
- **Area:** Review UX and accessibility
- **Observation:** Unit and Streamlit smoke tests passed, but a browser
  screenshot showed open editor expanders retaining a dark framework
  background in light mode while their text had already switched to the light
  palette.
- **Evidence:** A 1600 × 1200 browser check measured the conflicting computed
  colors. After styling expander `details` and `summary`, the follow-up check
  measured a white background with dark text in light mode and visually
  verified the dark-mode editor as well. Neither mode had horizontal overflow.
- **Learning:** Root color variables do not guarantee that nested framework
  controls inherit the intended palette. DOM-level components can retain
  theme-specific internal styles that smoke tests do not evaluate.
- **Prevention / next check:** Keep browser checks for both themes in the
  release checklist, including inputs, open expanders, alerts, navigation, and
  embedded views. Automate contrast assertions when browser testing becomes
  part of the repository.

## EL-016 — Parallel text representations need one explicit downstream precedence rule

- **Date:** 2026-07-25
- **Status:** Resolved
- **Area:** Data integrity
- **Observation:** Structured vision output could be persisted and rendered in
  the editor while the plain comparison/export pipeline still preferred the
  older local Tesseract text when no human correction existed.
- **Evidence:** `ProjectStore.effective_text()` now selects human correction
  first, then accepted structured extraction text, then local OCR. The
  advanced-reconstruction app test verifies that the online structured text is
  also the effective downstream text.
- **Learning:** Adding a richer representation is incomplete if existing
  consumers silently continue reading a lower-priority source.
- **Prevention / next check:** Preserve and test the canonical order—human
  correction, structured extraction, local fallback—whenever storage,
  comparison, or export code changes.

## EL-017 — Service readiness is not permission to send manuscript data

- **Date:** 2026-07-25
- **Status:** Mitigated
- **Area:** Privacy and external APIs
- **Observation:** An installed SDK and available credential can make advanced
  reconstruction technically ready, but those states do not express consent
  to transmit a manuscript photograph.
- **Evidence:** “Use advanced page reconstruction” now defaults off even when
  the service is ready. The UI explains the transfer, and only the explicit
  Enhance action with that toggle enabled calls the provider. No active
  manuscript page was sent during verification.
- **Learning:** Capability detection must not silently become authorization.
- **Prevention / next check:** Keep outbound processing opt-in per workflow,
  preserve the disclosure, and add an audit event before any future background
  or batch provider integration.

## EL-018 — A fluent “cleaned” page can silently become an invented edition

- **Date:** 2026-07-26
- **Status:** Mitigated in code; real-page verification still open
- **Area:** Text integrity and multimodal verification
- **Observation:** A polished AI reading supplied as a quality target contains
  complete prose where the active photograph is cut off at the right edge and
  includes an editorial heading (“Drum Poetry Passages”) that is not visibly
  printed on the source page.
- **Evidence:** The persisted 576 × 1280 photograph has repeated local text
  detections at the right boundary. The new prompt explicitly forbids invented
  labels and cropped continuations. Verified mode now re-reads locally prepared
  close-ups without receiving the first-pass wording, then deterministically
  records agreement, dispute, uncertainty, or missing source. Disputed readings
  are stored as review-only `ReadableSuggestion` objects and remain absent from
  plain text and formatted exports until a reviewer uses and saves one.
- **Learning:** Readability, fluency, schema conformance, and model-to-model
  agreement are not proof of source accuracy. A faithful transcription must
  stop where visible evidence stops; contextual completion is a separate
  editorial act.
- **Prevention / next check:** Preserve the source-faithful and readable-edition
  layers in every provider and export. Retake clipped pages, keep the outbound
  toggle explicit, and evaluate both passes against reviewer-approved
  diplomatic ground truth using CER/WER. The 2026-07-26 canonical command
  `.venv/bin/python -m unittest discover -s tests -v` ran 73 tests in 2.225
  seconds and passed, but no manuscript was transmitted and live quality
  remains unverified.

## EL-019 — In-process concurrency is not a durable background job

- **Date:** 2026-07-26
- **Status:** Open
- **Area:** Batch processing and reliability
- **Observation:** The proposed Gemini prototype wraps page calls in a
  `ThreadPoolExecutor`, but `run_batch()` waits for the executor before
  returning. If invoked by Streamlit, it would still occupy that script run
  and would have no durable task state, lease, cancellation marker, or
  restart recovery. The current MDCS `_read_pages()` is also synchronous,
  although it processes pages sequentially.
- **Evidence:** The supplied `run_batch()` control flow, the current
  `mdcs/pages/import_review.py` implementation, and Streamlit's documented
  script-thread execution model. No job database or separate worker currently
  exists in the repository.
- **Learning:** Parallel calls can reduce elapsed time, but they do not by
  themselves provide background execution, resumability, idempotency, or
  safe coordination with Streamlit reruns.
- **Prevention / next check:** Implement Phase A of
  `bulk_processing_architecture.md`: a separate supervised worker and SQLite
  task store with leases, per-stage commits, cancellation, and idempotency
  fingerprints. Prove recovery with a 20-page restart exercise before using it
  for the full manuscript.

## EL-020 — A browser editor needs separate draft, canonical, and rerun boundaries

- **Date:** 2026-07-26
- **Status:** Resolved for the current single-user studio
- **Area:** Review integrity and Streamlit component state
- **Observation:** A browser-native document editor can hold unsaved text that
  is not yet visible to Python. Any Streamlit rerun—changing the source view,
  theme, page, or navigation—can otherwise discard that text. During the first
  implementation, clearing Components v2 state after the component was
  instantiated and changing the keyed sidebar navigation after its radio was
  instantiated both raised `StreamlitAPIException`.
- **Evidence:** The studio now sends a debounced, complete draft snapshot to a
  dedicated component-state field. Python validates the page, extraction,
  source fingerprint, exact block-ID set, block types, Unicode, repair choices,
  and size limits before restoring that draft to the current session. It does
  not persist or export it. Save sends a separate atomic submission with a
  nonce. Component resets and Export navigation use one-run pending flags so
  keyed state is changed only before the corresponding widget is instantiated.
  A 1600-pixel headless-browser exercise proved edit → rerun → restored draft →
  save → caret insertion → revert. A 1920-pixel exercise exposed the
  post-instantiation navigation failure, and the follow-up proved Compare and
  Export with zero rendered exceptions.
- **Learning:** “Visible in the editor,” “survives a rerun,” and “accepted into
  the manuscript” are three different states. They need explicit transitions.
  Streamlit keyed widget/component state also has a lifecycle boundary: it
  cannot be mutated after that element is created in the current script run.
- **Prevention / next check:** Keep browser drafts session-only, reject stale or
  partial block sets, persist only on an explicit atomic Save, and schedule
  resets/navigation before the next run's widget creation. Never treat
  contenteditable HTML as manuscript data; pass text in JSON, populate DOM
  nodes with plain-text properties, and add an allowlisted inline-run schema
  before implementing true bold/italic formatting. The canonical command
  `.venv/bin/python -m unittest discover -s tests -v` ran 81 tests in 3.219
  seconds and passed. Browser verification used a disposable local project;
  no manuscript data was sent to an external provider.

## EL-021 — Return-type migrations must update every UI caller atomically

- **Date:** 2026-07-26
- **Status:** Resolved
- **Area:** Streamlit page-reading workflow
- **Observation:** `_read_pages()` changed from a three-value tuple to a typed
  `ReadingBatchResult`. A partially migrated Import & Review revision still
  executed `completed, failures, notices = _read_pages(...)`, producing the
  reported `TypeError` when a page was reread.
- **Evidence:** The runtime traceback identified the legacy tuple-unpacking
  call. Current batch and single-page callers assign one result object and read
  its named fields. Streamlit smoke tests now exercise accurate batch reading,
  rough local reading, single-page rough rereading, AI failure fallback, and
  preservation of a previous AI extraction after a failed reread.
- **Learning:** Updating the producer's return type is incomplete until every
  caller and interaction test has migrated. A successful passive page render
  does not exercise button-only call paths.
- **Prevention / next check:** Keep one result type, avoid compatibility
  iteration that would hide stale tuple consumers, and require interaction
  tests for each button that calls a migrated function. The canonical command
  `.venv/bin/python -m unittest discover -s tests -v` ran 87 tests in 3.236
  seconds and passed.

## EL-022 — Project dotenv loading is now explicit and testable

- **Date:** 2026-07-26
- **Status:** Resolved
- **Area:** Configuration
- **Observation:** The configuration gap recorded in EL-002 no longer matches
  the app. `app.py` loads only the explicit project `.env` path through
  `mdcs.config.load_project_environment()`, without replacing existing process
  values, and `python-dotenv` is declared in `requirements.txt`.
- **Evidence:** Configuration tests cover explicit loading, process-value
  precedence, a missing file, and the `MDCS_LOAD_DOTENV=0` opt-out. No secret
  value is returned or logged.
- **Learning:** Secret-file presence becomes meaningful only through a narrow,
  deterministic loading boundary with process precedence and a hermetic test
  escape hatch.
- **Prevention / next check:** Keep values out of diagnostics and artifacts,
  retain the opt-out for managed environments, and still restrict the local
  `.env` permissions to its owner.

## EL-023 — A rough fallback must not inherit accurate-reading success semantics

- **Date:** 2026-07-26
- **Status:** Resolved in workflow; real-page accuracy validation remains open
- **Area:** Transcription quality and failure handling
- **Observation:** The user received heavily corrupted Tesseract text even
  though a higher-quality vision path existed. The project `.env` was not
  loaded, accurate reconstruction was hidden in a collapsed off-by-default
  control, the generic primary button therefore selected local Tesseract, and
  an online failure could still end with a green “ready to review” result.
- **Evidence:** Before the fix, a presence-only check found a non-empty
  `OPENAI_API_KEY` entry while a fresh process diagnostic reported
  `configured=False`. The active extraction provider was `local_tesseract`.
  Import & Review now presents separate **Read Accurately with AI** and
  **Create Rough Local Draft** actions; the former always requests GPT-5.6 Sol,
  original image detail, and independent close-up checks. AI failure is an
  error, first-read local fallback is persistently labelled rough, and a failed
  AI reread cannot overwrite an earlier AI extraction. Browser inspection
  found the new labels with no rendered errors or horizontal overflow.
- **Learning:** Installing a capable model path is not enough. Configuration,
  consent, action labels, defaults, persisted provenance, and failure state
  jointly determine which result the user believes. A provider or Tesseract
  score is not transcription accuracy, and a fallback that completes
  technically must not be reported as success for the requested quality mode.
- **Prevention / next check:** Keep one explicit reading mode per action, test
  every action and failure branch, preserve higher-quality prior work on retry
  failure, and keep local percentages labelled “not accuracy.” The next proof
  must be an explicitly authorized 10–20 page pilot with human ground truth,
  CER/WER, block recall, review time, latency, and cost. The canonical command
  `.venv/bin/python -m unittest discover -s tests -v` ran 87 tests in 3.239
  seconds and passed. No manuscript was sent to an external provider during
  this implementation or verification.

## EL-024 — Fluency is corruption in a diplomatic transcription

- **Date:** 2026-07-26
- **Status:** Mitigated in code; live-page accuracy remains unverified
- **Area:** Language fidelity and multimodal transcription
- **Observation:** The user identified omitted notation and phonetic marks plus
  English-looking substitutions that made Ghanaian-language wording seem more
  familiar while changing its meaning. A generally fluent model response is
  therefore a failure mode, not a quality signal, when the product goal is
  literal transcription.
- **Evidence:** The active project still contains a `local_tesseract`
  extraction created with the English language pack. The accurate-reader
  contract is now versioned as `mdcs-layout-v4-literal` and explicitly
  prohibits Anglicization, translation, ASCII look-alikes, spelling
  normalization, grammar repair, and fluency edits. Independent close-up
  comparison treats `Ɔ/O`, `ɛ/e`, `ŋ/n`, case, passage lineation, and labels as
  significant. Tests preserve
  `Ɔ̀dɔ̃ ɛ̄ ŋ ɖ ɣ ɲ ʃ ʒ ʔ n̩ kʷ t͡ʃ ⁷⁸ “—”` through the editor, facsimile,
  comparison, and export boundaries.
- **Learning:** Semantic plausibility, natural English, and model agreement do
  not establish source fidelity. Unfamiliar text must cause closer copying or
  an explicit `⟦unclear⟧`, never contextual rewriting. Browser spellcheck,
  automatic translation, CSS capitalization/hyphenation, comparison
  case-folding, and font fallback can corrupt or conceal correct model output
  even after extraction.
- **Prevention / next check:** Keep the literal prompt and renderer/editor
  opt-outs under regression tests, require Unicode-capable PDF fonts, and
  evaluate an explicitly authorized representative page set against
  human-verified diplomatic transcriptions using CER/WER and glyph-level error
  review. The canonical command
  `.venv/bin/python -m unittest discover -s tests -v` ran 95 tests in 3.780
  seconds and passed. No manuscript was transmitted externally.

## EL-025 — Saving edits is not evidence that the source was checked

- **Date:** 2026-07-26
- **Status:** Resolved for current page workflow
- **Area:** Review state and product trust
- **Observation:** `save_correction()` previously marked any saved text
  `reviewed=True`, including an unchanged rough English Tesseract draft. That
  allowed a save action to turn unreliable text into a “Reviewed” page and a
  “Cleaned Image” without evidence of word-for-word comparison to the source.
- **Evidence:** MDCS now records a separate source-check fingerprint over the
  page image and canonical structured content. Save Corrections invalidates
  the source-check state. Only the explicit reviewer action “I checked every
  word and symbol against the photograph” restores it, later edits or
  rereading invalidate it, and a page with detected clipped text cannot be
  certified complete. Overview counts source-checked pages; Import, Compare,
  and Export retain draft/provenance warnings.
- **Learning:** “Persisted,” “human-edited,” and “verified against the
  photograph” are distinct states. Combining them produces false confidence
  and makes downstream comparison/export unsafe.
- **Prevention / next check:** Preserve the source-check fingerprint and
  invalidation rules whenever save, reread, history, or export behavior
  changes. A future multi-user system must also record reviewer identity and
  time, and should require a second reviewer for publication. The canonical
  command `.venv/bin/python -m unittest discover -s tests -v` ran 95 tests in
  3.780 seconds and passed.

## EL-026 — A typed SDK can still send a provider-obsolete request shape

- **Date:** 2026-07-26
- **Status:** Resolved
- **Area:** OpenAI API compatibility
- **Observation:** The first authorized live page request failed with HTTP 400
  before image processing because MDCS sent `verbosity="high"` at the top
  level. The current Responses service requires `text.verbosity`.
- **Evidence:** The provider returned `Unsupported parameter: 'verbosity'` and
  explicitly named `text.verbosity`. The installed SDK still exposed the
  top-level argument in its Python signature, so mocked calls and static typing
  had not detected the server-side change.
- **Learning:** A passing mock at an SDK boundary proves local call
  construction, not that the live service still accepts that wire shape.
  Provider compatibility needs a small authorized live smoke check.
- **Prevention / next check:** Both whole-page and close-up calls now send
  `text={"verbosity": "high"}` and tests assert that no top-level
  `verbosity` field is present. The subsequent live requests completed. The
  canonical command `.venv/bin/python -m unittest discover -s tests -v` ran
  97 tests in 3.675 seconds and passed.

## EL-027 — A lower-quality rebuild must not replace AI work in one click

- **Date:** 2026-07-26
- **Status:** Resolved for the current workflow
- **Area:** Persistence and recovery
- **Observation:** During headless interaction testing, the active OpenAI
  extraction was replaced by rough local artifacts, including one failed
  accurate-mode fallback. Layout history preserved the AI artifact, but the
  workspace showed the lower-quality draft until it was restored.
- **Evidence:** Extraction history records the OpenAI artifact followed by
  `local_tesseract` saves at 18:14:27, 18:14:42, and 18:15:10 UTC. The original
  AI extraction was restored from the archived artifact. The rough rebuild
  control previously required no confirmation.
- **Learning:** History makes recovery possible but does not prevent a
  misleading active state. A deliberately lower-quality action needs a
  stronger transition guard than an ordinary button.
- **Prevention / next check:** `_read_pages()` now refuses to overwrite an
  OpenAI extraction with rough local text unless an explicit override reaches
  the persistence boundary. Import & Review exposes a separate confirmation
  before enabling that action, and a Streamlit interaction test proves both
  the protected and confirmed paths. The sidebar now counts source-checked
  pages instead of the legacy reviewed flag.

## EL-028 — Cropped status must not discard a useful visible-only rereading

- **Date:** 2026-07-26
- **Status:** Resolved in proposal handling
- **Area:** Independent close-up verification
- **Observation:** The first live close-up pass marked eight blocks
  `cropped_or_missing`. The verifier then returned early for those blocks and
  discarded any different visible text, so errors such as body `Borebore`
  versus `Bɔrebɔre` could not appear as correction proposals.
- **Evidence:** The original live summary was one confirmed, eight
  cropped/missing, zero proposals, and one unchecked reconstructed fragment.
  After moving visible-text comparison ahead of the cropped return, an
  authorized occurrence-aware rerun of the same nine crops completed in 63.38
  seconds and produced eight quarantined proposals with the same verification
  statuses.
- **Learning:** “The whole block is incomplete” and “the visible portion has
  no useful alternate reading” are different claims. Missing source must block
  automatic acceptance without suppressing closer evidence about visible
  glyphs.
- **Prevention / next check:** A differing cropped reading now creates an
  `uncertain_reading` proposal backed by the close-up source box. Canonical
  text, facsimiles, plain text, and exports remain unchanged until a reviewer
  uses and saves it. Tests cover both matching cropped readings and differing
  review-only alternatives.

## EL-029 — The live vision result is structured and useful, but not exact

- **Date:** 2026-07-26
- **Status:** Open; blocked on a better capture and human ground truth
- **Area:** Real manuscript transcription quality
- **Observation:** The authorized medium-reasoning OpenAI run recovered the
  page structure, most Ghanaian characters, special-passage labels, and
  footnotes, and correctly stopped many clipped lines with `⟦unclear⟧`.
  Nevertheless, it made visible-source errors: `folklore` for printed
  `folk-lore`, body `Borebore` for `Bɔrebɔre`, `Ɔboo` for `Ɔbɔɔ`, `Kwawu` for
  `Kwawuo`, and three footnote spellings of `Ɔdomankoma` where the page prints
  plain `Odomankoma`.
- **Evidence:** Direct source inspection and the independent close-up
  alternatives agree on several of those distinctions. The active photograph
  is only 576 × 1280, cuts nearly every line at the right edge, includes glare,
  and contains overlapping or displaced paper strips. An `xhigh` experiment
  was stopped after more than eight minutes without a response and produced no
  candidate artifact.
- **Learning:** More fluent or more complete text is not necessarily more
  faithful, and a higher reasoning setting is not automatically a practical
  accuracy improvement. No model can recover pixels outside the frame.
- **Prevention / next check:** The prompt is now versioned
  `mdcs-layout-v5-occurrence-literal` and forbids harmonizing repeated terms.
  Keep medium reasoning as the interactive path, retain review-only close-up
  alternatives, recapture the full page, and measure CER/WER against a
  human-verified diplomatic transcript before claiming exactness. A live
  export audit confirmed that TXT, HTML, Markdown, DOCX, and PDF preserve the
  current Unicode text while excluding unaccepted repairs and proposals.

## EL-030 — Validate copied models again before persistence

- **Date:** 2026-07-26
- **Status:** Resolved for the current persistence and UI boundary
- **Area:** Structured-data compatibility and recovery
- **Observation:** Import & Review raised `ProjectDataError` while loading a
  saved `LayoutDocument`, and Streamlit replaced the underlying message with a
  redacted crash screen. The current active extraction and all 14 history
  snapshots validate in a fresh canonical process; a fresh Streamlit test
  runtime also renders the active project without exceptions. A stale
  long-running process holding an older strict Pydantic schema is therefore
  the most likely explanation, but this remains an inference because the
  underlying validation error was redacted and the failing state no longer
  exists.
- **Evidence:** Pydantic's `model_copy(update=...)` can construct an invalid
  model without running validation. A regression test used that behavior to
  create an invalid verification status and proved that the persistence
  boundary rejects it before writing either history or the active artifact.
  A second test injected invalid persisted structured data and proved that
  Import & Review reports a visible recovery message with no uncaught
  Streamlit exception. The exact canonical command
  `.venv/bin/python -m unittest discover -s tests -v` ran 99 tests in 3.223
  seconds and passed. No manuscript data was sent externally.
- **Learning:** A typed model instance is not necessarily valid after an
  unchecked copy update. Strict persisted schemas can also diverge from the
  classes cached in a long-running development server. Validation must occur
  again at the final serialized save boundary, and load failures must preserve
  artifacts while giving the reviewer an actionable, non-redacted path.
- **Prevention / next check:** Keep full-document revalidation before every
  structured save, restart MDCS after persisted-schema changes, and retain the
  renderer-level `ProjectDataError` guard. Before adding a non-backward-
  compatible layout field, bump the artifact version and add an explicit,
  tested migration rather than relying on process reload behavior.

## EL-031 — A listening development process is not necessarily a healthy app

- **Date:** 2026-07-26
- **Status:** Open; the immediate process was replaced manually
- **Area:** Local runtime lifecycle and recovery
- **Observation:** After the structured-data fix, port 8501 was still held by
  the earlier Python process even though the sandboxed HTTP health request
  could not connect. Both `SIGTERM` and `SIGINT` returned without releasing
  the listener. After read-only inspection confirmed that the exact process
  had the MDCS directory as its working directory and loaded packages from the
  canonical `.venv`, it was force-stopped and a new Streamlit process was
  started on the same address.
- **Evidence:** `lsof -nP -iTCP:8501 -sTCP:LISTEN` identified the old and
  replacement listeners without inspecting manuscript content. The replacement
  command `.venv/bin/streamlit run app.py --server.headless true
  --server.port 8501` reported that Uvicorn started on `127.0.0.1:8501`, and a
  follow-up listener check showed the new Python process. Before the restart,
  a fresh Streamlit AppTest rendered the active Import & Review page with zero
  exceptions and zero error elements. The active layout artifact retained its
  pre-restart modification time; no project file was deleted or replaced, and
  no manuscript data was sent externally.
- **Learning:** A bound port proves only that a process owns a socket. It does
  not prove that the process is responsive or that its imported schema matches
  current source files. Forced termination is acceptable only after resolving
  the exact target and attempting graceful shutdown; it must never be based
  on a broad Python-process match.
- **Prevention / next check:** Add a project-scoped development launcher with a
  PID file, an application-level health check, and a documented restart
  command. The launcher should identify the exact MDCS process, attempt a
  bounded graceful shutdown, escalate only that PID if necessary, confirm the
  port is free, start the canonical `.venv` command, and verify a real app
  render rather than relying only on the listening socket.

## EL-032 — Diagnostic notes must not compete with actionable warnings

- **Date:** 2026-07-27
- **Status:** Resolved for Import & Review
- **Area:** Review-page information hierarchy
- **Observation:** Each saved AI reading or layout observation was rendered as
  its own full-width blue alert. On the active page, four technical notes
  occupied a large vertical area above the Digitization Studio even though
  they required no immediate reviewer action.
- **Evidence:** The previous render loop called `st.info()` once for every
  `LayoutDocument.warning`. Import & Review now renders the active page with
  one collapsed **Technical page notes (4)** expander and zero app exceptions
  or errors. A regression fixture supplies three notes including one
  duplicate, verifies a two-note collapsed section, and verifies that the note
  is no longer emitted as an `st.info` alert. The separate crop warning beside
  the source photograph remains visible. The exact canonical command
  `.venv/bin/python -m unittest discover -s tests -v` ran 100 tests in 3.522
  seconds and passed.
- **Learning:** Persistent diagnostic evidence and immediate reviewer actions
  need different visual weight. Removing technical observations loses useful
  context, while promoting every observation to an alert makes genuinely
  important warnings easier to overlook.
- **Prevention / next check:** Keep non-actionable provider/layout observations
  in a collapsed, counted technical section; de-duplicate only their display,
  never the persisted artifact. Keep recapture, stale-correction, failed-read,
  and source-fidelity warnings visible. Recheck this hierarchy whenever a new
  page-quality signal is added. No manuscript data was sent externally during
  this change or verification.

## EL-033 — Fresh-process tests do not prove a long-running server reloaded

- **Date:** 2026-07-27
- **Status:** Mitigated manually; launcher automation remains open
- **Area:** Runtime verification and UI delivery
- **Observation:** The technical-note regression test and a fresh AppTest both
  showed the new collapsed section, but the user's live browser still showed
  four full-width alerts after refresh. The port-8501 Streamlit process had
  retained the older imported `import_review` module.
- **Evidence:** Read-only process inspection confirmed that the exact listener
  used the MDCS workspace. It released the port after `SIGTERM`, and the
  canonical `.venv` Streamlit command started a replacement Uvicorn server on
  `127.0.0.1:8501`. The local command
  `node /private/tmp/mdcs_cdp_notes_check.mjs` then reported
  `oldTechnicalAlertCount: 0`, `technicalSectionCount: 1`,
  `technicalSectionCollapsed: true`, `studioPresent: true`, and
  `renderedExceptionCount: 0`. The canonical test result remains 100 tests in
  3.522 seconds, all passing.
- **Learning:** A passing fresh-process test proves the current files, while a
  browser refresh may still exercise modules cached by a different
  long-running Python process. User-visible completion requires checking the
  actual serving process after UI or persisted-schema changes.
- **Prevention / next check:** Until the project-scoped launcher proposed in
  EL-031 exists, identify and gracefully restart the exact MDCS listener after
  Python module changes, then verify the live browser DOM for the requested
  outcome. Do not claim that refresh alone is sufficient. No project artifact
  was changed and no manuscript data was sent externally during this runtime
  recovery.

## EL-034 — Primary consent copy should describe the boundary, not the stack

- **Date:** 2026-07-27
- **Status:** Resolved for the accurate-reading workflow
- **Area:** Privacy communication and interface copy
- **Observation:** The Import & Review caption named the provider and exposed
  API-key handling, response-storage requests, image-detail settings, and the
  internal verification pass. Those implementation details made a routine
  reviewer action feel technical and disclosed more of the service stack than
  the reviewer needed.
- **Evidence:** Batch and single-page accurate-reading controls now use
  vendor-neutral wording. Tests cover configured and unconfigured states and
  reject the provider name in the visible caption or setup warning. The local
  live-browser command `node /private/tmp/mdcs_cdp_copy_check.mjs` reported
  `conciseConsentPresent: true`, while `oldProviderCaptionPresent`,
  `providerNameVisible`, `apiKeyDetailVisible`,
  `responseStorageDetailVisible`, and `fullImageDetailVisible` were all
  `false`; the studio was present and rendered-exception count was zero. The
  exact canonical command `.venv/bin/python -m unittest discover -s tests -v`
  ran 100 tests in 3.048 seconds and passed.
- **Learning:** Primary workflow copy should tell reviewers what action starts
  processing, what data crosses the local boundary, and how results affect
  saved text. Provider names and operational settings belong in technical
  configuration or administrator documentation. Simplification must not hide
  that a manuscript page is sent to an external service.
- **Prevention / next check:** Keep the visible disclosure concise and
  provider-neutral, preserve explicit button-triggered consent, and retain
  detailed service behavior in technical documentation. Re-audit primary UI
  copy whenever providers or request settings change. No manuscript data was
  sent externally during this copy change or verification.

## EL-035 — A configured Git remote is not a verified backup

- **Date:** 2026-07-27
- **Status:** Mitigated locally; remote verification pending
- **Area:** Version control and recovery
- **Observation:** MDCS had no Git history. The project is now initialized on
  `main`, and the supplied GitHub URL is configured as `origin`, but the
  pre-push `git ls-remote --heads origin` request returned “Repository not
  found.” The local GitHub CLI diagnostic identified `NarhAyiku` as the active
  account and reported that its saved token was invalid.
- **Evidence:** The staged baseline contains 37 project files. `.gitignore`
  excludes `.env`, `.streamlit/secrets.toml`, `.venv/`, `venv/`, caches, and
  `manuscript_project/`; a staged filename-only credential-pattern scan found
  no credential-shaped values. The exact canonical command
  `.venv/bin/python -m unittest discover -s tests -v` ran 106 tests in 4.468
  seconds and passed.
- **Learning:** Local history, a configured remote, an authenticated GitHub
  session, and a commit visible on the remote are separate states. A remote
  URL alone does not provide off-machine recovery.
- **Prevention / next check:** Refresh GitHub authentication, push the requested
  baseline, and verify that local `main`, `origin/main`, and the remote branch
  resolve to the same commit. Keep secrets and private manuscript working data
  outside version control.

## EL-036 — A page filter is not a complete batch boundary

- **Date:** 2026-07-27
- **Status:** Resolved for the current local batch workflow
- **Area:** Batch storage and text integrity
- **Observation:** The original manifest had one flat page list, while the
  published reference, comparison decisions/report, and reviewed manuscript
  were single global files. Filtering only the visible pages for a new batch
  would still allow a prior batch's reference or decisions to appear in
  comparison and export.
- **Evidence:** Every page now has a validated batch ID; active page order and
  compilation are batch-scoped, and non-default batches keep reference,
  comparison, and reviewed-version artifacts in their own directories. A
  legacy manifest is read as Batch 1 without moving files and is upgraded on
  its next manifest write. Tests prove legacy migration, separate order and
  artifacts, reuse of the same source image in separate batches, and sidebar
  creation/switching. The exact canonical command
  `.venv/bin/python -m unittest discover -s tests -v` ran 106 tests in 4.954
  seconds and passed.
- **Learning:** A batch is a data boundary, not only a list filter. Every
  downstream input and saved decision that depends on those pages must carry
  the same scope or stale material can silently enter a different export.
- **Prevention / next check:** Keep page compilation, reference text,
  comparison state, reviewed versions, and future jobs keyed by batch. Add an
  explicit migration before any non-additive manifest change. A local browser
  check exercised navigation but did not create a real batch or change the
  active pilot manifest.

## EL-037 — Removal actions must respect keyed-widget lifecycle boundaries

- **Date:** 2026-07-27
- **Status:** Resolved
- **Area:** Streamlit state and recoverable removal
- **Observation:** The first removal interaction test archived the page and
  then tried to set `st.session_state["selected_page_id"] = None` after the
  keyed page selector had already been instantiated. Streamlit raised
  `StreamlitAPIException` even though the underlying recoverable archive
  operation had completed.
- **Evidence:** The redundant post-widget mutation was removed. On the next
  rerun, the page list naturally excludes the archived page and selects the
  next available page. The interaction test now proves confirmation, hiding,
  source-file preservation, the Removed pages section, and restoration; the
  full 106-test command passes.
- **Learning:** Changing the option source for a keyed widget does not grant
  permission to mutate that widget's session key later in the same script run.
  Let the next rerun normalize it, or schedule a pending value before widget
  creation.
- **Prevention / next check:** Keep destructive-looking actions recoverable and
  confirmation-gated. For future remove, batch-switch, or navigation controls,
  mutate widget keys only in callbacks or before instantiation, and retain an
  interaction test that clicks the actual action.

## EL-038 — Repository creation and public visibility require explicit authority

- **Date:** 2026-07-27
- **Status:** Resolved; follow-up to EL-035
- **Area:** Version control and external publication
- **Observation:** Refreshing GitHub authentication did not resolve the failed
  push: an authenticated account-wide query with `repo` scope confirmed that
  the supplied repository did not exist. After the user explicitly authorized
  creating it as public, the repository was created and `main` was pushed.
- **Evidence:** GitHub reports
  `NarhAyiku/MDCS---Manuscript-Digitization-and-Comparison-System` as public
  with default branch `main`. Immediately after the baseline push,
  `git rev-parse HEAD origin/main` returned
  `326c0ef2c24cbdc65866de2cbfd950aced3e8491` for both refs. The exact
  canonical command `.venv/bin/python -m unittest discover -s tests -v` ran
  106 tests in 4.468 seconds and passed.
- **Learning:** Authentication, repository existence, visibility, and a
  verified remote commit are distinct states. Creating a missing repository
  or making source public is a material external action and must not be
  inferred from a request to push to an allegedly existing remote.
- **Prevention / next check:** Verify the authenticated owner, exact repository
  name, visibility, default branch, and matching local/remote refs. Keep
  credentials, virtual environments, caches, and private manuscript working
  data excluded, and perform a clean-clone recovery check before relying on
  GitHub as a tested restore path.
- **Follow-up 2026-10-09 (Claude):** The owner asked for the repository to be
  made private at once. It was already private when checked: `gh repo view`
  reports `PRIVATE`, an anonymous API request for the repository returns 404,
  it has 0 forks and no GitHub Pages site. It had been public from
  2026-07-27 until some point between the S-085 check (07:12 GMT) and 07:21
  GMT on 2026-10-09; who changed it is not recorded. Everything committed in
  that window — history included — must still be treated as published.

## EL-039 — Missing provenance must not be presented as rough provenance

- **Date:** 2026-07-27
- **Status:** Resolved
- **Area:** Reading state and reviewer trust
- **Observation:** An uploaded Batch 5 page with no OCR text, confidence,
  words, or layout artifact was simultaneously shown as **Waiting to be read**
  and **Rough local draft**, followed by the warning that its local reading
  might contain English-looking substitutions. The editor correctly said no
  reconstructed text existed.
- **Evidence:** `ProjectStore.layout_status()` used `local_tesseract` as the
  default provider whenever no extraction existed. Batch 5 metadata showed
  five completed OpenAI readings and seven uploaded pages; the reported Page 5
  was one of the unread seven. The core status now exposes `has_reading=False`
  and `provider=None` until OCR, layout, or correction data exists. A fresh
  local browser check selected that real Page 5 and found **Not read yet**, no
  rough badge/error/technical note, and the correct first-reading actions.
  The exact canonical command
  `.venv/bin/python -m unittest discover -s tests -v` ran 109 tests in 4.081
  seconds and passed.
- **Learning:** Absence of a higher-quality artifact is not evidence that a
  lower-quality artifact exists. “Unread,” “rough local,” “accurate AI,” and
  “human edited” are separate provenance states; inventing a fallback state
  produces contradictory guidance and misleading downstream counts.
- **Prevention / next check:** Keep the explicit reading-existence boundary in
  Import, Compare, and Export. Regression tests must cover both an unread
  upload and a real local draft, and missing pages must stay out of rough and
  source-check warnings. The first targeted cross-page test initially failed
  only because its assertion omitted the word “imported”; the assertion was
  corrected and the product behavior passed. No reading button was pressed and
  no manuscript data was sent externally during this diagnosis or verification.

## EL-040 — A partitioning report must account for every input row

- **Date:** 2026-07-29
- **Status:** Resolved
- **Area:** Ground-truth evaluation reporting
- **Observation:** The first evaluation report split pages into "scored",
  "stale ground truth", and "awaiting a human transcription". A page that
  had a finished human transcription but no machine reading matched none of
  those branches and vanished from the report entirely. A CLI round trip on
  a disposable project saved a transcription successfully and the report
  then said "Pages with human ground truth: 0".
- **Evidence:** `ProjectStore.evaluate_pages()` only appended an evaluation
  row inside `for reading in self.page_readings(page_id)`. With no readings
  the loop body never ran, and coverage counts derived from those rows, so
  completed transcription work was reported as nonexistent. The method now
  returns four disjoint groups — evaluations, stale, missing, unread — and a
  test asserts every page lands in exactly one. Traits from unread ground
  truth also count toward representativeness, because that is a property of
  the transcriptions collected rather than of what a machine has read.
  `.venv/bin/python -m unittest discover -s tests -v` ran 139 tests and
  passed.
- **Learning:** When a report classifies inputs into named groups, the
  groups must be exhaustive, and the code should be shaped so that adding a
  case forces the classification to stay complete. A dropped case is worse
  than a wrong number here: an empty coverage figure reads as "no work has
  been done" and would have quietly discredited real transcription effort.
- **Prevention / next check:** Keep the "every page appears in exactly one
  group" test. Any future evaluation dimension — a second provider, a
  re-read, a review-time metric — must extend the partition rather than add
  another silent `continue`. The defect was found by running the real CLI
  end to end on a throwaway project, not by the unit tests written first;
  keep exercising new tooling against real stored data before trusting it.

## EL-041 — Batch deletion behaved correctly in first real use; do not read concurrent owner activity as a defect

- **Date:** 2026-07-29
- **Status:** Resolved. No data loss, no defect found
- **Area:** Batch deletion, verification practice
- **Observation:** Minutes after the sidebar **Delete Batch** control was
  added, nine batch deletions appeared in the real `manuscript_project/`
  between 21:40 and 21:41 UTC, at a steady eight-to-eleven-second cadence.
  The first reading of this evidence attributed the deletions to concurrent
  headless-browser automation and treated the cadence as a possible runaway
  rerun loop. The project owner then confirmed the deletions were their own:
  they were exercising the new button in their browser, where the app had
  already hot-reloaded. The regular cadence was a person clicking, which is
  exactly what a repeated-automation signature also looks like.
- **Evidence:** All nine `deleted_batches/*/deleted_batch.json` records
  contained `pages: []`, and each recovery folder held only that metadata
  file, so nothing needed to be moved. The two page-bearing batches were
  untouched — Batch 5 kept its 12 pages, Batch 1 its single page — confirmed
  by reading `project.json` directly. The single-batch guard, the
  confirmation gate, and the reassignment of the active batch to the first
  remaining batch all held across nine consecutive real deletions.
- **Verification that the control is single-shot:** an AppTest reproduction
  created six batches, clicked the confirmation once, then reran six more
  times with no interaction — exactly one batch was deleted and no further
  deletion occurred. A second reproduction showed stale
  `confirm_delete_batch_<id>` session keys do not survive, because Streamlit
  drops widget state for widgets not rendered in the previous run, so a
  reused batch ID cannot inherit an earlier confirmation.
- **Learning:** When a destructive feature ships and unexplained destructive
  events appear in the same minutes, the owner using the feature is a more
  likely explanation than a new defect — but it is indistinguishable from one
  in the artifacts alone. Establish the blast radius from the persisted
  records first (here: every record proved zero pages were involved), and ask
  the owner before attributing cause or restoring anything. The recovery
  record earned its place immediately: it is what made "no manuscript work
  was lost" a checkable fact within a minute rather than a hope.
- **Prevention / next check:** Still point `MDCS_PROJECT_DIR` at a disposable
  project and use a separate port for any app instance driven by browser
  automation — the dark-mode and popover-contrast checks for this change were
  done that way, and the practice keeps owner activity and automated activity
  from becoming impossible to tell apart. Two implementation guards should
  stay: the delete confirmation is re-checked in Python rather than relying
  only on a disabled control, and `delete_batch()` saves the manifest before
  moving files so an interruption can only orphan files instead of leaving
  the manifest pointing at a missing photograph.

## EL-042 — The close-up verification pass fails intermittently and hid its cause

- **Date:** 2026-07-29
- **Status:** Mitigated for diagnosability; retry remains open
- **Area:** Independent close-up verification reliability
- **Observation:** In the first authorized whole-batch run, the whole-page
  AI reading succeeded on all seven pages, but the independent close-up
  check failed on two of them (batch orders 4 and 5) while succeeding on
  the other five. One earlier-session page (order 3) carries the same
  failure. The persisted error was the fixed string "The independent
  close-up verification request failed." with the underlying exception
  discarded, so the cause — timeout, rate limit, network — cannot be
  distinguished after the fact.
- **Evidence:** `layouts` metadata for orders 3, 4, and 5 records
  `verification.crop_count: 0` and that error string, while orders 1, 2,
  and 6–12 record 1–8 verified crops and no error. The reading engine
  already handles the failure safely: the page keeps its whole-page
  reading, gains a "marked for careful review" notice, and the batch
  continues. `verify_document_crops_vlm` wraps every request exception
  into one `VLMRequestError` message.
- **Learning:** A per-page quality pass that can fail independently of the
  main reading needs its own failure taxonomy and evidence. Storing a
  generic message makes intermittent provider trouble look identical to a
  systematic defect, and nothing distinguishes "retry would likely fix
  this" from "this page cannot be verified."
- **Prevention / next check:** The wrapped error now records the underlying
  exception class name (for example `APITimeoutError`) in the persisted
  verification error. The next failures will show whether a bounded retry
  of just the verification request is justified; per-page re-reads should
  not be used for this because they redo the whole extraction. The three
  affected pages remain readable and flagged; re-running their close-up
  check requires an explicit authorized reread today.

## EL-043 — A partially read batch was invisible until a page was opened

- **Date:** 2026-07-29
- **Status:** Resolved for the current workflow
- **Area:** Batch completeness and workflow visibility
- **Observation:** Batch 5 sat for days with seven of twelve pages
  uploaded but never read, and the user discovered it only by paging into
  one of the unread pages. Nothing on Import & Review, Compare, or Export
  said how many pages still had no reading, and completing the batch
  required either pressing the top reading button (whose all-waiting-pages
  scope was easy to miss) or clicking through pages one at a time in an
  open browser session (EL-019). This directly blocked the project's end
  goal of a complete one-book export.
- **Evidence:** The manifest showed 5 read / 7 waiting while the user asked
  why a page said "Waiting to be read." The reading loop lived inside the
  Streamlit page module and could not be invoked outside a script run.
- **Learning:** For a pipeline whose product is "every page, in one book,"
  batch completeness is primary state, not per-page detail. It must be
  visible where work happens and enforceable without a browser session
  that dies with the tab.
- **Prevention / next check:** Import & Review now shows "X of Y pages have
  a reading" above the page selector, Export's missing-page warning names
  the fix, and the loop moved to the UI-independent `mdcs/reading.py`
  shared by the buttons and `scripts/mdcs_read_all.py` (explicit
  `--send-to-ai` consent, per-page failure isolation, idempotent re-runs).
  The authorized live run read all seven pages with zero failures;
  `.venv/bin/python -m unittest discover -s tests -v` ran 152 tests and
  passed. The durable background queue (Phase A) remains open for
  hundreds-of-pages scale.

## EL-044 — Two theme systems share the page but only one follows the toggle

- **Date:** 2026-07-29
- **Status:** Resolved for current Streamlit chrome; keep auditing after upgrades
- **Area:** Appearance switching and contrast
- **Observation:** The owner reported that switching between dark and light
  appearance left elements unreadable, including the arrow that reopens a
  collapsed sidebar vanishing in the light appearance. The in-app toggle
  drives only the MDCS CSS variables, while Streamlit paints its own chrome
  (header buttons, expand/collapse controls, status widget, alert and menu
  surfaces) from the browser's colour-scheme preference. Whenever the two
  disagree — OS-dark browser with light appearance selected, or the reverse
  — Streamlit-coloured elements land on opposite-mode MDCS surfaces.
- **Evidence:** A raw-CDP audit at 1600 × 1200 on a disposable project
  measured an `st.info` alert at **2.57:1** (MDCS light text over
  Streamlit's blue), the development status widget at **1.03:1**, and the
  light-appearance muted tone at **4.49:1** on tinted panels — just under
  the 4.5:1 requirement. The unselected sidebar radio rings were painted
  dark-on-dark by BaseWeb (background-filled circles, not borders). After
  restating chrome, alerts, toggle track, radio rings, tooltips, and toasts
  from MDCS tokens, adding `color-scheme`, and deepening light muted to
  `#5F6359`, the same audit reports zero text-contrast failures in both
  appearances and the expand arrow at 15.9:1 / 14.8:1.
- **Learning:** An application-level theme toggle must own every element the
  framework paints from its own theme, or appearance switching will strand
  readable-in-one-mode elements in the other. Framework internals can draw
  controls with background fills where CSS borders are expected, and
  material icons are text nodes — a text-contrast sweep catches both.
  Screenshots alone had repeatedly missed these because the failing pairing
  only appears when the browser preference and the in-app toggle disagree.
- **Prevention / next check:** Re-run the two-appearance contrast audit
  (contrast sweep plus collapse/expand exercise, alpha-composited
  backgrounds) after any Streamlit upgrade or theme change; treat a
  Streamlit version bump as suspect until the sweep reports zero failures.
  The canonical command `.venv/bin/python -m unittest discover -s tests -v`
  ran 154 tests and passed after these changes (two pre-existing errors were
  the not-yet-installed `pypdf` requirement from concurrent work, resolved
  by installing the declared dependency).

## EL-045 — Two hashes of "the same image" silently rejected every converted upload's AI reading

- **Date:** 2026-07-31
- **Status:** Resolved; the 341-page batch is being re-read
- **Area:** Upload identity, save-boundary validation, and batch reading
- **Observation:** In the first full 341-page accurate run, only the 12
  plain-JPG pages received AI readings. Every HEIC page failed at the save
  boundary with "The structured text does not match this page image." and
  fell back to a rough Tesseract draft, so by the next morning 137 pages
  carried garbled rough text while the accurate run appeared to proceed
  normally (the per-page failures were only printed at the end of the run,
  and the log had been overwritten by a restart).
- **Evidence:** `add_uploads()` records the sha256 of the *original*
  upload bytes as the page's manifest identity so re-adding the same HEIC
  is caught as a duplicate, but stores a re-encoded JPEG on disk.
  `prepare_manuscript_image()` hashes the *stored file*, and
  `save_layout_extraction()` requires `document.source_sha256 ==
  page["sha256"]`. The digests match for pass-through formats and differ
  for every converted one, so the guard rejected exactly the converted
  pages. Manifest `last_error` fields on orders 13+ all held the same
  message while orders 1–12 (JPGs) held `openai` readings.
- **Learning:** When one artifact has two byte representations (uploaded
  vs stored), every equality check must name which representation it
  means. An integrity guard that compares hashes from two different
  representations fails closed on the *valid* case, and because the
  reading engine treats any save failure as "AI failed → keep rough
  fallback," the corruption presented as bad AI output rather than as an
  identity bug. Per-page failures that surface only in an end-of-run
  summary are invisible in a detached run whose log gets truncated.
- **Prevention / next check:** `read_pages()` now stamps successful AI
  documents with the page's manifest identity before saving (the
  stored-file hash remains in extraction metadata), and a regression test
  reads a HEIC-imported page end to end. Failures should also be logged
  per page as they happen, not only in the final summary, so a detached
  run's log shows them; that remains open.

## EL-046 — Uncapped 12-megapixel uploads failed whole batches that a capped image completes

- **Date:** 2026-07-31
- **Status:** Resolved for payload size; account funding is a separate open item
- **Area:** Batch reading reliability and cost
- **Observation:** Three batch-0006 accurate runs failed nearly every page
  with `VLMRequestError` (108 recorded fallbacks) while twelve earlier
  pages read fine. The batch path sent each raw photograph uncapped
  (`max_long_edge=None`): a 3024 × 4032 page produced a 14.02 MB payload,
  six of which were uploaded concurrently against a 180-second timeout.
  A single serial diagnostic call with the same uncapped image succeeded
  in a little over two minutes, proving the requests were valid and the
  failure came from size × concurrency × timeout, not from the image or
  the account.
- **Evidence:** The AI service reports ~9.3k input tokens for the full
  12-megapixel page — the same as for a downscaled copy — because it
  normalizes images to roughly one megapixel server-side. The twelve
  earlier successes had all been prepared at 750 × 1000. Local
  measurement: uncapped 14.02 MB, 2000 px 3.90 MB, 1000 px 1.07 MB.
  After capping the batch path at 2000 px with a 300-second timeout,
  a six-page concurrent probe read pages that had failed all day; the
  probe then hit a genuine `credit balance is too low` rejection, which
  the batch-fatal guard correctly turned into an early stop with the
  remaining pages left unread rather than filled with rough fallbacks.
- **Learning:** Sending pixels the provider immediately throws away is not
  fidelity — it is pure upload time and timeout risk that compounds under
  concurrency. "Original detail" is only meaningful up to the service's
  own input ceiling. A mass failure whose single-request reproduction
  succeeds points at load-shape, not request-shape.
- **Prevention / next check:** The batch reader now transmits at most a
  2000-pixel long edge (about twice the service's ceiling) and allows 300
  seconds per attempt; the interaction test pins both values. Close-up
  crops still come from the full-resolution photograph. Re-measure CER on
  ground-truth pages at 2000 px versus uncapped before ever claiming the
  cap costs accuracy. The 341-page batch currently stands at 61 accurate
  readings; the remaining 280 resume with one command once the Anthropic
  account is funded, and pages that received garbage fallbacks during the
  failed runs are re-selected automatically.

## EL-042 resolution note (2026-07-31)

The verify-only retry proposed in EL-042 is implemented as
`mdcs/reverify.py` + `scripts/mdcs_reverify.py` and repaired all three
flagged Batch 5 pages against their saved readings. One page needed two
attempts: the first returned a `CropVerification` whose "readable" crop had
empty text, which the strict local schema rejected — the recorded exception
class made that diagnosable in seconds. The retries produced differentiated
verdicts (confirmed, cropped-or-missing, disputed, and unclear close-ups),
confirming the check does real work rather than rubber-stamping. The
close-up pass also succeeded on all 341 batch-0006 pages read with the
EL-046 payload cap, supporting the conclusion that the earlier verification
failures were the same oversized-payload problem. EL-042 is now Resolved;
keep the reverify script as the standard repair for any future
close-up-check failure.

## EL-047 — A detached worker inherits no `.env`, so a key-less child fails every page

- **Date:** 2026-08-29
- **Status:** Resolved
- **Area:** Background workers and configuration
- **Observation:** While moving book (reference) page reading from
  on-device OCR to the AI vision service, `scripts/mdcs_read_book.py` —
  the detached worker behind Compare & Review's book reading — turned out
  never to call `load_project_environment()`. It had never needed to: the
  on-device readers required no credentials. `scripts/mdcs_read_all.py`
  loads the project `.env`; its book counterpart did not.
- **Evidence:** The worker is started with `subprocess.Popen(...,
  start_new_session=True)` from Streamlit. On a machine where the key
  lives only in the project `.env` — the documented local setup — the
  child process would have resolved no API key and raised
  `VLMConfigurationError` on page 1, then on every page, with the failure
  visible only in `book_read.log`. Caught by reading the worker before
  switching its reader, not by a test: the test suite injects a
  `page_reader`, so it never exercises credential resolution in the child.
- **Learning:** Changing a component from "needs nothing" to "needs a
  secret" silently changes every launcher that starts it. A detached
  process is not a function call: it inherits the parent's *process*
  environment, and a `.env` file is not part of that until something loads
  it. Whenever a code path gains a credential dependency, audit every
  entry point that reaches it — especially ones a test double bypasses.
- **Prevention / next check:** `scripts/mdcs_read_book.py` now calls
  `load_project_environment(APP_ROOT / ".env")` before touching the store,
  matching `mdcs_read_all.py`. Before trusting the first real book run,
  start one and confirm `book_read.log` shows page text rather than a
  repeated configuration error. A worker-level test that asserts every
  detached entry point loads the project environment would close this
  class of gap properly.

## EL-048 — A working credential can hide malformed dotenv syntax

- **Date:** 2026-08-29
- **Status:** Open
- **Area:** Configuration and deployment parity
- **Observation:** After replacing the Gemini credential, all three provider
  keys and SDKs appeared configured and a live Gemini `models.list` request
  succeeded, but `python-dotenv` still emitted a parse warning for one
  non-comment line in the project `.env`.
- **Evidence:** A redacted structural inspection reported only line kinds,
  variable names, and lengths; it found one line that was neither blank, a
  comment, nor a valid assignment. No credential value was printed or copied.
  The loader continued past that line, so current provider detection alone did
  not reveal that the file was malformed.
- **Learning:** “The key works in this process” does not prove the whole dotenv
  file is valid or that a fresh worker will inherit the same configuration.
  Permissive parsers may skip one bad line while loading later assignments,
  leaving a warning that is easy to miss and behavior that depends on which
  variables were already present in the process.
- **Prevention / next check:** Correct or remove the malformed line without
  exposing adjacent values, then run a redacted dotenv doctor from a clean
  process. Add that syntax check to the deploy-ready gate. Hosted deployments
  remain isolated from this local defect because Render supplies individual
  environment variables and sets `MDCS_LOAD_DOTENV=0`.

## EL-049 — Model discovery does not prove a model can serve a page now

- **Date:** 2026-08-29
- **Status:** Mitigated by provider failover; model choice remains open
- **Area:** Gemini availability and live-provider validation
- **Observation:** The replacement Gemini key was accepted and
  `models.list` included the configured `gemini-3.7-flash`, but the first
  synthetic image-to-layout request ended in a 503 high-demand response after
  the SDK's retries. The identical adapter path using `gemini-3.5-flash`
  completed in 10.143 seconds and returned a valid four-block layout.
- **Evidence:** Both requests used a disposable page containing only explicit
  connectivity-test wording—no manuscript or private project material. The
  successful request recorded 4,163 input tokens, 572 output tokens, and 6,039
  total tokens. The failed request was classified as a sanitized
  `VLMRequestError` whose underlying provider category was `ServerError`.
- **Learning:** A valid credential and a model appearing in discovery prove
  account access, not current serving capacity. A newer configured model can
  be temporarily less usable than another available model, and SDK retries can
  turn one 503 into minutes of interactive latency.
- **Prevention / next check:** Keep cross-provider failover enabled, do not
  treat model listing as a page-read smoke test, and benchmark candidate Gemini
  models on the same explicitly authorized 10–20 ground-truth pages before
  changing the default. Record success rate and latency as well as CER/WER.

## EL-050 — A product split must lead the page, and privacy copy must name the boundary

- **Date:** 2026-08-29
- **Status:** Resolved for the public landing
- **Area:** Product communication, privacy, and responsive design
- **Observation:** MDCS had two separate application modes, but visitors first
  met a broad hero, a separate e-book corner button, four claim pills, three
  statistic cards, and a scanning-bureau comparison before the two paths were
  fully explained. The hero also said “Nothing leaves this computer,” which
  contradicted the real explicit page-reading transfer, and a later panel said
  no account was needed after Supabase sign-in had been implemented.
- **Evidence:** A 1440 × 1200 browser baseline showed the product cards below
  the initial hierarchy. The redesigned landing puts exactly two cards first,
  compares their use, review work, and outputs directly, and gives each a
  separate process and trial. A 390 × 844 browser audit exposed Streamlit
  stacking the three panel controls vertically; a targeted responsive rule now
  keeps them in one row. Final desktop and mobile audits reported no horizontal
  overflow and no rendered exceptions. Eleven landing tests assert both paths
  and reject the stale absolute privacy/account wording; the canonical suite
  passed 373 tests plus 7 subtests.
- **Learning:** When one application contains two products, an extra shortcut
  is not enough—the distinction must be the first decision and remain visible
  through process, examples, and outputs. Privacy language must describe what
  crosses the boundary, when, and by whose action; an attractive absolute
  claim becomes misleading as soon as one explicit online action exists.
- **Prevention / next check:** Preserve the two-path content test and the
  explicit-transfer wording. Re-run desktop and phone browser audits whenever
  landing navigation, authentication, storage, or provider behavior changes.
  If either workspace gains a materially new job, update the direct comparison
  before adding more promotional claims above it.

## EL-051 — A shared active-batch pointer let one product move the other's selection

- **Date:** 2026-08-29
- **Area:** `mdcs/core.py`, `app.py`, product separation
- **Observation:** MDCS presented two products, but the separation existed
  only in the UI. Both drew from one `ProjectStore` with a single
  `active_batch_id`, and the manuscript batch selector was filtered by
  `kind` at each call site. Opening an e-book therefore moved the *global*
  active batch; the manuscript side then noticed its selection pointed at a
  foreign batch and silently fell back to its own first batch. A person who
  had Batch 6 open, made an e-book, and came back found Batch 1 open
  instead. Each sidebar also carried a button straight into the other
  product, so the two were one click apart in both directions.
- **Evidence:** `app.py` filtered e-book batches out of the selector and
  then commented that "coming back from the E-Book Studio can leave an
  e-book batch active" — the fallback was written down as expected
  behaviour rather than recognised as a lost selection. No test covered
  what the manuscript side had open after a visit to the studio.
  `tests/test_product_separation.py::test_opening_one_products_batch_leaves_the_others_alone`
  now fails against the old single-pointer manifest and passes against
  `active_batch_by_product`.
- **Learning:** Filtering a list at the point of display is a presentation
  decision, not a boundary. As long as one shared pointer and one shared
  session namespace sit underneath, every new call site is another chance to
  forget the filter, and the leak shows up as quietly-wrong state rather
  than as an error. A boundary between two products has to be enforced
  where the state lives: `select_batch_for_product()` and
  `delete_batch(..., product=...)` now refuse a batch belonging to the other
  product, so a stale widget value or a hand-built request cannot cross it
  either. The same argument applies to session state — a hand-maintained
  list of keys to clear drifts, while dropping a whole namespace cannot.
- **Prevention / next check:** Keep the both-directions cross-link test: it
  asserts by key *and* by button label, so a re-added shortcut fails the
  suite rather than passing review. Any new per-batch state belongs in the
  product's session namespace, and any new batch listing must come from
  `batches_for_product()`. If the two products ever need genuinely separate
  storage, the remaining shared surface is one project folder and one
  manifest.

## EL-052 — A paid page reader shipped with no way to see the bill before the run

- **Date:** 2026-08-29
- **Area:** `mdcs/cost.py`, E-Book Studio
- **Observation:** After Tesseract was removed, every page cost money, and a
  book is 300 to 700 pages. The app offered no figure for either the money
  or the wait before the run began. The consequences are in this ledger
  already: runs died mid-book on exhausted credits (`background_read.log`
  ends in a wall of `credit_balance_exhausted` failures, leaving the
  731-page book at 346 pages read), which is exactly the failure a
  before-the-run estimate exists to prevent.
- **Evidence:** The project's own artifacts held the answer the whole time.
  523 saved `gpt-5.6-terra` readings give a median of 5,905 input and 2,087
  output tokens per page — about $0.033–$0.044 per page at the rates
  recorded on 2026-07-31 — and the completed runs give the wall clock: 340
  book pages in 32.1 minutes at six concurrent readers. Those figures
  reconcile with the owner's own history, where a $17 top-up covered a
  341-page batch.
- **Learning:** When a feature spends the user's money per item, the
  estimate is part of the feature, not documentation. Two constraints keep
  such an estimate honest: measure it from the project's own history rather
  than from a guess, and report a range, because output length is the
  dominant cost driver and is not knowable before the page is read. A model
  whose rate is not recorded must report *no price* rather than a plausible
  one; a wrong number is worse than a visible gap. Rates live in
  configuration (`MDCS_MODEL_RATES`) because a published price is a fact
  about a vendor on a date, and this file will not be edited when it moves.
- **Prevention / next check:** The estimate has never been reconciled
  against a provider invoice. The next authorized full-book run should
  record the estimate shown beforehand and the actual billed amount
  afterwards, and this entry should be superseded with the comparison. If
  they diverge by more than the stated range, the token measurement — not
  the range — is what to re-examine.

## EL-053 — The large-book start button called an interface that no longer existed

- **Date:** 2026-08-29
- **Status:** Resolved
- **Area:** E-Book Studio, detached reading, product job isolation
- **Observation:** The E-Book Studio rendered successfully and its chooser
  tests passed, but its actual reading helpers still called two older
  interfaces: `_read_inline()` supplied `reading_mode="accurate_ai"` to
  `read_pages()`, and `_start_reading()` supplied `mode="accurate"` and
  `send_to_ai=True` to `start_background_read()`. None of those keyword
  arguments exists in the current functions. A small book would therefore
  raise a `TypeError` inside the inline path, and a book over eight pages
  would raise before its detached reader started. The singleton
  `background_read.json` / `background_read.log` pair also meant a running
  manuscript job could block an e-book job or have its visible progress
  overwritten by it.
- **Evidence:** Signature inspection found the mismatch before any source page
  was transmitted. A focused regression now calls `_start_reading()` with
  nine pages and asserts the exact supported arguments. The background-runner
  suite starts manuscript and e-book channels concurrently, confirms their
  PIDs, batch IDs, state files, and log files stay distinct, then stops and
  dismisses each independently. The canonical suite passed 405 tests plus 7
  subtests after the fix.
- **Learning:** A page that renders is not proof that a paid action behind a
  consent button can start. Mock-heavy UI tests often stop at the button's
  presence, while interface drift stays dormant in the branch that contacts
  the worker. Product separation must include job state as well as navigation,
  session state, and batch lists; a single process-state file is a hidden
  connection even when both sidebars look independent.
- **Prevention / next check:** Keep one test that crosses each deferred-action
  boundary far enough to assert its real callee signature without contacting
  a provider. Any new product-level background task needs a named state/log
  channel (or a real job table), and deletion must remain disabled while that
  product's batch is actively being read.

## EL-065 — Deduplicating pages on pixels alone would have deleted every blank leaf

- **Date:** 2026-08-29
- **Status:** Resolved
- **Area:** `mdcs/intake.py`, `mdcs/core.py::add_uploads`
- **Observation:** Opening page import to PDFs and multi-page scans meant one
  uploaded file could become hundreds of pages. The existing duplicate
  guard hashes page bytes, which is correct for "the same photograph was
  uploaded twice" and silently wrong for "two pages of this book look
  identical". A book's blank leaves render to exactly the same pixels, so
  the second, third, and fourth blank sheet of a PDF would all have been
  discarded as duplicates — losing sheets from a product whose stated rule
  is that it reproduces the book as photographed.
- **Evidence:** The first run of
  `tests/test_intake.py::test_a_pdf_upload_becomes_ordered_pages_in_the_batch`
  imported **1** page from a 3-page PDF whose pages were identical. The
  fixture was not contrived for this; it was a plain three-page PDF, and
  the bug appeared immediately. `test_identical_pages_inside_one_file_stay_separate_pages`
  now pins the behaviour: four identical rendered pages produce one distinct
  byte string and four distinct identities.
- **Learning:** A content hash answers "are these the same bytes", which is
  not the same question as "are these the same page". Identity for a page
  taken out of a container has to include *where it came from* — the source
  file's hash and the page's position — so that repeating the container
  repeats the identities exactly while distinct positions stay distinct.
  The general lesson: when a feature changes one input into many, every
  identity, ordering, and deduplication rule written for the one-to-one case
  has to be re-derived rather than inherited.
- **Prevention / next check:** Keep the blank-leaf test. Any future intake
  path that expands one upload into several pages must produce identities
  through `mdcs.intake`, never by hashing the page bytes at the call site.
  If page-level deduplication is ever wanted *within* a book, it has to be
  an explicit reviewer-facing feature, not a side effect of storage.

## EL-054 — A visible format list is a promise the product then has to keep

- **Date:** 2026-08-29
- **Area:** uploaders across both products
- **Observation:** Every uploader advertised what it accepted — help text
  reading "Any image file works — JPG, PNG, HEIC, TIFF, and more", and
  `type=[...]` filters that made Streamlit print its own extension list in
  the widget caption. The lists were simultaneously *too generous* (they
  implied PDFs and multi-page TIFFs worked, which `_validate_image` rejected
  outright) and *too mean* (they turned an ordinary upload into a
  compliance exercise, and the browser-level filter hid files a person could
  see in their own folder).
- **Evidence:** `mdcs/core.py` raised "Multi-page image files are not
  supported in this MVP" for exactly the files the copy invited. Streamlit's
  own documentation notes the `type` filter is a best-effort check with no
  security guarantee, and its generated helper strings cannot be customised —
  so declaring `type=` is itself the mechanism that prints the list.
- **Learning:** Enumerating accepted formats in the interface is a product
  claim, and it will drift from what the code can actually open in both
  directions. The honest arrangement is to accept the file, decide what it
  is from its bytes, and speak about format only when a specific file cannot
  become pages — and then to describe *that file* rather than the policy.
  Decode-then-re-encode is what makes permissiveness safe: it is also
  OWASP's recommended image-rewriting defence, so the security boundary and
  the friendly behaviour are the same mechanism.
- **Prevention / next check:** No uploader may pass `type=`. A test asserts
  that refusal messages never name a format extension; keep it. When a new
  format genuinely cannot be opened (camera RAW today), the fix is a decoder,
  not a line of copy telling people not to try.

## EL-055 — A page-order heuristic tuned on prose failed on the book it was for

- **Date:** 2026-08-29
- **Area:** `mdcs/continuity.py`, `mdcs/complete_book.py`
- **Observation:** The first version of the page-break classifier read a
  sheet ending without terminal punctuation as an interrupted sentence, and
  a following sheet starting with a capital as *not* continuing it. Both
  rules are reasonable for running prose. Run against the owner's real
  731-sheet book — a catalogue of ordinances written in labelled fields —
  they produced four "possible missing page" findings, and every one was
  wrong.
- **Evidence:** Sheets 74 and 80 ended "Sources: Ordinances 1927" and
  "Contents: A.C.C. to be ex officio Provincial Commissioner", with the next
  sheet opening another labelled field. Sheet 118 ended "…Trusteeship Order
  in" and sheet 119 began "Council 1949 Sections 7 and 8 also amended" — a
  genuine continuation the capital-letter rule rejected. Only
  `body_paragraph` was examined, so 308 of the book's sheets, which end in a
  `special_passage`, were not examined at all.
- **Learning:** Three fixes, each from a real page rather than from
  imagination: a trailing word that cannot end a sentence ("in", "of",
  "the") proves a continuation whatever the next sheet's first letter is; a
  sheet opening a new labelled field proves the previous one had ended; and
  "prose" has to include set-off passages, because in a statute book or
  catalogue they carry most of the text. The wider lesson is that a
  linguistic heuristic must be measured against the actual corpus before it
  is allowed to raise an alarm — the false-positive rate, not the idea, is
  what decides whether it helps. After the fixes the same book reported zero
  false missing pages and surfaced real folio skips instead.
- **Prevention / next check:** Evidence is now ranked by strength rather
  than emitted flat. Where the folios agree and only the punctuation
  disagrees, it is a note on the sheet and one summary line. Before adding
  any further page-order signal, run it across a full real book and count
  what it flags; a signal that fires on 9% of ordinary breaks is noise
  whatever its logic says. The dangling-word list is English-only by design
  and simply never matches a Twi or Ga book, which falls back to the
  language-neutral rule.

## EL-056 — A framework's own error text is product copy the product did not write

- **Date:** 2026-08-29
- **Observation:** With the disk full, the local server stopped answering and
  the browser showed Streamlit's own dialog: *"Connection error — Streamlit
  server is not responding. Are you connected to the internet?"* Neither
  sentence is MDCS's. It names a framework the owner of a book has no reason
  to know, and it blames the internet for a server on the same machine.
  Streamlit only offers its gentler "is it still running?" wording when the
  host string is literally `localhost`; a run on `127.0.0.1` is the same
  machine but a different string, so a local run gets the internet message.
- **Cause:** The string lives in Streamlit's compiled JavaScript, not in any
  MDCS file, so no amount of reading the repository would have found it.
- **Why the obvious fixes do not work:** The dialog appears exactly when
  Python has stopped answering, so nothing rendered by Python — `st.error` and
  every other server call — can be involved in showing it. CSS alone cannot do
  it either: Streamlit gives every dialog the same `stDialog` test id, and CSS
  cannot match on text, so a CSS rule would have to hit every dialog or none.
- **Correction:** `mdcs/connection_notice.py` installs a browser-side observer
  once per page. It waits in the DOM, and when a dialog appears carrying one of
  Streamlit's known connection phrases it rewrites the title and body to MDCS
  wording and adds a reload button. Any other dialog is left untouched.
- **Lesson:** A hosted product is judged on every sentence a visitor can see,
  including the ones a dependency wrote. Before a launch, provoke the failure
  states — kill the server, fill the disk, pull the network — and read what the
  framework says on your behalf. Anything that must still be visible after the
  server dies has to already be in the browser before it does.

## EL-057 — A sign-in page with no way back is a dead end, not a gate

- **Date:** 2026-08-29
- **Observation:** The gate rendered a bare heading and two fields, with no
  branding, no way back to the landing, no account creation, and no way to
  recover a forgotten password. Anyone who mistyped their way in was stuck:
  the only exits were the browser's back button or the owner opening the
  Supabase dashboard on their behalf.
- **Cause:** `app.py` calls `require_sign_in()` *after* `render_landing()` has
  already run `st.stop()`, so the gate never inherited any of the landing's
  design, and nothing on it pointed back at the page it interrupted.
- **Correction:** `_render_sign_in()` is now a branded page — seal, wordmark,
  a back button, provider buttons, sign in and create-account tabs, password
  recovery, and confirmation resend. `handle_auth_return()` runs before the
  landing check, because the return address from Google is the site root and a
  visitor who has just approved a provider must not be dropped onto a
  marketing page as though nothing had happened.
- **Lesson:** A gate is a room people get stuck in, not a door they pass
  through. Every authentication surface needs a way forward, a way back, and a
  way to recover, or the owner becomes the password reset mechanism.

## EL-058 — One shared provider client cannot hold per-visitor sign-in state

- **Date:** 2026-08-29
- **Observation:** Adding Google sign-in exposed a latent hazard in how the
  Supabase client is held. `_client` is `@st.cache_resource`, which means one
  client object for the whole process, shared by every visitor. The PKCE code
  verifier that a provider sign-in depends on is kept *inside* that client.
- **Cause:** Two people starting a provider sign-in in the same window would
  each write a verifier into the same shared slot. The second overwrites the
  first, and both exchanges then fail — the first with a verifier that is
  gone, the second having raced. Nothing would show up in single-user testing,
  which is exactly how this build has been exercised so far.
- **Correction:** `_provider_url()` lifts the verifier out of the shared client
  into `st.session_state`, which Streamlit keys to the visitor's own
  connection, and `_complete_provider_sign_in()` hands it back explicitly.
  Covered by a test that names the shared-client reason.
- **Lesson:** `st.cache_resource` means process-wide. Anything cached that way
  may hold connections, but never a value belonging to one visitor. When
  adopting a library's flow, check where the library keeps its intermediate
  state before assuming the cached object is safe to share.

## EL-059 — A working credential hid malformed dotenv syntax, again

- **Date:** 2026-08-29
- **Observation:** Every reading run logged `python-dotenv could not parse
  statement starting at line 3`. The run worked, so the warning was ignored for
  weeks.
- **Cause:** `.env` line 5 read `Gemini API Key=…` — a name with spaces, which
  is not a valid variable name. `dotenv` abandons the statement and reports the
  line the statement *started* on, which was the blank line 3, so the reported
  line number pointed at nothing.
- **Correction:** The malformed line is commented out with its value intact.
  All five keys now parse with no warning. The value on it differs from the
  valid `GEMINI_API_KEY` on line 2, so which Gemini key is the intended one is
  an open question for the owner rather than something to guess at.
- **Lesson:** This is EL-048 repeating. A dotenv parse warning is not cosmetic:
  the statement it names is *not loaded*, and the only reason nothing broke is
  that the key that mattered happened to sit on an earlier line. Also note the
  reported line number is where the statement began, not where the error is.

## EL-060 — A contents entry that looks clickable and is not is worse than plain text

- **Date:** 2026-08-29
- **Observation:** Linking the E-Book Studio's contents page to its headings
  produced 648 links against only 450 bookmarks. Roughly 200 entries pointed
  at anchors that were never planted, so they rendered as links and did
  nothing when clicked.
- **Cause:** The anchors were built from `draft.toc`, which lists every title
  the book knows about. Bookmarks are only planted by `styled_heading`, which
  runs only for titles that are actually set as a heading on a rendered page.
  The two sets were assumed identical and are not.
- **Correction:** The render plan is walked first to collect the headings that
  will really be set, and only those titles get an anchor. Entries with no
  heading stay plain text. Verified on the real 731-page book: 450 bookmarks,
  450 links, none dead.
- **Lesson:** When one pass emits references and a later pass emits targets,
  the count of each is the test. Equal counts are not proof, but unequal
  counts are proof of a defect, and neither set is visible by reading one
  function.

## EL-061 — Rebuilding a paragraph to place one footnote deleted the previous one

- **Date:** 2026-08-29
- **Observation:** A page carrying two footnotes filed both notes but produced
  only one reference mark in the body. The first note became unreachable.
- **Cause:** `add_at_marker` replaced the printed marker by clearing every run
  in the paragraph and rebuilding it from the plain text. A footnote reference
  is itself a run, so the second call destroyed the reference planted by the
  first. The note remained in the footnotes part with nothing pointing at it.
- **Correction:** Only the single run holding the marker is split now, and the
  reference is inserted next to it, leaving every other run — including any
  reference already planted — untouched.
- **Lesson:** `paragraph.text` is lossy. Rebuilding a paragraph from it
  discards every run-level thing that has no plain-text form: references,
  bookmarks, fields, comments. Operate on the run that needs changing, never
  on the paragraph as a string.

## EL-062 — A live TOC field would have contradicted the book's own folios

- **Date:** 2026-08-29
- **Observation:** The obvious way to make a contents page publication-grade
  is Word's `TOC` field, which builds and numbers itself. Adding one here
  would have been a defect.
- **Cause:** The E-Book Studio reproduces the original's pagination — one
  photographed page becomes one Word page, and the folio printed in the footer
  is the **original book's** number. A `TOC` field numbers by Word's own page
  count. The contents would have read "45" against a page whose foot reads
  "xii".
- **Correction:** The printed folios stay on the contents page, and the entries
  are made clickable with bookmarks instead. That delivers the half of a TOC
  field that matters — navigation — without the half that would lie.
- **Lesson:** A feature that is correct in general can be wrong in a specific
  document model. Before adopting the standard mechanism, check which of the
  two numbering systems in play it will report, and whether that is the one
  already printed on the page.

## EL-063 — The handsomest book face was the one that could not spell the book

- **Date:** 2026-08-29
- **Observation:** Setting the Word export in a better face than Times New
  Roman looked like an obvious upgrade. Checking coverage against the real
  731-page book reversed it: **Georgia and Palatino have no ɛ** (U+025B), and
  Times New Roman was missing only `⁷`.
- **Cause:** Times New Roman reads as the face chosen when nobody chose a
  face, so it invites replacement on taste. But this book carries Ghanaian
  characters, and a Word file names a font rather than carrying it — a missing
  glyph is substituted per character on the reader's machine, so a single
  uncovered letter shows up as a mismatched or empty box throughout.
- **Correction:** The Word export now picks its face the way the PDF export
  already did — by verified coverage of the characters this book actually
  uses, best candidate first. Handsome faces are listed ahead of Times New
  Roman and are simply skipped when they cannot spell the book.
- **Lesson:** Typography is chosen against the text, not in the abstract. For
  any book outside plain English, run the character set against the candidate
  faces before changing one. "Nicer" is not a property a font has on its own.

## EL-064 — A superscript marker no font could draw was fixed by not needing one

- **Date:** 2026-08-29
- **Observation:** Times New Roman carries ¹²³ but not ⁴-⁹, so a page's
  seventh footnote marker rendered as a missing glyph — and it is the marker,
  the one character a reader's eye is sent to.
- **Cause:** The reading preserves the printed marker as the literal Unicode
  superscript character. Almost no book face carries the whole range.
- **Correction:** Raised characters are set as the plain character in a real
  superscript run — `⁷` becomes a raised `7`, `ᵗʰ` a raised `th`. It reads
  identically, is what a typesetter does, and cannot be missing from a font
  because no exotic glyph is asked for. Verified: no raised character from the
  map survives anywhere in the finished 731-page book.
- **Lesson:** When a character is only ever a presentation of a simpler one,
  the fix is to express the presentation rather than to hunt for a font that
  carries the glyph. Note also that a per-page pass missed headings and
  centred lines — a whole-document pass was needed to reach every paragraph.

## EL-066 — A sign-in gate does not make shared files private to an account

- **Date:** 2026-08-30
- **Status:** Resolved with follow-up 2026-10-09 — see the follow-up below;
  what remains is one setting on the live service and a two-account check
  on Render.
- **Area:** Authentication wording, authorization, and storage ownership
- **Observation:** The redesigned gate says, “Your pages, your transcriptions
  and your e-books are private to your account.” The filesystem-backed
  `ProjectStore` has no account owner on a batch and no account-scoped batch
  query. Every visitor who passes the gate enters the same project directory
  and can see the same batches.
- **Evidence:** `app.py` constructs one `ProjectStore(PROJECT_DIR)` after
  sign-in without passing `current_user()`. Product filtering separates
  manuscript and e-book batches, but no storage method filters by a user ID.
  The production section of `docs/DEPLOYMENT.md` already says that every
  signed-in person sees every batch.
- **Learning:** Authentication answers who entered; authorization answers what
  that person may see. A polished sign-in page can make a shared workspace
  look account-private before any ownership boundary exists, which is more
  dangerous than having no privacy claim at all.
- **Prevention / next check:** Keep `MDCS_ALLOW_SIGN_UP` disabled for the
  single-owner pilot. Replace the account-private sentence with accurate
  shared-workspace wording before a deployment, then introduce immutable
  owner IDs, account-scoped storage access, migration rules for existing
  batches, and two-user denial tests before enabling multiple accounts.
- **Follow-up 2026-10-09 (Claude):** Resolved on `feature/account-workspaces`
  (ADR-021, BUILD_STATUS step 54, T-036; carried to main 2026-10-19 on
  `feature/account-sign-in`). The boundary is a directory per
  account: `mdcs/workspace.py` maps (project directory, signed-in user) to
  the directory that account's `ProjectStore` is built on, and `app.py` is
  the one place that calls it. No user — a local run with no account
  service — keeps the project directory; the account named by
  `MDCS_WORKSPACE_OWNER` (Supabase id or email, case ignored) keeps the
  project directory too, which is how the owner's 1,820 pages on the Render
  disk stay theirs with no file moved and no migration; every other account
  works in `accounts/<id>`. The id must match
  `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`; a missing or malformed id raises
  `WorkspaceError` (a `ProjectDataError`, so the existing calm branch in
  `app.py` shows one sentence and stops) and is never placed in the shared
  root. An unset owner setting also hands the root to nobody. Every page
  already took its paths from the store (`store.root` for the background
  readers, the preprocess log, the writable check), so nothing else changed.
  The gate lede now reads "live in a workspace only your account can open".
  Tests: `tests/test_workspace.py` (the three cases, twelve refused ids,
  and the two-user denial this entry asked for — a batch and a page account
  A adds are absent from account B's store and from the owner's) and
  `AccountWorkspaceTests` in `tests/test_app.py` (the running application
  lands a visitor in `accounts/<id>`, the owner in the root, refuses a bad id
  without a traceback or the id itself on screen). Still to do, by the
  owner: set `MDCS_WORKSPACE_OWNER` on Render before inviting anyone else,
  then sign in as two accounts and look. Still absent, by design: sharing a
  batch between accounts, roles, per-batch permissions.

## EL-067 — Moving the PKCE verifier did not make a shared auth client stateless

- **Date:** 2026-08-30
- **Status:** Resolved 2026-09-30 — `_client()` is no longer cached and builds
  each client with `persist_session=False, auto_refresh_token=False`;
  `_update_password()` and `sign_out()` go through `_visitor_client()`, which
  installs this visitor's own tokens with `set_session` first, and sign-out is
  `scope: local`. Covered by `NoSharedSessionTests` in `tests/test_auth.py`.
  See EL-122 for what uncaching exposed.
- **Area:** Supabase authentication concurrency
- **Observation:** `_client()` is cached with `st.cache_resource`, so every
  visitor uses one Supabase client. EL-058 correctly moved the PKCE verifier
  into each Streamlit session, but the client also persists the most recently
  authenticated Supabase session. `sign_out()` calls the shared client's
  default global sign-out, and `_update_password()` updates whichever session
  that client currently holds rather than explicitly installing the visitor's
  stored access and refresh tokens.
- **Evidence:** `supabase_auth.SyncGoTrueClient` stores an in-memory session;
  `sign_in_with_password`, `exchange_code_for_session`, and
  `refresh_session` save into it. Its `update_user()` calls `get_session()`,
  while `sign_out()` obtains that same current session and defaults to global
  revocation. MDCS stores visitor tokens separately but does not restore them
  before those two calls. The existing tests mock one visitor at a time and
  therefore cannot expose the race.
- **Learning:** Process-wide authentication clients are unsafe whenever the
  SDK carries any current-user state, not only OAuth state. Extracting one
  per-visitor value fixes one symptom; the correct boundary is a stateless or
  visitor-owned client plus explicit tokens for every user-specific action.
- **Prevention / next check:** Stop caching a session-bearing auth client, or
  construct it with non-persistent storage per visitor. Bind password update
  and sign-out to the tokens in that visitor's `st.session_state`. Add a
  two-visitor interleaving test proving that one visitor cannot update or
  revoke the other's session before calling the gate multi-user safe.

## EL-068 — Planning a book from the first files to arrive would have lost the rest

- **Date:** 2026-08-30
- **Status:** Resolved
- **Area:** Cloud pipeline ingestion
- **Observation:** The offloaded upload path discovers what arrived by
  listing the bucket. The obvious trigger — "objects exist under this book's
  prefix, so start the inspection task" — is wrong, and wrong in the way that
  produces a plausible book rather than an error.
- **Cause:** A book photographed page by page arrives as four hundred
  separate PUTs, a few at a time, over minutes. The first listing sees
  whatever had landed by then. Inspection would have written the page stubs
  for those files, set `total_pages` to that count, and moved the book to
  `ready`. Every file still uploading would then have a stored object that no
  page stub points at, and nobody would be told: the book would simply be
  shorter than the book.
- **Correction:** `uploads_have_settled()` requires the newest object in the
  prefix to be at least `UPLOAD_SETTLE_SECONDS` old before a page plan is
  made from it. An object with an unreadable timestamp counts as old, because
  the opposite default would hold a finished book at "waiting" forever.
- **Lesson:** "The work has arrived" and "the work has stopped arriving" are
  different questions, and a system that discovers work by polling can only
  answer the first one directly. Where the difference matters, wait for the
  set to stop changing rather than for it to become non-empty. Note also
  which way the unknown case should fail: here, treating an unknown timestamp
  as *new* would have been a permanent hang, and treating it as *old* is at
  worst one early plan.

## EL-069 — The upload callback that cannot be relied on, and the one that can

- **Date:** 2026-08-30
- **Status:** Resolved
- **Area:** Cloud pipeline ingestion / Streamlit boundaries
- **Observation:** The browser-side uploader needs to tell the server that a
  file landed. The natural design is a callback from the JavaScript. Every
  available mechanism for that turned out to be unsound.
- **Cause:** `st.components.v1.html` renders a plain sandboxed iframe with no
  supported channel back to Python — `setComponentValue` belongs to built
  bidirectional components, not to this one. The workarounds are worse than
  absent: writing to `window.top.location` depends on sandbox flags, and
  every variant of "tell the server when the upload finishes" is lost by
  exactly the events a long upload invites — a refresh, a closed tab, a
  redeploy mid-transfer.
- **Correction:** There is no callback. The server lists the bucket prefix.
  The object is the notification.
- **Lesson:** When an event and its evidence both exist, subscribe to the
  evidence. A message is lost by everything that can interrupt the sender; a
  stored object is lost by nothing. This is worth reaching for before the
  event channel is built, not after it is found to be unreliable — the
  polling design here is *simpler* than the callback it replaced, not a
  fallback from it.

## EL-070 — A cache that is meant to outlive an invocation also outlives a test

- **Date:** 2026-08-30
- **Status:** Resolved
- **Area:** Testing / worker design
- **Observation:** Three tests of the page worker failed with an empty list of
  downloads. The code was correct; the tests were watching a download that had
  already happened in a previous test.
- **Cause:** A Modal container reads many pages, so `tasks.local_source()`
  caches the downloaded source on the container's disk on purpose, keyed by
  the object key. `forget_cached_sources()` clears the in-memory dictionary
  but not the file, and every test used the same book id and therefore the
  same key, so the second test onwards found the first test's file already
  sitting in the shared temporary directory.
- **Correction:** Each test gets its own `MDCS_WORKER_CACHE_DIR`. One test
  now also deletes the files explicitly to assert that a *cold* container
  fetches the source for itself.
- **Lesson:** Deliberate persistence across invocations is deliberate
  persistence across tests. Any cache whose whole point is to survive the
  call needs an addressable location, and the test needs to set it — clearing
  the in-memory half is not isolation, and the failure it causes looks like a
  bug in the code under test rather than in the fixture.

## EL-071 — In a mapped fan-out, a refused page must be a result and not an exception

- **Date:** 2026-08-30
- **Status:** Resolved
- **Area:** Cloud pipeline workers / provider cost
- **Observation:** `process_page` runs under `process_page.map()` with
  `retries` configured. Raising on a page the vision service refused would
  have been the ordinary Python thing to do and would have spent money for
  nothing.
- **Cause:** A raised exception inside a mapped function is a failed
  *invocation*, and the platform's retry policy applies to invocations. A
  page whose image is unreadable, or whose account has been rejected, fails
  identically on every attempt — so each configured retry is another
  container, another download, another provider call, and another failure.
- **Correction:** An ordinary page failure is recorded in the row and
  returned as `{"ok": False, ...}`. Only trouble that retrying can actually
  fix — the object store or the database being unreachable — is allowed to
  propagate.
- **Lesson:** Where a platform retries on exceptions, the exception type
  stops being a matter of style and becomes a spending decision. Ask of every
  raise inside a mapped function: would running this again produce a
  different answer? If not, it is a result, not an error.

## EL-072 — A deprecation notice named a replacement that is not one

- **Date:** 2026-08-30
- **Status:** Mitigated
- **Area:** Streamlit dependencies
- **Observation:** Streamlit 1.60 logs "Please replace `st.components.v1.html`
  with `st.iframe`. `st.components.v1.html` will be removed after
  2026-06-01" — a date already past. Following it verbatim failed
  immediately: `st.iframe()` rejected `scrolling`, and its signature is
  `(src: str | Path, ...)`.
- **Cause:** The two are not the same call. `components.html` takes *markup*
  and renders it inline in a sandboxed frame; `st.iframe` takes a *source* to
  load. Migrating the upload panel means serving it from a URL of its own,
  which Streamlit has no supported route for.
- **Correction:** `components.html` is kept, with a comment recording what
  migrating actually requires. The deprecation is real and this will need
  doing; it is a piece of work, not a rename.
- **Lesson:** Read a deprecation message's replacement for its *signature*
  before scheduling it as a rename. "Replace A with B" from a framework often
  means "A's use case is going away", and the cost is in the part the message
  does not mention. Note also that a stated removal date can pass without the
  removal happening — plan for it anyway, but do not treat the date as
  evidence about what the installed version does.

## EL-073 — "Every completed page" would have shortened the book without saying so

- **Date:** 2026-08-30
- **Status:** Resolved
- **Area:** Cloud pipeline export / silent text loss
- **Observation:** The adapter that reads a cloud-read book back for export
  was specified as querying the completed pages. Written that way it produces
  a book that looks finished and is not.
- **Cause:** A book's pages are numbered by position. Filter page 412 out
  because it failed, and page 413 becomes 412, 414 becomes 413, and every
  page after the gap is renumbered. The export succeeds, the contents page
  agrees with itself, and nothing anywhere says a leaf is missing. The reader
  finds out when a sentence does not continue.
- **Correction:** Every page of the book is loaded in page order, and a page
  with no reading arrives as a page with no reading — which
  `mdcs.complete_book` already renders as a visible gap. The narrower
  behaviour is still available as `include_unread=False`, so it is a
  deliberate choice rather than the default.
- **Lesson:** A filter in a read path is a decision about what the artifact
  claims to be. Where positions carry meaning — pages, verses, lines,
  footnotes — dropping a row silently re-labels every row after it, so the
  question is never "do I need this row?" but "does anything downstream count
  from here?". This is the same failure EL-060 found between two passes of
  the contents page, arriving from the other direction.

## EL-074 — A fallback nobody could name discarded the title the owner typed

- **Date:** 2026-08-30
- **Status:** Resolved
- **Area:** E-book assembly
- **Observation:** A cloud-read book whose pages carry no printed title page
  exported as "Complete Book", throwing away the name the owner typed when
  they created it — even though that name was sitting in the book record two
  function calls away.
- **Cause:** `build_book_draft` resolves a title as *typed title, then
  detected title, then a literal `"Complete Book"` inlined at the point of
  use*. That order is right. But because the last term was a bare string
  inside one expression, a caller that knew a better name had no way to tell
  "the pages had no title" from "the pages said Complete Book", short of
  comparing against a duplicated literal.
- **Correction:** The fallback is now the named constant
  `complete_book.UNTITLED_BOOK`, and `store_adapter.book_draft()` substitutes
  the book record's title only when the draft came back holding it. The
  precedence still respects the book itself: a title printed on the page
  outranks one typed into a form.
- **Lesson:** A default that another layer might want to override is part of
  the interface, not an implementation detail. Give it a name. An inlined
  fallback is indistinguishable from a real value to every caller, which
  turns "use a better one if you have it" into string matching.

## EL-075 — A row-level policy that cannot govern the connection carrying the data

- **Date:** 2026-08-30
- **Status:** Resolved
- **Area:** Cloud pipeline database / access control
- **Observation:** The pipeline's two tables were reachable by anyone holding
  the Supabase anon key. The proposed fix — `enable row level security` plus
  policies matching `auth.uid() = owner_id` — protects the right surface, but
  the accompanying advice to run the workers as a "scoped, non-owner database
  user" would have taken the pipeline offline in the quietest possible way.
- **Cause:** Two access paths, one policy language. PostgREST connects as
  `anon`/`authenticated` and sets `request.jwt.claims`, which is what
  `auth.uid()` reads; RLS policies work there. `mdcs/cloud/db.py` connects to
  Postgres directly with psycopg and carries no JWT at all, so `auth.uid()`
  is null and `auth.uid() = owner_id` is null — never true. Today that is
  harmless only because the connection role owns the tables, and a table
  owner bypasses RLS. Move it to a non-owner role and every read returns
  nothing while every write matches no row.
- **Correction:** The REST surface is removed rather than policed — all
  privileges revoked from both roles, RLS enabled with no permissive policy,
  which denies every non-owner role. The per-user policy form is kept in
  `schema.sql` as a comment, written as a subquery against `mdcs_books`
  rather than requiring an owner column denormalised onto every page.
- **Lesson:** Before writing an access policy, name the connection it will be
  evaluated on. A policy expressed in terms a request context supplies —
  `auth.uid()`, `current_setting(...)`, anything derived from a JWT — is
  inert on a connection that has no such context, and "inert" reads as
  either "no protection" or "total denial" depending on one property of the
  role that nothing in the policy mentions. Where a surface is not used at
  all, revoking it is stronger and simpler than governing it.

## EL-076 — An UPDATE that changed nothing is a success

- **Date:** 2026-08-30
- **Status:** Resolved
- **Area:** Cloud pipeline database / silent data loss
- **Observation:** `write_page_result` and its neighbours issue an `UPDATE …
  WHERE book_id = %s AND page_number = %s` and never look at how many rows it
  touched. Postgres does not consider a zero-row UPDATE an error.
- **Cause:** Two quite different faults produce it and neither raises: a page
  id that is not in the table, and a connection that cannot see the row it is
  addressing — which is exactly what RLS does to a role with no matching
  policy (EL-075). A fan-out could therefore read four hundred pages, pay the
  provider for every one, report `ok: True` for every one, and store nothing.
  The only symptom would be a progress bar that never moves.
- **Correction:** `_execute` takes `must_change`, naming what the statement
  was meant to write, and raises when the count is zero. The five writes that
  address a row which must already exist use it. `create_page_stubs` cannot —
  its `on conflict do nothing` makes zero legitimate on a re-run — so the
  inspection task reads the stored page count back instead and refuses a book
  whose plan did not reach the database.
- **Lesson:** For a statement whose purpose is to change a specific known row,
  the row count is part of the result, not diagnostics. Check it. The general
  form: any operation that can fail by *doing nothing* needs an explicit
  success condition, because the absence of an exception is not one.

## EL-077 — Prepared statements are per session, and a pooler has no sessions

- **Date:** 2026-08-30
- **Status:** Resolved
- **Area:** Cloud pipeline database / connection pooling
- **Observation:** The design deliberately opens a connection per statement so
  that hundreds of Modal workers do not exhaust a connection limit, and is
  therefore pointed at a transaction-mode pooler. That combination breaks
  psycopg's default behaviour, and breaks it late.
- **Cause:** psycopg promotes a query to a *server-side* prepared statement
  after it has run about five times. A transaction-mode pooler gives each
  transaction whichever backend is free, so the statement the client believes
  it prepared lives in another client's session — `prepared statement
  "_pg3_0" already exists`. Nothing fails during development, or in the first
  pages of a run: it needs the threshold to be crossed, which takes a few
  hundred pages. It then looks like a problem with scale rather than a
  setting.
- **Correction:** `_connect` passes `prepare_threshold=None`, with a test
  asserting it, since the failure it prevents cannot be reproduced without a
  live pooler.
- **Lesson:** A client-side optimisation that caches state on the server is
  incompatible with anything that multiplexes sessions. When adopting a
  pooler, enumerate what the driver keeps server-side — prepared statements,
  session settings, temporary tables, advisory locks, `LISTEN` — and turn off
  or avoid each one. Note the shape of the failure too: an optimisation with
  a warm-up threshold fails *after* a period of apparent success, which is
  the hardest kind of failure to attribute correctly.

## EL-078 — Supabase's direct database host is IPv6-only, and reads as a typo

- **Date:** 2026-08-30
- **Status:** Resolved
- **Area:** Cloud pipeline database / deployment configuration
- **Observation:** The E-Book Studio cloud page failed on its first real
  connection attempt with `The pipeline could not be reached: failed to
  resolve host 'db.<project ref>.supabase.co': [Errno 8] nodename nor
  servname provided, or not known`. The project ref in the message was
  correct — it matched `SUPABASE_URL`, and the project's REST API answered
  `401` rather than a DNS error — so the message pointed at the one thing
  that was not wrong.
- **Cause:** `MDCS_DATABASE_URL` held Supabase's *direct* connection string,
  `postgresql://postgres:…@db.<ref>.supabase.co:5432/postgres`. That host
  publishes an `AAAA` record and no `A` record unless the project buys the
  IPv4 add-on. The machine had no global IPv6 address, so `getaddrinfo`
  returned no usable family at all and Python surfaced it as a name
  resolution failure rather than a routing one. `.env.example` had invited
  the mistake: it said to use "the pooler for an application, the direct
  connection for a worker fan-out", contradicting `docs/DEPLOYMENT.md`, which
  says to use the transaction pooler for both.
- **Correction:** `MDCS_DATABASE_URL` now points at the transaction pooler,
  `postgresql://postgres.<ref>:…@aws-1-eu-west-1.pooler.supabase.com:6543/postgres`.
  Verified live: the pooler accepted the connection, `mdcs_books` and
  `mdcs_pages` were already present, and `db.list_books()` returned `0`
  books through the app's own code path. `.env.example` and
  `docs/DEPLOYMENT.md` were corrected so the next setup is told the same
  thing twice instead of two different things.
- **Lesson:** Two lessons, and the second is the reusable one. First,
  a DNS-shaped error is not evidence of a wrong name; a host with only an
  `AAAA` record on an IPv4-only network fails identically to a host that does
  not exist. Separate the two before editing the name — resolve `A` and
  `AAAA` separately, and check whether the service answers on another
  hostname. Second, the pooler host cannot be derived from the project ref:
  its region and generation number (`aws-1-eu-west-1`, not `aws-0-`) are
  assigned, and its user is `postgres.<ref>`, not `postgres`. It has to be
  copied from the dashboard, so any documentation that describes it in prose
  rather than telling the reader where to copy it from will be guessed at.
  When two setup documents disagree about a value the owner must paste, the
  disagreement is the defect, whichever one is right.
- **Follow-up (2026-08-30, same day):** the identical error reappeared after
  the fix, from a `.env` that was already correct. Two Streamlit servers were
  running — port 8501 started the previous night, port 8502 started eight
  minutes before the file was rewritten — and `load_project_environment` calls
  `load_dotenv(override=False)` once at import. A Streamlit rerun re-executes
  the script but not the interpreter, so `os.environ` keeps the value the
  process started with for its whole life, and the app goes on dialling a host
  that is no longer written down anywhere. Restarting the server resolved it;
  verified with `env -i` so nothing was inherited. **Lesson:** editing `.env`
  changes nothing about a process already running, and the resulting error
  names the *old* value, which makes a corrected file look uncorrected — the
  most confusing possible symptom, because the evidence on disk contradicts
  the evidence on screen. Before re-diagnosing a config error, compare the
  file's mtime against the server's start time; if the process is older, the
  only finding is that it needs a restart. Check for more than one server, too:
  a stale instance on another port serves a stale environment indefinitely.

## EL-079 — The error named a value the configuration file no longer held

- **Date:** 2026-08-30
- **Status:** Resolved
- **Area:** Configuration / operator experience
- **Observation:** During the first live setup, the application reported
  `failed to resolve host 'db.<ref>.supabase.co'`. The `.env` file on disk
  contained no such host — it held the correct pooler string, verified by
  parsing it. Roughly ten minutes went into looking at a file that was
  already right.
- **Cause:** Two things compounding. `mdcs.config.load_project_environment`
  loads the file once at process start with `override=False`, so a running
  Streamlit process keeps the values it began with — an edit to `.env` is
  invisible to it, and a Streamlit *rerun* is not a restart. And the raw
  driver error names a host without saying which of the several connection
  strings Supabase offers that host belongs to, so it reads as a network
  problem rather than as a stale process holding a superseded setting.
- **Correction:** `mdcs/cloud/db.py` now diagnoses a connection failure
  before raising it: it recognises the direct-connection host, an unreplaced
  `[YOUR-PASSWORD]` placeholder, and session mode on the pooler, and in every
  case adds that a host which does not match the configuration means the
  process is still running with what it started with. Any credential-bearing
  URL in the driver's own message is redacted first, and a test asserts a
  password cannot reach the message. `scripts/mdcs_doctor.py` reports the
  same state from a fresh process, which is what settles the question.
- **Lesson:** When configuration is read once at startup, an error message is
  evidence about the *process*, not about the file — and the two diverge
  exactly when somebody is midway through fixing something. Any error that
  quotes a configured value should say where that value came from, or at
  minimum that a restart is what makes the file and the process agree. The
  general form: a diagnostic that reports state without reporting its
  vintage sends people to edit something that is already correct.

## EL-080 — A read-only token, reported to the browser as a CORS failure

- **Date:** 2026-08-30
- **Status:** Resolved
- **Area:** Cloud storage / diagnosis
- **Observation:** The first real browser upload failed on all three files.
  The console said only this, three times: *Access to XMLHttpRequest at
  'https://<account>.r2.cloudflarestorage.com/mdcs-manuscripts…' from origin
  'http://localhost:8501' has been blocked by CORS policy: No
  'Access-Control-Allow-Origin' header is present on the requested resource*,
  followed by `net::ERR_FAILED`. The uploader showed `failed` with no status
  code, because `XMLHttpRequest` reports a CORS block through `onerror`,
  which has no status to show. `scripts/mdcs_doctor.py --check-connections`
  had reported the bucket green minutes earlier. Everything pointed at the
  bucket's CORS rule — the failure this repository had already predicted, in
  writing, as the most likely one.
- **Cause:** The CORS rule was correct and had been all along. Sending the
  browser's own preflight from Python — `OPTIONS` on a pre-signed URL, with
  `Origin: http://localhost:8501` — returned `204` and
  `access-control-allow-origin: http://localhost:8501`,
  `access-control-allow-methods: PUT, GET`. The `PUT` itself then returned
  `403 AccessDenied`, and `PutObject` through boto3 with the same credentials
  failed identically while `list_objects_v2` succeeded. The R2 API token has
  Object **Read**, not Object Read & Write. R2 does not attach
  `Access-Control-Allow-Origin` to its error responses, so a 403 arrives at
  the browser stripped of the header that makes it legible, and the browser
  can only describe what it sees: a response it is not allowed to read. The
  permissions failure was wearing the CORS failure's clothes.
- **Why the doctor missed it:** `--check-connections` is documented as
  reads-only and calls `list_objects`, which is precisely the one operation a
  read-only token performs perfectly. It was answering "can this machine
  reach the bucket", and it was believed to be answering "can this machine
  use the bucket". Nothing in its output was false.
- **Correction:** `scripts/mdcs_doctor.py --check-upload` now tests the thing
  the uploader actually does: it writes a probe object, reads it back,
  deletes it, and sends a real CORS preflight for a chosen `--origin`. It
  reports the write and the CORS rule as two separate lines, so a token
  problem cannot present as a bucket-rule problem again. On the configuration
  that produced this entry it prints, correctly, that the token cannot write
  and that the bucket allows `PUT` from `http://localhost:8501`. The owner
  then set the token to Object Read & Write and all four lines went green.
- **A second wrong belief, corrected by a screenshot:** the first version of
  this entry, of the doctor's own hint, and of `docs/DEPLOYMENT.md` all said
  an R2 token's permission cannot be changed after creation, so a read-only
  token means minting a new one and replacing both key variables. That is
  false. Cloudflare's *Edit Account API Token* screen carries the same
  four-way permission radio group as the create screen, and editing the
  permission does not roll the token — the access key ID and secret keep
  working. The owner had already replaced the token once, needlessly, on that
  advice. Both documents and the hint now say to edit the token instead.
- **Restarting is still required.** Editing the permission changes what the
  credentials are allowed to do, not what they are, so `.env` needs no edit —
  but a process that already holds a client keeps using it, and the browser
  keeps failing until Streamlit is restarted (EL-079 again, from the other
  direction: there the file had changed and the process had not; here nothing
  local changed at all and the process still had to restart).
- **Lesson:** A predicted failure is a hypothesis with a head start, and a
  head start is not evidence. This repository had named the CORS rule as the
  most likely first failure, the browser's message named CORS, and the two
  agreeing made a wrong answer feel confirmed twice over. What settled it was
  reproducing the browser's two requests separately from Python: the
  preflight passed, the PUT did not. The general form: when a client can only
  report what it is *permitted* to see, its error names the permission, not
  the fault — so re-run its individual requests from somewhere that sees the
  whole response. And a health check earns trust only for the operation it
  actually performs; a check that reads cannot vouch for a write.
  The second lesson is narrower and sharper: this entry asserted a platform
  limitation — "the permission cannot be changed" — that nobody had checked,
  and it cost the owner a wasted token rotation. A screenshot of the actual
  screen settled it in seconds. Claims about what a third-party console will
  not let you do are the easiest kind to state confidently and the cheapest
  kind to verify; write them down only after looking.

## EL-081 — A limit that came from an encoding, not from a requirement

- **Date:** 2026-08-30
- **Status:** Resolved
- **Area:** Cloud upload / browser payload
- **Observation:** The first upload of a real book was met with *"This panel
  can take 60 files at a time. Add the first 60, then add the rest the same
  way."* The books this product exists for run to hundreds of pages, and the
  700-page book is the one the whole cloud pipeline was built for. The panel
  was not merely awkward at that size, it refused the entire selection: more
  files than slots sent **nothing**, so a person who chose a whole book got
  no upload at all and no partial progress.
- **Cause:** The pool of pre-signed destinations is inlined into the page as
  JSON, one complete URL per slot, at roughly 550 bytes each. Sixty was the
  number where that stayed small, so the payload encoding — not storage, not
  signing, not any external limit — set the maximum size of a book. Signing
  is local arithmetic at about 0.12 ms per URL, so the cost that appeared to
  justify the cap was never the cost that mattered.
- **Correction:** `objects.compact_upload_pool` factors the pool into what
  the slots share and what varies. Every URL in one pool is signed for the
  same bucket, credential and expiry, and differs in exactly two places: the
  slot's key and the signature. Sending the shared part once takes a slot
  from ~550 bytes to ~83. The default pool is now 1200 (cap 5000), and the
  payload for 1200 slots is 98 KB — a third of what 60 uncompacted slots
  would have cost had they been 622 KB, and smaller in absolute terms than
  the old encoding at a twentieth of the capacity. Overflow now uploads what
  there is room for and says what is left, instead of refusing everything.
- **Two things the change dragged into view.** Which parameters vary is
  *discovered*, not assumed: `X-Amz-Date` also varies whenever minting a long
  pool crosses a one-second boundary, which happens by luck rather than by
  size. The first version of the encoder assumed only the signature varied
  and silently fell back to the fat form when it did not — a 1500-slot pool
  worked or did not work depending on when it was run. And the upload URL
  TTL was one hour, which is shorter than a 1.4 GB book takes on a 2 Mbps
  connection (93 minutes): the newly-permitted upload would have outlived its
  own URLs. It is now six hours.
- **How it is verified:** `compact_upload_pool` reconstructs every URL from
  its own template and compares it with the original before returning, and
  returns `None` rather than an approximation if any differs — correct or
  nothing. Beyond that, `tests/test_cloud_uploader.py` lifts the panel's
  actual `expand()` source out of the HTML it ships in, runs it under `node`
  on a Python-built payload, and requires the URLs back byte-for-byte. That
  test was confirmed to fail when the JavaScript is wrong, and skips where
  `node` is absent.
- **Lesson:** A limit expressed to the user as a rule about their work
  ("60 files at a time") deserves tracing back to what actually imposes it.
  This one was a property of a wire format nobody had looked at twice, and it
  had quietly redefined the product's central case — the long book — as the
  unsupported one. The tell was the mismatch in kind: the constraint was
  stated in files, the cause was in bytes, and nothing connected them but the
  assumption that one URL per slot was the only way to send a pool. Also:
  refusing an oversized request entirely is almost never better than doing
  the part that fits and saying what is left.

## EL-082 — A frame is not a page, and three formats disagreed about it

- **Date:** 2026-08-31
- **Status:** Resolved
- **Area:** Upload intake (`mdcs/intake.py`, `mdcs/cloud/documents.py`)
- **Observation:** Asked whether a book upload failed because its file was
  not a PDF, a format matrix was run through `expand_upload` instead of
  reasoned about. The extension theory was wrong — nothing in the intake or
  the cloud upload path consults an extension — but the matrix exposed three
  real defects, none of which anyone had reported:
  1. A dual-camera phone photograph (an MPO — what Samsung, Fujifilm and
     several Android cameras write for a single shutter press) has
     `n_frames == 2`, so one photograph of one page became **two pages**.
     The second is the other lens. In the cloud pipeline that is a paid read
     of a duplicate, and a sheet in the book that was never in the book.
  2. An animated GIF or WEBP, and a Photoshop file, split the same way — by
     motion frames and by layers respectively.
  3. A camera raw file (CR2, NEF, ARW, DNG) was refused outright with
     "export it as an ordinary photo", although every one of them carries a
     full-size JPEG of the same picture inside it.
  A fourth was a product decision rather than a bug: a Word file, EPUB or
  zip of page photographs — which is how people who do not use PDF actually
  send a book — was refused with "unzip it and upload the page images
  inside", making the person do by hand what the code could do exactly.
- **Evidence:** A 26-format probe through `expand_upload` and
  `count_pages`. Before: `MPO-real → pages=2`, `GIF-animated → pages=2`,
  `CR2-shaped → REFUSED`, `word.docx → REFUSED`. After:
  `MPO → 1`, `GIF-animated → 1`, multi-page TIFF still `→ 4`,
  `CR2-shaped → 1`, `word.docx → 2`. Both pipelines agree on every count;
  `tests/test_cloud_documents.py::ArchiveAgreementTests` holds that.
- **Learning:** `n_frames` answers "how many images are in this file", which
  is not the question the pipeline is asking. The question is "how many
  sheets of paper are in this file", and only a document scanner's formats
  (TIFF, DCX) answer it the same way. Frame-splitting is now allowed for
  those two and nothing else. The general shape: a library's count and the
  product's count can have the same type and different meanings, and the
  cost of confusing them is paid silently, in the middle of somebody's book.
- **A second lesson about diagnosis.** "The extension was wrong" was
  checkable in three greps (`source_key` writes no extension, the picker has
  no `accept`, `looks_like_pdf` reads bytes). Running the format matrix cost
  little more and found four things the theory would never have reached.
  When the question is "does this input class work", enumerate the class.
- **Prevention / next check:** `page_frames` is the single shared rule and
  both readers call it; `member_holds_pages` is the single shared archive
  rule and both readers call it. `tests/test_intake.py::FrameMeaningTests`
  fails if a frame is ever treated as a sheet again. Still unhandled by
  choice, each with an accurate message rather than a silent failure: SVG
  (a drawing in text form, no rasteriser installed), video, and a raw file
  with no embedded preview.

## EL-083 — A finished polling fragment still looks like unfinished work

- **Date:** 2026-08-31
- **Status:** Resolved
- **Area:** Cloud progress / Streamlit fragments
- **Observation:** The `LORD` run showed 3/3 pages read, zero running and zero
  failed, yet Streamlit kept displaying activity and the page kept refreshing
  every three seconds. Browser-console errors pointed at extensions and iframe
  permission warnings, but none described the database or reading path; the
  successful terminal counts were the decisive evidence.
- **Cause:** `render_book_dashboard` was always decorated with
  `st.fragment(run_every=3.0)`. `run_every` belongs to the fragment definition,
  not to the book state, so reaching `complete` changed the text inside the
  panel but never removed its timer.
- **Correction:** The dashboard reads the current book before defining the
  fragment and uses `run_every=None` for `complete`, `failed`, or missing
  books. If an active poll advances the book across that boundary, it makes
  one app-scoped rerun; the new definition is static. Finished download
  controls are also above the page preview, so a long viewer cannot hide the
  action that completion unlocks.
- **Verification / lesson:**
  `tests/test_cloud_progress.py::DashboardTests::test_a_finished_book_renders_as_a_static_fragment`
  records the actual interval passed to Streamlit and requires `None`.
  Extension console noise is not evidence of an application loop; read the
  product state first, then find the code that schedules its next run.

## EL-084 — The first title block is not necessarily the book title

- **Date:** 2026-08-31
- **Status:** Resolved
- **Area:** Complete-book assembly / publication metadata
- **Observation:** Both live `LORD` files opened correctly, but their document
  title was `GYANDOH AND GRIFFITHS’`. The photographed book prints the full
  title `GYANDOH & GRIFFITHS’ SOURCEBOOK OF THE CONSTITUTIONAL LAW OF GHANA`.
  Page 2 had been accurately represented as several ordered `title` blocks;
  the assembly code retained only the first.
- **Cause:** `_detect_book_title` assumed one title block contained the whole
  title. That held for synthetic fixtures and failed on an ordinary multi-line
  title page. The preceding front-cover reading already carried the complete
  title in one block but was excluded from title inference.
- **Correction:** Title inference considers printed chapter/title candidates
  from both the detected title page and front cover and selects the most
  complete candidate. The user-entered title still overrides detection. This
  is deliberately narrower than guessing how to join arbitrary lines such as
  edition, volume, editor, citation, and publisher metadata.
- **Verification / lesson:** A regression fixture reproduces the real cover,
  split title page, and edition line. The live book was rebuilt after the fix:
  Word and PDF both validated and used the full printed title. Synthetic
  exporter success proves file mechanics, not the correctness of publication
  metadata; always inspect at least the title and page count from a real book.

## EL-085 — A structurally valid export can still look unlike a book

- **Date:** 2026-08-31
- **Status:** Resolved
- **Area:** Complete-book typography / front matter
- **Observation:** The real `LORD` Word and PDF files were valid and carried
  the right text, but a rendered-page inspection exposed two publication
  defects that byte, XML and reopen tests could not see. Every title-page
  line—title, edition, volume, editor, citation and publisher—had the same
  chapter-heading weight. The copyright leaf carried the book title as a
  running head and an invented page 1. PDF bookmarks also treated title-page
  metadata as chapters.
- **Cause:** Structured `page_header` blocks with role `title` had been mapped
  mechanically to `CHAPTER`, and furniture knew about covers, title pages,
  contents and blanks but not photographed copyright/publication leaves. The
  renderer was internally consistent with a classification that was too
  coarse for book design.
- **Correction:** Both exporters share a restrained title-page hierarchy:
  primary title, edition/volume, credit and imprint. Title-page lines no
  longer create chapter outline entries. Early unnumbered publication leaves
  are detected from copyright/rights/ISBN/publisher/typesetter evidence and
  rendered as bare front matter; reviewers can also set that page kind
  manually. The cloud completion screen separately reports unclear spans so
  “book-ready layout” cannot be mistaken for “every word verified.”
- **Verification / lesson:** Four regression tests cover automatic and manual
  publication-page classification, furniture mode, Word font hierarchy and
  PDF outline contents. The real three-page PDF was rendered again and its
  cover, title page and copyright page inspected visually. Document validity
  is necessary but cannot prove publication design: render representative
  pages, and keep layout readiness separate from transcription certainty.

## EL-086 — A review-block count is not an unclear-word count

- **Date:** 2026-08-31
- **Status:** Resolved
- **Area:** Cloud completion quality wording
- **Observation:** The first completion warning described
  `sum(unclear_count)` as a number of “unclear places.” On the live `LORD`
  copyright page, one stored count can cover a block containing more than one
  uncertainty marker, so that wording understated the visible gaps.
- **Cause:** `tasks.process_page` stores the number of layout blocks whose
  `needs_review` flag is true. The column's old name sounds more granular than
  its actual producer, and the UI inherited that implication without tracing
  how the value was calculated.
- **Correction / lesson:** The aggregate and UI now call the value
  `review_blocks` and “text sections for review”; the count of affected pages
  is reported separately. A metric must be named for the unit its producer
  counts, not the unit a downstream screen wishes it counted.

## EL-087 — A database socket wait can look like an app loading loop

- **Date:** 2026-08-31
- **Status:** Mitigated; external cause unconfirmed
- **Area:** Cloud progress / Supabase transaction pooler
- **Observation:** During the final live check, `list_books()` returned the
  real `LORD` row, then `book_progress()` opened a fresh connection and waited
  beyond a 12-second diagnostic alarm. The local Streamlit health endpoint
  still returned `ok`. With no driver connection timeout, the same condition
  can hold a page request indefinitely and present as Streamlit “still
  loading.”
- **Cause:** The precise external cause was not established; evidence only
  proves that a fresh psycopg connection to the configured transaction pooler
  did not complete during that interval. It must not be relabelled as a CORS,
  formatter, or authentication problem without further evidence.
- **Correction:** `_connect` now passes a ten-second `connect_timeout`. The
  cloud shell, progress viewer and finished-file panel catch the resulting
  database error and show a retryable **book library did not answer** message
  instead of a redacted exception or unbounded spinner. Tests pin both the
  driver setting and the page-level recovery behavior.
- **Lesson:** Application health and dependency health are different facts.
  Bound every external connection wait, surface which dependency did not
  answer, and do not let a healthy web process turn a dead socket into an
  endless product state.

## EL-090 — A freshly signed URL is a fresh download

> Renumbered from EL-086 on 2026-08-31. Two entries were written with that
> number on the same day by different sessions; this is the later of the two.
> Nothing about the entry itself changed.

- **Date:** 2026-08-31
- **Status:** Resolved
- **Area:** Cloud pipeline / live page viewer
- **Observation:** Choosing a page in the live viewer took seconds to show
  anything, and a page already on screen visibly reloaded while the book was
  being read.
- **Cause:** `render_page_preview` called `objects.presigned_download` on every
  render, and the panel re-renders every three seconds. Signing is local and
  cheap, so it looked free — but the signature is part of the URL, so each
  render handed the browser a *different* address for the same photograph.
  The browser cache never applied and Streamlit replaced the image element
  each time. Every click also waited on a full `ingest.advance_book` pass,
  because the pipeline's clock was tied to the render rather than to the poll.
- **Correction:** One signed URL per image key is held in session state and
  re-used for half the signature's life, so the address is stable and the
  browser keeps the picture; the pages either side of the one on screen are
  fetched at zero size so an arrow lands on an image already in hand. The
  book is advanced at most once per poll interval, never on a click. The
  page list became two arrows whose move is made in the click's callback, so
  a step costs the one rerun the click already caused.
- **Verification / lesson:** `tests/test_cloud_progress.py` asserts the same
  key is signed once across two renders, that different keys differ, and that
  the arrows step and stop at the ends; 734 tests green. Cheapness in the
  server is not cheapness in the browser: a value that identifies a cached
  resource must be stable, or the cache does not exist.

## EL-088 — An inferred folio must not look printed

- **Date:** 2026-08-31
- **Status:** Resolved
- **Area:** Complete-book numbering / finished Word and PDF
- **Observation:** The assembly already distinguished a printed page number
  from one estimated between neighbouring numbered sheets, and the studio
  warned about the estimate. The finished files nevertheless printed both in
  exactly the same way. Once detached from the studio, page `11` looked like
  direct evidence from the original even when the original folio was
  unreadable.
- **Cause:** `display_number` served two different jobs: the numeric value used
  by ordering and review controls, and the publication label shown to a
  reader. The exporter used that internal value without carrying its
  `number_source` provenance into page furniture or contents.
- **Correction:** The internal number stays unchanged, while `folio_label`
  marks an estimate as `11?`. `folio_note` says the original page number is
  unclear and records whether sequence alone supplied the position or a
  sentence continuing across the page break independently confirmed it. Word
  and PDF use both values, and generated contents use the marked label.
- **Verification / lesson:** A three-sheet regression has printed anchors 10
  and 12, no readable folio on the middle sheet, and a sentence running from
  sheet 10 onto it. The draft records estimated 11 plus continuity evidence;
  both exported formats contain `11?` and the continuing-sentence note.
  Continuity can strengthen page placement, but it must not silently convert
  an inference into a printed fact or reorder source sheets by itself.

## EL-089 — Review photographs and a finished e-book are different outputs

- **Date:** 2026-08-31
- **Status:** Resolved
- **Area:** Complete-book export / cloud download
- **Observation:** Finished Word/PDF downloads could include cover photographs
  even when the per-page image option was off, and both local and cloud screens
  exposed ways to append source photographs. That produced proof copies rather
  than the clean, ready-to-read e-book the owner asked to download.
- **Cause:** Covers were treated as photographs unconditionally, while body
  images were controlled separately. The same exporter API was serving both a
  review-proof use case and the product's finished-edition use case without an
  explicit boundary.
- **Correction:** Both product screens now produce clean typeset files only and
  invalidate older prepared session files from the photo-bearing edition.
  Cloud export does not download image objects by default. Exporters gate
  covers as well as body images; readable cover wording is typeset, and an
  artwork-only front cover uses the detected title and author rather than
  becoming blank. Source photographs remain in the studio as review evidence.
  An explicit programmatic image mode remains separate for internal proofs.
- **Verification / lesson:** Tests require no Word media parts, no PDF page
  images, no object-store image downloads from the finished cloud path, and a
  visible title on an artwork-only cover. The focused suite passed 88 tests;
  the canonical command `.venv/bin/python -m pytest tests -q` passed 737 tests
  plus 24 subtests. A finished publication and its evidence bundle should not
  be the same artifact merely because both can be built from the same pages.

## EL-091 — An interrupted session leaves no account of its own work

> Written as EL-090 and renumbered minutes later: a concurrent session had
> already claimed that number. Two assistants appending to the same ledger can
> pick the same next identifier; check the tail again immediately before
> writing.

- **Date:** 2026-08-31
- **Status:** Mitigated
- **Area:** Continuity between Claude, Codex, and future context windows
- **Observation:** The handoff records describe the system and its failures but
  not the sequence of work. When a session ends early — a dropped connection, a
  closed window, a context window that filled — whatever it had done since the
  last document update existed only in chat. The working tree today shows the
  shape of this: fifteen modified files and fifteen untracked ones, correct and
  described in `BUILD_STATUS.md`, but with no record of which session produced
  which part or what was in flight when it stopped.
- **Evidence:** `git status --porcelain` against `4599786`; `BUILD_STATUS.md`
  documents the cloud pipeline's state without attributing any of it to a
  session, and the owner reported losing work context across disconnects.
- **Cause:** Both existing records are written at the *end* of a task. An
  interruption is precisely the case where that end never arrives, so the
  interrupted work is the work least likely to be written down.
- **Correction:** `docs/SESSION_LOG.md` plus `scripts/mdcs_session_log.py`. The
  log is read at the start of a session (`brief`, run automatically for Claude
  by a `SessionStart` hook) and written at the end of one — and, crucially,
  again *on resuming after a break, before the new request is started*, so the
  interrupted session's work is recorded by the session that follows it rather
  than by the one that was cut off. `brief` also compares the newest entry's
  commit against `HEAD` and names commits that arrived after it, which surfaces
  work that was done but never logged.
- **Verification / lesson:** `python3 scripts/mdcs_session_log.py brief`,
  `facts` and `append` all run; the canonical suite passed 737 tests plus 24
  subtests afterwards. The lesson is that a record written only at the end of a
  task cannot describe a task that was interrupted; recovery has to be the
  responsibility of the next session, and it has to happen before that session
  starts anything new.

## EL-092 — Deployed to Modal, and still running everything locally

> Renumbered from EL-091 on 2026-08-31, minutes after it was written: another
> session appended its own EL-091 while this one was being composed. Second
> occurrence of the same collision today — see the note under EL-090.

- **Date:** 2026-08-31
- **Status:** Resolved
- **Area:** Cloud pipeline / environment
- **Observation:** The Modal app deployed successfully, the secret was
  created, and the pipeline went on doing every page on the owner's machine.
  Nothing reported a problem, because from the pipeline's point of view
  nothing was wrong: it had simply never been told Modal existed.
- **Cause:** Two independent gaps, each silent. `MDCS_MODAL_APP` was still
  blank, and `ingest.modal_configured()` requires it. And `modal` was
  installed under the pyenv interpreter that ran `modal deploy`, not in
  `.venv` — the application imports `modal` from `.venv`, so even with the
  variable set the import would have failed and the function would have
  returned False. `modal_configured()` returning False is not an error
  condition; it is the documented signal to use the detached local process,
  so both faults expressed themselves as "it works, slowly".
- **Correction:** `modal` installed into `.venv` via `requirements-cloud.txt`,
  `MDCS_MODAL_APP=mdcs` set, and a remote call made to prove the path — the
  first one, since `modal secret list` showed the secret had never been used.
  `scripts/mdcs_doctor.py` already lists `MDCS_MODAL_APP` under *Parallel
  workers*, which is where this would have been visible.
- **Lesson:** A capability that degrades gracefully cannot report its own
  absence, so "deployed" and "in use" are separate facts and have to be
  checked separately. Two questions settle it: does the *application's*
  interpreter import the client, and has the remote side any record of ever
  being called? `modal secret list` showing **Last used at: –** was the
  decisive evidence here and cost nothing to look at.

## EL-093

- **Date:** 2026-09-02
- **Status:** Resolved
- **Area:** Deployment / packaging
- **Observation:** Every environment variable Modal needs was set on the Render
  web service — `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET`, `MDCS_MODAL_APP` — and
  the service would still have read every page in a detached local process
  inside its single container, reporting nothing wrong.
- **Cause:** `modal` was listed in `requirements-cloud.txt`, and the
  `Dockerfile` installs `requirements.txt` only. `ingest.modal_configured()`
  checks `MDCS_MODAL_APP` *and* imports `modal`; the import would have failed
  in the image, the function would have returned False, and False is the
  documented signal to fall back — not an error. This is EL-092's failure
  wearing different clothes: there the client was missing from `.venv`, here
  from the deployed image. The first fix made the local path work and left the
  deployed path broken in exactly the same way.
- **Correction:** `modal>=0.64,<2` moved into `requirements.txt`, with a
  comment in both files saying why. PyMuPDF stays in `requirements-cloud.txt`,
  where its AGPL licence remains the deployer's decision — the split is about
  licensing, not about optionality, and treating it as "optional extras"
  is what let a required client sit in it. Verified after deploy by reading
  `modal-1.5.5` out of the build log's `Successfully installed` line.
- **Lesson:** Configuration and code ship through different pipes, and setting
  a credential proves nothing about whether the library that reads it is
  present. When a dependency file is not installed by the build, everything in
  it is absent from production however carefully the variables were set — so
  check what the *image* installs, not what the repository lists. A file named
  for a category ("cloud extras") invites exactly this: name it for the
  decision it encodes instead.

## EL-094

- **Date:** 2026-09-02
- **Status:** Resolved
- **Area:** Deployment / the served document
- **Observation:** The live service returned HTTP 200 and the same 7 KB of
  HTML for `/robots.txt`, `/sitemap.xml`, `/llms.txt`, `/favicon.ico` and any
  mistyped address, and the source of every one of them read
  `<title>Streamlit</title>`. Nothing in the application was broken and no
  test failed; `app.py` sets a perfectly good `page_title`.
- **Cause:** Two properties of a single-page framework, neither visible from
  inside it. The HTML shell is filled in by JavaScript *after* it is served,
  so `st.set_page_config` cannot alter what a crawler, a link preview, or a
  browser tab reads before the bundle loads. And the server routes every
  unmatched path to that same shell, so there is no 404 and no room for a
  file the application does not already know about.
- **Correction:** Fixed in front of the framework, not inside it: a static
  site (`site_src/` → `site/`) published as its own Render service, and
  `scripts/brand_app_shell.py` rewriting the installed shell during the
  Docker build with a `--check` run straight after so an upgrade breaks the
  build instead of the branding.
- **Lesson:** Verify what the *server sends*, not what the framework was
  configured to send — `curl` the deployed URL and read the source. A
  single-page application's configuration describes the page it will build in
  the browser, which is a different artefact from the document it serves, and
  everything that reads a site without running its JavaScript — search
  engines, chat previews, the tab during load — only ever sees the second.
  The same shape hid a second defect: a framework that answers every path
  cannot report a missing one, so *no URL can 404*, and a probe for a file
  that was never created returns 200 and looks like success.


## EL-095

> Written as EL-094 and renumbered. A concurrent session claimed that number
> for the served-document entry above at 04:56, thirteen minutes before this
> one was appended; two entries under one identifier make every reference to
> it ambiguous. Same repair as the EL-086 pair in S-002.

- **Date:** 2026-09-02
- **Status:** Open — understood, not yet fixed
- **Area:** Page reading / provider fallback
- **Observation:** In the 20-page cloud pilot, page 12 came back correct but
  thinner than its neighbours. Its text was complete and in the right place;
  what was missing was structure. Where an OpenAI page produced five blocks —
  three `title`, one body, one `printed_page_number` — the same sheet through
  the fallback produced four, with `role` set on the first alone and no
  printed page number at all. In the finished Word file that page contributed
  one Contents line where every other page contributed three.
- **Cause:** Page 12 was read by `gemini/gemini-3.7-flash` rather than
  `openai/gpt-5.6-terra`: the primary provider failed for that one page and
  `MDCS_VLM_FALLBACK_PROVIDERS` did exactly what it is for, inside a single
  attempt (`attempts=1`). The fallback is not a worse reader — the
  transcription is right — but it populates the structured document more
  sparsely, and nothing downstream distinguishes "this page has no headings"
  from "this page's headings were not labelled".
- **Correction:** None yet. Recorded here because it is invisible by design:
  the run reported 20/20 done and 0 failed, which is true, and the difference
  only shows up in the table of contents of the finished book.
- **Lesson:** A fallback that succeeds still changes the output. Provider
  agreement was checked on *whether* a page reads, never on *how much
  structure* comes back, so the chain was tested for availability and not for
  fidelity. On a long book the affected pages are unpredictable and few, which
  makes this the kind of defect that ships: worth asserting block-role parity
  across providers, and worth showing the provider per page where a reader can
  see it. First live exercise of the Gemini fallback, which until now had
  never been called against the real API.

## EL-096 — A credential handoff is not complete until the destination uses it

- **Date:** 2026-09-02
- **Status:** Resolved
- **Area:** Deployment / credentials and browser upload
- **Observation:** The live Render service had ten application settings but
  none of the nine settings that activate R2, the Supabase pooler, Gemini or
  Modal. Adding them made the server complete on paper, while the production
  browser origin was still absent from the bucket's CORS policy. Separately,
  `modal token new` wrote its local profile file with mode `0644` on this
  machine, broader than a credential file should be.
- **Evidence:** The Render API was read and reported by key name and non-empty
  state only: it moved from ten to nineteen settings, then to twenty when
  `MDCS_PUBLIC_URL` was added. The first production-origin doctor run reported
  a 403 CORS preflight; after the rule change the same command passed its
  write, read, preflight and delete checks. A one-off job in Render's deployed
  image then successfully invoked Modal's zero-page path. No manuscript was
  used. Local `stat` showed the Modal profile at `0644` before correction and
  `0600` afterwards.
- **Complications:** Python's standard `urllib` path rejected the Render API's
  TLS chain on this installation before sending a request. The retry used the
  project's `requests`/CA bundle; certificate verification was never disabled.
  Wrangler also accepted snake-case optional CORS fields while silently
  dropping them; its list command exposed the loss, and the policy was written
  again with `exposeHeaders` and `maxAgeSeconds`.
- **Correction / lesson:** A dedicated `render-mdcs` Modal token was transferred
  directly from local credential stores to Render's environment API without
  being printed, logged, committed or copied into `.env`; local credential
  files are owner-only. R2 now allows exactly the production origin and the two
  development origins, and exposes ETag with a one-hour preflight cache. The
  reusable rule is to verify all three boundaries independently: the host has
  the named values, the browser origin can exercise the signed operation, and
  a process inside the deployed image can authenticate to the worker. Never
  treat a successful settings write as proof of any of those three.

## EL-097 — Silence between browser uploads is not proof that a large upload ended

- **Date:** 2026-09-02
- **Status:** Resolved in code; production deployment and recovery pending at
  the time of this entry
- **Area:** Cloud ingestion / direct browser upload / data completeness
- **Observation:** A reader selected 700 page photographs, but the finished
  book showed only 45 pages. The old pipeline inferred that an upload had
  ended after the source prefix was quiet for 25 seconds. During a normal
  pause in a long upload it began inspection, changed the book state, and a
  later whole-app rerun removed the uploader iframe that still held the
  unsent browser files.
- **Evidence:** A count-only production audit found 82 non-empty source
  objects in R2, 45 source keys represented in `mdcs_pages`, and 37 stored
  source objects with no page row. The upload predates control markers, so
  the bucket cannot independently attest to the originally selected count;
  using the reader's 700-file selection, 618 files never reached storage.
  No manuscript image or transcription was printed by the audit.
- **Correction / lesson:** The browser now writes a per-visit heartbeat before
  and during upload and a completion marker afterwards. The server will not
  inspect while that heartbeat is live; markerless uploads use a conservative
  180-second fallback. The uploader remains mounted while files are in
  flight, retries transient failures, shows selected/stored/failed counts,
  and sorts file names numerically. Finished books are checked for stored
  sources that have no page row; reinspection adds only those sources after
  the existing page numbers and does not reread or overwrite existing pages.
  A separate **Add more pages** path starts after the highest stored slot, so
  an interrupted book can safely receive the files that never left the
  browser. Never infer completion of a client-side multi-file transfer from
  a short gap in server-side arrivals.

## EL-098 — A PDF font failure must not discard an already-built Word edition

- **Date:** 2026-09-02
- **Status:** Resolved in code; production deployment pending at the time of
  this entry
- **Area:** Unicode export / deployment packaging / failure isolation
- **Observation:** Exporting the affected book reported: “A Unicode font is
  required to export Ghanaian and phonetic characters as PDF.” The same
  combined action also withheld the Word download even though DOCX does not
  need a locally embedded font.
- **Evidence:** The exporter searched only a few fixed operating-system font
  paths and shipped no font of its own. `cloud_book_exports` then built DOCX
  and PDF inside one return expression, so the PDF exception discarded the
  successful DOCX result. A later one-off check found a usable font in the
  current Render image, which means the original failing runtime cannot be
  reconstructed as a simple “Render has no fonts” claim. With the corrected
  code, the actual 45-page cloud book built a 153,465-byte DOCX and a
  224,662-byte PDF with no export error; only byte counts were printed.
- **Correction / lesson:** MDCS now carries DejaVu Serif regular, bold, and
  italic under `assets/fonts/`, searches installed fonts dynamically, accepts
  an explicit `MDCS_UNICODE_FONT` path, and installs DejaVu in its production
  image as a second line of defence. Word and PDF are built independently and
  the interface offers whichever edition succeeds while naming a failure for
  the other. A portable document generator must package the glyph resource it
  requires, and sibling output formats must not share an all-or-nothing
  failure boundary.

## EL-099 — A worker that hands work to another worker needs the same settings the web process has

- **Date:** 2026-09-02
- **Status:** Resolved and verified live
- **Area:** Cloud pipeline / Modal deployment / silent fallback
- **Observation:** The new `sweep` function — the scheduled clock that lets a
  book finish with nobody watching — moved a live pilot book from
  `awaiting_upload` to `inspecting` and then left it there. Repeated sweeps
  returned `inspecting` for the same book and made no further progress. The
  same book, passed to `inspect_book.remote()` by hand, finished in **9.5
  seconds** and returned `{'source_count': 6, 'total_pages': 6,
  'reading_started': True}`.
- **Cause:** `ingest.modal_configured()` asks for two things: the `modal`
  client and `MDCS_MODAL_APP`. Both are set on Render, so the *web* process
  hands work to Modal correctly, and every test of that path passed. Inside a
  Modal container neither was present — the worker image installed no `modal`
  client, and `MDCS_MODAL_APP` lives in Render's environment rather than in
  the `mdcs-secrets` secret. So `start_inspection`, called from the sweep,
  took its fallback branch: a detached local subprocess. That is exactly
  right on a laptop and useless in a container, which exits the moment the
  function returns and takes the subprocess with it.
- **Why it would have been expensive:** the sweep is what puts a book into
  `inspecting`. Every book it touched would have entered a state nothing
  could leave, waited out the 30-minute inspection timeout, been restarted by
  the sweep, and failed the same way — indefinitely. It would have appeared
  only on a book nobody was watching, which is the precise case the sweep was
  built for, and never in a test, because a test process is not a Modal
  container.
- **Correction:** `modal` is now in the worker image, and the image carries
  `MDCS_MODAL_APP` baked from `APP_NAME` — the app's own deployed name —
  rather than depending on a secret that can drift from it.
- **Lesson:** A silent fallback is only safe where the fallback works. This
  one degrades from "hand it to Modal" to "run it beside me", and the second
  half of that sentence is false in a container. When a capability check
  guards a fallback, test the check *in every environment that runs it* —
  a worker that dispatches work is a client too, and needs a client's
  configuration. Verifying it from the machine that deploys it proves
  nothing about the machine that runs it (compare EL-094).

## EL-100 — A pipeline whose only clock is a browser tab stops when the tab does

> The sweep this entry introduces had a fault of its own inside a Modal
> container; EL-099 is the account of it.

- **Date:** 2026-09-02
- **Status:** Resolved in code; production deployment pending at the time of
  this entry
- **Area:** Cloud pipeline / task scheduling / durability
- **Observation:** An audit of the cloud pipeline found that
  `ingest.advance_book` — the function that moves a book from
  `awaiting_upload` to `inspecting` to `ready` to `reading` to `complete` —
  had exactly one caller in the entire repository: the dashboard's polling
  fragment in `progress_view.render_book_dashboard`. There was no cron in
  `render.yaml` and no scheduled Modal function. Meanwhile the upload panel
  tells the person, in as many words, that once their files are stored
  "you can close this tab".
- **Evidence:** `grep` for `advance_book` across `mdcs/` and `scripts/`
  returned `progress_view.py:402` and nothing else. `modal_app.inspect_book`
  ended by returning a summary dict; nothing in it or after it started the
  reading, and `read_book` was reachable only from `modal run`. So the
  failure was not hypothetical but scheduled: upload settles, the tab is
  closed as instructed, inspection runs on Modal for the minutes a large
  book takes, sets the book to `ready`, and returns to nobody. The book then
  sits at `ready` — every page planned, nothing wrong with it, and nothing
  coming. The 20-page pilot did not catch this because it drove `ingest`
  directly rather than through the browser path.
- **Correction / lesson:** `inspect_book` now claims the book and spawns
  `read_book` when its inspection succeeds, and the local detached inspector
  is started with `--read` so it does the same in one process. A `sweep`
  function runs on Modal's own two-minute schedule and calls `advance_book`
  for every part-finished book; `scripts/mdcs_sweep.py` is the same pass as a
  command, for a deployment with no Modal, and `render.yaml` carries the cron
  service commented out beside it. The lesson generalises past this bug: if
  the only thing that advances a durable pipeline is a request handler, the
  pipeline is exactly as durable as somebody's attention. Every other part of
  this design was already proof against a closed tab — the objects survive
  it, the rows survive it, the task stubs survive it. Only the thing that
  noticed was not.


## EL-101 — A status change is not a claim, and the difference is the bill

- **Date:** 2026-09-02
- **Status:** Resolved in code; production deployment pending at the time of
  this entry
- **Area:** Cloud pipeline / concurrency / cost control
- **Observation:** Every transition in `advance_book` was a read followed by
  an unconditional write: read the book, see `ready`, write `reading`, spawn
  the fan-out. Two browsers polling the same book — two tabs, two people, a
  poll racing the new sweep — could both read `ready` before either wrote,
  and both would fan the same seven hundred pages out to the workers.
- **Evidence:** `db.set_book_status` is `update mdcs_books set status = %s
  where id = %s`, with no condition on the current status.
  `tasks.mark_page_running` is documented as a marker rather than a lock, so
  nothing downstream would have stopped the duplicate work either. The
  second reading writes an identical row over the first, so the only trace
  of it would have been the invoice: at 3.7¢ a page, roughly $26 spent to
  produce nothing. `tests/test_cloud_ingest.py` contained no concurrency
  test, and — this is the part worth keeping — the first two tests written
  for it did not fail against the old code either, because calling
  `advance_book` twice in sequence lets the second call read a status the
  first has already written. The bug is a *stale read*, so the test has to
  hold a stale snapshot.
- **Correction / lesson:** `db.claim_book_status` is a conditional update
  (`where id = %s and status = %s`) returning whether it changed a row;
  Postgres serialises the two updates and the loser matches nothing and does
  not spawn. `db.claim_stalled_book` does the same with an age condition
  evaluated against the database's clock, so a container whose clock is fast
  cannot declare a healthy book dead. Two lessons: a read-then-write across
  a network is a race whatever the comment above it says, and a concurrency
  test that does not fail on the unfixed code is testing the sequence, not
  the race.


## EL-102 — A book at `reading` had no way out but success

- **Date:** 2026-09-02
- **Status:** Resolved in code; production deployment pending at the time of
  this entry
- **Area:** Cloud pipeline / failure recovery
- **Observation:** `advance_book` left the `reading` state only when
  `db.book_progress(book_id).complete` — that is, when done plus failed
  reached the total. A fan-out that never landed, or containers taken away
  mid-run, left the book counting towards a number it could never reach.
- **Evidence:** `db.pending_page_jobs` already had a `STALE_RUNNING_MINUTES`
  clause written for exactly this — a page claimed by a worker that died
  before writing its row — but the only caller of `pending_page_jobs` is
  `start_reading`, and the only caller of `start_reading` was the `ready`
  branch. The reclaim was therefore unreachable from the state it was
  written for. The interface offered nothing either: the "Try the pages that
  could not be read again" button renders only for `complete` and `failed`.
- **Correction / lesson:** `advance_book` now measures a stall on the *page*
  rows rather than the book's own record — a book's row is written once when
  reading starts, so its age grows through a perfectly healthy run of seven
  hundred pages, while a page row is touched every time one is claimed, read
  or given up on. When the newest page activity is older than
  `READING_STALL_SECONDS` the book is claimed and dispatched again, and only
  outstanding pages go, so nothing is read or charged for twice. The general
  form: a state whose only exit is the success condition is a state that
  needs a second exit, and existing recovery code is worth nothing until
  something can reach it.


## EL-103 — "Choose those files again" wrote them over the first pages of the book

- **Date:** 2026-09-02
- **Status:** Resolved in code; production deployment pending at the time of
  this entry
- **Area:** Browser upload panel / data loss
- **Observation:** When part of an upload fails, the panel's summary says:
  "The ones named above were not: choose those files again and send them."
  Doing that wrote the re-chosen files to slots 0, 1, 2 — over the opening
  pages of the book the person had just sent.
- **Evidence:** `start()` in `mdcs/cloud/uploader.py` declared `let cursor =
  0` inside itself and indexed `slots[index]` from that cursor. The panel is
  long-lived — choosing files again runs the same `start` in the same scope —
  so every send began at the first destination. The slot number is the page
  number, and a PUT over a key that already exists is a successful PUT, so
  the overwrite was silent at every layer: the browser reported success, the
  bucket reported success, the page count did not change, and the book came
  out the right length with the wrong pages in it. The same shape applied to
  the overflow message, which invites a second send by design.
- **Correction / lesson:** The cursor now lives outside `start` and advances
  across every send the panel makes; capacity is measured from what is left
  rather than from the whole pool; and the wording says the files are added
  after the pages already stored, never over them. Checked by running the
  shipped script in node against a stub DOM, sending twice, and asserting the
  second send lands on slots 3 and 4. The lesson: when a key is also an
  ordinal, "write" and "overwrite" are the same call, so the only thing
  standing between a retry and silent data loss is where the counter is
  declared — and any instruction the interface gives a person is a code path,
  to be tested as one.


## EL-104 — A finishing marker must not speak for an upload that is still going

- **Date:** 2026-09-02
- **Status:** Resolved in code; production deployment pending at the time of
  this entry
- **Area:** Cloud pipeline / upload liveness
- **Observation:** The heartbeat channel added for EL-097 could still report
  a live upload as finished. `upload_activity` picked the visit with the
  freshest *marker* and then answered `finished` if that visit had a `done`
  marker at all, whatever sat beside it.
- **Evidence:** Two routes to it, and the panel's own advice takes the first.
  A second send in one visit writes a new `active` beside the first send's
  `done` — same visit id, because the id is minted once per payload — and the
  `done` was read first. And with two tabs on one book, a tab that finished
  three seconds ago has a fresher marker than a tab still sending whose
  heartbeat is five seconds old, so the finished tab answered for both. In
  either case the book is planned mid-upload, which is EL-097's loss reached
  by a different road.
- **Correction / lesson:** A visit is live when its heartbeat is fresh *and*
  has not been overtaken by its own finishing mark, and any live visit now
  outranks every finished one. The general lesson is about the shape of the
  question: asking "what is the newest thing I have been told?" is not the
  same as asking "is anybody still working?", and only the second one is
  safe to plan a book on.

## EL-105 — A handoff record with a read hook and no write hook loses whoever does not survive to write it

- **Date:** 2026-09-02
- **Status:** Resolved
- **Area:** Continuity / the shared session log
- **Observation:** `docs/SESSION_LOG.md` is how one context window tells the
  next what happened, and until now it was automated in one direction only. A
  `SessionStart` hook read it at every start and resume; nothing wrote it. The
  write was a rule in `AGENTS.md` addressed to whichever assistant was still
  running at the end — which is to say, addressed to exactly the sessions that
  do not need saving.
- **Evidence:** Two faults, and both had already happened in this repository.
  Commit `6fc29ff` landed at 10:09 and sat unlogged; a window arriving at 10:11
  could see *that* there was unlogged work but had to reconstruct *what* from
  `git show --stat`, file timestamps and diffs. Separately, entries S-017 and
  S-018 were written by two different windows one minute apart. `cmd_append`
  read the whole file, derived the next entry number from what it read, and
  wrote the file back; two windows finishing inside the same read-modify-write
  window would both have computed `S-017`, and the second write would have
  erased the first entry entirely — a session's account destroyed by the act
  of recording another one. A minute of margin is not a design.
- **Correction / lesson:** The log now defends itself rather than relying on
  the discipline of a window that may not get a last turn. `append` takes an
  exclusive lock and re-reads inside it, so numbering is allocated against the
  file as it is at the moment of writing, and the write is an atomic rename so
  a crash leaves the previous log rather than half of a new one. A `SessionEnd`
  hook runs `autolog`, which writes a plainly-labelled machine entry *only* if
  the repository moved past what the newest entry accounts for — a window that
  logged properly finds nothing to do. `brief` and the new `sweep` report work
  another window changed minutes ago and has not committed, so a window does
  not start editing files somebody else is holding.
- **Second lesson, found while building it:** the first version of the guard
  compared the working-tree file counts against the counts the newest entry
  recorded. It fired every time, because writing an entry dirties the log
  itself, so the tree never matches what the entry says one second later. A
  detector whose own action changes what it measures will report movement
  forever. It now asks whether anything *other than the records* was touched
  after the newest entry's timestamp, with a minute of grace for the fact that
  an entry heading names the minute and not the second.

## EL-106 — A structured correction was exported through the plain-text guess

- **Date:** 2026-09-02
- **Status:** Resolved
- **Area:** E-book export; cloud page corrections
- **Observation:** `build_book_draft` treated *every* document whose provider
  is `human_review` as a plain-text correction: it discarded the document's
  blocks, fetched `store.corrected_text(page_id)`, and rebuilt the page with
  `_items_from_plain_text`, whose only structure is a guess about whether the
  first line is a heading. But `apply_document_edits` — the function behind
  the Digitization Studio's save and now behind the cloud page editor —
  produces a `human_review` document that still has every block the reader
  found. Routing it through the plain text turned each footnote into a
  closing paragraph and every section heading into a chapter opening.
- **Evidence:** Found while wiring corrections into the cloud export. A
  new test, `CorrectionLayoutTests::test_a_structured_correction_keeps_its_footnote`
  in `tests/test_complete_book.py`, fails on the old condition (`footnotes ==
  []`, the note laid out as body text) and passes on the new one. For the
  cloud adapter the fault would have been total: `CloudBookStore` had no
  `corrected_text` at all, so a corrected page would have exported as an
  *empty* page.
- **Correction / lesson:** The plain-text path is now taken only for the one
  document that really is a plain-text correction — the legacy document
  `effective_layout` builds when a page has a saved `corrected.txt` and no
  structured correction, recognisable by `model == "legacy_plain_text"`
  (`mdcs/complete_book.py::LEGACY_PLAIN_TEXT_MODEL`). Everything else is laid
  out from its blocks. `CloudBookStore` serves the row's `correction` as
  `load_layout_correction` and its `corrected_text` as `corrected_text`, so
  the inherited `effective_layout` and `layout_status` are right without a
  special case. The lesson: a provider name says *who* wrote a document, not
  *what shape* it has, and a branch keyed on the name will be wrong for the
  next writer who uses that name.
- **Prevention / next check:** Both shapes are pinned by
  `CorrectionLayoutTests`, and the cloud side by
  `CorrectionServingTests` in `tests/test_cloud_store_adapter.py`, which
  asserts the corrected wording reaches the Word file and the reader's
  replaced wording does not.

## EL-107 — The PDF folio-note test fails or passes depending on run order

- **Date:** 2026-09-02
- **Status:** Open
- **Area:** PDF export; test determinism
- **Observation:** `BookDraftStructureTests::test_a_continuing_sentence_confirms_an_unclear_folio`
  asserts the footer note "…position confirmed by sequence and a continuing
  sentence" appears in the rendered PDF's text. In one run of six cloud test
  files plus `tests/test_complete_book.py` it failed with the note clipped at
  "…a continuing sente"; run alone it passed; the whole file run twice on the
  unchanged `HEAD` version of `mdcs/complete_book.py` failed both times, and
  run twice on this session's version passed both times; the full suite then
  passed. Nothing in this session touched the PDF footer.
- **Evidence:** The failure text is a *clipped* footer, not a missing one:
  the word file carried the whole note and the PDF's last word was cut at
  the page edge. That is a text-width measurement disagreeing with the font
  that was finally used, which points at font resolution or caching state
  differing between processes, not at the draft.
- **Correction / lesson:** Not corrected here — out of this session's
  scope, and recorded so the next window that sees a red folio test does
  not attribute it to its own change. Reproduce with the two whole-file runs
  above before touching anything.
- **Prevention / next check:** Investigate what `complete_book_pdf_bytes`
  measures the footer with on first use versus later use of the carried
  Unicode font (EL-098), and whether a long folio note should wrap rather
  than be assumed to fit one line.
- **Follow-up (2026-09-02, later the same day):** Status → **Mitigated.**
  The failure did not reproduce under a plugin that saved every PDF the
  file built and logged the registered fonts' widths (all consistent, Times
  New Roman Italic at 254.5 pt for the note), so the earlier "fails on
  `HEAD`, passes on this version" was coincidence, not cause: the test is
  nondeterministic. Two changes make it moot rather than rarer. The note is
  now drawn by `draw_note`, which measures it with the face it is drawn in,
  drops to 6.5 pt then 6 pt if it is wider than the text block, and wraps
  it upward from the baseline if it still is — so no note can reach the
  page edge whatever the metrics say. And each serif candidate is
  registered under its own font name (EL-108), removing the one mechanism
  found by which a note could be measured with one face and drawn with
  another. `ReadableBookTests::test_a_long_folio_note_is_never_cut_by_the_page_edge`
  drives a note twice the width of the page through the PDF and finds it
  whole.


## EL-108 — reportlab keeps the first font registered under a name

- **Date:** 2026-09-02
- **Status:** Mitigated
- **Area:** PDF export; fonts
- **Observation:** `complete_book_pdf_bytes` walked its serif candidates —
  the system Times New Roman, the system DejaVu Serif, the DejaVu Serif MDCS
  carries — registering each in turn as `MDCSBookSerif` and checking its
  character map against the book's text. But `pdfmetrics.registerFont` under
  a name already taken does not replace what text is *measured* with:
  `pdfmetrics.stringWidth` answered with the first candidate's widths after
  the second had been registered under the same name (measured: 254.5 pt
  before and after). So on a machine where the first candidate exists but
  lacks a character the book needs, the coverage check for every later
  candidate was silently made against the first, the loop fell through to
  the single-weight Unicode fallback, and a book that DejaVu Serif could have
  set as a proper bold-and-italic serif was set in the fallback instead.
  Worse, any code path that did reuse a name across files would embed one
  face and justify with another's metrics.
- **Evidence:** A five-line experiment in a fresh interpreter: register
  `Same` from Times New Roman Italic, measure; register `Same` from DejaVu
  Serif Italic, measure again; the width is unchanged. Not observed in a
  live export — on this Mac the first candidate covers every book so far,
  and on the Linux container only the carried candidate exists — which is
  why it had cost nothing yet.
- **Correction / lesson:** Each candidate is registered under a name of its
  own (`MDCSBookSerif0`, `MDCSBookSerif1`, …, with `Bold` and `Italic`
  suffixes), so no registration ever collides with an earlier one and the
  coverage check always examines the font it names. The lesson is the
  general one: a registry keyed by name is a global, and "register" can
  mean "first writer wins" — check what a library does on a second write
  before building a loop on it.
- **Prevention / next check:** The whole book-draft suite passes with the
  renamed fonts (`tests/test_complete_book.py`, 30 tests). A test that
  forces the second candidate — a first candidate that exists but lacks
  `ɛ` — would need a font file with that gap and has not been written.

## EL-112 — The server had no Times, and the substitute was a quarter wider

- **Date:** 2026-09-03
- **Status:** Resolved in code; production deployment pending at the time of
  this entry
- **Area:** E-Book Studio PDF export (`mdcs/complete_book_export.py`,
  `assets/fonts/`)
- **Observation:** The owner opened the finished PDF of a 49-page pilot of
  the constitutional-law sourcebook beside the photograph of page vii and
  found the spread unrecognisable: the one photographed page had become two
  PDF pages, both numbered "v", with a running head across the top of the
  left one that read "GYANDOHvAND GRIFFITHS' SOURCEBOOK …". Every local
  proof of the same book had looked right.
- **Evidence:** The font candidates were Times New Roman by absolute macOS
  path, then DejaVu Serif. The Render image has no Times, so the cloud PDF
  was set in DejaVu Serif, which measures 27.9% wider than Times on the same
  text (1545 pt against 1208 pt for one sentence at 10.5 pt). Page vii's 346
  words take 32 lines in Times — 6.67 in of a 7.35 in block — and 41 lines
  in DejaVu, 8.48 in, so platypus ran the page on. The continuation kept the
  first page's furniture, which is why "v" printed twice; and because a
  recto/verso decision was made from the physical page count, every page
  after the split changed sides. The running head was the book's 66-letter
  title at its natural letter-spaced width, ~422 pt on a 432 pt page, never
  fitted to the measure, with the folio drawn at the left margin on the same
  baseline — the stray "v" inside the title is that folio.
- **Correction / lesson:** MDCS now carries Liberation Serif (OFL 1.1;
  regular, bold, italic, bold italic) under `assets/fonts/` and tries it
  first everywhere. It is metrically identical to Times New Roman — 100.0%
  of Times's width on the measured text — and covers Ɛɛ Ɔɔ Ŋŋ Ɖɖ Ƒƒ Ɣɣ Ɲɲ,
  the IPA block and the combining tone marks (96/96, 112/112 and 208/208 of
  the three Unicode blocks, checked from the files). The four faces are
  registered as one family so `<b>` and `<i>` resolve to real faces. The
  running head composed from the title is gone altogether (EL-114). The
  lesson: a proof made on a machine with a font the server lacks proves
  nothing about the server's output; the face a book is set in must travel
  with the code, and be the same face on every machine.
- **Prevention / next check:** `tests/test_complete_book.py::FacsimilePageTests`
  builds a two-page book and asserts one PDF page per photographed page
  through pymupdf. The first cloud export after deployment should be opened
  at page vii and compared with its photograph; the page count of the PDF
  must equal the render plan's.

## EL-113 — Roman folios were read correctly and then thrown away

- **Date:** 2026-09-03
- **Status:** Resolved in code; production deployment pending
- **Area:** Page numbering (`mdcs/continuity.py`, `mdcs/complete_book.py`)
- **Observation:** The photograph prints "vii" at the foot and the reader
  recorded "vii" in its page-number block; the PDF printed "v", with no
  estimate mark, as though that were the printed number.
- **Evidence:** `printed_page_number` matched `\d+` only, so every roman
  folio in the front matter (44 of the pilot's 49 pages carried a readable
  one) came back as "no printed number", and `_apply_numbering` fell to its
  counting branch: title page i, copyright leaf ii, then iii, iv, v for the
  pages printed v, vi, vii. The count started two pages later than the
  book's own, and the result carried `NUMBER_ROMAN`, which is not marked as
  an estimate — so an invented number looked printed, the thing EL-088
  exists to prevent.
- **Correction / lesson:** `printed_folio` now returns the value, the
  numeral kind and the text as printed, for arabic and roman folios alike;
  `printed_page_number` still returns arabic numbers only, because it orders
  the body (`mdcs.sequencing`) and a front-matter xxiv must never sort after
  page 1. The numbering treats roman and arabic as two sequences — separate
  anchors, separate missing-page and backwards checks — so "vii then 1" is
  the book's own order and not twenty-three missing sheets. A roman folio
  prints as read, in lower case unless every roman folio in the book came
  back capital (a reader that returns "V" for a printed "v" read the letter,
  not its case); an unnumbered sheet among roman ones is estimated in that
  sequence and marked "vi?". The lesson: a parser that accepts only the
  common case discards the evidence it was given, and downstream code then
  invents what it just threw away.
- **Prevention / next check:** `tests/test_continuity.py` covers "vii",
  "XV", "p. xii", "[iv]" and rejects "mix", "did", "civil";
  `tests/test_complete_book.py` builds v · (unnumbered) · vii · 1 and asserts
  "v", "vi?", "vii", "1" with no backwards or missing-page notice.

## EL-114 — A page re-typeset by house convention is not the page that was photographed

- **Date:** 2026-09-03
- **Status:** Resolved in code; production deployment pending. Emphasis on
  pages already read is recovered only by reading them again.
- **Area:** E-Book Studio exports and reading schema
  (`mdcs/page_facsimile.py`, `mdcs/complete_book_export.py`,
  `mdcs/layout.py`, `mdcs/vlm.py`)
- **Observation:** Owner direction, 2026-09-03 05:38 GMT: the output page
  must look the same as the photograph — the same space, the same type
  size, the same emphasis; what is on the page stays as it is. Against that,
  the export was a trade-book re-typesetting: a 6 × 9 in trim with its own
  margins, a running head composed from the book's title on every verso and
  the chapter title on every recto, drop folios on chapter openings, a blank
  verso forced before each chapter, every set-off passage indented and
  italic, first-line indents by convention rather than as printed, and no
  italic or bold anywhere, because the reading prompt said text fields hold
  plain text only. On page vii the centred bold heading NOTE FROM THE
  EDITORS came out as an italic indented line and the right-hand signature
  "K.K. / S.O.G. Jr." lost its alignment — the Gemini fallback had labelled
  both as set-off passages, and the export had nothing but the label to go
  on although the reading's bounding boxes put one centred and the other at
  the right margin.
- **Evidence:** The two screenshots of 05:18–05:19 GMT, the block kinds and
  boxes of page 6 in the pipeline database (read only), and the export
  code's `render_page` and `_furniture_plan` of that date.
- **Correction / lesson:** Three layers. *Schema and prompt:* every block
  now carries `emphasis` (the exact printed fragments set italic, bold or
  bold italic; the text stays plain and a span that no longer matches is
  simply not styled, so an edit can never lose a word to it), every block
  kind carries its `alignment`, and the page records where its printed
  number sits; the prompt asks for them and for boxes tight to the ink
  (`mdcs-layout-v7-emphasis-alignment`). Old readings validate unchanged and
  render plain. *Layout:* `mdcs/page_facsimile.py` derives one body size
  and leading for the book — the word-weighted median of every paragraph's
  fitted size — and a text block from the median box extents, then places
  each block relative to the page's own first block, scaled by the page's
  own text width, never above the block before it; headings are sized from
  their own width when long enough to trust, set-off passages keep the body
  size (a short block's box is drawn a third too wide by every reader);
  alignment comes from the reader or, failing that, from the box; camera
  drift under 5% of the measure snaps flush; a page that would overflow has
  its gaps closed, then its leading and size reduced in small steps, and
  runs on only if even that fails. *Export:* both formats follow the plan
  block for block, print the page's own running header and folio where the
  page prints them and nothing else, and no longer force recto openings.
  The lesson: a finished page can be structurally valid, well set and wrong,
  because "well set" was the house's convention and not the original's; when
  the reader already reports where and how a block is printed, the export's
  job is to follow that evidence, not to improve on it.
- **Prevention / next check:** `FacsimilePageTests` asserts, through
  pymupdf, an italic case name in an italic face, a right-aligned bold
  italic signature, a heading centred on the text block, the folio "vii" at
  the foot and nothing at the head, and a second page's folio at the top
  right; the Word edition is checked for the same alignment and runs. The
  real 49-page pilot was built (0.3 s; 45 planned pages, 48 in the PDF
  because the generated contents runs to four; no photographed page ran
  on; two pages squeezed) and pages v–viii rasterised and compared with their photographs.
  Not yet done: a page read with the new prompt — the pilot's pages carry
  no emphasis, so italics appear only after a re-read; and the reader's
  habit of labelling the first line of a continuation page as a running
  header (page 8 of the pilot) now prints that line at the head of the page
  rather than dropping it, which is better but not right.

## EL-110 — A transfer that stops moving never fails, and an outage spends the retry budget in seconds

- **Date:** 2026-09-03
- **Status:** Resolved in code; production deployment pending at the time of
  this entry
- **Area:** Browser upload panel (`mdcs/cloud/uploader.py`)
- **Observation:** The owner's second attempt at the 731-photograph book
  (2026-09-02, book created 22:43:12 GMT) stopped in its tracks. The panel's
  screenshot at 22:48:59 shows four files "sending" at 100%, 95%, 13% and
  83% and "49 of 731 sent to storage"; nothing moved for twelve minutes.
  Two faults in the panel made that stall total. First, a file's request had
  no stall detection: a PUT on a connection that has died does not fail, it
  waits for as long as the browser cares to wait, which is minutes — and on
  a slow line the panel runs four workers, so four hung requests were the
  whole upload. Second, when a request did fail, the three retries backed
  off for half a second, one second and two seconds and were spent inside
  the outage; the marker the panel last managed to write says `failed: 2`.
  The heartbeat writes had no timeout either, so one fired every ten seconds
  onto a dead connection and queued up behind the last.
- **Evidence:** The `.active` marker for visit 05f02266abcb (expected 731,
  stored 50, failed 2, at 23:01:52 GMT). Source object timestamps: slots
  0000–0049 landed between 22:44:04 and 22:48:10 (0048 never did), then a
  740-second gap, then 0053 at 23:00:31, 0054 at 23:01:02 and 0051 at
  23:02:15 — the in-flight requests completing when the line returned — and
  nothing after. The browser console shows `net::ERR_TIMED_OUT` on the
  `.active` PUT and on Render's health endpoint at the same time, so the
  outage was the owner's link, not either service: Render's logs show the
  same instance (`-4dgkl`) serving since 21:04 with no restart and no 5xx in
  its request log for the evening. Counts and timestamps only; no page
  content was read.
- **Correction / lesson:** Each transfer now carries a watchdog: a request
  that has delivered no progress event for `_STALL_SECONDS` (60) is
  abandoned and sent again, because a live transfer delivers one every few
  hundred milliseconds at any line speed. A failure with no status is now
  asked which kind it is — the panel writes a heartbeat as a probe, the
  smallest request there is to the same host — and if the probe fails too,
  every worker shares one wait for the line to return (polling every 15 s
  for up to 30 minutes) and *no retry is spent*; only a refusal on a live
  line counts against the three attempts. Marker writes have a 20-second
  timeout and never overlap, and the finishing mark is carried across an
  outage the same way, since it is what lets the server start reading. The
  lesson: a retry budget is for requests the service refused; an outage is
  not a series of refusals, and treating it as one turns every minute
  without a connection into files a person has to find and choose again.
- **Prevention / next check:** `tests/test_cloud_uploader.py::PanelRunTests`
  runs the shipped script in node against a request that hangs (every file
  is abandoned once and stored on the second attempt) and against a line
  that is down for the first part of the run (every file stored, none
  reported failed, a heartbeat landing before the first file does). The
  constants are pinned in `PanelConstantTests`. Not yet exercised in a real
  browser against R2 through a real outage — the next upload on a weak line
  is the verification, and the row text "connection lost · waiting for it
  to return" is what to look for.

## EL-111 — A two-minute session lifetime turns a dropped connection into a lost upload

- **Date:** 2026-09-03
- **Status:** Mitigated in code; the reconnect behaviour of the panel is
  not yet observed in a browser
- **Area:** Deployment configuration (`Dockerfile`, `.streamlit/config.toml`)
- **Observation:** When the owner's link returned at about 23:00 GMT, the
  three requests still in flight landed and then the upload stopped for
  good, with 682 files never sent. The tab had lost its websocket for
  twelve minutes. Streamlit keeps a disconnected session for
  `server.disconnectedSessionTTL` seconds — 120 by default — and discards
  it after that, so the browser's reconnect (which presents its previous
  session id) was answered with a fresh session: signed out, on the landing
  page, with the upload panel — an iframe holding the chosen files in
  memory — unmounted and its queue gone. Everything EL-097 did to keep the
  panel mounted across *reruns* was defeated by a *reconnect*.
- **Evidence:** The console: nineteen "Cannot send rerun backMessage when
  disconnected from server", then "Streamlit server is not responding. Are
  you connected to the internet?". Render logs: no restart, no deploy, no
  5xx between 21:04 and 23:30 GMT. Streamlit 1.60's
  `web/server/starlette/starlette_websocket.py` parses
  `existing_session_id` from the websocket subprotocols and passes it to
  `Runtime.connect_session`, which reuses the session only while
  `MemorySessionStorage` still holds it (TTL from
  `server.disconnectedSessionTTL`).
- **Correction / lesson:** `--server.disconnectedSessionTTL=7200` in the
  image's start command and `disconnectedSessionTTL = 7200` in the local
  config, so a session outlives its websocket by two hours — an upload's
  worth of outages. The service runs one instance, so no session stickiness
  is needed for the reconnect to reach the same process. The lesson is that
  "the panel stays mounted" is a promise about the frontend's element tree,
  which only survives if the *session* survives; a deployment setting most
  people never see decided whether an hour of uploading could be lost to a
  two-minute dropout.
- **Prevention / next check:** What has not been observed: whether the
  reconnected session redraws the panel with the same `srcdoc` (the payload
  is held in `st.session_state`, so it should) and whether the browser then
  keeps the iframe's DOM node and its file list. Watch for it on the next
  real upload: pull the network for three minutes, restore it, and the panel
  should carry on from where it was without a sign-in. If the iframe is
  remounted instead, the remaining design is an uploader that opens in its
  own window and has no websocket to lose.

## EL-112 — A fallback that succeeds erases why the first reader failed, and a dead leg in the chain is invisible

- **Date:** 2026-09-03
- **Status:** Open — understood; the recording fix is not yet made
- **Area:** Page reading / provider fallback
  (`mdcs/vlm.py::process_manuscript_vlm`, `mdcs/cloud/tasks.py`)
- **Observation:** In the owner's sourcebook (`c855c530…`, 52 pages) pages 6
  and 48 — files `0005` and `0047` — show "Read by gemini ·
  gemini-3.7-flash" in the viewer, while the other 50, including the three
  read at 05:30 GMT today, show `openai / gpt-5.6-terra`. The owner asked
  why the reader had switched when the OpenAI account is well funded.
- **Evidence:** Postgres: both pages `attempts=1`, `error` null, read
  22:53:28→22:54:42 and 22:53:56→22:54:49 GMT on 2026-09-02, inside the
  49-page fan-out. A one-word, non-manuscript probe of the OpenAI account at
  05:33 GMT answered 200 with 5,000 requests/min and 2,000,000 tokens/min of
  headroom, so neither credit nor a rate limit was the cause — 49 requests in
  thirty seconds is one percent of the request limit, and an empty balance
  would have failed every page, not two. The worker's Modal log holds no line
  about any page read (the worker prints nothing) — only container
  preemptions at 12:04, 16:51, 20:09 and 20:45 GMT, all before this book was
  read. The worker secret carries `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` and
  `GEMINI_API_KEY` and no `MDCS_VLM_FALLBACK_PROVIDERS`, so the chain on the
  worker is openai → claude → gemini. A one-word request to Claude with the
  worker's own key answers 400 "Your credit balance is too low to access the
  Anthropic API"; the same request to Gemini answers 200. (Both probes were
  made from inside Modal with the deployed secret; no value was printed.)
- **Cause:** Two things, one designed and one not. (1)
  `process_manuscript_vlm` catches the primary's `VLMError`, tries each
  fallback in turn and, when one succeeds, returns *its* document; the first
  error is neither logged nor stored, and `tasks.py` writes `error` only when
  every provider fails. So a page that fell back looks exactly like a page
  that did not, except for the provider name. (2) The Claude leg has been
  dead since its balance emptied (2026-07-31, see the provider memory), and
  `_provider_is_configured` only checks that a key exists, so every fallback
  first pays a failed Claude call and then lands on Gemini. This is the
  second live book to show that shape — EL-095's page 12 went to Gemini the
  same way.
- **What is known about OpenAI's failure on those two pages:** only its
  shape. Not a timeout (300 s allowed; each page, Gemini included, finished
  in 74 s and 53 s), not quota, not a rate limit. What remains is a momentary
  server or connection error after the SDK's own two retries, an answer
  OpenAI marked incomplete, a refusal, or a layout that failed validation.
  Which one is unrecoverable now.
- **Lesson:** A fallback that succeeds is still a failure of the primary, and
  the reason is the most useful thing about it — record it. And "configured"
  is not "working": a key with no credit turns a fallback leg into a
  guaranteed extra failure, paid on every page that needs one.
- **Prevention / next check:** Carry the primary's failure reason into the
  page row (a `fallback_reason` column, or the document's metadata) and
  print one line per fallback in the worker so the Modal log shows it; show
  it in the viewer beside "Read by". Either fund the Anthropic account or set
  `MDCS_VLM_FALLBACK_PROVIDERS=gemini` in `mdcs-secrets` so a page that needs
  a fallback does not pay a dead call first. Pages 6 and 48 read correctly on
  Gemini (page 6: 346 words, no gaps); they can be re-read on OpenAI later if
  the owner wants EL-095's structural parity.

- **Update 2026-09-03 06:05 GMT — owner direction: take Anthropic out.**
  Claude is out of the chain everywhere this window could reach:
  `render.yaml` (key commented out, `MDCS_VLM_FALLBACK_PROVIDERS=gemini`),
  `.env` (key commented out, list added — the local chain now resolves to
  openai → gemini, `_provider_is_configured('claude')` False), the README
  example, and the live Render environment (`MDCS_VLM_FALLBACK_PROVIDERS`
  set to `gemini` and `ANTHROPIC_API_KEY` deleted through the API; no deploy
  was triggered, so the running instance carries the old values until the
  next deploy, and only the 'On this server' reading path uses them). The
  Modal worker secret, where cloud pages are actually read, is **unchanged**:
  the sandbox refused both a rewrite from the worker's own values and a
  one-key `Secret.update`. The owner must add
  `MDCS_VLM_FALLBACK_PROVIDERS=gemini` to `mdcs-secrets` in the Modal
  dashboard (and may delete `ANTHROPIC_API_KEY` there). Modal's changelog:
  a secret update reaches containers started after it, so the next book
  read after the change uses the new chain; `modal deploy` is the
  belt-and-braces. Until then every fallback on the worker still pays a
  failed Claude call. The entry stays Open for the recording half.

## EL-113 — A book numbered before its upload finished cannot be finished by appending

- **Date:** 2026-09-03
- **Status:** Resolved in code; production deployment pending (Render *and*
  `modal deploy`, since inspection and page reading run in the worker)
- **Area:** Cloud ingestion / page numbering / finishing an interrupted upload
- **Observation:** The owner's direction after the 731-file upload stopped
  at 49 pages was to continue from there, not start again: choose the whole
  set once more, have the app say which files are already in storage and
  leave those alone, send only what is missing, and end with one full book
  and no duplicated pages. Two things in the pipeline stood in the way.
  Inspection numbered late arrivals *after* the pages a book already had —
  by 05:30 GMT the three strays (slots 51, 53, 54) had been bound as pages
  50–52 behind slot 49, and photograph 48, still on a dead connection when
  the book was planned, would have gone after them; the S-028 window's
  page therefore advised deleting the book, which throws away readings
  already paid for. And the upload panel had no notion of "already there":
  re-choosing the set would have sent all 731 again, the stored ones
  included, and only within one panel lifetime did a failed file remember
  its slot.
- **Evidence:** `inspect_uploads` began numbering at
  `max(planned.values())`; the page's caption read "Starting clean is
  necessary because this partial attempt was already numbered before the
  missing places were known." The owner's book at 05:44 GMT: pages 1–49
  hold slots 0–47 and 49, pages 50–52 hold slots 51, 53 and 54; slots 48,
  50 and 52 never landed.
- **Correction / lesson:** Numbering now walks every stored file in slot
  order, existing pages and new ones alike. An existing page keeps its
  reading, its correction and its picture and simply moves if the walk puts
  it elsewhere (`db.renumber_pages`, two phases in one transaction so no two
  rows ever claim one number; guarded so nothing moves while a worker holds
  a page by number). Because a page's number is no longer for ever, a page
  image's key carries a token of its own, so a later reading under a moved
  page's old number cannot write over its picture. The panel gained a fill
  mode: the payload names the stored places and their sizes and the size of
  the original selection; the panel puts each file at its position in the
  sorted set (the same arithmetic as the first visit), skips the places
  already stored and says so on screen, and refuses a set that does not
  match — by count, so choosing only the remainder cannot land on the
  opening pages, and by size, so a different set cannot be mixed in. A
  partial finished book offers **Finish this upload** instead of deletion.
  The lesson: an interrupted upload is resumed by *identity* — the same
  file goes to the same place — and a page number is a derived position,
  not an identity; anything that treated it as one (a picture keyed by it,
  an append-only plan) had to change once a plan can be completed later.
- **Prevention / next check:** `tests/test_cloud_ingest.py::LateArrivalTests`
  (a lower slot arriving late takes its place and moves the read page after
  it, reading and picture intact; nothing moves from under a worker; the
  fill payload names what is stored), `tests/test_cloud_db.py::RenumberingTests`
  (park-then-place in one committed connection),
  `tests/test_cloud_uploader.py::PanelRunTests` (only the missing places are
  sent; the remainder alone is refused; a size mismatch is refused; a set
  that is all there only tells the server),
  `tests/test_cloud_pipeline_page.py` (a partial finished book offers
  Finish, and the fill payload is minted on the press). First real use is
  the owner's book: after the fill, expect photograph 48 at page 49, the
  old page 49 at 50 with its text unchanged, and the three strays at 52,
  54 and 55.

## EL-115 — A pipeline whose only engine is a spawn it is no longer allowed to make

- **Date:** 2026-09-11
- **Status:** The silent-failure half is **Resolved 2026-09-11** (see the
  update below); the cause — the workspace's Modal spend limit — is Open and
  only the owner can lift it.
- **Area:** Cloud pipeline (`mdcs/cloud/ingest.py`,
  `mdcs/pages/cloud_pipeline.py`, `mdcs/cloud/modal_app.py`)
- **Observation:** Owner, 07:46 GMT: "why is the app taking forever now?"
  Book `21c849d4` (757 photographs, uploaded 07:28:38–07:36:04) had sat at
  `inspecting` since 07:36:09 showing "Counting the pages…" with nothing
  behind it. The site itself was healthy (`/_stcore/health` 200 in 1.5 s).
- **Evidence:** `mdcs_pages` held no stub for the book and its `error`
  column was null; R2 held all 757 source objects plus the browser's
  `.done` marker, so the upload was complete. Modal reported
  `FunctionStats(backlog=0, num_total_runners=0, num_running_inputs=0)` for
  `inspect_book`, `modal container list` was empty, and the `mdcs-secrets`
  secret's *last used* was 2026-09-10 15:50 GMT — sixteen hours earlier,
  meaning the two-minute `sweep` had not run either. Spawning
  `inspect_book` by hand returned the reason:
  `modal.exception.ResourceExhaustedError: Function call failed: workspace
  billing cycle spend limit reached`. The book's `updated_at` then moved to
  08:06:09 — exactly `INSPECTION_TIMEOUT_SECONDS` after 07:36:09 — proving
  the stall retry is alive and is being refused the same way every half
  hour.
- **Learning:** Two failures, and the expensive one is the second. (1) The
  whole pipeline's clock and fan-out are Modal spawns, so a billing ceiling
  stops everything at once, including the `sweep` written to rescue stalled
  books. (2) The refusal is invisible. `advance_book` records a failed spawn
  on the book (`except` → `set_book_status("failed", error=…)`), but the
  two callers in the upload panel do not: `_absorb_late_arrivals` and the
  missing-pages notice set `inspecting` first and turn a raised spawn into a
  transient `st.warning`, leaving a book whose status says "working" and
  whose error column says nothing. `inspecting` is also the one state the
  interface offers no control out of, so a person watching it has no
  evidence at all — which is exactly the state that makes someone re-upload
  a book that is already safely stored.
- **Prevention / next check:** Record the reason on the book whenever a
  spawn is refused, from every caller, and let the dashboard say "the
  reading service refused the work: …" instead of counting for ever. A
  provider ceiling is a first-class pipeline state, not an exception. Worth
  a cheap standing check too: the age of `mdcs-secrets`' *last used* is a
  true liveness signal for the whole worker app, and `modal app logs` is
  not — it prints nothing from this CLI.
- **Update 2026-09-11 (same day, deployed):** the refusal is now recorded.
  `ingest.refusal_sentence` turns a provider's exception into a sentence for
  the person who owns the book — what stopped, that nothing was lost, and
  what happens once it is cleared — and `ingest.start_inspection_or_record`
  writes it to the book's own error before re-raising. All three call sites
  in `advance_book` use it, including the half-hourly stall retry and the
  late-arrival path, which recorded nothing at all before; so do the upload
  panel's two callers, whose `st.warning` lived for one draw of the page.
  A book refused this way reads "This book stopped before it finished" with
  the reason, and recovers by itself: its sources have no pages, so the
  ordinary late-arrival branch inspects it again the moment the service
  answers. Nothing needs re-uploading. Covered by
  `tests/test_cloud_ingest.py::RefusedSpawnTests` (the reason is on the book
  from a fresh advance and from a stalled retry; the spending-limit sentence
  names no provider, no spawn and no traceback; any other refusal still
  quotes what happened; and a refused book advances again once the service
  answers).

## EL-116 — A CSS rule can be valid, specific, !important — and match nothing

- **Date:** 2026-09-11
- **Status:** Resolved
- **Area:** Appearance (`mdcs/styles.py`, `tests/test_styles.py`)
- **Observation:** Owner, 08:0x GMT: a solid dark patch beside the book's
  title on the Cloud reading page, with no readable word in it. It is the
  delete control. `st.popover` renders its trigger as
  `[data-testid="stPopoverButton"]` inside `[data-testid="stPopover"]` — a
  `SECONDARY` button that is *not* inside `[data-testid="stButton"]`, so not
  one of the button rules in `styles.py` reached it and it kept a paint of
  its own with the page's near-black text for a label.
- **Evidence:** Read out of the installed frontend bundle rather than
  guessed: `index.ByR4Z2EF.js` builds the trigger with `kind` `G.SECONDARY`
  and `data-testid` `stPopoverButton`; `ProgressBar.BQyexDVK.js` builds the
  rail as `data-testid="stProgressBarTrack"` (`backgroundColor:
  theme.colors.secondaryBg`, `overflow:hidden`) wrapping a full-width child
  (`backgroundColor: theme.colors.secondary`) that is slid into view with
  `translateX(value-100%)`.
- **Learning:** The first attempt at the rail targeted
  `[data-baseweb="progress-bar"] > div`, which this Streamlit does not
  render at all. It was valid CSS, it was `!important`, it passed review by
  eye, and it painted nothing — a failure mode with no error anywhere. A
  selector is a claim about someone else's DOM, and the installed frontend
  is the only place that claim can be checked. Two consequences also worth
  keeping: the rail's empty state depends on the track's `overflow:hidden`,
  because the fill is always full width; and anything Streamlit renders
  outside `stButton`/`stDownloadButton` — popovers today, whatever tomorrow
  — is unstyled by this file until it is named.
- **Prevention / next check:** `tests/test_styles.py` renders the stylesheet
  in both appearances and asserts the popover trigger sits on the page
  surface with an explicit label colour, that the rail's track is the quiet
  surface and only its fill carries the accent, that the accent is not a
  shade of its own background in either appearance, and that no rule waits
  for a BaseWeb progress bar. Grep the installed bundle
  (`streamlit/static/static/js`) for a `data-testid` before writing a rule
  against it.

## EL-117 — The test suite does not survive the Streamlit the deployment installs

- **Date:** 2026-09-11
- **Status:** Fixed 2026-09-11 — see the update at the end of this entry
- **Area:** Testing (`tests/test_app.py`, `tests/test_landing.py`,
  `tests/test_cloud_pipeline_page.py`, `tests/test_complete_book_page.py`)
- **Observation:** On Streamlit 1.63.0 — what `streamlit>=1.60,<2` resolves
  to today, so what Render builds — 41 tests fail before any MDCS code is
  reached.
- **Evidence:** Same 41 failures on a clean `git archive HEAD` export as on
  the working tree, so they are the environment and not anyone's change. 37
  are `FileNotFoundError: AppTest script not found at …/tests/app.py`:
  `AppTest.from_file("app.py")` now resolves relative to the *calling file*
  rather than the working directory. The other 4 are
  `AppTestError: Cannot update a disabled button widget
  (key='cloud_book_delete_commit_…')`: AppTest now refuses to click a
  disabled widget, and the delete-commit button is disabled until its
  checkbox is ticked.
- **Learning:** "1068 passed" was true of a pinned interpreter that no
  longer exists — `.venv` was empty when this window looked (recreated
  2026-09-11 07:28 with nothing but pip and setuptools). A green suite is
  green against one resolved dependency set, and an unpinned range quietly
  changes that set under you.
- **Prevention / next check:** Pass an absolute path to `AppTest.from_file`
  (the repository root is two parents up from a test file), and drive the
  delete tests through the checkbox that arms the button rather than
  clicking it disabled. Then rebuild `.venv` from `requirements.txt` and
  record which Streamlit the number belongs to.
- **Update, 2026-09-11 (another window, S-043):** done exactly as written,
  and the count is now real. `APP_SCRIPT` — an absolute path built from
  `Path(__file__)` — replaces every `AppTest.from_file("app.py")` in the
  four modules. Where a widget arms a button, the arming `set_value` now
  gets its own `.run()` so the button is enabled in the tree AppTest is
  holding when it is clicked; where the point of the test was to click the
  button *unarmed*, it asserts `.disabled` and proves the Python-side
  re-check separately (the delete guard is driven directly with a pressed
  button and an unticked checkbox, and nothing is deleted). `pymupdf` is a
  test-only import that `requirements.txt` does not carry — 10 more
  failures until it was installed by hand; it belongs in a dev requirements
  file. **`.venv/bin/python -m pytest tests -q -p no:warnings` →
  1,111 passed, 88 subtests, 42.4s, against Streamlit 1.63.0 on Python
  3.11.9.**

## EL-118 — A ceiling lifted mid-flight cancels the fan-out, and the stall clock is thirty times too slow for it

- **Date:** 2026-09-11
- **Status:** Observed; the recovery is correct but slow. No code change yet.
- **Area:** Cloud pipeline (`mdcs/cloud/ingest.py` `READING_STALL_SECONDS`,
  `mdcs/cloud/modal_app.py`)
- **Observation:** The EL-115 spend limit was lifted and the pipeline
  immediately did what it was built to do: book `21c849d4` (757
  photographs) went to `reading` at 09:09:34 GMT and read **738 pages in
  ten minutes** — 254,354 words, zero page errors, 234 unclear words
  flagged. Then at 09:19:49–09:19:53 every input still in flight was
  cancelled at once, and the book stopped four pages short of an edition
  with 19 pages frozen at `running`.
- **Evidence:** `modal app logs mdcs` returned one hundred lines and every
  one of them was `Received a cancellation signal while processing input` /
  `Successfully canceled input`, all inside four seconds — no traceback, no
  timeout, no OOM. `modal container list` was empty afterwards. It was not
  us: `modal app history mdcs` shows the newest deployment is v4 on
  2026-09-03, and nothing in `mdcs/` calls `.cancel()` or `terminate` on a
  Modal call. A cancellation of every in-flight input, from the provider's
  side, with the workspace freshly at a raised ceiling, is the spend limit
  being reached a second time. The 19 pages all have `attempts=1`, an
  unchanged `started_at`, and a null `error`: they were never given back.
- **Learning:** Two things. (1) **A spend ceiling is not a gate you pass
  once.** EL-115 treated it as a door — refused at the spawn, recorded,
  done. Raised, it becomes a wall you hit at speed *mid-run*, and the
  failure looks completely different: not a refused spawn with a reason,
  but a silent mass cancellation that leaves claimed pages claimed. Nothing
  is recorded on the book because nothing raised anywhere the book could
  see it. (2) **`READING_STALL_SECONDS = 1800` is tuned to the wrong
  failure.** Thirty minutes is right for deciding a whole fan-out is lost
  when a book's pages take minutes each. Here a page takes ~15 seconds and
  738 of them took ten minutes, so 19 pages — about twenty seconds of
  actual work — wait half an hour to be noticed. The recovery itself is
  exactly right: `claim_stalled_book` plus `start_reading` resends only the
  outstanding pages, nothing re-reads, nothing duplicates, and the 738 are
  safe. It is only the clock that is wrong.
- **Prevention / next check:** Scale the stall threshold to the book's own
  observed pace rather than a constant — the median completed-page duration
  times a generous factor, floored at a couple of minutes and capped at the
  present 1800s — so a fast book recovers in minutes and a slow one still
  gets its half hour. Consider also treating "no running container and
  pages claimed" as its own signal, which is cheap to ask Modal and does
  not depend on a clock at all.
- **Correction to EL-115:** that entry says `modal app logs` "prints
  nothing from this CLI". It printed here, and it was the only thing that
  explained the stop. Try it before concluding the workers were never
  reached; note it holds only about the last hundred lines, so a cause that
  scrolled past is gone.

## EL-119 — A file the browser cannot read fails exactly like a dropped connection

- **Date:** 2026-09-11
- **Status:** Fixed in code, not deployed
- **Area:** Browser upload panel (`mdcs/cloud/uploader.py`)
- **Observation:** The owner's 1,510-photograph upload of the sourcebook
  filled the Chrome console with `Failed to load resource:
  net::ERR_FILE_NOT_FOUND` against R2's presigned PUT URLs — the same eight
  or so slots over and over, then silence, then the same again further on.
  The panel's own account of it was green: "447 file(s) stored", nothing
  listed as failed, and the server's line agreeing at 1,200 of 1,510 with
  zero failures.
- **Evidence:** `ERR_FILE_NOT_FOUND` on an `https://` URL is not a network
  answer and not an R2 answer — it is Chrome saying it could not read the
  *request body* off the disk. The request never left the machine. The
  slots failing together were a contiguous window the width of the panel's
  concurrency, so the whole in-flight set failed at the same instant and
  recovered together: the folder went away and came back, which is what an
  external volume that sleeps, or an iCloud/Drive folder materialising
  files on demand, looks like from inside a browser. They eventually
  stored, which is why the counts were honest.
- **Learning:** Two faults, and the dangerous one is not the one that shows.
  (1) **The diagnosis was wrong.** `XMLHttpRequest` reports an unreadable
  body as `status 0`, which is byte-for-byte what a dead socket reports, so
  the panel spent the retry budget and then told the person "the connection
  dropped" — sending them to look at a line that was working. (2) **It was
  routed as an outage.** `status === 0` asks `linkIsUp`, and on a line that
  is genuinely flaky *and* a photograph that is genuinely unreadable the
  answer is the shared `waitForLink` — every worker in the panel parked for
  up to thirty minutes over one missing file.
- **Prevention / next check:** `fileIsReadable` reads one byte through
  `file.slice(0, 1).arrayBuffer()` after any status-0 failure. Unreadable
  is never treated as an outage, is still retried (a file coming down from
  iCloud is unreadable now and readable in a moment — this is why the
  owner's upload survived), and when the retries are gone it is named for
  what it is: moved, renamed, or still downloading. A browser too old for
  `Blob.arrayBuffer` is given the benefit of the doubt rather than told its
  files have vanished. Next time this appears in a console, look at the
  *device*, not the connection.

## EL-120 — An iframe asks the operating system what the appearance is; the page asks the reader

- **Date:** 2026-09-11
- **Status:** Fixed in code, not deployed
- **Area:** Browser upload panel (`mdcs/cloud/uploader.py`), theming
  (`mdcs/styles.py`)
- **Observation:** The upload panel drew as a black slab in the middle of a
  cream page. The studio was in its light appearance, the sidebar's Dark
  mode switch was off, and every other element on the page was light.
- **Evidence:** The panel is a sandboxed iframe, so its CSS
  `prefers-color-scheme` is answered by the *operating system* — a Mac set
  to dark — while everything outside the frame is painted by
  `styles.apply_theme(dark_mode)` from the reader's own switch. Worse than
  the tokens: `color-scheme: light dark` on the frame's `:root` had the
  browser paint the frame's own canvas near-black, so even the margin
  outside the panel's card was dark.
- **Learning:** A component that renders in a frame cannot be allowed to
  infer the appearance. There are two authorities and only one of them is
  right, and the application already knows which. This is the same class of
  fault as the low-contrast alerts noted in `styles.py` — Streamlit's theme
  and the MDCS theme disagreeing — but with the frame boundary it is total
  rather than a contrast ratio.
- **Prevention / next check:** `styles.palette(dark_mode)` is lifted out of
  `apply_theme` so non-widget surfaces can be painted from the same values;
  `panel_html(..., dark=...)` writes them into the frame's `:root` and
  states `color-scheme` outright; `render_uploader` reads
  `st.session_state["dark_mode"]`. A test asserts the panel's tokens equal
  the palette's in both appearances and that no `var(--mdcs-…)` is used
  without being defined. Anything else MDCS ever renders in a frame gets
  the appearance handed to it the same way.

- **Update 2026-09-11 09:39 — the book finished, and the inference above was
  wrong.** The 19 pages came back at about 09:34-09:38 and the book reached
  `complete` at 09:38:54: 757/757 pages, 261,773 words, 239 unclear, zero
  errors, `page_number` 1-757 with no gap and no duplicate. That is well
  *before* the 09:51:09 stall deadline, so the recovery that saved it was
  not `_reading_has_stalled` — Modal was accepting work again within
  quarter of an hour of the cancellation, which the "spend ceiling reached
  a second time" reading above does not explain. Treat the cause of the
  09:19:51 mass cancellation as **unknown**: a provider-side preemption or
  scale-down of the whole fan-out fits the evidence better than a billing
  stop, since a billing stop would not have let the pages back in minutes
  later. What the entry gets right is the second lesson, and it is the one
  worth keeping: the stall clock never came into it, so a fan-out can die
  and be rescued by something other than the mechanism written to rescue
  it, and nobody watching the app would have known which. Establish what
  resent those pages before changing `READING_STALL_SECONDS`; the threshold
  is still mis-scaled, but this run is not the evidence for it.

- **Update 2026-09-11 10:20 — the cause is known, and it was a person.** The
  window running as `mdcs-6f` re-sent the 19 outstanding pages by hand at
  about 09:34 rather than wait out the stall window. So the automatic
  recovery never ran, and the two updates above are both wrong where they
  guess at one: `_reading_has_stalled` was not what saved this book, and
  neither a second spend ceiling nor a provider preemption needs to be
  invented to explain the finish. What remains true, and is now the whole
  of this entry's worth: the 09:19:51 mass cancellation left 19 pages
  *claimed by workers that had died without writing*, and nothing in the
  system would have said so for thirty more minutes. The lesson stands and
  sharpens — a page claimed by a dead worker is indistinguishable, to
  every watcher, from a page being read right now, and the only thing that
  told anyone otherwise was a human reading `modal container list`.
  Addressed in part 2026-09-11: `progress_view.stall_notice` now says so on
  the page after four minutes of complete stillness, which is the state a
  person can actually see. The threshold itself is still mis-scaled and
  still worth fixing.

## EL-121 — Streamlit keys a session to a socket, so a refresh is a sign-out

- **Date:** 2026-09-11
- **Status:** Resolved in code; uncommitted at the time of writing.
- **Area:** Sign-in (`mdcs/auth.py`, `mdcs/auth_sessions.py`,
  `mdcs/cloud/db.py`, `mdcs/cloud/schema.sql`)
- **Observation:** Owner, 2026-09-11: "every time there is a hard refresh,
  the app doesn't log the user out". It did. `st.session_state` is keyed to
  the WebSocket connection, so ⇧⌘R opens a new connection, which is a new
  session, which is the sign-in form again with whatever was on screen
  gone. A redeployment does the same thing to everyone at once — which is
  how the owner met it twice in one morning, after each of the two deploys.
- **Evidence:** `mdcs/auth.py` kept the whole Supabase session in
  `st.session_state` and nothing else, by design and with the reason
  written down: "a browser cannot forge it and the access token never
  round-trips through the page." `disconnectedSessionTTL=7200` (EL-111)
  does not help here: it keeps a session alive across a *dropped socket*,
  not across a reload, which asks for a new session id.
- **Learning:** The design note was right about the threat and silent about
  the cost, and the cost was the whole workspace on every refresh. Surviving
  a reload means the browser must hold *something*, so the real question is
  never whether to persist but what to hand over. Three further facts
  decided the shape: `st.context.cookies` can **read** a cookie but
  Streamlit has no API to **write** one, so the write is a script in a
  zero-height iframe reaching `window.parent.document`, the route
  `mdcs.connection_notice` already proves works; signing in ends in
  `st.rerun()`, which throws away the run that would have carried that
  script, so the instruction has to be queued and said on the next run; and
  Supabase mints a new access token every hour, so a naive design would ask
  the browser to swallow a new cookie mid-page every hour.
- **Prevention / next check:** What the browser holds is 32 random bytes
  and nothing else. Its SHA-256 keys `mdcs_sessions`, where the tokens stay
  server-side — so a database backup yields hashes rather than live
  sessions, and a session can be ended by deleting a row rather than by
  waiting out a token. The row's life is slid forward on every visit, which
  makes the thirty days a month of *absence*. The table is revoked from
  `anon` and `authenticated` and has RLS on, like the other two, and is
  deliberately absent from the commented "grant it back" example at the end
  of `schema.sql`: a session row is a credential and no browser has any
  business reading one. `tests/test_auth_sessions.py` asserts the cookie
  contains neither token nor the email, that the database keys on the hash
  and not the cookie, that a reload keeps the visitor signed in, that
  signing out ends the session everywhere, that an hourly token refresh
  does not mint a second cookie, and that a missing or raising database
  means "not remembered" rather than "cannot sign in".

- **Update 2026-09-11 10:35 — the timing, and the actual fix. This
  supersedes the two updates above wherever they disagree.** `mdcs-6f`
  supplied the missing half and it has been checked against the code.

  What happened: the 19 frozen pages were found at 09:33:32 with
  `started_at` between 09:17:12 and 09:19:07, `attempts=1`, null `error`,
  while `process_page` reported `backlog=0, num_total_runners=0` — nothing
  was still reading them, which is what made a resend safe rather than a
  double-read. The jobs were rebuilt by hand from the running rows and
  sent between roughly 09:35 and 09:37; the last page landed 09:38:41 and
  the book flipped to `complete` at 09:38:54.

  Why it had to be done by hand, which is the finding: **recovery needs two
  clocks to expire, in series, and this entry's earlier "recovery due
  09:51:09" was wrong.** `_reading_has_stalled` measures 1800s of page
  silence and would indeed have been true at 09:51 — but it only reaches
  the work through `db.claim_stalled_book` and then `start_reading`, and
  `start_reading` asks `db.pending_page_jobs`, which admits a `running` row
  only once `started_at < now() - STALE_RUNNING_MINUTES` (`db.py:69`, 45
  minutes). At 09:51 those rows were 32-34 minutes old, so the pass would
  have found **nothing eligible** — and worse, `claim_stalled_book` sets
  `updated_at = now()` when it claims (`db.py:623`), which is deliberate
  so two sweepers cannot both restart a book, but it means the failed pass
  locks out the next one for a further 1800 seconds. The real recovery was
  therefore about **10:21**, an hour after the workers died, for 19 pages
  worth twenty seconds of work.

  **So the prevention above is wrong as written: scaling
  `READING_STALL_SECONDS` alone fixes nothing.** Dropping either clock on
  its own leaves the other in the way — a shorter book clock just burns
  more empty passes against a 45-minute row clock, and a shorter row clock
  is never reached while the book clock is stamped by the pass that found
  nothing. Whatever is done has to treat them as one mechanism. The
  cheapest honest version: before stamping, check whether the claim
  actually found work, and do not consume the window when it did not.
  Better still, take the evidence the resend relied on — no runners and no
  backlog against pages marked `running` is proof of death that needs no
  clock at all.

  Shipped meanwhile, and separate from any of that:
  `progress_view.stall_notice` says on the page, after four minutes of
  stillness, that the book has stopped and is not lost — so the hour above
  is at least an hour a person can see.

  **Why review never caught it, and what to do — the closing note.**
  `claim_stalled_book`'s docstring names the stamp as intended: *"the
  update's only other effect, refreshing `updated_at`, is precisely what
  stops the next caller a second later from restarting it again."* That is
  correct for the case it was written for. The defect is narrower than
  "the claim consumes the window": **the claim is taken on the right to
  try, and stamped before anyone knows whether there is anything to try.**
  There are two callers (`ingest.py:1182`, the lost inspection, and
  `ingest.py:1223`, the stalled reading) and only the second can find
  nothing to do, because only it reaches the work through the 45-minute
  row clock. One caller in two behaving correctly is why the line reads as
  right in review.

  Two fixes, and they are not alternatives — the first is partial:

  1. *Ordering, not clockwork.* In `advance_book`'s reading-stall branch,
     call `tasks.page_jobs_for_book(book_id)` first and return `"reading"`
     untouched when it is empty; claim only when there is something to
     send. One extra query on a path that runs at most twice an hour, no
     unclaim, and `claim_stalled_book` stays the atomic gate so two
     pollers still cannot both resend. In the observed case this moves
     real recovery from about 10:21 to about 10:02 — the 45-minute row
     clock still dominates, so it is an improvement and not a cure.
  2. *Proof instead of a clock.* `num_total_runners == 0` and
     `backlog == 0` against rows marked `running` is evidence the workers
     are dead, and needs no elapsed time at all; it is what was actually
     checked before the manual resend. Two cautions for whoever builds it:
     it is Modal-specific, so it belongs behind `ingest.modal_configured()`
     with the clock as the fallback for the local path; and
     `get_current_stats()` is a live read of one *function across the whole
     workspace*, not of one book — with two books reading at once,
     `runners == 0` still soundly proves "these rows are dead", but it
     stops being sound the moment it is used to reason about a particular
     book's inputs.

  Neither is implemented, and neither should be bolted onto an unrelated
  change: this is the pipeline's recovery timing, and it wants its own
  piece of work with its own tests.

## EL-122 — A sign-in that leaves the site comes back as a stranger

- **Date:** 2026-09-30
- **Status:** Resolved in code; unproven live until Google is enabled in
  Supabase and the recovery email template is changed (BUILD_STATUS step 21)
- **Area:** Supabase authentication round trips
- **Observation:** Two flows could not have completed in production. (1)
  Google: the PKCE verifier was kept in `st.session_state`, but going to
  Google and back is a top-level navigation, so the browser returns on a new
  WebSocket connection with an empty session. It only ever appeared to work
  because the process-wide client (EL-067) still held a copy — the same
  shared state that let visitors act on each other's sessions. (2) Password
  reset: supabase-auth 2.31's `reset_password_for_email` sends no
  `code_challenge`, so Supabase answers with the implicit flow and puts the
  session in the URL `#fragment`, which a browser never sends to a server.
  The link arrived at `?mdcs_auth=recovery` with nothing Python could use.
- **Learning:** Any auth flow that leaves the page must carry what it needs
  in something the server receives on return: a query parameter or a
  server-side record keyed by one. Per-connection state and URL fragments
  both look like they survive in a single-process test and do not survive
  the real navigation. Mocked tests passed because they never cleared
  `st.session_state` between the start and the finish.
- **Fix:** Google: the verifier is held in a process-wide, locked, TTL'd,
  size-capped store (`_pending_flows`) under a random `mdcs_flow` id carried
  in `redirect_to`, spent on first use. Reset: `handle_auth_return` accepts
  `?type=recovery&token_hash=…` and calls `verify_otp`; this needs the
  Supabase "Reset Password" email template to link as
  `{{ .SiteURL }}/?mdcs_auth=recovery&type=recovery&token_hash={{ .TokenHash }}`.
- **Prevention / next check:** Every round-trip test clears
  `st.session_state` between start and finish (`ProviderRoundTripTests`).
  The first live Google sign-in and the first live reset are the real proof.

## EL-123 — A status is not a check, and a file name is the only caption that travels with the file

- **Date:** 2026-10-01
- **Status:** Resolved in code (uncommitted, branch `fix/uat-sourcebook-findings`)
- **Area:** E-Book Studio, cloud pipeline page, publication
- **Observation:** The cloud page offered Word and PDF downloads the moment a
  book's status was `complete` — or `failed` with anything read. The assembler
  those files come from already knew far more: on the owner's real 747-sheet
  book, eleven notices (sheets numbered 5 then 122; eight sentence breaks
  across sheets with no readable folio, so a photograph may be missing; four
  photographed contents pages replaced; 21 unreadable places) and a note on
  516 of 747 sheets, all written into `draft.notices` and `entry.warnings`,
  which nothing in `mdcs/cloud` or the page ever read. The only hint on screen
  was an advisory warning counting flagged sections; the file left as
  `<title>.docx`, indistinguishable from a finished book once in a folder.
- **Evidence:** UAT 2026-10-01 (S-055); `cloud_pipeline.py` download gate;
  `store_adapter.review_of`.
- **Learning:** When a pipeline computes evidence of doubt, the screen that
  hands over the result must show that evidence *before* the control that
  hands it over, require an explicit acknowledgement rather than an advisory,
  and encode the unreviewed state in the artefact itself (`-draft` in the
  name), because captions do not travel with downloads.
- **Prevention / next check:** `store_adapter.ReviewSummary` /
  `book_review`; the "Before you download" section and sign-off box; files
  named `-draft` until signed off, and always for a book with unread pages.
  Cache the review per `updated_at`; forget it with the prepared files and
  the tick whenever the book changes. Tests: `tests/test_cloud_publication_gate.py`.

## EL-124 — Sixty-two characters chose the face for a 747-page book, and a font registered by position lied to every later book

- **Date:** 2026-10-01
- **Status:** Resolved in code (uncommitted)
- **Area:** Complete-book export, PDF fonts
- **Observation:** EL-112's fix — Liberation Serif first in the candidate
  list — was defeated on the real book: the picker demands a face covering
  *every* character the book uses, and Liberation Serif has no superscript
  zero (`⁰`, 18 pages) nor the reader's own `⟦ ⟧` markers, so the whole book
  fell to DejaVu Serif, 28% wider; the squeeze shrank the type and the bottom
  sixth of the page went blank. Separately, reportlab keeps the first font
  registered under a name for the life of the process, and the names were
  `MDCSBookSerif{index}`; a test that narrowed the candidates to DejaVu
  registered it as index 0, after which every Liberation book in that process
  was measured and drawn in DejaVu under Liberation's name — five tests failed
  only when run after it.
- **Evidence:** PDF font list of the 2026-10-01 export (DejaVu on all pages);
  `tests/test_cloud_store_adapter.py::WordExportTests::test_raised_characters_do_not_push_the_book_off_its_serif`.
- **Learning:** Characters that are set specially (raised as superscript,
  markers that become `[...]`) are not characters the face must carry; and a
  process-wide registry must be keyed by the file, never by a position in a
  list that tests and configuration can change.
- **Prevention / next check:** `_raised_as_superscript`, `_plain_for_measuring`,
  `_registered_name` in `complete_book_export.py`. The real book now embeds
  Liberation Serif only.

## EL-125 — A heuristic that can delete a photographed page must be biased to keep it; a folio parser cannot judge a folio alone

- **Date:** 2026-10-01
- **Status:** Resolved in code (uncommitted)
- **Area:** Complete-book assembly, integrity
- **Observation:** (1) Four "Alphabetical Index of Cases Reported" leaves
  were classed as contents pages purely because their lines end in page
  numbers, and with "Rebuild the table of contents" on by default they were
  replaced by the generated Contents: their text left the book and the notice
  said only "4 photographed contents page(s) were recognised". (2) On page
  129 the reader filed the "v" of "ALUWAH and Others v BARTLETT" as
  `printed_page_number`; "v" is a faultless roman five, so the finished book
  printed folio "v" between 128 and 130 and the case name lost its "v".
- **Evidence:** UAT 2026-10-01: page 7's text absent from the PDF; page 129
  composite. Fixtures in `ContentsHeuristicTests`, `SourcebookIntegrityTests`,
  `VersusLineTests`, `RomanFolioReviewTests`.
- **Learning:** A classifier whose positive outcome removes a page needs a
  shape test that tells the thing from its look-alikes (a contents list's
  numbers run forward; an index's jump about), explicit negatives (Index,
  Table of Cases, Bibliography, Glossary never qualify), a positional
  constraint (dot leaders alone only before the first body page), and a
  notice that names each affected page. A single-sheet parse cannot tell page
  five from *versus*: the judgement needs the neighbours
  (`_review_roman_folios`) — an unsupported roman folio is put back into the
  heading when it is versus-shaped, dropped with a warning when it sits
  between two arabic folios, and the sheet numbered by estimate. Also:
  `layout.py` appends the page-number block *last* in reading order with no
  box, so no rule may use that block's `order` as its place on the sheet.
- **Prevention / next check:** `_NOT_TOC_HEADING_PATTERN`,
  `_dot_leader_numbers_run_forward`, `continuity.versus_line`. Residual: a
  genuine front-matter page v whose book has no other roman folio would be
  demoted, with a warning naming the two headings.

## EL-126 — The photograph's line endings are evidence of its measure, not of its wording

- **Date:** 2026-10-01
- **Status:** Resolved in code (uncommitted)
- **Area:** Facsimile planner
- **Observation:** The reader transcribes a quotation line by line, so its
  text carries a break wherever the printed line ended; the planner honoured
  each as a hard break in a column of a different width, leaving a two-word
  stub, a full line, another stub ("…were fair / comments on matters…") on
  every quotation. Separately, "Applications refused." — one printed line,
  boxed tight to its own ink — was narrower than the words at the book's size,
  so it wrapped to two lines and justification stretched the first across
  the box.
- **Evidence:** page 400 composites before and after; `tests/test_page_facsimile.py`.
- **Learning:** Prose reflows to the measure; a hard break stays only where
  the author put one (a numbered or lettered item, a line ending in a colon,
  a blank line) and in verse, drum poetry and lists, where the break is the
  text. A break that goes becomes one space, so emphasis offsets still point
  at the same characters. And the box says how many lines the original
  printed: text that needs more lines than that in the box's width gets the
  column, not a wrap.
- **Prevention / next check:** `page_facsimile.flowed_text`, `_printed_lines`.
  The reader has no explicit "keeps line breaks" signal; a `line_breaks`
  field is a prompt-v8 candidate.

## EL-127 — A retry rule that only remembers failures invites the one action the advice forbids; a wait that resets after it expires is a wait per file, not per outage

- **Date:** 2026-10-01
- **Status:** Resolved in code (uncommitted); real-browser behaviour unverified
- **Area:** Cloud upload panel
- **Observation:** The panel remembered its failed files by identity so they
  would return to their own slots, and told the person to re-choose those
  files; people re-choose the folder, and because every *stored* file was
  unknown to the panel it was appended as new — duplicate pages and an
  `expected` the book could never reach. Separately, the 30-minute outage
  wait was shared by the files in flight and cleared in a `finally`, so the
  first queued file to fail after it started its own; a long queue cycled in
  30-minute rounds for hours, past the six-hour life of its presigned URLs,
  after which every failure was a 403-without-CORS that reads as status 0 —
  the shape of the outage it was waiting out.
- **Evidence:** audit 2026-10-01; `PanelRunTests` (re-choosing the folder:
  6 slots, no new slots, 2 PUTs; the give-up end state; the expiry).
- **Learning:** Remember everything the panel has ever placed, not only what
  failed, and hand out a new slot only to an identity never seen. A give-up
  must be a state of the run, not of the wait: once set nothing queued is
  attempted, the finishing marker carries honest counts (which the server
  refuses to bind on), and the screen shows one end state and one way
  forward (reload into fill mode).
- **Prevention / next check:** `knownSlots`, `giveUp()` in `uploader.py`.
  Unverified: `window.top.location.reload()` inside Streamlit's component
  iframe may be blocked by the sandbox; the copy says to use the browser's
  own reload. Node tests drop the line on a request *count*, not a clock.

## EL-128 — Review apparatus leaked into the deliverable, and a cover is a picture

- **Date:** 2026-10-01
- **Status:** Resolved in code (uncommitted)
- **Area:** Complete-book export, folios and covers
- **Observation:** The e-book printed "424?" with a painted "Original page
  number unclear" note on 104 sheets of the a1159938 sourcebook, and typeset
  the cover's words instead of showing the cover. Both came from one label
  (`folio_label`) serving two audiences: the reviewer, who must know which
  numbers were inferred, and the reader of the finished book, who expects
  the hard copy. The back-cover rule demanded zero readable words, so the
  real cover (24 words on artwork) was typeset as a text page with folio
  "739?".
- **Evidence:** UAT 2026-10-01; `tests/test_complete_book.py`
  (`test_an_estimated_folio_prints_plainly_with_no_note`,
  `test_finished_edition_reproduces_the_cover_photograph`,
  `test_the_cover_can_be_reproduced_in_black_and_white`);
  `tests/test_cloud_store_adapter.py::ReviewKeepsTheDoubtTests`,
  `CoverPhotographTests`.
- **Learning:** Separate the two labels — `folio_label`/`warnings` for the
  review, `printed_label` for the exports — so doubt is kept where it is
  acted on and never printed where it cannot be. A cover is artwork: judge
  it by text *area* from the reader's boxes (≤20% of the sheet), and
  reproduce it as the photograph (≤2000 px, JPEG 85; colour or greyscale),
  fetching only the cover images rather than 747 page PNGs.
- **Prevention / next check:** Photograph order decides which sheet is
  "front": on this book the real cover was shot last and the title leaf
  first, so the cover is reproduced at the back. Owner decision pending
  (reorder the photographs, or a cloud control to mark the front cover —
  `KIND_FRONT_COVER` already exists in the studio). The cloud page still
  needs the one-line colour/black-and-white choice.

## EL-129 — A reader's box traces the ink, not the line grid

- **Date:** 2026-10-01
- **Status:** Resolved in code (uncommitted)
- **Area:** Facsimile planner, type size and page fill
- **Observation:** Output pages carried two lines more than their
  photographs yet ended a sixth of the page short. Measured on ten sheets of
  a1159938 (all exactly 3000×4000, so the 4:3 assumption was never the
  cause): n printed lines occupy (n − 0.33) line pitches of box, so fitting
  `lines × ratio × size ≤ box` chose a size one step too large and a leading
  5% too tight, and the two errors compounded. The foot was a fixed 0.6 in
  margin while the fullest photographs run to 639 of 648 pt.
- **Evidence:** `scratchpad/fill_page` measurements; before/after table in
  S-055; `tests/test_page_facsimile.py::DerivedMetricsTests`.
- **Learning:** The size that reproduces a photograph's setting is the one
  at which the whole book's paragraphs *agree* on a single pitch (weighted
  MAD of log pitch across boxes) — independent of the photograph's aspect.
  The pitch, the foot and the lines a page carries belong to the fullest
  pages, not to a fixed margin. Two traps: a verification measurer built
  with raised digits in its character set silently drops reportlab to the
  0.5-em fallback (every width 30% off, no error) — build it exactly as the
  export does; and measure the photograph before trusting a UAT count (page
  150 has 35 body lines, not 44).
- **Prevention / next check:** `derive_metrics` → `_agreed_size`,
  `_fullest_pages`, `BookMetrics.pitch/lines_per_page`; `MIN_BOTTOM` 0.5 in
  is what the Word footer strip needs — once folios go to the head (v7
  `page_number_position`) it can drop to ~0.35 in and the leading reach the
  photo's pitch. Camera framing varies ±10% between sheets and cannot be
  matched per page. Photo width/height should be stored at inspection
  (additive `mdcs_pages` columns) so a book shot at another aspect is
  planned at its own.


## EL-130 — An empty list from a reader that always answers is a statement, not silence

- **Date:** 2026-10-01
- **Status:** Resolved in code
- **Area:** Facsimile planner, footnotes, Word footnotes
- **Observation:** Proving prompt v7 on a synthetic page (one OpenAI call,
  no manuscript material) showed italics and bold reaching the PDF, but two
  leaks. A heading the reader reported plain (`emphasis=[]`) was still set
  bold, because the planner's convention treated an empty list as "the
  reader did not say" — right for v6, wrong for v7, which fills the field on
  every block. And footnotes lost their spans: `continuity.page_flow`
  returns them as `list[str]`, so every consumer downstream printed them
  plain. A `⟦unclear⟧`→`[...]` rewrite also silently dropped any span whose
  fragment held the marker.
- **Evidence:** `scratchpad/emphasis` proof; `HeadingConventionTests`,
  `FootnoteEmphasisTests`, the three end-to-end footnote tests in
  `tests/test_complete_book.py`.
- **Learning:** Infer the reading's version from its shape (`alignment is
  None` means pre-v7) rather than assume it. When adding a per-block
  attribute, find every seam where a block is reduced to its text and carry
  the attribute in parallel (`BookPageEntry.footnote_emphasis`). Apply a text
  rewrite to the span fragments too.
- **Prevention / next check:** a fixture that sets the attribute on every
  block kind, not only body paragraphs.

## EL-131 to EL-138 — The book owner's review of Volume Two, Parts I and II (2026-10-07)

- **Date:** 2026-10-07
- **Status:** Resolved in code (branch `feature/owner-review-fixes`)
- **Area:** Complete-book assembly, typesetting, Word edition
- **Observation:** The owner reviewed the old 1,434-page export and listed
  repeated and missing front matter, missing cases in the contents, a cut-short
  chronological index, 40 of 86 end notes, a garbled subject index, and asked
  for Word. Diagnosed on both real books (a1159938, 2782009f) with today's code.
- **Learning:**
  - **EL-131** A sheet photographed twice is a page printed twice. Part II's
    first 22 sheets were 11 pairs; Part I re-shot printed pages 405–436 later in
    the book (sheets 413–444) and never shot 373–404. Detect repeats by folio
    plus near-identical words, adjacent or not; keep the clearer reading,
    leave the other out reversibly, and say plainly which pages were never
    photographed. Unnumbered sheets that open the body take the arabic count.
  - **EL-132** A capitalised running head on a case's first page is that
    case's title (OSMAN v. TEDAM, DARKWA v. THE REPUBLIC); decided across the
    book, guarded so a novel's recto heads stay heads.
  - **EL-133** An index's unheaded pages look exactly like a contents page;
    index-ness carries from page to page, and only a page headed Contents is
    ever replaced.
  - **EL-134** A contents built from every heading is the reader's notes: a
    case book's contents is its case titles (283 entries became 86).
  - **EL-135** When the chronological index was never photographed and the
    alphabetical one was, the generated case list takes its name and place.
  - **EL-136** A page of nothing but notes cannot be set in a footnote band;
    end-note pages' notes are body text (all 83 the reading holds now print).
  - **EL-137** An index's structure lives in the label, the leading spaces and
    the leader before the numbers; set index lines with levels and a right
    dot-leader (a real tab stop in Word).
  - **EL-138** Metric-twin fonts give the same line breaks, not the same
    pages: Word ran Part I to 845 pages against 767 because it will not let a
    last line past the bottom margin and gives unstyled paragraphs 10pt-after,
    1.15 spacing; a two-digit footnote marker also lost its second digit. Set
    the Word margin to the plan's allowance and every paragraph's spacing
    explicitly; restart footnote numbers on each page.
- **Prevention / next check:** Word's own page count of the rebuilt files has
  not been re-measured after the fixes (automating Word kept stopping on
  dialogs); the XML is pinned by `tests/test_word_page_fidelity.py`. Check one
  volume's page count by opening it in Word before sending it to the owner.

## EL-139 to EL-142 — Leaving less for a person after the reader (2026-10-07)

- **Date:** 2026-10-07
- **Status:** Resolved in code (branch `feature/fewer-human-fixes`); EL-139/140 need a Modal deploy
- **Area:** Cloud reader, complete-book assembly, cloud page
- **Learning:**
  - **EL-139** Check what a second-look function can return before writing a
    "use it if better" rule: `verify_document_crops_vlm` only annotates and
    never rewrites text, so "fewer unreadable markers" can never be true and
    the call is pure spend. Shipped switched off (`SECOND_LOOK_UNCLEAR`); turn
    on only with a second look that may replace a span — a choice about
    writing a model's guess into an author's book.
  - **EL-140** Detect skipped notes from the page's own numbering (a rising
    run with an inner gap of 2+, NFKC labels) and re-read that page once at
    3000 px, keeping the fuller reading only when it has no more unreadable
    places. A second look never fails a page; its usage is in the result.
    Unverified on the real end-notes page (the service may downscale).
  - **EL-141** A folio that breaks the run and is one keystroke from the
    number its agreeing neighbours give is a misreading, not a gap (Part II
    152 → 1152; four in Part I). Correct it before gap judging, only when the
    neighbours agree with each other.
  - **EL-142** Pages added to a finished book arrive last, so the book records
    which files came later (`sources[].added`) and assembly places them by
    printed folio; original sheets never move, and an unnumbered added page
    stays last with a note.

## EL-143 — A typeface was promised to every visitor and delivered only to Macs (2026-10-08)

- **Date:** 2026-10-08
- **Status:** Resolved in code (branch `feature/site-typography`), not deployed
- **Area:** Public site typography
- **Observation:** `site.css` asked for Iowan Old Style, Palatino, Georgia,
  Times in that order and shipped no font. Only macOS owns the first; a
  Windows or Android visitor saw Georgia or Times, and the site's one
  design decision was invisible to them. Worse, the hero promises "Source
  characters preserved" while the letters on its own photograph — Ɛ, Ɔ,
  ŋ — were left to whatever face the visitor's machine substituted.
  Checking twenty open fonts with fontTools: every editorial serif a
  designer reaches for (Source Serif 4, Literata, Fraunces, Newsreader,
  Crimson Pro, Spectral, Lora, Vollkorn, Alegreya, PT Serif) and IBM Plex
  Sans lack Ɛ/Ɔ outright. A first cut of the subsetting script then
  dropped ɛ/ɔ itself: they live in Unicode's IPA Extensions block
  (U+0250–02AF), not Latin Extended, and the range list left it out. The
  script's own coverage check refused to write the file, which is the
  only reason the gap was seen.
- **Learning:** For this product a typeface is a correctness decision, not
  a taste one: it must be chosen by checking the cmap for the exact
  letters the manuscripts use, and the check must run on the file that
  ships (the subset), not on the source font. Headless Chrome will not
  open a window narrower than 500 px, so a 390 px "screenshot" is the
  500 px layout clipped; phone widths must be rendered inside an iframe
  of the true width or the result is an artefact, not a bug.
- **Prevention / next check:** `scripts/make_site_fonts.py` refuses any
  face missing Ɛ ɛ Ɔ ɔ Ŋ ŋ or the combining acute, grave and tilde;
  `tests/test_site.py::TypefaceTests` guards that every declared face is
  published beside its licence and that the body is set in it. The
  Streamlit app's `BRAND_SERIF` (mdcs/styles.py) still has the original
  stack and should follow (TASKS T-021 follow-up).

## EL-144 — A resume that needs the identical set is a restart in disguise

- **Date:** 2026-10-08
- **Status:** Resolved in code (branch `feature/resume-and-title`); real browser and bucket unverified
- **Area:** Cloud upload panel, ingest
- **Observation:** Stored files are named `NNNN-upload`, so the server knew a
  file only by its place and size, never its name. "Finish this upload"
  therefore demanded the exact same set, first to last, and refused anything
  else; a person whose internet cut out had to find every original photo
  again and could not add one they had missed.
- **Learning:** Record what was chosen, not only where it went: the panel
  writes a manifest (name, size, last-modified, slot) beside its markers
  before the first file goes; visits append, never overwrite. "Add missing
  pages" then matches any selection file by file — stored files skipped,
  promised ones back to their own places, unknown ones last and marked added
  so EL-142 places them by printed page number — and reports "X already
  there, Y sent, Z still missing". The rule against binding a short book
  (EL-109, EL-127) stays; "Carry on without the N missing pages" lifts it
  only for the places named at that moment. Books without a manifest keep
  the position-based fill.
- **Prevention / next check:** any identity the browser has and the server
  lacks must reach the bucket before the first byte. Unverified: real
  browsers, a real R2 bucket, a manifest over 1,000 entries; a lost
  manifest write would make that visit's files look new on a later resume.

## EL-145 — Two books under one name, because the title page was read as one heading

- **Date:** 2026-10-08
- **Status:** Resolved in code (branch `feature/resume-and-title`)
- **Area:** Complete-book assembly, downloads, cloud page
- **Observation:** Both parts of one edition assembled under the same title:
  the detector kept only the longest heading on the title page, and the
  download slug lowercased and cut it at 60 characters, so two different
  books gave one indistinguishable file and a person renamed them by hand.
- **Learning:** The title page is a record with fields — title, edition,
  volume, part, editors, imprint, citation — read rule-based from the
  reader's blocks (`mdcs/book_identity.py`), with box height telling the
  title from the edition line. The file name is the book's own full name
  ("… — Second Edition — Volume Two, Part II"), with only the characters
  file systems refuse removed and a 120-character cap at a word. A blank
  typed title is replaced by the detected one; a typed title is kept, with
  the detected name offered on the page. Word and PDF metadata carry the
  identity.
- **Prevention / next check:** an 80-character stored-title cap silently
  truncated the adopted name — lifted; the naming step on completion is
  fenced so it can never fail a finished book. The additive `detected_title`
  column is created on first use (`ensure_title_columns`).

## EL-146 — A value written into render.yaml "for later" went live (2026-10-08)

- **Date:** 2026-10-08
- **Status:** Resolved in `render.yaml`; the live variable still has to be
  deleted in the Render dashboard if the blueprint sync leaves it (the
  assistant's API delete was refused by its permission layer); the Supabase
  step is the owner's
- **Area:** Deployment configuration, sign-in
- **Observation:** On 2026-09-30 `MDCS_OAUTH_PROVIDERS=google` was added to
  `render.yaml` with instructions for the owner to enable Google in
  Supabase afterwards. Render's blueprint sync copies every non-secret
  value in that file to the service, so the setting was live before the
  provider existed. `mdcs/auth.py` builds the Google authorize URL
  client-side, so the sign-in page showed "Continue with Google" and the
  button led to Supabase's "provider is not enabled" page. Found on
  2026-10-08 by reading the service's variables back after an unrelated
  blueprint change; `/auth/v1/settings` still reported `google: false`.
- **Learning:** `render.yaml` is the live configuration of the service, not
  an example file: a value belongs there only once everything it depends on
  exists. The module's own docstring said as much ("a provider named here
  but not enabled in the Supabase dashboard sends people to an error page")
  and was not heeded. After any blueprint change, read the service's
  variables back (`GET /v1/services/{id}/env-vars`) and compare with what
  the running code expects.
- **Prevention / next check:** the line is commented out with the
  condition for restoring it. The gate could also ask Supabase's settings
  endpoint once per process and hide a provider that is not enabled, which
  would make this class of mismatch invisible to visitors; not done here.
  **Done 2026-10-19** (BUILD_STATUS step 53): `auth.offered_providers`
  asks `/auth/v1/settings` every five minutes and draws only providers
  Supabase reports enabled, holding everything back while the project
  cannot be asked; the `render.yaml` line is restored behind it.

## EL-147 — A binary copied from another image carried a capability the runtime refuses (2026-10-08)

- **Date:** 2026-10-08
- **Status:** Resolved in the Dockerfile (this change); the deploy that
  proves it is recorded in BUILD_STATUS step 24
- **Area:** Container image, deployment
- **Observation:** The one-origin image (`fc3dcea`) took Caddy with
  `COPY --from=caddy:2.8.4 /usr/bin/caddy /usr/bin/caddy`. The build
  passed, including `RUN caddy validate`, and the deploy then failed at
  start: `deploy/start.sh: line 28: /usr/bin/caddy: Operation not
  permitted`, exit 126, twice, then Render kept the previous image running
  (`update_failed`, 01:23 GMT). `execve` answers EPERM, not EACCES, for a
  file that is executable but carries a set-uid bit or a file capability
  the runtime cannot honour; the official Caddy image grants its binary
  `cap_net_bind_service`, and `COPY --from` keeps the attribute. BuildKit
  runs `RUN` as root with full capabilities, which is why validation
  worked; Render's runtime does not.
- **Learning:** A build step proving a binary runs is not proof it runs in
  production: the runtime's sandbox is a different executor from the
  builder. Take third-party binaries as the pinned release file with its
  digest checked, never as a file lifted from another image whose recipe
  may have decorated it. When a deploy fails at start with exit 126 and
  "Operation not permitted", look for capabilities or set-uid before
  anything else.
- **Prevention / next check:** the Dockerfile now downloads the release
  tarball, checks its SHA-256 against the published digest, extracts the
  bare file and runs `caddy version`. The failure mode was the one planned
  for — a failed health check leaves the old version live — and that held.

## EL-148 — The image that was to serve the site still excluded the site (2026-10-08)

- **Date:** 2026-10-08
- **Status:** Resolved in `.dockerignore` and the Dockerfile (this change)
- **Area:** Container image, public site
- **Observation:** With the Caddy binary fixed (EL-147), deploy `8ef5e72`
  went live at 01:31 GMT: `/app/` answered, both health paths answered,
  the redirects worked, the WebSocket upgraded — and every public address
  (`/`, `/how-it-works/`, `/assets/site.css`, `/robots.txt`) was a bare
  404. Caddy's own log said it plainly: `fileserver notFound` for `/`.
  `.dockerignore` carried `site/` and `site_src/` with the comment "the
  public site is a separate, static service … no business inside the
  application image", written on 2026-09-02 and true until 2026-10-08.
  The one-origin change edited the Dockerfile, render.yaml, the proxy and
  the docs, and never opened the one file that decides what the build
  context contains. The local end-to-end test could not catch it: it ran
  Caddy against the worktree's `site/` directly, not against an image.
- **Learning:** A decision recorded as a comment in a config file is a
  dependency of every later decision that reverses it; when a design
  changes ("the site is no longer a separate service"), grep the
  repository for the old design's name (`mdcs-site`, "separate") before
  calling the change complete. And a health check that only sees the
  application says nothing about the front door: the deploy was "live"
  with the public site gone.
- **Prevention / next check:** `.dockerignore` keeps only `site_src/`
  out; the Dockerfile fails the build unless `site/index.html`,
  `site/404.html` and `site/assets/` are present; `tests/test_site.py`
  refuses a `.dockerignore` that excludes `site/`. The live check in
  docs/WEBSITE.md starts with `/`, not with the health path.


## EL-149 — The sign-in cookie never reached a browser, and nothing said so (2026-10-08)

- **Date:** 2026-10-08
- **Status:** Resolved in code (`mdcs/browser_script.py`); proof is the next
  sign-in's row gaining a later `last_seen_at`
- **Area:** Sign-in memory, appearance, connection notice; Streamlit API
- **Observation:** The owner signed in, opened a product from the home
  page, and was asked to sign in again — every page load. The design of
  2026-09-11 (EL-121) was sound: a cookie in the browser, the tokens in
  `mdcs_sessions`. Rows were being written (the newest at 14:07 GMT, the
  owner's sign-in), but every row's `last_seen_at` equalled its
  `created_at`, so no page load had ever found a session through the
  cookie; the one row with a later `last_seen_at` was the hourly token
  refresh of the same session. The script that sets the cookie is handed
  to the page by `st.iframe(script, height=0)` when `st.iframe` exists,
  else `components.v1.html(script, height=0)`, inside `except Exception:
  pass`. `st.iframe` exists from Streamlit 1.63 and raises
  `StreamlitInvalidHeightError` for a height of 0. So on every image built
  since the container moved past 1.62 the script raised, the error was
  swallowed, and the cookie was never set. The same three lines, copied
  into `connection_notice` and `appearance`, broke the connection
  rewording and today's appearance cookie the same way. Proved in a real
  browser: a probe page calling the helper left no iframe and no cookie;
  `components.html(script, height=0)` left a zero-height frame and the
  cookie; `st.iframe(script, height=0)` raised.
- **Learning:** A fallback that prefers the newest API is only as good as
  the day it was last run against that API, and `except Exception: pass`
  around the only call that makes a feature work turns every future
  breakage into silence. A feature whose proof is "a real browser keeps the
  cookie" has to be proved in a real browser before it is called done —
  EL-121 said as much and it was never done. Three copies of one trick are
  three places for the same defect.
- **Prevention / next check:** one helper, `mdcs.browser_script.run_in_browser`,
  uses the route proved to work and swallows nothing; the three callers
  use it; `tests/test_browser_script.py` fails if any module reaches for
  `st.iframe` again. The live proof: after the next sign-in, the newest
  `mdcs_sessions` row's `last_seen_at` moves on the next page load.

## EL-150 — A rectangle four hundredths of a page too long threw away the page, and held back the book

- **Date:** 2026-10-08
- **Status:** Fixed in code on `fix/page-box-overflow`; the lost page needs
  re-reading once that is live.
- **Area:** Reading schema (`mdcs/layout.py`), and what it costs the
  finished book (`mdcs/pages/cloud_pipeline.py`,
  `mdcs/cloud/store_adapter.py`)
- **Observation:** Owner, looking at Volume Two (Part II), 1,104 pages:
  "what is wrong here?" The page said one page could not be read. The
  photograph was fine and so was the reading — page 280 (`0279-upload`)
  died in our own validator.
- **Evidence:** The row's error, in full:
  `ValidationError: body_paragraphs.3.bounding_box — A bounding box extends
  beyond the page. input_value={'x': 0.216, 'y': 0.97, 'width': 0.623,
  'height': 0.068}`. 0.97 + 0.068 = 1.038, against a limit of 1.000001 —
  the box ended 3.8% of a page below the bottom edge, which is what a
  footnote on the last line looks like to a reader asked for a rectangle.
  Pydantic failed the *whole* `ManuscriptPageExtraction`, so every
  paragraph of a page that had been read perfectly well was discarded.
  `attempts=1`, and a retry would have been refused the same way, because
  nothing about the answer was going to change. Database counts for the
  book: 1,103 done, 1 failed; 652 pages with no unclear word, 431 with
  exactly one, 18 with two, 2 with three.
- **Learning:** The cost was never one page. A page with no reading makes
  the book a draft — `review.failed_pages` → "Until it is read, the files
  are a draft and are named as one" — so one over-long rectangle held back
  the finished edition of all 1,104. That is a long way from the
  proportionality the rest of the code already shows with these numbers:
  `mdcs.vlm` clamps the same box to the image when it crops, and the
  facsimile planner skips a box with no area and falls back to the book's
  own measurements. The box is a placement hint and the words are
  elsewhere; nothing about it is worth a page. A validator at a boundary
  with a *provider* on the other side is a policy about what to do with an
  imperfect answer, not a statement of fact, and "refuse everything" is
  rarely the right policy when the imperfect part is decorative.
- **Prevention / next check:** `BoundingBox` now trims a side to the page
  edge instead of raising, with `_trimmed` snapping a side trimmed to
  nothing to exactly 0.0 — float subtraction leaves 5.5e-17 where nought
  belongs, and the planner skips a box only on `<= 0`.
  `tests/test_layout.py::BoundingBoxTests` carries page 280's real numbers
  and asserts at the level the failure happened: a whole extraction
  validates and keeps its text. Re-read page 280 of book `2782009f` once
  this is deployed, and the volume stops being a draft.

## EL-151 — Every page this system has ever lost died in the schema, not on the photograph

- **Date:** 2026-10-08
- **Status:** Fixed in code on `fix/reading-order-repair`; the three pages
  need re-reading once it is live.
- **Area:** Reading schema (`mdcs/layout.py`)
- **Observation:** Counted after EL-150, across every book in the pipeline:
  **three** pages have ever failed, and all three were `ValidationError` on
  a reading the model had already produced. None failed because a
  photograph could not be read.
- **Evidence:** One was EL-150's bounding box. The other two — pages 88 and
  108 of the 731-page sourcebook — are `Reading order must include every
  extracted text block exactly once`. The pages were read; the list saying
  what order to set the blocks in was an entry short.
- **Learning:** The reading-order rule was already a contradiction, and the
  proof is twelve lines further down the same file:
  ``extraction_to_document`` appends any block the order forgot, in the
  same canonical order the repair now uses. The pipeline was written to
  tolerate exactly what the schema was throwing pages away for — the
  validator simply ran first. The pattern behind both losses: a field that
  describes *presentation* (where a block sits, what order blocks come in)
  was being validated as if it described *the manuscript*. The words are
  in the blocks. A boundary with a model on the other side needs a policy
  for an imperfect answer, and "refuse the lot" is the wrong policy
  wherever the imperfect part is decorative — the more so when the next
  function along already knows how to cope.
- **Prevention / next check:** The order is now repaired to cover every
  block exactly once: a reference to a block that does not exist is
  dropped (it was an `IndexError` waiting to happen in
  ``extraction_to_document``), a block named twice keeps its first mention
  (it would have been set twice), and a block the order forgot is added at
  the end. The invariant the rest of the code wanted is now guaranteed
  rather than demanded. Every repair appends a line to the page's own
  ``warnings``, because a repair can move a block and a silent one looks
  exactly like a reading that was right first time.
  ``tests/test_layout.py::ReadingOrderTests`` covers all four shapes, that
  a sound order is left untouched and says nothing, and that the assembled
  page keeps every word. What still refuses a page, correctly: an invented
  reconstruction marked as needing no human eye — that is a claim about
  the manuscript, not about the layout.

## EL-152 — A column declared only where the database is altered is a column the guard cannot see

- **Date:** 2026-10-08
- **Status:** Fixed (PR #31)
- **Area:** Cloud schema (`mdcs/cloud/schema.sql`, `tests/test_cloud_db.py`)
- **Observation:** The two fidelity columns were added to `schema.sql` as an
  `alter table … add column if not exists` block, the way the correction
  and title columns are, and the application adds them on first use the
  same way. `SchemaAgreementTests::test_no_query_names_a_column_the_schema_does_not_have`
  failed: `fidelity` and `fidelity_at` were names no table declared.
- **Evidence:** The guard reads column names from lines indented four
  spaces inside `create table` listings (and captures `add` from the alter
  lines). The correction and title columns pass because the file declares
  each of them twice — once in the table listing, once in the alter block
  for databases that already exist.
- **Learning:** `schema.sql` has a rule the file never states: a column
  belongs in the table listing *and* in an alter block. The listing is
  what a fresh database and the guard read; the alter block is for the
  database that is already running. One without the other is either a
  column a new deployment lacks or a column the guard refuses.
- **Prevention / next check:** Both fidelity columns are in the
  `mdcs_pages` listing with a comment saying what they hold, and in the
  alter block. The guard did its job; the lesson is the unstated rule,
  which this entry now states.

## EL-153 — A review that said everything at one weight, twice, and a `str()` that forgot what it was given (2026-10-08)

- **Date:** 2026-10-08
- **Status:** Fixed on `feature/review-triage`, not merged
- **Area:** Cloud page "Before you download" (`mdcs/pages/cloud_pipeline.py`),
  the assembler's notices (`mdcs/complete_book.py`), `store_adapter.review_of`
- **Observation:** On the owner's 1,104-sheet sourcebook the section ran
  to eleven bullets at one size. Two were the same fact twice ("26 places
  could not be read" and "1 page has no reading" each appeared as the
  assembler's sentence *and* as the page's own count beneath it). Six
  described things MDCS had already dealt with — repeats dropped, running
  heads promoted, end notes recognised — worded as if they were the
  person's job. "64 sheets end mid-sentence … nothing is missing" sat at
  the same weight as "5 page breaks … a photograph may be missing", the
  one item that genuinely needed eyes. Eleven repeat pairs and six case
  titles were inlined in sentences as `0001-upload repeats 0000-upload`.
  The owner's words: long and boring.
- **Evidence:** `_render_review` appended `unreadable_places`,
  `failed_pages` and `generated_contents_pages` lines that `draft.notices`
  already carried from `complete_book.py`. `draft.notices` was
  `list[str]` with no weight on any sentence, so the page had nothing to
  group by. Then, on the fix: the first `Notice(str)` passed every test
  that constructed a `ReviewSummary` by hand and would have shown nothing
  live, because `review_of` did `[str(notice) for notice in
  draft.notices]` — and `str()` of a `str` subclass is a plain `str`. The
  tiers were erased on the only path that mattered. Caught by the one unit
  test that went through `review_of` with a `Notice`.
- **Learning:** (1) A list of sentences cannot be weighted by the thing
  that prints it; the weight has to travel with the sentence from where it
  was written. A `str` subclass carrying `tier` and `details` does that
  without touching any of the dozens of places that print or match the
  sentences. (2) **`str(x)` on a `str` subclass is a copy that forgets.**
  Any "normalise to str" pass — `str(...)`, `"".join`, `.strip()` returns,
  JSON round trips — silently drops the subclass. Keep the objects, and
  test the real path, not a hand-built summary. (3) Showing a count twice
  because two layers each thought they were the one that knew it is the
  same fault as EL-123's missing review, inverted: nobody owned the
  sentence. Now the assembler owns every sentence and the page only
  arranges them.
- **Prevention / next check:** `Notice.tier_of` treats a plain string as
  `check`, so an unclassified sentence is shown rather than hidden.
  `review_of` keeps the objects. The gate tests assert each assembler
  sentence appears exactly once. A new notice site in `complete_book.py`
  should say its tier; if it does not, it lands under "Needs your eyes",
  which is the safe side.

## EL-154 — A column the page reads was added to the code and never to the database, and the whole page went with it (2026-10-09)

- **Date:** 2026-10-09
- **Status:** Fixed on `fix/fidelity-columns`, not merged
- **Area:** Cloud page (`mdcs/pages/cloud_pipeline.py`), database guard
  (`mdcs/cloud/db.py`)
- **Observation:** The owner opened the sourcebook after PR #27 went live.
  The review section drew as designed, and beneath it the page died:
  `psycopg.errors.UndefinedColumn` out of `_render_fidelity` →
  `db.page_fidelity`. Every finished book's page, not this one.
- **Evidence:** PR #31 (page fidelity, live 2026-10-08 15:23) added the two
  columns to `schema.sql`, added `db.ensure_fidelity_columns()` — and
  nothing called it. The page's one schema guard,
  `_ensure_correction_columns`, runs the correction and title DDL only.
  EL-152, written for that PR, says "the application adds them on first
  use the same way"; it did not. The live database had never been given
  the columns, and the first `select … fidelity` found them absent.
- **Learning:** Two faults. (1) A guard that has to be *called* is a guard
  only where somebody remembered; the three ensure-functions were three
  separate things to remember, and the third was forgotten the first time
  a fourth person added one. (2) A section that is an *addition* to the
  page — scores beside the photographs — took the whole page down with it,
  including the review and the download the owner had come for. A section
  that reads the database must fail as a section.
- **Prevention / next check:** `_ensure_correction_columns` now calls all
  three (and its warning names all three); `_render_fidelity` catches a
  database that cannot answer and leaves a caption rather than an
  exception. Two tests: the fake database counts `fidelity_checks`, and
  the gate opens a finished book with `page_fidelity` raising
  UndefinedColumn's message and asserts the review, the prepare button and
  the caption are all there. Both fail on the unfixed page. Next time a
  column is added: the DDL, the ensure-function, *and* the call in the
  guard, and the test that counts it.

## EL-155 — The person was shown the framework's error, twice over, when the fault was ours (2026-10-09)

- **Date:** 2026-10-09
- **Status:** Fixed on `fix/calm-errors`, not merged
- **Area:** Entry point (`app.py`, `mdcs/trouble.py`), connection notice
  (`mdcs/connection_notice.py`), production start (`deploy/start.sh`)
- **Observation:** Two screenshots in one morning. First, under the review
  of the sourcebook: a red box headed `psycopg.errors.UndefinedColumn`, a
  Python traceback through six files, and a sentence about "Streamlit
  Cloud" and "Manage app" (EL-154 was the fault behind it). Then, while
  that fix was deploying: a dark dialog, "Connection error — Connection
  failed with status 502, and response """, over the page. The owner:
  users do not need to see any of this.
- **Evidence:** `client.showErrorDetails` was `"stacktrace"` everywhere,
  so any uncaught exception drew type, traceback and Streamlit's own
  hard-coded sentence (its `"none"` level still prints that sentence,
  per streamlit/streamlit#14925). The 502 dialog is Streamlit's client
  retrying across a Render deploy: the old instance is sent SIGTERM sixty
  seconds after the hand-over, every open websocket drops, and one retry
  can land on the proxy's 502 before the new instance answers; Streamlit
  takes the dialog down itself once through. `connection_notice.py`
  rewrote the *outage* dialog (three "Streamlit server is not responding"
  phrasings) and did not know this one.
- **Learning:** What the professionals do, and why. The GOV.UK Design
  System's "there is a problem with the service" pattern (user-tested):
  one calm page for every unexpected problem — sorry, what has happened to
  your work, what to do — and explicitly *no* status codes, no "technical
  difficulties", no red text; log everything. Nielsen Norman: plain
  language, no codes, don't blame, and match the display to the severity —
  a passing problem gets a quiet banner, only a dead end gets a dialog.
  Octopus's content guide: a code only when the person can *use* it, last
  and in brackets. And the thing every well-run product does: the person
  sees a reference, the engineer finds the traceback under it. MDCS had
  been doing the opposite at both ends — the detail on the screen, nothing
  findable in the log.
- **Prevention / next check:** `mdcs/trouble.py`: `draw_or_report` wraps
  both shells' draw in `app.py`; an `Exception` is written to the log with
  its full traceback under a four-character reference (no 0/O/1/I) and the
  person sees "Sorry, MDCS could not show this page. Nothing you uploaded
  or read is lost … quote the reference (K7Q2)" with a Try again button;
  `StopException`/`RerunException` are `BaseException`s and pass through.
  `deploy/start.sh` adds `--client.showErrorDetails=none` as the safety net
  (local runs keep tracebacks). The connection notice now tells the two
  boxes apart: the retry becomes "Reconnecting… MDCS is updating, or your
  connection paused. Nothing is lost. This clears by itself" and offers a
  reload only if still standing after 60 s; the outage keeps its reload at
  once. Tests: `test_trouble.py` (reference, log, pass-through, wording),
  an AppTest with a page that raises (no leak on screen, reference in the
  log, Try again offered), the notice's matcher run under node on both
  Streamlit sentences and a delete dialog. The rule is in
  ENGINEERING_RULES: nobody using MDCS sees a traceback, a type, a status
  code or a framework name.
## EL-156 — The blank dark page after a door was the browser's wait, and a "ready" hook on DOMContentLoaded waited for the whole bundle (2026-10-09)

- **Date:** 2026-10-09
- **Status:** Fixed; live 2026-10-09 07:03 GMT at `eae94d3` (PR #35), proved live 07:40 GMT
- **Area:** The application's shell (`scripts/brand_app_shell.py`,
  `mdcs/splash.py`), the public home page (`scripts/build_site.py`)
- **Observation:** The owner clicked "Preserve a manuscript" and saw, for
  seconds, a near-black page with a few grey bars and nothing that said
  MDCS. On a light machine it was a cream blank instead.
- **Evidence:** The script's first run is 10 ms (AppTest, warm), so the
  server was not the wait. The browser was: Streamlit's shell is 7 KB with
  an empty `<div id="root">`, the bundle it then loads is 2.2 MB in 71
  files, the socket follows, and the framework's own placeholder
  (`stAppSkeleton`) is not drawn until 500 ms have passed and is painted in
  the stock palette because `config.toml`'s colours only arrive in the
  socket's first message. Streamlit serves the bundle uncompressed on
  purpose and expects the proxy to compress; Caddy's `encode` does, so
  670 KB travels. Nothing in the script could shorten what happens before
  the script runs.
  Then, in the first cut of the fix, a throttled load showed "Opening
  MDCS…" instead of "Opening the E-Book Studio…" for the whole load: the
  splash script waited for `DOMContentLoaded` before naming the product,
  and a `<script type="module">` holds that event back until it has
  downloaded and run — so the hook that was to run first ran last.
- **Learning:** (1) When a page is blank, measure where the time goes
  before touching the script; here the only document MDCS controls before
  the bundle is the shell it already rewrites, so that is where the fix
  had to live. (2) `DOMContentLoaded` is not "the HTML has arrived" on a
  page with module scripts; an inline script placed after the element it
  needs can simply run. (3) A branded local shell (the documented way to
  make local match production) versions the favicon's address, and the
  proxy test compared the whole `href`; it had been failing on every
  branded checkout, and the fix is to compare the path.
- **Prevention / next check:** the splash's dismisser runs the moment its
  element exists; `tests/test_site.py` runs the rewrite against the
  installed shell (a moved anchor fails there before the image) and reads
  the favicon's path without its query. The headless-Chrome timeline
  (scratchpad `cdp/timeline.mjs`, documented in the session log) is the
  way to see the first 300 ms of a load; keep it when the shell changes
  again.

## EL-157 — A viewer built for watching a book arrive opened on the newest page when the job had become reading the book (2026-10-09)

- **Date:** 2026-10-09
- **Status:** Resolved in code (branch `feature/book-reader`)
- **Area:** Cloud pipeline page, the page viewer
- **Observation:** The live viewer opened on the newest finished page and
  walked only the last two dozen — right while a book is being read, wrong
  the moment it finished, when the owner's job becomes reading it from the
  cover to find what needs correcting. The owner: "it should first take you
  to page 1, the cover, and let you scroll or skip through page by page".
- **Learning:** A panel that serves two moments must know which one it is
  in: "finished" flips it from a feed to the book. The book's order belongs
  with the expensive artefact already in hand — the cached review, one
  assembly per `updated_at` — carried as a few ints and strings per sheet
  (`PageStop`), so it costs nothing extra and cannot disagree with the
  files. Keep the poll's query untouched; pay for the whole-book walk only
  on page turns, with one light query for the page and its neighbours.
  The schema-agreement test rejects SQL vocabulary it has not seen
  (`any(%s)`), so new queries use the module's existing `in (%s, …)` shape.
- **Prevention / next check:** `store_adapter.reading_order`,
  `progress_view._render_whole_book`; "Go to page", "Next page to check",
  ← → keys. Unverified in a live browser: the arrow-key script (depends on
  button text only; two lines to remove if it misbehaves).

## EL-158 — The book was built again for every visit, in the browser session, while a spinner turned (2026-10-09)

- **Date:** 2026-10-09
- **Status:** Resolved in code (branch `feature/prepared-on-completion`); Modal deploy required
- **Area:** Cloud pipeline, finished files, Modal workers
- **Observation:** The Word and PDF files were built when a person pressed
  "Prepare", once per browser session, in the session: on the 1,104-sheet
  sourcebook two to three minutes to assemble and typeset the same
  unchanged book, again for every visit and every browser. The owner's
  plan: build them when the reading ends and store them beside the
  photographs, so a visit downloads instead of building.
- **Learning:** Three things make that honest. "Is what is stored still
  right?" is answered by a content stamp measured from the pages
  themselves (`db.book_content_stamp`), because a correction does not
  move the book row's clock (EL-123) — and recording what is stored must
  not move it either, or every build would invalidate itself. A build
  nobody watches must not fall back silently: a worker image without the
  carried typeface draws a PDF 28% wider (EL-112, EL-124) and would ship
  it, so the worker checks for the fonts (`exporters.book_fonts_missing`)
  and records a fault instead of keeping the file. The request to build is
  written before the spawn and expires after 30 minutes (EL-101's rule),
  so two visits a moment apart do not both build and a lost container does
  not block the book for ever. The test that found the real gap had two
  sessions: a stored copy held in one was still offered after a correction
  in another, which is what the stamp on the session copy is for.
- **Prevention / next check:** `store_adapter.prepare_and_store`,
  `request_preparation`, Modal `prepare_book`; the image gains reportlab,
  python-docx and `assets/fonts` at `/root/assets/fonts`. Unverified on a
  live worker: that the fonts land there (the guard turns a wrong path into
  a recorded error, not a wrong book) and the 1,800-second budget on the
  largest book.

## EL-159 — The markers' door read the book's files, and every one came back a 64 KiB stump (2026-10-09)

- **Date:** 2026-10-09
- **Status:** Resolved in code (branch `fix/whole-objects`); Modal deploy required for the page scores
- **Area:** Cloud object store, prepared files, page scores, upload manifests
- **Observation:** The first live build after EL-158 stored a 758 KB PDF and
  a 690 KB Word file for an 82-page book, and the page read them back as
  64 KiB stumps; the worker scored none of the 82 pages, recording "image
  file is truncated". `objects.get_bytes` stops at 64 KiB on purpose — it
  is the upload markers' door — and three callers that read large objects
  had been sent through it: the prepared files (EL-158), the photographs the
  scorer measures (since the fidelity check of 2026-10-08, so the live
  "Check every page" had never scored a real photograph), and the upload
  manifests (EL-144: a thousand files is ~100 KB, so a resume would have
  found every file "unknown"). The fake store handed back whole objects,
  which is how every test passed and the fault shipped.
- **Learning:** A deliberate cap needs a second door for the things meant
  to be large, and the fake must enforce the cap or it tests nothing:
  `objects.get_whole` (bounded, errors past the bound rather than
  truncating) for files and manifests; photographs streamed to a file with
  `download_to` and measured from there. The fake's `get_bytes` now
  truncates at 64 KiB like the real one; the three regression tests fail on
  the old code for exactly that reason.
- **Prevention / next check:** after deploy, prepare a book on the worker
  and confirm `fidelity_error` is empty and the stored PDF reads back at
  its listed size. Any new reader of bucket objects: ask which door.

## EL-160 — The reader's plain text was shown where the owner expected the typeset page (2026-10-09)

- **Date:** 2026-10-09
- **Status:** Resolved in code (branch `feature/finished-page-view`)
- **Area:** Cloud pipeline page, the page viewer
- **Observation:** Beside each photograph the viewer showed the reading's
  plain text, so the italics, the (i)–(iv) under their paragraph, the
  folios and the titles — all already typeset in the PDF — were never seen
  on the website, and the finished book looked worse there than it is. The
  owner: "the format should be automatic; we should see on the side how
  the book has been copied, so it looks good even on the website". A
  separate fidelity section had its own page dropdown, a second place that
  "knew" which page was current.
- **Learning:** Not a new renderer but routing: the viewer that already
  walks the book draws the page from the PDF it already has in the session
  (stored by the workers, EL-158, or built in the browser), with the page's
  score beneath and the editor opening below the picture; the fidelity
  dropdown is retired and its flagged pages become jumps into the viewer's
  own choice key. A rendering done on the server during a draw is not a
  preload — pre-rendering neighbours would cost every page turn what it
  tried to save — so only the page on screen is rendered, and cached. When
  a correction makes the prepared files stale, keep the last copy in the
  session and label it, rather than collapsing to bare text; never fetch a
  stale copy from the bucket just to show it.
- **Prevention / next check:** `progress_view.FinishedCopy`,
  `finished_page_png`, `go_to_sheet`. Unmeasured: render time per page and
  the look of real typeset pages in a live browser (fakes only).

## EL-161 — The manuscript product still refused a two-lens phone photograph (2026-10-09)

- **Date:** 2026-10-09
- **Status:** Resolved in code (branch `fix/dual-lens-photo`)
- **Area:** `mdcs/core.py::_validate_image`, the manuscript product's page import
- **Observation:** The owner photographed a paste-up manuscript page with an
  iPhone and the manuscript product answered "IMG_3008.jpeg: Multi-page
  image files are not supported in this MVP." The photograph is an MPO: a
  JPEG whose second frame is the other lens, which is what every recent
  iPhone writes for one shutter press. EL-082 had settled that a frame is a
  page only in a scanner's formats and put the rule in
  `mdcs.intake.page_frames`, and the intake layer did expand the file to one
  page — but the store then handed that page to `_validate_image`, which
  still asked Pillow's `n_frames` and refused anything but 1. The cloud
  reader never passes through this check, so the same photograph read fine
  there and the two products disagreed about what one picture is.
- **Evidence:** The owner's photograph: `Image.open` reports `MPO`, size
  4032×3024, `n_frames == 2`; `page_frames` returns 1; `add_uploads` refused
  it before the change and stores it as an upright 3024×4032 JPEG after.
  `tests/test_core.py::test_dual_lens_phone_photograph_is_one_page_stored_as_jpeg`
  fails on main with the old message and passes with the fix.
- **Learning:** A shared rule is only shared where it is called. EL-082 fixed
  the two readers it named and left a third `n_frames` check that predates
  the intake module. The grep that would have found it is one line:
  `grep -rn n_frames mdcs/`. When a rule is moved into one place, search for
  the old question everywhere, not just where the bug was reported.
- **Prevention / next check:** `_validate_image` now asks `page_frames`,
  opening the image a second time because a verified Pillow image cannot be
  read on. `grep -rn n_frames mdcs/` should return only `mdcs/intake.py`;
  any new hit is the same bug again. The "Multi-page image files" refusal
  stays for a sheet-per-frame format that somehow reaches the validator
  unexpanded, which `expand_upload` makes unreachable in practice.

## EL-162 — A Google key under the OpenAI name was sent to OpenAI (2026-10-09)

- **Date:** 2026-10-09
- **Status:** Resolved in code (branch `fix/key-belongs-to-its-service`)
- **Area:** `mdcs/vlm.py` key and provider resolution; the live Render service's environment
- **Observation:** The first iPhone page imported after EL-161 was not read:
  "The online page reconstruction request failed. (AuthenticationError:
  Error code: 401 — Incorrect API key provided: AIzaSy…)". `AIza` is the
  shape of a Google key. On the live service it is filed under
  `OPENAI_API_KEY`, `MDCS_VLM_PROVIDER` is unset, and `select_vlm_provider`
  chooses OpenAI whenever anything at all is under that name — so the
  Google key went to OpenAI, which refused it. The cloud reader's workers
  carry their own secret and were unaffected.
- **Evidence:** The owner's pasted error (key masked by OpenAI); the
  resolution order in `select_vlm_provider`, "preferring OpenAI when both
  keys are present". BUILD_STATUS had already recorded (EL-059) that the
  Gemini keys in the owner's environment were in doubt.
- **Learning:** The name a key is filed under is a person's guess; the
  key's first characters are the issuer's statement. `sk-ant-` is
  Anthropic, `sk-` is OpenAI, `AIza` is Google. Choosing a service by
  which variable is set treats the guess as the fact. A misfiled key is the
  ordinary case for a person managing three dashboards, and the product
  should read the page rather than fail on a filing error.
- **Prevention / next check:** `key_issuer` judges a key by its shape;
  each resolver ignores a key of another service's shape filed under its
  own name and finds a key of its own shape filed under another's. A key of
  unrecognised shape is believed as named, so test keys and future formats
  still work. When a provider is forced by `MDCS_VLM_PROVIDER` and its
  variable holds another service's key, the refusal now says which
  variable is wrong and where to move it, without printing the key.
  `tests/test_vlm.py::KeyBelongsToItsServiceTests` holds all of it. Still
  the owner's: confirm the Google key is a Gemini API key with the
  Generative Language API enabled; a Maps or Firebase key has the same
  shape and will be refused by Google instead.

## EL-163 — The failover reader had no credit, and the room was told the system runs in-house (2026-10-17)

- **Date:** 2026-10-17
- **Status:** Open — recorded; fixes are owner actions and planned work
  (`docs/PAGE_READING_RESEARCH.md` §7–§8)
- **Area:** Provider selection (`mdcs/vlm.py`), the demo narrative, the
  stored readings in `manuscript_project/`
- **Observation:** Running the same-page probe
  (`scripts/mdcs_reader_probe.py`) on 2026-10-17, every Gemini call answered
  `402 RESOURCE_EXHAUSTED` — the prepaid credit on the Gemini key is gone, so
  the service configured as OpenAI's failover cannot read a page, and nothing
  in the app or the records knew. In the same week the library demo was told
  the system "runs open source and in-house, not relying on Claude, OpenAI or
  Gemini"; the code reads every page through OpenAI with Claude and Gemini as
  failover and has no in-house reader. The demo's own failure was a Google
  key filed under `OPENAI_API_KEY` (EL-162, PR #52, unmerged). Eight pages of
  the local project still carry Tesseract readings from before the AI switch
  (confidence 37–50, text gibberish); one of them, read today by the AI
  readers, came out nearly perfect.
- **Learning:** A failover that is never exercised is a belief, not a
  capability: the probe, not a user, found it dead. What is said about the
  system to a buyer must come from the records, which say "three cloud
  services, none in-house". The probe also measured what the room was
  promised: on a clean page three readers conserve the character count to
  0.1%; on a cropped page the production prompt cuts invented completions
  (0 → 1–30 `⟦unclear⟧` marks) and halves the error against the human
  reading; three models return identical italic fragments. The gaps are a
  dead failover, no acceptance gate, no in-house reader, no newspaper layout
  kinds, and no ground truth.
- **Prevention / next check:** Owner: credit on the Gemini key, merge PR #52,
  add an Anthropic key to the probe environment, rerun the probe. Code: a
  periodic one-token liveness call per configured provider surfaced in the
  doctor check and the deployment notes; re-read the eight Tesseract pages;
  the acceptance gate and second-reader signal in
  `docs/PAGE_READING_RESEARCH.md` §7. Until an in-house provider exists
  (§7 item 12), the sentence is not repeated to the library.

## EL-164 — The finished page re-wrapped every line, and a whole-block projection could not see the lines of a curved page (2026-10-17)

- **Date:** 2026-10-17
- **Status:** Resolved in code (branch `feature/line-for-line`)
- **Area:** Reading schema (`mdcs/layout.py`, `mdcs/vlm.py`), the new
  `mdcs/line_geometry.py`, the planner (`mdcs/page_facsimile.py`), both
  exports, `mdcs/fidelity.py`
- **Observation:** The owner's standard is a page that sits beside the
  original with no difference. Rendering today's facsimile beside its
  photograph (PAGE_READING_RESEARCH §2b) showed the words right and the
  page wrong: every line re-wrapped at the planner's own measure, block
  paragraphs set with indents, the paste-up strips' positions lost. The
  reader was never asked for the printed lines, and nothing measured
  where they sit. The first line detector written for this — one ink
  projection across the whole block — found one line where a paragraph
  had nine, because a photographed page is never flat: the lines slope
  a few pixels across the block and merge in the projection. Chaining
  strips naively then chained every line into one through the strip
  where they had merged.
- **Learning:** Two things the reading must now carry, neither of which
  the reader can be trusted for alone. The *words of each printed line*
  come from the reader (prompt v8: `lines` beside `text`, kept only when
  the lines, with spaces and hyphens ignored, are the text letter for
  letter — `printed_lines_agree`). The *place of each line* comes from
  the photograph, measured in narrow strips: runs of inked rows per
  strip, a run that overlaps two runs of its neighbour set aside as a
  merge, chains of overlapping runs through neighbouring strips joined
  into lines, chains seen in one strip alone dropped, chains that overlap
  joined back, the baseline and x-height taken as medians along the
  chain so a sloping line keeps a middle baseline. On the owner's clean
  page this finds exactly the printed counts (9, 21, 8) with an 18 px
  x-height and a 43 px pitch; on the paste-up page it still under-counts,
  and those blocks fall back to flowing, which is the right failure. The
  book's size then comes from the x-height (Liberation Serif's is 0.459
  em) and its leading from the baseline pitch, not from fitting words
  into boxes; each printed line is set at its photographed baseline,
  spread to its measured width by word spacing, condensed when the face
  runs wider. Word keeps the line endings as line breaks. The fidelity
  score now counts lines per third of the page, so the same number of
  lines in the wrong places is named.
- **Prevention / next check:** `tests/test_line_geometry.py` (real type
  drawn with the vendored face), `PrintedLinesTests`, `LineForLineTests`,
  `BandTests`. The live workers read with the new prompt only after
  `modal deploy`; pages read before it carry no lines or geometry and are
  set as before. Not yet done: dewarping (the top of a curved page still
  drifts), the typeface itself (Liberation Serif's glyphs are not the
  book's), and the paste-up page's skewed strips.

## EL-165 — The manuscript studio never showed the finished page, and its downloads were set by a different flow (2026-10-17)

- **Date:** 2026-10-17
- **Status:** Resolved in code (branch `feature/finished-page-view-manuscript`)
- **Area:** `mdcs/pages/import_review.py`, `mdcs/pages/export_page.py`, the
  new `mdcs/finished_page.py`
- **Observation:** The owner, looking at Import & Review on the live
  manuscript product beside a photographed page: "the manuscript has an
  orderly format to it, whilst the output has somewhat of a displaced
  format". The right-hand pane was the correction editor — large sans
  type, headings as web headings, no italics, no lines — and the other
  view, "Page preview", a flowed HTML rendering. Neither was the page the
  book is set to. That page existed only in Export, and Export's
  "Book-style PDF/Word" were set by `structured_exports` — an A4 flow
  with blank lines between boxes — not by the planner that sets the
  e-book product's pages and, since EL-164, sets them line for line. So
  the person could not see what their photograph had become, could not
  tell whether a re-read would improve it, and what they downloaded was
  not the facsimile either.
- **Learning:** One planner, seen before it is downloaded. The studio
  gains a third view, "Finished page", that sets the active batch with
  the book's planner (`finished_page.build_finished_batch`, cached in the
  session by a stamp of every page's effective reading) and shows this
  page's image beside the photograph, with its fidelity notes, and a
  caption that says whether the reading carries its printed lines or
  needs a re-read to be set line for line. Export gains "Download the
  finished pages" (PDF and Word) built the same way, above the older
  copies. The editor stays what it is — a place to fix words — and is
  no longer mistaken for the result.
- **Prevention / next check:** `tests/test_finished_page.py`. On the live
  service: open a manuscript page, choose Finished page, press Re-read
  with AI, and watch the caption change from "set by the book's
  measurements" to "set line for line". Not yet: the finished page of a
  batch of hundreds of pages takes seconds to set the first time; it is
  cached per change thereafter.

## EL-166 — The words overflowed their lines because the stains defeated the measurement, and the editor did not look like the page (2026-10-17)

- **Date:** 2026-10-17
- **Status:** Resolved in code (branch `feature/lines-everywhere`)
- **Area:** `mdcs/page_facsimile.py`, `mdcs/editor_component.py`,
  `mdcs/complete_book.py`, `mdcs/pages/import_review.py`
- **Observation:** The owner, on the live Finished page of the stained
  paste-up page (IMG_3008): "a few words have overflowed when they were
  supposed to be precisely in the same brackets as the original". The
  same page read locally with prompt v8 returned the printed lines of
  every paragraph exactly (4, 8, 8, 7, 7, 5, 2), but the ink measurement
  on the stains found 3, 4, 2, 4, 3, none, none — so no block was set
  line for line and every one flowed at the planner's measure. Two
  further faults showed once the lines were placed from the boxes: the
  reader drew one five-line paragraph's box as a sliver near the foot, and
  the lines were pinned to the page edge on top of one another; and the
  bold heading wrapped, because it was measured as regular type and
  drawn bold. Separately, the owner asked that Edit text look like the
  finished page, with Page preview gone.
- **Learning:** The line endings are the reader's; the measurement only
  refines where they sit. So a block with printed lines is always set
  line for line — from the measured lines when they agree with the
  reader's count, from its box at the book's pitch otherwise — and a
  measurement is trusted for the book's size only where the reader's
  count confirms it. A box that cannot hold half its lines at the pitch
  is not believed for its top; the block follows the one before. A
  heading the original set on one line stays on one line, measured as
  bold when its emphasis makes it bold. A page of placed lines is never
  run on to a second sheet; it is closed up evenly to fit. And the editor
  is set as the page is: the book's serif, each printed line its own
  editable line, justified to the measure with the last line ragged,
  italics and bold shown, the first-line indent kept; the text saved is
  what the lines make (`join_printed_lines`, the same rule in the browser
  and on the server), so lines and text cannot disagree, and a block
  whose text a correction rewrote whole loses lines that no longer add
  up to it in either product.
- **Prevention / next check:** `LineForLineTests` (box-placed lines, the
  untrusted box), `PrintedLineEditingTests`, the app smoke test on the
  two views. Live: Re-read with AI on the stained page, then Finished
  page. Not yet: measured lines on stained pages (dewarping, a better
  ink mask), the typeface, and the printed-book product's viewer editor,
  which edits blocks whole (its corrections drop lines that no longer
  agree, which is safe but loses the line endings of an edited block).

## EL-167 — On a seven-column newspaper page the reader kept the first column and gave up the rest (2026-10-18)

- **Date:** 2026-10-18
- **Status:** Open — measured; the fix is the next build
- **Area:** Reading (`mdcs/vlm.py`), the film simulation (`scripts/mdcs_film_sim.py`, `mdcs/film_score.py`)
- **Observation:** The microfilm simulation (PR #70) read a clean 1890
  seven-column page (Richmond Planet, 2000 px long edge, gpt-5.6-terra):
  bag-of-words F1 0.48, chunk F1 0.37, coverage 0.29, three fatal column
  merges. The reader returned the first column and the advertisements in
  full, then one ⟦unclear⟧ block half the page wide saying the central
  columns were "not reliably legible at the supplied image resolution". A
  six-column page with a photograph (Washington Bee) scored 0.92 / 0.92.
  Separately: the row-projection skew cue the straightener uses has no
  usable peak on a many-column page (up to 2° out); the column-projection
  cue agrees to 0.2° on real pages.
- **Learning:** At 2000 px a seven-column broadsheet gives each column
  under 300 px; the model's own words name the limit. A newspaper page is
  read column by column at full resolution (tile by the detected columns,
  read each tile, keep the column order), not as one picture. Skew on such
  pages is measured along the columns, not the rows.
- **Prevention / next check:** `scripts/mdcs_film_sim.py read` on pages 1,
  3 and 7 after the column-wise reader exists; target bag-of-words F1 above
  0.85 on the Planet page with zero fatal merges.

## EL-168 — The reader's boxes sat a line or two below the text on the stained page (2026-10-18)

- **Date:** 2026-10-18
- **Status:** Recorded; mitigated by the untrusted-box rule (EL-166) and the measurement (PR #69)
- **Area:** Reading boxes (`mdcs/vlm.py` prompt), `mdcs/line_geometry.py`
- **Observation:** While proving the dewarp, the overlay of the prompt v8
  reading of the stained paste-up showed every paragraph's box drawn one to
  two lines below its text, and the two foot paragraphs' boxes below the
  page's text entirely; the earlier reading's boxes matched the page. With
  the right boxes the new measurement finds every line (4/8/8/7/7/5/2).
- **Learning:** The reader's boxes are hints and drift on a hard page; the
  measurement must not depend on their exact top. The line finder already
  searches a padded box; the planner already distrusts a box that cannot
  hold its lines. What remains is to anchor a block's search region to the
  measured lines nearest its box rather than to the box alone, and to
  compare box drift across readings as a gate signal.
- **Prevention / next check:** `scripts/mdcs_measure_check.py` with
  `--printed-from` on the stained page; a drift test once the column-wise
  reader lands.

## EL-169 — A refused provider sign-in came back as nothing at all (2026-10-19)

- **Date:** 2026-10-19
- **Status:** Resolved in code on `fix/provider-error-notice`
- **Area:** Sign-in gate, provider round trip
- **Observation:** The first live Google sign-in (BUILD_STATUS step 53)
  went to Google, was approved, and came back to
  `/?error=access_denied&error_code=signup_disabled&error_description=…`
  because the chosen Google address had no MDCS account and new sign-ups
  are off in Supabase. `handle_auth_return` saw no `code`, deleted `error`
  and `error_description` from the address bar, left `error_code` there,
  and drew the plain sign-in form. The owner's report: "nothing came".
- **Learning:** A round trip has two endings, a code and an error, and the
  gate only had a path for one. Deleting an error parameter is not handling
  it: the person who clicked the button needs a sentence, or the system
  looks broken when it has just done exactly what it was told. Supabase's
  stable name is `error_code`, not `error`; and `error_description` is
  address-bar text anyone can write, so it is never rendered — the gate
  keeps its own wording per code (`PROVIDER_REFUSALS`).
- **Fix:** `pending_provider_error` reads `error_code` (or `error`);
  `handle_auth_return` turns it into a notice ("That Google account has no
  MDCS account. Sign in with the Google account that has one, or ask the
  owner to add this address…") and clears all three parameters;
  `ProviderRefusalTests` (six) including one that plants a markdown link
  in `error_description` and checks it never reaches the page.
- **Prevention / next check:** Every return-trip test suite names both
  endings. For the owner: the live refusal is itself the proof that Google
  → Supabase → MDCS works; the proof of a completed sign-in needs a Google
  address that exists under Authentication → Users.

## EL-170 — An access boundary could be one seam because every path already flowed from the store (2026-10-09)

- **Date:** 2026-10-09
- **Status:** Lesson recorded 2026-10-09 on `feature/account-workspaces`; carried to main on `feature/account-sign-in` 2026-10-19
- **Area:** Authorization, storage layout, test design
- **Observation:** Separating accounts (EL-066) had been described since
  August as "owner IDs on batches, account-scoped queries, migration rules
  for existing batches". When it was finally done it was one function and
  one changed line: `grep` for `PROJECT_DIR`, `MDCS_PROJECT_DIR` and
  `manuscript_project` across `mdcs/` found nothing — fourteen modules
  touch the filesystem and all of them take `store.root` or a store method.
  So the boundary could be placed where the store is built, and nothing
  downstream had to learn that accounts exist. The existing files were
  given to their owner by a setting rather than moved.
- **Evidence:** `mdcs/workspace.py` is 150 lines, most of them docstring;
  `app.py` changed one expression. The two-user denial test is eleven
  assertions against two `ProjectStore` instances.
  Two things the tests taught in passing: a fresh `ProjectStore` already
  carries one default batch, so "B sees nothing of A's" must be asserted
  by name and by page, not as an empty list; and an owner setting that
  matched an empty string would have matched an account with an empty
  email, so an empty setting has to match nobody before any comparison.
- **Learning:** (1) Keep every path in an application flowing from one
  object that is built in one place; then a boundary — per account, per
  tenant, per product — is a change to how that object is built, not a
  sweep through the code. (2) When existing data must stay with one
  person, prefer "this account keeps the old root" to a migration: nothing
  is copied, nothing can be half-moved, and the rollback is unsetting a
  variable. (3) A fail-closed default for a setting that grants access
  means *unset grants nothing*, even to the owner; the cost is one line of
  documentation and one setting to add, which is cheaper than a stranger
  in the shared folder.
- **Prevention / next check:** New code that needs a path asks the store
  (`store.root`, a store method) and never the environment; a reviewer
  should treat a bare `MDCS_PROJECT_DIR` read in `mdcs/` as a defect.
  `tests/test_workspace.py` is the pattern for the next boundary test.

## EL-171 — The e-book PDF of a 731-page book could not be laid out, and a trimmed draft kept links to pages it no longer had (2026-10-21)

- **Date:** 2026-10-21
- **Status:** Resolved in code (branch `fix/finished-page-furniture`); found by S-127 while making the launch video
- **Area:** `mdcs/complete_book_export.py` (`flowing_page`, now `flowing_gap`), `mdcs/complete_book.py` (`build_book_draft`)
- **Observation:** `complete_book_pdf_bytes(build_book_draft(store, "batch-0017"))` (E-Book 4, 728 included entries) raised reportlab's `LayoutError`: a `Spacer` of 1,083.6 pt "too large on page 121 in frame 'book' (340.2 × 535.5)". A page the planner could not keep to one page is set as a story that runs on, with the plan's gaps as spacers; on such a page a block's planned top can lie beyond the frame, and a spacer taller than the frame is a flowable platypus can never place. Separately, a draft trimmed to its first entries failed with "undefined destination target" because `BookDraft.toc` still linked to pages the trim had dropped.
- **Learning:** a spacer whose height comes from the photograph must be bounded by what the frame can hold together with the block it precedes; and `toc` is not independent of `entries`.
- **Prevention / next check:** `flowing_gap(gap, block_height, frame)` bounds every gap of a running-on page (`FlowingGapTests` in `tests/test_structured_exports.py`); E-Book 4 now exports in 16 s (2.1 MB, 729 pages). The trimmed-draft case is a test-script hazard, not a product path, and is left to the script.

## EL-172 — The finished page printed its number twice, set its headings by convention, wrapped its index lines, and the book had pages the photographs never gave it (2026-10-21)

- **Date:** 2026-10-21
- **Status:** Resolved in code (branch `fix/finished-page-furniture`); the owner must Prepare each cloud book again after the deploy
- **Area:** `mdcs/complete_book.py` (`_page_furniture`, `_running_heads`, `_settle_folio_positions`, `build_render_plan`, `BookDraft` defaults), `mdcs/page_facsimile.py` (`_inferred_alignment`, `index_line_condense`), `mdcs/complete_book_export.py` (`IndexBlock`, `add_index_block`, `FINISHED_BOOK_VERSION`), `mdcs/cloud/db.py` (`content_stamp_from`)
- **Observation:** The owner put the e-book's "Finished page" beside the photograph of the sourcebook's page v (the chronological index of cases) and asked why it did not look like the picture: the folio "v" stood centred at the head *and* at the foot; "Page", the column head set small and flush right in the original, came out as a centred bold heading under the title; "… Ex parte Togbe Adzima IX" wrapped so that "IX" took a line of its own; and the finished book of 1,093 photographs ran to 1,097 pages. A census of every cloud book's readings (`mdcs_pages.document`, 3,421 pages over five books) found the causes. (1) The readers return the printed page number twice on many sheets — in `page_number`, where it belongs, and again as a `running_header` block with its box (489 of this book's 1,103 read sheets): the export printed the head where the box put it and the folio at the default foot, centre, because no reading carries a `position:` on its page_number block (0 of 3,421). On sheets where the number came first among the heads it also displaced the real running head. (2) Every cloud reading was saved by workers running code older than the `alignment`, `emphasis`, `lines` and `geometry` fields: a heading's alignment survives only in `style`, which the planner never read, so every heading fell to the convention (centred, bold). (3) An index entry wider than its column at the book's size was wrapped by the paragraph, though the original printed it on one line. (4) The book had no photographed contents page, so a contents list was generated from the case titles, four pages long.
- **Learning:** a running head that is only a numeral is the folio, and its box is the one witness to where the folio sits; a book prints its numbers in one place, so the sheets that say where settle the ones that do not (odd on the right, even on the left, checked against the known sheets); an older field is still evidence and the planner must read what the reading has; a line the original printed as one line is set as one line, condensed if need be, never wrapped; and the finished book has exactly one page per photograph — nothing generated unless asked for. A stored prepared copy keyed only by the book's content outlives the code that made it, so the exporter's version belongs in the stamp.
- **Prevention / next check:** `FolioPositionTests` and `OnePagePerPhotographTests` (`tests/test_complete_book.py`), `OlderReadingAlignmentTests` and `CondensedIndexLineTests` (`tests/test_page_facsimile.py`), `ExporterVersionStampTests`. Rebuilt offline from the live readings of book `2782009f`: 1,093 pages for 1,093 photographs, in order; pages v, vi, 740 and 869 carry their number once, in the corner the photograph shows, beside their running head; "Page" flush right; "IX" on its line. Not fixed here, because the readings cannot carry it: italics and bold (no `emphasis` anywhere), and line-for-line setting (no `lines`, no `geometry`) — both need the owner to `modal deploy` the current workers and re-read the book. E-Book 4's own saved settings still say `regenerate_toc: True` from the old default; untick "Rebuild the table of contents" in the studio for that batch.

## EL-173 — Two line-for-line blocks met on the same baseline, and a boxless page ran onto a second sheet (2026-10-22)

- **Date:** 2026-10-22
- **Status:** Resolved in code (branch `fix/finished-page-furniture`, second commit)
- **Area:** `mdcs/page_facsimile.py` (block placement under the squeeze), `mdcs/complete_book_export.py` (`_planned_layout`, PDF and Word)
- **Observation:** With 822 pages of the owner's sourcebook read again by the current reader (lines, geometry, emphasis), the finished pages matched their photographs line for line — and showed two faults the old readings could not. On page 743 the first line of "(10) Though the first two accused…" was printed on top of the last line of the paragraph before it: a measured line box ends at its ink, so a line-for-line block's bottom is its last baseline, and the squeeze (closing gaps to 0.25) pulled the next block's top down to that bottom, leaving 9.6 pt between baselines where the leading is 13. And sheet 884 (page 1603), the one page of the book whose reading carries no boxes at all, was set by the conventional renderer, which has no notion of a page's length, and ran onto a second sheet: 1,094 pages for 1,093 photographs. Also seen, not fixed: the fidelity checker scores these faithful pages at 20–40 because its photograph measurement undercounts lines (30 against a printed 37 on page 743; the finished page it counts right at 38), with "image file is truncated" on the worker.
- **Learning:** a gap between two measured blocks is not white space to close; it is the line pitch. The first baseline of a line-for-line block stays a full leading below the last baseline of the block before it, whatever the squeeze. And every page with a reading has a planner layout that is squeezed to one page: a boxless page uses it whenever it fits, and only title pages and covers keep the centred conventional setting.
- **Prevention / next check:** `LineForLineSpacingTests` (`tests/test_page_facsimile.py`), `BoxlessPageTests` (`tests/test_complete_book.py`); the sourcebook rebuilt offline: 1,093 pages for 1,093 photographs, pages 743 and 1603 checked against their photographs. Next: the checker's photograph side (`mdcs/fidelity.py` line counting on curved, shaded phone photographs), so its scores can be trusted on a faithful page.

## EL-174 — The pages were planned in one typeface and drawn in another, because of one raised footnote mark (2026-10-22)

- **Date:** 2026-10-22
- **Status:** Resolved in code (branch `fix/finished-page-furniture`, third commit)
- **Area:** `mdcs/complete_book_export.py` (`_reportlab_measurer`), with the whole planner downstream of it
- **Observation:** Trying to set the sourcebook's 282 old-reading pages line for line from their photographs, every paragraph's words measured 25–30% wider than the lines measured on the page, and every fit was refused — on new-reading pages too. The measurer the planner was handed was `MDCSMeasure-DejaVuSerif`: `_reportlab_measurer` takes the first vendored face that covers every character of the draft, and one character of the 1,104-page book, the superscript zero "⁰" (U+2070) of a footnote mark, is not in Liberation Serif, so the planner measured in DejaVu Serif while the PDF, whose face is chosen with raised marks excluded (EL-124), drew in Liberation Serif, 28% narrower. Every line count was planned too high, every squeeze too hard, every index line condensed against the wrong width, on this Mac and on the worker alike.
- **Learning:** the planner must measure in the face the page is drawn in, by the same rule; a character set by other means (a raised mark) must not decide either. Two choices made from one set of characters by two rules drift apart silently.
- **Prevention / next check:** `_reportlab_measurer` now drops `_RAISED` characters before choosing, as the PDF does (`MeasuringFaceTests`). Also found on the way, to be handled next: (a) some stored page PNGs in the bucket are cut short ("image file is truncated", the checker's long-standing error), so a page's image can fail to open; (b) `mdcs.line_geometry` undercounts lines on curved phone photographs (page 869's seven-line paragraph measured as four locally and five on the worker), which is why fitting an old reading's words onto measured lines (`fit_words_to_lines`, `FIT_OLD_READINGS`) stays off: on a six-page sample it set 29 blocks of 39 and left the rest flowing at full size beside them; (c) `mdcs/cloud/geometry_backfill.py` measures old readings at prepare time, so the data is there once the measurement and the fit are trusted.

## EL-175 — The book was set a sixth too large, the reader's boxes stopped short of their last lines, and a one-word line was a speck (2026-10-22)

- **Date:** 2026-10-22
- **Status:** Resolved in code (branch `fix/finished-page-furniture`, fourth commit)
- **Area:** `mdcs/page_facsimile.py` (`_measured_type`, `fit_words_to_lines`, `_printed_block`), `mdcs/line_geometry.py` (`measure_page`, `page_lines`, `assign_lines`, `text_column`, `_chains`, `_line_box`), `mdcs/layout.py` (`PageGeometry.method`), `mdcs/cloud/geometry_backfill.py`
- **Observation:** With the measuring face right (EL-174), every block of an old reading was still refused for fitting, and every block of a new one set line for line was condensed: the words at the book's size ran 15–25% wider than the measured lines, uniformly. The book is typeset in 10 pt Times; the planner had it at 11.7 pt from the measured x-height (`X_HEIGHT_EM`), so every line was squeezed to fit. Then, with the size calibrated, three faults of the measurement itself: (1) lines were looked for only inside the reader's box, and the box of nearly every paragraph on page 869 stopped above its last line, so the last line was never found (and a new reading's counts disagreed, so the planner fell back to synthetic lines); (2) when the box below was drawn up over the paragraph above, that paragraph's last line went to the lower block and every line of the lower block printed one line out of place (page 743's "(13) The fact…"); (3) a one-word last line ("court.", "action.") filled one strip of the block and was dropped as a speck, because a real line was assumed to reach two strips; and a short line's baseline read a tenth of a line low ("of a second degree felony.").
- **Learning:** the size of a book's type is the size at which the reader's words of a measured line are as wide as the line — not the x-height, which the ink measurement reads tall. The lines of a page are found once, over the whole text column, and dealt to the blocks top to bottom, with the reader's own line counts settling where two boxes overlap and a block short of its count taking the line at its foot. A run seen in one strip alone is a line when it is as tall as one and overlaps no other. A block's measured baselines are held to the nearest rung of its own grid.
- **Prevention / next check:** `ColumnTests`, `ClippedBoxTests`, `OrderedAssignmentTests` (`tests/test_line_geometry.py`); `BaselineGridTests`, the width-sizing tests (`tests/test_page_facsimile.py`). On the owner's sourcebook: body size 10.11 pt (the book says 10/12 Times); pages 743 and 869 measured to their printed counts exactly; of 27 old-reading blocks on six sample pages 24 fit at the book's size with no condensing, so `FIT_OLD_READINGS` is on. `PageGeometry.method` names the measuring; a page measured another way is measured again when its book is prepared, so the 822 pages the workers measured on the reader's 2,000-pixel frame are redone from the stored image at the first Prepare after this deploys.

## EL-176 — Every build of the day ran out of time while scoring, and the record was written last (2026-10-22)

- **Date:** 2026-10-22
- **Status:** Resolved in code (branch `fix/prepare-record-before-scores`); the sourcebook's 18:57 files await a hand-written record
- **Area:** `mdcs/cloud/store_adapter.py` (`prepare_and_store`, `PREPARING_TIMEOUT_MINUTES`, `_scoring_progress`), `mdcs/cloud/modal_app.py` (`prepare_book`)
- **Observation:** The owner pressed Prepare on the sourcebook at 18:38 GMT. The worker measured nothing (the pages were measured by the local pass of 13:12), drew and stored the three files under the current stamp `7fc7621dbcbf1d11` at 18:57, began scoring the 1,093 pages against their photographs at 18 pages a minute, and was cancelled by Modal at 19:08:58 — `hit its timeout of 1800s`. The record is written after the scoring, so the book row still pointed at the 11:52 build and the page said "stale", with the finished files sitting in the bucket. The Modal log shows the same cancellation nine times on 2026-10-22 (00:23, 09:37, 09:40, 10:41, 12:03, 13:16, 13:47, 14:30, 19:08): every Prepare of a large book since the scoring was added had ended this way, and the "published early" records of 11:52 and 13:12 were hand-written by sessions that noticed. The limit's comment said drawing is three minutes and scoring "a few more": on 1,100 pages the drawing is twenty minutes and the scoring an hour, and a first Prepare now measures every page's lines first, close to another hour.
- **Root cause:** A thirty-minute limit sized for the drawing alone, with the only durable write placed after the slowest step. A cancellation ends the process, so nothing after the scoring runs, and the files that already exist are invisible to the page.
- **Fix:** The record is written the moment the files are stored, with `fidelity_error` saying "0 of N pages have been scored"; the old folders are removed then; the scoring follows, noting its progress on the record every 100 pages and clearing the note when it finishes. A scoring cut short now loses only its tail, and the record says how far it got. The worker's limit is two hours and `PREPARING_TIMEOUT_MINUTES` is the same number, so the page does not offer a second build while the first is running.
- **Learning:** write the pointer to a stored result before any step that can be cut off, and size a worker's limit from the largest book it is for, measured, not from the quickest step guessed. The scores are per page and survive the worker; the record was the only thing lost, and it was the only thing the page could not do without.
- **Prevention / next check:** `test_the_record_is_written_before_the_scoring_begins`, `test_the_scoring_notes_its_progress_on_the_record`, `test_the_page_waits_as_long_as_the_worker_may_run` (`tests/test_cloud_prepared_on_completion.py`). After the deploy: Prepare a book and watch `modal app logs mdcs` for a cancellation; none expected under two hours. Still open: the scoring of a 1,100-page book is an hour of worker time for scores nothing yet reads on the finished page; it could run in its own function, or only over the pages whose stamp changed.

## EL-177 — The title page sat twice too low with its short lines spread, and Word wrapped the tail of long printed lines (2026-10-23)

- **Date:** 2026-10-23
- **Status:** Resolved in code (branch `fix/exporter-short-lines`); `FINISHED_BOOK_VERSION` bumped to 2026-10-23 so every stored copy rebuilds
- **Area:** `mdcs/page_facsimile.py` (`_layout_pass`, `_printed_block`), `mdcs/complete_book_export.py` (`LineForLineBlock.draw`, the Word printed-block writer, `styled_run`), `mdcs/docx_apparatus.py` (`set_character_width`)
- **Observation:** The owner showed sheet 1 of the sourcebook beside its photograph: fidelity 19 of 100, the title block starting at 40 % of the page where the photograph has it at 25 %, the blocks jammed together, "This book may be cited as" and "2 G & G 739 (2d)" spread across the measure with word gaps of 21 pt, the title wrapped to four lines. In the Word file: "the", "together", "lows:", "sence", "ie," and "two" alone on lines of their own, and "three … of" stretched across the full width. A local render with the code on main and the book's own metrics reproduced the score payload exactly, so the viewer showed the current code, not an old build. The reading (six centred bold blocks with boxes) and the geometry pass (ten measured lines in the right places) were correct.
- **Root cause:** Five defects in the exporter. (1) `_layout_pass` took the page's horizontal unit from the widest body paragraph on the page; on a title page that is "Edited by" at 0.35 of the page width instead of the book's column at 0.687, so the scale was twice too large, the chapter-opening drop doubled, the imprint fell below the foot and the squeeze closed every gap. (2) `_printed_block` set the justify flag from width share alone, ignoring a centred block's alignment. (3) `LineForLineBlock.draw` set the PDF word space only on spread lines and never reset it; `Tw` is graphics state and persists across text objects until the block's `restoreState`, so the unspread line after a spread one inherited its gaps — the last line of every justified paragraph in the book. (4) The Word writer set each printed line followed by a manual break without checking that the line fits Word's paragraph width; a line Word's Times New Roman sets a hair wider than the measurer wrapped its last word before the break, and (5) Word justifies a line that ends in a manual break, so the orphaned words were spread across the measure.
- **Fix:** A page whose widest paragraph is under `SHORT_PAGE_SHARE` (0.6) of the book's column is scaled to the column (`metrics.body_width_units`, `body_left_units`). A centred or right-set block is never spread. Every PDF line states its own word space and horizontal scale. In Word, each printed line is measured with the PDF's measurer and condensed by character-width scaling (`w:w`, Word's Font › Advanced › Scale) to `WORD_LINE_FIT` (0.98) of the paragraph width when it would not fit, never below 75 %, so no last word wraps and nothing is left for Word to spread.
- **Learning:** a page's scale belongs to the book, not to the page's own widest line; a flag computed from geometry must still defer to what the reader said about alignment; in a PDF, text state set for one line is set for every line after it until it is unset; a Word paragraph set line for line must fit each line itself, because Word cannot squeeze and will both wrap and stretch.
- **Prevention / next check:** `ShortPageScaleTests`, `LineStateTests`, `WordLineFitTests` (`tests/test_page_facsimile.py`), `CharacterWidthTests` (`tests/test_docx_apparatus.py`). The fixture `measured_page(width=0.62)` is used where a page is rendered and measured: at 0.76 the fixture's type is larger than its pitch and the ink measure reads touching lines as one, which the leaked condensing had hidden. Still open: the photograph's line count on sheet 1 reads 12 for 10 printed lines because `fidelity.measure_image` counts the dark page edges as ink rows; headings with measured line boxes are still set by the planner, not line for line; a short unspread line in the middle of a justified Word paragraph is still spread by Word (no printed page shown so far has one).

## EL-178 — A left-set block was spread and a sliver measurement was believed: the copyright page after the line-for-line change (2026-10-23)

- **Date:** 2026-10-23
- **Status:** Resolved in code (branch `fix/left-blocks-follow-photograph`)
- **Area:** `mdcs/page_facsimile.py` (`_printed_block`, `_measurement_is_slivers`, `_lines_reach_both_edges`, `SLIVER_SHARE`, `EDGE_EM`)
- **Observation:** The owner sent six phone screenshots of the finished-page viewer from the build of 2026-10-22 11:52 GMT (main at `adbd091`) — title page, copyright page, Chronological and Alphabetical Index — and said that look is the rule: the finished page exactly as the photograph, left, right or centred as printed. A comparison agent rendered sheets 1, 3, 5 and 11 of the sourcebook with clean exports of `adbd091`, `fcf2ee1` and `d405e2e` beside the photographs and the real 11:52 PDF (side-by-side images in the session scratchpad `compare/`). Result: `d405e2e` (EL-177) matches the photograph on sheet 1 (better than 11:52, whose title block sat at 40 % with "Kofi Kumado…" flush left and the citation spread) and equals 11:52 on sheets 5 and 11; on sheet 3 it was still wrong, differently: "Published by" spread to 2.5× its width, a 2.5-line gap under it, the next four lines condensed to 75 %, and the first two lines of "All rights reserved" condensed while lines 3–4 ran full. The 11:52 build had spread "Published by", "Black Mask Limited", "P. O. Box CT 770," and the e-mail line too; the owner's reference had the defect in a milder form.
- **Root cause:** Two. (1) `_printed_block` spread any line at least 0.9 of the block's widest, exempting only centred and right-set blocks (EL-177); a block the reader set *left* — ragged by nature — was spread like justified type. (2) The geometry backfill measured page 3 through bleed-through from page 1 and the binding shadow: block 2's five lines came back 0.288, **0.0011**, 0.099, 0.162 and 0.161 of the page wide with a two-rung jump in the baselines, and block 3's first two lines a quarter of their true width. `PageItem.line_for_line` trusts a measurement whenever the counts agree, so the planner placed words on top of one another and the exporter condensed the rest to its 75 % floor.
- **Fix:** A block the reader set left is never spread. A measured block is spread only when every line but the last starts at the block's left edge and ends at its right edge within `EDGE_EM` (1 em) — the mark of justified type — so a width heuristic can no longer turn a ragged block into justified type; a one-line block cannot show it and is not spread. A measurement with any line narrower than `SLIVER_SHARE` (0.6) of its own words' natural width is not believed: the block falls back to `_synthetic_line_boxes` at the book's pitch, as before the photograph was measured. Re-rendered: sheet 3 now sets every block flush left and ragged as the photograph does; sheets 1, 5 and 11 unchanged.
- **Learning:** alignment is a fact of the photograph, read from where the lines start and end, and the reader's label is a witness, not a rule to override it; a measurement is evidence only while it is consistent with the words it is supposed to hold; and every exporter change is judged on the owner's four reference sheets beside their photographs, not on a score alone.
- **Prevention / next check:** `PhotographAlignmentTests` (`tests/test_page_facsimile.py`): slivers not believed (five lines, one pitch, widths at least 0.9 of natural, nothing spread); a left-set block never spread; a ragged block with no label not spread; justified lines that reach both edges still spread. Still open, pre-existing on every build including 11:52: the Alphabetical Index's letter heads ("A", "B", …) are centred over the column in the photograph and set flush left with the entries indented under them (`index_lines` offset, `IndexBlock.draw`); and the research agent's fuller rule — alignment decided per block from the measured left and right edges against the column (left / right / centred / justified), the reader's field only as a fallback — is recorded in BUILD_STATUS step 61 for the next pass.

## EL-179 — The whole site drew nothing: a session idle in a transaction held the pages table, and the page's schema statement queued everyone behind it (2026-10-23)

- **Date:** 2026-10-23
- **Status:** Resolved live at 16:27 GMT (stale session terminated; `idle_in_transaction_session_timeout = '10min'` set on the `postgres` role) and in code (branch `fix/schema-ddl-no-wait`)
- **Area:** `mdcs/cloud/db.py` (`_ensure_columns`, `_columns_present`, `DDL_LOCK_TIMEOUT_MS`, the four `ensure_*_columns`), `mdcs/pages/cloud_pipeline.py` (`_ensure_correction_columns`, unchanged), the Supabase database
- **Observation:** Right after the 16:04 Render deploy the owner's screenshot of `/?app=ebook` showed the "Cloud reading" heading and intro and nothing else — no book list, no error. Render's logs held no exception. Run locally with the production environment, the page's start-up calls were timed: `cloud_pipeline_status` 0.0 s, `_ensure_correction_columns` hung past 45 s. `pg_stat_activity` showed why: pid 1447363, through Supavisor, `idle in transaction` for 41 minutes on `select … from mdcs_pages` (the `pages_in_order` statement; backend started 15:44:30), and two `alter table mdcs_pages add column if not exists …` statements from the web app waiting on a relation lock behind it. An `add column if not exists` is a no-op on this database, but it still asks for an ACCESS EXCLUSIVE lock, and a queued exclusive lock blocks every later reader of the table, so each new browser session joined the queue and drew nothing.
- **Root cause:** Two faults compounding. (1) The page ran a DDL statement on every process start with no lock timeout, so one busy or stuck session on `mdcs_pages` could hold every page load indefinitely. (2) A client left a transaction open after reading the pages and never committed, closed, or died cleanly; the pooler kept its backend in the transaction. Which client is not proven: the statement is the one `load_cloud_book`, the page viewer and the local render harness all run, and the backend started at 15:44, during the local comparison renders and after the owner's 15:00 Prepare on the old worker was cut off. The role had `idle_in_transaction_session_timeout = 0`, so nothing ever reclaimed it.
- **Fix:** Live: `pg_terminate_backend` on the stale session (the two waiting ALTERs completed at once; `_ensure_correction_columns` then ran in 8.6 s; no session waiting on locks; Render health 200); `alter role postgres set idle_in_transaction_session_timeout = '10min'` so a transaction left idle is ended by the server. Code: the four `ensure_*_columns` first read `information_schema.columns` — a plain read that waits on nobody — and return when the columns are there, which is every start on an up-to-date database; only a database that lacks them gets the `alter table`, inside `set local lock_timeout = '3000ms'`, and a lock timeout (SQLSTATE 55P03) becomes a `DatabaseError` that names the table and the columns, which the page already shows as a warning and draws on.
- **Learning:** never run DDL on a request path without a lock timeout, and prefer not to run it at all when a read can show it is unnecessary; a queued exclusive lock is a site outage, not a slow statement; and a database role must not allow a transaction to idle forever — the pooler will keep its backend for as long as the server lets it.
- **Prevention / next check:** `SchemaColumnsTests` (`tests/test_cloud_db.py`): a database with the columns gets no `alter table`; missing columns are added after `set local lock_timeout`; a busy table raises `DatabaseError` naming it, with the connection rolled back and closed. The schema-vocabulary guard knows the catalog names. Still open: find which client leaves the `pages_in_order` transaction open — audit `load_cloud_book` callers and the local render harness for a connection used outside `db.connection()`.

## EL-180 — Another host speaking OpenAI's API refused OpenAI-only fields, then enforced no schema (2026-10-23/24)

- **Date:** 2026-10-23, 2026-10-24
- **Status:** Resolved in code (branch `fix/openai-compatible-hosts`); verified on one page through OpenRouter
- **Area:** `mdcs/vlm.py` (`_is_openai_host`, `_openai_only_request_fields`, `_json_schema_format`, `_lenient_extraction`, `_process_manuscript_openai`)
- **Observation:** The owner chose Gemini, funded OpenRouter, and added a Groq key. The reader's OpenAI path, pointed at either host by `OPENAI_BASE_URL`, failed in turn: Groq with `400 unknown field 'verbosity'` (the Responses `text.verbosity` field only OpenAI knows); then OpenRouter's Gemini 3.8 Flash answered the page but the SDK's strict parse refused it — `schema_version: Input should be '1', input_value='1.0.0'` — because OpenRouter forwards the JSON schema as a hint, not a contract; after a first lenient parse that forgave "1.x", a pilot of five unread pages lost three to the same error with "2.0.0", at three attempts each, $0.60 for five pages.
- **Root cause:** The OpenAI path assumed OpenAI's endpoint: `responses.parse` with a Pydantic `text_format` (strict structured output enforced server-side) and OpenAI-only request fields. Other hosts accept the API's shape but neither enforce the schema nor know every field, and the model treats `schema_version` as its own to invent.
- **Fix:** `_is_openai_host` reads the client's base URL. On OpenAI's host nothing changes. On any other host the OpenAI-only fields are left out, the request goes through `responses.create` with the schema as an unstrict `json_schema` text format, and the reply's `output_text` is parsed by `_lenient_extraction`: code fences stripped, `schema_version` set to the schema's own value whatever the model wrote, then the ordinary validation. Page 50 of the sourcebook through OpenRouter's `google/gemini-3.8-flash` then read identically to terra's reading (CER 0, emphasis agreement 1, 38 lines), $0.016 at full image size, 127 s.
- **Learning:** a compatible API is compatible in shape only; the guarantees (strict output, accepted fields) belong to the host, so the client must decide per host and parse as if the schema were advice. The version string in a schema is a constant the client owns, never a field to validate from the model.
- **Prevention / next check:** `OtherHostTests` (`tests/test_vlm.py`): OpenAI-only fields stay on OpenAI; the invented version is forgiven and non-JSON is not; another host gets a plain create with the schema as a format and `parse` is never called. Still open: the image is sent at full size through OpenRouter (12,500 input tokens, 1.6 ¢ a page) where Google direct charges a fixed 1,120 — a `media_resolution` equivalent or a smaller long edge through OpenRouter is the next saving; a smaller edge (1,600 px) made one page return no layout at all and needs its own look.

## EL-182 — A stale finished copy was hidden from a fresh session: the viewer fell back to plain text after a re-read moved the stamp (2026-10-24)

- **Date:** 2026-10-24
- **Status:** Fixed in code (branch `fix/show-stale-finished-copy`)
- **Area:** `mdcs/pages/cloud_pipeline.py` (`_finished_copy`, new `_stored_stale_copy`), `mdcs/cloud/progress_view.py` (`FinishedCopy`, unchanged), `mdcs/cloud/store_adapter.py` (`stored_prepared_files`, `preparation_state`, unchanged)
- **Observation:** The owner re-read some pages of a book today. The book's content stamp moved, so the workers' stored files — recorded by `db.prepared_record(book_id)` under the older stamp — counted as stale. The e-book viewer then showed each page's plain text with the caption "The finished page appears here once the book-ready files are prepared." instead of the finished page beside the photograph, although the finished PDF for every page was still in the bucket.
- **Root cause:** EL-160 promised that a copy prepared before a correction "is still shown, and says so, rather than showing nothing while the workers build the new one", and `_finished_copy` kept that promise only for a copy already in the session: `_offer_stored_files` drops a stale stored copy from `_PREPARED_BOOK`, and `_finished_copy` fell back to the copy remembered under `_LAST_FINISHED` — which a fresh browser, or the same browser after a redeploy, never had. By design "nothing is fetched from the bucket for this", so a stale copy that was not in the session was simply not shown. A re-read in one window and a look in another is exactly the case the design excluded.
- **Fix:** When the session holds no copy, `_finished_copy` reads `store_adapter.preparation_state`; a record with a `pdf_key` and `built_at` whose stamp differs from the book's current stamp is fetched once through `store_adapter.stored_prepared_files` — handed the record without its `docx_key`, so only the PDF and `pages.json` map come down — and returned as a `FinishedCopy` marked `stale=True`, so the viewer draws the finished page with the existing line "This page was prepared before your correction; a new copy is being prepared and will take its place here." The attempt is remembered under `_LAST_FINISHED` with the record's stamp, so the PDF is downloaded once per session and a record whose file is gone is not looked for on every rerun. A record for the book as it is now is still `_offer_stored_files`'s business; a record without a PDF, or none, leaves the viewer as it was. The fidelity line under the finished page comes from the stored scores and is unchanged.
- **Learning:** a promise made to "the session" is not a promise made to the person — a page that depends on session state for correctness is wrong in every browser but the one where the state was made. When something is deliberately not fetched, name the case the saving excludes, and check it against how the product is actually used (several windows, redeploys mid-work).
- **Prevention / next check:** `StaleFinishedCopyTests` (`tests/test_cloud_pipeline_page.py`): a stale stored copy is fetched once in a fresh session, shown with the stale line and the stored score, and not fetched again on rerun; a current stored copy is shown as before with one fetch; a record without files shows no finished page and fetches nothing. Verify live after the merge: open a book whose pages were re-read today in a new browser and confirm the finished page draws with the stale line.

## EL-183 — Index letter heads set flush left where the book centres them, with the entries indented under them (2026-10-24)

- **Date:** 2026-10-24
- **Status:** Resolved in code (branch `fix/index-letter-heads`)
- **Area:** `mdcs/page_facsimile.py` (`index_lines`, `_label_placement`, `_measured_label_placement`, `IndexLine.centred`, `INDEX_LETTER_HEAD_MAX_CHARACTERS`), `mdcs/complete_book_export.py` (`IndexBlock.wrap`, `add_index_block`, `FINISHED_BOOK_VERSION`)
- **Observation:** On the Alphabetical Index of Cases Reported (Part II sheets 11 and 12) the photograph centres each letter head — "A", "B", "C" … — over the column and sets the cases flush at the column's left edge. Every build, the owner's 2026-10-22 11:52 reference (`adbd091`) included, set the letter flush left and indented every case one level under it (the known remainder recorded under EL-178).
- **Root cause:** The index reader (`index_lines`, EL-137) lifts the block's label onto a heading line of its own and moves every entry in by one level (`offset = 1`), because that is how the Index of Subjects sets "Act of Parliament" over "Invalidity of" (folio 731). The renderers indent by `level × index_step` and never centre an index line. A one-letter label is a different thing from a subject heading, and nothing told them apart; nor was the photograph consulted, although the geometry of sheet 11 had measured "B" and "F" as 0.011-wide boxes at the column's centre.
- **Fix:** `IndexLine` carries `centred`. `_label_placement` decides a label's placement: the photograph first — when the block's measured `line_boxes` count one more than its entries, the first box is the label's, and a box whose centre is the entries' column's centre (within `_HEAD_CENTRE_SHARE`, 0.1 of the column) and does not start at the column's edge was centred, with the entries at level 0; any other label starts where it was measured, and the entries are indented under it only when they start a clear step (`_HEAD_INDENT_SHARE`, 0.025 of the column) to its right. Without such a measurement (sheet 11's "A" was measured as twelve boxes for twelve cases), a label of at most `INDEX_LETTER_HEAD_MAX_CHARACTERS` (2) is a letter head — centred, entries flush — and a longer heading keeps the folio-731 rule: flush left, entries one level in. The PDF sets a centred line at `(width − natural) / 2` within `IndexBlock`; Word gives the letter a centred paragraph. Sub-entries' relative levels are untouched. `FINISHED_BOOK_VERSION` → `2026-10-24` so stored copies rebuild.
- **Learning:** a rule learnt from one page of a book ("the label is indented over") must be tested against the other pages that carry the same structure before it is applied to all of them, and the photograph's measured lines are the first witness to where a line sits — the reading's shape is the fallback, not the rule.
- **Prevention / next check:** `IndexLetterHeadTests` (`tests/test_page_facsimile.py`, fixture from sheet 11): a letter head is centred with flush entries; a longer heading still stands flush left over indented entries; sub-entries keep their levels under a letter head; a measured left edge wins (flush, indented, centred and unmeasured cases); the PDF centres the letter over the column with the entry at the left edge and its number at the right; Word centres the letter paragraph and leaves the entry unindented. Verified on the comparison harness (sheets 1, 3, 5, 11 beside the photographs): sheet 11's "A"–"F" centred and the cases flush; sheets 1, 3 and 5 unchanged. Still open: the photograph sets the letter bold, and the v7 reading of sheet 11 carries no emphasis span, so the letter prints plain (`_label_bold`) — a reading question, not a layout one.

## EL-181 — The photograph measure counted the page edge as text: twelve lines from the top where the page has ten from a quarter down (2026-10-24)

- **Date:** 2026-10-24
- **Status:** Resolved in code (branch `fix/fidelity-find-the-paper`)
- **Area:** `mdcs/fidelity.py` (`measure_image`, new `_find_paper`, `_paper_span`, `_edge_line`, `_level`, `_split_at_valleys`; `_ink_mask`'s ink reference), `mdcs/line_geometry.py` (imports `_ink_mask`), `tests/test_fidelity.py`, `tests/test_line_geometry.py`
- **Observation:** The owner's fidelity report flagged 993 of 1,093 pages. On sheet 1 of the sourcebook the photograph measured as 12 lines with `text_top` 0.000 and `text_left` 0.006, where the page has 10 lines starting about a quarter of the way down; the finished page, which is right, scored 53 with "2 fewer lines than the photograph (10 against 12)" and "text starts 26 % lower than in the photograph". Sheets 3, 5 and 11 measured the same way: 17, 40 and 21 lines against the renders' 16, 38 and 30, every `text_top` 0.000, every `text_left` under 0.01. The renders, white to their edges, measured correctly.
- **Root cause:** `measure_image` projected ink over the central band of the *photograph*, and a photograph is not a page: above sheet 1 lies the desk, a fifth darker than the paper; along its left the binding's shadow and the facing page's strip; along the bottom the black beyond the book. The dark surround at the top and bottom read as the heaviest rows on the page, so the text ran from 0.000 to 1.000 and the surround's rows counted as lines; the shadow along the binding ran through every text row and set the left margin at the edge. Three smaller faults compounded it: the ink reference was the darkest decile of everything darker than the *page's* brightest paper, so on sheet 3, shaded a third darker at its top corner, the shaded paper was that reference and the corner read as a wall of ink; sheet 11, three quarters of a degree off true and leaded tightly, had the projections of its lines overlap so nine lines counted as one; and the type showing through from the other side of the leaf, dust, and the shadow where the page edge fades widened the block on the right.
- **Fix:** `measure_image` finds the paper first and measures within it, every fraction a fraction of the paper. `_paper_span` walks in from each border over rows that carry a share of surround-dark pixels (so a tilted edge is walked past), then from the centre outward until the paper's brightness steps — down into a shadow or desk, up onto the facing page's strip — by a tenth of itself over a window, which a shading slope never does; rows are judged by their ninth decile (a bar of solid type reads as paper), columns by the median of their non-dark pixels (the amount of type cannot move it; the gutter's shallow dip can). `_edge_line` finds a page's side edge drawn as a thin tilted dark line with bright fore-edges beyond, row by row. A sliver is trimmed inside each edge that was found; a rendering is paper to its edges and is returned whole, so it measures byte for byte as before (checked on all four reference renders). `_ink_mask` now takes its ink reference from pixels clearly darker than their *own tile's* paper. `_level` finds the skew that sharpens the row profile most and shears the mask level when the gain is material; `_split_at_valleys` parts a run of inked rows at a dip below seven tenths of the peaks beside it, never into a piece under half a line. On a photograph each line's horizontal extent is the stretch of inked columns in its own rows, through a stricter mask, so bleed-through and dust do not reach. Before/after on the four reference sheets (photograph lines, text_top → score): sheet 1: 12, 0.000, 41 → 10, 0.224, 89 (render 10, 0.261); sheet 3: 17, 0.000, 45 → 16, 0.099, 80 (16, 0.105); sheet 5: 40, 0.000, 39 → 38, 0.126, 96 (38, 0.161); sheet 11: 21, 0.000, 20 → 31, 0.087, 66 (30, 0.123). Sheet 11's remaining notes are the photograph's: it was shot with the bottom margin cut off, so its lines sit lower in their thirds than the finished page's.
- **Learning:** a measurement of a photograph must first say what in the photograph is the page; everything measured as a fraction of the frame is a fraction of the desk. The surround's signature is a step at the border, not a brightness: a light desk is as bright as shaded paper, and only the suddenness tells them apart. And every reference taken "page-wide" — the ink level, the busiest rows — is poisoned by whatever is not the page; take them from the paper, and take dark against the paper nearest to it.
- **Prevention / next check:** `PhotographTests` (`tests/test_fidelity.py`): a drawn page set on a dark surround measures its lines and its `text_top` as the page's own; a white rendering is returned whole and measures as drawn; the title page on a desk a fifth darker beside a gutter measures 10 lines from 0.26; a page three quarters of a degree off true counts every line; bleed-through and dust do not widen the text. `test_line_geometry` now expects the percentile mask to find every line under the gradient stain too. Still open: the measure cannot undo a page curving away at the fore-edge, which foreshortens the right margin in the photograph (sheets 3 and 11 read their text 5–14 % of the width further out than the finished page sets it); that is the dewarp's work, not this measure's.
## EL-184 — An older build's scoring loop overwrote the newer build's record (2026-10-24)

- **Date:** 2026-10-24
- **Status:** Resolved in code (branch `fix/scoring-respects-newer-build`)
- **Area:** `mdcs/cloud/store_adapter.py` (`prepare_and_store`, `_record_is_this_builds`, `_SupersededBuild`)
- **Observation:** The sourcebook's record was built at 14:01 and its worker went on scoring 1,093 pages, a note on the record every 100 pages. Pages were re-read at 13:46 and the stamp moved; a new Prepare was requested at 14:28 and "started". Minutes later the record still named the 14:01 build, with `building_since` empty and the note "600 of 1093 pages have been scored": the older loop's note, written from its own copy of the record, had overwritten whatever the newer build wrote — and the newer build, on storing its files, removes the older stamp's folder, so the record pointed at files that were gone.
- **Root cause:** Since EL-176 the record is written early and then rewritten by the scoring loop from the worker's in-memory dict, with no check that the record still belongs to that build. Two builds of one book can overlap whenever a page is re-read while a build scores.
- **Fix:** Before every progress note, and before the final write, the loop reads the record back; if its stamp is another build's the loop stops (`_SupersededBuild`) and writes nothing more. The per-page scores it saved stand; the newer build's loop writes the rest. An unreadable record counts as this build's, so a database hiccup cannot stop a scoring.
- **Learning:** a long-running writer must re-read before it writes; a copy of a record held for an hour is a stale copy. Every write that follows a stamp must prove the stamp still holds.
- **Prevention / next check:** `test_a_superseded_scoring_loop_leaves_the_newer_record_alone` (`tests/test_cloud_prepared_on_completion.py`): a newer record appears mid-scoring; the loop stops at its next note and the newer record is untouched. Still open: the superseded worker keeps its Modal container for the rest of that one page; cancelling the whole function from the newer build is a further saving.

## EL-185 — A reader improvement never reached a page already read, and nothing said so (2026-10-24)

- **Date:** 2026-10-24
- **Status:** Resolved in code (branch `feature/reading-currency`)
- **Area:** `mdcs/layout.py` (`LayoutDocument.prompt_version`), `mdcs/vlm.py`, `mdcs/cloud/db.py` (`reading_census`, `pages_behind_reader`, `requeue_pages`, `write_page_failure`), `mdcs/cloud/store_adapter.py` (`review_of`, `ReviewSummary.draft_only`), `mdcs/cloud/progress_view.py`, `mdcs/pages/cloud_pipeline.py`, `mdcs/cost.py`
- **Observation:** The owner: "every fix that was done for one book should affect all the books." A census of the cloud database found four of the five books (21c849d4 757 pages, c855c530 729, a1159938 747, 1f556cd2 82) read in August–September under an older reader prompt: not one of their pages carries an `emphasis` span, an `alignment` or printed `lines`, so every one sets as plain roman with no italics. Only 2782009f's 828 pages were re-read under `mdcs-layout-v8-printed-lines`. Nothing on the book page said so, and the finished files were offered as the edition.
- **Root cause:** Three absences. (1) A stored reading recorded provider, model and moment, but not which version of the reader's instructions produced it, so an old reading and a current one were indistinguishable in the database. (2) The pipeline never reads a page that has a reading — by design, so a re-run cannot cost a second reading of what was read — and `pending_page_jobs` takes only `pending`, `failed` and stale `running` pages; a reading fix therefore had no way to reach a read page. (3) The page showed no count of pages behind the reader and no price for bringing them up to date. Layout fixes already reach every book through `FINISHED_BOOK_VERSION` (a stale stamp rebuilds the files); reading fixes had no equivalent.
- **Fix:** Every reading now carries `prompt_version` (`VLM_PROMPT_VERSION` at the moment of reading, set in `extraction_to_document` on all four provider paths). Older rows have none — on 2026-10-24 that is every row, including the sourcebook's 856 pages re-read on 10-22 and today — so "no version = behind" alone would have offered the owner a $14.55 re-read of the current book. A versionless reading therefore counts as behind *unless its shape proves the current reader made it*: a block carrying `alignment`, which only the reader writes (the geometry backfill writes `lines` and `geometry` after the fact — a1159938 has 745 pages with lines and none with alignment — never alignment), which the reader before 2026-10-01 had no field for, and which no cloud page could carry from an intermediate reader (completion dates run 2026-09-30, then 2026-10-22); a page whose only blocks are folios has nothing alignment or italics could change and is not behind. The rule only ever speaks for the rows that exist today. As computed read-only at 15:20 GMT, while two books were being read: 21c849d4 757 behind of 757 read; c855c530 726 of 729 (three pages of folios only); a1159938 747 of 747; 2782009f 0 of 862; 1f556cd2 0 of 19. Every one of the 2,376 readings in the database is unrecorded; the rule, not the record, tells the two current books from the three older ones. `db.reading_census` counts a book's read pages by version in one statement; `db.pages_behind_reader` lists the pages whose reading is not the current reader's. `db.requeue_pages` sends them back by moving only `status` to `pending` — `text` and `document` stay until a new reading is written over them — and the book is set `ready`, so the existing dispatch reads them with no new path. A requeued page counts as pending, not read; a page whose re-read fails goes back to `done` with the failure in `error` (`write_page_failure` now keeps a held reading's status), and the viewer says "This page could not be read again … Its earlier reading is kept." Under the finished book's counters: "N pages were read before the reader learned italics, alignment and printed lines (reader …). Re-reading them costs about $X at the current reader's measured rate" with the button "Read those N pages again"; nothing is read without the click. The price is the flat `cost.REREAD_USD_PER_PAGE` (1.7 ¢, the dearer measured route). The review names the pages as a thing to check and the files keep their `-draft` name while any page is behind, as they do for an unread page (EL-123).
- **Learning:** a fix to how pages are read is only a fix for the pages read after it. Record the version of the reader on every reading, as the files record the version of the exporter; count what is behind; show the count and the price; and let the person choose to pay, never the pipeline.
- **Prevention / next check:** `tests/test_vlm.py::ReaderVersionTests`, `tests/test_cloud_db.py::ReadingCurrencyTests`, `tests/test_cloud_pipeline_page.py::ReadingCurrencyTests`, `tests/test_cloud_store_adapter.py::ReaderCurrencyTests`, `tests/test_cloud_publication_gate.py::FilenameTests::test_a_book_with_a_page_behind_the_reader_is_only_ever_a_draft`. Live after the merge: open each of the four older books and read the caption's count against the census above. Open: a future prompt change moves every book behind at once — the caption will say so, and the owner decides, book by book, what to pay.

## EL-186 — Every finished PDF named Helvetica, a font it never embedded (2026-10-24)

- **Date:** 2026-10-24
- **Status:** Resolved in code (branch `fix/pdf-initial-font`)
- **Area:** `mdcs/complete_book_export.py` (`complete_book_pdf_bytes`), `FINISHED_BOOK_VERSION`
- **Observation:** The 82-page book built at 15:41 was opened with pypdf before being reported as publisher-ready: every one of its 81 pages listed Helvetica in its font resources beside the four embedded Liberation Serif subsets, and Helvetica was not embedded. No text in the book is set in Helvetica; a grep for the name in the exporter found nothing.
- **Root cause:** reportlab opens every page with a `Tf` in its base font (`rl_config.canvas_basefontname`, Helvetica) before the first flowable sets the book's face, and the page's resource dictionary records that font whether or not a glyph is ever drawn in it. A print house's or KDP's preflight treats an unembedded standard font as a failure, so a finished book would have been bounced for a font it does not use.
- **Fix:** `BaseDocTemplate(..., initialFontName=body_font)` — the page opens in the embedded serif, so the only fonts the file names are the ones inside it. `FINISHED_BOOK_VERSION` moved to `2026-10-24b` so every stored copy, including the 82-page book built that afternoon, is rebuilt.
- **Learning:** "it renders correctly" is not the publication gate; the file's own inventory (fonts, metadata, page count) is checked by the same tools a publisher runs, and a finding there is a defect even when no page looks wrong. Look at the library's defaults when a name appears that the code never writes.
- **Prevention / next check:** `tests/test_complete_book.py::BookExportTests::test_pdf_embeds_every_font_it_names` fails if any page of the finished PDF names a font without an embedded subset. The publication gate (research plan, step "exported-file checks") will run this same inventory on every built file.

## EL-187 — The live site's OpenAI slot held a Gemini key, and the site had no OpenRouter key (2026-10-24)

- **Date:** 2026-10-24
- **Status:** Recorded; the service settings are the owner's to change (Render refuses secret writes from the assistant), the blueprint is corrected on `fix/render-reader-settings`
- **Area:** Render service `srv-da98urpsrm7s73bj22ig` environment; `render.yaml`
- **Observation:** With the Render API key the owner added to `.env`, the service's environment was listed by name: `OPENAI_API_KEY` held a 39-character key beginning `AIzaSy` (a Google key), `MDCS_VLM_PROVIDER` was `openai`, `MDCS_VLM_FALLBACK_PROVIDERS` was `gemini`, and there was no `OPENROUTER_API_KEY`. The workers read through OpenRouter (Modal secret updated 16:52), so cloud reading was unaffected; any read the site makes itself, and the site's own provider resolution, hit the issuer check of EL-180 ("OPENAI_API_KEY holds a Gemini key") and then fell back to Gemini.
- **Root cause:** The service's environment is edited by hand in the dashboard and drifted from the blueprint; nothing compared the two, and a key pasted into the wrong slot is invisible to anyone without the dashboard. The blueprint itself still named `openai` as the provider three merges after the reader moved to OpenRouter.
- **Fix:** Blueprint: `OPENROUTER_API_KEY` (`sync: false`), `MDCS_VLM_PROVIDER: openrouter`, `OPENAI_API_KEY` commented out with the issuer rule beside it. Service (owner, dashboard): add `OPENROUTER_API_KEY`, set `MDCS_VLM_PROVIDER` to `openrouter`, delete the misfiled `OPENAI_API_KEY`. `.env` locally: `Render_API_KEY` renamed `RENDER_API_KEY` so the Render CLI and the deploy checks find it.
- **Learning:** when a credential for a service appears, the first use of it is an inventory — list the live settings by name and compare them with the blueprint — before anything else is built on the assumption that they match.
- **Prevention / next check:** a `scripts/mdcs_render_env_check.py` that lists the service's variable names and issuer prefixes against `render.yaml` belongs in the deploy checklist; until it exists, this inventory is repeated after every settings change the owner makes.

## EL-188 — Pasted secrets kept their quotes, a key landed in the provider row, and every page read opened a client it never closed (2026-10-24)

- **Date:** 2026-10-24
- **Status:** Code resolved on `fix/client-leak-and-quoted-secrets`; the Modal secret rows are the owner's to correct
- **Area:** `mdcs/vlm.py` (`_clean_secret`, `create_openai_client`, `create_gemini_client`, `_cached_client`); Modal secret `mdcs-secrets`
- **Observation:** After the owner added the OpenRouter key to the Modal secret, an inventory of the secret by variable name showed `OPENROUTER_API_KEY` at 75 characters beginning with a quotation mark — the 73-character key pasted with its quotes — and `MDCS_VLM_PROVIDER` holding the key itself rather than the word `openrouter`. Separately, three local re-reads (22 worker threads in all) held about 160 established sockets each, 99 of them to one Cloudflare address; in the same minutes the Supavisor pooler timed out on new connections and an R2 download failed its TLS handshake. The 747-page re-read made 9 pages in 15 minutes.
- **Root cause:** (1) `_clean_secret` only stripped whitespace, so a quoted paste became a wrong key. (2) A dashboard form does not know which row is a key; a key in the provider row makes every read fail with an unknown provider. (3) `_process_manuscript_openai` and the crop verifier built a new `OpenAI(...)` (and the Gemini path a new `genai.Client`) for every page when no client was passed, and nothing closed them; each owns an httpx connection pool, so a long run leaked sockets until the laptop's link starved.
- **Fix:** `_clean_secret` strips one pair of matching quotes (so a quoted key now works, and a quoted `"openrouter"` provider too). Clients are built once per configuration (`_cached_client`, keyed by SDK class, key, base URL, timeout and retries) for the life of the process, so a thousand pages share one pool. Owner: set `MDCS_VLM_PROVIDER` in the Modal secret to `openrouter` (or delete the row — the provider is preferred whenever its key is present).
- **Learning:** anything a human pastes into a secret field arrives with whatever the clipboard carried; the code cleans it rather than trusting it. A client that is created per request must be closed per request or shared — and the inventory that catches a misfiled row prints names and prefixes only; a value in an unexpected row is a value, so the inventory masks by shape, not by name.
- **Prevention / next check:** `tests/test_vlm.py::SecretHygieneTests` (quotes stripped on `_clean_secret` and on `resolve_openrouter_api_key`; one client per configuration, a different base URL gets its own). Deploy checklist: after a secret edit, run the masked inventory before anything that depends on it.

## EL-189 — A worker read a page that another worker had already read (2026-10-24)

- **Date:** 2026-10-24
- **Status:** Resolved in code (branch `fix/skip-stale-page-jobs`), deployed to the workers the same hour
- **Area:** `mdcs/cloud/tasks.py` (`process_page`, `_job_is_stale`, `_READABLE_STATES`)
- **Observation:** Two Claude windows each called `ingest.start_reading` on the 747- and 757-page books three minutes apart (17:43 and 17:46), so every pending page sat twice in `process_page.map`. The worker's first act was `mark_page_running` and a paid read, whatever the page's state; the second job re-read a page that was already current, at the observed $0.0025 a page — about $3 of duplicate reads queued against $3.81 of credit, which would have starved the first pass of the 757-page book.
- **Root cause:** `mark_page_running` is deliberately a marker, not a lock (a lock a killed container never releases is worse), and nothing else looked at the page's state before spending on it. The design assumed one caller per book; two windows working one checkout broke that assumption within minutes.
- **Fix:** `process_page` first fetches the page's row; a page whose status is anything but `pending` or `failed` — read since the job was queued, or being read now — is skipped with `ok=True, skipped=True` and no call to the reader. A legitimate re-read always passes through `pending` (`requeue_pages`), so nothing that should be read is skipped; a container that dies mid-read still leaves `running`, which the existing reset handles. The summary carries `skipped` so a run's report shows how many jobs were stale.
- **Learning:** every paid call checks the state it is about to change before it spends; "Modal guarantees one invocation per input" says nothing about two maps over the same inputs. Between windows: one window owns a book's fan-out; the other asks before calling `start_reading`.
- **Prevention / next check:** `tests/test_cloud_tasks.py::StaleJobTests` (done → skipped; pending again → read; failed → read); the cold-container test now requeues before its second read, as reality does.

## EL-190 — The verso folio printed over the running head, and a left-set heading came out centred (2026-10-24)

- **Date:** 2026-10-24
- **Status:** Resolved in code (branch `fix/verso-folio-and-edge-alignment`), hanging folio included
- **Area:** `mdcs/page_facsimile.py` (`_alignment_from_edges`, `_inferred_alignment`, `_running_header`, `FOLIO_GAP_EM`), `mdcs/complete_book_export.py` (Word strip slots, `FINISHED_BOOK_VERSION`)
- **Observation:** On the sourcebook build of 18:15 (stamp a8708433), photograph 1095 (PDF page 1084) printed "1814" and "A Sourcebook of the Constitutional Law of Ghana" on top of each other at the left margin, where the photograph prints the folio at the far left and the italic running head after it on the same line. The same page's "Corrupt Practices (Prevention) Act, 1964", set left in the photograph, came out centred: the reader had labelled it `center` although its measured line starts at the column's left edge (geometry x 0.205, width 0.364 on a 0.6 column).
- **Root cause:** (1) `_running_header` always placed the head at x = 0 of the measure, and the PDF's furniture painter draws a `top_left` folio at the margin; nothing knew they shared a line. Word moved the folio to the opposite corner instead, which is not what the page prints either. (2) `_inferred_alignment` took the reader's word whenever it gave one and consulted the box only when it did not, so a measured block set left stayed "centred" on the reader's say-so — against the owner's rule that the page follows the photograph.
- **Fix:** `_alignment_from_edges`: when a block's printed lines were measured, their edges decide — at the left margin only → left; at the right only → right; at neither and centred within 4% of the page → center, otherwise left; at both → the reader's word (justify or left). `_running_header`: when the folio sits in the head's own corner of the top strip, the head's measure loses the folio's width plus 1.6 em and, on the left, starts after it; Word writes folio and head in the same slot, folio first on the left. `FINISHED_BOOK_VERSION` → `2026-10-24c`, so stored copies rebuild. Built locally against the live sourcebook readings: p.1095 now reads "1814   A Sourcebook of …" on one line with the title set left; sheets 1 and 11 unchanged; fonts all embedded.
- **Hanging folio (same day):** when the head's own measured box starts at the column's edge (`_box_starts_at_column`), the folio is printed out in the margin, so the head keeps the column and `PlacedBlock.folio_hang` carries the folio's width plus the gap; the PDF painter draws the folio that far left of the margin (never closer than 0.2 in to the page edge) and the Word header paragraph takes a negative left indent with a tab back to the column. Rebuilt locally: p.1095 now sets "1814" in the margin with the head and the title aligned at the column, as photographed; p.1096 (recto, folio right) unchanged.
- **Learning:** every furniture item that shares a strip with another needs a rule for sharing a line, not only a corner; and once a line is measured, the measurement is the alignment — a label is a reading, a box is a fact.
- **Prevention / next check:** `tests/test_page_facsimile.py::MeasuredEdgeAlignmentTests` (left margin beats "center"; centred box; right margin; both margins keep the word) and `SharedFolioLineTests` (left folio pushes a left head after it; other corner and bottom folios leave it at the margin).

## EL-192 — Two unreadable-text markers set a whole book in the sans fallback (2026-10-24)

- **Date:** 2026-10-24
- **Status:** Resolved in code (branch `fix/verso-folio-and-edge-alignment`, with EL-190)
- **Area:** `mdcs/complete_book_export.py` (`complete_book_pdf_bytes`: serif choice, `with_fallback_markup`, `font_segments`, `LineForLineBlock.draw`), `mdcs/complete_book.py` (`_page_furniture`)
- **Observation:** The first build of the 757-page Volume One (19:26, stamp f9385837) carried one font, DejaVu Sans regular, on all 751 pages — no serif, no bold, no italic (found by window mdcs-f8). The sourcebook and the 747-page book, built by the same worker minutes earlier, carried Liberation Serif in four faces.
- **Root cause:** The exporter chose the serif only if its character map covered every character of the book, and otherwise set the whole book in the Unicode-safe face in one weight. Two running heads (pages 97 and 98) still carried the reader's `⟦unclear⟧` marker — the draft rewrites that marker to the reviewer's gap in body text and footnotes but not in running heads — and Liberation Serif has no glyph for U+27E6/U+27E7. Two characters cost a 757-page book its serif, bold and italic.
- **Fix:** The serif always sets the book. The characters it lacks are set, one by one, in the Unicode face: paragraph markup wraps each in `<font name="MDCSBookUnicode">`, and a line-for-line block cuts each run into (segment, font) pairs so the text object switches face for the glyph and back. Running heads now get the same `⟦unclear⟧` → gap rewrite as every other text. `FINISHED_BOOK_VERSION` was already moved by EL-190 on this branch.
- **Learning:** a book-wide decision made on the worst character is a book-wide failure; fall back per glyph, never per book. And every text path that reaches the finished page (running heads included) must pass through the same presentation rewrites as body text.
- **Prevention / next check:** `tests/test_complete_book.py::BookExportTests::test_a_character_the_serif_lacks_does_not_cost_the_book_its_serif`; the file check after each build lists every page's fonts and fails on a single-face book.
## EL-191 — The stale-job skip also skipped pages whose worker had died (2026-10-24)

- **Date:** 2026-10-24
- **Status:** Resolved in code (branch `fix/skip-respects-stale-running-b`)
- **Area:** `mdcs/cloud/tasks.py` (`_job_is_stale`, `_running_too_long`)
- **Observation:** Page 405 of the 757-page book hung in `running` from 18:35 (a stuck provider call). At 19:21 the stale-running rule of `pending_page_jobs` (45 minutes) offered it again and `start_reading` mapped it to Modal — and the worker skipped it: the skip of EL-189 reads the row, sees `running`, and returns. The page was only read after a hand reset to `pending` (window mdcs-f8, 19:25).
- **Root cause:** EL-189 judged a job stale by the page's status alone. `running` meant "a worker has it" without asking how long; the stale-running rule had already decided that a page running 45 minutes has no worker.
- **Fix:** a `running` page whose `started_at` is `STALE_RUNNING_MINUTES` old or older, or that carries no start time, is read; only a recent `running` is skipped. Two tests in `StaleJobTests`.
- **Learning:** two rules about the same state must agree on the same clock; a rule added for one failure (duplicate maps) must be checked against the rule that already governs that state (dead workers).
- **Prevention / next check:** `tests/test_cloud_tasks.py::StaleJobTests::test_a_page_running_too_long_is_read_again` and `::test_a_page_running_for_minutes_is_left_to_its_worker`.


## EL-193 — A title page photographed off the book's column came out set left, block by block (2026-10-31)

- **Date:** 2026-10-31
- **Status:** Resolved in code (branch `fix/centred-blocks-follow-photograph`)
- **Area:** `mdcs/page_facsimile.py` (`_layout_pass` alignment frame, `_alignment_from_edges`, `READER_CENTRE_SHARE`), `mdcs/complete_book_export.py` (`FINISHED_BOOK_VERSION` → `2026-10-31a`)
- **Observation:** The owner, about to send Volume Two (Part I) (book a1159938, 747 photographs) to the publisher, showed the finished page beside photograph 2, the title page: every block centred in the photograph, every block set flush left at a ragged indent on the finished page, and "Gyandoh Jr." and "cited as" broken onto lines of their own. Fidelity 77. The reader had labelled all six blocks `center`, and their measured lines are centred on 0.46 of the photograph.
- **Root cause:** EL-190 lets the measured edges decide alignment, judged against "the page" — the pair (`page_left_units`, `page_width_units`). On a page with no body paragraph that pair was the leftmost block's left edge with the *book's* column width, two numbers from different places: the title page's middle came out at 0.224 + 0.73/2 = 0.589, a sixth of the page right of its centred blocks, so none was within 4% of it and each fell to "left" at its photographed indent (the narrow left-set width then broke the lines). Volume One (21c849d4) had the same fault on text pages: centred headings ("CHAPTER ELEVEN", "THE JUDICIARY", "The High Court") read as centred but sitting 5–11% off a middle that margin notes and loose paragraph boxes had pulled aside — 333 blocks set left.
- **Fix:** (1) A page with no body paragraph is judged between its own outermost blocks (min left, max right of its boxes); placement and scale are unchanged. (2) A block clear of both margins that the reader read as centred stays centred when it sits within 12% of the page's width of the middle (`READER_CENTRE_SHARE`); farther off ("BE IT ENACTED…", indented, 16%; a contents page's "ARTICLES", 31%) it stays left. A first attempt — a page-wide "shared centre line" — centred contents entries and justified paragraphs and was dropped; so was moving the frame of text pages to their outermost edges (margin notes then flipped 450 justified and right-set blocks).
- **Census:** every page of the five cloud books laid out on main and on the branch: 2782009f 31 pages change (45 blocks left→centre, 1 left→right; sheets 1, 3, 5, 11 unchanged), a1159938 11 pages (23 left→centre: title, half-title, index letter heads), 21c849d4 199 pages (333 left→centre, headings), c855c530 10, 1f556cd2 30. Doubtful cases checked against their photographs (21c849d4 pp. 570, 649, 724, 728): all as photographed. a1159938 rebuilt locally: page 2 centred line for line, no early breaks; page 4 index letters centred.
- **Learning:** a frame is a left edge and a right edge from the same thing; a left edge from the page and a width from the book measures nothing. And a measurement that overrules the reader must be measured against the right frame — when the frame is doubtful, a reader's "centred" near the middle is the better witness.
- **Prevention / next check:** `tests/test_page_facsimile.py::OffColumnTitlePageTests` (six centred blocks on an off-column title page all set centred) and three `MeasuredEdgeAlignmentTests` (read-centred near the middle → centre; far off → left; read-left near the middle → left). c855c530 (old-schema reading, no alignment field) keeps two left-set blocks on its title page until it is re-read.

## EL-194 — An index letter head's bold spilled onto the first letter of the entry under it (2026-10-31)

- **Date:** 2026-10-31
- **Status:** Resolved in code (branch `fix/index-letter-bold-stays-on-letter`)
- **Area:** `mdcs/page_facsimile.py` (`index_lines`), `mdcs/complete_book_export.py` (`FINISHED_BOOK_VERSION` → `2026-10-31b`)
- **Observation:** Checking Volume Two (Part I) (a1159938) for the owner after EL-193, the Alphabetical Index (folio viii, photograph 4) set the first letter of every entry bold — "**A**badie v Quasie Oyam", "**A**bakah Nthah …", "**B**ainyi v Dantsi" — where the photograph prints them plain; only the letter heads are bold.
- **Root cause:** The reader puts the letter head's bold in the block's emphasis as a span over "A". `index_lines` gives that span to the label line, and then gives the block's whole emphasis list to every entry line too; `emphasised_runs` finds the first "A" of each line and sets it bold.
- **Fix:** Entry lines take the block's emphasis without the spans that are the label itself; the label keeps its bold.
- **Census:** emphasis of every index line in the five cloud books, before and after: only 31 lines on a1159938 p.4 and 10 on 2782009f p.15 (letter "S") change, each losing a stray bold first letter; no other run changes.
- **Learning:** a block-wide emphasis list must be spent where it was found; a span consumed by one line is not free for the next.
- **Prevention / next check:** `tests/test_page_facsimile.py::IndexLineTests::test_the_letter_heads_bold_stays_on_the_letter`.

## EL-195 — On a photograph taken a little askew, justified paragraphs lower down the page were set flush right (2026-10-31)

- **Date:** 2026-10-31
- **Status:** Resolved in code (branch `fix/wide-blocks-and-sideways-pages`)
- **Area:** `mdcs/page_facsimile.py` (`_alignment_from_edges`, `WIDE_SHARE`)
- **Observation:** Reviewing Volume Two (Part I) (a1159938) page by page for the publisher: on index page 6 the three-line entry "Nana Kwaku Amoah II … and others" was set flush right; on page 21 the last two justified paragraphs were laid out `right`. A census over the five cloud books found it everywhere: 845 blocks in a1159938 alone, nearly every page of every book.
- **Root cause:** EL-190 sets a block right when its measured lines reach the right margin but not the left. A photograph taken a little askew has the text's left edge drifting in down the page (0.144 → 0.194 on page 6), so a justified paragraph lower down starts just past the left-margin tolerance (by 0.3% of the width on page 6) and reads as right-set.
- **Fix:** a block that reaches the right margin and spans at least three quarters of the page's width (`WIDE_SHARE`) is not right-set; the reader's word decides it, as for a block that reaches both margins. Short blocks at the right ("Appeal dismissed.", dates, signatures) stay right.
- **Learning:** an edge test against a straight margin needs either a deskewed page or a test that does not hinge on one edge alone; width is the cheap second witness.
- **Prevention / next check:** `tests/test_page_facsimile.py::AskewPageTests`.

## EL-196 — A page photographed on its side was set as a staircase of narrow columns (2026-10-31)

- **Date:** 2026-10-31
- **Status:** Resolved in code (branch `fix/wide-blocks-and-sideways-pages`)
- **Area:** `mdcs/complete_book.py` (`_items_from_document`, `_upright`)
- **Observation:** The copyright page of Volume Two (Part I) (photograph 3) was photographed sideways; the reading is right but every block's box is taller than wide, and the finished page set the blocks as a descending staircase. The same check finds 61 such pages in Volume One (21c849d4: 79–163, 378–416), 30 in c855c530, 1 in 1f556cd2; Volume One page 79 on main ran off the right edge of the page.
- **Root cause:** Nothing looked at a box's orientation. The reader's boxes are in the photograph's frame; a sideways photograph's frame is the page turned a quarter.
- **Fix:** `_upright`: when more than half of a page's blocks of four words or more are over twice as tall as wide, every box is turned a quarter back — anticlockwise when the first block is the photograph's leftmost (text running bottom to top), clockwise otherwise — and the measured line boxes, traced across the sideways photograph, are dropped.
- **Census / check:** a1159938 p.3 now a left-set copyright page as photographed; c855c530 p.323 upright with centred heads; Volume One p.79 upright and on the page. Remaining: on Volume One's sideways pages the margin notes still crowd the text ("Succession to Government." over "7. (1)") — next item for Volume One.
- **Learning:** a reading's geometry has a frame; check it before trusting it.
- **Prevention / next check:** `tests/test_page_facsimile.py::SidewaysPageTests` (both turns, and an upright page left alone).

## EL-197 — The table holding sign-in sessions was open to Supabase's public API (2026-12-12)

- **Date:** 2026-12-12
- **Status:** Resolved — the live table closed the same day; code on `fix/security-hardening`
- **Area:** `mdcs/cloud/db.py` (`ensure_session_table`, `SESSION_LOCK_DDL`), live database
- **Observation:** A read-only check with the project's publishable key was refused on `mdcs_books` and `mdcs_pages` and answered with a row on `mdcs_sessions`. Row-level security was off and the public roles held every privilege, writing included. No sign of use was looked for or found in logs: the platform's logs do not reach back far enough to say.
- **Root cause:** `schema.sql` closes all three tables, but it is run by hand. `mdcs_sessions` was added later and is created by the application on first use, and that path created the table without closing it. The tests read the file, not the path that runs.
- **Fix:** live: privileges revoked, row-level security on, default privileges for new tables revoked from the public roles, expired rows deleted, every open Supabase sign-in ended. Code: the table is created and closed in one transaction, an open one is closed at the next sign-in, and if it cannot be closed no session is stored.
- **Learning:** a rule kept in a file somebody must remember to run is not in force. Whatever creates a table closes it, and the check is a request made from outside, not a reading of the SQL.
- **Prevention / next check:** `tests/test_security_hardening.py::SessionTableTests`; after any schema change, ask the REST API for each table with the publishable key and expect 401.

## EL-198 — A version ceiling held back the fixes for the library that opens uploaded photographs (2026-12-12)

- **Date:** 2026-12-12
- **Status:** Resolved on `fix/security-hardening`
- **Area:** `requirements.txt`, `constraints.txt`, `mdcs/cloud/modal_app.py`, `Dockerfile`
- **Observation:** `pip-audit` found 42 published flaws in Pillow 12.3.0; the ceiling `<13` kept every build there, web image and workers alike. Eight packages in the development environment were behind.
- **Root cause:** nobody ran a dependency audit, and a ceiling chosen for compatibility had no one to revisit it.
- **Fix:** Pillow 13; `constraints.txt` holds the exact versions the suite passed on and the image installs those; Dependabot alerts and updates are on.
- **Learning:** a ceiling needs an alarm beside it.
- **Prevention / next check:** Dependabot; `pip-audit --no-deps --disable-pip -r constraints.txt` before merging a change to it.

## EL-199 — One unpaid bill shut the site, the sign-in and every finished book (2026-12-12)

- **Date:** 2026-12-12
- **Status:** Resolved by moving the site and the application to Modal (step 79, ADR-022)
- **Area:** hosting (`mdcs/cloud/web_app.py`, `deploy/Caddyfile`, `requirements.txt`, `mdcs/cloud/modal_app.py`)
- **Observation:** every address on `mdcs.onrender.com` answered 503 with `x-render-routing: suspend`; Render's API gives `suspenders: ['billing']`, last changed 2026-11-30. Nothing was lost: five books, 3,419 of 3,421 pages read, in Postgres and R2. Nobody had noticed from the records — the newest entries still called the service live.
- **Root cause:** the one always-on, always-billed part of the system stood in front of all the parts that cost nothing at rest. It was billed about $27 a month with one account signed up.
- **What the move itself turned up:** (1) Caddy listens some seconds before Streamlit does. On a host that never sleeps that window is one deploy; on one that sleeps it is the first visit after every quiet spell, answered 502. The proxy now waits for the application (`lb_try_duration`). (2) `streamlit>=1.60,<2` let a fresh build take 1.68 where the suite runs 1.63. `constraints.txt` (EL-198, the same day) now fixes every version. The sign-in button's dark label was first blamed on this and was not it — the label was as dark on 1.63; see EL-201. (3) `db._execute` opens a connection for every statement, so distance to the database is paid per question: about 670 ms from us-east, 195 ms from Europe. (4) The sweep ran 720 times a day with nothing to sweep; the workers' app cost $3.99 in November, when no book was read. Every ten minutes now. (5) `MDCS_ALLOWED_ACCOUNTS` and `MDCS_WORKSPACE_OWNER` were never set on Render while sign-ups were open, so any Google account could have read pages on the owner's keys. One account exists, the owner's.
- **Learning:** what must always be up should be what costs nothing while idle. A loose version range is a deploy nobody reviewed, waiting for the next clean build. And "live" in a record is true on its date only.
- **Prevention / next check:** `tests/test_web_deployment.py`; `tests/test_site.py::OneOriginTests::test_a_visit_that_wakes_the_container_waits_for_the_application`; look at the sign-in page after every web deploy.

## EL-200 — Reading a book again kept every picture of the last reading (2026-12-12)

- **Date:** 2026-12-12
- **Status:** Measured; the report exists (`scripts/mdcs_prune_images.py`); deletion awaits the owner's word
- **Area:** `mdcs/cloud/tasks.py` (`process_page`), `mdcs/cloud/objects.py` (`page_image_key`)
- **Observation:** R2 holds 108.2 GB for 3,421 pages whose photographs are 10.5 GB. 97.7 GB is page images, and 4,044 of those 7,465 files — 54.3 GB — are named by no row of `mdcs_pages`. The free allowance is 10 GB.
- **Root cause:** each reading stores its page image under a fresh key, rightly (a moved page must keep its picture), and nothing removes the key it replaces.
- **Fix:** a report, and removal only with `--delete`: page images alone, unreferenced, over a day old; refused outright if the database names no image at all.
- **Learning:** a write that never overwrites needs something that clears.
- **Prevention / next check:** `tests/test_web_deployment.py::UnusedImageTests`. Still open: the referenced images are PNGs of photographs and average 12.7 MB each, 43 GB in all.

## EL-201 — "Sign in" was dark on dark green, and had been all along (2026-12-12)

- **Date:** 2026-12-12
- **Status:** Resolved in code (`feature/modal-web`)
- **Area:** `mdcs/styles.py`
- **Observation:** on the first screenshot of the new address the label of the sign-in button could hardly be read: `rgb(32, 34, 30)` on `rgb(70, 72, 54)`.
- **Root cause:** the stylesheet gives every Markdown container the page's ink, and gives it back to primary buttons by naming `stButton` and `stDownloadButton`. A button inside a form is `stFormSubmitButton`, kind `primaryFormSubmit`, and was named nowhere. "Save password" had the same fault.
- **Wrong turn:** the deployed Streamlit was newer than the tested one, which looked like the cause. Redeploying at the tested version left the label exactly as dark; reading the computed colour of each element inside the button found the rule in one step.
- **Learning:** measure the element before blaming the version.
- **Prevention / next check:** `tests/test_web_deployment.py::FormButtonTests`.
