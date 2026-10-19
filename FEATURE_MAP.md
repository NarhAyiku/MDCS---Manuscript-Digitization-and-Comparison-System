# FEATURE MAP

Built 2026-10-01 from the source tree (including uncommitted work). Check
this before changing an existing feature; repository evidence wins over this
file. "Status" lines cite `docs/BUILD_STATUS.md` and `docs/ERROR_LEARNING.md`
(EL-###). All UI is Streamlit; there is no separate frontend or REST API.

---

## 1. App shell, landing, theme

- **Purpose:** one Streamlit script hosting two products, a landing chooser,
  light/dark theming.
- **Code:** `app.py` (entry, order: theme → connection notice → auth return →
  landing → sign-in gate → product), `mdcs/session.py` (`?app=` product
  param), `mdcs/shell_manuscript.py`, `mdcs/shell_ebook.py`,
  `mdcs/landing.py`, `mdcs/styles.py` (`palette()`, `apply_theme`),
  `mdcs/connection_notice.py`, `mdcs/ui.py`, `mdcs/config.py` (dotenv).
- **Data:** session state only.
- **Tests:** `test_app.py`, `test_product_separation.py`, `test_landing.py`,
  `test_styles.py`, `test_connection_notice.py`, `test_config.py`.
- **Known issues:** Streamlit CSS selectors must be checked against the
  installed bundle (EL-116); iframes must be handed the palette (EL-120).

## 2. Sign-in and sessions

- **Purpose:** gate the app behind Supabase Auth; keep a visitor signed in
  across reloads.
- **Code:** `mdcs/auth.py` (password sign-in, sign-up when
  `MDCS_ALLOW_SIGN_UP`, admission by `MDCS_ALLOWED_ACCOUNTS`, Google OAuth via PKCE with server-side verifier store,
  password recovery via `token_hash`), `mdcs/auth_sessions.py`
  (`mdcs_session` cookie → SHA-256 → `mdcs_sessions` row, 30-day sliding).
- **Data:** Supabase Auth users; `mdcs_sessions` table.
- **External:** Supabase Auth (also sends all email).
- **Status:** cookie sessions committed `1b8579f`; Google + reset committed
  `b5ccc0f` but **unproven live** (EL-122) and blocked on owner config.
- **Known issues:** none open on the gate itself; per-account isolation is
  `mdcs/workspace.py` (EL-066 resolved 2026-10-09, ADR-021).
- **Tests:** `test_auth.py`, `test_auth_sessions.py`.

## 3. Intake (import of photographs, scans, PDFs)

- **Purpose:** accept any common image/PDF/archive and turn it into page
  images, in natural numeric order.
- **Code:** `mdcs/intake.py` (format sniffing, zip limits),
  `mdcs/natural_order.py` (untracked), `mdcs/straighten.py`,
  `mdcs/core.py` (`ProjectStore`, preprocessing, capture quality),
  `mdcs/pages/import_review.py`.
- **Data:** `MDCS_PROJECT_DIR` on disk (`images/`, `project.json`).
- **Tests:** `test_intake.py`, `test_core.py`, `test_natural_order.py`.
- **Known issues:** camera RAW without preview, SVG, video refused by design;
  no blur/glare/skew rejection (EL-005).

## 4. Page reading (AI vision)

- **Purpose:** read each page into structured layout JSON + text, with
  unclear words marked `[...]`, never inventing text.
- **Code:** `mdcs/vlm.py` (provider boundary, prompt version
  `mdcs-layout-v7-emphasis-alignment`, fallback chain), `mdcs/layout.py`
  (Pydantic schema), `mdcs/reading.py`, `mdcs/background_reading.py` +
  `scripts/mdcs_read_all.py` (detached local runs), `mdcs/reverify.py`,
  `mdcs/cross_check.py`, `mdcs/cost.py`.
- **External:** OpenAI (primary, `gpt-5.6-terra` default /
  `MDCS_HIGH_ACCURACY_VLM_MODEL`), Gemini (fallback), Anthropic (code present,
  disabled in `render.yaml` — no credit).
- **Status:** works at scale (757/757 pages 2026-09-11); **accuracy
  unmeasured** — no human ground truth (EL-004, EL-029).
- **Known issues:** Gemini fallback gives sparser structure (EL-095); primary
  failure reason lost on fallback (EL-112 fallback entry).
- **Tests:** `test_vlm.py`, `test_vlm_fallback.py`, `test_reading.py`,
  `test_background_reading.py`, `test_reverify.py`, `test_cross_check.py`,
  `test_cost.py`, `test_layout.py`.

## 5. Manuscript review and comparison (Manuscript Workspace)

- **Purpose:** correct page readings; compare the manuscript with the
  reference edition; export review documents.
- **Code:** `mdcs/pages/import_review.py`, `mdcs/pages/compare_review.py`,
  `mdcs/pages/overview.py`, `mdcs/pages/export_page.py`,
  `mdcs/editor_component.py`, `mdcs/review.py`, `mdcs/page_alignment.py`,
  `mdcs/comparison_export.py`, `mdcs/review_doc.py`, `mdcs/missing_text.py`,
  `mdcs/gap_map.py`, `mdcs/scattered.py`, `mdcs/sequencing.py`,
  `mdcs/reference_reading.py`, `mdcs/book_reading.py`, `mdcs/batch_admin.py`,
  `mdcs/facsimile.py`, `mdcs/evaluation.py`.
- **Data:** on-disk `ProjectStore` (`batches/<id>/…`, `text/`, `layout/`).
- **Known issues:** ~~shared store across all accounts (EL-066)~~ one store root per account since 2026-10-09 (`mdcs/workspace.py`, ADR-021); whole-document
  token alignment (EL-011); backup/restore not in UI (EL-012).
- **Tests:** `test_review_*`, `test_page_alignment.py`, `test_missing_text.py`,
  `test_gap_map.py`, `test_scattered.py`, `test_sequencing.py`,
  `test_reference_reading.py`, `test_book_reading.py`, `test_facsimile.py`,
  `test_editor_component.py`, `test_evaluation.py`.

## 6. Continuity and complete-book export

- **Purpose:** join pages into one book text and export a Word/PDF edition
  that looks like the photographed pages (same space, type size, emphasis).
- **Code:** `mdcs/continuity.py` (roman + arabic folios),
  `mdcs/complete_book.py`, `mdcs/complete_book_export.py`,
  `mdcs/page_facsimile.py` (untracked; bbox-driven page plan),
  `mdcs/docx_apparatus.py`, `mdcs/exporters.py`, `mdcs/structured_exports.py`,
  `mdcs/pages/complete_book_page.py`; fonts in `assets/fonts/` (Liberation
  Serif, untracked).
- **Status:** facsimile layout done in code, **uncommitted, not deployed**
  (step 14). Pages read before prompt v7 have no emphasis.
- **Known issues:** footnotes rarely recognised (3 in 731 pages); 4:3 aspect
  assumed in the cloud path.
- **Tests:** `test_continuity.py`, `test_page_continuity.py`,
  `test_complete_book.py`, `test_complete_book_page.py`,
  `test_docx_apparatus.py`, `test_structured_exports.py`.

## 7. Cloud pipeline (E-Book Studio, book scale)

- **Purpose:** browser uploads photographs straight to object storage; Modal
  fans out page reads; Postgres holds state; the app shows live progress;
  books can be corrected, deleted, exported.
- **Code:** `mdcs/pages/cloud_pipeline.py`, `mdcs/cloud/uploader.py`
  (browser JS, presigned PUT), `mdcs/cloud/ingest.py` (slots, inspection,
  `advance_book` state machine, `sweep_books`), `mdcs/cloud/tasks.py`
  (`process_page`), `mdcs/cloud/modal_app.py`, `mdcs/cloud/db.py`,
  `mdcs/cloud/objects.py`, `mdcs/cloud/documents.py`,
  `mdcs/cloud/progress_view.py`, `mdcs/cloud/library.py`,
  `mdcs/cloud/store_adapter.py`, `mdcs/cloud/schema.sql`,
  `scripts/mdcs_sweep.py`, `scripts/mdcs_inspect_upload.py`,
  `scripts/mdcs_doctor.py`.
- **Data:** `mdcs_books`, `mdcs_pages` (see docs/DATABASE.md); R2 keys
  `books/<id>/{source,pages,control}/…`.
- **External:** Cloudflare R2, Supabase Postgres (pooler :6543), Modal.
- **Status:** live; 757-page book completed 2026-09-11. Upload-gap check,
  unreadable-file diagnosis and stall notice are **uncommitted**.
- **Known issues:** stall recovery timing (EL-118/121 follow-ups, open);
  book deletion not recoverable; corrections not yet used on a real page live.
- **Tests:** `test_cloud_*.py` with fakes in `tests/cloud_fakes.py`.

## 8. Public static site

- **Purpose:** crawlable, JS-free marketing/explainer pages in front of the app.
- **Code:** `site_src/` → `scripts/build_site.py` → committed `site/`;
  `scripts/make_site_images.py`; `scripts/brand_app_shell.py` (rebrands the
  Streamlit shell at Docker build). All untracked except `brand_app_shell.py`.
- **Deploy:** Render static service `mdcs-site` (uncommitted `render.yaml`).
- **Status:** built, **not deployed**; domain/contact/analytics are owner
  decisions (`docs/WEBSITE.md`).
- **Tests:** `test_site.py` (drift between `site_src/` and `site/`).

## 9. Engineering continuity tooling

- **Code:** `scripts/mdcs_session_log.py` (`brief`, `sweep`, `append`,
  `autolog`), `.claude/settings.json` SessionStart/SessionEnd hooks.
- **Tests:** `test_session_log.py`.
