"""The browser-side uploader: bytes go to the bucket, not through Python.

Streamlit's own ``st.file_uploader`` is the thing this replaces. It is a
fine control and the wrong mechanism here: every byte a person chooses is
sent to the server, buffered in the Streamlit process, and handed to the
script as one value. A book of four hundred photographs is over a gigabyte
held in the application's memory before any work has started, which is the
constraint the whole cloud pipeline exists to remove.

So the panel below is HTML and JavaScript in an iframe. It is handed a pool
of pre-signed destinations — capabilities to write specific keys under this
book's prefix, and nothing else — and it PUTs each chosen file straight to
storage, showing real per-file progress from the browser's own upload
events. The Streamlit process is not involved and does not block.

**How the server finds out.** It doesn't, and it doesn't need to. Streamlit's
static component iframe has no supported way to send a value back, and every
workaround for that is a channel that a closed tab, a refresh, or a rerun can
lose — precisely the events a long upload invites. Instead the caller polls
the bucket. The object is the notification: it survives everything the
browser can do, and it is the only evidence that actually matters.
"""

from __future__ import annotations

import json
from typing import Any

#: Uploads in flight at once, and the ceiling the panel may raise itself to.
#:
#: Four was chosen when the panel took sixty files; at a book's worth it
#: leaves a good connection idle, because most of the time spent on a small
#: photograph is round trip rather than transfer. R2 is reached over HTTP/2,
#: which multiplexes, so the browser's old six-connections-per-host limit
#: does not apply and the useful number is higher than it once would have
#: been.
#:
#: The panel picks between these two at run time from the connection the
#: browser reports, because the right number genuinely differs: a fast line
#: wants more requests outstanding to stay busy, and a weak phone connection
#: made to run sixteen at once simply divides the same bandwidth into
#: sixteen slower, more timeout-prone uploads. Where the browser reports
#: nothing, the base figure is used unchanged.
_PARALLEL_UPLOADS = 8
_PARALLEL_UPLOADS_MAX = 16

#: How many times one file is retried before it is left for the person to
#: re-add. Over a book of several hundred files a transient failure stops
#: being unlucky and becomes near-certain, and the cost of not retrying is
#: paid by hand: finding which of 700 rows says "failed" and choosing those
#: files again. Only failures that could plausibly succeed on a second
#: attempt are retried — see ``retryable`` in the panel.
_UPLOAD_RETRIES = 3

_PANEL_TEMPLATE = """
<style>
  :root {
    color-scheme: light dark;
    --mdcs-ink: #1c1917;
    --mdcs-soft: #6b6560;
    --mdcs-line: #e3ddd5;
    --mdcs-ground: #ffffff;
    --mdcs-accent: #8a5a2b;
    --mdcs-good: #2f6f4f;
    --mdcs-bad: #a3372c;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --mdcs-ink: #f2ede6;
      --mdcs-soft: #a8a09a;
      --mdcs-line: #3b3733;
      --mdcs-ground: #1b1917;
      --mdcs-accent: #d0a06a;
    }
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: "Source Sans Pro", -apple-system, BlinkMacSystemFont,
                 "Segoe UI", sans-serif;
    color: var(--mdcs-ink);
    background: transparent;
  }
  .drop {
    border: 1.5px dashed var(--mdcs-line);
    border-radius: 12px;
    padding: 1.6rem 1.2rem;
    text-align: center;
    background: var(--mdcs-ground);
    transition: border-color .15s ease, background .15s ease;
  }
  .drop.hot { border-color: var(--mdcs-accent); }
  .drop h4 { margin: 0 0 .3rem; font-size: 1.02rem; font-weight: 600; }
  .drop p { margin: 0 0 .9rem; color: var(--mdcs-soft); font-size: .86rem; }
  button {
    font: inherit;
    font-weight: 600;
    color: var(--mdcs-ground);
    background: var(--mdcs-accent);
    border: 0;
    border-radius: 8px;
    padding: .5rem 1.1rem;
    cursor: pointer;
  }
  button[disabled] { opacity: .55; cursor: default; }
  #files { margin-top: .9rem; display: grid; gap: .35rem; }
  .row {
    display: grid;
    grid-template-columns: 1fr auto;
    gap: .5rem .8rem;
    align-items: center;
    font-size: .8rem;
  }
  .name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .state { color: var(--mdcs-soft); font-variant-numeric: tabular-nums; }
  .state.done { color: var(--mdcs-good); }
  .state.failed { color: var(--mdcs-bad); }
  .bar {
    grid-column: 1 / -1;
    height: 4px;
    border-radius: 3px;
    background: var(--mdcs-line);
    overflow: hidden;
  }
  .bar span {
    display: block;
    height: 100%;
    width: 0%;
    background: var(--mdcs-accent);
    transition: width .2s ease;
  }
  #summary { margin-top: .9rem; font-size: .86rem; color: var(--mdcs-soft); }
  #summary.done { color: var(--mdcs-good); font-weight: 600; }
</style>

<div class="drop" id="drop">
  <h4>__HEADLINE__</h4>
  <p>__SUBLINE__</p>
  <input type="file" id="picker" multiple hidden>
  <button id="choose">Choose files</button>
  <div id="files"></div>
  <div id="summary"></div>
</div>

<script id="mdcs-upload-payload" type="application/json">__PAYLOAD__</script>
<script>
(function () {
  const payload = JSON.parse(
    document.getElementById("mdcs-upload-payload").textContent
  );
  // Two encodings, one contract. `pool` sends what the slots have in
  // common once — for a book of hundreds of photographs the plain list of
  // complete URLs is most of a megabyte, and almost all of it repetition.
  const slots = payload.pool ? expand(payload.pool) : (payload.slots || []);

  function expand(pool) {
    const built = [];
    for (let index = 0; index < pool.tails.length; index += 1) {
      const query = pool.shape.slice();
      (pool.varying || []).forEach((entry) => {
        query[entry.at] = entry.name + "=" + entry.values[index];
      });
      built.push({
        url: pool.prefix + pool.tails[index] + "?" + query.join("&"),
        method: pool.method,
        headers: pool.headers,
      });
    }
    return built;
  }

  const drop = document.getElementById("drop");
  const picker = document.getElementById("picker");
  const choose = document.getElementById("choose");
  const list = document.getElementById("files");
  const summary = document.getElementById("summary");
  let running = false;

  choose.addEventListener("click", () => picker.click());
  picker.addEventListener("change", () => start(picker.files));

  ["dragenter", "dragover"].forEach((name) =>
    drop.addEventListener(name, (event) => {
      event.preventDefault();
      drop.classList.add("hot");
    })
  );
  ["dragleave", "drop"].forEach((name) =>
    drop.addEventListener(name, (event) => {
      event.preventDefault();
      drop.classList.remove("hot");
    })
  );
  drop.addEventListener("drop", (event) => {
    if (event.dataTransfer && event.dataTransfer.files.length) {
      start(event.dataTransfer.files);
    }
  });

  function row(file) {
    const wrapper = document.createElement("div");
    wrapper.className = "row";
    const name = document.createElement("div");
    name.className = "name";
    name.textContent = file.name;
    const state = document.createElement("div");
    state.className = "state";
    state.textContent = "waiting";
    const bar = document.createElement("div");
    bar.className = "bar";
    const fill = document.createElement("span");
    bar.appendChild(fill);
    wrapper.append(name, state, bar);
    list.appendChild(wrapper);
    return { state, fill };
  }

  // How many to keep in flight. The browser's own estimate of the
  // connection is used where it exists (Chrome and most Chromium browsers);
  // Safari and Firefox report nothing and get the base figure.
  function concurrency() {
    const link =
      navigator.connection ||
      navigator.mozConnection ||
      navigator.webkitConnection;
    const downlink = link && link.downlink;
    if (!downlink) return __PARALLEL__;
    if (link.saveData) return 2;
    if (downlink >= 10) return __PARALLEL_MAX__;
    if (downlink <= 1.5) return 4;
    return __PARALLEL__;
  }

  // A 403 is an expired or wrong signature and will be a 403 again; a 404 is
  // the wrong URL. Neither improves by asking twice, and retrying them would
  // only turn one clear failure into four slow ones. A dropped connection
  // (status 0), a rate limit, or a server-side error are the ones worth
  // another attempt.
  function retryable(status) {
    return status === 0 || status === 429 || status >= 500;
  }

  function pause(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  function attemptSend(file, slot, ui, attempt) {
    return new Promise((resolve) => {
      const request = new XMLHttpRequest();
      request.open(slot.method || "PUT", slot.url, true);
      Object.entries(slot.headers || {}).forEach(([key, value]) =>
        request.setRequestHeader(key, value)
      );
      const label = attempt ? " (retry " + attempt + ")" : "";
      request.upload.onprogress = (event) => {
        if (!event.lengthComputable) return;
        const percent = Math.round((event.loaded / event.total) * 100);
        ui.fill.style.width = percent + "%";
        ui.state.textContent = percent + "%" + label;
      };
      request.onload = () =>
        resolve({
          ok: request.status >= 200 && request.status < 300,
          status: request.status,
        });
      request.onerror = () => resolve({ ok: false, status: 0 });
      request.ontimeout = () => resolve({ ok: false, status: 0 });
      request.send(file);
    });
  }

  async function send(file, slot, ui) {
    for (let attempt = 0; attempt <= __RETRIES__; attempt += 1) {
      const outcome = await attemptSend(file, slot, ui, attempt);
      if (outcome.ok) {
        ui.fill.style.width = "100%";
        ui.state.textContent = "stored";
        ui.state.className = "state done";
        return true;
      }
      if (!retryable(outcome.status) || attempt === __RETRIES__) {
        ui.state.textContent = outcome.status
          ? "failed (" + outcome.status + ")"
          : "failed";
        ui.state.className = "state failed";
        return false;
      }
      // Backing off, with a little jitter so that a whole batch knocked out
      // by one blip does not return in a single synchronised wave.
      ui.state.textContent = "retrying…";
      ui.state.className = "state";
      ui.fill.style.width = "0%";
      await pause(500 * Math.pow(2, attempt) + Math.random() * 250);
    }
    return false;
  }

  async function start(fileList) {
    if (running) return;
    const chosen = Array.from(fileList || []);
    if (!chosen.length) return;

    // More files than destinations should send the ones there is room for,
    // not refuse the lot. The pool is sized for the longest book anyone is
    // expected to bring, so this is a guard rather than a workflow.
    const files = chosen.slice(0, slots.length);
    const overflow = chosen.length - files.length;

    running = true;
    choose.disabled = true;
    list.innerHTML = "";
    summary.className = "";

    const jobs = files.map((file, index) => ({
      file: file,
      slot: slots[index],
      ui: row(file),
    }));
    let stored = 0;
    let failed = 0;
    let started = 0;

    // At one row per page a book's worth of rows cannot be watched, so the
    // running count is what the summary line shows while it works.
    function tick() {
      summary.textContent =
        "Sending to storage — " + stored + " of " + jobs.length +
        " stored" + (failed ? ", " + failed + " failed" : "") +
        (started < jobs.length ? ", " + (started - stored - failed) + " in flight" : "");
    }
    tick();

    let cursor = 0;
    async function worker() {
      while (cursor < jobs.length) {
        const job = jobs[cursor++];
        started += 1;
        if (await send(job.file, job.slot, job.ui)) stored += 1;
        else failed += 1;
        tick();
      }
    }
    await Promise.all(
      Array.from({ length: Math.min(concurrency(), jobs.length) }, worker)
    );

    choose.disabled = false;
    running = false;
    const tail = overflow
      ? " This panel had room for " + slots.length + " files; add the " +
        "remaining " + overflow + " the same way."
      : "";
    if (stored === jobs.length && !overflow) {
      summary.className = "done";
      summary.textContent =
        stored + " file(s) stored. Reading starts on its own in a moment — " +
        "you can close this tab.";
    } else if (stored === jobs.length) {
      summary.className = "done";
      summary.textContent = stored + " file(s) stored." + tail;
    } else {
      summary.className = "";
      summary.textContent =
        stored + " of " + jobs.length + " file(s) stored. Choose the ones " +
        "that failed and send them again." + tail;
    }
  }
})();
</script>
"""


def panel_html(
    payload: dict[str, Any],
    *,
    headline: str = "Add the photographs or the PDF",
    subline: str = (
        "They go straight to storage from this browser — nothing waits on "
        "the server, and you can close the tab once they are stored."
    ),
) -> str:
    """Build the uploader's HTML for one set of pre-signed destinations.

    Separated from the rendering call so it can be tested without Streamlit,
    and so the payload's escaping is checked in one place: the JSON is
    embedded in a ``application/json`` block with ``<`` escaped, which is the
    one character that could otherwise close the script element early.
    """
    encoded = json.dumps(payload).replace("<", "\\u003c")
    return (
        _PANEL_TEMPLATE.replace("__PAYLOAD__", encoded)
        .replace("__PARALLEL__", str(_PARALLEL_UPLOADS))
        .replace("__PARALLEL_MAX__", str(_PARALLEL_UPLOADS_MAX))
        .replace("__RETRIES__", str(_UPLOAD_RETRIES))
        .replace("__HEADLINE__", headline)
        .replace("__SUBLINE__", subline)
    )


def render_uploader(
    payload: dict[str, Any],
    *,
    headline: str = "Add the photographs or the PDF",
    subline: str = (
        "They go straight to storage from this browser — nothing waits on "
        "the server, and you can close the tab once they are stored."
    ),
    height: int = 320,
) -> None:
    """Draw the direct-to-bucket upload panel."""
    import streamlit.components.v1 as components

    # Streamlit marks this deprecated in favour of ``st.iframe``, which takes
    # a *source* rather than markup — it cannot render an inline document, so
    # migrating means serving this panel from a URL of its own. That is a
    # real change and not a rename; until it is made, this is the supported
    # way to run a script inside a sandboxed frame.
    components.html(
        panel_html(payload, headline=headline, subline=subline),
        height=height,
        scrolling=True,
    )


__all__ = ["panel_html", "render_uploader"]
