"""Tests for the "who cites this?" lookup: db/cited_by.py, the cited_by
blueprint, its entry points on the article page, and openalex_client's cache
and key handling. OpenAlex itself is never called; every test that needs it
replaces openalex_client.cited_by."""

import csv
import io
import json

import pytest

import db
import openalex_client
from db import get_conn

OUTSIDE = "10.9999/outside.1989"


def _article(conn, aid, title, doi=None, year="2015", journal="Test Journal",
             authors="Ann Author"):
    conn.execute(
        "INSERT INTO articles (id, url, doi, title, authors, pub_date, journal, source) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 'crossref')",
        (aid, f"https://example.org/a/{aid}", doi, title, authors, f"{year}-01-01", journal),
    )


def _cite(conn, src, target_doi=None, target_id=None, raw=None):
    conn.execute(
        "INSERT INTO citations (source_article_id, target_doi, target_article_id, raw_reference) "
        "VALUES (?, ?, ?, ?)",
        (src, target_doi, target_id, json.dumps(raw) if raw else None),
    )


@pytest.fixture
def cb_db(fixture_db):
    with get_conn() as conn:
        _article(conn, 1, "First Citer of the Outside Work", doi="10.1000/one", year="2012")
        _article(conn, 2, "Second Citer Without a DOI", year="2019")
        _article(conn, 3, "An Article Already in the Index", doi="10.1000/seed", year="2010")
        _article(conn, 4, "A Second-Generation Article", doi="10.1000/four", year="2021")
        _article(conn, 5, "Cites the In-Index Seed", doi="10.1000/five", year="2016")
        _cite(conn, 1, OUTSIDE, raw={"DOI": OUTSIDE, "author": "Perkins", "year": "1989",
                                     "article-title": "Are cognitive skills context-bound?"})
        _cite(conn, 2, OUTSIDE, raw={"DOI": OUTSIDE})
        _cite(conn, 2, raw={"unstructured": "Perkins, D. N., & Salomon, G. (1988). "
                                            "Teaching for transfer. Educational Leadership, 46(1)."})
        _cite(conn, 1, raw={"unstructured": "Husén, T. (1992). Transfer of learning. "
                                            "International encyclopedia of education."})
        _cite(conn, 4, "10.1000/one", 1)
        _cite(conn, 5, "10.1000/seed", 3)
        conn.commit()
    db.update_citation_counts()
    yield fixture_db


# ── db layer ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw, want", [
    ("10.3102/0013189X018001016", "10.3102/0013189x018001016"),
    ("https://doi.org/10.3102/0013189X018001016", "10.3102/0013189x018001016"),
    ("http://dx.doi.org/10.1207/s15326985ep2402_1", "10.1207/s15326985ep2402_1"),
    ("doi: 10.1207/S15326985EP2402_1", "10.1207/s15326985ep2402_1"),
    ("ref:abc123", None),
    ("Teaching for transfer", None),
    ("", None),
    (None, None),
])
def test_normalize_doi(raw, want):
    assert db.normalize_doi(raw) == want


def test_citers_of_an_outside_doi(cb_db):
    res = db.citers_by_doi("https://doi.org/" + OUTSIDE.upper())
    assert res["seed"] is None
    assert [c["id"] for c in res["citers"]] == [1, 2]
    assert {c["linked_by"] for c in res["citers"]} == {"doi"}


def test_citers_of_an_in_index_doi_include_linked_rows(cb_db):
    res = db.citers_by_doi("10.1000/SEED")
    assert res["seed"]["id"] == 3
    assert [c["id"] for c in res["citers"]] == [5]


def test_title_linked_citer_is_labelled(cb_db):
    with get_conn() as conn:
        _cite(conn, 4, None, 3, raw={"unstructured": "An article already in the index"})
        conn.execute("UPDATE citations SET match_method = 'title' "
                     "WHERE source_article_id = 4 AND target_article_id = 3")
        conn.commit()
    by_id = {c["id"]: c for c in db.citers_by_doi("10.1000/seed")["citers"]}
    assert by_id[4]["linked_by"] == "title"
    assert by_id[5]["linked_by"] == "doi"


def test_reference_text_search_needs_both_terms(cb_db):
    assert [c["id"] for c in db.citers_by_reference_text("Teaching for transfer", "Perkins")] == [2]
    assert db.citers_by_reference_text("Teaching for transfer", "") == []
    assert db.citers_by_reference_text("Teach", "Perkins") == []
    assert db.citers_by_reference_text("Teaching for transfer", "Salmon") == []


def test_reference_text_search_matches_non_ascii_names(cb_db):
    """raw_reference is json.dumps output, so "Husén" is stored escaped."""
    hits = db.citers_by_reference_text("Transfer of learning", "Husén")
    assert [c["id"] for c in hits] == [1]
    assert "Husén" in hits[0]["reference"]


def test_reference_text_search_treats_wildcards_literally(cb_db):
    assert db.citers_by_reference_text("%%%%%%%%%%", "_") == []


def test_citer_counts_for_dois(cb_db):
    counts = db.citer_counts_for_dois([OUTSIDE, "10.1000/one", "not a doi", None])
    assert counts == {OUTSIDE: 2, "10.1000/one": 1}


def test_second_generation_excludes_first(cb_db):
    gen2 = db.second_generation([1, 2])
    assert [a["id"] for a in gen2] == [4]
    assert gen2[0]["cites"] == [1]


def test_find_article_by_title_needs_a_unique_match(cb_db):
    assert db.find_article_by_title("A second generation article!", 2021) == 4
    assert db.find_article_by_title("A Second-Generation Article", 2021) == 4
    assert db.find_article_by_title("A Second-Generation Article", 2010) is None
    assert db.find_article_by_title("Short", None) is None


# ── routes ──────────────────────────────────────────────────────────────────

@pytest.fixture
def cb_client(cb_db):
    import app as app_module
    app_module.app.config["TESTING"] = True
    app_module._sidebar_cache = None
    return app_module.app.test_client()


def test_lookup_page_by_doi(cb_client):
    r = cb_client.get(f"/cited-by?doi={OUTSIDE}")
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "First Citer of the Outside Work" in body
    assert "Second Citer Without a DOI" in body
    assert "This work is outside the index" in body
    assert 'id="openalex-citers"' in body
    assert "1 more article in Pinakes cites the articles above" in body


def test_lookup_page_by_reference_text(cb_client):
    r = cb_client.get("/cited-by?title=Teaching+for+transfer&author=Perkins")
    body = r.get_data(as_text=True)
    assert r.status_code == 200
    assert "Second Citer Without a DOI" in body
    assert "Educational Leadership" in body          # the matched reference is shown
    assert 'id="openalex-citers"' not in body        # OpenAlex needs a DOI


def test_lookup_page_empty_and_errors(cb_client):
    assert cb_client.get("/cited-by").status_code == 200
    body = cb_client.get("/cited-by?doi=teaching-for-transfer").get_data(as_text=True)
    assert "look like a DOI" in body
    body = cb_client.get("/cited-by?title=Teach&author=P").get_data(as_text=True)
    assert "at least eight characters" in body


def test_api_cited_by(cb_client):
    assert cb_client.get("/api/cited-by").status_code == 400
    d = cb_client.get(f"/api/cited-by?doi={OUTSIDE}").get_json()
    assert d["count"] == 2 and d["doi"] == OUTSIDE and d["seed"] is None


def test_export_lists_both_generations(cb_client):
    r = cb_client.get(f"/cited-by/export.csv?doi={OUTSIDE}")
    assert r.status_code == 200
    assert "attachment" in r.headers["Content-Disposition"]
    rows = list(csv.DictReader(io.StringIO(r.get_data(as_text=True).lstrip("﻿"))))
    gens = {(row["generation"], row["title"]) for row in rows}
    assert ("1", "First Citer of the Outside Work") in gens
    assert ("1", "Second Citer Without a DOI") in gens
    assert ("2", "A Second-Generation Article") in gens
    gen2 = next(row for row in rows if row["generation"] == "2")
    assert gen2["cites_via"] == "10.1000/one"
    assert gen2["doi"] == "10.1000/four"


def _fake_openalex(citers, total=None):
    return {"work": {"openalex_id": "W1", "title": "x", "year": 1989, "cited_by_count": 9},
            "citers": citers, "total": total or len(citers), "truncated": False}


def test_openalex_matches_back_to_pinakes(cb_client, monkeypatch):
    citers = [
        {"doi": "10.1000/one", "title": "First Citer of the Outside Work", "year": 2012},
        {"doi": "10.1000/four", "title": "A Second-Generation Article", "year": 2021},
        {"doi": None, "title": "Second Citer Without a DOI", "year": 2019},
        {"doi": "10.5555/elsewhere", "title": "An education journal article", "year": 2001},
    ]
    monkeypatch.setattr(openalex_client, "cited_by", lambda doi: _fake_openalex(citers, total=10))
    d = cb_client.get(f"/api/cited-by/openalex?doi={OUTSIDE}").get_json()
    assert d["available"] and d["found"]
    by_id = {a["id"]: a for a in d["in_pinakes"]}
    assert set(by_id) == {1, 2, 4}
    assert by_id[1]["in_pinakes_refs"] and by_id[2]["in_pinakes_refs"]
    assert not by_id[4]["in_pinakes_refs"]
    assert d["new_count"] == 1
    assert d["outside_count"] == 1 + (10 - 4)       # the unmatched one plus the uncounted tail
    assert d["openalex_url"].endswith("cites:W1")


def test_openalex_failure_falls_back(cb_client, monkeypatch):
    def boom(doi):
        raise openalex_client.OpenAlexError("OpenAlex returned HTTP 401")
    monkeypatch.setattr(openalex_client, "cited_by", boom)
    d = cb_client.get(f"/api/cited-by/openalex?doi={OUTSIDE}").get_json()
    assert d["available"] is False
    assert cb_client.get("/api/cited-by/openalex?doi=nope").status_code == 400


def test_export_with_openalex_adds_its_citers(cb_client, monkeypatch):
    citers = [{"doi": "10.1000/four", "title": "A Second-Generation Article", "year": 2021}]
    monkeypatch.setattr(openalex_client, "cited_by", lambda doi: _fake_openalex(citers))
    text = cb_client.get(f"/cited-by/export.csv?doi={OUTSIDE}&openalex=1").get_data(as_text=True)
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    four = [r for r in rows if r["title"] == "A Second-Generation Article"]
    assert [(r["generation"], r["found_via"]) for r in four] == [("1", "OpenAlex")]


def test_article_page_links_outside_references(cb_client):
    with get_conn() as conn:
        conn.execute("UPDATE articles SET references_fetched_at = datetime('now')")
        conn.commit()
    body = cb_client.get("/article/1").get_data(as_text=True)
    assert f"/cited-by?doi={OUTSIDE.replace('/', '%2F')}" in body or f"/cited-by?doi={OUTSIDE}" in body
    assert "Cited by 2 articles here" in body
    assert "Check OpenAlex for citers Pinakes doesn" in body
    assert "/static/js/cited-by.js" in body


def test_robots_keeps_crawlers_off_the_lookup(cb_client):
    assert "Disallow: /cited-by" in cb_client.get("/robots.txt").get_data(as_text=True)


# ── openalex_client ─────────────────────────────────────────────────────────

def test_api_key_is_added_only_when_set(monkeypatch):
    monkeypatch.delenv("OPENALEX_API_KEY", raising=False)
    assert openalex_client.auth_params({"a": 1}) == {"a": 1}
    monkeypatch.setenv("OPENALEX_API_KEY", " k123 ")
    assert openalex_client.auth_params({"a": 1}) == {"a": 1, "api_key": "k123"}


def test_cache_round_trip_and_expiry(tmp_path, monkeypatch):
    monkeypatch.setenv("PINAKES_OPENALEX_CACHE", str(tmp_path / "oa.db"))
    assert openalex_client.cache_get("k") is None
    openalex_client.cache_put("k", {"x": 1})
    assert openalex_client.cache_get("k") == {"x": 1}
    assert openalex_client.cache_get("k", max_age_days=-1) is None


def test_cited_by_pages_and_caches(tmp_path, monkeypatch):
    monkeypatch.setenv("PINAKES_OPENALEX_CACHE", str(tmp_path / "oa.db"))
    monkeypatch.setattr(openalex_client, "PER_PAGE", 2)
    calls = []

    def fake_get_json(path, params=None, timeout=None):
        calls.append((path, (params or {}).get("page")))
        if path.startswith("/works/doi:"):
            return {"id": "https://openalex.org/W9", "display_name": "Seed",
                    "publication_year": 1989, "cited_by_count": 3}
        page = params["page"]
        results = [{"id": f"https://openalex.org/W{page}{i}", "doi": None,
                    "display_name": f"Citer {page}.{i}", "publication_year": 2000}
                   for i in range(2 if page == 1 else 1)]
        return {"meta": {"count": 3}, "results": results}

    monkeypatch.setattr(openalex_client, "get_json", fake_get_json)
    res = openalex_client.cited_by("10.1/x")
    assert res["total"] == 3 and len(res["citers"]) == 3 and not res["truncated"]
    n = len(calls)
    assert openalex_client.cited_by("10.1/x") == res      # served from cache
    assert len(calls) == n
