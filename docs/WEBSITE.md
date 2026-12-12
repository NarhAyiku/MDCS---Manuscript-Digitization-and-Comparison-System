# The public MDCS site

MDCS has two web surfaces at one address, and keeping them apart is the
point.

| | The site | The application |
|---|---|---|
| What it is | Six static pages | The Streamlit workspace |
| Where | `https://rose-scottman--mdcs.eu-west.modal.run/` and the five other pages | `https://rose-scottman--mdcs.eu-west.modal.run/?app=…`, the same address |
| Served by | Caddy, from `site/`, inside the `mdcs` container | Streamlit, beside it, proxied by Caddy |
| JavaScript a visitor downloads | none (two short inline scripts: the appearance switch with the scroll reveal and the splash) | roughly 2.2 MB before anything is drawn — prefetched by the home page, and the MDCS splash stands in front of the wait |
| Who may read it | anyone, including crawlers | account holders only (`noindex`, `robots.txt`) |
| Built from | `site_src/`, by `scripts/build_site.py` | the repository, by the Dockerfile |

Since 2026-10-18 the home page is one hero — a headline, a one-sentence
lede, the two doors each with a "You get back…" line, the photograph — then
a three-step "How it works" and one privacy line; the path chooser, process
grid, trials and shortcut rows it once carried are gone (owner's review:
"too robust"). Navigation is Home plus four pages; Privacy lives in the
footer and the sitemap.

The two hero buttons on the home page lead straight into the application
with the product chosen (`/?app=manuscript`, `/?app=ebook`), which is the
sign-in page for a visitor without a session and the workspace for one with
it. "Open MDCS" is `/?app=manuscript`. The application has no chooser of
its own any more: this page is the one landing, and the application's
"home" links come back here.

## Why they are separate processes

Streamlit serves one static HTML shell and fills it in from JavaScript after
the page loads. `st.set_page_config` therefore cannot reach the served
document. Until 2026-09-02 the deployed application answered every request —
`/`, `/robots.txt`, `/sitemap.xml`, a mistyped URL — with the same 7 KB shell
whose source read `<title>Streamlit</title>`. That is what a search engine
indexed and what a chat window showed when the link was pasted.

That cannot be fixed from inside the application, only in front of it. A
static site is the front.

Until 2026-10-08 the front was a second Render service at its own hostname,
which made one product look like two; for ten hours that day the
application then lived under `/app/`, which the owner did not want either.
Now one container holds both at one address: `deploy/start.sh` starts
Streamlit on loopback at its own root and Caddy on the platform's port, and
`deploy/Caddyfile` decides request by request. Streamlit's four reserved
prefixes (`/_stcore/`, `/media/`, `/component/`, `/static/`) and the two
files its page loads from the root go to Streamlit; `/` goes to Streamlit
when the query names a product (`?app=…`) or carries a sign-in code
(`code`, `mdcs_auth`, `token_hash`) and to the home page otherwise;
everything else is a public page or a 404. The forwarded list is explicit,
so `tests/test_site.py` reads the prefixes from the installed Streamlit and
fails if an upgrade adds one. `/app/` bookmarks from that day are
redirected. Render's health check is `/_stcore/health`.

## The appearance: System, Light or Dark

The masthead control offers three settings, and so does the sidebar inside
the application. *System* follows the machine's own setting as it changes
through the day; *Light* and *Dark* hold one appearance whatever the machine
does. The choice is a cookie, `mdcs-theme`, that the pages read in their
head script and the application reads through `st.context.cookies`
(`mdcs/appearance.py`), so a choice made on either side holds on the other.
It replaced a two-way switch that the application did not share: a dark
choice on the home page was lost the moment the workspace opened, because
the application seeded its own switch from the browser's current
preference.

## The light/dark switch (history)

The masthead carries a switch between the light and dark appearance. Until
it is used the stylesheet follows the system setting; a choice is kept in
`localStorage` under `mdcs-theme`, in that browser only, and applied by a
script in the head before the first paint so a page never flashes the
other appearance. These are the site's only scripts (the head script, and
one at the end of the body that runs the switch, the scroll reveal and the
masthead shadow); nothing is downloaded, and `tests/test_site.py` refuses a
`<script src=…>`.

The owner's first report was that the switch "did not work". The switch was
fine; the browser still held the stylesheet from before it existed.
`/assets/site.css` had been served `immutable` for a year under a name that
never changed, so no deploy could replace it in a browser that had it. Two
rules now prevent that. The builder appends `?v=<10 hex characters of the
file's sha1>` to the stylesheet and font-preload addresses, so a changed
file is a new address. And Caddy sends `Cache-Control: no-cache` for HTML
pages, so the page that names that address is always revalidated and a
deploy shows at once. `/assets/*` stays `immutable`, which is safe only
because of the version query: change an asset's contents and its address
must change with it.

## Motion

The site moves a little, to show where to look, and never in a way that
hides content. Everything animates `transform` and `opacity` only, so
nothing causes layout. The timings live as tokens on `:root` in
`site_src/static/assets/site.css`: `--ease-out` and `--ease-standard` for
curves, `--dur-fast`, `--dur` and `--dur-slow` for lengths. Use them; a
literal duration elsewhere is a defect.

What moves, and when:

* **On load, the hero only.** One orchestrated moment: the heading, text
  and buttons rise in a stagger, and the photograph settles into place.
* **On scroll, a reveal.** Elements rise and fade in as they enter the
  viewport. The end-of-body script adds the class `reveal` to them, then
  `is-visible` when an `IntersectionObserver` sees them; `--i` sets the
  stagger among siblings. Nothing inside the first screen waits for a
  scroll.
* **The masthead** gains a shadow once the page has scrolled
  (`is-scrolled` on it).
* **Hover and press** on buttons, doors, links and the hero photograph.
* **The theme switch** rotates between a sun and a moon, and the colours
  fade when the appearance changes. That fade is guarded by `html.is-ready`,
  which the script sets after first paint, so it never runs while the page
  first draws in its stored appearance.
* **The trials' answers** fade in when opened.

Content is visible at rest. The `reveal` class is added by the script, not
written in the HTML, so with JavaScript off or failing every page is fully
visible. This is why the motion is progressive enhancement and not markup.

`prefers-reduced-motion: reduce` turns off every movement (rises, settles,
rotations, hover lifts) and keeps the colour fades, which carry no motion.

To give a new element a reveal, do nothing if it is a `main > section`,
`.door`, `.card`, `.steps li`, `.faq-item` or `.index`: the script selects
those. For anything else, add its selector to the list in the end-of-body
script (in `site_src/`, not `site/`), and set `--i` on siblings that should
stagger. Do not add `reveal` in the page HTML.

Two touches came from the research done for this change (the notes are in
the session's scratchpad, summarised in ADR-014): a section's rule is drawn
across the page as the section arrives, like a line ruled with a pen (a
pseudo-element scaled from the left, since a border cannot move), and the
hero photograph is unveiled from left to right once the headline has risen
(a paper-coloured pseudo-element scaled away). Both are transform-only and
both are skipped under reduced motion.

## Changing the site

Edit `site_src/`, never `site/`:

    site_src/pages.toml          every page's title, description, heading,
                                 share card, and its place in the navigation
    site_src/pages/*.html        the body of each page
    site_src/static/             CSS, icons, photographs, share cards, fonts

Then rebuild and run the tests:

    python3 scripts/build_site.py
    .venv/bin/python -m pytest tests/test_site.py -q

`site/` is committed so that Render publishes it with no build step. A test
fails if the two ever drift apart.

### The build refuses to write a site with these defects

Each check exists because a reader can see the defect it prevents:

* two pages sharing a title or a meta description;
* a page with anything other than one `<h1>`;
* a title or description outside the length a search result will display;
* an `<img>` with no `alt` (decorative images must say `alt=""`);
* an internal link pointing at a page or asset that will not exist;
* placeholder text — including the word *Streamlit*, which is what shipped.

### The typeface

The site is set in Charis SIL, shipped as three subsetted woff2 files in
`site_src/static/assets/fonts/` (regular, italic, bold; about 100 KB each,
SIL Open Font License). It is not a taste decision. The hero promises that
source characters survive, and the first letters a visitor sees are Ɛ, Ɔ and
ŋ; most of the serifs a designer would reach for cannot draw them, and a
system font stack only draws them on a machine that happens to own one. So
the face travels with the page. Body text is set in it too; the system sans
is kept for chrome — navigation, buttons, the table head — so the two roles
stay distinct.

To regenerate the files, after a change of face or of the character ranges:

    pip install fonttools brotli
    python3 scripts/make_site_fonts.py

The script refuses to write a face that cannot set the Akan letters
(see ADR-011 in `DECISIONS.md`). `tests/test_site.py` checks that every face
the stylesheet asks for is published and that the licence is beside them.

### Regenerating the icons and share cards

    .venv/bin/python scripts/make_site_images.py

Everything is derived from `assets/branding` and `assets/landing`, so the
site's icon is the application's icon. The output is committed.

## The moment between a door and the workspace

A door on the home page is a plain link, so every click is a full page load
of the application's shell: 7 KB of HTML that says nothing, then about
2.2 MB of JavaScript (670 KB compressed, 71 files), then a WebSocket, then
the script's first element. Until 2026-10-09 the visitor watched the
framework's own placeholder for all of it — grey bars on a near-black page
if the machine was set to dark, since the framework paints its stock palette
until the server has answered — and nothing at all for the first half
second, which is how long the framework waits before drawing even the bars.

Now `mdcs/splash.py` describes one splash — the seal, the name, the full
name, "Opening the Manuscript Workspace…" or "…the E-Book Studio…", a thin
moving rail — and two pages carry it:

- **The application's shell.** `scripts/brand_app_shell.py` writes the
  splash's stylesheet into the head and the splash itself first in the body,
  so the browser paints it from the HTML alone, before a byte of the bundle
  has arrived (about 30 ms after navigation on a fast link). A few lines of
  script take it down, with a fade, once an element with height stands in
  the main area or the sidebar — the stylesheet block the application emits
  first has none — or a dialog has opened (Streamlit's "cannot connect" must
  never be hidden behind the seal), or fifteen seconds have passed. The
  framework's placeholder is retired by one CSS rule, and the page's own
  background is the appearance's colour, so neither the instant before the
  splash is laid out nor the instant after it has faded is white or black.
- **The public pages.** Every page carries the same splash hidden, and a
  plain left click on a door shows it before the browser leaves — so the
  moment before the shell arrives looks the same as the moment after, and
  the hand-over between the two documents is invisible. A modified click
  (new tab) shows nothing; a return to the page from the browser's cache
  hides it again.

The appearance is settled before the first paint by the same rule the pages
use: the `mdcs-theme` cookie, then the older `localStorage` key, then the
machine's own setting. A visitor who chose Dark never sees a cream flash and
one who chose Light never sees a black one.

The home page also **prefetches the bundle**. Because the site and the
application share an origin, `site/index.html` can carry one
`<link rel="prefetch" … crossorigin>` for each file the shell will ask for,
so the click lands on a warm cache and the splash is up for a fraction of a
second rather than seconds. The file names are content-hashed and
`requirements.txt` does not pin Streamlit, so the links are written when the
image is built — the only moment the installed copy can be read — into the
slot `<!-- MDCS app prefetch -->` that `scripts/build_site.py` leaves on the
home page alone (the privacy notice has no reason to pull two megabytes).
`crossorigin` matters: the shell requests its modules that way, and a
prefetch made without it lands in a different cache slot and is fetched
again. Safari ignores `rel="prefetch"`; it loses nothing but the head start.
Prerendering the application (Speculation Rules) was considered and
rejected: a prerendered page opens a WebSocket and runs `app.py`, creating a
session for every visitor who hovers.

`[data-testid="stAppSkeleton"]`, `stMain`, `stSidebar`, `stElementContainer`
and `stDialog` are the framework's own test hooks and have been stable
across its 1.4x–1.6x releases; `tests/test_site.py` runs the rewrite against
the installed shell so a release that moves the anchors fails there first.

## Changing the application's shell

`scripts/brand_app_shell.py` rewrites Streamlit's installed `index.html` so
the served document carries MDCS's title, description, social card, a
`noindex` directive, and the splash above; and it writes the bundle's
prefetch links into the built home page (`MDCS_SITE_DIR`, default `site/`).
The Dockerfile runs it during the image build, then runs it again with
`--check`, so a Streamlit upgrade that changes the shell's shape fails the
build instead of quietly restoring the framework's name — or its grey
placeholder.

To apply it to a local checkout — which makes local match production:

    .venv/bin/python scripts/brand_app_shell.py

It is idempotent, and `pip install --force-reinstall streamlit` undoes it.
Run it against a *copy* of `site/` (`MDCS_SITE_DIR=…`) unless you mean to
commit the links: the committed home page carries the slot, not the links.

## Still owed by a person, not by the code

These are decisions, not defects. The build prints a note about the first two
every time it runs.

1. **A custom domain.** `…modal.run` is the single loudest signal that
   a site was thrown together. Buy a domain, point it at the `mdcs`
   service, then change `origin` and `app_origin` in `site_src/pages.toml`
   — or set `MDCS_SITE_ORIGIN` and `MDCS_SITE_APP_ORIGIN` — and rebuild.
   Nothing else needs editing: every canonical tag, share-card URL and
   sitemap entry is derived from those two lines. Set `MDCS_PUBLIC_URL` on
   the service to the new address as well, so sign-in round trips return
   to it.
2. **A contact address on the privacy page.** `site.contact` in
   `site_src/pages.toml` is deliberately empty. A privacy notice needs a real
   address to write to, and inventing one would be worse than shipping
   without it.
3. **Analytics, or not.** No analytics script is loaded and no cookie is set.
   This is a decision, not an oversight: the site fronts an application that
   holds unpublished manuscripts, and the operator serves visitors from
   Frankfurt, where a third-party tracker brings a consent obligation with
   it. Set `MDCS_SITE_ANALYTICS` to a script tag to opt in.
4. **Proof, when there is any.** There are no testimonials, ratings, case
   studies or team photographs on the site, and no `LocalBusiness`,
   `Review` or `AggregateRating` in its structured data. MDCS has not yet
   read a book for anyone, has no premises, and telling a search engine
   otherwise would be a false statement. The 700-page pilot is what turns
   this into real material.

## After a deploy

Confirm against the live service rather than assume:

    curl -sI https://rose-scottman--mdcs.eu-west.modal.run/definitely-not-a-page   # 404, not 200
    curl -s  https://rose-scottman--mdcs.eu-west.modal.run/robots.txt | head -1    # the comment, not HTML
    curl -sI https://rose-scottman--mdcs.eu-west.modal.run/_stcore/health          # 200, from Streamlit
    curl -s  "https://rose-scottman--mdcs.eu-west.modal.run/?app=ebook" | head -c 300  # the application's shell, not the home page
    curl -sI https://rose-scottman--mdcs.eu-west.modal.run/ | grep -i cache-control   # no-cache
    curl -s  https://rose-scottman--mdcs.eu-west.modal.run/ | grep -o 'site.css?v=[0-9a-f]*'  # a versioned stylesheet address

A soft 200 on a wrong URL is the exact behaviour the static front exists to
replace, so it is worth checking rather than trusting.
