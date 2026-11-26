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
        self.assertEqual(root.status_code, 302)
        self.assertEqual(login.status_code, 200)
        self.assertEqual(dashboard.status_code, 302)
        for response in (root, login, dashboard):
            self.assertNotIn(b"private-account@example.com", response.data)
            self.assertNotIn(b"customer@example.com", response.data)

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
        self.assertEqual(response.get_json(), {"sent": 2, "failed_accounts": 0})
        self.assertEqual([item[0] for item in processed], [
            "first@example.com", "second@example.com"
        ])
        self.assertEqual(save_rows.call_count, 2)

    def test_noninteractive_service_requires_a_saved_token_without_starting_oauth(self):
        token_dir = self.test_prefix + "-missing-tokens"
        with patch.object(followup, "TOKEN_DIR", token_dir):
            with self.assertRaisesRegex(
                followup.AuthorizationRequired, "--authorize"
            ):
                followup.get_existing_service("missing@example.com")


if __name__ == "__main__":
    unittest.main()
