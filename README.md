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

The optional dashboard uses **one shared password** and a shared account list. There are no individual web accounts or public sign-ups. It uses the same Desktop OAuth client, saved `tokens` directory, CSV (or linked Google Sheet), and account processing as the CLI. From a local run at `http://localhost:8000` or `http://127.0.0.1:8000`, use **Connect Google** in the dashboard to generate an authorization link; Google returns to the same local host at `/oauth/callback`.

1. Use the existing **Desktop app** OAuth client and `credentials.json` described above; enable the Gmail API. No Web application client or web redirect URI is needed. Keep the existing `credentials.json` and `tokens` directory private and available to the web process.
2. Deploy from the project directory with persistent private storage for the SQLite account list, `tokens` directory, `credentials.json`, and the existing CSV or Sheets configuration. Install dependencies with `python -m pip install -r requirements.txt`. Set these environment variables through the hosting provider's secret manager:

   | Variable | Purpose |
   | --- | --- |
   | `SESSION_SECRET` | Random signing key for browser sessions; at least 32 characters. |
   | `APP_PASSWORD` | Shared dashboard password; at least 16 characters. |
   | `CRON_TOKEN` | Secret for the bearer-protected endpoint and the dashboard's private cron URL; at least 16 characters. |
   | `WEB_DATABASE` | Optional SQLite path for the shared account list; defaults to `followupx.sqlite3`. |
   | `SESSION_COOKIE_SECURE` | Optional; defaults to Secure cookies. Set to `0` only for localhost development. |

   Generate strong random values for the session secret, shared password, and cron token; store them in the provider's secret manager. The app refuses to start if a required secret is missing or too short. Serve the dashboard over HTTPS so passwords and session cookies stay protected. Restrict access to the project files, token directory, database, and tracker; never expose them as public files.

3. Run under a production WSGI server from the project directory, for example:

   ```text
   waitress-serve --call webapp:create_app
   ```

   For Vercel, the root `app.py` exports the Flask application as `app`, which is the entrypoint Vercel detects. Set `SESSION_SECRET`, `APP_PASSWORD`, and `CRON_TOKEN` in the Vercel project's environment settings before deploying. **The entrypoint alone does not make this file-based app production-ready on Vercel:** Vercel Functions do not provide durable local storage, while this app writes its account database, OAuth tokens, and CSV tracker to files. Use persistent external storage for those data or deploy on a host with a persistent filesystem before connecting real accounts.

4. For a URL-ping scheduler such as cron-job.org, copy the **Cron-job.org URL (GET)** from the signed-in dashboard and configure it as a GET job. Anyone with that link can trigger follow-up processing, so keep it private and use HTTPS; rotate `CRON_TOKEN` to revoke the link. The existing API is also available as an HTTP **POST** to `/cron` with `Authorization: Bearer <CRON_TOKEN>`. Both triggers run accounts sequentially and prevent overlapping runs; the GET URL returns aggregate counts, while the dashboard run and bearer API include per-account results.

The dashboard is available at `/` and is protected by the shared password. **Run now** starts the same follow-up processing used by `followup.py` and displays per-account results. The dashboard's GET URL lets a scheduler trigger the same shared account list without dashboard login; possession of the URL grants the ability to trigger runs. Processing is sequential, so very large account lists may take longer than a scheduler's HTTP timeout. Add or remove Gmail account emails there; accounts configured in `ACCOUNTS` are added to the dashboard list on initial database setup. **Connect Google** creates an authorization link for the existing Desktop OAuth client, and the callback saves the account token only after confirming the signed-in Gmail address matches the row. This loopback flow requires the dashboard to be running on the same computer as the browser; it cannot complete against a remote/headless host with the Desktop client. For a remote deployment, reauthorize with `python followup.py --authorize person@example.com` on a trusted machine and securely place the resulting token in the deployment's `tokens` directory. The command does not process or send mail. Removing an account from the dashboard does not delete its token or tracker rows. Dashboard-added accounts are processed by the web cron; the normal CLI daily run still processes only accounts listed in `ACCOUNTS`.

Routes: `GET /` and `GET /login` show/redirect to sign-in; `POST /login` checks the shared password; `GET /dashboard` shows account connection status, the cron URL, and tracked-email activity; `GET /api/tracked-emails?page=1&per_page=50&email=...` returns authenticated, paginated thread details and per-account counts, including first/second follow-ups sent. The optional `email` filter matches sender-account or recipient addresses case-insensitively; `POST /accounts` and `POST /accounts/remove` manage the shared list; `POST /accounts/authorize` generates the Google authorization link; `GET /oauth/callback` validates the OAuth state and saves the token; `POST /logout` signs out; `POST /cron/run-now` runs follow-ups from the authenticated dashboard; `GET /cron?token=...` is the scheduler URL; `POST /cron` runs follow-ups with the bearer token. A shared password means every authorized dashboard user can view and change the entire account list. CLI daily scheduling remains supported.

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
