"""Suggest plausible wording for missing or damaged main text on a page.

When a page has readable footnotes but torn, stained, or cut-off main text,
the footnotes usually quote or comment on exactly the wording that was
lost.  This module gathers every clue the project already holds — the
page's own blocks and footnotes, the pages immediately before and after,
and the matching slice of the published reference text — and asks the
configured AI service (the same OpenAI or Claude setup used for page
reading) for a plausible reconstruction.

The result is explicitly a *suggestion*: it is never written into any
saved page text.  The interface shows it beside the current reading, and
only a reviewer placing it in the editor and pressing Save Corrections
changes anything.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, Mapping

from pydantic import BaseModel, ConfigDict

from mdcs.layout import block_display_text
from mdcs.page_alignment import align_reference_to_pages
from mdcs.vlm import (
    DEFAULT_TIMEOUT_SECONDS,
    VLMConfigurationError,
    VLMIncompleteResponseError,
    VLMParseError,
    VLMRefusalError,
    VLMRequestError,
    _request_failure_reason,
    create_claude_client,
    create_openai_client,
    select_claude_vlm_model,
    select_vlm_model,
    select_vlm_provider,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from mdcs.core import ProjectStore

SUGGESTION_PROMPT_VERSION = "1"
_MAX_OUTPUT_TOKENS = 4_000
_MAX_CONTEXT_CHARACTERS = 6_000
_CLAUDE_MAX_ATTEMPTS = 3


class MissingTextProposal(BaseModel):
    """One suggested reconstruction of missing main text."""

    model_config = ConfigDict(extra="forbid")

    target_block_id: str | None = None
    #: For a passage that belongs to no existing block: the id of the block
    #: it should follow, so the editor can offer the most logical position.
    insert_after_block_id: str | None = None
    location: str
    missing_text: str
    proposed_block_text: str | None = None
    basis: Literal[
        "footnote",
        "reference_text",
        "surrounding_pages",
        "combination",
    ]
    confidence: Literal["low", "medium", "high"]
    explanation: str


class MissingTextSuggestions(BaseModel):
    """Structured response expected from the suggestion service."""

    model_config = ConfigDict(extra="forbid")

    page_has_missing_text: bool
    proposals: list[MissingTextProposal]
    summary: str


@dataclass
class SuggestionContext:
    page_id: str
    page_name: str
    block_lines: list[str] = field(default_factory=list)
    block_ids: list[str] = field(default_factory=list)
    footnotes: list[str] = field(default_factory=list)
    previous_page_text: str | None = None
    next_page_text: str | None = None
    neighbour_footnotes: list[str] = field(default_factory=list)
    reference_slice: str | None = None

    @property
    def has_footnotes(self) -> bool:
        return bool(self.footnotes)


@dataclass
class MissingTextResult:
    suggestions: MissingTextSuggestions
    provider: str
    model: str


def _clip(text: str, limit: int = _MAX_CONTEXT_CHARACTERS) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + " …"


def _page_footnotes(document: Any) -> list[str]:
    return [
        block_display_text(block).strip()
        for block in sorted(
            document.blocks, key=lambda item: (item.order, item.id)
        )
        if block.kind == "footnote" and block_display_text(block).strip()
    ]


def gather_suggestion_context(
    store: "ProjectStore",
    page_id: str,
) -> SuggestionContext:
    """Collect every stored clue about the selected page's missing text."""
    pages = store.pages()
    index = next(
        (i for i, page in enumerate(pages) if page["id"] == page_id), None
    )
    if index is None:
        raise KeyError(f"Unknown page: {page_id}")
    page = pages[index]
    document = store.effective_layout(page_id)

    context = SuggestionContext(
        page_id=page_id,
        page_name=str(page.get("original_name", page_id)),
    )
    for block in sorted(
        document.blocks, key=lambda item: (item.order, item.id)
    ):
        if block.reconstructed and not block.accepted:
            continue
        text = block_display_text(block).strip()
        damage_notes = []
        if block.needs_review and block.note:
            damage_notes.append(block.note)
        if block.verification_status in {"unclear", "cropped_or_missing"}:
            damage_notes.append(block.verification_status.replace("_", " "))
        suffix = f"  [flags: {'; '.join(damage_notes)}]" if damage_notes else ""
        context.block_lines.append(
            f"[{block.id}] ({block.kind}) {text or '(empty)'}{suffix}"
        )
        context.block_ids.append(block.id)
        if block.kind == "footnote" and text:
            context.footnotes.append(text)

    for neighbour_index, attribute in (
        (index - 1, "previous_page_text"),
        (index + 1, "next_page_text"),
    ):
        if not 0 <= neighbour_index < len(pages):
            continue
        neighbour = pages[neighbour_index]
        if not store.layout_status(neighbour["id"])["has_reading"]:
            continue
        neighbour_document = store.effective_layout(neighbour["id"])
        neighbour_text = store.effective_text(neighbour["id"]).strip()
        if neighbour_text:
            setattr(context, attribute, _clip(neighbour_text))
        context.neighbour_footnotes.extend(
            f"({neighbour.get('original_name', neighbour['id'])}) {note}"
            for note in _page_footnotes(neighbour_document)
        )

    reference_text = store.load_reference()
    if reference_text.strip():
        page_texts = [store.effective_text(item["id"]) for item in pages]
        try:
            alignments = align_reference_to_pages(
                pages, page_texts, reference_text
            )
            slice_text = alignments[index].reference_text.strip()
        except Exception:
            slice_text = ""
        if slice_text:
            context.reference_slice = _clip(slice_text)
    return context


_SUGGESTION_INSTRUCTIONS = """\
You reconstruct missing wording in digitized Ghanaian manuscripts (often
Akan/Twi, Ewe, Ga, or English with phonetic characters such as Ɔ ɔ Ɛ ɛ Ŋ ŋ).

The user shows you one manuscript page whose main text is partly missing,
damaged, or cut off, together with the clues that survive:
- the page's own text blocks, with damage flags where reading failed;
- the footnotes on this page — footnotes usually quote or comment on the
  exact wording that is missing, so treat them as the strongest clue;
- text from the pages immediately before and after;
- when available, the matching slice of the published reference edition.

Suggest what the missing main text could plausibly have been.

Rules:
1. Suggestions are ideas for a human reviewer, not recovered facts. Never
   present a guess as certain; set confidence honestly.
2. Prefer wording supported by a footnote or the reference slice. Quote or
   adapt them rather than inventing content. If the clues do not support
   any reconstruction, return no proposals and say why in the summary.
3. Preserve the manuscript's language and spelling exactly, including
   Ghanaian and phonetic characters. Do not translate or modernise.
4. When a proposal completes an existing block, set target_block_id to that
   block's id (from the square brackets) and put the block's full corrected
   text in proposed_block_text, with the reconstructed wording in place.
   Put only the reconstructed wording itself in missing_text.
5. When missing text belongs to no listed block (a whole passage lost),
   leave target_block_id null, describe where it belongs in location, and
   set insert_after_block_id to the id of the block the passage should
   follow (null only when it belongs before everything). Use the reference
   slice and the surrounding pages to pick the most logical position.
6. If the main text is actually complete, set page_has_missing_text to
   false and return an empty proposals list.
"""


def _context_message(context: SuggestionContext) -> str:
    parts = [
        f"Manuscript page: {context.page_name}",
        "Current page blocks (id, kind, text):",
        "\n".join(context.block_lines) or "(the page has no readable blocks)",
    ]
    if context.footnotes:
        parts.append(
            "Footnotes on this page:\n" + "\n".join(context.footnotes)
        )
    else:
        parts.append("Footnotes on this page: none were captured.")
    if context.neighbour_footnotes:
        parts.append(
            "Footnotes on the neighbouring pages:\n"
            + "\n".join(context.neighbour_footnotes)
        )
    if context.previous_page_text:
        parts.append(
            "Text of the previous page:\n" + context.previous_page_text
        )
    if context.next_page_text:
        parts.append("Text of the next page:\n" + context.next_page_text)
    if context.reference_slice:
        parts.append(
            "Matching slice of the published reference edition:\n"
            + context.reference_slice
        )
    else:
        parts.append("No published reference text is available for this page.")
    parts.append(
        "Suggest the missing main text following the rules you were given."
    )
    return "\n\n".join(parts)


def _validate_targets(
    suggestions: MissingTextSuggestions,
    context: SuggestionContext,
) -> MissingTextSuggestions:
    """Drop hallucinated block ids so the editor never mis-targets."""
    known = set(context.block_ids)
    proposals = []
    for proposal in suggestions.proposals:
        if proposal.target_block_id and proposal.target_block_id not in known:
            proposal = proposal.model_copy(
                update={"target_block_id": None, "proposed_block_text": None}
            )
        if (
            proposal.insert_after_block_id
            and proposal.insert_after_block_id not in known
        ):
            proposal = proposal.model_copy(
                update={"insert_after_block_id": None}
            )
        proposals.append(proposal)
    return suggestions.model_copy(update={"proposals": proposals})


def _suggest_openai(
    context: SuggestionContext,
    *,
    client: Any | None,
    api_key: str | None,
    secrets: Mapping[str, Any] | Any | None,
    model: str | None,
    timeout_seconds: float,
) -> MissingTextResult:
    requested_model = select_vlm_model(model, high_accuracy=True)
    active_client = (
        client
        if client is not None
        else create_openai_client(
            api_key=api_key,
            secrets=secrets,
            timeout_seconds=timeout_seconds,
        )
    )
    try:
        response = active_client.responses.parse(
            model=requested_model,
            reasoning={"effort": "medium"},
            store=False,
            max_output_tokens=_MAX_OUTPUT_TOKENS,
            input=[
                {"role": "system", "content": _SUGGESTION_INSTRUCTIONS},
                {"role": "user", "content": _context_message(context)},
            ],
            text_format=MissingTextSuggestions,
        )
    except Exception as exc:
        reason, batch_fatal = _request_failure_reason(exc)
        raise VLMRequestError(
            "The missing-text suggestion request failed.",
            reason=reason,
            batch_fatal=batch_fatal,
        ) from exc
    status = getattr(response, "status", None)
    if status != "completed":
        incomplete = getattr(response, "incomplete_details", None)
        reason = getattr(incomplete, "reason", None)
        raise VLMIncompleteResponseError(str(reason or status or "unknown"))
    parsed = getattr(response, "output_parsed", None)
    if parsed is None:
        raise VLMParseError(
            "The suggestion service returned no structured proposals."
        )
    return MissingTextResult(
        suggestions=_validate_targets(parsed, context),
        provider="openai",
        model=str(getattr(response, "model", None) or requested_model),
    )


def _suggest_claude(
    context: SuggestionContext,
    *,
    client: Any | None,
    api_key: str | None,
    secrets: Mapping[str, Any] | Any | None,
    model: str | None,
    timeout_seconds: float,
) -> MissingTextResult:
    requested_model = select_claude_vlm_model(model)
    active_client = (
        client
        if client is not None
        else create_claude_client(
            api_key=api_key,
            secrets=secrets,
            timeout_seconds=timeout_seconds,
        )
    )
    schema = MissingTextSuggestions.model_json_schema()
    base_task = (
        f"{_context_message(context)}\n\n"
        "Return ONLY one JSON object that validates against the JSON Schema "
        "below. Do not wrap it in markdown code fences and do not add any "
        "prose before or after it.\n\nJSON Schema:\n"
        + json.dumps(schema, ensure_ascii=False)
    )
    validation_failure: str | None = None
    for attempt in range(1, _CLAUDE_MAX_ATTEMPTS + 1):
        task_text = base_task
        if validation_failure:
            task_text = (
                f"{base_task}\n\nA previous attempt returned JSON that was "
                "rejected by the local validator with the error below. "
                "Return the corrected, complete JSON object.\n"
                f"Validator error:\n{validation_failure}"
            )
        try:
            response = active_client.messages.create(
                model=requested_model,
                max_tokens=_MAX_OUTPUT_TOKENS,
                system=_SUGGESTION_INSTRUCTIONS,
                messages=[{"role": "user", "content": task_text}],
            )
        except Exception as exc:
            reason, batch_fatal = _request_failure_reason(exc)
            raise VLMRequestError(
                "The missing-text suggestion request failed.",
                reason=reason,
                batch_fatal=batch_fatal,
            ) from exc
        stop_reason = getattr(response, "stop_reason", None)
        if stop_reason == "refusal":
            raise VLMRefusalError(
                "The suggestion service could not process this page."
            )
        if stop_reason == "max_tokens":
            raise VLMIncompleteResponseError("max_output_tokens")
        response_text = "".join(
            getattr(block, "text", "")
            for block in getattr(response, "content", None) or []
            if getattr(block, "type", None) == "text"
        ).strip()
        if response_text.startswith("```"):
            response_text = re.sub(
                r"\A```[a-zA-Z]*\s*|\s*```\Z", "", response_text
            ).strip()
        if not response_text:
            raise VLMParseError(
                "The suggestion service returned no structured proposals."
            )
        try:
            parsed = MissingTextSuggestions.model_validate_json(response_text)
        except Exception as exc:
            validation_failure = str(exc)[:1500]
            if attempt == _CLAUDE_MAX_ATTEMPTS:
                raise VLMParseError(
                    "The structured suggestions did not pass validation "
                    f"after {_CLAUDE_MAX_ATTEMPTS} attempts."
                ) from exc
            continue
        return MissingTextResult(
            suggestions=_validate_targets(parsed, context),
            provider="claude",
            model=str(getattr(response, "model", None) or requested_model),
        )
    raise VLMParseError(  # pragma: no cover - loop always returns or raises
        "The structured suggestions could not be parsed."
    )


def suggest_missing_text(
    context: SuggestionContext,
    *,
    provider: str | None = None,
    client: Any | None = None,
    api_key: str | None = None,
    secrets: Mapping[str, Any] | Any | None = None,
    model: str | None = None,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> MissingTextResult:
    """Ask the configured AI service for missing-text proposals.

    The call is text-only (no image upload) and uses the same provider,
    key, and model configuration as accurate page reading.  Errors are the
    familiar ``VLMError`` family, so callers report them exactly like a
    failed page reading.
    """
    if not context.block_lines:
        raise VLMConfigurationError(
            "The page has no saved reading yet. Read the page before asking "
            "for missing-text suggestions."
        )
    selected = select_vlm_provider(provider, secrets=secrets)
    if selected == "claude":
        return _suggest_claude(
            context,
            client=client,
            api_key=api_key,
            secrets=secrets,
            model=model,
            timeout_seconds=timeout_seconds,
        )
    return _suggest_openai(
        context,
        client=client,
        api_key=api_key,
        secrets=secrets,
        model=model,
        timeout_seconds=timeout_seconds,
    )
