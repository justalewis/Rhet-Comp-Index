"""main Blueprint — top-level HTML pages: index, /export, /tools, /explore,
/citations (ego-network HTML), /new, /about, /coverage."""

import logging
from urllib.parse import urlencode

from flask import Blueprint, request, render_template, jsonify, Response, redirect, make_response

from db import (
    get_articles, get_article_counts, get_total_count,
    get_all_tags, get_year_range,
    get_article_by_id, get_related_articles,
    get_article_citations, get_article_all_references,
    get_new_articles, get_new_article_count, get_new_back_catalog,
    get_detailed_coverage, get_coverage_stats,
)
from journals import UNAVAILABLE_JOURNALS, JOURNAL_TO_SLUG
from web_helpers import _safe_int, _to_bibtex, _to_ris

log = logging.getLogger(__name__)

bp = Blueprint("main", __name__)

# Module-level constant validated by the /coverage view's `since` param.
COVERAGE_SINCE_PRESETS = (None, 2000, 2010, 2020)


# robots.txt — guidance for well-behaved crawlers. Article, author, journal,
# and book pages stay crawlable (the index wants to be discoverable); the
# expensive/derived endpoints and the effectively-infinite ?seed= deep-link
# space are disallowed, with a crawl-delay to keep polite bots from
# saturating the single app process. This does not stop a hostile crawler
# that ignores robots.txt — the gthread worker config in the Dockerfile is
# what keeps such a crawler from taking the site down (incident 2026-06-20).
_ROBOTS_TXT = """\
User-agent: *
Crawl-delay: 10
Disallow: /api/
Disallow: /export
Disallow: /fetch
Disallow: /datastories
Disallow: /citations
Disallow: /cited-by
Disallow: /design/
Disallow: /feed
Disallow: /*?seed=
Disallow: /*&seed=
"""


@bp.route("/robots.txt")
def robots_txt():
    """Static crawler guidance; see _ROBOTS_TXT above."""
    return Response(_ROBOTS_TXT, mimetype="text/plain")


def _get_sidebar():
    """Lazy proxy to app._get_sidebar so its sidebar cache stays a single
    process-wide source of truth (and so conftest can invalidate it)."""
    from app import _get_sidebar as _impl
    return _impl()


@bp.route("/")
def index():
    # Read all filter params
    journals  = request.args.getlist("journal")
    source    = request.args.get("source",    "").strip()
    q         = request.args.get("q",         "").strip()
    year_from = request.args.get("year_from", "").strip()
    year_to   = request.args.get("year_to",   "").strip()
    tag       = request.args.get("tag",       "").strip()
    page      = _safe_int(request.args.get("page", 1), 1, lo=1)
    per_page  = 50

    # Build a query-string fragment preserving all active filters except 'page'.
    filter_params = {}
    if journals:  filter_params["journal"]   = journals
    if source:    filter_params["source"]    = source
    if q:         filter_params["q"]         = q
    if year_from: filter_params["year_from"] = year_from
    if year_to:   filter_params["year_to"]   = year_to
    if tag:       filter_params["tag"]       = tag
    filter_qs = urlencode(filter_params, doseq=True)

    offset  = (page - 1) * per_page
    articles = get_articles(
        journal=journals or None,
        source=source or None,
        q=q or None,
        year_from=year_from or None,
        year_to=year_to or None,
        tag=tag or None,
        limit=per_page,
        offset=offset,
    )
    total = get_total_count(
        journal=journals or None,
        source=source or None,
        q=q or None,
        year_from=year_from or None,
        year_to=year_to or None,
        tag=tag or None,
    )
    total_pages = max(1, (total + per_page - 1) // per_page)

    # Group articles by year-month period
    grouped = []
    current_period = None
    current_group  = []
    for a in articles:
        raw    = a.get("pub_date") or ""
        period = raw[:7] if len(raw) >= 7 else (raw or "Undated")
        if period != current_period:
            if current_group:
                grouped.append((current_period, current_group))
            current_period = period
            current_group  = [a]
        else:
            current_group.append(a)
    if current_group:
        grouped.append((current_period, current_group))

    print_journals, web_journals, all_journals, journal_groups = _get_sidebar()
    all_tags = get_all_tags(journal=journals[0] if len(journals)==1 else None, source=source or None)
    min_year, max_year = get_year_range()
    new_count = get_new_article_count(days=7, back_catalog=False)

    # Offer the journal's own feed only when the view is exactly one journal.
    # There is no feed for an arbitrary filter combination (see
    # blueprints/feeds.py on why the feed URL space stays bounded), so
    # advertising one here for a multi-journal or tag-filtered view would
    # promise a subscription the index cannot keep.
    feed_slug = JOURNAL_TO_SLUG.get(journals[0]) if len(journals) == 1 else None

    from digest import alerts_enabled

    return render_template(
        "index.html",
        feed_slug=feed_slug,
        feed_journal=journals[0] if feed_slug else None,
        alerts_enabled=alerts_enabled(),
        grouped=grouped,
        print_journals=print_journals,
        web_journals=web_journals,
        all_journals=all_journals,
        journal_groups=journal_groups,
        unavailable=UNAVAILABLE_JOURNALS,
        active_journals=journals,
        selected_source=source,
        active_q=q,
        active_year_from=year_from,
        active_year_to=year_to,
        active_tag=tag,
        all_tags=all_tags,
        min_year=min_year,
        max_year=max_year,
        filter_qs=filter_qs,
        page=page,
        total=total,
        total_pages=total_pages,
        per_page=per_page,
        new_count=new_count,
    )


@bp.route("/export")
def export():
    """Export all matching articles as BibTeX or RIS."""
    article_id = request.args.get("article_id", "").strip()
    journal   = request.args.get("journal",   "").strip()
    source    = request.args.get("source",    "").strip()
    q         = request.args.get("q",         "").strip()
    year_from = request.args.get("year_from", "").strip()
    year_to   = request.args.get("year_to",   "").strip()
    tag       = request.args.get("tag",       "").strip()
    fmt       = request.args.get("format", "bibtex").strip().lower()

    # Single-article export. Validate article_id with _safe_int so a non-numeric
    # value (e.g. a SQL-injection scanner's payload) yields an empty export rather
    # than a 500 — the bare int() here used to raise ValueError. The DB lookup is
    # parameterized, so such a payload never reached SQL regardless.
    if article_id:
        aid = _safe_int(article_id, None)
        article = get_article_by_id(aid) if aid is not None else None
        articles = [article] if article else []
    else:
        articles = get_articles(
            journal=journal or None,
            source=source or None,
            q=q or None,
            year_from=year_from or None,
            year_to=year_to or None,
            tag=tag or None,
            limit=5000,
            offset=0,
        )

    if fmt == "ris":
        content = _to_ris(articles)
        mimetype = "application/x-research-info-systems"
        filename = "rhet-comp-export.ris"
    else:
        content = _to_bibtex(articles)
        mimetype = "application/x-bibtex"
        filename = "rhet-comp-export.bib"

    return Response(
        content,
        mimetype=mimetype,
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


@bp.route("/explore")
def explore():
    """Data exploration page: timeline, tag co-occurrence, author network, citations."""
    print_journals, web_journals, all_journals, journal_groups = _get_sidebar()
    new_count = get_new_article_count(days=7, back_catalog=False)
    all_tags = get_all_tags()
    min_year, max_year = get_year_range()
    coverage = get_coverage_stats()

    return render_template(
        "explore.html",
        print_journals=print_journals,
        web_journals=web_journals,
        all_journals=all_journals,
        journal_groups=journal_groups,
        unavailable=UNAVAILABLE_JOURNALS,
        new_count=new_count,
        all_tags=all_tags,
        min_year=min_year,
        max_year=max_year,
        coverage=coverage,
    )


@bp.route("/tools")
def tools():
    """Browse all tools page — flat grid of every analytical tool."""
    print_journals, web_journals, all_journals, journal_groups = _get_sidebar()
    new_count = get_new_article_count(days=7, back_catalog=False)

    return render_template(
        "tools.html",
        print_journals=print_journals,
        web_journals=web_journals,
        all_journals=all_journals,
        journal_groups=journal_groups,
        unavailable=UNAVAILABLE_JOURNALS,
        new_count=new_count,
        total_count=get_total_count(),
    )


@bp.route("/design/icons")
def design_icons():
    """Reference sheet for the Alexandrian icon set: all 57 marks, the four
    faces, and the size and state variants.

    It is also the end-to-end check on the design-system foundations. Until
    the /tools pilot lands this is the only page served on tokens.css +
    fonts.css + pinakes.css, so if the specimen renders in Didot and
    Literata and the marks take their terracotta accent, then the CSP, the
    woff2 MIME registration and the token layer are all correct together.

    Unlinked and noindex; see _ROBOTS_TXT.
    """
    return render_template("design_icons.html")


@bp.route("/citations")
def citation_network_page():
    """Per-article ego-network visualisation page."""
    article_id = request.args.get("article", type=int)
    if not article_id:
        return redirect("/explore?tab=citnet")

    article = get_article_by_id(article_id)
    if article is None:
        return "Article not found", 404

    print_journals, web_journals, all_journals, journal_groups = _get_sidebar()
    new_count = get_new_article_count(days=7, back_catalog=False)

    return render_template(
        "citations.html",
        article=article,
        print_journals=print_journals,
        web_journals=web_journals,
        all_journals=all_journals,
        journal_groups=journal_groups,
        unavailable=UNAVAILABLE_JOURNALS,
        new_count=new_count,
    )


NEW_PER_PAGE = 200


@bp.route("/new")
def new_articles():
    """Articles fetched within the last 7 days, NEW_PER_PAGE at a time.

    Back-catalog records (old issues a harvester filled in) are counted per
    journal instead of listed: one load added 12,684 of them and the
    unpaged page reached 15.8 MB.
    """
    print_journals, web_journals, all_journals, journal_groups = _get_sidebar()
    total = new_count = get_new_article_count(days=7, back_catalog=False)
    total_pages = max(1, (total + NEW_PER_PAGE - 1) // NEW_PER_PAGE)
    page = min(_safe_int(request.args.get("page", 1), 1, lo=1), total_pages)
    articles = get_new_articles(days=7, limit=NEW_PER_PAGE,
                                offset=(page - 1) * NEW_PER_PAGE,
                                back_catalog=False)
    back_catalog = get_new_back_catalog(days=7) if page == 1 else []

    # Group by journal for display on this page
    new_by_journal: dict[str, list] = {}
    for a in articles:
        j = a.get("journal") or "Unknown"
        if j not in new_by_journal:
            new_by_journal[j] = []
        new_by_journal[j].append(a)

    return render_template(
        "new.html",
        new_by_journal=new_by_journal,
        total=total,
        page=page,
        total_pages=total_pages,
        back_catalog=back_catalog,
        print_journals=print_journals,
        web_journals=web_journals,
        all_journals=all_journals,
        journal_groups=journal_groups,
        unavailable=UNAVAILABLE_JOURNALS,
        new_count=new_count,
    )


@bp.route("/about")
def about():
    """About page — project background, values, developer info."""
    return render_template("about.html")


@bp.route("/glossary")
def glossary():
    """Glossary of bibliometric terms used across the Explore and Datastories
    tools. Plain-language definitions with Rhet/Comp examples; intended as
    the destination for in-tool gloss links and as a standalone reference."""
    return render_template("glossary.html")


@bp.route("/atlas")
def atlas():
    """Atlas of the Field — turns the cluster sidebar scheme into a
    destination. For each cluster: orientation paragraph, journal list with
    live article counts, and named entry points into the index and Explore
    tools pre-filtered to that cluster.

    Reuses the sidebar's journal_groups data (article counts already attached)
    so this view stays consistent with the sidebar filter."""
    print_journals, web_journals, all_journals, journal_groups = _get_sidebar()
    return render_template(
        "atlas.html",
        journal_groups=journal_groups,
        all_journals=all_journals,
    )


@bp.route("/coverage")
def coverage():
    """Index coverage page — what's fully indexed, what's partial, what's missing.
    Accepts an optional `?since=YYYY` filter that scopes the per-journal
    table to articles published in [YYYY, ∞)."""
    raw = request.args.get("since", "").strip()
    try:
        since = int(raw) if raw else None
    except ValueError:
        since = None
    if since not in COVERAGE_SINCE_PRESETS:
        since = None
    detailed = get_detailed_coverage(year_min=since)
    # The tier lists describe the whole index, so they are always built from
    # the unfiltered snapshot even when the table below is scoped by ?since=.
    full = detailed if since is None else get_detailed_coverage(year_min=None)
    tiers = None
    if full and full.get("per_journal"):
        from coverage_report import tier_journals
        tiers = tier_journals(full["per_journal"])
    return render_template(
        "coverage.html",
        detailed=detailed,
        tiers=tiers,
        since=since,
        since_presets=COVERAGE_SINCE_PRESETS,
    )

