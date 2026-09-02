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
