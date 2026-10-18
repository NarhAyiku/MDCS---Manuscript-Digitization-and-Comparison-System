"""Check the line measurement of one page against its reading.

For each measured block, prints the lines ``mdcs.line_geometry`` finds in
the block's box against the printed lines the reader returned (when the
reading carries them), then the page's x-height and pitch. The photograph
is prepared exactly as the reading path prepares it
(``prepare_manuscript_image`` with ``auto_straighten``), so the frame is
the one the reader's boxes refer to. Nothing is sent anywhere; no text
is printed.

Usage:
    .venv/bin/python scripts/mdcs_measure_check.py <page_id> <document.json>
        [--mask sauvola|percentile] [--no-dewarp] [--all]
        [--project manuscript_project]

``--all`` prints every combination of mask and dewarp, which is how the
default was chosen. ``document.json`` may be a stored reading
(``layout/extracted/<page>.json``, an envelope with ``document`` inside)
or a bare layout document.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from PIL import Image  # noqa: E402

from mdcs import line_geometry  # noqa: E402
from mdcs.dewarp import straighten_curvature  # noqa: E402
from mdcs.layout import LayoutDocument  # noqa: E402
from mdcs.vlm import prepare_manuscript_image  # noqa: E402


def load_document(path: Path) -> LayoutDocument:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and "document" in raw and "blocks" not in raw:
        raw = raw["document"]
    return LayoutDocument.model_validate(raw)


def page_image(project: Path, page_id: str) -> Image.Image:
    manifest = json.loads((project / "project.json").read_text(encoding="utf-8"))
    pages = manifest.get("pages", {})
    page = pages.get(page_id) if isinstance(pages, dict) else next(
        (entry for entry in pages if entry.get("id") == page_id), None
    )
    if not page:
        raise SystemExit(f"{page_id} is not in {project / 'project.json'}")
    path = project / "images" / "raw" / page["image_file"]
    prepared = prepare_manuscript_image(path, auto_straighten=True)
    image = Image.open(io.BytesIO(base64.b64decode(prepared.base64_data)))
    image.load()
    return image


def report(image: Image.Image, document: LayoutDocument, *, mask: str | None, dewarp: bool) -> None:
    started = time.perf_counter()
    geometry = line_geometry.measure_page(image, document.blocks, dewarp=dewarp, ink_mask=mask)
    elapsed = time.perf_counter() - started
    page = line_geometry._resized(image.convert("RGB"))
    _, info = straighten_curvature(page, mask=line_geometry.page_mask(page, mask))
    print(
        f"mask={line_geometry.line_mask_name(mask)} dewarp={'on' if dewarp else 'off'}"
        f"  ({elapsed:.2f}s; levelling {'applied' if info['applied'] else 'not applied'}:"
        f" {info['long_lines']} of {info['lines']} lines fitted,"
        f" displacement {info['displacement']} px, bow {info['curvature']} px)"
    )
    print(f"  {'block':24s} {'kind':16s} {'measured':>8s} {'printed':>8s}")
    agree = total = 0
    for block in document.blocks:
        if block.kind not in line_geometry.MEASURED_KINDS:
            continue
        measured = len(geometry.lines.get(block.id, [])) if geometry else 0
        printed = len(block.lines) if block.lines else None
        mark = ""
        if printed is not None:
            total += 1
            agree += measured == printed
            mark = "" if measured == printed else "  <- differs"
        print(
            f"  {block.id:24s} {block.kind:16s} {measured:8d} "
            f"{'-' if printed is None else printed:>8}{mark}"
        )
    if geometry is None:
        print("  nothing measured")
        return
    x_height = geometry.x_height * geometry.height if geometry.x_height else None
    pitch = geometry.pitch * geometry.height if geometry.pitch else None
    print(
        f"  frame {geometry.width}x{geometry.height} px;"
        f" x-height {x_height:.1f} px ({geometry.x_height})" if x_height else "  x-height: none",
        end="",
    )
    print(f"; pitch {pitch:.1f} px ({geometry.pitch})" if pitch else "; pitch: none")
    if total:
        print(f"  blocks agreeing with the printed count: {agree} of {total}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("page_id")
    parser.add_argument("document", type=Path)
    parser.add_argument("--mask", choices=list(line_geometry.LINE_MASKS), default=None)
    parser.add_argument("--no-dewarp", action="store_true")
    parser.add_argument("--all", action="store_true", help="every mask with and without dewarp")
    parser.add_argument("--project", type=Path, default=REPO / "manuscript_project")
    parser.add_argument(
        "--printed-from", type=Path, default=None,
        help="take the printed line counts from this other reading of the same page "
        "(matched by block id) when the boxes come from a reading without lines",
    )
    args = parser.parse_args(argv)

    document = load_document(args.document)
    if args.printed_from:
        printed = {block.id: block.lines for block in load_document(args.printed_from).blocks}
        document = document.model_copy(update={"blocks": [
            block.model_copy(update={"lines": printed.get(block.id, block.lines)})
            for block in document.blocks
        ]})
    image = page_image(args.project, args.page_id)
    print(f"{args.page_id}: prepared {image.width}x{image.height}; reading {args.document.name}")
    if args.all:
        for mask in line_geometry.LINE_MASKS:
            for dewarp in (False, True):
                report(image, document, mask=mask, dewarp=dewarp)
    else:
        report(image, document, mask=args.mask, dewarp=not args.no_dewarp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
