"""fix_author_strings.py - rewrite author strings as "Given Family; Given Family".

Every reader of articles.authors (bylines, citation formats, the author index,
author pages, the co-author network) splits the string on ";" and takes the
last word of each part as the surname. About 1,600 records broke that:

  - JAC, Journal of Response to Writing, and LiCS stored names inverted
    ("Robillard, Amy E"), so the byline read "Amy E" as the surname and the
    author index filed her under E.
  - Composition Forum and Writing Center Journal joined co-authors with commas
    and "and", so two to eight people counted as one author.
  - A few Crossref deposits and scrapes carried suffixes, "et al", lead-ins
    ("Edited by"), affiliations, or HTML entities inside the names.

upsert_article now normalizes authors on the way in (author_names.py), so new
records arrive in the right form. This script brings the existing rows into
line with the same function. Where one old name became one new name, it also
renames the OpenAlex affiliation rows for that article, so an author keeps
their institution.

Dry run by default; --apply commits. Everything happens in one transaction, so
a failure changes nothing, and a second run finds nothing to do.

Run it from the app folder with DB_PATH set:

    python fix_author_strings.py                       # dry run
    python fix_author_strings.py --report fixes.csv    # dry run + every change as CSV
    python fix_author_strings.py --apply
"""

import argparse
import csv
import sys
from collections import Counter

from author_names import normalize_authors
from db import get_conn

AFFILIATION_TABLES = ("author_article_affiliations", "article_author_institutions")


def _parts(authors):
    return [p.strip() for p in (authors or "").split(";") if p.strip()]


def _renames(old, new, from_crossref):
    """{old part: new name} for parts that became exactly one name."""
    new_parts = set(_parts(new))
    out = {}
    for part in _parts(old):
        one = normalize_authors(part, from_crossref=from_crossref)
        if one != part and ";" not in one and one in new_parts:
            out[part] = one
    return out


def _rename_affiliations(conn, article_id, renames):
    """Point affiliation rows at the new name. A row whose new name already
    has its own row is left alone (UPDATE OR IGNORE)."""
    n = 0
    for table in AFFILIATION_TABLES:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                        (table,)).fetchone() is None:
            continue
        for old, new in renames.items():
            n += conn.execute(
                f"UPDATE OR IGNORE {table} SET author_name = ? "
                "WHERE article_id = ? AND author_name = ?",
                (new, article_id, old)).rowcount
    return n


def run(conn, apply=False):
    """Rewrite every author string normalize_authors would change, inside one
    transaction on `conn`; commit only if `apply`. Returns a summary dict."""
    from redaction import apply_suppression

    changes = []
    affiliations = 0
    try:
        rows = conn.execute(
            "SELECT id, journal, source, authors FROM articles "
            "WHERE authors IS NOT NULL AND authors != ''").fetchall()
        for row in rows:
            old = row["authors"]
            crossref = row["source"] == "crossref"
            new = normalize_authors(old, from_crossref=crossref)
            if new == old:
                continue
            # A redacted name has to stay redacted in its new spelling.
            new = apply_suppression(new, conn=conn)
            conn.execute("UPDATE articles SET authors = ? WHERE id = ? AND authors = ?",
                         (new, row["id"], old))
            affiliations += _rename_affiliations(conn, row["id"],
                                                 _renames(old, new, crossref))
            changes.append((row["id"], row["journal"], old, new))
        summary = {
            "changes": changes,
            "by_journal": Counter(c[1] for c in changes),
            "affiliations": affiliations,
            "fts_rows": conn.execute("SELECT COUNT(*) FROM articles_fts").fetchone()[0],
            "article_rows": conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0],
        }
        if apply:
            conn.commit()
        else:
            conn.rollback()
    except Exception:
        conn.rollback()
        raise
    summary["applied"] = apply
    return summary


def write_report(path, changes):
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["article_id", "journal", "old_authors", "new_authors"])
        w.writerows(changes)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--apply", action="store_true",
                        help="commit the changes (default: dry run, nothing written)")
    parser.add_argument("--report", metavar="CSV",
                        help="write every change (id, journal, old, new) to this CSV")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    from db import DB_PATH
    print(f"Database: {DB_PATH}")
    conn = get_conn()
    try:
        conn.execute("PRAGMA busy_timeout = 60000")
        if conn.execute("SELECT name FROM sqlite_master WHERE name = 'articles'").fetchone() is None:
            sys.exit("No articles table: this is not the Pinakes database (is DB_PATH set?).")
        s = run(conn, apply=args.apply)
    finally:
        conn.close()

    print("\nAuthor strings rewritten, by journal:")
    for journal, n in s["by_journal"].most_common():
        print(f"  {n:5,}  {journal}")
    shown = Counter()
    print("\nExamples (up to 2 per journal):")
    for aid, journal, old, new in s["changes"]:
        if shown[journal] < 2:
            shown[journal] += 1
            print(f"  {aid}  {old}\n          -> {new}")
    if args.report:
        write_report(args.report, s["changes"])
        print(f"\nEvery change written to {args.report}")
    print(f"\nTotal: {len(s['changes']):,} articles; "
          f"{s['affiliations']:,} affiliation rows renamed to match")
    print(f"FTS rows {s['fts_rows']} / article rows {s['article_rows']}"
          + ("" if s["fts_rows"] == s["article_rows"] else "  <-- MISMATCH: rebuild the FTS index"))
    if s["applied"]:
        print("\nCommitted. Clear the Datastories cache and restart the service so "
              "the author index and co-author network rebuild.")
    else:
        print("\nDRY RUN: nothing written. Re-run with --apply.")


if __name__ == "__main__":
    main()
