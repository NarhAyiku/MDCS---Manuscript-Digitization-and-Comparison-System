# SECURITY

Security posture as observed on 2026-10-01, reviewed again on 2026-12-12
(EL-197, EL-198), from source, the records and requests to the live services.
Lessons in detail are in [`ERROR_LEARNING.md`](ERROR_LEARNING.md) (EL-###).
**The GitHub repository is public** (it was private for a time from
2026-10-09, EL-038). Treat every byte ever committed as published: no keys, no
manuscript pages, no personal addresses, and no description of a weakness that
is still open.

## Authentication

- Supabase Auth (`mdcs/auth.py`) supports email and password, Google OAuth
  with PKCE, and password recovery through `verify_otp(token_hash)`.
  Sign-up is off unless `MDCS_ALLOW_SIGN_UP` is set.
- `MDCS_REQUIRE_AUTH=1` in production fails closed: if sign-in is
  misconfigured, everyone is refused.
- Sign-ins end on their own: after `MDCS_IDLE_MINUTES` unused (30) and
  after `MDCS_SESSION_HOURS` in any case (24), both checked on the server
  on every page draw and every cookie restore (ADR-020).
- The gate decides who enters; `mdcs/workspace.py` decides what they may
  open (below). The sign-in page's wording — "a workspace only your account
  can open" — is true of the code since 2026-10-09 (EL-066).
- Sessions (`mdcs/auth_sessions.py`): the cookie `mdcs_session` holds 32
  random bytes. Only their SHA-256 is stored, in `mdcs_sessions`, and the
  Supabase tokens never reach the browser. Expiry slides over 30 days.
  Signing out deletes the row.
- The PKCE verifier is kept server-side under a random `mdcs_flow` id in a
  locked store with a TTL (15 min) and a size cap (2000).
- Each visitor gets their own Supabase client (EL-067, resolved 2026-09-30).
- The reset form gives the same reply whether or not the account exists.
- Google was enabled in Supabase on 2026-10-19 with new sign-ups switched
  off there, so a Google account without an existing MDCS account is
  refused. The gate draws a provider button only when Supabase reports the
  provider enabled (`offered_providers`, EL-146).
- Status: the Google round trip is proven live (2026-10-19: Google →
  Supabase → MDCS, refused with `signup_disabled` for an address without
  an account, and the gate now says so, EL-169). A completed Google sign-in
  and the first live reset are still to be seen (EL-122).

## Authorization

- **Manuscript Workspace and E-Book Studio: one on-disk workspace per
  account** (EL-066, resolved 2026-10-09 on `feature/account-workspaces`;
  ADR-021). `app.py` builds the `ProjectStore` on
  `workspace_root(MDCS_PROJECT_DIR, current_user())`: the project folder
  itself when no account service is configured or for the account named by
  `MDCS_WORKSPACE_OWNER` (id or email, case ignored), otherwise
  `accounts/<user id>`. The id must match `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`
  or the account is refused — never placed in the shared root. Every page
  takes its paths from the store, so there is one seam and it is tested
  (`tests/test_workspace.py`, `AccountWorkspaceTests` in `tests/test_app.py`).
  Still none: per-batch permissions, roles, or sharing between accounts.
  **Operational step:** `MDCS_WORKSPACE_OWNER` must be set on Render before
  a second account is let in; unset, the owner too lands in an empty
  `accounts/<id>` folder (the old pages stay on the disk, untouched).
- **Who may enter** once signed in is `MDCS_ALLOWED_ACCOUNTS` (addresses
  and `@domains`; empty admits everyone). With Supabase sign-ups open and
  Google enabled, this list is the only thing between a public sign-in and
  public page reading on the owner's keys; the gate signs an account outside
  it out again (`account_admitted`, `NOT_ADMITTED_NOTICE`).
- **Cloud books are owner-scoped in Python.** `list_books(owner_id=…)`
  filters, and deletion re-checks the owner
  (`mdcs/pages/cloud_pipeline.py:162`). Opening a book
  (`cloud_pipeline.py:709`) has no owner comparison. The risk is low because
  the id comes from server session state (TASKS T-006).
- Opening a cloud book now makes the same owner comparison as deleting one
  (`_belongs_to_visitor`, 2026-12-12).
- The database closes the REST surface entirely (revokes plus RLS with no
  policies). App queries run as owner and bypass RLS. See `DATABASE.md`.

## Secrets

- `.gitignore` covers `.env`, `.env.*` (except `.env.example`),
  `.streamlit/secrets.toml`, keys and credentials JSON.
- Local `.env` and its two backups are mode `0600` (checked 2026-10-01).
  This supersedes the "0644" observation in EL-003 and BUILD_STATUS.
- Production sets real env vars (`sync: false` in `render.yaml`) with
  `MDCS_LOAD_DOTENV=0`. Modal workers use the secret `mdcs-secrets`.
- `scripts/mdcs_doctor.py` reports which variables are present, never their
  values. Database errors are scrubbed of credentials (EL-079).
- Scan 2026-10-01: no live key patterns in tracked or untracked files. The
  only hit is a deliberate fake Postgres URL in `tests/test_cloud_db.py:242`.
- Scan 2026-12-12: every object reachable from a published branch (1,616)
  compared with the live values and with key patterns. No key found.
- GitHub secret scanning and push protection are on. There is no CI.

## User Data

- Manuscript images, transcriptions and exports are the user's material.
  They are gitignored (`manuscript_project/`, `*.docx`, `*.pdf`).
- **Not gitignored:** three `Screenshot *.png` files at the repository root
  (TASKS T-011).
- Cloud data lives in R2 and Supabase Postgres. Deleting a cloud book is not
  recoverable.

## External Services

- Page images are sent to OpenAI, falling back to Gemini, with
  `store=False` for OpenAI. The cloud pipeline sends every page of a book.
  Interactive sends are started by a button, and the UI copy describes the
  boundary (EL-017). There is no audit event for batch or background sends.
- Agents must never send manuscript material to a provider without the
  owner's explicit authorisation for that task (AGENTS.md).

## Input Validation

- Intake identifies file formats by content, not by extension. Zip files
  are opened in memory with a member-count limit and size-claim checks, and
  names are reduced to `Path(...).name`. Nothing calls `extractall`
  (`mdcs/intake.py`).
- R2 keys are built from book ids and slot numbers, never from raw filenames
  alone.
- SQL is parameterised. One f-string in `db.list_books` builds the WHERE
  clause from fixed column names only.
- Model output is validated against Pydantic (`mdcs/layout.py`).
- `unsafe_allow_html=True` is used about 35 times. These uses have not been
  audited one by one (NEEDS VERIFICATION).

## Logging

- Production shows no stack traces (`deploy/start.sh` passes
  `--client.showErrorDetails=none`). On the cloud pages a library's own error
  text goes to the log under a reference, and the page shows the reference
  (`mdcs/visitor_errors.py`).
- There is no monitoring or alerting service. Logs live in Render and Modal
  dashboards only.

## Dependency Security

- `requirements.txt` states ranges; `constraints.txt` the exact versions the
  suite passed on, which the web image installs. Regenerate it from a clean
  environment, run the suite, then
  `pip-audit --no-deps --disable-pip -r constraints.txt`.
- Dependabot alerts and weekly update pull requests are on.
- `pymupdf` (AGPL) is used only in the Modal image and in tests, not in the
  web image.

## Known Risks (ranked)

1. ~~Shared Manuscript Workspace data across accounts, with privacy copy that
   says otherwise (EL-066).~~ **Resolved 2026-10-09** — one workspace per
   account (ADR-021). What remains: `MDCS_WORKSPACE_OWNER` has to be set on
   the live service, and the separation has not yet been exercised by two
   real accounts on Render.
2. ~~Stack traces shown in production.~~ Resolved (`deploy/start.sh`).
3. ~~No secret-scanning guard.~~ GitHub push protection is on.
4. ~~No owner check when opening a cloud book.~~ Resolved 2026-12-12.
5. No budget controls on provider or Modal spend beyond the provider
   accounts' own limits.
