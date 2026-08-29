<div align="center">

<img src="assets/branding/mdcs_logo_512.png" alt="MDCS" width="120">

# Manuscript Digitization and Comparison System

**Every language started with three: a scribe, a page, and someone who kept it.**

Bring a handwritten manuscript back to life, page by page, against the
published edition — without the pages ever leaving your control.

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Streamlit](https://img.shields.io/badge/built%20with-Streamlit-FF4B4B?logo=streamlit&logoColor=white)](https://streamlit.io/)
[![Tests](https://img.shields.io/badge/tests-351%20passing-464836)](tests/)
[![Local first](https://img.shields.io/badge/data-local%20first-A6AC80)](#security-and-secrets)

</div>

---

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

The app keeps an OpenCV and Tesseract offline path as a clearly labelled rough
draft. When an OpenAI API key is configured, the primary reading action uses a
full-detail vision model to identify page structure and independently re-read
located close-ups. Suggested repairs for taped, torn, cropped, or displaced
text stay outside the final text until a reviewer accepts them.

**The E-Book Studio** is the simpler side: photograph a hard-copy book, read
the pages on-device, and download a formatted Word or PDF e-book. Book pages
are read free with Apple's Vision framework on macOS (Tesseract elsewhere), so
a whole book costs nothing in API credits and no page image leaves the machine.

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
evidence, and secret-handling rules are defined in [AGENTS.md](AGENTS.md).

## Install

Python 3.11 or newer is recommended.

### macOS

```bash
brew install tesseract
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### Ubuntu or Debian

```bash
sudo apt-get update
sudo apt-get install tesseract-ocr python3-venv
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Check the installed OCR languages:

```bash
tesseract --list-langs
```

The MVP defaults to English. A manuscript language must appear in that list
before it can be selected in the app.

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
| `OPENAI_API_KEY` | Accurate AI page reading through OpenAI. |
| `ANTHROPIC_API_KEY` | The same, through Claude. |
| `MDCS_VLM_PROVIDER` | `openai` (default) or `claude`. |
| `MDCS_VLM_MODEL`, `MDCS_CLAUDE_VLM_MODEL`, `MDCS_HIGH_ACCURACY_VLM_MODEL` | Model overrides; unset uses the built-in defaults. |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY` | Supabase project for sign-in. Blank locally means no sign-in. |
| `MDCS_REQUIRE_AUTH` | `1` refuses to open the workspace unless sign-in is configured and passed. Set on every hosted deployment. |
| `MDCS_ALLOW_SIGN_UP` | `1` offers account creation in the app; unset invites people from the Supabase dashboard instead. |
| `MDCS_PROJECT_DIR` | Where page images, transcriptions, and exports live. Defaults to `manuscript_project`. |
| `MDCS_SKIP_LANDING` | `1` opens straight into the workspace. |
| `MDCS_LOAD_DOTENV` | `0` stops the app reading a local `.env`; set this on a hosted deployment. |

No key is required to run MDCS. Local OCR — Tesseract everywhere, and Apple's
Vision framework on macOS — works entirely offline.

## Accurate AI page reading

Local image improvement and text reading work without an online account. To
enable accurate page reading, supply a provider key by any of the private
methods in [Configuration](#configuration): the ignored project-root `.env`
file, a `.streamlit/secrets.toml` copied from the example, or a plain
environment variable set before starting Streamlit. MDCS loads `.env` without
replacing a value already set in the process. Never commit any secret file.

Pressing **Read Accurately with AI** is the explicit consent action that sends
the selected page photograph to the configured provider. It uses the quality-first model
preset, original image detail, and an independent close-up pass. MDCS requests
no response storage and persists only the validated structured result and safe
request metadata—it does not persist the API key, encoded request image, or
unrestricted model response.

**Create Rough Local Draft** does not call the online reader. It is an offline
backup and is intentionally presented as rough because dense pages, Akan/Twi
characters, footnotes, tape, and clipped text can require substantial
correction. Review every transcription and proposed repair against the
photograph.

### Reading a whole batch

The **Read Accurately with AI** button in the upload panel processes every
page that is still waiting, not only the newest upload. The same run is also
available from the command line, so a large batch does not depend on an open
browser tab:

```bash
python scripts/mdcs_read_all.py --list          # show what would be read
python scripts/mdcs_read_all.py --send-to-ai    # accurate reading of the rest
python scripts/mdcs_read_all.py --mode rough    # offline drafts only
```

`--send-to-ai` is the explicit consent flag for the accurate mode; without it
no page photograph leaves the machine. Re-running the command is safe: pages
that already have an accurate AI reading are skipped by default, and a failed
page never replaces earlier AI work with a rough draft.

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

Use **Read Accurately with AI** for the pilot pages. The **Balanced**, **Strong
contrast**, and **Black and white** settings prepare inspection images and the
rough local backup; they do not replace a better photograph or a human-verified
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
comparing local Tesseract with each stored provider reading. It contacts no
provider and changes no manuscript text.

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
  the command line. Rough local drafts and E-Book Studio reading are offline.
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

## Project layout

```
app.py                  Streamlit entry point and navigation
mdcs/                   Application package
  core.py               Project store, manifest, page state
  vlm.py                Vision-model boundary (OpenAI and Claude)
  reading.py            Shared page-reading pipeline
  book_reading.py       On-device OCR for the E-Book Studio
  background_reading.py Detached batch runs that survive reruns
  landing.py            Landing pages and brand entry
  auth.py               Supabase sign-in gate for the workspace
  pages/                One module per navigation destination
scripts/                Command-line equivalents of the batch actions
tests/                  Test suite (351 tests)
docs/                   Build status, error ledger, deployment guide
assets/                 Branding and landing imagery
```

## Tests

The core tests use Python's standard library test runner:

```bash
python -m unittest discover -s tests -v
```

To check that the Streamlit entry point imports:

```bash
python -m py_compile app.py mdcs/core.py
```

## MVP boundaries

- One local manuscript project is active at a time.
- Local text reading depends on installed Tesseract language data.
- Accurate AI reading is optional and requires an OpenAI or Anthropic API
  key; the rough local draft remains available offline.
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
