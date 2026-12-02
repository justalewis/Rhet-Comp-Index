"""
cite_fetcher.py — Harvest CrossRef reference lists and build the internal citations table.

For each article in the database that has a DOI and has not yet been processed
(references_fetched_at IS NULL), this script:

  1. Calls CrossRef: GET https://api.crossref.org/works/{doi}?mailto=...
  2. Extracts the `reference` array and `is-referenced-by-count`
  3. For each reference that carries a DOI, checks whether that DOI belongs to
     another article already in our index and stores the relationship in `citations`
  4. Stamps references_fetched_at on the source article so it is not re-processed
  5. After all articles are processed, recomputes the internal_cited_by_count and
     internal_cites_count denormalised counters

Usage:
    python cite_fetcher.py                   # process all un-fetched articles
    python cite_fetcher.py --limit 500       # process at most N articles
    python cite_fetcher.py --rebuild         # clear stamps and re-fetch everything
    python cite_fetcher.py --counts-only     # skip API calls; only recompute counts
"""

import argparse
import logging
import re
import time
from urllib.parse import quote

import requests

from db import (
    delete_citations_for_article,
    get_articles_needing_citation_fetch,
    get_doi_to_article_id_map,
    get_conn,
    init_db,
    mark_references_fetched,
    update_citation_counts,
    upsert_citation,
)
from monitoring import capture_fetcher_error

SOURCE_NAME = "citations"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

CONTACT_EMAIL = "rhetcompindex@gmail.com"
CROSSREF_BASE = "https://api.crossref.org/works"
HEADERS = {
    "User-Agent": f"RhetCompIndex/1.0 (mailto:{CONTACT_EMAIL})",
}
# 500 ms between requests — safe sustained rate for CrossRef polite pool.
# (The original 50 ms / 20 req-per-second caused 429 errors on long runs.)
REQUEST_DELAY = 0.5

# How long to pause after receiving a 429 before retrying (doubles each attempt)
RATE_LIMIT_BACKOFF_BASE = 30  # seconds


# ── Custom exception ────────────────────────────────────────────────────────────

class RateLimitError(Exception):
    """Raised when CrossRef returns 429 Too Many Requests."""


# ── CrossRef API ───────────────────────────────────────────────────────────────

# A DOI is "10.<registrant>/<suffix>". Anything else in the doi column came
# from a scrape rather than CrossRef and is not a resolvable DOI.
_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")


def _encode_doi(doi: str) -> str | None:
    """URL-safe DOI for the CrossRef path segment, or None if malformed.

    The DOI is interpolated into a request URL, and DOIs in the index do not
    all come from CrossRef -- some are scraped out of journal HTML. An
    unencoded "?" or "&" in one would silently rewrite the query string
    (CROSSREF_BASE/<doi>?mailto=...), so percent-encode everything except the
    "/" that separates registrant from suffix, and reject anything that is not
    DOI-shaped before it reaches the wire.
    """
    if not doi:
        return None
    doi = str(doi).strip()
    if not _DOI_RE.match(doi):
        return None
    return quote(doi, safe="/")


def _fetch_crossref_work(doi: str) -> dict | None:
    """
    Retrieve a single CrossRef work by DOI.

    Returns the 'message' dict on success, None on 404 or other permanent errors.
    Raises RateLimitError on 429 so the caller can back off without stamping the
    article as fetched (it should stay in the queue for the next run).
    """
    safe_doi = _encode_doi(doi)
    if safe_doi is None:
        log.warning("  Skipping malformed DOI: %r", doi)
        return None
    url = f"{CROSSREF_BASE}/{safe_doi}?mailto={CONTACT_EMAIL}"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        if resp.status_code == 404:
            log.debug("  DOI not in CrossRef: %s", doi)
            return None
        if resp.status_code == 429:
            raise RateLimitError(doi)
        resp.raise_for_status()
        return resp.json().get("message")
    except RateLimitError:
        raise
    except Exception as exc:
        log.warning("  CrossRef error [%s]: %s", doi, exc)
        return None


# ── Per-article processing ─────────────────────────────────────────────────────

def _process_article(article: dict, doi_map: dict) -> tuple[int, int]:
    """
    Fetch CrossRef data for one article, store its citations.

    Stores ALL references — DOI-bearing or not — so the article page can
    render the full bibliography with in-index matches highlighted. Old
    rows for this article are wiped first so re-runs don't pile up stale
    references alongside fresh ones.

    Returns (refs_inserted, refs_with_doi).
    Raises RateLimitError if CrossRef returns 429 — caller must not stamp the article.
    """
    article_id = article["id"]
    doi        = article["doi"].strip()

    message = _fetch_crossref_work(doi)  # may raise RateLimitError
    if message is None:
        # 404 or permanent error — mark as fetched so we skip on future runs
        mark_references_fetched(article_id, crossref_cited_by_count=None)
        return 0, 0

    cited_by_count = message.get("is-referenced-by-count")
    references     = message.get("reference", [])

    # Wipe stale rows before inserting the fresh list. Safe even when the
    # rebuild produces an empty reference list — clearing leaves the article
    # with zero rows, matching CrossRef's current state. A real list replaces
    # everything, OpenAlex rows included (the publisher's list wins); an empty
    # one leaves any OpenAlex rows (openalex_refs.py) in place.
    delete_citations_for_article(article_id, keep_openalex=not references)

    refs_inserted = 0
    refs_with_doi = 0

    for ord_idx, ref in enumerate(references):
        ref_doi = ref.get("DOI")
        target_doi_normalised = None
        target_article_id     = None
        if ref_doi:
            refs_with_doi          += 1
            target_doi_normalised   = ref_doi.strip().lower()
            target_article_id       = doi_map.get(target_doi_normalised)

        refs_inserted += upsert_citation(
            source_article_id = article_id,
            target_doi        = target_doi_normalised,
            target_article_id = target_article_id,
            raw_reference     = ref,
            ord               = ord_idx,
        )

    mark_references_fetched(article_id, crossref_cited_by_count=cited_by_count)
    return refs_inserted, refs_with_doi


# ── Main entry points ──────────────────────────────────────────────────────────

def requeue_journals(journals: list[str]) -> int:
    """Clear references_fetched_at for the DOI-bearing rows of these journals
    (exact names), so the next run re-asks CrossRef for their reference lists.

    For a journal whose references were deposited after Pinakes first asked:
    the early fetch found none, stamped the rows done, and they are never
    asked again. Cheaper than --rebuild, which re-queues every article.
    Returns the number of rows re-queued."""
    init_db()
    with get_conn() as conn:
        n = 0
        for name in journals:
            cur = conn.execute(
                "UPDATE articles SET references_fetched_at = NULL "
                "WHERE journal = ? AND doi IS NOT NULL", (name,))
            log.info("Re-queued %d articles from %s", cur.rowcount, name)
            if cur.rowcount == 0:
                log.warning("No DOI-bearing rows for journal %r (exact name?)", name)
            n += cur.rowcount
        conn.commit()
    return n


def run_fetch(limit: int | None = None, rebuild: bool = False,
              journals: list[str] | None = None) -> None:
    """Fetch CrossRef references for all un-processed articles, or only those
    in `journals` (exact names) when given."""
    init_db()

    if rebuild:
        log.info("Rebuild mode: clearing references_fetched_at …")
        with get_conn() as conn:
            conn.execute(
                "UPDATE articles SET references_fetched_at = NULL WHERE doi IS NOT NULL"
            )
            conn.commit()

    if journals:
        wanted = set(journals)
        articles = [a for a in get_articles_needing_citation_fetch()
                    if a.get("journal") in wanted]
        if limit:
            articles = articles[:limit]
    else:
        articles = get_articles_needing_citation_fetch(limit=limit)
    total    = len(articles)
    log.info("Articles to process: %d", total)

    if total == 0:
        log.info("Nothing to do. Run with --rebuild to re-process all articles.")
        _recompute_counts()
        return

    # Build the DOI lookup once — far cheaper than hitting the DB per reference
    doi_map = get_doi_to_article_id_map()
    log.info("DOI lookup map loaded: %d entries", len(doi_map))

    processed       = 0
    total_refs      = 0
    total_doi_refs  = 0
    errors          = 0
    rate_limit_hits = 0

    for article in articles:
        try:
            ins, refs = _process_article(article, doi_map)
            total_refs     += ins
            total_doi_refs += refs

        except RateLimitError:
            rate_limit_hits += 1
            backoff = RATE_LIMIT_BACKOFF_BASE * (2 ** min(rate_limit_hits - 1, 4))
            log.warning(
                "  429 rate-limited — article %d (%s). "
                "Backing off %d s. Article left in queue for next run.",
                article["id"], article.get("doi", ""), backoff,
            )
            # Do NOT stamp references_fetched_at — leave it in the queue
            time.sleep(backoff)
            errors += 1
            # Continue to next article (skipping the normal REQUEST_DELAY below)
            processed += 1
            continue

        except Exception as exc:
            log.error(
                "  Unexpected error — article %d (%s): %s",
                article["id"], article.get("doi", ""), exc,
            )
            capture_fetcher_error(SOURCE_NAME, None, exc)
            errors += 1
            # Stamp fetched so a one-off error doesn't block the whole queue
            try:
                mark_references_fetched(article["id"])
            except Exception:
                pass

        processed += 1
        if processed % 100 == 0:
            log.info(
                "  %d / %d  |  refs stored: %d  |  of which DOI-bearing: %d  |  errors: %d",
                processed, total, total_refs, total_doi_refs, errors,
            )

        time.sleep(REQUEST_DELAY)

    log.info(
        "Fetch complete — processed: %d  |  refs stored: %d  |  "
        "DOI-bearing: %d  |  errors: %d  |  rate-limit hits: %d",
        processed, total_refs, total_doi_refs, errors, rate_limit_hits,
    )
    _recompute_counts()


def _recompute_counts() -> None:
    log.info("Recomputing internal citation counts …")
    update_citation_counts()
    log.info("Done.")


# ── CLI ────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Harvest CrossRef reference lists and build the citation network."
    )
    parser.add_argument(
        "--limit", type=int, default=None,
        help="Process at most this many articles (useful for testing)",
    )
    parser.add_argument(
        "--rebuild", action="store_true",
        help="Clear all references_fetched_at stamps and re-fetch from scratch",
    )
    parser.add_argument(
        "--journal", action="append", default=[], metavar="NAME",
        help="Re-queue this journal's articles and fetch only them (exact name; "
             "repeatable). For references deposited after the first fetch.",
    )
    parser.add_argument(
        "--counts-only", action="store_true",
        help="Skip API calls; only recompute internal_cited_by_count / internal_cites_count",
    )
    args = parser.parse_args()

    if args.counts_only:
        init_db()
        _recompute_counts()
    else:
        if args.journal:
            requeue_journals(args.journal)
        run_fetch(limit=args.limit, rebuild=args.rebuild, journals=args.journal or None)
