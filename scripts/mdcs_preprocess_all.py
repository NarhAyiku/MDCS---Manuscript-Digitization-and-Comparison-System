#!/usr/bin/env python3
"""Prepare inspection images for every imported page of an MDCS batch.

This is the command-line counterpart of the automatic clean-up that starts
after a batch import in Import & Review. For each page that does not yet
have its "Natural cleaned" and "High contrast" inspection images, the page
photograph is processed with the same defaults the reading pipeline uses.
Everything happens on this computer; no reading is started and no saved
work is touched.

The run is safe to repeat: pages whose images already exist are skipped,
files are written atomically, and a second copy of the worker exits
immediately instead of duplicating work.

Usage:

    # Prepare every remaining page of the active batch.
    .venv/bin/python scripts/mdcs_preprocess_all.py

    # Prepare a specific batch, or rebuild images that already exist.
    .venv/bin/python scripts/mdcs_preprocess_all.py --batch batch-0006
    .venv/bin/python scripts/mdcs_preprocess_all.py --force
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))

from mdcs.core import ProjectStore, preprocess_image  # noqa: E402


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Prepare the cleaned and high-contrast inspection images for "
            "every page of an MDCS batch."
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
        "--force",
        action="store_true",
        help="Rebuild inspection images that already exist.",
    )
    return parser


def _another_worker_is_running(lock_path: Path) -> bool:
    try:
        pid = int(lock_path.read_text().strip())
    except (OSError, ValueError):
        return False
    if pid == os.getpid():
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    # Progress lines must reach the log as they happen, not at exit.
    sys.stdout.reconfigure(line_buffering=True)
    sys.stderr.reconfigure(line_buffering=True)
    args = _build_parser().parse_args(argv)
    store = ProjectStore(args.project)

    batch_id = args.batch or store.active_batch_id()
    known_batches = {batch["id"] for batch in store.batches()}
    if batch_id not in known_batches:
        print(
            f"Unknown batch: {batch_id}. Available: "
            f"{', '.join(sorted(known_batches))}",
            file=sys.stderr,
        )
        return 2

    lock_path = store.root / "preprocess_worker.lock"
    if _another_worker_is_running(lock_path):
        print("Another preparation worker is already running; exiting.")
        return 0
    lock_path.write_text(str(os.getpid()), encoding="utf-8")

    try:
        pages = store.pages(batch_id)
        pending = [
            page
            for page in pages
            if args.force
            or not (
                store.processed_path(page["id"]).exists()
                and store.cleaned_image_path(page["id"]).exists()
            )
        ]
        print(
            f"{len(pages)} page(s) in {batch_id}; "
            f"{len(pending)} need inspection images."
        )
        failures = 0
        started = time.time()
        for index, page in enumerate(pending, start=1):
            try:
                preprocess_image(
                    store.raw_path(page),
                    store.processed_path(page["id"]),
                    preview_destination=store.cleaned_image_path(page["id"]),
                )
                print(
                    f"[{index}/{len(pending)}] prepared "
                    f"{page['original_name']}"
                )
            except Exception as exc:
                failures += 1
                print(
                    f"[{index}/{len(pending)}] FAILED "
                    f"{page['original_name']}: {exc}",
                    file=sys.stderr,
                )
        elapsed = time.time() - started
        print(
            f"Done in {elapsed:.0f}s: {len(pending) - failures} prepared, "
            f"{failures} failed."
        )
        return 1 if failures else 0
    finally:
        lock_path.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
