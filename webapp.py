"""Shared-password web dashboard for the existing Gmail follow-up automation."""

import hmac
import os
import re
import secrets
import threading
import time
import traceback
from datetime import timedelta
from urllib.parse import urlsplit

from flask import (
    Flask,
    abort,
    redirect,
    render_template_string,
    request,
    session,
    url_for,
)

import followup
import storage


OAUTH_FLOW_TTL_SECONDS = 600


HOME_PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="Followupx helps the internal team keep proposal follow-ups on schedule.">
  <title>Followupx | Better follow-ups, on time</title>
  <style>
    :root { color-scheme: light; font-family: Inter, "Segoe UI", sans-serif; color: #242631; background: #fff; }
    * { box-sizing: border-box; }
    body { margin: 0; background: #fff; }
    a { color: inherit; }
    .site-header { height: 76px; display: flex; align-items: center; justify-content: space-between; width: min(1160px, calc(100% - 48px)); margin: 0 auto; }
    .brand { display: inline-flex; align-items: center; gap: 10px; text-decoration: none; font-size: 17px; font-weight: 780; letter-spacing: -.045em; }
    .brand-mark { width: 34px; height: 34px; display: grid; place-items: center; border-radius: 11px; background: #f26a32; color: #fff; font-size: 18px; }
    .header-right { display: flex; align-items: center; gap: 22px; }
    .internal-label { display: inline-flex; align-items: center; gap: 8px; color: #858b96; font-size: 12px; }
    .internal-label::before { width: 7px; height: 7px; border-radius: 50%; background: #e87946; content: ""; }
    .header-link { color: #4b505c; font-size: 13px; font-weight: 650; text-decoration: none; }
    .header-link:hover { color: #dc5827; }
    .button { display: inline-flex; align-items: center; justify-content: center; min-height: 46px; padding: 0 19px; border-radius: 9px; background: #f26a32; color: #fff; font-size: 13px; font-weight: 700; text-decoration: none; box-shadow: 0 6px 16px #f26a3233; transition: background .15s, transform .15s; }
    .button:hover { background: #df5927; transform: translateY(-1px); }
    .button.secondary { border: 1px solid #e8e9ed; background: #fff; color: #363a45; box-shadow: none; }
    .button.secondary:hover { border-color: #f2b59c; color: #dc5827; }
    .hero-wrap { width: min(1160px, calc(100% - 48px)); margin: 30px auto 0; }
    .hero { display: grid; grid-template-columns: 1.03fr .97fr; gap: 35px; align-items: center; min-height: 490px; padding: clamp(32px, 6vw, 72px); overflow: hidden; border: 1px solid #f0e9e5; border-radius: 25px; background: radial-gradient(ellipse at 100% 0, #fff4e8 0, transparent 40%), linear-gradient(135deg, #fffaf7 0%, #fff 58%); }
    .hero-copy { position: relative; z-index: 1; }
    .eyebrow { display: inline-flex; align-items: center; gap: 8px; margin: 0 0 21px; color: #db5e2e; font-size: 11px; font-weight: 780; letter-spacing: .13em; text-transform: uppercase; }
    .eyebrow::before { width: 19px; height: 2px; background: currentColor; content: ""; }
    h1 { max-width: 560px; margin: 0; font-size: clamp(43px, 6.1vw, 70px); letter-spacing: -.075em; line-height: .99; }
    h1 span { color: #ef6c37; }
    .hero-description { max-width: 480px; margin: 23px 0 27px; color: #6f7480; font-size: 16px; line-height: 1.75; }
    .hero-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 11px; }
    .hero-note { display: flex; align-items: flex-start; gap: 9px; max-width: 430px; margin-top: 21px; color: #858b96; font-size: 11px; line-height: 1.6; }
    .hero-note b { color: #565b66; }
    .hero-note-icon { flex: 0 0 16px; width: 16px; height: 16px; display: grid; place-items: center; margin-top: 1px; border-radius: 50%; background: #f8e9df; color: #bc572f; font-size: 10px; font-weight: 800; }
    .visual { position: relative; min-height: 355px; display: grid; place-items: center; }
    .visual-glow { position: absolute; width: 330px; height: 330px; border-radius: 50%; background: radial-gradient(circle, #ffd8bd 0, #ffe9dc88 48%, transparent 72%); }
    .visual-orbit { position: absolute; width: 315px; height: 315px; border: 1px solid #efb3918a; border-radius: 50%; transform: rotate(-24deg) scaleY(.72); }
    .visual-orbit::after { position: absolute; top: 16%; right: 12%; width: 10px; height: 10px; border-radius: 50%; background: #f26a32; box-shadow: 0 0 0 6px #f26a3218; content: ""; }
    .activity-card { position: relative; z-index: 1; width: min(370px, 100%); padding: 22px; border: 1px solid #ece8e6; border-radius: 17px; background: #fff; box-shadow: 0 24px 65px #493b351a, 0 3px 10px #493b3508; transform: rotate(-2deg); }
    .activity-top { display: flex; align-items: center; justify-content: space-between; padding-bottom: 17px; border-bottom: 1px solid #f0eff0; }
    .activity-title { font-size: 13px; font-weight: 750; }
    .live-pill { display: inline-flex; align-items: center; gap: 6px; padding: 6px 9px; border-radius: 99px; background: #eef8f0; color: #3a8752; font-size: 10px; font-weight: 700; }
    .live-pill::before { width: 6px; height: 6px; border-radius: 50%; background: #4fa968; content: ""; }
    .activity-row { display: grid; grid-template-columns: 34px 1fr auto; gap: 11px; align-items: center; padding: 17px 0; border-bottom: 1px solid #f3f2f2; }
    .activity-row:last-child { padding-bottom: 0; border-bottom: 0; }
    .row-icon { width: 34px; height: 34px; display: grid; place-items: center; border-radius: 10px; background: #fff1e9; color: #e66c3b; font-size: 13px; font-weight: 800; }
    .row-icon.green { background: #edf7ef; color: #45885a; }
    .row-main strong, .row-main span { display: block; }
    .row-main strong { color: #30333c; font-size: 11px; font-weight: 700; }
    .row-main span { margin-top: 4px; color: #989ca5; font-size: 10px; }
    .row-state { color: #777e88; font-size: 10px; font-weight: 650; }
    .activity-bottom { display: flex; align-items: center; justify-content: space-between; margin-top: 18px; padding: 12px 13px; border-radius: 10px; background: #faf8f7; color: #777d87; font-size: 10px; }
    .activity-bottom strong { color: #383c46; font-size: 11px; }
    .floating-stamp { position: absolute; z-index: 2; right: 1%; bottom: 17%; display: flex; align-items: center; gap: 9px; padding: 12px 14px; border: 1px solid #f0e9e5; border-radius: 12px; background: #fff; box-shadow: 0 12px 28px #493b3514; color: #515661; font-size: 10px; font-weight: 700; transform: rotate(3deg); }
    .stamp-check { width: 20px; height: 20px; display: grid; place-items: center; border-radius: 50%; background: #eaf6ed; color: #418b56; font-size: 11px; }
    .proof-strip { display: flex; align-items: center; justify-content: center; gap: 12px; padding: 27px 20px 10px; color: #858b96; font-size: 11px; }
    .proof-dot { width: 4px; height: 4px; border-radius: 50%; background: #e67848; }
    .features { width: min(1040px, calc(100% - 48px)); margin: 66px auto 80px; }
    .section-heading { max-width: 560px; margin: 0 auto 34px; text-align: center; }
    .section-heading .eyebrow { margin-bottom: 12px; }
    h2 { margin: 0; font-size: clamp(27px, 3.5vw, 38px); letter-spacing: -.055em; }
    .section-heading p { margin: 12px 0 0; color: #858b96; font-size: 14px; line-height: 1.7; }
    .feature-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; }
    .feature { min-height: 205px; padding: 23px; border: 1px solid #eceef1; border-radius: 15px; background: #fff; }
    .feature-icon { width: 38px; height: 38px; display: grid; place-items: center; margin-bottom: 20px; border-radius: 11px; background: #fff1e9; color: #df6534; font-size: 15px; font-weight: 800; }
    .feature:nth-child(2) .feature-icon { background: #f0efff; color: #6e65bd; }
    .feature:nth-child(3) .feature-icon { background: #edf7ef; color: #43885a; }
    .feature h3 { margin: 0; font-size: 14px; letter-spacing: -.02em; }
    .feature p { margin: 9px 0 0; color: #858b96; font-size: 12px; line-height: 1.7; }
    .bottom-cta { display: flex; align-items: center; justify-content: space-between; gap: 20px; width: min(1040px, calc(100% - 48px)); margin: 0 auto 72px; padding: 27px 30px; border-radius: 16px; background: #272a34; color: #fff; }
    .bottom-cta h2 { font-size: 21px; }
    .bottom-cta p { margin: 6px 0 0; color: #c4c6ce; font-size: 12px; }
    .bottom-cta .button { flex: 0 0 auto; background: #f26a32; }
    .site-footer { display: flex; align-items: center; justify-content: space-between; gap: 18px; width: min(1160px, calc(100% - 48px)); margin: 0 auto; padding: 22px 0 28px; border-top: 1px solid #eceef1; color: #858b96; font-size: 11px; }
    .footer-links { display: flex; gap: 18px; }
    .footer-links a { text-decoration: none; }
    .footer-links a:hover { color: #dc5827; }
    @media (max-width: 760px) {
      .site-header, .hero-wrap, .site-footer { width: calc(100% - 32px); }
      .site-header { height: 66px; }
      .header-right { gap: 12px; }
      .internal-label { display: none; }
      .hero-wrap { margin-top: 12px; }
      .hero { grid-template-columns: 1fr; gap: 8px; padding: 35px 27px 18px; border-radius: 19px; }
      h1 { max-width: 560px; font-size: clamp(43px, 11vw, 62px); }
      .hero-description { margin: 17px 0 21px; font-size: 14px; }
      .visual { min-height: 300px; margin: 0 -8px; }
      .visual-glow { width: 270px; height: 270px; }
      .visual-orbit { width: 260px; height: 260px; }
      .activity-card { width: min(340px, calc(100% - 26px)); padding: 17px; }
      .floating-stamp { right: 0; bottom: 11%; }
      .features { width: calc(100% - 32px); margin: 53px auto 58px; }
      .feature-grid { grid-template-columns: 1fr; }
      .feature { min-height: auto; }
      .feature-icon { margin-bottom: 14px; }
      .bottom-cta { align-items: flex-start; flex-direction: column; width: calc(100% - 32px); margin-bottom: 48px; padding: 23px; }
      .site-footer { align-items: flex-start; flex-direction: column; }
    }
    @media (prefers-reduced-motion: reduce) {
      *, *::before, *::after { scroll-behavior: auto !important; transition-duration: .01ms !important; }
    }
  </style>
</head>
<body>
  <header class="site-header">
    <a class="brand" href="{{ url_for('index') }}"><span class="brand-mark">F</span> Followupx</a>
    <div class="header-right">
      <span class="internal-label">Internal team workspace</span>
      <a class="header-link" href="{{ url_for('privacy') }}">Privacy</a>
      <a class="button secondary" href="{{ url_for('dashboard' if authenticated else 'login') }}">{% if authenticated %}Open dashboard{% else %}Team sign in{% endif %}</a>
    </div>
  </header>
  <main>
    <section class="hero-wrap">
      <div class="hero">
        <div class="hero-copy">
          <p class="eyebrow">The follow-up, handled</p>
          <h1>Good follow-ups.<br><span>Right on time.</span></h1>
          <p class="hero-description">Followupx keeps proposal conversations moving with thoughtful, scheduled follow-ups from the Gmail accounts your team connects.</p>
          <div class="hero-actions">
            <a class="button" href="{{ url_for('dashboard' if authenticated else 'login') }}">{% if authenticated %}Go to your dashboard{% else %}Sign in to your workspace{% endif %} <span aria-hidden="true">&nbsp;→</span></a>
            <a class="button secondary" href="#how-it-works">See how it works</a>
          </div>
          <div class="hero-note"><span class="hero-note-icon" aria-hidden="true">i</span><span><b>Private by design.</b> This is an internal tool for authorized team members—not a public service and not open for sign-up.</span></div>
        </div>
        <div class="visual" aria-label="Illustration of scheduled email follow-ups">
          <div class="visual-glow" aria-hidden="true"></div>
          <div class="visual-orbit" aria-hidden="true"></div>
          <div class="activity-card">
            <div class="activity-top"><span class="activity-title">Proposal follow-ups</span><span class="live-pill">On track</span></div>
            <div class="activity-row">
              <span class="row-icon" aria-hidden="true">↗</span>
              <span class="row-main"><strong>Proposal sent</strong><span>Conversation added to your tracker</span></span>
              <span class="row-state">Tracked</span>
            </div>
            <div class="activity-row">
              <span class="row-icon green" aria-hidden="true">✓</span>
              <span class="row-main"><strong>Reply detected</strong><span>Follow-ups pause when they reply</span></span>
              <span class="row-state">Updated</span>
            </div>
            <div class="activity-bottom"><span>Next step</span><strong>Follow up when due</strong></div>
          </div>
          <div class="floating-stamp"><span class="stamp-check" aria-hidden="true">✓</span>Stay on top of every thread</div>
        </div>
      </div>
      <div class="proof-strip"><span>Built for your internal team</span><span class="proof-dot"></span><span>Works with connected Gmail accounts</span><span class="proof-dot"></span><span>No public sign-up</span></div>
    </section>
    <section class="features" id="how-it-works">
      <div class="section-heading">
        <p class="eyebrow">Simple by design</p>
        <h2>More consistency.<br>Less keeping track.</h2>
        <p>A focused workflow for the proposal conversations your team has already started.</p>
      </div>
      <div class="feature-grid">
        <article class="feature">
          <span class="feature-icon" aria-hidden="true">01</span>
          <h3>Find the conversations</h3>
          <p>Followupx checks connected Sent folders for proposal threads and keeps their activity together in one tracker.</p>
        </article>
        <article class="feature">
          <span class="feature-icon" aria-hidden="true">02</span>
          <h3>Follow up on schedule</h3>
          <p>Configured timing and message templates help make sure the right follow-up goes out when it is due.</p>
        </article>
        <article class="feature">
          <span class="feature-icon" aria-hidden="true">03</span>
          <h3>Keep the context</h3>
          <p>See what has been sent, and let the workflow pause when a reply or bounce is detected.</p>
        </article>
      </div>
    </section>
    <section class="bottom-cta">
      <div><h2>Ready to pick up where you left off?</h2><p>Sign in to the shared Followupx workspace.</p></div>
      <a class="button" href="{{ url_for('dashboard' if authenticated else 'login') }}">{% if authenticated %}Open dashboard{% else %}Team sign in{% endif %} <span aria-hidden="true">&nbsp;→</span></a>
    </section>
  </main>
  <footer class="site-footer">
    <span>© Followupx · Internal team workspace</span>
    <nav class="footer-links" aria-label="Legal information">
      <a href="{{ url_for('privacy') }}">Privacy</a>
      <a href="{{ url_for('terms') }}">Terms of service</a>
    </nav>
  </footer>
</body>
</html>
"""


def _web_oauth_client_config(app_config):
    client_id = app_config.get("GOOGLE_OAUTH_CLIENT_ID")
    client_secret = app_config.get("GOOGLE_OAUTH_CLIENT_SECRET")
    public_base_url = app_config.get("PUBLIC_BASE_URL", "").rstrip("/")
    if not client_id or not client_secret or not public_base_url:
        return None

    parsed_base_url = urlsplit(public_base_url)
    if (
        parsed_base_url.scheme != "https"
        or not parsed_base_url.netloc
        or parsed_base_url.path
        or parsed_base_url.query
        or parsed_base_url.fragment
    ):
        raise RuntimeError(
            "PUBLIC_BASE_URL must be an HTTPS origin without a path or query."
        )

    return {
        "web": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [f"{public_base_url}/oauth/callback"],
        }
    }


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
    .policy-links { display: flex; gap: 16px; margin-top: 20px; color: #777d88; font-size: 12px; }
    .policy-links a { color: inherit; text-decoration: none; }
    .policy-links a:hover { color: #dc5827; }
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
      <p class="shared-note">For authorized members of the internal team only. This is not a public service and has no public sign-up.</p>
      <nav class="policy-links" aria-label="Legal information">
        <a href="{{ url_for('privacy') }}">Privacy</a>
        <a href="{{ url_for('terms') }}">Terms of service</a>
      </nav>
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
    .tracker-card { margin-top: 20px; }
    .tracker-metrics { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; padding: 18px 22px; border-bottom: 1px solid #eceef1; }
    .tracker-metric { padding: 14px 16px; border: 1px solid #eceef1; border-radius: 10px; background: #fcfcfd; }
    .tracker-metric strong { display: block; font-size: 21px; letter-spacing: -.04em; }
    .tracker-metric span { color: #858b96; font-size: 11px; }
    .tracker-filter { display: flex; align-items: center; gap: 12px; padding: 16px 22px 4px; }
    .tracker-filter label { color: #626875; font-size: 12px; font-weight: 700; white-space: nowrap; }
    .tracker-filter input { width: min(390px, 100%); height: 39px; padding: 0 12px; border: 1px solid #e1e3e8; border-radius: 8px; outline: 0; font: inherit; font-size: 13px; }
    .tracker-filter input:focus { border-color: #f1875a; box-shadow: 0 0 0 3px #f1875a1a; }
    .tracker-filter span { color: #858b96; font-size: 11px; }
    .tracker-subheading { padding: 17px 20px 10px; color: #626875; font-size: 12px; font-weight: 700; }
    .tracker-table { margin-bottom: 8px; }
    .tracker-subject { min-width: 200px; max-width: 360px; }
    .followup-badges { display: flex; flex-wrap: wrap; gap: 5px; }
    .followup-badge { display: inline-flex; padding: 5px 8px; border-radius: 99px; font-size: 10px; font-weight: 700; white-space: nowrap; }
    .followup-badge.first { background: #eaf3ff; color: #3265a4; }
    .followup-badge.second { background: #e5f8eb; color: #188647; }
    .followup-badge.pending { background: #f0f1f3; color: #777e89; }
    .tracker-pagination { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 13px 20px 18px; color: #858b96; font-size: 12px; }
    .tracker-pagination button { padding: 7px 11px; border: 1px solid #e1e3e8; border-radius: 7px; background: #fff; color: #535965; }
    .tracker-pagination button:disabled { cursor: default; opacity: .45; }
    .cron-card { margin-bottom: 20px; padding: 21px; border: 1px solid #e8eaee; border-radius: 15px; background: #fff; box-shadow: 0 8px 24px #232b3810; }
    .cron-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 18px; margin-bottom: 18px; }
    .cron-heading h2 { margin: 0; font-size: 16px; }
    .cron-heading p, .cron-note { margin: 6px 0 0; color: #858b96; font-size: 12px; line-height: 1.55; }
    .cron-controls { display: flex; gap: 9px; }
    .cron-url { flex: 1; min-width: 0; height: 40px; padding: 0 12px; border: 1px solid #e1e3e8; border-radius: 8px; background: #fafbfc; color: #555b66; font: 12px ui-monospace, SFMono-Regular, Consolas, monospace; }
    .cron-copy, .cron-run { min-height: 40px; padding: 0 14px; border-radius: 8px; font-size: 12px; font-weight: 700; }
    .cron-copy { border: 1px solid #e1e3e8; background: #fff; color: #535965; }
    .cron-copy:hover { border-color: #f26a32; color: #dc5827; }
    .cron-run { flex: 0 0 auto; border: 0; background: #f26a32; color: #fff; }
    .cron-run:hover { background: #df5927; }
    .cron-run:disabled { cursor: wait; opacity: .65; }
    .cron-note { margin-top: 11px; }
    .cron-note strong { color: #a34a28; }
    .cron-dialog { width: min(720px, calc(100% - 28px)); max-width: none; max-height: min(680px, calc(100% - 28px)); padding: 0; overflow: hidden; border: 1px solid #353a48; border-radius: 14px; background: #171a22; color: #e8eaf0; box-shadow: 0 24px 80px #11182766; }
    .cron-dialog::backdrop { background: #171a22a8; backdrop-filter: blur(3px); }
    .terminal-heading { display: flex; align-items: center; justify-content: space-between; padding: 15px 18px; border-bottom: 1px solid #303541; background: #20232d; }
    .terminal-title { display: flex; align-items: center; gap: 10px; font-size: 13px; font-weight: 700; }
    .terminal-lights { display: flex; gap: 5px; }
    .terminal-lights i { width: 8px; height: 8px; border-radius: 50%; background: #f26a32; }
    .terminal-lights i:nth-child(2) { background: #e6b84a; }
    .terminal-lights i:nth-child(3) { background: #55b87a; }
    .terminal-close { width: 30px; height: 30px; border: 1px solid #414653; border-radius: 7px; background: transparent; color: #d7d9e0; font-size: 17px; }
    .terminal-output { min-height: 240px; max-height: 54vh; margin: 0; padding: 20px; overflow: auto; color: #d9e2d4; font: 12px/1.8 ui-monospace, SFMono-Regular, Consolas, monospace; white-space: pre-wrap; overflow-wrap: anywhere; }
    .terminal-status { padding: 10px 20px; border-top: 1px solid #303541; color: #9197a5; font-size: 11px; }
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
    .policy-links { display: flex; gap: 16px; margin: 24px 2px 0; color: #858b96; font-size: 12px; }
    .policy-links a { color: inherit; text-decoration: none; }
    .policy-links a:hover { color: #dc5827; }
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
      .cron-heading { align-items: stretch; flex-direction: column; }
      .cron-controls { align-items: stretch; flex-wrap: wrap; }
      .cron-url { flex-basis: 100%; }
      .tracker-metrics { grid-template-columns: 1fr; padding: 14px; }
      .tracker-filter { align-items: stretch; flex-direction: column; padding: 14px; }
      .tracker-filter input { width: 100%; }
      .tracker-pagination { align-items: flex-start; flex-direction: column; padding: 13px 14px; }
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
    <section class="cron-card">
      <div class="cron-heading">
        <div><h2>Run scheduled follow-ups</h2><p>Checks each connected account and sends follow-ups that are due.</p></div>
        <button class="cron-run" id="run-cron" type="button" data-csrf-token="{{ csrf_token }}">Run now</button>
      </div>
      <label for="cron-url">Cron-job.org URL (GET)</label>
      <div class="cron-controls">
        <input class="cron-url" id="cron-url" type="url" readonly value="{{ cron_url }}">
        <button class="cron-copy" id="copy-cron-url" type="button">Copy URL</button>
      </div>
      <p class="cron-note"><strong>Anyone with this URL can trigger a run.</strong> Keep it private. Rotate <code>CRON_TOKEN</code> to revoke the link. Accounts are processed one at a time.</p>
    </section>
    <dialog class="cron-dialog" id="cron-dialog" aria-labelledby="terminal-title">
      <div class="terminal-heading">
        <div class="terminal-title" id="terminal-title"><span class="terminal-lights" aria-hidden="true"><i></i><i></i><i></i></span> Followupx run output</div>
        <button class="terminal-close" id="close-cron-dialog" type="button" aria-label="Close output">×</button>
      </div>
      <pre class="terminal-output" id="cron-output" aria-live="polite">Ready to run.</pre>
      <div class="terminal-status" id="cron-status">Waiting for a run.</div>
    </dialog>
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
    <section class="card tracker-card">
      <div class="card-heading">
        <div>
          <h2>Tracked email activity</h2>
          <p>Threads followed up by account, including whether the first or second follow-up was sent.</p>
        </div>
        <div class="row-actions">
          <a class="oauth-link" href="{{ url_for('tracked_emails_api', per_page=50) }}" target="_blank" rel="noopener noreferrer">Open API JSON</a>
          <button class="cron-copy" id="refresh-tracker" type="button">Refresh</button>
        </div>
      </div>
      <div class="tracker-metrics">
        <div class="tracker-metric"><strong id="total-tracked">—</strong><span>Tracked emails</span></div>
        <div class="tracker-metric"><strong id="total-first-followups">—</strong><span>First follow-ups sent</span></div>
        <div class="tracker-metric"><strong id="total-second-followups">—</strong><span>Second follow-ups sent</span></div>
      </div>
      <div class="tracker-filter">
        <label for="tracker-email-filter">Filter by email</label>
        <input id="tracker-email-filter" type="search" maxlength="254" placeholder="Search sender or recipient email">
        <span>Matches the Gmail account or recipient.</span>
      </div>
      <div class="tracker-subheading">Tracked email counts by Gmail account</div>
      <div class="table-wrap">
        <table class="tracker-table">
          <thead><tr><th>Gmail account</th><th>Emails tracked</th><th>First sent</th><th>Second sent</th><th>Active</th></tr></thead>
          <tbody id="tracker-account-rows"><tr><td colspan="5" class="empty">Loading account totals...</td></tr></tbody>
        </table>
      </div>
      <div class="tracker-subheading">Tracked threads</div>
      <div class="table-wrap">
        <table class="tracker-table">
          <thead><tr><th>Gmail account</th><th>Recipient</th><th>Subject</th><th>Follow-ups sent</th><th>First sent</th><th>Second sent</th><th>Status</th></tr></thead>
          <tbody id="tracker-email-rows"><tr><td colspan="7" class="empty">Loading tracked emails...</td></tr></tbody>
        </table>
      </div>
      <div class="tracker-pagination">
        <span id="tracker-page-label">Loading tracker...</span>
        <div class="row-actions">
          <button id="tracker-previous" type="button" disabled>Previous</button>
          <button id="tracker-next" type="button" disabled>Next</button>
        </div>
      </div>
    </section>
    <p class="footnote">Google authorization opens in your browser and returns you to this local server. Keep this app running until the connection finishes.</p>
    <nav class="policy-links" aria-label="Legal information">
      <a href="{{ url_for('privacy') }}">Privacy</a>
      <a href="{{ url_for('terms') }}">Terms of service</a>
    </nav>
  </main>
  <script>
    const runCronButton = document.getElementById("run-cron");
    const cronDialog = document.getElementById("cron-dialog");
    const cronOutput = document.getElementById("cron-output");
    const cronStatus = document.getElementById("cron-status");
    const cronUrl = document.getElementById("cron-url");

    document.getElementById("close-cron-dialog").addEventListener("click", () => {
      cronDialog.close();
    });

    document.getElementById("copy-cron-url").addEventListener("click", async () => {
      try {
        if (navigator.clipboard) {
          await navigator.clipboard.writeText(cronUrl.value);
        } else {
          cronUrl.select();
          document.execCommand("copy");
        }
        document.getElementById("copy-cron-url").textContent = "Copied";
      } catch (error) {
        cronUrl.select();
        document.getElementById("copy-cron-url").textContent = "Select and copy";
      }
    });

    runCronButton.addEventListener("click", async () => {
      cronDialog.showModal();
      cronOutput.textContent = "$ followupx scheduled run\\nStarting account checks...";
      cronStatus.textContent = "Run in progress";
      runCronButton.disabled = true;
      runCronButton.textContent = "Running...";
      try {
        const response = await fetch("{{ url_for('run_cron_now') }}", {
          method: "POST",
          headers: { "Content-Type": "application/x-www-form-urlencoded" },
          body: new URLSearchParams({ csrf_token: runCronButton.dataset.csrfToken })
        });
        let result;
        try {
          result = await response.json();
        } catch (error) {
          cronOutput.textContent = `$ completed with HTTP ${response.status}\nERROR: Server returned an invalid response.`;
          cronStatus.textContent = "Run failed";
          return;
        }
        const lines = [
          `$ completed with HTTP ${response.status}`,
          `Accounts checked: ${result.processed_accounts ?? 0}`,
          `Follow-ups sent: ${result.sent ?? 0}`,
          `Accounts with errors: ${result.failed_accounts ?? 0}`,
          ""
        ];
        for (const account of result.accounts ?? []) {
          if (account.status === "completed") {
            lines.push(`[OK]   ${account.email} — ${account.sent} sent`);
          } else {
            lines.push(`[FAIL] ${account.email} — ${account.error}`);
          }
        }
        if (result.error) {
          lines.push("", `ERROR: ${result.error}`);
        }
        cronOutput.textContent = lines.join("\\n");
        cronStatus.textContent = response.ok && !result.failed_accounts
          ? "Run finished"
          : "Run finished with errors";
      } catch (error) {
        cronOutput.textContent = `$ request failed\n${error.name}: Could not complete the run.`;
        cronStatus.textContent = "Run failed";
      } finally {
        runCronButton.disabled = false;
        runCronButton.textContent = "Run now";
      }
    });

    const trackerPageSize = 50;
    let trackerPage = 1;
    const trackerPageLabel = document.getElementById("tracker-page-label");
    const trackerPrevious = document.getElementById("tracker-previous");
    const trackerNext = document.getElementById("tracker-next");
    const trackerAccountRows = document.getElementById("tracker-account-rows");
    const trackerEmailRows = document.getElementById("tracker-email-rows");
    const trackerEmailFilter = document.getElementById("tracker-email-filter");
    let trackerRequestId = 0;
    let trackerFilterTimeout;

    function trackerCell(row, value, className) {
      const cell = document.createElement("td");
      cell.textContent = value || "—";
      if (className) {
        cell.className = className;
      }
      row.appendChild(cell);
      return cell;
    }

    function trackerEmptyRow(body, columns, message) {
      const row = document.createElement("tr");
      const cell = trackerCell(row, message, "empty");
      cell.colSpan = columns;
      body.replaceChildren(row);
    }

    async function loadTrackerPage(page) {
      const requestId = ++trackerRequestId;
      const params = new URLSearchParams({
        page: String(page),
        per_page: String(trackerPageSize)
      });
      const emailFilter = trackerEmailFilter.value.trim();
      if (emailFilter) {
        params.set("email", emailFilter);
      }
      trackerPageLabel.textContent = "Loading tracker...";
      document.getElementById("refresh-tracker").disabled = true;
      try {
        const response = await fetch(
          `{{ url_for('tracked_emails_api') }}?${params}`
        );
        const report = await response.json();
        if (!response.ok) {
          throw new Error(report.error || `Request failed (${response.status}).`);
        }
        if (requestId !== trackerRequestId) {
          return;
        }

        trackerPage = report.page;
        document.getElementById("total-tracked").textContent =
          report.total_tracked;
        document.getElementById("total-first-followups").textContent =
          report.totals.first_followups_sent;
        document.getElementById("total-second-followups").textContent =
          report.totals.second_followups_sent;

        trackerAccountRows.replaceChildren();
        if (!report.accounts.length) {
          trackerEmptyRow(trackerAccountRows, 5, "No Gmail accounts are configured.");
        } else {
          for (const account of report.accounts) {
            const row = document.createElement("tr");
            trackerCell(row, account.account, "email");
            trackerCell(row, account.tracked_emails);
            trackerCell(row, account.first_followups_sent);
            trackerCell(row, account.second_followups_sent);
            trackerCell(row, account.active);
            trackerAccountRows.appendChild(row);
          }
        }

        trackerEmailRows.replaceChildren();
        if (!report.emails.length) {
          trackerEmptyRow(trackerEmailRows, 7, "No tracked emails found.");
        } else {
          for (const email of report.emails) {
            const row = document.createElement("tr");
            trackerCell(row, email.account, "email");
            trackerCell(row, email.recipient);
            trackerCell(row, email.subject, "tracker-subject");
            const followupsCell = document.createElement("td");
            const badges = document.createElement("div");
            badges.className = "followup-badges";
            if (email.first_followup_sent) {
              const badge = document.createElement("span");
              badge.className = "followup-badge first";
              badge.textContent = "First sent";
              badges.appendChild(badge);
            }
            if (email.second_followup_sent) {
              const badge = document.createElement("span");
              badge.className = "followup-badge second";
              badge.textContent = "Second sent";
              badges.appendChild(badge);
            }
            if (!email.first_followup_sent && !email.second_followup_sent) {
              const badge = document.createElement("span");
              badge.className = "followup-badge pending";
              badge.textContent = "Not sent";
              badges.appendChild(badge);
            }
            followupsCell.appendChild(badges);
            row.appendChild(followupsCell);
            trackerCell(row, email.first_followup_sent_at);
            trackerCell(row, email.second_followup_sent_at);
            trackerCell(row, email.status);
            trackerEmailRows.appendChild(row);
          }
        }

        const firstItem = report.total_tracked
          ? (report.page - 1) * report.per_page + 1
          : 0;
        const lastItem = Math.min(
          report.page * report.per_page,
          report.total_tracked
        );
        trackerPageLabel.textContent =
          `Showing ${firstItem}–${lastItem} of ${report.total_tracked} tracked emails · Page ${report.page} of ${report.total_pages}` +
          (report.email_filter ? ` · Filter: ${report.email_filter}` : "");
        trackerPrevious.disabled = report.page <= 1;
        trackerNext.disabled = report.page >= report.total_pages;
      } catch (error) {
        if (requestId !== trackerRequestId) {
          return;
        }
        trackerPageLabel.textContent = error.message;
        trackerEmptyRow(
          trackerAccountRows,
          5,
          "Unable to load Gmail account totals."
        );
        trackerEmptyRow(
          trackerEmailRows,
          7,
          "Unable to load tracked emails."
        );
      } finally {
        if (requestId === trackerRequestId) {
          document.getElementById("refresh-tracker").disabled = false;
        }
      }
    }

    document.getElementById("refresh-tracker").addEventListener("click", () => {
      loadTrackerPage(trackerPage);
    });
    trackerPrevious.addEventListener("click", () => {
      loadTrackerPage(trackerPage - 1);
    });
    trackerNext.addEventListener("click", () => {
      loadTrackerPage(trackerPage + 1);
    });
    trackerEmailFilter.addEventListener("input", () => {
      clearTimeout(trackerFilterTimeout);
      trackerFilterTimeout = setTimeout(() => loadTrackerPage(1), 250);
    });
    loadTrackerPage(1);
  </script>
</body>
</html>
"""

POLICY_PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{{ title }} | Followupx</title>
  <style>
    :root { color-scheme: light; font-family: Inter, "Segoe UI", sans-serif; color: #252831; background: #f6f7f9; }
    * { box-sizing: border-box; }
    body { min-height: 100vh; margin: 0; background: #f6f7f9; }
    .topbar { height: 72px; display: flex; align-items: center; justify-content: space-between; padding: 0 max(24px, calc((100% - 900px) / 2)); border-bottom: 1px solid #eceef1; background: #fff; }
    .brand { display: flex; align-items: center; gap: 10px; color: #252831; font-size: 16px; font-weight: 750; letter-spacing: -.04em; text-decoration: none; }
    .brand-mark { width: 32px; height: 32px; display: grid; place-items: center; border-radius: 10px; background: #f26a32; color: #fff; font-size: 17px; }
    .policy-nav, .policy-footer { display: flex; gap: 18px; color: #858b96; font-size: 12px; }
    .policy-nav a, .policy-footer a { color: inherit; text-decoration: none; }
    .policy-nav a:hover, .policy-footer a:hover { color: #dc5827; }
    .page { width: min(900px, calc(100% - 40px)); margin: 42px auto 70px; }
    .eyebrow { margin: 0 0 8px; color: #e66532; font-size: 11px; font-weight: 750; letter-spacing: .13em; text-transform: uppercase; }
    h1 { margin: 0; font-size: clamp(30px, 4vw, 40px); letter-spacing: -.05em; }
    .intro { max-width: 700px; margin: 10px 0 28px; color: #777d88; font-size: 14px; line-height: 1.7; }
    .notice { margin-bottom: 24px; padding: 14px 17px; border: 1px solid #f1d2b7; border-radius: 10px; background: #fff9f3; color: #7d4725; font-size: 13px; font-weight: 650; }
    .policy-content { padding: clamp(22px, 5vw, 38px); border: 1px solid #e8eaee; border-radius: 15px; background: #fff; box-shadow: 0 8px 24px #232b3810; }
    .policy-content section + section { margin-top: 26px; padding-top: 24px; border-top: 1px solid #eceef1; }
    h2 { margin: 0 0 9px; font-size: 16px; letter-spacing: -.02em; }
    .policy-content p { margin: 0; color: #626875; font-size: 13px; line-height: 1.75; }
    .policy-content p + p { margin-top: 10px; }
    .policy-footer { margin-top: 24px; }
    @media (max-width: 600px) {
      .topbar { height: 62px; padding: 0 18px; }
      .topbar .team-label { display: none; }
      .page { width: calc(100% - 28px); margin-top: 28px; }
      .policy-nav { gap: 12px; }
    }
  </style>
</head>
<body>
  <header class="topbar">
    <a class="brand" href="{{ url_for('index') }}"><span class="brand-mark">F</span> Followupx</a>
    <nav class="policy-nav" aria-label="Legal information">
      <a href="{{ url_for('privacy') }}">Privacy</a>
      <a href="{{ url_for('terms') }}">Terms</a>
    </nav>
  </header>
  <main class="page">
    <p class="eyebrow">Internal team workspace · Last updated December 2, 2026</p>
    <h1>{{ title }}</h1>
    <p class="intro">{{ intro }}</p>
    <div class="notice">Internal use only. Followupx is an internal system for authorized team members, not a public or consumer service.</div>
    <article class="policy-content">
      {% for section in sections %}
      <section>
        <h2>{{ section.heading }}</h2>
        {% for paragraph in section.paragraphs %}<p>{{ paragraph }}</p>{% endfor %}
      </section>
      {% endfor %}
    </article>
    <nav class="policy-footer" aria-label="Legal information">
      <a href="{{ url_for('privacy') }}">Privacy</a>
      <a href="{{ url_for('terms') }}">Terms of service</a>
      <a href="{{ url_for('index') }}">Back to Followupx</a>
    </nav>
  </main>
</body>
</html>
"""

PRIVACY_SECTIONS = [
    {
        "heading": "Information the app handles",
        "paragraphs": [
            "Followupx is an internal tool for tracking and sending follow-ups to proposal emails that your team has already sent. When an authorized Gmail account is connected, the app reads sent messages and their threads to identify proposals, classify them, check for replies or bounces, and decide whether a scheduled follow-up is due. It may read message content for classification and reply detection, and uses the sender account, recipient, subject, thread identifier, dates, and follow-up status to operate the tracker.",
            "The app also handles connected Google account email addresses, Google authorization tokens, and the shared dashboard session. If Google Sheets tracking is configured, tracker data is read from and written to the configured sheet.",
        ],
    },
    {
        "heading": "How information is used",
        "paragraphs": [
            "Information is used only to operate the internal follow-up workflow: find proposal threads, apply the configured schedule and message templates, stop when a reply or bounce is detected, and show tracker activity to dashboard users. The app does not compose or send initial proposals.",
            "Follow-up records may include the account, recipient, subject, dates, classification, stage, status, and operational notes. The dashboard uses a shared password; it does not provide public registration or individual public accounts.",
        ],
    },
    {
        "heading": "Storage and service providers",
        "paragraphs": [
            "Depending on deployment, tracker and dashboard data may be stored in local files or SQLite, a configured Google Sheet, or PostgreSQL. In hosted PostgreSQL mode, Google token data is encrypted by the app before it is stored. In local mode, Google tokens are stored in the local tokens folder; protect access to the computer and project files.",
            "Google APIs are used for Gmail authorization and the permitted Gmail or, when configured, Google Sheets operations. The hosting and database providers configured by the internal operator may process data to provide the app. Followupx does not sell personal information or use it for advertising.",
        ],
    },
    {
        "heading": "Retention and your choices",
        "paragraphs": [
            "Tracker records and connected-account records remain in their configured storage until an authorized operator removes or manages them. Removing an account from the dashboard does not itself delete its Google token or tracker records. Ask the internal administrator about access or deletion of records.",
            "You can revoke Google access through your Google Account security settings or ask the internal administrator to disconnect an account. Revoking access may stop the workflow but does not automatically erase existing tracker data.",
        ],
    },
    {
        "heading": "Access and questions",
        "paragraphs": [
            "Use is restricted to people authorized by the organization. Do not share the dashboard password, Google authorization links, or private cron URL. For questions about this notice, data access, or deletion, contact the internal Followupx administrator. This notice supplements, and does not replace, applicable organizational policies or legal notices.",
        ],
    },
]

TERMS_SECTIONS = [
    {
        "heading": "Internal access only",
        "paragraphs": [
            "Followupx is provided solely for authorized members of the organization’s internal team. It is not open to the public, does not offer public sign-up, and may not be used by anyone without permission from the internal administrator.",
            "Keep shared credentials, Google authorization links, and the cron trigger URL confidential. The shared dashboard password grants access to the team workspace and its connected accounts and tracker data.",
        ],
    },
    {
        "heading": "Permitted use and Google access",
        "paragraphs": [
            "Use the app only for approved business follow-up work and in accordance with organizational policies. Connect only Google accounts you are authorized to use, and grant the requested Google permissions only when approved.",
            "The app scans sent proposal threads, checks for replies or bounces, and can send up to two scheduled follow-up replies using the configured workflow. It does not send initial proposal emails. Before enabling or triggering processing, make sure the connected account, recipients, schedule, and message templates are appropriate.",
        ],
    },
    {
        "heading": "Your responsibilities",
        "paragraphs": [
            "You are responsible for using the tool lawfully, protecting account access, and ensuring that messages sent from an account are authorized and appropriate. Do not attempt to access another person’s account or data, bypass access controls, or use the app for unsolicited or unrelated messaging.",
            "Automated classification and scheduling may not be perfect. Review the workflow and tracker, and report incorrect processing or suspected unauthorized access to the internal administrator.",
        ],
    },
    {
        "heading": "Availability and access changes",
        "paragraphs": [
            "The app is provided for internal operational convenience and is not guaranteed to be uninterrupted, error-free, or to deliver every message. Email delivery and Google account availability may depend on Google and other external services.",
            "The organization may change, suspend, or remove access to the app. These terms do not replace employment, information-security, or acceptable-use policies; those policies continue to apply.",
        ],
    },
    {
        "heading": "Questions",
        "paragraphs": [
            "Contact the internal Followupx administrator with questions about these terms or to report a problem.",
        ],
    },
]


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


def _consume_oauth_flow(database, state):
    with storage.transaction(database) as connection:
        flow = storage.execute(
            connection,
            """DELETE FROM oauth_flows
               WHERE state = ? AND created_at >= ?
               RETURNING email, redirect_uri, code_verifier, created_at, client_type""",
            (state, time.time() - OAUTH_FLOW_TTL_SECONDS),
        ).fetchone()
    return dict(flow) if flow else None


def _initialize_database(database):
    storage.initialize(database, followup.ACCOUNTS)


def _is_valid_account_email(email):
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email or ""))


def _build_tracking_report(rows, configured_accounts):
    summaries = {
        account["email"].strip().lower(): {
            "account": account["email"].strip().lower(),
            "tracked_emails": 0,
            "first_followups_sent": 0,
            "second_followups_sent": 0,
            "active": 0,
        }
        for account in configured_accounts
    }
    emails = []
    for row in rows:
        account = row.get("account", "").strip().lower() or "unassigned"
        summary = summaries.setdefault(
            account,
            {
                "account": account,
                "tracked_emails": 0,
                "first_followups_sent": 0,
                "second_followups_sent": 0,
                "active": 0,
            },
        )
        stage = int(row.get("stage") or "0")
        first_sent_at = row.get("followup_1_sent_at", "")
        second_sent_at = row.get("followup_2_sent_at", "")
        first_sent = stage >= 1 or bool(first_sent_at)
        second_sent = stage >= 2 or bool(second_sent_at)
        status = row.get("status", "")

        summary["tracked_emails"] += 1
        summary["first_followups_sent"] += int(first_sent)
        summary["second_followups_sent"] += int(second_sent)
        summary["active"] += int(status == "active")
        emails.append(
            {
                "account": account,
                "recipient": row.get("recipient", ""),
                "subject": row.get("subject", ""),
                "lead_type": row.get("lead_type", ""),
                "status": status,
                "stage": stage,
                "first_followup_sent": first_sent,
                "second_followup_sent": second_sent,
                "first_followup_sent_at": first_sent_at,
                "second_followup_sent_at": second_sent_at,
                "first_sent_at": row.get("first_sent_at", ""),
            }
        )

    emails.sort(key=lambda email: email["first_sent_at"], reverse=True)
    accounts = sorted(summaries.values(), key=lambda account: account["account"])
    return {
        "total_tracked": len(emails),
        "totals": {
            "first_followups_sent": sum(
                account["first_followups_sent"] for account in accounts
            ),
            "second_followups_sent": sum(
                account["second_followups_sent"] for account in accounts
            ),
        },
        "accounts": accounts,
        "emails": emails,
    }


def create_app(config=None):
    """Create the shared dashboard; secrets must be supplied by the environment."""
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("SESSION_SECRET"),
        APP_PASSWORD=os.environ.get("APP_PASSWORD"),
        CRON_TOKEN=os.environ.get("CRON_TOKEN"),
        DATABASE=os.environ.get("DATABASE_URL")
        or os.environ.get("WEB_DATABASE", "followupx.sqlite3"),
        GOOGLE_OAUTH_CLIENT_ID=os.environ.get("GOOGLE_OAUTH_CLIENT_ID"),
        GOOGLE_OAUTH_CLIENT_SECRET=os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET"),
        PUBLIC_BASE_URL=os.environ.get("PUBLIC_BASE_URL", "").rstrip("/"),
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
    if (
        os.environ.get("DATABASE_URL")
        and not (config and "DATABASE" in config)
        and not storage.is_postgres(database)
    ):
        raise RuntimeError("DATABASE_URL must be a PostgreSQL connection URL.")
    if storage.is_postgres(database):
        storage.validate_token_key()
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
        with storage.transaction(database) as connection:
            return [
                {"email": row["email"], "added_at": row["added_at"]}
                for row in storage.execute(
                    connection,
                    "SELECT email, added_at FROM accounts ORDER BY email"
                ).fetchall()
            ]

    def uses_sheets():
        return (
            not storage.is_postgres(database)
            and os.path.exists(followup.SHEET_CONFIG_FILE)
        )

    def load_tracker_rows():
        if not uses_sheets():
            return followup.load_csv_rows()

        accounts = current_accounts()
        for account in accounts:
            try:
                _, sheets_service, _ = followup.get_existing_service(
                    account["email"], use_sheets=True
                )
            except followup.AuthorizationRequired:
                continue
            spreadsheet_id, _ = followup.get_spreadsheet(
                sheets_service, create=False
            )
            return followup.load_rows(sheets_service, spreadsheet_id)

        if not accounts:
            return []
        raise followup.AuthorizationRequired(
            "A connected account with Sheets access is required to read the tracker."
        )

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
        return render_template_string(HOME_PAGE, authenticated=authenticated())

    @app.get("/privacy")
    def privacy():
        return render_template_string(
            POLICY_PAGE,
            title="Privacy",
            intro=(
                "This notice explains how Followupx handles information while "
                "supporting the team’s Gmail proposal follow-up workflow."
            ),
            sections=PRIVACY_SECTIONS,
        )

    @app.get("/terms")
    def terms():
        return render_template_string(
            POLICY_PAGE,
            title="Terms of service",
            intro=(
                "These terms govern authorized use of Followupx as an internal "
                "tool for managing proposal email follow-ups."
            ),
            sections=TERMS_SECTIONS,
        )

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
        use_sheets = uses_sheets()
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
            cron_url=url_for(
                "cron_link", token=app.config["CRON_TOKEN"], _external=True
            ),
            notice=notice,
            notice_error=notice_error,
        )

    @app.get("/api/tracked-emails")
    def tracked_emails_api():
        if not authenticated():
            abort(401, description="Sign in to view tracked email data.")
        try:
            page = int(request.args.get("page", "1"))
            per_page = int(request.args.get("per_page", "50"))
        except ValueError:
            abort(400, description="Page and per_page must be integers.")
        if page < 1 or per_page < 1 or per_page > 100:
            abort(400, description="Page must be positive and per_page must be 1-100.")
        email_filter = request.args.get("email", "").strip()
        if len(email_filter) > 254:
            abort(400, description="Email filter must be 254 characters or fewer.")

        try:
            tracker_rows = load_tracker_rows()
            configured_accounts = current_accounts()
            if email_filter:
                search = email_filter.casefold()
                tracker_rows = [
                    row
                    for row in tracker_rows
                    if (
                        search in str(row.get("account", "") or "").casefold()
                        or search
                        in str(row.get("recipient", "") or "").casefold()
                    )
                ]
                configured_accounts = [
                    account
                    for account in configured_accounts
                    if search in account["email"].casefold()
                ]
            report = _build_tracking_report(tracker_rows, configured_accounts)
        except followup.AuthorizationRequired:
            return {
                "error": (
                    "Connect an account with Google Sheets access to load tracker data."
                )
            }, 503
        except Exception as error:
            app.logger.error(
                "Could not load tracked email data (%s).", type(error).__name__
            )
            return {"error": "Tracked email data is currently unavailable."}, 503

        total_pages = max(
            1, (report["total_tracked"] + per_page - 1) // per_page
        )
        if page > total_pages:
            abort(400, description="Page is beyond the available tracker results.")
        start = (page - 1) * per_page
        report["emails"] = report["emails"][start : start + per_page]
        report["page"] = page
        report["per_page"] = per_page
        report["total_pages"] = total_pages
        report["email_filter"] = email_filter
        return report

    @app.post("/accounts")
    def add_account():
        if not authenticated():
            return redirect(url_for("login"))
        check_csrf()
        email = request.form.get("email", "").strip().lower()
        if not _is_valid_account_email(email):
            abort(400, description="Enter a valid Google account email address.")
        with storage.transaction(database) as connection:
            storage.execute(
                connection,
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
        host = request.host.lower()
        is_local = host in ("localhost:8000", "127.0.0.1:8000")
        client_type = "desktop" if is_local else "web"

        use_sheets = uses_sheets()
        scopes = followup.GMAIL_SCOPES + (
            [followup.SHEETS_SCOPE] if use_sheets else []
        )
        if is_local:
            if not os.path.isfile(followup.CREDENTIALS_FILE):
                session["oauth_notice"] = (
                    "Google OAuth credentials.json was not found on this computer."
                )
                session["oauth_notice_error"] = True
                return redirect(url_for("dashboard"))
            redirect_uri = f"http://{host}/oauth/callback"
            from google_auth_oauthlib.flow import InstalledAppFlow

            flow = InstalledAppFlow.from_client_secrets_file(
                followup.CREDENTIALS_FILE,
                scopes,
                autogenerate_code_verifier=True,
            )
        else:
            try:
                client_config = _web_oauth_client_config(app.config)
            except RuntimeError:
                app.logger.error("Hosted Google OAuth has an invalid PUBLIC_BASE_URL.")
                client_config = None
            if client_config is None:
                session["oauth_notice"] = (
                    "Online Google sign-in is not configured. Set the Web OAuth "
                    "client ID, client secret, and PUBLIC_BASE_URL in the host settings."
                )
                session["oauth_notice_error"] = True
                return redirect(url_for("dashboard"))

            public_base_url = app.config["PUBLIC_BASE_URL"].rstrip("/")
            public_host = urlsplit(public_base_url).netloc.lower()
            if host != public_host:
                session["oauth_notice"] = (
                    f"Open the dashboard at {public_base_url} before connecting Google."
                )
                session["oauth_notice_error"] = True
                return redirect(url_for("dashboard"))

            redirect_uri = f"{public_base_url}/oauth/callback"
            from google_auth_oauthlib.flow import Flow

            flow = Flow.from_client_config(
                client_config,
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
        with storage.transaction(database) as connection:
            storage.execute(
                connection,
                "DELETE FROM oauth_flows WHERE created_at < ?",
                (time.time() - OAUTH_FLOW_TTL_SECONDS,),
            )
            storage.execute(
                connection,
                """INSERT INTO oauth_flows
                   (state, email, redirect_uri, code_verifier, created_at, client_type)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    state,
                    email,
                    redirect_uri,
                    flow.code_verifier,
                    time.time(),
                    client_type,
                ),
            )
        session["oauth_pending"] = {
            "email": email,
            "redirect_uri": redirect_uri,
            "state": state,
            "client_type": client_type,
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
            or oauth_flow["client_type"] != pending.get("client_type", "desktop")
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
            from googleapiclient.discovery import build

            use_sheets = uses_sheets()
            scopes = followup.GMAIL_SCOPES + (
                [followup.SHEETS_SCOPE] if use_sheets else []
            )
            if oauth_flow["client_type"] == "web":
                client_config = _web_oauth_client_config(app.config)
                if client_config is None:
                    raise RuntimeError(
                        "Hosted Google OAuth is missing its Web client configuration."
                    )
                from google_auth_oauthlib.flow import Flow

                flow = Flow.from_client_config(
                    client_config,
                    scopes,
                    state=pending["state"],
                    code_verifier=oauth_flow["code_verifier"],
                    autogenerate_code_verifier=False,
                )
            else:
                from google_auth_oauthlib.flow import InstalledAppFlow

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

            followup.save_token_json(email, credentials.to_json())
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
                "Google authorization failed. Check the configured OAuth client "
                "and authorized redirect URI, then try again."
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
        with storage.transaction(database) as connection:
            storage.execute(
                connection, "DELETE FROM accounts WHERE email = ?", (email,)
            )
        return redirect(url_for("dashboard"))

    @app.post("/logout")
    def logout():
        if not authenticated():
            return redirect(url_for("login"))
        check_csrf()
        session.clear()
        return redirect(url_for("login"))

    def run_scheduled_processing(include_account_details=True):
        if not cron_lock.acquire(blocking=False):
            return {"error": "A scheduled run is already in progress."}, 409

        lock_owner = secrets.token_urlsafe(24)
        try:
            now = time.time()
            with storage.transaction(database) as connection:
                claimed = storage.execute(
                    connection,
                    """INSERT INTO cron_runs (id, owner, started_at)
                       VALUES (1, ?, ?)
                       ON CONFLICT (id) DO UPDATE SET
                           owner = excluded.owner,
                           started_at = excluded.started_at
                       WHERE cron_runs.started_at < ?
                       RETURNING owner""",
                    (lock_owner, now, now - 6 * 60 * 60),
                ).fetchone()
                if claimed is None:
                    cron_lock.release()
                    return {
                        "error": "A scheduled run is already in progress."
                    }, 409
        except Exception as error:
            cron_lock.release()
            app.logger.error(
                "Could not start scheduled processing (%s).",
                type(error).__name__,
            )
            return {"error": "Could not start the scheduled run."}, 503

        sent = 0
        failed = 0
        account_results = []
        try:
            accounts = current_accounts()
            use_sheets = uses_sheets()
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
                    account_sent = followup.process_account(
                        email, rows, False, service, me, quiet=True
                    )
                    sent += account_sent
                    if use_sheets:
                        followup.save_rows(sheets_service, spreadsheet_id, rows)
                    else:
                        followup.save_csv_rows(rows)
                    account_results.append(
                        {"email": email, "status": "completed", "sent": account_sent}
                    )
                except Exception as error:
                    failed += 1
                    account_results.append(
                        {
                            "email": email,
                            "status": "failed",
                            "error": type(error).__name__,
                        }
                    )
                    app.logger.error(
                        "Scheduled processing failed for an account (%s).",
                        type(error).__name__,
                    )
        except Exception as error:
            app.logger.error(
                "Scheduled processing stopped (%s).", type(error).__name__
            )
            return {"error": "Scheduled processing failed."}, 503
        finally:
            try:
                with storage.transaction(database) as connection:
                    storage.execute(
                        connection,
                        "DELETE FROM cron_runs WHERE id = 1 AND owner = ?",
                        (lock_owner,),
                    )
            except Exception as error:
                app.logger.error(
                    "Could not clear the scheduled-run lock (%s).",
                    type(error).__name__,
                )
            finally:
                cron_lock.release()
        result = {
            "sent": sent,
            "failed_accounts": failed,
            "processed_accounts": len(account_results),
        }
        if include_account_details:
            result["accounts"] = account_results
        return result, (207 if failed else 200)

    @app.post("/cron")
    def cron():
        authorization = request.headers.get("Authorization", "")
        supplied = authorization[7:] if authorization.startswith("Bearer ") else ""
        if not _constant_time_equal(app.config["CRON_TOKEN"], supplied):
            abort(401, description="Unauthorized.")
        return run_scheduled_processing()

    @app.get("/cron")
    def cron_link():
        supplied = request.args.get("token", "")
        if not _constant_time_equal(app.config["CRON_TOKEN"], supplied):
            abort(401, description="Unauthorized.")
        return run_scheduled_processing(include_account_details=False)

    @app.post("/cron/run-now")
    def run_cron_now():
        if not authenticated():
            abort(401, description="Sign in to run scheduled processing.")
        check_csrf()
        return run_scheduled_processing()

    @app.errorhandler(400)
    @app.errorhandler(401)
    @app.errorhandler(409)
    @app.errorhandler(503)
    def safe_error(error):
        return {"error": error.description}, error.code

    return app


if __name__ == "__main__":
    create_app().run()
