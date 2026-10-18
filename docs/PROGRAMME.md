# The programme: everything we can build before Legon sends a page (2026-10-18)

The owner's instruction: do the work sequentially where one piece needs
another and in parallel where it does not, with named, tagged agents; use
Agent Reach to find how each piece is done elsewhere and do the same; finish
with the breakdown of what to ask the library for. This file is the running
order. The authoritative state is still `BUILD_STATUS.md`; this is the
map, kept until the programme closes.

## Names and tags

| Tag | Agent | Branch | Owns | Depends on |
|---|---|---|---|---|
| `scout-pdf-deposit` | research | — | text-under-image PDF, DSpace deposit, ALTO/METS | — |
| `scout-film-newspaper` | research | — | Chronicling America simulation, frame preprocessing, column segmentation, scoring | — |
| `scout-gate-dewarp-inhouse` | research | — | acceptance gates, two-reader disagreement, dewarping and binarisation on CPU, an in-house reader on Modal | — |
| `build-pdf-layer` | build | `feature/pdf-text-layer` | `mdcs/text_under_image.py`, `mdcs/deposit.py`, Export page | — (the scout refines ALTO/METS later) |
| `build-gate` | build | `feature/reading-gate` | `mdcs/reading_gate.py`, hooks in `vlm.py`/`reading.py` | — |
| `build-ebook-lines` | build | `feature/ebook-line-editor` | `mdcs/cloud/progress_view.py`, correction storage | — |
| `build-dewarp` | build | `feature/dewarp-and-ink` | `mdcs/line_geometry.py`, a dewarp step in `vlm.prepare_manuscript_image` | `scout-gate-dewarp-inhouse` |
| `build-film-sim` | build | `feature/film-simulation` | a Chronicling America sample set, two-up split, polarity, deskew, newspaper block kinds, scoring against reference ALTO | `scout-film-newspaper` |
| `build-alto-mets` | build | `feature/alto-mets` | ALTO per page, METS per issue | `scout-pdf-deposit`, `build-film-sim` |
| `build-inhouse-reader` | build | `feature/inhouse-reader` | a fourth provider on Modal | `scout-gate-dewarp-inhouse` |
| integrator | this window | `docs/programme` and the merges | tests, PRs, records, the ask-list | all |

Rules every agent works under: its own worktree; its own branch; the full
suite green (`.venv/bin/python -m pytest tests -q -p no:cacheprovider`);
no new runtime dependency without saying so; no docs records (the
integrator writes EL, BUILD_STATUS and the session log at merge, taking
numbers from `origin/main` at that moment); commit, never push.

## Phases

1. **Scouts and the independent builds, in parallel** (started 2026-10-18
   16:xx GMT): the three scouts; `build-pdf-layer`, `build-gate`,
   `build-ebook-lines`.
2. **The dependent builds**, each started when its scout reports:
   `build-dewarp`, `build-film-sim`, `build-inhouse-reader`.
3. **ALTO and METS**, when the film simulation can produce a page to
   describe.
4. **Integration**: review each branch, run the suite on the merged result,
   PR, merge on the owner's standing instruction, watch Render, record.
5. **The ask-list for Legon**, written last from what the simulation could
   not settle.

## Status

Updated by the integrator as reports land.

| Tag | State |
|---|---|
| `scout-pdf-deposit` | reported — `SCOUT_PDF_DEPOSIT.md` |
| `scout-film-newspaper` | reported — `SCOUT_FILM_NEWSPAPER.md` |
| `scout-gate-dewarp-inhouse` | reported — `SCOUT_GATE_DEWARP_INHOUSE.md` |
| `build-pdf-layer` | merged — PR #65 at 1c8faba; 1639 tests |
| `build-gate` | merged — PR #66 at 32a9c12; 1662 tests on its branch |
| `build-ebook-lines` | merged — PR #64 at 56f386c; 1633 tests |
| `build-dewarp` | running (from the scout report) |
| `build-film-sim` | running (from the scout report) |
| `build-alto-mets` | running (from the scout report) |
| `build-inhouse-reader` | running (from the scout report) |
