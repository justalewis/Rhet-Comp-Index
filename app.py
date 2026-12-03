"""app.py — Pinakes Flask application factory.

Wires Blueprints from blueprints/, shared helpers from web_helpers.py,
and the cross-cutting concerns: Sentry init, rate-limiter init, gzip
compression, Jinja filters, security headers, www-redirect, error
handlers, and DB warmup at startup.

The module-level `app = create_app()` instance exists for gunicorn's
`app:app` import path. Tests can call create_app() directly if they
need an isolated instance.

Module-resident helpers (kept here on purpose — tests reach into these
via `app.X` patterns):
    _run_background_fetch       (test_routes_export, test_auth, test_rate_limit)
    _get_sidebar / _build_sidebar / _sidebar_cache / _sidebar_ts
                                (conftest invalidates the cache)

Cross-module re-exports for `app.X` access from tests:
    _safe_int, _safe_float, _bibtex_key, _to_bibtex, _to_ris,
    format_period
"""

from __future__ import annotations

import logging
import mimetypes
import os
import threading
import time

# Load local .env before any module imports that might read env vars at
# import time. On Fly the env vars come from `fly secrets set` and there
# is no .env file, so this is a no-op in production.
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # python-dotenv is optional; without it, set vars in the shell.

from flask import Flask, redirect, request
from flask_compress import Compress

from monitoring import init_sentry
from rate_limit import limiter
from auth import admin_token_configured
from surnames import surname

from db import (
    init_db, get_articles, get_article_counts, get_total_count,
    get_all_tags, get_new_article_count,
)
from db import backfill_oa_status as _backfill_oa

# Re-exports for tests that use `app.X` patterns:
from web_helpers import (  # noqa: F401
    _safe_int, _safe_float,
    _bibtex_key, _to_bibtex, _to_ris,
    format_period, display_date, redact_authors,
    cache_response,
    inject_globals,
    register_error_handlers,
    not_found, server_error, rate_limit_exceeded,
    set_security_headers, redirect_www, block_denied_ips,
    require_cloudflare_origin,
    shed_expensive_load, release_expensive_slot,
)

log = logging.getLogger(__name__)


# Serializes the background fetch so overlapping triggers (the daily cron plus a
# manual "Refresh all sources", or two clicks) don't run two writer threads
# against the same SQLite file — that contention surfaced as "database is
# locked" in the scraper's per-article upserts. The /fetch endpoint checks this
# before spawning a thread; _run_background_fetch holds it for the run.
_fetch_lock = threading.Lock()


# ── Sidebar cache (process-wide, mutated by tests' conftest) ────────────────

_sidebar_cache = None
_sidebar_ts = 0.0
_SIDEBAR_TTL = 300  # seconds


def _get_sidebar():
    """Return cached sidebar data, rebuilding at most every 5 minutes.
    Cache state lives here in app.py so conftest can invalidate it via
    `_app_module._sidebar_cache = None` between tests."""
    global _sidebar_cache, _sidebar_ts
    if _sidebar_cache is None or time.time() - _sidebar_ts > _SIDEBAR_TTL:
        from web_helpers import build_sidebar
        _sidebar_cache = build_sidebar()
        _sidebar_ts = time.time()
    return _sidebar_cache


# ── Background-fetch worker (called by /fetch admin route) ──────────────────

def _run_background_fetch(deep=False):
    """Background-thread target for /fetch. Module-level so tests can patch
    it directly rather than mocking threading.Thread (which would also
    intercept Flask-Limiter's internal Timer use).

    deep=False (default, daily cron + "Refresh all sources"): incremental
    CrossRef fetch from each journal's last-fetch date, plus RSS/OAI and
    scraper passes.

    deep=True ("Deep refresh" button / {"deep": true} body): full corpus
    revalidation via deep_refresh.deep_refresh() — audits CrossRef coverage
    per journal, walks every full catalog, inserts missing articles, fills
    missing metadata on existing rows, then re-runs RSS/OAI and scrapers.
    Takes tens of minutes; safe to re-run (insert-or-ignore + fill-only).

    Guarded by _fetch_lock: if a fetch is already running, this trigger is a
    no-op rather than a second concurrent writer thread."""
    if not _fetch_lock.acquire(blocking=False):
        log.warning("Background fetch skipped — another fetch is already running.")
        return
    try:
        if deep:
            from deep_refresh import deep_refresh as run_deep
            run_deep()
            return

        from db import backfill_oa_status
        backfill_oa_status()

        from fetcher     import fetch_all as crossref_fetch
        from rss_fetcher import fetch_all as rss_fetch
        from scraper     import fetch_all as scrape_fetch
        crossref_fetch(incremental=True)
        rss_fetch()
        scrape_fetch()
    except Exception as e:
        log.error("Background fetch error: %s", e)
    finally:
        _fetch_lock.release()


# ── WAC dashboard data bootstrap ────────────────────────────────────────────

def _ensure_wac_data():
    """Populate wac_works/wac_authors from the committed slim CrossRef dump if
    they are empty. Prod-only (Fly): the DB is on a persistent volume that the
    deploy doesn't overwrite, so the first boot after this feature ships finds
    empty tables. Local dev and tests run `python ingest_wac.py` instead, so
    they are skipped here. Non-fatal: a failure just leaves /wac empty."""
    if not os.environ.get("FLY_APP_NAME"):
        return
    try:
        from db import get_conn
        with get_conn() as conn:
            if conn.execute("SELECT COUNT(*) FROM wac_works").fetchone()[0]:
                return  # already populated on this volume
        dump = os.path.join(os.path.dirname(__file__), "data", "wac_crossref_dump.jsonl")
        if not os.path.exists(dump):
            log.warning("WAC dump not found at %s; /wac will be empty.", dump)
            return
        from ingest_wac import ingest
        works, people = ingest(dump)
        log.info("WAC dashboard populated on startup: %d works, %d author-rows.", works, people)
    except Exception as e:  # noqa: BLE001 — never block app startup on this
        log.warning("WAC startup ingest skipped (non-fatal): %s", e)


# ── Factory ─────────────────────────────────────────────────────────────────

# Flask serves /static through Werkzeug, which types files with the stdlib
# `mimetypes` module. On Windows that module seeds itself from the registry,
# where .woff2 is frequently absent, so the self-hosted Alexandrian faces
# would go out as application/octet-stream. Browsers sniff woff2 regardless,
# but the Clearinghouse box sits behind IIS/ARR and an explicit type is one
# less thing for a proxy to second-guess.
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("image/svg+xml", ".svg")


def create_app() -> Flask:
    """Build and configure the Flask app. Imported once at module load."""
    init_sentry("web")

    flask_app = Flask(__name__)
    # Behind Fly.io's TLS-terminating proxy, honor X-Forwarded-Proto/Host so
    # request-built absolute URLs come out https://. This matters for the
    # emailed verification links, and is REQUIRED for the ORCID OAuth
    # redirect_uri — ORCID rejects an http:// callback that doesn't match the
    # registered https:// URI. It only covers Fly: Waitress strips those
    # headers before they get here, so on the Clearinghouse box those URLs
    # come from PINAKES_SITE_URL instead (web_helpers.public_url_for).
    # x_for is left at Werkzeug's default
    # of 1, so remote_addr is rewritten from the last X-Forwarded-For entry
    # when one arrives; nothing should treat remote_addr as the visitor.
    # rate_limit.resolve_client_ip reads the forwarding headers itself and the
    # original socket peer that ProxyFix saves.
    from werkzeug.middleware.proxy_fix import ProxyFix
    flask_app.wsgi_app = ProxyFix(flask_app.wsgi_app, x_proto=1, x_host=1)
    Compress(flask_app)
    limiter.init_app(flask_app)

    # Initialise DB at app construction so gunicorn workers find the schema.
    init_db()

    # Populate the WAC publisher-dashboard tables on first prod boot. The DB
    # lives on a Fly volume that git never touches, so the v13 migration creates
    # wac_works/wac_authors but not their rows. Ingest once from the committed
    # slim CrossRef dump when empty. Gated to Fly so local dev and tests (which
    # populate via `python ingest_wac.py`) are unaffected.
    _ensure_wac_data()

    # SECRET_KEY: signs the Datastories session cookie (and any future signed
    # cookies). Must be stable across worker processes for a multi-worker
    # deployment, hence env-var-or-fail-fast in production. Local dev gets
    # a per-process random key — that means a local restart logs everyone
    # out, which is the right behaviour for development.
    secret = os.environ.get("PINAKES_SECRET_KEY")
    if not secret:
        if os.environ.get("FLY_APP_NAME"):
            raise RuntimeError(
                "PINAKES_SECRET_KEY must be set in production. "
                "Generate with: python -c 'import secrets; print(secrets.token_urlsafe(48))'"
            )
        import secrets as _secrets
        secret = _secrets.token_urlsafe(48)
        log.warning(
            "PINAKES_SECRET_KEY not set; using a per-process random key. "
            "Sessions will not survive a restart. This is fine for local dev."
        )
    flask_app.config["SECRET_KEY"] = secret

    # Surface a missing admin token at startup. Read endpoints continue to
    # work; mutating endpoints will reject all requests with 503 until set.
    if not admin_token_configured():
        log.critical(
            "PINAKES_ADMIN_TOKEN is not set; mutating endpoints will reject all requests"
        )

    # Surface a missing Datastories password at startup. The Datastories
    # blueprint is always registered (the landing page is public), but the
    # tools/API will return 503 until the password is configured.
    from auth_datastories import password_configured
    if not password_configured():
        log.warning(
            "PINAKES_DATASTORIES_PASSWORD is not set; Datastories tools will be inaccessible "
            "(landing page still renders)."
        )

    # Tag articles from known gold-OA journals (fast, no API calls).
    _oa_result = _backfill_oa()
    if _oa_result["tagged"] > 0:
        log.info("OA backfill: tagged %d articles as gold OA", _oa_result["tagged"])

    # Pre-warm the SQLite page cache so the first HTTP request isn't slow.
    try:
        _t0 = time.time()
        get_articles(limit=50, offset=0)
        get_total_count()
        get_article_counts()
        get_all_tags()
        get_new_article_count(days=7, back_catalog=False)
        log.info("DB page cache warmed in %.2f s", time.time() - _t0)
    except Exception as _e:
        log.warning("DB warmup failed (non-fatal): %s", _e)

    # Jinja filters
    flask_app.jinja_env.filters["format_period"] = format_period
    flask_app.jinja_env.filters["display_date"]  = display_date
    flask_app.jinja_env.filters["redact_authors"] = redact_authors
    flask_app.jinja_env.filters["surname"]        = surname

    # Context
    flask_app.context_processor(inject_globals)

    # Middleware. block_denied_ips runs first so denied networks are 403'd
    # before any routing, rate-limiting, or DB work (incident 2026-06-20).
    # require_cloudflare_origin (off unless PINAKES_CLOUDFLARE_ONLY is set)
    # then rejects public direct-to-origin traffic that bypasses Cloudflare.
    # shed_expensive_load then caps concurrency on the expensive read endpoints
    # so an IP-rotating scrape flood can't occupy every worker thread (incident
    # 2026-07-05); redirect_www runs before it so www→apex redirects and denied
    # traffic never consume a load-shed slot. release_expensive_slot frees the
    # slot in teardown, on every request outcome.
    flask_app.before_request(block_denied_ips)
    flask_app.before_request(require_cloudflare_origin)
    flask_app.before_request(redirect_www)
    flask_app.before_request(shed_expensive_load)
    flask_app.after_request(set_security_headers)
    flask_app.teardown_request(release_expensive_slot)

    # Usage statistics (usage/). Records each request into usage.db when
    # PINAKES_USAGE_TRACKING is set; otherwise the hooks return at once.
    import usage
    usage.init_app(flask_app)

    # Error handlers
    register_error_handlers(flask_app)

    # Blueprints — registered last so all middleware is in place.
    from blueprints.main         import bp as main_bp
    from blueprints.articles     import bp as articles_bp
    from blueprints.authors      import bp as authors_bp
    from blueprints.citations    import bp as citations_bp
    from blueprints.cited_by     import bp as cited_by_bp
    from blueprints.stats        import bp as stats_bp
    from blueprints.books        import bp as books_bp
    from blueprints.institutions import bp as institutions_bp
    from blueprints.admin        import bp as admin_bp
    from blueprints.redaction    import bp as redaction_bp
    from blueprints.tags         import bp as tags_bp
    from blueprints.wac          import bp as wac_bp
    from blueprints.jwa          import bp as jwa_bp
    from blueprints.feeds        import bp as feeds_bp
    from blueprints.alerts       import bp as alerts_bp

    flask_app.register_blueprint(main_bp)
    flask_app.register_blueprint(articles_bp)
    flask_app.register_blueprint(authors_bp)
    flask_app.register_blueprint(citations_bp)
    # "Who cites this?" for works in or out of the index, entered from
    # every article page's reference list; see blueprints/cited_by.py.
    flask_app.register_blueprint(cited_by_bp)
    flask_app.register_blueprint(stats_bp)
    flask_app.register_blueprint(books_bp)
    flask_app.register_blueprint(institutions_bp)
    # Atom feeds — /feed.xml, /feed/<slug>.xml, /feeds. Public and cacheable;
    # the URL set is deliberately bounded (see blueprints/feeds.py).
    flask_app.register_blueprint(feeds_bp)
    # Saved-search email alerts. Routes are registered unconditionally but the
    # signup path 404s unless PINAKES_ALERTS_ENABLED=1, so the feature can ship
    # dark and be switched on once the sending domain is verified. Unsubscribe
    # and delete stay reachable either way.
    flask_app.register_blueprint(alerts_bp)
    flask_app.register_blueprint(admin_bp)
    flask_app.register_blueprint(redaction_bp)
    # Community tags — public 👍/👎 + suggestion endpoints on the article page;
    # the moderation queue at /admin/user-tags is token-gated client-side.
    flask_app.register_blueprint(tags_bp)
    # WAC Clearinghouse publisher dashboard — public but intentionally NOT in
    # the nav (reachable only by URL at /wac).
    flask_app.register_blueprint(wac_bp)
    # Gated JWA webtext companion at /jwa — Basic Auth (PINAKES_JWA_USER/PASSWORD),
    # serves the static bundle in jwa-webtext/ for the journal editors' review.
    flask_app.register_blueprint(jwa_bp)
    # Usage statistics: the browser-event endpoint (/api/e) and the
    # token-gated dashboard at /admin/usage.
    from blueprints.usage import bp as usage_bp
    flask_app.register_blueprint(usage_bp)

    # Datastories blueprint — always registered. The landing page at
    # /datastories is public; the tools at /datastories/tools and the
    # /api/datastories/* endpoints are password-gated by
    # auth_datastories.require_datastories_auth.
    from blueprints.datastories import bp as datastories_bp
    flask_app.register_blueprint(datastories_bp)
    log.info("Datastories blueprint registered (landing public; tools auth-gated)")

    return flask_app


def datastories_enabled():
    """Always True — the Datastories landing page is public. Tools are
    gated by auth_datastories.require_datastories_auth, not by blueprint
    registration. Kept as a function (rather than removed) for backward
    compatibility with the inject_globals() context processor and any
    template that still checks `{% if datastories_enabled %}`.

    The nav-menu template now always renders the Datastories link, since
    the landing page is always reachable. This function will likely be
    removed entirely in a future cleanup."""
    return True


app = create_app()


# Start the memory watchdog under gunicorn (production). It recycles this
# worker if its footprint climbs past the threshold while no fetch is running,
# so slow RSS growth self-heals instead of OOM-wedging the box (incident
# 2026-06-26). No-op on non-Linux and in tests/dev (FLASK_ENV != production).
if os.environ.get("FLASK_ENV") == "production":
    try:
        from mem_watchdog import start as _start_mem_watchdog
        _start_mem_watchdog()
    except Exception:
        log.exception("Could not start memory watchdog")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("FLASK_ENV") != "production"
    app.run(host="0.0.0.0", port=port, debug=debug)
