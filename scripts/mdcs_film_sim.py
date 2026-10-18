"""Simulate microfilm newspaper frames, recover the pages, read them, score.

The ten pages fetched by ``scripts/mdcs_film_sample.py`` are paired into
five synthetic two-up frames (``degrade``), each frame is taken back to two
pages (``recover``), and chosen pages are read by the AI reader in both
their clean and their recovered form and scored against the library's own
OCR (``read``). ``report`` rewrites the report from what is saved.

Usage:
  .venv/bin/python scripts/mdcs_film_sim.py degrade
  .venv/bin/python scripts/mdcs_film_sim.py recover
  .venv/bin/python scripts/mdcs_film_sim.py read --pages 3,1,7 [--variants clean,recovered]
  .venv/bin/python scripts/mdcs_film_sim.py report

Everything lands under manuscript_project/evaluation/film_sim/ (gitignored):
frames/frame-<n>/frame.png with truth.json, <page>/recovered.png,
<page>/reading-<variant>.json and .txt, recover.json, report.json, report.md.

``read`` sends page images to the configured AI provider (OpenAI by
default, key from .env); each page costs one call per variant. The pages
are public-domain Library of Congress newspapers, not manuscript material.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(1, str(REPO / "scripts"))

from dotenv import load_dotenv  # noqa: E402
from PIL import Image  # noqa: E402

from mdcs import film  # noqa: E402
from mdcs.alto_reference import Box, parse_alto  # noqa: E402
from mdcs.film_score import bag_of_words, block_scores, chunk_scores  # noqa: E402
from mdcs_film_sample import OUT, page_folders  # noqa: E402

# The environment file lives at the checkout's root; a worktree under
# .claude/worktrees/ has none of its own, so the parents are searched.
for _candidate in (REPO, *REPO.parents):
    if (_candidate / ".env").is_file():
        load_dotenv(_candidate / ".env")
        break

Image.MAX_IMAGE_PIXELS = None

FRAMES = OUT / "frames"
#: The pages paired into frames: consecutive pages of the sample.
PAIRS = [(1, 2), (3, 4), (5, 6), (7, 8), (9, 10)]
SEEDS = [11, 22, 33, 44, 55]
#: The reader is sent no more than this on the long edge, as production does.
READ_LONG_EDGE = 2000
#: Reference blocks with fewer words than this (a rule, a speck, a stray
#: numeral) are not chunks and do not take part in the geometry.
MIN_BLOCK_WORDS = 3
#: Words the reference engine was at least this sure of form the bag.
MIN_WC = 0.9


def frame_folder(number: int) -> Path:
    return FRAMES / f"frame-{number:02d}"


def page_by_number(number: int) -> Path:
    return page_folders()[number - 1]


def load_page(number: int) -> Image.Image:
    path = page_by_number(number) / "page.jpg"
    if not path.exists():
        raise SystemExit(f"{path} is missing; run scripts/mdcs_film_sample.py first")
    return Image.open(path).convert("L")


# ------------------------------------------------------------------- degrade


def degrade(args: argparse.Namespace) -> None:
    for number, ((a, b), seed) in enumerate(zip(PAIRS, SEEDS), start=1):
        folder = frame_folder(number)
        folder.mkdir(parents=True, exist_ok=True)
        page_a, page_b = load_page(a), load_page(b)
        started = time.time()
        frame = film.degrade(page_a, page_b, seed=seed)
        frame.image.save(folder / "frame.png", optimize=True)
        truth = {
            "frame": number,
            "pages": [a, b],
            "page_folders": [page_by_number(a).name, page_by_number(b).name],
            "seed": seed,
            "width": frame.image.width,
            "height": frame.image.height,
            "gutter_x": frame.gutter_x,
            "gutter_width": frame.gutter_width,
            "skew": [frame.skew_a, frame.skew_b],
            "negative": frame.negative,
            "gamma": frame.gamma,
            "blur": frame.blur,
            "boxes": frame.boxes,
            "page_sizes": [list(page_a.size), list(page_b.size)],
        }
        (folder / "truth.json").write_text(json.dumps(truth, indent=2))
        print(
            f"frame-{number:02d}: pages {a}+{b} {frame.image.width}x{frame.image.height} "
            f"gutter at {frame.gutter_x} ({frame.gutter_width} px) skew {frame.skew_a:+.2f}/{frame.skew_b:+.2f} "
            f"gamma {frame.gamma} blur {frame.blur} negative={frame.negative} "
            f"({time.time() - started:.1f}s)",
            flush=True,
        )


# ------------------------------------------------------------------- recover


def recover(args: argparse.Namespace) -> None:
    folders = sorted(FRAMES.glob("frame-*"))
    if not folders:
        raise SystemExit("no frames; run degrade first")
    frames = [(json.loads((f / "truth.json").read_text()), Image.open(f / "frame.png")) for f in folders]
    # The five frames are one reel: one density stretch for all of them.
    lo, hi = film.density_bounds([image for _, image in frames])
    print(f"reel density: 1st percentile {lo:.0f}, 99th {hi:.0f}", flush=True)
    rows = []
    for truth, image in frames:
        started = time.time()
        pages, gutter = film.recover_pages(image, density=(lo, hi))
        gutter_error = None if gutter is None else gutter - truth["gutter_x"]
        row = {
            "frame": truth["frame"],
            "gutter_found": gutter,
            "gutter_truth": truth["gutter_x"],
            "gutter_error_px": gutter_error,
            "gutter_error_share": None if gutter_error is None else round(gutter_error / truth["width"], 4),
            "pages_found": len(pages),
            "pages": [],
            "seconds": round(time.time() - started, 1),
        }
        for index, page in enumerate(pages):
            number = truth["pages"][index] if index < len(truth["pages"]) else None
            applied = truth["skew"][index] if index < len(truth["skew"]) else None
            residual = None if applied is None else round(page.skew_correction + applied, 2)
            # The library's page may itself lean a little; the recovered
            # page should come back to the clean page's own orientation,
            # so the residual is also given against what the estimator
            # reads on the clean page.
            clean_skew = film.skew_degrees(load_page(number)) if number is not None else 0.0
            entry = {
                "page": number,
                "polarity_recovered": page.inverted == truth["negative"] and not film.is_negative(page.image),
                "inverted": page.inverted,
                "skew_applied": applied,
                "skew_correction": page.skew_correction,
                "skew_residual": residual,
                "clean_page_skew": clean_skew,
                "skew_residual_vs_clean": None if residual is None else round(residual - clean_skew, 2),
                "crop": page.crop,
                "size": list(page.image.size),
                "original_size": truth["page_sizes"][index] if index < len(truth["page_sizes"]) else None,
            }
            if number is not None:
                target = page_by_number(number) / "recovered.png"
                page.image.save(target, optimize=True)
                entry["saved"] = str(target.relative_to(REPO))
            row["pages"].append(entry)
        rows.append(row)
        print(
            f"frame-{truth['frame']:02d}: gutter {gutter} vs {truth['gutter_x']} "
            f"(error {gutter_error} px); pages {len(pages)}; "
            + "; ".join(
                f"p{p['page']}: polarity {'ok' if p['polarity_recovered'] else 'WRONG'}, "
                f"skew {p['skew_applied']:+.2f} -> residual {p['skew_residual']:+.2f} (vs clean {p['skew_residual_vs_clean']:+.2f}), size {p['size']} of {p['original_size']}"
                for p in row["pages"]
            )
            + f" ({row['seconds']}s)",
            flush=True,
        )
    (OUT / "recover.json").write_text(json.dumps(rows, indent=2))


# ---------------------------------------------------------------------- read


def reference_for(folder: Path, image_size: tuple[int, int]):
    return parse_alto(folder / "page.alto.xml", image_size)


def document_text(document: dict) -> str:
    blocks = sorted(document.get("blocks", []), key=lambda b: b.get("order", 0))
    return "\n\n".join(b.get("text", "") for b in blocks if b.get("text"))


def document_boxes(document: dict) -> list[tuple[str, Box]]:
    boxes = []
    for block in document.get("blocks", []):
        box = block.get("bounding_box")
        if box:
            boxes.append((block["id"], Box(box["x"], box["y"], box["width"], box["height"])))
    return boxes


def score_document(folder: Path, document: dict, image_size: tuple[int, int]) -> dict:
    """Bag of words, chunk alignment and block geometry of one reading
    against the page's ALTO. Boxes are compared as fractions of the page
    the reader saw, which for a recovered page is the recovered crop, so
    the geometry score carries the crop's own offset."""
    alto = reference_for(folder, image_size)
    blocks = [b for b in alto.blocks if len(b.words) >= MIN_BLOCK_WORDS]
    hyp_text = document_text(document)
    bag = bag_of_words(hyp_text, [w for b in alto.blocks for w in film_words(b)])
    chunks = chunk_scores(hyp_text, [(b.id, b.text()) for b in blocks])
    width, height = image_size
    geometry = block_scores(
        document_boxes(document),
        [(b.id, b.box.as_fractions(width, height)) for b in blocks],
    )
    return {
        "bag_of_words": bag.__dict__,
        "chunks": chunks.as_dict(),
        "blocks": {k: v for k, v in geometry.as_dict().items() if k != "best_iou"},
        "hypothesis_blocks": len(document.get("blocks", [])),
        "hypothesis_words": len(hyp_text.split()),
    }


def film_words(block):
    from mdcs.alto_reference import block_words

    return list(block_words(block.words, MIN_WC))


def read_variant(folder: Path, variant: str, *, force: bool) -> dict | None:
    from mdcs.vlm import VLMError, process_manuscript_vlm

    image_path = folder / ("page.jpg" if variant == "clean" else "recovered.png")
    if not image_path.exists():
        print(f"  {variant}: no image at {image_path.name}", flush=True)
        return None
    target = folder / f"reading-{variant}.json"
    if target.exists() and not force:
        saved = json.loads(target.read_text())
        if "document" in saved:
            print(f"  {variant}: kept {target.name}", flush=True)
            return saved
        # A saved failure is retried; only a saved reading is kept.
    started = time.time()
    try:
        result = process_manuscript_vlm(
            image_path,
            page_id=f"{folder.name}-{variant}",
            high_accuracy=False,
            max_long_edge=READ_LONG_EDGE,
            auto_straighten=False,
        )
    except VLMError as error:
        record = {
            "variant": variant,
            "error": f"{type(error).__name__}: {error}"[:800],
            "latency_seconds": round(time.time() - started, 1),
        }
        target.write_text(json.dumps(record, indent=2))
        print(f"  {variant}: FAILED {record['error'][:200]}", flush=True)
        return record
    document = result.document.model_dump(mode="json")
    record = {
        "variant": variant,
        "image": image_path.name,
        "metadata": result.metadata(),
        "document": document,
        "latency_seconds": round(time.time() - started, 1),
    }
    target.write_text(json.dumps(record, indent=2))
    (folder / f"reading-{variant}.txt").write_text(document_text(document))
    print(
        f"  {variant}: {len(document['blocks'])} blocks, {len(document_text(document).split())} words, "
        f"{record['latency_seconds']}s, model {result.model_returned}",
        flush=True,
    )
    return record


def read(args: argparse.Namespace) -> None:
    numbers = [int(n) for n in args.pages.split(",")]
    variants = args.variants.split(",")
    for number in numbers:
        folder = page_by_number(number)
        print(f"{folder.name}", flush=True)
        for variant in variants:
            record = read_variant(folder, variant, force=args.force)
            if not record or "document" not in record:
                continue
            with Image.open(folder / record["image"]) as image:
                size = image.size
            scores = score_document(folder, record["document"], size)
            record["scores"] = scores
            (folder / f"reading-{variant}.json").write_text(json.dumps(record, indent=2))
            bag, chunks, blocks = scores["bag_of_words"], scores["chunks"], scores["blocks"]
            print(
                f"    bag-of-words P {bag['precision']:.3f} R {bag['recall']:.3f} F1 {bag['f1']:.3f}; "
                f"chunk P {chunks['precision']:.3f} R {chunks['recall']:.3f} F1 {chunks['f1']:.3f} "
                f"coverage {chunks['coverage']:.3f} ({chunks['chunks_found']}/{chunks['chunks_total']}); "
                f"block IoU {blocks['mean_best_iou']:.3f} matched {blocks['matched_blocks']}/{blocks['reference_blocks']} "
                f"fatal merges {blocks['fatal_merges']}",
                flush=True,
            )
    report(args)


# -------------------------------------------------------------------- report

COLUMNS = [
    ("page", "page"), ("variant", "variant"), ("model", "model"), ("blocks", "blocks"),
    ("words", "words"), ("bow_p", "BoW P"), ("bow_r", "BoW R"), ("bow_f1", "BoW F1"),
    ("chunk_p", "chunk P"), ("chunk_r", "chunk R"), ("chunk_f1", "chunk F1"),
    ("coverage", "coverage"), ("iou", "block IoU"), ("matched", "blocks ≥0.5 IoU"),
    ("fatal", "fatal merges"), ("latency", "seconds"), ("error", "error"),
]


def report(args: argparse.Namespace) -> None:
    rows = []
    for folder in page_folders():
        for path in sorted(folder.glob("reading-*.json")):
            record = json.loads(path.read_text())
            scores = record.get("scores") or {}
            bag = scores.get("bag_of_words", {})
            chunks = scores.get("chunks", {})
            blocks = scores.get("blocks", {})
            rows.append({
                "page": folder.name,
                "variant": record.get("variant", path.stem.split("-", 1)[-1]),
                "model": (record.get("metadata") or {}).get("model_returned"),
                "blocks": scores.get("hypothesis_blocks"),
                "words": scores.get("hypothesis_words"),
                "bow_p": bag.get("precision"), "bow_r": bag.get("recall"), "bow_f1": bag.get("f1"),
                "chunk_p": chunks.get("precision"), "chunk_r": chunks.get("recall"),
                "chunk_f1": chunks.get("f1"), "coverage": chunks.get("coverage"),
                "iou": blocks.get("mean_best_iou"),
                "matched": None if not blocks else f"{blocks.get('matched_blocks')}/{blocks.get('reference_blocks')}",
                "fatal": blocks.get("fatal_merges"),
                "latency": record.get("latency_seconds"),
                "error": (record.get("error") or "")[:120] or None,
            })
    recover_rows = json.loads((OUT / "recover.json").read_text()) if (OUT / "recover.json").exists() else []
    (OUT / "report.json").write_text(json.dumps({"readings": rows, "recovery": recover_rows}, indent=2))

    lines = ["# Microfilm simulation report", "", "## Recovery (synthetic two-up frames)", ""]
    if recover_rows:
        lines += ["| frame | gutter found | gutter truth | error px | pages | polarity | skew applied | residual | residual vs clean page | recovered size |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        for row in recover_rows:
            for page in row["pages"]:
                lines.append(
                    f"| {row['frame']} | {row['gutter_found']} | {row['gutter_truth']} | {row['gutter_error_px']} | "
                    f"p{page['page']} | {'ok' if page['polarity_recovered'] else 'wrong'} | {page['skew_applied']:+.2f} | "
                    f"{page['skew_residual']:+.2f} | {page.get('skew_residual_vs_clean', 0.0):+.2f} | "
                    f"{page['size'][0]}x{page['size'][1]} of {page['original_size'][0]}x{page['original_size'][1]} |"
                )
    else:
        lines.append("(no recovery run yet)")
    lines += ["", "## Readings against the library's ALTO (WC ≥ 0.9 words; blocks ≥ 3 words)", ""]
    lines.append("| " + " | ".join(label for _, label in COLUMNS) + " |")
    lines.append("|" + "---|" * len(COLUMNS))
    for row in rows:
        lines.append("| " + " | ".join("" if row.get(key) is None else str(row.get(key)) for key, _ in COLUMNS) + " |")
    (OUT / "report.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("degrade")
    sub.add_parser("recover")
    r = sub.add_parser("read")
    r.add_argument("--pages", required=True, help="page numbers, e.g. 3,1,7")
    r.add_argument("--variants", default="clean,recovered")
    r.add_argument("--force", action="store_true", help="read again even when a reading is saved")
    sub.add_parser("report")
    ns = parser.parse_args()
    {"degrade": degrade, "recover": recover, "read": read, "report": report}[ns.command](ns)
