"""Supabase-backed sign-in gate for the MDCS workspace.

MDCS holds page photographs and unpublished transcriptions, so a hosted
deployment must not be readable by anyone who finds the URL. This module is
that gate. It sits between the public pages and the workspace.

Supabase supplies the accounts; MDCS stores no passwords and never sees one
beyond passing it straight to Supabase. The signed-in session lives in
``st.session_state``, which Streamlit keeps server-side and keys to the
visitor's WebSocket connection, so a browser cannot forge it and the access
token never round-trips through the page.

The gate offers four ways in, all of them Supabase's: an email and password,
a third-party provider such as Google, creating an account, and recovering a
forgotten password. The last two are the reason someone who is locked out
can get back in without the owner opening the Supabase dashboard for them.

Settings that decide how the gate behaves:

``MDCS_REQUIRE_AUTH=1``
    Refuse to open the workspace unless Supabase is configured and the
    visitor has signed in. Set this on every hosted deployment: without it a
    missing configuration would leave the workspace open rather than closed.

``MDCS_ALLOW_SIGN_UP=1``
    Offer account creation in the app. A private manuscript archive normally
    wants the opposite, so this is off unless asked for, and accounts are
    invited from the Supabase dashboard instead.

``MDCS_OAUTH_PROVIDERS=google``
    A comma-separated list of Supabase social providers to offer. Empty by
    default. A provider named here is only drawn once the Supabase project
    reports it enabled: the gate asks the project's public settings every
    few minutes, so the button appears on its own after the provider is
    switched on in the dashboard and never leads to Supabase's "provider is
    not enabled" page (EL-146).

``MDCS_ALLOWED_ACCOUNTS``
    Who may enter once signed in: a comma-separated list of email addresses
    and ``@domains`` (``scribe@example.org, @university.edu``), matched
    ignoring case. Empty by default, which admits every account Supabase
    signs in. Set it to keep a public sign-in from becoming public page
    reading on the owner's keys: an account not on the list is signed out
    again with one sentence saying so.

``MDCS_PUBLIC_URL``
    The address a browser reaches this deployment on, used as the return
    address for provider sign-in and password-recovery links. Supabase falls
    back to the project's own Site URL when this is unset, which is correct
    for a single deployment and wrong as soon as there are two.
"""

from __future__ import annotations

import os
import secrets
import threading
import time
from typing import Any
from urllib.parse import urlencode, urlsplit, urlunsplit

import streamlit as st

from mdcs import auth_sessions
from mdcs.config import FALSE_VALUES
from mdcs.home_link import home_link
from mdcs.styles import BRAND_SERIF, brand_logo_uri


_ACCESS_TOKEN = "mdcs_auth_access_token"
_REFRESH_TOKEN = "mdcs_auth_refresh_token"
_EXPIRES_AT = "mdcs_auth_expires_at"
_USER = "mdcs_auth_user"
_CODE_VERIFIER = "mdcs_auth_code_verifier"
_NOTICE = "mdcs_auth_notice"
_PANEL = "mdcs_auth_panel"
#: When this connection's visitor last had a page drawn, and when their
#: sign-in began — the two clocks the idle and absolute timeouts read.
_LAST_ACTIVE = "mdcs_auth_last_active"
_SIGNED_IN_AT = "mdcs_auth_signed_in_at"

#: What the sign-in form says, once, when a session has just been ended by
#: a timeout rather than by the person. "ended" is the cookie case, where
#: the row is simply gone and which limit it hit is not known.
TIMED_OUT_NOTICES = {
    "idle": (
        "You were signed out after {minutes} minutes without activity. "
        "Sign in to carry on — nothing is lost."
    ),
    "absolute": (
        "You were signed out: a sign-in lasts {hours} hours at most. "
        "Sign in to carry on — nothing is lost."
    ),
    "ended": (
        "Your sign-in has ended — sessions close after {minutes} minutes "
        "without use, and after {hours} hours in any case. Sign in to carry "
        "on — nothing is lost."
    ),
}

# A token is renewed slightly before it lapses so a long review session never
# fails mid-save on an expiry that arrived between two reruns.
_REFRESH_MARGIN_SECONDS = 60

#: The address-bar key MDCS adds to its own return address, so a visitor
#: coming back from a recovery email is told to choose a new password rather
#: than being dropped into the workspace with no idea the link worked.
_RETURN_KEY = "mdcs_auth"

#: The address-bar key that names one provider sign-in in flight. Going to
#: Google and back is a top-level navigation, so the browser returns on a new
#: WebSocket connection with a new, empty ``st.session_state``; the PKCE
#: verifier therefore waits server-side under this random name instead.
_FLOW_KEY = "mdcs_flow"

#: How long a started provider sign-in may take to come back.
_FLOW_TTL_SECONDS = 15 * 60

#: Every drawing of the gate starts a flow, so anonymous reloads alone could
#: otherwise grow the store without bound.
_FLOW_LIMIT = 2000

#: How long Supabase's answer about which providers are enabled is trusted
#: before the project is asked again. Short enough that switching a provider
#: on in the dashboard shows the button without a redeploy.
_PROVIDER_CHECK_TTL_SECONDS = 5 * 60

#: How long to wait for that answer. The gate is drawn on every visit, so a
#: slow settings endpoint must not hold the sign-in form back for long.
_PROVIDER_CHECK_TIMEOUT_SECONDS = 5.0

#: Providers Supabase supports that MDCS is willing to name and label. A
#: provider outside this list is still allowed through, under its own name.
_PROVIDER_LABELS = {
    "google": "Google",
    "apple": "Apple",
    "azure": "Microsoft",
    "github": "GitHub",
    "facebook": "Facebook",
}

# The Google mark must keep its own four colours to satisfy Google's branding
# rules, so it travels as a data URI rather than inheriting the button's text
# colour the way a monochrome glyph would.
_GOOGLE_MARK = (
    "data:image/svg+xml;charset=utf-8,"
    "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 48 48'%3E"
    "%3Cpath fill='%234285F4' d='M45.1 24.5c0-1.6-.1-2.7-.4-3.9H24v7.1h12.1c-.2 1.8-1.6 4.5-4.5 6.4"
    "l6.9 5.4c4.1-3.8 6.6-9.4 6.6-15z'/%3E"
    "%3Cpath fill='%2334A853' d='M24 46c5.9 0 10.9-2 14.5-5.3l-6.9-5.4c-1.9 1.3-4.3 2.2-7.6 2.2"
    "-5.8 0-10.7-3.8-12.5-9.1l-7.1 5.5C8.1 41.1 15.4 46 24 46z'/%3E"
    "%3Cpath fill='%23FBBC05' d='M11.5 28.4c-.5-1.4-.7-2.9-.7-4.4s.3-3 .7-4.4l-7.1-5.5C2.9 17 2 20.4 2 24"
    "s.9 7 2.4 9.9z'/%3E"
    "%3Cpath fill='%23EA4335' d='M24 10.5c4.1 0 6.9 1.8 8.5 3.3l6.1-6C34.9 4.4 29.9 2 24 2 15.4 2 8.1 6.9 4.4 14.1"
    "l7.1 5.5C13.3 14.3 18.2 10.5 24 10.5z'/%3E"
    "%3C/svg%3E"
)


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


def oauth_providers() -> list[str]:
    """Third-party providers this deployment offers, in the order given."""

    raw = _setting("MDCS_OAUTH_PROVIDERS")
    seen: list[str] = []
    for part in raw.replace(";", ",").split(","):
        name = part.strip().lower()
        if name and name not in seen:
            seen.append(name)
    return seen


@st.cache_resource(show_spinner=False)
def _provider_check() -> tuple[threading.Lock, dict[str, Any]]:
    """The last answer from Supabase about enabled providers, process-wide."""

    return threading.Lock(), {}


def _ask_supabase_settings(url: str, key: str) -> dict[str, Any]:
    """The project's public auth settings, as Supabase publishes them.

    ``/auth/v1/settings`` is the same unauthenticated endpoint the dashboard
    reads; it says which providers are switched on and nothing secret.
    """

    import httpx

    response = httpx.get(
        f"{url.rstrip('/')}/auth/v1/settings",
        headers={"apikey": key},
        timeout=_PROVIDER_CHECK_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return response.json()


def _supabase_settings() -> dict[str, Any] | None:
    """The project's public auth settings, or ``None`` if they cannot be had.

    Asked of the project at most once per ``_PROVIDER_CHECK_TTL_SECONDS``;
    a failed ask is not remembered, so the next drawing tries again.
    """

    url, key = _setting("SUPABASE_URL"), _setting("SUPABASE_ANON_KEY")
    if not url or not key:
        return None
    lock, cache = _provider_check()
    now = time.time()
    with lock:
        held = cache.get("answer")
        if held and now - held[0] < _PROVIDER_CHECK_TTL_SECONDS:
            return held[1]
    try:
        settings = dict(_ask_supabase_settings(url, key))
    except Exception:
        return None
    with lock:
        cache["answer"] = (now, settings)
    return settings


def _enabled_providers() -> frozenset[str] | None:
    """Providers the Supabase project has switched on, or ``None`` if unknown."""

    settings = _supabase_settings()
    if settings is None:
        return None
    external = settings.get("external") or {}
    return frozenset(name for name, on in external.items() if on is True)


def sign_ups_open() -> bool:
    """True when Supabase will create an account for a newcomer.

    Supabase's "Allow new users to sign up" governs every way in, a
    provider included; when it is off a Google account without an MDCS
    account is refused (``signup_disabled``). Unknown counts as closed, so
    the gate never promises an account it cannot be sure of.
    """

    settings = _supabase_settings()
    return bool(settings) and settings.get("disable_signup") is False


def allowed_accounts() -> list[str]:
    """``MDCS_ALLOWED_ACCOUNTS`` as lower-case addresses and ``@domains``."""

    raw = _setting("MDCS_ALLOWED_ACCOUNTS")
    seen: list[str] = []
    for part in raw.replace(";", ",").split(","):
        entry = part.strip().lower()
        if entry and entry not in seen:
            seen.append(entry)
    return seen


def account_admitted(user: dict[str, Any] | None) -> bool:
    """Whether this signed-in account may enter, by ``MDCS_ALLOWED_ACCOUNTS``.

    An empty list admits everyone. Otherwise the account's email must match
    an entry exactly, or its domain must match an ``@domain`` entry. An
    account with no email is admitted only by an empty list.
    """

    allowed = allowed_accounts()
    if not allowed:
        return True
    email = str((user or {}).get("email") or "").strip().lower()
    if not email or "@" not in email:
        return False
    domain = "@" + email.rsplit("@", 1)[1]
    return email in allowed or domain in allowed


#: What the gate says to an account that signed in and is not on the list.
NOT_ADMITTED_NOTICE = (
    "You are signed in, but this address is not on the list of accounts "
    "MDCS admits. Ask the person who runs MDCS to add it, then sign in again."
)


def offered_providers() -> list[str]:
    """The configured providers that Supabase actually has enabled.

    A provider named in ``MDCS_OAUTH_PROVIDERS`` but not switched on in the
    dashboard is held back rather than drawn (EL-146), and so is every
    provider while the project cannot be asked: a button that leads to an
    error page is worse than no button.
    """

    wanted = oauth_providers()
    if not wanted:
        return []
    enabled = _enabled_providers()
    if enabled is None:
        return []
    return [provider for provider in wanted if provider in enabled]


def _provider_label(provider: str) -> str:
    return _PROVIDER_LABELS.get(provider, provider.replace("_", " ").title())


def _return_url(purpose: str, **extra_params: str) -> str | None:
    """Where a provider or a recovery email should send the browser back to.

    ``None`` leaves the decision to the Supabase project's Site URL, which is
    right for a single deployment. Any query already in the configured URL is
    preserved, because a deployment behind a path prefix may need one.
    """

    base = _setting("MDCS_PUBLIC_URL")
    if not base:
        return None
    parts = urlsplit(base)
    query = parts.query
    extra = urlencode({_RETURN_KEY: purpose, **extra_params})
    query = f"{query}&{extra}" if query else extra
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


def _client(url: str, key: str):
    """A fresh Supabase client that remembers nobody.

    Deliberately not cached (EL-067). The SDK's client keeps a current
    session, and a process-wide one handed every visitor's password change
    and sign-out to whoever had signed in last. Each call gets its own client
    with nothing persisted and no background refresh timer; anything
    user-specific is bound to that visitor's tokens explicitly, by
    ``_visitor_client``.
    """

    from supabase import ClientOptions, create_client

    return create_client(
        url,
        key,
        options=ClientOptions(persist_session=False, auto_refresh_token=False),
    )


def _connect():
    return _client(_setting("SUPABASE_URL"), _setting("SUPABASE_ANON_KEY"))


def _visitor_client():
    """A client holding this visitor's session and no one else's."""

    access = st.session_state.get(_ACCESS_TOKEN)
    refresh = st.session_state.get(_REFRESH_TOKEN)
    if not access or not refresh:
        return None
    client = _connect()
    client.auth.set_session(access, refresh)
    return client


@st.cache_resource(show_spinner=False)
def _pending_flows() -> tuple[threading.Lock, dict[str, tuple[float, str]]]:
    """Provider sign-ins in flight: flow id -> (started, PKCE verifier).

    Held in the process rather than the session because the session does not
    survive the trip to the provider. A process restart mid-flight only means
    that one sign-in is asked to try again.
    """

    return threading.Lock(), {}


def _hold_verifier(flow_id: str, verifier: str) -> None:
    lock, flows = _pending_flows()
    now = time.time()
    with lock:
        for stale in [k for k, (t, _) in flows.items() if now - t > _FLOW_TTL_SECONDS]:
            del flows[stale]
        while len(flows) >= _FLOW_LIMIT:
            del flows[min(flows, key=lambda k: flows[k][0])]
        flows[flow_id] = (now, verifier)


def _take_verifier(flow_id: str) -> str | None:
    """The verifier for a returning flow, spent on first use."""

    lock, flows = _pending_flows()
    with lock:
        held = flows.pop(flow_id, None)
    if held is None or time.time() - held[0] > _FLOW_TTL_SECONDS:
        return None
    return held[1]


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
    # The absolute clock starts at the first sign-in and is not moved by
    # the hourly token refresh, which comes through here as well.
    st.session_state.setdefault(_SIGNED_IN_AT, time.time())
    # Also outside this connection, so a reload does not undo it. The tokens
    # do not go to the browser; see `mdcs.auth_sessions`.
    auth_sessions.remember(
        user=st.session_state[_USER],
        access_token=session.access_token,
        refresh_token=session.refresh_token,
        token_expires=session.expires_at,
    )


def _adopt_session(stored: dict[str, Any]) -> None:
    """Take up a session that outlived the connection that made it."""

    st.session_state[_ACCESS_TOKEN] = stored.get("access_token")
    st.session_state[_REFRESH_TOKEN] = stored.get("refresh_token")
    st.session_state[_EXPIRES_AT] = stored.get("expires_at")
    user = stored.get("user") or {}
    st.session_state[_USER] = {
        "id": user.get("id") or "",
        "email": user.get("email") or "",
    }
    began = stored.get("signed_in_at")
    st.session_state[_SIGNED_IN_AT] = (
        float(began) if isinstance(began, (int, float)) else time.time()
    )


def clear_session() -> None:
    for key in (
        _ACCESS_TOKEN,
        _REFRESH_TOKEN,
        _EXPIRES_AT,
        _USER,
        _LAST_ACTIVE,
        _SIGNED_IN_AT,
    ):
        st.session_state.pop(key, None)
    # A session cleared here is one that could not be refreshed or has been
    # signed out of, so the row behind the cookie is dead too. Leaving it
    # would let a reload walk straight back into a session this run has just
    # decided is over.
    auth_sessions.forget()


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


def _timed_out() -> str | None:
    """Which timeout this connection's session has run past, if either.

    The idle clock is the last draw for this visitor; the absolute clock is
    their sign-in. Both are checked on the server on every run — the
    browser's own timer only brings the person back here sooner.
    """
    now = time.time()
    last = st.session_state.get(_LAST_ACTIVE)
    if isinstance(last, (int, float)) and now - float(last) > auth_sessions.idle_seconds():
        return "idle"
    began = st.session_state.get(_SIGNED_IN_AT)
    if isinstance(began, (int, float)) and now - float(began) > auth_sessions.absolute_seconds():
        return "absolute"
    return None


def timed_out_notice(reason: str) -> str:
    """The one line the sign-in form says after a timeout, with the numbers."""
    return TIMED_OUT_NOTICES.get(reason, TIMED_OUT_NOTICES["ended"]).format(
        minutes=auth_sessions.idle_seconds() // 60,
        hours=auth_sessions.absolute_seconds() // 3600,
    )


def sign_out() -> None:
    """End the visitor's session locally, and at Supabase when reachable."""

    try:
        client = _visitor_client()
        if client is not None:
            # "local" ends this session only; the SDK's default would also
            # sign the same person out on every other device.
            client.auth.sign_out({"scope": "local"})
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


# --- Password recovery ------------------------------------------------------


def _send_password_reset(email: str) -> str:
    """Ask Supabase to email a recovery link.

    The reply is deliberately the same whether or not the address has an
    account: this form is public, so a distinct "no such account" would turn
    it into a way of testing which addresses are registered.
    """

    options: dict[str, Any] = {}
    return_url = _return_url("recovery")
    if return_url:
        options["redirect_to"] = return_url
    try:
        _connect().auth.reset_password_for_email(email, options or None)
    except Exception:
        # Reported the same way as success, for the reason above. A genuine
        # outage still shows itself when the email does not arrive.
        pass
    return (
        "If that address has an MDCS account, a link to choose a new "
        "password is on its way. The link expires, so use it soon."
    )


def _resend_confirmation(email: str) -> str:
    """Send the sign-up confirmation email again."""

    payload: dict[str, Any] = {"type": "signup", "email": email}
    return_url = _return_url("confirmed")
    if return_url:
        payload["options"] = {"email_redirect_to": return_url}
    try:
        _connect().auth.resend(payload)
    except Exception:
        pass
    return (
        "If that address is waiting for confirmation, another email is on "
        "its way."
    )


def _update_password(new_password: str) -> str | None:
    """Set a new password for the recovered session. ``None`` on success."""

    try:
        client = _visitor_client()
        if client is None:
            return "That recovery link has expired. Ask for a new one."
        client.auth.update_user({"password": new_password})
    except Exception as exc:
        return _describe_failure(exc)
    return None


# --- Provider sign-in -------------------------------------------------------


def _provider_url(provider: str) -> str | None:
    """Build the provider's authorize URL, keeping this visitor's verifier.

    The SDK leaves the PKCE code verifier inside the client that made the
    URL, and that client is gone by the time the provider sends the browser
    back. The verifier is lifted out immediately: into this session, and,
    because the return arrives as a new session, into the process-wide flow
    store under a random id that travels in the return address.
    """

    flow_id = secrets.token_urlsafe(24)
    options: dict[str, Any] = {}
    return_url = _return_url("provider", **{_FLOW_KEY: flow_id})
    if return_url:
        options["redirect_to"] = return_url
    try:
        client = _connect()
        response = client.auth.sign_in_with_oauth(
            {"provider": provider, "options": options}
        )
        gotrue = client.auth
        verifier = gotrue._storage.get_item(f"{gotrue._storage_key}-code-verifier")
    except Exception:
        return None
    st.session_state[_CODE_VERIFIER] = verifier
    if return_url and verifier:
        _hold_verifier(flow_id, verifier)
    return getattr(response, "url", None)


def pending_provider_code() -> str | None:
    """The authorization code a provider has just sent the browser back with."""

    try:
        code = st.query_params.get("code")
    except Exception:  # pragma: no cover - no browser context
        return None
    if isinstance(code, list):
        code = code[0] if code else None
    return code or None


def _query_value(key: str) -> str | None:
    try:
        value = st.query_params.get(key)
    except Exception:  # pragma: no cover - no browser context
        return None
    if isinstance(value, list):
        value = value[0] if value else None
    return value or None


def _return_purpose() -> str | None:
    return _query_value(_RETURN_KEY)


#: What the gate says when a provider sends the browser back with an error
#: instead of a code, by Supabase's ``error_code``. The provider's own
#: ``error_description`` is never rendered: it arrives in the address bar,
#: where anyone can write it, and the page must not repeat it.
PROVIDER_REFUSALS = {
    "signup_disabled": (
        "That {provider} account has no MDCS account. Sign in with the "
        "{provider} account that has one, or ask the owner to add this "
        "address under Authentication > Users in Supabase and try again."
    ),
}
PROVIDER_REFUSAL_DEFAULT = (
    "Signing in with {provider} did not complete. Try again, or sign in "
    "with your email and password."
)


def pending_provider_error() -> str | None:
    """Supabase's error code when a provider round trip came back refused.

    A refused sign-in arrives as ``?error=…&error_code=…&error_description=…``
    on the return address instead of ``?code=…``. ``error_code`` is the
    stable name (``signup_disabled`` when the account does not exist and
    sign-ups are off); ``error`` alone means a refusal with no finer name.
    """

    return _query_value("error_code") or _query_value("error")


def provider_refusal_notice(error_code: str, provider: str = "Google") -> str:
    template = PROVIDER_REFUSALS.get(error_code, PROVIDER_REFUSAL_DEFAULT)
    return template.format(provider=provider)


def pending_recovery_token() -> str | None:
    """The one-time token a password-recovery email link carries.

    Supabase's default recovery link returns its session in the URL
    fragment, which never reaches a server, so MDCS's recovery email template
    links with ``token_hash`` instead (see docs/BUILD_STATUS.md).
    """

    if _query_value("type") != "recovery":
        return None
    return _query_value("token_hash")


def _clear_return_params() -> None:
    """Take the one-time codes out of the address bar.

    An authorization code is single-use, so leaving it in the URL only means
    a reload or a shared link tries to spend a code that is already gone.
    """

    for key in (
        "code",
        _RETURN_KEY,
        _FLOW_KEY,
        "token_hash",
        "type",
        "error",
        "error_code",
        "error_description",
    ):
        try:
            if key in st.query_params:
                del st.query_params[key]
        except Exception:  # pragma: no cover - no browser context
            return


def _complete_provider_sign_in(code: str) -> str | None:
    """Exchange a provider's code for a session. ``None`` on success."""

    params: dict[str, Any] = {"auth_code": code}
    flow_id = _query_value(_FLOW_KEY)
    verifier = (_take_verifier(flow_id) if flow_id else None) or st.session_state.get(
        _CODE_VERIFIER
    )
    if verifier:
        params["code_verifier"] = verifier
    try:
        response = _connect().auth.exchange_code_for_session(params)
    except Exception:
        return (
            "That sign-in link could not be completed. It may have already "
            "been used, or taken too long. Please try again."
        )
    finally:
        st.session_state.pop(_CODE_VERIFIER, None)
    if response is None or response.session is None:
        return "That sign-in did not complete. Please try again."
    _store_session(response.session)
    return None


def _complete_recovery(token_hash: str) -> str | None:
    """Spend a recovery email's token for a session. ``None`` on success."""

    try:
        response = _connect().auth.verify_otp(
            {"type": "recovery", "token_hash": token_hash}
        )
    except Exception:
        response = None
    if response is None or response.session is None:
        return (
            "That reset link has expired or was already used. Ask for a new "
            "one below."
        )
    _store_session(response.session)
    return None


def handle_auth_return() -> bool:
    """Deal with a browser arriving back from a provider or a reset email.

    Returns ``True`` when this request is part of a sign-in round trip, which
    tells ``app.py`` to show the gate rather than the landing: the return
    address is the site root, and a visitor who has just approved Google must
    not be dropped back onto a marketing page as though nothing happened.
    """

    purpose = _return_purpose()
    code = pending_provider_code()
    recovery_token = pending_recovery_token()
    refusal = pending_provider_error()
    if not purpose and not code and not recovery_token and not refusal:
        return False

    if refusal and not code and not recovery_token:
        # The provider approved them and Supabase then refused — most often
        # because the address has no account and sign-ups are off. Said
        # plainly, or the person sees the sign-in form again and concludes
        # nothing happened (first live Google sign-in, 2026-10-19).
        provider = _provider_label(oauth_providers()[0]) if oauth_providers() else "the provider"
        _clear_return_params()
        st.session_state[_NOTICE] = ("error", provider_refusal_notice(refusal, provider))
        return True

    if recovery_token:
        error = _complete_recovery(recovery_token)
        _clear_return_params()
        if error:
            st.session_state[_NOTICE] = ("error", error)
        else:
            st.session_state[_PANEL] = "recovery"
        return True

    if code:
        error = _complete_provider_sign_in(code)
        _clear_return_params()
        if error:
            st.session_state[_NOTICE] = ("error", error)
        elif purpose == "recovery":
            # The exchange signed them in, which is what makes it possible to
            # set a new password; the gate stays on the recovery panel until
            # they have actually chosen one.
            st.session_state[_PANEL] = "recovery"
        return True

    _clear_return_params()
    if purpose == "confirmed":
        st.session_state[_NOTICE] = (
            "success",
            "Your account is confirmed. Sign in below.",
        )
    return True


# --- The gate's page --------------------------------------------------------


def _apply_auth_styles() -> None:
    """Dress the gate as part of MDCS rather than as a bare Streamlit form.

    The sign-in page is the first thing a paying reader sees after the
    landing, and until now it inherited none of the landing's design. These
    rules are scoped to the gate's own wrapper so nothing here reaches the
    workspace.
    """

    logo = brand_logo_uri()
    mark = (
        f'background-image:url("{logo}");background-size:100% 100%;'
        if logo
        else "background:var(--mdcs-brand);border-radius:.6rem;"
    )
    st.markdown(
        f"""
        <style>
        /* The workspace sidebar means nothing to somebody who is not yet
           signed in, so the gate hides it and the arrow that reopens it. */
        [data-testid="stSidebar"],
        [data-testid="stSidebarCollapsedControl"],
        [data-testid="stExpandSidebarButton"] {{ display: none !important; }}

        .mdcs-auth {{
          max-width: 27rem;
          margin: 1rem auto .25rem;
          text-align: center;
        }}
        .mdcs-auth__mark {{
          display: inline-block;
          width: 3.4rem; height: 3.4rem;
          {mark}
          margin-bottom: .85rem;
        }}
        .mdcs-auth__name {{
          font-family: {BRAND_SERIF};
          font-size: 1.9rem; font-weight: 600;
          letter-spacing: .045em;
          color: var(--mdcs-text);
          line-height: 1.1;
        }}
        .mdcs-auth__tag {{
          font-size: .78rem; letter-spacing: .16em;
          text-transform: uppercase;
          color: var(--mdcs-muted);
          margin-top: .3rem;
        }}
        .mdcs-auth__lede {{
          color: var(--mdcs-muted);
          font-size: .95rem;
          margin: 1rem auto 0;
          max-width: 24rem;
          line-height: 1.55;
        }}
        /* Provider buttons are anchors, not Streamlit buttons: a link sends
           the browser straight to the provider on one click, where a button
           would need a rerun first and lose the click that opened it. */
        .mdcs-auth__provider {{
          display: flex; align-items: center; justify-content: center;
          gap: .6rem;
          width: 100%;
          padding: .62rem 1rem;
          margin-bottom: .55rem;
          border: 1px solid var(--mdcs-border);
          border-radius: .6rem;
          background: var(--mdcs-surface);
          color: var(--mdcs-text) !important;
          font-weight: 600; font-size: .93rem;
          text-decoration: none !important;
          transition: border-color .15s ease, transform .15s ease;
        }}
        .mdcs-auth__provider:hover {{
          border-color: var(--mdcs-brand);
          transform: translateY(-1px);
        }}
        .mdcs-auth__provider span.mark {{
          width: 1.15rem; height: 1.15rem;
          background-size: 100% 100%; background-repeat: no-repeat;
        }}
        .mdcs-auth__newcomer {{
          text-align: center;
          color: var(--mdcs-muted);
          font-size: .86rem;
          margin: .55rem 0 0;
        }}
        .mdcs-auth__or {{
          display: flex; align-items: center; gap: .8rem;
          color: var(--mdcs-muted);
          font-size: .78rem; letter-spacing: .1em; text-transform: uppercase;
          margin: 1.1rem 0 .35rem;
        }}
        .mdcs-auth__or::before, .mdcs-auth__or::after {{
          content: ""; flex: 1 1 auto;
          border-top: 1px solid var(--mdcs-border);
        }}
        .mdcs-auth__foot {{
          text-align: center;
          color: var(--mdcs-muted);
          font-size: .8rem;
          margin-top: 1.6rem;
          line-height: 1.6;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def _show_notice() -> None:
    notice = st.session_state.pop(_NOTICE, None)
    if not notice:
        return
    kind, message = notice
    if kind == "error":
        st.error(message)
    elif kind == "success":
        st.success(message)
    else:
        st.info(message)


def _render_providers() -> None:
    providers = offered_providers()
    if not providers:
        return
    for provider in providers:
        url = _provider_url(provider)
        if not url:
            continue
        label = _provider_label(provider)
        mark = (
            f'<span class="mark" style="background-image:url(\'{_GOOGLE_MARK}\')"></span>'
            if provider == "google"
            else ""
        )
        st.markdown(
            f'<a class="mdcs-auth__provider" href="{url}" target="_self">'
            f"{mark}Continue with {label}</a>",
            unsafe_allow_html=True,
        )
    caption = newcomer_caption(providers)
    if caption:
        st.markdown(
            f'<p class="mdcs-auth__newcomer">{caption}</p>',
            unsafe_allow_html=True,
        )
    st.markdown('<div class="mdcs-auth__or">or</div>', unsafe_allow_html=True)


def newcomer_caption(providers: list[str]) -> str | None:
    """One line telling a newcomer that the provider button makes an account.

    Only when it is true: Supabase will create the account (sign-ups open)
    and MDCS will admit it (no allow-list). With a list set, the account
    would be made and then turned away, so nothing is promised.
    """

    if not providers or not sign_ups_open() or allowed_accounts():
        return None
    label = _provider_label(providers[0])
    return f"New to MDCS? Continue with {label} creates your account."


def _render_recovery_panel() -> None:
    """Choose a new password, for a visitor arriving from a recovery email."""

    st.markdown("#### Choose a new password")
    st.caption(
        "This link signed you in. Set a password now and it becomes the one "
        "you use from here on."
    )
    with st.form("mdcs_new_password"):
        first = st.text_input(
            "New password", type="password", autocomplete="new-password"
        )
        second = st.text_input(
            "Repeat the new password",
            type="password",
            autocomplete="new-password",
        )
        saved = st.form_submit_button("Save password", type="primary")
    if not saved:
        return
    if not first or not second:
        st.error("Enter the new password twice.")
        return
    if first != second:
        st.error("Those two passwords are not the same.")
        return
    error = _update_password(first)
    if error:
        st.error(error)
        return
    st.session_state.pop(_PANEL, None)
    st.session_state[_NOTICE] = ("success", "Your new password is saved.")
    st.rerun()


def _render_sign_in_form() -> None:
    with st.form("mdcs_sign_in"):
        email = st.text_input("Email", autocomplete="username")
        password = st.text_input(
            "Password", type="password", autocomplete="current-password"
        )
        submitted = st.form_submit_button(
            "Sign in", type="primary", width="stretch"
        )

    if submitted:
        if not email or not password:
            st.error("Enter your email and password.")
            return
        error = _sign_in(email.strip(), password)
        if error:
            st.error(error)
            return
        st.rerun()

    with st.expander("I have forgotten my password"):
        with st.form("mdcs_reset_password"):
            reset_email = st.text_input("Email", key="mdcs_reset_email")
            asked = st.form_submit_button("Email me a reset link")
        if asked:
            if not reset_email:
                st.error("Enter the email address on the account.")
            else:
                st.info(_send_password_reset(reset_email.strip()))

    with st.expander("My confirmation email never arrived"):
        with st.form("mdcs_resend_confirmation"):
            resend_email = st.text_input("Email", key="mdcs_resend_email")
            resend = st.form_submit_button("Send it again")
        if resend:
            if not resend_email:
                st.error("Enter the email address you signed up with.")
            else:
                st.info(_resend_confirmation(resend_email.strip()))


def _render_sign_up_form() -> None:
    with st.form("mdcs_sign_up"):
        new_email = st.text_input("Email", key="mdcs_sign_up_email")
        new_password = st.text_input(
            "Password",
            type="password",
            key="mdcs_sign_up_password",
            autocomplete="new-password",
            help="At least six characters.",
        )
        created = st.form_submit_button(
            "Create account", type="primary", width="stretch"
        )
    if not created:
        return
    if not new_email or not new_password:
        st.error("Enter an email and a password.")
        return
    message = _sign_up(new_email.strip(), new_password)
    if message:
        st.info(message)
        return
    st.rerun()


def _render_sign_in() -> None:
    _apply_auth_styles()

    _, middle, _ = st.columns([1, 1.35, 1])
    with middle:
        st.html(home_link("← Back to MDCS home", sidebar=False))
        ended = st.session_state.pop(auth_sessions.ENDED_NOTICE, None)
        if ended:
            st.info(timed_out_notice(str(ended)), icon="⏱️")

        logo_mark = '<span class="mdcs-auth__mark"></span>'
        st.markdown(
            f"""
            <div class="mdcs-auth">
              {logo_mark}
              <div class="mdcs-auth__name">MDCS</div>
              <div class="mdcs-auth__tag">Manuscript Digitization</div>
              <p class="mdcs-auth__lede">Your pages, your transcriptions and
              your e-books live in a workspace only your account can open.
              Sign in to open it.</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        _show_notice()

        if st.session_state.get(_PANEL) == "recovery":
            _render_recovery_panel()
            return

        _render_providers()

        if sign_up_allowed():
            sign_in_tab, sign_up_tab = st.tabs(["Sign in", "Create an account"])
            with sign_in_tab:
                _render_sign_in_form()
            with sign_up_tab:
                _render_sign_up_form()
        else:
            _render_sign_in_form()

        st.markdown(
            '<div class="mdcs-auth__foot">Sign-in is handled by Supabase; '
            "MDCS never sees your password.</div>",
            unsafe_allow_html=True,
        )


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

    # A hard refresh, a new tab, or a redeployment gives this visitor a new
    # WebSocket connection and therefore an empty session state. The cookie
    # is what carries them over; the tokens themselves were never in it.
    if not st.session_state.get(_ACCESS_TOKEN):
        stored = auth_sessions.restore()
        if stored:
            _adopt_session(stored)

    # The timeouts, before anything else is allowed to happen on this run.
    # A session that has sat unused past the idle limit, or lived past the
    # absolute one, is ended here — row deleted, cookie taken back — exactly
    # as if the person had pressed Sign out, and the form says why.
    if st.session_state.get(_ACCESS_TOKEN):
        reason = _timed_out()
        if reason:
            sign_out()
            st.session_state[auth_sessions.ENDED_NOTICE] = reason

    # Signed in is not the same as admitted. With an allow-list set, an
    # account outside it is signed out again here, before any store is
    # built, and told why in one sentence.
    if _session_live() and not account_admitted(current_user()):
        sign_out()
        st.session_state[_NOTICE] = ("error", NOT_ADMITTED_NOTICE)

    # A visitor part-way through choosing a new password stays on the gate
    # even though the recovery link already signed them in.
    if _session_live() and st.session_state.get(_PANEL) != "recovery":
        st.session_state[_LAST_ACTIVE] = time.time()
        auth_sessions.sync_browser()
        auth_sessions.watch_idle()
        return True

    # Says whatever the browser is still owed — in practice, taking back the
    # cookie of a session that has just ended.
    auth_sessions.sync_browser()

    _render_sign_in()
    return False


__all__ = [
    "auth_configured",
    "auth_required",
    "account_admitted",
    "allowed_accounts",
    "clear_session",
    "current_user",
    "handle_auth_return",
    "oauth_providers",
    "offered_providers",
    "pending_provider_code",
    "pending_provider_error",
    "provider_refusal_notice",
    "render_account_controls",
    "require_sign_in",
    "sign_out",
    "sign_up_allowed",
    "sign_ups_open",
]
