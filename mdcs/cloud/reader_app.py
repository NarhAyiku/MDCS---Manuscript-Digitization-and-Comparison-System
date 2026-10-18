"""The in-house page reader: dots.mocr on a Modal GPU, behind vLLM.

Deploy with::

    modal deploy mdcs/cloud/reader_app.py

This is a second, separate Modal app (``mdcs-reader``), not a function of
the page-worker app in :mod:`mdcs.cloud.modal_app`. The two scale on
different clocks: a page worker is a small CPU container that waits on a
vision service, while this is a 24 GB GPU holding a 3-billion-parameter
model that takes tens of seconds to load and should then stay warm for the
next page. Keeping them apart means a reading run can fan out forty page
workers without forty GPUs, and the reader can be redeployed or switched
off without touching the pipeline.

What it serves: ``rednote-hilab/dots.mocr`` (MIT), a document-layout
reader that answers one image with one JSON list of
``{"bbox": [x1, y1, x2, y2], "category": ..., "text": ...}`` entries in
human reading order — the blocks ``mdcs.vlm`` turns into a manuscript page
(``_process_manuscript_inhouse``). The categories are those of the dots
family: Title, Section-header, Page-header, Page-footer, Text, List-item,
Caption, Footnote, Picture, Table, Formula.

What it costs (scouting notes, ``docs/SCOUT_GATE_DEWARP_INHOUSE.md`` §3):
an L4 is $0.80 per hour on Modal. At about one page a second that is
roughly $0.22 per 1,000 pages — against a few dollars per 1,000 through a
hosted vision service. The five-minute idle window below costs about $0.07
each time the reader wakes and then goes quiet. The weights (about 6 GB)
download once into the ``mdcs-hf-cache`` Volume and are read from it on
every later start, so a cold start is the model load, not the download.

The vLLM server is started once per container in ``@modal.enter`` and
asked for its health before the first page; every ``read_page`` call then
goes to the local OpenAI-compatible endpoint. A failed start fails the
container, and Modal starts another, so a page never waits on a server
that is not coming.

Nothing here reads a key or a secret: the model is public and the endpoint
is local to the container. ``HF_TOKEN`` may be added through a Modal secret
to lift Hugging Face's anonymous download limits, but is not required.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from typing import Any

import modal

APP_NAME = os.environ.get("MDCS_INHOUSE_READER_APP", "mdcs-reader").strip() or "mdcs-reader"

#: The model, as Hugging Face names it. Pinned by name; the revision it
#: resolves to is cached in the Volume on first download and reused after.
MODEL_NAME = "rednote-hilab/dots.mocr"
#: The short name vLLM answers to, so the prompt side never carries a path.
SERVED_MODEL_NAME = "dots.mocr"
#: Which image, exactly. vLLM 0.11 is the first release that serves the
#: dots family out of the box; ``add_python`` gives Modal its own
#: interpreter beside the image's, which is how Modal runs inside an image
#: it did not build.
VLLM_IMAGE = "vllm/vllm-openai:v0.11.0"
VLLM_PORT = 8000
HF_CACHE_PATH = "/root/.cache/huggingface"
#: How long to wait for vLLM to load the weights and answer /health. The
#: first start of a fresh Volume also downloads about 6 GB.
SERVER_START_TIMEOUT_SECONDS = 540
#: One page's answer, in tokens. A dense printed page is two to three
#: thousand tokens of JSON; this leaves room for a very long one and keeps
#: a runaway generation bounded.
MAX_OUTPUT_TOKENS = 16_384
#: Model input geometry, as the dots family's own preprocessing has it:
#: sides rounded to multiples of 28, the area held between the two bounds.
#: The image is resized to this frame *here* before it is sent, so the
#: boxes the model reports — which are in the frame it saw — are in the
#: frame this function reports back. (Unverified against a live model: the
#: dots.ocr parser rescales from exactly this frame, and dots.mocr is the
#: same family; if a live run shows boxes that overrun the page, the
#: rescaling is where to look.)
RESIZE_FACTOR = 28
MIN_PIXELS = 3_136
MAX_PIXELS = 11_289_600

#: The dots family's layout-and-text prompt (``prompt_layout_all_en``).
#: Changing a word here changes ``PROMPT_SHA256``, which every reading
#: records, so a reading can always be traced to the prompt that made it.
PROMPT_VERSION = "dots-mocr-v1"
PROMPT = """\
Please output the layout information from the PDF image, including each \
layout element's bbox, its category, and the corresponding text content \
within the bbox.

1. Bbox format: [x1, y1, x2, y2]

2. Layout Categories: The possible categories are ['Caption', 'Footnote', \
'Formula', 'List-item', 'Page-footer', 'Page-header', 'Picture', \
'Section-header', 'Table', 'Text', 'Title'].

3. Text Extraction & Formatting Rules:
    - Picture: For the 'Picture' category, the text field should be omitted.
    - Formula: Format its text as LaTeX.
    - Table: Format its text as HTML.
    - All Others (Text, Title, etc.): Format their text as Markdown.

4. Constraints:
    - The output text must be the original text from the image, with no \
translation.
    - All layout elements must be sorted according to human reading order.

5. Final Output: The entire output must be a single JSON object.
"""
PROMPT_SHA256 = hashlib.sha256(PROMPT.encode("utf-8")).hexdigest()

app = modal.App(APP_NAME)

image = (
    modal.Image.from_registry(VLLM_IMAGE, add_python="3.12")
    # The image's own entrypoint is ``vllm serve``; Modal needs to start its
    # worker instead, and the server is started from ``@modal.enter``.
    .entrypoint([])
    .pip_install("pillow>=10.4,<13", "pydantic>=2.9,<3")
    .env(
        {
            "HF_HOME": HF_CACHE_PATH,
            # Weights come from the Volume after the first download, so the
            # hub is only asked whether the cache is current.
            "HF_HUB_ENABLE_HF_TRANSFER": "0",
        }
    )
)

hf_cache = modal.Volume.from_name("mdcs-hf-cache", create_if_missing=True)


def _smart_resize(width: int, height: int) -> tuple[int, int]:
    """The frame the model reads the image in: sides in multiples of 28,
    area between the two bounds, aspect ratio kept."""
    factor = RESIZE_FACTOR
    h_bar = max(factor, round(height / factor) * factor)
    w_bar = max(factor, round(width / factor) * factor)
    if h_bar * w_bar > MAX_PIXELS:
        beta = math.sqrt((height * width) / MAX_PIXELS)
        h_bar = max(factor, math.floor(height / beta / factor) * factor)
        w_bar = max(factor, math.floor(width / beta / factor) * factor)
    elif h_bar * w_bar < MIN_PIXELS:
        beta = math.sqrt(MIN_PIXELS / (height * width))
        h_bar = math.ceil(height * beta / factor) * factor
        w_bar = math.ceil(width * beta / factor) * factor
    return int(w_bar), int(h_bar)


def _strip_code_fence(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        return re.sub(r"\A```[a-zA-Z]*\s*|\s*```\Z", "", text).strip()
    return text


def _blocks_from_reply(content: str) -> tuple[list[dict[str, Any]], str | None]:
    """The reply's blocks, normalised, or why they could not be read."""
    try:
        parsed = json.loads(_strip_code_fence(content))
    except (TypeError, ValueError) as exc:
        return [], f"The reader's reply was not JSON: {str(exc)[:200]}"
    if isinstance(parsed, dict):
        # The dots family answers with a list; a lone block is tolerated.
        parsed = [parsed]
    if not isinstance(parsed, list):
        return [], "The reader's reply was not a JSON list of blocks."
    blocks: list[dict[str, Any]] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        bbox = item.get("bbox")
        if not (isinstance(bbox, (list, tuple)) and len(bbox) == 4):
            continue
        try:
            x1, y1, x2, y2 = (int(round(float(value))) for value in bbox)
        except (TypeError, ValueError):
            continue
        text = item.get("text")
        blocks.append(
            {
                "bbox": [x1, y1, x2, y2],
                "category": str(item.get("category") or ""),
                "text": text if isinstance(text, str) else "",
            }
        )
    return blocks, None


@app.cls(
    image=image,
    gpu="L4",
    volumes={HF_CACHE_PATH: hf_cache},
    # Five minutes warm after the last page. A book's pages arrive one
    # after another, so the reader stays up for the whole run and goes
    # quiet soon after; the idle cost is about $0.07 a wake.
    scaledown_window=300,
    # The server start — download on a fresh Volume, then the load.
    startup_timeout=600,
    # One page is seconds; ten minutes is for a server that has wedged.
    timeout=600,
)
class DotsReader:
    """One warm vLLM server, answering pages until the window closes."""

    server: subprocess.Popen[bytes] | None = None

    @modal.enter()
    def start_server(self) -> None:
        self.server = subprocess.Popen(
            [
                "vllm",
                "serve",
                MODEL_NAME,
                "--trust-remote-code",
                "--served-model-name",
                SERVED_MODEL_NAME,
                "--host",
                "127.0.0.1",
                "--port",
                str(VLLM_PORT),
                # An L4 has 24 GB; the weights are about 6 GB in bf16, and
                # the rest is the KV cache for one long page at a time.
                "--gpu-memory-utilization",
                "0.90",
                "--max-model-len",
                "24576",
                "--limit-mm-per-prompt",
                '{"image": 1}',
            ],
            env={**os.environ, "HF_HOME": HF_CACHE_PATH},
        )
        deadline = time.monotonic() + SERVER_START_TIMEOUT_SECONDS
        health = f"http://127.0.0.1:{VLLM_PORT}/health"
        while time.monotonic() < deadline:
            if self.server.poll() is not None:
                raise RuntimeError(
                    "vLLM exited while starting "
                    f"(exit code {self.server.returncode})."
                )
            try:
                with urllib.request.urlopen(health, timeout=5) as reply:
                    if reply.status == 200:
                        break
            except (urllib.error.URLError, OSError, TimeoutError):
                pass
            time.sleep(2)
        else:
            self.server.terminate()
            raise RuntimeError(
                "vLLM did not answer /health within "
                f"{SERVER_START_TIMEOUT_SECONDS} seconds."
            )
        # The first download leaves new files in the cache; commit them so
        # the next container reads them from the Volume.
        hf_cache.commit()

    @modal.exit()
    def stop_server(self) -> None:
        if self.server is not None and self.server.poll() is None:
            self.server.terminate()
            try:
                self.server.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.server.kill()

    @modal.method()
    def read_page(self, jpeg: bytes, page_id: str) -> dict[str, Any]:
        """Read one page photograph into dots blocks.

        ``jpeg`` is the prepared page as image bytes (JPEG by convention,
        though Pillow opens whatever is sent). The reply's ``width`` and
        ``height`` are the frame the ``bbox`` values are in — the sent
        image, resized as the model resizes it — so the caller divides by
        them to get fractions of the page.
        """
        from PIL import Image

        with Image.open(io.BytesIO(jpeg)) as source:
            picture = source.convert("RGB")
        width, height = _smart_resize(*picture.size)
        if (width, height) != picture.size:
            picture = picture.resize((width, height), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        picture.save(buffer, format="JPEG", quality=95)
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")

        request = {
            "model": SERVED_MODEL_NAME,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{encoded}"
                            },
                        },
                        {"type": "text", "text": PROMPT},
                    ],
                }
            ],
            # A transcription is not to be resampled into a more fluent
            # reading of the same glyphs.
            "temperature": 0.0,
            "max_tokens": MAX_OUTPUT_TOKENS,
        }
        started = time.perf_counter()
        http_request = urllib.request.Request(
            f"http://127.0.0.1:{VLLM_PORT}/v1/chat/completions",
            data=json.dumps(request).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(http_request, timeout=540) as reply:
            payload = json.loads(reply.read().decode("utf-8"))
        generation_seconds = round(time.perf_counter() - started, 3)

        choice = (payload.get("choices") or [{}])[0]
        content = (choice.get("message") or {}).get("content") or ""
        finish_reason = choice.get("finish_reason")
        blocks, parse_error = _blocks_from_reply(content)
        usage = payload.get("usage") or {}
        return {
            "page_id": page_id,
            "blocks": blocks,
            "finish_reason": finish_reason,
            "width": width,
            "height": height,
            "model": payload.get("model") or SERVED_MODEL_NAME,
            "model_name": MODEL_NAME,
            "prompt_version": PROMPT_VERSION,
            "prompt_sha256": PROMPT_SHA256,
            "response_id": payload.get("id"),
            "parse_error": parse_error,
            "usage": {
                "input_tokens": usage.get("prompt_tokens"),
                "output_tokens": usage.get("completion_tokens"),
                "total_tokens": usage.get("total_tokens"),
                "generation_seconds": generation_seconds,
            },
        }


@app.local_entrypoint()
def main(image_path: str) -> None:
    """Read one photograph from a terminal: ``modal run reader_app.py --image-path …``."""
    from pathlib import Path

    reply = DotsReader().read_page.remote(
        Path(image_path).read_bytes(), Path(image_path).stem
    )
    print(json.dumps(reply, ensure_ascii=False, indent=2))
