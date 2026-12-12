# PROJECT STATE

Last updated: 2026-10-01 evening (first UAT and its fixes, Claude). Snapshot only — the
living, detailed handoff is [`docs/BUILD_STATUS.md`](docs/BUILD_STATUS.md);
the timeline is [`docs/SESSION_LOG.md`](docs/SESSION_LOG.md). If this file
disagrees with those or with the repository, they win.

## Project

- **Name:** MDCS — Manuscript Digitization and Comparison System
- **Purpose:** turn phone photographs (or PDFs) of fragile books and
  manuscripts into checked, readable text, and into typeset Word/PDF books.
  Two products in one Streamlit app:
  - **Manuscript Workspace** — page-by-page reading, correction, and comparison
    against a published reference edition (original brief:
    `Manuscript Digitization and Comparison System (MDCS).md`).
  - **E-Book Studio** (`/?app=ebook`) — upload a whole book, read it in the
    cloud, export a facsimile-faithful Word/PDF edition.
- **Users:** the owner and a small pilot circle (an Editor who uploads and
  corrects; reviewers who read reports). Sign-up is off by default.
- **Status:** on Modal since 2026-12-12 (step 79), at https://rose-scottman--mdcs.eu-west.modal.run
  behind Supabase sign-in; Render is suspended over its bill.
  Before that: "authenticated Render web app with live R2, Postgres and Modal workers;
  **not production-ready**" (BUILD_STATUS, 2026-09-11).

## Verified this session (2026-10-01)

| Check | Command | Result |
|---|---|---|
| Test suite (working tree, incl. uncommitted work + UAT fixes) | `.venv/bin/python -m pytest tests -q` | **1211 passed, 130 subtests, 0 failed** (46.6 s; Python 3.11.9, Streamlit 1.63.0) |
| Lint | `.venv/bin/python -m pyflakes app.py mdcs scripts tests` | 10 unused-import warnings, no errors |
| Type check | — | **None configured** (no mypy/pyright config) |
| Build | Docker | NEEDS VERIFICATION — not run this session |
| Live service | — | Not contacted this session |

## Current line of work

Making the finished book fit to send. The first UAT (2026-10-01, real 747-page
sourcebook `a1159938`) found neither edition sendable; seven fixes are in
code on `fix/uat-sourcebook-findings` (BUILD_STATUS step 22, EL-123–127),
suite 1,211 green. In progress: plain folios + photographed cover (colour and
greyscale); filling the page like the photograph. Next: a 20-page proof-set
re-read under prompt v7 (~$1) then the whole book (~$30) for italics.

Owner decisions 2026-10-01: branching = feature branches, owner merges
(ADR-010); CI yes; faithful-to-the-hard-copy output with plain page numbers
in sequence; cover reproduced from the photograph.

## Deployment status

- `main` at `b5ccc0f` is **live** on Render (deploy finished 2026-09-30 10:12 UTC, confirmed via `render deploys list` 2026-10-01).
- `MDCS_PUBLIC_URL` and `MDCS_OAUTH_PROVIDERS=google` are live (step 53,
  2026-10-19). Google is enabled in Supabase; sign-ups there were off at the
  time. Per-account workspaces and the `MDCS_ALLOWED_ACCOUNTS` list are on
  `feature/account-sign-in` (step 54); once merged the owner sets
  `MDCS_WORKSPACE_OWNER`, turns sign-ups on, publishes the consent screen.
- Modal app `mdcs` deployed separately (`modal deploy`), last from committed
  tree on 2026-09-03 per records — NEEDS VERIFICATION for current state.
- Static site `mdcs-site` defined only in the **uncommitted** `render.yaml`;
  not deployed.

## Uncommitted work in the tree (not this session's)

33 modified + 18 untracked paths, produced by earlier Claude windows
(S-040 … S-053), tests green with them. By feature:

- Facsimile export: `mdcs/page_facsimile.py`, Liberation Serif fonts,
  prompt v7 emphasis/alignment, roman folios (BUILD_STATUS step 14).
- Natural filename order: `mdcs/natural_order.py` (step 20d).
- Upload robustness + "check what reached storage" (steps 16–17).
- Stall notice, sidebar arrow, palette tokens (step 20 a–c).
- Static site `site/`, `site_src/`, `scripts/build_site.py` (step 8).
- `render.yaml`: Claude removed from fallback chain, `mdcs-site` added.
- Three root screenshots (untracked, **not gitignored** — do not commit).

## Known bugs / open risks (top items)

1. ~~No per-account isolation in the Manuscript Workspace~~ (EL-066) —
   **resolved in code 2026-10-09** on `feature/account-workspaces`: one
   directory per account, the owner keeps the existing one by
   `MDCS_WORKSPACE_OWNER` (ADR-021). Left to do: set that variable on Render
   before inviting a second account.
2. **Production shows Python stack traces** to users
   (`.streamlit/config.toml` `showErrorDetails = "stacktrace"`; not overridden
   in the Dockerfile `CMD`).
3. Stall recovery needs two clocks in series (EL-118/EL-121 follow-ups) — not
   implemented.
4. Gemini fallback returns sparser structure, and the primary failure reason
   is not recorded (EL-095, EL-112 fallback).
5. **Accuracy is unmeasured:** zero human ground-truth transcriptions.
6. No CI, no type checking, no documented rollback.

## Blocked on the owner

- `render login` (token expired) → confirm deploy of `b5ccc0f`, set the two
  env vars.
- Google Cloud OAuth client; enable Google in Supabase; Site URL/redirects;
  reset-password email template (BUILD_STATUS step 21 a–d).
- Set `MDCS_VLM_FALLBACK_PROVIDERS=gemini` in Modal secret `mdcs-secrets`.
- Decide whether/how to commit the uncommitted feature work.
- Human transcriptions for an evaluation set.
- Static site: custom domain, contact address, analytics (docs/WEBSITE.md).

## Next actions

See [`TASKS.md`](TASKS.md).
