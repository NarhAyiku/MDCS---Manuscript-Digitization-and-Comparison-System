#!/usr/bin/env python3
"""Build per-page side-by-side review documents for one batch.

For every manuscript page in the batch this collects the cleaned page image
and the current best transcription, pairs it with the closest matching page
of the batch's outside reference document (image and text), and writes:

  * ``side_by_side_review.docx`` — an editable landscape Word document,
    one sheet per manuscript page, manuscript on the left, reference on
    the right;
  * ``book_compilation.docx`` — a text-only working copy in the imported
    document's page order, matched texts side by side, for compiling the
    complete book;
  * ``page_review.txt`` — a plain-text twin of the sheet pairing;
  * ``reference_full_text.txt`` — the complete reference text on its own.

Duplicate photographs of the same page are collapsed to the clearest copy
(the rest are listed as set aside); pass --keep-duplicates to keep all.

Everything is read from files already stored in the project; no external
service is contacted. Run scripts/mdcs_reread_reference.py first if the
reference still holds drafts from the retired offline reader.

Usage:

    .venv/bin/python scripts/mdcs_review_doc.py            # active batch
    .venv/bin/python scripts/mdcs_review_doc.py --batch batch-0005
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))

from mdcs.core import ProjectStore  # noqa: E402
from mdcs.layout import ACCURATE_AI_PROVIDERS  # noqa: E402
from mdcs.review_doc import (  # noqa: E402
    ReviewPageSource,
    align_pages,
    compilation_docx_bytes,
    dedupe_pages,
    paired_sheets_docx_bytes,
    side_by_side_docx_bytes,
    side_by_side_text,
    unmatched_references,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build side-by-side review documents for one batch.",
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
        "--no-appendix",
        action="store_true",
        help="Leave out reference pages that matched no manuscript page.",
    )
    parser.add_argument(
        "--keep-duplicates",
        action="store_true",
        help=(
            "Give duplicate photos of the same page their own sheets "
            "instead of keeping only the clearest copy."
        ),
    )
    parser.add_argument(
        "--layout",
        choices=("sheets", "columns"),
        default="sheets",
        help=(
            "sheets = one clean page per source, transcription sheet then "
            "matching book sheet (default); columns = both sources side by "
            "side on one landscape page."
        ),
    )
    return parser


def _manuscript_image(store: ProjectStore, page: dict) -> Path | None:
    for candidate in (
        store.cleaned_image_path(page["id"]),
        store.processed_path(page["id"]),
        store.raw_path(page),
    ):
        if candidate.exists():
            return candidate
    return None


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    store = ProjectStore(Path(args.project))
    prior_batch_id = store.active_batch_id()
    batch_id = args.batch or prior_batch_id
    try:
        if batch_id != store.active_batch_id():
            store.select_batch(batch_id)
        return _generate(args, store, batch_id)
    finally:
        # Reference paths hang off the active batch, so the batch was
        # switched above; put the app back on the batch the user had open.
        if store.active_batch_id() != prior_batch_id:
            store.select_batch(prior_batch_id)


def _generate(args, store: ProjectStore, batch_id: str) -> int:
    batch_name = store.active_batch()["name"]

    manuscript_pages = []
    for page in store.pages(batch_id):
        status = store.layout_status(page["id"])
        state = (
            "includes your saved corrections"
            if status["corrected"]
            else "AI reading, not corrected yet"
        )
        manuscript_pages.append(
            ReviewPageSource(
                number=int(page["order"]),
                label=(
                    f"Manuscript page {page['order']} · "
                    f"{page['original_name']} · {state}"
                ),
                text=store.effective_text(page["id"]),
                image_path=_manuscript_image(store, page),
            )
        )
    if not manuscript_pages:
        print(f"Batch {batch_id} has no pages.", file=sys.stderr)
        return 2

    provenance = store.load_reference_provenance() or {}
    source_name = provenance.get("source_name", "reference document")
    reference_pages: list[ReviewPageSource] = []
    for image_path in sorted(
        store.reference_source_dir.glob("page_[0-9][0-9][0-9].png")
    ):
        number = int(image_path.stem.split("_")[1])
        text_path = image_path.with_suffix(".txt")
        reference_pages.append(
            ReviewPageSource(
                number=number,
                label=f"{source_name} · page {number}",
                text=(
                    text_path.read_text(encoding="utf-8")
                    if text_path.exists()
                    else ""
                ),
                image_path=image_path,
            )
        )

    rough_pages = [
        entry["page_number"]
        for entry in provenance.get("pages", [])
        if isinstance(entry, dict)
        and entry.get("provider") not in ACCURATE_AI_PROVIDERS
    ]
    if rough_pages:
        print(
            f"WARNING: reference pages {rough_pages} still hold offline "
            "drafts. Run scripts/mdcs_reread_reference.py --send-to-ai first "
            "for clean text.",
            file=sys.stderr,
        )

    set_aside = []
    if not args.keep_duplicates:
        manuscript_pages, set_aside = dedupe_pages(manuscript_pages)
    notes = [entry.note for entry in set_aside]

    pairs = align_pages(manuscript_pages, reference_pages)
    appendix = (
        [] if args.no_appendix else unmatched_references(pairs, reference_pages)
    )

    title = f"Page-by-page review · {batch_name}"
    exports_dir = store.batch_workspace(batch_id) / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)

    if args.layout == "sheets":
        docx_path = exports_dir / "page_review.docx"
        docx_path.write_bytes(
            paired_sheets_docx_bytes(
                pairs, title=title, appendix=appendix, notes=notes
            )
        )
    else:
        docx_path = exports_dir / "side_by_side_review.docx"
        docx_path.write_bytes(
            side_by_side_docx_bytes(pairs, title=title, appendix=appendix)
        )
    compilation_path = exports_dir / "book_compilation.docx"
    compilation_path.write_bytes(
        compilation_docx_bytes(
            pairs,
            reference_pages,
            title=f"Book compilation draft · {batch_name}",
            notes=notes,
        )
    )
    text_path = exports_dir / "page_review.txt"
    text_path.write_text(
        side_by_side_text(pairs, title=title, appendix=appendix),
        encoding="utf-8",
    )
    reference_text_path = exports_dir / "reference_full_text.txt"
    reference_text_path.write_text(store.load_reference(), encoding="utf-8")

    print(f"Batch {batch_id} ({batch_name}):")
    for entry in set_aside:
        print(f"  {entry.note}")
    for index, pair in enumerate(pairs, start=1):
        match = (
            f"reference page {pair.reference.number} "
            f"({pair.similarity:.0%} similar)"
            if pair.reference
            else "no reference page"
        )
        print(f"  sheet {index:>2}: {pair.manuscript.label} ⇄ {match}")
    if appendix:
        print(f"  appendix: {len(appendix)} unmatched reference page(s)")
    print("\nWrote:")
    for path in (docx_path, compilation_path, text_path, reference_text_path):
        print(f"  {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
