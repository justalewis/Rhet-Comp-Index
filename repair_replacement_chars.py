"""
repair_replacement_chars.py — put back characters that publishers' Crossref
deposits lost.

Some deposits carry U+FFFD, the black-diamond replacement character, where a
curly quote, a dash, or an accented letter should be. Most are under the WAC
Clearinghouse prefix (10.37514: ATD, JBW, WLN, Peitho, Double Helix, Open
Words, LLAD, JWA, the WAC Journal, RLEE), plus a few Argumentation records.
Pinakes stores what Crossref sends, so the damage shows on every list and
article page. Crossref and OpenAlex both carry the broken text; the
publisher's own page has it right.

Each U+FFFD in a title or author list is settled in this order:

  1. Source page. Fetch the article's URL (for the Clearinghouse journals,
     the issue's table of contents), find the same text with every U+FFFD as
     a one-or-two-character wildcard, and copy the real character. Author
     lists are matched one name at a time.
  2. Typography, titles only. For one the page didn't settle: an apostrophe
     in an English contraction or after a plural ("What's", "Editors'
     Note"), quotation marks placed only in pairs, a spaced dash.
  3. Anything left, usually an accented letter inside a word, is reported and
     left alone. Guessing "cient?fico" is how a wrong letter gets published.

Dry run by default: prints a summary and writes a CSV of every proposed
change. --apply writes the changes and a rollback CSV with the old values.
upsert_article never overwrites a stored row, so a repair survives the daily
fetch; backfill_crossref_titles.py skips titles that would bring U+FFFD back.

Usage:
    python repair_replacement_chars.py                 # dry run, fetches pages
    python repair_replacement_chars.py --apply
    python repair_replacement_chars.py --no-fetch      # typography rules only
    python repair_replacement_chars.py --journal "Peitho"
"""

import argparse
import csv
import html
import logging
import os
import re
import time
from datetime import datetime

import requests

from db import get_conn, init_db

log = logging.getLogger(__name__)

FFFD = "�"
FIELDS = ("title", "authors")
USER_AGENT = "Mozilla/5.0 (compatible; Pinakes/1.0; +https://pinakes.wacclearinghouse.org)"
FETCH_DELAY = 1.0
_CONTEXT = 24


# ── 1. Source page ──────────────────────────────────────────────────────────

def page_text(url, cache, session=None):
    """Visible text of `url` with entities decoded, cached per URL. Empty
    string when the page can't be fetched (a bot check, a 404)."""
    if url in cache:
        return cache[url]
    text = ""
    if url and url.startswith(("http://", "https://")):
        try:
            resp = (session or requests).get(url, timeout=30,
                                             headers={"User-Agent": USER_AGENT})
            if resp.ok:
                raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", resp.text)
                text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
                text = re.sub(r"\s+", " ", text)
        except requests.RequestException as exc:
            log.info("  could not fetch %s: %s", url, type(exc).__name__)
        time.sleep(FETCH_DELAY)
    cache[url] = text
    return text


def _context_pattern(s):
    out = []
    for ch in s:
        if ch == FFFD:
            out.append(r"\S{1,2}?")
        elif ch.isspace():
            out.append(r"\s*")
        else:
            out.append(re.escape(ch))
    return "".join(out)


def repair_from_page(value, text, min_context=8):
    """`value` with each U+FFFD that `text` settles replaced.

    A U+FFFD is settled when up to 24 characters on either side of it appear
    in `text` with non-ASCII characters (one, or two for a decomposed accent)
    where the U+FFFD is. ASCII is refused: a page that has a comma or a colon
    there is showing an edited title, not the lost character.
    """
    if not text or FFFD not in value:
        return value
    chars = list(value)
    for i, ch in enumerate(value):
        if ch != FFFD:
            continue
        left = value[max(0, i - _CONTEXT):i].rstrip()
        right = value[i + 1:i + 1 + _CONTEXT].lstrip()
        if len(left) + len(right) < min_context:
            continue
        pat = _context_pattern(left) + r"\s*(\S{1,2}?)\s*" + _context_pattern(right)
        m = re.search(pat, text, re.IGNORECASE)
        if not m:
            continue
        found = m.group(1)
        if FFFD in found or not all(ord(c) > 127 for c in found):
            continue
        if _looks_like_mojibake(value, i, found):
            continue
        chars[i] = found
    return "".join(chars)


def _looks_like_mojibake(value, i, found):
    """True when the page's own character is probably its own encoding error.
    The Clearinghouse pages have a few ("Marlene Galvßn" for Galván): a
    capital letter between two lower-case ones, or ß after a consonant, is not
    a spelling any of these names or titles use."""
    prev = value[i - 1] if i else ""
    nxt = value[i + 1] if i + 1 < len(value) else ""
    if len(found) == 1 and found.isalpha():
        if found.isupper() and prev.islower() and nxt.islower():
            return True
        if found == "ß" and prev.lower() not in "aeiouäöü":
            return True
    return False


def repair_names_from_page(value, text):
    """Author lists are repaired one name at a time, with the context kept
    inside the name: the page prints names in its own order and format, so
    "Allen; Romeo Garc?a" never appears there, but "Romeo García" does."""
    if not text or FFFD not in value:
        return value
    return "; ".join(repair_from_page(name, text, min_context=6) if FFFD in name else name
                     for name in value.split("; "))


# ── 2. Typography ───────────────────────────────────────────────────────────

def _is_contraction(value, i):
    """True when the U+FFFD at `i` sits where an English contraction or
    possessive apostrophe goes: What?s, can?t, we?re, I?m. A bare "t" counts
    only after "n" and "m" only after a lone "I", so French "Go?t" and
    Swedish "Holmstr?m" are left for a person."""
    prev = value[i - 1]
    word_start = i - 1
    while word_start > 0 and value[word_start - 1].isalpha():
        word_start -= 1
    word = value[word_start:i]
    m = re.match(r"(s|t|re|ll|ve|d|m)\b", value[i + 1:], re.IGNORECASE)
    if not m:
        return False
    suffix = m.group(1).lower()
    if suffix == "t":
        return prev.lower() == "n"
    if suffix == "m":
        return word == "I"
    return True


def repair_typography(value):
    """Settle the U+FFFDs whose context makes the character certain.

    Apostrophes in contractions and after a plural ("Editors' Note"), a
    spaced dash, and quotation marks, which are only placed in pairs: an
    opening candidate with no closing candidate after it is more likely an
    accented capital ("?crite" for "écrite") than a quote. Used for titles
    only; names are mostly accented letters, and a rule that turns "Jos? E."
    into an apostrophe is worse than leaving the diamond.
    """
    if FFFD not in value:
        return value
    n = len(value)
    kinds = {}
    for i, ch in enumerate(value):
        if ch != FFFD:
            continue
        prev = value[i - 1] if i else ""
        nxt = value[i + 1] if i + 1 < n else ""
        if prev.isspace() and nxt.isspace():
            kinds[i] = "dash"
        elif prev.isalpha() and nxt.isalpha():
            kinds[i] = "apos" if _is_contraction(value, i) else None
        elif (not prev or prev.isspace() or prev in "([/—-") and nxt.isalnum():
            kinds[i] = "open"
        elif prev and (prev.isalnum() or prev in ".,!?") and (not nxt or nxt.isspace() or nxt in ":;,.!?)]"):
            kinds[i] = "close"
        else:
            kinds[i] = None
    # Pair openings and closings like brackets, so a quotation inside a quoted
    # title nests: “Navigating the ‘New Normal’ with Abnormal Discourse”.
    stack, pairs = [], {}
    for i in sorted(kinds):
        if kinds[i] == "open":
            stack.append(i)
        elif kinds[i] == "close" and stack:
            j = stack.pop()
            pairs[j] = pairs[i] = len(stack)       # nesting depth
            kinds[j], kinds[i] = "lquote", "rquote"
    out = list(value)
    for i, kind in kinds.items():
        prev = value[i - 1] if i else ""
        if kind == "dash":
            out[i] = "—"
        elif kind == "apos":
            out[i] = "’"
        elif kind == "lquote":
            out[i] = "“" if pairs[i] % 2 == 0 else "‘"
        elif kind == "rquote":
            out[i] = "”" if pairs[i] % 2 == 0 else "’"
        elif kind == "close" and prev.lower() == "s":
            out[i] = "’"                                     # Editors' Note
    return "".join(out)


def repair_value(value, text, field="title"):
    """(repaired value, method) for one field value."""
    if field == "authors":
        paged = repair_names_from_page(value, text)
        return paged, ("page" if paged != value else "")
    paged = repair_from_page(value, text)
    final = repair_typography(paged)
    if paged != value and final != paged:
        method = "page+typography"
    elif paged != value:
        method = "page"
    elif final != value:
        method = "typography"
    else:
        method = ""
    return final, method


# ── Driver ──────────────────────────────────────────────────────────────────

def candidates(journal=None):
    where = " OR ".join(f"instr({f}, char(65533)) > 0" for f in FIELDS)
    sql = f"SELECT id, journal, url, doi, {', '.join(FIELDS)} FROM articles WHERE ({where})"
    params = []
    if journal:
        sql += " AND journal = ?"
        params.append(journal)
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql + " ORDER BY journal, id", params).fetchall()]


def run(apply=False, fetch=True, journal=None, report_dir="data_exports"):
    """Repair every title and author list holding U+FFFD. Returns a summary
    dict: rows examined, fields changed, U+FFFDs left unresolved."""
    rows = candidates(journal)
    cache = {}
    session = requests.Session()
    changes = []
    unresolved = 0
    for r in rows:
        text = page_text(r["url"], cache, session) if fetch else ""
        for field in FIELDS:
            old = r.get(field) or ""
            if FFFD not in old:
                continue
            new, method = repair_value(old, text, field)
            left = new.count(FFFD)
            unresolved += left
            if new != old:
                changes.append({"id": r["id"], "journal": r["journal"], "doi": r["doi"],
                                "field": field, "old": old, "new": new,
                                "method": method, "unresolved": left})
            elif left:
                changes.append({"id": r["id"], "journal": r["journal"], "doi": r["doi"],
                                "field": field, "old": old, "new": old,
                                "method": "unresolved", "unresolved": left})

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    os.makedirs(report_dir, exist_ok=True)
    report = os.path.join(report_dir, f"fffd-repair-{'applied' if apply else 'dryrun'}-{stamp}.csv")
    with open(report, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=["id", "journal", "doi", "field", "old", "new",
                                           "method", "unresolved"])
        w.writeheader()
        w.writerows(changes)

    to_write = [c for c in changes if c["new"] != c["old"]]
    if apply and to_write:
        with get_conn() as conn:
            for c in to_write:
                conn.execute(f"UPDATE articles SET {c['field']} = ? WHERE id = ?",
                             (c["new"], c["id"]))
            conn.commit()

    summary = {
        "rows": len(rows),
        "fields_changed": len(to_write),
        "fully_repaired": sum(1 for c in to_write if not c["unresolved"]),
        "unresolved_chars": unresolved,
        "pages_fetched": sum(1 for v in cache.values() if v),
        "report": report,
        "applied": bool(apply),
    }
    log.info("U+FFFD repair: %s", summary)
    return summary


def main():
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s  %(levelname)-7s  %(message)s",
                        datefmt="%H:%M:%S")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the changes")
    ap.add_argument("--no-fetch", action="store_true",
                    help="skip publisher pages; typography rules only")
    ap.add_argument("--journal", help="limit to one journal name")
    ap.add_argument("--report-dir", default="data_exports")
    args = ap.parse_args()
    init_db()
    s = run(apply=args.apply, fetch=not args.no_fetch, journal=args.journal,
            report_dir=args.report_dir)
    print(f"{s['rows']} rows with U+FFFD; {s['fields_changed']} fields "
          f"{'changed' if s['applied'] else 'would change'} "
          f"({s['fully_repaired']} fully); {s['unresolved_chars']} characters left "
          f"unresolved; {s['pages_fetched']} source pages read.\nReport: {s['report']}")


if __name__ == "__main__":
    main()
