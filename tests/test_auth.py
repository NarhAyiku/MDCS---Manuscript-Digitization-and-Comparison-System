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


class ProviderSettingTests(unittest.TestCase):
    """MDCS_OAUTH_PROVIDERS names the providers a deployment offers."""

    def test_no_providers_are_offered_by_default(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(auth.oauth_providers(), [])

    def test_providers_are_read_in_the_order_given(self) -> None:
        with patch.dict(
            os.environ, {"MDCS_OAUTH_PROVIDERS": "google, github"}, clear=True
        ):
            self.assertEqual(auth.oauth_providers(), ["google", "github"])

    def test_a_repeated_provider_is_offered_once(self) -> None:
        """A duplicate would otherwise draw the same button twice."""

        with patch.dict(
            os.environ,
            {"MDCS_OAUTH_PROVIDERS": "google,GOOGLE,google"},
            clear=True,
        ):
            self.assertEqual(auth.oauth_providers(), ["google"])

    def test_an_unknown_provider_keeps_its_own_name(self) -> None:
        self.assertEqual(auth._provider_label("keycloak"), "Keycloak")
        self.assertEqual(auth._provider_label("azure"), "Microsoft")


class ReturnUrlTests(unittest.TestCase):
    def test_no_public_url_leaves_the_choice_to_supabase(self) -> None:
        """Supabase falls back to its Site URL, which is right for one site."""

        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(auth._return_url("provider"))

    def test_the_purpose_travels_in_the_return_address(self) -> None:
        with patch.dict(
            os.environ, {"MDCS_PUBLIC_URL": "https://mdcs.example"}, clear=True
        ):
            self.assertEqual(
                auth._return_url("recovery"),
                "https://mdcs.example?mdcs_auth=recovery",
            )

    def test_an_existing_query_is_kept(self) -> None:
        """A deployment behind a path prefix may already carry a query."""

        with patch.dict(
            os.environ,
            {"MDCS_PUBLIC_URL": "https://mdcs.example/app?tenant=kumado"},
            clear=True,
        ):
            self.assertEqual(
                auth._return_url("provider"),
                "https://mdcs.example/app?tenant=kumado&mdcs_auth=provider",
            )


class PasswordRecoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        st.session_state.clear()
        self.addCleanup(st.session_state.clear)

    def test_the_reply_does_not_reveal_whether_an_account_exists(self) -> None:
        """This form is public, so a distinct reply would test addresses."""

        with patch.object(auth, "_connect") as connect:
            found = auth._send_password_reset("scribe@example.com")
            connect.return_value.auth.reset_password_for_email.side_effect = (
                RuntimeError
            )
            missing = auth._send_password_reset("nobody@example.com")

        self.assertEqual(found, missing)
        self.assertNotIn("scribe@example.com", found)

    def test_a_reset_asks_supabase_to_return_to_the_recovery_panel(self) -> None:
        with patch.dict(
            os.environ, {"MDCS_PUBLIC_URL": "https://mdcs.example"}, clear=True
        ):
            with patch.object(auth, "_connect") as connect:
                auth._send_password_reset("scribe@example.com")

        _, options = connect.return_value.auth.reset_password_for_email.call_args[0]
        self.assertEqual(
            options["redirect_to"], "https://mdcs.example?mdcs_auth=recovery"
        )

    def test_a_resend_reply_also_reveals_nothing(self) -> None:
        with patch.object(auth, "_connect") as connect:
            connect.return_value.auth.resend.side_effect = RuntimeError
            message = auth._resend_confirmation("scribe@example.com")

        self.assertNotIn("scribe@example.com", message)


class ProviderSignInTests(unittest.TestCase):
    def setUp(self) -> None:
        st.session_state.clear()
        self.addCleanup(st.session_state.clear)

    def test_the_code_verifier_is_lifted_into_this_visitors_session(self) -> None:
        """The Supabase client is shared by every visitor in the process.

        Two people starting a provider sign-in at once would overwrite each
        other's PKCE verifier inside that shared client, and both exchanges
        would fail. Each visitor keeps their own copy instead.
        """

        with patch.object(auth, "_connect") as connect:
            gotrue = connect.return_value.auth
            gotrue.sign_in_with_oauth.return_value = SimpleNamespace(
                url="https://supabase.example/authorize?x=1"
            )
            gotrue._storage_key = "sb-auth-token"
            gotrue._storage.get_item.return_value = "verifier-abc"

            url = auth._provider_url("google")

        self.assertEqual(url, "https://supabase.example/authorize?x=1")
        self.assertEqual(st.session_state[auth._CODE_VERIFIER], "verifier-abc")

    def test_a_provider_that_cannot_be_reached_draws_no_button(self) -> None:
        with patch.object(auth, "_connect") as connect:
            connect.return_value.auth.sign_in_with_oauth.side_effect = RuntimeError
            self.assertIsNone(auth._provider_url("google"))

    def test_the_exchange_sends_back_this_visitors_verifier(self) -> None:
        st.session_state[auth._CODE_VERIFIER] = "verifier-abc"

        with patch.object(auth, "_connect") as connect:
            connect.return_value.auth.exchange_code_for_session.return_value = (
                SimpleNamespace(session=_session())
            )
            error = auth._complete_provider_sign_in("code-1")

        params = connect.return_value.auth.exchange_code_for_session.call_args[0][0]
        self.assertIsNone(error)
        self.assertEqual(params["auth_code"], "code-1")
        self.assertEqual(params["code_verifier"], "verifier-abc")
        self.assertEqual(auth.current_user()["email"], "scribe@example.com")

    def test_a_spent_code_is_reported_without_provider_detail(self) -> None:
        st.session_state[auth._CODE_VERIFIER] = "verifier-abc"

        with patch.object(auth, "_connect") as connect:
            connect.return_value.auth.exchange_code_for_session.side_effect = (
                RuntimeError("pkce code already used")
            )
            error = auth._complete_provider_sign_in("code-1")

        self.assertIsNotNone(error)
        self.assertNotIn("pkce", error)
        self.assertIsNone(auth.current_user())

    def test_the_verifier_is_dropped_once_it_has_been_spent(self) -> None:
        """A verifier is single-use; keeping it only risks reusing it."""

        st.session_state[auth._CODE_VERIFIER] = "verifier-abc"

        with patch.object(auth, "_connect") as connect:
            connect.return_value.auth.exchange_code_for_session.side_effect = (
                RuntimeError
            )
            auth._complete_provider_sign_in("code-1")

        self.assertNotIn(auth._CODE_VERIFIER, st.session_state)


class AuthReturnTests(unittest.TestCase):
    def setUp(self) -> None:
        st.session_state.clear()
        self.addCleanup(st.session_state.clear)

    def test_an_ordinary_visit_is_not_a_sign_in_round_trip(self) -> None:
        with patch.object(auth, "_return_purpose", return_value=None):
            with patch.object(auth, "pending_provider_code", return_value=None):
                self.assertFalse(auth.handle_auth_return())

    def test_a_returning_browser_is_kept_off_the_landing(self) -> None:
        """The return address is the site root, which is the landing's URL."""

        with patch.object(auth, "_return_purpose", return_value="provider"):
            with patch.object(auth, "pending_provider_code", return_value="c1"):
                with patch.object(auth, "_clear_return_params"):
                    with patch.object(
                        auth, "_complete_provider_sign_in", return_value=None
                    ):
                        self.assertTrue(auth.handle_auth_return())

    def test_a_recovery_link_opens_the_new_password_panel(self) -> None:
        """Signing them in silently would hide that the link had worked."""

        with patch.object(auth, "_return_purpose", return_value="recovery"):
            with patch.object(auth, "pending_provider_code", return_value="c1"):
                with patch.object(auth, "_clear_return_params"):
                    with patch.object(
                        auth, "_complete_provider_sign_in", return_value=None
                    ):
                        auth.handle_auth_return()

        self.assertEqual(st.session_state[auth._PANEL], "recovery")

    def test_a_failed_return_leaves_a_notice_rather_than_a_blank_gate(self) -> None:
        with patch.object(auth, "_return_purpose", return_value="provider"):
            with patch.object(auth, "pending_provider_code", return_value="c1"):
                with patch.object(auth, "_clear_return_params"):
                    with patch.object(
                        auth, "_complete_provider_sign_in", return_value="no good"
                    ):
                        auth.handle_auth_return()

        self.assertEqual(st.session_state[auth._NOTICE], ("error", "no good"))

    def test_a_recovery_in_progress_still_holds_the_gate_shut(self) -> None:
        """The recovery link signs them in; the gate waits for the password."""

        st.session_state[auth._PANEL] = "recovery"
        with patch.dict(
            os.environ,
            {"SUPABASE_URL": "https://x", "SUPABASE_ANON_KEY": "k"},
            clear=True,
        ):
            with patch.object(auth, "_session_live", return_value=True):
                with patch.object(auth, "_render_sign_in") as gate:
                    self.assertFalse(auth.require_sign_in())

        gate.assert_called_once()


if __name__ == "__main__":
    unittest.main()
