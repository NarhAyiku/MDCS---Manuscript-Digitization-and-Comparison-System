"""Same pages, every Gemini: read a sample of a cloud book's pages through
each Gemini variant with MDCS's own prompt and schema, and score every
variant against the readings the book already has (gpt-5.6-terra), so the
owner's choice of Gemini (2026-10-23) lands on the variant that reads their
pages best for the least money.

Usage:
  .venv/bin/python scripts/mdcs_gemini_shootout.py run --pages 30 \
      --variants flash,flash-high,flash-minimal,lite --budget-usd 2
  .venv/bin/python scripts/mdcs_gemini_shootout.py run --pages 8 \
      --via openrouter --variants or-flash,or-lite,or-haiku,or-luna
  .venv/bin/python scripts/mdcs_gemini_shootout.py report

``run`` refuses to start when the estimated spend exceeds ``--budget-usd``;
it spends nothing until that check passes. Outputs land in
manuscript_project/evaluation/gemini_shootout/<page>/<variant>.json and the
report in .../report.md and report.json. Needs the cloud environment
(``MDCS_DATABASE_URL``, the bucket, ``GEMINI_API_KEY``) in the environment.

``--via openrouter`` (2026-10-24) points the reader's OpenAI path at
OpenRouter — ``OPENAI_BASE_URL=https://openrouter.ai/api/v1`` with
``OPENROUTER_API_KEY`` as the key — so the ``or-*`` variants, whose model is
an OpenRouter id (``vendor/model``), read the same pages through any model
OpenRouter hosts. Their cost comes from OpenRouter's own ``usage.cost`` and
the budget gate from OpenRouter's published list prices.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "manuscript_project" / "evaluation" / "gemini_shootout"
sys.path.insert(0, str(REPO))

SOURCEBOOK = "2782009f-5e36-4e76-986b-2aba356bc17e"
UNCLEAR = "⟦unclear⟧"

#: Each variant: the model, and the request options as the API names them.
#: Gemini variants (no ``provider``) go to Google directly and take their
#: options from the reader's environment. ``"provider": "openai"`` variants
#: speak the OpenAI Responses API; with ``--via openrouter`` the model is an
#: OpenRouter id, and ``reasoning_effort``/``image_detail`` are passed to the
#: reader as arguments. ``image_detail`` matters only to OpenAI's own models
#: (``low`` is a 512px thumbnail there, so the gpt variant keeps the page as
#: photographed); Gemini and Anthropic read the full image whatever it says.
VARIANTS: dict[str, dict[str, str]] = {
    "flash": {"model": "gemini-3.8-flash"},
    "flash-high": {"model": "gemini-3.8-flash", "media_resolution": "high"},
    "flash-minimal": {"model": "gemini-3.8-flash", "thinking_level": "minimal"},
    "flash-flex": {"model": "gemini-3.8-flash", "service_tier": "flex"},
    "lite": {"model": "gemini-3.5-flash-lite"},
    "lite-high": {"model": "gemini-3.5-flash-lite", "media_resolution": "high"},
    "argon": {"model": "gemini-4-argon"},
    "or-flash": {
        "provider": "openai", "model": "google/gemini-3.8-flash",
        "reasoning_effort": "low", "image_detail": "low",
    },
    "or-lite": {
        "provider": "openai", "model": "google/gemini-3.5-flash-lite",
        "reasoning_effort": "low", "image_detail": "low",
    },
    # Anthropic through OpenRouter compiles a json_schema format into a
    # strict grammar and refuses ours as too large; the schema goes in the
    # prompt instead, as the direct Claude path does (schema="prompt").
    "or-haiku": {
        "provider": "openai", "model": "anthropic/claude-haiku-5.5",
        "reasoning_effort": "low", "image_detail": "auto", "schema": "prompt",
    },
    "or-luna": {
        "provider": "openai", "model": "openai/gpt-6-luna",
        "reasoning_effort": "low", "image_detail": "original",
    },
    "or-qwen": {
        "provider": "openai", "model": "qwen/qwen3-vl-235b-a22b-instruct",
        "reasoning_effort": "low", "image_detail": "auto",
    },
}

#: The longest edge pages are sent at on the OpenAI path; the direct Gemini
#: path keeps the reader's own default.
OPENAI_PATH_MAX_LONG_EDGE = 2000
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

#: A guess of what one read costs, used only for the budget gate before any
#: request is sent: 1,120 image tokens plus the prompt in, 2,500 out, at the
#: standard rate; high resolution counts the image twice. Through OpenRouter
#: the whole request measured 10.5k input tokens on page 50 (the prompt and
#: schema are ~3.9k of it), so that path is estimated at 10,500 in.
_GUESS_INPUT = 1_120 + 1_600
_GUESS_INPUT_OPENROUTER = 10_500
_GUESS_OUTPUT = 2_500

_openrouter_prices: dict[str, tuple[float, float]] | None = None


def _openrouter_rates(model: str) -> tuple[float, float] | None:
    """Dollars per million input and output tokens from OpenRouter's public
    model list, fetched once per run; None when the model is not listed."""
    global _openrouter_prices
    if _openrouter_prices is None:
        _openrouter_prices = {}
        try:
            import urllib.request

            with urllib.request.urlopen(f"{OPENROUTER_BASE_URL}/models", timeout=30) as reply:
                listing = json.load(reply)
            for entry in listing.get("data", []):
                pricing = entry.get("pricing") or {}
                try:
                    _openrouter_prices[entry["id"]] = (
                        float(pricing.get("prompt", 0)) * 1e6,
                        float(pricing.get("completion", 0)) * 1e6,
                    )
                except (TypeError, ValueError, KeyError):
                    continue
        except Exception as exc:  # noqa: BLE001 - the gate falls back to a guess
            print(f"OpenRouter price list unavailable ({type(exc).__name__}); guessing")
    return _openrouter_prices.get(model)


def _is_openrouter(variant: dict[str, str]) -> bool:
    return variant.get("provider") == "openai" and "/" in variant["model"]


def _rates(variant: dict[str, str]) -> tuple[float, float]:
    from mdcs.cost import model_rates

    model = variant["model"]
    if _is_openrouter(variant):
        listed = _openrouter_rates(model)
        if listed:
            return listed
        # Unlisted: the known rate for the bare model name, else a price
        # high enough that the gate errs on the side of not sending.
        return model_rates(model.split("/", 1)[1]) or (2.0, 12.0)
    return model_rates(model) or (0.75, 3.75)


def _guess_cost(variant: dict[str, str]) -> float:
    rate_in, rate_out = _rates(variant)
    if _is_openrouter(variant):
        return _GUESS_INPUT_OPENROUTER * rate_in / 1e6 + _GUESS_OUTPUT * rate_out / 1e6
    image = 1_120 * (2 if variant.get("media_resolution") == "high" else 1)
    cost = (image + 1_600) * rate_in / 1e6 + _GUESS_OUTPUT * rate_out / 1e6
    if variant.get("service_tier") == "flex":
        cost /= 2
    return cost


def _cost(variant: dict[str, str], usage: dict[str, Any], *, flex: bool) -> float | None:
    # A host that bills the request itself (OpenRouter) says what it charged;
    # that figure is the cost. Otherwise the tokens are priced at the rates.
    charged = usage.get("cost")
    if isinstance(charged, (int, float)) and not isinstance(charged, bool):
        return float(charged)
    rate_in, rate_out = _rates(variant)
    inp = usage.get("input_tokens")
    out = usage.get("output_tokens")
    if not isinstance(inp, (int, float)) or not isinstance(out, (int, float)):
        return None
    cost = inp * rate_in / 1e6 + out * rate_out / 1e6
    return cost / 2 if flex else cost


def _text_of(document: Any) -> str:
    blocks = document.get("blocks") if isinstance(document, dict) else document.blocks
    parts = []
    for block in blocks:
        text = block.get("text") if isinstance(block, dict) else block.text
        parts.append(" ".join((text or "").split()))
    return "\n".join(parts)


def _emphasis_of(document: Any) -> set[tuple[str, str]]:
    blocks = document.get("blocks") if isinstance(document, dict) else document.blocks
    spans: set[tuple[str, str]] = set()
    for block in blocks:
        emphasis = block.get("emphasis") if isinstance(block, dict) else block.emphasis
        for span in emphasis or []:
            text = span.get("text") if isinstance(span, dict) else span.text
            style = span.get("style") if isinstance(span, dict) else span.style
            spans.add((" ".join((text or "").split()).lower(), str(style)))
    return spans


def _lines_of(document: Any) -> int:
    blocks = document.get("blocks") if isinstance(document, dict) else document.blocks
    total = 0
    for block in blocks:
        lines = block.get("lines") if isinstance(block, dict) else block.lines
        total += len(lines or [])
    return total


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(
                min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb))
            )
        previous = current
    return previous[-1]


def _cer(hypothesis: str, reference: str) -> float:
    reference = " ".join(reference.split())
    hypothesis = " ".join(hypothesis.split())
    if not reference:
        return 0.0 if not hypothesis else 1.0
    return _levenshtein(hypothesis, reference) / len(reference)


def _jaccard(a: set, b: set) -> float | None:
    if not a and not b:
        return None
    return len(a & b) / len(a | b)


def choose_pages(book_id: str, count: int, explicit: list[int]) -> list[dict[str, Any]]:
    """Evenly spaced pages the book has read, or the ones named."""
    from mdcs.cloud import db

    pages = [p for p in db.pages_in_order(book_id) if p.get("status") == "done"]
    if explicit:
        wanted = set(explicit)
        return [p for p in pages if int(p["page_number"]) in wanted]
    if count >= len(pages):
        return pages
    step = len(pages) / count
    return [pages[int(i * step)] for i in range(count)]


def _photograph(image_key: str) -> bytes:
    from mdcs.cloud import objects

    data = objects.get_whole(image_key)
    if data is None:
        raise RuntimeError(f"photograph missing: {image_key}")
    return data


class _SchemaInPromptClient:
    """An OpenAI client whose Responses requests carry the JSON schema in the
    system prompt rather than as ``text.format``, for hosts whose models
    refuse the schema as a grammar. Everything else passes through."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.base_url = inner.base_url
        self.responses = self

    def create(self, **request: Any) -> Any:
        text = request.pop("text", None) or {}
        schema = (text.get("format") or {}).get("schema")
        if schema and request.get("input"):
            system = dict(request["input"][0])
            system["content"] = (
                str(system.get("content", ""))
                + "\n\nReply with one JSON object only, no prose and no code "
                + "fence, conforming to this JSON schema:\n"
                + json.dumps(schema, separators=(",", ":"))
            )
            request["input"] = [system, *request["input"][1:]]
        return self._inner.responses.create(**request)


def _read_once(
    variant_name: str, variant: dict[str, str], page: dict[str, Any], photo: bytes
) -> dict[str, Any]:
    from mdcs import vlm

    suffix = Path(page["image_key"]).suffix or ".png"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as handle:
        handle.write(photo)
        path = Path(handle.name)
    provider = variant.get("provider", "gemini")
    options: dict[str, Any] = {}
    if provider == "openai":
        options = dict(
            high_accuracy=False,
            reasoning_effort=variant.get("reasoning_effort", "low"),
            image_detail=variant.get("image_detail", "original"),
            max_long_edge=OPENAI_PATH_MAX_LONG_EDGE,
            timeout_seconds=240,
        )
        if variant.get("schema") == "prompt":
            options["client"] = _SchemaInPromptClient(
                vlm.create_openai_client(secrets={}, timeout_seconds=240)
            )
    started = time.perf_counter()
    try:
        result = vlm.process_manuscript_vlm(
            path,
            page_id=f"{page['book_id']}:{page['page_number']}",
            provider=provider,
            model=variant["model"],
            secrets={},
            verify_crops=False,
            **options,
        )
        elapsed = time.perf_counter() - started
        document = result.document.model_dump(mode="json")
        return {
            "variant": variant_name,
            "provider": provider,
            "model": variant["model"],
            "page_number": page["page_number"],
            "model_returned": result.model_returned,
            "usage": dict(result.usage or {}),
            "latency_seconds": round(elapsed, 2),
            "document": document,
            "error": None,
        }
    except Exception as exc:  # noqa: BLE001 - the error is the finding
        return {
            "variant": variant_name,
            "provider": provider,
            "model": variant["model"],
            "page_number": page["page_number"],
            "usage": {},
            "latency_seconds": round(time.perf_counter() - started, 2),
            "document": None,
            "error": f"{type(exc).__name__}: {exc}"[:400],
        }
    finally:
        path.unlink(missing_ok=True)


def run(args: argparse.Namespace) -> None:
    names = [n.strip() for n in args.variants.split(",") if n.strip()]
    unknown = [n for n in names if n not in VARIANTS]
    if unknown:
        sys.exit(f"unknown variants: {unknown}; known: {sorted(VARIANTS)}")
    routed = [n for n in names if _is_openrouter(VARIANTS[n])]
    if routed and args.via != "openrouter":
        sys.exit(f"{routed} name OpenRouter models; run them with --via openrouter")
    if args.via == "openrouter":
        point_openai_path_at_openrouter()
    explicit = [int(n) for n in args.page_numbers.split(",") if n.strip()]
    pages = choose_pages(args.book, args.pages, explicit)
    if not pages:
        sys.exit("no read pages to sample")
    # Only the pages not yet read count toward the estimate, so a resumed run
    # is gated on what it will actually send.
    todo = {
        n: [p for p in pages if args.force or not (OUT / f"{int(p['page_number']):05d}" / f"{n}.json").exists()]
        for n in names
    }
    estimate = sum(_guess_cost(VARIANTS[n]) * len(todo[n]) for n in names)
    print(f"{len(pages)} pages × {len(names)} variants; estimated ${estimate:.2f} for {sum(map(len, todo.values()))} reads")
    if estimate > args.budget_usd:
        sys.exit(f"estimate ${estimate:.2f} exceeds --budget-usd {args.budget_usd}; nothing sent")
    OUT.mkdir(parents=True, exist_ok=True)
    photos = {int(p["page_number"]): _photograph(p["image_key"]) for p in pages}
    for name in names:
        variant = VARIANTS[name]
        # The options are read from the environment by the reader, so each
        # variant sets its own before its pages run, and clears the rest.
        for key, variable in (
            ("service_tier", vlm_variable("SERVICE_TIER")),
            ("media_resolution", vlm_variable("MEDIA_RESOLUTION")),
            ("thinking_level", vlm_variable("THINKING_LEVEL")),
        ):
            os.environ[variable] = variant.get(key, "")
        jobs = todo[name]
        print(f"[{name}] {variant['model']} {len(jobs)} pages to read")
        with cf.ThreadPoolExecutor(max_workers=args.workers) as pool:
            for record in pool.map(
                lambda p: _read_once(name, variant, p, photos[int(p["page_number"])]), jobs
            ):
                folder = OUT / f"{int(record['page_number']):05d}"
                folder.mkdir(exist_ok=True)
                (folder / f"{name}.json").write_text(json.dumps(record, ensure_ascii=False, indent=1))
                status = record["error"] or f"{record['latency_seconds']}s {record['usage'].get('output_tokens', '?')} out"
                print(f"  page {record['page_number']}: {status}")
    report(args)


def vlm_variable(name: str) -> str:
    from mdcs import vlm

    return getattr(vlm, f"GEMINI_{name}_VARIABLE")


def point_openai_path_at_openrouter() -> None:
    """Send the reader's OpenAI path to OpenRouter for the rest of the run.

    The OpenAI SDK reads ``OPENAI_BASE_URL`` itself; the key is OpenRouter's.
    The value of the key is never printed.
    """
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not key:
        sys.exit("--via openrouter needs OPENROUTER_API_KEY in the environment")
    os.environ["OPENAI_BASE_URL"] = OPENROUTER_BASE_URL
    os.environ["OPENAI_API_KEY"] = key
    print(f"OpenAI path pointed at {OPENROUTER_BASE_URL}")


def report(args: argparse.Namespace) -> None:
    from mdcs.cloud import db

    rows: dict[str, list[dict[str, Any]]] = {}
    terra: dict[int, dict[str, Any]] = {}
    for folder in sorted(OUT.glob("[0-9]*")):
        number = int(folder.name)
        if number not in terra:
            page = db.get_page(args.book, number)
            terra[number] = (page or {}).get("document") or {}
        for file in folder.glob("*.json"):
            record = json.loads(file.read_text())
            rows.setdefault(record["variant"], []).append(record)
    if not rows:
        sys.exit("nothing to report; run first")
    summary: dict[str, dict[str, Any]] = {}
    for name, records in sorted(rows.items()):
        variant = VARIANTS.get(name) or {
            "model": records[0].get("model", "?"),
            **({"provider": records[0]["provider"]} if records[0].get("provider") else {}),
        }
        flex = variant.get("service_tier") == "flex"
        cers, emph, lines, unclear, costs, latencies, blocks = [], [], [], [], [], [], []
        errors = 0
        for record in records:
            reference = terra.get(int(record["page_number"])) or {}
            if record["error"] or not record["document"]:
                errors += 1
                continue
            document = record["document"]
            cers.append(_cer(_text_of(document), _text_of(reference)))
            agreement = _jaccard(_emphasis_of(document), _emphasis_of(reference))
            if agreement is not None:
                emph.append(agreement)
            lines.append(_lines_of(document) - _lines_of(reference))
            blocks.append(len(document.get("blocks", [])) - len(reference.get("blocks", [])))
            unclear.append(_text_of(document).count(UNCLEAR))
            cost = _cost(variant, record["usage"], flex=flex)
            if cost is not None:
                costs.append(cost)
            if record.get("latency_seconds") is not None:
                latencies.append(record["latency_seconds"])
        done = len(cers)
        per_page = statistics.mean(costs) if costs else None
        summary[name] = {
            "model": variant["model"],
            "options": {k: v for k, v in variant.items() if k != "model"},
            "pages": done,
            "errors": errors,
            "cer_mean": round(statistics.mean(cers), 4) if cers else None,
            "cer_median": round(statistics.median(cers), 4) if cers else None,
            "cer_worst": round(max(cers), 4) if cers else None,
            "emphasis_agreement": round(statistics.mean(emph), 3) if emph else None,
            "lines_delta_mean_abs": round(statistics.mean(abs(x) for x in lines), 2) if lines else None,
            "blocks_delta_mean_abs": round(statistics.mean(abs(x) for x in blocks), 2) if blocks else None,
            "unclear_per_page": round(statistics.mean(unclear), 2) if unclear else None,
            "latency_median_s": round(statistics.median(latencies), 1) if latencies else None,
            "cost_per_page": round(per_page, 5) if per_page is not None else None,
            "cost_per_1104": round(per_page * 1104, 2) if per_page is not None else None,
        }
    ranked = sorted(
        summary.items(),
        key=lambda kv: (
            kv[1]["cer_mean"] if kv[1]["cer_mean"] is not None else 9,
            -(kv[1]["emphasis_agreement"] or 0),
            kv[1]["cost_per_page"] or 9,
        ),
    )
    lines_md = [
        "# Gemini shoot-out against the stored gpt-5.6-terra readings",
        "",
        f"Book `{args.book}`, {len(terra)} pages. CER is character error rate of the",
        "variant's block text against terra's (lower is closer to terra, not",
        "necessarily to the page); emphasis agreement is Jaccard over (text, style)",
        "spans; lines and blocks are mean absolute count differences; cost is what",
        "the host said it charged (`usage.cost`, OpenRouter) or else the returned",
        "tokens at the rates in `mdcs/cost.py` (Flex halved).",
        "",
        "| Variant | Model | Options | Pages | Errors | CER mean | CER median | CER worst | Emphasis | Lines Δ | Blocks Δ | Unclear/page | Latency s | $/page | $/1,104 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, s in ranked:
        lines_md.append(
            f"| {name} | {s['model']} | {s['options'] or ''} | {s['pages']} | {s['errors']} | "
            f"{s['cer_mean']} | {s['cer_median']} | {s['cer_worst']} | {s['emphasis_agreement']} | "
            f"{s['lines_delta_mean_abs']} | {s['blocks_delta_mean_abs']} | {s['unclear_per_page']} | "
            f"{s['latency_median_s']} | {s['cost_per_page']} | {s['cost_per_1104']} |"
        )
    lines_md += ["", f"Ranked by CER, then emphasis agreement, then cost. Winner: **{ranked[0][0]}**.", ""]
    (OUT / "report.md").write_text("\n".join(lines_md))
    (OUT / "report.json").write_text(json.dumps({"ranked": ranked}, indent=1))
    print("\n".join(lines_md))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    r.add_argument("--book", default=SOURCEBOOK)
    r.add_argument("--pages", type=int, default=30)
    r.add_argument("--page-numbers", default="", help="explicit page numbers, comma-separated")
    r.add_argument("--variants", default="flash,flash-high,flash-minimal,lite")
    r.add_argument(
        "--via", choices=("direct", "openrouter"), default="direct",
        help="openrouter: send provider=openai variants to OpenRouter with OPENROUTER_API_KEY",
    )
    r.add_argument("--budget-usd", type=float, default=2.0)
    r.add_argument("--workers", type=int, default=4)
    r.add_argument("--force", action="store_true")
    p = sub.add_parser("report")
    p.add_argument("--book", default=SOURCEBOOK)
    args = parser.parse_args()
    if args.command == "run":
        run(args)
    else:
        report(args)


if __name__ == "__main__":
    main()
