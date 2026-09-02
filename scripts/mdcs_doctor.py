#!/usr/bin/env python3
"""Say what this machine is configured for, without printing a single value.

Written to be run between setup steps. It answers three questions that are
otherwise guessed at:

    which Python am I actually running?      (EL-001: a red test run is not
                                              automatically a real failure)
    which credentials are present?           (names and presence only — never
                                              a value, per AGENTS.md)
    would the cloud pipeline start?          (and if not, which variable is
                                              missing by name)

With --check-connections it goes further and actually contacts the storage
bucket and the database. That is an external action, so it never happens
without the flag. Nothing is uploaded, nothing is written, and no manuscript
material is sent anywhere: it lists a prefix and asks the database for the
time.

That read-only check is not enough to prove the browser can upload, and
EL-080 is what happens when it is treated as though it were: a token with
Object *Read* on the bucket lists a prefix happily and then refuses every
PutObject, so the doctor reported green while every upload in the browser
failed. --check-upload is the one that answers the question the uploader
actually asks. It writes a fifteen-byte probe object, reads it back, deletes
it, and sends a real CORS preflight to a pre-signed URL. It writes, so it is
a separate flag from the reads-only one.

Usage:

    .venv/bin/python scripts/mdcs_doctor.py
    .venv/bin/python scripts/mdcs_doctor.py --check-connections
    .venv/bin/python scripts/mdcs_doctor.py --check-upload
    .venv/bin/python scripts/mdcs_doctor.py --check-upload --origin https://app.onrender.com
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))

from mdcs.config import load_project_environment  # noqa: E402

TICK = "  ok  "
CROSS = " miss "
WARN = " warn "

#: Credentials, grouped by what stops working without them. Only the names
#: appear here, and only the names are ever printed.
GROUPS: list[tuple[str, tuple[str, ...], str]] = [
    (
        "Reading pages",
        ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"),
        "at least one is required, or pages can be imported but not read",
    ),
    (
        "Accounts",
        ("SUPABASE_URL", "SUPABASE_ANON_KEY"),
        "both, or the workspace opens without sign-in",
    ),
    (
        "Cloud storage",
        (
            "MDCS_OBJECT_STORE_BUCKET",
            "MDCS_OBJECT_STORE_ENDPOINT",
            "MDCS_OBJECT_STORE_ACCESS_KEY_ID",
            "MDCS_OBJECT_STORE_SECRET_ACCESS_KEY",
        ),
        "all four, or uploads keep going through this machine",
    ),
    (
        "Cloud database",
        ("MDCS_DATABASE_URL",),
        "required for the cloud pipeline",
    ),
    (
        "Parallel workers",
        ("MDCS_MODAL_APP",),
        "optional — without it, reading runs here a few pages at a time",
    ),
]


def _present(name: str) -> bool:
    import os

    return bool((os.environ.get(name) or "").strip())


def _report_environment() -> None:
    print("Python")
    interpreter = Path(sys.executable)
    canonical = APP_ROOT / ".venv" / "bin" / "python"
    matches = interpreter.resolve() == canonical.resolve()
    print(f"  [{TICK if matches else WARN}] {interpreter}")
    if not matches:
        print(
            "         This is not the project's .venv. A failure seen here "
            "may be a missing\n         dependency rather than a defect. "
            f"Re-run with:\n         {canonical} {' '.join(sys.argv)}"
        )
    print()


def _report_settings() -> None:
    for title, names, note in GROUPS:
        print(f"{title}  ({note})")
        for name in names:
            print(f"  [{TICK if _present(name) else CROSS}] {name}")
        print()


def _report_readiness() -> None:
    from mdcs.cloud import cloud_pipeline_status
    from mdcs.vlm import vlm_diagnostics

    print("Ready to")
    reading = vlm_diagnostics(high_accuracy=True)
    print(
        f"  [{TICK if reading['ready'] else CROSS}] read pages"
        + ("" if reading["ready"] else f" — {reading['message']}")
    )
    cloud = cloud_pipeline_status()
    print(
        f"  [{TICK if cloud['ready'] else CROSS}] read them in the cloud"
        + ("" if cloud["ready"] else f" — {cloud['message']}")
    )

    # A PDF embeds the glyphs it draws, so this is a property of the machine
    # doing the export rather than of the book. A reader discovered the gap
    # only after finishing a book; the exact failing runtime could not find
    # any of the few fixed paths the old exporter knew (EL-098).
    from mdcs.exporters import _unicode_font_path

    font = _unicode_font_path()
    print(
        f"  [{TICK if font else CROSS}] write that book as PDF"
        + (
            f" — using {font}"
            if font
            else " — no Unicode font is installed. The Word edition still "
            "works; install fonts-dejavu-core and fonts-dejavu-extra, or "
            "set MDCS_UNICODE_FONT."
        )
    )
    print()


def _check_connections() -> int:
    """Contact the two services. Reads only; writes nothing."""
    from mdcs.cloud import db, objects

    print("Contacting the services (nothing is uploaded or written)")
    failures = 0

    if objects.object_store_configured():
        try:
            found = objects.list_objects("books/")
            print(f"  [{TICK}] storage bucket answered — {len(found)} object(s) under books/")
        except Exception as exc:
            failures += 1
            print(f"  [{CROSS}] storage bucket: {exc}")
            print(
                "         Check the bucket name, the endpoint, and that the "
                "token has\n         Object Read & Write on this bucket."
            )
    else:
        print(f"  [{CROSS}] storage bucket: not configured yet")
        failures += 1

    if db.database_configured():
        try:
            with db.connection() as handle:
                with handle.cursor() as cursor:
                    cursor.execute("select 1 as ok")
                    cursor.fetchone()
            print(f"  [{TICK}] database answered")
            try:
                progress_tables = db._execute(
                    """
                    select count(*) as found
                      from information_schema.tables
                     where table_name in ('mdcs_books', 'mdcs_pages')
                    """,
                    fetch="one",
                )
                found = int((progress_tables or {}).get("found", 0))
                if found == 2:
                    print(f"  [{TICK}] both pipeline tables exist")
                else:
                    failures += 1
                    print(
                        f"  [{CROSS}] pipeline tables: {found} of 2 found — "
                        "run mdcs/cloud/schema.sql"
                    )
            except Exception as exc:
                failures += 1
                print(f"  [{CROSS}] pipeline tables: {exc}")
        except Exception as exc:
            failures += 1
            print(f"  [{CROSS}] database: {exc}")
            print(
                "         Check that [YOUR-PASSWORD] was replaced in the "
                "connection string,\n         and that it is the port 6543 "
                "pooler string."
            )
    else:
        print(f"  [{CROSS}] database: not configured yet")
        failures += 1

    print()
    return failures


#: Where the write probe lives. A prefix of its own, under no book, so a
#: probe left behind by an interrupted run is obvious and belongs to nobody.
_PROBE_KEY = "books/_doctor/upload-probe.txt"
_PROBE_BODY = b"mdcs upload probe"


def _check_upload(origin: str) -> int:
    """Prove the browser could actually upload: write, read back, delete, preflight.

    The reads-only check cannot see the failure this one exists for. A
    read-only token lists a prefix without complaint and then refuses every
    write, and in the browser that refusal does not even look like a refusal:
    R2 omits ``Access-Control-Allow-Origin`` from its 403, so the console
    reports a CORS error and the bucket rule gets blamed for a permissions
    problem. Checking the two separately is the only way to tell them apart.
    """
    import ssl
    import urllib.error
    import urllib.request

    from mdcs.cloud import objects

    print(f"Testing the upload path for real (writes {_PROBE_KEY}, then deletes it)")
    failures = 0

    if not objects.object_store_configured():
        print(f"  [{CROSS}] storage bucket: not configured yet")
        print()
        return 1

    wrote = False
    try:
        objects.put_bytes(_PROBE_KEY, _PROBE_BODY, content_type="text/plain")
        wrote = True
        print(f"  [{TICK}] the token can write to this bucket")
    except Exception as exc:
        failures += 1
        print(f"  [{CROSS}] the token cannot write to this bucket: {exc}")
        print(
            "         Listing can succeed while this fails: that is an Object\n"
            "         Read *only* token. In Cloudflare, R2 > API > Manage API\n"
            "         tokens > the token > Edit, and choose Object Read &\n"
            "         Write. Editing the permission does not roll the token,\n"
            "         so both key variables stay as they are — but the running\n"
            "         process must still be restarted to re-read .env."
        )

    if wrote:
        try:
            found = objects.list_objects("books/_doctor/")
            keys = {item.key for item in found}
            if _PROBE_KEY in keys:
                print(f"  [{TICK}] the object was there when read back")
            else:
                failures += 1
                print(f"  [{CROSS}] the write was accepted but the object is not there")
        except Exception as exc:
            failures += 1
            print(f"  [{CROSS}] could not read the probe back: {exc}")

    # The preflight is what the browser sends before the PUT. It is answered
    # from the bucket's CORS rule alone, so it works even with a token that
    # cannot read that rule back — which an Object Read & Write token cannot.
    try:
        upload = objects.presigned_upload(_PROBE_KEY, content_type="image/jpeg")
        request = urllib.request.Request(upload.url, method="OPTIONS")
        request.add_header("Origin", origin)
        request.add_header("Access-Control-Request-Method", upload.method)
        request.add_header(
            "Access-Control-Request-Headers", ", ".join(upload.headers).lower()
        )
        try:
            import certifi

            context = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            context = None
        try:
            response = urllib.request.urlopen(request, timeout=30, context=context)
            status, headers = response.status, response.headers
        except urllib.error.HTTPError as exc:
            status, headers = exc.code, exc.headers
        allowed = headers.get("access-control-allow-origin")
        methods = (headers.get("access-control-allow-methods") or "").upper()
        if allowed and (allowed == "*" or allowed.rstrip("/") == origin.rstrip("/")):
            if upload.method in methods:
                print(f"  [{TICK}] the bucket allows {upload.method} from {origin}")
            else:
                failures += 1
                print(
                    f"  [{CROSS}] the bucket answers {origin} but its rule does "
                    f"not allow {upload.method} (allows: {methods or 'nothing'})"
                )
        else:
            failures += 1
            print(
                f"  [{CROSS}] the bucket does not allow {origin} "
                f"(preflight {status}, no matching origin in the answer)"
            )
            print(
                "         Add the origin to the bucket's CORS rule — the one in\n"
                "         docs/DEPLOYMENT.md. Without it the PUT never leaves\n"
                "         the browser and Python sees nothing at all."
            )
    except Exception as exc:
        failures += 1
        print(f"  [{CROSS}] could not test the CORS rule: {exc}")

    if wrote:
        try:
            objects.delete_objects([_PROBE_KEY])
            print(f"  [{TICK}] the probe object was deleted again")
        except Exception as exc:
            print(f"  [{WARN}] the probe object could not be deleted: {exc}")
            print(f"         Remove {_PROBE_KEY} by hand.")

    print()
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Report what this machine is configured for.",
    )
    parser.add_argument(
        "--check-connections",
        action="store_true",
        help=(
            "Also contact the storage bucket and the database. Reads only; "
            "no manuscript material is sent anywhere."
        ),
    )
    parser.add_argument(
        "--check-upload",
        action="store_true",
        help=(
            "Prove the browser could upload: write a probe object, read it "
            "back, delete it, and test the bucket's CORS rule. This one "
            "writes."
        ),
    )
    parser.add_argument(
        "--origin",
        default="http://localhost:8501",
        help=(
            "The origin to test the CORS rule against — the address the app "
            "is served from (default: %(default)s)."
        ),
    )
    arguments = parser.parse_args(argv)

    load_project_environment(APP_ROOT / ".env")

    print()
    print("MDCS doctor")
    print("=" * 60)
    print()
    _report_environment()
    _report_settings()
    _report_readiness()

    failures = 0
    if arguments.check_connections:
        failures += _check_connections()
    if arguments.check_upload:
        failures += _check_upload(arguments.origin)

    if arguments.check_connections or arguments.check_upload:
        return 1 if failures else 0

    print("Add --check-connections to test the bucket and database for real,")
    print("and --check-upload to prove the browser could actually upload.")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
