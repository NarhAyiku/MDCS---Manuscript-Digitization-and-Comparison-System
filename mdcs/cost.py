"""What a reading run will cost and how long it will take.

Reading a whole book — three hundred pages, or a thousand — is the largest
bill and the longest wait MDCS ever asks for, and both were previously
invisible until the money was already spent. This module turns the project's own history into an estimate that
can be shown *before* the run starts and tracked *while* it runs.

Two deliberate constraints:

- **Measured, not guessed.** The per-page token figures come from readings
  this project actually saved. When a model has never been used here, the
  estimate says so instead of inventing a number.
- **A range, not a point.** Output length is the dominant cost driver and it
  is not knowable in advance — a dense page of footnotes costs several times
  a chapter opener. Every estimate is reported low-typical-high.

Rates are per million tokens and are configurable, because a published price
is a fact about a vendor on a date, not a fact about this code. Set
``MDCS_MODEL_RATES`` to override, e.g.::

    MDCS_MODEL_RATES=gpt-5.6-terra:2/12,gpt-5.6-sol:5/30

This module never calls a provider and never imports Streamlit.
"""

from __future__ import annotations

import json
import os
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

#: Published rates in US dollars per million tokens, as recorded for this
#: project. These are defaults, not authority: a vendor can change a price
#: without changing this file, so the UI labels them with their date and
#: ``MDCS_MODEL_RATES`` overrides them without a code change.
RATES_RECORDED_ON = "2026-10-23"
DEFAULT_MODEL_RATES: dict[str, tuple[float, float]] = {
    # model: (input $/M tokens, output $/M tokens); the OpenAI rows were
    # confirmed on platform.openai.com/docs/pricing and the Gemini rows on
    # ai.google.dev/gemini-api/docs/pricing on 2026-10-23 (standard tier;
    # Flex and Batch are half; 3.8 Flash doubles on 2027-01-01).
    "gpt-5.6-terra": (2.0, 12.0),
    "gpt-5.6-sol": (5.0, 30.0),
    "gemini-3.8-flash": (0.75, 3.75),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-4-argon": (2.0, 10.0),
    # Through OpenRouter (openrouter.ai/api/v1/models, 2026-10-24): the ids
    # carry the vendor prefix; Luna is the reader the shoot-out of that day
    # chose (BUILD_STATUS step 69).
    "openai/gpt-6-luna": (0.10, 0.50),
    "google/gemini-3.8-flash": (0.825, 4.125),
    "google/gemini-3.5-flash-lite": (0.30, 2.50),
    "anthropic/claude-haiku-5.5": (0.10, 0.50),
}

#: Fallback per-page token shape, used only when this project has no saved
#: readings for the model yet. Taken from the median of the 523 gpt-5.6-terra
#: page readings in the pilot project on 2026-08-29.
FALLBACK_INPUT_TOKENS = 5_900
FALLBACK_OUTPUT_TOKENS = 2_100

#: What one page costs to read again under the current reader, in US dollars,
#: as a flat figure for the cloud book page's "read those pages again" offer
#: (EL-185). Measured on 2026-10-24: Gemini 3.8 Flash through OpenRouter came
#: to 1.7 cents a page over the sourcebook's 828-page re-read; Google direct,
#: with its fixed image tokens, about 0.9 cents. The dearer route is quoted,
#: so the figure shown is the most the re-read should cost, not the least.
#: It is a quote, not a meter: the bill is whatever the provider charges.
REREAD_USD_PER_PAGE = 0.017


def reread_estimate_usd(pages: int) -> float:
    """What re-reading ``pages`` pages should cost, at the quoted rate."""
    return max(0, int(pages)) * REREAD_USD_PER_PAGE


def format_usd(amount: float) -> str:
    """``$0.37``, ``$14.08``: dollars and cents, never more precision."""
    return f"${amount:,.2f}"


#: How far a page can stray from the typical page, as a multiplier on the
#: typical cost. Derived from the spread between the 10th and 90th percentile
#: of the same measured sample.
LOW_MULTIPLIER = 0.75
HIGH_MULTIPLIER = 1.6

#: Measured wall-clock seconds per page, end to end, including image
#: preparation and the service round trip, at the stated worker count. From
#: the pilot project's own completed runs (see ``docs/BUILD_STATUS.md``).
MEASURED_SECONDS_PER_PAGE = {
    1: 15.4,
    4: 8.0,
    6: 5.7,
}
#: A run never sustains its best rate: retries, rate-limit pauses, and the
#: occasional slow page stretch it. The high end of every time estimate.
TIME_HIGH_MULTIPLIER = 1.8


@dataclass(frozen=True)
class TokenShape:
    """The typical token cost of one page, and where the number came from."""

    input_tokens: float
    output_tokens: float
    sample_size: int
    source: str  # "measured" | "default"


@dataclass(frozen=True)
class RunEstimate:
    """What one reading run is expected to cost and how long it will take."""

    pages: int
    model: str
    token_shape: TokenShape
    rates: tuple[float, float] | None
    low_cost: float | None
    typical_cost: float | None
    high_cost: float | None
    low_seconds: float
    typical_seconds: float
    high_seconds: float
    workers: int

    @property
    def has_cost(self) -> bool:
        """False when no rate is known for this model, so no price is shown."""
        return self.typical_cost is not None

    @property
    def cost_per_page(self) -> float | None:
        if self.typical_cost is None or not self.pages:
            return None
        return self.typical_cost / self.pages


def parse_rate_overrides(raw: str | None) -> dict[str, tuple[float, float]]:
    """Read ``model:input/output`` pairs from a configuration string.

    A malformed entry is skipped rather than raising: a typo in an optional
    price hint must never stop a reading run.
    """
    rates: dict[str, tuple[float, float]] = {}
    for entry in (raw or "").split(","):
        entry = entry.strip()
        if not entry or ":" not in entry:
            continue
        model, _, prices = entry.partition(":")
        input_price, _, output_price = prices.partition("/")
        try:
            rates[model.strip()] = (float(input_price), float(output_price))
        except ValueError:
            continue
    return rates


def model_rates(model: str) -> tuple[float, float] | None:
    """Dollars per million input and output tokens, or None if unknown."""
    overrides = parse_rate_overrides(os.environ.get("MDCS_MODEL_RATES"))
    if model in overrides:
        return overrides[model]
    return DEFAULT_MODEL_RATES.get(model)


def _usage_records(document: Any) -> Iterable[tuple[str, int, int]]:
    """Yield ``(model, input_tokens, output_tokens)`` found anywhere within.

    Saved artifacts nest the request metadata differently depending on which
    provider and which version wrote them, so the whole structure is walked
    rather than assuming one path.
    """
    stack: list[Any] = [document]
    while stack:
        node = stack.pop()
        if isinstance(node, Mapping):
            usage = node.get("usage")
            model = (
                node.get("model_returned")
                or node.get("model_requested")
                or node.get("model")
            )
            if isinstance(usage, Mapping) and isinstance(model, str):
                input_tokens = usage.get("input_tokens") or usage.get(
                    "prompt_tokens"
                )
                output_tokens = usage.get("output_tokens") or usage.get(
                    "completion_tokens"
                )
                if isinstance(input_tokens, int) and isinstance(
                    output_tokens, int
                ):
                    yield model, input_tokens, output_tokens
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)


def measure_token_shape(
    project_root: Path | str,
    model: str,
    *,
    limit: int = 150,
    page_ids: Iterable[str] | None = None,
) -> TokenShape:
    """Measure this project's own per-page token use for one model.

    Reads the saved reading artifacts. Returns the documented fallback when
    the model has no history here, so a first run still gets an estimate —
    labelled as a default rather than as a measurement.
    """
    root = Path(project_root)
    inputs: list[int] = []
    outputs: list[int] = []
    # The most recently written readings first: they reflect the model and
    # settings in use now, and reading every artifact on a large project
    # would cost more than the estimate is worth.
    selected_page_ids = (
        {str(page_id) for page_id in page_ids}
        if page_ids is not None
        else None
    )
    candidates = (
        [
            root / "layout" / "extracted" / f"{page_id}.json"
            for page_id in selected_page_ids
        ]
        if selected_page_ids is not None
        else list((root / "layout" / "extracted").glob("*.json"))
    )
    artifacts = sorted(
        (path for path in candidates if path.exists()),
        key=lambda item: item.stat().st_mtime if item.exists() else 0.0,
        reverse=True,
    )[:limit]
    for path in artifacts:
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for found_model, input_tokens, output_tokens in _usage_records(
            document
        ):
            if found_model == model:
                inputs.append(input_tokens)
                outputs.append(output_tokens)
    if not inputs:
        return TokenShape(
            input_tokens=FALLBACK_INPUT_TOKENS,
            output_tokens=FALLBACK_OUTPUT_TOKENS,
            sample_size=0,
            source="default",
        )
    return TokenShape(
        input_tokens=statistics.median(inputs),
        output_tokens=statistics.median(outputs),
        sample_size=len(inputs),
        source="measured",
    )


def seconds_per_page(workers: int) -> float:
    """Measured wall-clock seconds per page at a given worker count."""
    workers = max(1, int(workers))
    if workers in MEASURED_SECONDS_PER_PAGE:
        return MEASURED_SECONDS_PER_PAGE[workers]
    # Between and beyond the measured points, scale the single-worker figure
    # sub-linearly: doubling the workers does not halve the wall clock.
    single = MEASURED_SECONDS_PER_PAGE[1]
    return max(single / (workers**0.85), 1.0)


def estimate_run(
    pages: int,
    *,
    model: str,
    project_root: Path | str | None = None,
    workers: int = 6,
    token_shape: TokenShape | None = None,
) -> RunEstimate:
    """Estimate the cost and duration of reading ``pages`` pages.

    ``token_shape`` may be supplied directly; otherwise it is measured from
    the project's own saved readings.
    """
    pages = max(0, int(pages))
    if token_shape is None:
        token_shape = (
            measure_token_shape(project_root, model)
            if project_root is not None
            else TokenShape(
                FALLBACK_INPUT_TOKENS, FALLBACK_OUTPUT_TOKENS, 0, "default"
            )
        )

    rates = model_rates(model)
    typical_cost: float | None = None
    if rates is not None:
        input_rate, output_rate = rates
        per_page = (
            token_shape.input_tokens * input_rate
            + token_shape.output_tokens * output_rate
        ) / 1_000_000
        typical_cost = per_page * pages

    per_page_seconds = seconds_per_page(workers)
    typical_seconds = per_page_seconds * pages

    return RunEstimate(
        pages=pages,
        model=model,
        token_shape=token_shape,
        rates=rates,
        low_cost=None if typical_cost is None else typical_cost * LOW_MULTIPLIER,
        typical_cost=typical_cost,
        high_cost=(
            None if typical_cost is None else typical_cost * HIGH_MULTIPLIER
        ),
        low_seconds=typical_seconds,
        typical_seconds=typical_seconds * 1.15,
        high_seconds=typical_seconds * TIME_HIGH_MULTIPLIER,
        workers=workers,
    )


def format_duration(seconds: float) -> str:
    """A duration a person can act on: minutes, or hours and minutes."""
    seconds = max(0.0, float(seconds))
    if seconds < 90:
        return f"{seconds:.0f} seconds"
    minutes = seconds / 60
    if minutes < 90:
        return f"{minutes:.0f} minutes"
    hours = int(minutes // 60)
    remainder = int(round(minutes - hours * 60))
    if remainder == 0:
        return f"{hours} hour{'s' if hours != 1 else ''}"
    return f"{hours} hour{'s' if hours != 1 else ''} {remainder} minutes"


def format_cost_range(estimate: RunEstimate) -> str:
    """The money line shown beside the start button."""
    if not estimate.has_cost:
        return (
            f"No price is recorded for {estimate.model}, so this run cannot "
            "be costed here. Check the balance on the service's own billing "
            "page before starting."
        )
    return (
        f"about ${estimate.typical_cost:,.2f} "
        f"(${estimate.low_cost:,.2f} – ${estimate.high_cost:,.2f})"
    )


def format_time_range(estimate: RunEstimate) -> str:
    """The waiting line shown beside the start button."""
    return (
        f"about {format_duration(estimate.typical_seconds)} "
        f"({format_duration(estimate.low_seconds)} – "
        f"{format_duration(estimate.high_seconds)})"
    )
