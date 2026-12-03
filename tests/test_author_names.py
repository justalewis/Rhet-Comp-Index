"""author_names.normalize_authors and the fix_author_strings.py backfill.

The examples are real strings from the Pinakes database (December 2026), one
or two per shape the normalizer handles, plus the strings it must leave alone.
"""

import pytest

import db
from db import get_conn

import fix_author_strings as fix
from author_names import normalize_authors

REWRITES = [
    # JAC: first author inverted, co-authors in order
    ("Robillard, Amy E", "Amy E. Robillard"),
    ("Cherwitz, Richard A; Sharan L. Daniel", "Richard A. Cherwitz; Sharan L. Daniel"),
    ("Breuch, Lee-Ann M. Kastman", "Lee-Ann M. Kastman Breuch"),
    ("Di Leo, Jeffrey R", "Jeffrey R. Di Leo"),
    ("Kimme Hea, Amy C", "Amy C. Kimme Hea"),
    ("Alcorn Jr., Marshall W", "Marshall W. Alcorn Jr."),
    ("Medlicott, Alex, Jr", "Alex Medlicott Jr."),
    ("Bay, Jennifer, and Thomas Rickert", "Jennifer Bay; Thomas Rickert"),
    ("Shamoon, Linda K.; Beverly Wall; Robert A. Schwegler, Nedra Reynolds, Marjorie Roemer",
     "Linda K. Shamoon; Beverly Wall; Robert A. Schwegler; Nedra Reynolds; Marjorie Roemer"),
    # Journal of Response to Writing / LiCS: every name inverted
    ("Hartshorn, K. James; Evans, Norman W.", "K. James Hartshorn; Norman W. Evans"),
    ("Lira-Gonzales, Maria-Lourdes; Nassaji, Hossein; Chao Chao, Kuok Wa",
     "Maria-Lourdes Lira-Gonzales; Hossein Nassaji; Kuok Wa Chao Chao"),
    ("O'Meara, Katherine Daily; Gilliland, Betsy", "Katherine Daily O'Meara; Betsy Gilliland"),
    ("Bowles, Bruce, Jr.; Davis, Jakob; Juliano, Felicia",
     "Bruce Bowles Jr.; Jakob Davis; Felicia Juliano"),
    # Composition Forum: commas and "and"
    ("Kathleen Blake Yancey, Liane Robertson, and Kara Taczak",
     "Kathleen Blake Yancey; Liane Robertson; Kara Taczak"),
    ("Catrina Mitchum, Rochelle Rodrigo, & Shelley Staples",
     "Catrina Mitchum; Rochelle Rodrigo; Shelley Staples"),
    ("Caroline Dadas, Abby M. Dubisar, Denise Landrum-Geyer, Kate Ronald",
     "Caroline Dadas; Abby M. Dubisar; Denise Landrum-Geyer; Kate Ronald"),
    # Writing Center Journal: commas, then ",;" before the last name
    ("Zoe Esterly, Hannah L.W Swoyer,; Bridget A. Draxler",
     "Zoe Esterly; Hannah L.W. Swoyer; Bridget A. Draxler"),
    ("Susan Lang, Clinton Morrison Jr,; Kathleen Brawley",
     "Susan Lang; Clinton Morrison Jr.; Kathleen Brawley"),
    # Lead-ins, roles, affiliations, publication notes
    ("Curated and edited by Michael Kennedy", "Michael Kennedy"),
    ("Edited by Karen Keaton Jackson & Mick Howard", "Karen Keaton Jackson; Mick Howard"),
    ("Compiled by Charlotte Hogg; Meredith Love", "Charlotte Hogg; Meredith Love"),
    ("Rachel Riedner, Guest Editor; Randi Gray Kristensen",
     "Rachel Riedner; Randi Gray Kristensen"),
    ("Sherry Wynn Perdue, Oakland University; Michael Reich, St. John’s University",
     "Sherry Wynn Perdue; Michael Reich"),
    ("Scott Sundvall; Published July 5, 2023", "Scott Sundvall"),
    ("Victor J, Del Hierro; Daisy Levy; Margaret Price",
     "Victor J. Del Hierro; Daisy Levy; Margaret Price"),
    ("Hult, Christine, and The Portland Resolution Committee",
     "Christine Hult; The Portland Resolution Committee"),
    # HTML entities (the ";" in "&acirc;" must not split the name)
    ("Si&acirc;n Alsop; Michael Laudenbach", "Siân Alsop; Michael Laudenbach"),
    ("Natalia &Aacute;vila Reyes", "Natalia Ávila Reyes"),
]

CROSSREF_REWRITES = [
    ("Reviewed by; John A Kelley", "John A. Kelley"),
    ("Thomas E. Pinelli, Virginia M. Cordle, and", "Thomas E. Pinelli; Virginia M. Cordle"),
    ("H. W. Hildebrandt and Kathryn Rood", "H. W. Hildebrandt; Kathryn Rood"),
    ("James J. Brown,; Joshua Gunn", "James J. Brown; Joshua Gunn"),
    ("E.D. Hirsch, Jr.", "E.D. Hirsch Jr."),
    ("William R. Thierfelder, III", "William R. Thierfelder III"),
    ("Nicholas S. Paliewicz; George F. (Guy) McHendry, Jr.",
     "Nicholas S. Paliewicz; George F. (Guy) McHendry Jr."),
    # WLN deposits: the comma, suffix, and "et al" sit inside the given name
    ("Ben, et al Rafoth", "Ben Rafoth"),
    ("Peter, et. al Carino", "Peter Carino"),
    ("William J., Jr Macauley; Albert C. DeCiccio", "William J. Macauley Jr.; Albert C. DeCiccio"),
    ("William John, Jr Silverman", "William John Silverman Jr."),
    ("H., Tinberg; G. Cupples", "H. Tinberg; G. Cupples"),
    ("Wai Kei Vickie LI; Linda, H.F. Lin", "Wai Kei Vickie LI; Linda H.F. Lin"),
    ("Legene Quesenberry, et al.", "Legene Quesenberry"),
]

UNCHANGED = [
    None,
    "",
    "Amy E. Robillard",
    "Gary A. Olson; Lester Faigley; Noam Chomsky",
    "bell hooks",
    "Redacted Author 7f3a2c",
    # an "and" that is not two people
    "The CWPA Executive Board and Officers",
    "Sixth national WAC Curriculum Presentations, 2002",
    # scraped page text, not names
    "Troubling Images:PETA’s “Holocaust on Your Plate”; C. Richard King; "
    "Enculturation6.2 (2009):http://enculturation.net/6.2/king",
    "“Language is a virus from outer space.” - William S. Burroughs; Photograph, Harry Chapman",
]


@pytest.mark.parametrize("raw, expected", REWRITES)
def test_rewrites(raw, expected):
    assert normalize_authors(raw) == expected


@pytest.mark.parametrize("raw, expected", CROSSREF_REWRITES)
def test_crossref_rewrites(raw, expected):
    assert normalize_authors(raw, from_crossref=True) == expected


@pytest.mark.parametrize("raw", UNCHANGED)
def test_left_alone(raw):
    assert normalize_authors(raw) is raw
    assert normalize_authors(raw, from_crossref=True) is raw


@pytest.mark.parametrize("raw, expected", REWRITES + CROSSREF_REWRITES)
def test_idempotent(raw, expected):
    assert normalize_authors(expected) == expected
    assert normalize_authors(expected, from_crossref=True) == expected


def test_crossref_never_inverts():
    # Crossref sends given and family separately, so "Linda, H.F." is a given
    # name with a stray comma; the same shape from a scrape is inverted.
    assert normalize_authors("Lin, Linda") == "Linda Lin"
    assert normalize_authors("Lin, Linda", from_crossref=True) == "Lin, Linda"


def test_unreadable_part_is_kept_and_the_rest_fixed():
    raw = "Robillard, Amy E; Sue Doe and William W. Doe, III (LTC, US Army, Ret.)"
    assert normalize_authors(raw) == (
        "Amy E. Robillard; Sue Doe and William W. Doe, III (LTC, US Army, Ret.)")
    raw = "Robillard, Amy E; The CWPA Executive Board and Officers"
    assert normalize_authors(raw) == "Amy E. Robillard; The CWPA Executive Board and Officers"


def test_redaction_token_passes_through():
    assert (normalize_authors("Redacted Author 7f3a2c; Robillard, Amy E")
            == "Redacted Author 7f3a2c; Amy E. Robillard")
    assert (normalize_authors("Chao Chao, Kuok Wa; Redacted Author 7f3a2c")
            == "Kuok Wa Chao Chao; Redacted Author 7f3a2c")


# ── upsert_article ────────────────────────────────────────────────────────────

def _upsert(url, authors, source):
    return db.upsert_article(url=url, doi=None, title="A title", authors=authors,
                             abstract=None, pub_date="2024-01-01",
                             journal="JAC: A Journal of Rhetoric, Culture, and Politics",
                             source=source)


def _authors(url):
    with get_conn() as conn:
        return conn.execute("SELECT authors FROM articles WHERE url = ?", (url,)).fetchone()[0]


def test_upsert_normalizes_scraped_authors(fixture_db):
    _upsert("https://example.org/a", "Robillard, Amy E; Sharan L. Daniel", "manual")
    assert _authors("https://example.org/a") == "Amy E. Robillard; Sharan L. Daniel"


def test_upsert_never_inverts_crossref_authors(fixture_db):
    _upsert("https://example.org/b", "Linda, H.F. Lin", "crossref")
    assert _authors("https://example.org/b") == "Linda H.F. Lin"


# ── fix_author_strings.py ─────────────────────────────────────────────────────

def _article(conn, url, authors, source="manual",
             journal="JAC: A Journal of Rhetoric, Culture, and Politics"):
    conn.execute(
        "INSERT INTO articles (url, title, authors, pub_date, journal, source) "
        "VALUES (?, 'A title', ?, '2004-01-01', ?, ?)", (url, authors, journal, source))
    return conn.execute("SELECT id FROM articles WHERE url = ?", (url,)).fetchone()[0]


def _run(apply):
    conn = get_conn()
    try:
        return fix.run(conn, apply=apply)
    finally:
        conn.close()


def test_backfill_dry_run_writes_nothing(fixture_db):
    with get_conn() as conn:
        _article(conn, "https://example.org/1", "Robillard, Amy E")
        conn.commit()
    s = _run(apply=False)
    assert [c[3] for c in s["changes"]] == ["Amy E. Robillard"]
    assert _authors("https://example.org/1") == "Robillard, Amy E"


def test_backfill_apply_then_nothing_left(fixture_db):
    with get_conn() as conn:
        _article(conn, "https://example.org/1", "Robillard, Amy E")
        _article(conn, "https://example.org/2", "Ben, et al Rafoth", source="crossref",
                 journal="WLN: A Journal of Writing Center Scholarship")
        _article(conn, "https://example.org/3", "Gary A. Olson")
        conn.commit()
    s = _run(apply=True)
    assert len(s["changes"]) == 2
    assert _authors("https://example.org/1") == "Amy E. Robillard"
    assert _authors("https://example.org/2") == "Ben Rafoth"
    assert _authors("https://example.org/3") == "Gary A. Olson"
    assert s["fts_rows"] == s["article_rows"]
    with get_conn() as conn:  # FTS follows the UPDATE through the trigger
        hit = conn.execute("SELECT rowid FROM articles_fts WHERE articles_fts MATCH ?",
                           ('authors:"Amy E. Robillard"',)).fetchall()
    assert len(hit) == 1
    assert _run(apply=True)["changes"] == []


def test_backfill_renames_one_to_one_affiliations(fixture_db):
    with get_conn() as conn:
        aid = _article(conn, "https://example.org/k", "Curated and edited by Michael Kennedy")
        bid = _article(conn, "https://example.org/p", "Paul W. Daley and Herman A. Estrin")
        for article, name in ((aid, "Curated and edited by Michael Kennedy"),
                              (bid, "Paul W. Daley and Herman A. Estrin")):
            conn.execute(
                "INSERT INTO author_article_affiliations (article_id, author_name, institution_name) "
                "VALUES (?, ?, 'University of South Carolina')", (article, name))
        conn.commit()
    s = _run(apply=True)
    assert s["affiliations"] == 1
    with get_conn() as conn:
        names = dict(conn.execute(
            "SELECT article_id, author_name FROM author_article_affiliations").fetchall())
    assert names[aid] == "Michael Kennedy"
    # one composite name became two people: no single name to move it to
    assert names[bid] == "Paul W. Daley and Herman A. Estrin"


def test_backfill_keeps_a_redacted_name_redacted(fixture_db):
    from redaction import redact_author
    redact_author("Amy E. Robillard")
    with get_conn() as conn:
        # inverted, so the redaction sweep could not recognize it
        _article(conn, "https://example.org/r", "Robillard, Amy E; Sharan L. Daniel")
        conn.commit()
    _run(apply=True)
    stored = _authors("https://example.org/r")
    assert "Robillard" not in stored
    assert stored.startswith("Redacted Author ")
    assert stored.endswith("; Sharan L. Daniel")
