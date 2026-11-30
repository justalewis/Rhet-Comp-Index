"""
ref_refresh.py -- re-harvest reference lists that changed on CrossRef after Pinakes harvested them.

cite_fetcher.run_fetch only visits articles whose references_fetched_at is NULL, so once an article has been harvested
its reference list is frozen at whatever CrossRef held that day. When a journal's references are backfilled later (a
references-only deposit to existing DOIs), Pinakes kept showing that the journal cites nothing.

A deposit of any kind, references-only included, moves the work's CrossRef `deposited` timestamp. So, per CrossRef
journal: ask CrossRef for the journal's works deposited since Pinakes last harvested it (filter from-deposit-date,
select DOI + deposited -- one cheap paged query per journal), and re-harvest each article whose `deposited` is newer
than its references_fetched_at. Each article's citations are wiped and re-inserted (cite_fetcher._process_article), so
re-runs are safe, and only the matched articles are touched.

Runs weekly as step 13 of weekly_maintenance.py, after the citation harvester. Also usable by hand:

    python ref_refresh.py                                   # every CrossRef journal
    python ref_refresh.py --dry-run                         # just report what would be re-harvested
    python ref_refresh.py --journal "Journal of Writing Research"
    python ref_refresh.py --journal "Journal of Writing Research" --force    # every article, ignore timestamps

On the server: deploy\\windows\\Refresh-References.ps1 (same switches; backs up first, restarts the service after).
"""

from __future__ import annotations

import argparse
import logging
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone

log = logging.getLogger(__name__)

ROWS = 1000
# A first run can find large publishers' bulk metadata refreshes; cap one run and let the next pick up the rest.
DEFAULT_MAX_ARTICLES = 3000


def _parse_ts(value: str | None) -> datetime | None:
    """references_fetched_at ("2026-04-10 13:48:36", UTC) or CrossRef date-time ("2026-11-26T14:51:41Z")."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00").replace(" ", "T"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _deposited_since(issn: str, since: str) -> dict[str, datetime]:
    """DOI (lowercase) -> deposited, for one journal's works deposited on/after `since` (YYYY-MM-DD)."""
    from fetcher import _crossref_get
    from journals import crossref_doi_ok, crossref_query_params

    params = {**crossref_query_params(issn), "select": "DOI,deposited", "rows": ROWS, "cursor": "*"}
    params["filter"] += f",from-deposit-date:{since}"
    out: dict[str, datetime] = {}
    while True:
        data = _crossref_get(params).json()["message"]
        items = data.get("items", [])
        for it in items:
            doi = (it.get("DOI") or "").lower()
            dep = _parse_ts((it.get("deposited") or {}).get("date-time"))
            if doi and dep and crossref_doi_ok(issn, doi):
                out[doi] = dep
        cursor = data.get("next-cursor")
        if not cursor or len(items) < ROWS:
            return out
        params["cursor"] = cursor


def find_stale(journal_filter: str | None = None, force: bool = False) -> list[dict]:
    """Articles whose CrossRef record was deposited after Pinakes harvested its references."""
    from db import get_conn
    from journals import CROSSREF_JOURNALS

    stale: list[dict] = []
    for j in CROSSREF_JOURNALS:
        name, issn = j["name"], j["issn"]
        if journal_filter and name != journal_filter:
            continue
        with get_conn() as conn:
            conn.row_factory = sqlite3.Row
            rows = [dict(r) for r in conn.execute(
                "SELECT id, doi, references_fetched_at FROM articles "
                "WHERE journal=? AND doi IS NOT NULL AND references_fetched_at IS NOT NULL", (name,))]
        if not rows:
            continue
        if force:
            stale += rows
            log.info("%-60s %4d articles (forced)", name[:60], len(rows))
            continue
        oldest = min(_parse_ts(r["references_fetched_at"]) or datetime.now(timezone.utc) for r in rows)
        since = (oldest - timedelta(days=1)).strftime("%Y-%m-%d")
        try:
            deposited = _deposited_since(issn, since)
        except Exception as exc:  # noqa: BLE001 -- one journal's CrossRef trouble shouldn't stop the sweep
            log.warning("%s: CrossRef query failed (%s); skipping this run", name, exc)
            continue
        hits = []
        for r in rows:
            dep = deposited.get(r["doi"].strip().lower())
            fetched = _parse_ts(r["references_fetched_at"])
            if dep and fetched and dep > fetched:
                hits.append(r)
        if hits:
            log.info("%-60s %4d of %d re-deposited since harvest", name[:60], len(hits), len(rows))
        stale += hits
    return stale


def run(journal: str | None = None, force: bool = False, dry_run: bool = False,
        max_articles: int = DEFAULT_MAX_ARTICLES) -> dict:
    import cite_fetcher as cf
    from db import get_doi_to_article_id_map, update_citation_counts

    if force and not journal:
        raise ValueError("--force needs --journal (it re-harvests every article of that journal)")
    stale = find_stale(journal, force)
    log.info("Articles to re-harvest: %d%s", len(stale), " (dry run)" if dry_run else "")
    if dry_run or not stale:
        return {"stale": len(stale), "harvested": 0, "citations": 0, "errors": 0}
    if len(stale) > max_articles:
        log.info("Capping this run at %d; the rest stay stale for the next run.", max_articles)
        stale = stale[:max_articles]

    doi_map = get_doi_to_article_id_map()
    harvested = citations = errors = 0
    for n, art in enumerate(stale, 1):
        try:
            inserted, _ = cf._process_article(art, doi_map)
            citations += inserted
            harvested += 1
        except cf.RateLimitError:
            log.warning("429 from CrossRef at %s; backing off 30s", art["doi"])
            time.sleep(30)
            continue
        except Exception as exc:  # noqa: BLE001
            errors += 1
            log.warning("ERR %s: %s", art["doi"], exc)
        if n % 100 == 0:
            log.info("  %d/%d re-harvested, %d citation rows", n, len(stale), citations)
        time.sleep(0.5)
    update_citation_counts()
    result = {"stale": len(stale), "harvested": harvested, "citations": citations, "errors": errors}
    log.info("Reference refresh: %s", result)
    return result


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)-7s  %(message)s",
                        datefmt="%Y-%m-%d %H:%M:%S")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="Re-harvest reference lists that changed on CrossRef since harvest.")
    p.add_argument("--journal", help="exact articles.journal name; default: every CrossRef journal")
    p.add_argument("--force", action="store_true", help="with --journal: re-harvest every article, ignore timestamps")
    p.add_argument("--dry-run", action="store_true", help="report what would be re-harvested, change nothing")
    p.add_argument("--max", type=int, default=DEFAULT_MAX_ARTICLES, help="cap on articles per run")
    a = p.parse_args()
    from db import init_db
    init_db()
    r = run(a.journal, a.force, a.dry_run, a.max)
    sys.exit(1 if r["errors"] else 0)
