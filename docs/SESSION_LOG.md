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
unlogged work is visible instead of assumed. It also names the files another
window changed in the last twenty minutes, which are the files you are about to
collide with.

A `SessionStart` hook in `.claude/settings.json` runs this automatically for
Claude, on a fresh start and on every resume. Codex runs the command.

## Reconstruct what nobody logged

    python3 scripts/mdcs_session_log.py sweep

The brief says *that* there is unlogged work. This says *what*: every commit
since the newest entry with its file counts, and every uncommitted path with
how long ago it was written, newest first. Use it when you inherit a repository
that moved without an entry to explain it, instead of reading diffs to guess.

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

The write takes an exclusive lock and re-reads the file inside it, so two
windows finishing at the same moment get two entries with two numbers. Without
that, both read the same file, both compute the same number, and the second
write erases the first window's account of itself. See EL-105.

## The safety net, for a window that does not get to write

    python3 scripts/mdcs_session_log.py autolog --assistant Claude

A `SessionEnd` hook runs this. It writes a plainly-labelled machine entry
**only** if the repository moved past what the newest entry accounts for — a
commit nobody logged, or a file touched after the newest entry was written. A
session that logged properly finds nothing to do and writes nothing.

This is a floor, not a substitute. A machine entry can only name files and
commits; it cannot say what the work was for, what was verified, or what was
left half-done. When you inherit one, run `sweep`, work out what happened, and
write the real entry — the machine entry stays where it is, because entries are
append-only.

Codex has no hook. Run `autolog` by hand before a risky stretch, or just write
the entry.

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

## S-043 — 2026-09-11 08:35 GMT — Claude — session-end

- **Repository:** `main` at `a22c4ca` ("Record the resumable upload going live [skip render]"), working tree 17 modified, 17 untracked
- **Done:**
  - Owner (07:46 GMT): 'why is the app taking forever now?' — the site was healthy (/_stcore/health 200 in 1.5 s) and one book was wedged. Book 21c849d4 (the sourcebook, Volume One Part II): all 757 photographs (125 MB) in R2 between 07:28:38 and 07:36:04 with the browser's .done marker, then 'inspecting' since 07:36:09 with no page stubs, no total and a null error column. Modal had backlog=0, no runners, no containers, and mdcs-secrets was last used 2026-09-10 15:50 GMT — so the two-minute sweep had been dead for sixteen hours. Spawning inspect_book by hand named it: ResourceExhaustedError, 'workspace billing cycle spend limit reached'. The book's updated_at then moved to 08:06:09, exactly INSPECTION_TIMEOUT_SECONDS on, which is the stall retry firing and being refused the same silent way every half hour. Owner chose to lift the limit themselves; nothing needs re-uploading, and the sweep will take the book within two minutes of the ceiling being cleared.
  - Owner, same window: the dark patch on the Cloud reading page. It is the delete control — st.popover renders its trigger as stPopoverButton inside stPopover, a SECONDARY button that is not inside stButton, so no rule in mdcs/styles.py reached it and it kept a paint of its own with the page's near-black text for a label. The progress rail had the same omission and drew its empty track dark, so a book at nought sat under a bar that looked full. Added an --mdcs-accent token (olive #464836 light, #A6AC80 dark, because the brand olive is the dark page's own colour), styled main-column popover triggers as the quiet twin of the button beside them — page surface, explicit label colour, danger tint and danger text only on hover or while open — and gave the rail a light track with the accent as its fill. My first attempt at the rail targeted [data-baseweb=progress-bar] > div, which this Streamlit does not render at all: valid, !important CSS matching nothing. Corrected against the test ids read out of the installed frontend bundle (stPopoverButton, stProgressBarTrack, stMainBlockContainer).
  - Found while verifying: .venv was recreated 2026-09-11 07:28 and holds nothing but pip and setuptools, so no local test command works until it is rebuilt. Built a throwaway venv in the scratchpad instead.
- **Verified:** Scratchpad venv on requirements.txt + pymupdf: python -m pytest tests -q -> 41 failed, 1038 passed, 88 subtests in 112s. The 41 are the environment, not this change: the identical 41 fail on a clean 'git archive HEAD' export (37 are AppTest.from_file resolving 'app.py' against the test file on Streamlit 1.63, 4 are AppTest refusing to click the disabled delete-commit button). New tests/test_styles.py: 8 passed, renders the stylesheet in both appearances. Live evidence read read-only throughout: Postgres (mdcs_books, mdcs_pages), R2 listing, Render logs and env-var names, modal app/container/secret list and Function.get_current_stats().
- **Open / next:** Owner: lift the Modal spend limit (dashboard, workspace billing/usage). Until then every spawn is refused and the book keeps counting nothing. Not fixed in code: a refused spawn is not recorded on the book (EL-115) — _absorb_late_arrivals and the missing-pages notice set 'inspecting' first and turn the exception into a transient st.warning, so the dashboard cannot say why. The styles change and its test are uncommitted and undeployed, and could not be looked at in a browser: the Playwright Chromium download does not complete in this sandbox, so the fix is verified against the frontend bundle and by unit test, not by eye. EL-117 (41 tests failing on Streamlit 1.63) is open. I touched none of the files another window is holding (mdcs/cloud/uploader.py, tests/test_cloud_uploader.py).
- **Records updated:** ERROR_LEARNING: EL-115 (a pipeline whose only engine is a spawn it is no longer allowed to make), EL-116 (a CSS rule can be valid, specific, !important — and match nothing), EL-117 (the suite does not survive the Streamlit the deployment installs); last-reviewed line. BUILD_STATUS: new section 'The pipeline that stopped because the bill did (2026-09-11)', baton row 15 (owner-blocked), last-verified line. New file tests/test_styles.py; mdcs/styles.py changed.

## S-042 — 2026-09-03 06:23 GMT — Claude — session-end

- **Repository:** `main` at `a22c4ca` ("Record the resumable upload going live [skip render]"), working tree 13 modified, 16 untracked
- **Done:**
  - Owner direction (05:38 GMT): the finished page must look like its photograph — same space, same type size, same emphasis, nothing invented. Built it. (1) Fonts: Liberation Serif 2.1.5 vendored under assets/fonts (four faces + licence), first candidate everywhere, registered as a family so <b>/<i> resolve to real faces; metric-identical to Times, full Ghanaian/IPA/combining coverage (EL-112). (2) Roman folios: continuity.printed_folio parses roman and arabic with numeral kind and printed text; printed_page_number stays arabic-only for sequencing; _apply_numbering keeps the two as separate sequences, prints roman folios as read (lower case unless all capital), estimates unnumbered front-matter sheets as 'vi?' (EL-113). (3) Schema and prompt: EmphasisSpan list on every block kind, alignment on paragraphs and set-off passages, page_number_position on the extraction; LayoutBlock gains optional alignment and emphasis (old readings validate); emphasised_runs() styles spans that still match and drops those that do not; prompt v7 asks for them and for boxes tight to the ink. (4) mdcs/page_facsimile.py: book metrics from the readers' boxes (word-weighted median body size and leading, text block from median extents, 4:3 page), per-page anchored placement scaled by the page's own text width, headings sized by width when ≥12 characters, set-off passages at body size, alignment from reader or box, flush snap under 5% of the measure, squeeze steps (gaps, leading 0.94/0.9/0.88, size 0.96/0.92) before any run-on. (5) complete_book_export.py rewritten on the plan: FacsimilePage flowable draws blocks at planned positions with an overprint guard, furniture is only the page's own running header and folio at its printed position, no title running heads, no drop folios, no forced recto openings; Word edition follows the same plan with exact leading, indents, runs and header/footer slots; studio export cache key bumped to facsimile-v3.
  - Research (Agent Reach, background agent): report kept at docs/FACSIMILE_RESEARCH.md — confirms Liberation Serif over STIX Two (missing capitals Ɔ Ɖ Ƒ Ɣ Ɲ), reportlab family registration and drawOn's lack of clipping (guarded), size-from-width and book-median approach, leading-then-size squeeze order (BabelDOC), no open-source facsimile e-book tool exists.
- **Verified:** .venv/bin/python -m pytest tests -q -p no:warnings -> 1068 passed, 75 subtests in 39.72s (new: FacsimilePageTests ×4 via pymupdf and docx XML, roman folio tests in test_continuity and test_complete_book, emphasis/alignment round trip in test_layout). Real pilot c855c530 read from Postgres (read-only) and built locally: PDF 0.3 s, 45 planned pages, 48 PDF pages (generated contents spans four), no photographed page ran on, two squeezed; pages v–viii rasterised and compared with the photographs. Word file opens in textutil, 45 sections, 6.75×9 in. pyflakes clean on the five changed modules.
- **Open / next:** Nothing committed or deployed; owner did not ask. Deploy-ready as a whole only with the S-033 window's upload work (its files untouched here). After deployment: export the pilot from the cloud page and compare page vii; italics/bold appear only on pages read under prompt v7 — the pilot's 49 pages need a re-read (~4¢/page) to carry emphasis; watch the reader labelling a continuation's first line as a running header (page 8), now printed at the head rather than dropped; photo aspect assumed 4:3 in the cloud path.
- **Records updated:** ERROR_LEARNING: EL-112, EL-113, EL-114; last-reviewed line. BUILD_STATUS: baton row 14, section 'The page that did not look like its photograph (2026-09-03)', last-verified line. docs/FACSIMILE_RESEARCH.md added. Memory: ebook-facsimile-direction.

## S-041 — 2026-09-03 06:11 GMT — Claude — session-end

- **Repository:** `main` at `7dc7ab1` ("Finish an interrupted upload in place, and survive the outage that interrupts it"), working tree 13 modified, 15 untracked
- **Done:**
  - Owner: 'deploy'. Committed 7dc7ab1 — the cloud-pipeline work of this window and the S-028 Codex window (uploader.py, ingest.py, db.py, objects.py, tasks.py, progress_view.py, cloud_pipeline.py, Dockerfile, config.toml, the cloud tests and fakes, the three records with every window's entries). Left out on purpose: mdcs/complete_book_export.py (Codex's quarter-inch inset, unrelated), assets/fonts/Liberation* (the S-036 facsimile window's half-done work), render.yaml and the static site, the owner's screenshots. Verified the exact staged tree from a git-archive export before committing: 1039 passed, 29 subtests.
  - Pushed 05:51:51 GMT. Render deploy dep-dacglu6gekts73clvjig for 7dc7ab1: update_in_progress 05:52:26, live 05:52:48 GMT; health 200 in 0.9s, /?app=ebook 200. modal deploy run from the exported committed tree (not the working tree, so the worker carries exactly HEAD's mdcs package): process_page, inspect_book, sweep, read_book created, done 05:52:04 GMT. Worker proven on the new code by modal.Function.from_name('mdcs','sweep').remote() -> {} in 7.3s. modal app logs prints nothing useful from this CLI (empty for --since, stale preemption lines for --tail) — do not rely on it.
- **Verified:** Suite on the committed tree 1039 passed; on the working tree 1060 passed earlier. Render deploys list; curl health; remote sweep call.
- **Open / next:** First real use of Finish this upload is the owner's next action on c855c530 (52 of 731 places stored). Expect: the panel says '52 already there, not sent again', sends 679, then the book re-plans by slot order (photograph 48 at page 49, old 49 at 50, strays at 52/54/55) and reads 679 pages. Remaining risks named to the owner: the reconnect keeping the panel is unobserved (EL-111; the fill mode makes a lost queue cheap to recover); the panel's own outage wait is 30 minutes; presigned URLs expire after 6 hours; the session after 2 hours; reading may fall back to Gemini on some pages (EL-112, another window's open item); Modal preemption lines in the worker log are re-scheduled inputs, not failures. S-031, S-034 and S-038 are machine-written ends belonging to other windows.
- **Records updated:** BUILD_STATUS: rows 13 and 14 marked done and live with the deploy ids and times; the c855c530 paragraph now says live. This entry. Committing the records as a docs-only [skip render] commit.

## S-040 — 2026-09-03 06:09 GMT — Claude — session-end

- **Repository:** `main` at `7dc7ab1` ("Finish an interrupted upload in place, and survive the outage that interrupts it"), working tree 13 modified, 15 untracked
- **Done:**
  - Owner direction (05:47 GMT): comment Anthropic out so the chain is OpenAI then Gemini. Done: render.yaml (ANTHROPIC_API_KEY commented with a restore note, MDCS_VLM_FALLBACK_PROVIDERS=gemini), .env (key commented, list added; locally select_vlm_provider -> openai, fallbacks ('gemini',), claude not configured), README example, and the live Render service through the API (MDCS_VLM_FALLBACK_PROVIDERS=gemini set, ANTHROPIC_API_KEY deleted; 19 env vars remain). No Render deploy was triggered by the change, so the running instance (7dc7ab1, live since 05:51:52) keeps the old values until the next deploy; only the 'On this server' reading path reads them.
  - NOT done — the Modal worker secret mdcs-secrets, where cloud pages are read. Verified by hash from inside Modal that the worker's values equal .env except GEMINI_API_KEY (the worker's is the proven one), then tried a rewrite from the worker's own values (--from-json, --force) and a one-key modal.Secret.update; the auto-mode sandbox blocked both. The owner must add MDCS_VLM_FALLBACK_PROVIDERS=gemini in the Modal dashboard (and may delete ANTHROPIC_API_KEY). Modal's changelog says a secret update reaches containers started after it; modal deploy is the belt-and-braces. Until then every fallback on the worker pays a failed Claude call first.
  - Noticed while working: the S-037 window committed and pushed 7dc7ab1 (it absorbed my EL-112 and BUILD_STATUS edits), Render deployed it at 05:51:52, and Modal v4 was deployed at 05:52. The S-036 facsimile work is still uncommitted in the tree. I touched none of those files.
- **Verified:** MDCS_LOAD_DOTENV=1 python -c 'load .env; select_vlm_provider(); select_vlm_fallback_providers()' -> openai, ('gemini',); tests/test_vlm_fallback.py + tests/test_vlm.py -> 40 passed, 2 subtests; Render API: env keys listed (names only), MDCS_VLM_FALLBACK_PROVIDERS=gemini, deploys list unchanged, /_stcore/health 200; modal app history -> v4 at 05:52 GMT.
- **Open / next:** Owner: add MDCS_VLM_FALLBACK_PROVIDERS=gemini to mdcs-secrets in the Modal dashboard; optionally delete ANTHROPIC_API_KEY there; optionally Manual Deploy on Render to apply the env change now. Uncommitted: render.yaml, README.md (mine) plus the S-036 window's facsimile files. Fix still wanted: record the primary's failure reason on a fallback (EL-112).
- **Records updated:** ERROR_LEARNING: dated update inside EL-112. BUILD_STATUS: the Gemini paragraph of the 731-file section names what is done and the owner's pending step. Memory: vlm-provider-chain, MEMORY.md index.

## S-039 — 2026-09-03 06:09 GMT — Claude — session-end

- **Repository:** `main` at `7dc7ab1` ("Finish an interrupted upload in place, and survive the outage that interrupts it"), working tree 12 modified, 15 untracked
- **Done:**
  - Owner re-pasted the 22:43 GMT console and asked why the app broke and whether it will again. Placed the 502s with Render's HTTP metrics (api.render.com /v1/metrics/http-requests, aggregateBy=statusCode, key from ~/.render/cli.yaml, not printed): fifteen 502s all in the minute 21:05 GMT on 2026-09-02, the switchover of the 009d42b deploy, and none after — so the console's 502s were a deploy the owner's open tab sat through, ninety minutes before the upload, not the outage and not the owner's link. Correction for EL-110/EL-111/BUILD_STATUS: Render keeps no per-request log for this service (zero request-type lines on the whole day), so 'no 5xx in its request log' was an inference from an empty log; the metrics are the evidence. The instance did run without restart: the app log between 21:04 and 23:30 holds only three deprecation lines at 22:43:13 when the panel mounted.
  - Unexplained: Render's metrics show 200s during the twelve-minute gap (22:50 six, 22:52 two, 22:53 eight, 22:54 two, 22:59 and 23:00 two each) while the browser's health checks timed out. No hook, script or worker calls the live URL (grepped), so some client reached Render while the panel's line was dead — another tab or device, or a flaky rather than dead line. Not pursued; the owner asked for the answer.
- **Verified:** curl mdcs.onrender.com/_stcore/health -> 200 in 0.3-0.6s x3 at 04:59 GMT; Render deploy list: 7dc7ab1 live (dep-dacglu6gekts73clvjig, 05:51:52 -> 05:52:48 GMT), deployed by another window; .venv pytest at 05:00 -> 1049 passed, 75 subtests, 43s on the tree as it then stood
- **Open / next:** Whether the Modal worker was redeployed for 7dc7ab1 (S-037: inspection and reading run there) is unverified from this window. The records' 'request log' sentences in EL-110, EL-111 and the BUILD_STATUS incident table still say the 502s were the owner's link; whoever holds those files next should replace that with the metrics finding above. Nothing edited in the repository by this window.
- **Records updated:** none — another window is editing the three records; correction recorded here for them

## S-038 — 2026-09-03 05:49 GMT — Claude — session-end

- **Repository:** `main` at `fc8d533` ("Record the corrections and deletion going live [skip render]"), working tree 21 modified, 14 untracked
- **Done:**
  - Written automatically when the window ended, because the repository moved and no entry described it. Nobody has read this work back; treat every line below as a pointer, not an account.
  - Uncommitted when the window ended: assets/fonts/LICENSE-Liberation.txt, assets/fonts/LiberationSerif-BoldItalic.ttf, assets/fonts/LiberationSerif-Italic.ttf, assets/fonts/LiberationSerif-Bold.ttf, assets/fonts/LiberationSerif-Regular.ttf, docs/SESSION_LOG.md, docs/BUILD_STATUS.md, docs/ERROR_LEARNING.md (+27 more)
- **Open / next:** Reconstruct what this was: `python3 scripts/mdcs_session_log.py sweep`, then replace this entry's account with a real one.
- **Records updated:** none — machine-written, records untouched

## S-037 — 2026-09-03 05:46 GMT — Claude — session-end

- **Repository:** `main` at `fc8d533` ("Record the corrections and deletion going live [skip render]"), working tree 21 modified, 9 untracked
- **Done:**
  - S-033's work, finished: an interrupted upload can be completed in place. ingest.open_upload_destinations(fill=True) mints slots from zero and carries stored (slot -> size, from the bucket) and expected (the original selection, from the markers). The panel in fill mode puts each file at its position in the sorted set, skips the stored places and says '52 already there, not sent again', refuses a set of the wrong count (the remainder alone would land on the opening pages) and a set whose file at a stored place differs in size, and writes done alone when nothing is missing. inspect_uploads numbers pages by slot order and moves existing pages (readings, corrections, pictures intact) with db.renumber_pages (park at the negative, then place, one transaction); a page moves only when no worker holds a page by number, otherwise the old append. objects.page_image_key takes a token and tasks.process_page passes one, so a moved page's picture cannot be overwritten by a later reading under its old number. cloud_pipeline: a partial finished book offers 'Finish this upload' (the S-028 caption advising deletion is gone), the fill panel is drawn while filling, and an awaiting book whose upload stopped also gets the fill payload.
  - Other windows meanwhile: S-035 (Gemini pages, EL-112, book now 52 pages after the strays were folded in at 05:30) and S-036 (facsimile edition, export files). Neither touched my files; I touched none of theirs. S-031 and S-034 are machine-written ends that are not this window's; left for their owners.
- **Verified:** .venv/bin/python -m pytest tests -q -p no:warnings -> 1060 passed, 75 subtests in 44.97s. New: LateArrivalTests (a lower slot arriving late takes its place and moves the read page after it with text and image_key intact; nothing moves from under a running worker; the fill payload names stored {0:3, 2:5} and expected 4), RenumberingTests in test_cloud_db.py (two executemany on one committed connection: park (-page_number) then place), four PanelRunTests in node (only the missing places are sent to slot-1/slot-3 and done says 4 of 4; the remainder alone sends nothing; a size mismatch sends nothing and names place 3 / c.jpg; an all-there set writes done only), a page test (a partial terminal book offers Finish and not Add more; the press mints a fill payload with expected 4 and stored [0, 1]). test_cloud_tasks adjusted for the tokened image key.
- **Open / next:** Nothing committed or deployed; the owner did not ask. Deploying this needs Render AND modal deploy (inspection and reading run in the worker). First real use is the owner's sourcebook: open it, press Finish this upload, choose all 731 files; expect 679 sent, then re-planning: photograph 48 at page 49, old 49 at 50, strays at 52/54/55; then 679 pages read (~25 dollars). Unobserved in a browser: the fill panel against R2, and the reconnect keeping the panel (EL-111). The other windows' work (facsimile export, provider-fallback recording) is in the same tree and must be green before any deploy.
- **Records updated:** ERROR_LEARNING: EL-113 (finishing an upload in place; resolved in code). BUILD_STATUS: baton row 14; the c855c530 paragraph replaced with the finish-in-place path (S-035's superseded note absorbed). This entry.

## S-036 — 2026-09-03 05:42 GMT — Claude — checkpoint

- **Repository:** `main` at `fc8d533` ("Record the corrections and deletion going live [skip render]"), working tree 21 modified, 9 untracked
- **Done:**
  - Owner direction (05:38 GMT): the output pages must look the same as the photographs — same space, same font size, same emphasis; what is on the page stays as it is. That is a facsimile edition, not a re-typeset trade book. Building: (1) vendor Liberation Serif (Times metrics, full Ghanaian coverage) ahead of DejaVu; (2) parse roman folios and print the folio as printed; (3) an allowlisted inline-run schema (bold/italic runs whose concatenation must equal the block text, else ignored) plus block alignment in LayoutBlock and the extraction prompt; (4) exporters that place each block by its bounding box (anchored flow, overlap-free), size the body face from the boxes, align from the boxes and roles, and carry only the page's own running header and printed folio — no invented running heads, no renumbering, no drop folios.
  - HOLDING: assets/fonts/, mdcs/complete_book_export.py, mdcs/complete_book.py, mdcs/continuity.py, mdcs/layout.py, mdcs/vlm.py, mdcs/exporters.py, tests/test_complete_book.py and the layout/continuity/vlm tests. Not touching the S-033 window's files (ingest.py, db.py, uploader.py, cloud_pipeline.py, cloud_fakes.py). Codex and the S-033 window: re-read before writing any of mine.
- **Open / next:** Building now; nothing committed.
- **Records updated:** none yet

## S-035 — 2026-09-03 05:40 GMT — Claude — session-end

- **Repository:** `main` at `fc8d533` ("Record the corrections and deletion going live [skip render]"), working tree 17 modified, 9 untracked
- **Done:**
  - Owner asked why pages of the sourcebook (book c855c530, now 52 pages) were read by Gemini instead of OpenAI when the OpenAI account is well funded. Answered from evidence: only pages 6 and 48 (files 0005, 0047) are Gemini; the other 50, including the three strays read at 05:30 GMT today, are openai/gpt-5.6-terra. Both Gemini pages have attempts=1 and error null, read at 22:53-22:54 GMT on 2026-09-02 inside the 49-page fan-out. Not credit and not a rate limit: a one-word probe of the OpenAI account answered 200 with 5,000 req/min and 2,000,000 tokens/min of headroom, and an empty balance would have failed every page. The fallback chain on the Modal worker is openai -> claude -> gemini (secret holds all three keys, no MDCS_VLM_FALLBACK_PROVIDERS). Claude is a dead leg: with the worker's own key, from inside Modal, a one-word request answers 400 'credit balance is too low'; Gemini answers 200. Why OpenAI failed on those two pages is unrecoverable: process_manuscript_vlm discards the primary's error when a fallback succeeds, tasks.py writes error only when all providers fail, the worker prints nothing, and the Modal log holds only container preemptions (12:04, 16:51, 20:09, 20:45 GMT on 09-02, all before this book). Not a timeout (300 s allowed; pages finished in 74 s and 53 s including Gemini). No manuscript text was sent anywhere; the probes carried one non-manuscript sentence.
  - Found the S-032/S-033 window working concurrently on the PDF page-vii question and the owner's 05:05 direction to continue the book rather than delete it (fill mode: db.page_positions/renumber_pages, cloud_fakes.py are in the tree). S-034 is that window's machine-written end; its account is theirs to replace. I touched none of its files. Marked the 'delete c855c530' advice in BUILD_STATUS as superseded by that direction.
- **Verified:** Read-only SELECTs on mdcs_books/mdcs_pages via psycopg with MDCS_DATABASE_URL; modal app logs mdcs --tail 3000 --timestamps; modal run of two scratch probes with the mdcs-secrets secret (key names only; provider status codes and error text only); requests.post to OpenAI /v1/responses reading x-ratelimit-* headers (18 tokens). No code changed; no tests needed beyond tests/test_session_log.py for this entry.
- **Open / next:** Fix wanted, not started (owner did not ask for a change): record the primary's failure reason on the page row and print one line per fallback in the worker; either fund Anthropic or set MDCS_VLM_FALLBACK_PROVIDERS=gemini in mdcs-secrets so a fallback does not pay a dead Claude call first; optionally re-read pages 6 and 48 on OpenAI for EL-095's structural parity. Nothing committed or deployed. The tree also holds the S-028 Codex work, the S-030 panel work, and the S-033 fill-mode work, all uncommitted.
- **Records updated:** ERROR_LEARNING: EL-112 (fallback erases the primary's reason; Claude leg dead). BUILD_STATUS: the 731-file section now says 52 pages, names the two Gemini pages, and marks the delete advice superseded. Memory: vlm-provider-chain and claude-provider-config updated with the live provider status.

## S-034 — 2026-09-03 05:39 GMT — Claude — session-end

- **Repository:** `main` at `fc8d533` ("Record the corrections and deletion going live [skip render]"), working tree 17 modified, 9 untracked
- **Done:**
  - Written automatically when the window ended, because the repository moved and no entry described it. Nobody has read this work back; treat every line below as a pointer, not an account.
  - Uncommitted when the window ended: docs/ERROR_LEARNING.md, tests/cloud_fakes.py, mdcs/cloud/db.py, docs/SESSION_LOG.md, Screenshot 2026-09-03 at 05.19.07.png, Screenshot 2026-09-03 at 05.18.46.png, docs/BUILD_STATUS.md, tests/test_cloud_uploader.py (+18 more)
- **Open / next:** Reconstruct what this was: `python3 scripts/mdcs_session_log.py sweep`, then replace this entry's account with a real one.
- **Records updated:** none — machine-written, records untouched

## S-033 — 2026-09-03 05:34 GMT — Claude — checkpoint

- **Repository:** `main` at `fc8d533` ("Record the corrections and deletion going live [skip render]"), working tree 15 modified, 9 untracked
- **Done:**
  - Owner direction (05:05 GMT): continue the interrupted book rather than delete it. Re-choose the whole set from the beginning; the app must tell which files are already in storage and not send those again; send only what is missing, to its own place; end with one full book and no duplicated pages.
  - HOLDING for that: mdcs/cloud/ingest.py (open_upload_destinations gains a fill mode carrying the stored slots and their sizes; inspect_uploads numbers pages by slot order and renumbers existing rows when a lower slot arrives late), mdcs/cloud/db.py (renumber_pages, two-phase), mdcs/cloud/uploader.py (fill mode: skip stored places, verify the chosen set by count and size, send the missing to their numbered places), mdcs/pages/cloud_pipeline.py (a partial finished book offers 'Finish this upload' instead of advising deletion — this changes the S-028 window's _render_incomplete_finished_book), tests/cloud_fakes.py and the matching tests. Codex: re-read before writing any of these.
- **Open / next:** Building now; nothing committed.
- **Records updated:** none yet

## S-032 — 2026-09-03 05:32 GMT — Claude — checkpoint

- **Repository:** `main` at `fc8d533` ("Record the corrections and deletion going live [skip render]"), working tree 15 modified, 9 untracked
- **Done:**
  - Owner asked why the finished PDF of page vii (book c855c530, page 6) looks nothing like the photograph. Diagnosed from the screenshots, the export code and a read-only look at Postgres; nothing edited yet. Five causes: (1) Render has no Times New Roman, so the PDF falls to DejaVu Serif, which measures 27.9% wider — page 6's 346 words take 32 lines in Times (fits the 6×9 block with 0.7in spare) and 41 in DejaVu (8.48in into a 7.35in block), so one photographed page spills onto two PDF pages, both carrying the same folio, and every later page's recto/verso parity flips. Local proofs never showed this because macOS has Times. (2) continuity._PAGE_NUMBER_PATTERN is \d+ only, so the roman folios the reader did read ('V','vi','vii'…, 44 of 49 pages) are discarded and _apply_numbering counts the front matter from the title page, printing 'v' on the page printed 'vii' with no '?' marker. (3) The verso running head is centred at its natural width with 0.8pt letterspacing and never fitted: this 66-character title is ~422pt on a 432pt page, and the folio drawn at the left margin lands on top of it ('GYANDOHvAND' — the v is the folio). (4) Page 6 was read by the Gemini fallback (2 of 49 pages), which labelled the centred heading 'NOTE FROM THE EDITORS' and the right-aligned signature 'K.K. / S.O.G. Jr.' as special_passage/other; the export sets every special passage italic and left-indented, so the heading became an italic indented line and the signature lost its right alignment — the blocks' bounding boxes (x=0.34 w=0.28 centred; x=0.74 at the right margin) carry the evidence to set them properly. (5) Italics for case names are never captured: the extraction prompt says text fields are plain text only, so no reader can return emphasis.
  - Font evaluation in scratch: Liberation Serif 2.1.5 (OFL, TTF, regular/bold/italic/bold-italic) measures 100.0% of Times New Roman and covers ɛ ɔ ŋ ɖ ƒ ɣ ɲ ʃ ʒ ʔ and the combining tones; DejaVu Serif is the only face Render has today. Recommendation: vendor Liberation Serif under assets/fonts ahead of DejaVu.
- **Verified:** Read-only SELECTs against the pipeline database via mdcs.cloud.db.connection(); reportlab simpleSplit line counts on page 6's own text; no manuscript text sent anywhere.
- **Open / next:** Awaiting the owner's decisions: (a) fit each photographed page to one e-book page (Liberation Serif + tighter leading) versus honest reflow; (b) whether to add an emphasis field to the reading schema, which means re-reading pages to recover italics. Fixes 2, 3 and 4 are unambiguous and ready to make on go-ahead. Nothing committed or deployed.
- **Records updated:** none yet; EL entries and a BUILD_STATUS baton row will follow the fix

## S-031 — 2026-09-03 05:19 GMT — Claude — session-end

- **Repository:** `main` at `fc8d533` ("Record the corrections and deletion going live [skip render]"), working tree 15 modified, 9 untracked
- **Done:**
  - Written automatically when the window ended, because the repository moved and no entry described it. Nobody has read this work back; treat every line below as a pointer, not an account.
  - Uncommitted when the window ended: Screenshot 2026-09-03 at 05.19.07.png, Screenshot 2026-09-03 at 05.18.46.png, docs/SESSION_LOG.md, docs/BUILD_STATUS.md, docs/ERROR_LEARNING.md, tests/test_cloud_uploader.py, tests/test_cloud_ingest.py, mdcs/cloud/uploader.py (+16 more)
- **Open / next:** Reconstruct what this was: `python3 scripts/mdcs_session_log.py sweep`, then replace this entry's account with a real one.
- **Records updated:** none — machine-written, records untouched

## S-030 — 2026-09-03 04:58 GMT — Claude — session-end

- **Repository:** `main` at `fc8d533` ("Record the corrections and deletion going live [skip render]"), working tree 15 modified, 7 untracked
- **Done:**
  - Owner's question answered from evidence, not the log: the 731-file upload of 2026-09-02 22:43 GMT stalled at 22:48:10 when the owner's own link died for twelve minutes (both the R2 heartbeat PUT and Render's health check timed out in the console; Render never restarted and served no 5xx). Four transfers hung at 100/95/13/83% with no stall detection, the heartbeat went stale past 150s, the settle timer ran out at 180s, the sweep planned and read the 49 files present (complete 22:56:45), and when the line returned at 23:00 the tab's reconnect landed in a fresh Streamlit session (disconnectedSessionTTL default 120s), tearing off the panel and its 682 queued files. The 502s at the top of the console were before the upload began, on the owner's link.
  - Panel (mdcs/cloud/uploader.py, merged onto the S-028 Codex window's retrySlots version): a 60s no-progress watchdog abandons and resends a hung transfer; a status-0 failure is probed with a heartbeat and, if the line is down, all workers share one wait of up to 30 minutes (15s polls) that spends no retry; marker writes carry a 20s timeout and never overlap; the done marker is carried across an outage; the panel says 'connection lost · waiting for it to return'. Deployment: --server.disconnectedSessionTTL=7200 in the Dockerfile CMD and .streamlit/config.toml; Streamlit 1.60 reconnects to the existing session by id (starlette_websocket._parse_subprotocols).
  - Backed out my own server-side hold (UPLOAD_PAUSED_SECONDS / UploadActivity.unfinished / 'went quiet' wording) — the Codex window's rule (upload_selection_complete: never plan until slots 0..expected-1 exist; a partial finished book hides exports; a failed file keeps its slot) made it unreachable and my wording false. Its writes to ingest.py, progress_view.py, cloud_pipeline.py, complete_book_export.py and tests are in the tree untouched by me; they overwrote my ingest.py edits before I removed them, which is what I wanted. EL-109 is left for that window to write.
  - Replaced S-027's machine-written account (fc8d533 was docs only: the S-026 entry and baton row 12).
- **Verified:** .venv/bin/python -m pytest tests -q -p no:warnings -> 1049 passed, 75 subtests in 39.82s (both windows' tests; 5 new node-run panel tests of mine: a hung transfer is resent, an outage spends no retry, constants pinned, figures reach the script). Streamlit accepts server.disconnectedSessionTTL=7200. Live service: /_stcore/health 200 in 0.3s at 04:30 GMT; Render deploys list shows 009d42b still live (dep-dac8u361egvs738jtsm0), no deploy since.
- **Open / next:** Nothing committed or deployed; the owner did not ask for either this session. The tree is deploy-ready as a whole only once the Codex window's work is also finished and green — it was at 1049 green at 04:56. Recovery for the owner's book c855c530 (49 pages, photograph 48 missing, 51/53/54 stray): once deployed, delete it and send all 731 into a new book; leave the tab open through a dropout. Unobserved: whether the reconnected session keeps the iframe's file list (EL-111's next check); if not, an uploader in its own window is the remaining design. Step 7 remains the live line of work. The static site and render.yaml remain uncommitted; the owner's screenshot PNG in the repo root is theirs.
- **Records updated:** ERROR_LEARNING: EL-110 (stall watchdog and outage wait; resolved in code), EL-111 (session TTL; mitigated, reconnect unobserved), last-reviewed 2026-09-03. BUILD_STATUS: baton row 13, a dated section 'The 731-file upload, and what stopped it' with the timeline and the owner's recovery path, last-verified 2026-09-03. SESSION_LOG: S-027 rewritten, S-029 checkpoint, this entry.

## S-029 — 2026-09-03 04:53 GMT — Claude — checkpoint

- **Repository:** `main` at `fc8d533` ("Record the corrections and deletion going live [skip render]"), working tree 13 modified, 7 untracked
- **Done:**
  - Owner reported the 731-file upload stalling for ten minutes and the book declaring itself done at 49 pages (screenshot 22:48 GMT). Reconstructed from R2 timestamps, the .active marker (expected 731, stored 50, failed 2 at 23:01:52), Postgres (49 pages, complete 22:56:45) and Render logs (no restart; the 502s were the owner's own link): fifty files landed by 22:48:10, the link stalled twelve minutes, the heartbeat went stale past its 150s grace, the 180s settle timer ran out, and the sweep planned and read the 49. Four transfers hung at 100/95/13/83% because file requests have no stall detection, and the three retries were spent in seconds. The page then reconnected into a fresh session (server.disconnectedSessionTTL defaults to 120s), which tore the panel and its 682 queued files away.
  - Found S-028's Codex window editing the same fault concurrently (uploader.py 04:44, ingest.py, cloud_pipeline.py, progress_view.py, complete_book_export.py and their tests). Its rule — never plan until every numbered slot of the announced selection exists, hide exports of a partial book, keep a failed file's slot — makes my thirty-minute paused hold unreachable, so I am backing my server-side changes out (UPLOAD_PAUSED_SECONDS, UploadActivity.unfinished, the paused wording) and keeping only what complements it.
  - HOLDING: mdcs/cloud/uploader.py (attemptSend/send/mark/heartbeat/done-marker: a 60s no-progress watchdog that abandons and resends a hung transfer, an outage wait shared by all workers that probes with the heartbeat and does not spend the retry budget, marker writes with a timeout and no overlap); Dockerfile and .streamlit/config.toml (server.disconnectedSessionTTL=7200); tests/test_cloud_uploader.py PanelRunTests additions. Codex: please do not rewrite uploader.py from a stale buffer; re-read it first. EL-109 is left to Codex; my ledger entries will be EL-110 and EL-111.
- **Open / next:** Merge my panel changes onto Codex's current uploader.py, run the suite, write EL-110/EL-111, BUILD_STATUS baton row, replace S-027's machine account. Nothing committed or deployed.
- **Records updated:** none yet

## S-028 — 2026-09-03 04:38 GMT — Codex — reconnect

- **Repository:** `main` at `fc8d533` ("Record the corrections and deletion going live [skip render]"), working tree 2 modified, 7 untracked
- **Done:** Before the break, diagnosed the 700-file incident with count-only live evidence: 82 source objects reached R2, 45 were planned, 37 were recoverable late arrivals, and—using the owner's selected count—618 never left the browser. Audited the pending heartbeat/additive-inspection/font/export fixes without exposing manuscript content or credentials.
- **Verified:** .venv/bin/python -m pytest tests -q -> 841 passed, 5 warnings, 70 subtests in 37.25s on the then-current shared tree; the affected 45-page book built a 153465-byte DOCX and 224662-byte PDF with no export errors; local Streamlit health returned ok and /?app=ebook returned 200.
- **Open / next:** Repository advanced from e9b1319 to fc8d533 while this window was away. Re-audit the landed commits and live services before deciding whether any part of the original upload/export request remains. Do not touch the recently created Screenshot file or the held-back static-site work identified by S-026/S-027.
- **Records updated:** Before the break, appended EL-097 for premature upload settling and EL-098 for Unicode export failure isolation; later sessions have since changed and deployed the repository, so their current records are authoritative.

## S-027 — 2026-09-02 22:52 GMT — Claude — session-end

- **Repository:** `main` at `fc8d533` ("Record the corrections and deletion going live [skip render]"), working tree 1 modified, 6 untracked
- **Done:**
  - Account reconstructed on 2026-09-03 by the S-030 window from `git show fc8d533`; the hook had written a machine entry because the commit landed after S-026 was written. fc8d533 is docs only: the S-026 entry itself and BUILD_STATUS baton row 12 saying 9997a68 and 009d42b were live on Render (deploy dep-dac8u361egvs738jtsm0, 21:04 GMT, health 200). Nothing else happened in that window after S-026.
  - The uncommitted paths the hook listed were the held-back static site (S-018) and render.yaml, unchanged since S-024.
- **Open / next:** As S-026: first real use of deletion and correction on a live book; step 7; the static site and render.yaml uncommitted.
- **Records updated:** none beyond what fc8d533 committed.

## S-026 — 2026-09-02 22:15 GMT — Claude — session-end

- **Repository:** `main` at `009d42b` ("Make the handoff survive the window that writes it"), working tree 3 modified, 6 untracked
- **Done:**
  - Committed and deployed. 9997a68: book deletion, page correction, the export readability fixes, EL-106/107/108, and the three records (which also carry S-019, S-020, EL-105 and baton row 11 from another window, committed as theirs). 009d42b: the S-020 window's finished session-log tooling — scripts/mdcs_session_log.py, tests/test_session_log.py, the SessionEnd hook, AGENTS.md, .gitignore — unchanged, so the deployed tree matches the working tree except for the static site.
  - Left uncommitted on purpose: render.yaml (adds a second Render service — an external action nobody asked for), site/, site_src/, docs/WEBSITE.md, scripts/build_site.py, scripts/make_site_images.py, tests/test_site.py. The static site is still held back by its owner (S-018).
- **Verified:**
  - git push origin main at 21:03 GMT; Render deploy dep-dac8u361egvs738jtsm0 for 009d42b build_in_progress 21:03:08, live 21:04:09 GMT; f988b85 deactivated
  - curl https://mdcs.onrender.com/_stcore/health -> 200 in 1.3s then 3.6s; /?app=ebook -> 200 text/html
  - No modal deploy: the worker (tasks.py, ingest.py, modal_app.py) is untouched and the db.py functions it calls are unchanged
- **Open / next:**
  - First real use of both features is still ahead: delete a throwaway book and confirm the R2 listing under books/<id>/ is empty; correct one page of a finished book and prepare the files again. On the first draw of the pipeline page after this deploy the app adds the three correction columns — a warning naming schema.sql means it could not.
  - Step 7, the 700-page run, remains unblocked and unattempted. The static site and render.yaml remain uncommitted.
- **Records updated:** BUILD_STATUS baton row 12 -> done and live, with the deploy id and times. This entry.

## S-025 — 2026-09-02 22:14 GMT — Claude — session-end

- **Repository:** `main` at `009d42b` ("Make the handoff survive the window that writes it"), working tree 1 modified, 6 untracked
- **Done:**
  - Written automatically when the window ended, because the repository moved and no entry described it. Nobody has read this work back; treat every line below as a pointer, not an account.
  - Commits nobody logged: 009d42b Make the handoff survive the window that writes it; 9997a68 Let a person delete a cloud book, correct its pages, and read the result as a book
  - Uncommitted when the window ended: tests/test_site.py, site_src/, site/, scripts/make_site_images.py, scripts/build_site.py, docs/WEBSITE.md, render.yaml
- **Open / next:** Reconstruct what this was: `python3 scripts/mdcs_session_log.py sweep`, then replace this entry's account with a real one.
- **Records updated:** none — machine-written, records untouched

## S-024 — 2026-09-02 21:03 GMT — Claude — checkpoint

- **Repository:** `main` at `f988b85` ("A fault in the sign-in must not widen what a visitor can see"), working tree 25 modified, 9 untracked
- **Done:**
  - Owner: 'commit and deploy; do all the fixes you find; make sure the books are formatted well and good to read'. Built an eight-page sample book through the cloud adapter (title, contents, chapter openings, an unclear span, a set-off passage, footnotes, a failed page, a corrected page), rendered every PDF page to PNG and looked at each.
  - Fixed what the pages showed: a chapter label line and its title line listed as two contents entries at the same page (now one entry, 'CHAPTER I · The First Journey', via complete_book.chapter_headings; TocEntry.heading keeps Word's link on the title); the recto running head read CHAPTER I (now the title); the PDF contents was a two-column table with no leaders (now a TocLine flowable with aligned dot leaders and a link per line); footnotes sat under a row of dashes (now a half-point rule); no widow/orphan control (now allowWidows=0/allowOrphans=0); the unread-page placeholder sent cloud readers to the E-Book Studio (now worded for both).
  - Closed EL-107: the clipped folio note did not reproduce under a plugin that saved every PDF and logged font widths, so it is nondeterministic; draw_note now measures the note in the face it is drawn in, shrinks to 6.5 then 6 pt, and wraps upward if still too wide, so no note can reach the page edge. Found EL-108 on the way: reportlab keeps the first font registered under a name (measured), so the export's candidate loop re-checked the first candidate's coverage under every later name; each candidate now has its own font name.
  - Committing my work and, as a separate commit described as theirs, the S-020 window's finished session-log tooling (scripts/mdcs_session_log.py, tests/test_session_log.py, the SessionEnd hook, AGENTS.md, .gitignore) so the deployed tree is not 500 lines behind the working tree. Leaving render.yaml and the static site uncommitted: render.yaml adds a second Render service, which is an external action nobody asked for.
- **Verified:**
  - .venv/bin/python -m pytest tests -q -p no:warnings -> 1024 passed, 75 subtests in 40.34s (7 new ReadableBookTests)
  - Rendered pages checked by eye at 80 dpi: contents with leaders and merged entries; corrected page 4 showing the fixed sentence and a rule above its footnotes; recto head THE FIRST JOURNEY with folio 3; footer note whole on the unread page
- **Open / next:**
  - Deploy in progress: push to main triggers Render (autoDeploy on commit). Verification of the live service follows in the next entry. No modal deploy: the worker imports none of the changed modules' changed functions.
  - Not looked at: the Word edition rendered (no LibreOffice here); justified Twi prose without hyphenation still opens rivers on the narrow measure, and an English dictionary would hyphenate Twi wrongly, so none was added.
- **Records updated:** BUILD_STATUS: baton row 12 extended; a dated paragraph at the top of the export section. ERROR_LEARNING: EL-107 follow-up (Mitigated), new EL-108.

## S-023 — 2026-09-02 20:28 GMT — Claude — session-end

- **Repository:** `main` at `f988b85` ("A fault in the sign-in must not widen what a visitor can see"), working tree 24 modified, 9 untracked
- **Done:**
  - Built both things the owner asked for on the cloud pipeline page. Deletion: every book in 'Books in the pipeline' and the open book's header carry a two-step Delete popover (checkbox arms, a button naming the book commits, re-checked in Python and owner-checked in _remove_book). mdcs/cloud/library.py::remove_book clears the bucket directory books/<id>/ first via a new objects.delete_prefix (1,000 keys per DeleteObjects call, refusals named, non-directory prefixes refused) and deletes the rows second, so a refusing bucket leaves a listed, re-deletable book rather than orphaned photographs. This deletion is not recoverable and the confirmation says so.
  - Corrections: three new nullable columns on mdcs_pages (correction, corrected_text, corrected_at) hold a person's edited reading beside the reader's own, never over it. Once a book is finished the viewer offers 'Correct this page': one text box per block (headings, paragraphs, footnotes, folios), blocks the reader marked unclear labelled so with its note, a checkbox to clear a mark whose text is right, Save / Cancel / 'Use the reader's text again'. library.build_correction applies apply_document_edits, clears needs_review only on changed blocks that no longer carry ⟦unclear⟧, and unclear_count is re-counted so the download warning names what is still unclear. CloudBookStore serves the correction as load_layout_correction/corrected_text so Word and PDF carry it; an uncorrected page still exports gaps as [...], which is the 'download it with the unclear text in there' the owner asked for. A prepared edition is forgotten when a correction is saved.
  - The columns are added by db.ensure_correction_columns() on the page's first draw per process (one alter table ... add column if not exists), with schema.sql carrying the same statement and a test pinning the two together; a refusal is a warning naming schema.sql, not a dead page. DEPLOYMENT.md says so.
  - Found and fixed EL-106 on the way: build_book_draft sent every human_review document through the plain-text guess, which turned footnotes into paragraphs and would have exported a corrected cloud page as empty. The plain-text path is now taken only for the legacy plain-text document (model legacy_plain_text).
  - Left alone and not committed, as before: render.yaml, site/, site_src/, docs/WEBSITE.md, the site build scripts, scripts/mdcs_session_log.py, tests/test_session_log.py, tests/test_site.py, .claude/settings.json, .gitignore, AGENTS.md — another window's work. Nothing committed by this session either; the owner did not ask for a commit or deploy.
- **Verified:**
  - .venv/bin/python -m pytest tests -q -p no:warnings -> 1017 passed, 75 subtests (929 before; 88 new across tests/test_cloud_library.py, test_cloud_db.py, test_cloud_objects.py, test_cloud_store_adapter.py, test_cloud_progress.py, test_cloud_pipeline_page.py, test_complete_book.py)
  - Regression proof for EL-106: CorrectionLayoutTests::test_a_structured_correction_keeps_its_footnote fails on HEAD's condition and passes on the new one
  - A real fault the tests caught before shipping: the first _delete_book relied on st.rerun() raising to stop after a refusal, so with rerun stubbed a refused deletion fell through and deleted the book; restructured as _remove_book with explicit returns
  - Observed, not caused: test_a_continuing_sentence_confirms_an_unclear_folio clips the PDF footer or not depending on run order — fails twice on HEAD's complete_book.py run as a whole file, passes on this session's, passed in both full-suite runs. EL-107
- **Open / next:**
  - Uncommitted and not deployed: mdcs/cloud/{db,objects,progress_view,schema.sql,store_adapter,library}.py, mdcs/pages/cloud_pipeline.py, mdcs/complete_book.py, mdcs/styles.py, tests/cloud_fakes.py and the seven test files, docs/DEPLOYMENT.md. Deploying needs Render only (the Modal worker imports none of the changed modules except db.py, whose worker-side functions are unchanged) — but a modal deploy is harmless.
  - Neither feature has touched the live bucket or database. First real use should be on a throwaway book: delete it and confirm the R2 listing under books/<id>/ is empty; correct one page and prepare the files again. The alter table runs on the first draw of the page after deploy — watch for the warning naming schema.sql.
  - Editing is offered only on a finished book (the panel must have stopped polling). A book still reading shows the text read-only until it completes.
  - Step 7, the 700-page run, is unblocked and still not attempted (baton row 7 corrected to say so).
- **Records updated:** BUILD_STATUS: baton row 12 added, row 7 corrected from 'Blocked on deploying step 9' to unblocked per S-021, library.py added to the module table, two capability rows (Cloud book deletion, Cloud page correction). ERROR_LEARNING: EL-106 (resolved), EL-107 (open); last-reviewed date. DEPLOYMENT.md: the self-applied columns.

## S-022 — 2026-09-02 20:08 GMT — Claude — reconnect

- **Repository:** `main` at `f988b85` ("A fault in the sign-in must not widen what a visitor can see"), working tree 8 modified, 7 untracked
- **Done:** Owner asked for two things on the cloud pipeline page: delete books at will from the 'Books in the pipeline' list, and edit the text read from each page (fix unclear words) or download the book with the unclear marks left in. Before the break this session had only investigated: read cloud_pipeline.py, progress_view.py, db.py, schema.sql, store_adapter.py, tasks.py, objects.py, layout.py (apply_document_edits), complete_book.py (mark_unreadable, build_book_draft's human_review branch), batch_admin.py (the two-step delete pattern) and the cloud tests and fakes. No file was changed.
- **Open / next:** Building now: a per-page correction stored beside the reading (new columns on mdcs_pages, so schema.sql must be re-run on Supabase), an edit mode in the page viewer, a recoverable-by-confirmation delete for books that also clears their objects under books/<id>/, and the correction feeding the Word/PDF export. Unclear spans already export as [...] and stay that way when not corrected.
- **Records updated:** none yet

## S-021 — 2026-09-02 15:07 GMT — Claude — session-end

- **Repository:** `main` at `f988b85` ("A fault in the sign-in must not widen what a visitor can see"), working tree 8 modified, 7 untracked
- **Done:**
  - Committed and deployed the two S-017 fixes that were recorded as done but had never left the working tree: owner scoping in mdcs/pages/cloud_pipeline.py (_owner_id returned None on a missing identity, and db.list_books reads None as 'every book, whoever owns it' — a broken sign-in showed one person another's manuscripts) and the dashboard poll's unconditional re-read in mdcs/cloud/progress_view.py. Commit f988b85.
  - Answered the owner's 'are we live with all the fixes' by checking the services rather than the log: Render live at 679f2a3, Modal app deployed with the sweep task, health 200 — but 971 uncommitted lines, two of them app code. That gap is what f988b85 closes.
  - Confirmed the Modal worker does not import progress_view or pages.cloud_pipeline (mdcs/cloud/modal_app.py imports only tasks, db, ingest), so this deploy needed Render alone and no modal deploy.
- **Verified:**
  - .venv/bin/python -m pytest tests -q -> 929 passed, 5 warnings, 70 subtests in 40.34s
  - Revert proof: with HEAD's progress_view.py and cloud_pipeline.py restored, 3 failed / 105 passed (the two identity tests and the poll-cost test); with the fixes back, 108 passed
  - Render: f988b85 live at 15:05:15 GMT, 679f2a3 deactivated; https://mdcs.onrender.com/_stcore/health -> 200 in 0.64s
- **Open / next:**
  - BUILD_STATUS row 7 still reads 'Blocked on deploying step 9'; steps 9 and 10 are both live, so the 700-page run is unblocked and that row is stale. Another window was editing BUILD_STATUS during this session and may already have corrected it.
  - The browser half of the upload — through the live page at mdcs.onrender.com — is still unexercised (row 6). The owner is about to send 700+ photographs through exactly that path. Driving it with Playwright at ~5 files first would cost minutes against an hour of uplink.
  - Deliberately not committed, and left for the window that owns them: render.yaml, site/, site_src/, docs/WEBSITE.md, the build scripts, scripts/mdcs_session_log.py, .claude/settings.json, .gitignore, AGENTS.md and the three docs.
- **Records updated:** none by this session — ERROR_LEARNING and BUILD_STATUS were being edited by another window and were left untouched

## S-020 — 2026-09-02 14:54 GMT — Claude — session-end

- **Repository:** `main` at `679f2a3` ("Record the clock going live, and the pilot that proved it"), working tree 13 modified, 7 untracked
- **Done:**
  - Connected the windows in the only way they can be: through the record, not through memory. The owner asked whether all our context windows are connected. They are not and cannot be — each window starts empty, and Codex and Claude share nothing but this repository — so the answer was to close the gap in what does carry over.
  - Found the shape of the gap first. The session log was automated in one direction: a SessionStart hook read it at every start and resume, and nothing whatever wrote it. The write was a rule in AGENTS.md addressed to whichever window was still running at the end — which is to say, addressed to exactly the sessions that do not need saving. Commit 6fc29ff had already landed unlogged that morning, and reconstructing it took git show --stat, file timestamps and diffs.
  - Made the log safe for two writers. cmd_append read the whole file, derived the next entry number from what it read, and wrote it back with no lock. S-017 and S-018 were written by two different windows one minute apart; inside one read-modify-write window both would have computed S-017 and the second write would have erased the first entry outright. insert_entry now holds an exclusive flock across the whole read-modify-write and replaces the file by atomic rename, so a crash leaves the previous log rather than half of a new one.
  - Gave the log a write side. A SessionEnd hook runs a new autolog subcommand, which appends a plainly-labelled machine entry only if the repository moved past what the newest entry accounts for. It fired for real when this window was interrupted at 10:48 and wrote S-019 — a pointer, not an account, which this entry now supersedes.
  - Added sweep, which is the archaeology I did by hand at the start of this session as a command: every commit since the newest entry with its file counts, and every uncommitted path with its age, newest first. Also taught brief to name files changed in the last twenty minutes, so a window is told which files another window is still holding before it edits them.
  - Documented all of it where both assistants read: the SESSION_LOG preamble, and a new 'When another window is working too' section in AGENTS.md saying to describe another window's work as theirs rather than claiming it.
- **Verified:**
  - .venv/bin/python -m pytest tests -q -> 929 passed, 5 warnings, 70 subtests in 37.45s; 907 at 679f2a3, so 22 new tests in tests/test_session_log.py
  - Regression proof, lock disabled by hand: test_two_simultaneous_appends_both_survive fails with '2 != 3 : an entry was overwritten', and test_the_lock_is_exclusive fails with it. Both pass with the lock restored
  - python3 scripts/mdcs_session_log.py autolog --dry-run under system python 3.11, as the hook runs it -> a correct S-019 entry, exit 0
  - A test caught a real design fault before it shipped: the first guard compared working-tree file counts against the counts the newest entry recorded, which fires every time because writing an entry dirties the log itself. It now asks whether anything other than the records was touched after the newest entry's timestamp, with a minute of grace for minute-resolution stamps
- **Open / next:**
  - This work is uncommitted. It touches .claude/settings.json, .gitignore, AGENTS.md, docs/SESSION_LOG.md, docs/BUILD_STATUS.md, docs/ERROR_LEARNING.md, scripts/mdcs_session_log.py and tests/test_session_log.py, and nothing else.
  - Not mine, and left alone: mdcs/cloud/progress_view.py, mdcs/pages/cloud_pipeline.py, render.yaml, tests/test_cloud_ingest.py, tests/test_cloud_pipeline_page.py, tests/test_cloud_progress.py, and the untracked site/, site_src/, docs/WEBSITE.md, scripts/build_site.py, scripts/make_site_images.py, tests/test_site.py. Another window wrote those and has not committed them; S-018 names the static site as deliberately held back.
  - The SessionEnd hook covers Claude only. Codex has no hook and runs autolog by hand or writes the entry itself. A window killed outright — power loss, a closed laptop — still leaves nothing, because SessionEnd never fires.
  - Step 7, the 700-page run, remains the live line of work and is unblocked. This changed nothing about the pipeline.
- **Records updated:** BUILD_STATUS baton row 11. New EL-105. AGENTS.md session-log section and a new section on concurrent windows. SESSION_LOG preamble: sweep, autolog, and the locking note.

## S-019 — 2026-09-02 10:48 GMT — Claude — session-end

- **Repository:** `main` at `679f2a3` ("Record the clock going live, and the pilot that proved it"), working tree 10 modified, 7 untracked
- **Done:**
  - Written automatically when the window ended, because the repository moved and no entry described it. Nobody has read this work back; treat every line below as a pointer, not an account.
  - Commits nobody logged: 679f2a3 Record the clock going live, and the pilot that proved it
  - Uncommitted when the window ended: docs/ERROR_LEARNING.md, .gitignore, .claude/settings.json, scripts/mdcs_session_log.py, tests/test_session_log.py, tests/test_site.py, site_src/, site/ (+9 more)
- **Open / next:** Reconstruct what this was: `python3 scripts/mdcs_session_log.py sweep`, then replace this entry's account with a real one.
- **Records updated:** none — machine-written, records untouched

## S-018 — 2026-09-02 10:37 GMT — Claude — session-end

- **Repository:** `main` at `e04c044` ("A worker that dispatches work is a client too"), working tree 9 modified, 6 untracked
- **Done:**
  - Deployed the upload and export fixes: commit 6fc29ff live on Render at 10:11 GMT. Verified inside the running container rather than assuming — settle fallback 180s, heartbeat 10s/150s grace, control prefix, all three recovery functions present, 22 DejaVu fonts installed with DejaVuSerif covering the Ghanaian range, the carried font at /app/assets/fonts/, and modal_configured() True.
  - Answered 'why will 700 break' by measuring. Export at 700 pages: 35s, 123 MB peak RSS, 1.7 MB docx and 1.6 MB pdf. Upload payload for 1200 slots: 101 KB minted in 0.49s. Reading ~13 min at 40 containers; ~$26. None of those break. What would have broken: the 700-job spawn_map ran inside a browser poll, and advance_book had exactly one caller in the repository — the dashboard fragment — so the pipeline ran only while a tab was open.
  - Committed and deployed the concurrent Codex session's clock work (59a4ee3) after reviewing the money-critical paths: claim_book_status is a conditional UPDATE so two dispatchers cannot both fan a book out, and a stalled-book restart re-dispatches only pending/failed/stale pages, so nothing is read or charged twice. Ran modal deploy as well, which the Render push does not do.
  - Found EL-099 with a live unattended pilot, and fixed it: the sweep moved a book to inspecting and left it there for good. modal_configured() wants the client library and MDCS_MODAL_APP; Render has both and a Modal container had neither, so start_inspection took its fallback branch and started a detached subprocess inside a container that exits when the function returns. Since the sweep is what puts a book into inspecting, every book it touched would have been stuck — visible only on an unwatched book, which is the one case the sweep exists for. Fixed in e04c044 by putting the modal client in the worker image and baking MDCS_MODAL_APP from APP_NAME rather than trusting a secret that can drift.
- **Verified:**
  - .venv/bin/python -m pytest tests -q -> 907 passed, 5 warnings, 70 subtests in 38.91s
  - Render: 6fc29ff live 10:11:19 GMT, then 59a4ee3, then e04c044 live. Modal: inspect_book, process_page, read_book and sweep all hydrate
  - Pilot 1 (before the fix): 6 synthetic sheets via real presigned PUT with control markers, left alone -> inspecting at 40s and stuck; sweep.remote() returned 'inspecting' repeatedly; inspect_book.remote() on the same book finished in 9.5s returning source_count 6, total_pages 6, reading_started True
  - Pilot 2 (after the fix), identical and equally unattended: awaiting_upload 3s -> inspecting 78s -> reading 90s -> 5/6 at 115s -> complete at 127s, 6/6 done 0 failed. Pilot 1 also finished 6/6 with its complete written by the sweep at 531s. Neither book was ever open in a browser
  - Cleanup: 28 R2 objects deleted across three pilot books, 0 remaining under each prefix, all three rows deleted; only the owner's two books remain, and the sourcebook still reads 45 pages with its 37 orphans intact and next_free_slot 82
- **Open / next:**
  - The 700-page run is unblocked. Expect roughly $26 and about 13 minutes of reading after an upload bounded by the uplink — near an hour at the 3.3 Mbps the failed attempt measured.
  - The remaining unknown is the vision provider's rate limit at 40 concurrent requests, which no pilot at this size has reached. A page refused there falls to the Gemini fallback, which is EL-095 rather than a failure.
  - Recovery of the owner's damaged book is still a deliberate press: the sweep walks only awaiting_upload/inspecting/ready/reading, so a complete book with orphans is never charged for without someone asking.
  - The static mdcs-site remains uncommitted and undeployed; render.yaml, site/ and site_src/ were deliberately held back so an urgent app deploy would not create an unrequested service.
- **Records updated:** BUILD_STATUS rows 9 and 10 marked live with their commits, and a new section 'Proving the clock on the live service'. New EL-099.

## S-017 — 2026-09-02 10:36 GMT — Claude — session-end

- **Repository:** `main` at `e04c044` ("A worker that dispatches work is a client too"), working tree 8 modified, 6 untracked
- **Done:**
  - Fixed all five faults from the S-016 audit, plus two smaller ones, and gave each a test that fails without its fix. A concurrent Codex session committed the first wave mid-run as 59a4ee3 and found a real bug in it (EL-099: modal_configured() is false inside a Modal container, so the sweep's start_inspection took the local-subprocess branch and the container exited with it); that fix is in the tree.
  - The clock (EL-100): advance_book had one caller in the repository — the dashboard's polling fragment — while the upload panel tells people they may close the tab. modal_app.inspect_book now claims the book and spawns read_book; the local inspector is started with --read; a scheduled sweep runs every two minutes on Modal; scripts/mdcs_sweep.py is the same pass as a command and render.yaml carries the cron service commented out for a deployment without Modal.
  - Claims (EL-101): db.claim_book_status is a conditional update and db.claim_stalled_book adds an age condition evaluated by Postgres rather than the caller's clock. advance_book claims every transition, so two pollers cannot both fan a book out — about 26 dollars of duplicate reading on a 700-page book, invisible afterwards because the second reading writes an identical row.
  - The wedged book (EL-102): a stall is measured on the page rows, not the book's own record, because a book's row is written once when reading starts and its age grows through a healthy run. After READING_STALL_SECONDS with no page activity the book is claimed and dispatched again, and only outstanding pages go.
  - The panel's slot cursor (EL-103): it lived inside the send loop, so a second send began at slot 0 and wrote over the opening pages — which is exactly what the summary's 'choose those files again' invites. The cursor now outlives one send, capacity is measured from what is left, and the wording says the files are added after the pages already stored.
  - Upload liveness (EL-104): a visit is live when its heartbeat is fresh and has not been overtaken by its own done marker, and any live visit outranks every finished one. This closes both the second-send-in-one-visit case and the two-tabs case, either of which planned a book mid-upload.
  - Also: inspection counts sixteen files at a time and writes stubs in batches of 250, so a timeout no longer discards the whole run and page order still comes from the sorted slot order; the page no longer falls back to listing every owner's books when an identity is missing on a deployment with accounts; and a poll re-reads the book record only when advance_book actually moved it.
- **Verified:**
  - .venv/bin/python -m pytest tests -q -> 907 passed, 5 warnings, 70 subtests in 36.25s; 857 at 6fc29ff, so 50 new tests
  - Regression proof, one fix reverted at a time: panel cursor -> test_a_second_send_does_not_write_over_the_first_send fails (d.jpg lands on slot 0); claims -> both stale-read tests fail; marker liveness -> 3 of 4 TwoPanelsOnOneBookTests fail; reading stall -> 2 of 4 fail; owner scoping -> the missing-identity test fails; poll re-read -> the poll-cost test fails
  - RENDER_CLI_DISABLE_ANALYTICS=1 render blueprints validate render.yaml -o text -> valid, one pending action (the known mdcs-site addition)
  - .venv/bin/python scripts/mdcs_doctor.py -> all credentials present, ready to read pages, read them in the cloud, and write PDF
- **Open / next:**
  - None of this is deployed. Step 7 (the 700-page run) stays blocked until steps 9 and 10 are live. Codex's EL-099 fix means the worker image changed, so Modal needs redeploying as well as Render.
  - Deliberately not done, and named as such: the export still builds Word then PDF serially inside the web dyno for the whole book, which is where the person waits and where memory is tested on a 700-page book; moving it to a Modal function is the next real win. A psycopg_pool connection pool for the web process was considered and skipped — it adds a dependency to the hot path — so the poll cost was cut by removing a query instead.
- **Records updated:** BUILD_STATUS: new baton row 10, step 7 now blocked on 9 and 10, the account of what the audit found rewritten, test count 907 with the regression proof recorded. ERROR_LEARNING: EL-100 to EL-104 appended and renumbered around Codex's concurrent EL-099, with a pointer from EL-100 to it.

## S-016 — 2026-09-02 10:06 GMT — Claude — session-end

- **Repository:** `main` at `e9b1319` ("Give the pilot's finding a number of its own"), working tree 76 staged, 5 modified, 1 untracked
- **Done:**
  - Audited the cloud pipeline at the owner's request for over-engineering, missing edge cases, breakage risk and concurrency headroom. Read ingest, tasks, db, objects, uploader, progress_view, modal_app, schema.sql, store_adapter and the cloud pipeline page. Changed no code.
  - The pipeline has no clock but an open browser tab. advance_book is called from exactly one place (progress_view.py:402), render.yaml has no cron, and Modal's inspect_book sets 'ready' and returns without chaining into process_page.map. The upload panel tells the person they may close the tab; if they do so during inspection, the book stops at 'ready' permanently. The 20-page pilot missed this because it drove ingest directly.
  - The upload panel's own recovery instruction corrupts the book. start() declares its cursor locally and indexes slots from zero on every call, so re-choosing failed files (uploader.py:504) writes them to slots 0..n and overwrites the book's first pages. The overflow path has the same shape.
  - The done marker is sticky within a visit: upload_activity checks 'done' before liveness (ingest.py:250), so a second send in the same panel reads as a finished upload — EL-097's failure in a new shape. Two tabs on one book also defeat both the freshest-visit rule and first_slot=0.
  - advance_book's transitions are read-modify-write with unconditional UPDATEs, so two pollers can both spawn the reading fan-out and read every page twice (about 26 dollars on a 700-page book). There is also no exit from 'reading': the STALE_RUNNING_MINUTES reclaim is only reachable from 'ready', and the retry button only renders for complete/failed.
  - Parallelism findings: inspection is serial over 700 objects under a hard 1800s timeout with all-or-nothing stub writing; export builds docx then pdf serially inside the web dyno; and db.py's per-statement connection is right for 40 workers and wrong for a polling Streamlit process (about six handshakes per poll per viewer). Reading itself is already well parallelised at roughly four minutes for 700 pages.
  - Over-engineering: most subsystems have one consumer (facsimile, review_doc, structured_exports, docx_apparatus, gap_map, missing_text, evaluation each imported by 2-4 files); seven export modules total about 4,500 lines; render.yaml still buys Standard and a 10 GB disk for the memory pressure the cloud path removed; compact_upload_pool is 80 lines saving 550 KB that a 100-slot on-demand pool would not have created.
- **Verified:**
  - grep for advance_book callers across mdcs/ and scripts/ -> progress_view.py:402 only; no cron in render.yaml; modal_app.read_book reachable only from local_entrypoint
  - set_book_status callers traced across 15 sites; none uses a status-conditional WHERE clause
  - tests/test_cloud_ingest.py contains no concurrency or double-spawn test
- **Open / next:** Owner to decide whether to apply the fixes. Recommended order: chain inspection into reading (or add a cron), give the panel a persistent slot cursor, then make the status transitions conditional claims. All three sit in code that is currently unstaged and undeployed, so they can land before the 700-page run rather than after it.
- **Records updated:** SESSION_LOG only; no code, BUILD_STATUS or ERROR_LEARNING change.

## S-015 — 2026-09-02 10:00 GMT — Claude — checkpoint

- **Repository:** `main` at `e9b1319` ("Give the pilot's finding a number of its own"), working tree 76 staged, 5 modified, 1 untracked
- **Done:** Closed one more ordering hazard found while writing up the recovery path for the owner's book. Page numbers continue after the pages a book already has, so a source stored at slot 50 but planned after one stored at slot 90 would sit behind it. The owner's book is exactly that shape — 45 pages, 37 strays, several hundred files still to come — so pressing 'Add more pages to this book' now folds the strays in first, before any new file is chosen.
- **Verified:** .venv/bin/python -m pytest tests -q -> 854 passed, 5 warnings, 70 subtests in 38.92s (up from 841; OrderOfRecoveryTests pins both directions — strays planned first, a healthy book left alone)
- **Open / next:** Unchanged: nothing is deployed, and the concurrent Codex session has the code staged but uncommitted. My records edits are unstaged, so a commit of the index alone would carry the code without the account of it.
- **Records updated:** BUILD_STATUS test count corrected to 854 in both places.

## S-014 — 2026-09-02 09:57 GMT — Claude — session-end

- **Repository:** `main` at `e9b1319` ("Give the pilot's finding a number of its own"), working tree 76 staged, 3 modified, 1 untracked
- **Done:**
  - Diagnosed the owner's 700-page upload landing as a 45-page book. Live audit: 82 non-empty source objects in R2, 45 keys in mdcs_pages, 37 stored objects with no page row; object timestamps 05:27:49-05:35:44 with a 40-second gap between slots 0040 and 0041, and the book reaching complete at 05:35:50 — six seconds after the last object landed. UPLOAD_SETTLE_SECONDS was 25, so that lull was read as the end of the upload.
  - Fixed the race at its root: the upload panel now writes a per-visit heartbeat under books/<id>/control/ while sending and a completion marker when it stops, and the server believes those over any timer. The 25-second rule survives only as a 180-second fallback for an upload whose panel has gone. Files are sorted by name with numeric collation before slots are assigned, and beforeunload warns while a run is in flight.
  - Fixed the second half of the loss: the uploader is now drawn first and stays drawn while an upload is live (keep_live on render_book_dashboard suppresses the terminal-boundary st.rerun(scope='app')), so no rerun can unmount the iframe holding queued files. Inspection is additive — db.planned_source_keys() lets a second run add only unplanned sources, numbering after the existing pages — and advance_book sweeps a complete/failed book for stored sources with no page row.
  - Added 'Add more pages to this book': open_upload_destinations(continuing=True) mints slots starting past the highest one already stored, so a second visit cannot overwrite the first visit's objects. discover_uploads now orders by slot number rather than key text, which holds past 9,999 pages and across mixed slot widths.
  - Fixed the export failure the owner also hit: cloud_book_exports built Word and PDF in one return expression, so the PDF's missing-font exception discarded an already-built Word file. They are built independently now and the page offers whichever succeeded, naming the other's reason. MDCS carries DejaVu Serif regular/bold/italic under assets/fonts/ with its licence, the font lookup searches directories and honours MDCS_UNICODE_FONT, and the image installs fonts-dejavu-core and fonts-dejavu-extra.
  - Made the loss visible while it is still happening: the dashboard shows the browser's own count during an upload ('sending 700 file(s) — 82 stored so far'), and a finished book with stored objects that have no page row says so and offers to add them.
- **Verified:**
  - .venv/bin/python -m pytest tests -q -> 841 passed, 5 warnings, 70 subtests in 35.81s (up from 829; 60 of the new tests are in test_cloud_ingest.py alone)
  - Regression proof: reverting UPLOAD_SETTLE_SECONDS to 25.0, the activity check and the additive planning made 5 of the new tests fail, including TheSevenHundredPageBookTests, which walks the owner's exact sequence
  - Live read-only audit of book 1f556cd2: 45 sources planned, highest page 45, 37 objects with no page — they would become pages 46-82; next free slot for an added batch is 82
  - Rebuilt the owner's real 45-page book with every system font hidden and only DejaVu present: 153,457-byte docx and 172,363-byte pdf, both with no error; the PDF embeds DejaVuSerif regular/bold/italic and draws nothing in a built-in font
  - DejaVu coverage checked against the Ghanaian and phonetic range in all three weights -> covers all; fonts-dejavu-core and fonts-dejavu-extra confirmed against the Debian file lists to install exactly the paths the exporter names
  - The panel's own JavaScript run in node against a stub DOM -> the active marker is written before the first file, the done marker last with the final counts, every chosen file is sent, and page-10/page-2/page-1 are sent in numeric name order
- **Open / next:**
  - None of this is deployed. Step 7 (the 700-page run) must not be attempted until it is — the live service still has the 25-second rule and the all-or-nothing export.
  - Recovery for the owner's book is one press of 'Add those 37 page(s) to the book' once deployed; it costs a read of 37 pages, so it is deliberately left to them. The other 618 files were never uploaded and must be sent again via 'Add more pages to this book', which will start them at slot 82.
  - The heartbeat PUT goes to books/<id>/control/ under the same bucket CORS rule as the page slots. If a deployment ever scopes CORS by path, a blocked marker degrades to the 180-second fallback rather than failing loudly.
- **Records updated:** BUILD_STATUS: new baton row 9, step 7 marked blocked on it, the summary rewritten, test count 841, and a new section 'The 700-page upload, and what it cost'. EL-097 and EL-098 were already written by the concurrent Codex session and describe these fixes accurately; I added no ledger entry of my own.

## S-013 — 2026-09-02 09:46 GMT — Codex — session-end

- **Repository:** `main` at `e9b1319` ("Give the pilot's finding a number of its own"), working tree 25 modified, 7 untracked
- **Done:**
  - Audited Claude's committed and in-progress work against Git, BUILD_STATUS, ERROR_LEARNING, current diffs, tests named by the diffs, and the live Render service; made no production-code change.
  - Confirmed the committed cloud release, Render default-cloud routing, 20-page unattended pilot, and error-ledger renumbering are on origin/main through e9b1319 and live on Render.
  - Identified Claude's unstaged second wave: upload heartbeats and completion markers, late/unplanned-page recovery, continue-adding pages without overwriting slots, numeric ordering across mixed slot widths, independent Word/PDF failure handling, deployable Unicode fonts, and a separate static public site with branded Streamlit shell.
- **Verified:**
  - git status --short --branch -> main equals origin/main at e9b1319; zero staged paths, 25 modified paths and 50 untracked files across 7 top-level untracked groups.
  - curl --max-time 20 --silent --show-error --fail https://mdcs.onrender.com/_stcore/health -> ok; Render lists mdcs as unsuspended Standard service with 10 GB disk.
  - S-012 records the immediately preceding current-working-tree suite: .venv/bin/python -m pytest tests -q -> 829 passed, 5 warnings, 70 subtests in 42.88s; this audit did not rerun it.
- **Open / next:**
  - Do not send the 700-page book through the live site yet: the upload-heartbeat/recovery work that prevents a stalled long upload from being planned early is unstaged and undeployed.
  - Claude's uncommitted static mdcs-site is built but not deployed; it still needs owner choices for custom domain and privacy contact.
  - Resolve ledger references before committing: Claude's font code cites EL-096, which now names the credential handoff, and the upload code cites an EL-097 entry not yet present.
- **Records updated:** Appended this audit to SESSION_LOG only; BUILD_STATUS and ERROR_LEARNING were inspected, not changed.

## S-012 — 2026-09-02 09:45 GMT — Codex — session-end

- **Repository:** `main` at `e9b1319` ("Give the pilot's finding a number of its own"), working tree 25 modified, 7 untracked
- **Done:**
  - Authenticated the official Render CLI and reused the existing Standard mdcs service rather than creating a second billable service; confirmed commit e9b1319 is live at https://mdcs.onrender.com.
  - Created a dedicated verified render-mdcs Modal token, transferred it and the missing cloud settings directly into Render without printing or committing values, and confirmed all 20 expected production environment variables are non-empty by name-only audit.
  - Added https://mdcs.onrender.com to the existing R2 CORS policy while preserving both development origins, corrected ETag/max-age fields, passed the production-origin upload probe, and revoked the temporary broad Cloudflare OAuth login.
  - Reconciled concurrent Claude work instead of committing its in-progress static-site changes; Claude had already pushed the cloud release and completed the unattended 20-page Modal pilot.
- **Verified:**
  - RENDER_CLI_DISABLE_ANALYTICS=1 render blueprints validate render.yaml -o text -> valid; one pending mdcs-site action belongs to the concurrent undeployed static-site work.
  - .venv/bin/python scripts/mdcs_doctor.py --check-upload --origin https://mdcs.onrender.com -> object write/read/delete and production-origin PUT preflight all passed.
  - Render one-off job job-dabuudqfngtc73fcr0ug in the deployed mdcs image -> succeeded in 22 seconds after modal_configured() and a random nonexistent-book read_book.remote() call; no manuscript was read.
  - curl https://mdcs.onrender.com/_stcore/health -> ok; /?app=ebook -> HTTP 200 text/html.
  - .venv/bin/python -m pytest tests -q -> 829 passed, 5 warnings, 70 subtests passed in 42.88s on the current shared working tree.
  - python3 scripts/build_site.py --check -> site/ is up to date (24 files); git diff --check -> clean; no staged paths.
- **Open / next:**
  - Run one short book through the signed-in live browser to prove the browser component itself mints destinations and PUTs to R2; infrastructure CORS and the Render-to-Modal path are already proven.
  - The current uncommitted static-site and cloud hardening changes belong to a concurrent Claude session and were preserved unstaged; mdcs-site remains an undeployed valid Blueprint action.
  - EL-095 remains open: a Gemini fallback page can preserve text while returning less structure than OpenAI.
- **Records updated:** Updated BUILD_STATUS for live Render-to-Modal proof and current 829-test result; appended EL-096 for secure credential handoff, TLS verification, CORS schema verification, and local file permissions.

## S-011 — 2026-09-02 09:40 GMT — Codex — reconnect

- **Repository:** `main` at `e9b1319` ("Give the pilot's finding a number of its own"), working tree 21 modified, 7 untracked
- **Done:** Before interruption, authenticated Render and Cloudflare, installed the nine missing Render cloud/Modal settings without exposing values, created a dedicated verified Modal profile for Render, restricted local credential files to owner-only, and added https://mdcs.onrender.com to R2 CORS.
- **Verified:**
  - .venv/bin/python scripts/mdcs_doctor.py --check-upload --origin https://mdcs.onrender.com -> R2 write/read/delete and production-origin PUT preflight all passed.
  - .venv/bin/python -m pytest tests -q -> 737 passed, 5 warnings, 24 subtests passed in 24.66s.
  - render blueprints validate render.yaml -> valid, zero actions.
- **Open / next:** Restage the session log whitespace fix/reconnect entry, commit and push the reviewed release candidate, then monitor Render and verify hosted Modal access.
- **Records updated:** Reconnect checkpoint only; final BUILD_STATUS and ERROR_LEARNING updates remain for deployment closeout.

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
