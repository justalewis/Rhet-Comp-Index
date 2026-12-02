"""check_citations.py - read-only integrity check for the citations table.

Run it after any job that adds or repoints citations (openalex_refs.py,
ref_matcher.py, cite_fetcher.py). It opens the database read-only, so it is
safe to run while the site is up. With --backup it also compares the
publisher reference lists against a backup taken before the job: those rows
should come through unchanged, apart from new links.

    python check_citations.py [--db PATH] [--backup PATH]

Exits 0 when every check passes and 1 when any fails. Kept to ASCII and the
standard library so it can be pasted onto the server and run from anywhere.
"""

import argparse
import os
import sqlite3
import sys
import time
from pathlib import Path

# Must match openalex_refs.OPENALEX_REF_JOURNALS (a test keeps them in step).
OPENALEX_REF_JOURNALS = (
    "Rhetoric of Health and Medicine",
    "Res Rhetorica",
    "Prompt: A Journal of Academic Writing Assignments",
    "Journal of Academic Writing",
    "Peitho",
    "Poroi",
    "Writing Center Journal",
    "Writing and Pedagogy",
    "Community Literacy Journal",
    "Research in the Teaching of English",
)

OA = "c.ref_source = 'openalex'"
PUB = "(c.ref_source IS NULL OR c.ref_source != 'openalex')"


def _ro_uri(path):
    return Path(path).resolve().as_uri() + "?mode=ro"


class Report:
    def __init__(self):
        self.failed = 0

    def check(self, label, ok, value=""):
        if not ok:
            self.failed += 1
        print(f"  [{'PASS' if ok else 'FAIL'}] {label:<60} {value}")

    def zero(self, label, n):
        self.check(label, n == 0, f"{n:,}")

    def info(self, label, value):
        print(f"  [INFO] {label:<60} {value}")


def run(db_path, backup=None):
    started = time.time()
    conn = sqlite3.connect(_ro_uri(db_path), uri=True)

    def q(sql, *params):
        return conn.execute(sql, params).fetchone()[0]

    r = Report()
    print(f"Citation integrity check\nDatabase: {db_path}\n")

    print("Database")
    r.check("quick_check", q("PRAGMA quick_check") == "ok")
    cols = {row[1] for row in conn.execute("PRAGMA table_info(citations)")}
    r.check("citations has match_method and ref_source", {"match_method", "ref_source"} <= cols)
    if "ref_source" not in cols:
        print("\nThe ref_source column is missing, so the database predates migration v19."
              "\nStart the service once to migrate it, then run this again.")
        return 1
    r.check("index on ref_source",
            q("SELECT COUNT(*) FROM sqlite_master WHERE name = 'idx_citations_ref_source'") == 1)

    print("\nOpenAlex reference rows")
    marks = ",".join("?" * len(OPENALEX_REF_JOURNALS))
    r.zero("ref_source values other than 'openalex'",
           q("SELECT COUNT(*) FROM citations WHERE ref_source IS NOT NULL AND ref_source != 'openalex'"))
    r.zero("rows on articles outside the ten journals",
           q(f"SELECT COUNT(*) FROM citations c JOIN articles a ON a.id = c.source_article_id "
             f"WHERE {OA} AND a.journal NOT IN ({marks})", *OPENALEX_REF_JOURNALS))
    r.zero("articles holding both a publisher and an OpenAlex list",
           q(f"SELECT COUNT(DISTINCT c.source_article_id) FROM citations c WHERE {OA} AND EXISTS "
             f"(SELECT 1 FROM citations p WHERE p.source_article_id = c.source_article_id "
             f"AND (p.ref_source IS NULL OR p.ref_source != 'openalex'))"))
    r.zero("self-citations",
           q(f"SELECT COUNT(*) FROM citations c WHERE {OA} AND c.target_article_id = c.source_article_id"))
    r.zero("references without an openalex:W key",
           q(f"SELECT COUNT(*) FROM citations c WHERE {OA} AND (NOT json_valid(c.raw_reference) "
             f"OR json_extract(c.raw_reference, '$.key') NOT LIKE 'openalex:W%')"))
    r.zero("the same work listed twice in one article",
           q(f"SELECT COUNT(*) FROM (SELECT 1 FROM citations c WHERE {OA} GROUP BY c.source_article_id, "
             f"json_extract(c.raw_reference, '$.key') HAVING COUNT(*) > 1)"))
    r.zero("links with no match_method",
           q(f"SELECT COUNT(*) FROM citations c WHERE {OA} AND c.target_article_id IS NOT NULL "
             f"AND c.match_method IS NULL"))
    late = q(f"SELECT COUNT(*) FROM citations c JOIN articles s ON s.id = c.source_article_id "
             f"JOIN articles t ON t.id = c.target_article_id WHERE {OA} "
             f"AND CAST(substr(t.pub_date, 1, 4) AS INTEGER) > CAST(substr(s.pub_date, 1, 4) AS INTEGER) + 1")
    r.info("links to an article Pinakes dates 2+ years later", f"{late:,}")

    print("\nWhole citations table")
    r.zero("rows whose citing article is missing",
           q("SELECT COUNT(*) FROM citations c WHERE NOT EXISTS "
             "(SELECT 1 FROM articles a WHERE a.id = c.source_article_id)"))
    r.zero("links to a missing article",
           q("SELECT COUNT(*) FROM citations c WHERE c.target_article_id IS NOT NULL AND NOT EXISTS "
             "(SELECT 1 FROM articles a WHERE a.id = c.target_article_id)"))
    r.zero("articles whose cited-by count disagrees with the table",
           q("WITH t AS (SELECT target_article_id AS id, COUNT(DISTINCT source_article_id) AS n "
             "FROM citations WHERE target_article_id IS NOT NULL GROUP BY 1) "
             "SELECT COUNT(*) FROM articles a LEFT JOIN t ON t.id = a.id "
             "WHERE COALESCE(a.internal_cited_by_count, 0) != COALESCE(t.n, 0)"))
    r.zero("articles whose cites count disagrees with the table",
           q("WITH s AS (SELECT source_article_id AS id, COUNT(DISTINCT target_article_id) AS n "
             "FROM citations GROUP BY 1) "
             "SELECT COUNT(*) FROM articles a LEFT JOIN s ON s.id = a.id "
             "WHERE COALESCE(a.internal_cites_count, 0) != COALESCE(s.n, 0)"))
    # A reference left unlinked on purpose repeats a link its article already
    # makes (ref_matcher's "duplicates skipped"); anything else is a miss.
    doi_ids = dict(conn.execute(
        "SELECT lower(doi), id FROM articles WHERE doi IS NOT NULL AND doi != ''"))
    linked = set(conn.execute(
        "SELECT source_article_id, target_article_id FROM citations WHERE target_article_id IS NOT NULL"))
    r.zero("references carrying an indexed DOI but left unlinked", sum(
        1 for s, d in conn.execute("SELECT source_article_id, target_doi FROM citations "
                                   "WHERE target_article_id IS NULL AND target_doi IS NOT NULL")
        if d in doi_ids and doi_ids[d] != s and (s, doi_ids[d]) not in linked))

    if backup:
        if not os.path.exists(backup):
            print(f"\nNo backup at {backup}.")
            return 1
        print(f"\nAgainst the backup ({os.path.basename(backup)})")
        conn.execute("ATTACH DATABASE ? AS bak", (_ro_uri(backup),))
        bcols = {row[1] for row in conn.execute("PRAGMA bak.table_info(citations)")}
        bpub = "WHERE ref_source IS NULL OR ref_source != 'openalex'" if "ref_source" in bcols else ""
        b_rows = f"(SELECT * FROM bak.citations {bpub})"
        r.zero("publisher rows lost or altered since the backup",
               q(f"SELECT COUNT(*) FROM {b_rows} b LEFT JOIN main.citations m ON m.id = b.id "
                 f"WHERE m.id IS NULL OR m.ref_source IS NOT NULL "
                 f"OR m.source_article_id != b.source_article_id "
                 f"OR m.ord IS NOT b.ord OR m.raw_reference IS NOT b.raw_reference"))
        r.info("publisher rows, backup -> now",
               f"{q(f'SELECT COUNT(*) FROM {b_rows}'):,} -> "
               f"{q(f'SELECT COUNT(*) FROM citations c WHERE {PUB}'):,}")
        r.info("publisher links, backup -> now",
               f"{q(f'SELECT COUNT(target_article_id) FROM {b_rows}'):,} -> "
               f"{q(f'SELECT COUNT(c.target_article_id) FROM citations c WHERE {PUB}'):,}")
        r.info("publisher links repointed or dropped",
               f"{q(f'SELECT COUNT(*) FROM {b_rows} b JOIN main.citations m ON m.id = b.id WHERE b.target_article_id IS NOT NULL AND m.target_article_id IS NOT b.target_article_id'):,}")
        r.info("articles, backup -> now",
               f"{q('SELECT COUNT(*) FROM bak.articles'):,} -> {q('SELECT COUNT(*) FROM articles'):,}")

    print("\nTotals")
    for label, where in (("all", "1"), ("publisher", PUB), ("OpenAlex", OA)):
        rows, links, lists = conn.execute(
            f"SELECT COUNT(*), COUNT(c.target_article_id), COUNT(DISTINCT c.source_article_id) "
            f"FROM citations c WHERE {where}").fetchone()
        r.info(f"{label} rows / links / articles with a list", f"{rows:,} / {links:,} / {lists:,}")
    r.info("distinct citing -> cited article pairs",
           f"{q('SELECT COUNT(*) FROM (SELECT DISTINCT source_article_id, target_article_id FROM citations WHERE target_article_id IS NOT NULL)'):,}")
    methods = ", ".join(f"{m or 'legacy'} {n:,}" for m, n in conn.execute(
        "SELECT match_method, COUNT(*) FROM citations WHERE target_article_id IS NOT NULL "
        "GROUP BY 1 ORDER BY 2 DESC"))
    r.info("links by match method", methods)
    print("\n  OpenAlex lists by journal (articles / links to indexed articles)")
    for journal, n, links in conn.execute(
            f"SELECT a.journal, COUNT(DISTINCT c.source_article_id), COUNT(c.target_article_id) "
            f"FROM citations c JOIN articles a ON a.id = c.source_article_id WHERE {OA} "
            f"GROUP BY 1 ORDER BY 2 DESC"):
        print(f"    {journal:<52} {n:>6,} {links:>8,}")

    print(f"\n{'All checks passed.' if not r.failed else f'{r.failed} check(s) failed.'}"
          f" ({time.time() - started:.0f}s)")
    return 1 if r.failed else 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--db", default=os.environ.get("DB_PATH", "articles.db"))
    p.add_argument("--backup", help="a backup taken before the job, to compare publisher rows against")
    a = p.parse_args()
    sys.exit(run(a.db, a.backup))
