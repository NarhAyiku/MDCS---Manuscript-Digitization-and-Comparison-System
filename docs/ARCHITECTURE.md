# ARCHITECTURE

Reconstructed from source on 2026-10-01, including uncommitted work in the
tree. File-level detail is in [`../FEATURE_MAP.md`](../FEATURE_MAP.md). The
current state and deploy status are in [`BUILD_STATUS.md`](BUILD_STATUS.md).

## Overview

A single Python 3.11 Streamlit application (`app.py`) serves two products:
the **Manuscript Workspace** and the **E-Book Studio** (`?app=ebook`). It runs
behind Supabase sign-in. Pages are read by vision LLMs. Small jobs run on the
web server, either inline or as detached local processes. Whole books go
through a cloud pipeline: browser → Cloudflare R2 → Modal workers → Supabase
Postgres. A separate JS-free static site sits in front of the app (built, not
deployed).

```
Browser ──WebSocket──► Render web service "mdcs" (Docker, Streamlit, /data disk)
   │                       │  ├─ Supabase Auth (sign-in, OAuth PKCE, reset email)
   │ presigned PUT         │  ├─ Postgres via Supabase pooler :6543 (psycopg)
   ▼                       │  ├─ R2 (boto3: presign, list, read)
Cloudflare R2 ◄────────────┤  └─ Modal: Function.from_name(...).spawn
   ▲                       │
   │ read images           ▼
Modal app "mdcs": inspect_book → read_book → process_page.map (≤40) → finish_book
                  sweep every 2 min (the pipeline's clock)
                  └─► OpenAI (primary) / Gemini (fallback) vision APIs
```

## Components

| Component | Where | Notes |
|---|---|---|
| Web app | `app.py`, `mdcs/` | Streamlit ≥1.60 (1.63 in `.venv`) |
| Product shells | `mdcs/shell_manuscript.py`, `mdcs/shell_ebook.py` | |
| Pages | `mdcs/pages/` | overview, import_review, compare_review, export_page, complete_book_page, cloud_pipeline |
| Reader | `mdcs/vlm.py`, `mdcs/layout.py` | provider chain + Pydantic schema |
| Local store | `mdcs/core.py` `ProjectStore` | files under `MDCS_PROJECT_DIR` |
| Cloud pipeline | `mdcs/cloud/` | ingest state machine, db, objects, Modal app |
| Exports | `mdcs/complete_book_export.py`, `mdcs/page_facsimile.py`, `mdcs/exporters.py` | python-docx, reportlab |
| Static site | `site_src/` → `site/` | `scripts/build_site.py` |
| Ops scripts | `scripts/` | doctor, sweep, detached readers, session log |

## Data Flow

**Manuscript Workspace (local path).** Upload (`intake.py`) → page images in
`ProjectStore` → read inline or with a detached `scripts/mdcs_read_all.py`
process (`background_reading.py`) → layout JSON + text on disk → human
correction (`editor_component.py`) → comparison against the reference
edition → Word/PDF/HTML exports.

**E-Book cloud path.**
1. `cloud_pipeline.py` creates a `mdcs_books` row (`awaiting_upload`) and
   mints presigned PUT URLs for numbered slots.
2. The browser uploader (`cloud/uploader.py`, JS in an iframe) PUTs files
   directly to R2. Heartbeat and completion markers go under
   `books/<id>/control/`.
3. `ingest.start_inspection` spawns Modal `inspect_book`, or falls back to a
   detached `scripts/mdcs_inspect_upload.py`. It plans pages into
   `mdcs_pages` and claims the book `ready → reading`.
4. `read_book` maps `process_page` across pages. Each page renders the
   image, calls the VLM and writes the result row. `finish_book` marks it
   `complete`.
5. Modal `sweep` (every 2 minutes) runs `ingest.sweep_books` to recover
   stalled books. The UI polls with `st.fragment(run_every=…)`.
6. Export: `store_adapter.CloudBookStore` exposes rows to the same exporters.

Book status values: `awaiting_upload → inspecting → ready → reading →
complete | failed`. Page status values: `pending, running, done, failed`.

## Frontend Architecture

Streamlit only. Custom pieces: CSS injection (`styles.py`), a
`components.v2` structured editor, and `components.v1.html` iframes for the
uploader, the cookie writer and the connection notice. No JS build step.

## Backend Architecture

There is no API server; Streamlit is the only HTTP server. Business logic
lives in plain modules. Background work is done by Modal functions, detached
`subprocess.Popen` workers (argument lists, never a shell), or thread pools.
There is no message broker: Postgres row status with conditional claims is
the queue.

## Database Architecture

Supabase Postgres, reached by psycopg 3 through the transaction pooler. There
are three tables. See [`DATABASE.md`](DATABASE.md). Manuscript Workspace data
is on disk, not in the database.

## External Services

| Service | Use | Config (names only) |
|---|---|---|
| Render | web service + (planned) static site | `render.yaml` |
| Supabase Auth | sign-in, OAuth, email | `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `MDCS_REQUIRE_AUTH`, `MDCS_ALLOW_SIGN_UP`, `MDCS_OAUTH_PROVIDERS`, `MDCS_PUBLIC_URL` |
| Supabase Postgres | pipeline state, sessions | `MDCS_DATABASE_URL` |
| Cloudflare R2 | photographs, page images | `MDCS_OBJECT_STORE_*`, `MDCS_UPLOAD_URL_TTL_SECONDS`, `MDCS_DOWNLOAD_URL_TTL_SECONDS` |
| Modal | page fan-out | `MDCS_MODAL_APP`, `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET`; worker secret `mdcs-secrets` |
| OpenAI | primary reader | `OPENAI_API_KEY`, `MDCS_VLM_*`, `MDCS_HIGH_ACCURACY_VLM_MODEL` |
| Google Gemini | fallback reader | `GEMINI_API_KEY`/`GOOGLE_API_KEY` |
| Anthropic | reader (disabled in deploy) | `ANTHROPIC_API_KEY` |

## Authentication

See [`SECURITY.md`](SECURITY.md). In summary: Supabase password and Google
PKCE sign-in, with tokens held server-side; an `mdcs_session` cookie holding
a random id whose hash keys `mdcs_sessions`; 30-day sliding expiry;
`MDCS_REQUIRE_AUTH=1` fails closed.

## AI/ML Architecture

- `vlm.py` builds one prompt (`mdcs-layout-v7-emphasis-alignment`), sends the
  image (max 2000 px) and validates the reply against `layout.py` models.
- On failure it falls back along `MDCS_VLM_FALLBACK_PROVIDERS`. A refused page
  is returned as a result, not raised, so Modal does not retry and bill
  twice.
- Cost estimates are in `cost.py`. A ground-truth evaluation harness is in
  `evaluation.py` and `scripts/mdcs_eval.py`, with no ground truth yet.

## Deployment

See [`DEPLOYMENT.md`](DEPLOYMENT.md). A push to `main` auto-deploys Render.
Modal is deployed by hand with `modal deploy`.

## Known Constraints

- Single Render instance (disk-pinned), so a redeploy drops sessions.
- Each signed-in account has its own store root under
  `MDCS_PROJECT_DIR/accounts/<id>`; the account named by
  `MDCS_WORKSPACE_OWNER` keeps the project directory itself
  (`mdcs/workspace.py`, EL-066 resolved, ADR-021). No sharing between
  accounts.
- Modal concurrency is capped at 40. Provider rate limits at that
  concurrency are untested.
- Docker is not available on the owner's machine, so image builds are proven
  only on Render.

## Open Questions

- TODO — NEEDS VERIFICATION: which commit is currently live on Render, and
  which tree Modal was last deployed from.
- `bulk_processing_architecture.md` (root) is an older, unimplemented
  proposal. The cloud pipeline superseded it in practice.
