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

## Render (the supported path)

Render runs a persistent process, supports WebSockets in full, allows a
100-minute request timeout, and can mount a disk that survives deploys.

1. Push this repository to GitHub.
2. In Render, choose **New > Blueprint** and select the repo. Render reads
   [`render.yaml`](../render.yaml) and configures the service, the health
   check, and a 10 GB disk mounted at `/data`.
3. When prompted, paste `OPENAI_API_KEY`, and optionally `ANTHROPIC_API_KEY`
   and `GEMINI_API_KEY` for failover. These are marked `sync: false`, so they
   are entered in the dashboard and never stored in the repository. At least
   one is required: without a key, pages can be imported but not read.
4. Deploy. The first build installs the Python dependencies from the
   [`Dockerfile`](../Dockerfile); later deploys reuse the cached layers.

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

The `starter` plan is about $7/month plus roughly $0.25/GB/month for the disk.
Scaling up is a `plan:` change in `render.yaml`.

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
4. Invite people under **Authentication > Users**. Account creation inside the
   app stays closed unless you set `MDCS_ALLOW_SIGN_UP=1`.

Tick **Auto Confirm User** when creating the account. Without it Supabase
withholds sign-in until a confirmation email is clicked, and the default
sender only delivers to project team members at two messages an hour — so the
email may never arrive. An account in that state is told so at sign-in rather
than being blamed for a wrong password.

The gate fails shut: with `MDCS_REQUIRE_AUTH=1`, a missing or broken auth
configuration refuses the workspace instead of opening it. Without Supabase
configured and without that flag — a local run — nothing changes.

Sessions live in `st.session_state`, which Streamlit holds server-side against
the visitor's WebSocket connection, so the access token is never exposed to
the browser and cannot be forged by one.

### What this does and does not cover

It gates the workspace as a whole. There are no per-manuscript permissions and
no roles: everyone who signs in sees every batch in the project store. If you
need separate archives per person, run separate services.

## Storing manuscripts in Supabase Storage

Not done, and worth understanding before it is attempted. `mdcs/core.py` is a
2,300-line `ProjectStore` built on `pathlib`, using atomic writes
(`os.fsync` then `os.replace`) and `shutil.move` for crash-safe page commits —
neither has a direct object-storage equivalent. Fourteen modules touch the
filesystem directly. Moving to Supabase Storage lifts the disk ceiling and
frees the service from single-instance pinning, but it is a rewrite of the
storage layer, not a configuration change. The mounted disk is the supported
arrangement until then.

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
