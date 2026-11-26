"""Migrate local dashboard, Gmail-token, and tracker data into PostgreSQL."""

import argparse
import csv
from getpass import getpass
import json
import os
import re
import sqlite3

import followup
import storage


def _read_local_accounts(database_path):
    if not os.path.isfile(database_path):
        return []
    connection = sqlite3.connect(database_path)
    try:
        try:
            rows = connection.execute("SELECT email FROM accounts").fetchall()
        except sqlite3.OperationalError as error:
            if "no such table" in str(error).lower():
                return []
            raise
    finally:
        connection.close()
    return [row[0].strip().lower() for row in rows if row[0]]


def _read_local_tokens(token_dir):
    tokens = []
    if not os.path.isdir(token_dir):
        return tokens
    for entry in os.scandir(token_dir):
        if not entry.is_file() or not entry.name.endswith(".json"):
            continue
        account = entry.name[:-5].strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", account):
            continue
        with open(entry.path, encoding="utf-8") as token_file:
            token_json = token_file.read()
        json.loads(token_json)
        tokens.append((account, token_json))
    return tokens


def _read_csv_tracker(csv_path):
    if not os.path.isfile(csv_path):
        return []
    with open(csv_path, newline="", encoding="utf-8") as csv_file:
        rows = list(csv.DictReader(csv_file))
    return [
        {column: row.get(column, "") or "" for column in storage.TRACKER_COLUMNS}
        for row in rows
    ]


def _read_sheet_tracker(sheet_config_path, accounts):
    with open(sheet_config_path, encoding="utf-8") as config_file:
        config = json.load(config_file)
    if not config.get("spreadsheet_id"):
        raise RuntimeError("The configured Google Sheets tracker has no spreadsheet ID.")

    for account in accounts:
        try:
            _, sheets_service, _ = followup.get_existing_service(
                account, use_sheets=True
            )
        except followup.AuthorizationRequired:
            continue
        return followup.load_rows(sheets_service, config["spreadsheet_id"])
    raise RuntimeError(
        "No migrated account has Google Sheets access to the configured tracker. "
        "Authorize an account with Sheets access and retry."
    )


def migrate(database, source_database, token_dir, csv_path, sheet_config_path):
    if not storage.is_postgres(database):
        raise RuntimeError("DATABASE_URL must be a PostgreSQL connection URL.")
    storage.validate_token_key()
    storage.initialize(database, followup.ACCOUNTS)

    accounts = set(_read_local_accounts(source_database))
    tokens = _read_local_tokens(token_dir)
    accounts.update(account for account, _ in tokens)
    accounts.update(account.strip().lower() for account in followup.ACCOUNTS)

    for account, token_json in tokens:
        storage.save_google_token(database, account, token_json)

    if os.path.isfile(sheet_config_path):
        tracker_rows = _read_sheet_tracker(sheet_config_path, sorted(accounts))
    else:
        tracker_rows = _read_csv_tracker(csv_path)
    storage.upsert_tracker_rows(database, tracker_rows)

    with storage.transaction(database) as connection:
        for account in sorted(accounts):
            storage.execute(
                connection,
                "INSERT OR IGNORE INTO accounts (email) VALUES (?)",
                (account,),
            )

    return len(accounts), len(tokens), len(tracker_rows)


def main():
    parser = argparse.ArgumentParser(
        description="Copy the local accounts, encrypted Google tokens, and tracker to PostgreSQL."
    )
    parser.add_argument(
        "--source-db",
        default="followupx.sqlite3",
        help="Local SQLite dashboard database (default: followupx.sqlite3).",
    )
    parser.add_argument(
        "--token-dir",
        default=followup.TOKEN_DIR,
        help="Local directory containing Google token JSON files.",
    )
    parser.add_argument(
        "--csv",
        default=followup.LEGACY_CSV_FILE,
        help="Local CSV tracker path when no sheet_config.json is present.",
    )
    parser.add_argument(
        "--sheet-config",
        default=followup.SHEET_CONFIG_FILE,
        help="Local Google Sheets config; if present, its rows are migrated instead of CSV.",
    )
    args = parser.parse_args()

    database = os.environ.get("DATABASE_URL") or getpass(
        "Render external PostgreSQL URL (input hidden): "
    )
    encryption_key = os.environ.get("TOKEN_ENCRYPTION_KEY") or getpass(
        "TOKEN_ENCRYPTION_KEY (input hidden): "
    )
    if not database or not encryption_key:
        raise SystemExit("Both DATABASE_URL and TOKEN_ENCRYPTION_KEY are required.")
    os.environ["DATABASE_URL"] = database
    os.environ["TOKEN_ENCRYPTION_KEY"] = encryption_key
    accounts, token_count, tracker_count = migrate(
        database,
        args.source_db,
        args.token_dir,
        args.csv,
        args.sheet_config,
    )
    print(
        "Migration complete: "
        f"{accounts} accounts, {token_count} encrypted Google tokens, "
        f"{tracker_count} tracker rows."
    )


if __name__ == "__main__":
    main()
