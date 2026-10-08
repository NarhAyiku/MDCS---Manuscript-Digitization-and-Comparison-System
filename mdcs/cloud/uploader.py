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

**What the panel already knows, it does not send twice.** The advice after a
partial failure is "choose those files again", and people reasonably choose
the whole folder again instead. Before the audit of 2026-10-01 the original
panel matched a re-selection only against its *failed* files: those went
back to their own slots, and every other file in the folder — the hundreds
already stored — was treated as new and appended to fresh slots. Duplicate
pages, and an ``expected`` count the book could never reach, so it never
completed. Now every file the panel has ever assigned a slot is remembered
by identity (name, size, last-modified), and a re-selection is matched
against all of them: stored ones are skipped and counted on screen, failed
ones return to their own place, and a new slot is handed out only to an
identity the panel has never seen. The same rule the "Add missing pages"
panel applies across visits, from the manifests every visit now writes
(EL-143), applied here within one.

**A wait that ends, ends the upload.** The thirty-minute wait for a lost
connection is shared by every file in flight, but the files still queued
behind them had not joined it, and when the wait ran out each of them in
turn failed, found the line down, and started a fresh thirty-minute wait of
its own. A 700-file queue could cycle like that for hours, past the six-hour
life of its upload links, with the person watching a panel that never
reached an end. Now the first wait to run out ends the run: everything still
queued is marked not sent without another attempt, the finishing marker is
written with the honest counts — which the server reads as "not every place
is filled" and keeps the book waiting — and the panel shows one end state
with the way forward, which is to reload and press "Add missing pages",
which skips what is stored (EL-143). A panel that has outlived its upload
links reaches the same end state by a different sentence, because an expired link fails as a 403 that
R2 sends without CORS headers, which the browser reports as status 0 — the
exact shape of a dead connection (EL-080).
"""

from __future__ import annotations

import json
from typing import Any

from mdcs.cloud import objects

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

#: How long the panel's upload links live, counted from the moment the panel
#: was drawn, and how much of that it declines to use. The links are minted
#: when the page renders and the payload does not carry their expiry, so the
#: panel assumes the default lifetime (``MDCS_UPLOAD_URL_TTL_SECONDS`` on
#: the server; the default here must not drift from ``objects``). It stops
#: starting files half an hour before the end, because a file begun on a
#: link that expires mid-transfer fails as a 403 — which R2 sends without
#: CORS headers, so the browser reports status 0 and the panel would read a
#: dead link as a dead connection and wait thirty minutes for it to return
#: (EL-080). Any status 0 past the deadline is read as the expiry it almost
#: certainly is, and the end state names it rather than the connection.
_URL_LIFETIME_SECONDS = objects.DEFAULT_UPLOAD_TTL_SECONDS
_URL_EXPIRY_MARGIN_SECONDS = 1800

_PANEL_TEMPLATE = """
<style>
  /* The appearance is handed in by the application, not read from the
     operating system. An iframe asks the OS what the appearance is; the
     page around it asks the reader's own Dark mode switch. On a Mac set to
     dark with the studio in its light appearance the two disagreed, and
     `color-scheme: light dark` had the browser paint this frame's canvas
     near-black — a slab in the middle of a cream page, with the rest of
     the panel dutifully dark to match it. There is one right answer and
     the application already knows it. */
  :root {
__THEME__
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
    padding: 1.7rem 1.3rem;
    text-align: center;
    background: var(--mdcs-ground);
    box-shadow: 0 1px 2px var(--mdcs-shadow);
    transition: border-color .15s ease, background .15s ease;
  }
  .drop.hot {
    border-color: var(--mdcs-accent);
    border-style: solid;
    background: var(--mdcs-tint);
  }
  .drop h4 {
    margin: 0 0 .35rem;
    font-size: 1.02rem;
    font-weight: 600;
    letter-spacing: -.005em;
  }
  .drop p {
    margin: 0 auto .95rem;
    max-width: 46ch;
    color: var(--mdcs-soft);
    font-size: .86rem;
    line-height: 1.45;
  }
  button {
    font: inherit;
    font-weight: 600;
    color: var(--mdcs-on-accent);
    background: var(--mdcs-accent);
    border: 1px solid transparent;
    border-radius: 8px;
    padding: .5rem 1.15rem;
    cursor: pointer;
    transition: filter .15s ease;
  }
  button:hover:not([disabled]) { filter: brightness(1.08); }
  button:focus-visible {
    outline: 2px solid var(--mdcs-accent);
    outline-offset: 2px;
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
    background: var(--mdcs-track);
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
  #overall {
    display: none;
    margin-top: 1.1rem;
    padding-top: 1.1rem;
    border-top: 1px solid var(--mdcs-line);
    text-align: left;
  }
  #overall.on { display: block; }
  #count {
    font-size: 1.6rem;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    letter-spacing: -.01em;
  }
  #of { font-size: .86rem; color: var(--mdcs-soft); font-weight: 400; }
  #whole {
    height: 8px;
    border-radius: 4px;
    background: var(--mdcs-track);
    overflow: hidden;
    margin: .5rem 0 .25rem;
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
  <button id="reload" hidden>Reload this page</button>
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
  const reload = document.getElementById("reload");
  let running = false;
  // Which destination the next *new* file gets, across every send this panel
  // makes. A file the panel has already placed is different: its destination
  // is remembered in knownSlots, by identity, and it goes back there whether
  // it is being retried or merely re-chosen. Appending a failed page to the
  // end changes the book's order just as surely as overwriting its opening
  // page does (EL-109), and appending an already-stored page duplicates it
  // and inflates the count the book has to reach — the trap a person fell
  // into by re-choosing the whole folder when told to re-choose the failed
  // files (audit 2026-10-01).
  let nextSlot = 0;
  let visitExpected = 0;
  const storedSlots = new Set();
  const failedSlots = new Set();
  const knownSlots = new Map();
  // When the panel was drawn, which is when its upload links were minted;
  // see __LINK_LIFE__ below.
  const opened = Date.now();
  // Why the run stopped early, if it did: "outage" when the shared wait for
  // the connection ran out, "expired" when the upload links did. Once set,
  // nothing else is attempted in this run — see giveUp.
  let gaveUp = "";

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
  // The position-based fill, for books uploaded before manifests existed:
  // the book already holds part of the set. A file's
  // place is its position in the sorted set — the same arithmetic the
  // first visit used — so the set has to be the same one, which is checked
  // by count and, where the browser reports sizes, by size against what is
  // stored; and the places already stored are skipped, not sent twice.
  const fill = !!payload.fill;
  const storedSizes = payload.stored || {};
  const fillExpected = Number(payload.expected || 0);
  // "Add missing pages" (EL-143). Every visit now records what it was given
  // to send — name, size, last-modified time and slot of each file — in a
  // manifest beside its markers, and a fill payload carries all of them.
  // With them the panel no longer needs the identical set in the identical
  // order: any selection is matched file by file by name and size, so a
  // stored file is skipped, a promised file that never arrived goes to its
  // own slot, and a file no manifest knows is added after every other one.
  // A book uploaded before manifests existed has none and keeps the
  // position-based fill below, unchanged.
  const manifest = Array.isArray(payload.manifest) ? payload.manifest : [];
  const forgiving = fill && manifest.length > 0;
  const firstSlot = Number(payload.first_slot || 0);
  const adding = !!payload.continuing;
  // This visit's own manifest: every file it has placed, by slot. Written
  // whole each time, so it only ever grows.
  const placed = new Map();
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

  function remember(file, slot, added) {
    placed.set(slot, {
      name: file.name || "",
      size: file.size || 0,
      lastModified: file.lastModified || 0,
      slot: slot,
      added: !!added,
    });
  }

  // Recorded before the first file goes, so a selection cut off by the
  // very first outage is still known to the next "Add missing pages".
  function writeManifest() {
    if (!placed.size) return Promise.resolve(false);
    return mark("manifest", {
      visit: payload.visit || "",
      at: new Date().toISOString(),
      files: Array.from(placed.values()),
    });
  }

  // Places a person already chose to carry on without; the server sends
  // them so they are not reported as missing again.
  const waived = new Set((payload.waived || []).map(Number));

  // How many promised places are still empty: every place below the
  // original selection's size, every place a manifest names and every
  // place this panel has handed out, less the ones stored or waived.
  function stillMissing() {
    const promisedSlots = new Set();
    for (let slot = 0; slot < fillExpected; slot += 1) promisedSlots.add(slot);
    manifest.forEach((entry) => promisedSlots.add(Number(entry.slot)));
    placed.forEach((_entry, slot) => promisedSlots.add(slot));
    let count = 0;
    promisedSlots.forEach((slot) => {
      if (!storedSlots.has(slot) && !waived.has(slot)) count += 1;
    });
    return count;
  }

  // The plain account the owner asked for: "312 already there, 41 sent,
  // 0 still missing".
  function forgivingCounts(already, sent) {
    return (
      already + " already there, " + sent + " sent, " + stillMissing() +
      " still missing."
    );
  }

  function missingAdvice(count) {
    return (
      "The book waits for the " + count + " still missing. Add them the " +
      "same way whenever you have them — press “Add missing pages” and " +
      "choose the folder again; only what is missing is sent — or press " +
      "“Carry on without the missing pages” below the panel."
    );
  }

  choose.addEventListener("click", () => picker.click());
  picker.addEventListener("change", () => start(picker.files));
  // Shown only in the give-up end state. This panel is an iframe, so it is
  // the page around it that has to reload — that is what mints fresh links
  // and brings back the "Add missing pages" button (EL-143). The frame's sandbox may
  // refuse to navigate the page, silently; the end state says what to do
  // then, so the button is a convenience and never the only way.
  reload.addEventListener("click", () => {
    try {
      window.top.location.reload();
    } catch (error) {
      reload.textContent = "Use your browser's reload button";
    }
  });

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

  // A request whose body this device could not read fails in exactly the
  // same shape as a dropped connection: no status, no response, nothing to
  // tell them apart by. Chrome names it net::ERR_FILE_NOT_FOUND in a
  // console the person is not looking at, and the panel called it "the
  // connection dropped" — sending them to check a line that was working
  // while the real fault was a photograph that had moved, been renamed, or
  // had not finished coming down from iCloud. Reading one byte says which
  // it is: a file that is still there answers, and a file that is not
  // throws. It costs a single byte, and only after a failure.
  function fileIsReadable(file) {
    try {
      const head = file.slice ? file.slice(0, 1) : null;
      if (!head || !head.arrayBuffer) return Promise.resolve(true);
      return head.arrayBuffer().then(
        () => true,
        () => false
      );
    } catch (error) {
      return Promise.resolve(false);
    }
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

  // Whether this panel's upload links are past the point of safe use. They
  // were minted when the panel was drawn and live for a fixed time; past
  // that, a PUT fails as a 403 that arrives without CORS headers, which the
  // browser reports as status 0 — indistinguishable from a dead connection,
  // and the panel used to wait thirty minutes for a line that was fine.
  function linksExpired() {
    return Date.now() - opened >= __LINK_LIFE__ * 1000;
  }

  // End the run. The first wait that runs out, or the first sign that the
  // links have expired, stops every file still queued: without this, each
  // queued file in turn failed, found the line down, and began a fresh
  // thirty-minute wait of its own — a 700-file queue would cycle for hours,
  // past the life of its links, and never reach an end state.
  function giveUp(why) {
    if (!gaveUp) gaveUp = why;
  }

  function whyGivenUp() {
    return gaveUp === "expired"
      ? "not sent — the upload links expired"
      : "not sent — the connection did not come back within " +
        Math.round(__OUTAGE_WAIT__ / 60) + " minutes";
  }

  // Wait for a lost connection to return, for at most __OUTAGE_WAIT__
  // seconds. Every worker that fails while the line is down shares this
  // one wait, so four files failing together ask once, not four times —
  // and once the wait has run out, nothing in this run starts another one.
  function waitForLink(ui, pulse) {
    if (gaveUp) return Promise.resolve(false);
    if (ui) ui.state.textContent = "connection lost · waiting for it to return";
    if (!linkWait) {
      linkWait = (async () => {
        const began = Date.now();
        outageNote = " · connection lost, waiting for it to return";
        try {
          while (Date.now() - began < __OUTAGE_WAIT__ * 1000) {
            await pause(__LINK_POLL__ * 1000);
            if (linksExpired()) {
              giveUp("expired");
              return false;
            }
            if (await linkIsUp(pulse)) return true;
          }
          giveUp("outage");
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
    let unreadable = false;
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
      // what a refused request looks like, and what a file this device can
      // no longer read looks like. Ask which, because they are worth
      // different things: a refusal is worth three more attempts, an
      // outage is worth waiting out, and spending the three attempts on an
      // outage is how a 731-file upload came to hold 52 files.
      //
      // The unreadable file is asked about first, and is never treated as
      // an outage. It is still worth retrying — a photograph coming down
      // from iCloud is unreadable now and readable a moment later, which is
      // how a 1,200-file upload survived a folder that kept going away —
      // but calling it an outage would put every other worker into the
      // shared half-hour wait over one missing photograph, and would tell
      // the person their connection had dropped when it had not.
      unreadable = outcome.status === 0 && !(await fileIsReadable(file));
      if (unreadable) {
        ui.state.textContent = "this device cannot read the file — trying again";
      }
      // Past the deadline, a request with no status is the expired link it
      // almost certainly is, not an outage worth waiting out.
      if (outcome.status === 0 && !unreadable && linksExpired()) {
        giveUp("expired");
      } else if (outcome.status === 0 && !unreadable && !(await linkIsUp(pulse))) {
        if (await waitForLink(ui, pulse)) continue;
      }
      // The wait ran out, or the panel had already given up while this
      // file was in flight: it is listed with the others, keeps its place,
      // and is not tried again in this run.
      if (gaveUp) {
        ui.close();
        noteFailure(file, whyGivenUp());
        return false;
      }
      attempt += 1;
      if (attempt > __RETRIES__) {
        ui.close();
        noteFailure(
          file,
          unreadable
            ? "this device could not read the file — it may have been " +
              "moved or renamed since you chose it, or may still be " +
              "downloading from iCloud"
            : outcome.stalled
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
    let addedNew = 0;
    if (forgiving) {
      // Matched by name and size; the last-modified time only separates two
      // files that share both. A file re-saved under the same name with a
      // different size is a different photograph, and is added, not put in
      // the old one's place.
      const promised = new Map();
      manifest.concat(Array.from(placed.values())).forEach((entry) => {
        const key = (entry.name || "") + "|" + Number(entry.size || 0);
        if (!promised.has(key)) promised.set(key, []);
        promised.get(key).push(entry);
      });
      if (!storedSlots.size) {
        Object.keys(storedSizes).forEach((slot) => storedSlots.add(Number(slot)));
      }
      const claimed = new Set();
      let top = Math.max(Number(payload.next_slot || 0), nextSlot);
      chosen.forEach((file) => {
        const key = (file.name || "") + "|" + Number(file.size || 0);
        const open = (promised.get(key) || []).filter(
          (entry) => !claimed.has(Number(entry.slot))
        );
        const entry =
          open.find(
            (item) =>
              Number(item.lastModified || 0) === Number(file.lastModified || 0)
          ) || open[0];
        if (entry) {
          const slot = Number(entry.slot);
          claimed.add(slot);
          remember(file, slot, entry.added);
          const size = storedSizes[slot];
          const sameFile =
            size === undefined || typeof file.size !== "number" ||
            Number(size) === file.size;
          if (storedSlots.has(slot) && sameFile) {
            alreadyStored += 1;
            return;
          }
          storedSlots.delete(slot);
          if (slot >= slots.length) {
            overflow += 1;
            return;
          }
          jobs.push({ file: file, slotIndex: slot });
          return;
        }
        if (top >= slots.length) {
          overflow += 1;
          return;
        }
        remember(file, top, true);
        jobs.push({ file: file, slotIndex: top });
        top += 1;
        addedNew += 1;
      });
      nextSlot = Math.max(nextSlot, top);
      // The target is every place any selection was promised, so the
      // server's rule — every numbered place below it filled — is the same
      // question the manifests answer.
      let promisedTop = fillExpected;
      manifest.forEach((item) => {
        promisedTop = Math.max(promisedTop, Number(item.slot) + 1);
      });
      placed.forEach((_item, slot) => {
        promisedTop = Math.max(promisedTop, slot + 1);
      });
      visitExpected = promisedTop;
      if (!jobs.length) {
        const missing = stillMissing();
        summary.className = missing || overflow ? "" : "done";
        summary.textContent =
          forgivingCounts(alreadyStored, 0) +
          (missing
            ? " " + missingAdvice(missing)
            : " Nothing to send. The pages are read on their own.");
        await writeManifest();
        await mark("done", {
          expected: visitExpected + overflow,
          stored: storedSlots.size,
          failed: failedSlots.size,
          at: new Date().toISOString(),
        });
        return;
      }
    } else if (fill) {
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
        if (index < slots.length) remember(file, index, false);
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
        await writeManifest();
        await mark("done", {
          expected: chosen.length + overflow,
          stored: storedSlots.size,
          failed: failedSlots.size,
          at: new Date().toISOString(),
        });
        return;
      }
    } else {
      // Every file is matched against what this panel already knows before
      // it is given anywhere new to go. A file already stored is skipped
      // and counted on screen; a file that failed, or was never started,
      // goes back to its own place; only an identity the panel has never
      // seen is given the next free slot. So re-choosing the whole folder
      // after a partial failure — which is what people do, whatever the
      // advice says — sends exactly the missing files, and `expected` stays
      // at the number of distinct files rather than growing with every
      // re-selection until the book could never complete.
      //
      // Two files with one identity in a single selection are the one case
      // where the identity is not trusted: the second is treated as new, as
      // it always was, rather than silently written over the first.
      const seenNow = new Set();
      chosen.forEach((file) => {
        const identity = fileIdentity(file);
        const known = seenNow.has(identity) ? undefined : knownSlots.get(identity);
        seenNow.add(identity);
        if (known !== undefined) {
          if (storedSlots.has(known)) {
            alreadyStored += 1;
            return;
          }
          jobs.push({ file: file, slotIndex: known });
          return;
        }
        if (nextSlot >= slots.length) {
          overflow += 1;
          return;
        }
        knownSlots.set(identity, nextSlot);
        remember(file, firstSlot + nextSlot, adding);
        jobs.push({ file: file, slotIndex: nextSlot });
        nextSlot += 1;
        visitExpected += 1;
      });
      if (!jobs.length) {
        summary.className = alreadyStored && !overflow ? "done" : "";
        summary.textContent =
          alreadyStored && !overflow
            ? "All " + alreadyStored + " of these files are already in " +
              "storage; nothing to send."
            : "This panel has no destinations left. Reload the page to add " +
              "more pages to this book.";
        return;
      }
    }

    running = true;
    gaveUp = "";
    reload.hidden = true;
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
    let manifestWritten = await writeManifest();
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
    // Files still queued when the run gave up. They are counted as failed
    // and keep their places, but are not listed one by one: four hundred
    // identical lines say less than one line with the number in it.
    let neverStarted = 0;
    async function worker() {
      while (cursor < jobs.length) {
        const job = jobs[cursor++];
        // Do not begin a file on a link that is about to expire; and once
        // the run has given up, begin nothing at all.
        if (!gaveUp && linksExpired()) giveUp("expired");
        if (gaveUp) {
          failed += 1;
          neverStarted += 1;
          storedSlots.delete(job.slotIndex);
          failedSlots.add(job.slotIndex);
          tick();
          continue;
        }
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
        }
        tick();
      }
    }
    await Promise.all(
      Array.from({ length: Math.min(concurrency(), jobs.length) }, worker)
    );
    if (neverStarted) {
      const line = document.createElement("div");
      line.textContent =
        neverStarted + " more file(s) were never started — " +
        whyGivenUp().replace("not sent — ", "");
      failedList.appendChild(line);
      failedLabel.hidden = false;
    }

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
    if (!manifestWritten) manifestWritten = await writeManifest();
    let told = await mark("done", finishedMark());
    while (!told && control && (await waitForLink(null, pulse))) {
      if (!manifestWritten) manifestWritten = await writeManifest();
      told = await mark("done", finishedMark());
    }

    running = false;
    sendingLabel.hidden = true;

    // The run gave up — on the connection, or on its own links. One end
    // state, with the counts and the one thing that works: a reload mints
    // fresh links, and the page then offers "Add missing pages" for the
    // interrupted book, which skips every file already stored and takes
    // the folder again in any shape (EL-143). The finishing marker was attempted above with
    // the honest counts; whether or not it landed, the server will not
    // bind a book whose numbered places are not all filled, so nothing is
    // lost by stopping here (EL-109). Choosing again in this panel is not
    // offered: its links may be the very thing that failed.
    if (gaveUp) {
      const total = visitExpected + overflow;
      const kept = storedSlots.size;
      const cause =
        gaveUp === "expired"
          ? "The upload links have expired after __LINK_HOURS__ hours. "
          : "The connection did not come back within " +
            Math.round(__OUTAGE_WAIT__ / 60) + " minutes. ";
      summary.className = "";
      summary.textContent =
        cause + kept + " of " + total + " file(s) are stored. " +
        (kept < total
          ? "Reload this page and press “Add missing pages”, then choose the " +
            "same folder again: the files already stored are skipped and only " +
            "the missing ones are sent, to their own places."
          : "Reload this page so the server is told; nothing is sent again.") +
        " If the button below does nothing, use your browser's own reload.";
      reload.hidden = false;
      choose.disabled = true;
      return;
    }

    choose.disabled = false;
    if (forgiving) {
      const missing = stillMissing();
      summary.className = missing || overflow ? "" : "done";
      summary.textContent =
        forgivingCounts(alreadyStored, stored) +
        (addedNew
          ? " " + addedNew + " of them were not in the earlier selection " +
            "and were added after the other pages; each goes into the book " +
            "where its printed page number says."
          : "") +
        (failed
          ? " The files named above could not be sent; choose them again " +
            "and they go to their own places."
          : "") +
        (missing
          ? " " + missingAdvice(missing)
          : " Reading starts on its own in a moment — you can close this tab.") +
        (overflow
          ? " This panel had no room for " + overflow + " more file(s); " +
            "reload the page and press “Add missing pages” to send them."
          : "");
      return;
    }
    // "Add the remaining ones the same way" was advice this panel cannot
    // take. Every destination it holds has been spent, so the next
    // selection made here is refused outright with "no destinations left",
    // and the person is left choosing the same files over and over against
    // a panel that will never accept them. Reloading is what actually
    // works: the page mints a fresh pool, and because the finishing marker
    // records how many files were chosen, the page offers "Add missing
    // pages" (EL-143), with every place already stored skipped rather than
    // sent twice.
    const tail = overflow
      ? " This panel had room for " + slots.length + " files. Reload this " +
        "page and press “Add missing pages” to send the remaining " +
        overflow + ": choose the folder again, and the files already in " +
        "storage are not sent a second time."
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


def _theme_block(dark: bool) -> str:
    """The panel's colours, written from the studio's own palette.

    Every one of these is the value the page outside the frame is using, so
    the panel is part of the page rather than a window onto somewhere else.
    ``color-scheme`` is stated outright for the same reason: left to say
    "light dark" it is the browser, not the studio, that decides what to
    paint the frame's canvas.
    """
    from mdcs import styles

    colors = styles.palette(dark)
    tokens = {
        "color-scheme": "dark" if dark else "light",
        "--mdcs-ink": colors["text"],
        "--mdcs-soft": colors["muted"],
        "--mdcs-line": colors["border"],
        "--mdcs-ground": colors["surface"],
        "--mdcs-accent": colors["accent"],
        "--mdcs-good": colors["success"],
        "--mdcs-bad": colors["danger"],
        "--mdcs-shadow": colors["shadow"],
        # The accent carries text in the dark appearance and is carried by
        # it in the light one, so the pairing is stated rather than assumed.
        "--mdcs-on-accent": colors["page"] if dark else "#FFFFFF",
        # A wash under a dragged file — the studio's green, which reads as
        # "yes, here" in both appearances — and a track the filled half of a
        # rail can be seen against, the border colour being too close to the
        # surface to read as one.
        "--mdcs-tint": colors["success_tint"],
        "--mdcs-track": colors["surface_alt"],
    }
    return "\n".join(f"    {name}: {value};" for name, value in tokens.items())


def panel_html(
    payload: dict[str, Any],
    *,
    headline: str = "Add the photographs or the PDF",
    subline: str = (
        "They go straight to storage from this browser — nothing waits on "
        "the server, and you can close the tab once they are stored."
    ),
    dark: bool = False,
) -> str:
    """Build the uploader's HTML for one set of pre-signed destinations.

    Separated from the rendering call so it can be tested without Streamlit,
    and so the payload's escaping is checked in one place: the JSON is
    embedded in a ``application/json`` block with ``<`` escaped, which is the
    one character that could otherwise close the script element early.
    """
    encoded = json.dumps(payload).replace("<", "\\u003c")
    return (
        _PANEL_TEMPLATE.replace("__THEME__", _theme_block(dark))
        .replace("__PAYLOAD__", encoded)
        .replace("__PARALLEL__", str(_PARALLEL_UPLOADS))
        .replace("__PARALLEL_MAX__", str(_PARALLEL_UPLOADS_MAX))
        .replace("__RETRIES__", str(_UPLOAD_RETRIES))
        .replace("__STALL__", str(_STALL_SECONDS))
        .replace("__LINK_POLL__", str(_LINK_POLL_SECONDS))
        .replace("__MARK_TIMEOUT__", str(_MARK_TIMEOUT_SECONDS))
        .replace("__OUTAGE_WAIT__", str(_OUTAGE_WAIT_SECONDS))
        .replace(
            "__LINK_LIFE__",
            str(max(0, _URL_LIFETIME_SECONDS - _URL_EXPIRY_MARGIN_SECONDS)),
        )
        .replace("__LINK_HOURS__", str(round(_URL_LIFETIME_SECONDS / 3600)))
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
    import streamlit as st
    import streamlit.components.v1 as components

    # Streamlit marks this deprecated in favour of ``st.iframe``, which takes
    # a *source* rather than markup — it cannot render an inline document, so
    # migrating means serving this panel from a URL of its own. That is a
    # real change and not a rename; until it is made, this is the supported
    # way to run a script inside a sandboxed frame.
    components.html(
        panel_html(
            payload,
            headline=headline,
            subline=subline,
            dark=bool(st.session_state.get("dark_mode")),
        ),
        height=height,
        scrolling=True,
    )


__all__ = ["panel_html", "render_uploader"]
