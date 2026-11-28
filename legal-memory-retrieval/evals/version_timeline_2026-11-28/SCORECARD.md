# Version timeline experiment

Read-only score on documents that have more than one stored wording.
The chunk index and Ask the Firm were not changed.

## What the index holds

On the 90 documents with an earlier version, 14887 chunks point at the current version and 0 point at an earlier one.
90 of 90 multi-version documents were recorded on a single calendar day, so a date filter cannot tell the drafts apart. The version number and the stored timestamp can.

Labelled rewritten sections: **68**. Skipped: 21 documents whose sections could not be aligned, 1 with no phrase unique to one version.
Change records per labelled document: median 7.0, max 9.

A split hit means the earlier phrase and the current phrase each appear somewhere in the top 5.
A joint hit means one evidence item contains both phrases. That is what a writer needs in order to say what changed.

## History: what changed

Question names the section.

| Policy | Split hit@5 | Joint hit@5 | Joint MRR |
| --- | ---: | ---: | ---: |
| current_index | 0.0% | 0.0% | 0.000 |
| all_versions | 66.2% | 0.0% | 0.000 |
| timeline | 100.0% | 100.0% | 0.912 |

Question names a phrase shared by both wordings, not the section number.

| Policy | Split hit@5 | Joint hit@5 | Joint MRR |
| --- | ---: | ---: | ---: |
| current_index | 2.9% | 0.0% | 0.000 |
| all_versions | 69.1% | 0.0% | 0.000 |
| timeline | 100.0% | 100.0% | 0.971 |

## Text in force, and the first draft

The text-in-force question should return the current wording. Superseded-at-1 is the share of questions whose top result is the earlier wording.

| Policy | Current wording at 1 | Superseded wording at 1 |
| --- | ---: | ---: |
| current_index | 45.6% | 0.0% |
| all_versions | 32.4% | 16.2% |
| timeline | 45.6% | 0.0% |

| Policy | First-draft wording at 1 | Current wording at 1 |
| --- | ---: | ---: |
| current_index | 0.0% | 64.7% |
| all_versions | 23.5% | 42.6% |
| timeline | 57.4% | 2.9% |

## Router on the frozen 445 questions

The history route is `what changed`, `why did we change`, and `between the first draft and the current`. It is not wired into Ask. This is how often it would fire.

| Type | Questions | History | As-of | Current |
| --- | ---: | ---: | ---: | ---: |
| argument_retrieval | 1 | 0 | 0 | 1 |
| cross_document | 40 | 0 | 0 | 40 |
| exact | 220 | 0 | 0 | 220 |
| graph_reasoning | 15 | 0 | 0 | 15 |
| matter_retrieval | 40 | 0 | 0 | 40 |
| multi_hop | 1 | 0 | 0 | 1 |
| negative | 8 | 0 | 0 | 8 |
| permission | 60 | 0 | 0 | 60 |
| person_expertise | 7 | 0 | 0 | 7 |
| semantic | 7 | 0 | 0 | 7 |
| similar_matter | 6 | 0 | 0 | 6 |
| versioning | 40 | 40 | 0 | 0 |

## Examples

- `DOC-C8CD41E14C` Share subscription agreement — Series C preferred subscription.docx section 6.4 (3 versions, 6 change records). Topic: indemnity cap set out. Timeline joint hit: True. All-versions split hit: False. In-force pollution if every version is searched: True.
- `DOC-1FD2DA4EC7` Indemnity letter — Series C preferred subscription.docx section 1.3 (3 versions, 6 change records). Topic: 300 000 seventy five. Timeline joint hit: True. All-versions split hit: True. In-force pollution if every version is searched: False.
- `DOC-2B4B22401B` Shareholders' agreement — Series C preferred subscription.docx section 5.11 (3 versions, 8 change records). Topic: sentosa merchant bank ltd. Timeline joint hit: True. All-versions split hit: False. In-force pollution if every version is searched: False.

The 445-question retrieval set was not rerun. Its versioning items ask which documents on a matter relate to an indemnity edit, and that recall is a different measurement from the wording of one section.

---

# Addendum: corpus-wide run with Semantica (2026-11-28)

`evals/version_timeline_arms.py`, results in `arms_results.json`. Read-only. The earlier tables rank inside one document's sections. This run ranks across 33,872 version blocks of the 68 labelled documents plus 4,000 single-version distractor blocks. Semantica is the MIT-licensed `semantica` package, read from source (its `gensim` dependency does not build on Python 3.14). Sections become entities, each wording becomes a fact with valid-from and valid-until set to version storage times, and as-of reads use `TemporalGraphQuery.query_at_time`.

Joint hit@5 (one evidence item holds both the earlier and the current wording), 68 sections:

| Question | current_index | all_versions | native timeline | Semantica |
| --- | ---: | ---: | ---: | ---: |
| What changed in section X of "title" | 0.0% | 0.0% | 94.1% | 58.8% |
| What changed about <topic phrase> (no title, no section) | 0.0% | 0.0% | 89.7% | 52.9% |

Superseded wording at rank 1 for a text-in-force question: 0% for timeline and Semantica, 5.9% for all_versions.

What this shows:
- The native timeline's 100% was inflated by single-document ranking. Corpus-wide it is 90-94%. It is still far ahead of searching the current index or every version.
- Semantica scores lower on history because its graph holds every section's wording chain, changed or not, so unchanged sections compete with changed ones. The native records index only sections whose wording changed. A diff step before indexing is the part that matters, and Semantica does not provide it.
- Semantica's valid-time filter does give correct in-force and first-draft sets with no superseded text. That is bookkeeping the native arm gets from version numbers.
- Semantica never ranks. `query_at_time` ignores its query string. It is a time filter in front of our own retrieval.

What this does not show:
- In-force and first-draft scores (9-18% and 1-37% at rank 1) are near a floor for every policy, including the current index. A BM25 ranker cannot pick one section out of 38k blocks from title and section number. These rows measure the ranker, not the policy. Do not use them.
- As-of-version-2 could not be measured. In all 43 three-version documents, version 2's section has no wording that is absent from versions 1 and 3.
- Version times are ingest times a few seconds apart. They are not effective dates. Semantica's and Utopia's valid-time axis needs a real effective date, taken from the document or from the person filing it.

Not run: the LLM fact-extraction arm modelled on Utopia's two-clock fact store. Utopia is Apache-2.0 Rust plus Postgres and is not a library, so only its design is testable here.
