#!/usr/bin/env python3
"""Re-read a batch's scanned reference document with the AI vision reader.

When an outside reference document (the published book) is imported, a page
the AI reader cannot finish is left without AI text. This script retries
those pages from the page images already stored in ``reference_source/``,
without needing the original PDF again. It also picks up pages left over
from the retired offline reader. Each page's text is saved next to its image
(``page_NNN.txt``) so per-page review documents can be built.

The run sends page photographs to the configured AI service, so it refuses
to start without the explicit --send-to-ai flag.

Usage:

    # Retry only the pages without an AI reading.
    .venv/bin/python scripts/mdcs_reread_reference.py --send-to-ai

    # Re-read every reference page from scratch.
    .venv/bin/python scripts/mdcs_reread_reference.py --send-to-ai --scope all
"""

from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))

from mdcs.config import load_project_environment  # noqa: E402
from mdcs.core import ProjectStore  # noqa: E402
from mdcs.layout import ACCURATE_AI_PROVIDERS, layout_to_plain_text  # noqa: E402
from mdcs.vlm import VLMError, process_manuscript_vlm, vlm_diagnostics  # noqa: E402


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Retry the AI reading for a batch's scanned reference document "
            "using the stored page images."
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
        choices=("fallback", "all"),
        default="fallback",
        help=(
            "fallback = only pages without an AI reading, including any "
            "left by the retired offline reader (default); all = re-read "
            "every page."
        ),
    )
    parser.add_argument(
        "--send-to-ai",
        action="store_true",
        help=(
            "Required: explicitly authorize sending the reference page "
            "images to the configured AI service."
        ),
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=3,
        help="Concurrent AI requests (default: 3).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    load_project_environment(APP_ROOT / ".env")

    store = ProjectStore(Path(args.project))
    batch_id = args.batch or store.active_batch_id()
    if batch_id != store.active_batch_id():
        store.select_batch(batch_id)

    source_dir = store.reference_source_dir
    page_images = sorted(
        path
        for path in source_dir.glob("page_[0-9][0-9][0-9].png")
        if not path.stem.endswith("_processed")
    )
    if not page_images:
        print(f"No stored reference pages found in {source_dir}", file=sys.stderr)
        return 2

    provenance = store.load_reference_provenance() or {}
    source_name = provenance.get("source_name", "reference document")
    prior = {
        int(entry["page_number"]): entry
        for entry in provenance.get("pages", [])
        if isinstance(entry, dict) and isinstance(entry.get("page_number"), int)
    }

    def page_number(path: Path) -> int:
        return int(path.stem.split("_")[1])

    if args.scope == "fallback":
        selected = [
            path
            for path in page_images
            if prior.get(page_number(path), {}).get("provider")
            not in ACCURATE_AI_PROVIDERS
            or not path.with_suffix(".txt").exists()
        ]
    else:
        selected = list(page_images)

    print(
        f"Batch {batch_id}: {len(page_images)} reference page(s) from "
        f"'{source_name}'; {len(selected)} selected by scope '{args.scope}'."
    )
    if not selected:
        print("Nothing to do: every reference page already has an AI reading.")
        return 0
    if not args.send_to_ai:
        print(
            "This run sends the listed reference page images to the "
            "configured AI service. Re-run with --send-to-ai to authorize "
            "that transfer.",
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

    def read_one(path: Path) -> tuple[int, str | None, str, str | None]:
        number = page_number(path)
        try:
            result = process_manuscript_vlm(
                path,
                page_id=f"reference-{number}",
                high_accuracy=True,
                verify_crops=False,
            )
            return (
                number,
                layout_to_plain_text(result.document),
                result.provider,
                None,
            )
        except VLMError as exc:
            return number, None, "openai", str(exc) or exc.__class__.__name__

    outcomes: dict[int, tuple[str | None, str, str | None]] = {}
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        for number, text, ai_provider, error in pool.map(read_one, selected):
            outcomes[number] = (text, ai_provider, error)
            if error is None:
                print(f"page {number:>3}: AI reading saved.", flush=True)
            else:
                print(f"page {number:>3}: FAILED: {error}", flush=True)

    # Persist per-page text and rebuild the combined reference document.
    combined: list[str] = []
    pages_provenance: list[dict[str, object]] = []
    failures: list[dict[str, object]] = []
    for path in page_images:
        number = page_number(path)
        text_path = path.with_suffix(".txt")
        text, ai_provider, error = outcomes.get(number, (None, "openai", None))
        if text is not None:
            text_path.write_text(text, encoding="utf-8")
            entry: dict[str, object] = {
                "page_number": number,
                "provider": ai_provider,
                "warning": None,
            }
        elif text_path.exists():
            text = text_path.read_text(encoding="utf-8")
            entry = prior.get(
                number,
                {"page_number": number, "provider": "openai", "warning": None},
            )
        else:
            # No fresh reading and no saved page text: keep the prior record
            # so the page is not silently dropped from the provenance.
            entry = prior.get(
                number,
                {
                    "page_number": number,
                    "provider": "unknown",
                    "warning": "No saved reading for this page.",
                },
            )
            text = ""
        if error is not None:
            failures.append({"page_number": number, "message": error})
        if text.strip():
            combined.append(text.strip())
        pages_provenance.append(entry)

    store.save_reference(("\n\n".join(combined)).strip())
    store.save_reference_provenance(
        {
            "source_name": source_name,
            "page_count": len(page_images),
            "pages": pages_provenance,
            "failures": failures,
        }
    )

    ai_count = sum(
        1
        for entry in pages_provenance
        if entry.get("provider") in ACCURATE_AI_PROVIDERS
    )
    print(
        f"\nReference rebuilt: {ai_count} of {len(page_images)} page(s) now "
        "have an accurate AI reading."
    )
    print(f"Combined text: {store.reference_path}")
    if failures:
        print(f"{len(failures)} page(s) still failed; re-run to retry them.")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
