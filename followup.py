#!/usr/bin/env python3
"""
Gmail proposal follow-up automation (multi-account).

For EACH Gmail account listed in ACCOUNTS, on every run:
  1. Scans that account's Sent mail for proposal emails you started
     (subject keyword match).
  2. Logs each new one in the shared Google Sheets tracker.
  3. Classifies each thread from the original email body.
  4. For every active, classified row, checks the Gmail thread for a reply.
       - reply found          -> status "replied", never touched again
       - no reply, first wait met  -> sends follow-up 1
       - no reply, second wait met -> sends follow-up 2, then status "done"
  5. After follow-up 2, the thread is skipped for good.

Run it once a day (cron / Task Scheduler). Use --dry-run to preview.
Use --only you@gmail.com to run a single account.
"""

import argparse
import base64
import csv
import html
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from email.mime.text import MIMEText
from email.utils import getaddresses, parseaddr

import storage

# =====================================================================
# SETTINGS - change these whenever you need
# =====================================================================
# Every Gmail account the script should work on.
#   "email address": "legacy display name"
ACCOUNTS = {
    "ebubeidika@gmail.com": "Ebube",
    # "second.account@gmail.com": "Second Name",
    # "third.account@gmail.com": "Third Name",
}

SUBJECT_KEYWORDS = ["proposal"]  # any of these in the subject = a proposal email
LOOKBACK_DAYS = 60               # how far back to look for new proposal emails
MAX_SENDS_PER_RUN = 20           # safety cap PER ACCOUNT so a bug can't spam people

LEGACY_CSV_FILE = "followups.csv"
CREDENTIALS_FILE = "credentials.json"   # one file from Google Cloud, shared by all accounts
TOKEN_DIR = "tokens"                    # one saved login per account lives here
SHEET_TITLE = "Followupx"
SHEET_TAB = "Follow-ups"
SHEET_CONFIG_FILE = "sheet_config.json"
SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"

# Follow-up messages for the two tracked proposal categories.
FOLLOWUP_TEMPLATES = {
    "itb": (
        """Hello {first_name},

I am reaching out regarding the status update on {project_name}, did you win your bid?

If yes, can you please share contact details of the PM in charge? So we can follow up with our final clean bid.

Aduvie""",
        """Hello,

I’m following up to see if there has been any update from the owner regarding the {project_name} project and whether a decision has been made.

Thank you for your time. I look forward to your update.

Best regards,

Aduvie""",
    ),
    "new_lead": (
        """Hi {first_name},

I’m following up on the email we sent last week regarding final cleaning for {project_name}.

We’d be happy to assist with your cleaning needs and would appreciate the opportunity to work with you.

Please let me know the next steps.

Thank you,

Aduvie""",
        """Hi {first_name},

I'm following up once more regarding our final cleaning proposal for the {project_name} project. If this opportunity is outside your scope, could you kindly connect us with the appropriate Project Manager?

We would greatly appreciate your guidance.

Best regards,

Aduvie""",
    ),
}

FOLLOWUP_INTERVALS = {
    "itb": (21, 14),
    "new_lead": (7, 14),
}
# =====================================================================

GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
]
TRACKER_COLUMNS = [
    "account", "thread_id", "recipient", "subject", "first_sent_at",
    "last_sent_at", "lead_type", "stage", "status", "last_checked",
    "followup_1_sent_at", "followup_2_sent_at", "next_followup_at", "notes",
]
# stage: 0 = original only, 1 = follow-up 1 sent, 2 = follow-up 2 sent
# status: active | replied | done | bounced | error
# lead_type: itb | new_lead; blank means the original body was unrecognized


def now_utc():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S%z")


def parse_iso(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S%z")


def load_token_json(account):
    database = os.environ.get("DATABASE_URL")
    if database:
        if not storage.is_postgres(database):
            raise RuntimeError("DATABASE_URL must be a PostgreSQL connection URL.")
        return storage.load_google_token(database, account)

    token_file = os.path.join(TOKEN_DIR, f"{account}.json")
    if not os.path.isfile(token_file):
        return None
    with open(token_file, encoding="utf-8") as token:
        return token.read()


def save_token_json(account, token_json):
    database = os.environ.get("DATABASE_URL")
    if database:
        if not storage.is_postgres(database):
            raise RuntimeError("DATABASE_URL must be a PostgreSQL connection URL.")
        storage.save_google_token(database, account, token_json)
        return

    os.makedirs(TOKEN_DIR, exist_ok=True)
    token_file = os.path.join(TOKEN_DIR, f"{account}.json")
    temporary_file = token_file + ".tmp"
    with open(temporary_file, "w", encoding="utf-8") as token:
        token.write(token_json)
    try:
        os.chmod(temporary_file, 0o600)
    except OSError:
        pass
    os.replace(temporary_file, token_file)


def _credentials_from_json(token_json, scopes):
    from google.oauth2.credentials import Credentials

    return Credentials.from_authorized_user_info(json.loads(token_json), scopes)


# ---------------------------------------------------------------- auth
def get_service(account, use_sheets=False, force_reauth=False):
    """Log in to one account. Each account gets its own saved token."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    scopes = GMAIL_SCOPES + ([SHEETS_SCOPE] if use_sheets else [])

    creds = None
    credentials_changed = False
    token_json = None if force_reauth else load_token_json(account)
    if token_json:
        creds = _credentials_from_json(token_json, scopes)
        if creds and not set(scopes).issubset(set(creds.scopes or [])):
            creds = None
    if creds and not creds.valid and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            credentials_changed = True
        except RefreshError as e:
            if "invalid_grant" not in str(e):
                raise
            print(f"Saved Google login for {account} is no longer valid; sign in again.")
            creds = None

    if not creds or not creds.valid:
        if not os.path.exists(CREDENTIALS_FILE):
            sys.exit(f"Missing {CREDENTIALS_FILE}. See README.md for setup.")
        print(f"Google login for {account}: a browser window will open. "
              f"Sign in as {account}.")
        flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, scopes)
        creds = flow.run_local_server(port=0, login_hint=account)
        credentials_changed = True
    service = build("gmail", "v1", credentials=creds)
    sheets_service = build("sheets", "v4", credentials=creds) if use_sheets else None

    # Guard against signing in with the wrong Google account.
    actual = service.users().getProfile(userId="me").execute()["emailAddress"].lower()
    if actual != account.lower():
        raise RuntimeError(
            f"Signed in as {actual} but expected {account}. "
            "The previous saved login was left unchanged."
        )
    if credentials_changed:
        save_token_json(account, creds.to_json())
    return service, sheets_service, actual


class AuthorizationRequired(RuntimeError):
    """Raised when an existing saved token cannot authorize a Gmail account."""


def get_existing_service(account, use_sheets=False):
    """Use a saved token only; never start an interactive OAuth flow."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError

    account = account.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", account):
        raise ValueError("Invalid Google account email address.")

    scopes = GMAIL_SCOPES + ([SHEETS_SCOPE] if use_sheets else [])
    token_json = load_token_json(account)
    if not token_json:
        raise AuthorizationRequired(
            f"No saved Google login. Run `python followup.py --authorize {account}` "
            "from the project directory to connect it."
        )
    try:
        creds = _credentials_from_json(token_json, scopes)
    except (OSError, ValueError, json.JSONDecodeError):
        raise AuthorizationRequired(
            f"The saved Google login for {account} cannot be read. "
            f"Run `python followup.py --authorize {account}` from the project directory."
        ) from None

    if not set(scopes).issubset(set(creds.scopes or [])):
        raise AuthorizationRequired(
            f"The saved Google login for {account} lacks required permissions. "
            f"Run `python followup.py --authorize {account}` from the project directory."
        )

    credentials_changed = False
    if not creds.valid and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            credentials_changed = True
        except RefreshError as error:
            if "invalid_grant" in str(error):
                raise AuthorizationRequired(
                    f"The saved Google login for {account} expired or was revoked. "
                    f"Run `python followup.py --authorize {account}` from the project directory."
                ) from None
            raise
    if not creds.valid:
        raise AuthorizationRequired(
            f"The saved Google login for {account} is no longer valid. "
            f"Run `python followup.py --authorize {account}` from the project directory."
        )

    if credentials_changed:
        save_token_json(account, creds.to_json())

    service = build("gmail", "v1", credentials=creds)
    sheets_service = build("sheets", "v4", credentials=creds) if use_sheets else None
    try:
        actual = service.users().getProfile(userId="me").execute()["emailAddress"].lower()
    except HttpError as error:
        if getattr(error.resp, "status", None) in (401, 403):
            raise AuthorizationRequired(
                f"The saved Google login for {account} was rejected or lacks permission. "
                f"Run `python followup.py --authorize {account}` from the project directory."
            ) from None
        raise
    if actual != account:
        raise AuthorizationRequired(
            f"The saved Google login does not belong to {account}. "
            f"Run `python followup.py --authorize {account}` from the project directory."
        )
    return service, sheets_service, actual


# ---------------------------------------------------------- tracker storage
def load_csv_rows():
    database = os.environ.get("DATABASE_URL")
    if database:
        if not storage.is_postgres(database):
            raise RuntimeError("DATABASE_URL must be a PostgreSQL connection URL.")
        return storage.load_tracker_rows(database)

    if not os.path.exists(LEGACY_CSV_FILE):
        return []
    with open(LEGACY_CSV_FILE, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        for column in TRACKER_COLUMNS:
            row.setdefault(column, "")
    return rows


def save_csv_rows(rows):
    database = os.environ.get("DATABASE_URL")
    if database:
        if not storage.is_postgres(database):
            raise RuntimeError("DATABASE_URL must be a PostgreSQL connection URL.")
        storage.save_tracker_rows(database, rows)
        return

    tmp = LEGACY_CSV_FILE + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=TRACKER_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in TRACKER_COLUMNS})
    os.replace(tmp, LEGACY_CSV_FILE)


def sheet_range(cell="A1"):
    escaped_tab = SHEET_TAB.replace("'", "''")
    return f"'{escaped_tab}'!{cell}"


def get_spreadsheet(sheets_service, create):
    if os.path.exists(SHEET_CONFIG_FILE):
        with open(SHEET_CONFIG_FILE, encoding="utf-8") as f:
            config = json.load(f)
        spreadsheet_id = config.get("spreadsheet_id")
        if not spreadsheet_id:
            raise RuntimeError(f"{SHEET_CONFIG_FILE} does not contain a spreadsheet_id.")
        return spreadsheet_id, False

    if not create:
        raise RuntimeError(
            f"No Google Sheet is configured. Run with --setup-sheet to create "
            f"'{SHEET_TITLE}'."
        )

    spreadsheet = sheets_service.spreadsheets().create(
        body={
            "properties": {"title": SHEET_TITLE},
            "sheets": [{"properties": {"title": SHEET_TAB}}],
        },
        fields="spreadsheetId,spreadsheetUrl",
    ).execute()
    spreadsheet_id = spreadsheet.get("spreadsheetId")
    if not spreadsheet_id:
        raise RuntimeError("Google Sheets did not return a spreadsheet ID.")

    config = {
        "spreadsheet_id": spreadsheet_id,
        "spreadsheet_url": spreadsheet.get("spreadsheetUrl", ""),
    }
    tmp = SHEET_CONFIG_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)
    os.replace(tmp, SHEET_CONFIG_FILE)
    if config["spreadsheet_url"]:
        print(f"Created Google Sheets tracker: {config['spreadsheet_url']}")
    return spreadsheet_id, True


def load_rows(sheets_service, spreadsheet_id):
    response = sheets_service.spreadsheets().values().get(
        spreadsheetId=spreadsheet_id,
        range=sheet_range("A:Z"),
    ).execute()
    values = response.get("values", [])
    if not values:
        return []
    if values[0] != TRACKER_COLUMNS:
        raise RuntimeError(
            f"The '{SHEET_TAB}' tab must have the tracker header row. "
            "Use a dedicated empty tab or restore its expected columns."
        )

    rows = []
    for values_row in values[1:]:
        padded = values_row + [""] * (len(TRACKER_COLUMNS) - len(values_row))
        rows.append(dict(zip(TRACKER_COLUMNS, padded)))
    return rows


def save_rows(sheets_service, spreadsheet_id, rows):
    values = [TRACKER_COLUMNS]
    values.extend(
        [row.get(column, "") for column in TRACKER_COLUMNS]
        for row in rows
    )
    sheets_service.spreadsheets().values().update(
        spreadsheetId=spreadsheet_id,
        range=sheet_range(),
        valueInputOption="RAW",
        body={"values": values},
    ).execute()


# --------------------------------------------------------------- gmail
def header(msg, name):
    for h in msg["payload"].get("headers", []):
        if h["name"].lower() == name.lower():
            return h["value"]
    return ""


def message_body(msg):
    """Extract the original message's plain-text body, including multipart mail."""
    plain_parts = []
    html_parts = []

    def collect(part):
        if part.get("filename"):
            return
        data = part.get("body", {}).get("data")
        mime_type = part.get("mimeType", "").lower()
        if data:
            data += "=" * (-len(data) % 4)
            decoded = base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")
            if mime_type == "text/plain":
                plain_parts.append(decoded)
            elif mime_type == "text/html":
                html_parts.append(decoded)
        for child in part.get("parts", []):
            collect(child)

    collect(msg.get("payload", {}))
    if plain_parts:
        return "\n".join(plain_parts)
    if html_parts:
        text = "\n".join(html_parts)
        text = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", text, flags=re.IGNORECASE | re.DOTALL)
        return html.unescape(re.sub(r"<[^>]+>", " ", text))
    return ""


def classify_lead(body):
    """Classify a proposal email by distinctive wording from its original body."""
    text = re.sub(r"\s+", " ", body.casefold())
    itb_markers = (
        "please accept our attached proposal",
        "i have attached our w9 and references",
    )
    new_lead_markers = (
        "tracked down the ongoing build",
        "competitive bid for the post-construction final clean",
        "project parameters found online",
        "we came across the",
        "architectural floor plans or square footage",
        "site walk to verify the scope",
    )
    is_itb = any(marker in text for marker in itb_markers)
    is_new_lead = any(marker in text for marker in new_lead_markers)
    if is_itb == is_new_lead:
        return ""
    return "itb" if is_itb else "new_lead"


def classify_thread(service, thread_id):
    thread = service.users().threads().get(
        userId="me", id=thread_id, format="full"
    ).execute()
    messages = thread.get("messages", [])
    if not messages:
        return ""
    return classify_lead(message_body(messages[0]))


def discover_new(service, rows, account):
    """Add proposal threads you started in this account that aren't tracked yet."""
    # Thread ids are only unique within one account, so key on both.
    known = {(r["account"], r["thread_id"]) for r in rows}
    kw = " OR ".join(f'"{k}"' for k in SUBJECT_KEYWORDS)
    query = f"in:sent subject:({kw}) newer_than:{LOOKBACK_DAYS}d"

    added = 0
    page = None
    while True:
        resp = service.users().messages().list(
            userId="me", q=query, pageToken=page, maxResults=100
        ).execute()
        for m in resp.get("messages", []):
            tid = m["threadId"]
            if (account, tid) in known:
                continue
            known.add((account, tid))
            thread = service.users().threads().get(
                userId="me", id=tid, format="full",
            ).execute()
            msg = thread["messages"][0]  # first message in the thread
            if parseaddr(header(msg, "From"))[1].lower() != account.lower():
                continue  # thread was started by someone else, skip it
            to = header(msg, "To")
            if not to:
                continue
            sent_at = datetime.fromtimestamp(int(msg["internalDate"]) / 1000, tz=timezone.utc)
            rows.append({
                "account": account,
                "thread_id": tid,
                "recipient": to,
                "subject": header(msg, "Subject"),
                "first_sent_at": iso(sent_at),
                "last_sent_at": iso(sent_at),
                "lead_type": classify_lead(message_body(msg)),
                "stage": "0",
                "status": "active",
                "last_checked": "",
                "followup_1_sent_at": "",
                "followup_2_sent_at": "",
                "next_followup_at": "",
                "notes": "",
            })
            added += 1
        page = resp.get("nextPageToken")
        if not page:
            break
    return added


def thread_state(service, thread_id, me):
    """Return ('replied'|'bounced'|'waiting', last_message)."""
    thread = service.users().threads().get(
        userId="me", id=thread_id, format="metadata",
        metadataHeaders=["From", "Message-ID", "References"],
    ).execute()
    msgs = thread.get("messages", [])
    for m in msgs:
        sender = parseaddr(header(m, "From"))[1].lower()
        if sender == me:
            continue
        if any(x in sender for x in ("mailer-daemon", "postmaster")):
            return "bounced", msgs[-1]
        return "replied", msgs[-1]
    return "waiting", msgs[-1]


def first_name(recipient):
    name, addr = getaddresses([recipient])[0]
    base = name.strip() or addr.split("@")[0]
    base = re.split(r"[ ._\-]", base.strip())[0]
    return base.capitalize() if base else "there"


def project_name(subject):
    match = re.match(r"Final Cleaning Proposal for\s*-\s*(.+)", subject, re.IGNORECASE)
    return match.group(1).strip() if match else subject.strip()


def next_followup_due(row):
    stage = int(row["stage"])
    lead_type = row["lead_type"].strip().lower()
    if lead_type not in FOLLOWUP_INTERVALS or stage >= 2:
        return None
    first_wait, second_wait = FOLLOWUP_INTERVALS[lead_type]
    if stage == 0:
        return parse_iso(row["first_sent_at"]) + timedelta(days=first_wait)
    first_sent = row.get("followup_1_sent_at") or row["last_sent_at"]
    return parse_iso(first_sent) + timedelta(days=second_wait)


def send_reply(service, row, last_msg, body_text):
    msg = MIMEText(body_text)
    msg["To"] = row["recipient"]
    subj = row["subject"]
    msg["Subject"] = subj if subj.lower().startswith("re:") else f"Re: {subj}"
    mid = header(last_msg, "Message-ID")
    if mid:
        refs = header(last_msg, "References")
        msg["In-Reply-To"] = mid
        msg["References"] = f"{refs} {mid}".strip()
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    service.users().messages().send(
        userId="me", body={"raw": raw, "threadId": row["thread_id"]}
    ).execute()


# ------------------------------------------------------------- one account
def process_account(account, rows, dry_run, service, me, quiet=False):
    def emit(*args, **kwargs):
        if not quiet:
            print(*args, **kwargs)

    emit(f"\n=== {account} ===")

    added = discover_new(service, rows, account)
    emit(f"New proposal threads found: {added}")

    now = now_utc()
    sends = 0
    for row in rows:
        if row["account"] != account or row["status"] != "active":
            continue
        try:
            state, last_msg = thread_state(service, row["thread_id"], me)
            row["last_checked"] = iso(now)

            if state in ("replied", "bounced"):
                row["status"] = state
                row["next_followup_at"] = ""
                emit(f"[{state}] {row['recipient']} - {row['subject']}")
                continue

            lead_type = row.get("lead_type", "").strip().lower()
            if lead_type not in FOLLOWUP_TEMPLATES:
                lead_type = classify_thread(service, row["thread_id"])
                if lead_type:
                    row["lead_type"] = lead_type
                    emit(f"[classified as {lead_type}] {row['recipient']} - {row['subject']}")
                else:
                    row["next_followup_at"] = ""
                    row["notes"] = (
                                "Could not identify ITB or New Lead wording in the original email; "
                                f"set lead_type manually in the '{SHEET_TAB}' tab."
                    )
                    emit(
                        f"[unrecognized email body] set lead_type to itb or new_lead in "
                        f"'{SHEET_TAB}' tab: {row['recipient']} - {row['subject']}"
                    )
                    continue

            stage = int(row["stage"])
            if stage == 0:
                template = FOLLOWUP_TEMPLATES[lead_type][0]
                next_stage = 1
            elif stage == 1:
                template = FOLLOWUP_TEMPLATES[lead_type][1]
                next_stage = 2
            else:
                row["status"] = "done"
                row["next_followup_at"] = ""
                continue

            due_at = next_followup_due(row)
            row["next_followup_at"] = iso(due_at)
            if now < due_at:
                continue
            if sends >= MAX_SENDS_PER_RUN:
                emit(f"Hit MAX_SENDS_PER_RUN ({MAX_SENDS_PER_RUN}); rest will go next run.")
                break

            body = template.format(first_name=first_name(row["recipient"]),
                                   project_name=project_name(row["subject"]))
            label = f"follow-up {next_stage}"
            if dry_run:
                emit(f"[dry-run] would send {label} to {row['recipient']} - {row['subject']}")
            else:
                send_reply(service, row, last_msg, body)
                row["stage"] = str(next_stage)
                row["last_sent_at"] = iso(now)
                row[f"followup_{next_stage}_sent_at"] = iso(now)
                row["notes"] = f"{label} sent {now.date()}"
                if next_stage == 2:
                    row["status"] = "done"   # nothing further, skipped from now on
                    row["next_followup_at"] = ""
                else:
                    row["next_followup_at"] = iso(
                        now + timedelta(days=FOLLOWUP_INTERVALS[lead_type][1])
                    )
                emit(f"[sent] {label} -> {row['recipient']} - {row['subject']}")
            sends += 1
        except Exception as e:  # one bad thread shouldn't stop the others
            row["status"] = "error"
            row["notes"] = f"{type(e).__name__}: {e}"[:200]
            emit(f"[error] {row['recipient']}: {e}")
    return sends


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true",
                    help="show what would be sent, send nothing, change nothing")
    ap.add_argument("--only", metavar="EMAIL",
                    help="run just this one account from ACCOUNTS")
    ap.add_argument("--authorize", metavar="EMAIL",
                    help="interactively reauthorize one account without processing mail")
    ap.add_argument("--setup-sheet", action="store_true",
                    help="create the Google Sheets tracker and migrate existing CSV rows, then exit")
    args = ap.parse_args()
    if args.setup_sheet and args.dry_run:
        ap.error("--setup-sheet cannot be combined with --dry-run")
    if args.authorize:
        if args.setup_sheet or args.dry_run or args.only:
            ap.error("--authorize cannot be combined with --setup-sheet, --dry-run, or --only")
        account = args.authorize.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", account):
            ap.error("--authorize requires a valid email address")
        try:
            get_service(
                account,
                use_sheets=os.path.exists(SHEET_CONFIG_FILE),
                force_reauth=True,
            )
        except Exception:
            sys.exit(
                "[authorization error] Google authorization failed. "
                "Check the Desktop OAuth setup and try again."
            )
        print(f"Google login saved for {account}.")
        return

    accounts = ACCOUNTS
    if args.only:
        accounts = {a: n for a, n in ACCOUNTS.items() if a.lower() == args.only.lower()}
        if not accounts:
            sys.exit(f"{args.only} is not in ACCOUNTS.")

    if args.setup_sheet:
        account = next(iter(accounts))
        try:
            _, sheets_service, _ = get_service(account, use_sheets=True)
            spreadsheet_id, created = get_spreadsheet(sheets_service, create=True)
            rows = load_csv_rows() if created else load_rows(sheets_service, spreadsheet_id)
            save_rows(sheets_service, spreadsheet_id, rows)
            if created and rows:
                print(f"Migrated {len(rows)} existing CSV rows to Google Sheets.")
            print(f"Google Sheets tracker ready in the '{SHEET_TAB}' tab.")
        except Exception as e:
            sys.exit(f"[sheet setup error] {e}")
        return

    use_sheets = os.path.exists(SHEET_CONFIG_FILE)
    if not use_sheets:
        print(f"No Google Sheet linked; using {LEGACY_CSV_FILE}.")

    rows = None
    spreadsheet_id = None
    total = 0
    for account in accounts:
        try:
            service, sheets_service, me = get_service(account, use_sheets=use_sheets)
            if rows is None:
                if use_sheets:
                    spreadsheet_id, _ = get_spreadsheet(sheets_service, create=False)
                    rows = load_rows(sheets_service, spreadsheet_id)
                else:
                    rows = load_csv_rows()

            total += process_account(account, rows, args.dry_run, service, me)
            if not args.dry_run:
                if use_sheets:
                    save_rows(sheets_service, spreadsheet_id, rows)
                else:
                    save_csv_rows(rows)
        except Exception as e:  # a broken login on one account must not block the rest
            print(f"[account error] {account}: {e}")

    print(f"\nDone. Follow-ups {'previewed' if args.dry_run else 'sent'}: {total}")


if __name__ == "__main__":
    main()