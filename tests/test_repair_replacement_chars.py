"""Tests for repair_replacement_chars.py: restoring characters Crossref
deposits replaced with U+FFFD, without guessing the ones it can't know."""

import pytest

import db
import repair_replacement_chars as R
from db import get_conn

F = "�"


def test_page_supplies_the_lost_characters():
    page = "Volume 1 O artigo científico em um diálogo entre o pesquisador experiente e o"
    broken = f"O artigo cient{F}fico em um di{F}logo entre o pesquisador experiente"
    assert R.repair_from_page(broken, page) == \
        "O artigo científico em um diálogo entre o pesquisador experiente"


def test_page_ascii_and_mojibake_are_refused():
    broken = f"Biliteracy Agendas for WAC/WID Research and Teaching {F} On Mundane Genres"
    page = "Biliteracy Agendas for WAC/WID Research and Teaching: On Mundane Genres"
    assert R.repair_from_page(broken, page) == broken            # colon is an edit, not the char
    assert R.repair_from_page(f"Marlene Galv{F}n", "by Marlene Galvßn and", 6) == f"Marlene Galv{F}n"
    assert R.repair_from_page(f"Romeo Garc{F}a", "Romeo GarcÝa", 6) == f"Romeo Garc{F}a"


def test_names_are_matched_one_at_a_time():
    page = "Contributors: Romeo García, University of Utah; Ute Römer, Georgia State"
    assert R.repair_names_from_page(f"Caitlin Burns Allen; Romeo Garc{F}a; Ute R{F}mer", page) == \
        "Caitlin Burns Allen; Romeo García; Ute Römer"


@pytest.mark.parametrize("broken, want", [
    (f"What{F}s Love Got to Do with It?", "What’s Love Got to Do with It?"),
    (f"Blog Editors{F} Note", "Blog Editors’ Note"),
    (f"Revisiting {F}Family Matters{F}: How", "Revisiting “Family Matters”: How"),
    (f"Tutors{F} Column: {F}Navigating the {F}New Normal{F} with Abnormal Discourse{F}",
     "Tutors’ Column: “Navigating the ‘New Normal’ with Abnormal Discourse”"),
    (f"Teaching {F} On Mundane Genres", "Teaching — On Mundane Genres"),
    (f"I Don{F}t Grok You", "I Don’t Grok You"),
    # Left for a person: accented letters the context can't settle.
    (f"Didactique de l'argumentation {F}crite: Approches", f"Didactique de l'argumentation {F}crite: Approches"),
    (f"La Querelle du Go{F}t", f"La Querelle du Go{F}t"),
    (f"La Modernit{F} Esth{F}tique", f"La Modernit{F} Esth{F}tique"),
])
def test_typography(broken, want):
    assert R.repair_typography(broken) == want


def test_authors_never_get_typography():
    assert R.repair_value(f"Jos{F} E. Hern{F}ndez", "", field="authors") == (f"Jos{F} E. Hern{F}ndez", "")


def test_run_applies_and_reports(fixture_db, tmp_path):
    with get_conn() as conn:
        conn.execute("INSERT INTO articles (id, url, doi, title, authors, pub_date, journal, source) "
                     "VALUES (1, 'https://example.org/1', '10.1/x', ?, 'A B', '2020-01-01', 'J', 'crossref')",
                     (f"Students{F} Writing and {F}Voice{F}",))
        conn.execute("INSERT INTO articles (id, url, doi, title, authors, pub_date, journal, source) "
                     "VALUES (2, 'https://example.org/2', '10.1/y', ?, 'C D', '2020-01-01', 'J', 'crossref')",
                     (f"La Modernit{F} Esth{F}tique",))
        conn.commit()
    dry = R.run(apply=False, fetch=False, report_dir=str(tmp_path))
    assert dry["fields_changed"] == 1 and dry["unresolved_chars"] == 2
    assert F in db.get_article_by_id(1)["title"]
    done = R.run(apply=True, fetch=False, report_dir=str(tmp_path))
    assert done["applied"]
    assert db.get_article_by_id(1)["title"] == "Students’ Writing and “Voice”"
    assert db.get_article_by_id(2)["title"] == f"La Modernit{F} Esth{F}tique"
    # The FTS index follows the update trigger.
    with get_conn() as conn:
        hit = conn.execute("SELECT rowid FROM articles_fts WHERE articles_fts MATCH 'voice'").fetchall()
    assert [r[0] for r in hit] == [1]
