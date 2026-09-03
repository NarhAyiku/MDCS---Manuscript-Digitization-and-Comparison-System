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

**How the server finds out.** Not through Streamlit. The static component
iframe has no supported way to send a value back, and every workaround for
that is a channel that a closed tab, a refresh, or a rerun can lose —
precisely the events a long upload invites. The caller polls the bucket
instead. The object is the notification: it survives everything the browser
can do, and it is the only evidence that actually matters.

**What the objects cannot say, and now do.** For a long time the bucket was
the *only* channel, which meant one question had no answer in it: is this
upload still going, or is that everything? The server guessed from how long
it had been since a file last landed, and on a 700-photograph book it
guessed wrong — a forty-second stall was read as the end of the upload, the
book was planned from the 45 files that had arrived, and the 37 already
stored behind them were never looked at again (EL-097). So the panel now
writes two more objects, to a control prefix of their own: ``active``,
rewritten every few seconds for as long as it is sending, and ``done``,
written once when it stops. They travel by the same durable route as the
pages and are subject to the same rule — an object that is not there means
nothing is claimed, and the server falls back to the timer.

**One panel, many sends.** The slot a file is written to becomes its page
number, so the panel keeps its place in the pool across every send it makes
rather than beginning again at the first destination. A person whose upload
partly failed is told to choose those files again, and before this the
second attempt landed on slots 0, 1, 2 — over the opening pages of the book
they had just sent, silently, because writing over a key that already exists
is a successful PUT.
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

#: How often the panel rewrites its "still uploading" marker when the
#: payload does not carry a figure of its own. The server's matching
#: constant is ``ingest.UPLOAD_HEARTBEAT_SECONDS``; the payload normally
#: carries that value so the two cannot drift.
_HEARTBEAT_SECONDS = 10

#: How long one transfer may go without moving before it is abandoned and
#: sent again. A request on a connection that has died does not fail; it
#: waits, for as long as the browser is prepared to wait, which is minutes.
#: Four such requests — one per worker on a slow line — are the whole
#: upload stopped in its tracks, at 100%, 95%, 13% and 83%, with nothing
#: else able to start (EL-110). Progress events are the pulse: a live
#: transfer delivers one every few hundred milliseconds at any line speed,
#: so a file that has not moved in this long is on a dead socket.
_STALL_SECONDS = 60

#: How often, while the connection is down, the panel asks whether it is
#: back. The question is a marker write — the smallest request there is, to
#: the same host, and one the server wants anyway.
_LINK_POLL_SECONDS = 15

#: How long the panel waits for a lost connection before the files waiting
#: on it are given up on and listed for the person to choose again. The
#: outage that cost a book lasted twelve minutes; this is comfortably past
#: it, and a file given up on keeps its numbered place for the retry.
_OUTAGE_WAIT_SECONDS = 1800

#: How long a marker write may take before it is treated as lost. A marker
#: is a few dozen bytes; one that has not landed in this long is on a
#: connection that has gone, and the heartbeat after it must not queue up
#: behind it.
_MARK_TIMEOUT_SECONDS = 20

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
  #overall { margin-top: .9rem; display: none; }
  #overall.on { display: block; }
  #count {
    font-size: 1.5rem;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    letter-spacing: -.01em;
  }
  #of { font-size: .86rem; color: var(--mdcs-soft); font-weight: 400; }
  #whole {
    height: 8px;
    border-radius: 4px;
    background: var(--mdcs-line);
    overflow: hidden;
    margin: .5rem 0 .2rem;
  }
  #whole span {
    display: block;
    height: 100%;
    width: 0%;
    background: var(--mdcs-accent);
    transition: width .25s ease;
  }
  #left { font-size: .8rem; color: var(--mdcs-soft); }
  .heading {
    margin: .9rem 0 .25rem;
    font-size: .74rem;
    text-transform: uppercase;
    letter-spacing: .06em;
    color: var(--mdcs-soft);
  }
  #failed { color: var(--mdcs-bad); font-size: .8rem; }
  #failed div { overflow: hidden; text-overflow: ellipsis; }
</style>

<div class="drop" id="drop">
  <h4>__HEADLINE__</h4>
  <p>__SUBLINE__</p>
  <input type="file" id="picker" multiple hidden>
  <button id="choose">Choose files</button>
  <div id="overall">
    <div><span id="count">0</span><span id="of"></span></div>
    <div id="whole"><span id="wholefill"></span></div>
    <div id="left"></div>
    <div class="heading" id="sendingLabel" hidden>Sending now</div>
    <div id="files"></div>
    <div class="heading" id="failedLabel" hidden>Could not be sent</div>
    <div id="failed"></div>
  </div>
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
  const failedList = document.getElementById("failed");
  const summary = document.getElementById("summary");
  const overall = document.getElementById("overall");
  const countEl = document.getElementById("count");
  const ofEl = document.getElementById("of");
  const wholeFill = document.getElementById("wholefill");
  const leftEl = document.getElementById("left");
  const sendingLabel = document.getElementById("sendingLabel");
  const failedLabel = document.getElementById("failedLabel");
  let running = false;
  // Which destination the next *new* file gets, across every send this panel
  // makes. Failed files are different: their original destination is kept in
  // retrySlots, because appending a failed page to the end changes the book's
  // order just as surely as overwriting its opening page does (EL-109).
  let nextSlot = 0;
  let visitExpected = 0;
  const storedSlots = new Set();
  const failedSlots = new Set();
  const retrySlots = [];

  function fileIdentity(file) {
    return [file.name || "", file.size || 0, file.lastModified || 0].join("|");
  }

  // The return channel. Everything the server needs to know about this
  // upload is written to two objects in the bucket: `active`, rewritten
  // every few seconds for as long as this panel is sending, and `done`,
  // written once when it stops. Before this existed the server had to
  // guess from how long it had been since a file last landed, and a
  // forty-second stall in the middle of a 700-file upload was read as the
  // end of it — the book was planned from the 45 files that had arrived
  // and the rest were never looked at again.
  const control = payload.control || null;
  let heartbeat = null;
  // "Finish this upload": the book already holds part of the set. A file's
  // place is its position in the sorted set — the same arithmetic the
  // first visit used — so the set has to be the same one, which is checked
  // by count and, where the browser reports sizes, by size against what is
  // stored; and the places already stored are skipped, not sent twice.
  const fill = !!payload.fill;
  const storedSizes = payload.stored || {};
  const fillExpected = Number(payload.expected || 0);
  // One marker write at a time. On a dead connection each one waits out
  // its timeout, and a heartbeat that fired every ten seconds regardless
  // would stack them up to be released all at once when the line returns.
  let marking = false;
  // A single wait shared by every worker: when the connection goes, every
  // file in flight fails within seconds of the others, and one poll for
  // the line's return is enough for all of them.
  let linkWait = null;
  let outageNote = "";

  const collator = new Intl.Collator(undefined, {
    numeric: true,
    sensitivity: "base",
  });

  function mark(which, body) {
    if (!control || !control[which]) return Promise.resolve(false);
    const slot = control[which];
    return new Promise((resolve) => {
      const request = new XMLHttpRequest();
      request.open(slot.method || "PUT", slot.url, true);
      Object.entries(slot.headers || {}).forEach(([key, value]) =>
        request.setRequestHeader(key, value)
      );
      request.timeout = __MARK_TIMEOUT__ * 1000;
      request.onload = () => resolve(request.status < 300);
      request.onerror = () => resolve(false);
      request.ontimeout = () => resolve(false);
      request.send(JSON.stringify(body));
    });
  }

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

  // A row per file does not survive a book. Seven hundred rows, each with
  // its own progress bar being written to on every XHR progress event, is
  // a grid the browser re-lays-out continuously — and this is the same
  // main thread the uploads are driven from, so the display competes with
  // the work it is describing. Rows are therefore made when a file starts
  // and removed when it finishes: what is on screen is what is in flight,
  // which is a dozen at most, plus the failures worth naming.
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
    sendingLabel.hidden = false;
    return {
      state: state,
      fill: fill,
      close: function () {
        wrapper.remove();
        if (!list.children.length) sendingLabel.hidden = true;
      },
    };
  }

  function noteFailure(file, why) {
    const line = document.createElement("div");
    line.textContent = file.name + " — " + why;
    failedList.appendChild(line);
    failedLabel.hidden = false;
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

      // A request on a connection that has died does not fail, it waits —
      // for as long as the browser cares to, which is minutes — and with
      // one such request per worker the whole upload stands still. The
      // progress events are the pulse: a transfer that has not moved in
      // __STALL__ seconds is abandoned here and sent again, rather than
      // left at 95% for the rest of the evening.
      const stallMs = __STALL__ * 1000;
      let moved = Date.now();
      let settled = false;
      const watchdog = setInterval(() => {
        if (Date.now() - moved < stallMs) return;
        settle({ ok: false, status: 0, stalled: true });
        if (request.abort) request.abort();
      }, Math.max(10, Math.min(1000, stallMs / 2)));
      function settle(outcome) {
        if (settled) return;
        settled = true;
        clearInterval(watchdog);
        resolve(outcome);
      }

      request.upload.onprogress = (event) => {
        moved = Date.now();
        if (!event.lengthComputable) return;
        const percent = Math.round((event.loaded / event.total) * 100);
        ui.fill.style.width = percent + "%";
        ui.state.textContent = percent + "%" + label;
      };
      request.onload = () =>
        settle({
          ok: request.status >= 200 && request.status < 300,
          status: request.status,
        });
      request.onerror = () => settle({ ok: false, status: 0 });
      request.ontimeout = () => settle({ ok: false, status: 0 });
      request.onabort = () => settle({ ok: false, status: 0, stalled: true });
      request.send(file);
    });
  }

  // Whether requests are getting through at all. The marker write is the
  // probe: the smallest request there is, to the same host, and one the
  // server wants anyway — a heartbeat that lands the moment the line is
  // back is what tells it the upload is live again. An older payload with
  // no markers falls back to what the browser itself believes.
  function linkIsUp(pulse) {
    if (!control) return Promise.resolve(navigator.onLine !== false);
    return mark("active", pulse());
  }

  // Wait for a lost connection to return, for at most __OUTAGE_WAIT__
  // seconds. Every worker that fails while the line is down shares this
  // one wait, so four files failing together ask once, not four times.
  function waitForLink(ui, pulse) {
    if (ui) ui.state.textContent = "connection lost · waiting for it to return";
    if (!linkWait) {
      linkWait = (async () => {
        const began = Date.now();
        outageNote = " · connection lost, waiting for it to return";
        try {
          while (Date.now() - began < __OUTAGE_WAIT__ * 1000) {
            await pause(__LINK_POLL__ * 1000);
            if (await linkIsUp(pulse)) return true;
          }
          return false;
        } finally {
          outageNote = "";
          linkWait = null;
        }
      })();
    }
    return linkWait;
  }

  async function send(file, slot, ui, pulse) {
    let attempt = 0;
    for (;;) {
      const outcome = await attemptSend(file, slot, ui, attempt);
      if (outcome.ok) {
        ui.close();
        return true;
      }
      if (!retryable(outcome.status)) {
        ui.close();
        noteFailure(file, "the storage service answered " + outcome.status);
        return false;
      }
      // No status at all is what a dead connection looks like — and also
      // what a refused request looks like. Ask which, because they are
      // worth different things: a refusal is worth three more attempts, an
      // outage is worth waiting out, and spending the three attempts on an
      // outage is how a 731-file upload came to hold 52 files.
      if (outcome.status === 0 && !(await linkIsUp(pulse))) {
        if (await waitForLink(ui, pulse)) continue;
        ui.close();
        noteFailure(
          file,
          "the connection was lost and did not come back within " +
            Math.round(__OUTAGE_WAIT__ / 60) + " minutes"
        );
        return false;
      }
      attempt += 1;
      if (attempt > __RETRIES__) {
        ui.close();
        noteFailure(
          file,
          outcome.stalled
            ? "the transfer kept stopping part-way"
            : outcome.status
              ? "the storage service answered " + outcome.status
              : "the connection dropped"
        );
        return false;
      }
      // Backing off, with a little jitter so that a whole batch knocked out
      // by one blip does not return in a single synchronised wave.
      ui.state.textContent = "retrying…";
      ui.state.className = "state";
      ui.fill.style.width = "0%";
      await pause(500 * Math.pow(2, attempt - 1) + Math.random() * 250);
    }
  }

  async function start(fileList) {
    if (running) return;
    const chosen = Array.from(fileList || []);
    if (!chosen.length) return;

    // Page order is decided here and nowhere else: the slot a file is sent
    // to becomes its page number. A file picker does not promise an order,
    // and a drag-and-drop does not even have one, so the names are what the
    // book is ordered by — with numeric collation, or page 10 sorts before
    // page 2 and a 700-page book is bound in the wrong order.
    chosen.sort((left, right) =>
      collator.compare(left.name || "", right.name || "")
    );

    // A re-selected failure returns to the exact numbered slot it was first
    // assigned. Every other file advances the cursor. This keeps both safety
    // promises at once: a second batch cannot overwrite the opening pages,
    // and a retry cannot be appended at the end of the book.
    const jobs = [];
    let overflow = 0;
    let alreadyStored = 0;
    if (fill) {
      if (fillExpected && chosen.length !== fillExpected) {
        summary.className = "";
        summary.textContent =
          "You chose " + chosen.length + " file(s), but this book was " +
          "started with " + fillExpected + ". Choose the same full set " +
          "again, first to last, so each file returns to its own place — " +
          "the ones already stored are not sent twice.";
        return;
      }
      for (let index = 0; index < chosen.length; index += 1) {
        const file = chosen[index];
        const size = storedSizes[index];
        if (
          size !== undefined &&
          typeof file.size === "number" &&
          Number(size) !== file.size
        ) {
          summary.className = "";
          summary.textContent =
            "This is not the set this book was started with: place " +
            (index + 1) + " already holds a file of a different size from " +
            file.name + ". Choose the same files as before, or start a " +
            "new book.";
          return;
        }
      }
      chosen.forEach((file, index) => {
        if (storedSizes[index] !== undefined) {
          storedSlots.add(index);
          alreadyStored += 1;
          return;
        }
        if (index >= slots.length) {
          overflow += 1;
          return;
        }
        jobs.push({ file: file, slotIndex: index });
      });
      visitExpected = chosen.length;
      nextSlot = Math.max(nextSlot, chosen.length);
      if (!jobs.length) {
        summary.className = "done";
        summary.textContent =
          "All " + chosen.length + " of these files are already in " +
          "storage; nothing to send. The pages are read on their own.";
        await mark("done", {
          expected: chosen.length + overflow,
          stored: storedSlots.size,
          failed: failedSlots.size,
          at: new Date().toISOString(),
        });
        return;
      }
    } else {
      chosen.forEach((file) => {
        const identity = fileIdentity(file);
        const retryAt = retrySlots.findIndex(
          (entry) => entry.identity === identity
        );
        if (retryAt >= 0) {
          const retry = retrySlots.splice(retryAt, 1)[0];
          jobs.push({ file: file, slotIndex: retry.slotIndex });
          return;
        }
        if (nextSlot >= slots.length) {
          overflow += 1;
          return;
        }
        jobs.push({ file: file, slotIndex: nextSlot });
        nextSlot += 1;
        visitExpected += 1;
      });
      if (!jobs.length) {
        summary.className = "";
        summary.textContent =
          "This panel has no destinations left. Reload the page to add more " +
          "pages to this book.";
        return;
      }
    }

    running = true;
    choose.disabled = true;
    list.innerHTML = "";
    failedList.innerHTML = "";
    failedLabel.hidden = true;
    sendingLabel.hidden = true;
    summary.className = "";
    overall.className = "on";
    ofEl.textContent =
      " of " + jobs.length + " sent to storage" +
      (alreadyStored
        ? " · " + alreadyStored + " already there, not sent again"
        : "");

    let stored = 0;
    let failed = 0;
    let started = 0;
    const began = Date.now();

    // Say "I am here and still sending" before the first byte goes, so a
    // server polling this book never sees an empty prefix and an idle
    // browser at the same time.
    await mark("active", {
      expected: visitExpected + overflow,
      stored: storedSlots.size,
      failed: failedSlots.size,
      at: new Date().toISOString(),
    });
    const pulse = () => ({
      expected: visitExpected + overflow,
      stored: storedSlots.size,
      failed: failedSlots.size,
      at: new Date().toISOString(),
    });
    heartbeat = setInterval(() => {
      if (marking) return;
      marking = true;
      mark("active", pulse()).then(() => {
        marking = false;
      });
    }, Math.max(2, __HEARTBEAT__) * 1000);

    function tick() {
      const finished = stored + failed;
      countEl.textContent = String(stored);
      wholeFill.style.width =
        Math.round((finished / jobs.length) * 100) + "%";
      const elapsed = (Date.now() - began) / 1000;
      let note = "";
      if (finished >= 3 && finished < jobs.length) {
        const remaining = Math.round(
          (elapsed / finished) * (jobs.length - finished)
        );
        const minutes = Math.round(remaining / 60);
        note =
          " · about " +
          (remaining < 90 ? remaining + " seconds" : minutes + " minutes") +
          " left";
      }
      leftEl.textContent =
        (started - finished) + " sending" +
        (failed ? " · " + failed + " could not be sent" : "") +
        note +
        outageNote;
    }
    tick();

    let cursor = 0;
    async function worker() {
      while (cursor < jobs.length) {
        const job = jobs[cursor++];
        started += 1;
        tick();
        if (
          await send(
            job.file,
            slots[job.slotIndex],
            row(job.file),
            pulse
          )
        ) {
          stored += 1;
          storedSlots.add(job.slotIndex);
          failedSlots.delete(job.slotIndex);
        } else {
          failed += 1;
          storedSlots.delete(job.slotIndex);
          failedSlots.add(job.slotIndex);
          retrySlots.push({
            identity: fileIdentity(job.file),
            slotIndex: job.slotIndex,
          });
        }
        tick();
      }
    }
    await Promise.all(
      Array.from({ length: Math.min(concurrency(), jobs.length) }, worker)
    );

    // The heartbeat stops before the finishing mark is written, so the
    // server can never see a "still going" marker that is newer than the
    // "finished" one.
    if (heartbeat) {
      clearInterval(heartbeat);
      heartbeat = null;
    }
    // The finishing mark is the one write that has to land: it is what
    // lets the server start reading now rather than wait on the timer. So
    // it is carried across an outage the way a file is. The only heartbeat
    // written after it is the probe that finds the line again, and that
    // one carries the full count, which the server reads as what it is.
    const finishedMark = () => ({
      expected: visitExpected + overflow,
      stored: storedSlots.size,
      failed: failedSlots.size,
      at: new Date().toISOString(),
    });
    summary.className = "";
    summary.textContent =
      stored + " of " + jobs.length + " file(s) stored — telling the server…";
    let told = await mark("done", finishedMark());
    while (!told && control && (await waitForLink(null, pulse))) {
      told = await mark("done", finishedMark());
    }

    choose.disabled = false;
    running = false;
    sendingLabel.hidden = true;
    const tail = overflow
      ? " This panel had room for " + slots.length + " files; add the " +
        "remaining " + overflow + " the same way."
      : "";
    if (stored === jobs.length && !overflow && !failedSlots.size) {
      summary.className = "done";
      summary.textContent =
        stored + " file(s) stored. Reading starts on its own in a moment — " +
        "you can close this tab.";
    } else if (stored === jobs.length && failedSlots.size) {
      summary.className = "";
      summary.textContent =
        stored + " file(s) stored, but " + failedSlots.size +
        " earlier file(s) are still missing. Choose those named files again; " +
        "the book will wait for them." + tail;
    } else if (stored === jobs.length) {
      summary.className = "done";
      summary.textContent = stored + " file(s) stored." + tail;
    } else {
      summary.className = "";
      summary.textContent =
        stored + " of " + jobs.length + " file(s) stored. Choose the ones " +
        "named above again; they return to their original numbered places " +
        "and the book will wait for them." + tail;
    }
  }

  // Leaving mid-upload loses the files that have not gone yet — the bytes
  // are on this device and the server has never seen them. The browser
  // will only show its own wording, but it will show something.
  window.addEventListener("beforeunload", (event) => {
    if (!running) return;
    event.preventDefault();
    event.returnValue = "";
    return "";
  });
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
        .replace("__STALL__", str(_STALL_SECONDS))
        .replace("__LINK_POLL__", str(_LINK_POLL_SECONDS))
        .replace("__MARK_TIMEOUT__", str(_MARK_TIMEOUT_SECONDS))
        .replace("__OUTAGE_WAIT__", str(_OUTAGE_WAIT_SECONDS))
        .replace(
            "__HEARTBEAT__",
            str(
                payload.get("control", {}).get(
                    "heartbeat_seconds", _HEARTBEAT_SECONDS
                )
            ),
        )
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
