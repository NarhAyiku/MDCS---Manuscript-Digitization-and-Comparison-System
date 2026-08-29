#!/usr/bin/env python3
"""Retry failed close-up checks for saved AI readings.

Pages whose accurate reading succeeded but whose independent close-up
verification failed (EL-042) are flagged "marked for careful review".
This tool re-runs only that verification pass — the saved reading is kept,
no new whole-page extraction happens, and a failed retry changes nothing.

Each retried page sends locally prepared close-up crops of that page to the
configured AI service, so the run refuses to start without --send-to-ai.

Usage:

    .venv/bin/python scripts/mdcs_reverify.py --list
    .venv/bin/python scripts/mdcs_reverify.py --send-to-ai
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))

from mdcs.config import load_project_environment  # noqa: E402
from mdcs.core import ProjectStore  # noqa: E402
from mdcs.reverify import (  # noqa: E402
    pages_needing_reverify,
    reverify_page,
    verification_error,
)
from mdcs.vlm import vlm_diagnostics  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Re-run the independent close-up check for AI-read pages whose "
            "verification previously failed."
        ),
    )
    parser.add_argument("--project", default="manuscript_project")
    parser.add_argument("--batch", default=None, help="Batch id (default: active batch).")
    parser.add_argument(
        "--attempts",
        type=int,
        default=2,
        help="Attempts per page before giving up (default: 2).",
    )
    parser.add_argument(
        "--send-to-ai",
        action="store_true",
        help=(
            "Explicitly authorize sending page close-up crops to the "
            "configured AI service."
        ),
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="Only show the pages that would be retried, then exit.",
    )
    args = parser.parse_args(argv)
    load_project_environment(APP_ROOT / ".env")

    project_dir = Path(args.project)
    if not (project_dir / "project.json").exists():
        print(f"No MDCS project found at: {project_dir}", file=sys.stderr)
        return 2
    store = ProjectStore(project_dir)

    batch_id = args.batch or store.active_batch_id()
    known_batches = {batch["id"] for batch in store.batches()}
    if batch_id not in known_batches:
        print(
            f"Unknown batch: {batch_id}. Available: "
            f"{', '.join(sorted(known_batches))}",
            file=sys.stderr,
        )
        return 2

    pages = pages_needing_reverify(store, batch_id)
    print(
        f"Batch {batch_id}: {len(pages)} page(s) with a saved AI reading "
        "whose close-up check failed."
    )
    for page in pages:
        error = verification_error(store, page["id"]) or ""
        print(f"  - order {page['order']:>3} · {page['original_name']} ({error})")
    if not pages:
        return 0
    if args.list:
        return 0

    if not args.send_to_ai:
        print(
            "Retrying sends page close-up crops to the configured AI "
            "service. Re-run with --send-to-ai to authorize that transfer.",
            file=sys.stderr,
        )
        return 2
    online = vlm_diagnostics(high_accuracy=True)
    if not online.get("ready", False):
        print(
            f"Accurate reading is not configured: {online['message']}",
            file=sys.stderr,
        )
        return 2

    repaired, still_failing = 0, 0
    for index, page in enumerate(pages, start=1):
        print(
            f"[{index}/{len(pages)}] Re-checking {page['original_name']}…",
            flush=True,
        )
        outcome = reverify_page(store, page["id"], attempts=args.attempts)
        if outcome["ok"]:
            repaired += 1
            summary = outcome.get("summary") or {}
            described = ", ".join(
                f"{key}={value}" for key, value in sorted(summary.items())
            )
            print(
                f"    verified {outcome.get('crop_count', 0)} close-up(s)"
                + (f" ({described})" if described else "")
            )
        else:
            still_failing += 1
            print(f"    still failing: {outcome['error']}")

    print()
    print(
        f"{repaired} page(s) repaired; {still_failing} page(s) still have a "
        "failed close-up check."
    )
    return 1 if still_failing else 0


if __name__ == "__main__":
    raise SystemExit(main())
