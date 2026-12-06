# Plan 46: Ask the Firm inside the Assistant

Branch `p46/ask-in-assistant`, cut from `precentis/mvp-v1` (02191d15). Owner request, 29 Nov 2026: one screen with a
Search / Assistant toggle; Search behaves like Ask the Firm, keeps conversation memory and supports follow-ups.
Local only: production is stopped by the owner.

## Decisions

| Question | Decision |
| --- | --- |
| One mode per conversation or per message | Per message, in one conversation. The composer remembers the last choice (default Search). A reopened conversation takes the mode of its last question. |
| Anything handed over with documents, a page, a skill or a matter | Opens in Assistant, so attachments are never dropped by a search. |
| Where a search answer is kept | On the conversation message (`search_result` event), not in `ask_answers`. A later identical question cannot rewrite history, and clearing Ask's recent questions does not empty conversations. |
| Access | Checked on every read (screen, conversation download, save-as-prompt, model history) with Ask's own two checks. An unavailable source (walled or archived) withholds the answer, sources and suggestions; restored access shows them again. The personal-data export holds the stored rows, as it does for every conversation. |
| Follow-ups | Rewritten into a stand-alone question by the writer model (6 s limit). A rewrite that adds a name or number absent from the conversation is refused; a plain fallback is used. First questions are never rewritten, so first-turn Ask behaviour is unchanged. The searched wording is shown above the answer. |
| Scope across turns | A scope the member chose always wins. Otherwise a follow-up about the same single matter stays on it. |
| Suggested follow-ups | Up to three, requested after the answer is on screen, filtered by the same no-new-names rule, none under an abstention. |
| Assistant after Search | Plans and searches with the rewritten question; cited documents carry over. |
| Navigation | One "Assistant" entry when both features are on. `/ask` and `/ask/<id>` still work for old links; "Ask" links across the product open Search. With the Assistant off, nothing changes. |

## Ask fixes found on the way

- "Who led X, and what have we advised?" gathered no document passages, so the answer said there was no advice.
- "Upcoming" / "next deadline": the writer did not know today's date and could pick past or later dates.

## 6 Dec 2026: "why can't it find simple things" (owner screenshots, local :5261 and :5278)

Root cause of most failures: the local database copies (`askmerge_dev`, `legal_memory_p48`, both from
`legal_memory_golden`) had row security on `matters`, `documents`, `chunks`, `permissions` but no policies. The async
pool (firm-wide search) honoured `-c role=precentis_app` and read 0 rows; the sync pool replaced the URL's `options`
with the time zone and ran as the owner, so one-matter questions still worked and hid the fault. Every firm-wide
question ended "No matching matter", and the Assistant searched for 95-140 s before saying the register did not exist.
Fixed locally by copying the 173 policies from the CI base database; production is migrated normally (not verifiable
while stopped). 16-question probe: 5 answered before, 13 after the repair, 15 after the code fixes below.

Code fixes: sync pool keeps the URL's options (`session_options`); startup logs an error when the request login reads
no row of a searched table; a file name or `DOC-…` id followed by a request is answered from that file (all copies
listed when it is filed on several matters; "open the side letter register excel" finds it by title words); greetings
and thanks get a reply instead of a search; "how many matters are open" counts the matter records; "list all documents
on X" lists the matter's files from its records (14 of 14, was 2); the headline de-duplication no longer cuts a
sentence at "No." / "Inc." nor drops a whole paragraph that goes on past the headline; an empty result says so in words.
Tests: `tests/test_ask_everyday_questions.py` (43).

Still open from that probe: Hindi questions (plan 47 is on mvp-v1, not this branch); comparing two matters' minutes
finds only one; a question about a matter the member cannot open is answered from a similar one they can (it is
labelled, but should say so); the Assistant keeps "Let me read…" in its answer and opens one copy of a duplicated
file without saying there are others; every row of the Aster spreadsheets is stored 11 times (data, source not found);
the team role shows the member's system role ("Firm administrator").

## Open

- The Assistant's source check accepts quoted document text only, so it removes matter-record facts (team lead,
  recorded deadlines), with or without a prior search. Same in an Assistant-only conversation.
- The old `/ask` page stays reachable by URL; retire it once the release browser run (`ask-release-judgment.spec.ts`)
  is moved to Search mode.
- The judgment benchmarks were not rerun: their database was removed in the 28 Nov cleanup. First questions go through
  the pipeline unchanged except the two fixes above.
- Search mode was tried on the Aster demo firm only.
