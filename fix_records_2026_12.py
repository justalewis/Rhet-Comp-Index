"""fix_records_2026_12.py - clean up the bad records found on 2026-12-02.

Refreshing the site copy on 2026-12-02 turned up four problems. This script
fixes the first three and reports on the fourth.

1. IEEE TDSC articles filed under IEEE Transactions on Professional
   Communication. IEEE's March 2025 re-deposit of Transactions on Dependable
   and Secure Computing vol. 2 no. 2 gives its eight articles TPC's print ISSN
   (0361-1434), so the fetcher's issn: filter returned them. Two of them top
   the Origins and Unread Canon data stories. They are deleted with their
   reference lists and blocklisted in suppressed_articles, so no fetch brings
   them back. journals.ISSN_DOI_PATTERNS now refuses them at the fetchers too.

2. A phantom CDQ issue. In January 2025 ACM registered a second copy of every
   article in Communication Design Quarterly 12.1 and 12.2 inside the 11.1
   container (10.1145/3563890.3713033-.3713057), labelled vol. 12 no. 3. The
   real 12.3 is 10.1145/3658422.*. Each copy is merged into its original with
   dedupe_journal.apply_merge (citations to the copy move to the original),
   then blocklisted. Haley Swartz's "Biodigital Literacy through Intimate
   Data" (ids 90420 and 90453) is one of the 24.

3. Community Literacy Journal dates. FIU registered DOIs for volumes 11-14 in
   December 2020 to February 2021 and gave the registration date as the only
   publication date, so Crossref, and Pinakes, date those articles 2020-21.
   Issue 13.1 was registered with the year 2019; it is the Fall 2018 issue.
   One 5.1 article is registered as 2001 (the journal began in 2006). Each
   record gets the date FIU's journal archive (digitalscholarship.fiu.edu)
   gives the issue it appears in. Article 31815 is one of the 86.

4. RhetNet's reprint of Barlow's "Declaration" (10.37514/rnt-j.1996.3.6.21)
   carries about 500 Crossref citations. Crossref's reference matcher attached
   them to the reprint from references to the EFF original. Reported only.

Dry run by default; --apply commits. Everything happens in one transaction,
so a failure changes nothing, and a second run finds nothing to do. Every
change is keyed on DOI and checked against the record first: a record that
is missing, in another journal, or already changed is reported and skipped.

Run it from the app folder, which it imports db and dedupe_journal from, with
DB_PATH set:

    python fix_records_2026_12.py            # dry run: what would change
    python fix_records_2026_12.py --apply

It is ASCII and reads no files, so it can also be piped to python from the
app folder. Afterwards check_citations.py --backup reports one FAIL,
"publisher rows lost or altered since the backup": the deleted records' own
reference lists. This script prints the number to expect there.
"""

import argparse
import re
import sys

from db import get_conn
from db.articles import _delete_article_rows
from db.citations import update_citation_counts
from dedupe_journal import apply_merge, norm_title

ACTOR = "fix_records_2026_12.py"

TPC = "IEEE Transactions on Professional Communication"
TDSC_DOIS = (
    "10.1109/tdsc.2005.15",
    "10.1109/tdsc.2005.16",
    "10.1109/tdsc.2005.18",
    "10.1109/tdsc.2005.23",
    "10.1109/tdsc.2005.24",
    "10.1109/tdsc.2005.25",
    "10.1109/tdsc.2005.26",
    "10.1109/tdsc.2005.27",
)
TDSC_REASON = ("IEEE TDSC vol. 2 no. 2, deposited with TPC's ISSN 0361-1434; "
               "not a TPC article")

CDQ = "Communication Design Quarterly"
# Phantom copy -> the original it duplicates (same title, authors and pages).
CDQ_PHANTOMS = {
    "10.1145/3563890.3713033": "10.1145/3627691.3627692",
    "10.1145/3563890.3713034": "10.1145/3627691.3627693",
    "10.1145/3563890.3713035": "10.1145/3627691.3627694",
    "10.1145/3563890.3713036": "10.1145/3627691.3627695",
    "10.1145/3563890.3713037": "10.1145/3627691.3627696",
    "10.1145/3563890.3713038": "10.1145/3627691.3627697",
    "10.1145/3563890.3713039": "10.1145/3627691.3627698",
    "10.1145/3563890.3713040": "10.1145/3627691.3627699",
    "10.1145/3563890.3713041": "10.1145/3627691.3627700",
    "10.1145/3563890.3713042": "10.1145/3627691.3627701",
    "10.1145/3563890.3713044": "10.1145/3655727.3655728",
    "10.1145/3563890.3713045": "10.1145/3655727.3655729",
    "10.1145/3563890.3713046": "10.1145/3655727.3655730",
    "10.1145/3563890.3713047": "10.1145/3655727.3655731",
    "10.1145/3563890.3713048": "10.1145/3655727.3655732",
    "10.1145/3563890.3713049": "10.1145/3655727.3655733",
    "10.1145/3563890.3713050": "10.1145/3655727.3655734",
    "10.1145/3563890.3713051": "10.1145/3655727.3655735",
    "10.1145/3563890.3713052": "10.1145/3655727.3655736",
    "10.1145/3563890.3713053": "10.1145/3655727.3655737",
    "10.1145/3563890.3713054": "10.1145/3655727.3655738",
    "10.1145/3563890.3713055": "10.1145/3655727.3655739",
    "10.1145/3563890.3713056": "10.1145/3655727.3655740",
    "10.1145/3563890.3713057": "10.1145/3655727.3655741",
}
CDQ_REASON = ("ACM phantom CDQ 12.3 (10.1145/3563890.37130xx): a second DOI for "
              "a CDQ 12.1/12.2 article; merged into the original")
# What a phantom may lend its original, and only where the original is empty.
# Never its identifiers, counts or volume/issue, which describe the phantom.
CDQ_FILL_COLS = ("abstract", "authors", "keywords", "tags", "oa_url",
                 "oa_status", "references_fetched_at")

CLJ = "Community Literacy Journal"
# DOI -> (date Pinakes has, date FIU's archive gives the article's issue).
CLJ_DATES = {
    "10.25148/clj.5.1.009424": ("2001-10-01", "2010-10-01"),  # 5.1
    "10.25148/clj.11.1.009142": ("2021-02-09", "2016-10-01"),  # 11.1
    "10.25148/clj.11.1.009244": ("2021-02-09", "2016-10-01"),  # 11.1
    "10.25148/clj.11.1.009245": ("2021-02-09", "2016-10-01"),  # 11.1
    "10.25148/clj.11.1.009246": ("2021-02-09", "2016-10-01"),  # 11.1
    "10.25148/clj.11.1.009247": ("2021-02-09", "2016-10-01"),  # 11.1
    "10.25148/clj.11.1.009248": ("2021-02-09", "2016-10-01"),  # 11.1
    "10.25148/clj.11.1.009249": ("2021-02-09", "2016-10-01"),  # 11.1
    "10.25148/clj.11.1.009250": ("2021-02-09", "2016-10-01"),  # 11.1, id 31815
    "10.25148/clj.11.1.009251": ("2021-02-09", "2016-10-01"),  # 11.1
    "10.25148/clj.11.1.009252": ("2021-02-09", "2016-10-01"),  # 11.1
    "10.25148/clj.11.1.009253": ("2021-02-09", "2016-10-01"),  # 11.1
    "10.25148/clj.11.1.009254": ("2021-02-09", "2016-10-01"),  # 11.1
    "10.25148/clj.11.1.009255": ("2021-02-09", "2016-10-01"),  # 11.1
    "10.25148/clj.11.1.009256": ("2021-02-09", "2016-10-01"),  # 11.1
    "10.25148/clj.11.1.009257": ("2021-02-09", "2016-10-01"),  # 11.1
    "10.25148/clj.11.1.009258": ("2021-02-09", "2016-10-01"),  # 11.1
    "10.25148/clj.11.1.009259": ("2021-02-09", "2016-10-01"),  # 11.1
    "10.25148/clj.11.2.009136": ("2021-01-29", "2017-04-01"),  # 11.2
    "10.25148/clj.11.2.009137": ("2021-01-29", "2017-04-01"),  # 11.2
    "10.25148/clj.11.2.009139": ("2021-01-29", "2017-04-01"),  # 11.2
    "10.25148/clj.12.2.009243": ("2021-02-03", "2018-04-19"),  # 12.2
    "10.25148/clj.13.1.009084": ("2019-01-01", "2018-10-01"),  # 13.1
    "10.25148/clj.13.1.009085": ("2019-01-01", "2018-10-01"),  # 13.1
    "10.25148/clj.13.1.009086": ("2019-01-01", "2018-10-01"),  # 13.1
    "10.25148/clj.13.1.009087": ("2019-01-01", "2018-10-01"),  # 13.1
    "10.25148/clj.13.1.009088": ("2019-01-01", "2018-10-01"),  # 13.1
    "10.25148/clj.13.1.009089": ("2019-01-01", "2018-10-01"),  # 13.1
    "10.25148/clj.13.1.009090": ("2019-01-01", "2018-10-01"),  # 13.1
    "10.25148/clj.13.1.009091": ("2019-01-01", "2018-10-01"),  # 13.1
    "10.25148/clj.13.1.009092": ("2019-01-01", "2018-10-01"),  # 13.1
    "10.25148/clj.13.1.009093": ("2019-01-01", "2018-10-01"),  # 13.1
    "10.25148/clj.13.1.009094": ("2019-01-01", "2018-10-01"),  # 13.1
    "10.25148/clj.13.1.009095": ("2019-01-01", "2018-10-01"),  # 13.1
    # FIU places these two 13.1 DOIs in 13.2.
    "10.25148/clj.13.1.009065": ("2021-01-13", "2019-04-19"),  # 13.2
    "10.25148/clj.13.1.009067": ("2021-01-13", "2019-04-19"),  # 13.2
    "10.25148/clj.13.2.009066": ("2021-01-13", "2019-04-19"),  # 13.2
    "10.25148/clj.13.2.009068": ("2021-01-13", "2019-04-19"),  # 13.2
    "10.25148/clj.13.2.009069": ("2021-01-13", "2019-04-19"),  # 13.2
    "10.25148/clj.13.2.009070": ("2021-01-13", "2019-04-19"),  # 13.2
    "10.25148/clj.13.2.009071": ("2021-01-13", "2019-04-19"),  # 13.2
    "10.25148/clj.13.2.009072": ("2021-01-13", "2019-04-19"),  # 13.2
    "10.25148/clj.13.2.009073": ("2021-01-13", "2019-04-19"),  # 13.2
    "10.25148/clj.13.2.009074": ("2021-01-13", "2019-04-19"),  # 13.2
    "10.25148/clj.13.2.009075": ("2021-01-13", "2019-04-19"),  # 13.2
    "10.25148/clj.13.2.009076": ("2021-01-13", "2019-04-19"),  # 13.2
    "10.25148/clj.13.2.009077": ("2021-01-13", "2019-04-19"),  # 13.2
    "10.25148/clj.13.2.009078": ("2021-01-13", "2019-04-19"),  # 13.2
    "10.25148/clj.13.2.009079": ("2021-01-13", "2019-04-19"),  # 13.2
    "10.25148/clj.13.2.009080": ("2021-01-13", "2019-04-19"),  # 13.2
    "10.25148/clj.13.2.009081": ("2021-01-13", "2019-04-19"),  # 13.2
    "10.25148/clj.13.2.009082": ("2021-01-13", "2019-04-19"),  # 13.2
    "10.25148/clj.13.2.009083": ("2021-01-13", "2019-04-19"),  # 13.2
    "10.25148/clj.14.1.009051": ("2021-01-12", "2019-10-01"),  # 14.1
    "10.25148/clj.14.1.009052": ("2021-01-12", "2019-10-01"),  # 14.1
    "10.25148/clj.14.1.009053": ("2021-01-12", "2019-10-01"),  # 14.1
    "10.25148/clj.14.1.009054": ("2021-01-12", "2019-10-01"),  # 14.1
    "10.25148/clj.14.1.009055": ("2021-01-12", "2019-10-01"),  # 14.1
    "10.25148/clj.14.1.009056": ("2021-01-12", "2019-10-01"),  # 14.1
    "10.25148/clj.14.1.009057": ("2021-01-12", "2019-10-01"),  # 14.1
    "10.25148/clj.14.1.009058": ("2021-01-12", "2019-10-01"),  # 14.1
    "10.25148/clj.14.1.009059": ("2021-01-12", "2019-10-01"),  # 14.1
    "10.25148/clj.14.1.009060": ("2021-01-12", "2019-10-01"),  # 14.1
    "10.25148/clj.14.1.009061": ("2021-01-12", "2019-10-01"),  # 14.1
    "10.25148/clj.14.1.009062": ("2021-01-12", "2019-10-01"),  # 14.1
    "10.25148/clj.14.1.009063": ("2021-01-12", "2019-10-01"),  # 14.1
    "10.25148/clj.14.1.009064": ("2021-01-12", "2019-10-01"),  # 14.1
    # 14.2 as FIU registered it: two DOI shapes, one with a doubled slash.
    "10.25148//clj.14.2.009031": ("2020-12-18", "2020-04-01"),  # 14.2
    "10.25148/clj.14.2.009032": ("2020-12-18", "2020-04-01"),  # 14.2
    "10.25148/14.2.009033": ("2020-12-18", "2020-04-01"),  # 14.2
    "10.25148/14.2.009034": ("2020-12-18", "2020-04-01"),  # 14.2
    "10.25148/14.2.009035": ("2020-12-18", "2020-04-01"),  # 14.2
    "10.25148/14.2.009036": ("2020-12-18", "2020-04-01"),  # 14.2
    "10.25148/14.2.009037": ("2020-12-18", "2020-04-01"),  # 14.2
    "10.25148/14.2.009038": ("2020-12-18", "2020-04-01"),  # 14.2
    "10.25148/14.2.009039": ("2020-12-18", "2020-04-01"),  # 14.2
    "10.25148/14.2.009040": ("2020-12-18", "2020-04-01"),  # 14.2
    "10.25148/14.2.009041": ("2020-12-18", "2020-04-01"),  # 14.2
    "10.25148/14.2.009042": ("2020-12-18", "2020-04-01"),  # 14.2
    "10.25148/14.2.009043": ("2020-12-18", "2020-04-01"),  # 14.2
    "10.25148/14.2.009044": ("2020-12-18", "2020-04-01"),  # 14.2
    "10.25148/14.2.009045": ("2020-12-18", "2020-04-01"),  # 14.2
    "10.25148/14.2.009046": ("2020-12-18", "2020-04-01"),  # 14.2
    "10.25148/14.2.009047": ("2020-12-18", "2020-04-01"),  # 14.2
    "10.25148/14.2.009048": ("2020-12-18", "2020-04-01"),  # 14.2
    "10.25148/14.2.009049": ("2020-12-18", "2020-04-01"),  # 14.2
}

BARLOW_DOI = "10.37514/rnt-j.1996.3.6.21"

PUBLISHER_ROW = "(ref_source IS NULL OR ref_source != 'openalex')"


def _by_doi(conn, journal):
    """One journal's rows, keyed by lower-cased DOI."""
    return {r["doi"].lower(): dict(r) for r in conn.execute(
        "SELECT * FROM articles WHERE journal = ? AND doi IS NOT NULL AND doi != ''",
        (journal,))}


def _blocklist(conn, row, reason):
    """Keep a removed record out for good: upsert_article refuses a blocklisted
    DOI or URL, and resweep_suppressed_articles purges one after every fetch.
    The DOI is stored as the row spells it, because the resweep matches it
    exactly."""
    conn.execute(
        "INSERT OR IGNORE INTO suppressed_articles (doi, url, reason, created_by) "
        "VALUES (?, ?, ?, ?)", (row["doi"], row["url"], reason, ACTOR))


def _is_blocklisted(conn, doi):
    return conn.execute(
        "SELECT 1 FROM suppressed_articles WHERE lower(doi) = ?", (doi,)
    ).fetchone() is not None


def _publisher_rows(conn, ids):
    """{citation id: citing article id} for the publisher rows that touch `ids`,
    so the rows check_citations.py will call lost can be counted exactly."""
    out = {}
    for i in ids:
        for r in conn.execute(
                f"SELECT id, source_article_id FROM citations WHERE {PUBLISHER_ROW} "
                f"AND (source_article_id = ? OR target_article_id = ?)", (i, i)):
            out[r["id"]] = r["source_article_id"]
    return out


def fix_tdsc(conn, report):
    rows = _by_doi(conn, TPC)
    removed = []
    for doi in TDSC_DOIS:
        row = rows.get(doi)
        if row is None:
            report.append(f"  {doi}: not under {TPC}" +
                          (" (already removed and blocklisted)" if _is_blocklisted(conn, doi) else ""))
            continue
        refs = conn.execute("SELECT COUNT(*) FROM citations WHERE source_article_id = ?",
                            (row["id"],)).fetchone()[0]
        cited = conn.execute("SELECT COUNT(*) FROM citations WHERE target_article_id = ?",
                             (row["id"],)).fetchone()[0]
        _blocklist(conn, row, TDSC_REASON)
        _delete_article_rows(conn, row["id"])
        removed.append(row["id"])
        report.append(f"  removed #{row['id']} {doi} ({refs} references, cited {cited} times): "
                      f"{row['title'][:60]}")
    return removed


def fix_cdq(conn, report):
    rows = _by_doi(conn, CDQ)
    merged = []
    for phantom_doi, original_doi in CDQ_PHANTOMS.items():
        phantom, original = rows.get(phantom_doi), rows.get(original_doi)
        if phantom is None:
            report.append(f"  {phantom_doi}: not in {CDQ}" +
                          (" (already merged and blocklisted)" if _is_blocklisted(conn, phantom_doi) else ""))
            continue
        if original is None:
            report.append(f"  SKIPPED {phantom_doi}: its original {original_doi} is not in {CDQ}")
            continue
        if norm_title(phantom["title"]) != norm_title(original["title"]):
            report.append(f"  SKIPPED {phantom_doi}: title differs from {original_doi}")
            continue
        own = conn.execute("SELECT COUNT(*) FROM citations WHERE source_article_id = ?",
                           (phantom["id"],)).fetchone()[0]
        has_list = conn.execute("SELECT COUNT(*) FROM citations WHERE source_article_id = ?",
                                (original["id"],)).fetchone()[0]
        incoming = conn.execute("SELECT COUNT(*) FROM citations WHERE target_article_id = ?",
                                (phantom["id"],)).fetchone()[0]
        if has_list:
            # The original carries the same deposit's list. apply_merge would
            # move the phantom's DOI-less references onto it (no uniqueness
            # guard covers those), doubling them, so drop the copy's list here.
            conn.execute("DELETE FROM citations WHERE source_article_id = ?", (phantom["id"],))
        apply_merge(conn, original, phantom, CDQ_FILL_COLS)
        _blocklist(conn, phantom, CDQ_REASON)
        merged.append(phantom["id"])
        list_note = (f"its {own} references dropped (original has {has_list})" if has_list
                     else f"its {own} references moved to the original")
        report.append(f"  merged #{phantom['id']} {phantom_doi} -> #{original['id']} {original_doi}; "
                      f"{list_note}; {incoming} citing reference(s) repointed")
    return merged


def fix_clj_dates(conn, report):
    rows = _by_doi(conn, CLJ)
    changed = 0
    for doi, (old, new) in CLJ_DATES.items():
        row = rows.get(doi)
        if row is None:
            report.append(f"  SKIPPED {doi}: not in {CLJ}")
        elif row["pub_date"] == new:
            report.append(f"  {doi}: already {new}")
        elif row["pub_date"] != old:
            report.append(f"  SKIPPED {doi} (#{row['id']}): dated {row['pub_date']}, expected {old}")
        else:
            conn.execute("UPDATE articles SET pub_date = ? WHERE id = ?", (new, row["id"]))
            changed += 1
    report.append(f"  {changed} of {len(CLJ_DATES)} dates corrected")
    return changed


def barlow_report(conn, report):
    # SELECT *: openalex_cited_by_count is added by the enrichment job, not init_db.
    row = conn.execute("SELECT * FROM articles WHERE lower(doi) = ?", (BARLOW_DOI,)).fetchone()
    if row is None:
        report.append(f"  {BARLOW_DOI}: not in the index")
        return
    row = dict(row)
    report.append(
        f"  #{row['id']} {BARLOW_DOI}: Crossref cited-by {row.get('crossref_cited_by_count')}, "
        f"OpenAlex {row.get('openalex_cited_by_count')}, cited inside Pinakes "
        f"{row.get('internal_cited_by_count')}. No change: the counts belong to the "
        f"EFF original, which has no DOI; this needs a decision.")


def run(conn, apply=False):
    """Make every fix inside one transaction on `conn`; commit only if
    `apply`, otherwise roll back. Returns a summary dict."""
    tdsc_ids = [r["id"] for d, r in _by_doi(conn, TPC).items() if d in TDSC_DOIS]
    cdq_ids = [r["id"] for d, r in _by_doi(conn, CDQ).items() if d in CDQ_PHANTOMS]
    before = _publisher_rows(conn, tdsc_ids + cdq_ids)
    articles_before = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]

    sections = []
    try:
        tdsc, cdq, clj = [], [], []
        removed = fix_tdsc(conn, tdsc)
        merged = fix_cdq(conn, cdq)
        dates = fix_clj_dates(conn, clj)
        barlow = []
        barlow_report(conn, barlow)
        # Deleted and repointed rows leave the cached per-article counts stale.
        update_citation_counts(conn)

        lost = 0
        for cid, source in before.items():
            now = conn.execute("SELECT source_article_id FROM citations WHERE id = ?",
                               (cid,)).fetchone()
            if now is None or now[0] != source:
                lost += 1
        summary = {
            "tdsc_removed": len(removed),
            "cdq_merged": len(merged),
            "clj_dates": dates,
            "articles_removed": articles_before
            - conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0],
            "publisher_rows_lost": lost,
            "fts_rows": conn.execute("SELECT COUNT(*) FROM articles_fts").fetchone()[0],
            "article_rows": conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0],
        }
        sections = [("1. IEEE TDSC records under " + TPC, tdsc),
                    ("2. Phantom CDQ 12.3 copies", cdq),
                    ("3. Community Literacy Journal dates", clj),
                    ("4. RhetNet Barlow record (report only)", barlow)]
        if apply:
            conn.commit()
        else:
            conn.rollback()
    except Exception:
        conn.rollback()
        raise
    summary["sections"] = sections
    summary["applied"] = apply
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--apply", action="store_true",
                        help="commit the changes (default: dry run, nothing written)")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    from db import DB_PATH
    print(f"Database: {DB_PATH}")
    conn = get_conn()
    try:
        conn.execute("PRAGMA busy_timeout = 60000")
        if conn.execute("SELECT name FROM sqlite_master WHERE name = 'suppressed_articles'").fetchone() is None:
            sys.exit("No suppressed_articles table: this is not the Pinakes database "
                     "(is DB_PATH set?), or it predates migration v15.")
        s = run(conn, apply=args.apply)
    finally:
        conn.close()

    for title, lines in s["sections"]:
        print(f"\n{title}")
        for line in lines:
            print(line)
    print(f"\nArticles removed: {s['articles_removed']} "
          f"({s['tdsc_removed']} TDSC, {s['cdq_merged']} CDQ copies); "
          f"CLJ dates corrected: {s['clj_dates']}")
    print(f"FTS rows {s['fts_rows']} / article rows {s['article_rows']}"
          + ("" if s["fts_rows"] == s["article_rows"] else "  <-- MISMATCH: rebuild the FTS index"))
    if s["applied"]:
        print(f"\nCommitted. check_citations.py --backup should show one FAIL, "
              f"'publisher rows lost or altered since the backup', of exactly "
              f"{s['publisher_rows_lost']:,}: the removed records' own reference lists.")
    else:
        print(f"\nDRY RUN: nothing written. Applying would delete "
              f"{s['publisher_rows_lost']:,} publisher reference rows. "
              f"Re-run with --apply.")


if __name__ == "__main__":
    main()
