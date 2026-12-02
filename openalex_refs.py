"""
openalex_refs.py — reference lists from OpenAlex, for articles whose publishers
deposit none.

Crossref has no reference lists for many of the journals Pinakes indexes, so
their articles never count as citing anything in the citation networks.
OpenAlex builds its own reference lists for some of them. A survey on
2026-12-02 measured, journal by journal, how many research articles OpenAlex
has a list for and how long those lists run. Only journals where at least 45%
have one, with a median of eight or more references, are used here. Elsewhere
the lists are too sparse or too short (College English 8%, CCC 12%,
Pedagogy's median is 2) and would skew rankings more than they inform them.

Rules
  * Only articles in OPENALEX_REF_JOURNALS that have no publisher reference
    list get OpenAlex rows. A publisher list always wins: when an article
    gains one (cite_fetcher, ref_refresh, a scrape), this script removes its
    OpenAlex rows, and cite_fetcher drops them itself when Crossref returns
    a list.
  * Rows carry ref_source = 'openalex'. raw_reference holds the cited work's
    metadata under Crossref's key names (article-title, author, year,
    journal-title, DOI) plus key = "openalex:W…", so the article page renders
    them like any other reference.
  * A cited work links to a Pinakes article by OpenAlex ID first, which
    reaches articles without DOIs (match_method 'openalex'), then by DOI
    ('doi').
  * References dated more than a year after the citing article are dropped:
    they are later editions or bad matches.
  * Each run recomputes every eligible article's list and rewrites only the
    articles whose list changed. It ends with update_citation_counts().

Runs weekly as step 16 of weekly_maintenance.py, after OpenAlex enrichment
and before reference matching. Needs OPENALEX_API_KEY.

Usage:
  python openalex_refs.py                       # dry run: report what would change
  python openalex_refs.py --apply
  python openalex_refs.py --apply --journal "Writing Center Journal"
  python openalex_refs.py --remove-all          # take every OpenAlex row out again
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import time

import openalex_client
from db import get_conn, init_db, update_citation_counts

log = logging.getLogger(__name__)

# Journals whose OpenAlex reference lists are full enough to use, from the
# 2026-12-02 survey: share of research articles with a list, median length.
OPENALEX_REF_JOURNALS = (
    "Rhetoric of Health and Medicine",                    # 99%, 31
    "Res Rhetorica",                                      # 98%, 12
    "Prompt: A Journal of Academic Writing Assignments",  # 93%, 8
    "Journal of Academic Writing",                        # 93%, 15.5
    "Peitho",                                             # 84%, 14
    "Poroi",                                              # 76%, 11.5
    "Writing Center Journal",                             # 70%, 12
    "Writing and Pedagogy",                               # 68%, 26
    "Community Literacy Journal",                         # 58%, 12
    "Research in the Teaching of English",                # 48%, 21
)

SOURCE = "openalex"
BATCH = 50                # OpenAlex OR-filters take up to 50 values
META_CACHE_DAYS = 90      # bibliographic metadata of cited works rarely changes
_WORK_FIELDS = "id,doi,publication_year,referenced_works"
_META_FIELDS = "id,doi,display_name,publication_year,authorships,primary_location"


def _wid(value) -> str | None:
    m = re.search(r"(W\d+)", value or "")
    return m.group(1) if m else None


def _doi(value) -> str | None:
    v = (value or "").strip().lower()
    v = re.sub(r"^https?://(dx\.)?doi\.org/", "", v)
    return v if v.startswith("10.") else None


def _year(pub_date) -> int | None:
    s = (pub_date or "")[:4]
    return int(s) if s.isdigit() else None


def _batched(values, field, select):
    """GET /works filtered on `field` in batches; yields result dicts."""
    vals = [v for v in values if v and "|" not in v and "," not in v]
    for i in range(0, len(vals), BATCH):
        chunk = vals[i:i + BATCH]
        data = openalex_client.get_json("/works", {
            "filter": f"{field}:" + "|".join(chunk),
            "per-page": BATCH, "select": select,
        }, timeout=30)
        for w in (data or {}).get("results", []):
            yield w
        time.sleep(0.1)


def eligible_articles(conn, journal=None):
    """Allowlisted articles that have no publisher reference list."""
    names = (journal,) if journal else OPENALEX_REF_JOURNALS
    marks = ",".join("?" * len(names))
    return [dict(r) for r in conn.execute(f"""
        SELECT a.id, a.doi, a.openalex_id, a.pub_date
        FROM articles a
        WHERE a.journal IN ({marks})
          AND ((a.openalex_id IS NOT NULL AND a.openalex_id != '') OR a.doi LIKE '10.%')
          AND NOT EXISTS (SELECT 1 FROM citations c
                          WHERE c.source_article_id = a.id
                            AND (c.ref_source IS NULL OR c.ref_source != ?))
    """, (*names, SOURCE)).fetchall()]


def fetch_reference_lists(articles):
    """{article id: [referenced W ids]} for the articles OpenAlex knows."""
    by_wid, by_doi = {}, {}
    for a in articles:
        w = _wid(a["openalex_id"])
        if w:
            by_wid[w] = a["id"]
        elif _doi(a["doi"]):
            by_doi[_doi(a["doi"])] = a["id"]
    found = {}
    for w in _batched(list(by_wid), "openalex_id", _WORK_FIELDS):
        if _wid(w["id"]) in by_wid:
            found[by_wid[_wid(w["id"])]] = [_wid(x) for x in w.get("referenced_works") or [] if _wid(x)]
    for w in _batched(list(by_doi), "doi", _WORK_FIELDS):
        if _doi(w.get("doi")) in by_doi:
            found[by_doi[_doi(w["doi"])]] = [_wid(x) for x in w.get("referenced_works") or [] if _wid(x)]
    return found


def _slim_meta(w) -> dict:
    auth = w.get("authorships") or []
    first = ((auth[0].get("author") or {}).get("display_name") or "") if auth else ""
    if first and len(auth) > 1:
        first += " et al."
    src = ((w.get("primary_location") or {}).get("source") or {}).get("display_name") or ""
    return {"doi": _doi(w.get("doi")), "title": w.get("display_name") or "",
            "year": w.get("publication_year"), "author": first, "journal": src}


def resolve_metadata(wids):
    """{W id: slim metadata} for cited works, from the cache or OpenAlex."""
    wids = sorted(set(wids))
    cached = openalex_client.cache_get_many((f"work-meta:{w}" for w in wids),
                                            max_age_days=META_CACHE_DAYS)
    meta = {w: cached[f"work-meta:{w}"] for w in wids if f"work-meta:{w}" in cached}
    todo = [w for w in wids if w not in meta]
    fresh = {}
    for w in _batched(todo, "openalex_id", _META_FIELDS):
        slim = _slim_meta(w)
        meta[_wid(w["id"])] = slim
        fresh[f"work-meta:{_wid(w['id'])}"] = slim
        if len(fresh) >= 2000:            # save progress in large transactions
            openalex_client.cache_put_many(fresh)
            fresh = {}
    openalex_client.cache_put_many(fresh)
    return meta


def build_rows(article, refs, meta, pinakes_by_wid, pinakes_by_doi, pinakes_years=None):
    """The rows to store for one article, in OpenAlex's order."""
    rows, seen = [], set()
    year = _year(article["pub_date"])
    for w in refs:
        if w in seen:
            continue
        seen.add(w)
        m = meta.get(w) or {}
        target, method = pinakes_by_wid.get(w), "openalex"
        if target is None and m.get("doi"):
            target, method = pinakes_by_doi.get(m["doi"]), "doi"
        if target == article["id"]:
            continue
        ref_year = m.get("year") or (pinakes_years or {}).get(target)
        if year and ref_year and ref_year > year + 1:
            continue
        if target is None and not m:
            continue                          # OpenAlex couldn't describe it
        raw = {"key": f"openalex:{w}", "source": SOURCE}
        if m.get("title"):
            raw["article-title"] = m["title"]
        if m.get("author"):
            raw["author"] = m["author"]
        if m.get("year"):
            raw["year"] = str(m["year"])
        if m.get("journal"):
            raw["journal-title"] = m["journal"]
        if m.get("doi"):
            raw["DOI"] = m["doi"]
        rows.append({"target_doi": m.get("doi"), "target_article_id": target,
                     "match_method": method if target is not None else None, "raw": raw})
    return rows


def _existing_keys(conn, article_id):
    keys = set()
    for (raw,) in conn.execute("SELECT raw_reference FROM citations WHERE source_article_id = ? "
                               "AND ref_source = ?", (article_id, SOURCE)):
        try:
            keys.add(json.loads(raw).get("key"))
        except (TypeError, ValueError):
            keys.add(None)
    return keys


def run(apply=False, journal=None):
    """Sync OpenAlex reference rows. Returns a summary dict."""
    init_db()
    stats = {"eligible": 0, "openalex_lists": 0, "articles_written": 0, "rows_written": 0,
             "in_index_links": 0, "articles_cleared": 0, "rows_removed": 0}
    if not openalex_client.api_key():
        raise RuntimeError("OPENALEX_API_KEY is not set; OpenAlex refuses bulk requests without one.")

    with get_conn() as conn:
        # Superseded or no longer allowlisted: articles that now have a
        # publisher list, or are outside the allowlist, lose their OpenAlex rows.
        marks = ",".join("?" * len(OPENALEX_REF_JOURNALS))
        stale = [r[0] for r in conn.execute(f"""
            SELECT DISTINCT c.source_article_id FROM citations c
            JOIN articles a ON a.id = c.source_article_id
            WHERE c.ref_source = ?
              AND (a.journal NOT IN ({marks})
                   OR EXISTS (SELECT 1 FROM citations p WHERE p.source_article_id = c.source_article_id
                              AND (p.ref_source IS NULL OR p.ref_source != ?)))
        """, (SOURCE, *OPENALEX_REF_JOURNALS, SOURCE))]
        articles = eligible_articles(conn, journal)
        pinakes_by_wid, pinakes_by_doi, pinakes_years = {}, {}, {}
        for aid, doi, oid, pub in conn.execute("SELECT id, doi, openalex_id, pub_date FROM articles"):
            pinakes_years[aid] = _year(pub)
            if _wid(oid):
                pinakes_by_wid[_wid(oid)] = aid
            if _doi(doi):
                pinakes_by_doi[_doi(doi)] = aid
    stats["eligible"] = len(articles)

    lists = fetch_reference_lists(articles)
    lists = {aid: refs for aid, refs in lists.items() if refs}
    stats["openalex_lists"] = len(lists)
    meta = resolve_metadata(w for refs in lists.values() for w in refs if w not in pinakes_by_wid)

    by_id = {a["id"]: a for a in articles}
    planned = {aid: build_rows(by_id[aid], refs, meta, pinakes_by_wid, pinakes_by_doi, pinakes_years)
               for aid, refs in lists.items()}

    with get_conn() as conn:
        for aid in stale:
            n = conn.execute("SELECT COUNT(*) FROM citations WHERE source_article_id = ? AND ref_source = ?",
                             (aid, SOURCE)).fetchone()[0]
            stats["articles_cleared"] += 1
            stats["rows_removed"] += n
            if apply:
                conn.execute("DELETE FROM citations WHERE source_article_id = ? AND ref_source = ?",
                             (aid, SOURCE))
        # Eligible articles OpenAlex no longer lists references for.
        for a in articles:
            if a["id"] not in planned and _existing_keys(conn, a["id"]):
                stats["articles_cleared"] += 1
                stats["rows_removed"] += len(_existing_keys(conn, a["id"]))
                if apply:
                    conn.execute("DELETE FROM citations WHERE source_article_id = ? AND ref_source = ?",
                                 (a["id"], SOURCE))
        for aid, rows in planned.items():
            stats["in_index_links"] += sum(1 for r in rows if r["target_article_id"] is not None)
            if {r["raw"]["key"] for r in rows} == _existing_keys(conn, aid):
                continue
            stats["articles_written"] += 1
            if not apply:
                stats["rows_written"] += len(rows)
                continue
            conn.execute("DELETE FROM citations WHERE source_article_id = ? AND ref_source = ?",
                         (aid, SOURCE))
            for i, r in enumerate(rows):
                stats["rows_written"] += conn.execute("""
                    INSERT OR IGNORE INTO citations
                        (source_article_id, target_doi, target_article_id, raw_reference,
                         ord, match_method, ref_source)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (aid, r["target_doi"], r["target_article_id"], json.dumps(r["raw"]),
                      i, r["match_method"], SOURCE)).rowcount
        if apply and (stats["articles_written"] or stats["articles_cleared"]):
            update_citation_counts(conn)
        conn.commit()

    log.info("OpenAlex references%s: %s", "" if apply else " (dry run)", stats)
    return stats


def remove_all():
    """Delete every OpenAlex reference row and recount. Step 16 adds them back
    on its next run unless OPENALEX_REF_JOURNALS is emptied or the step is
    dropped from the maintenance list."""
    init_db()
    with get_conn() as conn:
        n = conn.execute("DELETE FROM citations WHERE ref_source = ?", (SOURCE,)).rowcount
        if n:
            update_citation_counts(conn)
        conn.commit()
    return {"rows_removed": n}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the rows (default: dry run)")
    ap.add_argument("--journal", choices=OPENALEX_REF_JOURNALS, help="limit to one journal")
    ap.add_argument("--remove-all", action="store_true",
                    help="delete every OpenAlex reference row and recount")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    stats = remove_all() if args.remove_all else run(apply=args.apply, journal=args.journal)
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
