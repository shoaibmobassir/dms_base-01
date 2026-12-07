# Beating Everlaw: the scorecard

Goal set on 24 November 2026: beat Everlaw on every parameter where the two products overlap and the result can be measured. The source is the competitor dossier `Precentis_competetors/Precentis_Competitor_02_Everlaw.docx`.

## What Everlaw has published

- **No accuracy figure for Deep Dive Q&A.** Deep Dive is the feature closest to Ask the Firm. The dossier says the same: "No comparative accuracy or speed claim is supported."
- **Coding Suggestions** (relevance tagging in document review): precision 0.67 and recall 0.89 across four datasets, at the "yes" and "soft yes" cutoff. A customer study measured with Right Discovery reported 0.63 precision and 0.85 recall. These are vendor-reported numbers, not independent results.
- Security attestations (SOC 2 Type II, ISO, FedRAMP), per-user MCP permissions, and a published AI governance framework.

### How Everlaw gets its numbers (read 25 November)

- **98.2% recall** (Dinsmore & Shohl, March 2026) came from classifying about 26,000 contracts as needing a cyber-incident notice or not. Search first removed about 20,000 drafts and duplicates. Coding Suggestions reached about 92% recall on the first pass, and two more passes added just over one point. A Predictive Coding model trained on that output reached 98.2% after attorney validation sampling. Neither the sample size nor the confidence level is stated, and no precision figure is given. This is relevance review, not question answering.
- **"36% more effective":** Coding Suggestions' recall of 0.82 against first-level reviewers' 0.60 on one dataset (Coding Suggestions blog summary).
- **Deep Dive** has no published accuracy figure. Its stated design:
  - a vector database of document embeddings;
  - reasoning models that break compound, comparative or open-ended questions into "focused research paths" searched in parallel or in sequence, then consolidate the findings;
  - answers grounded in full text, with citations to "specific, immediately verifiable passages";
  - a refusal when the documents don't hold the answer.

  The largest tested database held 10 million documents (average 166,000); the product page says "terabytes of data with zero query limits". The source of the homepage claim "400x RAG capacity… tens of millions of documents" was not found. The help center refuses automated reading (HTTP 403).
- Sources: everlaw.com/product/everlaw-ai/deep-dive/, everlaw.com/blog/everlaw-ai/deep-dive-general-availability/, everlaw.com/blog/ai-and-law/introducing-deep-dive/, everlaw.com/product/everlaw-ai-assistant/framework/, everlaw.com/resources/success-stories/dinsmore-recall-contract-review-case-study/, everlaw.com/product/everlaw-ai/coding-suggestions/.

What follows for Precentis:
- Beating "Everlaw accuracy" means E8 (relevance precision and recall on a labeled set, with a stated validation method, which Everlaw does not give) plus a scale test with a fixed latency target.
- Question decomposition is the only retrieval technique Everlaw documents that Ask lacks. It is a candidate for the retrieval misses below.

Out of scope by decision: eDiscovery modules (legal holds, Bates productions, TAR, Storybuilder). The dossier ranks them P2 or outside the core product.

## Parameters

| # | Parameter | Everlaw bar | How Precentis is measured | Status 24 Nov |
| --- | --- | --- | --- | --- |
| E1 | Grounded answers over firm documents | No published number. Proxy: the strongest general agent | Frozen judgment set, paired 69: exact quote on the labeled page, blind four-axis pass, attribution; Ask must be ≥ Codex and Claude Code | Behind: 44/69, 32/69, 57/69 against Codex 63, 62, 69 |
| E2 | Writer receives the deciding passage | — | Deciding-passage writer context on the frozen 90 | 80/90 on the uncommitted guarded path (navigation off, 24 Nov); 70/90 on the 23 Nov board |
| E3 | Executed values and quotes | No published number | Aster first pass | 179–181/181 |
| E4 | Permission-scoped retrieval, including MCP | "Existing permissions apply" | Access suite plus MCP negative tests: denied documents absent from UI, search, Ask, agents and MCP | Ask 41/41 with 0 exposures; MCP negative path not yet in this board |
| E5 | Source and version provenance | Document/page references | Every cited claim opens the exact authorized source and current version; check on the 90 plus Harbour | Not yet in this board |
| E6 | Finding the right document | Advanced filters and search | Harbour top five, exact, purpose and relationship navigation | Top five 317/322; purpose first 38–39/40 |
| E7 | Clean abstention | — | Absent and holdout absence suites | 10/10 and 20/20 |
| E8 | Relevance tagging | P 0.67 / R 0.89 (vendor-reported) | New: classify a labeled document set against a written review protocol; report precision and recall at one fixed cutoff | Not built; needs a licensed labeled set |

A parameter counts as beaten only with first-pass numbers on a frozen set. Gold-passage or oracle diagnostics carry no credit.

## Order of work

1. E1/E2: run the writer on the guarded deciding path, then score quotes and blind-judge with the same packets and judge as the 23 November table. Run directory: `/tmp/ask-writer-round`.

   On 24 November the guarded path in this worktree measured 80/90 writer context with the trial's matcher: navigation off, deciding passages on, 10/11 separate opinions. It gained all ten cases the 23 November board missed and lost none. Its holding-language reserve already does what the trial's stacked band did. A separate in-app band, which reranks the whole opinion, scored 76/90 and was dropped. The trial's 80/90 counted passages that had no title or matter header. With real headers, four gold passages fell 0–2 places past the 16,000-character cut.
   **First-pass writer round, 24–25 November** (`/tmp/ask-writer-round`; navigation and deciding passages on; Azure writer DeepSeek-V4-Flash, verifier DeepSeek-V4-Pro). Writer context was 80/90 (13/15 independent, 67/75 bulk). Exact quote on the labeled page, all 90:

   | System | Independent | Bulk | Total |
   | --- | ---: | ---: | ---: |
   | Ask current | 7/15 | 48/75 | 55/90 (53 on 23 Nov) |
   | Ask quote-backed claims | 7/15 | 54/75 | 61/90 (59 on 23 Nov) |
   | Codex | 14/15 | 66/75 | 80/90 |
   | Claude Code | 10/15 | 60/75 | 70/90 |

   With the passage in context for 80 cases, the loss is now at the verify and select step. Quote-backed claims withheld 15 of those 80 as unverified and cited the wrong page on 5. The current path picked a wrong excerpt on 17 and withheld 8. A fallback to the verified deciding excerpt when quote-backed withholds composes to 71/90 offline. That number is a diagnostic only.

   **`quote-backed-with-excerpt`, first pass:** 67/90 exact quotes on the labeled page (6/15 independent, 61/75 bulk). On the paired 69 it scored 49 against Codex 63 and Claude Code 56; Ask's earlier figure was 44. On bulk it is ahead of Claude Code (61 vs 60), and its quotes contain the labeled wording more often than either peer (51, against Codex 48 and Claude 46). The 23 misses on the 90:
   - 9 had no gold passage in writer context (retrieval).
   - 11 cited the right document but the wrong page or sentence (selection): 7 answered and 4 excerpt fallbacks.
   - 3 were withheld.

   Matching Codex (80) needs about 13 more, so both retrieval and selection have to move. Blind four-axis judging of this round is waiting on a working `codex` CLI.

   A first attempt was voided: the runner's `source <(...)` loads nothing under macOS bash 3.2, so no writer keys were set and every answer was withheld before the writer ran. That run is kept in `/tmp/ask-writer-round/void-no-keys`.

   **Miss analysis, 25 November.** Every cited page matches the PDF page that holds the quote, so the misses are not page-metadata errors. Three "misses" quote the labeled wording itself from a page the label does not list (KR-01 p.81, KR-05 p.139, JH-10-5 p.27). They count under "labeled wording in quote" (Ask 56/90, Codex 59, Claude Code 54) but not under the strict page metric, and the labels are left frozen.

   For every retrieval miss the gold chunk was in the candidate pool of 60–96 opinion passages. The MiniLM cross-encoder ranked it 10th to 77th, and only 12–16 passages fit the 16,000-character writer budget. Two changes followed:

   | Change | Writer context /90 | Gained | Lost |
   | --- | ---: | --- | --- |
   | Baseline guarded path | 80 | — | — |
   | Closing passage of each requested opinion pinned for disposition questions; disposition wording widened (result, relief, grant, declaration, set aside…) | 83 | FB-01, JH-02-1, JH-07-1 | none |
   | Plus model passage selection (`ASK_PASSAGE_SELECT_ENABLED`): the writer model reads 700-character previews of every candidate and puts up to 8 first | 87 | JH-01-2, JH-02-4, JH-03-3, JH-14-2 | none |

   Measured with navigation off, using the trial's matcher; separate opinions stayed 10/11. Seven selection calls failed on transport (connection 4, timeout 2, HTTP 1) and fell back to the ranked order, so one retry was added. Still missing: FB-03, JH-02-5 (Lord Burrows' dissent) and JH-13-2 (a 317-page judgment). First-pass writer rounds: `/tmp/ask-writer-round2` (closing passage only) and `/tmp/ask-writer-round3` (plus selection).

   **First-pass rounds, `quote-backed-with-excerpt`, navigation and deciding passages on:**

   | Round | Writer context | Exact quote /90 | Labeled wording in quote /90 | Paired exact /69 |
   | --- | ---: | ---: | ---: | ---: |
   | 1 · baseline guarded path | 80 | 67 | 56 | 49 |
   | 2 · closing passage pinned | 83 | 64 | 53 | 49 |
   | 3 · plus model passage selection | 86 | **73** | 58 | **57** |
   | Codex | — | 80 | 59 | 63 |
   | Claude Code | — | 70 | 54 | 56 |

   Round 3 passes Claude Code on exact quotes, both on all 90 and on the paired 69. Codex still leads.

   Rounds 1 and 2 show how much writer runs vary. Seven of the ten cases round 2 lost had identical passages in both runs, so writer or verifier variance alone moved about ±7 cases. Treat a single round as noisy, and repeat a run before a release claim.

   **Blind four-axis judge, 26 November.** Kimi K3.1 Pro (NVIDIA API) was the judge, because `codex` was unavailable. It differs from the DeepSeek writer and verifier. The prompt is the 23 November rubric, but the packet is passed in the message instead of read from a file. Four anonymized candidates per question, aliases shuffled, all 90 judged in 18 batches (`/tmp/ask-writer-round3/judge-kimi`, script `judge_kimi.py`). Scores are not comparable with the Codex-judged 23 November table, only across the four systems here:

   | System | All four axes /90 | Paired 69 | Correct | Complete | Attribution | Citation supports |
   | --- | ---: | ---: | ---: | ---: | ---: | ---: |
   | Ask round 3 (selection on) | **73** | **57** | 80 | 75 | 85 | 79 |
   | Ask round 1 baseline | 70 | 51 | 79 | 73 | 86 | 76 |
   | Claude Code | 66 | 49 | 77 | 90 | 88 | 72 |
   | Codex | 89 | 68 | 89 | 90 | 90 | 90 |

   Ask beats Claude Code. It trails Codex by 16 answers (11 on the paired 69). The 17 Ask failures all passed for Codex: 6 were withheld as unverified, 7 returned only the verified excerpt (judged insufficient on its own) and 4 gave a wrong answer. Completeness and citation support are the weak axes, not attribution. So the next lever is converting withheld and excerpt-only answers into verified answers, not retrieval, which is now at 86/90.

   Single judge, single writer run: a second judge model and a repeat run would be needed before any release claim.

2. Close the remaining E1 gaps: attribution (57 vs 69) and blind completeness.
3. E4 and E5: add MCP denied-access and version-provenance checks to the beat board.
4. E8: choose and license-audit a labeled relevance set, then build the classification run.
