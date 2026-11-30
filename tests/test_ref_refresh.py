"""ref_refresh: an article is re-harvested only when CrossRef deposited it after we harvested its references."""

from datetime import timedelta

import pytest

import db
import ref_refresh
from tests._seed import FROZEN_NOW, J_CROSSREF


def _harvested(journal):
    with db.get_conn() as conn:
        return {r[0].lower(): r[1] for r in conn.execute(
            "SELECT doi, references_fetched_at FROM articles "
            "WHERE journal=? AND doi IS NOT NULL AND references_fetched_at IS NOT NULL", (journal,))}


def test_parse_ts_handles_both_formats():
    a = ref_refresh._parse_ts("2026-04-10 13:48:36")
    b = ref_refresh._parse_ts("2026-04-10T13:48:36Z")
    assert a == b and a.tzinfo is not None
    assert ref_refresh._parse_ts(None) is None
    assert ref_refresh._parse_ts("not a date") is None


def test_find_stale_picks_only_redeposited_articles(seeded_db, monkeypatch):
    harvested = _harvested(J_CROSSREF)
    assert len(harvested) >= 2
    newer, older, *_ = sorted(harvested)
    monkeypatch.setattr(ref_refresh, "_deposited_since", lambda issn, since: {
        newer: FROZEN_NOW.replace(tzinfo=ref_refresh.timezone.utc) + timedelta(days=30),   # backfilled later
        older: FROZEN_NOW.replace(tzinfo=ref_refresh.timezone.utc) - timedelta(days=30),   # before our harvest
        "10.9999/not-in-index": FROZEN_NOW.replace(tzinfo=ref_refresh.timezone.utc) + timedelta(days=30),
    })
    stale = ref_refresh.find_stale(J_CROSSREF)
    assert [s["doi"].lower() for s in stale] == [newer]


def test_find_stale_force_takes_every_harvested_article(seeded_db, monkeypatch):
    monkeypatch.setattr(ref_refresh, "_deposited_since",
                        lambda *a: pytest.fail("--force must not query CrossRef"))
    stale = ref_refresh.find_stale(J_CROSSREF, force=True)
    assert {s["doi"].lower() for s in stale} == set(_harvested(J_CROSSREF))


def test_one_journals_crossref_failure_does_not_stop_the_sweep(seeded_db, monkeypatch):
    def boom(issn, since):
        raise RuntimeError("CrossRef down")
    monkeypatch.setattr(ref_refresh, "_deposited_since", boom)
    assert ref_refresh.find_stale() == []


def test_force_without_journal_is_refused(seeded_db):
    with pytest.raises(ValueError):
        ref_refresh.run(force=True)
