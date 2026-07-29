#!/usr/bin/env python3
"""Build the MDCS ground-truth evaluation set and its comparison report.

This tool never contacts a provider and never writes manuscript text. It
only reads what MDCS has already stored, plus the human transcriptions you
supply.

Usage:

    .venv/bin/python scripts/mdcs_eval.py list
    .venv/bin/python scripts/mdcs_eval.py template <page-id> > page.json
    .venv/bin/python scripts/mdcs_eval.py add page.json
    .venv/bin/python scripts/mdcs_eval.py report [--target 10]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mdcs.core import ProjectStore  # noqa: E402
from mdcs.evaluation import (  # noqa: E402
    REQUIRED_PAGE_TRAITS,
    GroundTruthPage,
    format_report_markdown,
)


def _store(root: str) -> ProjectStore:
    return ProjectStore(Path(root))


def command_list(args: argparse.Namespace) -> int:
    store = _store(args.project)
    rows = []
    for page in store.all_pages():
        truth = store.load_ground_truth(page["id"])
        if truth is None:
            state = "no ground truth"
        elif truth.source_sha256 != page["sha256"]:
            state = "STALE — image changed since transcription"
        else:
            state = f"{truth.capture_decision} · {truth.transcriber}"
        readings = [reading.system for reading in store.page_readings(page["id"])]
        rows.append(
            (
                page["batch_id"],
                str(page["order"]),
                page["id"],
                state,
                ", ".join(readings) or "no machine reading",
            )
        )

    if not rows:
        print("No pages in this project.")
        return 0

    headers = ("batch", "#", "page id", "ground truth", "machine readings")
    widths = [
        max(len(str(row[index])) for row in (*rows, headers))
        for index in range(len(headers))
    ]
    for row in (headers, *rows):
        print("  ".join(str(cell).ljust(widths[i]) for i, cell in enumerate(row)))
    return 0


def command_template(args: argparse.Namespace) -> int:
    store = _store(args.project)
    try:
        page = store.get_page(args.page_id)
    except KeyError:
        print(f"Unknown page: {args.page_id}", file=sys.stderr)
        return 2

    template = {
        "page_id": page["id"],
        "source_sha256": page["sha256"],
        "transcriber": "YOUR NAME",
        "verified_at": "YYYY-MM-DD",
        "_capture_decision_options": ["complete", "cropped", "unreadable_region"],
        "capture_decision": "complete",
        "_page_traits_options": list(REQUIRED_PAGE_TRAITS),
        "page_traits": ["clean"],
        "diplomatic_text": (
            "Type exactly what the photograph shows, line by line. Do not "
            "translate, modernise, or correct the printed spelling."
        ),
        "expected_blocks": [
            {"kind": "page_header", "text": "", "label": None},
            {"kind": "body_paragraph", "text": "", "label": None},
            {"kind": "footnote", "text": "", "label": "1"},
        ],
        "notes": None,
    }
    print(json.dumps(template, ensure_ascii=False, indent=2))
    return 0


def command_add(args: argparse.Namespace) -> int:
    store = _store(args.project)
    payload = json.loads(Path(args.file).read_text(encoding="utf-8"))
    # Template hint keys are convenience only; they are not part of the model.
    payload = {
        key: value for key, value in payload.items() if not key.startswith("_")
    }
    truth = GroundTruthPage.model_validate(payload)
    saved = store.save_ground_truth(truth)
    print(
        f"Saved ground truth for {saved.page_id} "
        f"({saved.capture_decision}, verified by {saved.transcriber})."
    )
    return 0


def command_report(args: argparse.Namespace) -> int:
    store = _store(args.project)
    report = store.save_evaluation_report(target_page_count=args.target)
    print(format_report_markdown(report))
    print(
        f"Written to {store.evaluation_report_path('json')} and "
        f"{store.evaluation_report_path('md')}",
        file=sys.stderr,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project",
        default="manuscript_project",
        help="Project root (default: manuscript_project)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser(
        "list", help="Show every page and its ground-truth state"
    ).set_defaults(func=command_list)

    template = subparsers.add_parser(
        "template", help="Print a ground-truth template for one page"
    )
    template.add_argument("page_id")
    template.set_defaults(func=command_template)

    add = subparsers.add_parser(
        "add", help="Validate and store a filled-in ground-truth file"
    )
    add.add_argument("file")
    add.set_defaults(func=command_add)

    report = subparsers.add_parser(
        "report", help="Build and save the comparison report"
    )
    report.add_argument("--target", type=int, default=10)
    report.set_defaults(func=command_report)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
