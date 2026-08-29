"""Supabase-backed sign-in gate for the MDCS workspace.

MDCS holds page photographs and unpublished transcriptions, so a hosted
deployment must not be readable by anyone who finds the URL. This module is
that gate. It sits between the public landing pages and the workspace, which
is where ``mdcs.landing`` always intended authentication to slot in.

Supabase supplies the accounts; MDCS stores no passwords and never sees one
beyond passing it straight to Supabase. The signed-in session lives in
``st.session_state``, which Streamlit keeps server-side and keys to the
visitor's WebSocket connection, so a browser cannot forge it and the access
token never round-trips through the page.

Two settings decide how strict the gate is:

``MDCS_REQUIRE_AUTH=1``
    Refuse to open the workspace unless Supabase is configured and the
    visitor has signed in. Set this on every hosted deployment: without it a
    missing configuration would leave the workspace open rather than closed.

``MDCS_ALLOW_SIGN_UP=1``
    Offer account creation in the app. A private manuscript archive normally
    wants the opposite, so this is off unless asked for, and accounts are
    invited from the Supabase dashboard instead.
"""

from __future__ import annotations

import os
import time
from typing import Any

import streamlit as st

from mdcs.config import FALSE_VALUES


_ACCESS_TOKEN = "mdcs_auth_access_token"
_REFRESH_TOKEN = "mdcs_auth_refresh_token"
_EXPIRES_AT = "mdcs_auth_expires_at"
_USER = "mdcs_auth_user"

# A token is renewed slightly before it lapses so a long review session never
# fails mid-save on an expiry that arrived between two reruns.
_REFRESH_MARGIN_SECONDS = 60


def _setting(name: str) -> str:
    return os.environ.get(name, "").strip()


def _flag(name: str) -> bool:
    value = _setting(name).lower()
    return bool(value) and value not in FALSE_VALUES


def auth_configured() -> bool:
    """True when Supabase credentials are present for this deployment."""

    return bool(_setting("SUPABASE_URL") and _setting("SUPABASE_ANON_KEY"))


def auth_required() -> bool:
    """True when the workspace must refuse anonymous visitors."""

    return _flag("MDCS_REQUIRE_AUTH")


def sign_up_allowed() -> bool:
    return _flag("MDCS_ALLOW_SIGN_UP")


@st.cache_resource(show_spinner=False)
def _client(url: str, key: str):
    """One Supabase client per process.

    The anon key is a publishable identifier rather than a secret, but it is
    still passed in as an argument so the cache key changes if the project
    does, instead of pinning the first configuration seen.
    """

    from supabase import create_client

    return create_client(url, key)


def _connect():
    return _client(_setting("SUPABASE_URL"), _setting("SUPABASE_ANON_KEY"))


def _store_session(session: Any) -> None:
    """Keep only what the gate needs, server-side, for this visitor."""

    st.session_state[_ACCESS_TOKEN] = session.access_token
    st.session_state[_REFRESH_TOKEN] = session.refresh_token
    st.session_state[_EXPIRES_AT] = session.expires_at
    user = session.user
    st.session_state[_USER] = {
        "id": user.id,
        "email": user.email,
    }


def clear_session() -> None:
    for key in (_ACCESS_TOKEN, _REFRESH_TOKEN, _EXPIRES_AT, _USER):
        st.session_state.pop(key, None)


def current_user() -> dict[str, Any] | None:
    """The signed-in visitor, or ``None`` when the gate is open or unpassed."""

    user = st.session_state.get(_USER)
    return dict(user) if isinstance(user, dict) else None


def _session_live() -> bool:
    """True when a stored session is present and still valid.

    An expired token is refreshed here rather than on use, so the rest of the
    app can treat a signed-in session as simply signed in.
    """

    if not st.session_state.get(_ACCESS_TOKEN):
        return False

    expires_at = st.session_state.get(_EXPIRES_AT)
    if not isinstance(expires_at, (int, float)):
        # An unknown expiry is treated as live: Supabase rejects a stale token
        # on use, which is a safer failure than locking out a valid session.
        return True
    if time.time() < float(expires_at) - _REFRESH_MARGIN_SECONDS:
        return True

    refresh_token = st.session_state.get(_REFRESH_TOKEN)
    if not refresh_token:
        clear_session()
        return False
    try:
        response = _connect().auth.refresh_session(refresh_token)
    except Exception:
        clear_session()
        return False
    if response is None or response.session is None:
        clear_session()
        return False
    _store_session(response.session)
    return True


def sign_out() -> None:
    """End the visitor's session locally, and at Supabase when reachable."""

    try:
        _connect().auth.sign_out()
    except Exception:
        # A network failure must not strand someone in a signed-in state; the
        # local session is dropped either way.
        pass
    clear_session()


def _sign_in(email: str, password: str) -> str | None:
    """Attempt a sign-in. Returns an error message, or ``None`` on success."""

    try:
        response = _connect().auth.sign_in_with_password(
            {"email": email, "password": password}
        )
    except Exception as exc:
        return _describe_failure(exc)
    if response.session is None:
        return "That sign-in did not complete. Please try again."
    _store_session(response.session)
    return None


def _sign_up(email: str, password: str) -> str | None:
    try:
        response = _connect().auth.sign_up(
            {"email": email, "password": password}
        )
    except Exception as exc:
        return _describe_failure(exc)
    if response.session is None:
        # Supabase withholds a session until a required email confirmation is
        # done, which is a success rather than a failure to report.
        return (
            "Account created. Check your email for the confirmation link, "
            "then sign in."
        )
    _store_session(response.session)
    return None


def _describe_failure(exc: Exception) -> str:
    """Turn a provider failure into a message that leaks nothing.

    Whether an address has an account is not disclosed, and no provider
    response is rendered into the page.
    """

    from supabase import AuthApiError, AuthWeakPasswordError

    if isinstance(exc, AuthWeakPasswordError):
        return "Choose a longer password."
    if isinstance(exc, AuthApiError):
        # An account awaiting confirmation is the one failure worth naming.
        # Reporting it as a bad password sends someone to reset a password
        # that was always correct, and the confirmation email may never
        # arrive: Supabase's default sender only delivers to project team
        # members, at two messages an hour. This does disclose that the
        # address has an account, which every other branch here avoids, so
        # it stays narrowly scoped to this one code.
        if getattr(exc, "code", None) == "email_not_confirmed":
            return (
                "This account has not been confirmed yet. Confirm it from "
                "the Supabase dashboard (Authentication > Users), then sign "
                "in."
            )
        return "Email or password not recognised."
    return "Sign-in is unavailable right now. Please try again shortly."


def render_account_controls(container: Any = None) -> None:
    """Show who is signed in, with a way out. No-op when the gate is open."""

    user = current_user()
    if user is None:
        return
    target = container if container is not None else st.sidebar
    target.caption(f"Signed in · {user.get('email') or user.get('id')}")
    if target.button("Sign out", key="mdcs_sign_out", width="stretch"):
        sign_out()
        st.rerun()


def _render_sign_in() -> None:
    st.markdown("### Sign in")
    st.caption(
        "The manuscript workspace is private. Sign in to reach your pages."
    )

    with st.form("mdcs_sign_in"):
        email = st.text_input("Email", autocomplete="username")
        password = st.text_input(
            "Password", type="password", autocomplete="current-password"
        )
        submitted = st.form_submit_button("Sign in", type="primary")

    if submitted:
        if not email or not password:
            st.error("Enter your email and password.")
            return
        error = _sign_in(email.strip(), password)
        if error:
            st.error(error)
            return
        st.rerun()

    if sign_up_allowed():
        with st.expander("Create an account"):
            with st.form("mdcs_sign_up"):
                new_email = st.text_input("Email", key="mdcs_sign_up_email")
                new_password = st.text_input(
                    "Password", type="password", key="mdcs_sign_up_password"
                )
                created = st.form_submit_button("Create account")
            if created:
                if not new_email or not new_password:
                    st.error("Enter an email and a password.")
                    return
                message = _sign_up(new_email.strip(), new_password)
                if message:
                    st.info(message)
                    return
                st.rerun()


def require_sign_in() -> bool:
    """Gate the workspace. ``True`` means this visitor may continue.

    When Supabase is not configured the gate stays open, so a local run is
    unchanged — unless ``MDCS_REQUIRE_AUTH`` is set, which turns a missing
    configuration into a closed door rather than an open one.
    """

    if not auth_configured():
        if auth_required():
            st.error(
                "This deployment requires sign-in, but no account service is "
                "configured. Set SUPABASE_URL and SUPABASE_ANON_KEY."
            )
            return False
        return True

    if _session_live():
        return True

    _render_sign_in()
    return False


__all__ = [
    "auth_configured",
    "auth_required",
    "clear_session",
    "current_user",
    "render_account_controls",
    "require_sign_in",
    "sign_out",
    "sign_up_allowed",
]
