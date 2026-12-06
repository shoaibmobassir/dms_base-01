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

Second pass, after merging mvp-v1 (9219a6a3: plan 47 languages, plan 48 MatterOps and redesign):
- Hindi questions answer (plan 47's English pivot came with the merge).
- "Compare X and Y" puts every matter it names in scope (was the best match only, then "no Y minutes").
- Team lines tell the writer the matter role and the firm position apart ("Firm administrator" was read as the role
  on the matter); both writers are told not to infer he/she from a name.
- The Assistant is told which document a pasted file name is (ids and matter codes only: titles are upload text) and
  to say when the same title is filed on several matters.
- Azure's filter labelled a spreadsheet turn 'Jailbreak' on DeepSeek-V4-Flash (the owner's 8 s failures on :5278):
  a filtered turn is retried once on the other approved model.
- DeepSeek-V4-Flash often returns an empty reply, or only the citation list (3 of 5 short notes): the turn asks the
  other model once, and says "No answer was produced" rather than saving a blank.
- After a Search answer, the Assistant's source check gets the documents that answer cited, and the model is told to
  re-cite repeated facts: a two-line note lost both lines as "unsupported" before; 5 of 5 notes now kept.
- A follow-up that stays on the same matter keeps that matter even when its wording needs no change.
- Short notes are written in the reply; Word files are for documents.

Found, not fixed here:
- The agent context API (`app/context/search.py`) is slow under the request login (20-40 s per call in tests): its
  text and vector filters cannot use their indexes through row security. Ask had the same fix on 28 Nov (rank
  passages first, join documents after); the context API needs it too. Already true in CI and production.
- A question about a matter the member cannot open is answered from a similar one they can (labelled with its
  matter). Saying "you cannot open that one" would reveal that it exists, so the wording is left as is.
- Every row of the Aster spreadsheets is stored 11 times: the uploaded demo files hold the rows 11 times (48 rows for
  4 investors); the reader is right and real sheets may repeat rows, so nothing is merged.
- The source check once let "three investors, INR 3.0 bn" through (it is four and 3.5 bn); totals worked out by the
  model are not checked against the rows.
- Another session's uncommitted change in the matter-ops worktree answers a pasted file name in the Assistant with
  the raw file text and skips the model; reconcile with this branch before either lands.

## Open

- The Assistant's source check accepts quoted document text only, so it removes matter-record facts (team lead,
  recorded deadlines), with or without a prior search. Same in an Assistant-only conversation.
- The old `/ask` page stays reachable by URL; retire it once the release browser run (`ask-release-judgment.spec.ts`)
  is moved to Search mode.
- The judgment benchmarks were not rerun: their database was removed in the 28 Nov cleanup. First questions go through
  the pipeline unchanged except the two fixes above.
- Search mode was tried on the Aster demo firm only.
