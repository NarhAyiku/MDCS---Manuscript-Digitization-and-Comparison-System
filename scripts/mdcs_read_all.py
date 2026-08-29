#!/usr/bin/env python3
"""Read every remaining page of an MDCS batch so the book can be completed.

This is the command-line counterpart of the Import & Review reading buttons.
It uses the same shared reading pipeline, so all safety rules hold: an AI
failure never replaces a saved AI reading, a rough rebuild never overwrites
an AI reading without --allow-rough-overwrite, and one failed page does not
stop the rest.

Accurate mode sends each selected page photograph to the configured AI
service. That external transfer never happens implicitly: the run refuses to
start without the explicit --send-to-ai flag.

Usage:

    # Show what would be processed; contacts no external service.
    .venv/bin/python scripts/mdcs_read_all.py --list

    # Accurately transcribe every page that has no AI reading yet.
    .venv/bin/python scripts/mdcs_read_all.py --send-to-ai

    # Offline rough drafts only (emergency backup quality).
    .venv/bin/python scripts/mdcs_read_all.py --mode rough
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))

from mdcs.config import load_project_environment  # noqa: E402
from mdcs.core import ProjectStore, runtime_diagnostics  # noqa: E402
from mdcs.reading import (  # noqa: E402
    default_reading_settings,
    pages_needing_reading,
    read_pages,
)
from mdcs.vlm import vlm_diagnostics  # noqa: E402


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Read all remaining pages of an MDCS batch with the accurate AI "
            "reader or the rough local reader."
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
        "--mode",
        choices=("accurate", "rough"),
        default="accurate",
        help=(
            "accurate = structured AI reading with close-up checks; "
            "rough = offline Tesseract backup draft (default: accurate)."
        ),
    )
    parser.add_argument(
        "--scope",
        choices=("unread", "not-accurate", "cross-check", "all"),
        default="not-accurate",
        help=(
            "unread = only pages with no reading at all; "
            "not-accurate = unread pages plus rough-only pages, leaving "
            "saved AI readings alone (default); cross-check = one last "
            "quality sweep — rough or unread pages plus AI readings that "
            "still show unclear or flagged text, skipping source-checked "
            "pages; all = re-read every page."
        ),
    )
    parser.add_argument(
        "--send-to-ai",
        action="store_true",
        help=(
            "Required for accurate mode: explicitly authorize sending the "
            "selected page photographs to the configured AI service."
        ),
    )
    parser.add_argument(
        "--allow-rough-overwrite",
        action="store_true",
        help=(
            "Rough mode only: allow a rough draft to replace a saved AI "
            "reading (the AI result stays in layout history)."
        ),
    )
    parser.add_argument(
        "--language",
        default="eng",
        help="Tesseract language pack for the rough/local draft (default: eng).",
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

    local = runtime_diagnostics()
    if not local.get("ready", False):
        print(
            "The local image-reading tools (Tesseract/OpenCV) are not ready.",
            file=sys.stderr,
        )
        return 2

    if args.mode == "accurate":
        if not args.send_to_ai:
            print(
                "Accurate mode sends the listed page photographs to the "
                "configured AI service. Re-run with --send-to-ai to "
                "authorize that transfer, or use --mode rough to stay "
                "offline.",
                file=sys.stderr,
            )
            return 2
        online = vlm_diagnostics(high_accuracy=True)
        if not online.get("ready", False):
            print(f"Accurate reading is not configured: {online['message']}",
                  file=sys.stderr)
            return 2
        print(
            f"Sending {len(pages)} page photograph(s) to the configured AI "
            "service for accurate reading with independent close-up checks…"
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
        reading_mode="accurate_ai" if args.mode == "accurate" else "rough_local",
        allow_rough_overwrite=args.allow_rough_overwrite,
        progress=show_progress,
        workers=max(1, min(args.workers, 16)),
    )

    print()
    if result.accurate_count:
        print(
            f"{result.accurate_count} page(s) received a full-detail AI "
            "reading and independent close-up check."
        )
    if result.rough_count:
        print(
            f"{result.rough_count} rough local draft(s) were created. These "
            "are offline backups, not finished transcriptions."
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
