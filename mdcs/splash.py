"""The branded moment between a click on the home page and the workspace.

A door on the public home page is a plain link into the application
(``/?app=manuscript``), so every click is a full page load of Streamlit's
HTML shell. The shell is 7 KB and says nothing; the 2 MB of JavaScript that
draws the page comes after it, then a WebSocket, then the script's first
element. For the length of that — one to three seconds from Ghana to
Frankfurt, longer on a slow link — the visitor saw the framework's own
placeholder: grey bars on a near-black page in the browser's dark mode,
no name, no mark, nothing that said MDCS. The framework does not even draw
those bars until half a second has passed; before them the page is simply
blank.

This module is the one description of what shows instead. Two pages carry
it:

- the application's shell, rewritten at image-build time by
  ``scripts/brand_app_shell.py``, where it is the first thing the browser
  paints and the last thing it removes, once the workspace has drawn its
  first element; and
- the public pages, built by ``scripts/build_site.py``, where it sits hidden
  and is shown the instant a door is clicked, so the moment before the
  shell arrives looks the same as the moment after.

Because both pages carry the same markup and the same stylesheet, the
hand-over from one document to the next is invisible: the seal stays where
it was. The appearance is settled before the first paint by the same rule
the public pages use — the ``mdcs-theme`` cookie, then the machine's own
setting — so a visitor who chose Dark never sees a cream flash, and one who
chose Light never sees a black one.

Nothing here depends on Streamlit or on the site's stylesheet. The colours
are the application's own (``mdcs.styles.palette``), restated so that this
file can be read by the build scripts without importing the application;
``tests/test_splash.py`` holds the two to the same values.
"""

from __future__ import annotations

from pathlib import Path

#: The page and text colours of each appearance, as ``mdcs.styles.palette``
#: gives them. ``muted`` is the small type under the name.
PALETTE = {
    "light": {"page": "#F6F6F2", "text": "#20221E", "muted": "#5F6359"},
    "dark": {"page": "#171915", "text": "#F2F3ED", "muted": "#B9BCAF"},
}

#: The same serif the sidebar's wordmark uses (``mdcs.styles.BRAND_SERIF``).
SERIF = (
    "'Iowan Old Style', 'Palatino Linotype', Palatino, 'Book Antiqua', "
    "Georgia, 'Times New Roman', serif"
)

NAME = "MDCS"
FULL_NAME = "Manuscript Digitization &amp; Comparison System"

#: What the note under the mark says, by the product the address names.
#: ``None`` is the wording for an address that names no product.
WORDING = {
    "manuscript": "Opening the Manuscript Workspace…",
    "ebook": "Opening the E-Book Studio…",
    None: "Opening MDCS…",
}

#: How long the shell keeps the splash up with nothing drawn behind it
#: before giving way regardless. Streamlit's own "cannot connect" dialog
#: appears well inside this, and the dismisser watches for it too, so this
#: is a floor under a failure nobody anticipated, not the usual path.
GIVE_UP_AFTER_MS = 15000

_BRANDING = Path(__file__).resolve().parent.parent / "assets" / "branding"


def mark_svg() -> str:
    """The seal, inline, so it paints with the page and needs no request.

    The gradient's id is renamed so that the mark can share a document with
    the master file should both ever be inlined together.
    """
    try:
        svg = (_BRANDING / "mdcs_logo.svg").read_text(encoding="utf-8")
    except OSError:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96">'
            '<rect width="96" height="96" rx="22" fill="#3E402F"/>'
            '<circle cx="48" cy="48" r="28" fill="none" stroke="#F7F7F2" '
            'stroke-width="4"/></svg>'
        )
    svg = svg.replace('id="tile"', 'id="mdcs-splash-tile"').replace(
        "url(#tile)", "url(#mdcs-splash-tile)"
    )
    svg = svg.replace("<svg ", '<svg class="mdcs-splash__mark" aria-hidden="true" ', 1)
    return svg.strip()


def markup(*, hidden: bool) -> str:
    """The splash itself. ``hidden`` is how the public pages carry it."""
    attr = " hidden" if hidden else ""
    return f"""<div id="mdcs-splash" role="status" aria-live="polite"{attr}>
  <div class="mdcs-splash__card">
    {mark_svg()}
    <div class="mdcs-splash__name">{NAME}</div>
    <div class="mdcs-splash__full">{FULL_NAME}</div>
    <p class="mdcs-splash__note" id="mdcs-splash-note">{WORDING[None]}</p>
    <div class="mdcs-splash__rail" aria-hidden="true"><span></span></div>
  </div>
</div>"""


def css() -> str:
    """The splash's stylesheet, complete in itself.

    It is written to need nothing from the page around it: its own font
    stack, its own colours, its own z-order above whatever the framework or
    the site draws. The dark appearance is declared twice, the way the site
    does it — once for a machine set to dark when no choice was made here,
    once for a choice of Dark that must win over a light machine.
    """
    light, dark = PALETTE["light"], PALETTE["dark"]
    dark_rules = (
        f"background:{dark['page']};color:{dark['text']};"
        f"--mdcs-splash-muted:{dark['muted']};"
    )
    return f"""#mdcs-splash{{position:fixed;inset:0;z-index:2147483000;display:flex;align-items:center;justify-content:center;margin:0;padding:1rem;box-sizing:border-box;background:{light['page']};color:{light['text']};--mdcs-splash-muted:{light['muted']};font-family:{SERIF};text-align:center;opacity:1;transition:opacity .28s ease}}
#mdcs-splash[hidden]{{display:none}}
#mdcs-splash.is-leaving{{opacity:0;pointer-events:none}}
html[data-theme="dark"] #mdcs-splash{{{dark_rules}}}
@media (prefers-color-scheme: dark){{html:not([data-theme="light"]) #mdcs-splash{{{dark_rules}}}}}
.mdcs-splash__card{{display:flex;flex-direction:column;align-items:center;transform:translateY(-4vh)}}
.mdcs-splash__mark{{width:4.5rem;height:4.5rem;border-radius:1.05rem;box-shadow:0 6px 24px rgba(0,0,0,.18);animation:mdcs-splash-breathe 2.2s ease-in-out infinite}}
.mdcs-splash__name{{margin-top:1.1rem;font-size:1.9rem;line-height:1;font-weight:600;letter-spacing:.14em}}
.mdcs-splash__full{{margin-top:.45rem;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;font-size:.66rem;font-weight:700;letter-spacing:.11em;text-transform:uppercase;color:var(--mdcs-splash-muted)}}
.mdcs-splash__note{{margin:1.6rem 0 0;font-size:1rem;color:var(--mdcs-splash-muted)}}
.mdcs-splash__rail{{width:9rem;height:2px;margin-top:.9rem;border-radius:2px;overflow:hidden;background:rgba(127,127,127,.22)}}
.mdcs-splash__rail span{{display:block;width:40%;height:100%;border-radius:2px;background:currentColor;opacity:.55;animation:mdcs-splash-slide 1.4s ease-in-out infinite}}
@keyframes mdcs-splash-breathe{{0%,100%{{transform:scale(1)}}50%{{transform:scale(1.04)}}}}
@keyframes mdcs-splash-slide{{0%{{transform:translateX(-100%)}}100%{{transform:translateX(250%)}}}}
@media (prefers-reduced-motion: reduce){{.mdcs-splash__mark,.mdcs-splash__rail span{{animation:none}}.mdcs-splash__rail{{display:none}}#mdcs-splash{{transition:none}}}}"""


#: Reads the address and says which product it names. Shared by both scripts.
_WORDING_JS = (
    "function mdcsSplashWording(search){try{var app=new URLSearchParams(search).get('app');"
    f"if(app==='manuscript')return {WORDING['manuscript']!r};"
    f"if(app==='ebook')return {WORDING['ebook']!r};"
    "}catch(e){}"
    f"return {WORDING[None]!r};}}"
)


def shell_script() -> str:
    """The script the application's shell runs: settle the appearance, name
    the product, and take the splash down once the workspace has drawn.

    "Drawn" means an element with height in the main area or the sidebar;
    the stylesheet block the application emits first has none. A dialog
    counts too, because the one that matters is Streamlit's own "cannot
    connect", which must not be hidden behind the seal. After
    ``GIVE_UP_AFTER_MS`` the splash leaves whatever happened.
    """
    return f"""(function(){{
  var root=document.documentElement;
  try{{
    var found=document.cookie.match(/(?:^|; )mdcs-theme=(system|light|dark)/);
    var chosen=found?found[1]:null;
    if(!chosen){{var older=localStorage.getItem("mdcs-theme");if(older==="dark"||older==="light")chosen=older;}}
    if(chosen==="dark"||chosen==="light")root.setAttribute("data-theme",chosen);
  }}catch(e){{}}
  {_WORDING_JS}
  function start(){{
    var splash=document.getElementById("mdcs-splash");
    if(!splash)return;
    var note=document.getElementById("mdcs-splash-note");
    if(note)note.textContent=mdcsSplashWording(location.search);
    var gone=false,timer=null;
    function leave(){{
      if(gone)return;
      gone=true;
      if(timer)clearInterval(timer);
      splash.classList.add("is-leaving");
      setTimeout(function(){{if(splash.parentNode)splash.parentNode.removeChild(splash);}},320);
    }}
    function drawn(){{
      var boxes=document.querySelectorAll('[data-testid="stMain"] [data-testid="stElementContainer"],[data-testid="stSidebar"] [data-testid="stElementContainer"]');
      for(var i=0;i<boxes.length;i++){{if(boxes[i].offsetHeight>0)return true;}}
      return !!document.querySelector('[role="dialog"],[data-testid="stDialog"],[data-testid="stException"]');
    }}
    timer=setInterval(function(){{if(drawn())leave();}},50);
    setTimeout(leave,{GIVE_UP_AFTER_MS});
  }}
  // The splash stands before this script in the body, so it is already
  // there to be found. Waiting for DOMContentLoaded instead would wait for
  // the bundle: a module script holds that event back until it has run.
  if(document.getElementById("mdcs-splash"))start();else document.addEventListener("DOMContentLoaded",start);
}})();"""


def site_script() -> str:
    """The script the public pages run: show the splash the instant a door
    is clicked, and hide it again if the browser comes back to this page
    from its cache with the splash still up.

    Only a plain left click on a link into the application counts. A
    modified click opens a new tab, and the page stays as it is.
    """
    return f"""(function(){{
  var splash=document.getElementById("mdcs-splash");
  if(!splash)return;
  {_WORDING_JS}
  document.addEventListener("click",function(event){{
    if(event.defaultPrevented||event.button!==0||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;
    var link=event.target&&event.target.closest?event.target.closest('a[href^="/?app="]'):null;
    if(!link||(link.target&&link.target!=="_self"))return;
    var note=document.getElementById("mdcs-splash-note");
    if(note)note.textContent=mdcsSplashWording(link.search);
    splash.hidden=false;
  }});
  window.addEventListener("pageshow",function(event){{if(event.persisted)splash.hidden=true;}});
}})();"""


__all__ = [
    "GIVE_UP_AFTER_MS",
    "PALETTE",
    "WORDING",
    "css",
    "mark_svg",
    "markup",
    "shell_script",
    "site_script",
]
