"""fix_records_2026_12.py: the 2026-12-02 record cleanup.

Each test builds the records the script expects (keyed by DOI, as on the
server), runs it, and checks the database afterwards.
"""

import pathlib
import re

import db
from db import get_conn

import fix_records_2026_12 as fix

TPC, CDQ, CLJ = fix.TPC, fix.CDQ, fix.CLJ

SWARTZ_TITLE = ("Biodigital Literacy through Intimate Data: User Perceptions of "
                "FemTech and Pelvic Floor Training Devices")
PHANTOM, ORIGINAL = "10.1145/3563890.3713051", "10.1145/3655727.3655735"


def _article(conn, doi, journal, title="A title", pub_date="2024-06-01", authors="A. Author"):
    conn.execute(
        "INSERT INTO articles (url, doi, title, authors, pub_date, journal, source) "
        "VALUES (?, ?, ?, ?, ?, ?, 'crossref')",
        (f"https://doi.org/{doi}", doi, title, authors, pub_date, journal))
    return conn.execute("SELECT id FROM articles WHERE doi = ?", (doi,)).fetchone()[0]


def _ref(conn, source, target=None, target_doi=None, raw="ref", ord_=None):
    conn.execute(
        "INSERT INTO citations (source_article_id, target_article_id, target_doi, raw_reference, ord) "
        "VALUES (?, ?, ?, ?, ?)", (source, target, target_doi, raw, ord_))


def _reference_list(conn, source, other, doi_less=3):
    """A deposit's list: one link to `other`, one unlinked DOI, `doi_less` DOI-less entries."""
    _ref(conn, source, target=other, target_doi="10.9999/other", ord_=1)
    _ref(conn, source, target_doi="10.9999/elsewhere", ord_=2)
    for i in range(doi_less):
        _ref(conn, source, raw=f"Book {i}", ord_=3 + i)


def _run(apply):
    conn = get_conn()
    try:
        return fix.run(conn, apply=apply)
    finally:
        conn.close()


def _q(sql, *params):
    with get_conn() as conn:
        return conn.execute(sql, params).fetchone()


def _cdq_pair(conn):
    """Swartz twice, as on the server: the phantom and the original carry the
    same deposit's reference list, and a Peitho article cites the phantom."""
    other = _article(conn, "10.9999/other", "Peitho", title="Cited elsewhere")
    citer = _article(conn, "10.9999/citer", "Peitho", title="Citing article")
    phantom = _article(conn, PHANTOM, CDQ, SWARTZ_TITLE, "2024-09-01", "Haley Swartz")
    original = _article(conn, ORIGINAL, CDQ, SWARTZ_TITLE, "2024-06-01", "Haley Swartz")
    _reference_list(conn, phantom, other)
    _reference_list(conn, original, other)
    _ref(conn, citer, target=phantom, target_doi=PHANTOM, ord_=1)
    for aid in (phantom, original):
        conn.execute("INSERT INTO author_article_affiliations (article_id, author_name) "
                     "VALUES (?, 'Haley Swartz')", (aid,))
    db.update_citation_counts(conn)
    conn.commit()
    return phantom, original, citer, other


# -- the data tables ------------------------------------------------------------

def test_tables_describe_what_the_docstring_says():
    assert len(fix.TDSC_DOIS) == 8
    assert all(d.startswith("10.1109/tdsc.2005.") for d in fix.TDSC_DOIS)
    assert len(fix.CDQ_PHANTOMS) == 24
    assert all(re.fullmatch(r"10\.1145/3563890\.37130\d\d", p) for p in fix.CDQ_PHANTOMS)
    assert all(not o.startswith("10.1145/3563890.") for o in fix.CDQ_PHANTOMS.values())
    assert len(set(fix.CDQ_PHANTOMS.values())) == 24
    assert len(fix.CLJ_DATES) == 86
    assert fix.CLJ_DATES["10.25148/clj.11.1.009250"] == ("2021-02-09", "2016-10-01")
    for doi, (old, new) in fix.CLJ_DATES.items():
        assert doi == doi.lower()
        assert re.fullmatch(r"\d{4}-\d\d-\d\d", old) and re.fullmatch(r"\d{4}-\d\d-\d\d", new)
        assert old[:4] != new[:4] or doi.startswith(("10.25148/14.2", "10.25148//clj.14.2",
                                                     "10.25148/clj.14.2"))


def test_script_is_ascii_for_the_powershell_pipe():
    # Windows PowerShell 5.1 pipes text to a native program as ASCII, so any
    # other character would reach python as "?".
    src = pathlib.Path(fix.__file__).read_bytes()
    assert all(b < 128 for b in src)


# -- 1. IEEE TDSC -------------------------------------------------------------

def test_tdsc_records_removed_with_their_lists_and_blocklisted(fixture_db):
    with get_conn() as conn:
        keep = _article(conn, "10.1109/tpc.2005.844", TPC, "A real TPC article")
        tdsc = _article(conn, "10.1109/tdsc.2005.26", TPC, "Remote Physical Device Fingerprinting")
        for i in range(37):
            _ref(conn, tdsc, raw=f"ref {i}", ord_=i)
        conn.execute("INSERT INTO openalex_fetch_log (article_id, status) VALUES (?, 'ok')", (tdsc,))

    s = _run(apply=True)

    assert s["tdsc_removed"] == 1 and s["articles_removed"] == 1
    assert s["publisher_rows_lost"] == 37
    assert _q("SELECT COUNT(*) FROM articles WHERE id = ?", tdsc)[0] == 0
    assert _q("SELECT COUNT(*) FROM citations WHERE source_article_id = ?", tdsc)[0] == 0
    assert _q("SELECT COUNT(*) FROM openalex_fetch_log WHERE article_id = ?", tdsc)[0] == 0
    assert _q("SELECT COUNT(*) FROM articles WHERE id = ?", keep)[0] == 1
    # A full re-fetch can't bring it back.
    assert db.upsert_article("https://doi.org/10.1109/tdsc.2005.26", "10.1109/tdsc.2005.26",
                             "Remote Physical Device Fingerprinting", "x", None,
                             "2005-02-01", TPC, "crossref") == 0


def test_tdsc_doi_under_another_journal_is_left_alone(fixture_db):
    with get_conn() as conn:
        _article(conn, "10.1109/tdsc.2005.15", "Some Other Journal")
    assert _run(apply=True)["tdsc_removed"] == 0
    assert _q("SELECT COUNT(*) FROM articles WHERE doi = '10.1109/tdsc.2005.15'")[0] == 1


# -- 2. Phantom CDQ copies ----------------------------------------------------

def test_phantom_merged_into_original(fixture_db):
    with get_conn() as conn:
        phantom, original, citer, other = _cdq_pair(conn)
    original_list = _q("SELECT COUNT(*) FROM citations WHERE source_article_id = ?", original)[0]

    s = _run(apply=True)

    assert s["cdq_merged"] == 1 and s["articles_removed"] == 1
    assert _q("SELECT COUNT(*) FROM articles WHERE id = ?", phantom)[0] == 0
    # The original's list is untouched: the phantom's DOI-less entries were not
    # moved onto it (no uniqueness guard would have stopped them).
    assert _q("SELECT COUNT(*) FROM citations WHERE source_article_id = ?", original)[0] == original_list
    # The Peitho reference to the phantom DOI now points at the original.
    assert _q("SELECT target_article_id FROM citations WHERE source_article_id = ?", citer)[0] == original
    assert _q("SELECT internal_cited_by_count FROM articles WHERE id = ?", original)[0] == 1
    assert _q("SELECT internal_cited_by_count FROM articles WHERE id = ?", other)[0] == 1
    assert _q("SELECT COUNT(*) FROM author_article_affiliations WHERE article_id = ?", original)[0] == 1
    assert _q("SELECT COUNT(*) FROM author_article_affiliations WHERE article_id = ?", phantom)[0] == 0
    # Its own five-row list is what check_citations will call lost.
    assert s["publisher_rows_lost"] == 5
    assert db.upsert_article(f"https://doi.org/{PHANTOM}", PHANTOM, SWARTZ_TITLE, "x", None,
                             "2024-09-01", CDQ, "crossref") == 0


def test_phantom_list_moves_when_original_has_none(fixture_db):
    with get_conn() as conn:
        other = _article(conn, "10.9999/other", "Peitho")
        phantom = _article(conn, PHANTOM, CDQ, SWARTZ_TITLE, "2024-09-01")
        original = _article(conn, ORIGINAL, CDQ, SWARTZ_TITLE, "2024-06-01")
        _reference_list(conn, phantom, other)
        conn.execute("UPDATE articles SET references_fetched_at = '2026-05-12' WHERE id = ?", (phantom,))

    s = _run(apply=True)

    assert _q("SELECT COUNT(*) FROM citations WHERE source_article_id = ?", original)[0] == 5
    assert _q("SELECT references_fetched_at FROM articles WHERE id = ?", original)[0] == "2026-05-12"
    # Moved rows change their citing article, so check_citations counts them too.
    assert s["publisher_rows_lost"] == 5


def test_phantom_keeps_nothing_that_describes_the_copy(fixture_db):
    with get_conn() as conn:
        _article(conn, PHANTOM, CDQ, SWARTZ_TITLE, "2024-09-01")
        original = _article(conn, ORIGINAL, CDQ, SWARTZ_TITLE, "2024-06-01")
        conn.execute("UPDATE articles SET volume = '12', issue = '3', openalex_id = 'W1', "
                     "abstract = 'From the copy' WHERE doi = ?", (PHANTOM,))
    _run(apply=True)
    row = _q("SELECT volume, issue, openalex_id, abstract, pub_date FROM articles WHERE id = ?", original)
    assert tuple(row) == (None, None, None, "From the copy", "2024-06-01")


def test_phantom_with_a_different_title_is_skipped(fixture_db):
    with get_conn() as conn:
        _article(conn, PHANTOM, CDQ, "Something else entirely")
        _article(conn, ORIGINAL, CDQ, SWARTZ_TITLE)
    s = _run(apply=True)
    assert s["cdq_merged"] == 0
    assert any("SKIPPED" in line for line in dict(s["sections"])["2. Phantom CDQ 12.3 copies"])
    assert _q("SELECT COUNT(*) FROM articles WHERE journal = ?", CDQ)[0] == 2


# -- 3. CLJ dates -------------------------------------------------------------

def test_clj_dates_corrected_only_where_expected(fixture_db):
    with get_conn() as conn:
        _article(conn, "10.25148/clj.11.1.009250", CLJ, pub_date="2021-02-09")
        _article(conn, "10.25148//clj.14.2.009031", CLJ, pub_date="2020-12-18")
        # Someone already fixed this one by hand, to a different date: leave it.
        _article(conn, "10.25148/clj.11.1.009251", CLJ, pub_date="2016-09-15")
        _article(conn, "10.25148/clj.11.1.009299", CLJ, pub_date="2021-02-09")  # not in the table

    s = _run(apply=True)

    assert s["clj_dates"] == 2
    date = lambda d: _q("SELECT pub_date FROM articles WHERE doi = ?", d)[0]  # noqa: E731
    assert date("10.25148/clj.11.1.009250") == "2016-10-01"
    assert date("10.25148//clj.14.2.009031") == "2020-04-01"
    assert date("10.25148/clj.11.1.009251") == "2016-09-15"
    assert date("10.25148/clj.11.1.009299") == "2021-02-09"
    lines = dict(s["sections"])["3. Community Literacy Journal dates"]
    assert any("SKIPPED 10.25148/clj.11.1.009251" in line for line in lines)


def test_mixed_case_doi_matches(fixture_db):
    with get_conn() as conn:
        _article(conn, "10.25148/CLJ.11.1.009250", CLJ, pub_date="2021-02-09")
    assert _run(apply=True)["clj_dates"] == 1


# -- 4. Barlow ----------------------------------------------------------------

def test_barlow_is_reported_not_changed(fixture_db):
    with get_conn() as conn:
        aid = _article(conn, fix.BARLOW_DOI, "RhetNet", "Declaration of Independence for Cyberspace",
                       "1996-01-01", "John Perry Barlow")
        conn.execute("UPDATE articles SET crossref_cited_by_count = 498 WHERE id = ?", (aid,))
    s = _run(apply=True)
    assert _q("SELECT crossref_cited_by_count FROM articles WHERE id = ?", aid)[0] == 498
    assert "498" in dict(s["sections"])["4. RhetNet Barlow record (report only)"][0]


# -- the run as a whole -------------------------------------------------------

def _everything(conn):
    _article(conn, "10.1109/tdsc.2005.26", TPC, "Remote Physical Device Fingerprinting")
    _cdq_pair(conn)
    _article(conn, "10.25148/clj.11.1.009250", CLJ, pub_date="2021-02-09")


def _snapshot():
    with get_conn() as conn:
        return (conn.execute("SELECT id, doi, pub_date, internal_cited_by_count FROM articles "
                             "ORDER BY id").fetchall(),
                conn.execute("SELECT id, source_article_id, target_article_id FROM citations "
                             "ORDER BY id").fetchall(),
                conn.execute("SELECT doi FROM suppressed_articles ORDER BY doi").fetchall())


def test_dry_run_writes_nothing(fixture_db):
    with get_conn() as conn:
        _everything(conn)
    before = [list(map(tuple, t)) for t in _snapshot()]
    s = _run(apply=False)
    assert s["articles_removed"] == 2 and s["clj_dates"] == 1  # it reports what it would do
    assert [list(map(tuple, t)) for t in _snapshot()] == before


def test_second_run_finds_nothing_to_do(fixture_db):
    with get_conn() as conn:
        _everything(conn)
    _run(apply=True)
    after = [list(map(tuple, t)) for t in _snapshot()]
    s = _run(apply=True)
    assert (s["tdsc_removed"], s["cdq_merged"], s["clj_dates"], s["publisher_rows_lost"]) == (0, 0, 0, 0)
    assert [list(map(tuple, t)) for t in _snapshot()] == after
    assert any("already" in line for line in dict(s["sections"])["1. IEEE TDSC records under " + TPC])


def test_counts_and_search_index_stay_consistent(fixture_db):
    with get_conn() as conn:
        _everything(conn)
    s = _run(apply=True)
    assert s["fts_rows"] == s["article_rows"]
    with get_conn() as conn:
        stale = conn.execute(
            "WITH t AS (SELECT target_article_id AS id, COUNT(DISTINCT source_article_id) AS n "
            "FROM citations WHERE target_article_id IS NOT NULL GROUP BY 1) "
            "SELECT COUNT(*) FROM articles a LEFT JOIN t ON t.id = a.id "
            "WHERE COALESCE(a.internal_cited_by_count, 0) != COALESCE(t.n, 0)").fetchone()[0]
        orphans = conn.execute(
            "SELECT COUNT(*) FROM citations c WHERE NOT EXISTS "
            "(SELECT 1 FROM articles a WHERE a.id = c.source_article_id) OR "
            "(c.target_article_id IS NOT NULL AND NOT EXISTS "
            "(SELECT 1 FROM articles a WHERE a.id = c.target_article_id))").fetchone()[0]
    assert stale == 0 and orphans == 0
