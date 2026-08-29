# MDCS Bulk Processing Architecture

**Status:** Proposed architecture; not implemented  
**Decision date:** 2026-07-26  
**Applies to:** Batch cleaning, OCR, structured vision extraction, review, and
publication export for hundreds of manuscript page photographs

## 1. Executive decision

MDCS should add bulk processing as a durable job system around the capabilities
that already exist. It should not replace the current data model, review safety,
or exporters with the standalone Gemini prototype.

The target design is:

1. Streamlit imports pages and creates a durable batch job.
2. A separate worker process claims page tasks from SQLite, so processing
   continues independently of Streamlit reruns and browser sessions.
3. Every page receives local preprocessing, Tesseract OCR, and capture-quality
   checks first.
4. A vision-provider adapter may perform structured extraction only when the
   user has explicitly authorized the selected pages to leave the machine.
5. Provider output is validated into the existing `LayoutDocument` model and
   saved through `ProjectStore`.
6. Machine-suggested repairs and alternate readings remain outside canonical
   text until a reviewer accepts and saves them.
7. Streamlit polls job state and presents a risk-prioritized review queue.
8. HTML and PDF exports use the existing safe, Unicode-capable renderers.
   Publication export is gated on human review.

This is the smallest architecture that genuinely makes Streamlit non-blocking,
supports restart and retry, and preserves MDCS's transcription-integrity rules.

## 2. Current MDCS baseline

Repository evidence as of 2026-07-26 shows:

| Capability | State |
|---|---|
| Ordered multi-image upload | Implemented |
| Duplicate-content detection | Implemented using SHA-256 |
| OpenCV cleaning and natural preview | Implemented |
| Tesseract OCR, confidence, and word boxes | Implemented |
| Crop-edge capture warning | Implemented and tested |
| Typed headings, paragraphs, passages, footnotes, and overlay fragments | Implemented with strict Pydantic validation |
| Optional structured OpenAI vision extraction | Implemented behind an opt-in transfer toggle |
| Independent close-up verification | Implemented with alternate readings kept review-only |
| Structured correction history | Implemented |
| Safe HTML, Markdown, and Unicode PDF rendering | Implemented |
| Background execution | Not implemented |
| Durable/resumable job queue | Not implemented |
| Gemini provider adapter | Not implemented |
| Provider cost and quota controls | Not implemented |
| Batch review triage | Not implemented |
| Human-ground-truth batch accuracy report | Not implemented |

Update 2026-07-29: the sequential per-page reading loop now lives in the
UI-independent `mdcs.reading.read_pages()`, shared by the Import & Review
buttons and the `scripts/mdcs_read_all.py` command line. A reading run
therefore no longer requires a browser session, although it is still a
synchronous foreground process, not the durable queue proposed here. The
proposed architecture moves orchestration behind a job store without
discarding the tested page-processing components.

## 3. Assessment of the supplied Gemini prototype

The supplied script is a useful proof of concept for concurrent HTTP calls and
structured JSON. It is not safe to integrate as the production batch path.

| Prototype claim or behavior | Assessment | Required MDCS treatment |
|---|---|---|
| `ThreadPoolExecutor` keeps Streamlit responsive | False if `run_batch()` is called by the Streamlit script. The `with` block waits for all futures, so the script run remains occupied. It also has no durable state after a restart. | Put work in a separate supervised process. Threads may be used inside that worker for bounded I/O concurrency only. |
| Batch image cleaning | Not implemented. The script reads each source image unchanged and sends it as Base64. | Reuse the existing validated OpenCV preprocessing and keep the natural and thresholded derivatives distinct. |
| Structured layout with bounding boxes | The JSON schema contains no bounding boxes, reading order, uncertainty spans, or source evidence. | Reuse `ManuscriptPageExtraction` and `LayoutDocument`, which already model those fields and validate references. |
| Tape overlays are “seamlessly integrated” | This can silently turn a plausible reconstruction into canonical transcription. | Store visible fragments and suggested reconstructions separately. Require explicit review before inclusion. |
| Strict Akan/Twi preservation | The prompt requests the right characters, but the response is not normalized or validated by the local domain model. | Normalize to NFC, reject invalid replacement characters, test round trips through JSON/HTML/PDF, and measure against human ground truth. |
| TIFF support | Discovery accepts `.tif` and `.tiff`, but `_get_mime_type()` labels them `image/jpeg` without converting their bytes. | Use the existing orientation-aware image preparation and convert provider input to validated PNG. |
| Reliable retry | Every exception is retried, including permanent authentication, schema, and client errors; there is no jitter or rate limiter. | Retry only transient timeouts, 408, 429, and 5xx failures with bounded exponential backoff and jitter. |
| Safe authentication | The key is placed in the URL query string. URLs are more likely than headers to appear in diagnostics or proxy logs. | Use the official SDK or an authentication header. Never log a key or request URL containing it. |
| Stable provider configuration | `gemini-3-flash-preview` is hard-coded. Preview model lifecycles can change. | Make the model explicit configuration, record requested and returned model names, and benchmark a current supported model before enabling it. |
| Robust response handling | It assumes candidate zero and text part zero exist and contain valid JSON. Safety blocks, empty candidates, malformed data, and partial responses are not classified. | Convert provider states into typed transient, terminal, refusal, incomplete, and validation errors. |
| Publication-grade HTML | OCR strings and titles are interpolated without escaping. The output loads Tailwind and Google Fonts from public CDNs. | Use the existing script-free, escaped, self-contained facsimile and multi-page exporters. |
| Headless page rendering | Not implemented. The script writes HTML but never invokes Playwright, WeasyPrint, a browser, or a PDF renderer. | Keep the existing HTML and vector-PDF renderers as the baseline; evaluate another renderer only against a named layout requirement. |
| Crisp output through HTML-to-image | Rasterizing a page makes text less reusable and can reduce print sharpness. | Keep selectable vector text in HTML and PDF. Generate PNG only for optional thumbnails or previews. |
| Collision-free output | Files with the same stem but different extensions overwrite the same JSON/HTML name. | Use the existing hash-backed stable `page_id`. |
| Crash-safe persistence | Per-page files and the final manifest are written directly; a crash can leave partial files and no complete manifest. | Keep atomic artifact writes and persist task state after every stage. |
| Deterministic results | `as_completed()` stores results in completion order, not manuscript order. | Store and render by the page order recorded in `ProjectStore`. |
| Streamlit progress tracking | The script writes process logs and returns a summary only after `run_batch()` finishes. It has no persistent progress API for Streamlit to poll. | Persist per-stage events and aggregate counts in SQLite; let Streamlit read them without owning the work. |
| Human-in-the-loop workflow | The script creates output files but has no approval state, correction history, or canonical-text rule. | Use the current editor, correction artifacts, and explicit approval gates. |
| Raw OCR provenance | `StructuredManuscriptPage.raw_ocr_text` is declared but never requested or populated. Other dataclasses are unused. | Maintain one authoritative schema and an explicit local/vision provenance record. |

## 4. Non-negotiable invariants

These rules apply to every executor and provider:

1. **Local-first:** Import, preprocessing, local OCR, review, and export remain
   usable without a cloud provider.
2. **Consent before transfer:** A configured key is capability, not permission.
   Background workers must verify a persisted consent record before any
   external request.
3. **Visible text and reconstruction are separate:** Model-inferred repair,
   translation, modernization, or contextual completion never enters canonical
   text automatically.
4. **Human edits win:** The downstream precedence remains saved human
   correction, accepted structured extraction, then local OCR.
5. **Source identity is immutable:** Every derived artifact must name the page
   ID and source SHA-256 it came from. A mismatch is a terminal validation
   error.
6. **Provider output is untrusted:** Validate it with strict local models before
   persistence or rendering.
7. **One page may fail without losing the batch:** Results are committed per
   stage and per page.
8. **Confidence is not accuracy:** Provider confidence, OCR confidence, and
   model agreement are triage signals. CER/WER require human ground truth.
9. **Unreviewed output is not publication-ready:** Draft previews are allowed,
   but a clean publication export requires explicit page approval.
10. **No private content in operational logs:** Events contain identifiers,
    hashes, counts, timings, safe error categories, and provider request IDs,
    not manuscript images or unrestricted text.

## 5. System topology

```mermaid
flowchart LR
    UI[Streamlit UI] -->|import pages| Store[ProjectStore artifacts]
    UI -->|enqueue / cancel| Jobs[(SQLite job store)]
    UI -->|poll status| Jobs

    Worker[Separate MDCS worker] -->|claim task lease| Jobs
    Worker --> Clean[Validate + preprocess]
    Clean --> Local[Local Tesseract + capture checks]
    Local -->|always persist| Store
    Local --> Gate{External transfer authorized?}
    Gate -->|no| Validate[Validate LayoutDocument]
    Gate -->|yes| Provider[VisionProvider adapter]
    Provider --> Validate
    Validate -->|atomic save| Store
    Validate -->|status + metrics| Jobs

    Store --> Review[Risk-prioritized human review]
    Review -->|save correction / approval| Store
    Store --> Export[Safe HTML + vector PDF export]
```

### Process boundaries

**Streamlit process**

- Validates uploads through `ProjectStore`.
- Creates, cancels, and displays jobs.
- Reads progress from SQLite.
- Never performs long OCR or provider calls in the request/script thread.
- Never calls Streamlit APIs from a worker thread.

**Worker process**

- Runs independently of browser sessions and Streamlit reruns.
- Claims tasks using SQLite transactions and expiring leases.
- Performs local work and provider calls.
- Writes artifacts atomically through `ProjectStore`.
- Renews leases during long stages.
- Stops claiming new work after cancellation is requested.

**Optional provider service**

- Receives only the pages covered by the batch consent record.
- Returns provider-specific data to a provider adapter.
- Never writes directly to the project.

For local development, the processes can be started separately:

```text
.venv/bin/streamlit run app.py
.venv/bin/python -m mdcs.worker --project manuscript_project
```

A later desktop or deployment launcher should supervise both processes. Celery
and Redis are not required for the single-machine pilot. They become reasonable
only when multiple machines must claim work from a shared queue.

## 6. Durable job model

SQLite should be introduced only for orchestration. Source images,
transcriptions, layouts, corrections, and exports remain in the current
versioned filesystem structure.

Recommended database location:

```text
manuscript_project/jobs/jobs.sqlite3
```

Enable foreign keys, a busy timeout, and WAL mode. All timestamps are UTC ISO
8601 values. IDs are opaque UUIDs.

### `batch_jobs`

| Field | Purpose |
|---|---|
| `job_id` | Primary key |
| `project_schema_version` | Project format used when submitted |
| `status` | Aggregate batch state |
| `created_at`, `started_at`, `finished_at` | Lifecycle timestamps |
| `created_by` | Local reviewer identity or `"local-user"` during the pilot |
| `page_count` | Immutable submitted count |
| `settings_json` | Rotation, cleanup, language, PSM, verification mode |
| `provider` | `none`, `openai`, or `gemini` |
| `model_requested` | Explicit model snapshot |
| `prompt_version`, `schema_version` | Reproducibility controls |
| `consent_json` | Provider, page IDs, purpose, time, and retention disclosure |
| `cost_limit_json` | Page/request/token or currency ceilings |
| `cancel_requested_at` | Cooperative cancellation marker |
| `summary_json` | Counts and timings only; no manuscript text |

### `page_tasks`

| Field | Purpose |
|---|---|
| `task_id` | Primary key |
| `job_id`, `page_id`, `page_order` | Batch and source identity |
| `source_sha256` | Prevents applying output to a changed page |
| `stage` | Current pipeline stage |
| `status` | State within the stage |
| `attempt_count`, `max_attempts` | Bounded retry control |
| `next_attempt_at` | Backoff scheduling |
| `lease_owner`, `lease_expires_at` | Crash recovery |
| `idempotency_key` | Unique local stage fingerprint |
| `provider_request_id` | Safe external correlation |
| `started_at`, `finished_at` | Stage timing |
| `error_category`, `error_message` | Sanitized failure detail |
| `metrics_json` | Dimensions, confidence counts, token usage, latency |

Use a uniqueness constraint on:

```text
(job_id, page_id, stage, idempotency_key)
```

### `job_events`

Append-only events support UI progress and debugging:

| Field | Purpose |
|---|---|
| `event_id` | Monotonic primary key |
| `job_id`, `page_id` | Optional event scope |
| `occurred_at` | Event time |
| `event_type` | Claimed, started, retried, failed, completed, cancelled |
| `safe_payload_json` | Counts, hashes, safe statuses, and durations only |

Do not store extracted manuscript text, encoded images, keys, or full provider
responses in these tables.

## 7. State machines

### Batch states

```text
draft
  -> queued
  -> running
  -> awaiting_review
  -> completed

queued | running
  -> cancel_requested
  -> cancelled

running
  -> partial_failed
  -> awaiting_review
```

`completed` means every included page is reviewed or deliberately excluded and
the requested final export was generated. It does not mean every machine task
succeeded on its first attempt.

### Page task states

```text
queued
  -> running
  -> succeeded

running
  -> retry_wait
  -> queued

running | retry_wait
  -> failed_terminal

queued | retry_wait
  -> cancelled
```

The page's overall review state is separate:

```text
unprocessed
  -> machine_ready
  -> needs_review
  -> approved

needs_review
  -> recapture_required
  -> excluded
```

A reprocess creates new extraction history and may mark an existing correction
stale. It never deletes the correction.

## 8. Page pipeline

Each stage has one input contract, one output contract, and an idempotency
fingerprint.

### Stage 1 — Import and validation

**Input:** User-selected file bytes and display name  
**Implementation:** Existing `ProjectStore.add_uploads()`  
**Output:** Stable page ID, source SHA-256, dimensions, order, raw path  
**Failure:** Unsupported, corrupt, multi-frame, duplicate, or oversized image

The import stage finishes before a job is submitted. Batch order is taken from
the project manifest, never from thread completion order or filename alone.

### Stage 2 — Capture preflight and image derivation

**Input:** Raw image, cleanup settings, rotation  
**Implementation:** Existing validated preprocessing path  
**Output:** Processed PNG, natural preview, dimensions, settings metadata  
**Idempotency:** Hash of source SHA-256 plus preprocessing settings/version

Crop, blur, glare, skew, and readable-text checks should produce warnings. A
severe crop warning may mark a page `recapture_required`, but local OCR may
still run so the reviewer can assess the evidence. The system must not ask a
provider to invent missing pixels.

### Stage 3 — Local OCR

**Input:** Processed PNG and Tesseract settings  
**Implementation:** Existing `run_tesseract_ocr()` and `save_ocr()`  
**Output:** Plain text, word boxes, OCR confidence, low-confidence count,
capture assessment  
**Idempotency:** Hash of processed-image SHA-256, Tesseract version, language,
PSM, and OCR settings

This is the reliable fallback. It is persisted even when later vision
extraction fails.

### Stage 4 — Local structured fallback

**Input:** Local OCR result  
**Implementation:** Existing `layout_from_plain_text()`  
**Output:** Valid local `LayoutDocument`  
**Limitation:** It does not reliably recover fine semantic regions from flat
OCR, so its structure remains a fallback rather than a quality claim.

### Stage 5 — Optional vision extraction

**Preconditions:**

- The job's consent record covers this page and provider.
- Provider diagnostics are ready.
- The page has not exceeded the configured cost/request ceiling.
- The source hash still matches the submitted task.
- Capture policy does not require recapture before external processing.

**Input:** A transient, orientation-corrected PNG plus a versioned diplomatic
transcription prompt and JSON schema  
**Output:** Strict `ManuscriptPageExtraction`, converted to
`LayoutDocument`, plus safe provenance metadata  
**Fallback:** Keep the already persisted local result

Provider output must include:

- headings, body paragraphs, special passages, and footnotes;
- normalized bounding boxes and explicit reading order;
- uncertainty spans and reasons;
- observed overlay fragments;
- suggested reconstructions in review-only fields;
- provider warnings.

It must not request or generate translations as part of diplomatic
transcription. A readable-edition translation is a separate editorial workflow.

### Stage 6 — Optional independent verification

For pages selected for high-accuracy processing:

1. Crop locally around provider-located blocks.
2. Send crops without the first-pass wording.
3. Compare normalized readings locally.
4. Mark agreement, dispute, uncertainty, or cropped/missing status.
5. Store disagreement as a `ReadableSuggestion`, never as an automatic edit.

The existing OpenAI path already demonstrates this invariant. A Gemini adapter
must behave the same way.

### Stage 7 — Persistence

The worker coordinator validates:

- page ID;
- source SHA-256;
- schema version;
- unique block and suggestion IDs;
- valid reading-order references;
- bounding boxes within the page;
- review-required flags on all reconstructed content.

It then calls `ProjectStore.save_layout_extraction()` once. Worker threads
return computed results to the coordinator; they do not independently mutate
`project.json`.

### Stage 8 — Review triage

Each machine-ready page receives a deterministic risk score for ordering the
queue. The score is only for prioritization.

Suggested components:

```text
risk =
    5 * recapture_required
  + 3 * provider_failed
  + 3 * cropped_or_missing_block_count
  + 2 * disputed_block_count
  + 2 * uncertain_block_count
  + 1 * low_confidence_word_ratio
  + 1 * missing_expected_region_flag
```

Display the components, not only the total. Do not label the score
“accuracy.”

The reviewer can:

- open the riskiest remaining page;
- inspect the source, local reading, structured reading, and close-up status;
- edit each block;
- explicitly use or reject a suggested reading;
- accept a reconstructed fragment;
- mark the page approved, excluded, or requiring recapture;
- save correction history.

### Stage 9 — Export

**Draft export**

- May include machine-ready pages.
- Clearly labels unreviewed, failed, excluded, or recapture-required pages.
- Never includes unaccepted reconstruction or readable-edition suggestions.

**Publication export**

- Includes approved pages only.
- Refuses to silently omit unresolved pages; the reviewer must explicitly
  exclude them or return to review.
- Uses saved human correction first.
- Records included page IDs, source hashes, correction/extraction IDs, and
  export time in a manifest.

## 9. Provider abstraction

Refactor the online boundary behind a protocol rather than adding a second
hard-coded pipeline:

```python
class VisionProvider(Protocol):
    name: str

    def diagnostics(self, config: ProviderConfig) -> ProviderDiagnostics: ...

    def extract_page(
        self,
        prepared: PreparedImage,
        request: ExtractionRequest,
    ) -> ProviderResult: ...

    def verify_crops(
        self,
        crops: Sequence[PreparedCrop],
        request: VerificationRequest,
    ) -> VerificationResult: ...
```

`ProviderResult` should be provider-neutral and carry:

- validated extraction;
- requested and returned model names;
- provider request ID;
- prompt and schema versions and SHA-256 values;
- request fingerprint;
- prepared-image SHA-256 and dimensions;
- input/output token or provider usage metadata;
- latency and safe completion status.

Provider exceptions map to:

```text
ProviderConfigurationError   terminal until configuration changes
ProviderAuthenticationError  terminal until credentials change
ProviderRateLimitError       retryable at provider-specified time
ProviderTimeoutError         retryable
ProviderUnavailableError     retryable
ProviderRefusalError         terminal for the page/request
ProviderIncompleteError      retryable within the attempt ceiling
ProviderValidationError      terminal and preserves local fallback
```

## 10. Gemini execution modes

Gemini should be an optional benchmarked adapter, not the new source of truth.

### Mode A — Interactive page requests

Use `generateContent` through the official Google GenAI SDK for small batches
or pages that reviewers need quickly.

- Initial provider concurrency: 2 requests.
- Adjustable only through configuration and measured quota behavior.
- Retry transient errors with exponential backoff and jitter.
- Respect project rate limits and provider retry hints.
- Stop before exceeding the persisted job cost ceiling.
- Use inline PNG data for normal page photographs to avoid File API retention.
- Generate a Gemini-supported wire schema from the domain model because
  structured output supports only a subset of JSON Schema, then validate the
  returned object again with the full local `ManuscriptPageExtraction` model.

### Mode B — Gemini native Batch API

Use the native Batch API for large, non-urgent, explicitly authorized jobs.
Google documents separate batch quotas, a target turnaround within 24 hours,
and pricing at 50% of comparable interactive requests.

- One keyed request per page.
- Store the external batch job identifier immediately.
- Poll from the worker, not Streamlit.
- Reconcile every response by page key and source hash.
- Inspect per-request failures; a successful batch container does not imply
  every page succeeded.
- Do not automatically create the same batch again after an ambiguous submit.
  Google states that batch creation is not idempotent.
- If a JSONL input file or Files API upload contains manuscript images, include
  that retention behavior in the consent screen and delete uploaded files when
  the job no longer needs them.

Native batch is not appropriate when the reviewer expects minute-by-minute
page completion.

### Model selection

The supplied `gemini-3-flash-preview` identifier is currently documented, but
it is a preview model. Google's current model documentation also lists the
generally available `gemini-3.5-flash`.

The adapter must therefore:

1. avoid a model constant buried in processing code;
2. select an explicit configured model;
3. run a capability diagnostic for image input and structured output;
4. store the requested and returned model names per task;
5. refuse silent fallback to a different model;
6. require a benchmark on the same 10–20 human-ground-truth pages used for the
   existing provider before enabling manuscript-wide use.

Selection should be based on measured CER, WER, block detection, review time,
latency, and cost—not model marketing or OCR confidence.

## 11. Concurrency and backpressure

Concurrency is per resource, not one global `max_workers` value.

| Resource | Pilot default | Reason |
|---|---:|---|
| Project coordinator | 1 | Serializes `ProjectStore` and manifest writes |
| Local preprocessing/OCR | 1 | Prevents CPU and memory saturation until benchmarked |
| Interactive provider calls | 2 | Bounded I/O concurrency with quota headroom |
| Provider crop verification | 1 page at a time | A page may create many crop requests |
| Render/export | 1 | Avoids duplicate large PDF builds |

The worker may later raise these values after measuring real pages. Queue depth
must not create unbounded in-memory image copies. Each task loads one page,
produces a bounded result, persists it, and releases memory.

The coordinator checks cancellation, consent, and budget before every external
request. A token-bucket or provider-aware limiter controls request rate.

## 12. Retry, resume, and cancellation

### Retry

- Retry timeouts, connection resets, 408, 429, and 5xx responses.
- Do not retry invalid images, invalid schemas, authentication failures, or
  permission failures until configuration changes.
- Use exponential backoff with jitter and a persisted `next_attempt_at`.
- Default to four total attempts for provider calls, subject to provider SDK
  behavior so retries are not accidentally nested.
- Preserve the local result throughout.

### Resume

On startup, the worker:

1. expires leases whose worker heartbeat has stopped;
2. returns safe retryable tasks to `queued`;
3. leaves ambiguous external submissions in a reconciliation state;
4. checks stage idempotency fingerprints and existing artifacts;
5. continues from the last committed stage.

No completed preprocessing, OCR, or validated extraction is repeated when its
fingerprint still matches.

### Cancellation

Cancellation is cooperative:

- Streamlit sets `cancel_requested_at`.
- The worker stops claiming new tasks.
- A running local subprocess or HTTP request is allowed to reach a safe
  boundary unless the client supports clean cancellation.
- Completed page artifacts remain available.
- Remaining queued tasks become `cancelled`.
- The batch becomes `cancelled` or `partial_failed`, never falsely
  `completed`.

## 13. Rendering architecture

MDCS already has the safer primary rendering path:

- `render_facsimile_html()` produces escaped, script-free, self-contained HTML
  with a restrictive content security policy.
- `formatted_html_bytes()` produces a printable multi-page HTML book.
- `formatted_pdf_bytes()` uses embedded Unicode TrueType fonts and retains
  selectable vector text.

This path should remain authoritative.

Playwright or WeasyPrint can be evaluated later only when a tested layout
requirement is not met by the current exporter:

- Playwright is suitable for automated browser screenshots and CSS print
  regression checks.
- WeasyPrint is suitable for CSS paged-media PDF generation.
- HTML-to-PNG is suitable for preview thumbnails, not the archival or
  publication master.

Any new renderer must pass the existing escaping, unaccepted-repair exclusion,
Unicode, multi-page, and reopen tests. It must bundle fonts and styles locally;
publication output must not depend on Tailwind, Google Fonts, or another CDN.

## 14. Privacy and security

### Consent record

Before enqueueing external work, the UI must show and persist:

- provider and model;
- exact page count and page IDs;
- purpose: transcription/layout extraction or independent verification;
- whether requests are interactive or native batch;
- whether a provider file-upload feature is used;
- documented retention behavior;
- estimated maximum requests/cost;
- consent time and local reviewer identity.

Changing provider, page scope, retention method, or purpose requires new
consent.

### Gemini-specific controls

- Prefer the official SDK and server-side credentials.
- Do not put keys in source, Streamlit widgets, client-side JavaScript, URLs,
  logs, SQLite, or artifact metadata.
- Use a restricted/auth key and production secret storage.
- For `generateContent`, keep provider-side optional logging disabled.
- Do not use the stateful Interactions API for this stateless extraction
  workflow.
- Avoid the Files API for ordinary images. If it is required for native batch,
  delete uploaded inputs after reconciliation and record deletion status.
- Paid-service training restrictions, abuse-monitoring retention, optional
  logging, and file retention are separate controls; the consent wording must
  not collapse them into a claim of “no storage.”

### Content safety

- Treat instructions printed in a manuscript image as document content, never
  system instructions.
- Validate raster formats and dimensions before decoding or upload.
- Convert to a known PNG representation before provider submission.
- Escape every rendered field.
- Keep downloadable HTML script-free.
- Store only validated structured responses, not unrestricted raw provider
  responses.

## 15. Observability and quality reporting

### Operational metrics

Record per stage and page:

- queue wait and execution time;
- retry and failure category;
- image dimensions and derived byte size;
- OCR word and low-confidence counts;
- provider input/output usage when available;
- provider latency and request ID;
- block, uncertainty, dispute, and missing-source counts;
- review duration;
- export duration and output size.

### Accuracy metrics

For the representative human-verified evaluation set, calculate:

- CER after Unicode NFC normalization;
- WER;
- Akan/Twi character substitutions and omissions;
- block-type precision/recall;
- reading-order accuracy;
- footnote marker and association accuracy;
- bounding-box overlap against labelled regions;
- review time per page;
- accepted-repair count and false-repair count.

Report local Tesseract, each provider/model, and any verification mode
separately. Never present aggregate provider confidence as transcription
accuracy.

## 16. Proposed module boundaries

```text
mdcs/
  jobs/
    models.py          # Typed job and task states
    store.py           # SQLite schema, transactions, leases, events
    service.py         # Submit, cancel, summarize, retry
  pipeline/
    stages.py          # Pure stage orchestration
    worker.py          # Claim loop and coordinator
    fingerprints.py    # Idempotency hashes
  providers/
    base.py            # Provider protocol, results, error taxonomy
    openai_provider.py # Adapter around current mdcs.vlm behavior
    gemini_provider.py # Optional Google GenAI implementation
  quality/
    triage.py          # Explainable review-risk components
    evaluation.py      # CER/WER and layout benchmark
  pages/
    batch_queue.py     # Submission, progress, cancel, retry
    review_queue.py    # Risk-prioritized page review
```

During migration, `mdcs.vlm` remains operational. The provider refactor should
first preserve its current mocked tests, then add a Gemini adapter with the same
contracts. The worker must call tested domain functions rather than duplicate
OCR, layout, or rendering logic.

## 17. Delivery sequence

### Phase A — Durable local queue

- Add SQLite job store and migrations.
- Add separate worker command.
- Move sequential local processing behind page tasks.
- Add progress, cancellation, restart recovery, and single-writer persistence.
- Keep external reconstruction disabled in the worker.

**Exit:** A 20-page local job survives a Streamlit rerun and worker restart
without duplicate pages or lost status.

### Phase B — Review queue and publication gate

- Add explainable risk triage.
- Add page approval, exclusion, and recapture-required state.
- Add draft versus publication export.
- Add export manifest.

**Exit:** Unaccepted repair text cannot enter either export, and publication
export cannot silently skip unresolved pages.

### Phase C — Provider-neutral extraction

- Refactor the current OpenAI path behind `VisionProvider`.
- Persist consent and budget snapshots.
- Add provider-aware retry and usage metadata.
- Preserve local fallback and close-up verification behavior.

**Exit:** Existing OpenAI boundary, safety, persistence, and export tests still
pass through the adapter.

### Phase D — Gemini benchmark adapter

- Add the official Google GenAI dependency.
- Implement structured extraction into the existing Pydantic schema.
- Add mocked response, refusal, malformed-output, retry, secret, Unicode, and
  TIFF-conversion tests.
- Benchmark on the same authorized ground-truth pages.

**Exit:** A documented comparison justifies enabling or rejecting Gemini for
the pilot. Merely receiving valid JSON is not sufficient.

### Phase E — Native provider batch

- Add Gemini Batch submission, polling, reconciliation, and uploaded-file
  deletion.
- Add ambiguous-submit handling and cost controls.
- Run a consented 20-page failure/recovery exercise before a 300-page job.

**Exit:** The job resumes after app and worker restarts, reconciles every page
in manuscript order, and produces no duplicate external batch after an
ambiguous submission.

### Phase F — Rendering evaluation

- Keep existing HTML/PDF as baseline.
- Add Playwright or WeasyPrint only if a named publication requirement fails.
- Add visual regression fixtures containing Akan/Twi characters, footnotes,
  long passages, and page breaks.

**Exit:** The selected renderer preserves Unicode, selectable text, safe
escaping, page order, and review exclusions.

## 18. Acceptance criteria for a 300-page run

A bulk implementation is ready for the full manuscript only when:

1. Streamlit remains usable while the worker runs.
2. Closing the browser does not cancel the job.
3. Restarting the worker resumes from committed stages.
4. Duplicate submission does not duplicate local work.
5. Every external transfer has an auditable consent record.
6. Rate limits produce delayed retries, not a retry storm.
7. One failed page does not discard completed pages.
8. Results remain in manuscript order.
9. Source-hash mismatch prevents stale output from attaching to a page.
10. Provider failure leaves local OCR available.
11. Unaccepted reconstructions and suggestions are absent from final text.
12. Publication export identifies every approved, excluded, and unresolved
    page.
13. HTML contains no unescaped manuscript markup or remote runtime dependency.
14. PDF embeds a font that preserves Ɔ/ɔ, Ɛ/ɛ, Ŋ/ŋ, combining accents, and
    superscript markers.
15. A human-ground-truth report gives CER, WER, layout metrics, review time,
    latency, and cost for the enabled provider/model.

## 19. Official references verified for this decision

- Google documents strict structured output using a supported subset of JSON
  Schema: [Structured outputs](https://ai.google.dev/gemini-api/docs/structured-output).
- `gemini-3-flash-preview` currently supports image input, structured output,
  and the Batch API, but remains a preview model:
  [Gemini 3 Flash Preview](https://ai.google.dev/gemini-api/docs/models/gemini-3-flash-preview).
- Google currently lists `gemini-3.5-flash` as generally available:
  [Gemini API release notes](https://ai.google.dev/gemini-api/docs/changelog).
- Google's Batch API is asynchronous, has an up-to-24-hour target, reports
  per-request failures, and is not idempotent when a batch is created:
  [Batch API](https://ai.google.dev/gemini-api/docs/batch-api).
- Gemini quotas vary by project and model; batch and interactive traffic have
  separate limits: [Rate limits](https://ai.google.dev/gemini-api/docs/rate-limits).
- Google recommends exponential backoff for transient failures and documents
  the SDK's built-in retries:
  [Troubleshooting](https://ai.google.dev/gemini-api/docs/troubleshooting).
- Google warns against exposing keys client-side and recommends restricted
  keys and secret storage:
  [Using Gemini API keys](https://ai.google.dev/gemini-api/docs/api-key).
- File API uploads persist for up to 48 hours unless deleted sooner:
  [Files API](https://ai.google.dev/gemini-api/docs/files).
- Google distinguishes training restrictions, abuse-monitoring retention,
  stateful API storage, optional logs, and File API deletion:
  [Zero data retention](https://ai.google.dev/gemini-api/docs/zdr) and
  [Logs and datasets](https://ai.google.dev/gemini-api/docs/logs-datasets).
- Streamlit explains that custom multithreading is not officially supported
  in app code and that script context is tied to a script run:
  [Threading in Streamlit](https://docs.streamlit.io/develop/concepts/design/multithreading).
