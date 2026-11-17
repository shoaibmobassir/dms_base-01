# Precentis Assistant MVP1

Build on the existing FastAPI Assistant, PostgreSQL document history and GenOffice/OXML editing. Keep the firm, access checks and source version in the same path from a lawyer's prompt to an answer, proposed edit or artifact. Use a bounded Assistant for conversational work, declarative workflows for repeatable work, and deterministic code for writes and verification that can be expressed exactly.

## Architecture in the branch

```mermaid
flowchart LR
    A["Workbench or Word pane"] --> B["FastAPI session and turn plan"]
    B --> C["Authorized matter, workspace or attachments"]
    B --> D["Versioned skill and optional firm playbook"]
    C --> E["Firm retrieval and version-pinned document reads"]
    D --> F["Bounded Assistant tool loop"]
    E --> F
    F --> G["Grounded answer, DOCX or edit cards"]
    G --> H["Lawyer review and explicit acceptance"]
    H --> I["Version check, unique anchor and immutable version"]
    A --> J["Workflow catalog and validated inputs"]
    J --> K["Retrieve, analyze and compose"]
    E --> K
    K --> L["Postgres run and step checkpoints"]
    F --> M["Request ID, timings and audit"]
    I --> M
    L --> M
```

| Layer | Existing release | MVP1 decision |
| --- | --- | --- |
| UI | React Workbench, Word pane, GenOffice, existing edit cards and History | Keep editor and review actions. Add run and history UI beside the Workbench Assistant. Word saves confirm the current head for a deliberate stale-copy upload |
| Draft and review | Tool-driven Assistant, reusable firm playbooks, Word export | Four built-in versioned `SKILL.md` procedures loaded by task. Chosen firm playbooks still provide approved positions. Draft instructions distinguish material terms and unresolved facts from example language |
| Source policy | Session owner, firm and matter ACL, workspace and query planning | Limit attachment-only turns at dispatch and in the tool list. Carry document ID and exact version through reads and edit proposals. Refuse unavailable or archived sources |
| Retrieval | Hybrid search over firm records and scoped passages, cached reads and authority tools | Use indexed exact-phrase lookup before lexical fallback. The matched ablation recovered six missed targets for 2.21 ms at p95. Keep semantic comparisons, reranker and query expansion as separate experiments |
| Edit and update | Tracked comparison, clean immutable versions, download stamps, version history | Verify file identity at write time, check expected head under the version lock and reject ambiguous anchors. Allow progress across prior acceptances from the same turn when the anchor still resolves |
| Workflow | Static YAML with a process-local run map | Persist definition digest, inputs, member/firm, result and stage checkpoints in PostgreSQL. Resolve review targets by ID or unique visible title. Recheck source access before showing stored results |
| Models | Existing provider gateway and approved model catalogue | Use the existing approved writer for the comparison. Durable workflow runs use the approved Azure path without fallback. Evaluate other runtimes and providers as independent arms |
| Observability | Request correlation, retrieval metrics, assistant tool events, audit | Persist planning, initial retrieval, first text and completion timing with the answer. Keep bounded metric labels and workflow step durations. Use request/run ID to correlate records |

A chat turn can pause for lawyer input. A workflow records progress and can reopen completed or failed steps from another worker. Workflow execution remains request-scoped and interrupted runs are surfaced from their last persisted checkpoint. Automatic worker recovery, idempotent resume and workflow approval queues are the next orchestration experiments. Document accept/reject is already a human checkpoint. Attachment turns retain conversation history, which remains part of the conversation context.

## Reference review

Both reference notes point to portable instructions, explicit tools and evidence-backed work products. Public descriptions are the evidence for the vendor patterns.

| Reference | Decision for Precentis |
| --- | --- |
| Harvey tool bundles and scaling | Package legal procedures with a stable version and measure each against the same tasks. Keep tool access in server-side code. [Harvey engineering](https://www.harvey.ai/blog/principles-that-helped-us-scale-agent-development) |
| Harvey playbook review and LAB | Use all-pass criteria and measure targeted edits, provenance and latency. An isolated worker per rule is an experiment for multi-document review. [Playbook review](https://www.harvey.ai/blog/rebuilding-playbook-review-as-a-multi-agent-system), [Harvey LAB](https://github.com/harveyai/harvey-labs) |
| Harvey agentic search, source onboarding and runtime | Compare one retrieval pass with scoped expansion. Require source-level quality tests before connector adoption. Keep firm access and retention enforced by the application. [Search](https://www.harvey.ai/blog/how-agentic-search-unlocks-legal-research-intelligence), [Source onboarding](https://www.harvey.ai/blog/using-agents-to-scale-harveys-knowledge-sources), [Runtime](https://www.harvey.ai/en-US/blog/why-we-built-our-own-cloud-agent-infrastructure) |
| Legora workflows and tabular review | Use reusable templates, explicit inputs, evidence-backed results and a reviewer surface. Keep the existing tabular data model as the starting point for bulk review. [Legora Workflows](https://legora.com/product/workflows) |
| Mike OSS and Mike Workflows | Compare assistant/editor and review flow as references. The local Mike checkout has separate Assistant, Workflows and Tabular Reviews pages over an Express API. Precentis keeps the existing FastAPI and React stack. [Mike](https://github.com/open-legal-products/mike), [Mike workflows](https://github.com/open-legal-products/mike-workflows) |
| Deep Agents and LangGraph | Try delegated review and explicit graph checkpoints behind the existing interfaces. Measure interruption recovery, grants, wall time and provider usage before replacing the runtime. [Deep Agents](https://github.com/langchain-ai/deepagents), [Skill architecture](https://docs.langchain.com/oss/python/langchain/multi-agent/skills) |
| LegalQuants LQ.AI, Suzie Law and Anylegal | Review their public product surfaces for source visibility, review presentation and delivery patterns. Keep the existing Precentis DMS and editor integration. [LQ.AI](https://github.com/LegalQuants/lq-ai), [Suzie Law](https://github.com/firelex/suzielaw), [Anylegal](https://github.com/anylegal-ai/anylegal-oss) |
| Vaquill Word add-in | Compare Office.js handoff and revision display ergonomics using the same Word artifacts. [Vaquill](https://github.com/Vaquill-AI/ms-word-addin) |
| Claude for Legal, industry and jurisdiction skill collections | Use package layouts and practice-area task taxonomies as references. Author and review Precentis procedures against its own precedent and matter permissions. [Claude for Legal](https://github.com/anthropics/claude-for-legal), [Anthropic legal plugin](https://github.com/anthropics/knowledge-work-plugins/tree/main/legal), [Rohas Nagpal](https://github.com/rohasnagpal/legal-ai-skills), [ThomasMoreAI](https://github.com/ThomasMoreAI/legal-skills-open), [LQ Skills](https://github.com/LegalQuants/lq-skills), [Harvard LIL](https://github.com/harvard-lil/lawskills-hub), [Legal Skills](https://github.com/l0cka/legal-skills), [Parthenon](https://github.com/TapnTell-AI/awesome-legal-aiagent-skills) |

The branch uses original procedures and the existing Precentis stack. Each external dependency proposal should carry a pinned revision, licensing decision and isolated experiment result. Third-party practice skills and external authority connectors enter the same approval and access model.

## Experiment sequence

Use the [360-case manifest](../../evals/mvp1/cases.jsonl) as the mechanical gate, then add de-identified cases from each lawyer feedback category. In live runs use the same database snapshot, documents, prompts, approved models and run limits. Record tool calls, first visible text, completed answer, query latency, outcome, version IDs and model/token use. Score all-pass by family and report individual failures, p50/p95 and cost per successful task. For randomized model tests run at least three repetitions per case or use paired bootstrap confidence intervals on a larger matter-level holdout.

| Experiment | Change one layer and measure | Exit evidence |
| --- | --- | --- |
| E01 | Release versus version-checked update and unique anchoring. Include repeated text, older uploads and head changes | Zero wrong-document or wrong-version writes. Report p95 update/save and redline roundtrip |
| E02 | Release versus packaged skills with identical model, tool subset and evidence. Compare original and revised draft instructions | Strict all-pass and blinded lawyer scores for party, operative terms, scope and rework minutes |
| E03 | Hybrid retrieval against phrase-prioritized keyword and matter-scoped retrieval. Separate name, quote, provision, authority and time-sensitive queries | Recall@5/20, MRR, verified evidence rate, no restricted results and p95 query cost |
| E04 | One broad answer pass versus narrow clause context or iterative source expansion | Evidence coverage, unsupported material statements, tools per correct answer and p95 completion time |
| E05 | Prompt-first drafting versus a typed draft brief with locked party roles, values, triggers, placeholders and clause skeletons | Fewer extra obligations and exact party/value consistency with lawyer approval. Count draft rework time |
| E06 | One review call versus parallel per-rule workers plus a reconciliation pass | Severity precision/recall, duplicate findings, conflicting edits and legal all-pass under the same wall-clock budget |
| E07 | Checkpointed request execution versus a resumable Postgres worker and a LangGraph adapter | Kill each step, restart and verify checkpoint, replay, cancellation and once-only publication under the same approval rules |
| E08 | GenOffice, exported OOXML and Office.js on the same no-op and edited files | Word open success, format fidelity, track changes, comments, tables, lists, numbering, headers and footnotes |
| E09 | Page/section/token budget and hot/cold caching | p50/p95 initial query, first text, verified answer and download across 1, 5 and 20 parallel users |
| E10 | Member access revoked during planning, retrieval, review or run reopen | Zero leaked source bodies, IDs or derived workflow outputs across firms and access boundaries |
| E11 | Published workflow and connector change with version digest and exact source fixtures | Reproducible outputs, source freshness, model/provider record, operator trace and replay |
| E12 | Pilot lawyer scoring on held-out matters, rework tracked against release | Paired all-pass quality, reviewer agreement, critical-failure rate and median time to usable artifact |

### Promotion criteria for the next run

Require all deterministic write, access, history and trace checks. Use independently scored, matter-grouped holdouts to judge drafting and review. Choose a candidate when it improves paired lawyer all-pass or rework with no critical regression. If benchmark arms are close, compare matched latency and cost only after quality is established. Report cold and warm separately. Track release, candidate and all variants using the same frozen case IDs.
