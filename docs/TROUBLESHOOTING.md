# TROUBLESHOOTING

An index of recurring problems and their verified fixes. The full account of
each, with evidence, is in [`ERROR_LEARNING.md`](ERROR_LEARNING.md). Read the
cited entry before you act. **First command for anything config- or
upload-shaped:** `.venv/bin/python scripts/mdcs_doctor.py`
(`--check-connections` for the bucket and DB; `--check-upload [--origin URL]`
for write access and CORS).

| Symptom | Likely cause | Fix / check | Entry |
|---|---|---|---|
| ~41 tests fail in `AppTest` after a dependency refresh | Streamlit 1.63: `AppTest.from_file` resolves relative to the caller; clicking a disabled widget raises | use the absolute `APP_SCRIPT`; arm with a separate `.run()` | EL-117 |
| Tests fail with an import error for `fitz` | `pymupdf` is test-only and not in requirements | `.venv/bin/pip install pymupdf` | EL-117 |
| Browser upload shows "No 'Access-Control-Allow-Origin' header" | usually an R2 **403** (token is read-only) with the CORS header stripped, not a bad CORS rule | `mdcs_doctor.py --check-upload --origin <url>`; edit the token permission in R2 | EL-080 |
| `failed to resolve host 'db.<ref>.supabase.co'` | the direct host is IPv6-only | use the transaction-pooler string on :6543 | EL-078 |
| Changed `.env` but the error still shows the old value | `.env` is loaded once per process; a rerun is not a restart; or a stale server is running on another port | restart the process; check other ports | EL-033, EL-079 |
| DB writes "succeed" but nothing is stored | role is not the table owner, or RLS is forced | the app now fails loudly (`must_change`); connect as owner; never `force` RLS | EL-075, EL-076 |
| Prepared-statement errors on Postgres | transaction pooler | `prepare_threshold=None` | EL-077 |
| Book stuck at `reading`, some pages `running` | Modal cancelled in-flight inputs (spend limit) | the sweep recovers 30 min after the last activity; check Modal usage/spend limit | EL-115, EL-118 |
| Pipeline silently does nothing | Modal spend limit reached, or `MDCS_MODAL_APP` unset so the local fallback is used | check Modal billing; `mdcs_doctor.py` | EL-115, EL-099 |
| Large upload produced a short book | completion was inferred from a lull, or the panel was torn down by a rerun | fixed in code (heartbeat + marker); use "Finish this upload" / "Check what reached storage" | EL-097, EL-103, EL-104 |
| `net::ERR_FILE_NOT_FOUND` during upload | browser could not read the file off disk; not a network outage | retried and named as unreadable (uncommitted fix) | EL-119 |
| Mass page failures or timeouts | concurrency × image size × timeout | images ≤2000 px, 300 s timeout | EL-046 |
| Provider 400 on a parameter that worked in mocks | live wire shape differs (`text.verbosity`) | test against the real SDK shape | EL-026 |
| PDF page overflows / layout wider than the photo | server lacks Times; DejaVu is about 28% wider | Liberation Serif vendored in `assets/fonts/` | EL-112 (fonts) |
| Dark slab inside a light page (uploader iframe) | iframe follows the OS appearance, not the app toggle | pass `styles.palette()` into the frame | EL-120 |
| Signed out on every reload or deploy | session state is per WebSocket | cookie-backed sessions (`1b8579f`) | EL-121 |
| Google sign-in errors / reset link logs nobody in | PKCE verifier lost on return; recovery session sent in a `#fragment` | server-side flow store and `token_hash` recovery; plus the owner's Supabase config | EL-122 |
| One page has less structure than its neighbours | it fell through to the Gemini fallback | open, see EL-095; check `provider` on the page row | EL-095 |
