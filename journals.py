# journals.py
# Single source of truth for all journal configurations.
# Three fetch strategies: CrossRef API, RSS/Atom feed, web scraping.

# ── CrossRef-indexed journals ─────────────────────────────────────────────────
# Fetched via CrossRef API by ISSN. Use the ISSN that CrossRef actually indexes
# (usually the online/electronic ISSN when both exist).
# Verified ISSNs:
#   Community Literacy Journal — print 1555-9734 (465 DOIs); online 2162-6324 (243 DOIs)
#   Poroi                      — online 2151-2957 (259 DOIs); print 1558-9048 has 0

CROSSREF_JOURNALS = [
    {"name": "College Composition and Communication",          "issn": "0010-096X"},
    {"name": "College English",                                "issn": "0010-0994"},
    {"name": "Written Communication",                          "issn": "0741-0883"},
    {"name": "Rhetoric Society Quarterly",                     "issn": "0277-3945"},
    {"name": "Rhetoric Review",                                "issn": "0735-0198"},
    {"name": "Technical Communication Quarterly",              "issn": "1057-2252"},
    {"name": "Research in the Teaching of English",            "issn": "0034-527X"},
    {"name": "Journal of Business and Technical Communication","issn": "1050-6519"},
    {"name": "Journal of Technical Writing and Communication", "issn": "0047-2816"},
    {"name": "Philosophy & Rhetoric",                          "issn": "0031-8213"},
    {"name": "Rhetoric & Public Affairs",                      "issn": "1094-8392"},
    {"name": "Teaching English in the Two-Year College",       "issn": "0098-6291"},
    {"name": "Pedagogy",                                       "issn": "1531-4200"},
    {"name": "Community Literacy Journal",                     "issn": "1555-9734"},  # print ISSN — 465 DOIs
    {"name": "Poroi",                                          "issn": "2151-2957"},  # online ISSN — 259 DOIs
    {"name": "Computers and Composition",                      "issn": "8755-4615"},
    {"name": "Communication Design Quarterly",                 "issn": "2166-1642"},  # ACM SIGDOC — 407 DOIs, 2012–present
    {"name": "Communication Design Quarterly Review",          "issn": "2166-1200"},  # ACM SIGDOC predecessor — 65 DOIs, 2001–2019
    # WAC Clearinghouse journals
    {"name": "Across the Disciplines",                         "issn": "1554-8244"},  # WAC Clearinghouse — 370 DOIs, 2004–present
    {"name": "The WAC Journal",                                "issn": "1544-4929"},  # WAC Clearinghouse — 345 DOIs, 1989–present
    {"name": "Journal of Writing Analytics",                   "issn": "2474-7491"},  # WAC Clearinghouse — 95 DOIs, 2017–present
    {"name": "Prompt: A Journal of Academic Writing Assignments", "issn": "2476-0943"},  # WAC Clearinghouse — 127 DOIs, 2016–present
    {"name": "Peitho",                                         "issn": "2169-0774"},  # Coalition of Feminist Scholars / WAC Clearinghouse — 114 DOIs
    {"name": "Double Helix",                                   "issn": "2372-7497"},  # WAC Clearinghouse — 112 DOIs, 2012–2024
    {"name": "Open Words: Access and English Studies",         "issn": "2690-392X"},  # WAC Clearinghouse — 136 DOIs, 2006–2023 (online ISSN; references backfilled via CrossRef 2026-06)
    # RLEE: CrossRef holds the works (DOI prefix 10.37514/rle-j, 40 articles after one duplicate DOI is excluded, 2024–present)
    # but the deposits carry NO ISSN, so filter=issn:2998-7016 returns 0. The ISSN here is
    # only the journal's identity key; the real selector is in CROSSREF_SELECTORS below.
    {"name": "Revista Latinoamericana de Estudios de la Escritura", "issn": "2998-7016"},  # WAC Clearinghouse / ALES — multilingual (es/pt/en), semi-annual, OA
    # Added 2026-10 (field-coverage audit). Remaining WAC Clearinghouse titles:
    {"name": "Journal of Basic Writing",                       "issn": "0147-1635"},  # WAC Clearinghouse — 609 DOIs, 1975–present; no references deposited
    {"name": "Language and Learning Across the Disciplines",   "issn": "1091-7098"},  # WAC Clearinghouse — 131 DOIs, 1994–2003 (historical)
    {"name": "Academic.Writing",                               "issn": "1552-325X"},  # WAC Clearinghouse — 75 DOIs, 2000–2003 (historical); full title "Academic.Writing: Interdisciplinary Perspectives on Communication Across the Curriculum"
    {"name": "RhetNet",                                        "issn": "2768-251X"},  # WAC Clearinghouse — 32 DOIs, 1994–1997 (historical); "RhetNet: A Dialogic Publishing (Ad)Venture"
    # Academic Labor has no ISSN in its CrossRef deposits; selected by DOI stem via CROSSREF_SELECTORS.
    {"name": "Academic Labor: Research and Artistry",          "issn": "no-issn:alr-j"},  # WAC Clearinghouse — 81 DOIs, 2017–present
    # WLN has no ISSN either; selected by DOI stem. v40+ (2015 on) DOIs plus the 1977–2015 back catalog (v1–39) registered 2026-11.
    {"name": "WLN: A Journal of Writing Center Scholarship",   "issn": "no-issn:wln-j"},  # WAC Clearinghouse — article-level DOIs, 1977–present
    # Writing Spaces is a book series (edited volumes 1–6 + the Assignment and Activity Archive), indexed as a journal so
    # its chapters list with the composition journals. Book chapters, so the selector overrides the journal-article type.
    # DOIs registered 2026-11-25 (221 items); first loaded from the deposit by ingest_writing_spaces.py.
    {"name": "Writing Spaces: Readings on Writing",            "issn": "no-issn:wsp-b"},  # WAC Clearinghouse / Parlor Press — 2010–present, OA
    # Field journals missing from the index (writing studies, rhetorical studies):
    {"name": "Journal of Second Language Writing",             "issn": "1060-3743"},  # Elsevier — 1,441 DOIs, 1992–present; no abstracts deposited
    {"name": "Quarterly Journal of Speech",                    "issn": "0033-5630"},  # Taylor & Francis — 6,580 DOIs, 1915–present (print ISSN; online 1479-5779 = 6,567)
    {"name": "Argumentation and Advocacy",                     "issn": "1051-1431"},  # Taylor & Francis — 1,256 DOIs, 1970–present (print; online 2576-8476 = 811)
    {"name": "Discourse and Writing / Rédactologie",           "issn": "2563-7320"},  # Canadian Journal for Studies in Discourse and Writing — 628 DOIs, OA
    {"name": "Journal of Writing Assessment",                  "issn": "2169-9232"},  # eScholarship — 51 DOIs, 2021–present, OA
    {"name": "Women's Studies in Communication",               "issn": "1930-6458"},  # Taylor & Francis — 1,252 DOIs (online ISSN; print 0749-1409 returns 1,065)
    {"name": "Written Language & Literacy",                    "issn": "1387-6732"},  # John Benjamins — 442 DOIs, 1998–present
    # Other CrossRef-indexed journals
    {"name": "Advances in the History of Rhetoric",            "issn": "1936-0835"},  # Penn State UP — 312 DOIs, 1998–2019
    {"name": "Assessing Writing",                              "issn": "1075-2935"},  # Elsevier — 1000 DOIs, 1994–present
    {"name": "Rhetoric of Health and Medicine",                "issn": "2573-5063"},  # U of Florida Press — 197 DOIs, 2018–present
    {"name": "Business and Professional Communication Quarterly", "issn": "2329-4922"},  # SAGE — 508 DOIs, 2013–present
    {"name": "IEEE Transactions on Professional Communication", "issn": "0361-1434"},  # IEEE — 3,229 DOIs, 1972–present (print ISSN; online 1558-1500 returns incomplete results)
    {"name": "Reflections: A Journal of Community-Engaged Writing and Rhetoric", "issn": "1541-2075"},  # Penn State Libraries — 599 articles + references, 2000–2026
    # Previously orphaned CrossRef-discovered journals (indexed before being declared here)
    {"name": "Rhetorica",                                      "issn": "1533-8541"},  # U California Press / ISHR — 2,062 DOIs, 1983–present (online ISSN; print 0734-8584 returns half)
    {"name": "Argumentation",                                  "issn": "0920-427X"},  # Springer — 1,382 DOIs, 1987–present
    {"name": "Res Rhetorica",                                  "issn": "2392-3113"},  # Polish Rhetorical Society — 308 DOIs, OA
    # RPC: the online ISSN returns all 56 (vol 1 under MUSE's 10.1353/rhp, vols 2–3 under MSU's
    # 10.14321/rpc); the print ISSN 2693-7522 returns only the 35 MSU records and misses vol 1.
    # Vol 4.1 (2024) isn't deposited at all — hand-ingested from MUSE by ingest_rpc_4_1.py.
    {"name": "Rhetoric, Politics & Culture",                   "issn": "2693-7549"},  # Michigan State UP / Project MUSE — 56 DOIs, 2021–2023
    {"name": "Journal of Writing Research",                    "issn": "2030-1006"},  # 295 DOIs, 2008–present
    {"name": "Writing and Pedagogy",                           "issn": "1756-5839"},  # Equinox — 334 DOIs, 2009–present
    {"name": "Journal of Academic Writing",                    "issn": "2225-8973"},  # EATAW — 245 DOIs, OA
    # Composition Studies: not in CrossRef (0 DOIs); scraped from compstudiesjournal.com
    # {"name": "Composition Studies",                          "issn": "1534-9322"},
    # English Journal (NCTE): not indexed in CrossRef
    # WLN: A Journal of Writing Center Scholarship: article DOIs under 10.37514/wln-j., deposited with no ISSN, so it is
    # registered above as "no-issn:wln-j" (see CROSSREF_SELECTORS). The older issue-level Writing Lab Newsletter rows are
    # scraped separately (strategy "wln") and kept under their own name.
]

# Journals whose CrossRef deposits don't carry an ISSN, so `issn:` matches nothing.
# Keyed by the ISSN in CROSSREF_JOURNALS. "doi_prefix" is a DOI-string prefix used
# both to narrow the query (CrossRef can only filter on the registrant prefix, which
# WAC Clearinghouse shares across all its journals and books) and, crucially, to
# post-filter results: query.container-title is a fuzzy match, so the DOI check is
# what guarantees only this journal's records get stored.
CROSSREF_SELECTORS = {
    "2998-7016": {
        "registrant": "10.37514",
        "container_title": "Revista Latinoamericana de Estudios de la Escritura",
        "doi_prefix": "10.37514/rle-j.",
        # Mis-registered duplicates. 2025.4.2.02 (vol/issue transposed, old
        # wac.colostate.edu landing URL) is the same article as 2025.2.4.02.
        # Drop this entry once the Clearinghouse corrects the CrossRef record.
        "exclude_dois": {"10.37514/rle-j.2025.4.2.02"},
    },
    # Academic Labor: no ISSN in the deposits (81 works, all under this stem).
    "no-issn:alr-j": {
        "registrant": "10.37514",
        "container_title": "Academic Labor: Research and Artistry",
        "doi_prefix": "10.37514/alr-j.",
    },
    # WLN: no ISSN in the deposits; every article DOI is 10.37514/wln-j.<year>.<vol>.<issue>.<nn>.
    "no-issn:wln-j": {
        "registrant": "10.37514",
        "container_title": "WLN: A Journal of Writing Center Scholarship",
        "doi_prefix": "10.37514/wln-j.",
        # Mis-registered duplicate: 2092.50.3.02 (year typo) is the same article as 2026.50.3.02.
        "exclude_dois": {"10.37514/wln-j.2092.50.3.02"},
    },
    # Writing Spaces: edited books, so the items are Crossref "book-chapter" (chapters, the vol 1 introduction) and
    # "other" (archive items, deposited as component_type="other"). container-title is the volume title
    # ("Writing Spaces: Readings on Writing, Volume 3"), which the fuzzy query matches. Item DOIs are
    # 10.37514/wsp-b.<year>.<catalog>.<part>.<nn>; the volume DOI (<year>.<catalog>) is an edited-book and is
    # excluded by both the type filter and doi_pattern.
    "no-issn:wsp-b": {
        "registrant": "10.37514",
        "container_title": "Writing Spaces: Readings on Writing",
        "doi_prefix": "10.37514/wsp-b.",
        "doi_pattern": r"10\.37514/wsp-b\.\d{4}\.\d+\.\d+\.\d+",
        "types": ("book-chapter", "other"),
    },
}

# ISSN-selected journals whose ISSN also turns up on another journal's records,
# with the DOI shape their own articles have. A DOI that doesn't fit is skipped.
# IEEE's March 2025 re-deposit of Transactions on Dependable and Secure Computing
# vol. 2 no. 2 (10.1109/tdsc.2005.*) carries TPC's print ISSN, so issn:0361-1434
# returns those eight articles; TPC's own are 10.1109/tpc.* and, before 2000,
# 10.1109/47.* (all 3,262 of them as of 2026-12). deep_refresh's audit will show
# TPC 8 short of Crossref's count for as long as IEEE leaves the deposit as it is.
ISSN_DOI_PATTERNS = {
    "0361-1434": r"10\.1109/(tpc|47)\..+",
}

import re as _re  # noqa: E402  (also imported below for slugs; needed here by crossref_doi_ok)


def crossref_query_params(issn):
    """Base CrossRef params (filter, plus query.container-title if needed) that
    select one journal's articles. Callers add select/rows/cursor/dates."""
    sel = CROSSREF_SELECTORS.get(issn)
    if not sel:
        return {"filter": f"issn:{issn},type:journal-article"}
    types = ",".join(f"type:{t}" for t in sel.get("types", ("journal-article",)))
    return {
        "filter": f"prefix:{sel['registrant']},{types}",
        "query.container-title": sel["container_title"],
    }


def crossref_doi_ok(issn, doi):
    """False if `doi` isn't one of this journal's. For ISSN-filtered journals
    CrossRef has done the selecting, so this is True unless ISSN_DOI_PATTERNS
    names the DOI shape the journal's articles have."""
    sel = CROSSREF_SELECTORS.get(issn)
    d = (doi or "").lower()
    if not sel:
        pattern = ISSN_DOI_PATTERNS.get(issn)
        return pattern is None or _re.fullmatch(pattern, d) is not None
    if "doi_pattern" in sel and not _re.fullmatch(sel["doi_pattern"], d):
        return False
    return d.startswith(sel["doi_prefix"]) and d not in sel.get("exclude_dois", ())


# ── Web-native journals with confirmed RSS/Atom feeds ─────────────────────────
# All feed URLs verified March 2026.

RSS_JOURNALS = [
    {
        "name": "Enculturation",
        "url":  "https://enculturation.net/",
        "feed_url": "https://enculturation.net/rss.xml",
        # Drupal 7 — no OAI, no WP API. Full archive scraped via scraper.py.
        # RSS kept as fallback for new issues; scraper handles historical archive.
        "strategy": "enculturation",
    },
    # Composition Forum — moved to SCRAPE_JOURNALS (two-era full-archive scraper)
    {
        "name": "Present Tense: A Journal of Rhetoric in Society",
        "url":  "https://www.presenttensejournal.org/",
        "feed_url": "https://www.presenttensejournal.org/feed/",
        # WordPress REST API: 241 articles available vs RSS cap of 10.
        "wp_api_url": "https://www.presenttensejournal.org/wp-json/wp/v2/posts",
    },
    {
        "name": "KB Journal: The Journal of the Kenneth Burke Society",
        "url":  "https://kbjournal.org/",
        "feed_url": "https://kbjournal.org/node/feed",
        # RSS only returns ~9 recent items. Full archive scraped via scraper.py.
        "strategy": "kb_journal",
    },
    # Reflections — moved to SCRAPE_JOURNALS (archive page scraper supersedes WP API).
    # WP API captured title+date only; scraper adds authors+abstracts from /archive/.
    # {
    #     "name": "Reflections: A Journal of Community-Engaged Writing and Rhetoric",
    #     "url":  "https://reflectionsjournal.net/",
    #     "feed_url": "https://reflectionsjournal.net/feed/",
    #     "wp_api_url": "https://reflectionsjournal.net/wp-json/wp/v2/posts",
    # },
    {
        "name": "Literacy in Composition Studies",
        "url":  "https://licsjournal.org/",
        "feed_url": "https://licsjournal.org/index.php/LiCS/gateway/plugin/WebFeedGatewayPlugin/rss2",
        # OJS exposes OAI-PMH, which returns all records — not just the RSS cap of 10.
        # rss_fetcher.py will prefer this endpoint over the RSS feed when present.
        "oai_url": "https://licsjournal.org/index.php/LiCS/oai",
    },
    {
        "name": "Journal of Response to Writing",
        "url":  "https://scholarsarchive.byu.edu/journalrw/",
        "feed_url": "https://scholarsarchive.byu.edu/journalrw/recent.rss",
        # BYU ScholarsArchive (bepress / Digital Commons) hosts dozens of
        # journals on one shared OAI-PMH endpoint, so the set spec is required
        # to scope harvesting to JoRW only.
        "oai_url": "https://scholarsarchive.byu.edu/do/oai/",
        "oai_set": "publication:journalrw",
        # ISSN 2575-9809. No DOIs deposited (bepress has the metadata but BYU
        # hasn't enabled CrossRef deposit) — candidate for DOI/reference-deposit
        # outreach, same pattern as Reflections / LiCS.
    },
]

# ── Web-native journals requiring scraping ────────────────────────────────────
# No RSS available. Each entry maps to a named strategy in scraper.py.
# Metadata quality varies — scraped articles often lack author lists and abstracts.

SCRAPE_JOURNALS = [
    {
        "name": "Kairos: A Journal of Rhetoric, Technology, and Pedagogy",
        "url": "https://www.technorhetoric.net/",
        "strategy": "kairos",
        "notes": "Custom static HTML. Issues at /{vol}.{issue}/index.html. "
                 "Vol 1 = 1996; Vol 30.2 = Spring 2026.",
    },
    {
        "name": "Praxis: A Writing Center Journal",
        "url": "https://www.praxisuwc.com/",
        "strategy": "praxis",
        "notes": "Squarespace. No RSS. Issues listed at /issues-archive.",
    },
    {
        "name": "Journal of Multimodal Rhetorics",
        "url": "https://journalofmultimodalrhetorics.com/",
        "strategy": "jmr",
        "notes": "Custom Ruby/Rack app. Issue TOC at /{vol}-{issue}-issue. Vol 1 = 2017.",
    },
    {
        "name": "Basic Writing e-Journal",
        "url": "https://bwe.ccny.cuny.edu/",
        "strategy": "bwe",
        "notes": "Static HTML (CUNY). Archive index at /Archives.html. "
                 "Largely dormant since Vol 16.1 (2020).",
    },
    {
        "name": "Composition Studies",
        "url": "https://compstudiesjournal.com/",
        "strategy": "comp_studies",
        "notes": "WordPress.com. Not in CrossRef. Archive at /archive/; "
                 "issues 2017–present have individual article PDF links. "
                 "Pre-2016 issues are full-PDF only (not scraped).",
    },
    {
        "name": "Writing on the Edge",
        "url": "https://woejournal.ucdavis.edu/",
        "strategy": "woe",
        "notes": "Drupal 10 (UC Davis). RSS blocked (403). "
                 "Subscription journal — metadata scrapeable, full text paywalled.",
    },
    {
        "name": "Writing Lab Newsletter",
        "url": "https://writinglabnewsletter.org/",
        "strategy": "wln",
        "notes": "Print newsletter (1975–2015). Archive at /resources.html as full-issue PDFs. "
                 "No individual article pages; entries are at the issue level.",
    },
    {
        "name": "Writing Center Journal",
        "url": "https://docs.lib.purdue.edu/wcj/",
        "strategy": "wcj",
        "notes": "Purdue Digital Commons (Open Access). Vol/iss TOC pages list articles "
                 "with titles and authors. Vol 1 ≈ 1980.",
    },
    {
        "name": "The Peer Review",
        "url": "https://thepeerreview-iwca.org/",
        "strategy": "peer_review",
        "notes": "IWCA WordPress site. Issues listed at /issues/. "
                 "Article slugs at root level.",
    },
    # Reflections — moved to CROSSREF_JOURNALS in 2026-05 after Penn State Libraries
    # deposited full metadata + references via CrossRef (ISSN 1541-2075,
    # DOI prefix 10.59236). Scraper strategy "reflections" in scraper.py is now
    # dead code — kept for reference but no longer invoked.
    {
        "name": "WPA: Writing Program Administration",
        "url": "https://wpacouncil.org/aws/CWPA/pt/sp/journal-archives",
        "strategy": "wpa",
        "notes": "CWPA association CMS (TCS Software). Not in CrossRef (0 DOIs; "
                 "ISSN 0196-4682). Entire run (vol 1, 1977 – present) on one "
                 "archive page; ~970 articles with titles + authors. One-year "
                 "moving wall: newest two issues members-only, older PDFs free "
                 "(bronze OA). DOI/reference-registration outreach candidate.",
    },
    {
        "name": "Composition Forum",
        "url": "https://compositionforum.com/",
        "strategy": "comp_forum",
        "notes": "Two-era site: old PHP (vols 14.2–54) and new WordPress (55+). "
                 "Server blocks bot UAs; scraper uses browser-like headers. "
                 "Full archive: ~500 articles with titles, authors, abstracts.",
    },
]

# ── Scraped digital presses ─────────────────────────────────────────────────
# Open-access digital book publishers without CrossRef DOIs or RSS.
# Metadata scraped from public catalog pages via custom scraper scripts.
# source='scrape' in the articles table. No live refresh — re-run scraper.

DIGITAL_PRESS_JOURNALS = [
    {
        "name": "Computers and Composition Digital Press",
        "url": "https://ccdigitalpress.org/books",
        "strategy": "ccdp",
        "notes": "Open-access digital books (monographs + edited collections). "
                 "27 books, ~280 chapters. Scraped via scrape_ccdp.py. "
                 "No Dublin Core metadata; parsed from page content. "
                 "All CC-licensed (gold OA).",
    },
]

# ── Manually indexed print journals ──────────────────────────────────────────
# No web presence, no CrossRef DOIs, no RSS. Records inserted via one-off
# ingestion scripts (e.g. ingest_pretext.py) from hand-compiled indexes.
# source='manual' in the articles table. No live refresh.

MANUAL_JOURNALS = [
    {
        "name": "Pre/Text",
        "full_name": "Pre/Text: A Journal of Rhetorical Theory",
        "editor": "Victor J. Vitanza",
        "years": "1980–2016",
        "volumes": "1–22 (vols 19–20 not indexed)",
        "notes": "Analog-only journal; never digitized or assigned DOIs. "
                 "234 articles indexed from a hand-compiled record across 22 volumes. "
                 "Ingested via ingest_pretext.py.",
    },
    {
        "name": "JAC: A Journal of Rhetoric, Culture, and Politics",
        "full_name": "JAC: A Journal of Rhetoric, Culture, and Politics",
        "former_name": "JAC: Journal of Advanced Composition (1980–2012; renamed at vol 33, 2013)",
        "issn": "0731-6755",
        "years": "1980–2014",
        "notes": "1,221 articles indexed from CompPile records across vols 1–34. "
                 "No DOIs (subscription journal that ceased active publication c. 2014; "
                 "never deposited in CrossRef). Three CSV variants of the title "
                 "('JAC', 'JAC: Journal of Advanced Composition', "
                 "'JAC: A Journal of Rhetoric, Culture, and Politics') all resolve "
                 "to the canonical post-2013 name. Ingested via ingest_jac.py.",
    },
]

# ── Open-access classification ──────────────────────────────────────────────
# Journals that are entirely open access (no paywall for any article).
# Used by backfill_oa_status() in db.py to tag articles without API calls.
# Journals NOT listed here are assumed to be subscription / mixed and need
# per-article OA checking via OpenAlex.

GOLD_OA_JOURNALS = {
    # WAC Clearinghouse — all fully OA
    "Across the Disciplines",
    "The WAC Journal",
    "Journal of Writing Analytics",
    "Prompt: A Journal of Academic Writing Assignments",
    "Peitho",
    "Double Helix",
    "Open Words: Access and English Studies",
    "Revista Latinoamericana de Estudios de la Escritura",
    "Journal of Basic Writing",
    "Language and Learning Across the Disciplines",
    "Academic.Writing",
    "RhetNet",
    "Academic Labor: Research and Artistry",
    "WLN: A Journal of Writing Center Scholarship",
    "Writing Spaces: Readings on Writing",  # every chapter and archive item CC-licensed
    # Other fully OA
    "Discourse and Writing / Rédactologie",
    "Journal of Writing Assessment",
    # Independent OA journals
    "Kairos: A Journal of Rhetoric, Technology, and Pedagogy",
    "Enculturation",
    "Composition Forum",
    "Present Tense: A Journal of Rhetoric in Society",
    "KB Journal: The Journal of the Kenneth Burke Society",
    "Reflections: A Journal of Community-Engaged Writing and Rhetoric",
    "Literacy in Composition Studies",
    "Basic Writing e-Journal",
    "Journal of Multimodal Rhetorics",
    "Praxis: A Writing Center Journal",
    "The Peer Review",
    "Writing Center Journal",
    "Writing Lab Newsletter",
    "Journal of Response to Writing",
    "Poroi",
    "Community Literacy Journal",
    "Composition Studies",
    # CDQ is ACM OA
    "Communication Design Quarterly",
    "Communication Design Quarterly Review",
    # University press OA
    "Rhetoric of Health and Medicine",
}


# ── Journals currently unavailable ───────────────────────────────────────────
# Displayed in the sidebar for reference. Not fetched.

UNAVAILABLE_JOURNALS = [
    {
        "name": "Rhetor: Journal of the Canadian Society for the Study of Rhetoric",
        "note": "Domain (cssr-scer.ca) has been hijacked as of early 2025 and "
                "redirects to an unrelated site. Journal status unknown.",
    },
]

# ── Journal groups (for sidebar navigation) ──────────────────────────────────
# Ordered list of (group_label, [journal_names]).
# Any journal not listed here will appear ungrouped at the end.

JOURNAL_GROUPS = [
    ("Composition & Writing Studies", [
        "College Composition and Communication",
        "College English",
        "Composition Studies",
        "Composition Forum",
        "Research in the Teaching of English",
        "Pedagogy",
        "Teaching English in the Two-Year College",
        "Writing and Pedagogy",
        "Journal of Writing Analytics",
        "Prompt: A Journal of Academic Writing Assignments",
        "Writing on the Edge",
        "Literacy in Composition Studies",
        "Basic Writing e-Journal",
        "Open Words: Access and English Studies",
        "Journal of Response to Writing",
        "WPA: Writing Program Administration",
        "Revista Latinoamericana de Estudios de la Escritura",
        "Journal of Basic Writing",
        "Discourse and Writing / Rédactologie",
        "Written Language & Literacy",
        "Academic Labor: Research and Artistry",
        "Writing Spaces: Readings on Writing",
    ]),
    ("Writing Research & Assessment", [
        "Assessing Writing",
        "Journal of Writing Assessment",
        "Journal of Writing Research",
        "Journal of Second Language Writing",
        "Journal of Academic Writing",
    ]),
    ("Rhetoric", [
        "Rhetoric Society Quarterly",
        "Rhetoric Review",
        "Philosophy & Rhetoric",
        "Rhetoric & Public Affairs",
        "Rhetoric, Politics & Culture",
        "Poroi",
        "Advances in the History of Rhetoric",
        "Rhetorica",
        "Res Rhetorica",
        "Argumentation",
        "Pre/Text",
        "JAC: A Journal of Rhetoric, Culture, and Politics",
        "Peitho",
        "Present Tense: A Journal of Rhetoric in Society",
        "KB Journal: The Journal of the Kenneth Burke Society",
        "Enculturation",
        "Written Communication",
        "Quarterly Journal of Speech",
        "Argumentation and Advocacy",
        "Women's Studies in Communication",
        "RhetNet",
    ]),
    ("Technical Communication", [
        "Technical Communication Quarterly",
        "Journal of Business and Technical Communication",
        "Journal of Technical Writing and Communication",
        "IEEE Transactions on Professional Communication",
        "Communication Design Quarterly",
        "Communication Design Quarterly Review",
        "Business and Professional Communication Quarterly",
        "Double Helix",
        "Rhetoric of Health and Medicine",
    ]),
    ("Writing Centers", [
        "Writing Center Journal",
        "Praxis: A Writing Center Journal",
        "Writing Lab Newsletter",
        "WLN: A Journal of Writing Center Scholarship",
        "The Peer Review",
    ]),
    ("WAC / Writing Across the Curriculum", [
        "Across the Disciplines",
        "The WAC Journal",
        "Language and Learning Across the Disciplines",
        "Academic.Writing",
    ]),
    ("Digital & Multimodal", [
        "Computers and Composition",
        "Kairos: A Journal of Rhetoric, Technology, and Pedagogy",
        "Journal of Multimodal Rhetorics",
    ]),
    ("Community Literacy", [
        "Community Literacy Journal",
        "Reflections: A Journal of Community-Engaged Writing and Rhetoric",
    ]),
]

# ── Convenience lookups ───────────────────────────────────────────────────────

ISSN_TO_NAME = {j["issn"]: j["name"] for j in CROSSREF_JOURNALS}

ALL_JOURNAL_NAMES = (
    [j["name"] for j in CROSSREF_JOURNALS]
    + [j["name"] for j in RSS_JOURNALS]
    + [j["name"] for j in SCRAPE_JOURNALS]
    # DIGITAL_PRESS_JOURNALS (e.g. CCDP) are book presses, not journals — they
    # belong in /books (which reads from the books table), not the journal nav.
    + [j["name"] for j in MANUAL_JOURNALS]
)


# ── Journal slugs (per-journal Atom feed URLs) ────────────────────────────────
# A slug is the public, permanent identifier for a journal's feed at
# /feed/<slug>.xml. Once a reader subscribes, that URL has to keep meaning the
# same journal forever — so slugs are derived deterministically from the name
# and their uniqueness is asserted at import time (below). Adding a journal
# whose slug collides with an existing one fails loudly at startup rather than
# silently repointing somebody's feed at the wrong publication.

import hashlib as _hashlib
import re as _re


def slugify(name):
    """Journal name → URL slug. Lowercase, non-alphanumerics collapsed to a
    single hyphen, ends trimmed.

    Deliberately lossy and deliberately stable: 'Philosophy & Rhetoric' and
    'Pre/Text' become 'philosophy-rhetoric' and 'pre-text'. Do not "improve"
    this function — published feed URLs depend on its output not changing.
    """
    return _re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")


SLUG_TO_JOURNAL = {slugify(n): n for n in ALL_JOURNAL_NAMES}
JOURNAL_TO_SLUG = {n: slugify(n) for n in ALL_JOURNAL_NAMES}

# Fail at import, not at request time: a dict comprehension silently keeps the
# last writer on a collision, which would hand two journals the same feed.
GROUP_SLUG_TO_LABEL = {slugify(label): label for label, _ in JOURNAL_GROUPS}
GROUP_SLUG_TO_JOURNALS = {
    slugify(label): [n for n in names if n in ALL_JOURNAL_NAMES]
    for label, names in JOURNAL_GROUPS
}
LABEL_TO_GROUP_SLUG = {label: slugify(label) for label, _ in JOURNAL_GROUPS}

# Per-journal code for custom multi-journal feeds. A selection is encoded as
# its journals' codes in sorted order, which makes the resulting feed URL
# deterministic: two people who tick the same boxes get the same URL, so the
# edge cache sees one resource rather than two, and nothing has to be stored
# server-side to remember what a selection meant.
#
# Derived from the slug rather than from a position in any list. Position would
# be the obvious encoding (a 55-bit mask is shorter) but every list here is
# grouped by fetch strategy, so adding one CrossRef journal shifts every index
# after it and silently repoints every custom feed already in someone's reader.
# A hash of the slug never moves.
#
# Six hex characters: 16.7M values against 55 journals, so a collision is
# vanishingly unlikely — and asserted against below rather than assumed.
JOURNAL_CODE_LEN = 6


def journal_code(name):
    """Stable short code for one journal, used in custom feed URLs."""
    return _hashlib.sha256(slugify(name).encode("utf-8")).hexdigest()[:JOURNAL_CODE_LEN]


JOURNAL_TO_CODE = {n: journal_code(n) for n in ALL_JOURNAL_NAMES}
CODE_TO_JOURNAL = {c: n for n, c in JOURNAL_TO_CODE.items()}

if len(CODE_TO_JOURNAL) != len(set(ALL_JOURNAL_NAMES)):
    _seen, _dupes = {}, []
    for _n in ALL_JOURNAL_NAMES:
        _c = journal_code(_n)
        if _c in _seen and _seen[_c] != _n:
            _dupes.append((_seen[_c], _n, _c))
        _seen[_c] = _n
    raise RuntimeError(
        "Journal code collision — custom feeds could not distinguish: "
        + "; ".join(f"{a!r} and {b!r} both encode to {c!r}" for a, b, c in _dupes)
    )

if len(SLUG_TO_JOURNAL) != len(set(ALL_JOURNAL_NAMES)):
    _seen, _dupes = {}, []
    for _n in ALL_JOURNAL_NAMES:
        _s = slugify(_n)
        if _s in _seen and _seen[_s] != _n:
            _dupes.append((_seen[_s], _n, _s))
        _seen[_s] = _n
    raise RuntimeError(
        "Journal slug collision — two journals would share one feed URL: "
        + "; ".join(f"{a!r} and {b!r} both slugify to {s!r}" for a, b, s in _dupes)
    )
