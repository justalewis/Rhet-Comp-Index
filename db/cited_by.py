"""db.cited_by — who in the index cites a given work, inside the index or not.

The citations table keeps every reference a publisher deposited, including
the ones that point outside the index. Those rows never become network edges
(the graph tools only draw articles that are in the index), but they answer a
different question: which articles here cite this outside work? This module
asks it three ways:

  - by DOI (`citers_by_doi`), which also covers an in-index article's own DOI;
  - by reference text (`citers_by_reference_text`), for works that have no
    DOI at all, such as a 1988 Educational Leadership article or an
    encyclopedia entry;
  - one step further out (`second_generation`): the articles here that cite
    the citers, which is the network a claim travels through.

It also holds the title normalization that ref_matcher.py and the OpenAlex
lookup share, so "the same title" means the same thing everywhere.
"""

import json
import re
import unicodedata

from .core import get_conn

# ── DOI and title normalization ─────────────────────────────────────────────

_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
_DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.I)


def normalize_doi(value):
    """Lower-cased bare DOI, or None if `value` is not DOI-shaped.

    Accepts the forms people paste: a bare DOI, a doi.org URL, or "doi:...".
    Synthetic scraper keys ("ref:...") are not DOIs and come back None.
    """
    if not value:
        return None
    doi = _DOI_PREFIX_RE.sub("", str(value).strip()).strip().lower()
    return doi if _DOI_RE.match(doi) else None


def normalize_title(value):
    """Fold a title to lower-case ASCII words for matching.

    Accents are dropped, tags and punctuation removed, whitespace collapsed,
    so "“Types of Writing,” Levels of Generality" and "Types of writing:
    levels of generality" compare equal.
    """
    if not value:
        return ""
    s = unicodedata.normalize("NFKD", str(value))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"[^a-z0-9 ]", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


# ── Lookups ─────────────────────────────────────────────────────────────────

_ARTICLE_COLS = ("a.id, a.title, a.authors, a.pub_date, a.journal, a.doi, "
                 "a.url, a.oa_url, a.internal_cited_by_count")


def _in_index_ids_for_doi(conn, doi):
    return [r["id"] for r in conn.execute(
        "SELECT id FROM articles WHERE doi = ? COLLATE NOCASE", (doi,)
    ).fetchall()]


def citers_by_doi(doi):
    """Articles in the index whose reference lists cite `doi`.

    Returns {"doi", "seed", "citers"}. `seed` is the in-index article that
    owns the DOI, or None when the work is outside the index. Each citer
    carries `linked_by`: 'doi' when its reference to the work carries the
    DOI, 'title' when ref_matcher.py linked it by title and author, and
    'openalex-id' when OpenAlex identified the work (a seed without a DOI).
    `via_openalex` is True when the citer's reference list came from OpenAlex
    (openalex_refs.py) rather than its publisher.
    """
    doi = normalize_doi(doi)
    if not doi:
        return {"doi": None, "seed": None, "citers": []}
    with get_conn() as conn:
        seed_ids = _in_index_ids_for_doi(conn, doi)
        seed = None
        if seed_ids:
            row = conn.execute(
                f"SELECT {_ARTICLE_COLS} FROM articles a WHERE a.id = ?",
                (seed_ids[0],),
            ).fetchone()
            seed = dict(row) if row else None
        id_clause = ""
        params = [doi]
        if seed_ids:
            id_clause = f" OR c.target_article_id IN ({','.join('?' * len(seed_ids))})"
            params += seed_ids
        rows = conn.execute(f"""
            SELECT {_ARTICLE_COLS},
                   MAX(CASE WHEN c.target_doi = ? THEN 1 ELSE 0 END) AS by_doi,
                   MAX(CASE WHEN c.match_method = 'title' THEN 1 ELSE 0 END) AS by_title,
                   MAX(CASE WHEN c.ref_source IS NULL OR c.ref_source != 'openalex'
                            THEN 1 ELSE 0 END) AS from_publisher
            FROM citations c
            JOIN articles a ON a.id = c.source_article_id
            WHERE c.target_doi = ?{id_clause}
            GROUP BY a.id
            ORDER BY a.pub_date, a.id
        """, [doi] + params).fetchall()
    citers = []
    for r in rows:
        d = dict(r)
        by_doi, by_title = d.pop("by_doi"), d.pop("by_title")
        d["linked_by"] = "doi" if by_doi else "title" if by_title else "openalex-id"
        d["via_openalex"] = not d.pop("from_publisher")
        citers.append(d)
    return {"doi": doi, "seed": seed, "citers": citers}


def _like_term(text):
    """A LIKE pattern fragment for `text` as it appears inside raw_reference.

    raw_reference is json.dumps output, so non-ASCII letters are stored as
    \\uXXXX escapes; escape the search term the same way or "Husén" never
    matches. `!` escapes LIKE's own wildcards.
    """
    escaped = json.dumps(text.lower())[1:-1]
    return escaped.replace("!", "!!").replace("%", "!%").replace("_", "!_")


def citers_by_reference_text(title, author, limit=500):
    """Articles whose stored reference lists contain a reference with both
    `title` and `author` in its text. For works without a DOI.

    Both terms are required: a title phrase alone ("Transfer of Learning")
    matches too much. Returns a list of article dicts, each with one sample
    `reference` string so a reader can check the match.
    """
    title = (title or "").strip()
    author = (author or "").strip()
    if len(title) < 8 or len(author) < 2:
        return []
    t, a = _like_term(title), _like_term(author)
    with get_conn() as conn:
        rows = conn.execute(f"""
            SELECT {_ARTICLE_COLS}, MIN(c.raw_reference) AS reference
            FROM citations c
            JOIN articles a ON a.id = c.source_article_id
            WHERE lower(c.raw_reference) LIKE ? ESCAPE '!'
              AND lower(c.raw_reference) LIKE ? ESCAPE '!'
            GROUP BY a.id
            ORDER BY a.pub_date, a.id
            LIMIT ?
        """, (f"%{t}%", f"%{a}%", limit)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["reference"] = reference_display(d.get("reference"))
        d["linked_by"] = "text"
        out.append(d)
    return out


def reference_display(raw):
    """A readable one-line version of a stored raw_reference."""
    if not raw:
        return ""
    try:
        ref = json.loads(raw)
    except (TypeError, ValueError):
        return str(raw)
    if not isinstance(ref, dict):
        return str(ref)
    if ref.get("unstructured"):
        return ref["unstructured"]
    parts = [ref.get("author"), ref.get("year") and f"({ref['year']})",
             ref.get("article-title") or ref.get("volume-title"),
             ref.get("journal-title") or ref.get("series-title")]
    return ". ".join(p for p in parts if p)


def citer_counts_for_dois(dois):
    """{doi: number of in-index articles citing it} for a batch of DOIs.

    One grouped query per 500 DOIs on the target_doi index; used to label the
    outside references on an article page without a query per reference.
    """
    norm = sorted({d for d in (normalize_doi(x) for x in dois or []) if d})
    counts = {}
    with get_conn() as conn:
        for i in range(0, len(norm), 500):
            chunk = norm[i:i + 500]
            for r in conn.execute(f"""
                SELECT target_doi, COUNT(DISTINCT source_article_id) AS n
                FROM citations
                WHERE target_doi IN ({','.join('?' * len(chunk))})
                GROUP BY target_doi
            """, chunk).fetchall():
                counts[r["target_doi"]] = r["n"]
    return counts


def articles_by_ids(ids):
    """{id: article dict} for the given ids, chunked under SQLite's limit."""
    ids = sorted({int(i) for i in ids if i is not None})
    out = {}
    with get_conn() as conn:
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            for r in conn.execute(
                f"SELECT {_ARTICLE_COLS} FROM articles a "
                f"WHERE a.id IN ({','.join('?' * len(chunk))})", chunk
            ).fetchall():
                out[r["id"]] = dict(r)
    return out


def second_generation(first_gen_ids):
    """Articles in the index that cite any of `first_gen_ids`, excluding the
    first generation itself. Each carries `cites`: the first-generation ids
    it cites, so an export can show which citer the claim came through.
    """
    first = {int(i) for i in first_gen_ids}
    if not first:
        return []
    ids = sorted(first)
    cites = {}
    with get_conn() as conn:
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            for r in conn.execute(f"""
                SELECT DISTINCT source_article_id, target_article_id
                FROM citations
                WHERE target_article_id IN ({','.join('?' * len(chunk))})
            """, chunk).fetchall():
                src = r["source_article_id"]
                if src not in first:
                    cites.setdefault(src, set()).add(r["target_article_id"])
    arts = articles_by_ids(cites)
    out = []
    for aid, targets in cites.items():
        if aid in arts:
            d = dict(arts[aid])
            d["cites"] = sorted(targets)
            out.append(d)
    out.sort(key=lambda d: ((d.get("pub_date") or ""), d["id"]))
    return out


# ── Title lookup for works found elsewhere (OpenAlex) ───────────────────────

_title_index_cache = {"fingerprint": None, "index": None}


def _title_index():
    """{normalized title: [(id, year), ...]} over the whole index, rebuilt
    only when the article count or max id changes."""
    with get_conn() as conn:
        fp = tuple(conn.execute(
            "SELECT COUNT(*), MAX(id) FROM articles").fetchone())
        if _title_index_cache["fingerprint"] == fp:
            return _title_index_cache["index"]
        index = {}
        for r in conn.execute(
            "SELECT id, title, substr(pub_date, 1, 4) AS y FROM articles "
            "WHERE title IS NOT NULL"
        ).fetchall():
            key = normalize_title(r["title"])
            if len(key) >= 20:
                year = int(r["y"]) if r["y"] and r["y"].isdigit() else None
                index.setdefault(key, []).append((r["id"], year))
    _title_index_cache.update(fingerprint=fp, index=index)
    return index


def find_article_by_title(title, year=None, index=None):
    """The in-index article whose title matches `title` exactly once
    normalized (and whose year is within one of `year`, when both are known),
    or None if there is no match or more than one.

    Pass `index` (from title_index()) when looking up many titles at once, so
    the freshness check runs once rather than once per title."""
    key = normalize_title(title)
    if len(key) < 20:
        return None
    hits = (index if index is not None else _title_index()).get(key, [])
    if year:
        hits = [h for h in hits if h[1] is None or abs(h[1] - int(year)) <= 1]
    return hits[0][0] if len(hits) == 1 else None


def title_index():
    """The current title index, for batch calls to find_article_by_title."""
    return _title_index()


def article_id_for_doi_map(dois):
    """{normalized doi: article id} for the given DOIs that are in the index."""
    norm = sorted({d for d in (normalize_doi(x) for x in dois or []) if d})
    out = {}
    with get_conn() as conn:
        for i in range(0, len(norm), 500):
            chunk = norm[i:i + 500]
            for r in conn.execute(
                f"SELECT id, lower(doi) AS d FROM articles WHERE lower(doi) IN "
                f"({','.join('?' * len(chunk))})", chunk
            ).fetchall():
                out[r["d"]] = r["id"]
    return out
