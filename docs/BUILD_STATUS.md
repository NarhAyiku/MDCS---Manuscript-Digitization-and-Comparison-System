# MDCS Build Status and Context Handoff

Last verified: **2026-10-09 (Africa/Accra)** — the splash and prefetch proved live (step 38): headless Chrome against mdcs.onrender.com, light and dark; home page prefetches the live image's own bundle. Earlier: idle and absolute sign-in timeouts on `feature/idle-timeout` (step 39, ADR-020; 1,484 passed before main was merged in); the branded splash and bundle prefetch on `feature/app-splash` (step 38, EL-156); 1,492 passed, 229 subtests; headless-Chrome timeline in both appearances. Earlier: **2026-10-08 (Africa/Accra)** — the review before download is weighted and deduplicated on `feature/review-triage` (step 35, EL-153; 1,406 passed before main was merged in); the suite is green with the page-fidelity check (1,451 passed, 211 subtests, step 34); earlier verifications: 2026-09-11 (1,111 passed, steps 16-18), and the 738-of-757-page read before the rest were cancelled mid-flight (steps 7 and 15, EL-118) Earlier: **2026-10-09 (Africa/Accra)** — calm error states on `fix/calm-errors` (step 37, EL-155); 1,473 passed, 213 subtests, 1 pre-existing site favicon failure that fails on untouched main too. Earlier: **2026-10-09 (Africa/Accra)** — the finished-book page crash fixed on `fix/fidelity-columns` (step 36, EL-154); 1,462 passed, 214 subtests. Earlier: **2026-10-08 (Africa/Accra)** — the review before download is weighted and deduplicated on `feature/review-triage` (step 35, EL-153; 1,406 passed before main was merged in); the suite is green with the page-fidelity check (1,451 passed, 211 subtests, step 34); earlier verifications: 2026-09-11 (1,111 passed, steps 16-18), and the 738-of-757-page read before the rest were cancelled mid-flight (steps 7 and 15, EL-118) Earlier: **2026-10-09 (Africa/Accra)** — PRs #36 and #37 merged on the owner's word and live at `aa2d654` (health 200, /?app=ebook 200 at 07:27 GMT); GitHub holds only `main`. Earlier: **2026-10-09 (Africa/Accra)** — idle and absolute sign-in timeouts on `feature/idle-timeout` (step 39, ADR-020; 1,484 passed before main was merged in); the branded splash and bundle prefetch on `feature/app-splash` (step 38, EL-156); 1,492 passed, 229 subtests; headless-Chrome timeline in both appearances. Earlier: **2026-10-08 (Africa/Accra)** — the review before download is weighted and deduplicated on `feature/review-triage` (step 35, EL-153; 1,406 passed before main was merged in); the suite is green with the page-fidelity check (1,451 passed, 211 subtests, step 34); earlier verifications: 2026-09-11 (1,111 passed, steps 16-18), and the 738-of-757-page read before the rest were cancelled mid-flight (steps 7 and 15, EL-118) Earlier: **2026-10-09 (Africa/Accra)** — calm error states on `fix/calm-errors` (step 37, EL-155); 1,473 passed, 213 subtests, 1 pre-existing site favicon failure that fails on untouched main too. Earlier: **2026-10-09 (Africa/Accra)** — the finished-book page crash fixed on `fix/fidelity-columns` (step 36, EL-154); 1,462 passed, 214 subtests. Earlier: **2026-10-08 (Africa/Accra)** — the review before download is weighted and deduplicated on `feature/review-triage` (step 35, EL-153; 1,406 passed before main was merged in); the suite is green with the page-fidelity check (1,451 passed, 211 subtests, step 34); earlier verifications: 2026-09-11 (1,111 passed, steps 16-18), and the 738-of-757-page read before the rest were cancelled mid-flight (steps 7 and 15, EL-118)

Re-verified: **2026-10-01** — `.venv/bin/python -m pytest tests -q` on the working tree (uncommitted work included): 1162 passed, 130 subtests, 0 failed, 45.6 s; `pyflakes` 10 unused-import warnings. Live service not contacted.

Current state: **authenticated web app on Modal (since 2026-12-12) with live R2, Postgres and Modal workers; not production-ready**

This is the living handoff for future context windows. Update it after every
material change. Detailed failures and lessons belong in
[`ERROR_LEARNING.md`](ERROR_LEARNING.md).

## Work in flight — read this first (2026-09-02)

This section is the baton. It names what is half-done right now, so whichever
assistant picks the work up — Claude or Codex — continues from here instead of
re-deriving it. **Whoever finishes a step edits this section in the same
change.** If it disagrees with the repository, the repository is right.

**2026-12-12 — the site is on Modal; Render is suspended.** Step 79 (`feature/modal-web`, EL-199, ADR-022). Render closed the service over its bill (last changed 2026-11-30). The same container now runs as the Modal app `mdcs-web` at https://rose-scottman--mdcs.eu-west.modal.run, asleep when nobody is looking. **Waiting on the owner:** the address in Supabase's URL configuration (until then Google sign-in and reset emails return to the wrong place), the address in the R2 CORS rule (until then uploads fail), the Modal budget, and a yes or no to deleting 54 GB of replaced page images (EL-200). Merging to `main` no longer deploys: see `docs/DEPLOYMENT.md`. Do not delete the Render service: its disk may hold manuscript edits nothing else has.

**2026-10-24 — the finished PDF names only the fonts it carries.** Step 71 (`fix/pdf-initial-font`, EL-186): every page of every finished PDF had listed Helvetica — reportlab's page-opening font — without embedding it, which fails a print house's or KDP's font preflight although no glyph is set in it. `complete_book_pdf_bytes` now opens each page in the embedded serif (`initialFontName=body_font`); `FINISHED_BOOK_VERSION` is `2026-10-24b`, so every stored copy is rebuilt on its next Prepare. Checked with pymupdf's font inventory in `test_pdf_embeds_every_font_it_names`.

**2026-10-24 — the workers read through OpenRouter.** Step 70 (`feature/openrouter-provider`) makes `openrouter` a provider of its own in `mdcs/vlm.py`: `openai/gpt-6-luna` at https://openrouter.ai/api/v1, preferred whenever `OPENROUTER_API_KEY` is configured, with the OpenAI key beside it kept as the fallback. The cloud workers read through OpenRouter as soon as `OPENROUTER_API_KEY` is in the Modal secret `mdcs-secrets` — the owner adds it in the Modal dashboard (the secret cannot be read back) and the workers are redeployed from a clean export. Nothing else changes: `MDCS_VLM_PROVIDER=openrouter` forces it, `MDCS_OPENROUTER_VLM_MODEL` overrides the model.

**2026-10-23 — the distorted finished pages, and the research behind the next steps.** Owner's standing rule of this day: an error the owner brings is logged, fixed, merged and made live in the same window, never left for a later 'say fix it'. Done: EL-176 (record before scoring, two-hour worker) on PR #79; EL-177 (five exporter defects, step 59) on `fix/exporter-short-lines`, stacked on #79. `docs/BOOK_PRODUCTION_RESEARCH.md` holds the audit against a publishing checklist (15 areas, ten ranked gaps), hosted read prices (Gemini 3.8 Flash Batch/Flex ≈ $4.77 a 1,104-page book against $34 today; two-pass ≈ $3), open readers on Modal ($0.40–$2 per thousand pages, bold/italic and Ɛ Ɔ ŋ unmeasured), the free and professional tools verified, and a three-state quality gate (3–4 engineer-weeks). Gemini chosen as the reader (step 60, `fix/gemini-reader`, stacked on #80): the shoot-out waits only for $5 of Gemini credit. Blocked on the owner: merging (the auto-mode classifier refuses `gh pr merge` while AGENTS.md says the owner merges — PR #81 changes that text and adds the permission rules), OpenAI credit for the 282 unread pages (≈ $10 on terra, ≈ $1.20 on 3.8 Flash), the AGPL decision for Ghostscript/EbookLib. Next, in order: merge #79 → #80 → #81, Modal redeploy from a clean export, Prepare the sourcebook; then §6 of the research doc (searchable PDF/A + hOCR + EPUB; the gate; the free reader).

**2026-10-17 — page-reading research, after the library demo.** The owner
asked how ChatGPT, Gemini, Claude and the open readers would read a page, to
put the same page through them, and to copy the mechanics. Done and recorded
in [`PAGE_READING_RESEARCH.md`](PAGE_READING_RESEARCH.md): four research
reports (vendor mechanics, self-hostable readers, newspaper/microfilm practice,
UGSpace discoverability) and a same-page probe (`scripts/mdcs_reader_probe.py`;
raw outputs under `manuscript_project/evaluation/reader_probe/`). Facts that
change this record: the Gemini failover key has **no credit** (`402`), so the
configured failover is dead (EL-163); the demo claim "open source and in-house"
is not true of the code — every page is read by OpenAI with Claude/Gemini
failover; eight stored readings are pre-AI Tesseract gibberish (batch-0010
pages 0108, 0341–0346; batch-0014 page 0001) and need re-reading; on a clean
page three OpenAI readers conserve the character count to 0.1% and agree at
0.00% CER, and all three return identical italic fragments; the production
prompt halves the error against the one human-corrected page compared with a
naive "transcribe this" prompt. No capability changed. Next, in order: credit
the Gemini key, merge PR #52, add an Anthropic key and rerun the probe; type
20 ground-truth pages (P0 item 5); then the acceptance gate, second-reader
signal and paragraph-continuation flags (§7 of the research). Newspaper layout
kinds, ALTO/METS output and an in-house reader (Surya 2 / dots.mocr on Modal)
follow once the library's film-scanned pages arrive.

**Current line of work:** prove the live cloud pipeline at progressively larger
scales before entrusting it with a 700-page book.

| # | Step | State | Owner |
|---|---|---|---|
| 1 | Four pre-deployment fixes: schema access control, `prepare_threshold`, the zero-row write guard, corrected deployment docs | **Done 2026-08-30**, 680 tests green | assistant |
| 2 | Create the R2 bucket, its CORS rule, and an Object Read & Write token | **Done 2026-08-30** — bucket, CORS rule, and write token all verified by `--check-upload` | **owner** |
| 3 | Run `mdcs/cloud/schema.sql` on Supabase; take the port-6543 pooler string | **Done 2026-08-30**, verified live | **owner** + assistant |
| 4 | `modal deploy`, create `mdcs-secrets`, wire `MDCS_MODAL_APP` | **Done and reverified 2026-09-02** — app `mdcs` is live with three functions, the nine-setting worker secret is in use, `MDCS_MODAL_APP=mdcs` is set, and one-page remote fan-out completed. `MODAL_TOKEN_ID`/`SECRET` are now set on Render too — see step 4b | owner + assistant |
| 4b | Deploy the web service itself to Render | **Done and reverified 2026-09-02** — `e9b1319` is live at https://mdcs.onrender.com, all 20 environment variables are present, R2 CORS allows the production origin, and a one-off job in that exact image successfully called Modal's zero-page `read_book` path. The live browser upload itself is still unexercised | assistant |
| 5 | Smoke test 1 — a 3-page synthetic PDF, end to end | **Done 2026-08-31** — real browser upload, storage, local reader, Postgres results, Word and PDF export all verified; 3/3 read, 0 failed | shared |
| 6 | Smoke test 2 — a 20-page book; close the tab midway; build the Word file | **Done 2026-09-02 for the pipeline, not the UI** — 20 disposable pages via presigned PUT, `spawn_map`, and export: 20/20 read, 0 failed, 46s wall clock against 347s of summed read time (7.5x), body order strictly ascending, both editions built. Nothing polled while it ran. The browser half — uploading through the live page at mdcs.onrender.com — is still unexercised | shared |
| 7 | Smoke test 3 — the 700-page book; watch time, memory, and the bill | **Done 2026-09-11 — the 757-page book read end to end.** `complete` at 09:38:54 GMT: 757/757 pages, 261,773 words, 239 unclear words, zero page errors, `page_number` 1-757 with no gap or duplicate. Along the way: The spend ceiling was lifted and book `21c849d4` (757 photographs) read **738 pages in ten minutes** — 09:09:34 to 09:19 GMT, 254,354 words, zero page errors, 234 unclear words flagged. Time and memory are answered: the fan-out is fast and nothing fell over. Then Modal cancelled every in-flight input at 09:19:51 and 19 pages froze at `running`; the book recovers itself 30 minutes after the last page activity. EL-118. Earlier note: Steps 9 and 10 are live on Render at `f988b85` (verified 15:05 GMT 2026-09-02, S-021). The owner's first attempt on 2026-09-02 came out 45 pages long; see step 9 and EL-097. `max_containers=40` caps the fan-out, so 700 pages is roughly 40 pages in flight at a median 14.5s each | shared |
| 8 | Give MDCS a public face: static site, real page sources, custom 404 | **Done 2026-09-02** — `site/` built from `site_src/`, `mdcs-site` added to `render.yaml`, app shell rebranded at image-build time. Not yet deployed; the custom domain and a contact address are owner decisions | assistant + **owner** |
| 9 | Make a several-hundred-page upload survive, and never lose an edition to the other | **Done and live 2026-09-02** — `6fc29ff`, deployed 10:11 GMT: upload heartbeat and completion marker, late-arrival recovery, add-more-pages, numeric slot ordering, independent Word/PDF builds, a carried Unicode font. EL-097 and EL-098 | assistant |
| 10 | Give the pipeline a clock, and make every transition a claim | **Done and live 2026-09-02** — `59a4ee3` on Render plus `modal deploy`, with `e04c044` for EL-099; proven unattended twice — scheduled sweep, inspection chained into reading, conditional status claims, stalled-fan-out recovery, parallel and batched inspection, a slot cursor that outlives one send, upload liveness that a stale `done` cannot override. 907 tests green. EL-099 to EL-104 | assistant |
| 11 | Make the handoff survive the window that writes it | **Done in code 2026-09-02, uncommitted** — the session log was automated in one direction only: a `SessionStart` hook read it, nothing wrote it. Now `append` locks and re-reads so two windows cannot overwrite each other's entry, a `SessionEnd` hook writes a machine entry when the repository moved and nothing described it, `sweep` reconstructs what nobody logged, and the brief names files another window is holding. 929 tests green. EL-105 | assistant |
| 12 | Let a person delete a cloud book, and correct what the reader wrote | **Done and live 2026-09-02** — `9997a68` (this work) and `009d42b` (the S-020 log tooling, committed as theirs) pushed at 21:03 GMT; Render deploy `dep-dac8u361egvs738jtsm0` live at 21:04:09 GMT, health 200, `/?app=ebook` 200. Neither feature has yet been used on a real book through the live page — owner direction: books in the pipeline list must be deletable at will, and the text read from each page must be editable so unclear words can be fixed, or left and downloaded as they are. Deletion is a two-step popover on the list and on the open book, owner-checked in Python, removing the bucket directory first and the rows second so a refusing bucket leaves a visible book rather than orphaned photographs. Corrections are saved beside the reading in three new `mdcs_pages` columns, edited block by block in the viewer once a book is finished, counted into the review warning, and served to the Word/PDF export; an uncorrected page still exports its gaps as `[...]`. The columns are added by the app on first draw (`ensure_correction_columns`), so no manual schema step is required. Then, at the owner's 'format the books well': the finished PDF gained one contents entry per chapter (a 'CHAPTER I' label and its title line merged, dot leaders, links), the chapter *title* in recto running heads, a real footnote rule, widow/orphan control, a folio note that shrinks or wraps instead of running off the page, per-candidate font names, and an unread-page placeholder worded for both readers. 1,024 tests green. EL-106, EL-107, EL-108 | assistant |
| 13 | Make the upload panel survive a stall, an outage and a dropped websocket | **Done and live 2026-09-03** — `7dc7ab1`, Render deploy `dep-dacglu6gekts73clvjig` live 05:52:48 GMT, health 200; `modal deploy` 05:52:04 GMT from the committed tree, sweep probed remotely and returned. Originally: the owner's second 731-file attempt (22:43 GMT, 2026-09-02) stalled for twelve minutes on four hung transfers, the server planned the 49 files present, and the tab's reconnect came back to a fresh session with 682 files gone. Three faults, three fixes: a 60-second no-progress watchdog abandons and resends a hung transfer; a failure with no status is probed with a heartbeat and, if the line is down, every worker shares one wait of up to 30 minutes that spends no retry; `server.disconnectedSessionTTL=7200` in the image and the local config so the session, the sign-in and the panel outlive a dropout. The server side — never binding a book until every numbered slot of the announced selection exists, hiding the exports of a partial book, a failed file keeping its slot — is the S-028 Codex window's concurrent work in the same tree. EL-110, EL-111; the server rule is EL-109 | assistant |
| 14 | Make the finished page look like its photograph | **Done in code 2026-09-03, uncommitted** — owner direction: same space, same type size, same emphasis, nothing invented. The cloud PDF of page vii had come out as two pages numbered "v" under a running head the folio was printed into: the server had no Times and set the book in DejaVu Serif, 28% wider (EL-112); roman folios were parsed as nothing and the front matter renumbered by counting (EL-113); and the export re-typeset every page by trade convention, dropping emphasis and alignment (EL-114). Now: Liberation Serif vendored and first everywhere; roman and arabic folios as two sequences, printed as read; `emphasis`, `alignment` and folio position in the reading schema and prompt (v7); `mdcs/page_facsimile.py` plans each page from the reader's boxes — one book size and leading, blocks anchored where the photograph has them, squeezed rather than split — and both exports follow it. 1,068 tests green; the real 49-page pilot builds in 0.3 s, page for page (the generated contents alone spans several). Pages read before v7 render plain; italics return with a re-read | assistant |
| 14 | Finish an interrupted upload in place, without duplicates and in order | **Done and live 2026-09-03** — in `7dc7ab1`, same Render and Modal deploys as row 13; first real use (the owner's sourcebook) still ahead. Originally: owner direction: continue the sourcebook rather than delete it. The panel gained a fill mode (choose the whole set again; the places already stored are skipped and counted on screen; only the missing files go, each to its own place; a wrong set is refused by count and by size). Inspection now numbers pages by slot order and moves existing pages — readings, corrections and pictures intact — when a lower slot arrives late (`db.renumber_pages`, two-phase); page image keys carry a token so a moved page's picture cannot be overwritten. A partial finished book offers **Finish this upload**. 1,060 tests green. EL-113 | assistant |
| 15 | Lift the Modal spend limit so the pipeline can run at all | **Done 2026-09-11 — lifted, and the book read through.** The ceiling came off before 09:09 GMT and the pipeline ran at once — see step 7. At 09:19:51 every in-flight input was cancelled from the provider's side with no deployment of ours behind it, which is what a ceiling reached mid-run looks like. Check `modal.com/settings/rose-scottman/usage`. Book `21c849d4` is at `reading`, 738/757 done, and the sweep resends only the outstanding 19 at 09:51:09 GMT. EL-115, EL-118 | **owner** |
| 16 | Tell an unreadable photograph apart from a dropped connection, and stop guessing the appearance | **Done in code 2026-09-11, uncommitted, not deployed** — the owner's 1,510-file upload filled the console with `net::ERR_FILE_NOT_FOUND` against R2: Chrome's name for a request body it could not read off the disk, which fails identically to a dead socket. The panel called it "the connection dropped" and could route it into the shared thirty-minute outage wait. Now one byte is read after any status-0 failure: unreadable is never an outage, is still retried, and is named for what it is. The panel also drew as a black slab on a cream page — an iframe asks the *operating system* for the appearance while the page asks the reader's Dark mode switch — so `styles.palette()` is lifted out of `apply_theme` and handed to the frame, `color-scheme` stated outright. EL-119, EL-120 | assistant |
| 17 | Let a person ask whether every page actually went up | **Done in code 2026-09-11, uncommitted, not deployed** — owner direction (2026-09-11): a way to check again that all the pages have been uploaded, so the ones that failed get another chance. `ingest.upload_gaps` lists the bucket now and names the empty numbered places (`describe_slots` runs them together: "page 1,201-1,510"); **Check what reached storage** sits under every upload panel. It reports and does not act — a second route into the fill would be one that could be pressed mid-upload, tearing the running panel and its queue off the page (EL-097) — so it points at the panel already on screen, and says "still sending" rather than a shortfall while the browser is live | assistant |
| 18 | Make the suite green against the Streamlit the deployment installs | **Done 2026-09-11, uncommitted** — EL-117's own prescription, carried out: `APP_SCRIPT` (absolute) replaces `AppTest.from_file("app.py")`; arming widgets get their own `.run()`; the two tests whose point was an unarmed click assert `.disabled` and prove the Python-side guard directly. `.venv` was gone and was rebuilt from `requirements.txt`; `pymupdf` is a test-only import it does not carry and had to be installed by hand. 1,111 passed, 88 subtests, 42.4s | assistant |
| 19 | Stop a page reload from signing the visitor out | **Done and committed 2026-09-11 (`1b8579f`), not pushed or deployed** — owner direction: "every time there is a hard refresh, the app doesn't log the user out". It did, and a redeployment did it to everyone at once, because `st.session_state` is keyed to the WebSocket connection. Now a signed-in visit leaves 32 random bytes in a cookie whose SHA-256 keys a new `mdcs_sessions` table; the Supabase tokens stay server-side, so `auth.py`'s promise that "the access token never round-trips through the page" still holds. The row's life slides forward on every visit, so thirty days means thirty days of absence; signing out deletes the row and takes the cookie back. The table is created on first use like the correction columns, so no manual SQL step. EL-121 | assistant |
| 20 | Say what is wrong while a person is still looking at it; and bind pages by what their numbers mean | **Done in code 2026-09-11, uncommitted, not deployed** — owner direction: "tell users that this is what is wrong, that we are working on it... so that users don't sit around waiting not knowing what's happening", plus a sidebar collapse, the appearances not blending, and out-of-order photographs. Four changes. (a) `progress_view.stall_notice` says so on the page after four minutes of complete stillness — what stopped, that it is picked up again by itself, and that nothing needs sending again; its clock is the poll's own counts, so it costs no query (the `WhatOnePollCosts` tests still hold). (b) Streamlit keeps the sidebar collapse arrow at `visibility:hidden` until the sidebar is hovered — unreachable by touch and invisible exactly when it is looked for — so it is pinned visible. (c) The comparison sheet and the facsimile diff wrote their own stylesheets and ignored the appearance: a parchment slab and two pale chips on a near-black page. Both now take the tinted status surfaces, newly exposed as `--mdcs-*-tint`/`-edge` tokens, and the focus ring stops being the dark palette's olive on a cream page. (d) `mdcs/natural_order.py`: archive members and the three local upload paths sorted filenames as text, so `1, 10, 100, 11, 2`. The cloud spine was already numeric-safe (the browser's `Intl.Collator` then an integer slot in the key) and is untouched. 1,151 passed, 130 subtests | assistant |
| 21 | Offer Google sign-in, and make password reset actually complete | **Owner steps (a)–(c) done 2026-10-19; wiring in step 53.** Earlier: **Committed and pushed 2026-09-30 (`b5ccc0f`, with `1b8579f`); Render auto-deploy not confirmed** — the Render CLI token expired 2026-09-18, so the deploy could not be watched and no env var was set on the live service. Live Supabase check: Google provider **not enabled** (`/auth/v1/settings` external.google=false). Once the owner re-logs in (`render login`) and has done (a)–(c): set `MDCS_PUBLIC_URL=https://mdcs.onrender.com` and `MDCS_OAUTH_PROVIDERS=google` on the service. Earlier text: owner direction: "i forgot my password … add a google auth to the site". Both were already drawn by `mdcs/auth.py` but neither could finish live (EL-122): the Google verifier was lost on the round trip, and the reset link returned its session in a URL fragment the server never sees. Also resolved EL-067 (shared client let one visitor change or revoke another's session). `render.yaml` now sets `MDCS_OAUTH_PROVIDERS=google` and `MDCS_PUBLIC_URL=https://mdcs.onrender.com`. **Owner steps before deploy:** (a) Google Cloud Console → OAuth client (Web), authorised redirect URI `https://<project-ref>.supabase.co/auth/v1/callback`; (b) Supabase → Authentication → Providers → Google: enable, paste client ID and secret; (c) Supabase → Authentication → URL Configuration: Site URL `https://mdcs.onrender.com`, Redirect URLs add `https://mdcs.onrender.com/**`; (d) Supabase → Authentication → Email Templates → Reset Password: link `{{ .SiteURL }}/?mdcs_auth=recovery&type=recovery&token_hash={{ .TokenHash }}` | owner + assistant |
| 22 | First UAT of the finished book, and the seven fixes it demanded | **Done in code 2026-10-01, uncommitted, on branch `fix/uat-sourcebook-findings`, not deployed** — the owner asked whether the app really works on four counts (integrity, reading, the final copy, upload resilience) and the real 747-page sourcebook (cloud book `a1159938`, read 2026-09-30) was put through it: neither edition was fit to send. Fixed: the PDF face (EL-124: the whole book was DejaVu because of 62 characters; now Liberation Serif), a publication gate on the cloud page with `-draft` file names (EL-123), index pages no longer deleted as contents and *versus* no longer a folio (EL-125), prose quotations reflowed and one-line boxes never wrapped (EL-126), the upload duplicate-slot trap and the endless give-up (EL-127). Verified: `.venv/bin/python -m pytest tests -q`: **1,211 passed, 130 subtests, 0 failed**; the real book rebuilt after each fix and pages 129/150/400 compared with their photographs. Owner decisions taken the same day: plain folios in sequence, emphasis as printed (needs a prompt-v7 re-read, ~$30), the cover reproduced from the photograph in colour and greyscale; then done the same evening: plain folios in sequence and the cover reproduced from its photograph in colour or greyscale (EL-128; the real cover of this book was photographed last, so it appears at the back — owner decision pending), and the page filled like the photograph (EL-129: size from the book's agreed pitch, foot and lines-per-page from its fullest pages; page 150 now breaks at the photograph's own words). Final: **1,225 passed, 135 subtests, 0 failed**. Live at `b5ccc0f` (confirmed via Render 2026-10-01) is the old export: 1,434 PDF pages for 747 photographs | assistant |
| 23 | Set the public site in a typeface that can write the Akan alphabet; fix its scale and positioning | **Live 2026-10-08** — PR #8 merged as `f0bb990` on the owner's word ('merge and deploy the site'); Render `mdcs-site` deploy `dep-db3em5qjnfac73899ohg` live 01:01:06 GMT, `mdcs` (same commit) `dep-db3em5qjnfac73899o5g` live 01:02:10 GMT, one 502 at the switchover second then health 200. Verified live at https://mdcs-site.onrender.com: the three woff2 files served as `font/woff2` with `max-age=31536000, immutable`, stylesheet declares Charis SIL, preload present, 404 page intact. The public site answered at mdcs-site.onrender.com until step 24 brought it to mdcs.onrender.com. Earlier account: owner direction: keep the Ghanaian letters rendering, for everyone not only on a Mac; every word stays as it is; colours stay. Charis SIL self-hosted as three subsetted woff2 (97/105/97 KB, OFL) by the new `scripts/make_site_fonts.py`, which refuses a face that cannot set Ɛ Ɔ ŋ; serif body at a 66-character measure (was 85 at 1440 in system sans); fluid minor-third scale on tokens; hero text aligned to the top of the photograph; eyebrows set as italic running heads instead of tracked caps; the two products as ruled columns instead of matching cards; step numbers as hanging numerals; FAQ items ruled, not boxed; nothing a person reads below 15 px. Verified: every visible word identical to HEAD on all 7 pages (2,799 words); no sideways overflow at 390/768/1440; fonts load on every page; dark mode intact; `tests/test_site.py` 26 passed incl. 5 new `TypefaceTests`. ADR-011, EL-143, WEBSITE.md updated. Preview page with before/after screenshots given to the owner | assistant |
| 24 | One address for the site and the application | **Live 2026-10-08 01:36 GMT at `bc6df64`** (deploy `dep-db3f6iek1f9s73a13fd0`) after three merges: `fc3dcea` failed at start (Caddy binary refused, EL-147); `8ef5e72` served the application under `/app/` but 404 for every public page (`.dockerignore` still excluded `site/`, EL-148, about five minutes live in that state); `bc6df64` complete. Verified live: the six pages, assets, robots, sitemap 200; `/index.html` 308; wrong address 404 with the site's page; `/app` 308, `/app/` 200 with the MDCS title; both health paths 200; `/?app=ebook` and the recovery-link shape 302 into `/app/`; WebSocket to `/app/_stcore/stream` 101 through Caddy; home doors `/app/?app=manuscript` and `/app/?app=ebook`. The old `mdcs-site` service still answers and is to be deleted by the owner. `MDCS_OAUTH_PROVIDERS` may still be on the live service (EL-146; API delete refused) — owner direction: no difference between mdcs-site and mdcs.onrender.com; the two hero buttons go to the sign-in with the product chosen. Caddy 2.8.4 (pinned, copied from the official image) runs in the `mdcs` container on the platform port, serves `site/` at `/`, and forwards `/app/*` to Streamlit on loopback started with `--server.baseUrlPath=app` (`deploy/Caddyfile`, `deploy/start.sh`; `caddy validate` runs in the image build). Root requests carrying `app=`, `code=`, `mdcs_auth=` or `token_hash=` are redirected into `/app/` with their query, so old product links and Supabase sign-in returns keep working; both `/_stcore/health` and `/app/_stcore/health` answer; a wrong address is a real 404. `render.yaml`: health path `/app/_stcore/health`, `MDCS_PUBLIC_URL=https://mdcs.onrender.com/app/`, the `mdcs-site` service removed. Home buttons: `/app/?app=manuscript`, `/app/?app=ebook`; `robots.txt` disallows `/app/`. Verified locally with the real binary: every route through the proxy answers as designed (14 cases incl. 308/302/404) and a WebSocket handshake to `/app/_stcore/stream` returns 101 through Caddy; suite 1382 passed incl. 8 new `OneOriginTests`. Not buildable locally (no Docker): Render's build is the first image build. ADR-012 | assistant |
| 25 | No path between them: the application at the bare address | **Live 2026-10-08 11:54 GMT at `e1587bd`** (deploy `dep-db3o8hu7bikc73c8vk00`) — owner direction: '/app/ and / in one place'. Streamlit runs at its own root again; `deploy/Caddyfile` forwards Streamlit's four reserved prefixes (`/_stcore/`, `/media/`, `/component/`, `/static/`) and the two root files its page loads, and the root itself when the query names a product or carries a sign-in code; everything else is a public page or the site's 404. `tests/test_site.py` reads the prefixes and the root files from the installed Streamlit, so an upgrade that adds a route fails the suite rather than the front door. Doors `/?app=manuscript`, `/?app=ebook`; 'Open MDCS' `/?app=choose`; `/app/` bookmarks redirected. Health check and `MDCS_PUBLIC_URL` back at the bare address (blueprint sync confirmed on the service), so the Supabase Site URL step is gone. PRs #16 and #17 (#16 merged with one fixture test failing because a piped pytest hid its status; #17 fixed it, 36 site tests pass). Verified live: `/` and `/?utm=1` are the home page; `/?app=ebook|manuscript|choose` and the recovery-link shape are the application (title 'MDCS · Manuscript Digitization'); `/_stcore/health` 200, `/favicon.png` 200; the six pages, assets, fonts, robots, sitemap 200; `/index.html` 308; wrong address 404 with the site's page; `/app`, `/app/` 302 → `/?app=choose`, `/app/?app=ebook` 302 → `/?app=ebook`; WebSocket 101. Still owner-only: delete the `mdcs-site` service; delete `MDCS_OAUTH_PROVIDERS` from the service (still present) | assistant |
| 26 | The public home page carries the application's whole landing | **Live 2026-10-08 12:26 GMT at `ed2ff55`** (PR #18) — owner direction, with four screenshots of the in-app landing: 'all these are supposed to be added to this page … put all in one place'. Home now holds, in the landing's words, the chooser with door buttons and flow lines, the six-row comparison (replacing the four-row one), the boundary section with Ɔ/O ɛ/e ŋ/n and the 1875 title page, the two three-step processes with their buttons, the three trials, the manuscript shortcuts and Enter MDCS; an in-page index stands in for the stepper. Trials run with no JavaScript (text field whose pattern refuses a zero; radio pairs whose answers the stylesheet shows). Shortcuts carry `go=import|compare|export`; `mdcs/session.read_stage_from_url` reads it once before the gate and removes it. Tests: `HomeCarriesTheLandingTests`, two `test_app` cases; suite 1392 passed. Verified live: home 200 with the three sections, six rows, three shortcuts, the trial input and Enter MDCS; `/?app=manuscript&go=export` 200; stylesheet carries the :checked rules. The in-app landing (`/?app=choose`, in-app home) still exists — retiring it is the owner's call | assistant |
| 27 | One landing: the application's chooser retired; a light/dark switch on the site | **Live 2026-10-08 12:57 GMT at `ef40ee5`** (PR #19) — owner: 'put a white and black toggle; if you have merged them why do I see [the in-app landing] after I click Open MDCS'. `mdcs/landing.py` and its tests removed; an address naming no product opens the Manuscript Workspace behind the gate; 'Open MDCS' → `/?app=manuscript`; `/app/` bookmarks → the same. 'MDCS home' in both shells and 'Back to MDCS home' on the gate are plain links to `/` via `st.html` (`mdcs/home_link.py`): Streamlit's component frames are sandboxed without allow-top-navigation, so no script in the application may navigate the browser, and `st.markdown` links open a new tab. `MDCS_SKIP_LANDING` gone. Site: sun/moon button in the masthead; choice kept in localStorage `mdcs-theme`, applied by a head script before the stylesheet (no flash); dark palette defined for `:root:not([data-theme=light])` under the media query and for `:root[data-theme=dark]`, so a choice wins both ways; `--on-brand`, `--theme-sun`, `--theme-moon` tokens. The site's rule becomes 'no JavaScript downloaded': `test_no_page_downloads_javascript` allows exactly the two inline scripts. Suite 1387 passed. Verified: built site in light, system-dark and chosen-dark-on-light-system (aria-pressed=true) renders; live: switch on the home page, head script precedes the stylesheet, Open MDCS → /?app=manuscript, /?app=choose and /app/ reach the application, health 200 | assistant |
| 28 | The home page says less, the site moves, and the stylesheet address is versioned | **Live 2026-10-08 13:37 GMT at `975cdf9`** (PR #20) — owner: 'too much talking on the home page; the toggle isn't working; more animations across the whole site; deploy when you finish; use Agent Reach for inspiration; use 7 or more agents'. Eight agents in parallel (two research, copy trim, stylesheet, scripts + cache fix, docs, tests, QA). Home cut from 1,063 to 647 visible words (comparison table and boundary section removed; every door, trial, shortcut, control kept). The toggle had worked in a fresh browser; the owner's browser held `site.css` from before the switch existed because `/assets/*` was `immutable` under an unchanging name — now `?v=<sha1[:10]>` on the stylesheet and font preload, and `Cache-Control: no-cache` on pages (EL-lesson folded into ADR-014). Motion: tokens on `:root`; hero rise + photograph unveil; scroll reveals with staggered siblings and the section rule drawn across the page; masthead shadow once scrolled; hover/press states; sun→moon rotation; colour fade guarded by `html.is-ready`; answers fade in; reveal classes added by script (pages whole without JavaScript); reduced motion disables movement, keeps colour fades. Still two inline scripts, nothing downloaded. Verified: suite 1397 passed; QA agent in a real browser (switch both ways with aria-pressed and localStorage; 18/18 reveal targets after real-time scrolling; 18/18 immediately under forced reduced motion; no sideways scroll at 390 on three pages; screenshots reviewed); live: page `cache-control: no-cache`, stylesheet `site.css?v=c85a96d1f0` carrying the dark-choice, reveal and unveil rules, no `class="reveal"` in markup, 647 words | assistant |
| 29 | One appearance for the site and the application: System, Light or Dark | **Live 2026-10-08 13:52 GMT at `5cf1eca`** (PR #21) — owner: 'dark mode doesn't stay on once I click Open MDCS; let it ask whether to follow the system or stay light or dark'. Cause: the application seeded its own two-way toggle from the browser's current preference (`st.context.theme.type`) and never saw the site's choice. Now `mdcs/appearance.py`: cookie `mdcs-theme` ∈ system/light/dark (path /, a year) read by the pages' head script before first paint and by the application through `st.context.cookies`; the application writes it back through a zero-height component frame when the sidebar radio (System / Light / Dark, key `theme_mode`) changes; `dark_mode` derived every run via `is_dark(mode, system_prefers_dark())`; `apply_theme` unchanged. Masthead: a pill with the sun/moon glyph (rotates by `--theme-turn`) and a native select of the three modes; older localStorage values still honoured. ADR-015; `tests/test_appearance.py` (6). Verified: suite 1403 passed; real browser on the built site: Dark → data-theme dark, cookie dark, body rgb(23,25,21); System → attribute removed, cookie system; Light → light; reload with Dark → restored and the select shows Dark. Live: select with the three options, head script reads the cookie, end script writes it, the application answers 200 with the cookie set, health 200 | assistant |
| 30 | Stay signed in across page loads: the browser script route fixed | **Live 2026-10-08 14:19 GMT at `7352eff`** (PR #23) — owner: moving between the two products logs them out. Not the design of EL-121 but its delivery: the cookie-setting script went to `st.iframe(script, height=0)` whenever `st.iframe` existed (from Streamlit 1.63), which raises StreamlitInvalidHeightError, inside `except Exception: pass` — so since the first image on 1.63+ no browser ever received `mdcs_session`; every row's `last_seen_at` equalled `created_at`. The same three lines broke the connection-notice rewording and today's appearance cookie. Proved in a real browser with a probe page: the old route left no frame and no cookie; `components.v1.html(script, height=0)` left a zero-height frame and the cookie. Now `mdcs/browser_script.run_in_browser` is the one route (components.html, nothing swallowed), used by auth_sessions, connection_notice and appearance; `tests/test_browser_script.py` refuses any return to st.iframe for an invisible script. EL-149. Verified: suite 1405 passed; probe page through the real modules: document.cookie carries mdcs_session and mdcs-theme, three zero-height frames, no errors; live routes 200. **Live proof obtained 14:24 GMT**: the owner's session created 14:23:20 was restored by a page load at 14:24:22 — the first restore through the cookie this deployment has ever recorded | assistant |
| 31 | Read every book in the cloud; the 'where' question removed | **Live 2026-10-08 14:42 GMT at `bf409d1`** (PR #25) — owner asked what 'cloud reading' and 'E-Book Studio' meant, learned 'this server' is the Render machine and the slow route, and said 'let's remove it'. `shell_ebook._select_view()` returns the cloud when `cloud_pipeline_configured()` and the studio otherwise; no radio, labels or `ebook_view` state. A deployment without a bucket is unchanged. Tests: the opening-choice and one-click-away tests became 'the only way' (no radio drawn, 'Cloud reading' shown). Suite 1404 passed. Live: `/?app=ebook` 200, health 200 | assistant |
| 32 | Stop one over-long rectangle losing a page and holding back the book | **Merged 2026-10-08 on the owner's word (PR #28)** — the owner asked what was wrong on Volume Two (Part II), 1,104 pages. Page 280 was lost not to its photograph but to `BoundingBox`: a footnote box ending 3.8% past the bottom edge failed the whole extraction, and a book with a gap in it is a draft, so the other 1,103 pages were held back with it. The box is now trimmed to the page rather than refused, which is what `mdcs.vlm` already does when it crops. Two things on the same screen went with it: the cloud sidebar drew two rules with nothing between them, and four sentences said "1 page(s) … They stay". 1,427 tests pass. EL-150 | assistant |
| 33 | Repair the reading order instead of losing the page to it | **Done in code 2026-10-08 on `fix/reading-order-repair`** — counted after step 32: three pages have ever failed in this pipeline and all three were ValidationError on a reading the model had already produced, none on an unreadable photograph. Pages 88 and 108 of the 731-page sourcebook died on "Reading order must include every extracted text block exactly once" — which `extraction_to_document` twelve lines later already repairs by appending what the order forgot. The order is now completed rather than demanded, each repair noted in the page's own warnings. 1,433 tests pass. EL-151 | assistant |
| 34 | Every finished page beside its photograph, scored | **Live 2026-10-08 15:23 GMT at `cfb2f12`** (PR #31) — owner sent a photograph of sourcebook page 1,078 and asked why anyone would pay for an AI whose output does not look like the picture they uploaded; plan 'prove the book against its photographs' approved ('go'). `mdcs/fidelity.py` measures a page image as a row projection of ink (line count, text block top/bottom/left/right, ink density, line pitch), with paper and ink estimated per tile and page so a shaded phone photograph measures like a clean scan; the finished PDF page is rendered at 1.5x and measured the same way; `compare` scores the pair out of 100 with plain-English notes (lines, block position, margins, density, footnotes, emphasis, running head, folio) and flags below 70. `complete_book_pdf_bytes(page_map=...)` reports which PDF page holds each source page; `store_adapter.cloud_book_fidelity` walks the book (photograph from R2, finished page from the PDF, structure from the stored reading) and saves each result on the page row (`fidelity`, `fidelity_at`, added on first use and in `schema.sql`). Cloud page: after Prepare, 'Check every page against its photograph' runs with a progress bar, reports the average and the pages below 70, and shows any page beside its photograph with its score and notes. Suite 1,451 passed, 211 subtests. Next in the plan: fix what the scores expose (T-020), then a 20-page proof set | assistant |
| 35 | Make "Before you download" readable: weighted, once, with lists folded away | **Live 2026-10-09 06:16 GMT at `393deae`** (PR #27) — owner: 'this page is long and boring'. On the sourcebook the section was eleven bullets at one size, two of them the same fact twice, with 'nothing is missing' beside 'a photograph may be missing'. Now `complete_book.Notice(str)` carries a `tier` (check / handled / record) and `details` (the full list when the sentence names three) from the site that writes it; `review_of` keeps the objects; the page draws one line of counts, 'Needs your eyes' open, 'Handled for you (N)' as an expander with every pair listed, and 'For the record' in small type; its own re-counting of unreadable places, unread pages and rebuilt contents is gone. The studio page weights the same list (warning / info / caption). A plain string is a `check`. EL-153 | assistant |
| 36 | Stop the finished-book page crashing on the page-score columns | **Live 2026-10-09 at `540c477`** (PR #33) — the owner opened the sourcebook after #27 went live and the page died under the review: `psycopg.errors.UndefinedColumn` from `db.page_fidelity`. PR #31 added the columns to `schema.sql` and `db.ensure_fidelity_columns()`, and nothing called it; the live database never got them. Now the one schema guard runs all three ensure-functions, and the fidelity section catches a database that cannot answer and leaves a caption instead of taking the review and the downloads down with it. Two regression tests, both failing on the unfixed page. EL-154 | assistant |
| 37 | Nobody using MDCS sees a traceback, a status code or a framework name | **Live 2026-10-09 at `91d8565`** (PR #34) — owner: users do not need to see any of this; research how million-dollar companies do it. Found: GOV.UK's tested pattern, NN/g, Octopus — one calm message, no codes, detail in the log under a reference. `mdcs/trouble.py` wraps both shells' draw in `app.py`: traceback to the log under a 4-character reference, the person sees 'Sorry, MDCS could not show this page … quote the reference (K7Q2)' and Try again; `--client.showErrorDetails=none` in production; the connection notice turns Streamlit's 502 retry dialog into 'Reconnecting…' that clears itself and offers reload only after 60 s. Rule in ENGINEERING_RULES. EL-155 | assistant |
| 38 | The seal, not the framework's grey bars, while the workspace opens | **Live 2026-10-09 07:03 GMT at `eae94d3`** (PR #35, merged by the owner; first proved live from Accra at 07:40 GMT: the splash paints 370-470 ms after the click, the bundle is in by 1.4 s, and the seal stays until the sign-in page has drawn at 3.0-4.8 s — the 1.6-3.4 s between bundle and first visible element is the script's own live run and is the next thing to make fast) — owner: a click on 'Preserve a manuscript' or 'Rebuild a printed book' showed a blank, dark, empty page; 'put the logo and MDCS there, or make it load right into it; everything should be fast'. Measured: the script's own run is 10 ms (AppTest), so the wait is the browser's — a 7 KB shell that says nothing, 2.2 MB of JavaScript in 71 files (670 KB compressed), the websocket, and Streamlit's placeholder, which it does not draw for the first 500 ms and paints in its stock dark palette on a dark machine because `config.toml`'s colours only arrive over the socket. Now `mdcs/splash.py` describes one splash (seal, MDCS, full name, 'Opening the Manuscript Workspace…' / '…E-Book Studio…', a thin rail; light and dark from the `mdcs-theme` cookie then the machine, reduced motion honoured); `scripts/brand_app_shell.py` writes it into the shell's head and body at image build, retires `stAppSkeleton` by CSS, paints `html,body` in the appearance's colour, and a script takes it down once an element with height stands in main or sidebar, or a dialog opens, or 15 s pass; the same script now writes `<link rel="prefetch" … crossorigin>` for every bundle file into the built home page's slot (home only), so the click lands on a warm cache; every public page carries the splash hidden and a plain click on a door shows it before the browser leaves. Headless Chrome (CDP harness in the scratchpad): splash painted at 30 ms, left at 259 ms on a fast link; up for the whole of a throttled load in both appearances; cookie beats machine; door click shows it with the product named, a ⌘-click does not. Suite 1,492 passed, 229 subtests. Prerender rejected (opens a session per hover). EL-156, ADR-019, T-034 | assistant |
| 39 | Sign-ins end on their own: 30 minutes unused, 24 hours at most | **Live 2026-10-09 07:23 GMT at `9112aa1`** (PR #36) — owner: signed in yesterday, still signed in; it should log out after a while unused. Until now the only limit was a month of absence, slid on every visit. Now `MDCS_IDLE_MINUTES` (30) and `MDCS_SESSION_HOURS` (24), both settings, enforced on the server: `auth.require_sign_in` checks the two clocks on every draw and stamps activity; `db.load_session` refuses a row past either; `created_at` is the absolute clock and the hourly refresh does not move it; a timeout ends the session as Sign out does and the form says why in one line; a browser timer reloads an idle tab just past the idle period so the form shows itself. OWASP's guidance; ADR-020 | assistant |
| 40 | A finished book opens at its first page and the reader walks all of it | **Live 2026-10-09 07:24 GMT at `aa2d654`** (PR #37, another window's work) — owner: when a book is read it should first take you to page 1, the cover, and let you skip through page by page to see where correction is needed. Items 1 and 2 of that window's three-part plan: once finished, the viewer becomes the book (front cover or first sheet, every sheet in the assembler's order, repeats skipped) with Go to page by printed number or sheet; item 3 and the build-on-completion step follow on `feature/prepared-on-completion`. EL-157 | assistant **Modal deployed 2026-10-09 07:44 GMT** from a git-archive export of `3317831` on the owner's word: prepare_book created, fonts mounted, sweep() answered remotely in 2.4 s |
| 41 | Set the finished page line for line: the reader's printed lines at the photograph's measured baselines | **Done in code 2026-10-17 on `feature/line-for-line`** — owner direction: the finished book placed beside the original with no difference. Prompt v8 asks for each paragraph's and footnote's printed lines beside its joined text, kept only when they add up to the text letter for letter; `mdcs/line_geometry.py` measures each block's lines on the prepared photograph in strips (baseline, x-height, extent); the document carries `geometry`; the planner sizes the book from the x-height and the baseline pitch and sets each printed line at its measured baseline, justified to its measured width; the PDF draws lines at their baselines, Word keeps the line endings; fidelity counts lines per third. Proven on the owner's page xi: 9/21/8 lines found and set as printed (`manuscript_project/evaluation/reader_probe/line_for_line/*.v8.*`). Live only after `modal deploy` (the workers read with the prompt). EL-164 | assistant |
| 42 | Show the finished page beside the photograph in the manuscript studio, and download the same pages | **Done in code 2026-10-17 on `feature/finished-page-view-manuscript`** — owner's review of the live page: the editor and the HTML preview were being read as the result, and Export's book-style copies came from a different A4 flow. Now a third document view, Finished page, sets the active batch with the book's planner (cached per change) and shows the page's image with its fidelity notes and whether a re-read would set it line for line; Export offers the finished pages as PDF and Word built the same way. EL-165 | assistant |
| 43 | Lines everywhere: every reader-given line set as printed, with or without a measurement; the editor set like the page | **Done in code 2026-10-17 on `feature/lines-everywhere`** — owner's live review: words overflowed on the stained page (the measurement failed on the stains; the reader's lines were right). A block with printed lines is now always set line for line (measured places when the counts agree, the box at the book's pitch otherwise); an untrusted box follows the block before; a one-line heading stays one line, measured bold; a page of placed lines is closed up rather than run on. Edit text is set as the finished page is (serif, printed lines as editable lines, justified, italics, indents) and saves the text the lines make; Page preview is gone. Proven on the owner's stained page locally: 4/8/8/7/7/5/2 lines as printed. EL-166 | assistant |
| 44 | Calm the landing site and the signed-in first screens | **Live 2026-10-18** — owner's verdict: "too robust". Two agents in worktrees: PR #62 (site) — home reduced to one promise, two doors and three steps, other pages trimmed, stylesheet 921 → 661 lines, Home + 4 navigation; PR #61 (app) — Manuscript Overview is the batch's name, one sentence of standing and one next-step button with readiness folded away, lighter sidebars, E-Book Studio copy halved, sign-in one sentence. 1623 tests green on the merged main. `docs/LIBRARY_PLAN.md` written for the University of Ghana work | assistant |
| 46 | The programme: seven builds and three scouts in parallel worktrees, integrated through pull requests | **Live 2026-10-18** — map and status in `docs/PROGRAMME.md`; scout reports `SCOUT_PDF_DEPOSIT.md`, `SCOUT_FILM_NEWSPAPER.md`, `SCOUT_GATE_DEWARP_INHOUSE.md`; 1764 tests on the merged main. Step 45 is reserved for the window building the session-log hooks | assistant |
| 47 | Printed lines in the printed-book viewer's editor (PR #64) | **Live 2026-10-18** — corrections keep line endings; stale lines dropped on read-back (`keep_agreeing_lines`) | assistant |
| 48 | Searchable photographs and the repository package (PR #65, #67) | **Live 2026-10-18** — the page image with its text under it (render mode 3, proven selectable), `DepositMetadata` → `dublin_core.xml`, SAF zip with the PDF primary, ALTO 4.4/3.1 per page and METS per batch validated against vendored schemas; `lxml` added | assistant |
| 49 | The acceptance gate and the second reader (PR #66) | **Live 2026-10-18** — truncation, repetition, empty-on-ink hard; short-for-ink and lines-disagree soft; retry at high effort then failover; `MDCS_SECOND_READER=1` flags pages where two models differ by more than 2 % | assistant |
| 50 | The in-house reader (PR #68) | **In code 2026-10-18, not yet live** — provider `inhouse`: dots.mocr on a Modal L4 behind vLLM, mapped onto the block schema, geometry and gate applied; needs the owner's `modal deploy mdcs/cloud/reader_app.py` and `MDCS_INHOUSE_READER_APP` | assistant + **owner** |
| 51 | Measuring lines on stained and curved pages (PR #69) | **Live 2026-10-18** — Sauvola masking and a quadratic-baseline dewarp before measurement; the stained paste-up measures 4/8/8/7/7/5/2, the clean page stays 9/21/8; 0.28 s a page | assistant |
| 52 | The microfilm newspaper simulation (PR #70) | **Done 2026-10-18** — ten Chronicling America pages with reference ALTO (local), frame recovery (gutter within 0.35 %, polarity, skew under 0.11° on nine), bag-of-words and chunk scoring; the reader reads a seven-column page's first column and advertisements and abandons the centre (EL-167). Next: column-by-column reading, then the newspaper block kinds | assistant |
| 53 | Google sign-in switched on: the provider in Supabase, the line back in render.yaml, and a gate that checks before it offers | **Live 2026-10-19 14:17 GMT at `c820b51`** (PR #72). **First live Google round trip 2026-10-19 ~14:20 GMT:** the owner reached Google's account chooser for the Supabase project, approved, and came back to `mdcs.onrender.com/?error_code=signup_disabled` — Google and the PKCE return work end to end; Supabase refused because the Google address has no MDCS account and new sign-ups are off (by design, see below). The gate showed nothing (EL-169); `fix/provider-error-notice` makes it say so. Still to prove: a Google sign-in with an address that has an MDCS account. Earlier: owner direction: 'let's add the google auth to the site'. The button and the PKCE round trip have been in `mdcs/auth.py` since step 21; what was missing was configuration. The owner created the Google Cloud OAuth client (Web application, redirect URI `https://<ref>.supabase.co/auth/v1/callback`), enabled Google under Supabase Authentication → Sign In / Providers, switched **Allow new users to sign up** off there (so a Google account without an existing MDCS account is refused, which matters while EL-066 leaves one shared workspace), and confirmed Site URL `https://mdcs.onrender.com` and the redirect entry `https://mdcs.onrender.com/**`. Checked live 2026-10-19 14:07 GMT: `/auth/v1/settings` reports `external.google=true`, `disable_signup=true`. Code: `auth.offered_providers()` asks that same public settings endpoint (cached five minutes, 5 s timeout, a failed ask not remembered) and `_render_providers` draws only the configured providers Supabase reports enabled, holding all of them back while the project cannot be asked — the prevention EL-146 named. `render.yaml` restores `MDCS_OAUTH_PROVIDERS=google` behind it. Eight new `OfferedProviderTests`; `tests/test_auth.py` 63 passed. Records: DEPLOYMENT.md (Google and other providers), SECURITY.md, TASKS T-002, PROJECT_STATE, EL-146. **Still to prove:** the first live Google sign-in after merge and deploy, by the owner, with the same email as the existing account; and the reset email template (step 21 d) is unconfirmed. If the Google Cloud consent screen is left in Testing, the owner's address must be a test user or Google refuses | owner + assistant |
| 54 | Every account works in a workspace of its own, so new accounts can be let in | **In code 2026-10-19 on `feature/account-sign-in`** (written 2026-10-09 on `feature/account-workspaces`, never pushed; merged onto today's main and renumbered here) — owner direction 2026-10-19: users must be able to sign in with Google, which means new accounts, which means the shared workspace had to end first. the sign-in page said 'private to your account' and every account walked into the same project directory (EL-066, SECURITY Known Risk 1). Now `mdcs/workspace.py` decides the directory before the store is built and `app.py` is the one caller: no account service → the project directory as ever; the account named by `MDCS_WORKSPACE_OWNER` (Supabase id or email, case ignored) → the project directory, so the owner's 1,820 pages on the Render disk stay theirs with nothing moved; anyone else → `accounts/<id>`, created on first sign-in. The id must look like an id (`^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`) or the account is refused in one calm sentence — never dropped into the shared root; an unset owner setting grants the root to nobody. Every page already took its paths from the store, so nothing downstream changed. The gate lede now reads 'live in a workspace only your account can open'. `render.yaml` prompts for `MDCS_WORKSPACE_OWNER` (`sync: false`); `.env.example`, DEPLOYMENT, SECURITY, ARCHITECTURE updated. Tests: `tests/test_workspace.py` (three cases, twelve refused ids, the two-account denial EL-066 asked for) and `AccountWorkspaceTests` in `tests/test_app.py`. Added today on top of the 2026-10-09 work: `MDCS_ALLOWED_ACCOUNTS` (addresses and `@domains`; empty admits everyone) checked by `auth.account_admitted` on every draw, an account outside it signed out again with `NOT_ADMITTED_NOTICE` — the one thing between a public sign-in and public page reading on the owner's keys; `auth.sign_ups_open` reads Supabase's `disable_signup` from the same cached settings answer as the provider check; and the gate's caption 'New to MDCS? Continue with Google creates your account.' drawn only when sign-ups are open and no allow-list would turn the account away (nine new tests in `AdmittedAccountTests` and `NewcomerCaptionTests`). Owner's steps, in order: set `MDCS_WORKSPACE_OWNER` on Render to their own Supabase user id or email; then Supabase → Authentication → Sign In / Providers → 'Allow new users to sign up' on; then publish the Google consent screen (Google Cloud → Audience) so any Google account, not only test users, may sign in. EL-066 resolved, EL-170, ADR-021, T-036, D-OPEN-3 decided | assistant |
| 56 | The finished page carries its number once, where the photograph prints it; headings keep their alignment; index lines never wrap; one page per photograph | **In code 2026-10-21 on `fix/finished-page-furniture`, not deployed** — owner direction, looking at the e-book's finished page v beside its photograph: the page number sits where the original prints it, not at the head and the foot; 'Page' is not a big heading; lines do not wrap into other lines; the finished book has exactly as many pages as photographs went in, in their order; italics and bold as printed. Found (EL-172): readers file the folio a second time as a boxed running head on 489 of this book's sheets and never say where it sits; every cloud reading predates the alignment/emphasis/lines fields; index entries wrapped; a four-page contents was generated. Done: the numeral head is the folio and its box places it, the rest of the book's sheets settle unknown positions by page parity; `style` stands in for a missing alignment; index lines condense to 0.8 before they wrap (PDF horizontal scale, Word character scale); `regenerate_toc` and the new `generate_title_leaf` default off; the prepared-copy stamp carries `FINISHED_BOOK_VERSION`, so every cloud book shows 'Prepare' again after the deploy; the running-on page's spacer is bounded (EL-171), so E-Book 4 exports again. **2026-10-22:** merged as PR #75 (`f0434fb`), Render live 23:48 GMT, Modal v11 deployed by the owner from `01b0637`; the owner re-read the sourcebook with the current reader until the OpenAI account ran out of credits — 822 of 1,104 pages carry the new reading (lines, geometry, emphasis, folio position), 282 keep the old; the line-for-line pages then showed two more faults, fixed the same morning (EL-173: baseline spacing under the squeeze, a boxless page set by the planner). Then (EL-174): the planner was measuring in DejaVu Serif because of one '⁰' while the PDF drew in Liberation Serif — fixed; old readings get their lines measured at prepare time (`geometry_backfill`), the word fit onto them written and tested but off (`FIT_OLD_READINGS`) until consistent; the sourcebook's copy published to the app at 11:50 GMT (stamp ac686b09, 1,093 pages) after the owner's re-read ran out of credits at 822 pages; Modal v13 deployed from main adbd091. Verified: full suite 1,825 passed; book `2782009f` rebuilt offline from its live readings — 1,093 PDF pages for 1,093 photographs, pages v, vi, 740, 869 checked against their photographs. Not done, needs the owner: `modal deploy` the current workers and re-read for italics and line-for-line (no cloud reading carries emphasis or lines); then Prepare each book | assistant |
| 57 | Every page set line for line from its photograph, old readings included, without the reader | **In code 2026-10-22 on `fix/finished-page-furniture`, not deployed** — owner direction: no more money; fix the look of the books with what we have. Found and fixed (EL-175): the book was planned at 11.7 pt from the x-height where it is set in 10 pt, so every measured line was condensed and no old reading's words could be fitted; the lines were looked for inside the reader's boxes, which stop short of a paragraph's last line; an overlapping lower box took the paragraph's last line; a one-word line was dropped as a speck; a short line's baseline read low. Now: the size is calibrated from the reader's lines against their measured widths (10.11 pt on the sourcebook); the page's lines are found once over the text column and dealt to blocks in order, the reader's counts deciding ties; lone lines kept; baselines held to the block's grid; `fit_words_to_lines` on. Old readings get their lines measured at Prepare (`geometry_backfill`, `PageGeometry.method` marks the measuring so older measurements are redone). Verified: pages 743 and 869 measured to their printed counts exactly, rendered beside their photographs; six old-reading sample pages: 24 of 27 blocks fitted, no squeezing needed; suite green. Next: Prepare each book after the deploy (the first Prepare measures every page again, ~1 h on the worker for 1,104 pages); the fidelity checker's photograph side | assistant |
| 58 | The finished files are recorded the moment they are stored, and the worker has the time a 1,100-page book needs | **In code 2026-10-22 on `fix/prepare-record-before-scores`, not deployed** — every Prepare of the day ended in Modal's 1800 s cancellation while scoring (EL-176), after the files were stored and before the record was written, so the page said "stale" with the finished files in the bucket. Now `prepare_and_store` writes the record as soon as the files are stored (fidelity note "0 of N pages scored"), removes the old folders, then scores, noting progress every 100 pages; `prepare_book` may run two hours and `PREPARING_TIMEOUT_MINUTES` is 120 to match. Verified: three new tests, suite green. Sourcebook: the 18:57 GMT files for stamp `7fc7621dbcbf1d11` (1,093-page PDF, Word file, page map) are in the bucket; the record still points at 11:52 until written by hand or rebuilt under the new worker. Next: owner merges; Modal redeployed from a clean export of main; Prepare each book (first Prepare of an unmeasured book: ~1 h measuring + 20 min drawing + up to 1 h scoring) | assistant |
| 59 | The title page scaled to the book's column, centred lines never spread, every PDF line with its own word space, and Word printed lines condensed to fit | **In code 2026-10-23 on `fix/exporter-short-lines`** (EL-177), after the owner showed sheet 1 beside its photograph (19 of 100) and four Word pages with orphaned tail words and stretched lines. Five exporter defects fixed in `page_facsimile._layout_pass` (`SHORT_PAGE_SHARE`), `_printed_block`, `complete_book_export.LineForLineBlock.draw`, the Word printed-block writer (`WORD_LINE_FIT`, `docx_apparatus.set_character_width`); `FINISHED_BOOK_VERSION` 2026-10-23. Verified: 1,861 passed, 255 subtests, 83 s; pyflakes clean on the changed modules. Research behind it in `docs/BOOK_PRODUCTION_RESEARCH.md` (2026-10-23): checklist audit, read prices, open readers, tools, quality-gate design | assistant |
| 60 | Gemini as the reader: 3.8 Flash by default, request options from the environment, a same-page shoot-out | **In code 2026-10-23 on `fix/gemini-reader`** — the owner chose Gemini over OpenAI. `DEFAULT_GEMINI_VLM_MODEL` is `gemini-3.8-flash` (the account's models list of 2026-10-23 has 3.8 Flash, 3.5 Flash-Lite, 3.1 Flash-Lite, 4 Argon; no 3.8 Flash-Lite); `gemini_generation_options` reads `MDCS_GEMINI_SERVICE_TIER` (flex = half price, sheddable), `MDCS_GEMINI_MEDIA_RESOLUTION` and `MDCS_GEMINI_THINKING_LEVEL` and passes them to `GenerateContentConfig`; thinking tokens are counted as output in the usage so the cost is honest; Gemini rates in `cost.py` (standard tier, 2026-10-23). `scripts/mdcs_gemini_shootout.py` reads a sample of the sourcebook's pages through each variant (flash, flash-high, flash-minimal, flash-flex, lite, lite-high, argon) with MDCS's prompt and scores them against the stored terra readings (CER, emphasis agreement, line and block counts, unclear markers, latency, cost per page and per 1,104 pages); it refuses to start above `--budget-usd`. Five tests. Blocked on credit: the Gemini key answers 402 'prepayment credits are depleted' ($5 minimum top-up at ai.studio); then `run --pages 30 --variants flash,flash-high,flash-minimal,lite --budget-usd 2` (≈ $1), set the winner's options in the Modal secret with `MDCS_VLM_PROVIDER=gemini`, redeploy, re-read the 282 failed pages | assistant |
| 61 | The finished page follows the photograph's alignment: left-set blocks never spread, spreading only for lines that reach both edges, sliver measurements not believed | **In code 2026-10-23 on `fix/left-blocks-follow-photograph`** (EL-178), after the owner made the 2026-10-22 11:52 look the rule and a comparison of sheets 1, 3, 5, 11 across adbd091 / fcf2ee1 / d405e2e beside the photographs showed main right on 1, 5, 11 and wrong on 3. `page_facsimile._printed_block`: `spreadable` excludes left; `_lines_reach_both_edges` (EDGE_EM 1 em); `_measurement_is_slivers` (SLIVER_SHARE 0.6) falls back to synthetic boxes. Four tests. Verified: full suite green; sheet 3 re-rendered flush left and ragged; sheets 1, 5, 11 unchanged. Next pass (research of 2026-10-23, layout agent): decide alignment per block from the measured edges against the column — justified when all but the last line reach both, left when lefts match and rights vary, right when rights match, centred when |L−R| ≤ 0.5 em — with the reader's field only as fallback and `alignment_source` recorded; invariants to assert: line count = reader's, baselines within 0.15 pitch, edges within 0.5 em, no wrap, Tz ≥ 92 % unless flagged, folio once in its corner, page count = photographs, class stable under ±2 % jitter. Also: index letter heads centred as printed | assistant |
| 62 | The page never waits on a schema lock, and the database ends idle transactions | **Live 2026-10-23 16:27 GMT (database) and in code on `fix/schema-ddl-no-wait`** (EL-179), after the ebook page drew nothing: a session idle in a transaction for 41 min held `mdcs_pages` and the page's `alter table … add column if not exists` queued every reader behind it. Terminated the session; `idle_in_transaction_session_timeout = '10min'` on the `postgres` role. Code: `db._ensure_columns` reads `information_schema.columns` first and alters only when a column is missing, under `set local lock_timeout = '3000ms'`; a lock timeout is a `DatabaseError` the page shows as a warning. Three tests; the schema-vocabulary guard taught the catalog names. Open: which client leaves the `pages_in_order` transaction open | assistant |
| 63 | The reader's OpenAI path works on OpenRouter and Groq: OpenAI-only fields stay home, the schema goes as a format hint, the reply is parsed leniently | **In code 2026-10-24 on `fix/openai-compatible-hosts`** (EL-180). OpenRouter funded by the owner (\$10); page 50 of the sourcebook read through `google/gemini-3.8-flash` identically to terra (CER 0, emphasis 1.0) at \$0.016. Pilot of unread pages via `tasks.process_pages_locally` with `OPENAI_BASE_URL`=OpenRouter: first pilot 2 of 5 read (schema_version drift), second pilot after the fix in progress. Three tests. Open: image tokens through OpenRouter (12.5K at full size); a 1,600 px page returned no layout once | assistant |
| 64 | The fidelity measure finds the paper before it measures: a photograph's desk, binding shadow, page edge, bleed-through, dust and skew are not the page | **In code 2026-10-24 on `fix/fidelity-find-the-paper`** (EL-181), after the owner's report flagged 993 of 1,093 pages: sheet 1's photograph measured 12 lines from the top of the frame where the page has 10 from a quarter down. `measure_image` now finds the paper (border walk over surround-dark rows, a walk from the centre to the first brightness step, a row-by-row search for the page's thin tilted edge line), trims a sliver inside each found edge, measures within it as fractions of the paper, levels a skewed page by the shear that sharpens its row profile, parts runs of lines at the dips between them, and takes each line's reach through a stricter mask; the ink reference is taken against each tile's own paper. A rendering is returned whole and measures byte for byte as before. Reference sheets 1/3/5/11: photograph lines 12/17/40/21 → 10/16/38/31 against the renders' 10/16/38/30; scores 41/45/39/20 → 89/80/96/66. Five `PhotographTests`; the line-geometry stain test now expects the percentile mask to find every line. Open: a page curving away at the fore-edge still reads its right margin foreshortened | assistant |
| 65 | A stale finished copy is fetched once and shown as stale in a fresh session | **In code 2026-10-24 on `fix/show-stale-finished-copy`** (EL-182), after a re-read moved a book's content stamp and the e-book viewer showed plain text with "The finished page appears here once the book-ready files are prepared" although the workers' PDF was in the bucket. `_finished_copy` now reads `preparation_state` when the session holds no copy; a record with `pdf_key` and `built_at` under an older stamp is fetched once through `stored_prepared_files` (PDF and `pages.json` only, no docx) and shown marked `stale=True` with the existing "prepared before your correction" line; the attempt is remembered under `_LAST_FINISHED` with its stamp so nothing is downloaded on every rerun. A current copy and a record without files behave as before; the fidelity score line is unchanged. Three tests. To verify live after the merge: open a re-read book in a new browser | assistant |
| 66 | Index letter heads centred over the column, the cases flush at its left edge, the photograph's measured lines deciding where they show the label | **In code 2026-10-24 on `fix/index-letter-heads`** (EL-183), the remainder recorded under EL-178: on the Alphabetical Index (Part II sheets 11, 12) every build set "A", "B", "C" flush left with the cases indented one level under them, where the photograph centres the letter and sets the cases flush. `page_facsimile._label_placement`: the measured `line_boxes` decide when they hold the label's own line (centred over the entries' column → centred, entries level 0; otherwise where measured, entries indented only when they start a clear step to its right); without that, a label of ≤ 2 characters is a letter head (centred, entries flush) and a longer heading keeps the folio-731 rule (flush left, entries one level in). `IndexLine.centred`; `IndexBlock` centres the line in the PDF; Word writes a centred paragraph. Sub-entry levels unchanged. `FINISHED_BOOK_VERSION` 2026-10-24. Six tests. Verified: full suite green; harness render of sheets 1, 3, 5, 11 — sheet 11's letters centred and cases flush, sheets 1, 3, 5 unchanged. Open: the letter is bold in the photograph and plain in the v7 reading (no emphasis span) | assistant |
| 67 | A superseded scoring loop stops instead of overwriting the newer build's record | **In code 2026-10-24 on `fix/scoring-respects-newer-build`** (EL-184), found while two builds of the sourcebook overlapped after pages were re-read: the 14:01 build's notes kept clobbering the 14:28 build's record. `prepare_and_store` re-reads the record before every note and the final write; another build's stamp ends the loop. One test | assistant |
| 68 | Reading currency: every reading records its reader version; pages behind the reader are counted, priced and re-read on request; the files stay a draft until then | **In code 2026-10-24 on `feature/reading-currency`** (EL-185), after the owner's "every fix that was done for one book should affect all the books": four of the five cloud books (757, 729, 747 and 82 pages) were read under an older reader and set as plain roman; only 2782009f's 828 pages carry italics, alignment and printed lines. `LayoutDocument.prompt_version` is set from `VLM_PROMPT_VERSION` on all four reader paths; `db.reading_census` / `db.pages_behind_reader` (no version = behind, unless a block carries the `alignment` only the reader writes, or the page is folios only — the 2026-10-22 re-read recorded no version either); census as computed read-only 15:20 GMT: 21c849d4 757 behind of 757, c855c530 726 of 729, a1159938 747 of 747, 2782009f 0 of 862, 1f556cd2 0 of 19; `db.requeue_pages` moves only `status` to `pending` and the book to `ready`, so the existing dispatch reads them; a failed re-read keeps the old reading and shows as read with a warning. Under the counters: the count, the reader name, the price at `cost.REREAD_USD_PER_PAGE` (1.7 ¢ a page, the dearer measured route) and "Read those N pages again"; nothing is read without the click. The review names the pages as a thing to check and the files keep `-draft` while any page is behind. Tests in test_vlm, test_cloud_db, test_cloud_pipeline_page, test_cloud_store_adapter, test_cloud_publication_gate. To verify live: open each older book and read the caption's count against the census | assistant |
| 69 | The reader to use: gpt-6-luna through OpenRouter, chosen on the owner's own pages | **Measured 2026-10-24** — `scripts/mdcs_gemini_shootout.py run --via openrouter` on 8 evenly spaced pages of the sourcebook against the stored terra readings: openai/gpt-6-luna (low effort, detail original) CER 0.0018, emphasis agreement 0.70, line/block counts closest to terra, \$0.00153 a page → \$1.69 per 1,104 pages (\$1.55 with explicit prompt caching: the 3,252-token prefix is read from cache, the image not written); google/gemini-3.8-flash via OpenRouter CER 0.0096, emphasis 0.42, one page failed, \$12.62 per 1,104; claude-haiku-5.5 drifts off schema (Anthropic refuses our json_schema format; alignment 'justify', box y 1.01), \$2.26; gemini-3.5-flash-lite worst tail (CER 0.138, emphasis 0.22); qwen3-vl-235b looped to the output cap. Gemini through OpenRouter never caches. Acted the same hour: both running re-reads (sourcebook 276 pages, the 82-page book) restarted on Luna. Next: an `openrouter` provider so the cloud workers read through it by default; Google direct stays the fallback when its billing is restored | assistant |
| 70 | An `openrouter` provider: the chosen reader as its own service, not an overwritten OpenAI key | **In code 2026-10-24 on `feature/openrouter-provider`.** `mdcs/vlm.py`: `OPENROUTER_BASE_URL`, `DEFAULT_OPENROUTER_VLM_MODEL = openai/gpt-6-luna` (`MDCS_OPENROUTER_VLM_MODEL` overrides), `OPENROUTER_API_KEY` resolved by the EL-162 rules with issuer `sk-or-` judged before `sk-`, so an OpenRouter key filed under `OPENAI_API_KEY` reads through OpenRouter; `create_openai_client(base_url=)` and `create_openrouter_client`; the reading is the OpenAI path (EL-180: plain `responses.create`, json_schema format, no `verbosity`, lenient parse) recorded as provider `openrouter` on the result and the document; `select_vlm_provider` prefers OpenRouter when its key is present, then OpenAI, Claude, Gemini, in-house; first in `VLM_PROVIDERS`, so the fallback chain and `MDCS_VLM_FALLBACK_PROVIDERS` accept it; diagnostics branch; `ACCURATE_AI_PROVIDERS` and the reviewer labels know it. Nine tests in `tests/test_vlm.py`; the chain tests now see the OpenRouter attempt. One paid read, sourcebook page 50 (19 MB PNG) through the provider with nothing else set: `openai/gpt-6-luna`, low effort, detail original, 7 blocks, 39 lines, gate clean, 32,868 input tokens (3,252 read from cache) + 2,242 output, \$0.00486, 150 s. Next: `OPENROUTER_API_KEY` into the Modal secret, redeploy from a clean export | assistant |
| 75 | Centred blocks stay centred where the photograph centres them: a heading-only page is judged between its own outermost blocks; a block the reader read as centred stays centred near the middle | **In code 2026-10-31 on `fix/centred-blocks-follow-photograph`** (EL-193), from the owner's screenshot of Volume Two (Part I)'s title page, set left block by block before it goes to the publisher. `_layout_pass` judges a page with no body paragraph between its own outermost boxes; `_alignment_from_edges` keeps a reader-centred block centred within `READER_CENTRE_SHARE` (12%) of the middle. `FINISHED_BOOK_VERSION` → `2026-10-31a`, so all five cloud books rebuild. Census on every page of the five books; sourcebook sheets 1, 3, 5, 11 unchanged; 1,966 passed, 255 subtests. |
| 76 | An index letter head's bold stays on the letter, not on the first letter of each entry under it | **In code 2026-10-31 on `fix/index-letter-bold-stays-on-letter`** (EL-194), found checking Volume Two (Part I) for the publisher after step 75. `index_lines` gives entry lines the block's emphasis without the label's own spans. `FINISHED_BOOK_VERSION` → `2026-10-31b`. Census of every index line's emphasis in the five books: 41 stray bold letters removed, nothing else changed. |
| 77 | Askew and sideways photographs: wide blocks at the right margin keep the reader's alignment; a page photographed on its side is turned upright | **In code 2026-10-31 on `fix/wide-blocks-and-sideways-pages`** (EL-195, EL-196), from the page-by-page review of Volume Two (Part I) for the publisher. `WIDE_SHARE` in `_alignment_from_edges`; `_upright` in `complete_book._items_from_document`. `FINISHED_BOOK_VERSION` → `2026-10-31c`. Checked beside photographs: a1159938 pp. 3, 6, 21; 21c849d4 pp. 79, 150; c855c530 p. 323. Open: margin notes on Volume One's sideways pages crowd the text. |
| 78 | Security review after the repository went public: session table closed, packages brought up to date, protective headers, owner check at the door | **Live database closed 2026-12-12; code on `fix/security-hardening`** — EL-197, EL-198. No key was found in 1,616 published objects. Suite: 1,984 passed, 278 subtests (Python 3.11, versions of `constraints.txt`); `pip-audit` clean. The Caddy headers were not run locally (no Caddy or Docker on the machine); the image build validates the file. **The web service has been suspended by Render for billing since 2026-11-30 20:49 GMT**; database, bucket, Modal workers and sign-in service answer | assistant + **owner** |
| 79 | The site and the application on Modal, after Render suspended them over a bill; unused page images reported; the records searched instead of read whole | **Live 2026-12-12 on Modal** at https://rose-scottman--mdcs.eu-west.modal.run (EL-199, EL-200, EL-201, ADR-022). Checked from outside: `/`, `/how-it-works/`, `/_stcore/health` and `/?app=ebook` 200, a wrong page 404; headless Chrome draws the sign-in page 8.5–14 s after a cold start and 2.3 s warm, websocket 101. Checked inside the container: bucket, database and page workers reached, five books listed in 0.25 s, `/data` writable, one account admitted. **Not checked:** signing in, opening a book, downloading a PDF, uploading (the R2 rule refuses the new address, preflight 403), the comparison viewer (its largest message measured 1.36 MiB on 228 photographs, against Modal's 2 MiB). 1,999 passed, 281 subtests on the versions of `constraints.txt`, after merging PR #105. No paid reads; nothing deleted |


Steps 2–6 are complete and the service is deployed. The 20-page pilot proved
R2, Postgres and Modal working together, unattended, with correct page order
and both editions built — but it drove `ingest` directly, so what remains
unproven is the browser path *from Render*: the upload panel minting its
destinations and PUTting to R2 from `mdcs.onrender.com`. The Render
container's own Modal authentication is now proven by a successful one-off
remote invocation.

**The browser path was then exercised by the owner, and it failed.** A
700-photograph upload produced a 45-page book. That is the whole of step 9:
the pipeline decided the upload had ended during a forty-second lull, planned
the book from what had arrived, and the resulting whole-app rerun tore the
upload panel — and the 618 files still queued inside it — off the page. The
finished book then refused to export at all, because one call built the Word
and PDF editions together and the PDF's missing font discarded both. Both are
fixed in code and neither fix is live.

**Step 10 is what an audit of that fix then found.** Step 9 made the upload
survive; it did not make the *pipeline* survive, and five further faults were
sitting behind it. The pipeline had no clock but an open browser tab, so a
person who closed the tab as the panel invites them to left a fully planned
book that nothing would ever read (EL-100). Every status change was an
unconditional write, so two watchers could both fan the same book out and pay
for every page twice (EL-101). A book at `reading` had no exit but success,
so a lost fan-out wedged it for ever with the recovery code unreachable
(EL-102). The panel's own advice to re-choose failed files wrote them over
the opening pages of the book (EL-103). And a finishing marker could still
speak for an upload that was still going, which is EL-097's loss by a second
road (EL-104). All are fixed in code and none is live. **Do not attempt step
7 until steps 9 and 10 are deployed.**

The pilot also surfaced EL-095: one page fell through to the Gemini fallback,
read correctly, and returned less structure than its neighbours. Nothing
reported a problem, because nothing was wrong by any count the pipeline
keeps.

`scripts/mdcs_doctor.py` reports which credentials are present (names only,
never values) and whether the pipeline would start; `--check-connections`
contacts the bucket and the database for real, reading only; `--check-upload`
writes a probe object, reads it back, deletes it, and sends the browser's own
CORS preflight for `--origin`. It is the first thing to run when something
does not work — and for anything upload-shaped it is `--check-upload`, because
the reads-only check passes with a token that cannot write a byte (EL-080).

**What went wrong first, and it was not what this section predicted.** The
prediction here was the bucket CORS rule. The browser agreed — three
`No 'Access-Control-Allow-Origin' header is present` errors — and both were
wrong. The rule is correct; the R2 token has Object *Read* only, and R2 omits
the CORS header from its own 403, so a permissions refusal reaches the browser
looking exactly like a missing bucket rule. Full account in EL-080. Read it
before diagnosing any upload failure, because the browser's message cannot
tell these two apart and `--check-upload` can.

**Still to expect:** a mistyped secret name
(`MDCS_OBJECT_STORE_ACCESS_KEY_ID` and `MDCS_OBJECT_STORE_SECRET_ACCESS_KEY`,
exactly); a database role that is not the table owner, which now fails loudly
rather than storing nothing; and a process still running with the `.env` it
started with (EL-079).

**Known-untested at this point:** Modal is deployed; one-page remote fan-out,
unattended 20-page continuation and multi-page ordering are proven. The live
browser upload and 700-page scale remain untested. The bucket and Postgres
pooler have also been exercised live — see below.

**Storage is fully verified (2026-08-30).** The bucket, its CORS rule, and a
token that can actually write all check out:

```
.venv/bin/python scripts/mdcs_doctor.py --check-upload
  [  ok  ] the token can write to this bucket
  [  ok  ] the object was there when read back
  [  ok  ] the bucket allows PUT from http://localhost:8501
  [  ok  ] the probe object was deleted again
```

Getting there cost two wrong beliefs, both recorded in EL-080: that the
browser's CORS error meant the CORS rule was wrong (it was a 403 with the
header stripped), and that an R2 token's permission cannot be edited after
creation (it can — R2 > API > Manage API tokens > Edit, and the keys survive).
When deploying to Render, the same credentials go in its environment, and
that origin must be added to the bucket's CORS rule;
`--check-upload --origin https://<the render url>` tests it from here without
deploying anything.

**Postgres is live (2026-08-30).** The first real connection attempt failed
with `failed to resolve host 'db.<ref>.supabase.co'`, which was not a typo:
`MDCS_DATABASE_URL` held Supabase's *direct* connection string, whose host has
an `AAAA` record and no `A` record, and the machine is IPv4-only. `.env` now
holds the transaction-pooler string
(`postgres.<ref>@aws-1-eu-west-1.pooler.supabase.com:6543`). Verified against
the live database: `mdcs_books` and `mdcs_pages` already exist, and
`db.list_books()` returns `0` books through the app's own code path. The
region and generation (`aws-1`, not `aws-0`) are assigned per project and
cannot be guessed — a Render deployment needs the same string, set as an
environment variable there. `.env.example` had contradicted
`docs/DEPLOYMENT.md` on this point and has been corrected; see EL-078.

## The site in front of the application (2026-09-02)

Until this date the deployed service answered *every* address — `/`,
`/robots.txt`, `/sitemap.xml`, a mistyped URL — with the same 7 KB Streamlit
shell, HTTP 200, whose source read `<title>Streamlit</title>`. That is what a
crawler indexed and what a chat window showed when the link was pasted. The
application could not fix it: Streamlit fills its HTML in from JavaScript
after the page loads, so `st.set_page_config` never reaches the served
document.

Two changes, in two places:

- **A static site**, `site_src/` → `site/`, published as the free
  `mdcs-site` service in `render.yaml`. Six pages with their own titles,
  descriptions, canonicals, breadcrumbs, JSON-LD, share cards and alt text,
  plus `robots.txt`, `sitemap.xml`, `llms.txt`, a favicon and a real 404.
  They ship **no JavaScript**; the workspace costs about 2.1 MB of it before
  drawing anything, which is a poor way to read a paragraph about whether the
  product suits you.
- **`scripts/brand_app_shell.py`**, run by the Dockerfile, which rewrites
  Streamlit's installed `index.html` to carry MDCS's title, description,
  social card and a `noindex` directive. It runs again with `--check`
  immediately after, so a Streamlit upgrade that moves the anchors fails the
  build rather than silently restoring the framework's name.

`scripts/build_site.py` is also the site's linter and refuses to write output
on a duplicate title or description, a page with more or fewer than one
`<h1>`, an `<img>` without `alt`, a dangling internal link, or placeholder
text. `site/` is committed and `tests/test_site.py` fails if it drifts from
`site_src/`, so Render needs no build step.

**Deliberately absent, and not an oversight:** no analytics or cookies, no
`LocalBusiness`/`Review`/`AggregateRating` structured data, no testimonials,
no case study, no team photograph. MDCS has no premises and has not yet read
a book for anybody; asserting otherwise to a search engine would be false.
The 700-page pilot is what turns that into real material.

Owner decisions still open are listed at the end of `docs/WEBSITE.md`: a
custom domain, a contact address for the privacy page, and whether to load
analytics at all.

## The page that did not look like its photograph (2026-09-03)

The owner put the cloud PDF of page vii beside its photograph (05:18 GMT)
and asked why they looked nothing alike. The direction that followed is the
rule the E-Book Studio now works to: **the output page looks like the
photographed page** — the same space, the same type size, the same emphasis,
one page per page, and nothing on it the photograph does not show.

What was wrong, in order of damage, and what changed:

- **The face.** Render has no Times New Roman, so the PDF fell to DejaVu
  Serif, 27.9% wider on the same text. Page vii's 346 words fit a Times
  page with 0.7 in to spare and overflowed a DejaVu one by 1.1 in, so one
  photographed page became two PDF pages, both numbered "v", and every page
  after them changed sides. Local proofs never showed it because macOS has
  Times. `assets/fonts/` now carries Liberation Serif (OFL; four faces),
  metric-identical to Times and covering the Ghanaian and phonetic letters,
  first in the candidate list on every machine. EL-112.
- **The folio.** The reader read "vii"; the parser accepted digits only; the
  front matter was renumbered by counting from the title page and "v" was
  printed without an estimate mark. Roman folios are now parsed, kept as a
  sequence apart from the arabic one, and printed as read; an unnumbered
  sheet among them is estimated as "vi?". EL-113.
- **The page itself.** Running heads composed from the title, drop folios,
  forced recto openings, italic-indented set-off passages, conventional
  indents, no emphasis. The reading schema now carries `emphasis` spans,
  per-block `alignment` and the printed folio's position (prompt
  `mdcs-layout-v7-emphasis-alignment`; old readings validate and render
  plain). `mdcs/page_facsimile.py` derives the book's one body size and
  leading from its own paragraphs (word-weighted medians of per-block
  fits), a text block from the median box extents, and places every block
  relative to the page's first block, scaled by the page's own text width,
  never overlapping; headings take their size from their width, set-off
  passages keep the body size, alignment comes from the reader or the box,
  and a page that would overflow closes its gaps and then tightens leading
  and size in small steps before it is ever allowed to run on. Both
  exports follow the plan; the page's own running header and folio are the
  only furniture. EL-114.

Verified: 1,068 tests green (`.venv/bin/python -m pytest tests -q`); the
real 49-page pilot (book `c855c530`) read from the pipeline database and
built locally — PDF in 0.3 s; 45 planned pages, 48 PDF pages because the
generated contents (99 entries) runs to four; no photographed page ran on
(a page that fits is one flowable and cannot), two pages squeezed (gaps
closed on one, leading 0.94 on the other); pages v–viii rasterised and
compared with their photographs: same paragraphs, signature at the right,
note centred, folios as printed at the foot. The Word file opens in macOS
`textutil` (11,196 words) with 45 sections, one per planned page, at
6.75 × 9 in and exact leading throughout.

Not yet true, and worth knowing before the 700-page run:

- **Emphasis exists only in new readings.** The pilot's pages were read
  under prompt v6 and carry no `emphasis`, so case names still print roman
  until those pages are read again (about 4¢ a page).
- **The reader's boxes are the layout's evidence.** They were good on this
  book (page 6's boxes matched the photograph within a few per cent), but
  a reader that draws them loosely will loosen the spacing. Short blocks'
  boxes are padded by every reader, which is why set-off passages are not
  sized from them.
- **A first line labelled as a running header** (the reader did this on
  page 8) now prints at the head of the page instead of being dropped. Right
  place to look next in the prompt.
- **The photograph's aspect is assumed 4:3** in the cloud path, where image
  dimensions are not stored; vertical spacing scales with that assumption.
- **Nothing is committed or deployed.** The S-033 window holds the upload
  files in the same tree; this work touched none of them.

Research behind the font choice and the layout method is in
[`FACSIMILE_RESEARCH.md`](FACSIMILE_RESEARCH.md).

## Signed in, and staying that way across a reload (2026-09-11)

A hard refresh signed the owner out. So did each of the morning's two
deployments, which is how it came up twice in an hour. The cause is not a
bug in `mdcs.auth` but the thing it was built on: `st.session_state` lives
for one WebSocket connection, and a reload asks for a new one.

What now survives a reload is a cookie holding 32 random bytes. That value
means nothing on its own — its SHA-256 is the primary key of `mdcs_sessions`,
and the Supabase access and refresh tokens live in that row, on the server.
So the security note at the top of `mdcs/auth.py` is still true, a stolen
cookie can be cancelled by deleting one row instead of waiting an hour for a
token to age out, and a leaked backup of the table is a list of hashes.

Three Streamlit facts shaped it, all recorded in EL-121: the server can read
cookies (`st.context.cookies`) but has no way to write one, so the write is a
script in a zero-height iframe reaching `window.parent.document`; signing in
ends in `st.rerun()`, so the instruction to the browser is queued and said on
the next run; and Supabase refreshes its access token hourly, so the row is
written through in place rather than minting a cookie each time.

The table is created on first use (`db.ensure_session_table`), the way the
correction columns are, so an existing deployment needs no manual SQL. It is
revoked from `anon` and `authenticated`, has row-level security on, and is
kept out of the commented "grant it back" example at the foot of
`schema.sql` — a session row is a credential. Sessions last thirty days of
absence, slid forward on every visit.

Not verified in a browser: the cookie write goes through a component iframe,
and no browser could be driven from this sandbox. The unit tests cover the
server half and a stand-in browser; the first real reload after deployment is
the test that matters.

## The pipeline that stopped because the bill did (2026-09-11)

**Nothing in the cloud pipeline has run since 2026-09-10 15:50 GMT.** Modal
refuses every call from this workspace with
`ResourceExhaustedError: Function call failed: workspace billing cycle spend
limit reached`. That takes the two-minute `sweep` with it, so the pipeline has
no clock either. **Only the owner can clear this**, in the Modal dashboard
under the workspace's billing / usage spend limit. Nothing needs re-uploading
and nothing is lost; once the limit is lifted the sweep resumes within two
minutes and takes the waiting book on its own, because it is long past its
thirty-minute inspection timer.

Book `21c849d4…` — the sourcebook, Volume One (Part II) — is the book waiting.
757 photographs (125 MB) reached R2 between 07:28:38 and 07:36:04 GMT on
2026-09-11 and the browser wrote its completion marker, so the upload itself
was clean. The book has been at `inspecting` since 07:36:09 with no page
stubs, no total, and an empty `error` column; the interface shows "Counting
the pages…" and can show nothing else. Its `updated_at` moved to 08:06:09 —
exactly `INSPECTION_TIMEOUT_SECONDS` later — which is the stall retry firing
and being refused in the same silence. It will keep doing that every half
hour until the ceiling is lifted.

Two things this cost, both recorded. The refusal was invisible to the person
watching — **fixed and deployed the same day**: a refused spawn is now written
to the book's own error in the owner's words, from every caller including the
half-hourly stall retry, so the page says "This book stopped before it
finished" with the reason instead of counting for ever, and the book inspects
itself again the moment the service answers (EL-115). And `modal app logs`
prints nothing from the CLI, so the true liveness signal for the worker app is
the *last used* date of the `mdcs-secrets` secret.

Appearance, in the same window: the delete control on the Cloud reading page
was drawing a solid dark patch with an invisible label beside the book's
title, and the progress rail drew its empty track dark, so a book at nought
sat under a bar that looked full. Both are Streamlit elements that no rule in
`mdcs/styles.py` named — a popover trigger is not an `stButton` — and the
first correction targeted a BaseWeb progress bar this Streamlit does not
render, which is valid CSS that matches nothing (EL-116). Fixed against the
test ids read out of the installed frontend bundle, with `tests/test_styles.py`
guarding both appearances. Live in `8257a41`, Render deploy
`dep-dahruqtg1s2s73d6g460`, 08:45:42 GMT.

Also uncovered and not fixed: on Streamlit 1.63.0 — what `streamlit>=1.60,<2`
resolves to today, so what Render builds — 41 tests fail before any MDCS code
runs, identically on a clean `git archive HEAD` export (EL-117). `.venv` was
empty when this window looked.

## The 731-file upload, and what stopped it (2026-09-03)

The owner tried the sourcebook again through the live page on the evening of
2026-09-02 (book `c855c530…`, created 22:43:12 GMT, 731 files chosen). The
finished book had 49 pages; the three strays that landed when the line
returned (`0051`, `0053`, `0054`) were read at 05:30 GMT on 2026-09-03 and
it now has 52, out of order. This is the sequence, from the bucket's object
timestamps, the panel's own marker, the database, and Render's logs; nothing
here required reading a page.

| When (GMT) | What |
|---|---|
| 22:44:04 – 22:48:10 | Slots 0000–0049 land, except 0048. Four workers, about twelve files a minute. |
| 22:48:10 – 23:00:31 | Nothing lands. The panel shows four files at 100%, 95%, 13% and 83% (screenshot 22:48:59). Heartbeat PUTs and Render health checks both time out in the browser — the owner's link, not the services: Render's instance never restarted and served no 5xx. |
| ~22:50:40 | The heartbeat is 150 s stale; the server stops believing the panel. |
| ~22:51:10 | The newest object is 180 s old; the settle timer says the upload ended. The sweep plans the 49 files present. |
| 22:53:43 – 22:56:45 | The 49 pages are read; the book is `complete`. The panel is still on screen with 682 files queued. |
| 23:00:31 – 23:02:15 | The line returns; the three in-flight requests land (0053, 0054, 0051). The marker's last word: expected 731, stored 50, failed 2. |
| 23:02 | The tab's websocket reconnects. Streamlit discarded the session after 120 s, so the browser gets a fresh one: signed out, panel unmounted, queue gone. |

Three layers failed, and each has a fix in the working tree:

1. **The panel could not tell a dead socket from a slow one.** A request on a
   connection that has died waits for minutes without failing, and with one
   per worker the upload stood still; the retries that did happen were spent
   inside the outage. Now a transfer with no progress for 60 s is abandoned
   and resent, a failure with no status is probed with a heartbeat, and if
   the line is down every worker shares one wait of up to 30 minutes that
   costs no retry. EL-110.
2. **The server read silence as the end.** A heartbeat past its grace fell
   back to the settle timer, and the timer cannot tell "the tab closed" from
   "the line dropped". The S-028 window's rule replaces the guess: a book
   whose panel announced 731 files is not planned until slots 0–730 all
   exist, a partial finished book hides its exports and says so, and a
   failed file keeps its numbered slot for the retry. EL-109 (theirs).
3. **The session did not outlive the dropout.** `disconnectedSessionTTL` is
   now 7200 s in the image and the local config, so a reconnect inside two
   hours lands in the same session, still signed in, with the panel still
   drawn. Whether the browser keeps the iframe's file list across that
   reconnect has not been watched yet. EL-111.

**Two of its pages were read by Gemini, not OpenAI** — pages 6 and 48,
files `0005` and `0047`, which the viewer shows as "Read by gemini". That
is the per-page fallback doing its job, not a credit problem: the OpenAI
account answered a probe on 2026-09-03 with full headroom, and 50 of the 52
pages went through it. What the fallback hides is that Claude, the first
leg of the chain on the worker, has no credit and fails every call, and
that the reason OpenAI failed on those two pages was never recorded.
EL-112.
On the owner's direction (05:47 GMT, 2026-09-03) Claude is being taken
out of the chain rather than funded: done in `render.yaml`, `.env`, the
README and the live Render environment (which applies at the next
deploy). **Still to do by the owner:** add
`MDCS_VLM_FALLBACK_PROVIDERS=gemini` to the `mdcs-secrets` secret in the
Modal dashboard — the assistant's sandbox will not write a production
secret. Until then a page that needs a fallback on the worker pays a
failed Claude call first.

**What the owner should do with `c855c530…`.** Finish it in place — the
owner's own direction (05:05 GMT), and cheaper than starting again. Live
since 05:52 GMT on 2026-09-03 (`7dc7ab1`, Render and Modal both). Open the
book: it says the upload stopped at
52 of 731 places and offers **Finish this upload**. Choose all 731 files
again, first to last. The panel reports "52 already there, not sent again"
and sends the other 679 to their own places; if the line drops, leave the
tab open and it carries on by itself. When the last file lands the book is
re-planned by slot order — photograph 48 becomes page 49, the old page 49
moves to 50 with its reading unchanged, the three strays move from 50–52
to 52, 54 and 55 — and the 679 unread pages are read (about $25, roughly
15 minutes). **Add more pages to this book** remains the way to add a
second sitting's photographs to a finished book.

## Upload capacity (2026-08-30)

The upload panel used to take 60 files per visit and refuse the whole
selection above that, which made the long book — the case the cloud pipeline
exists for — the one it could not handle. The limit came from the payload
encoding rather than from anything external: one complete pre-signed URL per
slot, inlined into the page. `objects.compact_upload_pool` now sends what the
slots share once, so:

| | before | now |
|---|---|---|
| Default pool | 60 slots | 1200 (cap 5000) |
| Bytes per slot | ~550 | ~83 |
| Payload in the page | 31 KB for 60 | 98 KB for 1200 |
| Minting time | — | 0.30 s for 1200 |
| Upload URL lifetime | 1 hour | 6 hours |
| More files than slots | refused everything | uploads what fits, says what is left |
| Uploads in flight | 4, fixed | 8, or 16 on a fast line, 4 on a weak one, 2 under Data Saver |
| A file that fails | left for the person to re-add | retried 3× with backoff, if the failure could pass |

The TTL moved with it: 1200 photographs is around 1.4 GB, which is 93 minutes
on a 2 Mbps line, so the old hour would have expired mid-upload. Details and
the two near-misses in the encoding are in EL-081.

Concurrency is chosen in the browser from `navigator.connection.downlink`,
because the right number is not one number: a fast line needs more requests
outstanding to stay busy, while a weak phone connection made to run sixteen
at once just divides the same bandwidth into sixteen slower and more
timeout-prone uploads. Browsers that report nothing — Safari, Firefox — get
the base figure of 8. Retries cover only failures that could plausibly pass
on a second attempt: a dropped connection, a 429, a 5xx. A 403 is an expired
or wrong signature and a 404 is the wrong URL; repeating those would turn one
clear failure into four slow ones.

`tests/test_cloud_uploader.py` runs the panel's own `expand()`, `retryable()`
and `concurrency()` under `node`, and `node --check`s the whole shipped
script — Python can assert on the template as text all day and never notice a
missing bracket, and a broken panel fails silently inside its iframe. All of
that skips where `node` is absent, so a machine without it loses those checks
silently — worth knowing when reading a green run elsewhere.

## What an upload may be (2026-08-31)

The intake was audited against a 26-format matrix rather than by reading
it. Nothing anywhere consults a file extension: the upload keys carry none
(`books/<id>/source/<batch>/0000-upload`), the browser's picker has no
`accept` filter, and both readers decide what a file is from its first
bytes. So "it failed because the file was not a PDF" is not a failure this
system can have.

The matrix did find four things, fixed in the same change:

| Upload | Before | Now |
|---|---|---|
| Dual-camera phone photograph (MPO) | 2 pages — the second lens | 1 page |
| Animated GIF / WEBP, Photoshop layers | one page per frame | 1 page |
| Multi-page TIFF from a scanner | one page per sheet | unchanged |
| Camera raw — CR2, NEF, ARW, DNG | refused | the photograph inside it |
| Word / EPUB / zip of page photographs | "unzip it yourself" | its pages |

The rule that replaced `n_frames` is `mdcs.intake.page_frames`: a frame is
a sheet of paper only in the formats a document scanner writes (TIFF, DCX).
Both pipelines call it, and both call `member_holds_pages` for archives, so
a book planned in one process and read in another cannot disagree about
what is inside it — `tests/test_cloud_documents.py::ArchiveAgreementTests`
holds that. Word's own bullets and logos are not pages: an image inside a
container must be at least 400 px on its longest edge.

Deliberately still refused, each with a message saying what to do instead:
SVG (a drawing in text form — no rasteriser is installed), video, and a raw
file carrying no embedded photograph. Full account in EL-082.

Verified: `.venv/bin/python -m pytest tests -q` → **737 passed, 24 subtests
passed**.

Startup verification after the book-ready export change:
`.venv/bin/streamlit run app.py --server.headless true --server.port 8501`
started successfully and `curl http://127.0.0.1:8501/_stcore/health` returned
`ok`. The local app was restarted; no live deployment was attempted.

One live Supabase pooler probe on 2026-08-31 succeeded for `list_books()` and
then stalled on the fresh connection for `book_progress()` beyond a bounded
12-second diagnostic. Its external cause is not established. Database
connections now carry a ten-second driver timeout and the cloud page converts
that failure into a visible **book library did not answer** message with a
retry button, rather than an indefinite Streamlit loading state (EL-087).

## Modal, in use rather than merely deployed (2026-09-02)

The app `mdcs` is deployed with `inspect_book`, `process_page` and
`read_book`; `mdcs-secrets` carries nine named settings. The first remote
invocation ran in 8.4 s and returned the right shape, establishing container
start, the image, secret delivery and Postgres reachability from inside
Modal — everything except the vision call. It was made against a book with no
pending pages precisely so that it read nothing and wrote nothing.

`modal` must be installed in **`.venv`**, not only wherever the CLI lives.
The deployment was made with a pyenv interpreter that had `modal`; the
application imports it from `.venv`, so `modal_configured()` stayed False and
the pipeline kept doing every page locally while looking deployed. See EL-092.

The calling APIs were checked against the installed client (modal 1.5.5)
rather than assumed: `Function.from_name(app, name)`, `spawn_map(*iterators)`,
`map(..., return_exceptions=)`, `spawn`, `Retries` and `Secret.from_name` all
exist and match how `mdcs/cloud/ingest.py` and `mdcs/cloud/modal_app.py` use
them. `spawn_map` takes one iterator per positional parameter, which is what
`start_reading()` passes.

`spawn_map` is now exercised end to end. On 2026-09-02 a disposable synthetic
one-page image went through the same `ingest.start_reading()` path as a book:
R2 object and Postgres rows were created, the dispatch mode was `modal`, the
page moved from pending to running to done, and the stored result identified
OpenAI `gpt-5.6-terra` with 13 words. The run took about 43 seconds including
cold start and polling. All temporary object and database records were then
deleted. No manuscript material was used or sent.

This proves the deployed image, secret delivery, R2 read/write, Supabase
transaction-pooler access, OpenAI vision request, structured result and
database write. The later 20-page unattended pilot proved continuation,
ordering and both edition exports: 20/20 done in 46 seconds wall time, with
zero failures and all temporary data removed. A Render one-off job then proved
that the live web container imports the Modal client, authenticates with its
dedicated token and completes the harmless zero-page `read_book` invocation.
What remains before a 700-page book is a short upload through the live browser
itself, followed by the scale run.

## The 700-page upload, and what it cost (2026-09-02)

The owner sent 700 photographs through the live page. The book came out with
45 pages in it. Both halves of that were measurable afterwards, and both are
recorded here because the numbers are the argument.

**What the audit found.** 82 non-empty source objects in the bucket; 45 of
those keys represented in `mdcs_pages`; 37 stored objects with no page row at
all. Object timestamps run from 05:27:49 to 05:35:44, and the book reached
`complete` at 05:35:50 — six seconds after the last object landed. Between
slots 0040 and 0041 there is a 40-second gap, and the sources recorded on the
book row stop at slot 0044.

**What that sequence means.** `UPLOAD_SETTLE_SECONDS` was 25. The 40-second
lull passed it, so `advance_book` planned the book from the 45 files present
at that instant. Everything arriving afterwards landed in a prefix nothing
would look at again, because `discover_uploads` was only ever consulted while
a book was `awaiting_upload`. Reading those 45 pages then finished, the
progress fragment crossed its terminal boundary with `st.rerun(scope="app")`,
the whole page redrew, and `_render_upload_step` was not called for a book
that was no longer awaiting an upload — so the component iframe was
unmounted, and with it the queue holding 618 files that had never left the
owner's machine.

**What changed.** The browser now writes two objects of its own under
`books/<id>/control/`: a heartbeat while it is sending, and a completion
marker when it stops. The server believes those over any timer; the timer
survives only as a 180-second fallback for an upload whose panel has gone.
The uploader is drawn first and stays drawn while an upload is live, so no
rerun can take it away. Inspection is additive, so a late object becomes a
page instead of an orphan, and a finished book is swept for stored sources
with no page row. **Add more pages to this book** mints slots starting past
the highest one already stored. Sources are ordered by slot *number*, which
keeps a book in order past 9,999 pages and across visits.

**And the export.** `cloud_book_exports` built the Word and PDF editions in
one return expression, so the PDF's exception discarded a Word file that had
already been assembled — the reader was told the e-book could not be built
and given neither. They are built independently now and the page offers
whichever succeeded. MDCS also carries DejaVu Serif in three weights under
`assets/fonts/`, so a PDF can be drawn on a machine with no fonts installed
at all; the image installs `fonts-dejavu-core` and `fonts-dejavu-extra` as
well. `scripts/mdcs_doctor.py` now reports which font the export would use.

Verified by rebuilding the owner's real 45-page book with every system font
hidden: a 153,457-byte Word file and a 172,363-byte PDF, the PDF embedding
DejaVuSerif regular, bold and italic. Nothing was drawn in a built-in font.

**Recovery, when this is deployed.** The 37 orphaned objects are still in the
bucket and become pages 46–82 at one press of *Add those 37 page(s) to the
book*. The other 618 were never uploaded and have to be sent again; *Add more
pages to this book* starts them at slot 82, after the pages that exist.

## Proving the clock on the live service (2026-09-02)

Steps 9 and 10 are deployed. This is what was run against the live service
afterwards, because neither had ever been exercised by anything but a test.

**Two deploys, not one.** `sweep` lives on Modal, so pushing to Render does
not create it. Verified the hard way: after the Render deploy of `59a4ee3`,
`inspect_book`, `process_page` and `read_book` were live and `sweep` was
not. Anything touching `mdcs/cloud/modal_app.py` — or any code a worker runs
— needs `modal deploy mdcs/cloud/modal_app.py` as well.

**Pilot 1 found EL-099.** Six disposable synthetic sheets, uploaded through
real pre-signed PUTs carrying the panel's own control markers, then left
alone. The book reached `inspecting` in forty seconds and stopped there.
Sweeping again returned `inspecting`. The same book handed to
`inspect_book.remote()` finished in 9.5 seconds. `modal_configured()` wants
the client library and `MDCS_MODAL_APP`; Render has both and a Modal
container had neither, so the sweep's `start_inspection` started a detached
subprocess inside a container that exits the moment the function returns.
The sweep is what puts a book into `inspecting`, so every book it touched
would have entered a state nothing could leave — visible only on a book
nobody was watching, which is the one case the sweep exists for.

**Pilot 2 proved the fix.** Identical, equally unattended, after `e04c044`
and a redeploy:

```
[   3s] awaiting_upload   total=0
[  78s] inspecting        total=0
[  90s] reading           total=6  done=0
[ 115s] reading           total=6  done=5
[ 127s] complete          total=6  done=6  failed=0
```

Pilot 1, once unstuck, finished the same way: 6/6 read, 0 failed, and its
own `complete` written by the sweep at 531s. Neither book was ever open in a
browser. That is the first time a book has crossed the whole pipeline in
MDCS without one.

All twelve synthetic pages and both book records were deleted afterwards.

**What the 700-page run should still expect.** Roughly $26 and about
thirteen minutes of reading at `max_containers=40`, after an upload bounded
by the owner's uplink — near an hour at the ~3.3 Mbps the failed attempt
measured. The remaining unknown is the vision provider's own rate limit at
forty concurrent requests, which no pilot at this size has reached; a page
refused there falls to the Gemini fallback, which is EL-095, not a failure.

## Shared working and release rule

The owner alternates between Claude and Codex. Both assistants now use
`AGENTS.md`, with `CLAUDE.md` as Claude's entry point, and communicate durable
state through this file and `ERROR_LEARNING.md` rather than through assumed
chat memory.

Since 2026-08-31 there is a third record, [`SESSION_LOG.md`](SESSION_LOG.md):
the shared timeline of what happened, session by session, written by whichever
assistant did the work. This file says what the system is; the ledger says what
went wrong; the session log says what was done and when, so an ended context
window or a dropped connection does not take the account of the work with it.
`python3 scripts/mdcs_session_log.py brief` prints its newest entries with the
branch, commit and working-tree state read from git, and flags commits that
landed after the newest entry — work nobody logged. An entry is appended at the
end of a session, and again before new work whenever a session resumes after a
break. A `SessionStart` hook in `.claude/settings.json` runs the brief
automatically for Claude; Codex runs the command. Every completed change should be left deploy-ready: the canonical
suite and relevant startup/container checks pass, deployment documentation and
configuration still match the code, and no secret or manuscript artifact is
included. A push or live deployment remains an explicit external action and
must be reported separately from deploy readiness.

## Sign-in and connection wording (2026-08-29)

The sign-in gate is now a designed page rather than a bare form. It carries the
seal and wordmark, a back button to the landing, sign-in and create-account
tabs, forgotten-password recovery, and confirmation resend. Third-party
providers are offered when `MDCS_OAUTH_PROVIDERS` names them (`google` first),
returning through PKCE with the code verifier held per visitor rather than in
the process-wide Supabase client — see EL-058, which is a concurrency defect
single-user testing would never surface.

`handle_auth_return()` runs in `app.py` before the landing check, because a
browser coming back from Google or a reset email arrives at the site root and
must not be shown the marketing page instead of having its round trip
finished.

Streamlit's own "server is not responding / are you connected to the internet?"
dialog is rewritten to MDCS wording by `mdcs/connection_notice.py`. The rewrite
is browser-side by necessity: the dialog appears precisely when Python has
stopped answering. See EL-056.

`.env` had a malformed line that had been warning on every run since at least
July; it is commented out and all five keys now parse. The value on it differs
from the valid `GEMINI_API_KEY`, so **which Gemini key is intended is an open
question for the owner** (EL-059).

At the sign-in implementation checkpoint, 472 tests passed and the gate
rendered through `AppTest` with no exception or deprecation warning.

An independent post-commit audit on 2026-08-30 found that this remains a
**single-user gate, not account isolation**. The sign-in page currently says
pages and e-books are private to the visitor's account, while the filesystem
store has no owner field or account-scoped query: every accepted account sees
the same batches. It also found that the cached Supabase client holds the last
session used anywhere in the process. Moving the PKCE verifier into
`st.session_state` fixed one race, but `sign_out()` and password recovery still
consult that shared client's current session. Keep public sign-up disabled and
do not describe the deployment as multi-user private until EL-066 and EL-067
are resolved.

The canonical verification after the three release commits was:

```bash
.venv/bin/python -m pytest tests -q
# 493 passed, 15 subtests passed in 21.27s
```

The current canonical verification, after the cloud pipeline, is recorded
under **Verified test and runtime state** below.

## Publication-ready Word/PDF export (updated 2026-09-02)

**2026-09-02 — read as a book, not a dump.** A sample eight-page book was
built through the cloud adapter and every PDF page rendered and looked at.
What was wrong, and is now fixed in `mdcs/complete_book.py` and
`mdcs/complete_book_export.py`:

- **Contents.** A chapter that opens with a label line ("CHAPTER I") and a
  title line ("The First Journey") listed as two entries at the same page.
  `chapter_headings()` now merges the pair into one entry, "CHAPTER I · The
  First Journey", and `TocEntry.heading` keeps the title so Word's contents
  still links to the heading. The PDF contents is a `TocLine` flowable — a
  dotted leader at fixed pitch from the folio, so the dots align down the
  page — with the whole line a link; it replaces a two-column table with no
  leaders. `BookPageEntry.chapter_title` prefers the title to the label, so
  recto running heads read THE FIRST JOURNEY rather than CHAPTER I.
- **Footnotes** sit under a short half-point rule, not a row of dashes.
- **Paragraphs** carry `allowWidows=0, allowOrphans=0`.
- **The folio note** ("Original page number unclear · …") is measured in the
  face it is drawn in and shrinks, then wraps, rather than being centred and
  clipped by the page edge (EL-107).
- **Fonts.** Each serif candidate is registered under its own name (EL-108).
- **An unread page** says "This page has no reading yet … read it and export
  the book again", which is true in the studio and in the cloud pipeline.

Covered by `ReadableBookTests` in `tests/test_complete_book.py`. Not yet
looked at: the Word edition rendered (no LibreOffice on this machine — only
its XML was inspected), and justified Twi prose without hyphenation, which
still opens rivers on a narrow measure; hyphenation was not added because an
English dictionary would break Twi words in the wrong places.


`mdcs/docx_apparatus.py` is a new, export-independent layer holding the book
apparatus `python-docx` 1.2 does not model: real Word footnotes (their own
package part, content type and relationship), bookmarks and internal links,
automatic hyphenation, kerning, and recto section starts. It is written
against OOXML directly and is deliberately not tied to one export, so the
manuscript side can be brought onto it without a second implementation.

The E-Book Studio Word export now uses it:

- **Real footnotes.** Notes are filed in `word/footnotes.xml` and referenced
  from the body, so Word numbers, positions and renumbers them. The reference
  is planted at the printed marker where one can be found, which also removes
  the duplicated mark the reading carries.
- **Clickable contents.** Entries link to their headings by bookmark. A live
  `TOC` field was rejected deliberately — see EL-062, it would print Word's
  page count against the original's folios.
- **Chapters open on a recto**, as printed books do.
- **Hyphenation and kerning**, which is what stops justified text opening
  rivers of white space.
- **A body face chosen by verified coverage**, the way the PDF export already
  chose one. Handsome candidates are listed first and skipped when they cannot
  spell the book: Georgia and Palatino have no ɛ, so this book is set in Times
  New Roman on evidence rather than by default (EL-063).
- **Raised characters set as real superscript** rather than as exotic glyphs,
  so a marker above three is never a missing glyph (EL-064).
- **Leading, ligatures and an `en-GB` language tag** — the last so a book of
  Ghanaian material is not underlined as misspelled throughout and is
  hyphenated by the right language's rules.

The photographed front matter now follows the same book conventions in both
formats. A title page uses a real hierarchy: the title is dominant; edition
and volume step down; editor credits, citation wording and publisher imprint
are quieter. Those metadata lines no longer become false chapters in the PDF
outline. Copyright/publication leaves are recognised from evidence such as
copyright, rights, ISBN, publisher and typesetter lines, remain in place, and
carry neither a running head nor a visible folio. The local page-kind selector
also offers **Copyright / publication page** when automatic recognition needs
correction. Full account in EL-085.

Finished E-Book Studio downloads are now **clean typeset editions, not proof
copies**. Source photographs remain beside the readings in the studio, but
neither the local nor cloud download screen offers a switch that can place
them in the Word/PDF file. The exporter also defaults to no images even when
an image resolver is available. A readable cover is typeset from its own
wording; an artwork-only front cover falls back to the detected book title and
author instead of becoming a blank first page. The explicit programmatic
`include_images=True` path remains only for internal proof-copy work and is
not exposed as a finished edition. Regression checks open both formats,
require no `word/media/` parts or PDF page images, and require the clean cover
title to remain visible (EL-089).

An inferred folio can no longer look as though it was printed in the source.
When a page number is unreadable or absent between usable numbered anchors,
the finished Word/PDF and rebuilt contents show it with a question mark (for
example `11?`). Page furniture states **Original page number unclear** and
distinguishes an estimate inferred from sequence from one additionally
confirmed by a sentence continuing from the preceding sheet. Continuity is
evidence for placement, not permission to reorder pages or rewrite wording;
the source photographs' order remains authoritative (EL-088).

The real `LORD` three-page proof was rendered and inspected page by page after
the front-matter change: cover photograph; hierarchical title page; bare
copyright leaf. That image-bearing proof predates the clean-edition rule
above and is historical evidence for hierarchy, not verification of the
current cover output. The current no-photograph behavior is verified with
synthetic exporter and cloud-adapter fixtures; it has not yet been rebuilt
from the real `LORD` rows. Its earlier PDF outline contained the cover and no
false edition/editor/publisher chapters. “Book-ready” describes the layout,
not invented certainty: the cloud
completion panel now counts text blocks marked for review and says that their
uncertain wording must be checked against the photographs. It deliberately
does not call that block count a number of missing words (EL-086).

Verified end to end on the real 731-page book (`batch-0010`): builds in ~31 s
to 1.96 MB, 450 bookmarks against 450 links with none dead, footnote
references matching notes filed, 67 recto chapter starts, all 2,921 XML parts
well-formed, no raised character left undrawable, and the file opens in macOS
`textutil` — a reader independent of `python-docx`. Paragraph styles are now `MDCS Book Body` (2,086), `Heading 1`
(349) and `Heading 2` (300), so Word's navigation pane works.

**Open finding:** that 731-page constitutional law sourcebook produced only
**three** footnotes. The export is not the limit — `entry.footnotes` is
almost never populated by the reading. Footnote recognition during page
reading is the next thing to look at, and is worth far more to the finished
book than any further typography.

**The manuscript-side export is untouched and still a facsimile.** Its
"Download Book-style Word" writes 4,908 paragraphs of which every one is
`Normal`, 15% of them blank spacers, with no contents, no real footnotes and
no page furniture. That is by design — it mirrors the photographed page — but
it is not a publishable book and should not be offered as one.

## Pre-deployment security and pooler fixes (2026-08-30)

A review of the owner's deployment checklist found four things to settle
before any of it touched live infrastructure. All four are done; the suite is
green at 680.

**The tables were open to anyone with the anon key.** Supabase publishes every
`public` table through PostgREST, and the anon key is publishable by design.
`GET /rest/v1/mdcs_pages` would have returned every transcription in the
project. `schema.sql` now revokes all privileges on both tables from `anon`
and `authenticated`, and enables row-level security with **no permissive
policy** — which denies every role that is not the table owner. MDCS connects
as the owner and is unaffected.

The rejected alternative is worth recording, because it is the obvious one.
Owner-scoped policies using `auth.uid()` protect the REST surface correctly
but govern nothing that matters here: `auth.uid()` reads a claim PostgREST
sets per request, and `mdcs/cloud/db.py` connects directly, carrying no JWT.
The checklist's accompanying advice — point the workers at a "scoped,
non-owner database user" — would have applied those policies to the pipeline
itself, where `auth.uid()` is null, silently reducing every read to nothing
and every write to zero rows. See EL-075. The proposed policy also named a
column, `mdcs_pages.book_owner_id`, that does not exist and is deliberately
not going to: an owner denormalised onto every page is a second copy of a
fact that can drift. `schema.sql` carries the subquery form, commented, for
whenever a browser genuinely needs REST reads.

**A write that changed nothing reported success.** `_execute` now takes
`must_change`, and the five statements that address a row which must already
exist use it: a worker can no longer read a page, pay the provider for it,
write it against an id that is not there, and report `ok: True`. Inspection
additionally reads its page count back, because `create_page_stubs` uses
`on conflict do nothing` and cannot be checked by its own row count. See
EL-076.

**Prepared statements would have broken the run at scale.** psycopg promotes a
repeated query to a server-side prepared statement after a few executions,
and the transaction pooler this pipeline should use hands each transaction a
different backend. `_connect` now passes `prepare_threshold=None`. This would
have surfaced a few hundred pages into the first real run and looked like a
scaling problem. See EL-077.

**The deployment guide was wrong about the pooler.** It said to use the
direct connection for the Modal fan-out. The owner's checklist was right and
this file's earlier guidance was not: forty containers each holding a
connection across one statement is what a pooler is for, and forty direct
connections approach the instance limit. `docs/DEPLOYMENT.md` now says port
6543 for both, and `render.yaml` carries the `MODAL_TOKEN_ID` /
`MODAL_TOKEN_SECRET` pair that the web service needs to spawn anything and
that was previously undocumented.

## Cloud pipeline: offloaded upload, parallel reading, live progress (2026-08-30)

A second way to take a book in and read it now exists beside the one on the
mounted disk. It is opt-in and unset by default, and with the variables
absent nothing about the existing behaviour changes — verified by a test that
asserts the E-Book Studio draws no new control on an unconfigured deployment.

**What it does.** The browser is handed pre-signed URLs and PUTs the files
straight to an S3-compatible bucket, so an upload never passes through the
Streamlit process (`render.yaml` names holding uploads in memory as the
reason for the Standard plan; that reason no longer applies on this path). A
background task then lists what actually arrived, streams each object to a
temporary file, reads its page count without rendering anything, and writes a
parent book record plus one pending task stub per page. Each stub becomes one
invocation of `mdcs.cloud.tasks.process_page`, mapped over Modal, which
renders its own page, reads it, and writes its own result row. A live panel
polls the database for the count and shows each finished page — photograph
beside transcription — as its row appears, with two arrows to walk between
them.

**New modules**, all under `mdcs/cloud/`:

| Module | What it owns |
|---|---|
| `objects.py` | Pre-signed PUT/GET, prefix listing, streamed downloads. Keys are built by MDCS from the book id, never from a filename, so a hostile name cannot leave its book's prefix |
| `db.py` | The `mdcs_books`/`mdcs_pages` tables. Every function opens a connection, runs one statement, and closes it — a fan-out of hundreds of workers would exhaust a Postgres connection limit otherwise |
| `schema.sql` | The two tables, idempotent, to run once against the project's Postgres |
| `documents.py` | Page counting and single-page rendering from a path. PyMuPDF first, `pypdfium2` (already a dependency) as the fallback |
| `ingest.py` | Upload sessions, discovery, the inspection task, and `advance_book()` — the state machine that moves a book to its next stage |
| `tasks.py` | `process_page()`: the unit Modal maps over, plus a thread-pool runner that calls the identical function locally |
| `modal_app.py` | The Modal deployment: image, secrets, limits, and `process_page.map()`. Contains no reading logic |
| `uploader.py` | The browser-side upload panel, in an iframe |
| `progress_view.py` | The live dashboard: the count, each page as it lands, and the arrows that walk them |
| `store_adapter.py` | Reads the finished rows back as a `ProjectStore`, so the existing e-book exports run against a book that was never on this machine |
| `library.py` | What a person does to a finished book: correct a page's blocks (saved beside the reading, never over it) and delete a book (its bucket directory first, its rows second) |
| `pages/cloud_pipeline.py` | The page that composes the three steps |

Also: `scripts/mdcs_inspect_upload.py` (the detached/manual path),
`requirements-cloud.txt` (PyMuPDF alone, optional and AGPL; the Modal
client sits in `requirements.txt` so the deployed image has it), and a
new deployment section in `docs/DEPLOYMENT.md`.

**Decisions worth inheriting.**

- *A preview image keeps its URL.* Signed download URLs are re-used for half
  their life instead of being minted per render. Minting is cheap, but a new
  URL is a new resource: the browser discards the photograph it already has
  and downloads it again on every three-second poll, which is what made a
  page take seconds to appear. Steady URLs also let the two page arrows warm
  the neighbouring images in advance. See EL-090.
- *The bucket is the handoff.* Nothing tells the server that an upload
  finished. Streamlit's static component iframe has no supported channel back
  to Python, and every workaround for that is lost by exactly the events a
  long upload invites — a refresh, a closed tab, a redeploy. The server lists
  the prefix instead. An object survives all of those; a callback does not.
- *Inspection waits for the upload to settle.* A book arriving as four
  hundred photographs appears in the bucket a few files at a time, so
  `UPLOAD_SETTLE_SECONDS` requires the object set to stop changing before the
  page plan is made from it. See EL-068.
- *A page failure is a returned result, not a raised exception.* A raised
  exception inside a mapped Modal function is a failed invocation, which
  Modal retries — and retrying a page the provider has already refused only
  spends money to be refused again. Infrastructure failures still propagate,
  because those are what retrying can fix.
- *A failure never writes over a reading.* `write_page_failure` touches the
  error column only, the same boundary `mdcs.reading` keeps.
- *The source is cached per container, not per page.* A book that is one
  large PDF is downloaded once per Modal container rather than once per page.
- *Every stage has a way out of being interrupted.* A killed inspection task
  leaves a book at `inspecting` with nothing to move it, and an evicted
  container leaves a page at `running` with nothing to finish it. Both are
  recovered by age — `INSPECTION_TIMEOUT_SECONDS` and
  `STALE_RUNNING_MINUTES` — because both operations are idempotent, so
  running one again costs a download and nothing else. The page threshold is
  tested against the longest honest read rather than chosen by feel.

**Getting the book back out (updated 2026-08-31).** The gap this section previously
recorded — a cloud-read book could not be downloaded — is closed.
`ProjectStore.from_cloud_db(book_id)` returns a `CloudBookStore`, which *is*
a `ProjectStore`: it overrides exactly three methods, the ones that would
otherwise look for a page's reading in a file, and serves the documents it
loaded from `mdcs_pages` out of memory instead. Everything above them —
`layout_status`, `effective_layout`, `baseline_layout`, `pages`, `get_page` —
is the real implementation running unchanged. `build_book_draft` and
the existing book exporters then work unchanged. A completed cloud book now
puts **Your book-ready edition** above the page viewer, where one preparation
produces an editable Word file and a print-ready PDF. Both keep page order,
headings, original folios, contents, footnotes, Ghanaian/phonetic characters,
and typeset cover wording. Source photographs remain in the viewer for
checking and are not embedded in finished downloads. The previous photo
switch has been removed, and the prepared-file edition marker invalidates an
older image-bearing download left in Streamlit session state. Prepared files
stay available across reruns.

The live progress fragment now stops its three-second timer when the book is
`complete` or `failed`. If a poll itself crosses into a terminal state, it
performs one full rerun so the next fragment is defined without an interval.
This removes the perpetual Streamlit loading indicator after 100% completion
and prevents finished download controls from being repeatedly redrawn
(EL-083).

The first live export also exposed a real title-page edge case: page 2 carried
the title as several separate title blocks, so the old first-block rule named
the book only `GYANDOH AND GRIFFITHS’`. Title inference now considers both the
front cover and title page and chooses the most complete printed candidate.
The live files use the full printed title (EL-084).

Two decisions in that adapter are worth inheriting:

- *A page that could not be read is still a page.* The natural query is
  "every completed page", and using it renumbers everything after a gap: the
  finished e-book comes out one leaf short with nothing to say so. Every page
  is loaded in page order and the unread ones arrive as pages with no
  reading, which `complete_book` already shows as a visible gap.
  `include_unread=False` is available and has to be asked for. See EL-073.
- *The manifest is a file; the readings are not.* One small `project.json`
  in a temporary directory makes the object a genuine `ProjectStore` for the
  many methods that build paths. The 731 documents that would be the
  expensive part stay in memory.

**What is still not built.** The studio's editing chrome for a cloud book —
reordering pages, excluding a cover, typing a printed number, correcting a
reading. A cloud book is read and exported; it is not yet revised. Writes
made against a `CloudBookStore` land in its temporary directory and are never
sent back to the database.

**What is verified and what is not.** R2 write/read/delete and browser-origin
CORS have passed `scripts/mdcs_doctor.py --check-upload`; Supabase has been
reached through its port-6543 transaction pooler; and the real `LORD` browser
run finished 3/3 pages with zero failures. Its generated Word (9,941,256
bytes) and PDF (17,845,036 bytes) were opened structurally and carried the
full printed title. That three-page read used the local cloud-task fallback.
Since then, the deployed Modal worker has completed the one-page synthetic
fan-out described above. Close-tab continuation and the 20/700-page scale
tests remain unverified.

## Where the build is now

MDCS has moved beyond a basic OCR MVP. It currently provides a working
workflow for importing manuscript photographs, AI-vision page reading,
structured page reconstruction, section-level correction, comparison with a
published reference, and multi-format export.

**As of 2026-08-29 there is exactly one reading engine.** Every page —
manuscript, scanned reference, and E-Book Studio book page — is read by an AI
vision model: OpenAI by default, with Claude and Gemini as configurable
alternatives and as automatic per-page failover. Tesseract and Apple Vision
are gone from the production path, from `requirements.txt`, and from the
Docker image, so a page reads identically on a laptop and on Render. A
reading that fails is recorded and the page is left untouched; no rough draft
is ever written over a page.

The code is strongest as a **single-user pilot**. Its two largest remaining
risks are the absence of a representative, human-corrected evaluation set
proving transcription and layout accuracy on the real manuscript, and the
absence of real per-account storage isolation behind the new sign-in gate.

### Build phases

| Phase | State | Meaning |
|---|---|---|
| 0. Local OCR MVP | Superseded 2026-08-29 | Import, preprocess, correction, comparison, and basic exports work. The Tesseract/Apple Vision readers this phase delivered were removed once AI vision became the only reader. |
| 1. Structured reconstruction | Substantially implemented | Typed layout blocks, an explicit AI-first OpenAI vision action, independent close-up verification, review-only readable proposals, repair quarantine, layout editor, history, and book-style exports exist. |
| 2. Pilot validation | In progress but under-evidenced | The active Batch 5 contains 12 pages, but there is still no human ground-truth corpus or batch accuracy report. |
| 3. Production hardening | Not started | Multi-project storage, database/search, jobs, access control, recovery UI, monitoring, and deployment controls are deferred. |

## Implemented capability map

| Area | Current implementation | Verification or limitation |
|---|---|---|
| Page order from the text | A printed folio is one witness to page order; the sentence running from the foot of one sheet onto the head of the next is a second, independent one, and on a photographed book it is often the stronger — a folio sits at the very edge of the sheet, exactly where a hand-held photograph clips. `mdcs/continuity.py::classify_break_text` returns `continues`, `clean`, `broken`, or `unknown` for each break, and `mdcs/complete_book.py::_apply_continuity` makes the two witnesses arbitrate: a folio that **skips** while the text runs straight on is reported as a probable misread number rather than missing pages; a break with **no readable folio either side** where the sentence is interrupted is reported as a probably missing photograph; a break where the folios are consecutive but the line lacks a full stop becomes a note on that sheet and one summary line, not a book-level alarm. A confirmed continuation also strengthens the wording of an estimated page number. Three refinements were driven by the owner's real book: prose includes `special_passage` (308 of its sheets end in one), a trailing word that cannot end a sentence ("…Order in" / "Council 1949…") carries the sentence over even onto a capital, and a sheet opening a new labelled field ("Contents:", "Sources:") ends the previous one even without a full stop | 17 tests in `tests/test_page_continuity.py`. Measured on the owner's live 731-sheet book: the refinements moved the verdicts from 124 continues / 13 broken to **182 continues / 231 clean / 39 broken**, eliminated every false "missing page" the first version raised, and surfaced real folio skips (a sheet numbered 132 followed by one numbered 480 with the sentence running straight on). Nothing here reorders pages or rewrites a number; it only records evidence and raises notices |
| Unreadable text is shown, not closed | Where the reader could not make out words it writes `⟦unclear⟧` and never guesses. The soft copy renders each one as `[...]` (`mdcs/complete_book.py::mark_unreadable`), so a reviewer reading beside the photograph can see exactly where words belong and type them in. The placeholder is deliberately bracketed punctuation rather than a word like "unclear", which could read as part of the sentence and survive into a final copy. Each affected sheet carries a warning naming the count, and the draft carries one summary notice. Stored page text is never modified — this is presentation | Covered by `tests/test_page_continuity.py`, including that the placeholder contains no letters. On the live book: 17 gaps across 6 sheets, e.g. "transmitted in any fo`[...]` by any means" |
| Page import | **Any file a person has.** `mdcs/intake.py` is the single door every upload passes through, and it answers one question: what pages are in this file? It decides from the bytes, never the filename — a PDF named `.jpg` is read as a PDF, a JPEG with no extension opens normally. A PDF or a multi-page TIFF **expands into one image per page** (`pypdfium2` at 300 DPI, clamped so no rendered page exceeds 4,500 px on its long edge); a single photograph passes through byte for byte. HEIC/HEIF and AVIF open through `pillow-heif` and Pillow; anything outside `SUPPORTED_IMAGE_FORMATS` is re-encoded to upright JPEG before anything downstream sees it. Page identity carries the source file's hash and the page's position, so **two identical blank leaves inside one PDF stay two pages** while re-uploading the whole file still deduplicates. A decompression bomb is refused rather than merely warned about, and the size limit is checked before anything is decoded | 21 tests plus 8 subtests in `tests/test_intake.py`, plus store-level tests for a PDF becoming ordered pages, re-upload deduplication, and one unusable file not stopping the others. Verified by hand against real PDF, multi-page TIFF, HEIC, WebP, GIF, BMP, and extensionless fixtures. **Camera RAW (CR2/NEF/ARW/DNG) still cannot be decoded** — that needs `rawpy`, deferred until somebody actually uploads one. Streamlit holds uploads in server memory, so a single 700-file drop is a memory risk on a small instance, not a format one |
| No format list anywhere | No uploader declares a `type=` filter, so Streamlit cannot render an extension list in its own caption, and no help text enumerates formats. The only format-shaped message a person can see is a per-file refusal, and those name what the file appears to be and what to do next ("looks like text rather than pictures of pages", "unzip it and upload the page images inside") instead of reciting permitted extensions. Import reports one headline (pages added), then duplicates, then an expander listing only the files that held no pages | A test asserts that no refusal message contains `jpg`, `jpeg`, `png`, `tiff`, `webp`, or `bmp`. An AppTest check confirms both products' uploaders report `accepted_types=[]` and that no help string names a format. This is owner direction: a person uploads what they have, and is never asked to match a list |
| Batch workspaces | The sidebar can create and select separate numbered batches. Each batch has its own page order, published reference, comparison decisions/report, reviewed manuscript, and export inputs. Existing manifests are treated as Batch 1 without moving files and gain the additive fields on their next manifest write | Migration, cross-batch duplicate-image handling, artifact isolation, switching, and empty-new-batch behavior are tested. This is batch separation inside one local project, not multi-project or multi-user management |
| Recoverable page removal | A confirmed **Remove this page** action hides a mistaken upload from review, comparison, and export. A collapsed **Removed pages** section restores it; source images, OCR, layouts, corrections, and history are not erased | Core file-preservation and Streamlit remove/restore interactions are tested. Permanent artifact deletion is intentionally not exposed |
| Recoverable batch deletion | A sidebar **Delete Batch** popover removes the selected batch after an explicit per-batch confirmation. `ProjectStore.delete_batch()` writes a `deleted_batch.json` record, then moves that batch's photographs, readings, corrections, text/layout history, ground truth, reference, comparison, and reviewed manuscript into `deleted_batches/<batch-id>-<timestamp>/`. Nothing is erased. The manifest is saved before any file moves, so an interrupted delete can only orphan files, never leave the manifest pointing at a missing photograph. The last remaining batch cannot be deleted, and deleting Batch 1 moves its root-level artifacts individually without touching the project root | Core tests cover file preservation, the recovery record, the Batch 1 root-safety case, the single-batch guard, and unknown IDs. A Streamlit test covers the confirmation gate, the success notice, and the recoverable error when the guard refuses. A live browser check confirmed one click deletes exactly one batch and that six later reruns delete nothing. The owner exercised the control on the real project on 2026-07-29, deleting nine empty batches in succession with no data loss, no crash, and correct reassignment of the active batch. The confirmation is re-checked in Python, so a disabled control alone never decides whether saved work leaves the workspace. Recovery is a manual file-system restore; no in-app undo exists |
| Two separate products | `app.py` is a router only: it resolves which product the browser asked for and draws exactly one shell. `mdcs/shell_manuscript.py` and `mdcs/shell_ebook.py` own their own sidebars and import nothing from each other. Neither contains a control that opens the other — the removed `open_ebook_studio` and `ebook_back_to_manuscripts` buttons are replaced by one **← MDCS home** exit per product, so moving between them is an exit to the landing chooser and a fresh entry (hub-and-spoke). The product lives in the address bar (`?app=manuscript` / `?app=ebook`), so each has its own bookmarkable link and survives a reload; a link straight to a product skips the chooser. `mdcs/session.py` keeps each product's remembered values in its own namespace, cleared wholesale on exit. Detached reading uses a separate state/log channel for E-Book Studio, so it cannot overwrite or block the manuscript reader's progress state | Eight tests in `tests/test_complete_book_page.py` cover the studio's chrome, the absence of a cross-link in **both** directions, the exit returning to the chooser, the estimator, and the corrected large-book start call. `tests/test_background_reading.py` proves the two reader channels do not block or overwrite one another. This is separation of presentation, routing, session state, batch state, and reading-job state inside one deployment; it is not two deployments, and both products still share one sign-in and one project folder |
| Product-owned batches | A batch belongs to exactly one product, decided by `batch_product()` in `mdcs/core.py`: the `complete_book` kind belongs to the E-Book Studio, every other kind (including `scattered`) to the Manuscript Workspace. `batches_for_product()` is the only list either product builds from. The manifest now carries `active_batch_by_product`, so opening an e-book no longer moves the manuscript side's selection and returning to a product reopens what it had. `select_batch_for_product()` and `delete_batch(..., product=...)` refuse a batch belonging to the other product, so the boundary holds in storage and not only in the UI | Twelve tests in `tests/test_product_separation.py` cover the product of each kind, per-product listing, refusal to open or delete across the boundary, independent pointers, pointer recovery after a delete, and a hand-edited manifest whose pointers are dropped rather than treated as fatal. Verified against the real project on 2026-08-29: 11 batches partition as 8 manuscript / 3 e-book, and the 731-page book is visible only to the studio. The two products still share one project folder; separate folders per product remain unimplemented |
| Batch descriptions | Every batch carries an optional `description` (free prose, control characters stripped, 400 characters) beside its name. `ProjectStore.update_batch()` renames and re-describes without ever changing which product owns the batch. Both products show the description in the sidebar under the open batch, in the e-book chooser cards, and in the delete confirmation; a batch nobody has described yet shows a factual stand-in built from its page count and start date rather than an empty line, and newly created batches are given a starting description. A **Rename or describe** popover edits both fields | Covered by the description tests in `tests/test_product_separation.py` (sanitizing, round-trip, rename, clearing, refusal of a blank name, an invalid stored type reported rather than silently kept) and by the studio's describe-then-delete interaction test |
| Cloud book deletion | Each book in the cloud pipeline's list, and the open book's own header, carries a **Delete** popover shaped like `mdcs/batch_admin.py`'s: a checkbox arms it and a button naming the book commits it. `mdcs/cloud/library.py::remove_book` clears everything under `books/<id>/` in the bucket — uploads, page images, upload markers — with `objects.delete_prefix` (a thousand keys per request, refusals named), then deletes the row, which cascades to the pages. Bucket first so a refusal leaves a listed, re-deletable book. `_remove_book` in the page re-checks the owner in Python, since a widget value is the browser's to set. **Unlike the local products' deletion this is not recoverable**, and the confirmation says so | `tests/test_cloud_library.py` (rows and files gone, another book untouched, a refusing bucket leaves the book), `tests/test_cloud_objects.py` (batching at 1,000, refusals named, a non-directory prefix refused), `tests/test_cloud_pipeline_page.py` (list and open-book controls, disabled until confirmed, the guard re-checked, another account's book refused, a refusal reported). Not exercised against the live bucket or database in this session |
| Cloud page correction | Once a book has finished, each page in the viewer has **Correct this page**: one text box per block the reader found (headings, paragraphs, footnotes, page numbers), the ones the reader marked unclear labelled so and carrying its note, with a checkbox to clear a mark whose text is right as it stands. Saving writes `correction`, `corrected_text`, `corrected_at` on the row and re-counts `unclear_count`, so the download warning counts what is *still* unclear; the reader's `document` and `text` are never touched, and **Use the reader's text again** restores them. `CloudBookStore` serves the correction as the page's effective layout, so the Word/PDF edition carries it; an uncorrected page exports its gaps as `[...]` exactly as before, so a book can be downloaded unclear-marks-and-all. Editing is offered only when the panel has stopped polling, because an editor redrawn every three seconds is not an editor | `tests/test_cloud_library.py` (mark cleared when filled, kept when left, untouched blocks keep theirs, second visit builds on the first, unchanged text writes nothing), `tests/test_cloud_progress.py::CorrectionTests` (the editor, saving, cancelling, restoring, the page told of a change), `tests/test_cloud_store_adapter.py::CorrectionServingTests` (the Word file carries the corrected wording and not the replaced one). The three columns are added by `db.ensure_correction_columns()` on the page's first draw; `schema.sql` carries the same statement. Not yet used on a real page |
| Recoverable e-book deletion | The E-Book Studio has a delete control of its own, which it previously lacked. Both products use `mdcs/batch_admin.py`, whose confirmation names the batch, states what leaves with it, says where the files go, and commits through a button that spells out the outcome (`Delete E-Book 2 and its 731 pages`) rather than relying on colour. The confirmation is re-checked in Python before the store is called | Covered by the studio's delete interaction test and by the existing manuscript batch-deletion tests, which now address the commit button by key because its label names the batch. Deletion remains recoverable-from-disk only: files move to `deleted_batches/`, and there is still no in-app undo |
| Reading cost and time estimate | `mdcs/cost.py` estimates what a reading run will cost and how long it will take, from this project's own saved token usage rather than from a guess, and reports every figure as a low-typical-high range. The E-Book Studio shows it **before** any photograph is transmitted, with the page count, the typical cost and time, the basis of the estimate, and a downloadable estimate report. A model with no recorded rate reports no price instead of inventing one. Rates are overridable with `MDCS_MODEL_RATES` because a published price is a fact about a vendor on a date | Fourteen tests in `tests/test_cost.py` cover measurement from real artifacts, restriction to e-book page IDs, exclusion of other models' readings, skipping an unreadable artifact, the documented fallback for a project with no history, rate overrides, the absence of a price for an unpriced model, the bracketing range, zero pages, worker scaling, and duration formatting. On 2026-08-29, 339 saved e-book readings measured a median 5,980 input / 1,844 output tokens. The active 731-page book had 339 accurate online readings, 7 old offline drafts, and 385 unread pages: its 392 remaining accurate reads estimate at $13.36 typical / $21.38 high and 43 minutes typical / 67 minutes high with six workers. **The estimate is a planning figure, not an invoice**: it is not reconciled against a provider bill |
| Workflow navigation | The four Overview workflow cards contain full-width actions that open Import & Review, Compare & Review, or Export through the scheduled-navigation boundary | All four destinations are covered by Streamlit interaction tests and a live browser check |
| Landing pages | `mdcs/landing.py` greets each new browser session with three focused panels — **Choose a path**, **See the process**, and **Try the review** — before workspace chrome renders. The opening decision now defines the app as two separate products: Manuscript Workspace for source-faithful review/comparison and E-Book Studio for ordered printed-book conversion. Each card states its best use, review work, output, and direct entry; an at-a-glance table compares the paths rather than comparing MDCS with outside scanning services. The process panel gives each workspace its own three-step flow, and the trial panel demonstrates a wording decision versus a page-order decision. Transfer copy now says selected photographs are sent only when reading starts; the false absolute “Nothing leaves this computer” and stale “No account is needed” claims are absent. `MDCS_SKIP_LANDING=1` still bypasses the landing for scripts/tests, and the existing public-domain branding assets and reduced-motion behavior remain | Eleven tests cover first-visit gating, all panels, both direct paths, navigation, the two-workspace copy contract, rejection of stale privacy/account copy, assets, and bypass behavior. A live Chrome/CDP audit at 1440 × 1200 inspected all three panels; a 390 × 844 audit verified the compact one-row stepper and stacked mobile path. Both reported zero rendered exceptions and `scrollWidth == clientWidth`. The full command `.venv/bin/python -m pytest tests -q` passed 373 tests plus 7 subtests on 2026-08-29. The landing still shows once per browser session, not once per person |
| Brand identity | `assets/branding/` holds the new MDCS mark: a cream scroll-wave curl inside a stamped ring on the app's olive tile, redrawn as a vector (`mdcs_logo.svg`) from the circled spiral medallions of the public-domain 1825 Adinkra cloth (`medallion_source.jpg` keeps the provenance crop; rules in the folder's `README.md`). PNG exports at 1024/512/128/64/32 with transparent rounded corners are generated from the SVG for app icons and future store listings. The sidebar lockup, landing hero, and the browser-tab icon (`st.set_page_config`) all use it, each falling back to the legacy book glyph or 📜 emoji when the asset is absent | Asset presence and the data-URI helper are covered by `tests/test_landing.py`; rendering was verified in a live browser check of the sidebar, hero, and tab icon on 2026-08-08. The design intentionally replaces the earlier open-book glyph |
| Local image processing | Rotation, grayscale enhancement, adaptive threshold, Otsu threshold, scaling, and a separate natural preview | Covered by image-processing tests |
| Local text reading | **Removed 2026-08-29.** `run_tesseract_ocr`, `runtime_diagnostics`, and `tesseract_languages` are deleted from `mdcs/core.py`; `pytesseract` and `ocrmac` are out of `requirements.txt` and `tesseract-ocr` is out of the `Dockerfile`. Saved `local_tesseract` readings from earlier runs are still recognised, labelled "Old offline draft", and offered for an AI re-read | The retirement is covered by the reading, app, and cross-check tests; the legacy-state handling is covered by the selection tests |
| Capture warning | Repeated, spatially independent OCR boxes touching one image edge trigger a text-free recapture warning | Crop-edge detection is tested; blur, glare, skew, and minimum text size are not yet assessed |
| Structured layout | Provider-neutral headings, body paragraphs, special passages, footnotes, and overlay fragments | Pydantic validation and persistence tests pass. The save boundary now revalidates complete serialized documents before replacing a readable artifact, and a structured-data mismatch is shown as a recoverable in-app error instead of an uncaught redacted Streamlit crash |
| Accurate AI reading | The primary explicit action uses the OpenAI Responses API, GPT-5.6 Sol, original-detail natural PNG, medium reasoning, `text.verbosity=high`, a strict structured schema, `store=False`, safe metadata, and an independent close-up pass. Prompt version `mdcs-layout-v5-occurrence-literal` treats the photograph as the sole authority, forbids Anglicization/translation/normalization, and requires every repeated term to be judged from its own printed glyphs | One explicitly authorized live page completed successfully. It proved the boundary and persistence path, but also exposed visible transcription errors and cannot be certified complete because the source photograph is cropped |
| Failure handling | **Replaces the rough-draft fallback (2026-08-29).** A transient failure is retried three times with a growing pause, then on each remaining configured service in turn. If they all fail the page is left exactly as it was — a previous AI reading is kept, an unread page stays unread — with the reason recorded via `record_ocr_failure`. A batch-fatal failure (dead key, exhausted credits) still stops the run early | Tested for the retry ladder, the leave-unread path, the keep-previous-reading path, the not-retried cases, and the early stop |
| Reading action | One action, **Read Pages with AI** (**Re-read with AI** per page). With no service configured it is disabled and a warning points at the README rather than offering a lesser reader. The caption names the service the pages go to and the services a failure is retried on. The rough-draft button, its overwrite-confirmation checkbox, and the "Other ways to read" expander are all removed | Covered by the Import & Review smoke tests, which assert the single label, the absence of the rough-draft label, and the not-configured warning |

| Provider fallback chain | `mdcs/vlm.py` supports `openai`, `claude`, and `gemini`. `MDCS_VLM_PROVIDER` picks the primary (unset: the first with a key); `MDCS_VLM_FALLBACK_PROVIDERS` gives the retry order (unset: every other supported service in `VLM_PROVIDERS` order; `none` switches failover off). Services without an installed SDK or a key are dropped from the chain, so listing one costs nothing until its key is added. The Gemini adapter uses `google-genai` `generate_content` with the layout schema carried in the prompt and validated locally — the same shape as the Claude adapter, because the schema is too deeply nested for either provider's structured-output compiler | Nine tests cover chain order, configured order, switching failover off, surfacing the primary error, key resolution, model defaults, the Gemini request shape, its validator-retry loop, and truncation/refusal mapping. On 2026-08-29 a live `models.list` check accepted the replacement key. A synthetic, non-manuscript image-to-layout request then passed on `gemini-3.5-flash` in 10.143 seconds (4 blocks; 6,039 tokens), proving the adapter boundary. The configured default `gemini-3.7-flash` attempt received a provider-side 503 high-demand error after the SDK's retries; real-page quality remains unmeasured |

| Page language hint | A **Page language** selector (Asante Twi, Fante, Ewe, Ga, Dangme, Dagbani, Dagaare, Gurene, Kasem, Nzema, Gonja, Kusaal, Likpakpaanl, Sisaala, English, or free text) replaces the old Tesseract language-pack picker. The chosen name is appended to the per-page task text for every provider and recorded in the request fingerprint and saved metadata. The wording states explicitly that it selects which alphabet to expect and is *not* permission to translate, transliterate, or normalise | Tested end to end: the selection reaches `process_manuscript_vlm(language_hint=...)` from the batch reader and the reference reader, a named language reaches the OpenAI task text, and `auto` leaves the task text byte-identical. **Its effect on Ɔ/Ɛ/Ŋ accuracy is unmeasured** — no ground-truth page has been scored with and without a hint |
| Source image views | The three renderings of the page photograph (Original photo, Natural cleaned, High contrast) are a single **Image view** dropdown rather than a row of three radio choices, with the per-view explanation kept as a caption and a combined tooltip | A Streamlit test asserts the dropdown's options, default, and that switching to High contrast persists. Document view (Edit text / Page preview) intentionally stays a two-option radio |
| Whole-batch reading | The per-page reading loop now lives in the UI-independent `mdcs/reading.py`, shared by the Import & Review buttons and the new `scripts/mdcs_read_all.py`. The CLI selects `unread`, `not-accurate` (default: unread plus rough-only pages, leaving saved AI readings alone), or `all` pages, refuses accurate mode without the explicit `--send-to-ai` consent flag, isolates per-page failures, and reports remaining coverage. Import & Review shows “X of Y pages have a reading”, and Export directs unread pages back to reading. Re-running is idempotent: pages with an accurate reading are skipped by default | Nine dedicated tests cover scope selection, rough-draft persistence with ordered progress, preservation of a saved AI reading when a new accurate attempt fails, and the CLI list/consent-refusal/unknown-batch/rough paths. An authorized live run completed all seven waiting Batch 5 pages in one command. Reading remains a synchronous foreground process, not the durable Phase A job queue |
| Independent verification | Accurate mode locally crops up to 12 located blocks, re-reads them without the first-pass wording, and marks exact normalized agreement, disputes, uncertainty, or missing source. It verifies passage/footnote labels separately, preserves verse line boundaries, and treats Ghanaian/phonetic look-alikes such as `Ɔ/O`, `ɛ/e`, and `ŋ/n` as differences. A different visible reading now remains available as a review-only proposal even when the section is cropped; it never replaces canonical text automatically | Live re-verification of nine blocks produced one confirmation and eight cropped/missing review proposals. Model agreement and proposals are review signals, not accuracy. A section omitted entirely by the first pass still cannot receive a block crop |
| Human review | A two-pane Digitization Studio keeps a zoomable source photograph beside one continuous, structured document editor. It supports headers, printed page numbers, paragraphs, passages, footnotes, repaired-fragment choices, section-type changes, a broader Ghanaian/phonetic character palette, readable text-and-label proposals, draft reversion, first-extraction comparison, and a standard-controls accessibility editor in reading order. Browser spellcheck, autocorrect, autocapitalization, writing assistants, and translation are disabled in the primary editor | Saving edits and certifying source fidelity are now separate. Only the explicit “I checked every word and symbol against the photograph” action marks an unchanged page source-checked; later edits or rereading invalidate that fingerprint. Cropped pages cannot be certified complete |
| Repair safety | Overlay repairs and alternate close-up readings remain separate from canonical text and exports until a reviewer explicitly accepts/uses and saves them. The clean facsimile also omits unaccepted reconstructed wording by default | Enforced by schema, editor behavior, persistence, facsimile, and export tests |
| Published-text comparison | Exact, case-sensitive token alignment with per-difference decisions and a saved reviewed version. Canonically equivalent Unicode sequences compare equal, while case, punctuation, diacritics, and Ghanaian/phonetic characters remain significant | Works; alignment is whole-document rather than page/section aware. Compare shows a draft warning for pages that are not source-checked |
| Export | TXT, DOCX, plain PDF, HTML, Markdown, book-style PDF, and comparison HTML. Unicode-capable font stacks are used for HTML/editor views; PDF export now fails closed rather than silently falling back to a font that can drop glyphs | Covered by format, Unicode, fail-closed, and reopen tests. Cross-machine HTML/DOCX rendering still depends on an appropriate installed font because no font is bundled |
| Project package | Core can build a ZIP with manifest, quality report, page text, layouts, reference, and comparison | Tested in core but not exposed as a download in the current Export UI |
| Ground-truth evaluation | `mdcs/evaluation.py` stores human diplomatic transcriptions per page, scores every stored machine reading with CER, WER, and reading-order-aware block precision/recall/F1, and builds a deterministic JSON/Markdown comparison report. `scripts/mdcs_eval.py` provides `list`, `template`, `add`, and `report`. Provider latency is now recorded at the request boundary | The harness is tested and verified against the real project, which currently holds **zero** human transcriptions. Ground truth must be attributed to a person; the model rejects provider and OCR-engine names. It measures agreement with a transcription, not correctness of the manuscript |
| Search and scale | None | No SQLite/FTS index, background queue, multi-project manager, or automatic page mapping |

## Verified test and runtime state

### Canonical environment

Use `.venv/`.

```text
.venv/bin/python -m pytest tests -q
907 passed, 5 warnings, 70 subtests passed in 35.14s
```

Verified 2026-09-02 on the current shared working tree after the live Render
and Modal deployment. The undeployed static-site work described in step 8 is
included in this count. The step 10 audit added 50 of these: `857 passed` at
`6fc29ff`, `907 passed` after. Each of the five faults it found has a test
that fails when the fix is reverted, checked one at a time — the panel's
second send lands on slot 0 again, a stale-read poller fans the book out a
second time, a stale `done` outranks a live heartbeat, a stalled book is
never restarted, and a visitor with no identity is shown every book. Earlier the synthetic remote
fan-out smoke. `MDCS_MODAL_APP` resolves to the deployed `mdcs` app after the
project environment is loaded. `.venv/bin/streamlit run app.py
--server.headless true --server.port 8501 --browser.gatherUsageStats false`
started successfully and `curl --max-time 5 --silent --show-error
http://127.0.0.1:8501/_stcore/health` returned `ok`. The later Render release
is live at `https://mdcs.onrender.com`; its public health endpoint returns
`ok`, the E-Book Studio route returns HTTP 200, and one-off job
`job-dabuudqfngtc73fcr0ug` completed successfully after invoking Modal from the
deployed image with a random nonexistent book identifier. No manuscript was
read by that verification.

Verified 2026-08-31, after clean no-photograph editions and honest inferred
folios were added. A focused exporter/cloud/UI run passed **88 tests** in
3.91 seconds. A fresh process started with
`.venv/bin/streamlit run app.py --server.headless true --server.port 8512`
and `curl --max-time 5 http://127.0.0.1:8512/_stcore/health` returned `ok`;
the temporary process was then stopped. The existing app on port 8501 also
returned `ok`. No live deployment was attempted in that 2026-08-31 run. The run includes the cloud
pipeline tests across
tests across `tests/test_cloud_store_adapter.py` (36 tests: the mapping from
rows to page records — including a check that a cloud page dict has exactly
the field set `add_uploads` produces, so nothing downstream can tell which
made it — the three overrides serving readings from memory while no reading
is written to disk, a `jsonb` column arriving as either an object or text, a
malformed reading naming its page rather than being dropped, and the whole
path ending in a real `.docx` whose paragraphs still carry ɛ and ɔ) and `tests/test_cloud_objects.py` (key construction that a hostile
filename cannot escape, settings resolution, streamed download publishing
only on success), `tests/test_cloud_db.py` (the connection is returned even
when the statement raises; a failure writes no reading; and a check that no
query names a column the schema does not declare — deliberately verified to
fail when a column name is mistyped), `tests/test_cloud_ingest.py` (a PDF and
a photograph becoming one page plan, an unreadable file not costing the rest
of the book, re-inspection not undoing a finished page, and the
upload-settling state machine), `tests/test_cloud_tasks.py` (retry policy,
the failure boundary, the per-container source cache, and a batch-fatal stop),
`tests/test_cloud_progress.py`, `tests/test_cloud_uploader.py`, and
`tests/test_cloud_pipeline_page.py` (including the assertion that an
unconfigured deployment sees no new control, and that preparing a formatted
e-book hands over both Word and PDF downloads).
`tests/cloud_fakes.py` holds the behaving in-memory bucket and tables those
use.

The three cloud dependencies were installed into `.venv` for this run
(`boto3` 1.43.83, `psycopg` 3.3.4, `pymupdf` 1.28.2), so the suite exercises
the PyMuPDF branch of `mdcs/cloud/documents.py`; `tests/test_cloud_documents.py`
forces the `pypdfium2` fallback as well so both readers stay covered wherever
the suite runs. Alongside the suite, three integrations were checked by hand
against the real libraries: PyMuPDF renders A4 at 300 DPI (2481 × 3508),
`boto3` produces a path-style SigV4 pre-signed PUT with the content type
signed into it, and `db._connect` reaches psycopg and raises
`OperationalError` rather than `ImportError`. That 2026-08-31 library check did
not contact a live bucket, database, or Modal account; the 2026-09-02 smoke
above did.

The previous run, before that work, passed 493 tests plus 15 subtests.

The run before that, verified 2026-08-29, followed the two products being
separated, the reading estimator being added, background-reading state being
split by product, and page import being opened to any file. It added
`tests/test_intake.py` (21 tests
plus 8 subtests: content-based detection, PDF and multi-page expansion,
identical blank leaves staying separate pages, decompression-bomb refusal,
and the rule that no refusal message recites permitted formats),
`tests/test_product_separation.py` (12
tests: batch ownership by product, per-product listing, refusal to open or
delete across the boundary, independent active-batch pointers, and batch
descriptions) and `tests/test_cost.py` (14 tests: measurement from saved
readings, the documented fallback, rate overrides, refusal to price an
unknown model, and range formatting), and rewrites
`tests/test_complete_book_page.py` around the new entry point, asserting in
both directions that neither product offers a control opening the other.

The earlier run before that work passed 373 tests plus 7 subtests, after the
switch to AI-only page reading. It covers
the rewritten `tests/test_reading.py` (AI-only pipeline, leave-unread on
failure, language hint reaching the request), the three-provider fallback
chain in `tests/test_vlm_fallback.py`, the Gemini adapter and language-hint
suites in `tests/test_vlm.py`, and the Import & Review smoke tests asserting
that the rough-draft action is gone.

An earlier `unittest` run of 152 tests on 2026-07-29 included the three
batch-deletion core tests and the batch-deletion Streamlit interaction test
described in the capability map above.

### Deployment readiness at this handoff

- `.venv/bin/python -m py_compile app.py mdcs/core.py mdcs/vlm.py
  mdcs/reading.py mdcs/session.py mdcs/shell_manuscript.py
  mdcs/shell_ebook.py mdcs/background_reading.py mdcs/batch_admin.py
  mdcs/cost.py mdcs/pages/complete_book_page.py` completed successfully.
- `git diff --check` completed successfully.
- The real app was started headless against the real 1,089-page project on
  ports 8511 and 8512 in two verification passes. `/_stcore/health` returned
  200, `/?app=ebook` returned 200, and
  the boot log contained no traceback, error, or exception. The server was
  stopped afterwards; the separate long-running server on port 8501 was left
  alone.
- The real project manifest was loaded read-only under the new normalizer:
  11 batches partition as 8 manuscript and 3 e-book, the 731-page book is
  visible only to the E-Book Studio, and each product resolves its own
  remembered batch. No manuscript artifact was written.
- Local `main` and `origin/main` both resolve to `e209fe9` after the release
  commits `75b8fc9`, `474c12f`, and `e209fe9`; the working tree was clean at
  the start of the 2026-08-30 audit. The committed and pushed state is
  test-green, but it has not been deployed.
- Docker is not available in this local session, so the container has not been
  built here. `Dockerfile`, `.dockerignore`, `render.yaml`, and the Render
  deployment guide exist, but a platform build remains the next container
  proof.
- `render.yaml` now pins `MDCS_HIGH_ACCURACY_VLM_MODEL=gpt-5.6-terra`. Without
  it a hosted deploy would have read every page with `gpt-5.6-sol`, the
  built-in high-accuracy default, at roughly four times the cost — about $57
  rather than $15 for a 400-page book. The local `.env` had this pinned; the
  blueprint did not, and a deployment never sees `.env`.
- The service plan moved from `starter` to `standard`. This is a memory
  decision, not a speed one: Streamlit holds every uploaded file in server
  memory until the import completes, so adding a 400-page book as
  photographs puts well over a gigabyte in flight and would be killed on
  starter's 512 MB.
- The app imports cleanly under a simulated container environment
  (`MDCS_LOAD_DOTENV=0`, `MDCS_REQUIRE_AUTH=1`, `/data` project dir).
- Docker is still unavailable in this local session, so the image itself has
  not been built here. The first Render build is the container proof.
- No live deployment was performed in this handoff. The owner asked on
  2026-08-29 for the work to be pushed and deployed to Render; the push is
  an authorized external action, and creating the Render service requires
  the owner's own account and keys.

### Not verified by this run

- No manuscript page was sent in this verification. A live Gemini
  `models.list` request accepted the replacement key, and the image-to-layout
  `generate_content` adapter passed on a disposable synthetic page with
  `gemini-3.5-flash`. The configured `gemini-3.7-flash` attempt received a
  provider-side 503 high-demand response, and neither model has been scored on
  real manuscript ground truth (see the environment table and EL-049).
- The AI book-reading path replaces a free on-device reader with a paid one.
  Cost per book is now real. `mdcs/cost.py` restricts the E-Book Studio
  estimate to 339 saved e-book `gpt-5.6-terra` readings (median 5,980 input
  and 1,844 output tokens per page), and the pilot's completed runs give the wall
  clock: 340 book pages in 32.1 minutes at six concurrent readers (5.7 s per
  page), against 279 manuscript pages in 71.6 minutes on the earlier mixed
  sol/terra path. **No full book has been read end to end and reconciled
  against a provider invoice**, so the estimate remains a planning figure.
  The 731-page book in `batch-0010` stands at 339 accurate online readings,
  7 old offline drafts, and 385 unread pages. The 392 pages that still need
  an accurate read stopped on exhausted credits, not on a code fault.
- The language hint's effect on Ghanaian-character accuracy is unmeasured.

The passing run covered the app smoke tests, core storage, preprocessing,
capture-edge warnings, layout models and history, review-only readable
proposals, facsimile safety, review decisions, all export formats, the mocked
OpenAI boundary, independent crop verification, metadata privacy, explicit
project `.env` loading, the AI-first full-detail path, the local-only action,
visible fallback state, and preservation of an earlier AI extraction when a
retry fails. It also covers the local bidirectional editor's
JSON boundary, Unicode normalization, unknown/missing/duplicate-block
rejection, section-type validation, repaired-fragment acceptance, oversized
and invalid text rejection, session-only draft restoration, atomic save path,
scheduled page navigation, explicit accurate-versus-rough reading actions,
preservation of a previous AI extraction after a failed reread, and the
non-sensitive project `.env` loader boundary. It now also covers the literal
no-Anglicization prompt contract, extended Ghanaian/phonetic Unicode
round-trips, printed page-number retention, exact case-sensitive comparison,
passage line and label disputes, editor writing-assistant opt-outs, omission of
unaccepted repairs from clean facsimiles, Unicode-PDF fail-closed behavior, and
the saved-versus-source-checked state transition and invalidation rules. The
latest run additionally covers the current Responses API
`text.verbosity` request shape, occurrence-by-occurrence spelling guardrails,
review-only alternatives for cropped blocks, and confirmation before a rough
local rebuild can replace a saved AI extraction. It now also proves that an
invalid `model_copy(update=...)` result cannot replace the last valid layout
artifact and that invalid persisted structured data is reported in the app
without an uncaught Streamlit exception. The current run adds legacy
manifest-to-Batch-1 compatibility, page/order/reference/comparison isolation
between batches, reuse of the same source image in separate batches, new-batch
creation and switching, all four clickable workflow destinations, and
confirmed recoverable page removal with source-file preservation and restore.
It now also distinguishes a merely uploaded page from a genuine rough local
reading, suppresses rough-reading warnings and diagnostic notes until a
reading artifact exists, uses first-read action labels for unread pages, and
keeps missing pages out of rough/source-check warning counts in Compare and
Export.

The run also includes **9** reading-pipeline tests added with the shared
`mdcs/reading.py` engine and `scripts/mdcs_read_all.py`: batch scope
selection for unread, rough-only, and all pages; rough-draft persistence
with ordered progress callbacks; preservation of a saved AI reading when a
new accurate attempt fails; and the CLI's list, consent-refusal,
unknown-batch, and rough-mode paths. The Streamlit reading tests were
repointed to patch `mdcs.reading.run_tesseract_ocr` and
`mdcs.reading.process_manuscript_vlm` at their new home.

The latest run adds **30** evaluation tests: word error rate over exact
whitespace tokens, reading-order-aware block scoring, rejection of provider
and OCR-engine names in the transcriber field, refusal to attach a
transcription to a photograph with a different SHA-256, exclusion of
unaccepted reconstructed blocks from scores, omission of block metrics for
the structure-blind local reader, exclusion of human corrections from system
scoring, deterministic report output under input reordering, separation of
complete-capture from cropped aggregates, and the four disjoint page groups
that keep every page visible in the report.

### Evaluation harness state

`mdcs/evaluation.py` and `scripts/mdcs_eval.py` implement the measurement
half of the highest-priority milestone. Verified against the real local
project on 2026-07-29: `mdcs_eval.py list` correctly reported 13 pages, six
of which carry both a local Tesseract reading and a saved
`openai:gpt-5.6-sol` extraction, and `report` correctly reported **0** pages
with human ground truth and 13 awaiting transcription. No provider call was
made and no manuscript text was written.

Three deliberate constraints:

- ground truth is bound to one photograph by SHA-256, and a re-photographed
  page is reported as stale rather than scored;
- the local reader receives no block-detection score, because it does not
  classify page structure and a fabricated number would misrepresent it;
- cropped captures are aggregated separately from complete ones, because a
  cropped photograph caps achievable accuracy for every system equally.

The harness cannot produce the transcriptions themselves. Until a person
types them, every aggregate in the report is empty by construction.

The reported `ProjectDataError` at the layout-loading boundary is not
reproducible in a fresh canonical process: the active extraction and all 14
layout-history snapshots validate, and a fresh Streamlit AppTest run renders
Import & Review with zero exceptions. The available evidence is most
consistent with a long-running Streamlit process retaining an older strict
Pydantic schema while a newer process wrote the current artifact, although the
redacted traceback does not expose the underlying validation error and makes
that diagnosis an inference. MDCS now revalidates the full serialized
`LayoutDocument` before any save can replace an existing file. Page renderers
also catch `ProjectDataError`, preserve the project folder, and give a restart
and recovery message rather than falling through to Streamlit's redacted crash
screen.

On 2026-07-27, all **16** current structured-layout files—the active
extraction, one structured correction, and 14 extraction-history snapshots—
validated in `.venv`. A fresh Streamlit AppTest rendered Overview, Import &
Review, Compare & Review, and Export with zero exceptions and zero error
elements.

The active page's four saved reading/layout observations no longer render as
four full-width blue alerts. They appear in one collapsed **Technical page
notes (4)** section, remain available for troubleshooting, and do not change
persisted content. Actionable state remains prominent: the independent crop
warning beside the photograph is still visible. The regression test also
proves that duplicate technical notes are shown only once without rewriting
the stored artifact.

The first live browser refresh after that UI change still showed the four old
alerts because the existing Streamlit process had retained the prior imported
module. After confirming that the exact port-8501 listener belonged to this
MDCS workspace, it was stopped with `SIGTERM` and restarted with
`.venv/bin/streamlit run app.py --server.headless true --server.port 8501`.
A local headless-Chrome/CDP check of the replacement process found zero old
technical alerts, exactly one **Technical page notes (4)** section, confirmed
that section was collapsed, found the Digitization Studio, and found zero
rendered exceptions. The replacement server was left running on
`127.0.0.1:8501`.

The accurate-reading controls now use concise, vendor-neutral copy. The
primary workflow no longer names the provider or describes API-key storage,
response-storage requests, image-detail settings, or the internal second-pass
implementation. It retains the necessary consent boundary: accurate reading
starts only after the user presses the button, sends only the selected page to
the configured AI service, and keeps uncertain wording separate for review.
A live browser check confirmed that the concise disclosure is present, the old
caption and technical terms are absent, the Digitization Studio renders, and
there are zero rendered exceptions.

The Overview workflow is now actionable: **Import pages** and **Check every
character** open Import & Review, **Compare versions** opens Compare & Review,
and **Download copies** opens Export. The sidebar shows the selected batch and
offers **＋ New Batch**; creating one selects an empty numbered batch and opens
its upload workflow. Page, reference, comparison, reviewed-version, and export
inputs are selected through the active batch boundary, so switching batches
does not silently mix their texts or decisions.

Mistaken uploads can now be removed from a batch only after an explicit
per-page checkbox. This is a recoverable removal: the page disappears from the
active workflow and downloads, while every local source and derived artifact
remains in place. The collapsed **Removed pages** section can restore it with
its prior order and work. No permanent-delete control was added.

After restarting the actual port-8501 server, the local command
`node /private/tmp/mdcs_cdp_batch_workflow_check.mjs` verified at 1600 × 1200
that Batch 1 with one page and **＋ New Batch** are visible, all four workflow
buttons render, **Import pages** reaches Import & Review, the organizer exposes
a confirmation-gated remove action, document and viewport widths both equal
1600 pixels, and both checked pages have zero rendered exceptions. The check
did not press New Batch, confirm removal, upload an image, or call an external
service. A post-check manifest audit still found exactly one page, zero
archived pages, and no persisted batch fields; the compatibility layer
therefore has not rewritten or moved the active pilot data.

The page-reading result contract now uses one `ReadingBatchResult` object at
both batch and single-page call sites. A partially migrated revision attempted
to unpack that object as a legacy three-item tuple and raised the reported
`TypeError`. Both call paths now consume named result fields and are exercised
by Streamlit smoke tests.

An unread-page provenance defect is resolved. `layout_status()` previously
defaulted to `local_tesseract` whenever no structured extraction existed, so
an uploaded page with no OCR or layout artifact was labelled **Rough local
draft** and received a corruption warning. The status now carries an explicit
`has_reading` boundary. Unread pages show **Not read yet**, no technical note
or rough-reader error, and the first-use **Read Accurately with AI** /
**Create Rough Local Draft** actions. Compare and Export treat those pages as
missing rather than rough or source-checkable.

After restarting the port-8501 process, the local command
`node /private/tmp/mdcs_cdp_unread_state_check.mjs` selected the real unread
Page 5 in Batch 5 and confirmed **Waiting to be read**, **Not read yet**, the
two first-reading actions, no rough badge, no false rough-reading error, no
technical-note section, equal 1600-pixel page and viewport widths, and zero
rendered exceptions. The check pressed no reading action and sent no
manuscript data externally.

### Known environment drift

A second folder, `venv/`, was stale and has been removed (2026-08-29, 605 MB
reclaimed). It was confirmed unused first: the running server and the test
suite both execute from `.venv`, no process held a file under `venv/`, and the
path is gitignored. `.venv` is the only environment; rebuild from
`requirements.txt` if a second one is ever wanted.

### Framework and browser verification

The deprecated `st.components.v1.html` calls have been replaced with
`st.iframe`, and `requirements.txt` now requires Streamlit 1.60 or newer. The
canonical test run no longer emits the deprecated-embedding warning.

A headless-browser check at **1600 × 1200** exercised Import & Review in both
light and dark modes. It found no rendered error and no horizontal overflow.
The check also exposed a light-mode expander-header contrast defect; the shared
theme now explicitly styles `details` and `summary`, and the follow-up check
reported a white expander background with dark text in light mode and a dark
surface with light text in dark mode.

On 2026-07-26, a follow-up **1600 × 1200** headless-browser check loaded the
current Import & Review page after the new verification UI changes. It found
zero rendered errors, exactly matched the viewport and page scroll widths
(1600 pixels), and the light editor, page viewer, action row, and `#464836`
sidebar rendered without clipping. A page containing live proposals was
exercised through Streamlit's test harness rather than sent to a provider.

On 2026-07-26, a further **1600 × 1200** headless-browser check inspected the
AI-first controls against the active local project without pressing any page
reading action. It rendered **Read Accurately with AI** and **Create Rough
Local Draft** as distinct actions, labelled the persisted Tesseract result
**Rough local draft**, labelled its percentage **not accuracy**, and exposed
the explicit per-page accurate reread. The browser reported zero rendered
errors and equal 1600-pixel viewport and document widths in light mode. No
manuscript data was transmitted.

On 2026-07-26, the new Digitization Studio was exercised against a disposable
local project in a real headless Chrome session. At **1600 × 1200**, direct
typing created a session-only draft, the draft survived an image-view rerun,
Save Corrections persisted the complete validated page, the Akan/Twi bar
inserted `Ŋ` at the live caret, and Revert draft removed the temporary
character without undoing the saved text. Light and dark editor palettes
rendered with the intended `#464836` shell; the dark document measured
`rgb(32, 34, 30)` with `rgb(241, 242, 236)` text. At **390 × 844**, the source
and editor stacked at 358 pixels wide, sticky positioning was disabled, and
the page, studio, and toolbar reported no horizontal overflow. At
**1920 × 1200**, the toolbar stayed on one 57-pixel row with matched client and
scroll widths, Compare opened the first-extraction diff, and Export opened the
existing HTML, Markdown, and book-style PDF downloads without a rendered
error.

The editor uses Streamlit 1.60's locally registered Components v2 API; it adds
no third-party editor or runtime CDN. Static trusted HTML/CSS/JavaScript is
separate from manuscript JSON. Browser nodes are populated with plain-text DOM
properties, rich clipboard content is reduced to text, and arbitrary
formatting HTML is not canonicalized. The MVP supports semantic section
styling rather than arbitrary inline bold/italic runs; adding inline marks
would require a reviewed allowlisted data model, not saved browser HTML.

On 2026-07-26, a **1600 × 1200** headless-browser check loaded the persisted
live OpenAI extraction and its book-style preview. The browser reported zero
rendered errors and no horizontal overflow; the preview contained
`Ɔdomankoma`, the explicit `⟦unclear⟧` markers, and the same canonical block
text used by exports. It omitted the unaccepted displaced-strip fragment and
did not invent a “Drum Poetry Passages” heading. This check also exposed that
an unconfirmed rough rebuild could replace a saved AI extraction; the AI
artifact was restored from layout history and rough replacement now requires
an explicit confirmation.

On 2026-07-29, after the owner reported unreadable elements when switching
appearance (including the reopen-sidebar arrow disappearing in the light
appearance), a scripted **1600 × 1200** raw-CDP audit measured Import &
Review in both appearances against a disposable project on a separate port.
It computed WCAG contrast for every visible text node (with alpha-composited
backgrounds), for the header controls, and for the collapsed-sidebar expand
arrow, and it exercised collapse → expand and the appearance toggle live.
The audit confirmed the failure class — Streamlit themes its own chrome and
alert surfaces from the browser preference rather than the in-app toggle,
and an info alert measured **2.57:1** — and after the fix it reports **zero**
text-contrast failures in either appearance, the expand arrow at **15.9:1**
dark and **14.8:1** light, and the warning alert at **12.1:1 / 13.1:1**.
`apply_theme()` now restates the header buttons, expand/collapse controls,
status widget, alert surfaces (tinted per severity with ordinary page text),
sidebar toggle track, unselected sidebar radio rings, tooltips, and toasts
from the MDCS tokens; sets `color-scheme` so native widgets follow the
toggle; slightly deepens the light muted tone to `#5F6359` (≥ 4.5:1 on every
light surface); and adds a translucent blurred header, themed scrollbars,
and reduced-motion-respecting appearance transitions. The audit script is
reusable at `scratchpad/theme_audit/audit.mjs` in the session workspace and
its method is recorded in EL-044.

### Version control

The project is now a Git repository on `main`, with a public GitHub remote at
`https://github.com/NarhAyiku/MDCS---Manuscript-Digitization-and-Comparison-System`.
Local `main` tracks `origin/main`. The audited initial baseline commit
`326c0ef` was pushed and verified against the remote branch. The repository
excludes `.env`, `.streamlit/secrets.toml`, both virtual environments, Python
caches, and the private `manuscript_project/` working data.

## Active pilot evidence

As of 2026-07-31 (evening), the full-manuscript machine-reading campaign is
**complete**. Batch-0006 (the owner's 341-page photograph set) and Batch 5
(12 pages) both hold an accurate AI reading for every page:

- **batch-0006: 341 of 341** pages accurate (292 `openai:gpt-5.6-sol`, 49
  `claude` from the interim provider period), with the independent close-up
  check successful on **all 341**;
- **batch-0005: 12 of 12** pages accurate (`openai`), close-up checks now
  successful on all 12 after `scripts/mdcs_reverify.py` repaired the three
  EL-042 pages without re-buying their extractions — the retries produced
  real review signals (for example 3 disputed and 3 unclear close-ups on
  one page) rather than blanket confirmations;
- after the owner funded the OpenAI account and the provider fell back to
  OpenAI-first (no `MDCS_VLM_PROVIDER` set), the capped-payload runs
  completed 279 pages across two legs (~99 and 180 pages) with exactly
  **one** page failure — a reading-order `ValidationError` — which a single
  retry fixed. One mid-run silent process death (~37%, on battery) was
  restarted with no loss because every page commits as it lands;
- all rough fallbacks written by the EL-046 failed runs were replaced by
  accurate readings via the `not-accurate` re-selection.

Every page remains a **machine reading, not a verified transcription**:
0 pages are source-checked, the ground-truth corpus still holds zero human
transcriptions, and disputed/unclear close-up verdicts await reviewer
decisions in the app. The next milestone is unchanged: human diplomatic
transcriptions for the 10–20 page evaluation set, then CER/WER against
them.

### Earlier batch state (2026-07-29)

As of 2026-07-29 the local project contained two batches — Batch 1 (one
page) and Batch 5 (12 pages) — after the owner deleted nine empty batches
with the new recoverable control (EL-041).

Batch 5 is now fully read. After the user directed that every uploaded page
be transcribed toward the one-book goal, the seven waiting pages were
processed in one explicitly authorized
`scripts/mdcs_read_all.py --send-to-ai` run:

- **12 of 12** non-archived pages hold structured OpenAI `gpt-5.6-sol`
  readings (5 from earlier sessions, 7 from this run);
- the run completed with **zero failed pages**, **73,026** total tokens
  across the seven pages (whole-page plus any close-up usage), and
  whole-page latencies between **41.7 s** and **78.2 s**;
- the independent close-up check succeeded on nine pages and was
  unavailable on pages at order **3** (from an earlier session), **4**, and
  **5**, which the workspace flags for careful review (EL-042);
- the one-book exports build with **all 12 pages**: formatted HTML
  (30,854 bytes) and book-style PDF (57,921 bytes), **3,074** words in the
  compiled manuscript, **0** pages missing;
- **0** pages are source-checked, so Export still labels downloads a draft
  transcription.

The batch is therefore machine-complete but editorially a draft: no reading
has been measured against human ground truth, and the ground-truth corpus
still holds zero human transcriptions.

### Earlier Batch 1 pilot evidence

The earlier saved structured correction has the same block text, labels,
types, and repair-acceptance choices as the underlying AI extraction: zero of
10 blocks differ, all eight close-up alternatives remain review-only, and the
overlay reconstruction remains unaccepted. Saving this correction proves only
that it was persisted; it does not prove that a reviewer checked it against
the photograph.

The authorized live whole-page plus close-up run preserved the major block
structure and most visible Ghanaian orthography, stopped cropped lines with
`⟦unclear⟧`, and kept reconstructed tape wording out of canonical text.
The persisted whole-page artifact records prompt
`mdcs-layout-v4-literal`; the follow-up close-up artifact records
`mdcs-crop-verification-v4-occurrence-literal`, and the next full reread will
use the current `mdcs-layout-v5-occurrence-literal` contract.
However, source comparison found visible errors including `folklore` for
printed `folk-lore`, `Borebore` for body `Bɔrebɔre`, `Ɔboo` for `Ɔbɔɔ`,
`Kwawu` for `Kwawuo`, and `Ɔdomankoma` where footnote 8 deliberately prints
plain `Odomankoma`. The occurrence-aware close-up rerun proposed corrections
for the latter four classes without applying them. The page therefore remains
a candidate transcription, not a perfect or source-checked page.

The photograph cuts nearly every line at the right edge, has glare, and has
overlapping or displaced paper strips. Missing pixels cannot be recovered
reliably by any API. The capture warning correctly prevents completeness
certification; an uncropped recapture is required before the page can achieve
CER/WER 0 against a human-verified diplomatic transcript.

The displayed “Character difference rate” compares a human-edited page with
its first machine reading. That is a proofreading-change metric, not a true
CER score against verified ground truth.

## Environment and API state

Only variable names and presence were inspected; no secret value is recorded
here.

| Item | State | How to use it well |
|---|---|---|
| `OPENAI_API_KEY` in `.env` | Present and non-empty | `app.py` now calls a narrow `python-dotenv` helper at startup. Existing process variables win, values are never returned or logged, and `MDCS_LOAD_DOTENV=0` disables loading for tests or managed deployments. |
| `GEMINI_API_KEY` in `.env` | Present, non-empty, and accepted by Google | A non-manuscript `models.list` call on 2026-08-29 accepted the replacement key and included the configured `gemini-3.7-flash`. A synthetic layout request passed with `gemini-3.5-flash`; the `gemini-3.7-flash` request hit a temporary 503 high-demand response. No manuscript was sent, and transcription quality is still unmeasured. |
| OpenAI Python package | Installed in `.venv` (`2.48.0` at verification) | The accurate page-reading boundary uses the Responses parse helper with structured Pydantic output. |
| `python-dotenv` | Installed in `.venv` (`1.2.2`) and declared in `requirements.txt` | Only the explicit project `.env` path is loaded; configuration tests cover opt-out and non-overwrite behavior. Both detached workers (`mdcs_read_all.py`, `mdcs_read_book.py`) load it — see EL-047 for why the book worker did not. |
| Gemini Python SDK | Installed in `.venv` and declared as `google-genai>=1.60,<2` | Imported lazily, only when a Gemini client is created. The default model is `gemini-3.7-flash`, overridable with `MDCS_GEMINI_VLM_MODEL`; model discovery confirms it is available, but its first synthetic request hit high demand. `gemini-3.5-flash` completed the same adapter smoke test successfully. |
| Project `.env` syntax | One malformed non-comment line remains | `python-dotenv` reports a parse warning while continuing to load the valid assignments. Values were not printed. Remove or correct the malformed line before relying on clean fresh-process configuration; managed deployment uses dashboard variables and `MDCS_LOAD_DOTENV=0`, so it does not read this file. See EL-048. |
| `.streamlit/secrets.toml` | Not present | Still supported as an alternative private configuration path; the example file is included. |
| Secret ignore rules | Present | `.env` and `.streamlit/secrets.toml` are listed in `.gitignore`. |
| `.env` permissions | `-rw-------` (checked 2026-10-01; was `-rw-r--r--`) | Owner-only. The two `.env.backup-*` files are owner-only too. |

After the user explicitly authorized external manuscript transfer, the active
page was sent to OpenAI as one original-detail full-page image and then as nine
locally prepared close-up crops. The full medium-reasoning pipeline completed
and was persisted with response IDs, request fingerprints, token usage, and
consent scope but no key value. A later occurrence-aware close-up pass took
**63.38 seconds** and used **7,458 total tokens**, producing eight review-only
alternatives. The initial whole-page plus close-up run used **18,589 total
tokens** across both responses. An `xhigh` whole-page experiment was stopped
after more than eight minutes without a response and produced no candidate
artifact; `xhigh` is not suitable as the interactive default on this evidence.

The live run proves provider connectivity, strict structured parsing,
persistence, facsimile rendering, proposal quarantine, and export parity. It
does **not** prove exact transcription. The saved page remains unverified
against human ground truth and visibly contains source errors. The earlier
user-provided polished transcription remains a presentation example, not
ground truth for pixels missing from the photograph.

### API decision

- **Continue the existing OpenAI integration** on a small, explicitly
  authorized pilot, now using the measured medium-reasoning path. Measure
  transcription/layout quality, latency, and cost per page against human
  ground truth.
- **Keep Gemini as a benchmark candidate**, not a second hard-coded path. Add
  it only behind the same provider interface and compare it on identical
  ground-truth pages.
- **Defer additional cloud OCR APIs** until the evaluation set shows a specific
  failure that local OCR plus the current vision path cannot solve. More APIs
  will not restore cropped text or replace human verification.

## Highest-priority next milestone

Build a 10–20 page evaluation set representing clean, faded, skewed, damaged,
footnoted, and special-layout pages. For each page, preserve:

1. the original photograph and a capture-quality decision — **implemented**
   (`capture_decision` and `page_traits` on `GroundTruthPage`);
2. a human-verified diplomatic transcription — **storage implemented, no
   transcription written yet**;
3. expected page blocks and reading order — **implemented**
   (`expected_blocks`);
4. local Tesseract output — **already stored and scored**;
5. authorized provider outputs with model, prompt, cost, and latency
   metadata — **implemented**; latency is now measured at the request
   boundary, and token usage was already persisted;
6. CER, WER, block-detection accuracy, review time, and failure notes —
   **CER, WER, and block precision/recall/F1 implemented**; review time and
   structured failure notes are not yet captured.

The measurement half is done: `scripts/mdcs_eval.py report` produces a
deterministic JSON/Markdown comparison of local OCR against each stored
provider reading, excluding unaccepted reconstructed wording exactly as
exports do.

The milestone is **not** complete. It now blocks on human work that no code
can substitute for: typing 10–20 diplomatic transcriptions. The next
concrete step is to choose the pages, recapture any that are cropped, and
run `template` → fill → `add` for each.

## Proposed bulk-processing architecture

The repository now includes
[`bulk_processing_architecture.md`](../bulk_processing_architecture.md), a
reality-checked design for processing hundreds of pages without tying work to
a Streamlit script run. This is **architecture only**; no background worker,
SQLite job queue, Gemini adapter, or new renderer was implemented by that
document.

The design keeps the existing `ProjectStore`, strict layout models, local OCR
fallback, review-only repairs, and Unicode-safe exporters. It proposes a
separate supervised worker, a SQLite orchestration store with task leases and
idempotency fingerprints, explicit batch consent and budget snapshots,
provider-neutral OpenAI/Gemini adapters, risk-prioritized human review, and
draft versus publication export gates.

The supplied Gemini/`ThreadPoolExecutor` prototype was not added. Its thread
pool would still block the calling Streamlit run, its claimed bounding boxes
are absent from its schema, its claimed cleaning and headless rendering stages
do not exist, TIFF bytes are mislabeled as JPEG, reconstructed tape text can
enter canonical output, and OCR strings are interpolated into remote-dependent
HTML without escaping. The architecture records the safe replacement for each
issue.

## Prioritized backlog

### P0 — do before adding broad features

1. Choose one environment (`.venv`), add a lightweight doctor check, and remove
   duplicate-environment ambiguity.
2. Tighten the local `.env` file from `0644` to owner-only permissions after
   confirming no other local account or service relies on its current mode.
3. Extend the implemented repeated-edge crop warning with validated blur,
   glare, skew, and minimum-readable-text checks.
4. Surface stored low-confidence word boxes directly over the page viewer.
5. ~~Add ground-truth CER/WER and layout evaluation across the pilot set.~~
   The harness exists and is tested; **write the transcriptions**. Nothing
   about accuracy can be claimed until this is done.
6. Expand the completed one-page authorized OpenAI check to a cost-limited
   10–20 page pilot with human-verified diplomatic transcripts.
7. Expose the evaluation set in the Streamlit UI so transcriptions can be
   typed beside the photograph instead of edited as JSON files.

### P1 — after accuracy is measurable

1. Align reference text hierarchically by page/section before token-level diffs.
2. Expose the tested full project ZIP as a backup download and define restore
   validation.
3. Create a provider interface and benchmark Gemini only if it can improve a
   measured failure mode.
4. Add per-page quality triage and “review next riskiest page.”
5. Define a release/tag policy and perform a clean-clone recovery check from
   GitHub before treating the remote as a tested restore path.

### P2 — scale and production work

- ~~Implement Phase A of the proposed bulk architecture: SQLite job state, a
  separate local worker, cancellation, task leases, and restart recovery;~~
  **Superseded 2026-08-30 by the cloud pipeline**, which answers the same
  need with different machinery: Postgres rather than SQLite for job state,
  Modal containers rather than one local worker, and no task leases at all
  (see the note on why a lock would be worse than duplicate work). Restart
  recovery is there — inspection and reading are both idempotent. What that
  design has and this does not is cancellation, and an assembled e-book at
  the end of it;
- SQLite full-text search;
- multi-project management;
- provider-neutral background processing and resumable jobs;
- encrypted storage, authentication, roles, and audit events;
- automated backups and restore drills;
- deployment monitoring and provider-budget controls;
- EPUB and automatic page-to-reference mapping.

## Resume checklist for the next context window

1. Read *Work in flight* above, then search the records for the task
   (`python3 scripts/mdcs_session_log.py find "words"`).
2. Inspect the current source/artifacts instead of assuming this snapshot is
   still exact.
3. Activate `.venv` and run the canonical test command.
4. Pick the first unresolved P0 item relevant to the user’s request.
5. Update this handoff and append any reusable lesson before finishing.

If the request concerns the cloud pipeline, start from its section above.
The R2/Supabase/local-reader three-page path and the formatted Word/PDF path
are proven as of 2026-08-31. Modal deployment and one-page remote fan-out are
proven as of 2026-09-02; the unattended 20-page path, ordered export, and the
Render container's own Modal authentication are proven too. Next, run a short
upload through the live browser before risking the 700-page book. Cloud readings still cannot
be reordered, renumbered, or corrected in the studio; that is separate work,
not part of the now-working download path.
