"""Surnames skip a generational suffix: "Victor Villanueva Jr." files, sorts,
labels and cites as Villanueva, not "Jr.".

Covers the helper (surnames.py), its browser twin (static/js/shared/authors.js,
checked through node when node is installed), and the readers that use them:
the /authors letter index, the author page's CompPile search, the article
page's cited-by byline, the BibTeX key, ref_matcher's title-pass author check
and dedupe_journal's author key.
"""

import json
import pathlib
import shutil
import subprocess
import urllib.parse

import pytest

import db
import dedupe_journal
import ref_matcher
from db import get_conn
from surnames import is_name_suffix, surname
from web_helpers import _bibtex_key

REPO = pathlib.Path(__file__).resolve().parent.parent
VILLANUEVA = "Victor Villanueva Jr."

# (name, surname). Shared by the Python and JS checks so the two stay in step.
CASES = [
    # suffix names
    ("Victor Villanueva Jr.", "Villanueva"),
    ("E.D. Hirsch Jr.", "Hirsch"),
    ("E.D. Hirsch, Jr.", "Hirsch"),
    ("Martin Steinmann Jr", "Steinmann"),
    ("Robert Smith Sr.", "Smith"),
    ("Robert Smith Sr", "Smith"),
    ("Pat C. Hoy II", "Hoy"),
    ("Fredrick W. Turner III", "Turner"),
    ("Walter Lucken IV", "Lucken"),
    ("VICTOR VILLANUEVA JR.", "VILLANUEVA"),
    ("John Smith Jr. III", "Smith"),
    ("Jane Smith , Jr.", "Smith"),
    # no suffix: exactly the last word, as before
    ("Jane Smith", "Smith"),
    ("bell hooks", "hooks"),
    ("Mary de la Cruz", "Cruz"),
    ("Plato", "Plato"),
    ("Naoko Ii", "Ii"),            # roman numerals count only in capitals
    ("Jane Smith,", "Smith,"),
    ("Robillard, Amy E", "E"),     # comma forms are read only with inverted=True
    ("Jr.", "Jr."),                # a lone suffix is all there is
    ("", ""),
    ("   ", ""),
]


@pytest.mark.parametrize("name,expected", CASES)
def test_surname(name, expected):
    assert surname(name) == expected


@pytest.mark.parametrize("name", [n for n, _ in CASES if n.strip()])
def test_surname_matches_last_word_without_a_suffix(name):
    if not is_name_suffix(name.split()[-1]):
        assert surname(name) == name.split()[-1]


def test_surname_of_none():
    assert surname(None) == ""


@pytest.mark.parametrize("word,expected", [
    ("Jr.", True), ("Jr", True), ("jr", True), ("Sr.", True), ("Sr", True),
    ("II", True), ("III", True), ("IV", True), ("Jr.,", True),
    ("Ii", False), ("iv", False), ("V", False), ("Junior", False), ("", False),
])
def test_is_name_suffix(word, expected):
    assert is_name_suffix(word) is expected


@pytest.mark.parametrize("name,expected", [
    ("Moore, J. L.", "Moore"),
    ("Villanueva, Victor, Jr", "Villanueva"),
    ("Bowles, Bruce, Jr.", "Bowles"),
    ("van der Berg, Anne", "van der Berg"),
    ("E.D. Hirsch, Jr.", "Hirsch"),
    ("Victor Villanueva Jr.", "Villanueva"),
    ("Jane Smith", "Smith"),
])
def test_surname_inverted(name, expected):
    assert surname(name, inverted=True) == expected


# ── the browser copy ─────────────────────────────────────────────────────────

@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_js_helper_agrees_with_python():
    module = (REPO / "static" / "js" / "shared" / "authors.js").as_uri()
    names = [n for n, _ in CASES] + [None]
    script = (
        f"import {{ surname, firstAuthorSurname }} from {json.dumps(module)};\n"
        f"const names = {json.dumps(names)};\n"
        "console.log(JSON.stringify({\n"
        "  surnames: names.map(surname),\n"
        "  first: [firstAuthorSurname('Victor Villanueva Jr.; Jane Smith'),\n"
        "          firstAuthorSurname(''), firstAuthorSurname(undefined)],\n"
        "}));\n"
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True, text=True, timeout=30, check=True,
    ).stdout
    got = json.loads(out)
    assert got["surnames"] == [e for _, e in CASES] + [""]
    assert got["first"] == ["Villanueva", "", ""]


# ── readers ──────────────────────────────────────────────────────────────────

def _add_article(aid, authors, title="Bootstraps: From an American Academic of Color",
                 year="1993"):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO articles (id, url, title, authors, pub_date, journal, source) "
            "VALUES (?, ?, ?, ?, ?, 'College English', 'crossref')",
            (aid, f"https://example.org/a/{aid}", title, authors, f"{year}-03-01"),
        )
        conn.commit()


def test_authors_by_letter_files_suffix_name_under_surname(seeded_db):
    _add_article(9001, f"{VILLANUEVA}; Jane Smith")
    assert VILLANUEVA in {r["name"] for r in db.get_authors_by_letter("V")}
    assert VILLANUEVA not in {r["name"] for r in db.get_authors_by_letter("J")}


def test_authors_by_letter_sorts_suffix_name_among_its_surname(seeded_db):
    _add_article(9001, "Victor Villanueva Jr.")
    _add_article(9002, "Ana Villa; Zed Vorst", title="Another title")
    names = [r["name"] for r in db.get_authors_by_letter("V")]
    assert names.index("Ana Villa") < names.index(VILLANUEVA) < names.index("Zed Vorst")


def test_authors_page_lists_suffix_name_under_its_surname(client):
    _add_article(9001, VILLANUEVA)
    v = client.get("/authors?letter=V")
    assert v.status_code == 200
    assert VILLANUEVA in v.get_data(as_text=True)
    j = client.get("/authors?letter=J")
    assert j.status_code == 200
    assert VILLANUEVA not in j.get_data(as_text=True)


def test_author_page_searches_comppile_for_the_surname(client):
    _add_article(9001, VILLANUEVA)
    resp = client.get("/author/" + urllib.parse.quote(VILLANUEVA))
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert 'name="searchstring1" value="Villanueva"' in body
    assert 'value="Jr."' not in body


def test_article_page_cites_suffix_name_by_surname(client):
    _add_article(9001, VILLANUEVA)
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO citations (source_article_id, target_article_id) VALUES (9001, 1)")
        conn.commit()
    resp = client.get("/article/1")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "Villanueva (1993)" in body
    assert "Jr. (1993)" not in body


def test_bibtex_key_uses_surname():
    art = {"authors": f"{VILLANUEVA}; Jane Smith", "pub_date": "1993-03-01",
           "title": "Bootstraps: From an American Academic of Color"}
    assert _bibtex_key(art) == "villanueva1993bootstraps"
    assert _bibtex_key({**art, "authors": "Jane Smith"}) == "smith1993bootstraps"


def test_ref_matcher_surnames_skip_suffix():
    assert ref_matcher._surnames("E.D. Hirsch Jr.") == {"hirsch"}
    assert ref_matcher._surnames(f"{VILLANUEVA}; Jane Smith") == {"villanueva", "smith"}
    assert ref_matcher._surnames("Villanueva, Victor, Jr") == {"villanueva"}
    # unchanged for the forms it read before
    assert ref_matcher._surnames("Moore, J. L.") == {"moore"}
    assert ref_matcher._surnames("Jessie L. Moore") == {"moore"}


def test_dedupe_author_key_skips_suffix():
    assert dedupe_journal.author_key(f"{VILLANUEVA}; Jane Smith") == {"villanueva", "smith"}
    # a trailing mark with no letters still falls back to the last real word
    assert dedupe_journal.author_key("Jane Smith †") == {"smith"}
