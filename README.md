<img src=".github/readme/badge.webp" alt="MDCS seal" width="72" align="left">

# Manuscript Digitization & Comparison System

*Every language started with three: a scribe, a page, and someone who kept it.*

<br clear="left">

<img src=".github/readme/hero.webp" alt="MDCS home page with a page from an 1875 Twi grammar" width="100%">

Many Ghanaian books and manuscripts survive only on fragile paper. MDCS turns photographs of those pages into text you can edit, search and share, without the pages ever leaving your control.

| 1. Photograph | 2. Check | 3. Take it home |
|:--|:--|:--|
| Add the pages in reading order, from a phone or a scan. | AI reads each page. You check the text beside the photograph. | Download a Word or PDF copy, or compare it with the published edition. |

---

### Chapter I · Preserve a manuscript

<img src=".github/readme/manuscripts.webp" alt="Manuscript Workspace: preserve and compare a manuscript" width="100%">

For pages where the exact wording matters. Every uncertain reading stays marked until you decide.

### Chapter II · Rebuild a printed book

<img src=".github/readme/books.webp" alt="E-Book Studio: turn a printed book into an e-book" width="100%">

Photograph a book from front to back and get it back as a Word or PDF e-book, in its own page order, with a table of contents.

### Chapter III · In your language

<img src=".github/readme/phone.webp" alt="MDCS on a phone" width="230" align="right">

MDCS reads pages written in

<kbd>Asante Twi</kbd> <kbd>Fante</kbd> <kbd>Ewe</kbd> <kbd>Ga</kbd> <kbd>Dangme</kbd> <kbd>Dagbani</kbd> <kbd>Dagaare</kbd> <kbd>Gurene</kbd> <kbd>Kasem</kbd> <kbd>Nzema</kbd> <kbd>Gonja</kbd> <kbd>Kusaal</kbd> <kbd>Likpakpaanl</kbd> <kbd>Sisaala</kbd> <kbd>English</kbd>

and keeps letters such as **Ɔ**, **Ɛ** and **Ŋ** exactly as printed, instead of turning them into English ones.

<br clear="right">

<details>
<summary><b>Under the hood</b> (for developers)</summary>

<br>

## What MDCS does

MDCS has two sides that never mix.

**The manuscript workspace** revives handwritten pages against a published
reference:

1. Import photographed pages in reading order.
2. Compare the zoomable original with a pristine digital book page.
3. Correct headings, paragraphs, special passages, and footnotes separately.
4. Check changes against the first machine reading.
5. Compare the cleaned manuscript with a published reference.
6. Export plain text or a formatted HTML, Markdown, PDF, or Word copy.

The app stores project data under `manuscript_project/`. Natural cleaned
previews, machine-read text, human corrections, and the final comparison
review are kept separately, and saved corrections retain local history.

Every page is read by an AI vision model — OpenAI by default, with Claude and
Gemini as configurable alternatives and as automatic failover. There is one
reading engine, so a page read on a laptop and the same page read on the
server produce the same text and the same Ghanaian characters. The reader
identifies page structure and keeps suggested repairs for taped, torn,
cropped, or displaced text outside the final text until a reviewer accepts
them. A reading that fails leaves the page unread rather than writing a guess
over it.

The reader also returns every paragraph's lines as printed, and the
photograph is measured for where each of those lines sits — its baseline,
its x-height, its width — so the finished page is set line for line: the
book's type size comes from the photographed x-height, its leading from
the baseline pitch, and each printed line ends where the original's does.
A page whose lines cannot be measured — a stained or shadowed
photograph — is still set line for line from the reader's lines, placed
within each block's box; only a page read before the reader returned lines
is set by the book's measurements. The editor shows the page the same way,
one editable line per printed line, and saves the text those lines make.

**The E-Book Studio** is the simpler side: photograph a hard-copy book, read
the pages with the same AI vision reader, and download a formatted Word or
PDF e-book.

Optional add-ons in the manuscript workspace:

- **Scattered sheets** — loose printed pages found out of context are matched
  into the main book by split-word cues at the page boundaries.
- **Book flow check** — walks the book page by page and flags empty, broken,
  or unclear stretches, suggesting the scattered sheets that would fill each
  hole.
- **Order check** — compares batch order against the page numbers printed on
  the sheets and can re-sort the whole batch in one click.

## Project continuity

Every new development context should begin with the living
[build-status handoff](docs/BUILD_STATUS.md) and the append-only
[error and learning ledger](docs/ERROR_LEARNING.md). Repository-wide update,
evidence, secret-handling, shared-agent handoff, and deploy-readiness rules are
defined in [AGENTS.md](AGENTS.md). [CLAUDE.md](CLAUDE.md) routes Claude into
the same protocol so Codex and Claude leave one durable project record.

## Install

Python 3.11 or newer is recommended.

### macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### Ubuntu or Debian

```bash
sudo apt-get update
sudo apt-get install python3-venv
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

No OCR engine is installed: reading happens at an AI vision service, so the
same packages are all that either platform needs. Naming the page language in
the app is a hint to the model about which alphabet to expect, not a language
pack that has to be installed.

## Configuration

Copy the template and fill in what you need:

```bash
cp .env.example .env
```

`.env` is git-ignored and must never be committed. Every setting is also
readable as a plain environment variable, which is how a hosted deployment
supplies them.

| Variable | Purpose |
| --- | --- |
| `OPENAI_API_KEY` | AI page reading through OpenAI. |
| `ANTHROPIC_API_KEY` | The same, through Claude. |
| `GEMINI_API_KEY` | The same, through Gemini (`GOOGLE_API_KEY` also works). |
| `MDCS_VLM_PROVIDER` | Which service reads a page: `openai` (default), `claude`, `gemini`, or `inhouse` (dots.mocr on a Modal GPU, `mdcs/cloud/reader_app.py`). Unset picks the first keyed service with a key, or the in-house reader when there is no key but `MDCS_INHOUSE_READER_APP` is set. |
| `MDCS_INHOUSE_READER_APP` | The Modal app the in-house reader is deployed as (default `mdcs-reader`, which is what `modal deploy mdcs/cloud/reader_app.py` creates). Setting it makes the reader a fallback for the keyed services, and the reader itself when no key is configured. |
| `MDCS_VLM_FALLBACK_PROVIDERS` | Which services a failed page is retried on, in order (`gemini`, or `claude,gemini` once Claude is funded). Unset means every other configured service; `none` switches failover off. |
| `MDCS_VLM_MODEL`, `MDCS_CLAUDE_VLM_MODEL`, `MDCS_GEMINI_VLM_MODEL`, `MDCS_HIGH_ACCURACY_VLM_MODEL` | Model overrides; unset uses the built-in defaults. |
| `MDCS_READING_GATE` | The check every AI reading passes before it is saved. A reading the service cut short, one that repeats itself, or one that is empty while the photograph shows lines of text is rejected and the page read again — once more on the same service at high reasoning effort, then on the other services. A reading that is short for the ink on the page, or whose paragraphs' printed lines do not add up to their text, is kept and marked for review. On by default; `off` switches it off. |
| `MDCS_SECOND_READER` | `1` reads every page a second time with the other OpenAI model (`gpt-5.6-terra` after `gpt-5.6-sol`, or the reverse) and compares the two readings; a page they disagree on is marked for review. Doubles the reading cost. The second reading is never saved as the page's text; only the rate and the model are recorded. |
| `MDCS_SECOND_READER_THRESHOLD` | How far the two readings may differ, as a character error rate, before the page is marked (default `0.02`: two characters in a hundred). |
| `MDCS_MODEL_RATES` | Price per million tokens used to estimate what a reading run will cost, as `model:input/output` pairs (`gpt-5.6-terra:2/12,gpt-5.6-sol:5/30`). Unset uses the rates recorded in `mdcs/cost.py`. A model with no rate shows no price rather than a guess. |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY` | Supabase project for sign-in. Blank locally means no sign-in. |
| `MDCS_REQUIRE_AUTH` | `1` refuses to open the workspace unless sign-in is configured and passed. Set on every hosted deployment. |
| `MDCS_IDLE_MINUTES` | Minutes without use after which a sign-in ends (default `30`). Enforced on the server; a book being uploaded or read counts as use. |
| `MDCS_SESSION_HOURS` | Hours after which a sign-in ends however much it is used (default `24`). |
| `MDCS_ALLOW_SIGN_UP` | `1` offers account creation in the app; unset invites people from the Supabase dashboard instead. |
| `MDCS_OAUTH_PROVIDERS` | Social providers to offer at sign-in, in order (`google`, or `google,apple`). Empty by default: a provider named here but not enabled in the Supabase dashboard sends people to an error page. |
| `MDCS_PUBLIC_URL` | The address browsers reach this deployment on. Used as the return address for provider sign-in and password-reset links. Unset falls back to the Supabase project's Site URL, which is right for a single deployment and wrong once there are two. |
| `MDCS_PROJECT_DIR` | Where page images, transcriptions, and exports live. Defaults to `manuscript_project`. |
| `MDCS_LOAD_DOTENV` | `0` stops the app reading a local `.env`; set this on a hosted deployment. |
| `MDCS_OBJECT_STORE_BUCKET`, `MDCS_OBJECT_STORE_ENDPOINT`, `MDCS_OBJECT_STORE_REGION`, `MDCS_OBJECT_STORE_ACCESS_KEY_ID`, `MDCS_OBJECT_STORE_SECRET_ACCESS_KEY` | The S3-compatible bucket the cloud pipeline uploads to. Set the endpoint for Cloudflare R2 or MinIO; leave it unset and set the region for Amazon S3. The bucket needs a CORS rule allowing `PUT` from the app's origin. |
| `MDCS_DATABASE_URL` | Postgres for the cloud pipeline's book and page records. Run `mdcs/cloud/schema.sql` against it once. Together with a bucket, this is what turns the pipeline on. |
| `MDCS_MODAL_APP` | The deployed Modal app carrying the page workers. Unset, the same work runs in a detached local process instead. |

A key is used with the service that issued it, whatever variable it was put in: a Google key (`AIza…`) under `OPENAI_API_KEY` reads pages through Gemini rather than being refused by OpenAI.

At least one provider key is required to read pages. Without one MDCS still
runs — pages can be imported, organised, corrected, compared, and exported —
but the reading action stays disabled rather than producing a lesser
transcription.

## Accurate AI page reading

Local image improvement and text reading work without an online account. To
enable accurate page reading, supply a provider key by any of the private
methods in [Configuration](#configuration): the ignored project-root `.env`
file, a `.streamlit/secrets.toml` copied from the example, or a plain
environment variable set before starting Streamlit. MDCS loads `.env` without
replacing a value already set in the process. Never commit any secret file.

Pressing **Read Pages with AI** is the explicit consent action that sends the
selected page photographs to the configured provider. It uses the
quality-first model preset and original image detail. MDCS requests no
response storage and persists only the validated structured result and safe
request metadata — it does not persist the API key, encoded request image, or
unrestricted model response.

A transient failure is retried three times with a growing pause, then on each
of the other configured services in turn. If they all fail, the page is left
exactly as it was, with the reason recorded, so it can be read properly once
the service is available. Nothing is ever written over a page as a guess.
Review every transcription and proposed repair against the photograph.

### Page language

The **Page language** selector in the reading options names the language the
pages are written in — Asante Twi, Fante, Ewe, Ga, Dangme, Dagbani, Dagaare,
Gurene, Kasem, Nzema, Gonja, Kusaal, Likpakpaanl, Sisaala, or English — and
that name travels with every request. It tells the model which alphabet to
expect, which is what keeps Ɔ, Ɛ, Ŋ, Ɖ, Ƒ, Ɣ, Ɲ and tone marks from being
flattened into English letters; the largest source of such substitutions is a
model that has quietly settled on English. It is not permission to translate
or correct: the reader still copies only what is visibly printed, including
passages in another language. Leave it on **Detect from the page** for a
mixed-language manuscript, or type any language the list does not name.

### Reading a whole batch

The **Read Accurately with AI** button in the upload panel processes every
page that is still waiting, not only the newest upload. The same run is also
available from the command line, so a large batch does not depend on an open
browser tab:

```bash
python scripts/mdcs_read_all.py --list        # show what would be read
python scripts/mdcs_read_all.py --send-to-ai  # read the rest
python scripts/mdcs_read_all.py --send-to-ai --language akan_twi
```

`--send-to-ai` is the explicit consent flag; without it no page photograph
leaves the machine. Re-running the command is safe: pages that already have
an AI reading are skipped by default, and a failed page never replaces
earlier work.

### Suggesting missing text

When a page's main text is torn, stained, or cut off but its footnotes
survive, the **Suggest Missing Text** button on Import & Review (next to the
re-read action, and again beside **Save Corrections** in the section editor)
asks the configured AI service for a plausible reconstruction. The request
sends only text the project already holds: the page's own blocks and
footnotes, the pages immediately before and after, and the matching slice of
the published reference when one has been loaded.

The proposals appear beside the current reading with a character-level
comparison. They are ideas, not recovered facts — each one carries its basis
(footnote, reference, surrounding pages) and a confidence level, and nothing
changes until you place a suggestion in the editor and press **Save
Corrections**. For a lost passage that belongs to no existing section, the AI
also names the most logical position, and the insert control defaults to it.
Re-reading the page discards suggestions made from the old reading.

### Page order and reading flow

Pages keep their batch order (the page picker, arrow buttons, and the
"Organize or remove pages" tools control it). Because photographs are often
taken out of order, **Organize or remove pages** also offers **Check order
against printed page numbers**: it compares the batch order with the page
numbers printed on the sheets — captured by the accurate AI reading — flags
breaks in the sequence, and can sort the whole batch to match in one click.
Pages without a printed number stay with the page they follow.

While reviewing, the studio notes when a page opens or ends mid-paragraph
("continues from the previous page / onto the next page"), so a sentence
broken by a page break is checked against its other half.

### Continuous book export

At export time the transcription downloads connect the pages into one
continuous text: printed page numbers and repeated running headers are
dropped from the flow, footnotes are gathered as endnotes on their own final
page, chapter headings start a new page in the Word and PDF downloads, and a
paragraph interrupted by a page break — a hyphenated word or an unfinished
sentence — is joined back together so the book reads smoothly from page to
page and chapter to chapter. The Export page reports how many joins were
made.

## Run

```bash
source .venv/bin/activate
streamlit run app.py
```

Streamlit will print the local browser address, normally
`http://localhost:8501`.

The included Streamlit configuration binds the app to `127.0.0.1`, so the
manuscript workspace is not exposed to other devices on the network.

## First pilot

Start with 3–5 pages that represent the manuscript's range of conditions:

- one clean, high-contrast page;
- one faded page;
- one skewed or unevenly lit page;
- one page with unusual typography or damaged text.

Use **Read Pages with AI** for the pilot pages. The **Balanced**, **Strong
contrast**, and **Black and white** settings only prepare the inspection image
you review beside the text — the reader always sees the original photograph —
and they do not replace a better photograph or a human-verified
transcription. Review every page before treating comparison or export as
authoritative.

## Measuring accuracy

Confidence scores and agreement between models are not accuracy. The only
way to know how good a reading is, is to compare it with a transcription a
person verified against the photograph.

```bash
python scripts/mdcs_eval.py list                       # pages and their state
python scripts/mdcs_eval.py template <page-id> > p.json
# type the diplomatic transcription into p.json, then:
python scripts/mdcs_eval.py add p.json
python scripts/mdcs_eval.py report                     # CER, WER, block F1
```

`report` writes `manuscript_project/evaluation/report.json` and `report.md`,
comparing each stored provider reading against the verified transcription. It
contacts no provider and changes no manuscript text.

Transcribe exactly what the photograph shows. Do not translate, modernise,
or correct the printed spelling — if the page prints `Odomankoma` in a
footnote and `Ɔdomankoma` in the body, both belong in the transcription as
printed. Mark a photograph that cuts off text as `cropped`: those pages are
aggregated separately, because no system can reach zero error on pixels that
were never captured.

## Security and secrets

MDCS is local-first by design, and the repository is set up to keep it that
way.

- **Credentials never enter git.** `.env`, `.env.*`, `.streamlit/secrets.toml`,
  and key material are git-ignored. Only `.env.example` and
  `.streamlit/secrets.toml.example` — names, no values — are committed.
- **Manuscript data never enters git.** `manuscript_project/` holds the page
  photographs, transcriptions, corrections, and exports. It is ignored in
  full, so a public repository exposes the tool and not the material.
- **The default bind is loopback.** `.streamlit/config.toml` binds to
  `127.0.0.1`, so a local run is not reachable from the rest of the network.
- **Nothing leaves the machine without an explicit action.** Sending a page to
  a vision model is a button press in the app, or the `--send-to-ai` flag on
  the command line. Importing, organising, correcting, comparing, and
  exporting all work without contacting anything.
- **Sign-in is Supabase-backed and fails shut.** Configure `SUPABASE_URL` and
  `SUPABASE_ANON_KEY` and the workspace asks for an account; set
  `MDCS_REQUIRE_AUTH=1` and a missing or broken configuration closes the door
  rather than leaving it open. MDCS stores no password and never sees one
  beyond passing it to Supabase. The session lives in `st.session_state`,
  which Streamlit keeps server-side against the visitor's connection, so the
  access token never round-trips through the page.

If a key is ever committed by accident, treat it as compromised: revoke and
reissue it at the provider, then rewrite the history.

## Deployment

MDCS needs a host that runs a **persistent container**, because Streamlit holds
a WebSocket open per session, the project store must survive restarts, and
batch reading runs are detached processes that outlive any single request.
Serverless hosts — Vercel, AWS Lambda — cannot do this, and no configuration
file changes that.

The supported path is Render, configured in [`render.yaml`](render.yaml) and
[`Dockerfile`](Dockerfile): choose **New > Blueprint** in Render, point it at
this repository, and paste the API keys when prompted. The same Dockerfile
works on Railway, Fly.io, or any VPS.

Supabase supplies the accounts, not the hosting — it has no Python runtime,
and its Edge Functions are TypeScript on Deno. Render runs the app; Supabase
signs people in to it.

Full detail, the Linux caveats, and the comparison of hosts are in the
[deployment guide](docs/DEPLOYMENT.md).

### Reading a book in the cloud (optional)

Setting an S3-compatible bucket and a Postgres database together turns on a
second way of taking a book in, alongside the one above rather than instead
of it. The browser uploads straight to the bucket, so a four-hundred-page
book never passes through the server's memory; a background task reads the
document's page count without rendering anything and writes one task per
page; and those tasks are read many at once on Modal, each worker writing its
own result. Progress is a live view anyone signed in can watch from any
device while the reading continues without them.

A finished book leaves the pipeline the same way any other does:
`ProjectStore.from_cloud_db(book_id)` reads the rows back as a store, and the
existing Word and PDF exports run against it unchanged.

With the variables unset, none of it appears and nothing changes. The
setup — including the bucket CORS rule, without which every upload fails —
is in the [deployment guide](docs/DEPLOYMENT.md#the-cloud-pipeline-optional).

## Project layout

```
app.py                  Streamlit entry point and navigation
mdcs/                   Application package
  core.py               Project store, manifest, page state
  vlm.py                Vision-model boundary (OpenAI, Claude, Gemini)
  reading.py            Shared page-reading pipeline
  book_reading.py       AI page reading for the E-Book Studio
  background_reading.py Detached batch runs that survive reruns
  auth.py               Supabase sign-in gate for the workspace
  cloud/                Optional offloaded pipeline (bucket, database, Modal)
    objects.py          Pre-signed uploads and streamed downloads
    db.py               The books and pages tables, one statement per connection
    documents.py        Page counting and single-page rendering from a path
    ingest.py           Upload sessions, inspection, and the stage machine
    tasks.py            process_page(): the unit the fan-out maps over
    modal_app.py        The Modal deployment; no reading logic of its own
    uploader.py         The browser-side upload panel
    progress_view.py    The live count and the page-by-page viewer
    store_adapter.py    Reads a finished book back as a ProjectStore
  pages/                One module per navigation destination
scripts/                Command-line equivalents of the batch actions
tests/                  Test suite (680 tests)
docs/                   Build status, error ledger, deployment guide
assets/                 Branding and landing imagery
```

## Tests

Run the canonical test suite from the project environment:

```bash
.venv/bin/python -m pytest tests -q
```

To check that the Streamlit entry point imports:

```bash
python -m py_compile app.py mdcs/core.py
```

## MVP boundaries

- One local manuscript project is active at a time.
- Page reading requires an OpenAI, Anthropic, or Gemini API key. There is no
  offline reading path: a page with no service configured stays unread.
- Single-frame JPEG, PNG, TIFF, BMP, and WebP images are accepted.
- Reference imports support TXT, Markdown, and DOCX.
- Manuscript exports include TXT, Word, clean Markdown, formatted HTML, and
  both plain and book-style PDF.
- The comparison report is a standalone HTML file suitable for printing.
- Accounts are Supabase's, and gate the workspace as a whole; MDCS has no
  per-manuscript permissions or roles.
- Shared editing, EPUB layout, automatic page-to-reference mapping, and
  handwriting-specific model training are deferred until the pilot workflow is
  validated against real samples.

Back up `manuscript_project/` during a real transcription project. It contains
the images, OCR output, corrections, reference text, comparison, and manifest.

</details>
