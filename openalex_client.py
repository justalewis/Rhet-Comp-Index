"""openalex_client.py — the OpenAlex calls the cited-by lookup makes, cached.

OpenAlex meters keyless traffic: every request without a key shares one small
daily budget per IP address, and paging through a long result list fails with
401 once it runs out. With OPENALEX_API_KEY set (a free key from
openalex.org/settings/api), requests draw on the key's own budget instead.
The key is read from the environment on every call, so setting it on the
server takes effect after a restart with no code change; without it the
lookup still runs on the shared budget and the page falls back to Pinakes-only
results when OpenAlex refuses.

Results are cached for CACHE_DAYS in a small SQLite file of their own
(openalex_cache.db beside the main database, or PINAKES_OPENALEX_CACHE). It is
a separate file so a page view never writes to articles.db, which keeps the
single-writer rule for the harvest jobs intact.

The key is sent as the `api_key` query parameter, as OpenAlex requires, so
request URLs are never logged here.
"""

import json
import logging
import os
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests

log = logging.getLogger(__name__)

try:  # standalone scripts don't go through app.py's load_dotenv()
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

OPENALEX_BASE = "https://api.openalex.org"
USER_AGENT = "Pinakes/1.0 (+https://pinakes.wacclearinghouse.org)"
CACHE_DAYS = 7
PER_PAGE = 200
MAX_PAGES = 10          # 2,000 citing works; the long tail is counted, not listed
TIMEOUT = 10


class OpenAlexError(Exception):
    """OpenAlex refused or failed; the caller falls back to Pinakes-only."""


def api_key():
    return (os.environ.get("OPENALEX_API_KEY") or "").strip() or None


def auth_params(params=None):
    """`params` plus api_key when one is configured. For the batch scripts."""
    out = dict(params or {})
    key = api_key()
    if key:
        out["api_key"] = key
    return out


def get_json(path, params=None, timeout=TIMEOUT):
    """GET {OPENALEX_BASE}{path}. Returns parsed JSON, None on 404, and raises
    OpenAlexError on anything else after one retry for 429/5xx."""
    url = OPENALEX_BASE + path
    for attempt in range(2):
        try:
            resp = requests.get(url, params=auth_params(params), timeout=timeout,
                                headers={"User-Agent": USER_AGENT})
        except requests.RequestException as exc:
            raise OpenAlexError(f"OpenAlex unreachable: {type(exc).__name__}") from None
        if resp.status_code == 404:
            return None
        if resp.status_code == 200:
            return resp.json()
        if resp.status_code in (429, 500, 502, 503, 504) and attempt == 0:
            time.sleep(1.5)
            continue
        raise OpenAlexError(f"OpenAlex returned HTTP {resp.status_code}")
    raise OpenAlexError("OpenAlex did not answer")


# ── Cache ───────────────────────────────────────────────────────────────────

def _cache_path():
    explicit = os.environ.get("PINAKES_OPENALEX_CACHE")
    if explicit:
        return explicit
    import db
    return os.path.join(os.path.dirname(db.DB_PATH), "openalex_cache.db")


def _cache_conn():
    conn = sqlite3.connect(_cache_path(), timeout=5)
    conn.execute("CREATE TABLE IF NOT EXISTS cache ("
                 "key TEXT PRIMARY KEY, payload TEXT NOT NULL, fetched_at TEXT NOT NULL)")
    return conn


def cache_get(key, max_age_days=CACHE_DAYS):
    try:
        with _cache_conn() as conn:
            row = conn.execute("SELECT payload, fetched_at FROM cache WHERE key = ?",
                               (key,)).fetchone()
    except sqlite3.Error:
        return None
    if not row:
        return None
    fetched = datetime.fromisoformat(row[1])
    if datetime.now(timezone.utc) - fetched > timedelta(days=max_age_days):
        return None
    return json.loads(row[0])


def cache_get_many(keys, max_age_days=CACHE_DAYS):
    """{key: payload} for the fresh entries among `keys`, over one connection.
    For batch jobs (openalex_refs.py) that look up thousands of keys."""
    keys = list(dict.fromkeys(keys))
    out = {}
    if not keys:
        return out
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    try:
        conn = _cache_conn()
        try:
            for i in range(0, len(keys), 500):
                chunk = keys[i:i + 500]
                for key, payload, fetched in conn.execute(
                        f"SELECT key, payload, fetched_at FROM cache WHERE key IN "
                        f"({','.join('?' * len(chunk))})", chunk):
                    if datetime.fromisoformat(fetched) >= cutoff:
                        out[key] = json.loads(payload)
        finally:
            conn.close()
    except sqlite3.Error:
        return out
    return out


def cache_put_many(items):
    """Write {key: payload} in one transaction."""
    if not items:
        return
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        conn = _cache_conn()
        try:
            with conn:
                conn.executemany("INSERT OR REPLACE INTO cache (key, payload, fetched_at) "
                                 "VALUES (?, ?, ?)",
                                 [(k, json.dumps(v), now) for k, v in items.items()])
        finally:
            conn.close()
    except sqlite3.Error as exc:
        log.warning("openalex cache write failed: %s", exc)


def cache_put(key, payload):
    try:
        with _cache_conn() as conn:
            conn.execute("INSERT OR REPLACE INTO cache (key, payload, fetched_at) "
                         "VALUES (?, ?, ?)",
                         (key, json.dumps(payload),
                          datetime.now(timezone.utc).isoformat(timespec="seconds")))
    except sqlite3.Error as exc:  # a full disk must not break the page
        log.warning("openalex cache write failed: %s", exc)


# ── Lookups ─────────────────────────────────────────────────────────────────

_CITER_FIELDS = "id,doi,display_name,publication_year,primary_location,authorships"


def _slim_citer(w):
    src = ((w.get("primary_location") or {}).get("source") or {})
    authors = [((a.get("author") or {}).get("display_name") or "")
               for a in (w.get("authorships") or [])]
    return {
        "openalex_id": (w.get("id") or "").rsplit("/", 1)[-1],
        "doi": (w.get("doi") or "").replace("https://doi.org/", "").lower() or None,
        "title": w.get("display_name") or "",
        "year": w.get("publication_year"),
        "venue": src.get("display_name") or "",
        "authors": "; ".join(a for a in authors if a),
    }


def cited_by(doi):
    """Everything OpenAlex knows to cite `doi`, cached for CACHE_DAYS.

    Returns {"work": {...} | None, "citers": [...], "total": int,
    "truncated": bool}. `work` is None when OpenAlex has no record of the
    DOI. Raises OpenAlexError when OpenAlex refuses and nothing is cached.
    """
    key = f"cited_by:{doi}"
    hit = cache_get(key)
    if hit is not None:
        return hit
    w = get_json(f"/works/doi:{doi}",
                 {"select": "id,display_name,publication_year,cited_by_count"})
    if not w:
        result = {"work": None, "citers": [], "total": 0, "truncated": False}
        cache_put(key, result)
        return result
    wid = w["id"].rsplit("/", 1)[-1]

    def fetch_page(page):
        d = get_json("/works", {"filter": f"cites:{wid}", "per-page": PER_PAGE,
                                "page": page, "select": _CITER_FIELDS})
        return d or {}

    # Page 1 says how many there are; the rest go out four at a time, which
    # turns a 1,400-citer work from ~12 s of sequential requests into ~3 s
    # and stays well under OpenAlex's 10-requests-a-second ceiling.
    first = fetch_page(1)
    total = (first.get("meta") or {}).get("count") or 0
    citers = [_slim_citer(x) for x in first.get("results") or []]
    pages = min(MAX_PAGES, -(-total // PER_PAGE))
    if pages > 1:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for d in pool.map(fetch_page, range(2, pages + 1)):
                citers += [_slim_citer(x) for x in d.get("results") or []]
    result = {
        "work": {"openalex_id": wid, "title": w.get("display_name"),
                 "year": w.get("publication_year"),
                 "cited_by_count": w.get("cited_by_count")},
        "citers": citers,
        "total": max(total, len(citers)),
        "truncated": len(citers) < total,
    }
    cache_put(key, result)
    return result
