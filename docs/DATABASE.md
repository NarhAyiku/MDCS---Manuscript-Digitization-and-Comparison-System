# DATABASE

Source of truth: [`mdcs/cloud/schema.sql`](../mdcs/cloud/schema.sql) and
`mdcs/cloud/db.py`. Summarised 2026-10-01.

## Database Technology

- Supabase Postgres, reached with psycopg 3 (`psycopg[binary]>=3.2`) through
  the **transaction pooler on port 6543**. Use `prepare_threshold=None`.
- Short-lived connections, no pool. A 10 s socket timeout (EL-087).
- The direct `db.<ref>.supabase.co` host is IPv6-only and fails on IPv4
  machines; use the pooler string (EL-078).
- There is no SQLite. The Manuscript Workspace keeps its data on disk
  (below), not in the database.

## Schema Overview

| Table | Purpose |
|---|---|
| `mdcs_books` | one row per cloud book (owner, title, status, sources) |
| `mdcs_pages` | one row per page: source, reading, correction, run details |
| `mdcs_sessions` | sign-in sessions keyed by the hash of the cookie id |

## Tables

**`mdcs_books`**: `id` uuid PK (`gen_random_uuid()`), `owner_id` uuid
(deliberately not a foreign key to `auth.users`), `product` (default
'ebook'), `title` not null, `upload_batch`, `sources` jsonb, `total_pages`,
`status` (default 'awaiting_upload'), `error`, `language` (default 'auto'),
`created_at`, `updated_at`. Index `(owner_id, created_at desc)`.

**`mdcs_pages`**: PK `(book_id, page_number)`. `book_id` is a foreign key to
`mdcs_books` with on delete cascade. Columns:
- source: `source_key`, `source_index`, `source_name`
- `status` (pending/running/done/failed)
- reading: `image_key`, `text`, `document` jsonb
- correction: `correction` jsonb, `corrected_text`, `corrected_at`
- run details: `provider`, `model`, `word_count`, `unclear_count`, `attempts`, `error`
- timestamps: `started_at`, `completed_at`, `updated_at`

Indexes `(book_id, status)` and `(book_id, completed_at desc)`.

**`mdcs_sessions`**: `token_hash` PK, `user_id`, `email`, `access_token`,
`refresh_token`, `token_expires`, `created_at`, `last_seen_at`, `ends_at`.
Index `ends_at`.

## Relationships

`mdcs_pages.book_id → mdcs_books.id` (cascade). Ownership:
`mdcs_books.owner_id` holds the Supabase user id. Pages inherit ownership
through their book.

## Migrations

- There is no migration framework. `schema.sql` is idempotent and was run by
  hand on Supabase (2026-08-30).
- Additive changes are applied by the app on first use:
  `db.ensure_correction_columns`, `db.ensure_session_table`. Follow this
  pattern for additive columns only. Anything destructive needs owner
  approval and a manual plan.

## Important Constraints

- `anon` and `authenticated` have **all privileges revoked**. RLS is enabled
  with no policies. Do **not** add `force row level security`: the app
  connects as owner and has no JWT for `auth.uid()` (EL-075).
- Because the app is the owner, **RLS does not protect app queries**.
  Ownership checks are Python's job (`_owner_id()`, `list_books(owner_id=…)`).
- Status transitions use conditional claims (`claim_book_status`,
  `claim_stalled_book`). Writes that must change a row use
  `_execute(must_change=…)`.
- `db.renumber_pages` is two-phase, to move pages without primary-key
  collisions.

## Local file store (Manuscript Workspace)

`ProjectStore` (`mdcs/core.py`) under `MDCS_PROJECT_DIR`
(`/data/manuscript_project` on Render):
- `project.json`
- `images/{raw,processed,cleaned}`
- `text/{ocr,corrected,history}`
- `layout/{extracted,corrected,history}`
- `exports/`, `evaluation/ground_truth/`, `deleted_batches/`
- `batches/<id>/…` (reference text, reviewed manuscript, comparison)

Gitignored as manuscript material.

## Backup / Recovery Notes

- TODO — NEEDS VERIFICATION: Supabase backup plan or point-in-time recovery
  status. No record found.
- The Render disk `/data` has no documented backup (TODO — NEEDS
  VERIFICATION).
- Deleted Workspace batches go to `deleted_batches/` and can be recovered.
  Cloud book deletion removes the bucket objects first and then the rows. It
  is **not recoverable**.
- A project ZIP backup/restore exists in code but is not exposed in the UI
  (EL-012).
