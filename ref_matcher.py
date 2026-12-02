"""
ref_matcher.py — link stored references to articles in the index, DOI first,
then by title and author for articles that have no DOI.

The harvesters link a reference to an article only when the reference carries
the article's DOI. That leaves the journals without DOIs (Composition Forum,
WPA, Kairos, Composition Studies, Enculturation, ...) almost invisible as
cited works: before this pass, Composition Forum had about 15 incoming links
in the whole database and WPA had 1, though their articles are cited all the
time. This pass closes that gap in two steps, and the order is the rule:

  1. DOI. Every reference whose DOI belongs to an article in the index is
     linked to it (match_method 'doi'). That includes references the
     harvesters left unlinked because the article arrived after them, and
     references that were linked by title before they, or a re-deposit,
     brought a DOI. A DOI always supersedes a title match: if the DOI says
     the reference is something else, the title link goes.
  2. Title and author. A reference with no DOI is linked to an article with
     no DOI when the article's whole title appears in the reference, the
     years agree within one, and one of the article's authors' surnames
     appears before the title. A title alone is not enough. Generic titles
     ("Introduction", "Editors' Note") and reviews, which often share the
     title of the book they review, are never candidates, and a reference
     that fits more than one article is left alone.

Links made here carry match_method = 'title', and the article page marks them
"linked by title". cite_fetcher.py, ref_refresh.py and scrape_lics_refs.py
rewrite an article's reference rows when they re-harvest it; the rewritten
rows come back unlinked and the next run of this pass re-links them, so it
runs in weekly maintenance after those steps.

Usage:
    python ref_matcher.py              # dry run: report what would change
    python ref_matcher.py --apply
    python ref_matcher.py --report out.csv
"""

import argparse
import csv
import json
import logging
import re
import unicodedata

from db import get_conn, init_db, update_citation_counts
from db.cited_by import normalize_title

log = logging.getLogger(__name__)

_REAL_DOI = "target_doi LIKE '10.%'"
_MIN_TITLE_CHARS = 20
_MIN_TITLE_WORDS = 3
_YEAR_RE = re.compile(r"\b(1[89]\d\d|20\d\d)\b")

# Titles that recur across journals and issues and so identify nothing.
_GENERIC = {
    "introduction", "editors introduction", "editor s introduction",
    "editors note", "editor s note", "from the editor", "from the editors",
    "editorial", "letter from the editor", "letter from the editors",
    "introduction to the special issue", "preface", "foreword", "afterword",
    "contributors", "notes on contributors", "book reviews", "reviews",
    "review essay", "in memoriam", "call for papers", "announcements",
    "front matter", "back matter", "table of contents", "erratum",
    "corrigendum", "acknowledgments", "acknowledgements", "index",
}
_REVIEW_PREFIXES = ("review of ", "book review", "reviews of ", "reviewed work",
                    "a review of ")


def _ascii_words(s):
    return normalize_title(s).split()


def _surnames(authors):
    """Lower-case ASCII surnames from an "A. Name; B. Name" author string."""
    out = set()
    for name in (authors or "").split(";"):
        name = name.strip()
        if not name or name.startswith("Redacted Author"):
            continue
        if "," in name:                       # "Last, First"
            last = name.split(",")[0]
        else:
            last = name.split()[-1]
        w = _ascii_words(last)
        if w and len(w[-1]) >= 2:
            out.add(w[-1])
    return out


# ── Candidate articles ──────────────────────────────────────────────────────

def load_candidates(conn):
    """DOI-less articles worth matching, indexed by their first three title
    words. Returns ({first-three-words: [candidate, ...]}, count)."""
    by_key = {}
    n = 0
    for r in conn.execute(
        "SELECT id, title, authors, substr(pub_date, 1, 4) AS y FROM articles "
        "WHERE title IS NOT NULL AND (doi IS NULL OR doi NOT LIKE '10.%')"
    ).fetchall():
        norm = normalize_title(r["title"])
        words = norm.split()
        if (len(norm) < _MIN_TITLE_CHARS or len(words) < _MIN_TITLE_WORDS
                or norm in _GENERIC or norm.startswith(_REVIEW_PREFIXES)):
            continue
        cand = {
            "id": r["id"],
            "title": r["title"],
            "words": words,
            "year": int(r["y"]) if r["y"] and r["y"].isdigit() else None,
            "surnames": _surnames(r["authors"]),
        }
        by_key.setdefault(tuple(words[:3]), []).append(cand)
        n += 1
    return by_key, n


# ── Reference parsing ───────────────────────────────────────────────────────

def reference_parts(raw):
    """(text, author_hint, years) from a stored raw_reference.

    `text` is everything a title could hide in: the deposited article and
    volume titles and the unstructured string. `author_hint` is the deposited
    author field, when there is one. `years` is every plausible year."""
    try:
        ref = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        ref = {"unstructured": str(raw)}
    if not isinstance(ref, dict):
        ref = {"unstructured": str(ref)}
    pieces = [ref.get("article-title"), ref.get("volume-title"),
              ref.get("unstructured")]
    text = " | ".join(p for p in pieces if p)
    years = {int(y) for y in _YEAR_RE.findall(" ".join(
        str(x) for x in (ref.get("year"), ref.get("unstructured")) if x))}
    return text, (ref.get("author") or ""), years


def match_reference(raw, candidates):
    """The candidate this reference cites, or (None, reason).

    Returns (candidate, evidence) on a single confident match."""
    text, author_hint, years = reference_parts(raw)
    if not text:
        return None, "empty"
    words = normalize_title(text).split()
    hits = {}
    for i in range(len(words) - 2):
        for cand in candidates.get(tuple(words[i:i + 3]), ()):
            cw = cand["words"]
            if words[i:i + len(cw)] != cw:
                continue
            # Author check: a surname in the deposited author field or in the
            # text before the title (every citation style puts authors first).
            before = set(words[:i]) | set(_ascii_words(author_hint))
            author_ok = bool(cand["surnames"] & before) if cand["surnames"] else None
            year_ok = (any(abs(y - cand["year"]) <= 1 for y in years)
                       if years and cand["year"] else None)
            if author_ok is False or year_ok is False:
                continue
            if author_ok is None and year_ok is None and len(" ".join(cw)) < 40:
                continue
            hits[cand["id"]] = (cand, {"author": author_ok, "year": year_ok})
    if len(hits) == 1:
        return next(iter(hits.values()))
    return None, ("ambiguous" if hits else "no match")


# ── The pass ────────────────────────────────────────────────────────────────

def run(apply=False, report=None):
    """DOI pass then title pass. Returns a summary dict."""
    with get_conn() as conn:
        doi_map = {r["d"]: r["id"] for r in conn.execute(
            "SELECT lower(doi) AS d, id FROM articles WHERE doi LIKE '10.%'").fetchall()}
        linked = {}                 # (source, target) -> (row id, method)
        for r in conn.execute(
            "SELECT id, source_article_id s, target_article_id t, match_method m "
            "FROM citations WHERE target_article_id IS NOT NULL").fetchall():
            linked.setdefault((r["s"], r["t"]), (r["id"], r["m"]))

        updates = []                # (target or None, method or None, row id)
        rows_report = []
        stats = {"doi_linked": 0, "doi_superseded_title": 0, "title_linked": 0,
                 "title_ambiguous": 0, "duplicates_skipped": 0}

        # 1. DOI pass.
        for r in conn.execute(f"""
            SELECT id, source_article_id s, target_doi d, target_article_id t, match_method m
            FROM citations
            WHERE {_REAL_DOI}
              AND (target_article_id IS NULL OR match_method = 'title')
        """).fetchall():
            want = doi_map.get(r["d"])
            if r["m"] == "title":
                stats["doi_superseded_title"] += 1
                linked.pop((r["s"], r["t"]), None)
            if want is None or want == r["s"]:
                if r["m"] == "title":
                    updates.append((None, None, r["id"]))
                continue
            other = linked.get((r["s"], want))
            if other and other[0] != r["id"]:
                if other[1] == "title":
                    updates.append((None, None, other[0]))   # DOI outranks title
                else:
                    stats["duplicates_skipped"] += 1
                    if r["m"] == "title":
                        updates.append((None, None, r["id"]))
                    continue
            updates.append((want, "doi", r["id"]))
            linked[(r["s"], want)] = (r["id"], "doi")
            stats["doi_linked"] += 1

        # 2. Title pass.
        candidates, n_cand = load_candidates(conn)
        stats["candidate_articles"] = n_cand
        rows = conn.execute("""
            SELECT c.id, c.source_article_id s, c.raw_reference raw
            FROM citations c
            WHERE c.target_article_id IS NULL
              AND COALESCE(c.target_doi, '') NOT LIKE '10.%'
              AND c.raw_reference IS NOT NULL
        """).fetchall()
        stats["doi_less_references"] = len(rows)
        titles = {}
        for r in rows:
            cand, evidence = match_reference(r["raw"], candidates)
            if cand is None:
                if evidence == "ambiguous":
                    stats["title_ambiguous"] += 1
                continue
            if cand["id"] == r["s"] or (r["s"], cand["id"]) in linked:
                stats["duplicates_skipped"] += 1
                continue
            updates.append((cand["id"], "title", r["id"]))
            linked[(r["s"], cand["id"])] = (r["id"], "title")
            stats["title_linked"] += 1
            if report:
                titles[r["id"]] = (r["s"], cand, evidence, r["raw"])

        if report:
            src_titles = {}
            ids = {v[0] for v in titles.values()}
            for i in range(0, len(ids), 500):
                chunk = list(ids)[i:i + 500]
                for a in conn.execute(
                    f"SELECT id, title, journal FROM articles WHERE id IN "
                    f"({','.join('?' * len(chunk))})", chunk).fetchall():
                    src_titles[a["id"]] = (a["title"], a["journal"])
            for row_id, (s, cand, ev, raw) in titles.items():
                st, sj = src_titles.get(s, ("", ""))
                rows_report.append({
                    "citation_id": row_id, "source_id": s, "source_journal": sj,
                    "source_title": st, "target_id": cand["id"],
                    "target_title": cand["title"], "target_year": cand["year"],
                    "author_check": ev["author"], "year_check": ev["year"],
                    "reference": _display(raw),
                })
            with open(report, "w", newline="", encoding="utf-8-sig") as fh:
                w = csv.DictWriter(fh, fieldnames=list(rows_report[0]) if rows_report
                                   else ["citation_id"])
                w.writeheader()
                w.writerows(rows_report)

        if apply and updates:
            conn.executemany(
                "UPDATE citations SET target_article_id = ?, match_method = ? WHERE id = ?",
                updates)
            update_citation_counts(conn)
            conn.commit()

    stats["applied"] = bool(apply)
    log.info("reference matching: %s", stats)
    return stats


def _display(raw):
    from db.cited_by import reference_display
    return reference_display(raw)


def main():
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s  %(levelname)-7s  %(message)s",
                        datefmt="%H:%M:%S")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the links")
    ap.add_argument("--report", help="CSV of every title link made or proposed")
    args = ap.parse_args()
    init_db()
    s = run(apply=args.apply, report=args.report)
    verb = "made" if s["applied"] else "would make"
    print(f"DOI pass: {s['doi_linked']} links {verb} "
          f"({s['doi_superseded_title']} title links re-resolved by DOI).\n"
          f"Title pass: {s['title_linked']} links {verb} from "
          f"{s['doi_less_references']} DOI-less references to "
          f"{s['candidate_articles']} DOI-less articles; "
          f"{s['title_ambiguous']} ambiguous left alone; "
          f"{s['duplicates_skipped']} duplicates skipped.")


if __name__ == "__main__":
    main()
