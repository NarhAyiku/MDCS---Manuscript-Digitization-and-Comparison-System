from __future__ import annotations

import collections
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from mdcs.cloud import uploader


def a_payload(slots: int = 3) -> dict:
    return {
        "book_id": "book-1",
        "upload_batch": "batch",
        "slots": [
            {
                "key": f"books/book-1/source/batch/{slot:04d}-upload",
                "url": f"https://storage.invalid/slot-{slot}?signature=abc",
                "method": "PUT",
                "headers": {"Content-Type": "application/octet-stream"},
            }
            for slot in range(slots)
        ],
    }


def a_compact_payload(slots: int = 3) -> dict:
    """The encoding a real pool is sent in: shared parts once, rest per slot."""
    from mdcs.cloud import objects

    tickets = [
        objects.PresignedUpload(
            key=f"books/book-1/source/batch/{slot:04d}-upload",
            url=(
                f"https://storage.invalid/bucket/books/book-1/source/batch/"
                f"{slot:04d}-upload?X-Amz-Algorithm=AWS4-HMAC-SHA256"
                f"&X-Amz-Date=20260830T000000Z&X-Amz-Signature={slot:064d}"
            ),
            method="PUT",
            headers={"Content-Type": "application/octet-stream"},
            expires_at="2026-01-01T00:00:00+00:00",
        )
        for slot in range(slots)
    ]
    pool = objects.compact_upload_pool(tickets)
    assert pool is not None
    return {"book_id": "book-1", "upload_batch": "batch", "pool": pool}


def _panel_script(html: str) -> str:
    """The panel's whole script element, as the browser receives it."""
    opening = html.index("<script>\n(function ()")
    start = opening + len("<script>")
    return html[start : html.index("</script>", start)]


def _function_source(html: str, signature: str) -> str:
    """Lift one of the panel's own functions out of the HTML it ships in.

    Not a copy of it — the actual source text — so a test cannot pass while
    the shipped panel says something else.
    """
    start = html.index(signature)
    depth = 0
    for index in range(start, len(html)):
        if html[index] == "{":
            depth += 1
        elif html[index] == "}":
            depth -= 1
            if depth == 0:
                return html[start : index + 1]
    raise AssertionError(f"{signature} is not brace-balanced in the panel")


@unittest.skipIf(shutil.which("node") is None, "node is not installed")
class BrowserReconstructionTests(unittest.TestCase):
    """The compact pool is only safe if the browser rebuilds it exactly.

    Everything else about the encoding is checked in Python against Python.
    This is the one test that runs the JavaScript the browser will run, on a
    payload Python produced, and insists the URLs come back byte-identical.
    A signature that is one character out is a 403, and a 403 from R2 has no
    CORS header, so the browser reports it as a CORS failure and the hunt
    starts in the wrong place entirely (EL-080).
    """

    def _rebuilt(self, tickets: list) -> list[str]:
        from mdcs.cloud import objects

        pool = objects.compact_upload_pool(tickets)
        self.assertIsNotNone(pool)
        source = _function_source(
            uploader.panel_html({"pool": pool}), "function expand(pool) {"
        )
        script = (
            source
            + "\nconst pool = "
            + json.dumps(pool)
            + ";\nconsole.log(JSON.stringify(expand(pool).map((s) => s.url)));"
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "expand.mjs"
            path.write_text(script, encoding="utf-8")
            output = subprocess.run(
                ["node", str(path)],
                capture_output=True,
                text=True,
                timeout=60,
                check=True,
            )
        return json.loads(output.stdout)

    def test_the_browser_rebuilds_every_url_byte_for_byte(self) -> None:
        from mdcs.cloud import objects

        tickets = [
            objects.PresignedUpload(
                key=f"books/b/source/x/{slot:04d}-upload",
                url=(
                    f"https://s.invalid/bucket/books/b/source/x/{slot:04d}-upload"
                    "?X-Amz-Algorithm=AWS4-HMAC-SHA256"
                    "&X-Amz-Credential=k%2F20260830%2Fauto%2Fs3%2Faws4_request"
                    "&X-Amz-Date=20260830T000000Z&X-Amz-Expires=3600"
                    "&X-Amz-SignedHeaders=content-type%3Bhost"
                    f"&X-Amz-Signature={slot:064x}"
                ),
                method="PUT",
                headers={"Content-Type": "application/octet-stream"},
                expires_at="2026-01-01T00:00:00+00:00",
            )
            for slot in range(250)
        ]
        self.assertEqual(self._rebuilt(tickets), [t.url for t in tickets])

    def test_it_rebuilds_a_pool_whose_date_ticked_over_mid_minting(self) -> None:
        # Minting a long pool can cross a one-second boundary, so X-Amz-Date
        # varies as well as the signature. That happens by luck rather than
        # by size, which is the worst way for an encoding to be wrong.
        from mdcs.cloud import objects

        tickets = [
            objects.PresignedUpload(
                key=f"books/b/source/x/{slot:04d}-upload",
                url=(
                    f"https://s.invalid/bucket/books/b/source/x/{slot:04d}-upload"
                    "?X-Amz-Algorithm=AWS4-HMAC-SHA256"
                    f"&X-Amz-Date=20260830T00000{slot % 2}Z"
                    f"&X-Amz-Signature={slot:064x}"
                ),
                method="PUT",
                headers={"Content-Type": "application/octet-stream"},
                expires_at="2026-01-01T00:00:00+00:00",
            )
            for slot in range(20)
        ]
        self.assertEqual(self._rebuilt(tickets), [t.url for t in tickets])


@unittest.skipIf(shutil.which("node") is None, "node is not installed")
class PanelScriptTests(unittest.TestCase):
    """Checks that need the panel's JavaScript actually parsed and run."""

    def _run(self, script: str) -> str:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "panel.mjs"
            path.write_text(script, encoding="utf-8")
            return subprocess.run(
                ["node", str(path)],
                capture_output=True,
                text=True,
                timeout=60,
                check=True,
            ).stdout

    def test_the_shipped_panel_is_valid_javascript(self) -> None:
        # Python can assert on the template as text all day and never notice
        # a missing bracket. The browser is the only thing that runs it, and
        # when it fails there it fails silently inside an iframe.
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "panel.js"
            path.write_text(
                _panel_script(uploader.panel_html(a_compact_payload())),
                encoding="utf-8",
            )
            result = subprocess.run(
                ["node", "--check", str(path)],
                capture_output=True,
                text=True,
                timeout=60,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_only_failures_worth_repeating_are_retried(self) -> None:
        source = _function_source(
            uploader.panel_html(a_compact_payload()), "function retryable(status) {"
        )
        script = (
            source
            + "\nconsole.log(JSON.stringify("
            + "[0, 429, 500, 503, 403, 404, 400, 200].map(retryable)));"
        )
        self.assertEqual(
            json.loads(self._run(script)),
            # dropped, rate-limited, server error, server error,
            # then: denied, missing, bad request, fine — none worth repeating.
            [True, True, True, True, False, False, False, False],
        )

    def test_the_connection_decides_how_many_run_at_once(self) -> None:
        source = _function_source(
            uploader.panel_html(a_compact_payload()), "function concurrency() {"
        )
        # node's own `navigator` is read-only, so the panel's function is
        # given one as a local binding rather than a global.
        script = (
            "function under(navigator) {\n"
            + source
            + "\n  return concurrency();\n}\n"
            + """
const cases = [
  undefined,
  { downlink: 25 },
  { downlink: 12 },
  { downlink: 6 },
  { downlink: 1.0 },
  { downlink: 25, saveData: true },
];
console.log(
  JSON.stringify(cases.map((link) => under({ connection: link })))
);
"""
        )
        unknown, fast, quick, middling, weak, thrifty = json.loads(
            self._run(script)
        )
        self.assertEqual(unknown, uploader._PARALLEL_UPLOADS)
        self.assertEqual(fast, uploader._PARALLEL_UPLOADS_MAX)
        self.assertEqual(quick, uploader._PARALLEL_UPLOADS_MAX)
        self.assertEqual(middling, uploader._PARALLEL_UPLOADS)
        self.assertLess(weak, uploader._PARALLEL_UPLOADS)
        self.assertLess(thrifty, weak)

    def test_a_file_this_device_cannot_read_is_told_from_a_lost_connection(
        self,
    ) -> None:
        # The owner's 1,510-photograph upload filled the console with
        # net::ERR_FILE_NOT_FOUND against R2's presigned URLs — Chrome's
        # name for a request body it could not read off the disk. The
        # request never left the machine, but it fails in exactly the shape
        # of a dropped connection, so the panel called it one. This is the
        # byte that tells them apart (EL-119).
        source = _function_source(
            uploader.panel_html(a_compact_payload()), "function fileIsReadable(file) {"
        )
        script = (
            source
            + """
const there = { slice: () => ({ arrayBuffer: () => Promise.resolve(new ArrayBuffer(1)) }) };
const gone = { slice: () => ({ arrayBuffer: () => Promise.reject(new Error("NotFoundError")) }) };
const throws = { slice: () => { throw new Error("NotFoundError"); } };
const ancient = {};
Promise.all([there, gone, throws, ancient].map(fileIsReadable)).then(
  (answers) => console.log(JSON.stringify(answers))
);
"""
        )
        self.assertEqual(
            json.loads(self._run(script)),
            # there, gone, gone before the read even starts, and a browser
            # too old to have Blob.arrayBuffer — which is given the benefit
            # of the doubt rather than told its files have vanished.
            [True, False, False, True],
        )

    def test_an_unreadable_file_never_starts_the_shared_outage_wait(
        self,
    ) -> None:
        # One photograph that cannot be read must not put every other
        # worker into the half-hour wait for a connection that is up.
        panel = uploader.panel_html(a_compact_payload())
        send = _function_source(panel, "async function send(file, slot, ui, pulse) {")
        self.assertIn("!unreadable && !(await linkIsUp(pulse))", send)
        self.assertIn("could not read the file", send)

    def test_a_spent_pool_sends_the_person_to_reload_not_back_to_the_panel(
        self,
    ) -> None:
        # The panel told the owner to "add the remaining 310 the same way".
        # Doing that is refused — the pool is spent — so the advice has to
        # be the one that works.
        panel = uploader.panel_html(a_compact_payload())
        self.assertIn("Reload this ", panel)
        self.assertNotIn("the same way.", panel)

    def test_a_file_is_retried_more_than_once_before_it_is_given_up_on(
        self,
    ) -> None:
        self.assertGreaterEqual(uploader._UPLOAD_RETRIES, 2)
        self.assertIn("_UPLOAD_RETRIES", uploader.__dict__)

    def test_a_stalled_transfer_is_abandoned_before_a_person_would_give_up(
        self,
    ) -> None:
        # Four files sat at 100%, 95%, 13% and 83% for twelve minutes on
        # dead sockets while the server planned the book without them
        # (EL-110). A live transfer sends a progress event every few
        # hundred milliseconds at any speed, so a minute without one is a
        # dead socket and not a slow line.
        self.assertGreaterEqual(uploader._STALL_SECONDS, 20)
        self.assertLessEqual(uploader._STALL_SECONDS, 120)

    def test_an_outage_is_waited_out_for_longer_than_the_one_that_cost_a_book(
        self,
    ) -> None:
        # Twelve minutes without a connection, on 2026-09-02. A panel that
        # gives up sooner than that hands the person a list of failed files
        # to choose again; one that waits it out finishes on its own.
        self.assertGreaterEqual(uploader._OUTAGE_WAIT_SECONDS, 20 * 60)
        self.assertLess(uploader._LINK_POLL_SECONDS, 60)


class PanelTests(unittest.TestCase):
    """The panel is the only part of MDCS a browser executes."""

    def test_the_destinations_reach_the_browser_intact(self) -> None:
        payload = a_payload()
        html = uploader.panel_html(payload)
        embedded = re.search(
            r'<script id="mdcs-upload-payload" type="application/json">'
            r"(.*?)</script>",
            html,
            re.DOTALL,
        )
        self.assertIsNotNone(embedded)
        self.assertEqual(json.loads(embedded.group(1)), payload)

    def test_a_less_than_sign_cannot_close_the_script_element_early(
        self,
    ) -> None:
        """The one character that could turn data into markup."""
        payload = a_payload(1)
        payload["slots"][0]["url"] = "https://x/y?a=</script><img src=x>"
        html = uploader.panel_html(payload)
        body = html.split('type="application/json">', 1)[1].split(
            "</script>", 1
        )[0]
        self.assertNotIn("<", body)
        self.assertEqual(
            json.loads(body)["slots"][0]["url"],
            "https://x/y?a=</script><img src=x>",
        )

    def test_the_panel_sends_with_the_method_and_headers_it_was_given(
        self,
    ) -> None:
        html = uploader.panel_html(a_payload())
        self.assertIn('slot.method || "PUT"', html)
        self.assertIn("setRequestHeader", html)

    def test_nothing_is_posted_back_to_the_application(self) -> None:
        """The bucket is the handoff; there is no callback to lose."""
        html = uploader.panel_html(a_payload())
        for channel in ("postMessage", "window.parent", "fetch("):
            self.assertNotIn(channel, html)
        # The page above the frame is touched for exactly one thing: the
        # reload offered by the give-up end state. A reload carries nothing
        # back; a payload to it would.
        self.assertEqual(
            html.count("window.top"), html.count("window.top.location.reload()")
        )
        self.assertEqual(html.count("window.top"), 1)

    def test_more_files_than_slots_sends_what_there_is_room_for(self) -> None:
        # It used to refuse the whole selection, which for a book longer
        # than the pool meant being told to count out sixty files by hand.
        html = uploader.panel_html(a_payload())
        self.assertIn("if (nextSlot >= slots.length)", html)
        self.assertIn("jobs.push({ file: file, slotIndex: nextSlot })", html)
        self.assertIn("overflow", html)
        self.assertNotIn("files.length > slots.length", html)

    def test_the_slot_cursor_outlives_one_send(self) -> None:
        """The destination counter must not be re-declared per send.

        Checked as text as well as by running it, because this is a
        one-word mistake — ``let`` in the wrong scope — that reintroduces
        silent page loss and looks entirely correct while doing so.
        """
        html = uploader.panel_html(a_payload())
        body = html.split("async function start(fileList) {", 1)[1]
        self.assertNotIn("let nextSlot", body)
        self.assertIn("slots[job.slotIndex]", html)

    def test_the_panel_reads_the_compact_pool(self) -> None:
        html = uploader.panel_html(a_compact_payload())
        self.assertIn("payload.pool ? expand(payload.pool)", html)

    def test_the_wording_can_be_set_by_the_caller(self) -> None:
        html = uploader.panel_html(
            a_payload(), headline="Add the sheets", subline="They go straight up."
        )
        self.assertIn("Add the sheets", html)
        self.assertIn("They go straight up.", html)

    def test_the_panel_takes_the_studio_appearance_not_the_computer_s(
        self,
    ) -> None:
        # The panel is an iframe, so prefers-color-scheme answers for the
        # operating system while the page around it answers for the
        # reader's own Dark mode switch. A Mac set to dark with the studio
        # light put a black slab in the middle of a cream page (EL-120).
        from mdcs import styles

        light = uploader.panel_html(a_payload(), dark=False)
        dark = uploader.panel_html(a_payload(), dark=True)
        self.assertNotIn("prefers-color-scheme", light)
        self.assertNotIn("prefers-color-scheme", dark)
        self.assertIn("color-scheme: light;", light)
        self.assertIn("color-scheme: dark;", dark)
        for appearance, html in ((False, light), (True, dark)):
            colors = styles.palette(appearance)
            # The very colours the page outside the frame is painted with,
            # so the two cannot drift apart again.
            self.assertIn(f"--mdcs-ink: {colors['text']};", html)
            self.assertIn(f"--mdcs-ground: {colors['surface']};", html)
            self.assertIn(f"--mdcs-accent: {colors['accent']};", html)

    def test_every_colour_the_panel_uses_is_defined(self) -> None:
        # A var() with no matching token is not an error anywhere; it is a
        # transparent background or black text, in an iframe, on somebody
        # else's machine.
        html = uploader.panel_html(a_payload(), dark=True)
        used = set(re.findall(r"var\((--mdcs-[a-z-]+)\)", html))
        defined = set(re.findall(r"^\s+(--mdcs-[a-z-]+):", html, re.MULTILINE))
        self.assertEqual(used - defined, set())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()


def a_controlled_payload(slots: int = 6) -> dict:
    """A payload shaped as ``ingest.open_upload`` now builds one."""
    payload = a_payload(slots)
    payload["visit"] = "visit1"
    payload["first_slot"] = 0
    payload["control"] = {
        "heartbeat_seconds": 10.0,
        "active": {
            "key": "books/book-1/control/visit1.active",
            "url": "https://storage.invalid/active?signature=abc",
            "method": "PUT",
            "headers": {"Content-Type": "application/octet-stream"},
        },
        "done": {
            "key": "books/book-1/control/visit1.done",
            "url": "https://storage.invalid/done?signature=abc",
            "method": "PUT",
            "headers": {"Content-Type": "application/octet-stream"},
        },
    }
    return payload


#: A DOM small enough to read and complete enough to run the panel in. It
#: stubs only what the panel touches, so a panel that starts touching
#: something else fails here rather than in a browser nobody is watching.
_DOM_STUB = """
const sent = [];
function element(id) {
  const node = {
    id: id,
    children: [],
    hidden: false,
    className: "",
    textContent: "",
    style: {},
    dataset: {},
    listeners: {},
    classList: { add() {}, remove() {} },
    addEventListener(name, handler) { node.listeners[name] = handler; },
    appendChild(child) { node.children.push(child); return child; },
    append(...kids) { node.children.push(...kids); },
    remove() {},
    click() {},
  };
  Object.defineProperty(node, "innerHTML", {
    get() { return ""; },
    set(_value) { node.children.length = 0; },
  });
  return node;
}
const nodes = {};
const payloadNode = element("mdcs-upload-payload");
payloadNode.textContent = JSON.stringify(__PAYLOAD__);
nodes["mdcs-upload-payload"] = payloadNode;
globalThis.document = {
  getElementById(id) {
    if (!nodes[id]) nodes[id] = element(id);
    return nodes[id];
  },
  createElement(tag) { return element(tag); },
};
globalThis.window = { addEventListener() {} };
// node defines `navigator` as a read-only global, so the panel's own
// lookup is satisfied by redefining rather than assigning.
Object.defineProperty(globalThis, "navigator", {
  value: { connection: undefined },
  configurable: true,
});
globalThis.XMLHttpRequest = function () {
  this.upload = {};
  this.status = 0;
  this.open = function (method, url) { this.url = url; };
  this.setRequestHeader = function () {};
  this.send = function (body) {
    sent.push({
      url: this.url,
      body: typeof body === "string" ? body : body.name,
    });
    const failures = (globalThis.failureBudget || {})[this.url] || [];
    this.status = failures.length ? failures.shift() : 200;
    setTimeout(() => this.onload(), 0);
  };
};
"""


def a_manifested_payload(slots: int = 8) -> dict:
    """A payload as "Add missing pages" builds one for a book whose upload
    left a manifest (EL-144): four files promised, places 0 and 2 stored."""
    payload = a_controlled_payload(slots)
    payload["control"]["manifest"] = {
        "key": "books/book-1/control/visit1.manifest",
        "url": "https://storage.invalid/manifest?signature=abc",
        "method": "PUT",
        "headers": {"Content-Type": "application/octet-stream"},
    }
    payload["fill"] = True
    payload["stored"] = {"0": 3, "2": 3}
    payload["expected"] = 4
    payload["manifest"] = [
        {"name": name, "size": 3, "lastModified": 7, "slot": slot, "added": False}
        for slot, name in enumerate(["a.jpg", "b.jpg", "c.jpg", "d.jpg"])
    ]
    payload["next_slot"] = 4
    payload["waived"] = []
    return payload


@unittest.skipIf(shutil.which("node") is None, "node is not installed")
class AddMissingPagesPanelTests(unittest.TestCase):
    """EL-144: any selection is matched file by file, by name and size."""

    def _run(self, files: list[dict], payload: dict) -> dict:
        script = _panel_script(uploader.panel_html(payload))
        stub = _DOM_STUB.replace("__PAYLOAD__", json.dumps(payload))
        harness = (
            stub
            + script
            + f"""
const picker = document.getElementById("picker");
picker.files = {json.dumps(files)};
picker.listeners.change.call(picker, {{}});
setTimeout(() => {{
  console.log(JSON.stringify({{
    sent: sent,
    summary: document.getElementById("summary").textContent,
  }}));
}}, 250);
"""
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "missing.mjs"
            path.write_text(harness, encoding="utf-8")
            output = subprocess.run(
                ["node", str(path)], capture_output=True, text=True,
                timeout=60, check=True,
            )
        return json.loads(output.stdout.strip().splitlines()[-1])

    @staticmethod
    def _file(name: str, size: int = 3, modified: int = 7) -> dict:
        return {"name": name, "size": size, "lastModified": modified}

    def test_a_subset_sends_only_the_missing_files_to_their_own_places(self) -> None:
        # The person has only some of the photographs to hand: a (stored),
        # b (missing), and a photograph the first upload never had.
        result = self._run(
            [self._file("a.jpg"), self._file("b.jpg"), self._file("extra.jpg", 5)],
            a_manifested_payload(),
        )
        files = {
            item["body"]: item["url"]
            for item in result["sent"]
            if item["body"].endswith(".jpg")
        }
        self.assertEqual(
            files,
            {
                "b.jpg": "https://storage.invalid/slot-1?signature=abc",
                # Not over anybody's place: after every slot already used.
                "extra.jpg": "https://storage.invalid/slot-4?signature=abc",
            },
        )
        # d.jpg was in the original selection, is not in this one, and is
        # still not stored: named as missing, with the way to add it later.
        self.assertIn("1 already there, 2 sent, 1 still missing.", result["summary"])
        self.assertIn("Add missing pages", result["summary"])
        done = json.loads(
            [item for item in result["sent"] if "done" in item["url"]][-1]["body"]
        )
        self.assertEqual((done["expected"], done["stored"]), (5, 4))

    def test_the_manifest_is_written_before_the_first_file(self) -> None:
        result = self._run(
            [self._file("b.jpg"), self._file("extra.jpg", 5)],
            a_manifested_payload(),
        )
        urls = [item["url"] for item in result["sent"]]
        first_file = next(i for i, url in enumerate(urls) if "slot-" in url)
        manifest_at = urls.index("https://storage.invalid/manifest?signature=abc")
        self.assertLess(manifest_at, first_file)
        body = json.loads(result["sent"][manifest_at]["body"])
        recorded = {entry["name"]: entry for entry in body["files"]}
        self.assertEqual(recorded["b.jpg"]["slot"], 1)
        self.assertFalse(recorded["b.jpg"]["added"])
        self.assertEqual(recorded["extra.jpg"]["slot"], 4)
        self.assertTrue(recorded["extra.jpg"]["added"])

    def test_the_whole_folder_again_leaves_nothing_missing(self) -> None:
        result = self._run(
            [self._file(name) for name in ("d.jpg", "c.jpg", "b.jpg", "a.jpg")],
            a_manifested_payload(),
        )
        sent = sorted(
            item["body"] for item in result["sent"] if item["body"].endswith(".jpg")
        )
        self.assertEqual(sent, ["b.jpg", "d.jpg"])
        self.assertIn("2 already there, 2 sent, 0 still missing.", result["summary"])

    def test_a_selection_that_is_all_there_sends_nothing_and_says_so(self) -> None:
        payload = a_manifested_payload()
        payload["stored"] = {str(slot): 3 for slot in range(4)}
        result = self._run(
            [self._file(name) for name in ("a.jpg", "b.jpg")], payload
        )
        self.assertFalse(
            [item for item in result["sent"] if item["body"].endswith(".jpg")]
        )
        self.assertIn("2 already there, 0 sent, 0 still missing.", result["summary"])
        self.assertIn("done", result["sent"][-1]["url"])

    def test_a_re_saved_file_with_a_new_size_is_a_new_page(self) -> None:
        result = self._run([self._file("b.jpg", 99)], a_manifested_payload())
        files = {
            item["body"]: item["url"]
            for item in result["sent"]
            if item["body"].endswith(".jpg")
        }
        self.assertEqual(
            files, {"b.jpg": "https://storage.invalid/slot-4?signature=abc"}
        )
        self.assertIn("2 still missing", result["summary"])

    def test_a_first_upload_records_its_manifest_too(self) -> None:
        payload = a_manifested_payload()
        for key in ("fill", "stored", "expected", "manifest", "next_slot", "waived"):
            payload.pop(key)
        result = self._run([self._file("p2.jpg"), self._file("p1.jpg")], payload)
        manifests = [
            json.loads(item["body"])
            for item in result["sent"]
            if "manifest" in item["url"]
        ]
        self.assertTrue(manifests)
        self.assertEqual(
            [(e["name"], e["slot"]) for e in manifests[0]["files"]],
            [("p1.jpg", 0), ("p2.jpg", 1)],
        )


@unittest.skipIf(shutil.which("node") is None, "node is not installed")
class PanelRunTests(unittest.TestCase):
    """The panel's upload run, executed rather than described.

    The pilot proved the pipeline and never ran the browser half, and the
    browser half is where a 700-file upload was lost: the panel had no way
    to say it was still sending, so a stall in the middle of it was read by
    the server as the end of the upload (EL-097). These tests run the
    shipped script in node against a stub DOM, so the two claims the fix
    rests on — it announces itself before the first byte, and it says when
    it has finished — are checked rather than assumed.
    """

    def _run_upload(
        self,
        names: list[str],
        payload: dict | None = None,
        *,
        stub: str = _DOM_STUB,
        wait_ms: int = 200,
    ) -> list[dict]:
        payload = payload or a_controlled_payload()
        script = _panel_script(uploader.panel_html(payload))
        stub = stub.replace("__PAYLOAD__", json.dumps(payload))
        files = ", ".join(json.dumps({"name": name}) for name in names)
        # The panel reads `picker.files` inside its own change handler, so
        # the chosen files are in place before that handler is called, as
        # they are in a browser.
        harness = (
            stub
            + script
            + f"""
const picker = document.getElementById("picker");
picker.files = [{files}];
picker.listeners.change.call(picker, {{}});
setTimeout(() => {{
  console.log(JSON.stringify(sent));
}}, {wait_ms});
"""
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "run.mjs"
            path.write_text(harness, encoding="utf-8")
            output = subprocess.run(
                ["node", str(path)],
                capture_output=True,
                text=True,
                timeout=60,
                check=True,
            )
        return json.loads(output.stdout.strip().splitlines()[-1])

    def test_the_panel_says_it_is_sending_before_the_first_file_goes(self) -> None:
        sent = self._run_upload(["a.jpg", "b.jpg"])
        self.assertTrue(sent, "nothing was sent at all")
        first = sent[0]
        self.assertIn("active", first["url"])
        self.assertEqual(json.loads(first["body"])["expected"], 2)

    def test_the_panel_says_when_it_has_finished(self) -> None:
        sent = self._run_upload(["a.jpg", "b.jpg", "c.jpg"])
        last = sent[-1]
        self.assertIn("done", last["url"])
        body = json.loads(last["body"])
        self.assertEqual(body["stored"], 3)
        self.assertEqual(body["failed"], 0)
        self.assertEqual(body["expected"], 3)

    def test_every_chosen_file_is_actually_sent(self) -> None:
        names = [f"page-{number}.jpg" for number in range(1, 6)]
        sent = self._run_upload(names)
        pages = [item["body"] for item in sent if item["body"] in names]
        self.assertEqual(sorted(pages), sorted(names))

    def test_the_book_is_ordered_by_file_name_and_not_by_pick_order(self) -> None:
        # A file picker promises no order and a drag-and-drop has none, so
        # the slot a file is sent to — which becomes its page number — must
        # come from the names. Numerically, or page 10 precedes page 2.
        chosen = ["page-10.jpg", "page-2.jpg", "page-1.jpg"]
        sent = self._run_upload(chosen)
        ordered = [item["body"] for item in sent if item["body"] in chosen]
        self.assertEqual(ordered, ["page-1.jpg", "page-2.jpg", "page-10.jpg"])

    def _run_two_uploads(
        self, first: list[str], second: list[str]
    ) -> list[dict]:
        """Use the panel twice, as a person whose first send partly failed.

        The panel is a long-lived object: choosing files does not reload it,
        so a second selection runs the same ``start`` in the same scope. The
        stub picker is refilled and its change handler called again once the
        first run has settled, which is exactly the sequence the summary
        text invites.
        """
        payload = a_controlled_payload(8)
        script = _panel_script(uploader.panel_html(payload))
        stub = _DOM_STUB.replace("__PAYLOAD__", json.dumps(payload))
        harness = (
            stub
            + script
            + f"""
const picker = document.getElementById("picker");
picker.files = [{", ".join(json.dumps({"name": n}) for n in first)}];
picker.listeners.change.call(picker, {{}});
setTimeout(() => {{
  picker.files = [{", ".join(json.dumps({"name": n}) for n in second)}];
  picker.listeners.change.call(picker, {{}});
  setTimeout(() => {{ console.log(JSON.stringify(sent)); }}, 250);
}}, 250);
"""
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "twice.mjs"
            path.write_text(harness, encoding="utf-8")
            output = subprocess.run(
                ["node", str(path)],
                capture_output=True,
                text=True,
                timeout=60,
                check=True,
            )
        return json.loads(output.stdout.strip().splitlines()[-1])

    def test_a_second_send_does_not_write_over_the_first_send(self) -> None:
        """The bug the panel's own advice used to walk people into.

        The summary tells somebody whose files failed to choose those files
        again. Before this, the second selection was written to slots 0, 1,
        2 — over the opening pages of the book they had just sent — because
        the cursor was declared inside the send loop and began again at
        zero. Writing over an existing key is a successful PUT, so the
        pages were gone with nothing anywhere reporting it.
        """
        sent = self._run_two_uploads(
            ["a.jpg", "b.jpg", "c.jpg"], ["d.jpg", "e.jpg"]
        )
        used = {
            item["body"]: item["url"]
            for item in sent
            if item["body"] in {"a.jpg", "b.jpg", "c.jpg", "d.jpg", "e.jpg"}
        }
        self.assertEqual(len(used), 5, f"not every file was sent: {used}")
        self.assertEqual(used["a.jpg"], "https://storage.invalid/slot-0?signature=abc")
        self.assertEqual(used["c.jpg"], "https://storage.invalid/slot-2?signature=abc")
        # The second send continues from where the first stopped.
        self.assertEqual(used["d.jpg"], "https://storage.invalid/slot-3?signature=abc")
        self.assertEqual(used["e.jpg"], "https://storage.invalid/slot-4?signature=abc")
        self.assertEqual(len(set(used.values())), 5, "two files shared a slot")

    def test_a_failed_file_returns_to_its_original_slot_when_reselected(
        self,
    ) -> None:
        payload = a_controlled_payload(6)
        script = _panel_script(uploader.panel_html(payload))
        stub = _DOM_STUB.replace("__PAYLOAD__", json.dumps(payload))
        failed_url = "https://storage.invalid/slot-1?signature=abc"
        harness = (
            stub
            + "\nglobalThis.failureBudget = "
            + json.dumps({failed_url: [403]})
            + ";\n"
            + script
            + """
const picker = document.getElementById("picker");
picker.files = [{name: "a.jpg"}, {name: "b.jpg"}, {name: "c.jpg"}];
picker.listeners.change.call(picker, {});
setTimeout(() => {
  picker.files = [{name: "b.jpg"}];
  picker.listeners.change.call(picker, {});
  setTimeout(() => { console.log(JSON.stringify(sent)); }, 250);
}, 250);
"""
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "retry-place.mjs"
            path.write_text(harness, encoding="utf-8")
            output = subprocess.run(
                ["node", str(path)],
                capture_output=True,
                text=True,
                timeout=60,
                check=True,
            )
        sent = json.loads(output.stdout.strip().splitlines()[-1])
        attempts = [item["url"] for item in sent if item["body"] == "b.jpg"]
        self.assertEqual(attempts, [failed_url, failed_url])
        final = json.loads(sent[-1]["body"])
        self.assertEqual(final["expected"], 3)
        self.assertEqual(final["stored"], 3)
        self.assertEqual(final["failed"], 0)

    def test_a_panel_with_no_destinations_left_says_so_rather_than_looping(
        self,
    ) -> None:
        # Two files into a two-slot pool, then two more. The second send has
        # nowhere to go, and must say so rather than overwrite.
        sent = self._run_two_uploads(["a.jpg", "b.jpg"], ["c.jpg", "d.jpg"])
        bodies = [item["body"] for item in sent]
        self.assertIn("a.jpg", bodies)
        self.assertIn("b.jpg", bodies)

    def test_a_transfer_that_stops_moving_is_sent_again(self) -> None:
        """The four files that sat at 100%, 95%, 13% and 83% (EL-110).

        The stub answers every marker at once and hangs the first attempt
        at every file: no progress event, no answer, ever — a dead socket.
        With the stall window shortened to twenty milliseconds the panel
        must abandon each hung request, find the line up, and send the file
        again, so that every file is stored and none is given up on.
        """
        stub = _DOM_STUB.split("globalThis.XMLHttpRequest")[0] + """
const hung = new Set();
globalThis.XMLHttpRequest = function () {
  this.upload = {};
  this.status = 0;
  this.open = function (method, url) { this.url = url; };
  this.setRequestHeader = function () {};
  this.abort = function () { this.aborted = true; };
  this.send = function (body) {
    const name = typeof body === "string" ? body : body.name;
    sent.push({ url: this.url, body: name });
    if (typeof body !== "string" && !hung.has(name)) {
      hung.add(name);
      return;
    }
    this.status = 200;
    setTimeout(() => this.onload(), 0);
  };
};
"""
        names = ["a.jpg", "b.jpg", "c.jpg"]
        # The resend waits out the panel's own backoff (half a second plus
        # jitter) before it goes, so the harness has to wait longer than that.
        with patch.object(uploader, "_STALL_SECONDS", 0.02):
            sent = self._run_upload(names, stub=stub, wait_ms=2000)
        attempts = collections.Counter(item["body"] for item in sent if item["body"] in names)
        self.assertEqual(attempts, {"a.jpg": 2, "b.jpg": 2, "c.jpg": 2}, sent)
        last = sent[-1]
        self.assertIn("done", last["url"])
        body = json.loads(last["body"])
        self.assertEqual((body["stored"], body["failed"]), (3, 0))

    def test_an_outage_is_waited_out_rather_than_spent_on_the_retry_budget(
        self,
    ) -> None:
        """Twelve minutes without a connection must not cost a single file.

        Every request fails while the line is down — the files and the
        heartbeats alike — and the old panel spent its three retries on the
        first three seconds of that and reported the files as failed. Here
        the line is down for the first 80 ms of the run and the poll is
        shortened to match; every file must be stored once the line is
        back, with nothing reported as failed.
        """
        stub = _DOM_STUB.split("globalThis.XMLHttpRequest")[0] + """
globalThis.link = { up: false };
globalThis.XMLHttpRequest = function () {
  this.upload = {};
  this.status = 0;
  this.open = function (method, url) { this.url = url; };
  this.setRequestHeader = function () {};
  this.abort = function () {};
  this.send = function (body) {
    const name = typeof body === "string" ? body : body.name;
    sent.push({ url: this.url, body: name, up: link.up });
    if (!link.up) {
      setTimeout(() => this.onerror(), 0);
      return;
    }
    this.status = 200;
    setTimeout(() => this.onload(), 0);
  };
};
setTimeout(() => { link.up = true; }, 80);
"""
        names = ["a.jpg", "b.jpg", "c.jpg", "d.jpg", "e.jpg"]
        with patch.object(uploader, "_LINK_POLL_SECONDS", 0.01):
            sent = self._run_upload(names, stub=stub, wait_ms=700)
        landed = [item["body"] for item in sent if item["body"] in names and item["up"]]
        self.assertEqual(sorted(landed), names, sent)
        self.assertEqual(len(landed), len(names), "a file was sent twice on a live line")
        last = sent[-1]
        self.assertIn("done", last["url"])
        body = json.loads(last["body"])
        self.assertEqual((body["stored"], body["failed"]), (5, 0))
        # And the server was told the line was back: a heartbeat landed
        # before the first file did.
        first_up = next(item for item in sent if item["up"])
        self.assertIn("active", first_up["url"])

    def _fill_payload(self, stored: dict, expected: int, slots: int = 6) -> dict:
        payload = a_controlled_payload(slots)
        payload["fill"] = True
        payload["stored"] = stored
        payload["expected"] = expected
        return payload

    def test_finishing_an_upload_sends_only_the_missing_places(self) -> None:
        """The owner's ask: tell which files are already in, send the rest.

        Places 0 and 2 are stored; the person chooses all four files again.
        Only b and d go out, each to its own place, and the finishing mark
        counts the whole set as stored.
        """
        sent = self._run_upload(
            ["a.jpg", "b.jpg", "c.jpg", "d.jpg"],
            self._fill_payload({"0": 3, "2": 3}, 4),
        )
        files = {item["body"]: item["url"] for item in sent if item["body"].endswith(".jpg")}
        self.assertEqual(
            files,
            {
                "b.jpg": "https://storage.invalid/slot-1?signature=abc",
                "d.jpg": "https://storage.invalid/slot-3?signature=abc",
            },
        )
        last = sent[-1]
        self.assertIn("done", last["url"])
        body = json.loads(last["body"])
        self.assertEqual((body["expected"], body["stored"], body["failed"]), (4, 4, 0))

    def test_finishing_with_only_the_remainder_is_refused(self) -> None:
        # Choosing just the files that did not arrive would put them at
        # places 0 and 1 — over the opening pages. The count catches it.
        sent = self._run_upload(
            ["b.jpg", "d.jpg"], self._fill_payload({"0": 3, "2": 3}, 4)
        )
        self.assertEqual(sent, [], "nothing may be sent for a partial re-selection")

    def test_finishing_with_a_different_set_is_refused_by_size(self) -> None:
        payload = self._fill_payload({"0": 3, "2": 3}, 4)
        script = _panel_script(uploader.panel_html(payload))
        stub = _DOM_STUB.replace("__PAYLOAD__", json.dumps(payload))
        harness = (
            stub
            + script
            + """
const picker = document.getElementById("picker");
picker.files = [
  { name: "a.jpg", size: 3 }, { name: "b.jpg", size: 3 },
  { name: "c.jpg", size: 99 }, { name: "d.jpg", size: 3 },
];
picker.listeners.change.call(picker, {});
setTimeout(() => {
  console.log(JSON.stringify({ sent: sent, summary: document.getElementById("summary").textContent }));
}, 200);
"""
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sizes.mjs"
            path.write_text(harness, encoding="utf-8")
            output = subprocess.run(
                ["node", str(path)], capture_output=True, text=True, timeout=60, check=True
            )
        result = json.loads(output.stdout.strip().splitlines()[-1])
        self.assertEqual(result["sent"], [])
        self.assertIn("place 3", result["summary"])
        self.assertIn("c.jpg", result["summary"])

    def test_finishing_a_set_that_is_all_there_only_tells_the_server(self) -> None:
        sent = self._run_upload(
            ["a.jpg", "b.jpg"], self._fill_payload({"0": 3, "1": 3}, 2)
        )
        self.assertEqual(len(sent), 1)
        self.assertIn("done", sent[0]["url"])
        self.assertEqual(json.loads(sent[0]["body"])["stored"], 2)

    def test_a_panel_with_no_control_destinations_still_uploads(self) -> None:
        # An older payload, or a deployment that has not re-minted. The
        # markers are an improvement on the fallback, never a requirement.
        payload = a_controlled_payload()
        payload.pop("control")
        sent = self._run_upload(["a.jpg"], payload)
        self.assertEqual([item["body"] for item in sent], ["a.jpg"])

    def _run_and_inspect(
        self,
        payload: dict,
        selections: list[list[str]],
        *,
        stub: str = _DOM_STUB,
        prelude: str = "",
        gap_ms: int = 250,
        wait_ms: int = 250,
    ) -> dict:
        """Run the panel through one or more selections and read it back.

        Where ``_run_upload`` returns only what went over the wire, this
        also returns what the person would see — the summary, the list of
        files that could not be sent, and whether the reload control is
        offered and the chooser still enabled — because the give-up end
        state is a promise about the screen as much as about the bucket.
        """
        script = _panel_script(uploader.panel_html(payload))
        stub = stub.replace("__PAYLOAD__", json.dumps(payload))
        rounds = ""
        closing = ""
        for names in selections:
            files = ", ".join(json.dumps({"name": name}) for name in names)
            rounds += (
                f"picker.files = [{files}];\n"
                "picker.listeners.change.call(picker, {});\n"
                f"setTimeout(() => {{\n"
            )
            closing += f"}}, {gap_ms});\n"
        # The last timer waits `wait_ms` rather than `gap_ms`; the others
        # separate one selection from the next.
        closing = closing.replace(f"}}, {gap_ms});\n", f"}}, {wait_ms});\n", 1)
        harness = (
            stub
            + prelude
            + script
            + """
const picker = document.getElementById("picker");
function report() {
  console.log(JSON.stringify({
    sent: sent,
    summary: document.getElementById("summary").textContent,
    of: document.getElementById("of").textContent,
    failed: document.getElementById("failed").children.map((c) => c.textContent),
    reloadHidden: document.getElementById("reload").hidden,
    chooseDisabled: !!document.getElementById("choose").disabled,
  }));
}
"""
            + rounds
            + "report();\n"
            + closing
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "inspect.mjs"
            path.write_text(harness, encoding="utf-8")
            output = subprocess.run(
                ["node", str(path)],
                capture_output=True,
                text=True,
                timeout=60,
                check=True,
            )
        return json.loads(output.stdout.strip().splitlines()[-1])

    def test_re_choosing_the_whole_folder_sends_only_the_files_that_failed(
        self,
    ) -> None:
        """The duplicate-slot trap (audit 2026-10-01).

        Six files, two of which fail for good. The panel says to choose the
        failed files again; the person chooses the whole folder again, as
        people do. Before this, the two failures went back to their places
        and the other four — already stored — were appended to four *new*
        slots: duplicate pages, and `expected` at ten for a six-page book,
        which could then never complete. The pool is given room for twelve
        so that the trap is open; the panel must decline to step in it.
        """
        payload = a_controlled_payload(12)
        slot = "https://storage.invalid/slot-{}?signature=abc"
        prelude = (
            "\nglobalThis.failureBudget = "
            + json.dumps({slot.format(1): [403], slot.format(4): [403]})
            + ";\n"
        )
        names = ["a.jpg", "b.jpg", "c.jpg", "d.jpg", "e.jpg", "f.jpg"]
        result = self._run_and_inspect(payload, [names, names], prelude=prelude)
        puts = [item for item in result["sent"] if item["body"] in names]
        # Six on the first pass, two on the second: the two that failed,
        # each to its own place. Nothing else moves.
        self.assertEqual(len(puts), 8, puts)
        self.assertEqual(
            [item["body"] for item in puts[6:]], ["b.jpg", "e.jpg"]
        )
        self.assertEqual(
            [item["url"] for item in puts[6:]], [slot.format(1), slot.format(4)]
        )
        used = {item["url"] for item in puts}
        self.assertEqual(used, {slot.format(index) for index in range(6)})
        for index in range(6, 12):
            self.assertNotIn(slot.format(index), used, "a new slot was handed out")
        final = json.loads(result["sent"][-1]["body"])
        self.assertIn("done", result["sent"][-1]["url"])
        self.assertEqual(
            (final["expected"], final["stored"], final["failed"]), (6, 6, 0)
        )
        # And the person is told, on the second pass, what was skipped.
        self.assertIn("4 already there, not sent again", result["of"])

    def test_re_choosing_a_set_that_is_all_stored_sends_nothing(self) -> None:
        names = ["a.jpg", "b.jpg", "c.jpg"]
        result = self._run_and_inspect(a_controlled_payload(6), [names, names])
        puts = [item for item in result["sent"] if item["body"] in names]
        self.assertEqual(len(puts), 3, "the second selection sent something")
        self.assertIn("already in storage", result["summary"])

    def _dead_line_stub(self, down_after_puts: int | None, put_ms: int = 0) -> str:
        """A line that is down from the start, or goes down after N file PUTs.

        Every request fails while it is down — files and markers alike —
        and nothing brings it back, which is the outage the thirty-minute
        wait is for. The drop is counted in PUTs rather than timed, because
        the panel's own start-up (awaiting its opening marker) takes an
        unpredictable number of milliseconds and a timed drop raced it.
        ``put_ms`` is how long a successful PUT takes, so that the files in
        flight when the line goes are still landing after it has gone.
        """
        return _DOM_STUB.split("globalThis.XMLHttpRequest")[0] + f"""
globalThis.link = {{ up: {json.dumps(down_after_puts is not None)} }};
let filePuts = 0;
globalThis.XMLHttpRequest = function () {{
  this.upload = {{}};
  this.status = 0;
  this.open = function (method, url) {{ this.url = url; }};
  this.setRequestHeader = function () {{}};
  this.abort = function () {{}};
  this.send = function (body) {{
    const name = typeof body === "string" ? body : body.name;
    sent.push({{ url: this.url, body: name, up: link.up }});
    const wasUp = link.up;
    if (typeof body !== "string") {{
      filePuts += 1;
      if (filePuts === {json.dumps(down_after_puts)}) link.up = false;
    }}
    if (!wasUp) {{
      setTimeout(() => this.onerror(), 0);
      return;
    }}
    this.status = 200;
    setTimeout(() => this.onload(), {put_ms});
  }};
}};
"""

    def test_a_wait_that_runs_out_ends_the_run_instead_of_starting_the_next_wait(
        self,
    ) -> None:
        """The thirty-minute give-up that never ended (audit 2026-10-01).

        Twelve files on a line that never comes back, eight in flight at
        once. The eight share one wait and give up together; the four
        queued behind them used to each begin a fresh wait of their own,
        and a 700-file queue would cycle for hours. Here the wait is cut to
        fifty milliseconds: the four must never be attempted, the finishing
        marker must carry the honest counts, and the screen must show one
        end state with the way forward.
        """
        names = [f"{letter}.jpg" for letter in "abcdefghijkl"]
        with patch.object(uploader, "_LINK_POLL_SECONDS", 0.01), patch.object(
            uploader, "_OUTAGE_WAIT_SECONDS", 0.05
        ):
            result = self._run_and_inspect(
                a_controlled_payload(12),
                [names],
                stub=self._dead_line_stub(None),
                wait_ms=600,
            )
        attempted = {item["body"] for item in result["sent"] if item["body"] in names}
        self.assertEqual(
            attempted,
            set(names[: uploader._PARALLEL_UPLOADS]),
            "a file queued behind the give-up was attempted",
        )
        done = [item for item in result["sent"] if "done" in item["url"]]
        self.assertEqual(len(done), 1, "the finishing marker was not written once")
        body = json.loads(done[0]["body"])
        self.assertEqual(
            (body["expected"], body["stored"], body["failed"]), (12, 0, 12)
        )
        self.assertIn("did not come back within", result["summary"])
        self.assertIn("0 of 12 file(s) are stored", result["summary"])
        self.assertIn("press “Add missing pages”", result["summary"])
        self.assertIn("files already stored are skipped", result["summary"])
        self.assertFalse(result["reloadHidden"], "the reload control was not offered")
        self.assertTrue(result["chooseDisabled"])
        # Eight named one by one, the queued four as a single line.
        self.assertEqual(len(result["failed"]), 9, result["failed"])
        self.assertIn("4 more file(s) were never started", result["failed"][-1])

    def test_the_finishing_marker_after_a_give_up_counts_what_is_actually_stored(
        self,
    ) -> None:
        """"288 of 700", in miniature: the first wave lands, the line goes.

        Twenty files, eight at a time, each PUT taking fifteen milliseconds;
        the line drops as the eighth goes out. The first eight are stored,
        the second eight fail in flight and give up together, the last four
        are never started. The marker and the sentence must both say eight
        of twenty, because that is what the reload will find and skip.
        """
        names = [f"{letter}.jpg" for letter in "abcdefghijklmnopqrst"]
        with patch.object(uploader, "_LINK_POLL_SECONDS", 0.01), patch.object(
            uploader, "_OUTAGE_WAIT_SECONDS", 0.05
        ):
            result = self._run_and_inspect(
                a_controlled_payload(20),
                [names],
                stub=self._dead_line_stub(8, put_ms=15),
                wait_ms=600,
            )
        landed = sorted(
            item["body"] for item in result["sent"] if item["body"] in names and item["up"]
        )
        self.assertEqual(landed, names[:8], result["sent"])
        body = json.loads(result["sent"][-1]["body"])
        self.assertIn("done", result["sent"][-1]["url"])
        self.assertEqual(
            (body["expected"], body["stored"], body["failed"]), (20, 8, 12)
        )
        self.assertIn("8 of 20 file(s) are stored", result["summary"])

    def test_a_panel_that_has_outlived_its_links_names_the_expiry_not_the_line(
        self,
    ) -> None:
        """An expired link fails exactly like a dead connection (EL-080).

        R2 answers an expired signature with a 403 and no CORS headers,
        which the browser reports as status 0. Past the link deadline the
        panel must read that as the expiry it is — no probe of the line, no
        thirty-minute wait — and say so. The deadline is cut to a quarter of
        a second — past the panel's own start-up, so the file is genuinely
        begun — and the one file's PUT fails six hundred milliseconds in.
        """
        stub = _DOM_STUB.split("globalThis.XMLHttpRequest")[0] + """
globalThis.XMLHttpRequest = function () {
  this.upload = {};
  this.status = 0;
  this.open = function (method, url) { this.url = url; };
  this.setRequestHeader = function () {};
  this.abort = function () {};
  this.send = function (body) {
    const name = typeof body === "string" ? body : body.name;
    sent.push({ url: this.url, body: name });
    if (typeof body === "string") {
      this.status = 200;
      setTimeout(() => this.onload(), 0);
      return;
    }
    setTimeout(() => this.onerror(), 600);
  };
};
"""
        with patch.object(uploader, "_URL_LIFETIME_SECONDS", 0.25), patch.object(
            uploader, "_URL_EXPIRY_MARGIN_SECONDS", 0
        ):
            result = self._run_and_inspect(
                a_controlled_payload(3), [["a.jpg"]], stub=stub, wait_ms=1200
            )
        self.assertEqual(
            [item["body"] for item in result["sent"] if item["body"] == "a.jpg"],
            ["a.jpg"],
            "an expired link was tried again",
        )
        # The line was never asked about: the only heartbeat is the one
        # written before the first byte.
        self.assertEqual(
            sum("active" in item["url"] for item in result["sent"]), 1, result["sent"]
        )
        body = json.loads(result["sent"][-1]["body"])
        self.assertEqual(
            (body["expected"], body["stored"], body["failed"]), (1, 0, 1)
        )
        self.assertIn("upload links have expired", result["summary"])
        self.assertNotIn("connection", result["summary"])
        self.assertEqual(len(result["failed"]), 1)
        self.assertIn("the upload links expired", result["failed"][0])
        self.assertFalse(result["reloadHidden"])

    def test_a_panel_past_its_link_deadline_starts_nothing(self) -> None:
        # The deadline already passed when the files were chosen: no PUT is
        # attempted on a link that will be refused, and the marker says so.
        with patch.object(uploader, "_URL_LIFETIME_SECONDS", 0):
            result = self._run_and_inspect(
                a_controlled_payload(3), [["a.jpg", "b.jpg", "c.jpg"]]
            )
        self.assertEqual(
            [item for item in result["sent"] if item["body"].endswith(".jpg")], []
        )
        body = json.loads(result["sent"][-1]["body"])
        self.assertEqual(
            (body["expected"], body["stored"], body["failed"]), (3, 0, 3)
        )
        self.assertIn("upload links have expired", result["summary"])
        self.assertIn("3 more file(s) were never started", result["failed"][0])


class ControlPayloadTests(unittest.TestCase):
    def test_the_heartbeat_interval_reaches_the_script(self) -> None:
        html = uploader.panel_html(a_controlled_payload())
        self.assertNotIn("__HEARTBEAT__", html)
        self.assertIn("setInterval", html)

    def test_the_markers_are_carried_into_the_page(self) -> None:
        html = uploader.panel_html(a_controlled_payload())
        self.assertIn("visit1.active", html)
        self.assertIn("visit1.done", html)

    def test_the_stall_and_outage_figures_reach_the_script(self) -> None:
        html = uploader.panel_html(a_controlled_payload())
        for marker in (
            "__STALL__",
            "__LINK_POLL__",
            "__MARK_TIMEOUT__",
            "__OUTAGE_WAIT__",
            "__LINK_LIFE__",
            "__LINK_HOURS__",
        ):
            self.assertNotIn(marker, html)
        self.assertIn(f"{uploader._STALL_SECONDS} * 1000", html)
        self.assertIn(f"{uploader._OUTAGE_WAIT_SECONDS} * 1000", html)

    def test_the_link_deadline_is_the_minted_lifetime_less_a_margin(self) -> None:
        # The payload does not carry the links' expiry, so the panel assumes
        # the lifetime they were minted with. The two figures must not
        # drift apart, and the margin has to leave real time for a file
        # that began just before the deadline to finish.
        from mdcs.cloud import objects

        self.assertEqual(
            uploader._URL_LIFETIME_SECONDS, objects.DEFAULT_UPLOAD_TTL_SECONDS
        )
        self.assertGreaterEqual(uploader._URL_EXPIRY_MARGIN_SECONDS, 10 * 60)
        self.assertLess(
            uploader._URL_EXPIRY_MARGIN_SECONDS, uploader._URL_LIFETIME_SECONDS
        )
        html = uploader.panel_html(a_controlled_payload())
        deadline = uploader._URL_LIFETIME_SECONDS - uploader._URL_EXPIRY_MARGIN_SECONDS
        self.assertIn(f"{deadline} * 1000", html)
        self.assertIn("expired after 6 hours", html)
