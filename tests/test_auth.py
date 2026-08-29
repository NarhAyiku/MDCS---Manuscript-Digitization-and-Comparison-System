from __future__ import annotations

import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import streamlit as st

from mdcs import auth


def _session(access="access-token", refresh="refresh-token", expires_at=None):
    """A stand-in for the Supabase session object the gate stores."""

    return SimpleNamespace(
        access_token=access,
        refresh_token=refresh,
        expires_at=expires_at if expires_at is not None else time.time() + 3600,
        user=SimpleNamespace(id="user-1", email="scribe@example.com"),
    )


class AuthConfigurationTests(unittest.TestCase):
    def test_gate_is_unconfigured_without_both_settings(self) -> None:
        with patch.dict(os.environ, {"SUPABASE_URL": "https://x"}, clear=True):
            self.assertFalse(auth.auth_configured())
        with patch.dict(os.environ, {"SUPABASE_ANON_KEY": "k"}, clear=True):
            self.assertFalse(auth.auth_configured())

    def test_gate_is_configured_with_both_settings(self) -> None:
        with patch.dict(
            os.environ,
            {"SUPABASE_URL": "https://x", "SUPABASE_ANON_KEY": "k"},
            clear=True,
        ):
            self.assertTrue(auth.auth_configured())

    def test_blank_settings_do_not_count_as_configured(self) -> None:
        with patch.dict(
            os.environ,
            {"SUPABASE_URL": "  ", "SUPABASE_ANON_KEY": ""},
            clear=True,
        ):
            self.assertFalse(auth.auth_configured())

    def test_flags_follow_the_shared_false_values(self) -> None:
        for value in ("0", "false", "no", "off", ""):
            with patch.dict(os.environ, {"MDCS_REQUIRE_AUTH": value}, clear=True):
                self.assertFalse(auth.auth_required(), value)
        for value in ("1", "true", "yes"):
            with patch.dict(os.environ, {"MDCS_REQUIRE_AUTH": value}, clear=True):
                self.assertTrue(auth.auth_required(), value)

    def test_sign_up_is_closed_unless_asked_for(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(auth.sign_up_allowed())


class GateTests(unittest.TestCase):
    def setUp(self) -> None:
        st.session_state.clear()
        self.addCleanup(st.session_state.clear)

    def test_unconfigured_local_run_stays_open(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertTrue(auth.require_sign_in())

    def test_required_but_unconfigured_deployment_is_closed(self) -> None:
        """A missing configuration must fail shut, never open."""

        with patch.dict(os.environ, {"MDCS_REQUIRE_AUTH": "1"}, clear=True):
            with patch.object(st, "error") as error:
                self.assertFalse(auth.require_sign_in())
            error.assert_called_once()

    def test_configured_gate_refuses_an_anonymous_visitor(self) -> None:
        with patch.dict(
            os.environ,
            {"SUPABASE_URL": "https://x", "SUPABASE_ANON_KEY": "k"},
            clear=True,
        ):
            with patch.object(auth, "_render_sign_in") as form:
                self.assertFalse(auth.require_sign_in())
            form.assert_called_once()

    def test_a_live_session_passes_the_gate(self) -> None:
        auth._store_session(_session())
        with patch.dict(
            os.environ,
            {"SUPABASE_URL": "https://x", "SUPABASE_ANON_KEY": "k"},
            clear=True,
        ):
            self.assertTrue(auth.require_sign_in())


class SessionTests(unittest.TestCase):
    def setUp(self) -> None:
        st.session_state.clear()
        self.addCleanup(st.session_state.clear)

    def test_only_the_identity_is_kept_from_a_session(self) -> None:
        auth._store_session(_session())

        self.assertEqual(
            auth.current_user(),
            {"id": "user-1", "email": "scribe@example.com"},
        )

    def test_an_expired_session_is_refreshed(self) -> None:
        auth._store_session(_session(expires_at=time.time() - 10))
        renewed = _session(access="renewed-token")

        with patch.object(auth, "_connect") as connect:
            connect.return_value.auth.refresh_session.return_value = (
                SimpleNamespace(session=renewed)
            )
            self.assertTrue(auth._session_live())

        self.assertEqual(st.session_state[auth._ACCESS_TOKEN], "renewed-token")

    def test_a_failed_refresh_clears_the_session(self) -> None:
        auth._store_session(_session(expires_at=time.time() - 10))

        with patch.object(auth, "_connect") as connect:
            connect.return_value.auth.refresh_session.side_effect = RuntimeError
            self.assertFalse(auth._session_live())

        self.assertIsNone(auth.current_user())
        self.assertNotIn(auth._ACCESS_TOKEN, st.session_state)

    def test_sign_out_clears_the_session_even_when_supabase_is_unreachable(
        self,
    ) -> None:
        auth._store_session(_session())

        with patch.object(auth, "_connect") as connect:
            connect.return_value.auth.sign_out.side_effect = RuntimeError
            auth.sign_out()

        self.assertIsNone(auth.current_user())

    def test_an_unknown_expiry_is_treated_as_live(self) -> None:
        """Supabase rejects a stale token; locking out a valid one is worse."""

        auth._store_session(_session(expires_at="not-a-number"))

        self.assertTrue(auth._session_live())


class FailureMessageTests(unittest.TestCase):
    def setUp(self) -> None:
        st.session_state.clear()
        self.addCleanup(st.session_state.clear)

    def test_a_provider_error_does_not_reach_the_page(self) -> None:
        """Whether an address has an account must not be disclosed."""

        from supabase import AuthApiError

        message = auth._describe_failure(
            AuthApiError("no user found for email scribe@example.com", "400", 400)
        )

        self.assertEqual(message, "Email or password not recognised.")
        self.assertNotIn("scribe@example.com", message)

    def test_an_unconfirmed_account_is_named_rather_than_blamed(self) -> None:
        """Reporting this as a bad password sends someone to reset a good one."""

        from supabase import AuthApiError

        message = auth._describe_failure(
            AuthApiError("Email not confirmed", "400", "email_not_confirmed")
        )

        self.assertIn("not been confirmed", message)
        self.assertNotIn("password", message)

    def test_other_provider_codes_stay_generic(self) -> None:
        """Only the unconfirmed case is named; everything else stays opaque."""

        from supabase import AuthApiError

        for code in ("invalid_credentials", "user_not_found", None):
            message = auth._describe_failure(
                AuthApiError("nope", "400", code)
            )
            self.assertEqual(message, "Email or password not recognised.", code)

    def test_an_unexpected_failure_is_reported_without_detail(self) -> None:
        message = auth._describe_failure(RuntimeError("connection to https://x failed"))

        self.assertNotIn("https://x", message)
        self.assertIn("unavailable", message)

    def test_a_failed_sign_in_stores_nothing(self) -> None:
        with patch.object(auth, "_connect") as connect:
            connect.return_value.auth.sign_in_with_password.side_effect = (
                RuntimeError
            )
            error = auth._sign_in("scribe@example.com", "wrong")

        self.assertIsNotNone(error)
        self.assertIsNone(auth.current_user())


if __name__ == "__main__":
    unittest.main()
