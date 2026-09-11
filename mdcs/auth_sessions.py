"""Keep a signed-in visitor signed in across a page reload.

``mdcs.auth`` keeps the Supabase session in ``st.session_state``, which
Streamlit keys to a WebSocket connection. That is the right place for it —
the browser cannot forge it and the access token never round-trips through
the page — but it has one consequence nobody chose: a hard refresh opens a
new connection, so it is a new session, so the visitor is back at the
sign-in form with whatever they were doing gone. A redeployment does the
same thing to everyone at once.

Surviving a reload means the browser has to hold *something*, and the whole
design of this module is about what. It holds a random value and nothing
else. The value means nothing on its own: its SHA-256 is the key of a row in
``mdcs_sessions``, and the Supabase tokens live in that row, on the server,
exactly where they were before. So the promise ``mdcs.auth`` was written
around still holds, a stolen cookie can be cancelled by deleting one row
rather than by waiting an hour for a token to expire, and a leaked database
backup yields hashes rather than live sessions.

Three things follow from Streamlit's shape and are worth knowing before
changing anything here:

* **The server can read cookies but cannot write them.** ``st.context.cookies``
  exposes what the browser sent with the connection; there is no API for
  setting one. So the write is done in the browser, by a script in a
  zero-height component iframe that reaches ``window.parent.document`` — the
  same route ``mdcs.connection_notice`` uses.
* **The write has to survive the rerun that follows sign-in.** Signing in
  ends with ``st.rerun()``, which throws away the half-drawn page the script
  would have been in. So a mint records what the browser should be told and
  :func:`sync_browser` says it on the next run, which is the first run of a
  page that actually gets drawn.
* **Nothing here may be fatal.** A deployment with no database, a browser
  that refuses cookies, a Streamlit without ``st.context`` — each of those
  means "do not remember this visitor", which is how the application behaved
  before this module existed. None of them means "do not let them in".

``SameSite=Lax`` rather than ``Strict`` on purpose: provider sign-in returns
from Supabase as a top-level cross-site navigation, and ``Strict`` would
withhold the cookie on exactly that request.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
from typing import Any, Mapping

import streamlit as st


#: The cookie's name in the browser. Namespaced so a deployment sharing a
#: hostname with something else cannot collide with it.
COOKIE_NAME = "mdcs_session"

#: How long a session survives being unused. Slid forward on every visit, so
#: this is a month of genuine absence rather than a month from sign-in.
LIFETIME_SECONDS = 30 * 24 * 60 * 60

#: The un-hashed cookie value for this visitor, kept server-side for the life
#: of the connection so a token refresh updates the row it already has rather
#: than minting a second one and asking the browser to swallow it.
_PERSIST_ID = "mdcs_auth_persist_id"

#: What the browser still has to be told: ``("set", value)``, ``("clear", "")``
#: or nothing at all.
_PENDING = "mdcs_auth_cookie_pending"

_SCRIPT = """
<script>
(function () {
  var doc;
  try { doc = window.parent.document; } catch (e) { doc = document; }
  if (!doc) { return; }
  var name = __NAME__, value = __VALUE__, maxAge = __MAX_AGE__;
  var parts = [name + "=" + value, "path=/", "max-age=" + maxAge,
               "samesite=lax"];
  if (__SECURE__) { parts.push("secure"); }
  try { doc.cookie = parts.join("; "); } catch (e) {}
})();
</script>
"""


def _hash(value: str) -> str:
    """What the database keys on. The cookie itself is never stored."""

    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _database_ready() -> bool:
    """Whether there is somewhere to keep sessions, without raising if not."""

    try:
        from mdcs.cloud import db

        return db.database_configured()
    except Exception:
        return False


def _db() -> Any:
    from mdcs.cloud import db

    return db


def _secure_cookie() -> bool:
    """Whether to mark the cookie ``Secure``.

    A ``Secure`` cookie is never sent over plain HTTP, which is right for
    every deployment and wrong for a laptop on ``http://localhost``. The
    deployment's own public address is the honest answer to which one this
    is.
    """
    public = (os.environ.get("MDCS_PUBLIC_URL") or "").strip().lower()
    if public:
        return public.startswith("https://")
    return False


def _cookies() -> Mapping[str, str]:
    """What the browser sent, or nothing on a Streamlit that cannot say."""

    try:
        cookies = st.context.cookies
    except Exception:
        return {}
    return cookies if cookies is not None else {}


def cookie_value() -> str:
    """This visitor's cookie, from our own memory or from the browser."""

    remembered = st.session_state.get(_PERSIST_ID)
    if isinstance(remembered, str) and remembered:
        return remembered
    sent = _cookies().get(COOKIE_NAME)
    return sent if isinstance(sent, str) else ""


def remember(
    *,
    user: Mapping[str, Any] | None,
    access_token: str,
    refresh_token: str,
    token_expires: Any,
) -> None:
    """Persist this session, and mint a cookie if it does not have one yet.

    Called on every ``_store_session``, which includes each hourly token
    refresh — hence the two paths: an existing cookie has its row written
    through, and only a session with no cookie costs a new value and a trip
    to the browser.
    """
    if not (refresh_token and _database_ready()):
        return
    value = cookie_value()
    minted = False
    if not value:
        # 32 bytes of entropy: the cookie is the only thing standing between
        # a guess and a signed-in session, so it is far past guessable.
        value = secrets.token_urlsafe(32)
        minted = True
    try:
        db = _db()
        db.ensure_session_table()
        db.remember_session(
            _hash(value),
            user_id=str((user or {}).get("id") or "") or None,
            email=str((user or {}).get("email") or "") or None,
            access_token=access_token,
            refresh_token=refresh_token,
            token_expires=(
                int(token_expires)
                if isinstance(token_expires, (int, float))
                else None
            ),
            lifetime_seconds=LIFETIME_SECONDS,
        )
    except Exception:
        # Being unable to remember someone is not a reason to stop them
        # using the application they have just signed in to.
        return
    st.session_state[_PERSIST_ID] = value
    if minted:
        st.session_state[_PENDING] = ("set", value)


def restore() -> dict[str, Any] | None:
    """The session behind the browser's cookie, or ``None``.

    Returns the same shape ``mdcs.auth`` keeps in its session state. The
    visit itself extends the session's life, which is what makes the month
    a month of absence.
    """
    value = cookie_value()
    if not (value and _database_ready()):
        return None
    try:
        row = _db().load_session(_hash(value), lifetime_seconds=LIFETIME_SECONDS)
    except Exception:
        return None
    if not row:
        # A cookie whose session has expired or been ended elsewhere is
        # cleared, so the browser stops presenting it on every page load.
        st.session_state[_PENDING] = ("clear", "")
        st.session_state.pop(_PERSIST_ID, None)
        return None
    st.session_state[_PERSIST_ID] = value
    return {
        "access_token": row.get("access_token"),
        "refresh_token": row.get("refresh_token"),
        "expires_at": row.get("token_expires"),
        "user": {
            "id": str(row.get("user_id") or ""),
            "email": row.get("email") or "",
        },
    }


def forget() -> None:
    """End the persisted session and take the cookie back.

    Deliberately does both halves even when the database cannot be reached:
    a browser that keeps presenting a cookie nobody honours is only a
    confusing way to be signed out.
    """
    value = st.session_state.pop(_PERSIST_ID, "")
    if value and _database_ready():
        try:
            _db().forget_session(_hash(value))
        except Exception:
            pass
    st.session_state[_PENDING] = ("clear", "")


def sync_browser() -> None:
    """Tell the browser whatever it still has to be told, once.

    Safe on every run: it does nothing at all unless a mint or a sign-out
    left an instruction behind.
    """
    pending = st.session_state.pop(_PENDING, None)
    if not pending:
        return
    action, value = pending
    script = (
        _SCRIPT.replace("__NAME__", json.dumps(COOKIE_NAME))
        .replace("__VALUE__", json.dumps(value if action == "set" else ""))
        .replace("__MAX_AGE__", json.dumps(LIFETIME_SECONDS if action == "set" else 0))
        .replace("__SECURE__", "true" if _secure_cookie() else "false")
    )
    try:
        embed = getattr(st, "iframe", None)
        if embed is not None:
            embed(script, height=0)
        else:
            import streamlit.components.v1 as components

            components.html(script, height=0)
    except Exception:
        # The instruction is already gone from the queue, and a retry on the
        # next run would be a retry of something that cannot work here.
        pass


__all__ = [
    "COOKIE_NAME",
    "LIFETIME_SECONDS",
    "cookie_value",
    "forget",
    "remember",
    "restore",
    "sync_browser",
]
