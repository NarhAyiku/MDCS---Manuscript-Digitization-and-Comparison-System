"""Replace Streamlit's connection error with MDCS wording.

When the server stops answering, Streamlit opens a dialog of its own that
says "Streamlit server is not responding. Are you connected to the internet?"
Two things are wrong with that for MDCS. It names a framework the owner of a
book has never heard of, and on a local run it blames the internet for a
server sitting on the same machine, sending people to check a network that
was never involved. (Streamlit only offers its gentler "is it still running?"
wording when the host is literally ``localhost``; ``127.0.0.1`` is the same
machine but a different string, so a local MDCS run gets the internet
message.)

The replacement has to be client-side. The dialog appears precisely when
Python has stopped answering, so nothing rendered by Python can be involved
in showing it — by the time it matters, ``st.error`` and every other server
call are unreachable. What can still run is JavaScript already sitting in the
browser, so this module installs a small observer once per page and lets it
wait there.

CSS alone cannot do it either: the dialog carries no attribute distinguishing
a connection failure from any other dialog, and CSS cannot match on text. The
observer reads the text, and rewrites only a dialog carrying one of
Streamlit's known connection phrases, so any other dialog is left untouched.

The script reaches the app's document through ``window.parent``. Streamlit
renders ``components.v1.html`` into a ``srcdoc`` iframe sandboxed with
``allow-same-origin`` and ``allow-scripts``, which keeps it same-origin with
the page that holds it.
"""

from __future__ import annotations

import json

from mdcs.browser_script import run_in_browser

#: Streamlit's own connection wording, in the three forms it can take. Matching
#: on these keeps the rewrite off every other dialog. They are checked as
#: substrings so a version that repunctuates a sentence still matches.
_STREAMLIT_PHRASES = (
    "Streamlit server is not responding",
    "Is Streamlit still running",
    "Cannot connect to Streamlit",
)

_TITLE = "MDCS lost its connection"

_BODY = (
    "The MDCS workspace stopped answering this tab. Nothing you have read "
    "or saved is lost — your pages are kept on the server, not in this "
    "browser tab. Reload to pick up where you left off."
)

#: The other thing Streamlit shows: "Connection error — Connection failed
#: with status 502, and response """. It is not an outage. It is the moment
#: during a deploy when the old server has gone and the new one is not yet
#: answering, or a connection that paused; Streamlit keeps retrying and
#: takes the box down itself once it is through. The person needs to know
#: that, in plain words, and needs nothing else — a status code is for the
#: log (EL-155). Only the sentence is matched, never the title, because
#: "Connection error" is also the outage dialog's title.
_RECONNECT_PHRASES = ("Connection failed with status",)

_RECONNECT_TITLE = "Reconnecting…"

_RECONNECT_BODY = (
    "MDCS is updating, or your connection paused. Nothing is lost — your "
    "work is kept on the server, not in this tab. This clears by itself in "
    "a moment."
)

#: How long a "reconnecting" notice stands before it offers a reload. A
#: deploy's hand-over takes seconds; a minute without the link coming back
#: is something the person should be able to act on.
_RELOAD_AFTER_SECONDS = 60

_SCRIPT = """
<script>
(function () {
  var doc;
  try { doc = window.parent.document; } catch (e) { return; }
  if (!doc || doc.getElementById("mdcs-connection-notice")) { return; }

  // A marker in the parent so a rerun, which builds this iframe again, does
  // not install a second observer on the same document.
  var marker = doc.createElement("meta");
  marker.id = "mdcs-connection-notice";
  doc.head.appendChild(marker);

  var PHRASES = __PHRASES__;
  var TITLE = __TITLE__;
  var BODY = __BODY__;
  var RECONNECT_PHRASES = __RECONNECT_PHRASES__;
  var RECONNECT_TITLE = __RECONNECT_TITLE__;
  var RECONNECT_BODY = __RECONNECT_BODY__;
  var RELOAD_AFTER = __RELOAD_AFTER__ * 1000;

  function anyOf(text, phrases) {
    for (var i = 0; i < phrases.length; i++) {
      if (text.indexOf(phrases[i]) !== -1) { return true; }
    }
    return false;
  }

  // Which of Streamlit's two connection boxes this is: "outage" for the
  // server not responding, "reconnect" for a failed attempt while it is
  // still trying, null for any other dialog. The outage phrases are asked
  // first, because both boxes carry the title "Connection error".
  function kindOf(text) {
    if (anyOf(text, PHRASES)) { return "outage"; }
    if (anyOf(text, RECONNECT_PHRASES)) { return "reconnect"; }
    return null;
  }

  function matches(text) {
    return anyOf(text, PHRASES) || anyOf(text, RECONNECT_PHRASES);
  }

  function rewrite(dialog) {
    if (dialog.dataset.mdcsRewritten === "1") { return; }
    var kind = kindOf(dialog.textContent || "");
    if (!kind) { return; }
    dialog.dataset.mdcsRewritten = "1";
    var title = kind === "reconnect" ? RECONNECT_TITLE : TITLE;
    var body = kind === "reconnect" ? RECONNECT_BODY : BODY;

    var heading = dialog.querySelector('[slot="title"]');
    if (heading) { heading.textContent = title; }

    // The local-run variant carries a code block telling the reader to run
    // `streamlit run yourscript.py`, which is not a thing an MDCS user owns.
    var blocks = dialog.querySelectorAll("pre, code");
    for (var i = 0; i < blocks.length; i++) {
      blocks[i].style.display = "none";
    }

    // Replace the sentence itself wherever it sits, without disturbing the
    // dialog's own structure or its close button.
    var walker = doc.createTreeWalker(dialog, NodeFilter.SHOW_TEXT, null);
    var node, replaced = false;
    while ((node = walker.nextNode())) {
      if (matches(node.data)) {
        node.data = replaced ? "" : body;
        replaced = true;
      }
    }
    if (!replaced) { return; }

    // An outage gets the reload button at once. A reconnect gets it only
    // if the box is still standing after RELOAD_AFTER — Streamlit takes
    // it down itself the moment the link is back, and a button that
    // appears and vanishes within seconds is noise.
    if (kind === "reconnect") {
      setTimeout(function () {
        if (doc.contains(dialog)) { addReload(dialog); }
      }, RELOAD_AFTER);
      return;
    }
    addReload(dialog);
  }

  function addReload(dialog) {
    if (!dialog.querySelector(".mdcs-reload")) {
      var button = doc.createElement("button");
      button.className = "mdcs-reload";
      button.textContent = "Reload MDCS";
      button.style.cssText =
        "margin-top:1rem;padding:.5rem 1rem;border-radius:.5rem;" +
        "border:1px solid rgba(255,255,255,.35);background:transparent;" +
        "color:inherit;font:inherit;cursor:pointer;";
      button.addEventListener("click", function () {
        window.parent.location.reload();
      });
      var heading = dialog.querySelector('[slot="title"]');
      (heading && heading.parentNode ? heading.parentNode : dialog).appendChild(button);
    }
  }

  function scan(root) {
    if (!root || root.nodeType !== 1) { return; }
    var SELECTOR = '[data-testid="stDialog"], [role="dialog"], [role="alertdialog"]';
    if (root.matches && root.matches(SELECTOR)) {
      rewrite(root);
    }
    if (!root.querySelectorAll) { return; }
    var found = root.querySelectorAll(SELECTOR);
    for (var i = 0; i < found.length; i++) { rewrite(found[i]); }
  }

  new MutationObserver(function (records) {
    for (var i = 0; i < records.length; i++) {
      var added = records[i].addedNodes;
      for (var j = 0; j < added.length; j++) { scan(added[j]); }
    }
  }).observe(doc.body, { childList: true, subtree: true });

  scan(doc.body);

  // This component draws nothing. Streamlit still lays out a block for it,
  // so the block is removed rather than left as a gap in the page.
  try {
    var host = window.frameElement;
    while (host && host.parentElement) {
      host = host.parentElement;
      if (host.dataset && host.dataset.testid === "stElementContainer") {
        host.style.display = "none";
        break;
      }
    }
  } catch (e) { /* layout only; never worth breaking the notice for */ }
})();
</script>
"""


def _script() -> str:
    """The script with MDCS's wording substituted in.

    The wording is encoded as JSON rather than pasted in, so an apostrophe in
    a sentence cannot end a JavaScript string and break the whole notice.
    """

    return (
        _SCRIPT.replace("__PHRASES__", json.dumps(list(_STREAMLIT_PHRASES)))
        .replace("__TITLE__", json.dumps(_TITLE))
        .replace("__BODY__", json.dumps(_BODY))
        .replace("__RECONNECT_PHRASES__", json.dumps(list(_RECONNECT_PHRASES)))
        .replace("__RECONNECT_TITLE__", json.dumps(_RECONNECT_TITLE))
        .replace("__RECONNECT_BODY__", json.dumps(_RECONNECT_BODY))
        .replace("__RELOAD_AFTER__", str(int(_RELOAD_AFTER_SECONDS)))
    )


def _embed(script: str) -> None:
    """Put the script on the page, the one way that is known to work.

    This used to prefer ``st.iframe`` and fall back to ``components.v1.html``;
    ``st.iframe`` refuses a zero height, so the notice was never installed
    on a Streamlit that had it (EL-149).
    """

    run_in_browser(script)


def render_connection_notice() -> None:
    """Install the rewrite once for this page.

    Safe to call on every rerun: the script leaves a marker in the document
    and returns immediately if it is already there.
    """

    try:
        _embed(_script())
    except Exception:
        # Cosmetic only. A failure here must never stop the app drawing.
        pass


__all__ = ["render_connection_notice"]
