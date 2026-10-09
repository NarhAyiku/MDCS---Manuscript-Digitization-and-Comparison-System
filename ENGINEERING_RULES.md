# ENGINEERING RULES

Project-specific rules observed in this repository (code, records, commit
history) plus the owner's working agreement of 2026-10-01. The continuity
protocol in [`AGENTS.md`](AGENTS.md) is authoritative where the two overlap.

## Working agreement with the owner (2026-10-01)

- Understand → plan → implement → test → review → report. For a new task,
  present Understanding / Existing implementation / Plan / Files / Risks /
  Testing **before coding**, and wait for approval.
- Bugs: reproduce or trace to the root cause, explain it, propose the
  smallest fix, add a regression test.
- Major architectural or product decisions need owner approval
  (see `DECISIONS.md`).
- **No commit, push, or deploy unless the owner explicitly says so.**
  Approval for one action does not carry over to the next.
- Never touch production config, env vars, schema, data, auth or Modal
  secrets without explicit confirmation.

## Continuity (from AGENTS.md)

- Start: `python3 scripts/mdcs_session_log.py brief`, then
  `docs/BUILD_STATUS.md`, then `docs/ERROR_LEARNING.md`.
- End: `mdcs_session_log.py append …`; update BUILD_STATUS and add EL-###
  entries when state or lessons changed. ERROR_LEARNING is append-only.
- Several windows (Claude and Codex) work on the tree at once. Files changed
  in the last 20 minutes belong to someone else. Never stage another
  window's hunks as your own.

## Testing

- Canonical environment `.venv/` (Python 3.11.9); canonical command
  `.venv/bin/python -m pytest tests -q`. Record the exact count in the records.
- Tests are mostly `unittest.TestCase`, run by pytest; cloud services are
  faked in `tests/cloud_fakes.py`. No test calls a live provider.
- Streamlit UI tests use `AppTest` with the absolute `APP_SCRIPT`; arm a
  widget with its own `.run()` before clicking (EL-117).
- `pymupdf` is test-only and not in `requirements.txt`.
- Mocked tests are not evidence of live quality (EL-008); provider
  confidence is not accuracy (EL-004).

## Lint / types / build

- No configured linter, formatter, or type checker. `pyflakes` is installed
  in `.venv` and is used ad hoc
  (`.venv/bin/python -m pyflakes app.py mdcs scripts tests`). The baseline on
  2026-10-01 is 10 unused-import warnings. Do not add to that number.
- Build = Docker image (`Dockerfile`), which runs
  `scripts/brand_app_shell.py --check`; Docker is not available locally per
  the records. Static site: `python3 scripts/build_site.py` (also its linter).

## Code conventions observed

- Plain Python modules under `mdcs/`; pages under `mdcs/pages/`; cloud under
  `mdcs/cloud/`. Long explanatory docstrings and comments that cite EL-###
  entries. Match that density.
- User-facing copy is plain, specific English, and says what happened and
  what to do next. No jargon.
- Pydantic models for anything a model returns (`mdcs/layout.py`); validate,
  never trust model output.
- Machine-suggested wording stays separate from transcription until a human
  accepts it. Unreadable text is `[...]`, never invented.

## Data and SQL

- Postgres access only via `mdcs/cloud/db.py`, parameterised (`%s`), with
  short-lived connections and `prepare_threshold=None` (transaction pooler).
- State changes are conditional claims (`claim_book_status`), not blind
  updates (EL-101). Zero-row writes must fail loudly (EL-076).
- Schema lives in `mdcs/cloud/schema.sql` (idempotent). Additive columns or
  tables are created by the app on first use (`ensure_*`). There is no
  migration framework.
- The app connects as the table owner, so RLS does not protect app queries.
  Ownership checks belong in Python (`_owner_id()`).

## Providers and cost

- A refused page is returned as a result, not raised, so Modal does not retry
  and bill again (EL-071).
- Cap images at 2000 px and use a 300 s timeout (EL-046). Fund accounts
  before a run.
- Never send manuscript images or text to a provider without the owner's
  authorisation for that task.

## Secrets

- Never print, log, commit or document key values; names only.
  `scripts/mdcs_doctor.py` reports presence without values.
- Production uses real env vars (`MDCS_LOAD_DOTENV=0`), not `.env`.

## What a person sees when something breaks (owner, 2026-10-09)

- **Rule:** a person using MDCS never sees a traceback, an exception type,
  a status code, or the name of a framework. Every unexpected error shows
  one calm message in MDCS's own voice — what happened, that their work is
  safe, what to do — with a short reference in brackets; the full detail
  goes to the log under that reference (`mdcs/trouble.py`). A passing
  problem (the connection dropping during a deploy) gets a quiet
  "reconnecting" notice that clears itself, not a dialog. Production runs
  with `client.showErrorDetails=none` as the safety net; local runs keep
  full tracebacks.
- **Why:** the GOV.UK Design System's tested pattern, Nielsen Norman's
  error guidelines, and what every well-run product does. The owner saw
  `psycopg.errors.UndefinedColumn` and "Connection failed with status 502"
  where their book should have been (EL-154, EL-155).
- **How:** new page-level code is drawn inside `trouble.draw_or_report`
  or below something that is; a section that reads the database fails as
  a section, with a caption, not as the page.

## Sessions end on their own (owner, 2026-10-09)

- **Rule:** a sign-in ends after `MDCS_IDLE_MINUTES` without use (default
  30) and after `MDCS_SESSION_HOURS` in any case (default 24). Both are
  enforced on the server on every page draw and on every cookie restore
  (`mdcs.auth.require_sign_in`, `auth_sessions.restore`,
  `db.load_session`); the browser's own timer only brings the person back
  to the form sooner. A timeout ends the session exactly as Sign out does —
  row deleted, cookie taken back — and the form says why in one line.
  "Use" is a page draw for that session: a click, a load, or a book being
  uploaded or read (the dashboard polls while a job runs).
- **Why:** OWASP's session-management guidance — every session has an
  idle and an absolute timeout, 15-30 minutes idle for a low-risk
  application. The owner signed in one day and was still signed in the
  next (ADR-020).
- **How:** change the number in the environment, never the code. Anything
  that must survive longer than the idle window (an upload, a long read)
  must keep the page polling, which it already does.

## Git and deploy

- **Rule (owner, 2026-10-01, ADR-010):** work on `feature/<short>` or
  `fix/<short>` branches. `main` is production and merging to it is the
  deploy. **Agents never push to `main`; the owner merges.** Until
  2026-09-30 commits landed on `main` directly; that practice is over.
- **Commit messages make sense to anyone (owner, 2026-10-09).** The
  subject says what changed for the person using MDCS, in plain words, and
  the body says what was wrong, what was done about it and why — readable
  by someone who has never opened the code. Jargon only where no plain
  word exists; a function or file name may follow the plain words, never
  replace them. "Fix fidelity columns" fails this test; "Stop the finished
  book's page crashing: the database was never given the columns the page
  scores live in" passes it. Subjects are imperative. Bodies cite EL/step
  numbers and end with a Co-Authored-By line. Records-only commits carry
  `[skip render]`.
- Merging to `main` auto-deploys the Render web service. Modal is deployed
  separately (`modal deploy mdcs/cloud/modal_app.py`) from the committed tree.
