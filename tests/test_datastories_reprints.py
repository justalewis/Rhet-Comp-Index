"""Reprints in db.datastories.REPRINT_DOIS carry Crossref counts that belong to
the original work, so the outside-attention stories give them none."""

from db import get_conn
from db import datastories as ds

BARLOW = "10.37514/rnt-j.1996.3.6.21"


def _article(conn, doi, title, journal, crossref, internal=0):
    conn.execute(
        "INSERT INTO articles (url, doi, title, authors, pub_date, journal, source, "
        "crossref_cited_by_count, internal_cited_by_count) "
        "VALUES (?, ?, ?, 'A. Author', '1996-01-01', ?, 'crossref', ?, ?)",
        (f"https://doi.org/{doi}", doi, title, journal, crossref, internal))
    return conn.execute("SELECT id FROM articles WHERE doi = ?", (doi,)).fetchone()[0]


def _corpus(fixture_db):
    with get_conn() as conn:
        reprint = _article(conn, BARLOW, "Declaration of Independence for Cyberspace", "RhetNet", 498)
        canon = _article(conn, "10.9999/canon", "A widely cited article", "College English", 408, 2)
    return reprint, canon


def test_without_the_list_the_reprint_leads(fixture_db, monkeypatch):
    monkeypatch.setattr(ds, "REPRINT_DOIS", {})
    reprint, _ = _corpus(fixture_db)
    assert ds.ds_unread_canon()["articles"][0]["id"] == reprint


def test_unread_canon_leaves_out_the_reprint(fixture_db):
    reprint, canon = _corpus(fixture_db)
    ids = [a["id"] for a in ds.ds_unread_canon()["articles"]]
    assert canon in ids and reprint not in ids


def test_origins_top_sources_leave_out_the_reprint(fixture_db):
    reprint, canon = _corpus(fixture_db)
    with get_conn() as conn:
        conn.execute("UPDATE articles SET internal_cited_by_count = 0 WHERE id = ?", (canon,))
    # The undecorated function: the disk cache keys on row counts alone.
    out = ds.ds_origins_frontiers.__wrapped__()
    assert [a["id"] for a in out["notable"]["top_sources"]] == [canon]
    # Still a source: nothing in the index cites it.
    assert out["summary"]["n_sources"] == 2


def test_inside_outside_leaves_out_the_reprint(fixture_db):
    reprint, canon = _corpus(fixture_db)
    ids = [a["id"] for a in ds.ds_inside_outside()["articles"]]
    assert canon in ids and reprint not in ids


def test_the_record_and_its_count_are_untouched(fixture_db):
    reprint, _ = _corpus(fixture_db)
    ds.ds_unread_canon()
    with get_conn() as conn:
        assert conn.execute("SELECT crossref_cited_by_count FROM articles WHERE id = ?",
                            (reprint,)).fetchone()[0] == 498


def test_doi_case_does_not_matter(fixture_db):
    with get_conn() as conn:
        reprint = _article(conn, BARLOW.upper(), "Declaration", "RhetNet", 498)
    assert reprint not in [a["id"] for a in ds.ds_unread_canon()["articles"]]


def test_reprint_dois_are_lower_case():
    assert all(d == d.lower() and d.startswith("10.") for d in ds.REPRINT_DOIS)
