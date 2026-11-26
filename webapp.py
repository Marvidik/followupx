"""Shared-password web dashboard for the existing Gmail follow-up automation."""

import contextlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time
import traceback
from datetime import timedelta

from flask import (
    Flask,
    abort,
    redirect,
    render_template_string,
    request,
    session,
    url_for,
)
from werkzeug.exceptions import HTTPException

import followup


OAUTH_FLOW_TTL_SECONDS = 600


LOGIN_PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Sign in | Followupx</title>
  <style>
    :root { color-scheme: light; font-family: Inter, "Segoe UI", sans-serif; color: #242424; }
    * { box-sizing: border-box; }
    body { min-height: 100vh; margin: 0; display: grid; place-items: center; padding: 28px; background: #f5f6f8; }
    .login-shell { width: min(1120px, 100%); min-height: 610px; display: grid; grid-template-columns: 1fr 0.92fr; overflow: hidden; border: 1px solid #e8e9ed; border-radius: 22px; background: white; box-shadow: 0 24px 70px #1c243014; }
    .login-form { display: flex; flex-direction: column; justify-content: center; padding: clamp(32px, 7vw, 88px); }
    .brand { display: flex; align-items: center; gap: 11px; margin-bottom: 58px; font-size: 17px; font-weight: 750; letter-spacing: -0.04em; }
    .brand-mark { width: 34px; height: 34px; display: grid; place-items: center; border-radius: 11px; background: #f26a32; color: white; font-size: 18px; }
    .eyebrow { margin: 0 0 12px; color: #e85f28; font-size: 11px; font-weight: 750; letter-spacing: .14em; text-transform: uppercase; }
    h1 { margin: 0; font-size: clamp(34px, 4vw, 48px); letter-spacing: -.055em; line-height: 1.08; }
    .intro { max-width: 360px; margin: 14px 0 34px; color: #777d88; line-height: 1.65; }
    label { display: block; margin-bottom: 9px; font-size: 13px; font-weight: 650; }
    input { width: 100%; height: 48px; padding: 0 14px; border: 1px solid #e1e3e8; border-radius: 9px; outline: none; font: inherit; }
    input:focus { border-color: #ef7442; box-shadow: 0 0 0 3px #ef74421a; }
    .alert { margin: 0 0 16px; padding: 12px 14px; border-radius: 9px; background: #fff0ed; color: #b94126; font-size: 13px; }
    button { height: 48px; width: 100%; margin-top: 20px; border: 0; border-radius: 9px; background: #f26a32; color: white; cursor: pointer; font: inherit; font-weight: 700; transition: background .15s, transform .15s; }
    button:hover { background: #df5927; transform: translateY(-1px); }
    .shared-note { margin: 18px 0 0; color: #8a909a; font-size: 12px; }
    .hero { position: relative; display: flex; min-height: 100%; flex-direction: column; justify-content: flex-end; overflow: hidden; padding: 42px; color: white; background: radial-gradient(ellipse at 75% 22%, #ffd0a0 0, transparent 26%), radial-gradient(ellipse at 24% 40%, #ffb174 0, transparent 38%), linear-gradient(145deg, #7a342c 0%, #ba4d30 48%, #f47a32 100%); }
    .hero::before, .hero::after { position: absolute; content: ""; border: 1px solid #ffffff30; border-radius: 50%; }
    .hero::before { width: 390px; height: 390px; right: -90px; top: 45px; }
    .hero::after { width: 265px; height: 265px; right: -20px; top: 108px; }
    .hero-art { position: absolute; inset: 14% 12% 25%; border-radius: 48% 48% 28% 28%; background: linear-gradient(150deg, #fff5 0 12%, #f9b37d55 13% 35%, #542d2c75 36% 100%); box-shadow: inset 0 0 70px #4c292733; transform: rotate(-8deg); }
    .hero-copy { position: relative; z-index: 1; }
    .hero-copy strong { display: block; max-width: 340px; font-size: clamp(28px, 3vw, 42px); letter-spacing: -.05em; line-height: 1.08; }
    .hero-copy span { display: block; margin-top: 13px; color: #fffde0cc; font-size: 14px; }
    @media (max-width: 760px) {
      body { padding: 14px; }
      .login-shell { min-height: auto; grid-template-columns: 1fr; border-radius: 16px; }
      .login-form { padding: 32px 26px 38px; }
      .brand { margin-bottom: 38px; }
      .hero { min-height: 190px; padding: 27px; }
      .hero-art { inset: -15% 12% 8%; }
    }
  </style>
</head>
<body>
  <main class="login-shell">
    <section class="login-form">
      <div class="brand"><span class="brand-mark">F</span> Followupx</div>
      <p class="eyebrow">Shared team workspace</p>
      <h1>Welcome back.</h1>
      <p class="intro">Sign in to manage connected Gmail accounts and keep every follow-up on track.</p>
      {% if error %}<p class="alert" role="alert">Sign-in failed. Check the shared password and try again.</p>{% endif %}
      <form method="post" action="{{ url_for('login') }}">
        <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
        <label for="password">Shared password</label>
        <input id="password" type="password" name="password" required autocomplete="current-password" autofocus>
        <button type="submit">Sign in</button>
      </form>
      <p class="shared-note">One private dashboard shared with your team.</p>
    </section>
    <aside class="hero">
      <div class="hero-art" aria-hidden="true"></div>
      <div class="hero-copy"><strong>Every follow-up, in one place.</strong><span>Stay connected. Keep work moving.</span></div>
    </aside>
  </main>
</body>
</html>
"""

DASHBOARD_PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Gmail accounts | Followupx</title>
  <style>
    :root { color-scheme: light; font-family: Inter, "Segoe UI", sans-serif; color: #252831; background: #f6f7f9; }
    * { box-sizing: border-box; }
    body { min-height: 100vh; margin: 0; background: #f6f7f9; }
    .topbar { height: 72px; display: flex; align-items: center; justify-content: space-between; padding: 0 max(24px, calc((100% - 1120px) / 2)); border-bottom: 1px solid #eceef1; background: #fff; }
    .brand { display: flex; align-items: center; gap: 10px; font-size: 16px; font-weight: 750; letter-spacing: -.04em; }
    .brand-mark { width: 32px; height: 32px; display: grid; place-items: center; border-radius: 10px; background: #f26a32; color: #fff; font-size: 17px; }
    .top-actions { display: flex; align-items: center; gap: 15px; }
    .team-label { color: #89909a; font-size: 13px; }
    button { font: inherit; cursor: pointer; }
    .logout { padding: 9px 13px; border: 1px solid #e4e6ea; border-radius: 8px; background: #fff; color: #535965; font-size: 13px; font-weight: 650; }
    .logout:hover { border-color: #f26a32; color: #dc5827; }
    .page { width: min(1120px, calc(100% - 40px)); margin: 42px auto 70px; }
    .page-heading { display: flex; align-items: flex-end; justify-content: space-between; gap: 20px; margin-bottom: 26px; }
    .eyebrow { margin: 0 0 8px; color: #e66532; font-size: 11px; font-weight: 750; letter-spacing: .13em; text-transform: uppercase; }
    h1 { margin: 0; font-size: clamp(26px, 3vw, 34px); letter-spacing: -.05em; }
    .subheading { margin: 8px 0 0; color: #858b96; font-size: 14px; }
    .metric { min-width: 136px; padding: 14px 17px; border: 1px solid #ebedf0; border-radius: 12px; background: #fff; }
    .metric strong { display: block; font-size: 22px; letter-spacing: -.04em; }
    .metric span { color: #8b919b; font-size: 11px; }
    .card { overflow: hidden; border: 1px solid #e8eaee; border-radius: 15px; background: #fff; box-shadow: 0 8px 24px #232b3810; }
    .card-heading { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 20px 22px; border-bottom: 1px solid #eceef1; }
    .card-heading h2 { margin: 0; font-size: 16px; letter-spacing: -.02em; }
    .card-heading p { margin: 5px 0 0; color: #8a909a; font-size: 12px; }
    .add-form { display: flex; gap: 9px; }
    .add-form input { width: min(275px, 42vw); height: 39px; padding: 0 12px; border: 1px solid #e1e3e8; border-radius: 8px; outline: 0; font: inherit; font-size: 13px; }
    .add-form input:focus { border-color: #f1875a; box-shadow: 0 0 0 3px #f1875a1a; }
    .primary { min-height: 39px; padding: 0 15px; border: 0; border-radius: 8px; background: #f26a32; color: #fff; font-size: 13px; font-weight: 700; }
    .primary:hover { background: #df5927; }
    .table-wrap { overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; text-align: left; }
    th { height: 47px; padding: 0 20px; background: #fafbfc; color: #8b919b; font-size: 10px; font-weight: 750; letter-spacing: .09em; text-transform: uppercase; }
    td { height: 70px; padding: 12px 20px; border-top: 1px solid #eff0f2; font-size: 13px; }
    tr:hover td { background: #fdfdfd; }
    .email { font-weight: 650; }
    .date { color: #969ba4; font-size: 12px; }
    .status { display: inline-flex; align-items: center; gap: 7px; padding: 7px 10px; border-radius: 99px; font-size: 11px; font-weight: 700; white-space: nowrap; }
    .status::before { width: 7px; height: 7px; border-radius: 50%; background: currentColor; content: ""; }
    .status.connected { background: #e5f8eb; color: #188647; }
    .status.reauthorization-required { background: #fff0dc; color: #ad6412; }
    .status.temporarily-unavailable { background: #ffe8e7; color: #c8443b; }
    .row-actions { display: flex; align-items: center; gap: 8px; white-space: nowrap; }
    .connect { min-height: 34px; padding: 0 11px; border: 1px solid #f3b39b; border-radius: 7px; background: #fff8f4; color: #d65b2c; font-size: 11px; font-weight: 700; }
    .connect:hover { background: #fff0e8; }
    .remove { min-height: 34px; padding: 0 9px; border: 1px solid transparent; border-radius: 7px; background: transparent; color: #959aa3; font-size: 11px; }
    .remove:hover { border-color: #f4d0cb; color: #ba4338; }
    .empty { padding: 52px 20px; color: #888e98; text-align: center; font-size: 13px; }
    .oauth-banner { display: flex; align-items: center; justify-content: space-between; gap: 20px; margin-bottom: 20px; padding: 17px 19px; border: 1px solid #f1d2b7; border-radius: 12px; background: #fff9f3; }
    .oauth-banner strong { display: block; margin-bottom: 4px; color: #7d4725; font-size: 13px; }
    .oauth-banner p { margin: 0; color: #8a7465; font-size: 12px; line-height: 1.5; }
    .oauth-link { flex: 0 0 auto; padding: 10px 14px; border-radius: 8px; background: #f26a32; color: white; font-size: 12px; font-weight: 700; text-decoration: none; }
    .oauth-link:hover { background: #df5927; }
    .notice { margin-bottom: 18px; padding: 12px 15px; border-radius: 9px; background: #eaf7ed; color: #287044; font-size: 13px; }
    .notice.error { background: #fff0ed; color: #ae402c; }
    .footnote { margin: 16px 2px; color: #969ba4; font-size: 11px; line-height: 1.6; }
    @media (max-width: 700px) {
      .topbar { height: 62px; padding: 0 18px; }
      .team-label { display: none; }
      .page { width: calc(100% - 28px); margin-top: 28px; }
      .page-heading { align-items: flex-start; }
      .metric { min-width: 95px; padding: 11px; }
      .card-heading { align-items: flex-start; flex-direction: column; padding: 18px; }
      .add-form { width: 100%; }
      .add-form input { width: 100%; min-width: 0; }
      th, td { padding-right: 14px; padding-left: 14px; }
      .oauth-banner { align-items: flex-start; flex-direction: column; }
    }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="brand"><span class="brand-mark">F</span> Followupx</div>
    <div class="top-actions">
      <span class="team-label">Shared team workspace</span>
      <form method="post" action="{{ url_for('logout') }}">
        <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
        <button class="logout" type="submit">Sign out</button>
      </form>
    </div>
  </header>
  <main class="page">
    <section class="page-heading">
      <div><p class="eyebrow">Workspace</p><h1>Gmail accounts</h1><p class="subheading">Manage shared accounts and their authorization status.</p></div>
      <div class="metric"><strong>{{ accounts|length }}</strong><span>Gmail accounts</span></div>
    </section>
    {% if notice %}<div class="notice{% if notice_error %} error{% endif %}" role="status">{{ notice }}</div>{% endif %}
    {% if oauth_url %}
    <section class="oauth-banner">
      <div><strong>Continue Google authorization</strong><p>Open the link, approve Gmail access, and Google will return you here. Use the same browser and keep this app running.</p></div>
      <a class="oauth-link" href="{{ oauth_url }}" target="_blank" rel="noopener noreferrer">Open Google sign-in</a>
    </section>
    {% endif %}
    <section class="card">
      <div class="card-heading">
        <div><h2>Connected accounts</h2><p>Add an email, then connect it with Google.</p></div>
        <form class="add-form" method="post" action="{{ url_for('add_account') }}">
          <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
          <input type="email" name="email" placeholder="name@example.com" aria-label="Google account email" required>
          <button class="primary" type="submit">Add email</button>
        </form>
      </div>
      {% if accounts %}
      <div class="table-wrap">
        <table>
          <thead><tr><th>Email account</th><th>Added</th><th>Connection status</th><th>Actions</th></tr></thead>
          <tbody>
          {% for account in accounts %}
            <tr>
              <td class="email">{{ account.email }}</td>
              <td class="date">{{ account.added_at }}</td>
              <td><span class="status {{ account.status_class }}">{{ account.status }}</span></td>
              <td>
                <div class="row-actions">
                  <form method="post" action="{{ url_for('authorize_account') }}">
                    <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
                    <input type="hidden" name="email" value="{{ account.email }}">
                    <button class="connect" type="submit">{% if account.status == "Connected" %}Reconnect{% else %}Connect Google{% endif %}</button>
                  </form>
                  <form method="post" action="{{ url_for('remove_account') }}">
                    <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
                    <input type="hidden" name="email" value="{{ account.email }}">
                    <button class="remove" type="submit">Remove</button>
                  </form>
                </div>
              </td>
            </tr>
          {% endfor %}
          </tbody>
        </table>
      </div>
      {% else %}
      <div class="empty">No Gmail accounts yet. Add an email above to get started.</div>
      {% endif %}
    </section>
    <p class="footnote">Google authorization opens in your browser and returns to this local server. Keep this app running until the connection finishes.</p>
  </main>
</body>
</html>
"""


def _env_bool(name, default):
    value = os.environ.get(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in ("1", "true", "yes", "on"):
        return True
    if normalized in ("0", "false", "no", "off"):
        return False
    raise RuntimeError(f"{name} must be set to a boolean value.")


def _constant_time_equal(expected, supplied):
    if not isinstance(expected, str) or not isinstance(supplied, str):
        return False
    return hmac.compare_digest(expected.encode("utf-8"), supplied.encode("utf-8"))


def _connect(database):
    connection = sqlite3.connect(database, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 30000")
    return connection


@contextlib.contextmanager
def _database(database):
    connection = _connect(database)
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _consume_oauth_flow(database, state):
    with _database(database) as connection:
        connection.execute("BEGIN IMMEDIATE")
        flow = connection.execute(
            """SELECT email, redirect_uri, code_verifier, created_at
               FROM oauth_flows WHERE state = ?""",
            (state,),
        ).fetchone()
        if flow is None:
            return None
        connection.execute("DELETE FROM oauth_flows WHERE state = ?", (state,))
        if time.time() - flow["created_at"] > OAUTH_FLOW_TTL_SECONDS:
            return None
        return dict(flow)


def _initialize_database(database):
    if database != ":memory:":
        os.makedirs(os.path.dirname(os.path.abspath(database)), exist_ok=True)
        if not os.path.exists(database):
            descriptor = os.open(database, os.O_CREAT | os.O_WRONLY, 0o600)
            os.close(descriptor)
        try:
            os.chmod(database, 0o600)
        except OSError:
            pass
    with _database(database) as connection:
        connection.execute("BEGIN IMMEDIATE")
        accounts_table_exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'accounts'"
        ).fetchone() is not None
        connection.execute(
            """CREATE TABLE IF NOT EXISTS accounts (
                   email TEXT PRIMARY KEY COLLATE NOCASE,
                   added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
               )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS cron_runs (
                   id INTEGER PRIMARY KEY CHECK (id = 1),
                   owner TEXT NOT NULL,
                   started_at REAL NOT NULL
               )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS oauth_flows (
                   state TEXT PRIMARY KEY,
                   email TEXT NOT NULL,
                   redirect_uri TEXT NOT NULL,
                   code_verifier TEXT NOT NULL,
                   created_at REAL NOT NULL
               )"""
        )
        if not accounts_table_exists:
            for account in followup.ACCOUNTS:
                connection.execute(
                    "INSERT OR IGNORE INTO accounts (email) VALUES (?)",
                    (account.strip().lower(),),
                )


def _is_valid_account_email(email):
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email or ""))


def create_app(config=None):
    """Create the shared dashboard; secrets must be supplied by the environment."""
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("SESSION_SECRET"),
        APP_PASSWORD=os.environ.get("APP_PASSWORD"),
        CRON_TOKEN=os.environ.get("CRON_TOKEN"),
        DATABASE=os.environ.get("WEB_DATABASE", "followupx.sqlite3"),
        SESSION_COOKIE_SECURE=_env_bool("SESSION_COOKIE_SECURE", True),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
    )
    if config:
        app.config.update(config)

    required = {
        "SECRET_KEY": ("SESSION_SECRET", 32),
        "APP_PASSWORD": ("APP_PASSWORD", 16),
        "CRON_TOKEN": ("CRON_TOKEN", 16),
    }
    missing = [
        environment[0]
        for config_name, environment in required.items()
        if not app.config.get(config_name)
    ]
    if missing:
        raise RuntimeError(
            "Missing required web configuration: " + ", ".join(missing)
        )
    for config_name, (env_name, minimum_length) in required.items():
        if len(app.config[config_name]) < minimum_length:
            raise RuntimeError(
                f"{env_name} must be at least {minimum_length} characters long."
            )

    database = app.config["DATABASE"]
    _initialize_database(database)
    cron_lock = threading.Lock()

    def authenticated():
        return session.get("authenticated") is True

    def csrf_token():
        token = session.get("csrf_token")
        if not token:
            token = secrets.token_urlsafe(32)
            session["csrf_token"] = token
        return token

    def check_csrf():
        if not _constant_time_equal(
            session.get("csrf_token", ""), request.form.get("csrf_token", "")
        ):
            abort(400, description="Invalid form submission. Reload the page and retry.")

    def current_accounts():
        with _database(database) as connection:
            return [
                {"email": row["email"], "added_at": row["added_at"]}
                for row in connection.execute(
                    "SELECT email, added_at FROM accounts ORDER BY email"
                ).fetchall()
            ]

    def account_status(email, added_at, use_sheets):
        try:
            followup.get_existing_service(email, use_sheets=use_sheets)
            return {
                "email": email,
                "added_at": added_at,
                "status": "Connected",
                "status_class": "connected",
            }
        except followup.AuthorizationRequired:
            return {
                "email": email,
                "added_at": added_at,
                "status": "Reauthorization required",
                "status_class": "reauthorization-required",
            }
        except Exception:
            return {
                "email": email,
                "added_at": added_at,
                "status": "Temporarily unavailable",
                "status_class": "temporarily-unavailable",
            }

    @app.get("/")
    def index():
        return redirect(url_for("dashboard" if authenticated() else "login"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if authenticated():
            return redirect(url_for("dashboard"))
        if request.method == "GET":
            return render_template_string(LOGIN_PAGE, csrf_token=csrf_token(), error=False)
        check_csrf()
        supplied = request.form.get("password", "")
        if not _constant_time_equal(app.config["APP_PASSWORD"], supplied):
            return (
                render_template_string(
                    LOGIN_PAGE, csrf_token=csrf_token(), error=True
                ),
                401,
            )
        session.clear()
        session["authenticated"] = True
        session.permanent = True
        csrf_token()
        return redirect(url_for("dashboard"))

    @app.get("/dashboard")
    def dashboard():
        if not authenticated():
            return redirect(url_for("login"))
        token = csrf_token()
        use_sheets = os.path.exists(followup.SHEET_CONFIG_FILE)
        accounts = [
            account_status(account["email"], account["added_at"], use_sheets)
            for account in current_accounts()
        ]
        notice = session.pop("oauth_notice", None)
        notice_error = session.pop("oauth_notice_error", False)
        return render_template_string(
            DASHBOARD_PAGE,
            accounts=accounts,
            csrf_token=token,
            oauth_url=session.get("oauth_url"),
            notice=notice,
            notice_error=notice_error,
        )

    @app.post("/accounts")
    def add_account():
        if not authenticated():
            return redirect(url_for("login"))
        check_csrf()
        email = request.form.get("email", "").strip().lower()
        if not _is_valid_account_email(email):
            abort(400, description="Enter a valid Google account email address.")
        with _database(database) as connection:
            connection.execute(
                "INSERT OR IGNORE INTO accounts (email) VALUES (?)", (email,)
            )
        return redirect(url_for("dashboard"))

    @app.post("/accounts/authorize")
    def authorize_account():
        if not authenticated():
            return redirect(url_for("login"))
        check_csrf()
        email = request.form.get("email", "").strip().lower()
        if not _is_valid_account_email(email):
            abort(400, description="Invalid account.")
        if email not in {account["email"] for account in current_accounts()}:
            abort(404)
        if not os.path.isfile(followup.CREDENTIALS_FILE):
            session["oauth_notice"] = "Google OAuth credentials.json was not found."
            session["oauth_notice_error"] = True
            return redirect(url_for("dashboard"))
        host = request.host.lower()
        if host not in ("localhost:8000", "127.0.0.1:8000"):
            session["oauth_notice"] = (
                "Google reauthorization must start from localhost:8000 or "
                "127.0.0.1:8000 so the browser returns to this server."
            )
            session["oauth_notice_error"] = True
            return redirect(url_for("dashboard"))

        from google_auth_oauthlib.flow import InstalledAppFlow

        use_sheets = os.path.exists(followup.SHEET_CONFIG_FILE)
        scopes = followup.GMAIL_SCOPES + (
            [followup.SHEETS_SCOPE] if use_sheets else []
        )
        redirect_uri = f"http://{host}/oauth/callback"
        flow = InstalledAppFlow.from_client_secrets_file(
            followup.CREDENTIALS_FILE,
            scopes,
            autogenerate_code_verifier=True,
        )
        flow.redirect_uri = redirect_uri
        authorization_url, state = flow.authorization_url(
            access_type="offline",
            include_granted_scopes="true",
            login_hint=email,
            prompt="consent",
        )
        with _database(database) as connection:
            connection.execute(
                "DELETE FROM oauth_flows WHERE created_at < ?",
                (time.time() - OAUTH_FLOW_TTL_SECONDS,),
            )
            connection.execute(
                """INSERT INTO oauth_flows
                   (state, email, redirect_uri, code_verifier, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (state, email, redirect_uri, flow.code_verifier, time.time()),
            )
        session["oauth_pending"] = {
            "email": email,
            "redirect_uri": redirect_uri,
            "state": state,
        }
        session["oauth_url"] = authorization_url
        session["oauth_notice"] = None
        session["oauth_notice_error"] = False
        return redirect(url_for("dashboard"))

    @app.get("/oauth/callback")
    def oauth_callback():
        if not authenticated():
            return redirect(url_for("login"))
        pending = session.get("oauth_pending")
        if not pending or not _constant_time_equal(
            pending.get("state", ""), request.args.get("state", "")
        ):
            abort(400, description="Google authorization state is missing or invalid.")

        email = pending["email"]
        session.pop("oauth_pending", None)
        session.pop("oauth_url", None)
        oauth_flow = _consume_oauth_flow(database, pending["state"])
        if (
            oauth_flow is None
            or oauth_flow["email"] != email
            or oauth_flow["redirect_uri"] != pending["redirect_uri"]
        ):
            session["oauth_notice"] = (
                "Google authorization expired. Start Connect Google again."
            )
            session["oauth_notice_error"] = True
            return redirect(url_for("dashboard"))

        if request.args.get("error"):
            session["oauth_notice"] = "Google authorization was cancelled or declined."
            session["oauth_notice_error"] = True
            return redirect(url_for("dashboard"))

        authorization_code = request.args.get("code", "")
        if not authorization_code:
            abort(400, description="Google authorization did not return a code.")

        try:
            from google_auth_oauthlib.flow import InstalledAppFlow
            from googleapiclient.discovery import build

            use_sheets = os.path.exists(followup.SHEET_CONFIG_FILE)
            scopes = followup.GMAIL_SCOPES + (
                [followup.SHEETS_SCOPE] if use_sheets else []
            )
            flow = InstalledAppFlow.from_client_secrets_file(
                followup.CREDENTIALS_FILE,
                scopes,
                state=pending["state"],
                code_verifier=oauth_flow["code_verifier"],
                autogenerate_code_verifier=False,
            )
            flow.redirect_uri = pending["redirect_uri"]
            flow.fetch_token(code=authorization_code)
            credentials = flow.credentials
            service = build("gmail", "v1", credentials=credentials)
            actual_email = service.users().getProfile(userId="me").execute()[
                "emailAddress"
            ].lower()
            if actual_email != email:
                session["oauth_notice"] = (
                    f"Signed in as {actual_email}, but this row is for {email}. "
                    "The saved login was not changed."
                )
                session["oauth_notice_error"] = True
                return redirect(url_for("dashboard"))

            os.makedirs(followup.TOKEN_DIR, exist_ok=True)
            token_file = os.path.join(followup.TOKEN_DIR, f"{email}.json")
            temporary_file = token_file + ".tmp"
            with open(temporary_file, "w", encoding="utf-8") as token_file_handle:
                token_file_handle.write(credentials.to_json())
            try:
                os.chmod(temporary_file, 0o600)
            except OSError:
                pass
            os.replace(temporary_file, token_file)
        except Exception as error:
            stack = " -> ".join(
                f"{os.path.basename(frame.filename)}:{frame.name}:{frame.lineno}"
                for frame in traceback.extract_tb(error.__traceback__)
            )
            app.logger.error(
                "Google OAuth failed (%s; stack: %s).",
                type(error).__name__,
                stack,
            )
            session["oauth_notice"] = (
                "Google authorization failed. Check the existing Desktop OAuth "
                "setup and try again."
            )
            session["oauth_notice_error"] = True
            return redirect(url_for("dashboard"))

        session["oauth_notice"] = f"Google account {email} connected successfully."
        session["oauth_notice_error"] = False
        return redirect(url_for("dashboard"))

    @app.post("/accounts/remove")
    def remove_account():
        if not authenticated():
            return redirect(url_for("login"))
        check_csrf()
        email = request.form.get("email", "").strip().lower()
        if not _is_valid_account_email(email):
            abort(400, description="Invalid account.")
        with _database(database) as connection:
            connection.execute("DELETE FROM accounts WHERE email = ?", (email,))
        return redirect(url_for("dashboard"))

    @app.post("/logout")
    def logout():
        if not authenticated():
            return redirect(url_for("login"))
        check_csrf()
        session.clear()
        return redirect(url_for("login"))

    @app.post("/cron")
    def cron():
        authorization = request.headers.get("Authorization", "")
        supplied = authorization[7:] if authorization.startswith("Bearer ") else ""
        if not _constant_time_equal(app.config["CRON_TOKEN"], supplied):
            abort(401, description="Unauthorized.")
        if not cron_lock.acquire(blocking=False):
            abort(409, description="A scheduled run is already in progress.")

        lock_owner = secrets.token_urlsafe(24)
        try:
            with _database(database) as connection:
                connection.execute("BEGIN IMMEDIATE")
                lock = connection.execute(
                    "SELECT owner, started_at FROM cron_runs WHERE id = 1"
                ).fetchone()
                if lock and time.time() - lock["started_at"] < 6 * 60 * 60:
                    cron_lock.release()
                    abort(409, description="A scheduled run is already in progress.")
                connection.execute("DELETE FROM cron_runs WHERE id = 1")
                connection.execute(
                    "INSERT INTO cron_runs (id, owner, started_at) VALUES (1, ?, ?)",
                    (lock_owner, time.time()),
                )
        except HTTPException:
            raise
        except Exception:
            cron_lock.release()
            abort(503, description="Could not start the scheduled run.")

        sent = 0
        failed = 0
        try:
            accounts = current_accounts()
            use_sheets = os.path.exists(followup.SHEET_CONFIG_FILE)
            rows = None
            spreadsheet_id = None
            for account in accounts:
                email = account["email"]
                try:
                    service, sheets_service, me = followup.get_existing_service(
                        email, use_sheets=use_sheets
                    )
                    if rows is None:
                        if use_sheets:
                            spreadsheet_id, _ = followup.get_spreadsheet(
                                sheets_service, create=False
                            )
                            rows = followup.load_rows(sheets_service, spreadsheet_id)
                        else:
                            rows = followup.load_csv_rows()
                    sent += followup.process_account(
                        email, rows, False, service, me, quiet=True
                    )
                    if use_sheets:
                        followup.save_rows(sheets_service, spreadsheet_id, rows)
                    else:
                        followup.save_csv_rows(rows)
                except Exception:
                    failed += 1
        except Exception:
            return {"error": "Scheduled processing failed."}, 503
        finally:
            try:
                with _database(database) as connection:
                    connection.execute(
                        "DELETE FROM cron_runs WHERE id = 1 AND owner = ?",
                        (lock_owner,),
                    )
            except Exception:
                pass
            finally:
                cron_lock.release()
        return {"sent": sent, "failed_accounts": failed}, (207 if failed else 200)

    @app.errorhandler(400)
    @app.errorhandler(401)
    @app.errorhandler(409)
    @app.errorhandler(503)
    def safe_error(error):
        return {"error": error.description}, error.code

    return app


if __name__ == "__main__":
    create_app().run()
