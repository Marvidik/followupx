"""Persistence helpers shared by the dashboard and Gmail automation."""

import contextlib
import os
import re
import sqlite3
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


TRACKER_COLUMNS = (
    "account",
    "thread_id",
    "recipient",
    "subject",
    "first_sent_at",
    "last_sent_at",
    "lead_type",
    "stage",
    "status",
    "last_checked",
    "followup_1_sent_at",
    "followup_2_sent_at",
    "next_followup_at",
    "notes",
)


def is_postgres(database):
    return isinstance(database, str) and database.startswith(
        ("postgres://", "postgresql://")
    )


def connect(database):
    if is_postgres(database):
        import psycopg
        from psycopg.rows import dict_row

        connection_string = (
            "postgresql://" + database[len("postgres://") :]
            if database.startswith("postgres://")
            else database
        )
        parts = urlsplit(connection_string)
        query = [
            (key, value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if key.lower() != "sslmode"
        ]
        query.append(("sslmode", "require"))
        connection_string = urlunsplit(
            (parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)
        )
        return psycopg.connect(
            connection_string,
            connect_timeout=10,
            row_factory=dict_row,
        )

    connection = sqlite3.connect(database, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 30000")
    return connection


def execute(connection, statement, parameters=()):
    if not isinstance(connection, sqlite3.Connection):
        statement = statement.replace("?", "%s")
        if re.match(r"\s*INSERT\s+OR\s+IGNORE\s+INTO\b", statement, re.IGNORECASE):
            statement = re.sub(
                r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\b",
                "INSERT INTO",
                statement,
                count=1,
                flags=re.IGNORECASE,
            )
            statement = statement.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    return connection.execute(statement, parameters)


@contextlib.contextmanager
def transaction(database):
    connection = connect(database)
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize(database, initial_accounts=()):
    if not is_postgres(database) and database != ":memory:":
        os.makedirs(os.path.dirname(os.path.abspath(database)), exist_ok=True)
        if not os.path.exists(database):
            descriptor = os.open(database, os.O_CREAT | os.O_WRONLY, 0o600)
            os.close(descriptor)
        try:
            os.chmod(database, 0o600)
        except OSError:
            pass

    with transaction(database) as connection:
        if is_postgres(database):
            accounts_table_exists = execute(
                connection,
                """SELECT EXISTS (
                       SELECT 1 FROM information_schema.tables
                       WHERE table_schema = current_schema()
                         AND table_name = 'accounts'
                   ) AS present""",
            ).fetchone()["present"]
            execute(
                connection,
                """CREATE TABLE IF NOT EXISTS accounts (
                       email TEXT PRIMARY KEY,
                       added_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                   )""",
            )
            execute(
                connection,
                """CREATE TABLE IF NOT EXISTS cron_runs (
                       id INTEGER PRIMARY KEY CHECK (id = 1),
                       owner TEXT NOT NULL,
                       started_at DOUBLE PRECISION NOT NULL
                   )""",
            )
            execute(
                connection,
                """CREATE TABLE IF NOT EXISTS oauth_flows (
                       state TEXT PRIMARY KEY,
                       email TEXT NOT NULL,
                       redirect_uri TEXT NOT NULL,
                       code_verifier TEXT NOT NULL,
                       created_at DOUBLE PRECISION NOT NULL,
                       client_type TEXT NOT NULL DEFAULT 'desktop'
                   )""",
            )
            execute(
                connection,
                """ALTER TABLE oauth_flows
                   ADD COLUMN IF NOT EXISTS client_type TEXT NOT NULL DEFAULT 'desktop'""",
            )
            execute(
                connection,
                """CREATE TABLE IF NOT EXISTS google_tokens (
                       account TEXT PRIMARY KEY,
                       encrypted_token TEXT NOT NULL,
                       updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                   )""",
            )
        else:
            accounts_table_exists = execute(
                connection,
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'accounts'",
            ).fetchone() is not None
            execute(
                connection,
                """CREATE TABLE IF NOT EXISTS accounts (
                       email TEXT PRIMARY KEY COLLATE NOCASE,
                       added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                   )""",
            )
            execute(
                connection,
                """CREATE TABLE IF NOT EXISTS cron_runs (
                       id INTEGER PRIMARY KEY CHECK (id = 1),
                       owner TEXT NOT NULL,
                       started_at REAL NOT NULL
                   )""",
            )
            execute(
                connection,
                """CREATE TABLE IF NOT EXISTS oauth_flows (
                       state TEXT PRIMARY KEY,
                       email TEXT NOT NULL,
                       redirect_uri TEXT NOT NULL,
                       code_verifier TEXT NOT NULL,
                       created_at REAL NOT NULL,
                       client_type TEXT NOT NULL DEFAULT 'desktop'
                   )""",
            )
            oauth_flow_columns = {
                row["name"]
                for row in execute(
                    connection, "PRAGMA table_info(oauth_flows)"
                ).fetchall()
            }
            if "client_type" not in oauth_flow_columns:
                execute(
                    connection,
                    """ALTER TABLE oauth_flows
                       ADD COLUMN client_type TEXT NOT NULL DEFAULT 'desktop'""",
                )
            execute(
                connection,
                """CREATE TABLE IF NOT EXISTS google_tokens (
                       account TEXT PRIMARY KEY COLLATE NOCASE,
                       encrypted_token TEXT NOT NULL,
                       updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                   )""",
            )

        execute(
            connection,
            """CREATE TABLE IF NOT EXISTS tracker_rows (
                   account TEXT NOT NULL,
                   thread_id TEXT NOT NULL,
                   recipient TEXT NOT NULL DEFAULT '',
                   subject TEXT NOT NULL DEFAULT '',
                   first_sent_at TEXT NOT NULL DEFAULT '',
                   last_sent_at TEXT NOT NULL DEFAULT '',
                   lead_type TEXT NOT NULL DEFAULT '',
                   stage TEXT NOT NULL DEFAULT '',
                   status TEXT NOT NULL DEFAULT '',
                   last_checked TEXT NOT NULL DEFAULT '',
                   followup_1_sent_at TEXT NOT NULL DEFAULT '',
                   followup_2_sent_at TEXT NOT NULL DEFAULT '',
                   next_followup_at TEXT NOT NULL DEFAULT '',
                   notes TEXT NOT NULL DEFAULT '',
                   PRIMARY KEY (account, thread_id)
               )""",
        )
        if not accounts_table_exists:
            for account in initial_accounts:
                execute(
                    connection,
                    "INSERT OR IGNORE INTO accounts (email) VALUES (?)",
                    (account.strip().lower(),),
                )


def _token_cipher():
    from cryptography.fernet import Fernet

    key = os.environ.get("TOKEN_ENCRYPTION_KEY", "")
    if not key:
        raise RuntimeError(
            "TOKEN_ENCRYPTION_KEY is required for encrypted Google token storage."
        )
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        raise RuntimeError(
            "TOKEN_ENCRYPTION_KEY must be a valid Fernet key."
        ) from None


def validate_token_key():
    _token_cipher()


def save_google_token(database, account, token_json):
    encrypted_token = _token_cipher().encrypt(token_json.encode("utf-8")).decode("ascii")
    with transaction(database) as connection:
        execute(
            connection,
            """INSERT INTO google_tokens (account, encrypted_token)
               VALUES (?, ?)
               ON CONFLICT (account) DO UPDATE SET
                   encrypted_token = excluded.encrypted_token,
                   updated_at = CURRENT_TIMESTAMP""",
            (account.strip().lower(), encrypted_token),
        )


def load_google_token(database, account):
    with transaction(database) as connection:
        row = execute(
            connection,
            "SELECT encrypted_token FROM google_tokens WHERE account = ?",
            (account.strip().lower(),),
        ).fetchone()
    if row is None:
        return None

    from cryptography.fernet import Fernet, InvalidToken

    try:
        return _token_cipher().decrypt(row["encrypted_token"].encode("ascii")).decode(
            "utf-8"
        )
    except (InvalidToken, UnicodeDecodeError, ValueError):
        raise RuntimeError(
            "Stored Google token could not be decrypted; verify TOKEN_ENCRYPTION_KEY."
        ) from None


def load_tracker_rows(database):
    with transaction(database) as connection:
        rows = execute(
            connection,
            "SELECT "
            + ", ".join(TRACKER_COLUMNS)
            + " FROM tracker_rows ORDER BY first_sent_at DESC",
        ).fetchall()
    return [dict(row) for row in rows]


def save_tracker_rows(database, rows):
    upsert_tracker_rows(database, rows)


def upsert_tracker_rows(database, rows):
    placeholders = ", ".join("?" for _ in TRACKER_COLUMNS)
    update_columns = ", ".join(
        f"{column} = excluded.{column}"
        for column in TRACKER_COLUMNS
        if column not in ("account", "thread_id")
    )
    insert = (
        f"INSERT INTO tracker_rows ({', '.join(TRACKER_COLUMNS)}) "
        f"VALUES ({placeholders}) ON CONFLICT (account, thread_id) "
        f"DO UPDATE SET {update_columns}"
    )
    with transaction(database) as connection:
        for row in rows:
            execute(
                connection,
                insert,
                tuple(str(row.get(column, "") or "") for column in TRACKER_COLUMNS),
            )
