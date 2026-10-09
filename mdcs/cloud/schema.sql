-- MDCS cloud pipeline schema.
--
-- Run this once against the project's Postgres database (in Supabase:
-- SQL Editor > New query > paste > Run). It is idempotent, so running it
-- again after an upgrade is safe.
--
-- Three tables. A book is the parent record created the moment an upload is
-- offered a destination; a page is one unit of work, created as a stub by
-- the inspection task and completed in place by whichever worker picks it
-- up. There is deliberately no third table for "results": a page's result
-- lives in the row that asked for it, so a page is never half-recorded in
-- two places. The third, `mdcs_sessions`, belongs to the web application
-- rather than the pipeline: it is what keeps a signed-in person signed in
-- across a page reload.

create extension if not exists "pgcrypto";

create table if not exists mdcs_books (
    id              uuid primary key default gen_random_uuid(),
    -- The signed-in account this book belongs to, when there is one. Kept
    -- as plain uuid rather than a foreign key into auth.users so the
    -- pipeline also runs against a database that has no Supabase auth.
    owner_id        uuid,
    product         text        not null default 'ebook',
    title           text        not null,
    -- The name the book's own title page gives it — title, edition, volume
    -- and part — kept beside the title the owner typed (EL-144). Null until
    -- the finished book has been looked at; empty when it gave no title.
    detected_title  text,
    -- Which visit to the upload panel these source objects came from. The
    -- inspection task reads only this batch's prefix, so a retry cannot
    -- pick up half of an abandoned earlier attempt.
    upload_batch    text        not null default '',
    -- What the browser actually put in the bucket, in key order: a list of
    -- {key, name, size} objects. Provenance, not addressing.
    sources         jsonb       not null default '[]'::jsonb,
    total_pages     integer,
    status          text        not null default 'awaiting_upload',
    error           text,
    language        text        not null default 'auto',
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now(),
    -- What the workers built for the finished book — the content stamp
    -- the files were made from, their keys in the bucket, when, and why
    -- an edition could not be built (EL-158). Null until a reading ends.
    prepared        jsonb
);

create index if not exists mdcs_books_owner_idx
    on mdcs_books (owner_id, created_at desc);

create table if not exists mdcs_pages (
    book_id         uuid        not null
                                references mdcs_books (id) on delete cascade,
    -- The page's position in the finished book, 1-based. Assigned by the
    -- inspection task in source order, so it is stable before any page has
    -- been read and does not depend on which worker finishes first.
    page_number     integer     not null,
    -- Which uploaded object this page is inside, and where inside it. A
    -- book photographed page by page has one source per page and an index
    -- of 0; a book uploaded as one PDF has one source and an index per page.
    source_key      text        not null,
    source_index    integer     not null default 0,
    source_name     text        not null default '',
    status          text        not null default 'pending',
    -- The rendered image of this page, once a worker has made one. This is
    -- what the live viewer shows beside the transcription.
    image_key       text,
    text            text,
    -- The full structured reading, as mdcs.layout.LayoutDocument serialises
    -- it. The plain text above is a convenience for display and search; the
    -- document is the artifact, and is what any export must be built from.
    document        jsonb,
    -- A person's corrected reading of the page, in the same shape as
    -- `document` and saved beside it, never over it. The reader's own text
    -- stays where it was so a correction can always be set aside again.
    -- Where a correction exists it is what the viewer shows and what the
    -- finished book is built from. `corrected_text` is its plain text, for
    -- the viewer; `corrected_at` says when it was last saved. All three are
    -- null until somebody edits the page.
    correction      jsonb,
    corrected_text  text,
    corrected_at    timestamptz,
    -- The finished page measured against this photograph (mdcs.fidelity):
    -- score, both sides' measures and notes; `fidelity_at` is when.
    fidelity        jsonb,
    fidelity_at     timestamptz,
    provider        text,
    model           text,
    word_count      integer,
    unclear_count   integer,
    attempts        integer     not null default 0,
    error           text,
    started_at      timestamptz,
    completed_at    timestamptz,
    updated_at      timestamptz not null default now(),
    primary key (book_id, page_number)
);

create index if not exists mdcs_pages_status_idx
    on mdcs_pages (book_id, status);

create index if not exists mdcs_pages_completed_idx
    on mdcs_pages (book_id, completed_at desc);

-- A database set up before pages could be corrected gains the three
-- correction columns here. `add column if not exists` makes this a no-op
-- everywhere else, which is what keeps the whole file safe to run again.
-- The application runs this same statement once per process
-- (`mdcs.cloud.db.ensure_correction_columns`), so a deployment is not one
-- forgotten manual step away from a viewer that fails on every page.
alter table mdcs_pages
    add column if not exists correction     jsonb,
    add column if not exists corrected_text text,
    add column if not exists corrected_at   timestamptz;

-- Each finished page's comparison with its photograph (mdcs.fidelity):
-- a score, the measures of both sides and the notes, written when the
-- book's pages are checked. The app adds these on first use as well.
alter table mdcs_pages
    add column if not exists fidelity    jsonb,
    add column if not exists fidelity_at timestamptz;

-- The name a book's own title page gives it, kept beside the title the
-- owner typed (EL-144). The application runs this once per process too
-- (`mdcs.cloud.db.ensure_title_columns`).
alter table mdcs_books
    add column if not exists detected_title text;

-- What the workers have built for a finished book — the content stamp the
-- files were made from, their keys in the bucket, when, and why an edition
-- could not be built (EL-158). The application adds this on first use too
-- (`mdcs.cloud.db.ensure_prepared_columns`).
alter table mdcs_books
    add column if not exists prepared jsonb;


-- A signed-in visitor's session, so a page reload does not sign them out.
-- Streamlit keys its session state to a WebSocket connection, so a refresh
-- opens a new one and the visitor is back at the sign-in form. The browser
-- therefore has to hold something — and what it holds is deliberately
-- worthless on its own: a random value whose SHA-256 is `token_hash` here.
-- The Supabase tokens never leave this side of the wire, and a session can
-- be ended by deleting its row rather than by waiting for a token to age
-- out. The application creates this table itself on first use
-- (`mdcs.cloud.db.ensure_session_table`), so an existing deployment needs
-- no manual step.
create table if not exists mdcs_sessions (
    token_hash    text        primary key,
    user_id       uuid,
    email         text,
    access_token  text        not null,
    refresh_token text        not null,
    token_expires bigint,
    created_at    timestamptz not null default now(),
    last_seen_at  timestamptz not null default now(),
    -- Slid forward on every visit, so a session ends after a month away
    -- rather than a month after it began.
    ends_at       timestamptz not null
);

create index if not exists mdcs_sessions_ends_at_idx
    on mdcs_sessions (ends_at);

-- ---------------------------------------------------------------------------
-- Access control
--
-- Supabase publishes every table in the `public` schema through PostgREST.
-- A table created without further thought is therefore readable, and
-- writable, by anyone holding the project's anon key — and the anon key is
-- publishable by design, not a secret. Left alone, `GET /rest/v1/mdcs_pages`
-- returns every transcription in the project to whoever asks.
--
-- MDCS never reads these tables that way. `mdcs/cloud/db.py` connects to
-- Postgres directly, as the role in MDCS_DATABASE_URL. So the REST surface
-- is not something to police with per-row policies; it is something to
-- remove.
--
-- What this does:
--
--   * takes every privilege away from the two roles PostgREST switches into,
--     so the REST API has nothing to offer on these tables at all; and
--   * enables row-level security with **no permissive policy**, which denies
--     every role that is not the table owner. The owner bypasses RLS, and
--     the owner is what MDCS connects as, so the pipeline is unaffected.
--
-- Do not add `force row level security`. That would police the owner too,
-- and MDCS has no JWT for `auth.uid()` to read — every read would return
-- nothing and every write would match no row. The pipeline now *reports*
-- that rather than silently losing pages (see `_execute(must_change=...)`),
-- but a loud outage is still an outage.

do $$
begin
    -- Guarded so this file also runs on a plain Postgres, where the roles
    -- PostgREST uses do not exist.
    if exists (select 1 from pg_roles where rolname = 'anon') then
        execute 'revoke all on mdcs_books from anon';
        execute 'revoke all on mdcs_pages from anon';
        execute 'revoke all on mdcs_sessions from anon';
    end if;
    if exists (select 1 from pg_roles where rolname = 'authenticated') then
        execute 'revoke all on mdcs_books from authenticated';
        execute 'revoke all on mdcs_pages from authenticated';
        -- Never granted back below, unlike the other two: a session row is
        -- a credential, and no browser has any business reading one.
        execute 'revoke all on mdcs_sessions from authenticated';
    end if;
end
$$;

alter table mdcs_books enable row level security;
alter table mdcs_pages enable row level security;
alter table mdcs_sessions enable row level security;

-- If a browser ever needs to read a book through the REST API directly,
-- grant it back narrowly and add these. `mdcs_pages` has no owner column of
-- its own on purpose — an owner denormalised onto every page is a second
-- copy of a fact that can drift from the first — so the link is a subquery,
-- covered by the primary key's leading column.
--
--   grant select on mdcs_books, mdcs_pages to authenticated;
--
--   create policy "read own books" on mdcs_books for select to authenticated
--     using ((select auth.uid()) = owner_id);
--
--   create policy "read own pages" on mdcs_pages for select to authenticated
--     using (exists (select 1 from mdcs_books b
--                    where b.id = mdcs_pages.book_id
--                      and b.owner_id = (select auth.uid())));
--
-- Note that `owner_id` is null for a book created on a deployment with no
-- sign-in configured, and `auth.uid() = null` is null rather than true, so
-- those books stay invisible to that surface. That is the safe direction.
