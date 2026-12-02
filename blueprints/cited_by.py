"""cited_by Blueprint — "who cites this?" for any work, in the index or not.

Routes:
  /cited-by                 the lookup page (DOI, or title + author for works
                            without one); entered from every article page
  /api/cited-by             the Pinakes half as JSON
  /api/cited-by/openalex    the OpenAlex half as JSON, matched back to Pinakes
                            articles; fetched by the page's script so a crawler
                            that doesn't run JavaScript never spends the
                            OpenAlex budget
  /cited-by/export.csv      the seed network: first-generation citers and the
                            articles in the index that cite them
"""

import csv
import io
import logging

from flask import Blueprint, Response, jsonify, render_template, request

import openalex_client
from db import (
    article_id_for_doi_map,
    articles_by_ids,
    citers_by_doi,
    citers_by_reference_text,
    find_article_by_title,
    get_new_article_count,
    normalize_doi,
    second_generation,
    title_index,
)
from journals import UNAVAILABLE_JOURNALS
from rate_limit import LIMITS, limiter
from web_helpers import public_url_for

log = logging.getLogger(__name__)

bp = Blueprint("cited_by", __name__)


def _get_sidebar():
    from app import _get_sidebar as _impl
    return _impl()


def _query():
    """(doi, title, author) from the request; doi wins when both are given."""
    raw_doi = (request.args.get("doi") or "").strip()
    title = (request.args.get("title") or "").strip()[:300]
    author = (request.args.get("author") or "").strip()[:100]
    return raw_doi, normalize_doi(raw_doi), title, author


def _pinakes_citers(doi, title, author):
    """(seed, first-generation citers) from the index's own reference lists."""
    if doi:
        res = citers_by_doi(doi)
        return res["seed"], res["citers"]
    if title and author:
        return None, citers_by_reference_text(title, author)
    return None, []


def openalex_matches(doi, pinakes_ids):
    """OpenAlex's citers of `doi`, split into the ones that are Pinakes
    articles and a count of the rest.

    A citer is a Pinakes article when its DOI is in the index or, for
    journals without DOIs, when its title matches exactly once normalized
    and its year is within one. `in_pinakes_refs` says whether Pinakes's own
    reference data already had it. Returns {"available": False, ...} when
    OpenAlex is unreachable or refuses.
    """
    try:
        oa = openalex_client.cited_by(doi)
    except openalex_client.OpenAlexError as exc:
        log.warning("cited-by OpenAlex lookup failed for %s: %s", doi, exc)
        return {"available": False, "reason": str(exc),
                "keyed": bool(openalex_client.api_key())}
    if not oa["work"]:
        return {"available": True, "found": False, "in_pinakes": [],
                "outside_count": 0, "total": 0, "truncated": False}
    by_doi = article_id_for_doi_map(c["doi"] for c in oa["citers"] if c["doi"])
    titles = title_index()
    matched = {}
    outside = 0
    for c in oa["citers"]:
        if c["doi"]:
            # A citer with a DOI the index doesn't hold is not a Pinakes
            # article; only DOI-less citers get the title fallback.
            aid = by_doi.get(c["doi"])
        else:
            aid = find_article_by_title(c["title"], c["year"], index=titles)
        if aid is None:
            outside += 1
        else:
            matched.setdefault(aid, c)
    arts = articles_by_ids(matched)
    in_pinakes = []
    for aid, art in arts.items():
        d = dict(art)
        d["in_pinakes_refs"] = aid in pinakes_ids
        in_pinakes.append(d)
    in_pinakes.sort(key=lambda d: ((d.get("pub_date") or ""), d["id"]))
    wid = oa["work"]["openalex_id"]
    return {
        "available": True,
        "found": True,
        "work": oa["work"],
        "openalex_url": f"https://openalex.org/works?filter=cites:{wid}",
        "in_pinakes": in_pinakes,
        "new_count": sum(1 for d in in_pinakes if not d["in_pinakes_refs"]),
        "outside_count": outside + max(0, oa["total"] - len(oa["citers"])),
        "total": oa["total"],
        "truncated": oa["truncated"],
    }


@bp.route("/cited-by")
@limiter.limit(LIMITS["citations"])
def cited_by_page():
    raw_doi, doi, title, author = _query()
    error = None
    if raw_doi and not doi:
        error = "That doesn't look like a DOI. A DOI starts with 10. and a slash, like 10.3102/0013189X018001016."
    elif title and not doi and (len(title) < 8 or len(author) < 2):
        error = "Searching by reference text needs a title of at least eight characters and an author's last name."
    seed, citers = (None, []) if error else _pinakes_citers(doi, title, author)
    searched = bool(doi or (title and author)) and not error
    gen2 = second_generation(c["id"] for c in citers) if citers else []
    print_journals, web_journals, all_journals, journal_groups = _get_sidebar()
    return render_template(
        "cited_by.html",
        raw_doi=raw_doi, doi=doi, title=title, author=author,
        error=error, searched=searched, seed=seed, citers=citers,
        gen2_count=len(gen2),
        openalex_keyed=bool(openalex_client.api_key()),
        print_journals=print_journals, web_journals=web_journals,
        all_journals=all_journals, journal_groups=journal_groups,
        unavailable=UNAVAILABLE_JOURNALS,
        new_count=get_new_article_count(days=7, back_catalog=False),
    )


@bp.route("/api/cited-by")
@limiter.limit(LIMITS["citations"])
def api_cited_by():
    raw_doi, doi, title, author = _query()
    if not doi and not (title and author):
        return jsonify({"error": "Give a doi, or a title and an author."}), 400
    seed, citers = _pinakes_citers(doi, title, author)
    return jsonify({"doi": doi, "title": title or None, "author": author or None,
                    "seed": seed, "citers": citers, "count": len(citers)})


@bp.route("/api/cited-by/openalex")
@limiter.limit(LIMITS["citations"])
def api_cited_by_openalex():
    doi = normalize_doi(request.args.get("doi"))
    if not doi:
        return jsonify({"error": "Give a doi."}), 400
    _, citers = _pinakes_citers(doi, "", "")
    return jsonify(openalex_matches(doi, {c["id"] for c in citers}))


_EXPORT_FIELDS = ["generation", "found_via", "year", "journal", "title", "authors",
                  "doi", "pinakes_url", "cites_via", "linked_by"]


@bp.route("/cited-by/export.csv")
@limiter.limit(LIMITS["citations"])
def export_csv():
    """The seed network as CSV. Generation 1 is every article in the index
    that cites the seed (Pinakes's reference lists, plus OpenAlex when
    `openalex=1`); generation 2 is every article in the index that cites a
    generation-1 article. DOIs are included so codes made against this file
    survive Pinakes rebuilding its reference rows."""
    raw_doi, doi, title, author = _query()
    if not doi and not (title and author):
        return jsonify({"error": "Give a doi, or a title and an author."}), 400
    _, citers = _pinakes_citers(doi, title, author)
    first = {c["id"]: dict(c, found_via="Pinakes reference lists (from OpenAlex)"
                           if c.get("via_openalex") else "Pinakes reference lists")
             for c in citers}
    if doi and request.args.get("openalex") == "1":
        oa = openalex_matches(doi, set(first))
        for d in oa.get("in_pinakes", []):
            if d["id"] in first:
                first[d["id"]]["found_via"] = "Pinakes reference lists + OpenAlex"
            else:
                first[d["id"]] = dict(d, found_via="OpenAlex", linked_by="openalex")
    gen2 = second_generation(first)
    labels = {aid: (a.get("doi") or a.get("title") or str(aid)) for aid, a in first.items()}

    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=_EXPORT_FIELDS, extrasaction="ignore")
    w.writeheader()

    def row(a, generation, found_via, cites_via=""):
        w.writerow({
            "generation": generation,
            "found_via": found_via,
            "year": (a.get("pub_date") or "")[:4],
            "journal": a.get("journal") or "",
            "title": a.get("title") or "",
            "authors": a.get("authors") or "",
            "doi": a.get("doi") or "",
            "pinakes_url": public_url_for("articles.article_detail", article_id=a["id"]),
            "cites_via": cites_via,
            "linked_by": a.get("linked_by") or "",
        })

    for a in sorted(first.values(), key=lambda d: ((d.get("pub_date") or ""), d["id"])):
        row(a, 1, a["found_via"])
    for a in gen2:
        row(a, 2, "Pinakes reference lists",
            " | ".join(labels.get(t, str(t)) for t in a["cites"]))

    stem = (doi or f"{author}-{title}")[:60]
    safe = "".join(ch if ch.isalnum() else "-" for ch in stem).strip("-").lower()
    return Response(
        "﻿" + buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="cited-by-{safe}.csv"'},
    )
