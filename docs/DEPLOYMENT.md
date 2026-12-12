# Deploying MDCS

## Why not Vercel

Vercel is a static and serverless-function host. MDCS is a Streamlit app, and
the two models do not meet:

- **Streamlit holds a WebSocket open for the whole of a visitor's session.**
  On Vercel a WebSocket lives inside a function invocation and dies with it —
  five minutes by default, thirty at most on Pro, and only in the public beta
  that shipped in June 2026. A reading session outlives that.
- **The filesystem is ephemeral and per-invocation.** `manuscript_project/`
  holds page images, transcriptions, and exports across sessions. On Vercel it
  would vanish between requests.
- **Batch reading runs are detached child processes.** `mdcs/background_reading.py`
  spawns a reader that must survive Streamlit reruns, closed tabs, and app
  restarts. A serverless function cannot host a process that outlives it.
- **Connections are not pinned across instances.** `st.session_state` lives in
  one server process; without a single long-running process it reads empty.

None of this is a configuration problem, so there is no `vercel.json` that
fixes it. MDCS needs a host that runs a persistent container.

## Modal (where it runs since 2026-12-12)

The site and the application run on Modal, from the same `Dockerfile`, beside
the page workers: `mdcs/cloud/web_app.py`, app `mdcs-web`, at
`https://rose-scottman--mdcs.eu-west.modal.run`. One container at most, none
while nobody is looking, so an idle day costs nothing. Render is below, kept as
the second way; its service is suspended over an unpaid bill (EL-199).

**Deploy**, from a clean checkout or export of `main` — merging does *not*
deploy it, as it did on Render:

    modal deploy mdcs/cloud/web_app.py        # the site and the application
    modal deploy mdcs/cloud/modal_app.py      # the page workers, when they changed

The web deploy must run from the repository root of that clean tree; the image
is built from it. A change to `REGION`'s partner `ROUTING_REGION` changes the
public address and needs `modal app stop mdcs-web` first.

**Settings.** What is nobody's secret is in `SETTINGS` in the file. The rest is
the Modal secret `mdcs-web-secrets`: `OPENROUTER_API_KEY`, `GEMINI_API_KEY`,
`SUPABASE_URL`, `SUPABASE_ANON_KEY`, `MDCS_DATABASE_URL`, the four
`MDCS_OBJECT_STORE_*`, `MDCS_PUBLIC_URL`, `MDCS_WORKSPACE_OWNER` and
`MDCS_ALLOWED_ACCOUNTS`. No Modal token is needed: a Modal container may
already start the workers. Change one in the Modal dashboard and redeploy.

**Who may enter.** `MDCS_ALLOWED_ACCOUNTS` holds the owner's account only.
Supabase lets any Google account sign up, and whoever is admitted reads pages
on the owner's keys, so an invitation is an address added to that list.

**Three things outside the repository name the address** and must follow it:

1. Supabase → Authentication → URL Configuration: *Site URL* is the address;
   *Redirect URLs* holds the address followed by `/**`.
2. Cloudflare R2 → the bucket → Settings → CORS policy: the address joins
   `AllowedOrigins`. Until it does every upload fails in the browser;
   `scripts/mdcs_doctor.py --check-upload --origin <address>` says which.
3. `site_src/pages.toml` and `scripts/brand_app_shell.py`, then
   `scripts/build_site.py` — these two are in the repository and tested.

**Storage.** Manuscript projects live on the Modal Volume `mdcs-projects`,
mounted at `/data`. It started empty: the owner's 1,820 pages are on the Mac
and on Render's suspended disk. Cloud books need neither.

**Cost.** 0.25 core and 1 GiB is about 2.4 cents an hour at Modal's base price,
more for the named region, and only while awake. `modal billing report --for
today` is the bill. The workspace budget in Modal's dashboard is the stop.

## Render (the second way; suspended)

Render runs a persistent process, supports WebSockets in full, allows a
100-minute request timeout, and can mount a disk that survives deploys.

1. Push this repository to GitHub, and note which branch you want deployed.
   The Blueprint asks for one; it does not have to be `main`.
2. Create the Supabase project **first** and have its URL and `anon` key to
   hand. `MDCS_REQUIRE_AUTH=1` is set in the blueprint, which means a
   missing or broken sign-in configuration closes the door rather than
   leaving a public URL open to whoever finds it. Deploying without those
   two values gives a service that starts and then refuses everyone,
   including you. See [Sign-in with Supabase](#sign-in-with-supabase).
3. In Render, choose **New > Blueprint** and select the repo and branch.
   Render reads [`render.yaml`](../render.yaml) and configures the service,
   the health check, and a 10 GB disk mounted at `/data`.
4. When prompted, paste `OPENAI_API_KEY` — without a key pages can be
   imported but never read — plus `SUPABASE_URL` and `SUPABASE_ANON_KEY`.
   `ANTHROPIC_API_KEY` and `GEMINI_API_KEY` are optional and only add
   failover. All are marked `sync: false`, so they are entered in the
   dashboard and never stored in the repository.
5. Deploy. The first build installs the Python dependencies from the
   [`Dockerfile`](../Dockerfile) and is the container's first real proof;
   later deploys reuse the cached layers.
6. Open the service URL, create your account, and check the E-Book Studio
   at `/?app=ebook` before uploading a whole book.

### Before the first real book

- **Put credit on the account before starting a run, not during one.** A
  400-page book is roughly $15 at the pinned model. A run that meets an
  empty balance stops early and leaves the remaining pages unread — that is
  correct behaviour, but it is still a stalled book, and it has happened
  here before (see EL-052 in `ERROR_LEARNING.md`).
- **Check the estimate the studio shows above the start button.** It is
  measured from this project's own history and is the number to fund
  against; keep at least the top of its range available.
- **Adding a whole book as one PDF is the cheapest upload.** Streamlit holds
  every uploaded file in server memory until the import finishes, so several
  hundred photographs at once is the memory-heaviest way to submit a book.
  A PDF or a multi-page scan is expanded into pages on the server.

### What changes on Linux

- **Nothing about reading.** Pages are read by an AI vision service, so the
  server and a laptop run the identical code path and produce the same text.
  No OCR engine is installed in the image.
- **The disk is 10 GB by default.** A local store of tens of gigabytes needs
  `sizeGB` raised in `render.yaml` before it fills.
- **A mounted disk pins the service to one instance.** That is correct for
  Streamlit session state, but it means no zero-downtime deploys: a redeploy
  briefly drops connected sessions.

### Cost

Two separate bills, and it is worth keeping them apart.

**Hosting**, charged by Render whether or not anything is read: the
`standard` plan the blueprint uses is about $25/month, plus roughly
$0.25/GB/month for the disk — about $2.50 for the 10 GB it mounts. The plan
is `standard` rather than `starter` for memory, not speed: Streamlit holds
uploaded files in server memory, so a large photograph upload would be
killed on starter's 512 MB. If books are always added as a single PDF,
`plan: starter` is viable and drops hosting to about $7/month.

**Reading**, charged by the AI provider per page: about 3.7 cents a page at
the pinned `gpt-5.6-terra`, so roughly $15 for a 400-page book. The studio
estimates each run before it starts.

`MDCS_HIGH_ACCURACY_VLM_MODEL=gpt-5.6-terra` in the blueprint is what keeps
the second number where it is. Page reading asks for the high-accuracy
model, whose built-in default is `gpt-5.6-sol` at about four times the
price. Do not remove that variable to "improve quality" without reading
EL-052 first: on this material the difference was punctuation-level.

## Sign-in with Supabase

Supabase is **not** an alternative host. Its architecture is Postgres, Auth,
PostgREST, Realtime, Storage, and Edge Functions — and Edge Functions are
TypeScript on Deno, short-lived and cold-starting, with the docs pointing
heavy work at background workers. There is no Python runtime and no container
anywhere in it, so MDCS cannot run on Supabase.

What Supabase does supply is the accounts MDCS has never had.

1. Create a Supabase project.
2. From **Project Settings > API**, copy the project URL and the `anon`
   publishable key.
3. Set `SUPABASE_URL`, `SUPABASE_ANON_KEY`, and `MDCS_REQUIRE_AUTH=1` on the
   Render service. `render.yaml` already prompts for all three.
4. Set `MDCS_WORKSPACE_OWNER` to your own account — the user id shown under
   **Authentication > Users**, or the email you sign in with. This is the
   account that keeps the project folder the pages already live in; see
   *Each account has its own workspace* below. `render.yaml` prompts for it.
5. Decide how people get in. Either invite them under **Authentication >
   Users** with **Allow new users to sign up** off, or switch it on and let
   "Continue with Google" create their account (see *Letting people in*
   below). The email-and-password form's own create-account tab stays
   closed unless you set `MDCS_ALLOW_SIGN_UP=1`; Supabase's default sender
   delivers confirmation emails only to project members, so Google is the
   reliable way for a newcomer.

Tick **Auto Confirm User** when creating the account. Without it Supabase
withholds sign-in until a confirmation email is clicked, and the default
sender only delivers to project team members at two messages an hour — so the
email may never arrive. An account in that state is told so at sign-in rather
than being blamed for a wrong password.

### Google and other providers

Set `MDCS_OAUTH_PROVIDERS=google` to offer a "Continue with Google" button,
and `MDCS_PUBLIC_URL` to the address browsers reach the service on. Enable the
same provider under **Authentication > Sign In / Providers** in Supabase (a
Google Cloud OAuth client of type Web application, with the redirect URI
`https://<project-ref>.supabase.co/auth/v1/callback`, supplies the client id
and secret), and add `MDCS_PUBLIC_URL` to that project's redirect allow list.
The gate asks the project's public settings endpoint (`/auth/v1/settings`)
every five minutes and draws only the providers Supabase reports enabled, so
a provider named here before the dashboard step is held back rather than sent
to Supabase's "provider is not enabled" page (EL-146); the button appears on
its own within five minutes of the provider being switched on.

### Letting people in

A provider sign-in creates a Supabase account for anyone the provider
vouches for when **Allow new users to sign up** is on in the same Supabase
screen; off, an unknown Google account is refused with "Signups not allowed
for this instance" and the gate says so (EL-169). With it on, three things
decide what a newcomer gets:

- **Their own workspace.** Every account works in `accounts/<user id>`
  (*Each account has its own workspace*, below), so a newcomer sees nothing
  of anyone else's. Set `MDCS_WORKSPACE_OWNER` first, or the owner's own
  pages are the ones that go missing.
- **`MDCS_ALLOWED_ACCOUNTS`.** Empty, every signed-in account is admitted,
  and every one of them can read pages on the keys this service carries.
  Set it to addresses and `@domains` to admit only those; anyone else is
  signed out again with one sentence saying so. The gate tells a newcomer
  that the Google button creates their account only when sign-ups are open
  *and* this list is empty, so nothing is promised that is then refused.
- **Google's consent screen.** While it is in *Testing* in Google Cloud,
  only the addresses listed there as test users may sign in; publish it
  (**Audience > Publish app**, no review needed for the email and profile
  scopes) to admit any Google account.

The return trip uses PKCE. Supabase's Python client is created once per
process and shared by every visitor, so the code verifier it keeps internally
would be overwritten whenever two people signed in at the same moment. MDCS
lifts the verifier into each visitor's own session as soon as the provider URL
is built, and hands it back explicitly at the exchange.

`MDCS_PUBLIC_URL` is also the return address for password-reset emails.
Without it Supabase uses the project's Site URL, which is correct while there
is one deployment and silently wrong once a staging copy exists.

### Forgotten passwords

The sign-in page offers "I have forgotten my password", which asks Supabase to
email a recovery link, and "My confirmation email never arrived", which sends
the sign-up confirmation again. Both reply the same way whether or not the
address has an account: the page is public, so a distinct "no such account"
would turn it into a way of testing which addresses are registered.

Both depend on Supabase actually sending email. The default sender only
delivers to project team members, at two messages an hour, so configure an
SMTP sender under **Project Settings > Auth** before relying on either.

The gate fails shut: with `MDCS_REQUIRE_AUTH=1`, a missing or broken auth
configuration refuses the workspace instead of opening it. Without Supabase
configured and without that flag — a local run — nothing changes.

Sessions live in `st.session_state`, which Streamlit holds server-side against
the visitor's WebSocket connection, so the access token is never exposed to
the browser and cannot be forged by one.

### Each account has its own workspace

Signing in says who has arrived; the workspace says what they may open. Once
the gate is passed, `app.py` asks `mdcs/workspace.py` which folder this
account works in and builds the store on that folder. Every page, batch,
transcription and e-book a person makes lives there, and nothing in the
application reaches the project folder by any other path.

- **No account service configured** (a local run): the project folder
  `MDCS_PROJECT_DIR` itself, exactly as before.
- **The account named by `MDCS_WORKSPACE_OWNER`** — by Supabase user id or by
  email, any capitalisation: the project folder itself. That is how the pages
  that were on the disk before accounts were separated (`/data/manuscript_project`
  on Render) stay with their owner without a single file being moved; there is
  no migration step.
- **Every other account:** `MDCS_PROJECT_DIR/accounts/<user id>`, created
  empty the first time that account signs in.

Leave `MDCS_WORKSPACE_OWNER` unset and nobody keeps the old folder — the
owner included signs in to a fresh, empty workspace, and the pages are still
on the disk where they were. Set the variable and sign in again to see them.
An account whose id does not look like an id (Supabase ids are UUIDs) is
refused with one plain sentence rather than placed in anyone's folder.

### What this does and does not cover

It separates accounts from one another. There are still no per-manuscript
permissions, no roles and no sharing between accounts: one person cannot hand
a batch to another through the application. The `scripts/*.py` tools take a
project folder on the command line and are for the owner, run on the machine;
pointed at the project folder they see the owner's workspace, pointed at
`accounts/<id>` they see that account's.

## Storing manuscripts in Supabase Storage

Still not done for the `ProjectStore`, and worth understanding before it is
attempted. (The cloud pipeline below does put uploads and page images in a
bucket, but it is a separate path with its own tables — it does not move the
manuscript store.) `mdcs/core.py` is a
2,300-line `ProjectStore` built on `pathlib`, using atomic writes
(`os.fsync` then `os.replace`) and `shutil.move` for crash-safe page commits —
neither has a direct object-storage equivalent. Fourteen modules touch the
filesystem directly. Moving to Supabase Storage lifts the disk ceiling and
frees the service from single-instance pinning, but it is a rewrite of the
storage layer, not a configuration change. The mounted disk is the supported
arrangement until then.

## The cloud pipeline (optional)

Everything above describes one service doing all the work: the browser sends
a book to Render, Render holds it in memory, writes it to the mounted disk,
and reads the pages a few at a time in a detached process. That is why the
blueprint asks for a Standard plan and a 10 GB disk.

Setting a bucket and a database together turns on a second path that removes
both constraints. It is opt-in and reversible: with the variables unset,
nothing in this section exists as far as the app is concerned, and the studio
behaves exactly as the rest of this document describes.

What changes:

| | On this server | In the cloud |
| --- | --- | --- |
| Upload | Through Streamlit's memory to the mounted disk | Browser PUTs straight to the bucket |
| Page count | Every page rendered on import | The document's page tree is read; nothing is rendered |
| Reading | A detached process, ~6 pages at once | One Modal container per page, tens at once |
| Progress | A log file on one machine | A query anyone signed in can watch |
| Result | JSON and images on the disk | Rows in `mdcs_pages`, images in the bucket |

### 1 · A bucket

Any S3-compatible service. Cloudflare R2 has no egress charge, which matters
here because every page preview is a fetch from it.

```
MDCS_OBJECT_STORE_BUCKET=mdcs-pages
MDCS_OBJECT_STORE_ENDPOINT=https://<account id>.r2.cloudflarestorage.com
MDCS_OBJECT_STORE_ACCESS_KEY_ID=...
MDCS_OBJECT_STORE_SECRET_ACCESS_KEY=...
```

Leave `MDCS_OBJECT_STORE_ENDPOINT` unset for Amazon S3 and set
`MDCS_OBJECT_STORE_REGION` to the bucket's region instead.

**The bucket needs a CORS rule, and without it every upload fails.** The
browser is doing the PUT, so the service must be told the app's origin is
allowed to make it. This is the single most common way to get a working
configuration that still cannot upload anything:

```json
[
  {
    "AllowedOrigins": [
      "https://your-app.onrender.com",
      "http://localhost:8501",
      "http://127.0.0.1:8501"
    ],
    "AllowedMethods": ["PUT", "GET"],
    "AllowedHeaders": ["content-type"],
    "ExposeHeaders": ["ETag"],
    "MaxAgeSeconds": 3600
  }
]
```

The two local addresses are for testing the upload from a development run;
drop them once it works if the bucket is shared. When this rule is missing or
wrong, the upload fails **inside the browser** — Python never sees a request,
no log records anything, and the book simply sits at "waiting for the files
to arrive". Check the browser's own console first, not the application.

The token matters as much as the rule, and fails in a way that looks like the
rule. It must be **Object Read & Write** on this bucket. A read-only token
lists objects perfectly and refuses every `PUT` — and because R2 leaves
`Access-Control-Allow-Origin` off its own 403, the browser cannot read that
refusal and reports it as a CORS error against a rule that is entirely
correct. The permission is editable after the fact — R2 > API > Manage API
tokens > the token > Edit — and editing it does not roll the token, so the
existing key and secret keep working and only the running process needs a
restart. `scripts/mdcs_doctor.py --check-upload` tests the write and the CORS
rule as separate lines, which is what tells the two apart. See EL-080.

Keep the bucket private. Nothing here needs public read: every image the app
shows is fetched through a signed URL that expires in fifteen minutes.

### 2 · A database

Any Postgres. In Supabase it is the same project the accounts already live
in — Project Settings > Database > Connection string.

```
MDCS_DATABASE_URL=postgresql://...
```

Run [`mdcs/cloud/schema.sql`](../mdcs/cloud/schema.sql) against it once
(Supabase: SQL Editor > New query > paste > Run). It is idempotent, so
running it again after an upgrade is safe.

A database set up before 2026-09-02 predates the three columns a page's
correction is saved in (`correction`, `corrected_text`, `corrected_at` on
`mdcs_pages`). The application adds them itself the first time the cloud
pipeline page is drawn, with one `alter table ... add column if not exists`
statement; if that is refused, the page says so and names this file, and
re-running it by hand adds the same columns.

**Read what that file's last section does before running it.** Supabase
publishes every table in the `public` schema through PostgREST, so a table
created without further thought is readable by anyone holding the project's
anon key — and that key is publishable by design, not a secret. Left alone,
`GET /rest/v1/mdcs_pages` hands every transcription in the project to whoever
asks. The schema closes that by taking all privileges away from the two roles
PostgREST switches into, and enabling row-level security with no permissive
policy, which denies every role that is not the table owner.

MDCS is unaffected because it connects as the owner, and a table owner
bypasses RLS. Two things follow, and both matter:

- **Do not point MDCS at a "scoped", non-owner database user.** It sounds
  safer and is the opposite: `auth.uid()` is set by PostgREST from a request
  JWT, and a direct psycopg connection carries none, so under RLS every read
  would return nothing and every write would match no row.
- **Do not add `force row level security`.** That polices the owner too, with
  the same result.

Since 2026-08-30 that failure is at least loud rather than silent — every
write that addresses an existing row checks that it changed one, and says so
naming the page if it did not. Before that, a run could read four hundred
pages, pay for them, and store none.

Use the **transaction pooler** — Supabase's port 6543 — for both the web
service and the Modal workers. Each worker holds a connection only across one
statement, which is exactly what a pooler is for, and forty containers
opening direct connections would approach the instance's connection limit
instead.

There is a second, harder reason, and it bites before any of that does. The
direct-connection host, `db.<project ref>.supabase.co`, publishes an `AAAA`
record and no `A` record unless the project pays for the IPv4 add-on. On an
IPv4-only machine — most laptops on a home network, and most container hosts,
Render included — resolution does not fail with "no route to host"; it fails
in `getaddrinfo`, and Python reports it as *failed to resolve host … nodename
nor servname provided*, which reads exactly like a typo in the project ref.
The pooler host resolves to IPv4 and does not have the problem. Copy the
transaction-pooler string from the dashboard verbatim: its user is
`postgres.<project ref>`, not `postgres`, and its host carries a region and a
generation number (`aws-1-eu-west-1.pooler.supabase.com`), neither of which
can be guessed from the project ref. See EL-078.

One consequence of the pooler is already handled in the code and is worth
knowing about: psycopg promotes a repeated query to a server-side prepared
statement, and a transaction-mode pooler hands each transaction whichever
backend is free, so the statement psycopg thinks it prepared belongs to
another session. `mdcs/cloud/db.py` connects with `prepare_threshold=None` to
switch that off. It would otherwise surface a few hundred pages into a run
and read like a scaling problem rather than a setting.

At this point the pipeline works. The E-Book Studio grows a "Where should
this book be read?" choice in its sidebar and opens on the cloud side, which
reads pages in a detached process on the same service — better than before,
because the upload no longer passes through it, but still one machine. Modal,
next, is what makes it many.

### 3 · Modal (what makes it fast)

The Modal client ships in `requirements.txt`, so it is already in the
virtualenv and already in the deployed image. That is deliberate:
`ingest.modal_configured()` imports `modal` before it believes any of the
token variables, so a service that has the tokens but not the library reports
nothing wrong and quietly reads every page in a detached local process
instead of on Modal.

```bash
modal secret create mdcs-secrets \
  OPENAI_API_KEY=... \
  MDCS_DATABASE_URL=... \
  MDCS_OBJECT_STORE_BUCKET=... \
  MDCS_OBJECT_STORE_ENDPOINT=... \
  MDCS_OBJECT_STORE_ACCESS_KEY_ID=... \
  MDCS_OBJECT_STORE_SECRET_ACCESS_KEY=... \
  MDCS_HIGH_ACCURACY_VLM_MODEL=gpt-5.6-terra

MDCS_MODAL_APP=mdcs modal deploy mdcs/cloud/modal_app.py
```

Then set three variables on the web service: `MDCS_MODAL_APP=mdcs`, and the
`MODAL_TOKEN_ID` / `MODAL_TOKEN_SECRET` pair from `modal token new`. The app
name is read from that variable at deploy time as well as at call time, so
the two must match, and without the token pair the web service can look the
functions up but not spawn them.

Copy the secret names exactly. They are the same names the application reads,
and a near miss — `MDCS_OBJECT_STORE_KEY` for
`MDCS_OBJECT_STORE_ACCESS_KEY_ID`, say — fails silently at configuration and
then loudly once per page, because the bucket settings build without
credentials and boto3 only objects when it is asked to transfer something.

`max_containers=40` in `mdcs/cloud/modal_app.py` caps the fan-out. The
bottleneck is the vision provider's rate limit, not Modal: raising it past
what the provider will answer only pays for containers waiting to be
refused.

### What it costs

Reading is charged by the AI provider per page and is **unchanged** — about
3.7 cents a page either way. What moves is the hosting.

- **Bucket**: a 400-page book is roughly 1–2 GB of source and page images, so
  a few cents a month on R2, plus nothing for egress.
- **Database**: the tables are small. A 731-page book is 731 rows.
- **Modal**: charged for container time. A page is about six seconds of it,
  so a 400-page book is on the order of forty container-minutes — cents, and
  it finishes in the time forty pages used to take.
- **Render**: the reason to adopt this. Neither the upload nor the page
  images touch the service any more, so `plan: starter` and a much smaller
  disk become viable. Verify that on a real book before shrinking either.

### What it does not do

The Manuscript Workspace is unaffected. Its `ProjectStore` is still the
mounted disk, and the cloud pipeline neither reads nor writes it.

A cloud-read book *can* be taken away as a Word file: `ProjectStore.from_cloud_db(book_id)`
reads the finished rows back as a store, and the existing e-book exports run
against it unchanged, so the "Build the Word e-book" button on the cloud page
produces the same document the studio would. What that path does not yet
have is the studio's editing chrome — reordering pages, excluding a cover,
typing a page number, correcting a reading. A cloud book is read and
exported; it is not yet revised.

## Other options

| Host | Fits MDCS | Notes |
| --- | --- | --- |
| Render | Yes | Persistent process, disks, custom domain. The configured path. |
| Railway | Yes | Same model, usage-based billing from ~$5/month. Uses the same Dockerfile. |
| Fly.io / a VPS | Yes | Full control, and you own SSL, backups, and restarts. |
| Streamlit Community Cloud | Partly | Free and one click, but ~1 GB RAM, an ephemeral disk, sleeps when idle, no custom domain, and no real authentication. Fine for a demo, not for a manuscript archive. |
| Vercel / AWS Lambda | No | Serverless: see above. |
| Supabase | Not a host | Postgres, Auth, and Storage for the app running elsewhere. Edge Functions are TypeScript on Deno. |

## Before going public

Set `MDCS_REQUIRE_AUTH=1` alongside the Supabase settings **before** the URL
reaches anyone. Without it, a deployment whose auth configuration is missing
opens the workspace to whoever finds the address.

Sign-in gates the app; it does not encrypt the manuscript store. Anyone with
access to the Render dashboard or the mounted disk can read the pages
directly.

## Release routine, verification and rollback

Added 2026-10-01 from observed practice (see `docs/SESSION_LOG.md`). Deploys
are external actions: perform them only when the owner asks.

**How a release happens today**

1. The owner merges to `main`. Since 2026-12-12 that deploys nothing: run the
   web deploy above. (Render deployed every push; it is suspended.)
2. Modal is separate: `MDCS_MODAL_APP=mdcs modal deploy mdcs/cloud/modal_app.py`,
   run from an export of the *committed* tree, not the working tree. Deploy
   Modal first, or together with Render, whenever a function signature or
   worker behaviour changes.
3. The static site `mdcs-site` publishes `site/` with no build step. It is
   defined in `render.yaml` but not deployed as of 2026-10-01.

**Post-deployment verification**

- `curl -s -o /dev/null -w '%{http_code}' https://rose-scottman--mdcs.eu-west.modal.run/_stcore/health` → 200
- `https://rose-scottman--mdcs.eu-west.modal.run/?app=ebook` → 200, and draws the sign-in page in a browser
- Render dashboard/CLI shows the expected commit. The Render CLI token
  expired on 2026-09-18 and needs `render login`.
- After a Modal deploy: the app `mdcs` lists `inspect_book`, `read_book`,
  `process_page` and `sweep`.
- `scripts/mdcs_doctor.py --check-connections` from a machine holding the
  production values.

**Rollback**

- TODO — NEEDS VERIFICATION, never exercised. Render: redeploy the previous
  successful deploy from the dashboard ("Rollback"), or revert the commit on
  `main` and push. Modal: `modal deploy` again from the previous commit's
  exported tree.
- Schema changes are additive only (`ensure_*` on first use), so an older
  app version still runs against a newer schema.
- The cloud pipeline can be switched off by unsetting its variables. The
  app then hides it ("opt-in and reversible").
