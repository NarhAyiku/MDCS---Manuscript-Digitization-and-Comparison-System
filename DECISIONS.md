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

## ADR-011 — The public site ships its own serif, chosen for the Akan letters (2026-10-08)
- **Decision:** the site is set in Charis SIL (SIL Open Font License),
  self-hosted as three subsetted woff2 files (regular, italic, bold; about
  85 KB each) made by `scripts/make_site_fonts.py`, which refuses any face
  that cannot set Ɛ, Ɔ, ŋ and the tone marks. Body text moves from the
  system sans to the serif; the sans is kept for chrome only.
- **Reason:** the site's hero promises that source characters survive, and
  its own headings were left to the operating system — Iowan Old Style on
  a Mac, Georgia or Times elsewhere. Of twenty open fonts tested, every
  fashionable editorial serif (Source Serif 4, Literata, Fraunces,
  Newsreader, Crimson Pro, Spectral, Lora, Vollkorn, Alegreya, PT Serif)
  lacks Ɛ/Ɔ; Charis SIL, Gentium Plus, EB Garamond and Noto Serif carry
  them. Charis is the sturdiest of those on screen (Charter-derived) and
  was made by SIL for exactly these orthographies.
- **Alternatives considered:** EB Garamond (prettier, smaller x-height,
  twice the bytes); keeping the system stack (invisible off macOS);
  Google Fonts hosting (a third-party request from a site that fronts
  unpublished manuscripts — rejected for the same reason analytics is
  off by default).
- **Consequence:** every visitor sees the same letters. First visit costs
  about 250 KB of fonts, cached afterwards. The Streamlit app's
  `BRAND_SERIF` is unchanged and can follow in a small later change.

## ADR-012 — The public site and the application share one address, served by one container (owner, 2026-10-08)
- **Decision:** `mdcs.onrender.com/` is the public site and `/app/` is the
  application. One container runs Caddy on the platform port, serving the
  committed static pages and proxying `/app/` to Streamlit on loopback
  under `--server.baseUrlPath=app`. The separate `mdcs-site` service is
  retired.
- **Reason:** the owner's direction — one product, one address; the hero
  buttons must lead straight to sign-in with the product chosen. Render
  cannot route one hostname to two services.
- **Alternatives considered:** renaming the services so the site takes the
  bare hostname (still two hostnames; breaks the session cookie, the R2
  CORS origin and Supabase's redirect settings); dropping the static site
  for Streamlit's own landing (loses crawlable pages and puts 2 MB of
  JavaScript before the first word); enumerating Streamlit's routes in the
  proxy instead of a base path (fragile across Streamlit upgrades).
- **Consequence:** the application moves from `/` to `/app/`. Old links to
  `/?app=…` and sign-in returns to the root are redirected into `/app/`.
  `MDCS_PUBLIC_URL` and Supabase's Site URL should name `/app/`. Local
  development is unchanged (`streamlit run app.py` at `/`). The image
  carries a second process; `deploy/start.sh` ends the container when
  either exits so the platform restarts the pair.
- **Amended the same day (owner: "I need /app/ and / in one place"):** no
  prefix. Streamlit runs at its own root; the proxy forwards Streamlit's
  reserved prefixes (`/_stcore/`, `/media/`, `/component/`, `/static/`,
  read from the installed Streamlit by a test) and the root when the query
  names a product or carries a sign-in code; everything else is a public
  page. `MDCS_PUBLIC_URL` and the Supabase Site URL are the bare address
  again. The alternative rejected earlier — enumerating Streamlit's routes
  — is what this is, made safe by the test that reads them from the
  package rather than from memory. `/app/` bookmarks are redirected.

## ADR-013 — One landing, on the public page; the application keeps none (owner, 2026-10-08)
- **Decision:** the public home page carries everything the application's
  built-in landing had (its words, its trials, its shortcuts), and the
  application no longer shows a chooser: an address naming no product opens
  the first product behind sign-in, and every "home" control in the
  application is a plain link to `/`. The site gains a light/dark switch
  driven by two short inline scripts; the site's rule is now "no JavaScript
  downloaded" rather than "no JavaScript".
- **Reason:** the owner saw the old chooser after "Open MDCS" and asked for
  one place; and asked for the switch.
- **Alternatives considered:** keeping the in-app landing for `/?app=choose`
  (a second landing by another door); a script to send the browser home
  (impossible: Streamlit's component frames lack allow-top-navigation);
  `st.markdown` links (open a new tab); CSS-only theme switching (cannot be
  remembered across pages without a script).
- **Consequence:** `mdcs/landing.py` and `MDCS_SKIP_LANDING` are gone; the
  trials on the home page are HTML and CSS; a shortcut carries the stage in
  the address (`go=`), read once by the application.
## ADR-014 — Motion on the public site, and versioned asset addresses (owner, 2026-10-08)
- **Decision:** the site gains motion, limited to `transform` and `opacity`,
  with its easings and durations as tokens on `:root`. One load moment on
  the hero; scroll reveals added by the end-of-body script; a masthead
  shadow once scrolled; hover and press states; a sun/moon rotation and a
  colour fade on the theme switch; `prefers-reduced-motion: reduce` removes
  all movement and keeps the colour fades. Alongside it, the builder
  appends `?v=<10-hex sha1 of the file>` to the stylesheet and font-preload
  addresses, and Caddy sends `Cache-Control: no-cache` for HTML pages;
  `/assets/*` stays `immutable`. The home page is also cut to about half
  its words, without the comparison table and the "clear boundary"
  section.
- **Reason:** the owner asked for a site that feels designed and that says
  less ("too much talking"). The cache change is a defect fix: the
  stylesheet was served `immutable` for a year under an unchanging name, so
  a browser kept the old one across deploys, which is why the owner's theme
  switch "did not work" (the stylesheet it had predated the switch).
- **Alternatives considered:** an animation library (rejected: the site
  downloads no JavaScript, and this is a few lines of script); animating
  with classes written in the HTML instead of from the script (rejected:
  content would be invisible without JavaScript); fingerprinted file names
  instead of a version query (viable; the query keeps paths stable for
  tests and links); a short `max-age` instead of `no-cache` for HTML
  (rejected: a deploy should show at once).
- **Consequence:** the site still downloads no JavaScript; its two inline
  scripts are the head script (stored appearance before first paint) and
  the end-of-body script (theme switch, `is-ready`, scroll reveal, masthead
  shadow). With JavaScript off every page is fully visible. Every deploy
  shows at once, at the cost of revalidating each HTML page on each visit.
  A changed asset must change its address, which the version query does
  for the stylesheet and fonts.

## ADR-015 — One appearance for site and application: System, Light or Dark, in a cookie (owner, 2026-10-08)
- **Decision:** the appearance is a three-way choice — System (follow the
  machine), Light, Dark — offered in the masthead of the public pages and
  in the application's sidebar, and kept in one cookie (`mdcs-theme`,
  path `/`, a year) that both read. The application derives its darkness
  from the mode on every run; the pages apply it before first paint.
- **Reason:** the owner chose Dark on the site and the workspace opened
  light: the application seeded its own two-way switch from the browser's
  current preference and knew nothing of the site's choice. The owner also
  asked to be able to hold one appearance regardless of what the machine's
  setting does through the day.
- **Alternatives considered:** `localStorage` alone (the server cannot
  read it; the application would need a component round trip on every
  load); a URL parameter (lost on the next link); keeping two switches in
  sync by hand (what failed).
- **Consequence:** `mdcs/appearance.py` owns the cookie, the modes and the
  sidebar control; the application writes the cookie through a zero-height
  component frame, as the sign-in cookie is written. Under System the
  pages follow the machine live through CSS; the application follows it on
  its next run.

## ADR-016 — The finished page is proved against its photograph, in numbers a person can read (owner, 2026-10-08)
- **Decision:** before a book is downloaded, every finished page can be
  measured against the photograph it came from and shown beside it. The
  measure is the same on both sides — lines of type, where the text
  block starts and ends, its margins, ink density, line pitch — plus what
  the stored reading knew (footnotes, emphasis, running head, folio). The
  result is a score out of 100 and notes in plain English; below 70 the
  page is flagged. The result lives on the page row (`fidelity`).
- **Reason:** the owner asked why anyone would pay for an AI whose book
  does not look like the picture they uploaded. Nothing in MDCS could
  say whether it did: the proof was left to whoever opened the PDF.
  A number beside each page turns 'does it look right?' into a list of
  pages to fix, and the same number says whether a fix helped.
- **Alternatives considered:** a model judging the two images (costly per
  page, not repeatable, no number to compare across releases); text
  diffing only (says nothing about the page's shape, which is what the
  owner saw); trusting the reading's own confidence (it has no view of
  the finished page at all).
- **Consequence:** `mdcs/fidelity.py` is the one measure; it is run from
  the cloud page after the files are prepared, and the PDF builder now
  reports which PDF page holds each source page. Photographs are read
  from R2 at check time; measuring them at read time on Modal is the
  next saving. The score is a witness, not a judge: a page can score
  100 with a wrong word, and the reading's unclear marks still matter.

---

## Open — need owner decision

- **D-OPEN-2 Uncommitted backlog.** About 50 paths of completed but
  uncommitted work (facsimile export, natural order, upload checks, static
  site). Decide whether to commit it as separate commits, and when to deploy.
- ~~D-OPEN-3 Per-account isolation~~ for the Manuscript Workspace (EL-066) —
  **decided 2026-10-09:** fix it. One directory per account; the owner
  keeps the existing one by setting (ADR-021).
- ~~D-OPEN-4 CI~~ — **decided 2026-10-01:** yes. A GitHub Actions workflow
  running pytest and pyflakes on pull requests. Proposal pending (TASKS T-015).

## ADR-017 — A notice carries its own weight; the page only arranges (owner, 2026-10-08)
- **Decision:** every sentence the assembler writes into `draft.notices`
  is a `complete_book.Notice` — a `str` that also carries `tier` (`check`,
  `handled`, `record`) and `details` (the full list of named things when
  the sentence names only the first three). The pages that show the list
  group by tier and never add counts of their own: the cloud page draws
  one line of counts, the `check` tier open under "Needs your eyes", the
  `handled` tier inside one expander with its details, and the `record`
  tier as a caption; the studio page draws warning / info / caption. A
  plain string is a `check`.
- **Reason:** the owner found the section long and boring, and it was
  worse than that: two facts shown twice, and no difference in weight
  between "nothing is missing" and "a photograph may be missing". The
  weight cannot be decided by the renderer from the wording, so it travels
  with the sentence. A `str` subclass was chosen over a new dataclass so
  that nothing which prints, joins or matches the sentences had to change
  (EL-153).
- **Consequences:** a new notice site should name its tier; one that does
  not lands on the "look" side, which is safe. `review_of` must keep the
  objects (`str()` would erase the tier — EL-153). The sentence inline cap
  is `complete_book.INLINE_NAMED` (3); longer lists are shown by the page
  from `details`.

## ADR-018 — What a person sees when MDCS breaks: one calm message and a reference; the detail lives in the log (owner, 2026-10-09)
- **Decision:** a person using MDCS never sees a traceback, an exception
  type, an HTTP status code or the name of a framework. Every uncaught
  error is written to the log with its full traceback under a short
  reference (`mdcs/trouble.py`), and the person sees one message in MDCS's
  voice — sorry; your work is safe; try again; quote the reference. A
  passing problem (the websocket dropping across a deploy) is a quiet
  "Reconnecting…" notice that clears itself; only a real outage gets a
  dialog with a reload. Production runs `client.showErrorDetails=none`;
  local runs keep tracebacks.
- **Reason:** the owner asked how professionals do it. The GOV.UK Design
  System's user-tested pattern, Nielsen Norman's guidelines and Octopus's
  content guide all say the same thing, and every well-run product does
  it: plain words, no codes unless the person can use one, severity
  matched to display, detail for engineers kept where engineers look. MDCS
  was showing `psycopg.errors.UndefinedColumn` and "status 502" to the
  owner of a book (EL-154, EL-155).
- **Consequences:** the log is now the only place an error's detail
  lives, so the reference is load-bearing — `record` must always log
  before `render` shows. New page-level code goes under
  `trouble.draw_or_report`; a section that reads the database fails as a
  section with a caption (EL-154). `st.App(on_script_error=…)` is the
  framework's own route to the same end and remains an option if the
  launch is ever moved off `streamlit run`.
## ADR-019 — The load wears MDCS's face: a splash painted from the HTML, and the bundle fetched before the click (owner, 2026-10-09)
- **Decision:** the application's shell carries an MDCS splash — seal,
  name, product wording, in the appearance the visitor chose — written into
  Streamlit's `index.html` at image build (`scripts/brand_app_shell.py`,
  from `mdcs/splash.py`), painted before any JavaScript arrives and removed
  by a few inline lines once the workspace has drawn an element with height
  or a dialog has opened. The public pages carry the same splash hidden and
  show it on a plain click on a door. The home page prefetches every file
  the installed shell will load, the links written at image build into a
  slot the site build leaves. The framework's placeholder is hidden by CSS.
  Speculation-Rules prerender is not used.
- **Reason:** the owner saw a blank dark page after every door. The wait
  is almost entirely the browser's (bundle, socket, the framework's own
  500 ms delay before its bars), not the script's (10 ms), so nothing the
  script does could fix it; the fix had to be in the document the browser
  receives first, and the only document MDCS controls there is the shell
  it already rewrites. Prerender would open a WebSocket session for every
  hover; prefetch warms the cache and runs nothing.
- **Consequences:** the shell grows from 7 KB to 15 KB (4.7 KB compressed);
  the home page grows by 70 links at image build (31 KB served, 25 KB
  committed). A Streamlit release that renames `stMain`, `stSidebar`,
  `stElementContainer` or `stDialog` leaves the splash up until the 15 s
  floor; the test against the installed shell catches a moved anchor, and
  the dismissal selectors are in one place. The inline script count on the
  pages stays two: the door click lives inside the existing end-of-body
  script. Running the brand script locally versions the favicon's address;
  the proxy test now reads the path alone.

## ADR-020 — Sign-ins end on their own: 30 minutes unused, 24 hours at most (owner, 2026-10-09)
- **Decision:** every sign-in has an idle timeout (`MDCS_IDLE_MINUTES`,
  default 30) and an absolute timeout (`MDCS_SESSION_HOURS`, default 24),
  enforced on the server at the gate on every draw and in the session
  query on every cookie restore. The cookie's own life is the absolute
  limit. A timeout ends the session the way Sign out does and the form
  says why, once, in plain words. A browser timer reloads an idle tab
  just after the idle period so the form appears without a click.
- **Reason:** the owner signed in one day and was still signed in the
  next; the month-long sliding life (ADR for the sign-in memory) was
  built for surviving reloads and never had an idle limit. OWASP's
  Session Management guidance asks for both limits, server-side, and
  gives 15-30 minutes idle for low-risk applications; books are not
  money, so the top of that range and a day at most.
- **Consequences:** text typed into a correction box and left unsaved
  past the idle limit is lost at sign-out — the "you're about to be
  signed out, stay signed in?" warning (GOV.UK's pattern) is the
  refinement if that bites. The hourly token refresh does not move the
  absolute clock. `created_at` is the absolute clock and is never
  updated. Other open tabs end with the session, as they should.

## ADR-021 — Each account works in its own directory; the owner keeps the existing one by a setting (owner, 2026-10-09)
- **Decision:** once the sign-in gate is passed, the `ProjectStore` is
  built on `workspace_root(MDCS_PROJECT_DIR, current_user())`
  (`mdcs/workspace.py`). No signed-in user (no account service, a local
  run): the project directory, unchanged. The account named by
  `MDCS_WORKSPACE_OWNER` — Supabase id or email, case ignored: the project
  directory. Anyone else: `MDCS_PROJECT_DIR/accounts/<id>`, created on
  first use. The id must match `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$` or the
  account is refused with one calm sentence; a missing id, a malformed id
  and an unset owner setting all grant nothing. No files are moved.
- **Reason:** the sign-in page promised privacy the code did not give
  (EL-066, SECURITY Known Risk 1, the first item on the fix-before-sale
  list). Every module already took its paths from the store, so the
  boundary belongs where the store is built — one seam, testable in
  isolation — rather than as an owner column on every batch and a filter
  in every query. The owner's 1,820 pages are on a mounted disk at
  `/data/manuscript_project`; naming the owner keeps them in place, and
  undoing it is unsetting a variable, where a migration could be left half
  done.
- **Consequences:** `MDCS_WORKSPACE_OWNER` must be set on Render before a
  second account is invited; without it the owner too lands in an empty
  `accounts/<id>`. There is no sharing between accounts, no roles, no
  per-batch permission — a batch belongs to the account whose directory it
  is in, full stop. Disk use grows per account on one 10 GB disk.
  `scripts/*.py` keep taking a directory on the command line: pointed at
  the project directory they see the owner's workspace. Rejected: owner ids
  on batches with filtered queries (every list and every path would need
  the filter, and one forgotten place is the leak); moving the owner's
  files into `accounts/<owner id>` (a migration on a live disk for no gain).

## ADR-022 — The site and the application run on Modal, and stop when nobody is looking (owner, 2026-12-12)
- **Decision:** the same container that ran on Render runs as the Modal app
  `mdcs-web` (`mdcs/cloud/web_app.py`): at most one container, none when idle,
  in Europe beside the database, with a Modal Volume in place of the disk.
  Only the accounts named in `MDCS_ALLOWED_ACCOUNTS` are admitted.
- **Reason:** Render suspended the service over its bill, about $27 a month
  whether or not anybody visited. The account at Modal already existed, its
  Starter plan carries $30 of credit a month, and the workers were there.
- **Rejected:** Hugging Face Spaces (a Docker Space now needs a $9 plan, and
  the database port is blocked); Render's free plan (512 MB, which an upload
  overruns); Google Cloud Run and Oracle (a new account and an accepted card).
- **Consequences:** a visit after a quiet spell waits about ten seconds. The
  address changed and carries the host's name; a domain of MDCS's own would
  make the next move invisible. Merging no longer deploys. If the month's
  credit is spent and the budget is at the credit, the site stops until the
  next month.
