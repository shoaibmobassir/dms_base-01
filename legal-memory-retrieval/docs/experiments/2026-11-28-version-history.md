# Version history in Ask the Firm (2026-11-28)

Decision record. Numbers: `evals/version_timeline_2026-11-28/SCORECARD.md`.

## Question
Ask must know how a document changed over time, not only its current text. Do Semantica (MIT, Python) or Utopia (Apache-2.0, Rust + Postgres) help?

## Findings
- The chunk index holds only current-version chunks (14,887 current, 0 earlier). History questions cannot hit earlier wording.
- Change records (per section, every wording, version, stored time) lifted corpus-wide joint hit@5 on history questions from 0% to 90-94%.
- Semantica's temporal graph gives correct as-of filtering but does not rank, and without a diff step it scored 53-59% on history questions. Not adopted.
- Utopia is an application, not a library. Its useful idea is two clocks: when a fact held, and when we learned it. Adopt only once documents carry real effective dates.
- Live HTTP check (clone of the golden DB, MTR-2026-10000): with the path on, the first-draft clause is quoted and cited as "Section 6.3 · Version 1". With it off, Ask still got the 35% to 50% answer, because the seeded documents narrate their own history. Provenance improves; answer content did not on this corpus.

## Shipped, off by default
`ASK_VERSION_HISTORY=1` turns on `app/km/history.py`. For history and as-of questions it reads stored versions of the documents normal search already returned (access already applied), builds change records, and prepends up to 3 as passages. No schema change, no writes.

## Open
- The corpus narrates its own history, so Ask's accuracy gain cannot show here. A gold set where the only source is the earlier version is needed before turning the flag on by default.
- Version times are ingest times. Capture effective dates before building as-of-date answers.
- Section alignment skipped 21 of 90 multi-version documents.
- Not run: LLM fact-extraction arm (Utopia-style). Wait for effective dates.
