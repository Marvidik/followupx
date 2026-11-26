import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from cryptography.fernet import Fernet

import storage


class SharedStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = os.path.join(self.temp_dir.name, "storage.sqlite3")
        self.key = Fernet.generate_key().decode("ascii")
        self.environment = patch.dict(
            os.environ, {"TOKEN_ENCRYPTION_KEY": self.key}
        )
        self.environment.start()
        storage.initialize(self.database)

    def tearDown(self):
        self.environment.stop()
        self.temp_dir.cleanup()

    def test_google_tokens_are_encrypted_and_round_trip(self):
        token_json = '{"refresh_token":"private-token-value"}'
        storage.save_google_token(self.database, "Staff@Example.com", token_json)

        connection = sqlite3.connect(self.database)
        try:
            ciphertext = connection.execute(
                "SELECT encrypted_token FROM google_tokens WHERE account = ?",
                ("staff@example.com",),
            ).fetchone()[0]
        finally:
            connection.close()

        self.assertNotIn("private-token-value", ciphertext)
        self.assertEqual(
            storage.load_google_token(self.database, "staff@example.com"),
            token_json,
        )

    def test_token_decryption_fails_explicitly_for_the_wrong_key(self):
        storage.save_google_token(self.database, "staff@example.com", '{"token":"x"}')
        with patch.dict(
            os.environ, {"TOKEN_ENCRYPTION_KEY": Fernet.generate_key().decode("ascii")}
        ):
            with self.assertRaisesRegex(RuntimeError, "TOKEN_ENCRYPTION_KEY"):
                storage.load_google_token(self.database, "staff@example.com")

    def test_tracker_round_trip_and_migration_upsert_preserves_existing_rows(self):
        first = {
            "account": "staff@example.com",
            "thread_id": "thread-1",
            "recipient": "first@example.com",
            "stage": "1",
        }
        second = {
            "account": "staff@example.com",
            "thread_id": "thread-2",
            "recipient": "second@example.com",
            "stage": "0",
        }
        storage.save_tracker_rows(self.database, [first])
        storage.save_tracker_rows(self.database, [second])
        storage.upsert_tracker_rows(
            self.database, [{**first, "stage": "2"}]
        )

        rows = storage.load_tracker_rows(self.database)
        by_thread = {row["thread_id"]: row for row in rows}
        self.assertEqual(set(by_thread), {"thread-1", "thread-2"})
        self.assertEqual(by_thread["thread-1"]["stage"], "2")
        self.assertEqual(by_thread["thread-2"]["recipient"], "second@example.com")

    def test_postgres_connection_normalizes_render_url_and_requires_tls(self):
        with patch("psycopg.connect", return_value=object()) as connect:
            storage.connect(
                "postgres://user:password@database.example/db"
                "?sslmode=disable&application_name=followupx"
            )

        connection_string = connect.call_args.args[0]
        self.assertEqual(urlsplit(connection_string).scheme, "postgresql")
        query = parse_qs(urlsplit(connection_string).query)
        self.assertEqual(query["sslmode"], ["require"])
        self.assertEqual(query["application_name"], ["followupx"])

    def test_postgres_sql_adapter_translates_placeholders_and_ignore_insert(self):
        class FakePostgresConnection:
            statement = None
            parameters = None

            def execute(self, statement, parameters):
                self.statement = statement
                self.parameters = parameters

        connection = FakePostgresConnection()
        storage.execute(
            connection,
            "INSERT OR IGNORE INTO accounts (email) VALUES (?)",
            ("staff@example.com",),
        )

        self.assertEqual(
            connection.statement,
            "INSERT INTO accounts (email) VALUES (%s) ON CONFLICT DO NOTHING",
        )
        self.assertEqual(connection.parameters, ("staff@example.com",))

    def test_initialize_migrates_existing_oauth_flow_schema(self):
        legacy_database = os.path.join(self.temp_dir.name, "legacy.sqlite3")
        connection = sqlite3.connect(legacy_database)
        try:
            connection.execute(
                """CREATE TABLE oauth_flows (
                       state TEXT PRIMARY KEY,
                       email TEXT NOT NULL,
                       redirect_uri TEXT NOT NULL,
                       code_verifier TEXT NOT NULL,
                       created_at REAL NOT NULL
                   )"""
            )
            connection.commit()
        finally:
            connection.close()

        storage.initialize(legacy_database)

        connection = sqlite3.connect(legacy_database)
        try:
            columns = {
                row[1]
                for row in connection.execute("PRAGMA table_info(oauth_flows)")
            }
        finally:
            connection.close()
        self.assertIn("client_type", columns)


if __name__ == "__main__":
    unittest.main()
