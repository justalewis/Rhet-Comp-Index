"""Tests for check_citations.py, the read-only integrity check."""

import sqlite3

import pytest

import check_citations
import openalex_refs
from tests.test_openalex_refs import oa_db  # noqa: F401  (fixture)
from db import get_conn


def _backup(src, dest):
    """A consistent copy, as Backup-Pinakes.ps1 takes (the WAL included)."""
    with sqlite3.connect(src) as s, sqlite3.connect(dest) as d:
        s.backup(d)


@pytest.fixture
def linked_db(oa_db):  # noqa: F811
    """oa_db with its one publisher reference linked, as cite_fetcher would."""
    with get_conn() as conn:
        conn.execute("UPDATE citations SET target_article_id = 6 WHERE target_doi = '10.1111/six'")
        conn.commit()
    yield oa_db


def test_allowlist_matches_openalex_refs():
    assert check_citations.OPENALEX_REF_JOURNALS == openalex_refs.OPENALEX_REF_JOURNALS


def test_clean_import_passes_and_backup_matches(linked_db, tmp_path, capsys):
    backup = tmp_path / "before.db"
    _backup(linked_db, backup)
    openalex_refs.run(apply=True)
    assert check_citations.run(str(linked_db), str(backup)) == 0
    out = capsys.readouterr().out
    assert "All checks passed." in out
    assert "publisher rows, backup -> now" in out and "1 -> 1" in out


@pytest.mark.parametrize("sql", [
    # an OpenAlex row on a journal outside the ten
    "INSERT INTO citations (source_article_id, raw_reference, ref_source) "
    "VALUES (4, '{\"key\": \"openalex:W1\"}', 'openalex')",
    # an OpenAlex row beside a publisher list
    "INSERT INTO citations (source_article_id, raw_reference, ref_source) "
    "VALUES (3, '{\"key\": \"openalex:W2\"}', 'openalex')",
    # a stale count
    "UPDATE articles SET internal_cited_by_count = 9 WHERE id = 5",
    # an indexed DOI left unlinked
    "INSERT INTO citations (source_article_id, target_doi, raw_reference) "
    "VALUES (3, '10.1111/rte', '{}')",
])
def test_planted_problems_fail(linked_db, sql, capsys):
    openalex_refs.run(apply=True)
    with get_conn() as conn:
        conn.execute(sql)
        conn.commit()
    assert check_citations.run(str(linked_db)) == 1
    assert "[FAIL]" in capsys.readouterr().out


def test_lost_publisher_row_fails(linked_db, tmp_path, capsys):
    backup = tmp_path / "before.db"
    _backup(linked_db, backup)
    with get_conn() as conn:
        conn.execute("DELETE FROM citations WHERE source_article_id = 3")
        conn.execute("UPDATE articles SET internal_cites_count = 0, internal_cited_by_count = 0")
        conn.commit()
    assert check_citations.run(str(linked_db), str(backup)) == 1
    assert "publisher rows lost or altered since the backup" in capsys.readouterr().out
