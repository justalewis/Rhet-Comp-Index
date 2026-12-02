"""Tests for ref_matcher.py: DOI links first, title-and-author links to
DOI-less articles second, and a DOI always outranking a title match."""

import json

import pytest

import db
import ref_matcher
from db import get_conn

MOORE = ("Moore, J. L. (2012). Mapping the questions: The state of writing-related "
         "transfer research. Composition Forum, 26.")


def _article(conn, aid, title, doi=None, year="2012", authors="Jessie L. Moore",
             journal="Composition Forum"):
    conn.execute(
        "INSERT INTO articles (id, url, doi, title, authors, pub_date, journal, source) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 'scrape')",
        (aid, f"https://example.org/a/{aid}", doi, title, authors, f"{year}-09-01", journal),
    )


def _cite(conn, src, raw, target_doi=None, target_id=None, method=None):
    cur = conn.execute(
        "INSERT INTO citations (source_article_id, target_doi, target_article_id, "
        "raw_reference, match_method) VALUES (?, ?, ?, ?, ?)",
        (src, target_doi, target_id, json.dumps(raw), method),
    )
    return cur.lastrowid


def _row(rid):
    with get_conn() as conn:
        return dict(conn.execute(
            "SELECT target_article_id, match_method FROM citations WHERE id = ?",
            (rid,)).fetchone())


@pytest.fixture
def rm_db(fixture_db):
    with get_conn() as conn:
        _article(conn, 1, "Mapping the Questions: The State of Writing-Related Transfer Research")
        _article(conn, 10, "A Citing Article About Transfer", doi="10.1000/ten",
                 year="2016", authors="Cite Er", journal="CCC")
        _article(conn, 11, "Another Citing Article", doi="10.1000/eleven",
                 year="2018", authors="Cite Two", journal="CCC")
        conn.commit()
    yield fixture_db


def test_title_and_author_link_a_doi_less_article(rm_db):
    with get_conn() as conn:
        rid = _cite(conn, 10, {"unstructured": MOORE})
        conn.commit()
    stats = ref_matcher.run(apply=True)
    assert stats["title_linked"] == 1
    assert _row(rid) == {"target_article_id": 1, "match_method": "title"}
    assert db.get_article_by_id(1)["internal_cited_by_count"] == 1


def test_mla_and_deposited_fields_also_match(rm_db):
    with get_conn() as conn:
        a = _cite(conn, 10, {"unstructured": 'Moore, Jessie L. "Mapping the Questions: The State '
                                             'of Writing-Related Transfer Research." Composition '
                                             'Forum, vol. 26, 2012.'})
        b = _cite(conn, 11, {"author": "Moore", "year": "2012",
                             "article-title": "Mapping the questions: the state of "
                                              "writing-related transfer research"})
        conn.commit()
    ref_matcher.run(apply=True)
    assert _row(a)["target_article_id"] == 1
    assert _row(b)["target_article_id"] == 1


@pytest.mark.parametrize("ref", [
    MOORE.replace("(2012)", "(2005)"),                        # wrong year
    MOORE.replace("Moore, J. L.", "Smith, A."),               # wrong author
])
def test_title_alone_is_not_enough(rm_db, ref):
    with get_conn() as conn:
        rid = _cite(conn, 10, {"unstructured": ref})
        conn.commit()
    ref_matcher.run(apply=True)
    assert _row(rid)["target_article_id"] is None


def test_generic_titles_and_reviews_are_never_candidates(rm_db):
    with get_conn() as conn:
        _article(conn, 2, "Editors' Introduction", authors="Ed Itor")
        _article(conn, 3, "Review of Teaching for Transfer in the Writing Classroom",
                 authors="Re Viewer")
        a = _cite(conn, 10, {"unstructured": "Itor, E. (2012). Editors' introduction. Composition Forum."})
        b = _cite(conn, 11, {"unstructured": "Viewer, R. (2012). Review of teaching for transfer "
                                             "in the writing classroom. Composition Forum."})
        conn.commit()
    ref_matcher.run(apply=True)
    assert _row(a)["target_article_id"] is None
    assert _row(b)["target_article_id"] is None


def test_ambiguous_references_are_left_alone(rm_db):
    with get_conn() as conn:
        _article(conn, 4, "Mapping the Questions: The State of Writing-Related Transfer Research",
                 journal="WPA: Writing Program Administration")
        rid = _cite(conn, 10, {"unstructured": MOORE})
        conn.commit()
    stats = ref_matcher.run(apply=True)
    assert stats["title_ambiguous"] == 1
    assert _row(rid)["target_article_id"] is None


def test_a_reference_with_a_doi_is_never_title_matched(rm_db):
    with get_conn() as conn:
        rid = _cite(conn, 10, {"unstructured": MOORE, "DOI": "10.5555/elsewhere"},
                    target_doi="10.5555/elsewhere")
        conn.commit()
    ref_matcher.run(apply=True)
    assert _row(rid)["target_article_id"] is None


def test_late_arriving_article_is_linked_by_doi(rm_db):
    """A reference harvested before its target joined the index."""
    with get_conn() as conn:
        rid = _cite(conn, 10, {"DOI": "10.1000/eleven"}, target_doi="10.1000/eleven")
        conn.commit()
    stats = ref_matcher.run(apply=True)
    assert stats["doi_linked"] == 1
    assert _row(rid) == {"target_article_id": 11, "match_method": "doi"}


def test_a_doi_supersedes_an_earlier_title_match(rm_db):
    """A title-linked reference that a re-deposit gives a DOI is re-resolved
    by the DOI, even when the DOI points somewhere else."""
    with get_conn() as conn:
        rid = _cite(conn, 10, {"unstructured": MOORE, "DOI": "10.1000/eleven"},
                    target_doi="10.1000/eleven", target_id=1, method="title")
        conn.commit()
    stats = ref_matcher.run(apply=True)
    assert stats["doi_superseded_title"] == 1
    assert _row(rid) == {"target_article_id": 11, "match_method": "doi"}


def test_a_doi_link_displaces_a_title_link_to_the_same_article(rm_db):
    with get_conn() as conn:
        _article(conn, 5, "A Late DOI Article on Transfer and Genre", doi="10.1000/five",
                 authors="Late Doi")
        title_row = _cite(conn, 10, {"unstructured": "x"}, target_id=5, method="title")
        doi_row = _cite(conn, 10, {"DOI": "10.1000/five"}, target_doi="10.1000/five")
        conn.commit()
    ref_matcher.run(apply=True)
    assert _row(doi_row) == {"target_article_id": 5, "match_method": "doi"}
    assert _row(title_row)["target_article_id"] is None


def test_no_duplicate_pair_and_no_self_citation(rm_db):
    with get_conn() as conn:
        a = _cite(conn, 10, {"unstructured": MOORE})
        b = _cite(conn, 10, {"unstructured": MOORE + " Retrieved from compositionforum.com"})
        c = _cite(conn, 1, {"unstructured": MOORE})                  # cites itself
        conn.commit()
    ref_matcher.run(apply=True)
    linked = [r for r in (_row(a), _row(b)) if r["target_article_id"] == 1]
    assert len(linked) == 1
    assert _row(c)["target_article_id"] is None


def test_dry_run_writes_nothing_and_rerun_is_idempotent(rm_db, tmp_path):
    with get_conn() as conn:
        rid = _cite(conn, 10, {"unstructured": MOORE})
        conn.commit()
    report = tmp_path / "r.csv"
    stats = ref_matcher.run(apply=False, report=str(report))
    assert stats["title_linked"] == 1 and _row(rid)["target_article_id"] is None
    assert "Mapping the Questions" in report.read_text(encoding="utf-8-sig")
    ref_matcher.run(apply=True)
    again = ref_matcher.run(apply=True)
    assert again["title_linked"] == 0 and again["doi_linked"] == 0
