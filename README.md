# Manuscript Digitization and Comparison System (MDCS)

MDCS is a local-first Streamlit MVP for testing a manuscript digitization
and page-reconstruction workflow:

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

## Accurate AI page reading

Local image improvement and text reading work without an online account. To
enable accurate page reading, use one of these private configuration methods:

1. Put `OPENAI_API_KEY=...` in the ignored project-root `.env` file. MDCS loads
   that explicit file without replacing a value already set in the process.
2. Create `.streamlit/secrets.toml` from the included example:

```bash
cp .streamlit/secrets.toml.example .streamlit/secrets.toml
```

3. Set the `OPENAI_API_KEY` environment variable before starting Streamlit.

Never commit any secret file.

Pressing **Read Accurately with AI** is the explicit consent action that sends
the selected page photograph to the OpenAI API. It uses the quality-first model
preset, original image detail, and an independent close-up pass. MDCS requests
no response storage and persists only the validated structured result and safe
request metadata—it does not persist the API key, encoded request image, or
unrestricted model response.

**Create Rough Local Draft** does not call the online reader. It is an offline
backup and is intentionally presented as rough because dense pages, Akan/Twi
characters, footnotes, tape, and clipped text can require substantial
correction. Review every transcription and proposed repair against the
photograph.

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
- Accurate AI reading is optional and requires an OpenAI API key; the rough
  local draft remains available offline.
- Single-frame JPEG, PNG, TIFF, BMP, and WebP images are accepted.
- Reference imports support TXT, Markdown, and DOCX.
- Manuscript exports include TXT, Word, clean Markdown, formatted HTML, and
  both plain and book-style PDF.
- The comparison report is a standalone HTML file suitable for printing.
- User accounts, shared editing, cloud deployment, EPUB layout, automatic
  page-to-reference mapping, and handwriting-specific model training are
  deferred until the pilot workflow is validated against real samples.

Back up `manuscript_project/` during a real transcription project. It contains
the images, OCR output, corrections, reference text, comparison, and manifest.
