# ARCHITECTURAL DECISIONS

Decisions already taken in this project, reconstructed on 2026-10-01 from
the code and the records (sources cited). Don't reopen these without owner
approval. Open questions are at the end.

## ADR-001 — Host on Render, not Vercel/serverless
- **Decision:** a persistent Docker container on Render (`render.yaml`,
  `Dockerfile`) with a 10 GB disk at `/data`.
- **Reason:** Streamlit holds a WebSocket for the whole session, the on-disk
  `ProjectStore` must persist, and detached reader processes must outlive
  reruns.
- **Consequence:** a single instance with no zero-downtime deploys, so a
  redeploy drops connected sessions. Source: `docs/DEPLOYMENT.md`
  "Why not Vercel".

## ADR-002 — AI vision is the only reader
- **Decision:** pages are read by vision LLMs (OpenAI primary, Gemini
  fallback). Tesseract/OCR was removed in 2026-08.
- **Consequence:** identical behaviour on laptop and server, and a cost per
  page. Accuracy has to be measured against human ground truth, which does
  not exist yet. Source: BUILD_STATUS "Where the build is now".

## ADR-003 — Book-scale reading runs on Modal; storage on R2; state in Postgres
- **Decision:** the browser PUTs directly to Cloudflare R2 via presigned URLs.
  Modal (`max_containers=40`) reads pages. Supabase Postgres rows (with
  conditional claims) are the queue and the record. A 2-minute Modal `sweep`
  is the pipeline's clock.
- **Reason:** several-hundred-page uploads exceeded what Streamlit memory and
  a browser tab could carry (EL-097, EL-100).
- **Consequence:** two deploys (Render push and `modal deploy`), and no message
  broker. Source: `mdcs/cloud/`, BUILD_STATUS steps 4–10.

## ADR-004 — Tables are closed to the Supabase REST surface
- **Decision:** revoke `anon`/`authenticated`, enable RLS with no policies,
  and have the app connect as table owner. Ownership is enforced in Python.
- **Reason:** `auth.uid()` policies are inert on a direct psycopg connection
  (EL-075).
- **Consequence:** every owner check must be written in application code.

## ADR-005 — Supabase tokens stay server-side
- **Decision:** the browser holds only a random session id in a cookie. Its
  SHA-256 keys `mdcs_sessions`. The PKCE verifier is kept server-side under
  `mdcs_flow`.
- Source: EL-121, EL-122, `mdcs/auth_sessions.py`, `mdcs/auth.py`.

## ADR-006 — Output pages imitate the photographed page
- **Decision (owner, 2026-09-03):** the same space, type size and emphasis, one
  page per page, and nothing the photograph does not show. Liberation Serif is
  vendored for Times metrics.
- Source: BUILD_STATUS 2026-09-03, `docs/FACSIMILE_RESEARCH.md`.

## ADR-007 — Never invent text
- **Decision:** unclear text is shown as `[...]`. Suggested reconstructions stay
  separate until a reviewer accepts them.
- Source: AGENTS.md, EL-018/EL-024.

## ADR-008 — Continuity through three records
- **Decision:** `docs/BUILD_STATUS.md` (state), `docs/ERROR_LEARNING.md`
  (lessons, append-only) and `docs/SESSION_LOG.md` (timeline, written by
  script) are the handoff between Claude, Codex and future sessions.
- **Consequence:** the 2026-10-01 files (`PROJECT_STATE.md`, `FEATURE_MAP.md`
  etc.) are summaries and indexes over those records, not replacements.

## ADR-009 — Static, JS-free public site separate from the app
- Source: BUILD_STATUS step 8, `docs/WEBSITE.md`. Not yet deployed.

## ADR-010 — Feature branches; `main` is production (owner, 2026-10-01)
- **Decision:** all work happens on `feature/<short-description>` or
  `fix/<short-description>` branches. `main` is production: merging to
  `main` **is** the deploy, because Render auto-deploys it. Agents never
  push to `main`; the owner merges.
- **Reason:** gives a review point before every deploy, and stops a
  half-finished change reaching the live service.
- **Alternatives considered:** committing on `main` (the practice until
  2026-09-30). Rejected by the owner.
- **Consequence:** an agent's work ends at a pushed branch (when asked to
  push) and a described PR, never at a merge. Records-only changes follow
  the same path. Supersedes D-OPEN-1.

---

## Open — need owner decision

- **D-OPEN-2 Uncommitted backlog.** About 50 paths of completed but
  uncommitted work (facsimile export, natural order, upload checks, static
  site). Decide whether to commit it as separate commits, and when to deploy.
- **D-OPEN-3 Per-account isolation** for the Manuscript Workspace (EL-066).
  Fix it, or change the sign-in copy and keep sign-up off.
- ~~D-OPEN-4 CI~~ — **decided 2026-10-01:** yes. A GitHub Actions workflow
  running pytest and pyflakes on pull requests. Proposal pending (TASKS T-015).
