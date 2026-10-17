"""Same page, every reader: send manuscript pages to OpenAI, Gemini and local
Tesseract with two prompts, store every raw output, and measure conservation
(characters, words, lines, paragraphs) plus agreement between readers.

Usage:
  .venv/bin/python scripts/mdcs_reader_probe.py run   --pages p1,p2 --openai m1,m2 --gemini g1,g2
  .venv/bin/python scripts/mdcs_reader_probe.py report

Outputs land in OUT/<page_id>/<system>__<prompt>.txt and .json; the report in
OUT/report.md and OUT/report.json.
"""
from __future__ import annotations

import argparse
import base64
import concurrent.futures as cf
import io
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "manuscript_project" / "evaluation" / "reader_probe"
PROJECT = REPO / "manuscript_project"
sys.path.insert(0, str(REPO))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(REPO / ".env")

NAIVE_PROMPT = "Transcribe this page exactly as printed."

MDCS_PLAIN_SUFFIX = """

Return only the transcription as plain text. Keep one output line per printed
line, in reading order, with a blank line between paragraphs and between
blocks (running header, heading, body, verse, footnote, page number). Wrap
text printed in italic in <i></i> and text printed in bold in <b></b>. Do not
join hyphenated line-ends; copy the hyphen and the line break as printed.
Write ⟦unclear⟧ for anything you cannot read. No commentary."""


def mdcs_prompt() -> str:
    from mdcs.vlm import EXTRACTION_INSTRUCTIONS

    return EXTRACTION_INSTRUCTIONS + MDCS_PLAIN_SUFFIX


PROMPTS = {"naive": lambda: NAIVE_PROMPT, "mdcs": mdcs_prompt}


def page_record(page_id: str) -> dict:
    project = json.loads((PROJECT / "project.json").read_text())
    for row in project["pages"]:
        if row["id"] == page_id:
            return row
    raise SystemExit(f"no page {page_id}")


def raw_image(page_id: str) -> Path:
    row = page_record(page_id)
    for folder in ("raw", "cleaned"):
        candidate = PROJECT / "images" / folder / row["image_file"]
        if candidate.exists():
            return candidate
    raise SystemExit(f"no image for {page_id}")


def jpeg_bytes(path: Path, long_edge: int = 3072) -> bytes:
    from PIL import Image, ImageOps

    image = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    scale = long_edge / max(image.size)
    if scale < 1:
        image = image.resize(
            (round(image.width * scale), round(image.height * scale)), Image.LANCZOS
        )
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=92)
    return buffer.getvalue()


def call_openai(model: str, prompt: str, image: bytes) -> tuple[str, dict]:
    from openai import OpenAI

    client = OpenAI()
    data_url = "data:image/jpeg;base64," + base64.b64encode(image).decode()
    kwargs = dict(
        model=model,
        input=[
            {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": prompt},
                    {"type": "input_image", "image_url": data_url, "detail": "high"},
                ],
            }
        ],
        max_output_tokens=16000,
    )
    if "chat-latest" not in model:
        kwargs["reasoning"] = {"effort": "medium"}
    started = time.time()
    response = client.responses.create(**kwargs)
    meta = {
        "latency_s": round(time.time() - started, 1),
        "usage": response.usage.model_dump() if response.usage else None,
        "status": getattr(response, "status", None),
        "incomplete": getattr(response, "incomplete_details", None)
        and response.incomplete_details.model_dump(),
    }
    return response.output_text, meta


def call_gemini(model: str, prompt: str, image: bytes) -> tuple[str, dict]:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    started = time.time()
    response = client.models.generate_content(
        model=model,
        contents=[types.Part.from_bytes(data=image, mime_type="image/jpeg"), prompt],
        config=types.GenerateContentConfig(temperature=0, max_output_tokens=16000),
    )
    usage = response.usage_metadata
    meta = {
        "latency_s": round(time.time() - started, 1),
        "usage": {
            "prompt_tokens": getattr(usage, "prompt_token_count", None),
            "output_tokens": getattr(usage, "candidates_token_count", None),
            "thoughts_tokens": getattr(usage, "thoughts_token_count", None),
        },
        "finish_reason": str(response.candidates[0].finish_reason)
        if response.candidates
        else None,
    }
    return response.text or "", meta


def call_tesseract(image_path: Path) -> tuple[str, dict]:
    started = time.time()
    result = subprocess.run(
        ["tesseract", str(image_path), "stdout", "--psm", "3", "-l", "eng"],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout, {
        "latency_s": round(time.time() - started, 1),
        "stderr": result.stderr[-300:],
    }


def stored_mdcs_text(page_id: str, folder: str) -> str | None:
    path = PROJECT / "layout" / folder / f"{page_id}.json"
    if not path.exists():
        return None
    document = json.loads(path.read_text())
    document = document.get("document", document)
    blocks = sorted(document.get("blocks", []), key=lambda b: b.get("order", 0))
    return "\n\n".join(b.get("text", "") for b in blocks if b.get("text"))


def save(page_id: str, system: str, prompt: str, text: str, meta: dict) -> None:
    folder = OUT / page_id
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{system}__{prompt}"
    (folder / f"{stem}.txt").write_text(text)
    (folder / f"{stem}.json").write_text(json.dumps(meta, indent=2, default=str))


def run(args: argparse.Namespace) -> None:
    pages = args.pages.split(",")
    jobs = []
    for page_id in pages:
        path = raw_image(page_id)
        image = jpeg_bytes(path)
        for prompt_name, prompt_fn in PROMPTS.items():
            prompt = prompt_fn()
            for model in filter(None, args.openai.split(",")):
                jobs.append((page_id, f"openai:{model}", prompt_name, call_openai, (model, prompt, image)))
            for model in filter(None, args.gemini.split(",")):
                jobs.append((page_id, f"gemini:{model}", prompt_name, call_gemini, (model, prompt, image)))
        jobs.append((page_id, "tesseract:5.5.3", "none", call_tesseract, (path,)))
        for folder, label in (("extracted", "mdcs-stored-extraction"), ("corrected", "mdcs-human-corrected")):
            text = stored_mdcs_text(page_id, folder)
            if text is not None:
                extraction = json.loads((PROJECT / "layout" / folder / f"{page_id}.json").read_text())
                doc = extraction.get("document", extraction)
                save(page_id, label, "schema", text, {"provider": doc.get("provider"), "model": doc.get("model")})

    def work(job):
        page_id, system, prompt_name, fn, fn_args = job
        target = OUT / page_id / f"{system}__{prompt_name}.txt"
        if target.exists() and not args.force:
            return f"skip {page_id} {system} {prompt_name}"
        try:
            text, meta = fn(*fn_args)
        except Exception as error:  # noqa: BLE001
            text, meta = "", {"error": f"{type(error).__name__}: {error}"[:600]}
        save(page_id, system, prompt_name, text, meta)
        return f"done {page_id} {system} {prompt_name} chars={len(text)} {meta.get('error','')}"

    with cf.ThreadPoolExecutor(max_workers=args.workers) as pool:
        for line in pool.map(work, jobs):
            print(line, flush=True)


# ---------------------------------------------------------------- measurement

def normalise(text: str) -> str:
    text = re.sub(r"</?[ib]>", "", text)
    text = text.replace("­", "")
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a or not b:
        return len(a or b)
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def cer(hyp: str, ref: str) -> float:
    ref_flat = re.sub(r"\s+", " ", normalise(ref))
    hyp_flat = re.sub(r"\s+", " ", normalise(hyp))
    return levenshtein(hyp_flat, ref_flat) / max(1, len(ref_flat))


def wer(hyp: str, ref: str) -> float:
    ref_words = normalise(ref).split()
    hyp_words = normalise(hyp).split()
    # word-level Levenshtein via tokens mapped to chars
    vocab = {}
    def enc(words):
        return "".join(chr(0x4E00 + vocab.setdefault(w, len(vocab))) for w in words)
    return levenshtein(enc(hyp_words), enc(ref_words)) / max(1, len(ref_words))


def stats(text: str) -> dict:
    plain = normalise(text)
    lines = [l for l in plain.splitlines() if l.strip()]
    paragraphs = [p for p in re.split(r"\n\s*\n", plain) if p.strip()]
    return {
        "chars_no_ws": len(re.sub(r"\s", "", plain)),
        "words": len(plain.split()),
        "lines": len(lines),
        "paragraphs": len(paragraphs),
        "unclear": plain.count("⟦unclear⟧") + plain.count("[unclear]"),
        "italic_spans": len(re.findall(r"<i>", text)),
        "bold_spans": len(re.findall(r"<b>", text)),
        "special_glyphs": len(re.findall(r"[ƆɔƐɛŊŋƉɖƑƒƔɣƝɲʃʒʔ]", plain)),
        "combining_marks": len(re.findall(r"[̀-ͯ]", plain)),
    }


def report(args: argparse.Namespace) -> None:
    rows = []
    for page_dir in sorted(OUT.iterdir()):
        if not page_dir.is_dir():
            continue
        outputs = {}
        for txt in sorted(page_dir.glob("*.txt")):
            meta = json.loads(txt.with_suffix(".json").read_text())
            outputs[txt.stem] = (txt.read_text(), meta)
        reference_key = next((k for k in outputs if k.startswith("mdcs-human-corrected")), None)
        for key, (text, meta) in outputs.items():
            row = {"page": page_dir.name, "system": key, **stats(text)}
            row["latency_s"] = meta.get("latency_s")
            row["error"] = meta.get("error")
            usage = meta.get("usage") or {}
            row["output_tokens"] = usage.get("output_tokens") or usage.get("candidates_token_count")
            if reference_key and key != reference_key:
                row["cer_vs_human"] = round(cer(text, outputs[reference_key][0]), 4)
                row["wer_vs_human"] = round(wer(text, outputs[reference_key][0]), 4)
            # agreement with every other model reading (not tesseract, not itself)
            others = [k for k in outputs if k != key and not k.startswith("tesseract") and outputs[k][0].strip()]
            if others and text.strip():
                row["mean_cer_vs_others"] = round(
                    sum(cer(text, outputs[o][0]) for o in others) / len(others), 4
                )
            rows.append(row)
    (OUT / "report.json").write_text(json.dumps(rows, indent=2))
    columns = ["page", "system", "chars_no_ws", "words", "lines", "paragraphs", "unclear",
               "italic_spans", "bold_spans", "special_glyphs", "combining_marks",
               "cer_vs_human", "wer_vs_human", "mean_cer_vs_others", "latency_s", "output_tokens", "error"]
    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    for row in rows:
        lines.append("| " + " | ".join("" if row.get(c) is None else str(row.get(c)) for c in columns) + " |")
    (OUT / "report.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    r.add_argument("--pages", required=True)
    r.add_argument("--openai", default="")
    r.add_argument("--gemini", default="")
    r.add_argument("--workers", type=int, default=6)
    r.add_argument("--force", action="store_true")
    sub.add_parser("report")
    ns = parser.parse_args()
    {"run": run, "report": report}[ns.command](ns)
