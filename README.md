# Final-cleaning proposal follow-ups

This tool only follows up on proposal emails that you have already sent. It does not compose or send initial emails. It scans Gmail Sent, identifies ITB vs New Lead from the original email body, tracks each thread, and sends up to two follow-up replies when due.

## Tracker storage

By default, the script reads and updates `followups.csv`. **You do not need to link a Google Sheet**; if there is no `sheet_config.json` in the working folder, runs continue using the CSV.

Google Sheets is optional. If you choose to link one, the script creates a spreadsheet named **Followupx** with a **Follow-ups** tab. Its ID is stored in `sheet_config.json`, and subsequent runs update that sheet instead of the CSV. If `followups.csv` already exists when you set up the sheet, its rows are imported once. The CSV is kept as a backup and is not updated while the sheet is linked.

To link/create the sheet:

1. In Google Cloud, enable the **Google Sheets API** for the project used by the app's OAuth client.
2. Run:

   ```text
   python followup.py --setup-sheet
   ```

3. Sign in with an account in `ACCOUNTS`, grant the requested Sheets access, and save the printed sheet URL. An existing Gmail token without the Sheets permission will be re-authorized during setup.

If you unlink the sheet by removing `sheet_config.json`, subsequent normal runs use `followups.csv` again. If a configured sheet becomes inaccessible, the script reports an error instead of silently switching trackers. Keep the config file if you want to continue using the linked sheet; copy it when moving the project to another computer.

## Automatic ITB / New Lead classification

The script reads the first message in each sent thread and checks its plain-text body (or HTML body if plain text is unavailable):

- **ITB**: phrases such as `Please accept our attached proposal` or `I have attached our W9 and References`.
- **New Lead**: phrases such as `tracked down the ongoing build`, `competitive bid for the post-construction final clean`, `project parameters found online`, `we came across the`, `architectural floor plans or square footage`, or `site walk to verify the scope`.

Matching ignores capitalization and line breaks. Exactly one category must match; if both categories match or neither matches, the email is left unclassified rather than assigned the wrong schedule. Unrecognized active rows are reported in the console and their `notes` field explains how to set `lead_type` manually. Existing active rows with a blank `lead_type` are also classified automatically from their original message.

## Gmail and Python setup

1. Use Python 3 and install the dependencies from this folder:

   ```text
   python -m pip install -r requirements.txt
   ```

2. The Gmail integration requires the **Gmail API** and an OAuth client for a **Desktop app**. Save its downloaded client file as `credentials.json` in this folder. Google Sheets API setup and permission are needed only if you choose to link a sheet.
3. In `followup.py`, add the Gmail account(s) to `ACCOUNTS`. Run the script and complete browser sign-in with that same account. Gmail access is used to read Sent and thread replies and send follow-up replies.
4. Keep `credentials.json` and the generated `tokens` folder private. They provide access to your account.

For multiple Gmail accounts using a linked sheet, each account that runs the script needs edit access to the tracker spreadsheet.

If a run reports `invalid_grant`, the saved Google login was revoked or can no longer be refreshed. Run `python followup.py --authorize person@example.com` from the project directory; it opens the existing Desktop OAuth flow and replaces that account's saved token after authorization. If Google repeatedly revokes the token, check the OAuth consent-screen publishing status in Google Cloud; testing-mode apps can issue refresh tokens that expire after a limited period.

## Hosted shared dashboard

The optional dashboard uses **one shared password** and a shared account list. There are no individual web accounts or public sign-ups. It uses PostgreSQL for the account list, OAuth flows, encrypted Google tokens, and tracker rows whenever `DATABASE_URL` is set. Without that variable, local development continues to use SQLite, token files, and CSV/Google Sheets. Local **Connect Google** continues using the existing Desktop OAuth client; hosted sign-in uses a Web OAuth client and returns to the configured HTTPS callback.

1. Keep the existing **Desktop app** OAuth client and `credentials.json` for local CLI use. For browser authorization on Vercel, create a **Web application** OAuth client in the same Google Cloud project (the Desktop client cannot redirect back to a hosted site). Add the exact authorized redirect URI `https://followupx-chi.vercel.app/oauth/callback`, or the equivalent URL for your stable custom domain. The Gmail API/scopes remain in the existing project. Do not upload `credentials.json` or token files to Vercel.
2. Set these environment variables in the hosting provider's secret manager:

   | Variable | Purpose |
   | --- | --- |
   | `SESSION_SECRET` | Random signing key for browser sessions; at least 32 characters. |
   | `APP_PASSWORD` | Shared dashboard password; at least 16 characters. |
   | `CRON_TOKEN` | Secret for the bearer-protected endpoint and the dashboard's private cron URL; at least 16 characters. |
   | `DATABASE_URL` | PostgreSQL connection URL. This takes precedence over SQLite and is used for accounts, OAuth flows, encrypted tokens, and tracker rows. For Vercel, use Render's **external** database URL, not a Render-internal hostname. |
   | `TOKEN_ENCRYPTION_KEY` | Fernet key used to encrypt Google token JSON before it is stored in PostgreSQL. Generate once with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` and keep the same key in local migration and Vercel. Back it up securely; changing or losing it makes stored tokens unreadable. |
   | `GOOGLE_OAUTH_CLIENT_ID` | Client ID from the Web application OAuth client. |
   | `GOOGLE_OAUTH_CLIENT_SECRET` | Client secret from that Web client; store it only as a Vercel environment secret. |
   | `PUBLIC_BASE_URL` | Canonical hosted origin, for example `https://followupx-chi.vercel.app` (no trailing path). Its `/oauth/callback` must exactly match the Google authorized redirect URI. |
   | `WEB_DATABASE` | Optional SQLite path for local development when `DATABASE_URL` is unset; defaults to `followupx.sqlite3`. |
   | `SESSION_COOKIE_SECURE` | Optional; defaults to Secure cookies. Set to `0` only for localhost development. |

   Generate strong random values for the session secret, shared password, and cron token; store them in the provider's secret manager. The app refuses to start if a required secret is missing or too short. PostgreSQL connections require TLS. Serve the dashboard over HTTPS and keep the database URL, encryption key, OAuth client secret, and other secrets private.

3. Run under a production WSGI server from the project directory, for example:

   ```text
   waitress-serve --call webapp:create_app
   ```

   For Vercel, the root `app.py` exports the Flask application as `app`, which is the entrypoint Vercel detects. Set the required variables above in Vercel before deploying. Vercel Functions have no durable local filesystem, so PostgreSQL is required for persistent app data. The tracker moves to PostgreSQL in this mode; the local CSV/Sheet is not updated by deployed runs.

4. For a URL-ping scheduler such as cron-job.org, copy the **Cron-job.org URL (GET)** from the signed-in dashboard and configure it as a GET job. Anyone with that link can trigger follow-up processing, so keep it private and use HTTPS; rotate `CRON_TOKEN` to revoke the link. The existing API is also available as an HTTP **POST** to `/cron` with `Authorization: Bearer <CRON_TOKEN>`. Both triggers run accounts sequentially and prevent overlapping runs; the GET URL returns aggregate counts, while the dashboard run and bearer API include per-account results.

Before the first PostgreSQL deployment, install dependencies and run the migration on a trusted computer that has the existing local database, token directory, and tracker:

```text
python -m pip install -r requirements.txt
python migrate_to_postgres.py
```

The migration prompts for the Render **external** PostgreSQL URL and the encryption key with hidden input when they are not already set in the process environment; do not put either value in source code or commit it. The script copies local dashboard accounts, encrypts and uploads token JSON over TLS, and imports tracker rows. If `sheet_config.json` exists, it imports from the configured Google Sheet instead of the CSV and requires a migrated account with Sheets permission. The migration is repeatable and merges rows rather than deleting existing PostgreSQL data. Use `--source-db`, `--token-dir`, `--csv`, or `--sheet-config` if your local files are in different locations. Run `python -m unittest` before deployment. For an end-to-end local app check against PostgreSQL, run the app with those same environment variables; do not use a production send/cron run as a test.

The dashboard is available at `/` and is protected by the shared password. **Run now** starts the same follow-up processing used by `followup.py` and displays per-account results. The dashboard's GET URL lets a scheduler trigger the same shared account list without dashboard login; possession of the URL grants the ability to trigger runs. Processing is sequential, so very large account lists may take longer than a scheduler's HTTP timeout. Add or remove Gmail account emails there; accounts configured in `ACCOUNTS` are added to the dashboard list on initial database setup. On the hosted canonical URL, **Connect Google** sends the account owner through Google's consent screen and returns to `/oauth/callback`; the owner does not need Python or local project files. OAuth token JSON is encrypted in PostgreSQL and decrypted only in the app process; token refreshes are written back encrypted. The local dashboard and CLI continue using the existing Desktop client. If the Google consent screen is in Testing, add each account owner as a test user; Google may require app verification before wider use of Gmail scopes. Removing an account from the dashboard does not delete its token or tracker rows. Dashboard-added accounts are processed by the web cron; the normal CLI daily run still processes only accounts listed in `ACCOUNTS`.

Routes: `GET /` shows the public-facing internal-tool home page; `GET /login` shows or redirects to sign-in; `POST /login` checks the shared password; `GET /dashboard` shows account connection status, the cron URL, and tracked-email activity; `GET /api/tracked-emails?page=1&per_page=50&email=...` returns authenticated, paginated thread details and per-account counts, including first/second follow-ups sent. The optional `email` filter matches sender-account or recipient addresses case-insensitively; `POST /accounts` and `POST /accounts/remove` manage the shared list; `POST /accounts/authorize` generates the Google authorization link; `GET /oauth/callback` validates the OAuth state and saves the token; `POST /logout` signs out; `POST /cron/run-now` runs follow-ups from the authenticated dashboard; `GET /cron?token=...` is the scheduler URL; `POST /cron` runs follow-ups with the bearer token. A shared password means every authorized dashboard user can view and change the entire account list. CLI daily scheduling remains supported.

## Run and schedule

Preview due follow-ups first:

```text
python followup.py --dry-run
```

The preview still connects to Gmail and reads the selected tracker (CSV by default), but sends no email and writes no tracker updates. To process accounts and send follow-ups that are due:

```text
python followup.py
```

To process just one configured account:

```text
python followup.py --only person@example.com
```

Run the normal command daily using Windows Task Scheduler (or another scheduler) so messages are sent near their due dates. Set Task Scheduler's **Start in** to this project folder so the script can find its tracker, config, and token files. The script only discovers matching Sent emails from the previous 60 days by default; change `LOOKBACK_DAYS` in `followup.py` if needed. Discovery matches the subject keyword `proposal`. `MAX_SENDS_PER_RUN` limits sends to 20 per Gmail account per run.

## Follow-up schedule and wording

| Category | First follow-up | Second follow-up |
| --- | --- | --- |
| ITB | 21 days after the original email | 14 days after the first follow-up |
| New Lead | 7 days after the original email | 14 days after the first follow-up |

Each category has its own follow-up wording in `followup.py`. Replies and bounces stop further follow-ups. After the second follow-up, the thread is marked `done`.

## Tracker columns

The CSV (or linked **Follow-ups** tab) stores:

- `account`, `thread_id`, `recipient`, `subject`: identify the Gmail thread.
- `first_sent_at`, `last_sent_at`: original send time and most recent follow-up time.
- `lead_type`: automatically classified as `itb` or `new_lead`; edit only if the original body is unrecognized.
- `stage`: `0` before any follow-up, `1` after the first, `2` after the second.
- `followup_1_sent_at`, `followup_2_sent_at`: when each follow-up was sent.
- `next_followup_at`: next scheduled send time, or blank when no further follow-up is scheduled.
- `status`: `active`, `replied`, `bounced`, `done`, or `error`.
- `last_checked`, `notes`: latest check time and additional status/error details.

If classification cannot recognize an original email, set that row's `lead_type` to `itb` or `new_lead`. Do not edit the `account` or `thread_id` values. An `error` row is not automatically retried; after resolving the reported issue, change its `status` back to `active` if it should be processed again.
