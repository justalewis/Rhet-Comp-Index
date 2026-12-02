# Changelog

All notable changes to Pinakes are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project loosely follows [SemVer](https://semver.org/) — though as a single-deployment site rather than a published library, version bumps mostly track operational milestones (the JWA submission, schema migrations, etc.).

History before 2026-04 is not reconstructed here. The Git log is authoritative for older changes.

## [Unreleased]

### Changed (December 2026)

- The scheduled maintenance run (`/api/admin/run-maintenance`, Sundays) now includes step 13, the reference refresh for lists CrossRef re-deposited after harvest, and step 16, OpenAlex reference lists for ten journals (1f7d816). Step 13 had run only in a full `python weekly_maintenance.py` pass or by hand through `Refresh-References.ps1`. The README, architecture, author-redaction and Windows docs now list steps 4–9 and 12–16.

### Added (October 2026)

- Usage statistics (`usage/`, off unless `PINAKES_USAGE_TRACKING=1`). Each request is recorded to a separate `usage.db` with its page or tool, referrer, language, browser type and a daily-rotating visitor id; `static/usage.js` adds browser-confirmed views, tool switches inside Explore and Datastories, DOI click-throughs, exports and time on page. A nightly resolver identifies networks and institutions (verified reverse DNS, RDAP, IPEDS, ROR, the Hipo universities list, DB-IP Lite), classes each visitor-day as person, likely person, bot, feed reader or datacenter, and deletes raw IP addresses. Token-gated dashboard at `/admin/usage`, a printable grant report with a public small-count mode, CSV export, `python -m usage` jobs, two Windows scheduled tasks, `usage.db` in the nightly backup, and a "Usage statistics" notice on `/about`. See `docs/usage-statistics.md`.
- Usage statistics now count only browser-confirmed visitor-days as people by default, after the first full day of recording counted an address-rotating crawler (about 73,000 one-request visitor-days) as "likely" people. Likely-human now needs several pages over 30 seconds or an outside referrer; the rest is a new `unverified` class. Full network lookups (reverse DNS, RDAP, ROR) run only for networks with a confirmed visitor, capped at 1,500 a night; rows behind bot, unverified and datacenter visitor-days are pruned after `USAGE_PRUNE_DAYS` (7). ROR is no longer asked about network operators' names, "county" alone no longer marks an organisation as government, and the nightly expiry of old network and ROR cache rows, which a misplaced block had disabled, runs again.
- Usage-statistics privacy fixes from a doc-versus-code audit, before recording is switched on: a removed author's name is no longer stored (404s keep no object, referrers and browser events keep only route patterns, the removal ledger is applied when rows are written and again nightly); GPC/DNT visits no longer keep Cloudflare's city and region, and a visitor who sends either signal is treated that way for the whole day; `usage.db` uses `secure_delete`, the resolver truncates its write-ahead log, and the nightly backup scrubs addresses and salts from its copy (`scrub_usage_backup.py`).
- Optional "how you use Pinakes" form at `/tell-us` (off unless `PINAKES_USAGE_SURVEY=1`): institution, role, uses, course, a note that can be quoted with permission, and an optional contact email. Responses are matched to institutions nightly and appear on `/admin/usage` (with CSV export and delete) and, as counts and consented quotes, in the grant report.
- `GET /api/admin/client-ip` and `deploy/windows/Test-PinakesClientIp.ps1`: check that the app sees real visitor addresses through Cloudflare → IIS → Waitress (`PINAKES_TRUSTED_IP_HEADER`).

- 12 journals from a field-coverage audit against CrossRef: Journal of Basic Writing, Language and Learning Across the Disciplines, Academic.Writing, RhetNet, Academic Labor: Research and Artistry, Journal of Second Language Writing, Quarterly Journal of Speech, Argumentation and Advocacy, Discourse and Writing / Rédactologie, Journal of Writing Assessment, Women's Studies in Communication, and Written Language & Literacy (about 12,600 articles). Held back for scope or coverage: Reading and Writing, English Education, Technical Communication (STC).
- Sidebar and Atlas group "Writing Research & Assessment" (Assessing Writing, Journal of Writing Research, Journal of Academic Writing, Journal of Writing Assessment, Journal of Second Language Writing).
- `journals.CROSSREF_SELECTORS`: select a journal by DOI prefix and container title when its CrossRef deposits carry no ISSN (RLEE, Academic Labor), with `exclude_dois` for mis-registered duplicates.
- Publication-year range (`year_from` / `year_to`) on the timeline, tag co-occurrence, author network, institutions, and citation-trends endpoints, with From / To controls on the Explore panels.
- `coverage_report.tier_journals`: the coverage page's journal lists are now generated from the live per-journal snapshot instead of kept by hand.
- `tests/test_registry_surfaces.py`: fails when a registry journal lacks a chord-diagram abbreviation or a sidebar group lacks an Atlas orientation.
- Schema v17: two partial unique indexes on `citations` (one row per citing article and indexed article; one per citing article and DOI or synthetic key). References with neither stay unconstrained. `init_db` builds them on a clean table and only warns while duplicates remain.
- `citation_duplicates_report.py`: read-only report on duplicate citation rows (totals, by citing journal, most inflated articles, when the surplus rows were written).
- `dedupe_journal.py` (was `dedupe_reflections.py`): `--journal NAME` merges any journal's scrape/RSS-era rows into its CrossRef rows. Written for Peitho, whose back catalogue gained DOIs in October 2026 alongside 304 scraped rows. Matching now folds diacritics, ignores spacing (footnote markers glued to the last word), and uses author surnames to separate same-titled pieces ("bell hooks Memorial" is three articles); tag votes and suggestions move with the merge, and citation counts are recomputed. Refuses a journal that is still scraped.
- `cite_fetcher.py --journal NAME`: re-queue and fetch the reference lists of one journal, for references deposited after Pinakes first asked (Peitho, Academic Labor: Research and Artistry).
- `dedupe_citations.py`: dry run by default; `--yes` backs up the database, deletes duplicate rows (keeping the lowest id), builds the v17 indexes, recomputes the internal counts and clears the Datastories cache.

- Revista Latinoamericana de Estudios de la Escritura (RLEE; WAC Clearinghouse, 40 articles from 2024, gold OA) and Rhetoric, Politics & Culture (MSU Press, 56 articles under the online ISSN 2693-7549, in the Rhetoric group). RLEE's deposits carry no ISSN, so it is selected through `CROSSREF_SELECTORS`. RPC volume 4.1 was never deposited in CrossRef; `ingest_rpc_4_1.py` loads its 8 articles and 160 references from `data/seeds/rpc_4_1.json`.
- `deploy/windows/Watch-PinakesHealth.ps1` and the `Pinakes-HealthWatchdog` task (every 5 minutes), after the site returned 502 for most of 2026-10-17: waitress was alive and listening with every worker thread stuck, and NSSM restarts only a process that exits. The watchdog asks `/health` three times 20 s apart, then saves a py-spy thread dump, restarts the service and logs to `watchdog.log`, `admin-tasks.log` and the Application event log; it stands aside while the service is stopped, during a deploy, within five minutes of a start, and while `watchdog.pause` exists. `deploy/windows/Set-PinakesService.ps1` gives the service the log files it never had, online rotation, `--threads=8` (waitress's default was 4), `--channel-timeout`, `AppExit Restart` and `PYTHONUNBUFFERED=1`, keeping the listen address and environment.
- `data/curated_books.tsv`: 152 verified 2023–2026 books from presses the publisher harvests miss, loaded by `book_fetcher`'s `curated` target. `book_fetcher` had never been scheduled; weekly maintenance step 12 now runs every target plus the title repair, so `/api/admin/run-maintenance` (the `Pinakes-WeeklyMaintenance` task) picks it up.

### Changed (October 2026)

- `.github/workflows/fly-deploy.yml` no longer deploys the former Fly.io app after every green Tests run on `main`; it runs only when triggered by hand. The app had received nothing but code since 2026-09-19, so each deploy kept a stale copy of the database online. `docs/runbooks/retire-fly.md` lists what is still on Fly and how to take it down.

### Fixed (October 2026)

- Duplicate citation rows inflated Most Cited, co-citation, bibliographic coupling, communities, Sleeping Beauties and the article pages. The weekly LiCS reference scrape deleted only its DOI-less rows before re-inserting, so every Sunday added another copy of each reference that carried a DOI (one pair reached 38 copies; "Composing a Further Life" showed 75 citations from 4 citing articles). The scraper now replaces all of its own rows, skips articles whose references came from CrossRef, and removes any copy it had stacked on a CrossRef list. Internal counts and every citation-network query now count distinct articles, not rows.
- The Datastories tools that read citation rows directly (Braided Path, every tool built on the shared edge list, Long Tail, Shifting Canons, Reach of Citation, and the Prince Network, which listed a citer once per copy) and the "Who reads" panel on author pages now count each citing→cited link once. On a clean table their output is unchanged.
- The coverage report behind /coverage and the methodology exports (`coverage_report.py`) counted stored citation rows, so repeated rows inflated its raw and resolved outbound edges, internal inbound edges, intra-journal edges and corpus citation totals. It now counts each reference once. On a clean table every figure is unchanged.
- Sleeping Beauties raised `ValueError` when every citing article predated the cited one; such articles are now skipped.
- `dedupe_reflections.py` repoints citations with `UPDATE OR IGNORE`, so merging two copies of an article no longer leaves a citing article citing it twice.

- Atlas silently skipped any sidebar group without a hand-written orientation, so its journals did not appear there. Added the missing group and a test.
- Coverage page claimed reference lists for six journals that deposit none (Peitho, Poroi, Prompt, The WAC Journal, Community Literacy Journal, Rhetoric of Health and Medicine), listed English Journal as indexed, and named two journals as in the index that are not.
- `Computers and Composition` (the journal) was unclassified in the datastories field breakdown and counted as "Other"; it is now Rhetoric & Composition.
- Home page and README stated journal and article counts that were months out of date; the home page now reads them from the index.
- Author names entity-encoded in some CrossRef deposits (`Ar&aacute;nguiz`) are decoded at ingestion.

- Behind Cloudflare → IIS → Waitress every request reached the app from 127.0.0.1, because Waitress deletes `X-Forwarded-For`. The whole site shared one rate-limit budget, the IP denylist matched nobody, and tag votes from different readers overwrote each other. `PINAKES_TRUSTED_IP_HEADER` (it must be `CF-Connecting-IP` on the Clearinghouse server) names the header to believe, and it is believed only when the socket peer is loopback or private.
- Any visitor could choose the address the app attributed to them by sending a `Fly-Client-IP` header. Cloudflare, ARR and Waitress all pass it through, and `rate_limit.resolve_client_ip` believed it ahead of `PINAKES_TRUSTED_IP_HEADER`, so each forged value got its own rate-limit budget, slipped past the IP denylist, and counted as a separate reader in tag votes and usage statistics. The Fly rules now apply only when `FLY_APP_NAME` is set, and `Test-PinakesClientIp.ps1` checks that a forged `Fly-Client-IP` is ignored.
- Links in the name-removal verification email, the admin review notice and the alert confirmation email, and the ORCID `redirect_uri`, were built as `http://127.0.0.1:8080/…` on the Clearinghouse server, since Waitress also strips `X-Forwarded-Host` and `X-Forwarded-Proto`. `web_helpers.public_url_for` builds them from `PINAKES_SITE_URL` when it is set and from the request otherwise; a test rejects `_external=True` anywhere else.
- Book records: `book_title_repair.py` fixed 162 titles mangled in WAC's deposits (double-escaped entities, U+FFFD, a URL as a title), with unrecoverable ones pinned in `data/book_title_overrides.json`, and `book_fetcher` now cleans titles at ingest. Incremental book fetches had returned nothing, because CrossRef rejected the timestamp sent as `from-pub-date` and the error was swallowed. The UP Colorado harvest keeps only Utah State writing-studies titles, and 22 books co-published by WAC and Parlor are merged into the WAC record on every maintenance run.
- Explore, from the October tools audit: Reading Path's buttons were hidden by a stray class and now show, and a built path writes `?seed=` to the URL; SVG/PNG/CSV export fixed on eight tools, with PNG now handling Chart.js canvases; panels show a message on a 429 or other failed request (`static/js/shared/load.js`); Author Co-Citation loads on first open; the Topics CSV has a `tag` column; network graphs resize with their container; dead links, legends, missing arrowheads and unescaped titles fixed; methodology text names the "Recompute" button the panels actually show.
- What's New lists 200 articles per page and counts back-catalog records (published more than a year before they were fetched) per journal instead of listing them, after one load pushed the page to 12,684 rows. The sidebar badge leaves them out too, so it matches the page.

### Added (September 2026)

- `deploy/xyz-redirect`: a Cloudflare Worker for pinakes.xyz and www.pinakes.xyz. A person following an old link gets a "Pinakes has moved" page that links to the same path on the new host (a cookie can skip it next time); feeds, API calls, exports and emailed links get a 301 (GET, HEAD) or 308.
- `restore_local.py`: restore from a backup file already on disk. It decrypts, decompresses, runs `PRAGMA integrity_check` and re-applies the author-redaction ledger with the same code as `restore.py`, writes a new file, and never touches the live database. `--skip-redaction` is for the rare case the re-apply is unwanted.
- Dark mode ("black-figure", beside the "red-figure" light palette), following the system setting with a saved override. A 57-symbol icon set is shown with the type specimen at the unlinked `/design/icons`.

### Changed (September 2026)

- Production moved to https://pinakes.wacclearinghouse.org on 2026-09-19: a Windows Server at the WAC Clearinghouse (Cloudflare → IIS/ARR → Waitress). Feed self and alternate links, OPML, the Atom generator URI, the CrossRef and scraper User-Agents and the suggested citation on `/about` follow `PINAKES_SITE_URL`, defaulting to the new host. Atom entry ids keep their `tag:pinakes.xyz,2026:` authority on purpose: changing it would re-mint every id and show every subscriber the whole backlog as unread.
- The scheduled GitHub Actions jobs (`cron.yml` for the daily fetch, prewarm and backup; `maintenance.yml`; `alerts.yml`) POST to pinakes.xyz, which now serves the redirect Worker, so their cron lines are commented out and they run only when triggered by hand. Scheduled work runs under Windows Task Scheduler (`deploy/windows/Install-PinakesTasks.ps1`). The former Fly.io deployment (`fly.toml`, `Dockerfile`, gunicorn) is no longer production, though `fly-deploy.yml` kept deploying it after every green Tests run on `main` until 2026-10-18.
- Name-removal requests are taken by email and applied by hand with `redaction.py redact`, which writes the ledger. The public form is off unless `PINAKES_REDACTION_FORM_ENABLED=1`: with SMTP unconfigured it told authors their request had gone through when no email was sent. `GET /redaction-request` redirects to `/about#author-privacy`.
- Every page rebuilt on the Alexandrian Suite, the design system shared with Eunomia's Labors and the pinakes.xyz Worker: `tokens.css`, `fonts.css` and `pinakes.css` are served from this origin with self-hosted faces, the sidebar becomes the "capsa", and the index is a ruled catalogue list instead of cards. The previous token stylesheet was linked from justalewis.github.io, which the CSP blocked, so pages had been rendering on a six-line fallback. The CSP is now `style-src 'self'; font-src 'self'`. See [`docs/refactor-notes/17-alexandrian-rebuild.md`](docs/refactor-notes/17-alexandrian-rebuild.md).
- Charts read their colors from CSS custom properties at draw time and redraw when the figure changes. Charts that can aggregate show the eight most-present journals plus "Other" instead of cycling 25 hues over 54 journals; network views color each journal by sub-field (hue) and its rank within it (lightness), with at least 3:1 contrast and a shared sub-field legend.

### Removed (September 2026)

- `style.css`, `style-scandi.css`, `style-terminal.css`, `base.html`, `_feature_nav.html` and `_journal_list.html` (about 6,200 lines of stylesheet plus three templates). The Scandi and Terminal themes are retired, and a stored `rc-theme` value is ignored.

### Fixed (September 2026)

- `/export` returned a 500 for a non-numeric `article_id` (a scanner's SQL-injection string, for one); it now returns an empty export. The lookup was always parameterized.
- `Backup-Pinakes.ps1` logged ERROR and exited 1 after every successful backup, because helper output leaked into `Backup-PinakesDatabase`'s return value. `Invoke-PinakesAdmin.ps1` logged "Request failed:" with no reason for every failure other than 401, 403 and 503.
- Public copy: AI-writing tells removed from the public pages and Datastories panels, and headings set in sentence case. About no longer casts Pinakes as CompPile's successor, and says a removed name stays in the site's backups; Half-Life's "How to read this" had citing and cited half-life swapped.
- Datastories methods text now matches `db/datastories.py` (no computation changed): Origins and Frontiers had sources and sinks backwards, Border Crossers' betweenness is pivot-sampled rather than exact, and several tools described workflows, thresholds or rosters the code doesn't use.
- Book, tag and WLN figures: the site claimed 3,200+ books from seven university presses (production held 787 monographs and edited collections; the larger number counted chapters) and 61–73% tag coverage (63.0% on 21 September). WLN was listed under full CrossRef coverage, but the index holds only issue-level Writing Lab Newsletter records through 2013.

### Added (August 2026)

- Atom feeds: `/feed.xml` (all journals), `/feed/<slug>.xml` per journal, `/feed/group/<gslug>.xml` per sidebar section, `/feed/select/<code>.xml` for a reader's own selection of journals, OPML files, a landing page per feed with a copy button, and a `/feeds` directory. Feeds sort by arrival rather than publication date and answer conditional GETs with 304.
- Saved-search email digests (schema v16: `alert_subscriptions`, `alert_sends`), off unless `PINAKES_ALERTS_ENABLED=1` and refusing to send without SMTP. `POST /api/admin/send-digests` sends them under `_fetch_lock`; `alerts.yml` scheduled it for Fridays 14:17 UTC. Digests carry one-click unsubscribe.
- Article suppression (schema v15: `suppressed_articles`): `upsert_article` skips blocklisted DOIs and URLs so a re-fetch can't bring them back, and weekly maintenance step 11 resweeps. Prompted by test deposits the WAC Journal pushed to CrossRef. Token-gated curation console at `/admin/curate` to look up, edit, suppress and unsuppress records.
- `audit_artifacts.py`: scans titles, authors and abstracts for HTML entities and stray tags; reports by default, `--fix` repairs.
- `deploy/windows/`, written first for the testpinakes.wacclearinghouse.org install: `Update-Pinakes.ps1` (back up, deploy, check that `/health` reports the new commit, roll back on some failures), `Test-PinakesHealth.ps1`, `Invoke-PinakesAdmin.ps1`, `Backup-Pinakes.ps1` with `sqlite_backup.py` (SQLite online backup plus `quick_check`), and `Install-PinakesTasks.ps1` for the scheduled tasks. Adds `docs/WINDOWS-SERVER-RUNBOOK.md` and `docs/WINDOWS-SERVER-INSTALL.md`; the tasks replace the `Pinakes-Scheduler` service the install guide had described, which pointed at the deleted `scheduler.py`.

### Fixed (August 2026)

- CrossRef 429s on the daily fetch: the User-Agent carries a contact address from `CROSSREF_MAILTO`, so requests use CrossRef's polite pool (URL-only if unset), and `_crossref_get()` makes up to four attempts on a 429 or 5xx, honoring `Retry-After` or backing off 2/4/8 s.
- CrossRef began rejecting a date sort combined with cursor paging (400 `sort-criteria-incompatible-with-cursor`); the fetch loops no longer sort.
- API responses sent `Cache-Control: public`, so IIS/ARR answered stats and citation requests from its own cache without reaching Flask, which could pin empty JSON for up to an hour while a new database filled. They now send `private`; feeds keep `public` with an explicit `s-maxage`.

### Added (July 2026)

- Load shedder: at most `PINAKES_MAX_EXPENSIVE_INFLIGHT` (default 6) requests to `/explore`, `/export`, `/citations`, `/article/` and `/author/` run at once; the rest get an immediate 503 with `Retry-After`, so other pages, the API, `/health` and admin routes keep a free thread. Added after an IP-rotating scraper botnet took the site down on 2026-07-05.
- `/jwa`: the interactive webtext of the Pinakes article for *The Journal of Writing Analytics* and its companion research note, with a chooser page. Behind HTTP Basic Auth (`PINAKES_JWA_USER` / `PINAKES_JWA_PASSWORD`; 503 if unset), served `no-store`, and not linked from the nav.

### Changed (July 2026)

- `.gitattributes` normalizes line endings to LF.

### Added (June 2026)

- Journals: WPA: Writing Program Administration (CWPA archive scraper, about 970 articles from 1977, with the journal's one-year moving wall encoded in `oa_status`) and Open Words: Access and English Studies (CrossRef, ISSN 2690-392X, references backfilled to CrossRef in June).
- `deep_refresh.py` and `POST /fetch {"deep": true}` (the sidebar's "Deep refresh" button): audits each CrossRef journal's work count, walks full catalogs to insert missing articles and fill empty fields without overwriting, then re-runs RSS/OAI, the scrapers and the gold-OA backfill. Idempotent. The first audit found 182 missing articles across 20 journals.
- `POST /api/admin/run-maintenance` runs weekly maintenance steps 4–9 (citation harvest, OpenAlex enrichment, LiCS references, retag/FTS, OA backfill) in a background thread; `maintenance.yml` scheduled it for Sundays. Nothing had run those steps on a schedule before, so 791 DOI articles had no harvested references. `POST /api/admin/prewarm` recomputes the heavy cached results after the daily fetch.
- Author name redaction (schema v11–v12): a verified author's name is replaced wherever it is stored by a stable token, shown as "Name Redacted by Author Request", while their work keeps counting in every metric. Request form with email or ORCID verification, an admin review page at `/admin/redactions` with an audit trail, an email to the operator once a request is verified (`REDACTION_NOTIFY_EMAIL`), and the `redaction.py` CLI. Weekly maintenance, deep refresh and `restore.py` re-apply the ledger. See [`docs/author-redaction.md`](docs/author-redaction.md).
- WAC Clearinghouse publisher dashboard at `/wac` (public, unlinked; schema v13: `wac_works`, `wac_authors`): 24 visualizations of everything under DOI prefix 10.37514. `ingest_wac.py` builds the tables, and `app._ensure_wac_data` loads them on first boot from a committed dump.
- Reader feedback on article tags (schema v14: `user_tags`, `tag_feedback`): readers vote on classifier tags and suggest topics, which wait in a moderated queue at `/admin/user-tags`. Approved tags display and filter alongside classifier tags but never write to `articles.tags`.
- `dedupe_reflections.py`: merges Reflections rows from three harvest eras into the CrossRef records, repointing citations and affiliations before deleting.
- Defenses added after a crawler flood took pinakes.xyz down on 2026-06-20: `/robots.txt`; `web_helpers.block_denied_ips()`, which returns 403 to denied CIDRs (default 47.79.200.0/21, extend with `PINAKES_BLOCKED_CIDRS`); and `PINAKES_CLOUDFLARE_ONLY`, which makes the Fly origin refuse public peers that aren't Cloudflare edges (health checks exempt).
- `mem_watchdog.py`, after an out-of-memory outage on Fly on 2026-06-26: recycles the worker when its RSS plus swap passes `PINAKES_MEM_WATCHDOG_MB` (default 1400), holding `_fetch_lock` so it never interrupts a fetch or maintenance run. Linux only; it does not start on the Windows server.

### Changed (June 2026)

- Default theme moved to the Lewis Design System tokens (Inter body, Cormorant Garamond display, forest-green accent), alongside a full-site copy audit that corrected stale counts. Replaced by the Alexandrian Suite in 2026-09.
- Fly: gunicorn runs one worker with 8 threads (gthread) instead of one sync worker, so health checks interleave with slow requests; access logs record client IP and User-Agent; the machine went to 2 GB with 512 MB swap and proxy concurrency 12/8. Behind Cloudflare (from 2026-06-20) the client IP comes from `CF-Connecting-IP` when the peer is a Cloudflare edge. Sentry drops client-disconnect errors.
- The scheduled GitHub Actions jobs retried transient failures, treated 409 as a job already running, and moved off the top of the hour (03:23 and 04:23 UTC) after GitHub delayed or dropped those runs.
- Explore and Datastories, from the June audit: Border Crossers uses pivot-sampled betweenness (k=256), since exact betweenness took over 25 minutes; the Datastories cache fingerprints the articles and citations tables by max id and row count instead of file mtime, so a nightly fetch that changed nothing no longer clears it; Timeline shows the full history instead of hiding pre-1990 articles; nine Explore tools load with default parameters on first open, with their buttons relabelled Recompute.
- `/article`: related articles come from an in-memory tag index instead of a `LIKE` scan over every row (about 640 ms to 4 ms locally).

### Removed (June 2026)

- `static/explore.js`, the pre-module monolith nothing referenced, and the unused Reflections scraper. The `Change Documentation/` working drafts left the repository and are gitignored.

### Fixed (June 2026)

- Half-Life and Main Path fetched their data and then never drew: both called a helper that wasn't imported after the explore.js split.
- Clicking an Explore tool card did nothing; cards now load their tool, and sidebar links load in-page. On Fly, static assets were cached indefinitely because `APP_VERSION` fell back to "dev"; there it now comes from `FLY_RELEASE_VERSION`.
- "database is locked" during scrapes: a second `/fetch` while one runs returns 409 (`_fetch_lock`), weekly maintenance waits on the same lock, and the web `busy_timeout` went from 10 s to 30 s.

### Added (May 2026)

- `/atlas` (per-cluster orientation with entry points into Explore) and `/glossary` (18 anchored entries); a homepage block with three ways in; "How to read this" boxes on each Explore tool; network legends; and a "Who reads this scholar" panel on author pages.
- Journals: Journal of Response to Writing (BYU ScholarsArchive via bepress OAI-PMH, scoped with a new `oai_set` parameter) and JAC, 1980–2014 (1,180 articles from CompPile records via `ingest_jac.py`; schema v10 adds nullable `volume`, `issue`, `pages`, `first_page` and `last_page`). Seven CrossRef journals already in the database but missing from `journals.py` now appear in the sidebar (IEEE Transactions on Professional Communication, Rhetorica, Argumentation, Res Rhetorica, Journal of Writing Research, Writing and Pedagogy, Journal of Academic Writing); CCDP left the journal nav, since its chapters are in `/books`.
- From the tool audit: Reading Path Markdown export and a recent-seeds strip, a per-journal breakdown on Most Cited, two-hop drill-in and a click-to-filter legend on Citation Network, aggregation tabs on Two-Way Street, Explore inputs remembered in localStorage, and one zoom/pan helper with a reset chip on nine networks. `POST /api/admin/disciplinary-event` adds Disciplinary Calendar events at runtime (stored in the gitignored `data/disciplinary_events.json`). Audit and plan: `docs/refactor-notes/14-tool-audit.md`, `15-tool-improvement-plan.md`.

### Changed (May 2026)

- `/datastories` is a public landing page; the tools (`/datastories/tools`) and `/api/datastories/*` need a shared password (`PINAKES_DATASTORIES_PASSWORD`, 14-day signed cookie; `PINAKES_SECRET_KEY` required in production) or the admin token, and signed-out visitors don't see the chapter outline. See [`docs/refactor-notes/16-datastories-auth.md`](docs/refactor-notes/16-datastories-auth.md).
- `POST /api/admin/run-backup` starts the backup in a background thread and returns `{"status": "backup started"}`; run synchronously it outlasted gunicorn's worker timeout and returned 502. gunicorn's `--timeout` went from 120 to 300 s, and Books Everyone Reads skips heavy tools whose results aren't cached instead of computing them inline.
- Full reference lists (schema v9): `citations.target_doi` is nullable and an `ord` column keeps deposit order, so references without a DOI are stored, and article pages show a single References list in bibliography order. Backfilling needed a full `cite_fetcher` rebuild.
- Reflections moved from the archive scraper to CrossRef (ISSN 1541-2075) after Penn State Libraries deposited it, and its publication dates were repaired from the journal's OAI-PMH feed (`backfill_reflections_pub_dates.py`, which uses `curl_cffi`).
- Methodology text inside each Explore and Datastories tool rewritten as orientation, methodology and controls. Shared JS modules moved to `static/js/shared/`.
- Transient connection errors in the OAI and WP-API fetchers log as warnings, and Sentry ignores `SystemExit` and `KeyboardInterrupt` from deploy-time worker kills.

### Fixed (May 2026)

- Titles: HTML entities decoded, JATS markup stripped and CrossRef subtitles restored at ingest, with one-shot backfills (`backfill_html_entities.py`, `backfill_crossref_titles.py`).
- Explore after the module split: Author Network nodes and the Institutions charts didn't render (a missing `PALETTE` import); CSV export said "No data to export" on twelve tools; Topics and Institutions could stick on an empty cached response; Reading Path gained the shared export toolbar.
- CompPile search links POST the title or author surname, since CompPile ignores query strings; author pages had taken the first name as the surname.

### Changed (post-G1 emergency fix)

- Removed `scheduler.py` and the `scheduler` Fly process group; replaced with a GitHub Actions cron at 03:00 UTC that hits `POST /fetch` and the new `POST /api/admin/run-backup` endpoint. The previous architecture (separate Fly machine running APScheduler) didn't work because Fly volumes are single-attach: the scheduler machine had no way to share `/data` with the app machine, and was silently writing to its own ephemeral container filesystem. See [`docs/refactor-notes/13-scheduler-architecture-fix.md`](docs/refactor-notes/13-scheduler-architecture-fix.md). (Superseded in 2026-09: the workflow's schedule is commented out because it targets pinakes.xyz; scheduled work runs under Windows Task Scheduler on the Clearinghouse server, registered by `deploy/windows/Install-PinakesTasks.ps1`.)
- New endpoint `POST /api/admin/run-backup` (admin-token-protected): runs the backup pipeline synchronously inside the app process, returns the full summary as JSON, and writes `/data/scheduler.heartbeat` on success. (Superseded in 2026-05: the endpoint starts the pipeline in a background thread and returns `{"status": "backup started"}`; the summary is logged.)
- `fly.toml` simplified: `[processes]` block removed (single-process deployment), `[http_service].processes` removed.
- `Dockerfile` comment updated to describe the single-process model.
- README's "Deployment" section rewritten to describe the cron-driven model.

### Added (April 2026)

- Pytest harness with 320+ characterization tests across `db.py`, `app.py`, the three ingestion paths, and the input-validation helpers. Coverage gates: ≥ 75 % on `app.py`, ≥ 60 % on `db.py`. CI runs on every push; the Fly deploy is gated on test passage. (Correction: those coverage figures were never enforced; CI runs `pytest --cov=db --cov=app` and prints the report with no fail-under threshold, and the Tests workflow runs on pushes and pull requests to `main`. Superseded in 2026-09: the Fly deployment is no longer production, though `fly-deploy.yml` kept deploying it after every green Tests run on `main` until 2026-10-18.)
- Bearer-token authentication on `POST /fetch` (`PINAKES_ADMIN_TOKEN` env var). Read-only endpoints remain anonymous.
- Tiered Flask-Limiter configuration: 60/min default, 20/min on `/api/citations/*` and `/api/stats/*`, 120/min on `/api/articles/search`, 6/hour on `/fetch`. Custom 429 handler returns JSON for API clients and HTML otherwise; both shapes carry a `Retry-After` header.
- Three-level health check: `/health` (liveness, no DB), `/health/ready` (DB reachable; what Fly's check loop hits), `/health/deep` (admin-protected; counts, disk, scheduler heartbeat, integrity check).
- Heartbeat file at `/data/scheduler.heartbeat`, written by the cron-triggered `POST /api/admin/run-backup` endpoint on each successful backup, so `/health/deep` can verify scheduled work is happening. (The original Fly-process-group design that originally produced the heartbeat was reverted; see the post-G1 emergency-fix entry above and [`docs/refactor-notes/13-scheduler-architecture-fix.md`](docs/refactor-notes/13-scheduler-architecture-fix.md).) (Superseded in 2026-09: nothing calls `run-backup` on a schedule any more. On the Clearinghouse server the nightly task is a local copy, `Backup-Pinakes.ps1`, which writes no heartbeat, so the file, kept next to the database, is refreshed only when an off-site backup through `Invoke-PinakesAdmin.ps1 -Endpoint Backup` succeeds, and `/health/deep` reports `scheduler_healthy: false` once it is missing or more than 25 hours old.)
- `data/seeds/` directory holding the two large checked-in JSON files used by one-off ingestion scripts, with a README explaining each file's producer / consumer.
- `CONTRIBUTING.md` documenting the scraping-ethics rules and the test requirements for new contributions.
- `docs/architecture.md`, `docs/methodology.md` (placeholders to be expanded with the JWA research note), `docs/refactor-notes/` (audit trail for the structural changes in this release).
- `/coverage` per-journal table: year-range presets (`?since=`: all, 2000+, 2010+, 2020+) and click-to-sort columns.
- Sentry error monitoring (`monitoring.py`, on when `SENTRY_DSN` is set) with a PII scrubber, covering the web app and each fetcher's per-journal error handler.
- Encrypted off-site backups (`backup.py`): SQLite online backup → zstd → age (`PINAKES_BACKUP_AGE_PUBLIC_KEY`) → S3-compatible storage such as Backblaze B2, keeping 30 daily, 26 weekly and 12 monthly copies. `restore.py` lists, restores and verifies them; see [`docs/runbooks/disaster-recovery.md`](docs/runbooks/disaster-recovery.md).
- Datastories: the 26 analyses behind the Datastories book as D3 panels with cluster, journal and year filters and SVG/PNG/CSV export. Not registered in production at first; see May 2026.

### Changed (April 2026)

- `db.py` (4,405 lines, 96 functions) decomposed into a `db/` package — submodules `core`, `articles`, `authors`, `citations`, `books`, `institutions`, `coverage`, `fetch_log`. Public API preserved exactly via re-exports in `db/__init__.py`; every import site outside the package keeps working with no edits. Internals moved verbatim — no SQL, docstring, or type-hint changes. See [`docs/refactor-notes/09-db-split-inventory.md`](docs/refactor-notes/09-db-split-inventory.md).
- `app.py` (1,460 lines, 44 routes) decomposed into an application factory plus 8 Blueprints (`admin`, `main`, `articles`, `authors`, `citations`, `stats`, `books`, `institutions`) and `web_helpers.py` for shared filters, decorators, and error handlers. URLs preserved byte-identical; endpoint names change from bare to prefixed (`index` → `main.index`), which is harmless because no `url_for()` call exists in templates or Python code. See [`docs/refactor-notes/10-app-split-inventory.md`](docs/refactor-notes/10-app-split-inventory.md). (Superseded in 2026-06: code added since then calls `url_for()` with the prefixed names.)
- `static/explore.js` (4,468 lines, 100 functions) decomposed into ES modules: `static/js/explore-loader.js` (entry) + `static/js/utils/` (3 shared helpers) + `static/js/viz/` (18 per-visualization modules). 51 inline-handler function names continue to be available on `window` so existing `onclick=`/`onchange=` attributes in templates work unchanged. The old `explore.js` is kept in place as a one-line-revert fallback. See [`docs/refactor-notes/11-explore-js-split-inventory.md`](docs/refactor-notes/11-explore-js-split-inventory.md). (Superseded in 2026-06: `static/explore.js` was deleted.)
- Long-form documentation: [`docs/architecture.md`](docs/architecture.md) (system overview with a Mermaid data-flow diagram, terse technical register), [`docs/methodology.md`](docs/methodology.md) (one section per Explore tool with primary references — Bonacich, Freeman, Kessler, Small, Newman & Girvan, Blondel et al., Hummon & Doreian, Ke et al., Burton & Kebler, Glänzel, Wasserman & Faust, et al. — written in scholarly first-person voice), and [`docs/journal-coverage.md`](docs/journal-coverage.md) (every venue indexed by Pinakes with its ingestion path). README "Documentation" section links them. See [`docs/refactor-notes/12-documentation.md`](docs/refactor-notes/12-documentation.md) for the full bibliography and maintenance notes.
- `templates/error.html` now extends `base-core.html` (theme switcher and CSS inherited; sidebar intentionally omitted because a DB outage would otherwise cascade into a second failure). (Superseded in 2026-09: the theme switcher was retired, and `base-core.html` now supplies the Alexandrian stylesheets and the light/dark setting.)
- README rewritten end-to-end to reflect the actual scope of the project (44+ journals, 50,000+ articles, four data sources).
- Fly health-check path moved from `/health` to `/health/ready` — readiness is the right semantics for "should this machine receive traffic."

### Removed (April 2026)

- Duplicate `.github/workflows/deploy.yml` (`fly-deploy.yml` is the surviving deploy workflow). Both fired on every push to main and were deduplicated only by `concurrency: deploy-group`.
