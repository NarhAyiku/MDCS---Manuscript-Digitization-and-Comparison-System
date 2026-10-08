"""One appearance for the site and the application: System, Light or Dark.

The public pages and the application share an address, and a visitor who
chose Dark on the home page expects the workspace to open dark. The choice
therefore lives in a cookie, ``mdcs-theme``, which both can read: the pages
through ``document.cookie`` in their own script, the application through
``st.context.cookies``. Either side may change it; the other sees the change
on its next load.

Three values, not two. *System* follows the machine's setting as it changes
through the day; *Light* and *Dark* hold whatever the machine does. The
application's own switch used to be a two-way toggle seeded from the
browser's current preference, which is why a dark choice on the site was
lost the moment the workspace opened.

The server can read a cookie but not write one, so a change made in the
application is handed to the browser by a zero-height component frame, the
way ``mdcs.auth_sessions`` sets the sign-in cookie.
"""

from __future__ import annotations

import json

import streamlit as st

COOKIE_NAME = "mdcs-theme"
MODES = ("System", "Light", "Dark")
_COOKIE_VALUES = {"system": "System", "light": "Light", "dark": "Dark"}
_MODE_VALUES = {mode: value for value, mode in _COOKIE_VALUES.items()}
LIFETIME_SECONDS = 365 * 24 * 60 * 60

#: Session keys. ``theme_mode`` is the sidebar control's own key; ``dark_mode``
#: is derived from it on every run and read by ``mdcs.styles.apply_theme``.
MODE_KEY = "theme_mode"
DARK_KEY = "dark_mode"
_SEEN_KEY = "theme_mode_in_cookie"

_SCRIPT = """
<script>
(function () {
  var doc;
  try { doc = window.parent.document; } catch (e) { doc = document; }
  if (!doc) { return; }
  var parts = [__NAME__ + "=" + __VALUE__, "path=/", "max-age=" + __MAX_AGE__,
               "samesite=lax"];
  if (__SECURE__) { parts.push("secure"); }
  try { doc.cookie = parts.join("; "); } catch (e) {}
  try { window.parent.localStorage.setItem(__NAME__, __VALUE__); } catch (e) {}
})();
</script>
"""


def _cookies() -> dict:
    try:
        return dict(st.context.cookies)
    except Exception:  # pragma: no cover - no browser context
        return {}


def mode_from_cookie(cookies: dict | None = None) -> str:
    """The mode the browser's cookie names, or System when it names none."""

    raw = (cookies if cookies is not None else _cookies()).get(COOKIE_NAME, "")
    return _COOKIE_VALUES.get(str(raw).strip().lower(), "System")


def is_dark(mode: str, system_prefers_dark: bool) -> bool:
    """Whether the page is dark under this mode on a machine set this way."""

    if mode == "Dark":
        return True
    if mode == "Light":
        return False
    return bool(system_prefers_dark)


def system_prefers_dark() -> bool:
    """What the browser reports, which follows the machine's setting."""

    try:
        return st.context.theme.type == "dark"
    except Exception:
        return False


def start_session() -> None:
    """Seed the mode from the cookie once, then derive this run's darkness."""

    if MODE_KEY not in st.session_state:
        mode = mode_from_cookie()
        st.session_state[MODE_KEY] = mode
        st.session_state[_SEEN_KEY] = mode
    mode = st.session_state.get(MODE_KEY)
    if mode not in MODES:
        mode = st.session_state[MODE_KEY] = "System"
    st.session_state[DARK_KEY] = is_dark(mode, system_prefers_dark())


def _secure() -> bool:
    from mdcs.auth_sessions import _secure_cookie

    try:
        return bool(_secure_cookie())
    except Exception:  # pragma: no cover - defensive
        return False


def remember(mode: str) -> None:
    """Hand the chosen mode to the browser as the shared cookie."""

    script = (
        _SCRIPT.replace("__NAME__", json.dumps(COOKIE_NAME))
        .replace("__VALUE__", json.dumps(_MODE_VALUES.get(mode, "system")))
        .replace("__MAX_AGE__", json.dumps(LIFETIME_SECONDS))
        .replace("__SECURE__", "true" if _secure() else "false")
    )
    try:
        embed = getattr(st, "iframe", None)
        if embed is not None:
            embed(script, height=0)
        else:
            import streamlit.components.v1 as components

            components.html(script, height=0)
    except Exception:
        pass


def render_control(*, what: str) -> None:
    """The sidebar control: three choices, remembered for the site too.

    ``what`` names the surface in the help text ("workspace", "studio").
    """

    st.sidebar.radio(
        "Appearance",
        MODES,
        key=MODE_KEY,
        horizontal=True,
        help=(
            f"System follows this machine's setting; Light and Dark hold the "
            f"{what} to one appearance whatever the machine does. The choice "
            "is kept for the public pages as well. Page photographs are never "
            "changed."
        ),
    )
    mode = st.session_state.get(MODE_KEY, "System")
    if mode != st.session_state.get(_SEEN_KEY):
        remember(mode)
        st.session_state[_SEEN_KEY] = mode
    shown = "dark" if st.session_state.get(DARK_KEY) else "light"
    st.sidebar.caption(
        f"{mode}: {shown} now" if mode == "System" else f"{mode} appearance"
    )
