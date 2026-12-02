"""db.core — Connection, schema, migrations, and the two SQL-building helpers
shared across submodules (_build_where, _sanitize_fts).

DB_PATH lives in the package's __init__.py; get_conn() reads it on each call
so per-test monkeypatch of `db.DB_PATH` continues to work after the split.
"""

import json
import os
import re
import sqlite3
import logging

log = logging.getLogger(__name__)


def get_conn():
    # Imported on each call so per-test `monkeypatch.setattr(db, "DB_PATH", ...)`
    # is picked up immediately, matching the pre-refactor behavior.
    from . import DB_PATH
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    # WAL mode lets readers and writers run concurrently — essential when
    # cite_fetcher.py is running alongside the live web server.
    conn.execute("PRAGMA journal_mode=WAL")
    # Wait up to 30 s if another connection holds the write lock rather than
    # immediately raising "database is locked". A scrape/fetch writes in many
    # short transactions; a concurrent writer (another fetch, a redaction
    # approval, OpenAlex enrichment) can briefly hold the lock, and the old
    # 10 s was occasionally too short. The standalone batch scripts already use
    # 60 s; 30 s is the web middle ground (WAL means reads never wait on this).
    conn.execute("PRAGMA busy_timeout=30000")
    # Performance PRAGMAs — safe with WAL and single-writer architecture.
    conn.execute("PRAGMA cache_size = -20000")       # 20 MB page cache (default ~2 MB)
    conn.execute("PRAGMA mmap_size = 134217728")     # 128 MB memory-mapped I/O
    conn.execute("PRAGMA synchronous = NORMAL")      # safe with WAL, avoids extra fsync
    conn.execute("PRAGMA temp_store = MEMORY")       # temp tables in memory
    return conn


def _create_tables(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS articles (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            url            TEXT    NOT NULL UNIQUE,
            doi            TEXT,
            title          TEXT    NOT NULL,
            authors        TEXT,
            abstract       TEXT,
            pub_date       TEXT,
            journal        TEXT    NOT NULL,
            source         TEXT    NOT NULL DEFAULT 'crossref',
            keywords       TEXT,
            tags           TEXT,
            fetched_at     TEXT    DEFAULT (datetime('now')),
            oa_url         TEXT,
            citation_count INTEGER,
            ss_id          TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_articles_pub_date
            ON articles(pub_date DESC);
        CREATE INDEX IF NOT EXISTS idx_articles_journal
            ON articles(journal);
        CREATE INDEX IF NOT EXISTS idx_articles_source
            ON articles(source);
        CREATE INDEX IF NOT EXISTS idx_articles_tags
            ON articles(tags);
        CREATE INDEX IF NOT EXISTS idx_articles_fetched_at
            ON articles(fetched_at DESC);

        CREATE TABLE IF NOT EXISTS fetch_log (
            journal         TEXT PRIMARY KEY,
            last_fetched    TEXT,
            last_pub_date   TEXT
        );
    """)
    _create_fts(conn)


def _create_fts(conn):
    """
    Create the FTS5 virtual table (content table pointing at articles)
    and the three sync triggers (insert / delete / update).

    Idempotent — IF NOT EXISTS guards mean safe to call on an existing DB.
    """
    conn.executescript("""
        -- External-content FTS5 table: index only, content read from articles
        CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
            title,
            authors,
            abstract,
            content='articles',
            content_rowid='id'
        );

        -- Keep FTS in sync with articles table
        CREATE TRIGGER IF NOT EXISTS articles_fts_ai
        AFTER INSERT ON articles BEGIN
            INSERT INTO articles_fts(rowid, title, authors, abstract)
            VALUES (new.id, new.title, new.authors, new.abstract);
        END;

        CREATE TRIGGER IF NOT EXISTS articles_fts_ad
        AFTER DELETE ON articles BEGIN
            INSERT INTO articles_fts(articles_fts, rowid, title, authors, abstract)
            VALUES ('delete', old.id, old.title, old.authors, old.abstract);
        END;

        CREATE TRIGGER IF NOT EXISTS articles_fts_au
        AFTER UPDATE OF title, authors, abstract ON articles BEGIN
            INSERT INTO articles_fts(articles_fts, rowid, title, authors, abstract)
            VALUES ('delete', old.id, old.title, old.authors, old.abstract);
            INSERT INTO articles_fts(rowid, title, authors, abstract)
            VALUES (new.id, new.title, new.authors, new.abstract);
        END;
    """)


def _migrate_v1_to_v3(conn):
    """Migrate v1 schema (doi PRIMARY KEY, no url/source) to v3."""
    log.info("v1 schema detected — migrating to v3…")
    conn.execute("ALTER TABLE articles RENAME TO articles_v1")

    old_fl_cols = [r[1] for r in conn.execute("PRAGMA table_info(fetch_log)").fetchall()]
    if "issn" in old_fl_cols:
        conn.execute("ALTER TABLE fetch_log RENAME TO fetch_log_v1")

    _create_tables(conn)

    conn.execute("""
        INSERT OR IGNORE INTO articles
            (url, doi, title, authors, abstract, pub_date, journal, source, fetched_at)
        SELECT
            'https://doi.org/' || doi,
            doi, title, authors, abstract, pub_date,
            COALESCE(journal, ''),
            'crossref',
            fetched_at
        FROM articles_v1
        WHERE doi IS NOT NULL AND doi != ''
    """)

    if "issn" in old_fl_cols:
        from journals import ISSN_TO_NAME
        rows = conn.execute("SELECT issn, fetched_at FROM fetch_log_v1").fetchall()
        for row in rows:
            name = ISSN_TO_NAME.get(row["issn"], row["issn"])
            conn.execute(
                "INSERT OR IGNORE INTO fetch_log (journal, last_fetched) VALUES (?, ?)",
                (name, row["fetched_at"])
            )

    # Rebuild FTS index from migrated rows
    conn.execute("INSERT INTO articles_fts(articles_fts) VALUES('rebuild')")
    n = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    log.info("v1→v3 migration complete — %d articles carried forward.", n)


def _migrate_v2_to_v3(conn):
    """Add keywords, tags columns and FTS5 to existing v2 schema."""
    log.info("v2 schema detected — migrating to v3…")

    existing = [r[1] for r in conn.execute("PRAGMA table_info(articles)").fetchall()]
    if "keywords" not in existing:
        conn.execute("ALTER TABLE articles ADD COLUMN keywords TEXT")
    if "tags" not in existing:
        conn.execute("ALTER TABLE articles ADD COLUMN tags TEXT")

    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_articles_tags ON articles(tags)"
    )

    _create_fts(conn)

    # Populate FTS index from existing rows
    conn.execute("INSERT INTO articles_fts(articles_fts) VALUES('rebuild')")
    log.info("v2→v3 migration complete.")


def _migrate_v3_to_v4(conn):
    """Add oa_url, citation_count, ss_id columns to existing v3 schema."""
    log.info("v3 schema detected — migrating to v4…")
    existing = [r[1] for r in conn.execute("PRAGMA table_info(articles)").fetchall()]
    for col, typedef in [("oa_url", "TEXT"), ("citation_count", "INTEGER"), ("ss_id", "TEXT")]:
        if col not in existing:
            conn.execute(f"ALTER TABLE articles ADD COLUMN {col} {typedef}")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_articles_fetched_at ON articles(fetched_at DESC)"
    )
    log.info("v3→v4 migration complete.")


def _migrate_v4_to_v5(conn):
    """Add citation columns to articles + citations table (v4 → v5)."""
    existing = [r[1] for r in conn.execute("PRAGMA table_info(articles)").fetchall()]
    for col, typedef in [
        ("crossref_cited_by_count", "INTEGER"),
        ("internal_cited_by_count", "INTEGER DEFAULT 0"),
        ("internal_cites_count",    "INTEGER DEFAULT 0"),
        ("references_fetched_at",   "TEXT"),
    ]:
        if col not in existing:
            conn.execute(f"ALTER TABLE articles ADD COLUMN {col} {typedef}")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS citations (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            source_article_id INTEGER NOT NULL REFERENCES articles(id),
            target_doi        TEXT,
            target_article_id INTEGER REFERENCES articles(id),
            raw_reference     TEXT,
            ord               INTEGER,
            created_at        TEXT    DEFAULT (datetime('now'))
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_citations_source ON citations(source_article_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_citations_target_doi ON citations(target_doi)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_citations_target_id ON citations(target_article_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_citations_source_ord ON citations(source_article_id, ord)"
    )


def _migrate_v5_to_v6(conn):
    """Add OpenAlex columns to articles; create authors and author_article_affiliations tables (v5 → v6).
    Safe to call on an already-migrated database — all operations are idempotent."""
    existing = [r[1] for r in conn.execute("PRAGMA table_info(articles)").fetchall()]
    did_work = False
    for col, typedef in [
        ("openalex_id",         "TEXT"),
        ("openalex_enriched_at","TEXT"),
        ("oa_status",           "TEXT"),
    ]:
        if col not in existing:
            conn.execute(f"ALTER TABLE articles ADD COLUMN {col} {typedef}")
            did_work = True

    conn.execute("""
        CREATE TABLE IF NOT EXISTS authors (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            name             TEXT    NOT NULL,
            openalex_id      TEXT,
            orcid            TEXT,
            institution_name TEXT,
            institution_ror  TEXT,
            UNIQUE(name)
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_authors_name ON authors(name)"
    )

    conn.execute("""
        CREATE TABLE IF NOT EXISTS author_article_affiliations (
            id                   INTEGER PRIMARY KEY AUTOINCREMENT,
            article_id           INTEGER NOT NULL REFERENCES articles(id),
            author_name          TEXT    NOT NULL,
            openalex_author_id   TEXT,
            institution_name     TEXT,
            institution_ror      TEXT,
            raw_affiliation_string TEXT,
            UNIQUE(article_id, author_name)
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_aff_article_id ON author_article_affiliations(article_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_aff_author_name ON author_article_affiliations(author_name)"
    )
    if did_work:
        log.info("v5→v6 migration complete.")


def _migrate_v6_to_v7(conn):
    """Create books table for monographs, edited collections, and their chapters (v6 → v7).
    Safe to call on an already-migrated database — uses IF NOT EXISTS throughout."""
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS books (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            doi         TEXT    UNIQUE,
            isbn        TEXT,
            title       TEXT    NOT NULL,
            record_type TEXT    NOT NULL DEFAULT 'book',
            book_type   TEXT,
            parent_id   INTEGER REFERENCES books(id),
            editors     TEXT,
            authors     TEXT,
            publisher   TEXT,
            year        INTEGER,
            pages       TEXT,
            abstract    TEXT,
            subjects    TEXT,
            cited_by    INTEGER DEFAULT 0,
            source      TEXT    NOT NULL DEFAULT 'crossref',
            fetched_at  TEXT    DEFAULT (datetime('now'))
        );

        CREATE INDEX IF NOT EXISTS idx_books_doi
            ON books(doi);
        CREATE INDEX IF NOT EXISTS idx_books_publisher
            ON books(publisher);
        CREATE INDEX IF NOT EXISTS idx_books_year
            ON books(year DESC);
        CREATE INDEX IF NOT EXISTS idx_books_record_type
            ON books(record_type);
        CREATE INDEX IF NOT EXISTS idx_books_parent_id
            ON books(parent_id);
        CREATE INDEX IF NOT EXISTS idx_books_book_type
            ON books(book_type);
    """)
    log.info("v6→v7 migration complete (books table ready).")


def _migrate_v7_to_v8(conn):
    """Add institutions, article_author_institutions, openalex_fetch_log tables (v7 → v8).
    Safe to call on already-migrated database — uses IF NOT EXISTS throughout."""
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS institutions (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            openalex_id  TEXT UNIQUE,
            ror_id       TEXT,
            display_name TEXT NOT NULL,
            country_code TEXT,
            type         TEXT
        );

        CREATE TABLE IF NOT EXISTS article_author_institutions (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            article_id          INTEGER NOT NULL REFERENCES articles(id),
            author_name         TEXT NOT NULL,
            openalex_author_id  TEXT,
            institution_id      INTEGER REFERENCES institutions(id),
            author_position     TEXT,
            UNIQUE(article_id, author_name, institution_id)
        );

        CREATE INDEX IF NOT EXISTS idx_aai_article_id
            ON article_author_institutions(article_id);
        CREATE INDEX IF NOT EXISTS idx_aai_institution_id
            ON article_author_institutions(institution_id);
        CREATE INDEX IF NOT EXISTS idx_aai_openalex_author_id
            ON article_author_institutions(openalex_author_id);

        CREATE TABLE IF NOT EXISTS openalex_fetch_log (
            article_id       INTEGER UNIQUE REFERENCES articles(id),
            fetched_at       TEXT,
            openalex_work_id TEXT,
            status           TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_oafl_status ON openalex_fetch_log(status);
    """)
    log.info("v7→v8 migration complete (institutions + fetch_log tables ready).")


def _migrate_v8_to_v9(conn):
    """Lift NOT NULL on citations.target_doi and add an `ord` column (v8 → v9).

    Pre-v9, cite_fetcher.py dropped references that lacked a DOI, which in
    humanities journals meant losing most of each article's bibliography
    (book chapters, web pages, older journals). The new schema stores every
    CrossRef reference verbatim — DOI-bearing or not — so the article page
    can render the full reference list with in-index matches highlighted.

    SQLite cannot DROP NOT NULL via ALTER, so we rebuild the table and
    copy data over. Existing rows get ord=NULL (UNIQUE still holds because
    SQLite treats each NULL as distinct); cite_fetcher.py wipes per-article
    rows before re-inserting, so the NULL-ord legacy rows disappear as each
    article is re-processed.

    Idempotent: detects the migrated state via PRAGMA table_info.
    """
    cols = conn.execute("PRAGMA table_info(citations)").fetchall()
    if not cols:
        return  # citations table not yet created (shouldn't happen post-v4)

    # cols rows: (cid, name, type, notnull, dflt_value, pk)
    target_doi_notnull = any(c[1] == "target_doi" and c[3] == 1 for c in cols)
    has_ord = any(c[1] == "ord" for c in cols)

    if not target_doi_notnull and has_ord:
        return  # already migrated

    conn.executescript("""
        CREATE TABLE citations_new (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            source_article_id INTEGER NOT NULL REFERENCES articles(id),
            target_doi        TEXT,
            target_article_id INTEGER REFERENCES articles(id),
            raw_reference     TEXT,
            ord               INTEGER,
            created_at        TEXT    DEFAULT (datetime('now'))
        );

        INSERT INTO citations_new
            (id, source_article_id, target_doi, target_article_id, raw_reference, ord, created_at)
        SELECT id, source_article_id, target_doi, target_article_id, raw_reference, NULL, created_at
        FROM citations;

        DROP TABLE citations;
        ALTER TABLE citations_new RENAME TO citations;

        CREATE INDEX IF NOT EXISTS idx_citations_source ON citations(source_article_id);
        CREATE INDEX IF NOT EXISTS idx_citations_target_doi ON citations(target_doi);
        CREATE INDEX IF NOT EXISTS idx_citations_target_id ON citations(target_article_id);
        CREATE INDEX IF NOT EXISTS idx_citations_source_ord ON citations(source_article_id, ord);
    """)
    log.info("v8→v9 migration complete (citations: target_doi nullable, ord column added).")


def _migrate_v9_to_v10(conn):
    """Add volume / issue / pages / first_page / last_page columns to articles
    (v9 → v10). These were absent from the original CrossRef-only schema; manual
    ingests of journals without DOIs (Pre/Text, JAC) need somewhere to store
    structured citation data so incoming bibliographies can match on
    (journal, volume, issue, first_page) when no DOI is available.

    All five columns are nullable — existing rows stay NULL and the
    CrossRef/OAI fetch paths are unaffected (they continue to ignore these
    fields). Idempotent via column existence check.
    """
    existing = [r[1] for r in conn.execute("PRAGMA table_info(articles)").fetchall()]
    did_work = False
    for col, typedef in [
        ("volume",     "TEXT"),
        ("issue",      "TEXT"),
        ("pages",      "TEXT"),
        ("first_page", "INTEGER"),
        ("last_page",  "INTEGER"),
    ]:
        if col not in existing:
            conn.execute(f"ALTER TABLE articles ADD COLUMN {col} {typedef}")
            did_work = True
    if did_work:
        log.info("v9→v10 migration complete (volume/issue/pages columns added).")


def _migrate_v10_to_v11(conn):
    """Add the author-redaction ledger and its meta table (v10 → v11).

    The redaction feature replaces a redacted author's name with a stable
    per-author token everywhere the name string is used as identity
    (articles.authors, the normalized author/affiliation/institution tables,
    books). The ledger is the durable record that lets every ingest path
    re-apply suppression after an upstream re-fetch hands the real name back,
    and (because we retain the plaintext name) lets a redaction be reversed.

    The ledger is a LOCKED table: no render / API / export path reads it.
    Only redaction.py (the suppression re-applier and admin review) touches it.

    Idempotent via IF NOT EXISTS.
    """
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS redaction_ledger (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            token         TEXT    NOT NULL UNIQUE,
            name          TEXT    NOT NULL,
            name_hash     TEXT    NOT NULL,
            name_variants TEXT,                 -- JSON array of additional name forms
            redacted_at   TEXT    NOT NULL DEFAULT (datetime('now')),
            request_id    INTEGER,              -- FK to redaction_requests (v12); nullable
            created_by    TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_redaction_name_hash
            ON redaction_ledger(name_hash);

        -- Small key/value store for the per-install redaction salt (so the
        -- token suffix is not a bare, dictionary-reversible hash of the name).
        CREATE TABLE IF NOT EXISTS redaction_meta (
            key   TEXT PRIMARY KEY,
            value TEXT
        );
    """)
    log.info("v10→v11 migration complete (redaction ledger ready).")


def _migrate_v11_to_v12(conn):
    """Add the redaction request queue + append-only audit log (v11 → v12).

    redaction_requests holds opt-out requests pending identity verification
    (ORCID or email) and admin review. redaction_audit is append-only proof of
    every state change — created / verified / approved / denied — written
    BEFORE the redaction fires, so a review record survives even if the request
    row is later purged. Idempotent via IF NOT EXISTS.
    """
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS redaction_requests (
            id                      INTEGER PRIMARY KEY AUTOINCREMENT,
            author_name_claimed     TEXT    NOT NULL,
            name_variants           TEXT,                 -- JSON array
            requester_email         TEXT,
            requester_orcid         TEXT,
            verification_method     TEXT    NOT NULL,     -- 'email' | 'orcid'
            verification_token_hash TEXT,                 -- sha256 of one-time email token; NULL once used
            verification_status     TEXT    NOT NULL DEFAULT 'pending',
                                                          -- pending | verified | approved | denied
            created_at              TEXT    NOT NULL DEFAULT (datetime('now')),
            verified_at             TEXT,
            decided_at              TEXT,
            decided_by              TEXT,
            note                    TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_redaction_requests_status
            ON redaction_requests(verification_status);
        CREATE INDEX IF NOT EXISTS idx_redaction_requests_token
            ON redaction_requests(verification_token_hash);

        CREATE TABLE IF NOT EXISTS redaction_audit (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            request_id  INTEGER,
            event       TEXT    NOT NULL,
            actor       TEXT,
            detail      TEXT,
            at          TEXT    NOT NULL DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_redaction_audit_request
            ON redaction_audit(request_id);
    """)
    log.info("v11→v12 migration complete (redaction request queue + audit ready).")


def _migrate_v12_to_v13(conn):
    """Add the WAC Clearinghouse publisher-dashboard tables (v12 → v13).

    The /wac page profiles the WAC Clearinghouse AS A PRESS — the whole
    catalog under DOI prefix 10.37514 (journal articles + book chapters +
    edited collections + monographs), which otherwise lives split across the
    `articles` and `books` tables. Rather than UNION those two differently-
    shaped tables on every request, the dashboard reads a denormalized,
    purpose-built pair of tables rebuilt idempotently from a CrossRef harvest
    by ingest_wac.py:

      wac_works    — one row per work (any type), with type, year, journal/
                     container, parent-book linkage, inbound citation count,
                     and auto-tags.
      wac_authors  — one row per (work, person), author OR editor, carrying
                     the raw CrossRef affiliation string plus a lightly
                     normalized institution (OpenAlex-enriched where the DOI
                     overlaps the articles table).

    These tables are READ-ONLY to the web app; only ingest_wac.py writes them.
    Idempotent via IF NOT EXISTS.
    """
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS wac_works (
            doi         TEXT    PRIMARY KEY,
            type        TEXT,
            title       TEXT,
            year        INTEGER,
            pub_date    TEXT,
            journal     TEXT,
            container   TEXT,
            parent_doi  TEXT,
            isbn        TEXT,
            pages       TEXT,
            cited_by    INTEGER DEFAULT 0,
            n_authors   INTEGER DEFAULT 0,
            n_editors   INTEGER DEFAULT 0,
            tags        TEXT,
            url         TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_wac_works_type   ON wac_works(type);
        CREATE INDEX IF NOT EXISTS idx_wac_works_year   ON wac_works(year);
        CREATE INDEX IF NOT EXISTS idx_wac_works_journal ON wac_works(journal);
        CREATE INDEX IF NOT EXISTS idx_wac_works_parent ON wac_works(parent_doi);

        CREATE TABLE IF NOT EXISTS wac_authors (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            work_doi        TEXT    NOT NULL,
            seq             INTEGER,
            name            TEXT    NOT NULL,
            family          TEXT,
            role            TEXT,
            affiliation_raw TEXT,
            institution     TEXT,
            country         TEXT,
            is_person       INTEGER DEFAULT 1
        );
        CREATE INDEX IF NOT EXISTS idx_wac_authors_work ON wac_authors(work_doi);
        CREATE INDEX IF NOT EXISTS idx_wac_authors_name ON wac_authors(name);
        CREATE INDEX IF NOT EXISTS idx_wac_authors_inst ON wac_authors(institution);
    """)
    log.info("v12→v13 migration complete (WAC publisher tables ready).")


def _migrate_v13_to_v14(conn):
    """Add the community tag tables: user_tags + tag_feedback (v13 → v14).

    These hold visitor contributions and are deliberately SEPARATE from
    articles.tags. The classifier (tagger.py) owns articles.tags and retag.py
    rewrites that column wholesale; anything user-submitted that lived there
    would be clobbered on the next retag. So:

      user_tags    — visitor-proposed topic tags, moderated. status is
                     pending|approved|rejected; UNIQUE(article_id, tag) collapses
                     duplicate suggestions (votes counts corroboration, an admin
                     signal — moderation is the real gate). in_vocab flags
                     whether the tag matches the 61-term classifier vocabulary.
                     Approved rows are unioned into the tag filter at read time
                     (see _build_where) and rendered alongside classifier tags.
      tag_feedback — 👍/👎 on an EXISTING classifier tag. UNIQUE(article_id, tag,
                     client_ip) gives one vote per IP per tag (a re-POST flips
                     it). Never changes articles.tags; it's signal for tuning the
                     classifier triggers by hand.

    Idempotent via IF NOT EXISTS.
    """
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS user_tags (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            article_id  INTEGER NOT NULL REFERENCES articles(id),
            tag         TEXT    NOT NULL,
            in_vocab    INTEGER NOT NULL DEFAULT 0,
            status      TEXT    NOT NULL DEFAULT 'pending',
            votes       INTEGER NOT NULL DEFAULT 1,
            client_ip   TEXT,
            created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
            decided_at  TEXT,
            decided_by  TEXT,
            UNIQUE(article_id, tag)
        );
        CREATE INDEX IF NOT EXISTS idx_user_tags_article
            ON user_tags(article_id);
        CREATE INDEX IF NOT EXISTS idx_user_tags_status
            ON user_tags(status);

        CREATE TABLE IF NOT EXISTS tag_feedback (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            article_id  INTEGER NOT NULL REFERENCES articles(id),
            tag         TEXT    NOT NULL,
            vote        INTEGER NOT NULL,
            client_ip   TEXT,
            created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
            UNIQUE(article_id, tag, client_ip)
        );
        CREATE INDEX IF NOT EXISTS idx_tag_feedback_article
            ON tag_feedback(article_id);
    """)
    log.info("v13→v14 migration complete (community tag tables ready).")


def _migrate_v14_to_v15(conn):
    """Add the article suppression blocklist (v14 → v15).

    The article-level analog of the author redaction ledger: a durable record
    of DOIs/URLs that must never live in the index (test deposits like the WAC
    "ebizonTest" rows, spam, retracted junk). upsert_article consults it on
    every write so a suppressed record cannot be resurrected by the next
    CrossRef fetch, and db.resweep_suppressed_articles() re-purges after each
    refresh. Reversible: remove the row to allow re-ingestion.

    Idempotent via IF NOT EXISTS.
    """
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS suppressed_articles (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            doi         TEXT,
            url         TEXT,
            reason      TEXT,
            created_at  TEXT DEFAULT (datetime('now')),
            created_by  TEXT
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_suppressed_doi
            ON suppressed_articles(doi) WHERE doi IS NOT NULL AND doi != '';
        CREATE UNIQUE INDEX IF NOT EXISTS idx_suppressed_url
            ON suppressed_articles(url) WHERE url IS NOT NULL AND url != '';
    """)
    log.info("v14→v15 migration complete (article suppression blocklist ready).")


def _migrate_v15_to_v16(conn):
    """Add saved-search email alerts (v15 → v16).

    A subscription is an email address plus a frozen copy of the index's own
    filter grammar (journal/source/q/year/tag) — the same dict `_build_where`
    already understands, so the digest runs the subscriber's saved search
    through the identical code path the website uses. Nothing here is a new
    query engine.

    Three columns carry the design:

    `filters_hash` is sha256 over the canonicalized filter dict. Paired with
    email in a UNIQUE index, it is what makes "subscribe" idempotent — a
    double-submitted form or a second click on the same saved search cannot
    produce two subscriptions that both mail the reader.

    `watermark_id` is the highest article id already sent. It is seeded to the
    current MAX(articles.id) at verification, not to 0, so a new subscriber's
    first digest contains only what arrives after they signed up rather than
    the entire back catalogue.

    `verify_token_hash` stores only a hash, following the redaction request
    queue (v12): the raw token lives just long enough to be put in one email,
    and a database read cannot forge a confirmation.

    `unsub_token` is stored in the clear, and that asymmetry is deliberate.
    Every digest has to regenerate the unsubscribe link, so it cannot be a
    write-once secret; deriving it from PINAKES_SECRET_KEY instead would break
    every link already sitting in somebody's mail archive the day that key is
    rotated. Hashing buys nothing here anyway — an attacker who can read this
    table already has the subscriber list, and the worst a leaked unsubscribe
    token permits is unsubscribing someone. The verify token is different: a
    leaked one would let an attacker activate a subscription for an address
    that never consented, so that one stays hashed.

    alert_sends is the append-only record of what actually went out — the only
    way to answer "why did I get two of these" after the fact.

    Idempotent via IF NOT EXISTS.
    """
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS alert_subscriptions (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            email             TEXT    NOT NULL,
            filters_json      TEXT    NOT NULL,
            filters_hash      TEXT    NOT NULL,
            label             TEXT,
            cadence           TEXT    NOT NULL DEFAULT 'weekly',
            status            TEXT    NOT NULL DEFAULT 'pending',
            watermark_id      INTEGER NOT NULL DEFAULT 0,
            created_at        TEXT    DEFAULT (datetime('now')),
            verified_at       TEXT,
            last_sent_at      TEXT,
            send_count        INTEGER NOT NULL DEFAULT 0,
            verify_token_hash TEXT,
            unsub_token       TEXT    NOT NULL,
            created_ip        TEXT
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_alert_sub_unique
            ON alert_subscriptions(email, filters_hash);
        CREATE INDEX IF NOT EXISTS idx_alert_sub_due
            ON alert_subscriptions(status, cadence);
        CREATE INDEX IF NOT EXISTS idx_alert_sub_verify_token
            ON alert_subscriptions(verify_token_hash);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_alert_sub_unsub_token
            ON alert_subscriptions(unsub_token);

        CREATE TABLE IF NOT EXISTS alert_sends (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            sub_id        INTEGER NOT NULL,
            sent_at       TEXT DEFAULT (datetime('now')),
            article_count INTEGER,
            max_id        INTEGER,
            ok            INTEGER
        );
        CREATE INDEX IF NOT EXISTS idx_alert_sends_sub
            ON alert_sends(sub_id, sent_at DESC);
    """)
    log.info("v15→v16 migration complete (saved-search email alerts ready).")


# Uniqueness guards on citations (v17). Two partial indexes rather than one
# index over COALESCE(target_article_id, target_doi, raw_reference):
#   - a reference resolved to an indexed article may appear once per citing
#     article, whatever DOI or text it arrived with;
#   - an unresolved reference with a DOI (or a scraper's synthetic "ref:" key)
#     may appear once per citing article.
# References with neither (books, web pages, older journals in a CrossRef
# deposit) stay unconstrained, so two DOI-less entries in one bibliography are
# never refused, and raw_reference stays out of the index: it is long, and
# redaction.py rewrites it in place.
CITATION_UNIQUE_INDEXES = (
    ("idx_citations_unique_target",
     "CREATE UNIQUE INDEX IF NOT EXISTS idx_citations_unique_target "
     "ON citations(source_article_id, target_article_id) "
     "WHERE target_article_id IS NOT NULL"),
    ("idx_citations_unique_doi",
     "CREATE UNIQUE INDEX IF NOT EXISTS idx_citations_unique_doi "
     "ON citations(source_article_id, target_doi) "
     "WHERE target_article_id IS NULL AND target_doi IS NOT NULL"),
)


def ensure_citation_unique_indexes(conn):
    """Create the citations uniqueness guards. Returns the names of any guard
    that could not be built because the table already holds duplicate rows
    (dedupe_citations.py clears those); an empty list means both are in place."""
    missing = []
    for name, ddl in CITATION_UNIQUE_INDEXES:
        try:
            conn.execute(ddl)
        except sqlite3.IntegrityError:
            missing.append(name)
    return missing


def _migrate_v16_to_v17(conn):
    """Stop duplicate citation rows at the schema (v16 → v17).

    From v9 to v16 the citations table had no uniqueness constraint, and the
    weekly LiCS galley scrape re-inserted every DOI-bearing reference on each
    run. Every internal metric counts rows, so a pair stored 38 times counted
    as 38 citations.

    The guards cannot be built over existing duplicates, and deleting rows is
    not something a startup migration should do unattended. On a database
    that still holds duplicates this logs a warning and leaves the table as it
    is; dedupe_citations.py --yes removes them (after a backup) and builds the
    indexes. Fresh databases get the guards immediately. Idempotent.
    """
    missing = ensure_citation_unique_indexes(conn)
    if missing:
        log.warning(
            "citations holds duplicate rows, so %s could not be created. "
            "Run `python dedupe_citations.py` to review, then `--yes` to fix.",
            ", ".join(missing),
        )


def _migrate_v18_to_v19(conn):
    """Record where each reference row came from (v18 → v19).

    `citations.ref_source` is NULL for rows from the publisher's own reference
    list (Crossref deposits, and the lists Pinakes scrapes from journal sites)
    and 'openalex' for rows openalex_refs.py takes from OpenAlex, for articles
    in a few journals whose publishers deposit no list. A publisher list
    always wins: openalex_refs.py skips any article that has one and removes
    its OpenAlex rows, and cite_fetcher drops them when Crossref returns a
    list. Idempotent via PRAGMA inspection.
    """
    cols = {r[1] for r in conn.execute("PRAGMA table_info(citations)").fetchall()}
    if "ref_source" not in cols:
        conn.execute("ALTER TABLE citations ADD COLUMN ref_source TEXT")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_citations_ref_source "
        "ON citations(ref_source) WHERE ref_source IS NOT NULL"
    )


def _migrate_v17_to_v18(conn):
    """Record how each in-index citation link was made (v17 → v18).

    `citations.match_method` is NULL for rows written before v18 and by the
    harvesters, which only ever link by DOI; 'doi' for links that
    ref_matcher.py re-resolved by DOI; and 'title' for links ref_matcher.py
    made by title and author to an article that has no DOI. A DOI always
    outranks a title match: the matcher never title-matches a reference that
    carries a real DOI, and on every run it re-resolves any title-matched row
    that has since gained one. The column is what lets it find those rows,
    and what lets the article page mark a link as inferred rather than
    deposited. Idempotent via PRAGMA inspection.
    """
    cols = {r[1] for r in conn.execute("PRAGMA table_info(citations)").fetchall()}
    if "match_method" not in cols:
        conn.execute("ALTER TABLE citations ADD COLUMN match_method TEXT")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_citations_match_method "
        "ON citations(match_method) WHERE match_method IS NOT NULL"
    )


def init_db():
    with get_conn() as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(articles)").fetchall()]

        if not cols:
            # Fresh database
            _create_tables(conn)
        elif "url" not in cols:
            # v1 schema
            _migrate_v1_to_v3(conn)
        elif "keywords" not in cols:
            # v2 schema
            _migrate_v2_to_v3(conn)
        elif "oa_url" not in cols:
            # v3 schema — add v4 columns
            _migrate_v3_to_v4(conn)

        if "references_fetched_at" not in cols:
            _migrate_v4_to_v5(conn)

        # Always run v6 migration — it uses IF NOT EXISTS / column-existence checks
        # so it is safe to call on an already-migrated database.
        _migrate_v5_to_v6(conn)

        # Always run v7 migration — idempotent via IF NOT EXISTS.
        _migrate_v6_to_v7(conn)

        # Always run v8 migration — idempotent via IF NOT EXISTS.
        _migrate_v7_to_v8(conn)

        # Always run v9 migration — idempotent via PRAGMA inspection.
        _migrate_v8_to_v9(conn)

        # Always run v10 migration — idempotent via column existence check.
        _migrate_v9_to_v10(conn)

        # Always run v11 migration — idempotent via IF NOT EXISTS.
        _migrate_v10_to_v11(conn)

        # Always run v12 migration — idempotent via IF NOT EXISTS.
        _migrate_v11_to_v12(conn)

        # Always run v13 migration — idempotent via IF NOT EXISTS.
        _migrate_v12_to_v13(conn)

        # Always run v14 migration — idempotent via IF NOT EXISTS.
        _migrate_v13_to_v14(conn)

        # Always run v15 migration — idempotent via IF NOT EXISTS.
        _migrate_v14_to_v15(conn)

        # Always run v16 migration — idempotent via IF NOT EXISTS.
        _migrate_v15_to_v16(conn)

        # Always run v17 migration — idempotent via IF NOT EXISTS; a no-op
        # with a warning while duplicate citation rows remain.
        _migrate_v16_to_v17(conn)

        # Always run v18 migration — idempotent via PRAGMA inspection.
        _migrate_v17_to_v18(conn)

        # Always run v19 migration — idempotent via PRAGMA inspection.
        _migrate_v18_to_v19(conn)

        conn.commit()


# --- Link hygiene -----------------------------------------------------------
_SAFE_URL_SCHEMES = ("http://", "https://")

# Synthetic identifiers, not links. Two manually-indexed journals have no web
# page per article -- JAC was transcribed from CompPile records and Pre/Text
# from print -- so the NOT NULL `url` column carries a stable synthetic id
# ("jac:...", "pretext:...") instead. They must survive the scheme guard on
# re-ingest. They are inert as hrefs: an unrecognised scheme is a dead link,
# not a script.
_SYNTHETIC_URL_SCHEMES = ("jac:", "pretext:")


def is_synthetic_id(url):
    """True if `url` is one of the internal synthetic article identifiers."""
    if not url:
        return False
    return str(url).strip().lower().startswith(_SYNTHETIC_URL_SCHEMES)


def year_range_sql(col, year_from=None, year_to=None):
    """(clauses, params) limiting SUBSTR(col, 1, 4) to [year_from, year_to].

    Blank, non-numeric or out-of-range (outside 1000-2999) bounds are ignored
    rather than rejected, and a reversed range is swapped, so a stray query
    string can never turn into an error or an empty chart. A row with a NULL
    date is excluded once either bound is active, which is the behaviour the
    existing citation filters already have.
    """
    def _y(v):
        try:
            n = int(v)
        except (TypeError, ValueError):
            return None
        return n if 1000 <= n <= 2999 else None

    yf, yt = _y(year_from), _y(year_to)
    if yf and yt and yf > yt:
        yf, yt = yt, yf
    clauses, params = [], []
    if yf:
        clauses.append(f"SUBSTR({col}, 1, 4) >= ?")
        params.append(f"{yf:04d}")
    if yt:
        clauses.append(f"SUBSTR({col}, 1, 4) <= ?")
        params.append(f"{yt:04d}")
    return clauses, params


def safe_link(url):
    """Return `url` if it is a plain http(s) link, else None.

    Article and open-access links come from upstream -- scraped journal HTML,
    OpenAlex, Unpaywall -- and are rendered straight into href attributes.
    Jinja escapes the attribute *value* but does not police the *scheme*, so a
    "javascript:" or "data:text/html" URL would render as a live, clickable
    link. Rejecting at the storage boundary means every render and export path
    inherits the guarantee, the same reasoning as the suppression and
    author-redaction choke-points in db.articles.

    Control characters are stripped before the scheme test because browsers
    ignore them when resolving one -- a tab inside "java<TAB>script:" still
    resolves to the javascript: scheme.
    """
    if not url:
        return None
    cleaned = str(url).strip()
    probe = "".join(ch for ch in cleaned if ch > " ").lower()
    if probe.startswith(_SAFE_URL_SCHEMES):
        return cleaned
    return None


def _sanitize_fts(q: str) -> str:
    """
    Prepare a user search string for FTS5 MATCH.

    If the query looks like a structured FTS expression (contains quotes,
    boolean operators, or wildcards), pass it through unchanged.
    Otherwise, split into words and wrap each as a prefix search so that
    e.g. "genre peda" matches "genre pedagogy".
    """
    q = q.strip()
    if not q:
        return '""'
    # Let structured queries through as-is
    if any(tok in q for tok in ('"', '*', ' AND ', ' OR ', ' NOT ')):
        return q
    # Prefix-search each word: "word"* (matches word and any continuation)
    words = q.split()
    return " ".join(f'"{w}"*' for w in words)


def _build_where(journal=None, source=None, q=None,
                 year_from=None, year_to=None, tag=None, min_id=None):
    """Build (WHERE clause string, params list) for article queries.

    `min_id` restricts to rows inserted after a given article id. It exists for
    the email-alert digest, which needs "what has arrived since I last wrote to
    this subscriber" and cannot ask that question with dates: articles are
    routinely ingested with pub_dates years in the past, so a pub_date window
    would miss them and a fetched_at window would re-send everything the first
    time any backfill rewrote a timestamp. The article id is monotonic on
    insert and nothing updates it, which makes it the one durable watermark.
    """
    where, params = [], []

    if min_id:
        where.append("a.id > ?")
        params.append(min_id)

    if q:
        safe = _sanitize_fts(q)
        where.append(
            "a.id IN (SELECT rowid FROM articles_fts WHERE articles_fts MATCH ?)"
        )
        params.append(safe)

    if journal:
        if isinstance(journal, list):
            placeholders = ",".join("?" * len(journal))
            where.append(f"a.journal IN ({placeholders})")
            params.extend(journal)
        else:
            where.append("a.journal = ?")
            params.append(journal)

    if source:
        where.append("a.source = ?")
        params.append(source)

    if year_from:
        where.append("a.pub_date >= ?")
        params.append(f"{year_from}-01-01")

    if year_to:
        where.append("a.pub_date <= ?")
        params.append(f"{year_to}-12-31")

    if tag:
        # Classifier tags are stored denormalized as "|tag1|tag2|" — match a
        # complete entry. An article also matches if a visitor-proposed tag of
        # the same name has been APPROVED (the crowdsourced layer is a
        # first-class filter target); the subquery is only added when a tag
        # filter is active, so untagged queries pay nothing.
        #
        # Approved user tags are stored lowercase (normalize_tag) and SQLite LIKE
        # is case-insensitive for ASCII, so we lowercase the incoming tag to keep
        # BOTH predicates case-insensitive — a hand-typed mixed-case ?tag= URL
        # then matches community tags the same way it matches classifier tags.
        # (Approved tags are filterable here but, by design for v1, are not
        # surfaced in the global tag cloud / sidebar, which read articles.tags
        # only; reaching one means clicking it on an article or typing the URL.)
        where.append(
            "(a.tags LIKE ? OR a.id IN "
            "(SELECT article_id FROM user_tags WHERE tag = ? AND status = 'approved'))"
        )
        params.append(f"%|{tag}|%")
        params.append(tag.lower())

    clause = ("WHERE " + " AND ".join(where)) if where else ""
    return clause, params
