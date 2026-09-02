# MDCS Session Log

This is the shared working log between Claude and Codex. `BUILD_STATUS.md` says
what the system *is*; `ERROR_LEARNING.md` says what went *wrong*; this file says
what *happened*, session by session, in the order it happened. Either assistant
writes here, and both read it before touching anything.

It exists because chat history is not a handoff. A context window ends, a
connection drops, the owner switches assistants — and the work already done
becomes invisible unless it was written down here.

## Read it at the start

    python3 scripts/mdcs_session_log.py brief

That prints the newest entries, the current branch, commit and working-tree
state, and — if commits landed after the newest entry was written — says so, so
unlogged work is visible instead of assumed.

A `SessionStart` hook in `.claude/settings.json` runs this automatically for
Claude, on a fresh start and on every resume. Codex runs the command.

## Write it at the end, and after a break

Append an entry in three situations:

1. **At the end of a session.** Before finishing, read back over the whole
   session and record what was actually done, what was verified with which
   command, and what was left open.
2. **On reconnecting after the internet or the session dropped.** Do this
   *before* starting the new request. Read back over everything in the context
   window, compare it against `git status`, `git log`, and the timestamps of
   changed files, and log what had been done up to the break — including work
   that was in flight when the connection died. Then start the new work.
3. **Before handing over** to the other assistant, or before a long task that
   could be interrupted.

Write it with:

    python3 scripts/mdcs_session_log.py append \
      --assistant Claude --trigger session-end \
      --done "what changed, in a sentence" \
      --verified ".venv/bin/python -m pytest tests -q → 737 passed" \
      --open "what is unfinished and what comes next" \
      --records "BUILD_STATUS work-in-flight table, EL-090"

`--done`, `--verified`, `--open` and `--records` repeat. The command stamps the
entry with the time, branch, commit and working-tree state read from git, so
those facts are never remembered incorrectly. Add `--dry-run` to see the entry
without writing it.

## Rules for an entry

- Newest first. Entries are append-only: correct an old one with a new entry
  that says what changed, never by rewriting history.
- Say what was done, not what was intended. Unfinished work belongs under
  **Open / next**, named as unfinished.
- A verification is a command and its result. "Tests pass" is not a record.
- Never write a credential value, a manuscript excerpt, or a provider response.
  A variable name and whether it was present is enough.
- Keep it short. This is a timeline, not a report — the detail belongs in
  `BUILD_STATUS.md` and `ERROR_LEARNING.md`, and an entry may point at them.

<!-- entries below, newest first -->

## S-010 — 2026-09-02 05:11 GMT — Claude — checkpoint

- **Repository:** `main` at `a13d09d` ("Prove the cloud pipeline at twenty pages, and what it hid"), working tree 6 modified, 7 untracked
- **Done:**
  - Correcting S-009: the pilot's provider-fidelity entry is EL-095, not EL-094. A concurrent session appended its own EL-094 for the served-document/Streamlit-shell problem at 04:56, thirteen minutes before mine went in, so both carried one identifier and every reference to it was ambiguous. Theirs keeps the number; mine is renumbered with a note saying why, and the BUILD_STATUS reference now points at EL-095.
  - Noting for the record that commit a13d09d also carried that concurrent session's S-008 entry and its EL-094, because docs/SESSION_LOG.md and docs/ERROR_LEARNING.md were staged whole. Their content is unaltered; only the duplicate number was touched.
- **Verified:** grep -o '^## EL-[0-9]*' docs/ERROR_LEARNING.md | sort | uniq -d -> EL-042 only, which is the documented entry-plus-resolution pair
- **Open / next:** Two sessions are writing to this repository at once. The append-only log absorbs that, but shared-file commits do not: staging a whole records file sweeps in whatever the other session has just written.
- **Records updated:** docs/ERROR_LEARNING.md EL-095 (renumbered, with a note); docs/BUILD_STATUS.md line 41.

## S-009 — 2026-09-02 05:09 GMT — Claude — session-end

- **Repository:** `main` at `ad29912` ("Open on the cloud when there is a cloud to open on"), working tree 7 modified, 7 untracked
- **Done:**
  - Step 1: set MDCS_PUBLIC_URL=https://mdcs.onrender.com on the Render service (its absence would have sent password-reset emails to whatever the Supabase Site URL still points at), and made the cloud the default reading location when the pipeline is configured — commit ad29912, live on Render.
  - Step 2: ran the 20-page pilot against live R2, Postgres and Modal. Disposable synthetic sheets, uploaded through a real presigned PUT, dispatched with spawn_map, left completely unwatched, then verified and exported. Everything created was deleted afterwards.
  - Found EL-094 in the pilot: page 12 fell through to the Gemini fallback, read correctly, and returned a sparser structured document than the OpenAI pages — one Contents line instead of three, and no printed page number. 20/20 done and 0 failed is true and hides it.
- **Verified:**
  - .venv/bin/python -m pytest tests -q -> 761 passed, 70 subtests (up from 737; the old test pinning the studio default was rewritten to pin the cloud, with its inverse added)
  - Render deploy dep for ad29912 -> live 04:54:01 GMT; that deploy carried the new MDCS_PUBLIC_URL
  - Pilot phase A: presigned PUT -> 200, 20 pages found from one source, 20 stubs written, status ready
  - Pilot phase B/C: start_reading -> modal in 13.6s; checked once at 220s with nothing polling -> 20/20 done, 0 failed. Wall clock 46.0s against 347s of summed per-page time, a 7.5x fan-out; per page min 11.8s, median 14.5s, max 44.3s
  - Ordering: body paragraphs for pages 1..20 land at strictly ascending positions, no duplicates, none missing. Pages 1-2 are used as front matter by the typesetter, which is by design
  - Export: cloud_book_exports -> 86,094-byte docx and 149,232-byte pdf built from rows that were never on this machine
  - advance_book() promotes reading -> complete; progress_view.py:356 calls it on render, so a returning reader sees the finished state
  - Cleanup: 21 R2 objects deleted (0 remaining under the book prefix), book row and all pages deleted; only the owner's 'LORD' book remains
- **Open / next:**
  - The browser half is still unproven: uploading through the live page at mdcs.onrender.com, and the Render container's own modal_configured(). The pilot drove ingest directly from this machine. A short book through the live UI closes it.
  - EL-094 has no fix. Worth asserting block-role parity across providers and showing the provider per page, before a long book where the affected pages are few and unpredictable.
- **Records updated:** BUILD_STATUS steps 6 and 7 and the summary paragraph; new EL-094.

## S-008 — 2026-09-02 04:56 GMT — Claude — session-end

- **Repository:** `main` at `ad29912` ("Open on the cloud when there is a cloud to open on"), working tree 6 modified, 7 untracked
- **Done:**
  - Diagnosed why the deployed site looked unfinished: Streamlit serves one JS-filled shell, so the source read <title>Streamlit</title>, and every path — /robots.txt, /sitemap.xml, /llms.txt, a mistyped URL — returned that same 7 KB document with HTTP 200. Neither is fixable from inside the app.
  - Built a static public site: site_src/ (pages.toml + HTML fragments + CSS) compiled by scripts/build_site.py into a committed site/. Six pages plus a real 404, each with its own title, description, canonical, breadcrumbs, JSON-LD, share card and alt text; robots.txt, sitemap.xml, llms.txt, favicon and manifest generated from the same table so they cannot drift.
  - Made the generator the site's linter: it refuses to write on a duplicate title or description, a page without exactly one h1, an img with no alt, a dangling internal link, a title/description outside displayable length, or placeholder text (the word Streamlit included).
  - Added scripts/brand_app_shell.py, run by the Dockerfile, which rewrites Streamlit's installed index.html with MDCS's title, description, social card and noindex, then re-runs with --check so a Streamlit upgrade fails the build instead of silently restoring the framework's name. Also replaces the pre-boot favicon with the MDCS seal.
  - Generated icons and three social share cards from existing brand and landing assets (scripts/make_site_images.py); added mdcs-site as a free static service in render.yaml; excluded site/ and site_src/ from the app image.
  - Removed a dead duplicate assignment in mdcs/landing.py:69 (pending_app_mode set twice; PRODUCT_MANUSCRIPT == 'manuscript', so the removal is a no-op).
- **Verified:**
  - .venv/bin/python -m pytest tests -q -> 761 passed, 70 subtests, 5 warnings in 26.18s
  - python3 scripts/build_site.py --check -> site/ is up to date (24 files)
  - Every internal href/src across all 7 built pages fetched over a local server -> 15/15 resolve 200; the only script tags are application/ld+json, so the pages ship no executable JavaScript
  - Layout measured in a real 390px viewport via same-origin iframes -> scrollWidth == clientWidth on all 7 pages, no horizontal overflow
  - scripts/brand_app_shell.py run three times -> Rebranded, then 'Already branded' twice; byte-identical output, self-healing
  - Streamlit static dir contains 0 .map files, so there were no production source maps to remove; the app's eager bundle measures ~2.1 MB across 104 chunks, which the static pages avoid entirely
- **Open / next:**
  - mdcs-site is not deployed. After the first deploy, confirm two things against the live service rather than assuming: a wrong URL returns 404 (not the old soft 200) and /robots.txt returns the file (not HTML).
  - Three owner decisions, listed at the end of docs/WEBSITE.md: buy a custom domain and point apex + app. at the two services (then change origin/app_origin in site_src/pages.toml); set site.contact so the privacy page has a real address; decide whether to load analytics at all (off by default, MDCS_SITE_ANALYTICS is the switch).
  - No testimonials, ratings, case study or team photograph, and no LocalBusiness/Review/AggregateRating schema — MDCS has no premises and has not read a book for anyone yet. The 700-page pilot is what makes that content real.
  - Smoke test 2 (20-page close-tab run) is still the next pipeline step and is untouched by this work.
- **Records updated:** New docs/WEBSITE.md. BUILD_STATUS: new baton row 8 and a new section 'The site in front of the application (2026-09-02)'. New EL-094 on verifying what the server sends rather than what the framework was configured to send.

## S-007 — 2026-09-02 04:18 GMT — Claude — session-end

- **Repository:** `main` at `eaac1b9` ("Read the book in the cloud, not on one machine"), working tree 2 modified
- **Done:**
  - Took the cloud pipeline live on Render. Committed the 45-file working tree as eaac1b9 and pushed to main; Render auto-deployed it and the previous Aug-29 build is deactivated.
  - Fixed a silent production trap before pushing: modal lived in requirements-cloud.txt, which the Dockerfile never installs, so the service had MODAL_TOKEN_ID/SECRET and MDCS_MODAL_APP but no client — modal_configured() would have returned False and every run would have fallen back to a detached local process without saying so. Moved modal>=0.64,<2 into requirements.txt; PyMuPDF stays optional because its AGPL licence is the deployer's decision.
  - Audited what Codex's unlogged Render session had actually accomplished: all 19 env vars present on the service, dedicated Modal token, R2 CORS extended to the production origin.
- **Verified:**
  - .venv/bin/python -m pytest tests -q -> 737 passed, 24 subtests, 5 warnings in 23.69s
  - pip install --dry-run --ignore-installed -r requirements.txt -> resolves clean, adding modal introduces no conflict
  - scripts/mdcs_doctor.py --check-upload --origin https://mdcs.onrender.com -> write, read-back, CORS PUT and delete all ok
  - Render deploy dep-dabq42vqj5pc73dg2mg0 -> live 04:13:47 GMT on eaac1b9; previous deploy deactivated
  - Build log 'Successfully installed' -> modal-1.5.5, boto3-1.43.86, psycopg-3.3.5 in the image; none were in the previous one
  - curl https://mdcs.onrender.com/?app=ebook -> 200; /_stcore/health -> ok; app log shows a clean Streamlit start at 04:13:24 with no traceback
- **Open / next:**
  - The deployed pipeline has not read one real page. modal_configured() is True there by construction (variable set, library installed) but was not observed returning True inside the container — render ssh was blocked by the permission classifier, so that check is still owed.
  - Smoke test 2 is now doubly important: it is both the close-tab continuation test and the first proof that R2, Postgres and Modal work together from Render. Do not put the 700-page book through as the first real run.
- **Records updated:** BUILD_STATUS work-in-flight: step 4 note corrected, new step 4b for the Render deployment, summary paragraph rewritten. New EL-093.

## S-006 — 2026-09-02 03:28 GMT — Codex — session-end

- **Repository:** `main` at `4599786` ("Record post-release auth and handoff audit"), working tree 17 modified, 18 untracked
- **Done:**
  - Deployed the mdcs Modal app with inspect_book, process_page, and read_book and created the nine-setting mdcs-secrets worker secret without exposing values.
  - Ran a disposable one-page synthetic image through ingest.start_reading() and Modal spawn_map; it moved pending -> running -> done, returned 13 words from openai/gpt-5.6-terra, and all temporary R2/Postgres records were deleted.
  - Corrected BUILD_STATUS so the shared Claude/Codex handoff distinguishes live Modal workers from the still-local Streamlit UI and gates the 700-page pilot on a 20-page close-tab test.
- **Verified:**
  - Disposable .venv/bin/python ingest.start_reading() smoke -> dispatch modal; pending -> running -> done; 13 words; approximately 43 seconds including cold start and polling; cleanup complete.
  - .venv/bin/python -m pytest tests -q -> 737 passed, 5 warnings, 24 subtests passed in 24.12s.
  - curl --max-time 5 --silent --show-error http://127.0.0.1:8501/_stcore/health -> ok.
  - .venv/bin/python scripts/mdcs_doctor.py -> page-reading providers, auth, object storage, database, and MDCS_MODAL_APP present; ready to read pages in the cloud.
  - git diff --check -> clean.
- **Open / next:**
  - Run a disposable 20-page close-tab pilot and verify ordering, continuation, Word/PDF output, timing, and provider cost before a 700-page upload.
  - Deploy the Streamlit web service to Render and configure its Modal identity securely if the whole application, not only its workers, must leave this computer.
- **Records updated:** Updated docs/BUILD_STATUS.md. No new ERROR_LEARNING entry: the remote smoke exposed no new failure.

## S-005 — 2026-09-02 03:23 GMT — Codex — reconnect

- **Repository:** `main` at `4599786` ("Record post-release auth and handoff audit"), working tree 17 modified, 18 untracked
- **Done:**
  - Before the interruption, authenticated Modal under rose-scottman, created the least-privilege mdcs-secrets secret without exposing values, and deployed the mdcs app with inspect_book, process_page, and read_book.
  - On reconnect, found Claude's S-004 handoff: Claude completed the local MDCS_MODAL_APP/modal-library wiring, ran the first safe remote invocation, and updated BUILD_STATUS/EL-091.
- **Verified:** modal deploy mdcs/cloud/modal_app.py → app deployed in 37.323s
- **Open / next:** Confirm the current repository/runtime evidence, then decide whether a safe spawn_map smoke can avoid paid manuscript processing. Render MODAL_TOKEN_ID/MODAL_TOKEN_SECRET remain outside the local Modal-worker deployment.
- **Records updated:** This reconnect entry only; BUILD_STATUS and ERROR_LEARNING were already updated by Claude in S-004.

## S-004 — 2026-08-31 19:34 GMT — Claude — handoff

- **Repository:** `main` at `4599786` ("Record post-release auth and handoff audit"), working tree 17 modified, 18 untracked
- **Done:**
  - Wired the app to the Modal deployment Codex made: installed modal into .venv (it was only under pyenv, so the app could not import it), set MDCS_MODAL_APP=mdcs, and confirmed ingest.modal_configured() is now True.
  - Verified the calling APIs against modal 1.5.5 before trusting them — Function.from_name, spawn_map(*input_iterators), map(return_exceptions=), spawn, Retries, Secret.from_name all present and matching how mdcs/cloud/ingest.py and modal_app.py use them.
  - Made the first remote invocation: read_book against the completed book, which returns before any read or write. 8.4 s, correct shape — proves container start, image, secret delivery and Postgres reachability from inside Modal.
- **Verified:**
  - .venv/bin/python -m pytest tests -q → 737 passed, 24 subtests, with modal installed and MDCS_MODAL_APP set
  - modal app list → mdcs deployed; modal secret list → mdcs-secrets, Last used at '-' before the smoke call
- **Open / next:**
  - spawn_map is still unexercised. start_reading() now takes the Modal branch, so the next real reading run is its first — that is the thing to watch.
  - MODAL_TOKEN_ID / MODAL_TOKEN_SECRET on Render are still outstanding; they matter only for the deployed service, not for local runs.
- **Records updated:** BUILD_STATUS work-in-flight step 4 and a new Modal paragraph, EL-091

## S-003 — 2026-08-31 19:28 GMT — Claude — session-end

- **Repository:** `main` at `4599786` ("Record post-release auth and handoff audit"), working tree 17 modified, 18 untracked
- **Done:**
  - Created docs/SESSION_LOG.md, the shared Claude/Codex timeline, with its rules in the file itself.
  - Added scripts/mdcs_session_log.py: 'brief' prints the newest entries plus git's account of branch, commit and working tree and names commits that landed after the newest entry; 'facts' prints the repository state; 'append' writes a stamped entry. Stdlib only, no network, no credential or manuscript access.
  - Added a SessionStart hook in .claude/settings.json so the brief loads at every Claude start and resume; Codex runs the command.
  - Wrote the protocol into AGENTS.md (new 'The session log' section, plus the start and close checklists), CLAUDE.md, and the shared-working section of BUILD_STATUS.md.
- **Verified:**
  - .venv/bin/python -m pytest tests -q → 737 passed, 24 subtests passed, 5 warnings, 31.24s
  - brief, brief --json, facts and append all run; jq validates the hook JSON. The hook itself fires outside this turn and has not been observed firing.
- **Open / next:**
  - The hook needs /hooks opened once, or a restart, before Claude Code picks it up — .claude/ held no settings file when this session started.
  - The pre-existing cloud-pipeline work in the tree is still uncommitted and untouched; see S-001.
- **Records updated:** New docs/SESSION_LOG.md; EL-091 (written as EL-090, renumbered — S-002's session had claimed that number concurrently); BUILD_STATUS 'Shared working and release rule'

## S-002 — 2026-08-31 19:28 GMT — Claude — session-end

- **Repository:** `main` at `4599786` ("Record post-release auth and handoff audit"), working tree 17 modified, 18 untracked
- **Done:**
  - Audited project state after the hand-off: smoke test 1 confirmed complete against live infrastructure (book 'LORD', 3/3 pages read, 0 failed; 6 objects in R2 under one book prefix).
  - Repaired a duplicate identifier in the error ledger: two distinct entries were written as EL-086 on 2026-08-31 by different sessions, and both were referenced from BUILD_STATUS, so each reference was ambiguous. The later entry (signed-URL reuse) is renumbered EL-090 with a note saying why, and its BUILD_STATUS reference updated. The EL-042 pair is not a duplicate — it is an entry plus its resolution note, which is the prescribed append-only pattern.
- **Verified:**
  - .venv/bin/python -m pytest tests -q → 737 passed, 24 subtests
  - .venv/bin/python scripts/mdcs_doctor.py --check-connections → bucket, database and both tables all answer
  - grep -o '^## EL-[0-9]*' docs/ERROR_LEARNING.md | sort | uniq -d → EL-042 only (entry + resolution note, expected)
- **Open / next:**
  - Step 4 (Modal deploy + mdcs-secrets + MODAL_TOKEN_* on Render) is the next owner task. Smoke test 2's close-the-tab continuation cannot be tested until it is done — without Modal the reading is a detached local process, which does survive a closed tab but does not exercise the fan-out.
  - Nothing is committed. 30 working-tree entries across the cloud pipeline, the export work, and the docs.
- **Records updated:** docs/ERROR_LEARNING.md EL-090 (renumbered), docs/BUILD_STATUS.md reference at line 434

## S-001 — 2026-08-31 19:27 GMT — Claude — checkpoint

- **Repository:** `main` at `4599786` ("Record post-release auth and handoff audit"), working tree 17 modified, 18 untracked
- **Done:**
  - Founding entry. The work sitting in the working tree predates this log and is reconstructed from the repository's own records, not from an observed session: the cloud pipeline (mdcs/cloud/, mdcs/pages/cloud_pipeline.py, ten cloud test modules, scripts/mdcs_doctor.py, scripts/mdcs_inspect_upload.py) plus uncommitted changes to intake, the complete-book export, render.yaml and the three docs.
  - Per docs/BUILD_STATUS.md, smoke test 1 ran end to end on 2026-08-31: browser upload, R2 storage, local reader, Postgres results and Word/PDF export, 3/3 pages read.
- **Verified:** Not verified in this session; the statements above are quoted from docs/BUILD_STATUS.md and git, and carry that file's dates.
- **Open / next:**
  - Steps 4-7 of the BUILD_STATUS work-in-flight table: modal deploy and the Render secrets (owner), then smoke tests 2 and 3.
  - Everything above is uncommitted. Nothing here stages, commits or pushes it.
- **Records updated:** docs/BUILD_STATUS.md work-in-flight table; EL-078 to EL-089
