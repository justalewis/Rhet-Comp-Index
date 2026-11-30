# Coverage changes, 2026-06-18 to 2026-11-30

Reference point for the coverage text updated on 2026-11-30, after the first all-journal reference refresh
(`ref_refresh.py`, commit 5f79e1b) ran on the production server.

## Sources

| File | What it is |
|---|---|
| `per_journal.csv`, `corpus_totals.json`, `coverage_snapshot.json` | **Before.** `coverage_report.py` run against production on 2026-06-18 (Fly.io era, commit dca15ae). The last full export. |
| `live-coverage-2026-11-30.json` | **After.** The per-journal table, per-era table, and headline totals parsed from https://pinakes.wacclearinghouse.org/coverage, generated 2026-11-30T14:42Z, after the refresh. |
| `changes-2026-06-18-to-2026-11-30.tsv` | Per journal: articles, articles with reference lists, raw reference edges, and edges resolved to an indexed article, then and now. |

The production database immediately before the refresh is in the server's backup folder
(`C:\Pinakes\backups`, label `before-ref-refresh`). For the journals the refresh changed, the "before" was
zero reference edges: Pinakes had harvested them before their references were deposited.

## Corpus totals

| | 2026-06-18 | 2026-11-30 | Change |
|---|---:|---:|---:|
| Articles | 54,068 | 69,397 | +15,329 |
| Journals | 55 | 71 | +16 |
| Reference edges | 510,552 | 719,120 | +208,568 |
| Edges resolved to the index | 54,425 | 72,205 | +17,780 |
| Articles with reference lists | 14,712 | 22,215 | +7,503 |

## Where the new references came from

| Source | Journals | Reference edges | Resolved to index |
|---|---:|---:|---:|
| Backfills deposited June 2026 (ATD, Double Helix, JoWA, Open Words), already in the June export | 4 | 19,634 now (19,724 in June) | 3,269 |
| Backfills deposited since June (JoWR, Peitho, RHM, WLN, Academic Labor, LLAD, Writing Spaces, RLEE, Academic.Writing, RhetNet) | 10 | +45,046 | +5,505 |
| Journals newly added to Pinakes whose publishers deposit references (QJS, JSLW, Argumentation and Advocacy, Women's Studies in Communication, Written Language & Literacy, Rhetoric, Politics & Culture) | 6 | +156,964 | +11,123 |
| Routine growth in journals already indexed (new issues) | 17 | +11,052 | +2,044 |
| Decreases (corrections and re-harvests: LiCS −4,149, R&PA −186, Reflections −55, smaller) | 7 | −4,404 | −864 |

## Coverage text that changed

Claims in `templates/coverage.html`, `templates/wac.html`, and `docs/journal-coverage.md` as of commit 952ba97,
and what the live numbers show now:

| Journal | Old text | Now (articles with reference lists) |
|---|---|---|
| Journal of Writing Research | "CrossRef-indexed with no reference lists deposited" | 293 of 313 (94%) |
| Peitho | "CrossRef-indexed with no reference lists" | 454 of 554 (82%) |
| Rhetoric of Health and Medicine | "CrossRef-indexed but deposits no reference lists" | 178 of 202 (88%) |
| WLN | "Pinakes doesn't yet index its current run" | 1,804 articles indexed; 607 with reference lists (34%) |
| Academic Labor | "DOIs and no reference lists" | 66 of 81 (81%) |
| Language and Learning Across the Disciplines | "DOIs and no reference lists" | 92 of 131 (70%) |
| Academic.Writing | "DOIs and no reference lists" | 24 of 76 (32%) |
| RhetNet | "32 records and no reference lists" | 3 of 32 |
| WAC Clearinghouse (press page) | "deposits almost no reference lists" | most of its journals now have them |

Still accurate and unchanged: The WAC Journal, Journal of Basic Writing, and Prompt have no reference lists on
CrossRef (checked 2026-11-30; their backfills are prepared but not yet deposited).
