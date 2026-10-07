# API

MDCS has **no REST/HTTP API of its own**. Streamlit is the only HTTP server
(verified 2026-10-01: no FastAPI or Flask, and no Modal web endpoints). The
contracts that other parts of the system depend on are listed below. Change
them only deliberately.

## 1. HTTP surface served by the app

| Route / param | Purpose | Code |
|---|---|---|
| `GET /_stcore/health` | Render health check (Streamlit built-in) | `render.yaml` |
| `?app=ebook` / `?app=manuscript` | choose the product | `mdcs/session.py:30` |
| `?code=…&mdcs_auth=provider&mdcs_flow=…` | OAuth (PKCE) return from Supabase/Google | `mdcs/auth.py` `handle_auth_return` |
| `?mdcs_auth=recovery&type=recovery&token_hash=…` | password-reset link (must match the Supabase email template) | `mdcs/auth.py` |
| `?error=…&error_description=…` | provider error return | `mdcs/auth.py` |
| Cookie `mdcs_session` | random session id; SHA-256 keys `mdcs_sessions` | `mdcs/auth_sessions.py` |

All auth params are cleared from the URL after use. **Dependency:** the
Supabase "Reset Password" email template and the Redirect URLs must match
these shapes (BUILD_STATUS step 21).

## 2. Modal functions (internal contract, app `mdcs`)

Defined in `mdcs/cloud/modal_app.py` and called by name via
`modal.Function.from_name(MDCS_MODAL_APP, …).spawn(...)` from
`mdcs/cloud/ingest.py`.

| Function | Input | Behaviour | Limits |
|---|---|---|---|
| `inspect_book` | book id | plans pages from R2 objects, claims `ready→reading`, spawns `read_book` | timeout 1800 s |
| `read_book` | book id | `process_page.map(jobs)`, then `finish_book` | timeout 3600 s |
| `process_page` | page job | reads one page and writes its row; returns a refusal as data, not an exception | timeout 900 s, `Retries(2)`, `max_containers=40` |
| `sweep` | — | `ingest.sweep_books()` every 2 min | |

**Compatibility:** web and Modal are deployed separately. Any signature
change must be deployed to Modal before, or together with, the Render push.

## 3. Object-store key scheme (R2)

`mdcs/cloud/objects.py`:
- `books/<book_id>/source/<batch>/<NNNN>-<name>`: uploaded originals (slot = page ordinal)
- `books/<book_id>/pages/<NNNNN>[-token].png`: rendered page images
- `books/<book_id>/control/<visit>.{active,done}`: upload heartbeat and completion markers

Presigned PUT/GET URLs. TTLs come from `MDCS_UPLOAD_URL_TTL_SECONDS` and
`MDCS_DOWNLOAD_URL_TTL_SECONDS`. The bucket CORS rule must list the app
origin.

## 4. Reader output schema

Pydantic models in `mdcs/layout.py` (`LayoutDocument`,
`ManuscriptPageExtraction`, blocks with bbox, `emphasis` spans, `alignment`).
Readings made under older prompt versions must still validate.

## Tests

`tests/test_auth.py`, `test_auth_sessions.py`, `test_session` paths in
`test_product_separation.py`, `test_cloud_ingest.py`, `test_cloud_tasks.py`,
`test_cloud_objects.py`, `test_layout.py`, `test_vlm.py`.
