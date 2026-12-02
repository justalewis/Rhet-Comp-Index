"""Route smoke tests for HTML pages — every Jinja-rendered route returns 200,
sets Content-Type: text/html, and includes a page-specific heading. Route
parameters use seeded entity ids."""

import pytest

from tests._route_schemas import HTML_ROUTE_HEADINGS

# Static routes (no URL params) listed from HTML_ROUTE_HEADINGS keys.
PARAM_ROUTES_HTML = [
    ("/article/1",          "essay"),       # article detail — title contains "essay"
    ("/author/Jane Smith",  "Jane Smith"),
    ("/book/1",             "Composition Pedagogy"),
    ("/institution/1",      "U of Iowa"),
    ("/citations?article=1", "essay"),  # ego network page; article=1 has "essay" in title
]


@pytest.mark.parametrize("path,heading", list(HTML_ROUTE_HEADINGS.items()))
def test_html_route_returns_200_and_heading(client, path, heading):
    resp = client.get(path)
    assert resp.status_code == 200
    ctype = resp.headers.get("Content-Type", "")
    assert ctype.startswith("text/html"), f"{path}: unexpected Content-Type {ctype}"
    body = resp.get_data(as_text=True)
    assert heading in body, f"{path}: heading {heading!r} missing from body"


@pytest.mark.parametrize("path,marker", PARAM_ROUTES_HTML)
def test_html_param_route(client, path, marker):
    resp = client.get(path)
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert marker in body, f"{path}: marker {marker!r} missing"


def test_index_pagination(client):
    resp = client.get("/?page=2")
    assert resp.status_code == 200


def test_index_filter_by_journal(client):
    resp = client.get("/?journal=College%20English")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "College English" in body


def test_index_search_query(client):
    resp = client.get("/?q=composition")
    assert resp.status_code == 200


def test_index_safe_int_clamps_negative_page(client):
    """page=-5 should clamp to 1 (per _safe_int lo=1) — no 5xx."""
    resp = client.get("/?page=-5")
    assert resp.status_code == 200


def test_index_invalid_page_text(client):
    """Non-numeric ?page= falls back to default 1."""
    resp = client.get("/?page=not-a-number")
    assert resp.status_code == 200


def test_authors_letter_filter(client):
    resp = client.get("/authors?letter=S")
    assert resp.status_code == 200


def test_book_detail_unknown_returns_404(client):
    resp = client.get("/book/99999")
    # The route returns "Book not found" with 404.
    assert resp.status_code == 404


def test_institution_detail_unknown_returns_404(client):
    resp = client.get("/institution/99999")
    assert resp.status_code == 404


def test_404_renders_custom_error_template(client):
    """An unknown URL hits the custom 404 handler, which renders error.html."""
    resp = client.get("/this-path-does-not-exist")
    assert resp.status_code == 404
    body = resp.get_data(as_text=True)
    # error.html includes "Page not found" message
    assert "404" in body or "not found" in body.lower()


def test_404_inherits_from_base_core(client):
    """error.html extends base-core.html — confirm the stylesheet set and
    the figure-override script come through.

    It deliberately does NOT extend base-alexandrian.html: that shell
    renders the capsa, and the capsa's journal tags touch the DB for
    article counts. The most likely reason this page is showing at all is
    that the DB is unreachable, so rendering the sidebar would cascade one
    failure into a second. That invariant is asserted directly below.

    Updated when error.html moved to the Alexandrian Suite: the old
    assertions looked for the rc-theme toggle and style.css, which are the
    legacy theme system this replaced.
    """
    resp = client.get("/this-path-does-not-exist")
    body = resp.get_data(as_text=True)
    assert "/static/tokens.css" in body, "Alexandrian tokens missing"
    assert "/static/pinakes.css" in body, "component stylesheet missing"
    assert "pinakes-figure" in body, "figure-override script missing"
    # The legacy sheets and their toggle are gone from this page.
    assert "/static/style.css" not in body
    assert "rc-theme" not in body
    # No sidebar: nothing here may touch the journal tables.
    assert 'class="capsa"' not in body, "error page must not render the capsa"
    # error-specific content is still there
    assert "error-page" in body


def test_coverage_with_since_filter(client):
    resp = client.get("/coverage?since=2020")
    assert resp.status_code == 200


def test_coverage_with_invalid_since(client):
    """Invalid ?since= falls through to None (the route validates against
    COVERAGE_SINCE_PRESETS)."""
    resp = client.get("/coverage?since=banana")
    assert resp.status_code == 200


def test_most_cited_view_modes(client):
    for view in ("all", "decade", "journal", "topic"):
        resp = client.get(f"/most-cited?view={view}")
        assert resp.status_code == 200, f"view={view}"


def test_books_filters(client):
    resp = client.get("/books?publisher=WAC%20Clearinghouse")
    assert resp.status_code == 200
    resp = client.get("/books?type=monograph")
    assert resp.status_code == 200


# ── Route count + completeness ────────────────────────────────────────────────


def test_route_count_matches_expected(client):
    """A removed or added route is caught immediately."""
    rules = [r for r in client.application.url_map.iter_rules()
             if r.endpoint != "static"]
    # 86 user-defined routes:
    #    45  pre-datastories baseline (42 +/health/ready, /health/deep, /api/admin/run-backup)
    #  + 26  /api/datastories/* (always-registered now; was conditionally registered)
    #  +  4  /datastories landing, /datastories/login, /datastories/logout, /datastories/tools
    #  +  1  /api/admin/disciplinary-event (P3.8: admin add-event endpoint)
    #  +  2  /glossary, /atlas (audit Now+Next: orientation pages)
    #  +  2  /api/admin/run-maintenance, /api/admin/prewarm (2026-06 tool audit:
    #        scheduled citation/enrichment pipeline + nightly cache pre-warm)
    #  +  7  author-redaction (2026-06): GET/POST /redaction-request,
    #        GET /redaction-request/verify/<token>,
    #        GET /redaction-request/orcid/callback (ORCID OAuth),
    #        GET /api/admin/redaction-requests,
    #        POST /api/admin/redaction-request/<id>/approve + /deny
    #  +  2  redaction admin review page: GET /admin/redactions,
    #        GET /api/admin/redaction-request/<id>/audit
    #  +  1  /robots.txt (2026-06-20 incident: crawler guidance)
    #  + 32  WAC Clearinghouse publisher dashboard (2026-06-23): GET /wac plus
    #        31 /api/wac/* JSON endpoints (overview, timeline, format-composition,
    #        journals, journal-lifelines, most-cited, house-authors,
    #        cross-format-authors, book-journal-crossover, author-spans,
    #        coauthorship, lasting-partnerships, editor-network, editor-brokers,
    #        editor-author-overlap, copresence, collections, collection/<doi>,
    #        collection-anatomy, institutions, institution-journal,
    #        affiliation-coverage, citation-lorenz, citations-vs-age,
    #        coauthorship-trend, team-size, title-terms, title-term-series,
    #        topics, topic-trends, spanish-spotlight). Public but unlinked.
    #  +  5  community tags (2026-06-28): POST /api/articles/<id>/tag-feedback,
    #        POST /api/articles/<id>/suggest-tag (public, rate-limited),
    #        GET /api/admin/user-tags, POST /api/admin/user-tags/<id>/decide,
    #        GET /admin/user-tags (moderation page; token-gated client-side).
    #  +  3  gated JWA webtext (2026-07): GET /jwa (redirect), GET /jwa/ and
    #        GET /jwa/<path> (static bundle behind Basic Auth).
    #  +  7  article curation (2026-08): GET /api/admin/article/<id>,
    #        PUT /api/admin/article/<id>, GET /api/admin/article-search,
    #        POST /api/admin/article/<id>/suppress, GET /api/admin/suppressed,
    #        POST /api/admin/unsuppress, GET /admin/curate.
    #  +  3  Atom feeds (2026-08-19): GET /feed.xml (all journals),
    #        GET /feed/<slug>.xml (one journal), GET /feeds (HTML directory).
    #        The parameterized feed is one route over a bounded slug set, not
    #        an open filter space — see blueprints/feeds.py.
    #  +  8  saved-search email alerts (2026-08-19): GET /alerts/new,
    #        POST /alerts/subscribe, GET /alerts/verify/<token>,
    #        GET + POST /alerts/unsubscribe/<token> (the POST is the RFC 8058
    #        one-click endpoint mail providers hit directly),
    #        GET /alerts/manage/<token>, POST /alerts/manage/<token>/delete,
    #        POST /api/admin/send-digests (weekly cron). Signup 404s unless
    #        PINAKES_ALERTS_ENABLED=1; unsubscribe/delete work regardless.
    #  +  1  GET /feed/<slug> (2026-08-20): human-facing landing page for one
    #        journal's feed. Chrome 148 dropped declarative XSLT, so a browser
    #        shows raw XML for the .xml URL; nothing in the UI links straight
    #        there any more.
    #  +  8  section + custom feeds (2026-08-21): GET /feed.opml,
    #        GET /feed/group/<gslug>{,.xml,.opml} (7 sections merged),
    #        GET /feed/select/<code>{,.xml,.opml} (a reader's own selection,
    #        encoded deterministically so the same picks give the same URL),
    #        GET /feeds/select (no-JS target of the tickbox form).
    #  +  1  GET /design/icons (2026-09-19): reference sheet for the Alexandrian
    #        icon set, and the end-to-end check that tokens.css, the self-hosted
    #        faces and the CSP agree. Unlinked, noindex, Disallow: /design/.
    #  +  1  GET /api/admin/client-ip (2026-10-15): token-gated report of the
    #        IP the app attributes to the caller and which rule produced it,
    #        for checking the proxy chain on the Clearinghouse box.
    #  +  7  usage statistics (2026-10-15): POST /api/e (browser events),
    #        GET /admin/usage (dashboard shell), and the token-gated
    #        /api/admin/usage/{summary,report,status} GETs plus the
    #        /api/admin/usage/{resolve,refresh-data} POST jobs.
    #  +  3  usage form (2026-10-16): GET/POST /tell-us (one rule), plus the
    #        token-gated GET /api/admin/usage/responses and
    #        POST /api/admin/usage/responses/<id>/delete.
    #  +  4  who-cites-this lookup (2026-12-01): GET /cited-by,
    #        GET /api/cited-by, GET /api/cited-by/openalex,
    #        GET /cited-by/export.csv. Disallow: /cited-by in robots.txt.
    assert len(rules) == 173, (
        f"Expected 173 routes, got {len(rules)}. "
        "If you intentionally added/removed a route, update this test."
    )


def test_blocked_ip_range_returns_403(client, monkeypatch):
    """Clients in the default-denied Alibaba range are 403'd before routing
    (incident 2026-06-20); ordinary clients pass through."""
    monkeypatch.setenv("FLY_APP_NAME", "rhet-comp-index")
    blocked = client.get("/", headers={"Fly-Client-IP": "47.79.205.10"})
    assert blocked.status_code == 403
    ok = client.get("/", headers={"Fly-Client-IP": "203.0.113.7"})
    assert ok.status_code == 200


def test_denylist_cannot_be_dodged_with_a_forged_fly_header(client, monkeypatch):
    """Off Fly, a denylisted visitor who adds their own Fly-Client-IP is still
    refused: the address comes from CF-Connecting-IP, not the forged header."""
    monkeypatch.delenv("FLY_APP_NAME", raising=False)
    monkeypatch.setenv("PINAKES_TRUSTED_IP_HEADER", "CF-Connecting-IP")
    r = client.get("/", headers={"CF-Connecting-IP": "47.79.205.10", "Fly-Client-IP": "203.0.113.7"})
    assert r.status_code == 403


def test_cloudflare_only_off_by_default(client):
    """Without PINAKES_CLOUDFLARE_ONLY, direct-to-origin access is unaffected."""
    assert client.get("/", headers={"Fly-Client-IP": "203.0.113.7"}).status_code == 200


def test_cloudflare_only_blocks_direct_origin(client, monkeypatch):
    """With the flag set, a public client hitting the Fly origin directly is
    403'd, but Cloudflare-fronted traffic, health probes, and internal
    requests still pass."""
    monkeypatch.setenv("PINAKES_CLOUDFLARE_ONLY", "1")
    # Public client, non-Cloudflare peer → blocked (8.8.8.8 is genuinely
    # global; note Py3.12 treats doc ranges like 203.0.113.0/24 as private)
    assert client.get("/", headers={"Fly-Client-IP": "8.8.8.8"}).status_code == 403
    # Via a Cloudflare edge IP → allowed
    assert client.get("/", headers={"Fly-Client-IP": "162.158.0.1"}).status_code == 200
    # Health probe always exempt (Fly's checker)
    assert client.get("/health", headers={"Fly-Client-IP": "8.8.8.8"}).status_code == 200
    # No Fly-Client-IP (internal Fly traffic) → allowed
    assert client.get("/").status_code == 200
