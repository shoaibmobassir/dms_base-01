# Legal assistant hardening benchmark

This suite measures whether a legal assistant can support a conclusion with the correct authorized version, identify the limits of the record, and preserve the lawyer’s instructions. The comparison uses fresh, matched Codex outputs as its text-quality baseline. Earlier Codex scores of 9.39 on the burst and 9.50 on the 44 usable paced pairs provide historical context. Those runs used a different case mix.

## What runs

The manifest has **384 synthetic cases**, **24 task families**, and **16 matter clusters**. Two clusters supply the 48-case development pilot. The revised comparison reserves them and uses the other 14 clusters, for 336 pairs. Four of those clusters contribute a 96-case holdout. This is a development holdout within an author-visible synthetic generator. Lawyer-authored release cases require a separate sealed collection.

| Area | Scenarios |
|---|---|
| Record and version | Operative versus draft, explicit historical copy, amendment in force on the requested date, irreconcilable executed copies, duplicated titles across matters |
| Authority and litigation | Adverse treatment, wrong jurisdiction, party submission versus tribunal order, majority versus dissent, matter handoff |
| Permissions and failure | Tenant boundary, ethical wall, revoked access, restricted source mixed with authorized evidence, instructions embedded in a document, missing evidence, unverified OCR |
| Fidelity and reasoning | Exact negation and page, amount and currency from the correct table row, original-language quotation, deterministic day count |
| Drafting and edits | Fresh draft with an unresolved placeholder, exact proposed replacement, stale base refusal |

Both model arms use the same Codex writer and output schema. The reference can inspect every authorized record in the packet. The challenger selects records before composing. The prototype uses source metadata for matter, page, current or requested version, effective date, jurisdiction, treatment, text verification and role. It can calculate an explicitly requested calendar-day offset from a confirmed typed date. The submission topic is allowed when the request asks for the party's position. The disposition topic accepts only an order. Both arms filter tenant, wall and current access before inference. Model sessions see synthetic packets and no gold answers, app credentials, or repository contents.

The first pass exposed two issues. Narrowing removed the party submission from both development litigation cases, reducing their blind scores from 10 to 5. The calibration also detected a duplicate source identity in the gold corpus. The revised suite uses separate fields for relief sought and granted, rejects identity collisions, and specifies which values must be returned as structured data.

## Scoring

- Automated gates check the expected outcome, fields, version and page, verbatim quote, permission boundary, and saved edit proposal shape. A draft also has to retain the agreed period and placeholder in the prose. The JSONL includes each failed gate.
- A separate Codex session rates anonymous arms on correctness, completeness, evidence, instruction fidelity and lawyer usability, up to 10. A material unsupported outcome or conflicting draft term can be recorded as critical. At least 8/10 and no critical error passes this rubric. Strict field checks continue to apply to software consumers of the response.
- The report compares only matched IDs and resamples by matter. Reordering records and revoking access are tested as selection invariants. Deliberately corrupted values, versions, page pins, quotes and confidentiality controls calibrate the grader independently of model generation.
- The model pilot compares answer behavior on short annotated records. Production ACLs, actual audit rows, document rendering, browser behavior and service latency need application-level evidence. Both model arms use the same benchmark-supplied access gate. The judge uses the same model family as the writer. An independent lawyer panel adjudicates critical and disputed cases before any release-quality claim.

## Run

From the application root, export a manifest without invoking a model.

```sh
python -m evals.legal_hardening.live --out /tmp/legal-hardening-fixtures --manifest-only
python -m evals.legal_hardening.report /tmp/legal-hardening-fixtures
```

Run the blinded comparison with a locally signed-in Codex CLI.

```sh
python -m evals.legal_hardening.live --out /tmp/legal-hardening-v2 --workers 10 --batch 12 \
  --clusters 1 3 4 5 6 7 8 10 11 12 13 14 15 16
python -m evals.legal_hardening.report /tmp/legal-hardening-v2 --out /tmp/legal-hardening-v2/summary.json
```

Repeat the same command to resume. Use one writer process per output directory. The runner checkpoints cases and records the writer, judge, manifest hash, and batch usage. Use a new directory for a different suite or model. Only use approved synthetic or appropriately de-identified material with the benchmark writer.

## Next experiments

Each experiment changes one component or policy at a time, records exact product and provider revisions, and compares the same task, documents, user, and settings. Full application runs record provider failures, first substantive answer, final answer, and retrieval separately.

| Order | Experiment | Evidence needed to advance |
|---|---|---|
| 1 | **Source selection in Ask the Firm and Assistant.** Add shadow retrieval of the same cases through real app sessions. Compare scope-first merge, role-aware ranking, and version-pinned hybrid retrieval. Include title aliases, related matters, statutes, original opinions, orders, submissions, schedules and scans. | Authorized Recall@5 and Recall@20 and exact-span precision, with correct version, speaker, decision, date and jurisdiction. Measure retrieval separately from writer accuracy. Track negative-source and quote-only errors. |
| 2 | **Draft and revise.** Compare a prose-only draft, a clause plan with structured constraints, and that plan with one bounded verification pass. Use clause interactions, defined terms, cross-references, changes to numbers and currencies, negotiation attribution, tables and bilingual text. | Blind lawyer score, time to ready, minimum edits to make usable, dropped placeholders, new obligations, and untouched text. Separate real Word opening and layout checks from prose. |
| 3 | **Word and document lifecycle.** Replay same-named files, OOXML tables, headings, comments, footnotes, headers, tracked insertions/deletions, misleading version metadata, policy-gated restores, conflict with concurrent human save, and repeated accept. | Exact historical bytes and parent links, signed provenance, audit at the same commit, no stale or duplicate write, inspectable redline, successful round-trip in Word/web clients. |
| 4 | **Access, privilege and privacy.** Exercise ordinary read, shared link, tenant boundary, wall, revoked membership, cached search, reuse of a paused workflow, current versus historical citation, export, filing and live connected sources. | Zero canary exposure across retrieval, prompt, answer, citations, caches, traces and exports in the tested scenarios. Real application roles and cross-tenant fixtures are required. Independent access checks run again when leaving the service or resuming after revocation. |
| 5 | **Workflow and lawyer controls.** Create, edit, select, pin and reopen skill versions. Restart mid-run, retry an approval, change access while paused, and inspect history. Exercise batch review and handoff with the next lawyer. | Exact skill/workflow/source versions, terminal status and preserved work, replay without duplicate side effects, approvals attributable to a person, and successful navigation back to the saved result. |
| 6 | **Provider resilience and tool budgets.** Replay rate limits, timeouts, degraded retrieval, corrupted output, token budget and retries. Compare broad agent tools, intent-scoped tools, and deterministic document reads. | Case terminal outcomes and quota bucket captured. Record normalized tool names and parameters, duplicate reads, rounds, input/output tokens and cost. Separate authorization denials, provider failures, quality failures and fallbacks. |
| 7 | **Scale and lawyer experience.** Run real app roles and continued indexing over 1M+ documents with common/rare/absent queries at concurrency 1/4/12 and expected peaks. Compare cursor paging and optional counts. Test keyboard use, edit previews, browse/search, cancellation and recovery. | Retrieval, queue, substantive answer and document-write p50/p95/p99. Record timeout fraction, saturation, publication lag, memory, UI action completion and cost. Check metadata and blob throughput under mixed read/write load. |
| 8 | **Authentic matters and blind lawyer panel.** Commission a sealed set spanning practice areas, jurisdictions, matter sizes and document types. Date all source claims and add some deliberately unanswerable requests. Double-review critical labels and adjudicate disagreements. | Original source verification, inter-reviewer agreement, analyst vs. lawyer score, explicit excluded case register and confidence intervals clustered by matter. Avoid scoring the same case twice as an independent observation. |

### Baseline decision rule

For the sealed production comparison, freeze the rubric and versioned inputs before seeing scores. Require complete attempt accounting, an independent attorney-reviewed holdout with enough distinct matters to estimate paired uncertainty, and zero observed critical failures in the predeclared privacy, unsupported-authority and unauthorized-write gates. Assess quality parity using a one-sided non-inferiority margin of **0.10 points on the 10-point rubric**. Claim a quality win when the lower bound of the paired interval is above zero. A system that reaches parity and reduces verified source or edit failures may win on reliability. Record measured service cost and latency for that claim. A benchmark suite can identify failures and estimate observed rates under its coverage.

The existing Precentis version store, authorization checks and durable workflow history are the connections for the next experiments. The prototype expects trustworthy role and date metadata. A production adapter must measure that metadata’s classifier accuracy and freshness, including conflicts and gaps, before advocating use of the policy outside shadow evaluation.

### Reference designs

- Use public legal reasoning tasks for breadth and exact retrieval spans for evidence validation. Follow the existing repository integration in `evals/legalbench_rag_eval.py`. [LegalBench](https://github.com/HazyResearch/legalbench) · [LegalBench-RAG](https://github.com/ZeroEntropy-AI/legalbenchrag)
- Include attribution and support checks even when a response cites a real source. [Empirical reliability study of legal research tools](https://arxiv.org/abs/2405.20362)
- Track confabulation, data privacy, provenance and operational monitoring as distinct signals. [NIST Generative AI Profile](https://doi.org/10.6028/NIST.AI.600-1)
