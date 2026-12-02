"""Tests for openalex_refs.py: OpenAlex reference lists for allowlisted journals
with no publisher list, and a publisher's list always winning."""

import json

import pytest

import cite_fetcher
import openalex_client
import openalex_refs
from db import (citers_by_doi, get_article_all_references, get_article_by_id,
                get_article_citations, get_conn)

WCJ = "Writing Center Journal"
RTE = "Research in the Teaching of English"

# What the fake OpenAlex knows. W600 is article 6's work, which Pinakes holds
# by DOI only; W900/W901 are outside the index.
WORKS = {
    "W100": {"id": "https://openalex.org/W100", "doi": None, "publication_year": 2015,
             "referenced_works": ["https://openalex.org/W500", "https://openalex.org/W600",
                                  "https://openalex.org/W900", "https://openalex.org/W700",
                                  "https://openalex.org/W100"]},
    "W200": {"id": "https://openalex.org/W200", "doi": "https://doi.org/10.1111/rte",
             "publication_year": 2010,
             "referenced_works": ["https://openalex.org/W900", "https://openalex.org/W901"]},
    "W600": {"id": "https://openalex.org/W600", "doi": "https://doi.org/10.1111/six",
             "display_name": "The Sixth Article", "publication_year": 2008,
             "authorships": [{"author": {"display_name": "Six Author"}}],
             "primary_location": {"source": {"display_name": "Some Journal"}}},
    "W900": {"id": "https://openalex.org/W900", "doi": "https://doi.org/10.9999/out",
             "display_name": "Outside Book", "publication_year": 2001,
             "authorships": [{"author": {"display_name": "Ann Outsider"}},
                             {"author": {"display_name": "Bo Second"}}],
             "primary_location": {"source": {"display_name": "Outside Press"}}},
    "W901": {"id": "https://openalex.org/W901", "doi": None, "display_name": "Too Late",
             "publication_year": 2015, "authorships": [], "primary_location": None},
}


def _fake_get_json(path, params=None, timeout=None):
    field, _, values = params["filter"].partition(":")
    out = []
    for v in values.split("|"):
        if field == "openalex_id" and v in WORKS:
            out.append(WORKS[v])
        elif field == "doi":
            out += [w for w in WORKS.values() if (w.get("doi") or "").endswith("/" + v)]
    return {"results": out}


def _article(conn, aid, journal, year, doi=None, oid=None, title=None):
    conn.execute(
        "INSERT INTO articles (id, url, doi, title, authors, pub_date, journal, source, openalex_id) "
        "VALUES (?, ?, ?, ?, 'A. Writer', ?, ?, 'crossref', ?)",
        (aid, f"https://example.org/{aid}", doi, title or f"Article {aid}", f"{year}-05-01",
         journal, oid),
    )


def _rows(aid):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT target_doi, target_article_id, match_method, ref_source, raw_reference "
            "FROM citations WHERE source_article_id = ? ORDER BY ord", (aid,))]


@pytest.fixture
def oa_db(fixture_db, monkeypatch, tmp_path):
    monkeypatch.setenv("OPENALEX_API_KEY", "test-key")
    monkeypatch.setenv("PINAKES_OPENALEX_CACHE", str(tmp_path / "oa_cache.db"))
    monkeypatch.setattr(openalex_client, "get_json", _fake_get_json)
    monkeypatch.setattr(openalex_refs.time, "sleep", lambda s: None)
    with get_conn() as conn:
        _article(conn, 1, WCJ, 2015, oid="https://openalex.org/W100")
        _article(conn, 2, RTE, 2010, doi="10.1111/rte")
        _article(conn, 3, WCJ, 2012, doi="10.1111/three", oid="W300")
        _article(conn, 4, "College English", 2014, oid="W400")
        _article(conn, 5, "Rhetoric Review", 2005, oid="W500", title="A Rhetoric Review Article")
        _article(conn, 6, "Some Journal", 2008, doi="10.1111/six")
        _article(conn, 7, "Rhetoric Review", 2020, oid="W700")
        # Article 3 has its publisher's list, so it is not eligible.
        conn.execute("INSERT INTO citations (source_article_id, target_doi, raw_reference) "
                     "VALUES (3, '10.1111/six', ?)", (json.dumps({"DOI": "10.1111/six"}),))
        conn.commit()
    yield fixture_db


def test_builds_rows_for_eligible_articles(oa_db):
    stats = openalex_refs.run(apply=True)
    assert stats["eligible"] == 2 and stats["openalex_lists"] == 2

    rows = _rows(1)
    # W500 by OpenAlex ID, W600 by DOI, W900 outside; W700 (2020) is dated after
    # the 2015 article and W100 is the article itself, so both are dropped.
    assert [(r["target_article_id"], r["match_method"]) for r in rows] == \
        [(5, "openalex"), (6, "doi"), (None, None)]
    assert all(r["ref_source"] == "openalex" for r in rows)
    outside = json.loads(rows[2]["raw_reference"])
    assert rows[2]["target_doi"] == "10.9999/out"
    assert outside["article-title"] == "Outside Book"
    assert outside["author"] == "Ann Outsider et al."
    assert outside["year"] == "2001" and outside["journal-title"] == "Outside Press"
    assert outside["key"] == "openalex:W900"

    # The DOI-only RTE article: W901 (2015) postdates it (2010) and is dropped.
    assert [r["target_doi"] for r in _rows(2)] == ["10.9999/out"]
    # Not eligible: a publisher list, or a journal outside the allowlist.
    assert [r["ref_source"] for r in _rows(3)] == [None]
    assert _rows(4) == []
    assert get_article_by_id(5)["internal_cited_by_count"] == 1


def test_second_run_changes_nothing(oa_db):
    openalex_refs.run(apply=True)
    stats = openalex_refs.run(apply=True)
    assert stats["articles_written"] == 0 and stats["articles_cleared"] == 0
    assert len(_rows(1)) == 3


def test_dry_run_writes_nothing(oa_db):
    stats = openalex_refs.run(apply=False)
    assert stats["articles_written"] == 2 and stats["rows_written"] == 4
    assert _rows(1) == [] and _rows(2) == []


def test_publisher_list_supersedes_openalex(oa_db):
    openalex_refs.run(apply=True)
    with get_conn() as conn:
        conn.execute("INSERT INTO citations (source_article_id, target_doi, raw_reference) "
                     "VALUES (1, '10.5555/real', ?)", (json.dumps({"DOI": "10.5555/real"}),))
        conn.commit()
    stats = openalex_refs.run(apply=True)
    assert stats["articles_cleared"] == 1 and stats["rows_removed"] == 3
    assert [(r["target_doi"], r["ref_source"]) for r in _rows(1)] == [("10.5555/real", None)]
    assert get_article_by_id(5)["internal_cited_by_count"] == 0


def test_rows_outside_the_allowlist_are_removed(oa_db):
    with get_conn() as conn:
        conn.execute("INSERT INTO citations (source_article_id, target_article_id, raw_reference, "
                     "ref_source) VALUES (4, 5, ?, 'openalex')",
                     (json.dumps({"key": "openalex:W500"}),))
        conn.commit()
    openalex_refs.run(apply=True)
    assert _rows(4) == []


def test_needs_an_api_key(oa_db, monkeypatch):
    monkeypatch.delenv("OPENALEX_API_KEY")
    with pytest.raises(RuntimeError):
        openalex_refs.run(apply=True)


def test_crossref_list_replaces_openalex_rows_but_an_empty_one_does_not(oa_db, monkeypatch):
    openalex_refs.run(apply=True)
    monkeypatch.setattr(cite_fetcher, "_fetch_crossref_work", lambda doi: {"reference": []})
    cite_fetcher._process_article({"id": 2, "doi": "10.1111/rte"}, {})
    assert [r["ref_source"] for r in _rows(2)] == ["openalex"]

    monkeypatch.setattr(cite_fetcher, "_fetch_crossref_work",
                        lambda doi: {"reference": [{"key": "r1", "DOI": "10.1111/six"}]})
    cite_fetcher._process_article({"id": 2, "doi": "10.1111/rte"}, {"10.1111/six": 6})
    assert [(r["target_article_id"], r["ref_source"]) for r in _rows(2)] == [(6, None)]


def test_pages_and_lookup_say_via_openalex(oa_db):
    openalex_refs.run(apply=True)
    refs = get_article_all_references(1)
    assert {r["ref_source"] for r in refs} == {"openalex"}
    assert get_article_citations(5)[0]["ref_source"] == "openalex"

    found = citers_by_doi("10.9999/out")
    assert {c["id"] for c in found["citers"]} == {1, 2}
    assert all(c["via_openalex"] and c["linked_by"] == "doi" for c in found["citers"])

    import app as app_module
    app_module.app.config["TESTING"] = True
    app_module._sidebar_cache = None
    client = app_module.app.test_client()
    # A list that is wholly OpenAlex's gets one note, not a flag per entry...
    body = client.get("/article/1").get_data(as_text=True)
    assert "this one comes from" in body and "via OpenAlex" not in body
    # ...and the article it cites flags the citer in its Cited-by column.
    body = client.get("/article/5").get_data(as_text=True)
    assert "via OpenAlex" in body and "this one comes from" not in body
    body = client.get("/cited-by?doi=10.9999/out").get_data(as_text=True)
    assert "via OpenAlex" in body


def test_maintenance_runs_steps_13_and_16_in_order():
    import inspect
    import weekly_maintenance
    from blueprints import admin
    order = [n for n, _, _ in weekly_maintenance.STEPS]
    assert order.index(4) < order.index(13) < order.index(5) < order.index(16) < order.index(14)
    src = inspect.getsource(admin._run_maintenance_in_background)
    assert "run_pipeline(steps=(4, 13, 5, 16, 6, 14, 15, 7, 8, 9, 12))" in src


def test_cache_many_round_trip_and_expiry(tmp_path, monkeypatch):
    monkeypatch.setenv("PINAKES_OPENALEX_CACHE", str(tmp_path / "c.db"))
    openalex_client.cache_put_many({"work-meta:W1": {"title": "One"}, "work-meta:W2": {"title": "Two"}})
    got = openalex_client.cache_get_many(["work-meta:W1", "work-meta:W2", "work-meta:W3"])
    assert got == {"work-meta:W1": {"title": "One"}, "work-meta:W2": {"title": "Two"}}
    assert openalex_client.cache_get_many(["work-meta:W1"], max_age_days=-1) == {}


def test_remove_all_takes_every_openalex_row_out(oa_db):
    openalex_refs.run(apply=True)
    assert openalex_refs.remove_all() == {"rows_removed": 4}
    assert _rows(1) == [] and [r["ref_source"] for r in _rows(3)] == [None]
    assert get_article_by_id(5)["internal_cited_by_count"] == 0
