"""Normalize article author strings to the form Pinakes stores and reads.

Every reader of articles.authors (bylines, citation formats, the author index,
author pages, the co-author network, the visualizations) splits the string on
";" and takes the last word of each part as the surname. So the stored form is
"Given Family; Given Family", and most sources already arrive that way. A few
do not:

  - JAC, Journal of Response to Writing, and LiCS give names inverted,
    "Family, Given" ("Robillard, Amy E").
  - Composition Forum, Writing Center Journal, and a few Crossref deposits join
    several people with commas and "and" ("A B, C D, and E F").
  - Some Crossref deposits put a suffix or "et al" inside the given name
    ("William J., Jr" + "Macauley", "Ben, et al" + "Rafoth").
  - A few scrapes carry a lead-in ("Edited by", "Reviewed by") or an
    affiliation after the name ("Roger Powell, Indiana University of
    Pennsylvania").
  - Older rows from some deposits keep HTML entities ("Si&acirc;n Alsop"),
    and the ";" inside an entity would split the name in two.

normalize_authors() rewrites those into the stored form. Anything it cannot
read with confidence it leaves exactly as it found it, and a string that looks
like scraped page text (digits, URLs, colons, quotation marks) is returned
untouched. It is idempotent: its own output passes through unchanged.
"""
import html
import re

__all__ = ["normalize_authors"]

_PARTICLES = {
    "al", "bin", "da", "dal", "das", "de", "dei", "del", "della", "den", "der",
    "des", "di", "do", "dos", "du", "el", "ibn", "la", "le", "lo", "st.",
    "ten", "ter", "van", "vander", "von", "y", "zu",
}
_SUFFIXES = {"jr": "Jr.", "sr": "Sr.", "ii": "II", "iii": "III", "iv": "IV"}

# A string needs a look only if it has one of these; everything else (the
# great majority of rows) is returned before any parsing happens.
_ENTITY = re.compile(r"&(?:#\d+|#x[0-9a-f]+|[a-z][a-z0-9]*);", re.I)
_NEEDS_WORK = re.compile(
    r",| and |&"
    r"|(?:^|;)\s*(?:by|edited|reviewed|curated|compiled|published)\b"
    r"|(?:^|;)\s*(?:jr|sr|ii|iii|iv)\.?\s*(?:;|$)"
    r"|^\s*;|;\s*;|;\s*$",
    re.I,
)
# A redaction token (redaction.TOKEN_PREFIX + hex) passes through untouched.
_REDACTED = re.compile(r"^Redacted Author [0-9a-f]{6,}$")
# Scraped page text rather than names: leave the whole string alone.
_JUNK = re.compile(r"\d|https?:|www\.|[|:/@\[\]{}<>=\"\u201c\u201d]")
# Parts that are only a lead-in or a publication note.
_DROP_PART = re.compile(
    r"^(?:(?:curated\s+and\s+)?(?:edited|reviewed|compiled|curated)\s+by:?"
    r"|published\b.*)$",
    re.I,
)
_PREFIX = re.compile(
    r"^(?:(?:curated\s+and\s+)?(?:edited|reviewed|compiled|curated)\s+by|by)\b[:\s]+",
    re.I,
)
_TRAILING_AND = re.compile(r"[\s,]*(?:\band\b|&)[\s,]*$")
_AND_SEP = re.compile(r"\s*,?\s*(?:\band\b|&)\s+")
_ET_AL = re.compile(r"^et\.?\s*al\.?(?:\s+|$)", re.I)
_ROLE = re.compile(
    r"^(?:guest\s+)?(?:co-?)?(?:editors?|eds?\.|reviewer|translator|trans\.)$", re.I
)
_AFFILIATION = re.compile(
    r"\b(?:universit(?:y|ies)|universidade|universidad|universit\u00e9|universit\u00e4t"
    r"|college|schools?|institute|academy|polytechnic|independent\s+scholar)\b",
    re.I,
)
_ORG = re.compile(
    r"\b(?:the|association|board|caucus|center|centre|coalition|collective"
    r"|committee|conference|consortium|council|department|editorial|editors"
    r"|foundation|group|network|officers|program|project|society|staff"
    r"|task\s+force|team)\b",
    re.I,
)
_INITIAL = re.compile(r"^(?:[A-Z]\.?)(?:-?[A-Z]\.?)*$")


def _suffix(token):
    return _SUFFIXES.get(token.lower().rstrip("."))


def _is_initial(token):
    """'A', 'A.', 'C.H', 'H.F.', 'J.-P.' (but not 'LI' or 'III')."""
    if not _INITIAL.match(token):
        return False
    letters = token.replace(".", "").replace("-", "")
    return len(letters) == 1 or "." in token


def _cap(token):
    """A token that can stand in a personal name."""
    if token.lower() in _PARTICLES:
        return True
    core = token.lstrip("(")
    if re.match(r"^[a-z]['\u2019][A-Z]", core):  # d'Almeida
        return True
    return bool(core) and core[0].isupper()


def _tokens(text):
    return text.split()


def _is_org(text):
    return bool(_ORG.search(text)) and not _JUNK.search(text)


def _is_person(text):
    """'Given Family': 2-6 capitalized tokens, ending on a surname."""
    toks = _tokens(text)
    if not 2 <= len(toks) <= 6:
        return False
    if _ORG.search(text) or _AFFILIATION.search(text):
        return False
    if not all(_cap(t) for t in toks):
        return False
    return not _is_initial(toks[-1])


def _is_given(text):
    toks = _tokens(text)
    return (1 <= len(toks) <= 4 and not _ORG.search(text)
            and not _AFFILIATION.search(text) and all(_cap(t) for t in toks))


def _is_surname(text):
    toks = _tokens(text)
    if not 1 <= len(toks) <= 3 or _ORG.search(text) or _AFFILIATION.search(text):
        return False
    if not all(_cap(t) for t in toks):
        return False
    return not all(_is_initial(t) for t in toks)


def _ends_with_initial(text):
    toks = _tokens(text)
    return bool(toks) and _is_initial(toks[-1])


def _tidy(name):
    """Collapse spaces, give bare initials a period, write 'Jr' as 'Jr.'."""
    toks = _tokens(name)
    out = []
    for i, t in enumerate(toks):
        last = i == len(toks) - 1
        suf = _suffix(t)
        if last and suf and len(toks) > 2:
            out.append(suf)
        elif not last and _is_initial(t) and not t.endswith("."):
            out.append(t + ".")
        else:
            out.append(t)
    return " ".join(out)


def _pieces(text):
    """Split on commas; peel off 'et al', suffixes, roles, and affiliations.

    Returns (pieces, saw_noise) where pieces is a list of [text, suffix] and
    saw_noise says an 'et al' or suffix was removed from inside a name (which
    is evidence that a comma sat inside one person's given name).
    """
    pieces, noise = [], False
    for raw in text.split(","):
        s = raw.strip()
        if not s:
            continue
        if _ET_AL.match(s):
            noise = True
            s = _ET_AL.sub("", s).strip()
            if not s:
                continue
        toks = _tokens(s)
        suf = _suffix(toks[0])
        if suf and len(toks) == 1:
            if pieces:
                pieces[-1][1] = suf
                noise = True
                continue
            return None, noise
        if suf and len(toks) > 1:  # 'Jr Silverman' (Crossref given 'X, Jr')
            pieces.append([" ".join(toks[1:]), suf])
            noise = True
            continue
        if _ROLE.match(s):
            continue
        if _AFFILIATION.search(s) and pieces and _is_person(pieces[-1][0]):
            continue
        pieces.append([s, None])
    return pieces, noise


def _render(text, suffix):
    return _tidy(f"{text} {suffix}" if suffix else text)


def _suffix_of(pieces):
    return next((p[1] for p in pieces if p[1]), None)


def _classify(pieces, noise, from_crossref, allow_join, inverted=False):
    """Turn comma pieces into a list of names, or None if unreadable.

    ``inverted`` says every part of the string is "Family, Given", so a
    two-piece part is read that way even when both sides have two words
    ("Chao Chao, Kuok Wa").
    """
    n = len(pieces)
    if n == 0:
        return []
    if n == 1:
        return [_render(*pieces[0])]
    texts = [p[0] for p in pieces]
    if inverted and n == 2 and _is_surname(texts[0]) and _is_given(texts[1]):
        return [_render(f"{texts[1]} {texts[0]}", _suffix_of(pieces))]

    # A list of whole names: "A B, C D, E F".
    persons = [_is_person(t) for t in texts]
    inverted_hint = (n == 2 and len(_tokens(texts[0])) > 1
                     and _tokens(texts[0])[0].lower() in _PARTICLES)
    if (any(persons) and not inverted_hint
            and all(ok or _is_org(t) for ok, t in zip(persons, texts))):
        return [_render(*p) for p in pieces]

    if n == 2:
        first, second = texts
        # A stray comma after the given name: "Victor J, Del Hierro", "H., Tinberg".
        given_first = _ends_with_initial(first) and _is_surname(second)
        if from_crossref:
            # Crossref sends given and family separately and we join them, so
            # a comma here sits inside one person's name. Join only when there
            # is evidence of that; never invert.
            starts_initial = bool(_tokens(second)) and _is_initial(_tokens(second)[0])
            if allow_join and (given_first or starts_initial or noise):
                joined = f"{first} {second}"
                if 2 <= len(_tokens(joined)) <= 6 and all(_cap(t) for t in _tokens(joined)):
                    return [_render(joined, _suffix_of(pieces))]
            return None
        if given_first:
            return [_render(f"{first} {second}", _suffix_of(pieces))]
        # Inverted: "Robillard, Amy E".
        if _is_surname(first) and _is_given(second):
            return [_render(f"{second} {first}", _suffix_of(pieces))]
        return None

    if from_crossref:
        return None
    # MLA order, first name inverted: "Hult, Christine, and The Portland ...".
    first, second = texts[0], texts[1]
    if (len(_tokens(first)) == 1 and _is_surname(first) and _is_given(second)
            and all(_is_person(t) or _is_org(t) for t in texts[2:])):
        lead = _render(f"{second} {first}", pieces[0][1] or pieces[1][1])
        return [lead] + [_render(*p) for p in pieces[2:]]
    return None


def _normalize_part(part, from_crossref, inverted=False):
    """One ';' part -> list of names, or None to keep the part as it is."""
    p = _PREFIX.sub("", part).strip().strip(",").strip()
    p = _TRAILING_AND.sub("", p).strip().strip(",").strip()
    if not p:
        return []
    if " and " in p or "&" in p:
        pieces, noise = _pieces(_AND_SEP.sub(", ", p))
        if pieces is not None:
            got = _classify(pieces, noise, from_crossref, allow_join=False)
            if got is not None:
                return got
    pieces, noise = _pieces(p)
    if pieces is None:
        return None
    if len(pieces) == 1 and (" and " in pieces[0][0] or "&" in pieces[0][0]):
        # An "and" we could not split: keep the text, minus any lead-in.
        return [p] if p != part else None
    return _classify(pieces, noise, from_crossref, allow_join=True,
                     inverted=inverted)


def normalize_authors(raw, *, from_crossref=False):
    """Return ``raw`` rewritten as "Given Family; Given Family".

    ``from_crossref`` says the string was built from Crossref's separate given
    and family fields, so a comma inside a part is never an inverted name.
    Returns ``raw`` itself (same object) when nothing needed changing or the
    string could not be read with confidence.
    """
    if not raw or not isinstance(raw, str) or not _NEEDS_WORK.search(raw):
        return raw
    text = raw
    for _ in range(3):  # "&amp;acirc;" needs two passes
        if not _ENTITY.search(text):
            break
        text = html.unescape(text)
    parts = [p.strip() for p in text.split(";")]
    kept = [p for p in parts if p and not _DROP_PART.match(p)]
    if any(_JUNK.search(p) for p in kept if not _REDACTED.match(p)):
        return raw
    # "Lira-Gonzales, Maria-Lourdes; Nassaji, Hossein": every part inverted.
    # A redaction token stood in for a name of the same shape, so it counts.
    inverted = (not from_crossref and len(kept) >= 2
                and any(not _REDACTED.match(p) for p in kept)
                and all(p.count(",") == 1 or _REDACTED.match(p) for p in kept))
    names = []
    for part in kept:
        if _REDACTED.match(part):
            names.append(part)
            continue
        got = _normalize_part(part, from_crossref, inverted)
        if got is None:
            names.append(part)
            continue
        for name in got:
            suf = _suffix(name) if len(_tokens(name)) == 1 else None
            if suf and names:  # a part that is only "Jr."
                names[-1] = f"{names[-1]} {suf}"
            elif name:
                names.append(name)
    out = "; ".join(names)
    if not out or out == raw:
        return raw
    # Same names, only spacing around ';' differs: not worth a rewrite.
    if text == raw and [n.strip() for n in raw.split(";") if n.strip()] == names:
        return raw
    return out
