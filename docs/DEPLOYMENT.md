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
3. When prompted, paste `OPENAI_API_KEY` and/or `ANTHROPIC_API_KEY`. These are
   marked `sync: false`, so they are entered in the dashboard and never stored
   in the repository.
4. Deploy. The first build installs Tesseract and the Python dependencies from
   the [`Dockerfile`](../Dockerfile); later deploys reuse the cached layers.

### What changes on Linux

- **Apple Vision OCR is macOS-only.** `mdcs/book_reading.py` checks the
  platform and falls back to Tesseract on Linux. Local book reading still
  works; the accuracy is lower than on a Mac.
- **The disk is 10 GB by default.** A local store of tens of gigabytes needs
  `sizeGB` raised in `render.yaml` before it fills.
- **A mounted disk pins the service to one instance.** That is correct for
  Streamlit session state, but it means no zero-downtime deploys: a redeploy
  briefly drops connected sessions.

### Cost

The `starter` plan is about $7/month plus roughly $0.25/GB/month for the disk.
Scaling up is a `plan:` change in `render.yaml`.

## Other options

| Host | Fits MDCS | Notes |
| --- | --- | --- |
| Render | Yes | Persistent process, disks, custom domain. The configured path. |
| Railway | Yes | Same model, usage-based billing from ~$5/month. Uses the same Dockerfile. |
| Fly.io / a VPS | Yes | Full control, and you own SSL, backups, and restarts. |
| Streamlit Community Cloud | Partly | Free and one click, but ~1 GB RAM, an ephemeral disk, sleeps when idle, no custom domain, and no real authentication. Fine for a demo, not for a manuscript archive. |
| Vercel / AWS Lambda | No | See above. |

## Before going public

MDCS has **no authentication of its own**. Anything deployed to a public URL
is readable by anyone who finds it. Put an access layer in front of it first —
Cloudflare Access is the least work, and OAuth2 Proxy is the portable option —
or keep the deployment private.
