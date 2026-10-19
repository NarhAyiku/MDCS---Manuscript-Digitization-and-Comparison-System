from __future__ import annotations

import inspect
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


class TimeoutGateTests(unittest.TestCase):
    """The server ends a session that has sat unused, or lived too long."""

    CONFIGURED = {"SUPABASE_URL": "https://x", "SUPABASE_ANON_KEY": "k"}

    def setUp(self) -> None:
        st.session_state.clear()
        self.addCleanup(st.session_state.clear)
        watch = patch.object(auth.auth_sessions, "watch_idle")
        self.watch = watch.start()
        self.addCleanup(watch.stop)

    def test_passing_the_gate_stamps_the_activity_and_arms_the_browser(self) -> None:
        auth._store_session(_session())
        with patch.dict(os.environ, self.CONFIGURED, clear=True):
            self.assertTrue(auth.require_sign_in())
        self.assertAlmostEqual(st.session_state[auth._LAST_ACTIVE], time.time(), delta=5)
        self.assertAlmostEqual(st.session_state[auth._SIGNED_IN_AT], time.time(), delta=5)
        self.watch.assert_called_once()

    def test_a_session_unused_past_the_idle_limit_is_ended_and_explained(self) -> None:
        auth._store_session(_session())
        st.session_state[auth._LAST_ACTIVE] = time.time() - 31 * 60
        with patch.dict(os.environ, self.CONFIGURED, clear=True):
            with patch.object(auth, "_render_sign_in") as form:
                self.assertFalse(auth.require_sign_in())
        form.assert_called_once()
        self.assertIsNone(auth.current_user())
        self.assertNotIn(auth._ACCESS_TOKEN, st.session_state)
        self.assertEqual(st.session_state[auth.auth_sessions.ENDED_NOTICE], "idle")
        self.assertIn("30 minutes without activity", auth.timed_out_notice("idle"))

    def test_a_sign_in_older_than_a_day_is_ended_even_in_use(self) -> None:
        auth._store_session(_session())
        st.session_state[auth._SIGNED_IN_AT] = time.time() - 25 * 3600
        st.session_state[auth._LAST_ACTIVE] = time.time() - 5
        with patch.dict(os.environ, self.CONFIGURED, clear=True):
            with patch.object(auth, "_render_sign_in") as form:
                self.assertFalse(auth.require_sign_in())
        form.assert_called_once()
        self.assertEqual(st.session_state[auth.auth_sessions.ENDED_NOTICE], "absolute")
        self.assertIn("24 hours at most", auth.timed_out_notice("absolute"))

    def test_a_token_refresh_does_not_restart_the_absolute_clock(self) -> None:
        auth._store_session(_session())
        began = time.time() - 3600
        st.session_state[auth._SIGNED_IN_AT] = began
        auth._store_session(_session())  # what the hourly refresh does
        self.assertEqual(st.session_state[auth._SIGNED_IN_AT], began)

    def test_the_notice_never_names_a_framework_or_a_code(self) -> None:
        for reason in ("idle", "absolute", "ended"):
            text = auth.timed_out_notice(reason)
            self.assertIn("nothing is lost", text)
            for banned in ("Streamlit", "session_state", "token", "cookie", "401"):
                self.assertNotIn(banned, text)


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


class OfferedProviderTests(unittest.TestCase):
    """A configured provider is drawn only once Supabase has it enabled.

    On 2026-10-08 the live sign-in page offered "Continue with Google" while
    the Supabase project still had Google switched off, and the button led
    to Supabase's error page (EL-146). The gate now asks the project.
    """

    def setUp(self) -> None:
        auth._provider_check.clear()
        self.env = patch.dict(
            os.environ,
            {
                "SUPABASE_URL": "https://ref.supabase.co",
                "SUPABASE_ANON_KEY": "anon",
                "MDCS_OAUTH_PROVIDERS": "google, github",
            },
            clear=True,
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(auth._provider_check.clear)

    def test_an_enabled_provider_is_offered(self) -> None:
        settings = {"external": {"google": True, "github": False, "email": True}}
        with patch.object(auth, "_ask_supabase_settings", return_value=settings) as ask:
            self.assertEqual(auth.offered_providers(), ["google"])
        ask.assert_called_once_with("https://ref.supabase.co", "anon")

    def test_a_provider_supabase_has_not_enabled_is_held_back(self) -> None:
        settings = {"external": {"google": False, "email": True}}
        with patch.object(auth, "_ask_supabase_settings", return_value=settings):
            self.assertEqual(auth.offered_providers(), [])

    def test_nothing_is_offered_while_supabase_cannot_be_asked(self) -> None:
        """An unknown answer must not become a button to an error page."""

        with patch.object(auth, "_ask_supabase_settings", side_effect=RuntimeError):
            self.assertEqual(auth.offered_providers(), [])

    def test_a_failed_ask_is_not_remembered(self) -> None:
        settings = {"external": {"google": True}}
        with patch.object(
            auth, "_ask_supabase_settings", side_effect=[RuntimeError, settings]
        ) as ask:
            self.assertEqual(auth.offered_providers(), [])
            self.assertEqual(auth.offered_providers(), ["google"])
        self.assertEqual(ask.call_count, 2)

    def test_the_answer_is_kept_and_asked_again_after_the_ttl(self) -> None:
        settings = {"external": {"google": True}}
        with patch.object(auth, "_ask_supabase_settings", return_value=settings) as ask:
            with patch.object(auth.time, "time", return_value=1_000.0):
                auth.offered_providers()
                auth.offered_providers()
            self.assertEqual(ask.call_count, 1)
            later = 1_000.0 + auth._PROVIDER_CHECK_TTL_SECONDS + 1
            with patch.object(auth.time, "time", return_value=later):
                auth.offered_providers()
            self.assertEqual(ask.call_count, 2)

    def test_no_configured_provider_means_no_ask_at_all(self) -> None:
        with patch.dict(os.environ, {"MDCS_OAUTH_PROVIDERS": ""}):
            with patch.object(auth, "_ask_supabase_settings") as ask:
                self.assertEqual(auth.offered_providers(), [])
        ask.assert_not_called()

    def test_an_unconfigured_gate_offers_nothing(self) -> None:
        with patch.dict(os.environ, {"SUPABASE_URL": ""}):
            with patch.object(auth, "_ask_supabase_settings") as ask:
                self.assertEqual(auth.offered_providers(), [])
        ask.assert_not_called()

    def test_the_settings_endpoint_is_the_public_one(self) -> None:
        """The same unauthenticated endpoint the dashboard reads."""

        response = SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"external": {"google": True}},
        )
        with patch("httpx.get", return_value=response) as get:
            auth._ask_supabase_settings("https://ref.supabase.co/", "anon")
        get.assert_called_once_with(
            "https://ref.supabase.co/auth/v1/settings",
            headers={"apikey": "anon"},
            timeout=auth._PROVIDER_CHECK_TIMEOUT_SECONDS,
        )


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



class NoSharedSessionTests(unittest.TestCase):
    """EL-067: one visitor must never act through another's session."""

    def setUp(self) -> None:
        st.session_state.clear()
        self.addCleanup(st.session_state.clear)

    def test_every_call_gets_its_own_client(self) -> None:
        with patch("supabase.create_client", side_effect=lambda *a, **k: object()):
            self.assertIsNot(auth._client("https://x", "k"), auth._client("https://x", "k"))

    def test_a_password_change_is_bound_to_this_visitors_tokens(self) -> None:
        """Another visitor signing in between must not become the target."""

        auth._store_session(_session(access="mine-a", refresh="mine-r"))
        with patch.object(auth, "_connect") as connect:
            gotrue = connect.return_value.auth
            self.assertIsNone(auth._update_password("new-secret-1"))

        gotrue.set_session.assert_called_once_with("mine-a", "mine-r")
        gotrue.update_user.assert_called_once_with({"password": "new-secret-1"})

    def test_a_password_change_without_a_session_touches_nobody(self) -> None:
        with patch.object(auth, "_connect") as connect:
            error = auth._update_password("new-secret-1")

        self.assertIsNotNone(error)
        connect.return_value.auth.update_user.assert_not_called()

    def test_sign_out_ends_only_this_visitors_session(self) -> None:
        auth._store_session(_session(access="mine-a", refresh="mine-r"))
        with patch.object(auth, "_connect") as connect:
            auth.sign_out()

        gotrue = connect.return_value.auth
        gotrue.set_session.assert_called_once_with("mine-a", "mine-r")
        gotrue.sign_out.assert_called_once_with({"scope": "local"})
        self.assertIsNone(auth.current_user())


class ProviderRefusalTests(unittest.TestCase):
    """A provider return that carries an error, not a code, is said plainly.

    The first live Google sign-in (2026-10-19) came back as
    ``?error=access_denied&error_code=signup_disabled&error_description=…``
    because the Google address had no MDCS account and sign-ups were off.
    The gate deleted the parameters and drew the form again, and the owner
    reported "nothing came".
    """

    def setUp(self) -> None:
        st.session_state.clear()
        self.addCleanup(st.session_state.clear)
        self.env = patch.dict(os.environ, {"MDCS_OAUTH_PROVIDERS": "google"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def _return_with(self, params: dict[str, str]) -> bool:
        with patch.object(auth, "_query_value", side_effect=params.get):
            with patch.object(auth, "_clear_return_params") as clear:
                handled = auth.handle_auth_return()
        self.clear = clear
        return handled

    def test_a_refused_account_is_told_why(self) -> None:
        handled = self._return_with(
            {
                "error": "access_denied",
                "error_code": "signup_disabled",
                "error_description": "Signups not allowed for this instance",
                auth._RETURN_KEY: "provider",
            }
        )

        self.assertTrue(handled)
        kind, message = st.session_state[auth._NOTICE]
        self.assertEqual(kind, "error")
        self.assertIn("Google account has no MDCS account", message)
        self.clear.assert_called_once()

    def test_the_providers_own_description_is_never_rendered(self) -> None:
        """It arrives in the address bar, where anyone can write it."""

        self._return_with(
            {
                "error": "server_error",
                "error_code": "unexpected_failure",
                "error_description": "[click here](https://evil.example)",
            }
        )

        _, message = st.session_state[auth._NOTICE]
        self.assertNotIn("evil.example", message)
        self.assertNotIn("unexpected_failure", message)
        self.assertIn("did not complete", message)

    def test_an_error_without_a_code_still_shows_a_notice(self) -> None:
        self._return_with({"error": "access_denied"})
        self.assertIn(auth._NOTICE, st.session_state)

    def test_a_code_wins_over_a_stale_error(self) -> None:
        """A return carrying both is a sign-in; the exchange decides."""

        params = {"error": "x", auth._RETURN_KEY: "provider"}
        with patch.object(auth, "_query_value", side_effect=params.get):
            with patch.object(auth, "pending_provider_code", return_value="code-1"):
                with patch.object(auth, "_clear_return_params"):
                    with patch.object(
                        auth, "_complete_provider_sign_in", return_value=None
                    ) as complete:
                        auth.handle_auth_return()
        complete.assert_called_once_with("code-1")
        self.assertNotIn(auth._NOTICE, st.session_state)

    def test_error_code_is_cleared_from_the_address_bar(self) -> None:
        source = inspect.getsource(auth._clear_return_params)
        self.assertIn('"error_code"', source)

    def test_a_plain_visit_is_still_not_a_return(self) -> None:
        self.assertFalse(self._return_with({}))


class AdmittedAccountTests(unittest.TestCase):
    """MDCS_ALLOWED_ACCOUNTS decides who may enter once signed in.

    With public sign-in (Supabase sign-ups open, "Continue with Google"),
    anyone with a Google account can create an MDCS account; this list is
    what keeps that from being anyone reading pages on the owner's keys.
    """

    def setUp(self) -> None:
        st.session_state.clear()
        self.addCleanup(st.session_state.clear)

    def test_an_empty_list_admits_everyone(self) -> None:
        with patch.dict(os.environ, {"MDCS_ALLOWED_ACCOUNTS": ""}, clear=True):
            self.assertTrue(auth.account_admitted({"email": "anyone@example.org"}))
            self.assertTrue(auth.account_admitted({"email": ""}))
            self.assertTrue(auth.account_admitted(None))

    def test_an_address_or_its_domain_is_admitted(self) -> None:
        env = {"MDCS_ALLOWED_ACCOUNTS": "Scribe@Example.org, @University.edu"}
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(auth.allowed_accounts(), ["scribe@example.org", "@university.edu"])
            self.assertTrue(auth.account_admitted({"email": "scribe@example.org"}))
            self.assertTrue(auth.account_admitted({"email": "SCRIBE@example.org"}))
            self.assertTrue(auth.account_admitted({"email": "reader@university.edu"}))
            self.assertFalse(auth.account_admitted({"email": "reader@example.org"}))
            self.assertFalse(auth.account_admitted({"email": "scribe@example.org.evil"}))
            self.assertFalse(auth.account_admitted({"email": ""}))
            self.assertFalse(auth.account_admitted(None))

    def test_a_signed_in_account_outside_the_list_is_signed_out_with_a_reason(self) -> None:
        env = {
            "SUPABASE_URL": "https://ref.supabase.co",
            "SUPABASE_ANON_KEY": "anon",
            "MDCS_ALLOWED_ACCOUNTS": "@university.edu",
        }
        st.session_state[auth._ACCESS_TOKEN] = "t"
        st.session_state[auth._USER] = {"id": "u1", "email": "stranger@example.org"}
        with patch.dict(os.environ, env, clear=True):
            with patch.object(auth, "_session_live", side_effect=[True, False]):
                with patch.object(auth, "_timed_out", return_value=None):
                    with patch.object(auth, "sign_out") as sign_out:
                        with patch.object(auth.auth_sessions, "sync_browser"):
                            with patch.object(auth, "_render_sign_in") as form:
                                self.assertFalse(auth.require_sign_in())
        sign_out.assert_called_once()
        form.assert_called_once()
        self.assertEqual(st.session_state[auth._NOTICE], ("error", auth.NOT_ADMITTED_NOTICE))

    def test_an_admitted_account_goes_through(self) -> None:
        env = {
            "SUPABASE_URL": "https://ref.supabase.co",
            "SUPABASE_ANON_KEY": "anon",
            "MDCS_ALLOWED_ACCOUNTS": "@university.edu",
        }
        st.session_state[auth._ACCESS_TOKEN] = "t"
        st.session_state[auth._USER] = {"id": "u1", "email": "reader@university.edu"}
        with patch.dict(os.environ, env, clear=True):
            with patch.object(auth, "_session_live", return_value=True):
                with patch.object(auth, "_timed_out", return_value=None):
                    with patch.object(auth, "sign_out") as sign_out:
                        with patch.object(auth.auth_sessions, "sync_browser"):
                            with patch.object(auth.auth_sessions, "watch_idle"):
                                self.assertTrue(auth.require_sign_in())
        sign_out.assert_not_called()


class NewcomerCaptionTests(unittest.TestCase):
    """The gate says a provider button creates an account only when it does."""

    def setUp(self) -> None:
        auth._provider_check.clear()
        self.addCleanup(auth._provider_check.clear)
        self.env = patch.dict(
            os.environ,
            {"SUPABASE_URL": "https://ref.supabase.co", "SUPABASE_ANON_KEY": "anon"},
            clear=True,
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_sign_ups_open_follows_supabase(self) -> None:
        with patch.object(auth, "_ask_supabase_settings", return_value={"disable_signup": False}):
            self.assertTrue(auth.sign_ups_open())
        auth._provider_check.clear()
        with patch.object(auth, "_ask_supabase_settings", return_value={"disable_signup": True}):
            self.assertFalse(auth.sign_ups_open())
        auth._provider_check.clear()
        with patch.object(auth, "_ask_supabase_settings", side_effect=RuntimeError):
            self.assertFalse(auth.sign_ups_open())

    def test_the_caption_appears_when_sign_ups_are_open_and_nobody_is_turned_away(self) -> None:
        with patch.object(auth, "_ask_supabase_settings", return_value={"disable_signup": False}):
            self.assertEqual(
                auth.newcomer_caption(["google"]),
                "New to MDCS? Continue with Google creates your account.",
            )

    def test_no_caption_when_sign_ups_are_closed(self) -> None:
        with patch.object(auth, "_ask_supabase_settings", return_value={"disable_signup": True}):
            self.assertIsNone(auth.newcomer_caption(["google"]))

    def test_no_caption_when_an_allow_list_would_turn_the_account_away(self) -> None:
        with patch.dict(os.environ, {"MDCS_ALLOWED_ACCOUNTS": "@university.edu"}):
            with patch.object(auth, "_ask_supabase_settings", return_value={"disable_signup": False}):
                self.assertIsNone(auth.newcomer_caption(["google"]))

    def test_no_caption_without_a_provider(self) -> None:
        self.assertIsNone(auth.newcomer_caption([]))


class ProviderRoundTripTests(unittest.TestCase):
    """The return from Google arrives on a new, empty session."""

    def setUp(self) -> None:
        st.session_state.clear()
        self.addCleanup(st.session_state.clear)
        lock, flows = auth._pending_flows()
        flows.clear()
        self.addCleanup(flows.clear)

    def _start(self) -> str:
        with patch.dict(os.environ, {"MDCS_PUBLIC_URL": "https://mdcs.example"}):
            with patch.object(auth, "_connect") as connect:
                gotrue = connect.return_value.auth
                gotrue.sign_in_with_oauth.return_value = SimpleNamespace(url="u")
                gotrue._storage_key = "sb"
                gotrue._storage.get_item.return_value = "verifier-abc"
                auth._provider_url("google")
        options = gotrue.sign_in_with_oauth.call_args[0][0]["options"]
        query = dict(
            part.split("=", 1) for part in options["redirect_to"].split("?")[1].split("&")
        )
        self.assertEqual(query[auth._RETURN_KEY], "provider")
        return query[auth._FLOW_KEY]

    def _finish(self, flow_id: str):
        with patch.object(
            auth,
            "_query_value",
            side_effect=lambda key: flow_id if key == auth._FLOW_KEY else None,
        ):
            with patch.object(auth, "_connect") as connect:
                exchange = connect.return_value.auth.exchange_code_for_session
                exchange.return_value = SimpleNamespace(session=_session())
                auth._complete_provider_sign_in("code-1")
        return exchange.call_args[0][0]

    def test_the_verifier_survives_the_trip_to_the_provider(self) -> None:
        flow_id = self._start()
        st.session_state.clear()  # the browser comes back on a new connection

        params = self._finish(flow_id)

        self.assertEqual(params["code_verifier"], "verifier-abc")
        self.assertEqual(auth.current_user()["email"], "scribe@example.com")

    def test_a_flow_is_spent_on_first_use(self) -> None:
        flow_id = self._start()
        st.session_state.clear()
        self._finish(flow_id)
        st.session_state.clear()

        self.assertNotIn("code_verifier", self._finish(flow_id))

    def test_an_abandoned_flow_expires(self) -> None:
        flow_id = self._start()
        lock, flows = auth._pending_flows()
        started, verifier = flows[flow_id]
        flows[flow_id] = (started - auth._FLOW_TTL_SECONDS - 1, verifier)

        self.assertIsNone(auth._take_verifier(flow_id))

    def test_the_store_cannot_grow_without_bound(self) -> None:
        for n in range(auth._FLOW_LIMIT + 5):
            auth._hold_verifier(f"flow-{n}", "v")

        lock, flows = auth._pending_flows()
        self.assertEqual(len(flows), auth._FLOW_LIMIT)
        self.assertNotIn("flow-0", flows)


class RecoveryLinkTests(unittest.TestCase):
    def setUp(self) -> None:
        st.session_state.clear()
        self.addCleanup(st.session_state.clear)

    def _arrive(self, params: dict[str, str]):
        with patch.object(auth, "_query_value", side_effect=params.get):
            with patch.object(auth, "_clear_return_params") as cleared:
                with patch.object(auth, "_connect") as connect:
                    verify = connect.return_value.auth.verify_otp
                    verify.return_value = SimpleNamespace(session=_session())
                    handled = auth.handle_auth_return()
        return handled, verify, cleared

    def test_a_token_hash_link_opens_the_new_password_panel(self) -> None:
        handled, verify, cleared = self._arrive(
            {"mdcs_auth": "recovery", "type": "recovery", "token_hash": "th-1"}
        )

        self.assertTrue(handled)
        verify.assert_called_once_with({"type": "recovery", "token_hash": "th-1"})
        self.assertEqual(st.session_state[auth._PANEL], "recovery")
        self.assertEqual(auth.current_user()["email"], "scribe@example.com")
        cleared.assert_called_once()

    def test_a_spent_link_says_so_and_signs_nobody_in(self) -> None:
        with patch.object(
            auth,
            "_query_value",
            side_effect={"type": "recovery", "token_hash": "th-1"}.get,
        ):
            with patch.object(auth, "_clear_return_params"):
                with patch.object(auth, "_connect") as connect:
                    connect.return_value.auth.verify_otp.side_effect = RuntimeError(
                        "otp expired"
                    )
                    self.assertTrue(auth.handle_auth_return())

        kind, message = st.session_state[auth._NOTICE]
        self.assertEqual(kind, "error")
        self.assertNotIn("otp", message)
        self.assertIsNone(auth.current_user())
        self.assertNotIn(auth._PANEL, st.session_state)

    def test_a_token_hash_of_another_type_is_not_treated_as_recovery(self) -> None:
        with patch.object(
            auth, "_query_value", side_effect={"type": "signup", "token_hash": "t"}.get
        ):
            self.assertIsNone(auth.pending_recovery_token())


if __name__ == "__main__":
    unittest.main()
