import os
import re
import secrets
import sqlite3
import unittest
from unittest.mock import patch

import followup
import webapp


class ProfileRequest:
    def __init__(self, email):
        self.email = email

    def execute(self):
        return {"emailAddress": self.email}


class ProfileUsers:
    def __init__(self, email):
        self.email = email

    def getProfile(self, **kwargs):
        return ProfileRequest(self.email)


class ProfileService:
    def __init__(self, email):
        self.email = email

    def users(self):
        return ProfileUsers(self.email)


class SharedDashboardTests(unittest.TestCase):
    def setUp(self):
        self.database_env_patcher = patch.dict(
            os.environ, {"DATABASE_URL": "", "TOKEN_ENCRYPTION_KEY": ""}
        )
        self.database_env_patcher.start()
        self.test_prefix = os.path.join(
            os.path.dirname(__file__), ".test-webapp-" + secrets.token_hex(8)
        )
        self.database = self.test_prefix + ".sqlite3"
        self.accounts_patcher = patch.object(followup, "ACCOUNTS", {})
        self.accounts_patcher.start()
        self.sheet_config_patcher = patch.object(
            followup,
            "SHEET_CONFIG_FILE",
            self.test_prefix + ".sheet.json",
        )
        self.sheet_config_patcher.start()
        self.config = {
            "TESTING": True,
            "SECRET_KEY": "test-session-secret-that-is-long-enough",
            "APP_PASSWORD": "test-shared-password-long",
            "CRON_TOKEN": "test-cron-secret-long",
            "DATABASE": self.database,
            "SESSION_COOKIE_SECURE": False,
        }
        self.app = webapp.create_app(self.config)
        self.client = self.app.test_client()

    def tearDown(self):
        self.sheet_config_patcher.stop()
        self.accounts_patcher.stop()
        self.database_env_patcher.stop()
        for suffix in ("", "-journal", "-wal", "-shm"):
            path = self.database + suffix
            if os.path.exists(path):
                os.remove(path)

    def _csrf(self, base_url=None):
        response = self.client.get("/login", base_url=base_url)
        self.assertEqual(response.status_code, 200)
        return re.search(
            rb'name="csrf_token" value="([^"]+)"', response.data
        ).group(1).decode()

    def _sign_in(self, base_url=None):
        csrf = self._csrf(base_url=base_url)
        response = self.client.post(
            "/login",
            data={"csrf_token": csrf, "password": self.config["APP_PASSWORD"]},
            base_url=base_url,
        )
        self.assertEqual(response.status_code, 302)

    def _insert_account(self, email):
        connection = sqlite3.connect(self.database)
        try:
            connection.execute("INSERT INTO accounts (email) VALUES (?)", (email,))
            connection.commit()
        finally:
            connection.close()

    def test_app_refuses_missing_or_weak_shared_secrets(self):
        incomplete = dict(self.config)
        incomplete.update(SECRET_KEY=None, APP_PASSWORD=None, CRON_TOKEN=None)
        with self.assertRaisesRegex(RuntimeError, "SESSION_SECRET"):
            webapp.create_app(incomplete)

        for config_name, value, environment_name in (
            ("SECRET_KEY", "short", "SESSION_SECRET"),
            ("APP_PASSWORD", "short", "APP_PASSWORD"),
            ("CRON_TOKEN", "short", "CRON_TOKEN"),
        ):
            with self.subTest(environment_name=environment_name):
                weak = dict(self.config)
                weak[config_name] = value
                with self.assertRaisesRegex(RuntimeError, environment_name):
                    webapp.create_app(weak)

    def test_unauthenticated_routes_never_render_registered_or_customer_emails(self):
        self._insert_account("private-account@example.com")
        root = self.client.get("/")
        login = self.client.get("/login")
        dashboard = self.client.get("/dashboard")
        self.assertEqual(root.status_code, 200)
        self.assertIn(b"Good follow-ups.", root.data)
        self.assertIn(b"href=\"/login\"", root.data)
        self.assertEqual(login.status_code, 200)
        self.assertEqual(dashboard.status_code, 302)
        for response in (root, login, dashboard):
            self.assertNotIn(b"private-account@example.com", response.data)
            self.assertNotIn(b"customer@example.com", response.data)

    def test_privacy_and_terms_are_public_and_linked_from_the_ui(self):
        privacy = self.client.get("/privacy")
        terms = self.client.get("/terms")
        login = self.client.get("/login")

        self.assertEqual(privacy.status_code, 200)
        self.assertIn(b"not a public or consumer service", privacy.data)
        self.assertIn(b"reads sent messages and their threads", privacy.data)
        self.assertEqual(terms.status_code, 200)
        self.assertIn(b"up to two scheduled follow-up replies", terms.data)
        self.assertIn(b'href="/privacy"', login.data)
        self.assertIn(b'href="/terms"', login.data)
        self._sign_in()
        dashboard = self.client.get("/dashboard")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn(b'href="/privacy"', dashboard.data)
        self.assertIn(b'href="/terms"', dashboard.data)
        homepage = self.client.get("/")
        self.assertEqual(homepage.status_code, 200)
        self.assertIn(b"Go to your dashboard", homepage.data)

    def test_shared_password_authenticates_dashboard_and_rejects_bad_password(self):
        self._insert_account("staff@example.com")
        csrf = self._csrf()
        rejected = self.client.post(
            "/login", data={"csrf_token": csrf, "password": "incorrect"}
        )
        self.assertEqual(rejected.status_code, 401)
        self.assertNotIn(b"incorrect", rejected.data)

        with patch(
            "followup.get_existing_service",
            return_value=(ProfileService("staff@example.com"), None, "staff@example.com"),
        ):
            accepted = self.client.post(
                "/login",
                data={
                    "csrf_token": csrf,
                    "password": self.config["APP_PASSWORD"],
                },
            )
            self.assertEqual(accepted.status_code, 302)
            dashboard = self.client.get("/dashboard")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn(b"staff@example.com", dashboard.data)
        self.assertIn(b"Connected", dashboard.data)

    def test_dashboard_can_add_and_remove_shared_accounts(self):
        self._sign_in()
        with patch(
            "followup.get_existing_service",
            side_effect=followup.AuthorizationRequired("Reauthorize from CLI."),
        ):
            dashboard = self.client.get("/dashboard")
        csrf = re.search(
            rb'name="csrf_token" value="([^"]+)"', dashboard.data
        ).group(1).decode()
        added = self.client.post(
            "/accounts",
            data={"csrf_token": csrf, "email": "new.person@example.com"},
        )
        self.assertEqual(added.status_code, 302)
        with patch(
            "followup.get_existing_service",
            side_effect=followup.AuthorizationRequired("Reauthorize from CLI."),
        ):
            updated = self.client.get("/dashboard")
        self.assertIn(b"new.person@example.com", updated.data)
        self.assertIn(b"Reauthorization required", updated.data)
        self.assertIn(b'id="tracker-email-filter"', updated.data)
        self.assertIn(b"Connect Google", updated.data)
        self.assertNotIn(b"Reauthorize from CLI.", updated.data)
        csrf = re.search(
            rb'name="csrf_token" value="([^"]+)"', updated.data
        ).group(1).decode()
        removed = self.client.post(
            "/accounts/remove",
            data={"csrf_token": csrf, "email": "new.person@example.com"},
        )
        self.assertEqual(removed.status_code, 302)
        restarted_app = webapp.create_app(self.config)
        connection = sqlite3.connect(self.database)
        try:
            remaining = connection.execute(
                "SELECT COUNT(*) FROM accounts WHERE email = ?",
                ("new.person@example.com",),
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(remaining, 0)
        self.assertIsNotNone(restarted_app)

    def test_tracker_report_counts_first_and_second_followups_by_account(self):
        report = webapp._build_tracking_report(
            [
                {
                    "account": "sender@example.com",
                    "recipient": "first@example.com",
                    "subject": "First thread",
                    "first_sent_at": "2026-01-01T10:00:00+00:00",
                    "stage": "1",
                    "status": "active",
                    "followup_1_sent_at": "2026-01-02T10:00:00+00:00",
                    "followup_2_sent_at": "",
                },
                {
                    "account": "sender@example.com",
                    "recipient": "second@example.com",
                    "subject": "Second thread",
                    "first_sent_at": "2026-01-03T10:00:00+00:00",
                    "stage": "2",
                    "status": "done",
                    "followup_1_sent_at": "2026-01-04T10:00:00+00:00",
                    "followup_2_sent_at": "2026-01-05T10:00:00+00:00",
                },
            ],
            [
                {"email": "sender@example.com"},
                {"email": "empty@example.com"},
            ],
        )

        self.assertEqual(report["total_tracked"], 2)
        self.assertEqual(report["totals"]["first_followups_sent"], 2)
        self.assertEqual(report["totals"]["second_followups_sent"], 1)
        self.assertEqual(
            report["accounts"],
            [
                {
                    "account": "empty@example.com",
                    "tracked_emails": 0,
                    "first_followups_sent": 0,
                    "second_followups_sent": 0,
                    "active": 0,
                },
                {
                    "account": "sender@example.com",
                    "tracked_emails": 2,
                    "first_followups_sent": 2,
                    "second_followups_sent": 1,
                    "active": 1,
                },
            ],
        )
        self.assertTrue(report["emails"][0]["second_followup_sent"])
        self.assertTrue(report["emails"][0]["first_followup_sent"])

    def test_tracked_emails_api_requires_login_and_returns_paginated_tracker_data(self):
        self._insert_account("sender@example.com")
        rows = [
            {
                "account": "sender@example.com",
                "recipient": "one@example.com",
                "subject": "One proposal",
                "first_sent_at": "2026-01-01T10:00:00+00:00",
                "stage": "1",
                "status": "active",
                "followup_1_sent_at": "2026-01-02T10:00:00+00:00",
                "followup_2_sent_at": "",
            },
            {
                "account": "sender@example.com",
                "recipient": "two@example.com",
                "subject": "Two proposal",
                "first_sent_at": "2026-01-03T10:00:00+00:00",
                "stage": "2",
                "status": "done",
                "followup_1_sent_at": "2026-01-04T10:00:00+00:00",
                "followup_2_sent_at": "2026-01-05T10:00:00+00:00",
            },
        ]
        self.assertEqual(self.client.get("/api/tracked-emails").status_code, 401)
        self._sign_in()

        with patch("followup.load_csv_rows", return_value=rows):
            response = self.client.get(
                "/api/tracked-emails?page=2&per_page=1"
            )
            invalid_page = self.client.get(
                "/api/tracked-emails?page=1&per_page=101"
            )
            recipient_filter = self.client.get(
                "/api/tracked-emails?email=TWO%40EXAMPLE.COM"
            )
            account_filter = self.client.get(
                "/api/tracked-emails?email=SENDER%40EXAMPLE.COM"
            )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["total_tracked"], 2)
        self.assertEqual(payload["totals"]["first_followups_sent"], 2)
        self.assertEqual(payload["totals"]["second_followups_sent"], 1)
        self.assertEqual(payload["page"], 2)
        self.assertEqual(payload["emails"][0]["recipient"], "one@example.com")
        self.assertTrue(payload["emails"][0]["first_followup_sent"])
        self.assertFalse(payload["emails"][0]["second_followup_sent"])
        self.assertEqual(invalid_page.status_code, 400)
        filtered_payload = recipient_filter.get_json()
        self.assertEqual(filtered_payload["total_tracked"], 1)
        self.assertEqual(filtered_payload["emails"][0]["recipient"], "two@example.com")
        self.assertEqual(filtered_payload["accounts"][0]["tracked_emails"], 1)
        self.assertEqual(account_filter.get_json()["total_tracked"], 2)

    def test_tracked_emails_api_reads_the_configured_google_sheet(self):
        self._insert_account("missing-token@example.com")
        self._insert_account("sheets-reader@example.com")
        self._sign_in()
        sheet_config = self.test_prefix + "-sheet-config.json"
        with open(sheet_config, "w", encoding="utf-8") as file:
            file.write("{}")
        sheet_rows = [
            {
                "account": "sheets-reader@example.com",
                "recipient": "tracked@example.com",
                "subject": "Tracked proposal",
                "first_sent_at": "2026-01-01T10:00:00+00:00",
                "stage": "2",
                "status": "done",
                "followup_1_sent_at": "2026-01-02T10:00:00+00:00",
                "followup_2_sent_at": "2026-01-03T10:00:00+00:00",
            }
        ]
        sheets_service = object()

        def get_service(email, use_sheets):
            self.assertTrue(use_sheets)
            if email == "missing-token@example.com":
                raise followup.AuthorizationRequired("Connect Google.")
            return object(), sheets_service, email

        try:
            with patch.object(followup, "SHEET_CONFIG_FILE", sheet_config), patch(
                "followup.get_existing_service", side_effect=get_service
            ) as get_existing_service, patch(
                "followup.get_spreadsheet",
                return_value=("spreadsheet-id", False),
            ) as get_spreadsheet, patch(
                "followup.load_rows", return_value=sheet_rows
            ) as load_rows:
                response = self.client.get("/api/tracked-emails")
        finally:
            if os.path.isfile(sheet_config):
                os.remove(sheet_config)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["total_tracked"], 1)
        self.assertEqual(response.get_json()["emails"][0]["stage"], 2)
        self.assertEqual(get_existing_service.call_count, 2)
        get_spreadsheet.assert_called_once_with(sheets_service, create=False)
        load_rows.assert_called_once_with(sheets_service, "spreadsheet-id")

    def test_dashboard_generates_google_link_and_saves_authorized_token(self):
        local_origin = "http://127.0.0.1:8000"
        self._insert_account("staff@example.com")
        self._sign_in(base_url=local_origin)

        class FakeCredentials:
            def to_json(self):
                return '{"token": "test-token"}'

        class FakeFlow:
            def __init__(self):
                self.credentials = FakeCredentials()
                self.redirect_uri = None
                self.authorization_code = None
                self.code_verifier = "test-pkce-verifier"

            def authorization_url(self, **kwargs):
                self.authorization_options = kwargs
                return "https://accounts.google.com/authorize?state=state-123", "state-123"

            def fetch_token(self, **kwargs):
                self.authorization_code = kwargs["code"]

        authorization_flow = FakeFlow()
        callback_flow = FakeFlow()
        flow_options = []
        flows = iter((authorization_flow, callback_flow))

        def create_flow(*args, **kwargs):
            flow_options.append(kwargs)
            return next(flows)

        credentials_file = self.test_prefix + ".credentials.json"
        token_dir = self.test_prefix + "-tokens"
        token_file = os.path.join(token_dir, "staff@example.com.json")
        with open(credentials_file, "w", encoding="utf-8") as file:
            file.write("{}")
        try:
            with patch.object(followup, "CREDENTIALS_FILE", credentials_file), \
                    patch.object(followup, "TOKEN_DIR", token_dir), \
                    patch(
                        "google_auth_oauthlib.flow.InstalledAppFlow.from_client_secrets_file",
                        side_effect=create_flow,
                    ), \
                    patch(
                        "googleapiclient.discovery.build",
                        return_value=ProfileService("staff@example.com"),
                    ), \
                    patch(
                        "followup.get_existing_service",
                        side_effect=followup.AuthorizationRequired("Connect Google."),
                    ):
                dashboard = self.client.get("/dashboard", base_url=local_origin)
                csrf = re.search(
                    rb'name="csrf_token" value="([^"]+)"', dashboard.data
                ).group(1).decode()
                requested = self.client.post(
                    "/accounts/authorize",
                    data={"csrf_token": csrf, "email": "staff@example.com"},
                    base_url=local_origin,
                )
                self.assertEqual(requested.status_code, 302)
                self.assertEqual(
                    authorization_flow.redirect_uri,
                    f"{local_origin}/oauth/callback",
                )
                self.assertTrue(flow_options[0]["autogenerate_code_verifier"])
                with self.client.session_transaction(
                    base_url=local_origin
                ) as browser_session:
                    self.assertNotIn("code_verifier", browser_session)
                dashboard = self.client.get("/dashboard", base_url=local_origin)
                self.assertIn(b"Open Google sign-in", dashboard.data)
                self.assertIn(
                    b"https://accounts.google.com/authorize?state=state-123",
                    dashboard.data,
                )

                rejected_callback = self.client.get(
                    "/oauth/callback?state=wrong-state&code=test-code",
                    base_url=local_origin,
                )
                self.assertEqual(rejected_callback.status_code, 400)
                self.assertFalse(os.path.exists(token_file))
                connection = sqlite3.connect(self.database)
                try:
                    pending_flows = connection.execute(
                        "SELECT COUNT(*) FROM oauth_flows WHERE state = ?",
                        ("state-123",),
                    ).fetchone()[0]
                finally:
                    connection.close()
                self.assertEqual(pending_flows, 1)

                callback = self.client.get(
                    "/oauth/callback?state=state-123&code=test-code",
                    base_url=local_origin,
                )
                self.assertEqual(callback.status_code, 302)
                self.assertTrue(os.path.isfile(token_file))
                self.assertEqual(
                    flow_options[1]["code_verifier"],
                    authorization_flow.code_verifier,
                )
                self.assertFalse(flow_options[1]["autogenerate_code_verifier"])
                self.assertEqual(callback_flow.authorization_code, "test-code")
                connection = sqlite3.connect(self.database)
                try:
                    pending_flows = connection.execute(
                        "SELECT COUNT(*) FROM oauth_flows WHERE state = ?",
                        ("state-123",),
                    ).fetchone()[0]
                finally:
                    connection.close()
                self.assertEqual(pending_flows, 0)
        finally:
            if os.path.isfile(credentials_file):
                os.remove(credentials_file)
            if os.path.isfile(token_file):
                os.remove(token_file)
            if os.path.isdir(token_dir):
                os.rmdir(token_dir)

    def test_dashboard_uses_web_oauth_client_for_remote_authorization(self):
        remote_origin = "https://followupx-chi.vercel.app"
        self._insert_account("staff@example.com")
        self._sign_in(base_url=remote_origin)
        self.app.config.update(
            GOOGLE_OAUTH_CLIENT_ID="web-client-id",
            GOOGLE_OAUTH_CLIENT_SECRET="web-client-secret",
            PUBLIC_BASE_URL=remote_origin,
        )

        class FakeCredentials:
            def to_json(self):
                return '{"token": "test-token"}'

        class FakeFlow:
            def __init__(self):
                self.credentials = FakeCredentials()
                self.redirect_uri = None
                self.code_verifier = "web-pkce-verifier"
                self.authorization_code = None

            def authorization_url(self, **kwargs):
                self.authorization_options = kwargs
                return "https://accounts.google.com/authorize?state=web-state", "web-state"

            def fetch_token(self, **kwargs):
                self.authorization_code = kwargs["code"]

        authorization_flow = FakeFlow()
        callback_flow = FakeFlow()
        flow_options = []
        flows = iter((authorization_flow, callback_flow))

        def create_flow(client_config, scopes, **kwargs):
            flow_options.append((client_config, scopes, kwargs))
            return next(flows)

        token_dir = self.test_prefix + "-web-tokens"
        token_file = os.path.join(token_dir, "staff@example.com.json")
        missing_credentials_file = self.test_prefix + "-no-credentials.json"
        try:
            with patch.object(
                followup, "CREDENTIALS_FILE", missing_credentials_file
            ), patch.object(followup, "TOKEN_DIR", token_dir), patch(
                "google_auth_oauthlib.flow.Flow.from_client_config",
                side_effect=create_flow,
            ), patch(
                "googleapiclient.discovery.build",
                return_value=ProfileService("staff@example.com"),
            ), patch(
                "followup.get_existing_service",
                side_effect=followup.AuthorizationRequired("Connect Google."),
            ):
                dashboard = self.client.get("/dashboard", base_url=remote_origin)
                csrf = re.search(
                    rb'name="csrf_token" value="([^"]+)"', dashboard.data
                ).group(1).decode()
                requested = self.client.post(
                    "/accounts/authorize",
                    data={"csrf_token": csrf, "email": "staff@example.com"},
                    base_url=remote_origin,
                )
                self.assertEqual(requested.status_code, 302)
                self.assertEqual(
                    authorization_flow.redirect_uri,
                    f"{remote_origin}/oauth/callback",
                )
                self.assertEqual(
                    flow_options[0][0]["web"]["client_id"], "web-client-id"
                )
                self.assertTrue(
                    flow_options[0][2]["autogenerate_code_verifier"]
                )

                connection = sqlite3.connect(self.database)
                try:
                    pending_flow = connection.execute(
                        "SELECT client_type FROM oauth_flows WHERE state = ?",
                        ("web-state",),
                    ).fetchone()
                finally:
                    connection.close()
                self.assertEqual(pending_flow[0], "web")

                callback = self.client.get(
                    "/oauth/callback?state=web-state&code=test-code",
                    base_url=remote_origin,
                )
                self.assertEqual(callback.status_code, 302)
                self.assertTrue(os.path.isfile(token_file))
                self.assertEqual(
                    flow_options[1][2]["code_verifier"],
                    authorization_flow.code_verifier,
                )
                self.assertFalse(
                    flow_options[1][2]["autogenerate_code_verifier"]
                )
                self.assertEqual(callback_flow.authorization_code, "test-code")
        finally:
            if os.path.isfile(token_file):
                os.remove(token_file)
            if os.path.isdir(token_dir):
                os.rmdir(token_dir)

    def test_cron_requires_bearer_token_and_uses_existing_shared_accounts(self):
        self._insert_account("first@example.com")
        self._insert_account("second@example.com")
        rejected = self.client.post(
            "/cron", headers={"Authorization": "Bearer wrong-secret"}
        )
        self.assertEqual(rejected.status_code, 401)

        processed = []

        def process_account(email, rows, dry_run, service, me, quiet=False):
            self.assertTrue(quiet)
            processed.append((email, rows, dry_run, me))
            return 1

        rows = []
        with patch(
            "followup.get_existing_service",
            side_effect=lambda email, use_sheets: (
                ProfileService(email), None, email
            ),
        ), patch("followup.load_csv_rows", return_value=rows), patch(
            "followup.save_csv_rows"
        ) as save_rows, patch(
            "followup.process_account", side_effect=process_account
        ):
            response = self.client.post(
                "/cron",
                headers={"Authorization": "Bearer test-cron-secret-long"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(),
            {
                "sent": 2,
                "failed_accounts": 0,
                "processed_accounts": 2,
                "accounts": [
                    {"email": "first@example.com", "status": "completed", "sent": 1},
                    {"email": "second@example.com", "status": "completed", "sent": 1},
                ],
            },
        )
        self.assertEqual([item[0] for item in processed], [
            "first@example.com", "second@example.com"
        ])
        self.assertEqual(save_rows.call_count, 2)

    def test_public_cron_url_runs_processing_for_anyone_with_the_token(self):
        self._insert_account("public-trigger@example.com")
        unauthorized = self.client.get("/cron?token=wrong-token")
        self.assertEqual(unauthorized.status_code, 401)

        with patch(
            "followup.get_existing_service",
            return_value=(ProfileService("public-trigger@example.com"), None,
                         "public-trigger@example.com"),
        ), patch("followup.load_csv_rows", return_value=[]), patch(
            "followup.save_csv_rows"
        ), patch("followup.process_account", return_value=2):
            response = self.client.get(
                "/cron?token=test-cron-secret-long"
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["sent"], 2)
        self.assertEqual(response.get_json()["processed_accounts"], 1)
        self.assertNotIn("accounts", response.get_json())

    def test_dashboard_can_run_cron_and_displays_the_trigger_url(self):
        self._insert_account("dashboard-trigger@example.com")
        self.assertEqual(
            self.client.post("/cron/run-now").status_code,
            401,
        )
        self._sign_in()
        with patch(
            "followup.get_existing_service",
            side_effect=followup.AuthorizationRequired("Connect Google."),
        ):
            dashboard = self.client.get("/dashboard")
        self.assertIn(b'id="run-cron"', dashboard.data)
        self.assertIn(
            b"http://localhost/cron?token=test-cron-secret-long",
            dashboard.data,
        )
        csrf = re.search(
            rb'id="run-cron"[^>]+data-csrf-token="([^"]+)"',
            dashboard.data,
        ).group(1).decode()

        with patch(
            "followup.get_existing_service",
            return_value=(ProfileService("dashboard-trigger@example.com"), None,
                         "dashboard-trigger@example.com"),
        ), patch("followup.load_csv_rows", return_value=[]), patch(
            "followup.save_csv_rows"
        ), patch("followup.process_account", return_value=1):
            response = self.client.post(
                "/cron/run-now",
                data={"csrf_token": csrf},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["sent"], 1)

    def test_noninteractive_service_requires_a_saved_token_without_starting_oauth(self):
        token_dir = self.test_prefix + "-missing-tokens"
        with patch.object(followup, "TOKEN_DIR", token_dir):
            with self.assertRaisesRegex(
                followup.AuthorizationRequired, "--authorize"
            ):
                followup.get_existing_service("missing@example.com")


if __name__ == "__main__":
    unittest.main()
