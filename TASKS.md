# TASKS

Engineering backlog. Created 2026-10-01 from the onboarding audit. Only
actionable items; the long-range backlog stays in `docs/BUILD_STATUS.md`
("Backlog"). Statuses: BACKLOG · READY · IN PROGRESS · BLOCKED · IN REVIEW ·
DONE. Nothing here is approved for work until the owner says so.

---

### T-001 — Confirm what is actually live on Render
- **Priority:** P0 · **Status:** DONE 2026-10-01 — `b5ccc0f` live (Render deploy 2026-09-30 10:12 UTC); Google still not enabled in Supabase
- **Description:** the push of `b5ccc0f` was never watched (token expired
  2026-09-18). Confirm the deployed commit, and confirm that health is 200.
- **Files:** none (operational)
- **Acceptance:** the Render dashboard or CLI shows `b5ccc0f` live, and
  `/_stcore/health` returns 200.
- **Testing:** read-only HTTP checks.

### T-002 — Finish Google sign-in / password-reset configuration
- **Priority:** P0 · **Status:** IN PROGRESS 2026-10-19 — owner did the Google
  Cloud client and the Supabase steps (Google enabled, new sign-ups off, Site
  URL and redirect list set); `MDCS_OAUTH_PROVIDERS=google` restored in
  `render.yaml` behind the enabled-provider check (BUILD_STATUS step 53).
  PR #72 merged and live 14:17 GMT. First live round trip 14:20 GMT came back
  `signup_disabled` (Google address has no MDCS account; by design) and the
  gate said nothing — EL-169, fixed on `fix/provider-error-notice`.
  Owner then asked that anyone be able to sign in with Google: per-account
  workspaces + `MDCS_ALLOWED_ACCOUNTS` on `feature/account-sign-in` (step 54,
  T-036). Remaining after that merge: set `MDCS_WORKSPACE_OWNER`, turn
  Supabase sign-ups on, publish the consent screen, then one completed Google
  sign-in by a new account; the reset email template (step 21 d) is still
  unconfirmed.
- **Description:** carry out BUILD_STATUS step 21 (a)–(d), then set
  `MDCS_PUBLIC_URL` and `MDCS_OAUTH_PROVIDERS` on the live service.
- **Depends on:** T-001
- **Acceptance:** one live Google sign-in and one live password reset succeed.
- **Testing:** a manual browser run, recorded in BUILD_STATUS.

### T-003 — Decide on and land the uncommitted feature work
- **Priority:** P1 · **Status:** BLOCKED (owner decision D-OPEN-2)
- **Description:** split the about 50 uncommitted paths into focused commits
  by feature (see PROJECT_STATE). Exclude the root screenshots.
- **Acceptance:** each commit passes the suite on its own tree, and nothing
  unrelated is staged.
- **Testing:** the canonical suite for each commit tree.

### T-004 — Stop showing stack traces to users in production
- **Priority:** P1 · **Status:** READY (needs plan approval)
- **Description:** `.streamlit/config.toml` sets
  `showErrorDetails = "stacktrace"` and the Dockerfile does not override it.
  Likely fix: pass `--client.showErrorDetails=none` (or `type`) in the
  Dockerfile `CMD`, keeping local runs unchanged.
- **Files:** `Dockerfile` (and a test or check if practical)
- **Acceptance:** the production container hides tracebacks, and local
  behaviour is unchanged.
- **Testing:** suite, plus `brand_app_shell --check`; container run if Docker
  is available.

### T-005 — Make the sign-in copy match reality, or isolate accounts
- **Priority:** P1 · **Status:** DONE in code 2026-10-09 — accounts isolated, one directory each (T-036, ADR-021, EL-066 follow-up); the copy now matches.
- **Description:** `mdcs/auth.py:925` says pages are "private to your
  account", but the Manuscript Workspace store is shared (EL-066).
- **Acceptance:** either the copy is accurate, or each account sees only its
  own data, with tests.

### T-006 — Server-side owner check when opening a cloud book
- **Priority:** P2 · **Status:** READY (needs plan approval)
- **Description:** `mdcs/pages/cloud_pipeline.py:709` opens
  `db.get_book(open_book_id)` with no owner comparison. Deletion
  (`:162`) does check. The id comes from session state, so the risk is low, but
  this is defence in depth.
- **Acceptance:** a book owned by another account is refused on open, with a
  regression test.

### T-007 — Stall recovery: two clocks in series
- **Priority:** P2 · **Status:** BACKLOG
- **Description:** the EL-118/EL-121 follow-ups (30-minute book clock plus
  45-minute row clock; `claim_stalled_book` re-stamps). Not implemented.
- **Files:** `mdcs/cloud/ingest.py`, `mdcs/cloud/db.py`
- **Acceptance:** per the EL entries; regression tests with fakes.

### T-008 — Record the primary failure reason when falling back to Gemini
- **Priority:** P2 · **Status:** BACKLOG
- **Description:** EL-112 (fallback entry): `fallback_reason` is not stored.
  The owner should also set `MDCS_VLM_FALLBACK_PROVIDERS=gemini` in Modal
  `mdcs-secrets`.
- **Files:** `mdcs/vlm.py`, `mdcs/cloud/tasks.py`

### T-009 — Minimal CI
- **Priority:** P2 · **Status:** superseded by T-015 (owner approved CI 2026-10-01)
- **Description:** a GitHub Actions job running
  `pip install -r requirements.txt pymupdf` and then
  `python -m pytest tests -q`, plus pyflakes.

### T-010 — Human ground-truth evaluation set (10–20 pages)
- **Priority:** P1 (product) · **Status:** BLOCKED (needs human transcriptions)
- **Description:** BUILD_STATUS "Next milestone". The harness exists
  (`mdcs/evaluation.py`, `scripts/mdcs_eval.py`) and has zero transcriptions.

### T-011 — Ignore root screenshots
- **Priority:** P3 · **Status:** DONE 2026-10-01 (uncommitted)
- **Description:** three untracked `Screenshot *.png` files at the root were
  not gitignored and may show manuscript or console content.
  `/Screenshot *.png` added to `.gitignore`; `git check-ignore` confirms.
  The files themselves are left on disk.

### T-012 — Interim truthful sign-in copy (owner 3b, part 1)
- **Priority:** P1 · **Status:** SUPERSEDED 2026-10-09 by T-036 — the real fix landed, so no interim wording was needed.
- **Description:** replace "private to your account" at `mdcs/auth.py:925`
  with wording that is true today. Proposal to follow; see T-005 for the
  real fix.

### T-013 — Architecture proposal: per-account separation (owner 3b, part 2)
- **Priority:** P1 · **Status:** READY (proposal only, no implementation)

### T-014 — Secret scan of the full git history (owner 3e)
- **Priority:** P1 · **Status:** READY
- **Description:** read-only scan (e.g. gitleaks). Report file, commit and
  secret type only. Never print values.

### T-015 — CI: pytest + pyflakes on pull requests (owner 4, approved)
- **Priority:** P2 · **Status:** READY (proposal pending)
- **Depends on:** ADR-010 (feature branches, PRs to `main`).

### T-016 — UAT fixes 1–7 on `fix/uat-sourcebook-findings` (owner: "all", 2026-10-01)
- **Priority:** P0 · **Status:** IN REVIEW — done in code, 1,211 tests green, uncommitted; EL-123–127, BUILD_STATUS step 22
- **Description:** font coverage (1), index ≠ contents + versus folio (2+4), publication gate (3), quotation reflow + one-line rule (5), upload trap + give-up (6). Fix 7 (re-read under prompt v7 for italics) needs the owner's spend go.
- **Depends on:** T-003 (the uncommitted base must be committed first for clean branches).

### T-017 — Plain folios in sequence; cover from the photograph (colour + greyscale)
- **Priority:** P1 · **Status:** IN REVIEW — done in code 2026-10-01 (EL-128), 1,220 tests green. Open: the real cover is photographed last on a1159938 (owner decision); cloud page needs the colour/B&W radio (one line in cloud_pipeline.py).

### T-018 — Fill the page like the photograph (derived foot, leading, lines per page)
- **Priority:** P1 · **Status:** IN REVIEW — done in code 2026-10-01 (EL-129); real book: body 10.5 pt, 39 lines/page, fill median 0.936 (was 0.902), all ten sample pages within ±2 lines of the photograph; 1,225 tests green. Follow-ups: store photo dimensions at inspection; drop MIN_BOTTOM once folios sit at the head.

### T-019 — Prompt-v7 proof-set re-read (20 pages, ~$1) then whole book (~$30) for emphasis
- **Priority:** P1 · **Status:** BLOCKED (owner go on spend; v7 prompt must be deployed to Modal first)

### T-020 — Remaining publisher-grade items from the layout proposal
- **Priority:** P2 · **Status:** BACKLOG — running-head vs title reclassification; heading classes; furniture mirroring (verso/recto, outer-edge folio); footnote rule from the photo; named Word styles; visual regression harness (line counts, box IoU, fill ratio, 20-page human-approved proof set). See scratchpad proposal `publisher_layout_proposal.md` — to be copied into docs/FACSIMILE_RESEARCH.md.

### T-021 — Public site look and feel: typeface, scale, positioning (owner, 2026-10-08)
- **Priority:** P1 · **Status:** DONE — PR #8 merged `f0bb990`, live 2026-10-08 01:01 GMT; was on `feature/site-typography` — owner direction: keep the Ghanaian letters rendering for everyone, not only on a Mac; keep every word on the site as it is; colours stay. Charis SIL self-hosted (ADR-011); fluid type scale; serif body at a 66-character measure; hero text aligned to the top of the photograph; eyebrows, cards, pills and discs replaced by rules and hanging numerals. Nothing deployed; owner merges.

### T-022 — One address: site at `/`, application at `/app/` (owner, 2026-10-08)
- **Priority:** P1 · **Status:** DONE — live 2026-10-08 01:36 GMT at `bc6df64` (PRs #11, #13, #14); then, at the owner's word ('one place'), the `/app/` prefix removed and the application returned to the bare address, live 11:54 GMT at `e1587bd` (PRs #16, #17; BUILD_STATUS step 25). Owner: delete the `mdcs-site` service; delete `MDCS_OAUTH_PROVIDERS` from the service (still present). The Supabase Site URL step is gone: the bare address is what it already has. Caddy in the container (ADR-012); hero buttons go to sign-in with the product chosen; `mdcs-site` service to be deleted in the Render dashboard once the new build is verified live. Follow-up: Supabase Site URL → `https://mdcs.onrender.com/app/` (owner's console); the root redirect covers it meanwhile.

### T-023 — One landing: the application's landing content on the public home page (owner, 2026-10-08)
- **Priority:** P1 · **Status:** DONE — live 12:26 GMT at `ed2ff55` (PR #18; BUILD_STATUS step 26); the in-app landing then retired and a light/dark switch added on the owner's word, live 12:57 GMT at `ef40ee5` (PR #19; step 27).

### T-024 — Home page trimmed, site motion, versioned stylesheet address (owner, 2026-10-08)
- **Priority:** P1 · **Status:** DONE — live 13:37 GMT at `975cdf9` (PR #20; BUILD_STATUS step 28; ADR-014). Research notes from the two agents are in the session scratchpad only (research-inspo.md, research-motion-craft.md); the usable conclusions are in ADR-014 and docs/WEBSITE.md "Motion".

### T-025 — Shared three-way appearance (System / Light / Dark) across site and application (owner, 2026-10-08)
- **Priority:** P1 · **Status:** DONE — live 13:52 GMT at `5cf1eca` (PR #21; BUILD_STATUS step 29; ADR-015). Under System the application follows the machine on its next run, the pages live.

### T-026 — Stay signed in between the two products (owner, 2026-10-08)
- **Priority:** P0 · **Status:** DONE — live 14:19 GMT at `7352eff` (PR #23; BUILD_STATUS step 30; EL-149); proven live 14:24 GMT (session 14:23:20 restored by a later page load). Two tabs then share the one session; sign-out ends it everywhere.

### T-027 — One reading route: the cloud, no 'where' question (owner, 2026-10-08)
- **Priority:** P1 · **Status:** DONE — live 14:42 GMT at `bf409d1` (PR #25; BUILD_STATUS step 31).

### T-028 — One rectangle past the page edge lost a page and kept the book a draft (owner, 2026-10-08)
- **Priority:** P0 · **Status:** DONE in code on `fix/page-box-overflow` (PR #28), merged on the owner's word. Page 280 of Volume Two (Part II) (book `2782009f`) failed on `BoundingBox` validation, not on its photograph; one unread page makes the whole 1,104-page edition a draft. `BoundingBox` now trims to the page edge; the cloud sidebar's empty band and four bracketed-plural sentences fixed alongside. 1,427 tests pass, new regression tests fail without each fix. **Still to do after the merge and deploy:** re-read page 280 (~4¢) so the volume stops being a draft. **Not done:** ~12 more `page(s)` sentences in `mdcs/complete_book.py`'s assembler notices, which show in the same ledger — named in the PR, left for a change of their own.

### T-029 — Repair the reading order instead of losing the page to it (assistant, 2026-10-08)
- **Priority:** P1 · **Status:** DONE in code on `fix/reading-order-repair`. Found by counting failures after T-028: all three pages this system has ever lost died in the schema, not on their photographs — one bounding box (EL-150) and two reading orders (EL-151). The reading-order rule contradicted `extraction_to_document`, which already appends blocks the order forgot. **After the merge and deploy:** re-read page 280 of `2782009f` and pages 88 and 108 of the 731-page sourcebook; all three then stop being gaps and their books stop being drafts.

### T-030 — Prove the book against its photographs: every page beside its picture, scored (owner, 2026-10-08)
- **Priority:** P0 · **Status:** first deliverable Live 2026-10-08 15:23 GMT at `cfb2f12` (PR #31; BUILD_STATUS step 34). Owner: 'if a user sent in a picture like this and an AI can't do better and make the user's work easy then why does the user have to pay for an AI like this' (page 1,078, Boampong v. Aboagye). Done: `mdcs/fidelity.py` measures and compares; the cloud page shows every finished page beside its photograph with a score out of 100 and notes, flags pages below 70, and keeps the result on the page row. **Still to do in the approved plan:** (2) fix what the scores expose — running head drawn as a title, verso/recto mirroring, the footnote rule, heading classes (T-020); (3) a 20-page proof set the owner signs off; optionally measure photographs at read time on Modal so the check costs nothing at download.

### T-031 — Make "Before you download" readable (owner, 2026-10-08)
- **Priority:** P1 · **Status:** DONE — live 2026-10-09 06:16 GMT at `393deae` (PR #27, merged by the owner) (BUILD_STATUS step 35; EL-153; ADR-017).
- **Owner's words:** "this page is long and boring". Eleven bullets at one weight, two duplicated, six of them things MDCS had already handled.
- **Done:** notices carry a tier and their full list; the page shows counts, then what needs eyes, then what was handled behind a fold, then what is only for the record; duplicates removed; the studio page weighted the same way. Suite 1,406 passed, 206 subtests.

### T-032 — The finished-book page crashed on the page-score columns (owner, 2026-10-09)
- **Priority:** P0 · **Status:** DONE — live 2026-10-09 at `540c477` (PR #33, merged by the owner; BUILD_STATUS step 36; EL-154).
- **What happened:** after #27 went live the owner's sourcebook page died under the review: `UndefinedColumn` on `fidelity`. PR #31's `ensure_fidelity_columns` was never called.
- **Done:** the schema guard runs it; the fidelity section fails as a section, not as the page; two regression tests. Suite 1,462 passed, 214 subtests.

### T-033 — Nobody using MDCS sees a traceback, a status code or a framework name (owner, 2026-10-09)
- **Priority:** P0 · **Status:** DONE — live 2026-10-09 at `91d8565` (PR #34, merged by the owner; BUILD_STATUS step 37; EL-155; ADR-018).
- **Owner's words:** "users do not need to see all of this" — the red traceback box and the "Connection failed with status 502" dialog. Research asked for: how professionals and large companies do it.
- **Done:** one calm message with a reference (detail in the log), production hides tracebacks, the 502 retry dialog reads "Reconnecting…" and clears itself. Rule in ENGINEERING_RULES. Suite 1,473 passed.
### T-034 — No blank page between a door and the workspace (owner, 2026-10-09)
- **Priority:** P1 · **Status:** DONE — live 2026-10-09 07:03 GMT at `eae94d3` (PR #35, merged by the owner; proved live 07:40 GMT) (BUILD_STATUS step 38; EL-156; ADR-019).
- **Owner's words:** "this blank page comes up … put the logo and the MDCS there, or make it load right into it … everything should be fast so that clients don't see that blank, dark, empty space."
- **Done:** an MDCS splash in the shell and on the public pages (`mdcs/splash.py`), the framework's placeholder retired, the bundle prefetched from the home page at image build; proved in headless Chrome in both appearances and with the cookie overriding the machine. Suite 1,492 passed, 229 subtests. Research (Streamlit source, forum, Caddy docs) recorded in the session log.
- **Seen live:** splash at 370-470 ms, bundle by 1.4 s, sign-in page drawn at 3.0-4.8 s. Safari gets no head start (it ignores `rel="prefetch"`).
- **Next:** the 1.6-3.4 s the live script takes between the bundle and its first visible element, on the sign-in path; the splash covers it, the owner's 'everything should be fast' does not stop at the splash.

### T-035 — Sign-ins end on their own after a while unused (owner, 2026-10-09)
- **Priority:** P1 · **Status:** DONE — live 2026-10-09 07:23 GMT at `9112aa1` (PR #36, merged on the owner's word; BUILD_STATUS step 39; ADR-020).
- **Owner's words:** "I logged in yesterday and it's still not logged out … after a while, if the application is not being used, it should log out."
- **Done:** idle timeout 30 minutes and absolute timeout 24 hours, both settings, enforced on the server at the gate and in the session query; the form says why; a browser timer brings an idle tab to the form by itself. Suite 1,484 passed.

### T-036 — Every account works in its own workspace (owner, 2026-10-09)
- **Priority:** P0 · **Status:** DONE in code 2026-10-19 on `feature/account-sign-in` (written 2026-10-09 on `feature/account-workspaces`, never pushed; BUILD_STATUS step 54; EL-066 resolved, EL-170; ADR-021).
- **Why now:** the sign-in page promised privacy the code did not give — the first item on the fix-before-sale list and SECURITY's Known Risk 1.
- **Done:** `mdcs/workspace.py` maps a signed-in account to its directory: a local run keeps the project directory, the account named by `MDCS_WORKSPACE_OWNER` (id or email) keeps it too, everyone else works in `accounts/<id>`; a bad or missing id is refused calmly, never placed in the shared root. `app.py` builds the store from it. `render.yaml` and `.env.example` carry the setting; DEPLOYMENT, SECURITY, ARCHITECTURE say what the boundary is. Suite 1,563 passed, 252 subtests.
- **Acceptance met:** a batch and page account A adds are absent from account B's store and the owner's (`tests/test_workspace.py`); the running app lands each account in its folder and refuses `../x` without a traceback (`AccountWorkspaceTests`).
- **Still open (owner):** set `MDCS_WORKSPACE_OWNER` on Render to your own account before inviting anyone; then sign in as two accounts and look.
