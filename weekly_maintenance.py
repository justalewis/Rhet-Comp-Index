"""
weekly_maintenance.py — Automated weekly data pipeline for Pinakes.

Runs every Sunday at 03:00 UTC via cron (set up in start.sh).
Orchestrates all data-fetching and enrichment scripts in the correct order:

  1. CrossRef incremental fetch     (new articles from all journals)
  2. RSS feed fetch                 (web-native journals with feeds)
  3. Web scraper                    (journals requiring HTML scraping)
  4. Citation harvester             (CrossRef reference lists for new articles)
 13. Reference refresh              (re-harvest articles CrossRef re-deposited since harvest,
                                     e.g. a references backfill to existing DOIs)
  5. OpenAlex enrichment            (abstracts, OA status, affiliations)
 16. OpenAlex references            (reference lists from OpenAlex for the few
                                     journals whose publishers deposit none and
                                     whose OpenAlex lists are full enough)
  6. LiCS reference scrape          (HTML galley references)
 14. Reference matching             (link references by DOI, then DOI-less
                                     articles by title and author; after every
                                     step that rewrites reference rows)
 15. Replacement-character repair   (restore characters Crossref deposits lost,
                                     from the publisher's page)
  7. Retag + FTS rebuild            (apply tagger rules, rebuild search index)
  8. OA status backfill             (tag gold-OA journal articles)

Each step is wrapped in a try/except so a failure in one step doesn't
block the rest. Logs to stdout (captured by cron to /tmp/weekly.log).

Usage:
    python weekly_maintenance.py          # run full pipeline
    python weekly_maintenance.py --step N # run only step N (1-16)
"""

import argparse
import logging
import sys
import time
from datetime import datetime, timezone

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("weekly")


def step_1_crossref():
    """Incremental CrossRef fetch for all journals."""
    from fetcher import fetch_all as crossref_fetch
    n = crossref_fetch(incremental=True)
    log.info("CrossRef: %d new articles", n)
    return n


def step_2_rss():
    """RSS/Atom feed fetch for web-native journals."""
    from rss_fetcher import fetch_all as rss_fetch
    n = rss_fetch()
    log.info("RSS: %d new articles", n)
    return n


def step_3_scraper():
    """Web scraper for journals without APIs or feeds."""
    from scraper import fetch_all as scrape_fetch
    n = scrape_fetch()
    log.info("Scraper: %d new articles", n)
    return n


def step_4_citations():
    """Harvest CrossRef reference lists for articles missing them."""
    from cite_fetcher import run_fetch
    run_fetch(limit=None, rebuild=False)
    log.info("Citation harvester complete.")


def step_13_ref_refresh():
    """Re-harvest reference lists that changed on CrossRef after we harvested them.

    Step 4 only visits never-harvested articles, so a references-only deposit to
    existing DOIs (a backfill) never reached Pinakes. This finds every CrossRef
    journal's works deposited since its last harvest and re-harvests the ones
    newer than their references_fetched_at (see ref_refresh.py)."""
    from ref_refresh import run
    result = run()
    if result["errors"]:
        raise RuntimeError(f"reference refresh had {result['errors']} error(s): {result}")
    return result


def step_5_openalex():
    """OpenAlex enrichment: abstracts, OA status, affiliations."""
    from enrich_openalex import enrich_openalex
    summary = enrich_openalex()
    log.info(
        "OpenAlex: processed=%d, abstracts=%d, OA=%d, affiliations=%d",
        summary.get("processed", 0),
        summary.get("abstracts_filled", 0),
        summary.get("oa_status_set", 0),
        summary.get("affiliations_written", 0),
    )
    return summary


def step_16_openalex_refs():
    """Add OpenAlex's reference lists for articles in the allowlisted
    journals that have no publisher list (openalex_refs.OPENALEX_REF_JOURNALS),
    and drop them wherever a publisher list has since arrived. Runs after step 5,
    which gives new articles their OpenAlex IDs, and before step 14."""
    from openalex_refs import run
    stats = run(apply=True)
    log.info("OpenAlex references complete: %s", stats)


def step_6_lics_refs():
    """Scrape reference lists from LiCS HTML galleys."""
    from scrape_lics_refs import run
    run(article_id=None, dry_run=False)
    log.info("LiCS reference scrape complete.")


def step_14_ref_matching():
    """Link stored references to articles in the index: by DOI first (which
    also catches articles that arrived after their citers were harvested),
    then DOI-less articles by title and author. Runs after steps 4, 13, 16 and
    6 because those rewrite reference rows and drop the links made here."""
    from ref_matcher import run
    stats = run(apply=True)
    log.info("Reference matching complete: %s", stats)


def step_15_replacement_chars():
    """Restore characters that publishers' Crossref deposits replaced with
    U+FFFD, from the publisher's own page. Only rows that still hold U+FFFD
    are touched, so after the first run this is a few new articles a week."""
    from repair_replacement_chars import run
    summary = run(apply=True)
    log.info("Replacement-character repair complete: %s", summary)


def step_7_retag():
    """Re-tag all articles and rebuild FTS index."""
    from retag import retag_all
    retag_all()
    log.info("Retag + FTS rebuild complete.")


def step_8_oa_backfill():
    """Tag articles from known gold-OA journals."""
    from db import backfill_oa_status
    result = backfill_oa_status()
    if result["tagged"] > 0:
        log.info("OA backfill: tagged %d articles as gold OA", result["tagged"])
    else:
        log.info("OA backfill: no new articles to tag.")


def step_9_openalex_citations():
    """Fetch global citation counts from OpenAlex (incremental)."""
    from openalex_citations import run_enrichment
    stats = run_enrichment()
    log.info(
        "OpenAlex citations: success=%d, not_found=%d, errors=%d",
        stats.get("success", 0),
        stats.get("not_found", 0),
        stats.get("errors", 0),
    )
    return stats


def step_12_books():
    """Incremental book harvest (book_fetcher: WAC, UP Colorado/Utah State,
    Ohio State, curated DOI lists, data/curated_books.tsv), then the title
    repair pass for any deposit-mangled titles the harvest brought in.

    book_fetcher was never scheduled before 2026-10, so /books silently went
    stale for seven months. Runs before the redaction resweeps (10, 11) so a
    newly ingested book author is covered by them."""
    from book_fetcher import run_targets
    failed = run_targets()
    from book_title_repair import repair_all
    log.info("Book title repair: %s", repair_all())
    if failed:
        raise RuntimeError(f"book harvest failed for: {', '.join(failed)}")


def step_10_redaction_resweep():
    """Re-apply the author-redaction ledger across every table.

    Steps 1–5 above re-pull author names from CrossRef/OpenAlex; a redacted
    author whose name the choke-points somehow missed would be resurrected.
    This self-healing sweep swaps any reappeared name back to its token,
    rebuilds FTS, and busts the Datastories cache — so the weekly run can
    never leave a redacted name exposed. No-op (and cheap) when the ledger is
    empty. MUST run last, after all ingestion."""
    from redaction import resweep_all
    totals = resweep_all()
    log.info("Redaction resweep: %s", totals)
    return totals


def step_11_article_suppression_resweep():
    """Re-purge any blocklisted article the fetch re-ingested.

    The upsert_article choke-point already skips suppressed DOIs/URLs, but this
    self-healing sweep catches anything a non-upsert ingest path let slip — the
    article-level analog of step 10. No-op (and cheap) when the blocklist is
    empty. Runs after all ingestion."""
    from db import resweep_suppressed_articles
    n = resweep_suppressed_articles()
    log.info("Article-suppression resweep: purged %d row(s)", n)
    return {"purged": n}


STEPS = [
    (1, "CrossRef incremental fetch",     step_1_crossref),
    (2, "RSS feed fetch",                 step_2_rss),
    (3, "Web scraper",                    step_3_scraper),
    (4, "Citation harvester",             step_4_citations),
    (13, "Reference refresh (re-deposits)", step_13_ref_refresh),
    (5, "OpenAlex enrichment",            step_5_openalex),
    (16, "OpenAlex references (allowlisted journals)", step_16_openalex_refs),
    (6, "LiCS reference scrape",          step_6_lics_refs),
    (14, "Reference matching (DOI, title)", step_14_ref_matching),
    (15, "Replacement-character repair",  step_15_replacement_chars),
    (7, "Retag + FTS rebuild",            step_7_retag),
    (8, "OA status backfill",             step_8_oa_backfill),
    (9, "OpenAlex citation counts",       step_9_openalex_citations),
    (12, "Book harvest + title repair",   step_12_books),
    (10, "Author-redaction resweep",      step_10_redaction_resweep),
    (11, "Article-suppression resweep",   step_11_article_suppression_resweep),
]


def run_pipeline(only_step=None, steps=None):
    """Run the pipeline. only_step=N runs a single step; steps=(4,5,9) runs
    a subset in order; both None runs everything."""
    from db import init_db
    init_db()

    started = datetime.now(timezone.utc)
    log.info("=" * 60)
    log.info("WEEKLY MAINTENANCE PIPELINE — %s UTC", started.strftime("%Y-%m-%d %H:%M"))
    log.info("=" * 60)

    results = {}
    for num, name, func in STEPS:
        if only_step is not None and num != only_step:
            continue
        if steps is not None and num not in steps:
            continue
        log.info("")
        log.info("── Step %d: %s ──", num, name)
        t0 = time.time()
        try:
            func()
            elapsed = time.time() - t0
            results[num] = ("OK", elapsed)
            log.info("  Done in %.1f seconds.", elapsed)
        except Exception as e:
            elapsed = time.time() - t0
            results[num] = ("FAILED", elapsed)
            log.error("  FAILED after %.1f seconds: %s", elapsed, e, exc_info=True)

    log.info("")
    log.info("=" * 60)
    log.info("PIPELINE COMPLETE — %.1f minutes total", (time.time() - started.timestamp()) / 60)
    log.info("=" * 60)
    for num, name, _ in STEPS:
        if num in results:
            status, elapsed = results[num]
            log.info("  Step %d %-35s %s (%.1fs)", num, name, status, elapsed)
    log.info("")

    # Return non-zero if any step failed
    if any(s == "FAILED" for s, _ in results.values()):
        return 1
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Weekly data maintenance pipeline for Pinakes.")
    parser.add_argument("--step", type=int, default=None,
                        help="Run only step N (1-16). Omit to run all steps.")
    args = parser.parse_args()

    sys.exit(run_pipeline(only_step=args.step))
