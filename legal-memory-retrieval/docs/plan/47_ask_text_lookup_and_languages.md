# Plan 47: Ask the Firm — pasted text, unanswered questions, and other languages

Branch `p47/ask-search-multilingual` (worktree `.claude/worktrees/ask-multilingual`), from the deployed commit
`02191d15`. Another session is changing `app/km/answer.py` on `p46/ask-in-assistant` (conversation follow-ups):
merge that first or second, the hunks are separate.

## 1. The reported bug

A user pasted a forum heading ("BEFORE THE CHANDIGARH STATE CONSUMER DISPUTES REDRESSAL COMMISSION, AT
CHANDIGARH"). Search listed 50+ documents; Ask said "No matching matter".

An earlier diagnosis said Ask never searches documents. That is not what the code does: with no matter resolved, Ask
runs the hybrid retrieval over all passages (`_unscoped_passages`). The real causes:

1. The input is not a question. Ask always treats it as one: it tries to settle on one matter, then asks the writer
   to answer. The writer correctly finds nothing to answer.
2. When Ask abstains, `clean_abstention` removes every record, so documents containing the words are never shown.
3. Reproduced on a local clone (no profile vectors for the firm): the same input resolved to a 1,400-document
   catch-all matter and returned a confident answer about an unrelated application. Same cause, worse outcome.

Fix:

- **Text lookup** (`app/km/text_matches.py`): an input that reads as pasted text (heading, quotation, or 8+ words that
  are not a question) and is found in documents returns those documents with snippets. No model call. A heading or
  quotation needs all its words; other long sentences need an exact phrase. Matter titles are excluded.
- **Unanswered questions** list the documents containing the question's content words (all words required), labelled
  as matches, never as citations. Same matter, document and firm access rules; re-checked when a saved answer is
  reopened.

## 2. Other languages (India and the Middle East)

Target: Hindi, Hinglish, Arabic, Urdu first; the same path serves other languages the model knows.

What the code does with a non-English question (read before measuring; the Log corrects how much it matters):

| Part | Effect on a non-English question |
|---|---|
| keyword query (`chunk_or_tsquery`, `[A-Za-z0-9]` only) | no keyword channel |
| matter resolver (`_stems`, `[a-z0-9]`) | no matter candidates |
| intent, holding and docket rules (English regex) | never fire |
| source check (`grounding/verify.py` ranks evidence by Latin word overlap) | a non-English sentence is matched to evidence only through its figures and Latin names |

Architectures considered:

- **A. Multilingual end to end** (search with the original vector, let the writer answer in the language). Needs a new
  matcher in the resolver, keyword search, intent rules and the checker. Rewrites the quality-critical parts.
- **B. English pivot** (chosen): translate the question to English, run the existing pipeline unchanged, translate the
  checked answer back. One new module, two extra model calls, English behaviour untouched.
- **C. B plus original-language retrieval** for documents written in Hindi or Arabic. Later phase: needed when a
  client's files are mostly not English.

Guards: figures and record ids must survive into English, otherwise the question is searched as typed; the translated
answer must keep every citation marker, record id and figure, otherwise the English answer is shown with a notice.
Quotations are never translated. The English answer stays available ("Show English"). The English draft is not
streamed. Flag `ASK_LANGUAGES_ENABLED` (default on).

## 3. Phases

- [x] P1 Text lookup and matches for unanswered questions, UI list.
- [x] P2 Language module, pipeline wiring, UI notice, English toggle, right-to-left text.
- [x] P3 Benchmark off/on over live models (`evals/ask_languages_eval.py`, 16 questions × 5 languages).
- [x] P4 Browser check over HTTP (heading, Arabic, Hindi, Hinglish; English toggle; no-record reply).
- [ ] P5 Not started: Search page and command palette in other languages; documents written in Hindi/Arabic
      (`hindi`/`arabic` text search configs, OCR languages, original-language vector query); Assistant system prompt
      for language; interface labels in Hindi/Arabic; human review of translation quality by a Hindi and an Arabic
      reading lawyer.

## 4. Decisions for the owner

- Default of `ASK_LANGUAGES_ENABLED` in production.
- Which languages to promise to clients: only those a lawyer has reviewed.

## Log

### 2026-11-29

**First benchmark run discarded.** It reused `evals/aster_rowe_gold.jsonl`, which describes an older Aster Rowe seed:
even English found the supporting document 0/14 times. Check gold facts against the database before a run.

**Second run**, gold facts verified in documents of a clone of `legal_memory_golden` (Aster Rowe, Cohere embeddings
for the 17 benchmark matters only), one run per arm, 80 questions each:

| | evidence | correct | refused when it should | answered in the asker's language | p50 / p95 |
|---|---|---|---|---|---|
| step off | 69/70 | 67/70 | 9/10 | 43/67 | 10.5 / 15.2 s |
| step on | 70/70 | 69/70 | 10/10 | 66/69 | 14.7 / 27.6 s |

Walled figure leaked: 0 in both arms.

Reading:
- **Correction:** the current system already answers these questions correctly most of the time (Cohere vectors and a
  multilingual writer). The earlier statement that the source check would withhold non-English answers was wrong.
- The measured gain is the answer's language (non-English: 29/53 off, 52/55 on, English rows excluded). Differences
  in correctness are within the noise of one run.
- Cost: two model calls, about 1.8 s + 2.3 s per non-English question. English is unchanged.
- The 3 "not in language" rows in the on arm: one translation rejected by the guard (Urdu wrote "1 May" as a word;
  fixed afterwards with a date rule and a retry that names the lost figure), two Hindi/Urdu answers that are
  translated but mostly Latin names and ids by character count.

Translation checks during the work: known client and matter names (only those the member can open) raised company-name
spelling from 57/60 to 60/60; Hinglish answers first came back in English (now refused); Arabizi digits were read as
figures (fixed); Devanagari questions full of English terms were labelled Hinglish (script now decided from the
characters). 0 of 1,626 English evaluation questions would call the translator.

Tests: 61 new, pass. Ask-related suites give the same results as `02191d15` on a CI-seeded database (210 passed; the
same 9 failures and 11 errors on both). App type check passes; the editor type check and full Vite build need the
`vendor/genoffice` submodule, absent in this worktree. Playwright suites not run.

Known limits:
- The matches list needs every content word in one passage (as Search does), so long natural questions often list
  nothing.
- Not measured: documents written in Hindi or Arabic; translation quality by a human reader; languages other than the
  four; real client files in other languages.
- One React "setState during render" console error appeared once on an Arabic page and not in four repeat runs.
