# The public MDCS site

MDCS now has two web surfaces, and keeping them apart is the point.

| | The site | The application |
|---|---|---|
| What it is | Six static pages | The Streamlit workspace |
| Where | `site/`, published as the `mdcs-site` service | `app.py`, the `mdcs` Docker service |
| JavaScript a visitor downloads | none | roughly 2.1 MB before anything is drawn |
| Who may read it | anyone, including crawlers | account holders only (`noindex`) |
| Built from | `site_src/`, by `scripts/build_site.py` | the repository, by the Dockerfile |

## Why they are separate

Streamlit serves one static HTML shell and fills it in from JavaScript after
the page loads. `st.set_page_config` therefore cannot reach the served
document. Until 2026-09-02 the deployed application answered every request —
`/`, `/robots.txt`, `/sitemap.xml`, a mistyped URL — with the same 7 KB shell
whose source read `<title>Streamlit</title>`. That is what a search engine
indexed and what a chat window showed when the link was pasted.

That cannot be fixed from inside the application, only in front of it. A
static site is the front.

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

## Changing the application's shell

`scripts/brand_app_shell.py` rewrites Streamlit's installed `index.html` so
the served document carries MDCS's title, description, social card, and a
`noindex` directive. The Dockerfile runs it during the image build, then runs
it again with `--check`, so a Streamlit upgrade that changes the shell's shape
fails the build instead of quietly restoring the framework's name.

To apply it to a local checkout — which makes local match production:

    .venv/bin/python scripts/brand_app_shell.py

It is idempotent, and `pip install --force-reinstall streamlit` undoes it.

## Still owed by a person, not by the code

These are decisions, not defects. The build prints a note about the first two
every time it runs.

1. **A custom domain.** `mdcs.onrender.com` is the single loudest signal that
   a site was thrown together. Buy a domain, point the apex at `mdcs-site`
   and `app.` at `mdcs`, then change `origin` and `app_origin` in
   `site_src/pages.toml` — or set `MDCS_SITE_ORIGIN` and
   `MDCS_SITE_APP_ORIGIN` — and rebuild. Nothing else needs editing: every
   canonical tag, share-card URL and sitemap entry is derived from those two
   lines.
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

## After the first deploy of `mdcs-site`

Two things must be confirmed against the live service rather than assumed:

    curl -sI https://<site>/definitely-not-a-page   # expect 404, not 200
    curl -s  https://<site>/robots.txt | head -1    # expect the comment, not HTML

A soft 200 on a wrong URL is the exact behaviour this service exists to
replace, so it is worth checking rather than trusting.
