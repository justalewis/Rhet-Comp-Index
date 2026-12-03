"""Surname of a stored author name, skipping a generational suffix.

articles.authors holds "Given Family; Given Family", and every reader takes
the last word of a name as the surname. A name that ends in a generational
suffix ("Victor Villanueva Jr.", "E.D. Hirsch Jr.") would then read as "Jr.",
filing the author under J and citing them as "Jr. (1993)". surname() skips
the suffix and returns the word before it.

The same rule lives in static/js/shared/authors.js for the browser; change
both together.
"""

__all__ = ["surname", "is_name_suffix"]

# "Jr" and "Sr" in any case, with or without the period. Roman numerals only
# in capitals, so a surname such as "Ii" is never mistaken for one.
_JR_SR = frozenset({"jr", "sr"})
_ROMAN = frozenset({"II", "III", "IV"})


def is_name_suffix(word):
    """True for "Jr.", "Jr", "Sr.", "Sr", "II", "III", "IV" (a trailing
    comma or period is ignored)."""
    w = (word or "").rstrip(".,")
    return w.lower() in _JR_SR or w in _ROMAN


def surname(name, inverted=False):
    """Last word of `name`, skipping trailing generational suffixes.

    "Victor Villanueva Jr." -> "Villanueva"; "E.D. Hirsch, Jr." -> "Hirsch";
    "Jane Smith" -> "Smith". A name with no suffix gives exactly what
    `name.split()[-1]` gives; a name that is only a suffix keeps it; an empty
    name gives "".

    inverted=True also reads the "Family, Given" form, returning the part
    before the first comma ("Moore, J. L." -> "Moore", "Villanueva, Victor,
    Jr" -> "Villanueva"). A comma that only sets off the suffix ("E.D.
    Hirsch, Jr.") does not count as inversion.
    """
    if inverted:
        head, sep, tail = (name or "").rpartition(",")
        rest = head if sep and is_name_suffix(tail.strip()) else (name or "")
        if "," in rest:
            return rest.split(",")[0].strip()
    words = (name or "").split()
    if not words:
        return ""
    stripped = False
    while len(words) > 1 and (is_name_suffix(words[-1])
                              or (stripped and not words[-1].strip(","))):
        words.pop()
        stripped = True
    last = words[-1]
    # "Hirsch, Jr.": the comma belonged to the suffix.
    return last.rstrip(",") if stripped else last
