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
| `build-dewarp` | merged — PR #69 at 1335e2e; the stained page measures 4/8/8/7/7/5/2 |
| `build-film-sim` | merged — PR #70 at 974183b; gutter within 0.35 %, skew under 0.11° on nine of ten; the reader abandons the central columns of a seven-column page |
| `build-alto-mets` | merged — PR #67 at 205013c; 1674 tests on its branch |
| `build-inhouse-reader` | merged — PR #68 at 80b9acc; 1702 tests on its branch; live run needs the owner's modal deploy |

## What the simulation could not settle: the ask-list for Legon

Everything above was built without a page from the library. These are the
questions only their material answers, in the order they block work:

1. **Three to five frames from one reel, as scanned** (TIFF or their PDF),
   with the reel's reduction ratio if known. Settles: polarity and density
   of their film, whether their frames are two-up, the real resolution per
   page, and whether their scanner's output needs the crop the simulation
   needed. Without it the gutter and polarity code is tested on synthetic
   frames only.
2. **The OCR they currently get for those same frames.** Settles: what
   "misses text" means — columns abandoned (the failure we reproduced on
   Chronicling America), headlines merged, or characters wrong — and the
   bar to beat.
3. **Three deteriorating manuscript pages, photographed flat under even
   light**, and the same pages on a flatbed if they have one. Settles: how
   their paper behaves under Sauvola and the dewarp, and whether their
   capture needs a copy stand.
4. **One UGSpace item they consider well described**, and whether they
   want page-level or article-level items. Settles: the Dublin Core
   values the package writes and the grain of the deposit.
5. **How they import**: will an administrator run the SAF batch import,
   or should the app deposit through the REST API under a submitter
   account? Settles which of the two built routes to finish and test
   against their instance.
6. **Who checks readings against the photograph, and how many pages a
   week.** Settles whether the gate and second reader run strict (reject)
   or advisory (flag), and the review workload the editor must carry.
7. **Ten minutes with whoever runs UGSpace** to fix the http handle
   redirect (`ugspace.ug.edu.ghhandle`), which breaks every legacy citation
   link, including the ones Google Scholar is given.

Not needed from them: anything about AI search engines (UGSpace is already
crawlable), raw two-up frames for development (synthesised), or sample
newspapers for development (Chronicling America serves).
