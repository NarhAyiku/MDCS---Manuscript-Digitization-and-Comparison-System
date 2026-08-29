#!/usr/bin/env python3
"""Read every remaining page of an MDCS batch so the book can be completed.

This is the command-line counterpart of the Import & Review reading button.
It uses the same shared AI reading pipeline, so all safety rules hold: a
failed reading never replaces a saved reading and never writes a guess of
its own, and one failed page does not stop the rest.

Every page photograph is sent to the configured AI vision service. That
external transfer never happens implicitly: the run refuses to start without
the explicit --send-to-ai flag.

Usage:

    # Show what would be processed; contacts no external service.
    .venv/bin/python scripts/mdcs_read_all.py --list

    # Transcribe every page that has no AI reading yet.
    .venv/bin/python scripts/mdcs_read_all.py --send-to-ai

    # Name the language so the alphabet is expected, not guessed.
    .venv/bin/python scripts/mdcs_read_all.py --send-to-ai --language akan_twi
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))

from mdcs.config import load_project_environment  # noqa: E402
from mdcs.core import ProjectStore  # noqa: E402
from mdcs.reading import (  # noqa: E402
    default_reading_settings,
    pages_needing_reading,
    read_pages,
)
from mdcs.vlm import PAGE_LANGUAGES, vlm_diagnostics  # noqa: E402


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Read all remaining pages of an MDCS batch with the AI vision "
            "reader."
        ),
    )
    parser.add_argument(
        "--project",
        default="manuscript_project",
        help="Project directory (default: manuscript_project).",
    )
    parser.add_argument(
        "--batch",
        default=None,
        help="Batch id (default: the active batch).",
    )
    parser.add_argument(
        "--scope",
        choices=("unread", "not-accurate", "cross-check", "all"),
        default="not-accurate",
        help=(
            "unread = only pages with no reading at all; "
            "not-accurate = unread pages plus pages left on an old offline "
            "draft, leaving saved AI readings alone (default); cross-check = "
            "one last quality sweep — those pages plus AI readings that "
            "still show unclear or flagged text, skipping source-checked "
            "pages; all = re-read every page."
        ),
    )
    parser.add_argument(
        "--send-to-ai",
        action="store_true",
        help=(
            "Required: explicitly authorize sending the selected page "
            "photographs to the configured AI service."
        ),
    )
    parser.add_argument(
        "--language",
        default="auto",
        help=(
            "The language the pages are written in, so the reader expects "
            "its alphabet instead of English. One of "
            f"{', '.join(PAGE_LANGUAGES)}, or any language name "
            "(default: auto)."
        ),
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="Only show the pages that would be processed, then exit.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help=(
            "How many pages to read at the same time (default: 1). "
            "Higher values finish a large batch several times faster; the "
            "practical ceiling is the AI service's rate limit."
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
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

    pages = pages_needing_reading(store, batch_id=batch_id, scope=args.scope)
    total_in_batch = len(store.pages(batch_id))
    print(
        f"Batch {batch_id}: {total_in_batch} page(s); "
        f"{len(pages)} selected by scope '{args.scope}'."
    )
    for page in pages:
        status = store.layout_status(page["id"])
        state = (
            "no reading yet"
            if not status["has_reading"]
            else f"current provider: {status['provider']}"
        )
        print(f"  - order {page['order']:>3} · {page['original_name']} ({state})")
    if not pages:
        print("Nothing to do: every selected page already has a reading.")
        return 0
    if args.list:
        return 0

    if not args.send_to_ai:
        print(
            "Reading sends the listed page photographs to the configured AI "
            "service. Re-run with --send-to-ai to authorize that transfer.",
            file=sys.stderr,
        )
        return 2
    online = vlm_diagnostics(high_accuracy=True)
    if not online.get("ready", False):
        print(f"AI page reading is not configured: {online['message']}",
              file=sys.stderr)
        return 2
    destination = online["provider"]
    fallbacks = online.get("fallback_providers") or []
    if fallbacks:
        destination += f" (falling back to {', '.join(fallbacks)})"
    print(
        f"Sending {len(pages)} page photograph(s) to {destination} for "
        "reading…"
    )

    settings = default_reading_settings()
    settings["language"] = args.language

    def show_progress(fraction: float, text: str | None) -> None:
        if text:
            print(f"[{fraction * 100:5.1f}%] {text}", flush=True)

    result = read_pages(
        store,
        pages,
        settings,
        progress=show_progress,
        workers=max(1, min(args.workers, 16)),
    )

    print()
    if result.accurate_count:
        print(
            f"{result.accurate_count} page(s) received a full-detail AI "
            "reading and independent close-up check."
        )
    for notice in result.notices:
        print(f"NOTE: {notice}")
    for filename, message in result.failures:
        print(f"FAILED: {filename}: {message}")
    if result.abort_reason:
        print(
            f"STOPPED EARLY: the AI service rejected the run "
            f"({result.abort_reason}). Fix the service (credits/API key) "
            "and run again; unread pages were left untouched."
        )

    remaining = pages_needing_reading(store, batch_id=batch_id, scope="unread")
    print(
        f"Batch {batch_id} now has {total_in_batch - len(remaining)} of "
        f"{total_in_batch} page(s) with a reading."
    )
    return 1 if result.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
