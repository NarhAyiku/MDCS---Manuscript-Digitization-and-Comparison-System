from __future__ import annotations

import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import streamlit as st

from mdcs import auth, auth_sessions


class FakeSessionStore:
    """The session table, in memory, with the behaviour that matters.

    Only three things about the real table are worth imitating here: rows
    are keyed by the hash and never by the cookie, a read extends the life
    of what it read, and an expired row reads as nothing.
    """

    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}
        self.tables_created = 0

    # -- the mdcs.cloud.db surface this module uses -------------------------

    def database_configured(self) -> bool:
        return True

    def ensure_session_table(self) -> None:
        self.tables_created += 1

    def remember_session(self, token_hash, **fields) -> None:
        row = self.rows.get(token_hash, {})
        row.update(fields)
        row["ends_at"] = time.time() + float(fields["lifetime_seconds"])
        self.rows[token_hash] = row

    def load_session(self, token_hash, *, lifetime_seconds):
        row = self.rows.get(token_hash)
        if row is None or row["ends_at"] <= time.time():
            return None
        row["ends_at"] = time.time() + float(lifetime_seconds)
        return {
            "user_id": row.get("user_id"),
            "email": row.get("email"),
            "access_token": row.get("access_token"),
            "refresh_token": row.get("refresh_token"),
            "token_expires": row.get("token_expires"),
        }

    def forget_session(self, token_hash) -> None:
        self.rows.pop(token_hash, None)


class SessionPersistenceTestCase(unittest.TestCase):
    def setUp(self) -> None:
        st.session_state.clear()
        self.addCleanup(st.session_state.clear)
        self.store = FakeSessionStore()
        self.cookies: dict[str, str] = {}
        self.patchers = [
            patch.object(auth_sessions, "_db", lambda: self.store),
            patch.object(auth_sessions, "_database_ready", lambda: True),
            patch.object(auth_sessions, "_cookies", lambda: self.cookies),
            patch.object(auth_sessions, "sync_browser", self.record_sync),
        ]
        for patcher in self.patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.told_the_browser: list[tuple[str, str]] = []

    def record_sync(self) -> None:
        """Stand in for the component iframe, and act as the browser would."""

        pending = st.session_state.pop(auth_sessions._PENDING, None)
        if not pending:
            return
        action, value = pending
        self.told_the_browser.append(pending)
        if action == "set":
            self.cookies[auth_sessions.COOKIE_NAME] = value
        else:
            self.cookies.pop(auth_sessions.COOKIE_NAME, None)

    def a_session(self, access="access-token", refresh="refresh-token"):
        return SimpleNamespace(
            access_token=access,
            refresh_token=refresh,
            expires_at=time.time() + 3600,
            user=SimpleNamespace(id="user-1", email="scribe@example.com"),
        )

    def reload_the_page(self) -> None:
        """What a hard refresh does: a new connection, so no session state.

        The cookie jar survives, because that is the browser's and not the
        server's.
        """
        st.session_state.clear()


class WhatTheBrowserHoldsTests(SessionPersistenceTestCase):
    def test_the_cookie_is_not_a_token(self) -> None:
        """The whole point of the design: the value in the browser is a
        random handle, and neither Supabase token is in it."""

        auth._store_session(self.a_session())
        auth_sessions.sync_browser()
        held = self.cookies[auth_sessions.COOKIE_NAME]
        self.assertNotIn("access-token", held)
        self.assertNotIn("refresh-token", held)
        self.assertNotIn("scribe@example.com", held)
        self.assertGreaterEqual(len(held), 32)

    def test_the_database_keys_on_the_hash_not_the_cookie(self) -> None:
        """A leaked backup of this table must not be a bag of live
        sessions."""

        auth._store_session(self.a_session())
        auth_sessions.sync_browser()
        held = self.cookies[auth_sessions.COOKIE_NAME]
        self.assertNotIn(held, self.store.rows)
        self.assertIn(auth_sessions._hash(held), self.store.rows)

    def test_the_tokens_are_kept_on_the_server(self) -> None:
        auth._store_session(self.a_session())
        row = next(iter(self.store.rows.values()))
        self.assertEqual(row["access_token"], "access-token")
        self.assertEqual(row["refresh_token"], "refresh-token")


class SurvivingAReloadTests(SessionPersistenceTestCase):
    def test_a_hard_refresh_does_not_sign_the_visitor_out(self) -> None:
        """The bug this module exists for."""

        auth._store_session(self.a_session())
        auth_sessions.sync_browser()
        self.assertEqual(auth.current_user()["email"], "scribe@example.com")

        self.reload_the_page()
        self.assertIsNone(auth.current_user())

        with patch.dict(
            os.environ,
            {"SUPABASE_URL": "https://x", "SUPABASE_ANON_KEY": "k"},
            clear=True,
        ):
            self.assertTrue(auth.require_sign_in())
        self.assertEqual(auth.current_user()["email"], "scribe@example.com")

    def test_a_visitor_with_no_cookie_still_meets_the_gate(self) -> None:
        with patch.dict(
            os.environ,
            {"SUPABASE_URL": "https://x", "SUPABASE_ANON_KEY": "k"},
            clear=True,
        ):
            with patch.object(auth, "_render_sign_in") as gate:
                self.assertFalse(auth.require_sign_in())
        gate.assert_called_once()

    def test_signing_out_ends_the_session_everywhere(self) -> None:
        """Not only in this tab: the row goes, so a reload cannot walk back
        in, and the cookie is taken back so the browser stops offering it."""

        auth._store_session(self.a_session())
        auth_sessions.sync_browser()
        with patch.object(auth, "_connect"):
            auth.sign_out()
        auth_sessions.sync_browser()
        self.assertEqual(self.store.rows, {})
        self.assertNotIn(auth_sessions.COOKIE_NAME, self.cookies)

        self.reload_the_page()
        with patch.dict(
            os.environ,
            {"SUPABASE_URL": "https://x", "SUPABASE_ANON_KEY": "k"},
            clear=True,
        ):
            with patch.object(auth, "_render_sign_in"):
                self.assertFalse(auth.require_sign_in())

    def test_an_expired_session_is_not_honoured_and_the_cookie_goes(self) -> None:
        auth._store_session(self.a_session())
        auth_sessions.sync_browser()
        for row in self.store.rows.values():
            row["ends_at"] = time.time() - 1

        self.reload_the_page()
        self.assertIsNone(auth_sessions.restore())
        auth_sessions.sync_browser()
        self.assertNotIn(auth_sessions.COOKIE_NAME, self.cookies)

    def test_a_month_away_is_counted_from_the_last_visit(self) -> None:
        """The life slides forward on use, so the clock is absence rather
        than age."""

        auth._store_session(self.a_session())
        auth_sessions.sync_browser()
        row = next(iter(self.store.rows.values()))
        row["ends_at"] = time.time() + 60

        self.reload_the_page()
        self.assertIsNotNone(auth_sessions.restore())
        self.assertGreater(
            row["ends_at"], time.time() + auth_sessions.LIFETIME_SECONDS - 60
        )


class CookieHousekeepingTests(SessionPersistenceTestCase):
    def test_a_token_refresh_does_not_mint_a_second_cookie(self) -> None:
        """Supabase hands out a new access token every hour. Each one used
        to be a candidate for a new cookie the browser would have to be told
        about mid-page; instead the row it already has is written through."""

        auth._store_session(self.a_session())
        auth_sessions.sync_browser()
        first = self.cookies[auth_sessions.COOKIE_NAME]

        auth._store_session(self.a_session(access="access-token-2"))
        auth_sessions.sync_browser()
        self.assertEqual(self.cookies[auth_sessions.COOKIE_NAME], first)
        self.assertEqual(len(self.store.rows), 1)
        row = next(iter(self.store.rows.values()))
        self.assertEqual(row["access_token"], "access-token-2")

    def test_the_browser_is_told_once_not_on_every_run(self) -> None:
        auth._store_session(self.a_session())
        auth_sessions.sync_browser()
        auth_sessions.sync_browser()
        auth_sessions.sync_browser()
        self.assertEqual(len(self.told_the_browser), 1)

    def test_the_cookie_is_secure_only_where_the_deployment_is(self) -> None:
        """A Secure cookie is never sent over plain HTTP, which would mean
        no sign-in at all on a laptop."""

        with patch.dict(
            os.environ, {"MDCS_PUBLIC_URL": "https://mdcs.onrender.com"}, clear=True
        ):
            self.assertTrue(auth_sessions._secure_cookie())
        with patch.dict(
            os.environ, {"MDCS_PUBLIC_URL": "http://localhost:8501"}, clear=True
        ):
            self.assertFalse(auth_sessions._secure_cookie())
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(auth_sessions._secure_cookie())


class DegradingQuietlyTests(unittest.TestCase):
    """Nothing here may ever be the reason somebody cannot sign in."""

    def setUp(self) -> None:
        st.session_state.clear()
        self.addCleanup(st.session_state.clear)

    def test_no_database_means_no_remembering_and_no_error(self) -> None:
        with patch.object(auth_sessions, "_database_ready", lambda: False):
            auth_sessions.remember(
                user={"id": "user-1", "email": "scribe@example.com"},
                access_token="a",
                refresh_token="r",
                token_expires=None,
            )
            self.assertIsNone(auth_sessions.restore())
            auth_sessions.forget()

    def test_a_database_that_raises_does_not_stop_the_sign_in(self) -> None:
        class Broken:
            def ensure_session_table(self):
                raise RuntimeError("no")

            def remember_session(self, *a, **k):
                raise RuntimeError("no")

            def load_session(self, *a, **k):
                raise RuntimeError("no")

            def forget_session(self, *a, **k):
                raise RuntimeError("no")

        with patch.object(auth_sessions, "_database_ready", lambda: True), patch.object(
            auth_sessions, "_db", lambda: Broken()
        ), patch.object(auth_sessions, "_cookies", lambda: {"mdcs_session": "x"}):
            auth_sessions.remember(
                user={"id": "user-1"},
                access_token="a",
                refresh_token="r",
                token_expires=None,
            )
            self.assertIsNone(auth_sessions.restore())
            auth_sessions.forget()

    def test_a_streamlit_that_cannot_read_cookies_reads_none(self) -> None:
        """`st.context` is recent, and a run outside a script context raises
        on touching it. Either way the answer is an empty jar, not a crash."""

        class NoContext:
            @property
            def context(self):
                raise RuntimeError("no script run context")

        with patch.object(auth_sessions, "st", NoContext()):
            self.assertEqual(dict(auth_sessions._cookies()), {})

        class EmptyContext:
            context = SimpleNamespace(cookies=None)

        with patch.object(auth_sessions, "st", EmptyContext()):
            self.assertEqual(dict(auth_sessions._cookies()), {})


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
