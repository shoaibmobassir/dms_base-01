# IP Origin Record

This document records the provenance of significant features in the
`legal-memory-retrieval` system, particularly any feature where Mike
(AGPLv3) was consulted as product research.

Its purpose is to maintain a clear development history demonstrating that our
implementation was independently designed from requirements — not derived from
Mike's source code.

**This record is not a legal guarantee. Obtain qualified counsel review before
commercial launch of any product closely inspired by an AGPL project.**

---

## How to add an entry

When implementing a feature that was inspired (at the product level) by Mike,
copy the template below, fill it in, and append it to this file **before**
writing the implementation code.

```
### Feature: [name]
Date: YYYY-MM-DD
Mike observation (product level only): [what you saw at the UI/product level]
Requirement (technology-independent): [plain-English user story]
Our design decisions: [our schema/API/component choices — independently made]
Mike source used as coding basis: NO
New dependencies introduced: [package — license]
IP notes: [any uncertainty → escalated to: name/date]
```

---

## Entries

### Feature: Hybrid retrieval pipeline (BM25 + vector + metadata + graph)
Date: 2026-08-23
Mike observation (product level only): Legal AI products benefit from combining keyword and semantic search over matter documents.
Requirement (technology-independent): Given a natural-language query and a member identity, retrieve the most relevant document chunks from a corpus of 38,000+ legal documents, respecting per-matter access controls, using multiple complementary search strategies fused by relevance rank.
Our design decisions:
  - Four independent channels: Postgres FTS (BM25-equivalent), pgvector HNSW cosine ANN, ILIKE metadata search, SQL relationship graph traversal
  - Weighted Reciprocal Rank Fusion (k=60) with intent-adaptive weights
  - Cross-encoder rerank (ms-marco-MiniLM-L-6-v2) blended 55% CE / 45% RRF
  - ACL enforced as SQL WHERE clause per channel before any ranking
  - All names, schemas, and algorithms chosen independently
Mike source used as coding basis: NO
New dependencies introduced: sentence-transformers (Apache-2.0), pgvector (MIT), cross-encoder via sentence-transformers
IP notes: None

### Feature: Matter graph / relationship-aware retrieval
Date: 2026-08-23
Mike observation (product level only): Legal matters have relationships to other matters (same client, follow-up, related dispute). Surfacing related matters improves research quality.
Requirement (technology-independent): Given a seed matter ID, traverse the firm's matter relationship graph to find related matters across different clients where the same lead lawyer worked, then return ACL-filtered documents from those related matters.
Our design decisions:
  - `relationships` table with source_id, rel_type, target_id (TEXT, no FK constraint to allow cross-entity edges)
  - SQL graph traversal using CTEs, not a graph database
  - Lead role matching on `matter_members.role_on_matter IN ('Lead', 'Partner')`
  - Graph channel weight boosted to 2.5 for `graph_reasoning` intent
Mike source used as coding basis: NO
New dependencies introduced: None (pure SQL)
IP notes: None

### Feature: Permission-aware retrieval (ACL before ranking)
Date: 2026-08-23
Mike observation (product level only): Documents in a law firm have confidentiality classifications; some matters are restricted to specific team members.
Requirement (technology-independent): Every retrieval query must enforce matter-level access control before any document is ranked or returned. A member who lacks access to a restricted matter must never see that matter's documents in results, answers, or citations.
Our design decisions:
  - `permissions` table: matter_id, restricted (bool), allowed_members (text[])
  - ACL enforced as a SQL WHERE predicate on every channel independently
  - member_id=NULL treated as admin bypass (no results hidden)
  - Named matter/document lookup abstains if the entity is not in ACL-filtered results
Mike source used as coding basis: NO
New dependencies introduced: None
IP notes: None

### Feature: Answer engine with citations and abstention
Date: 2026-08-24
Mike observation (product level only): Legal AI assistants should answer questions with source citations and refuse to answer when evidence is insufficient.
Requirement (technology-independent): After retrieval, generate an answer that: (a) is grounded only in retrieved document excerpts, (b) cites specific document IDs, (c) abstains with a reason when no evidence supports an answer, (d) never invents document IDs not in the retrieved set.
Our design decisions:
  - Extractive fallback: returns top-3 document snippets without an LLM
  - LLM path: Groq (llama3-70b-8192) → Gemini (gemini-1.5-flash) → extractive fallback
  - JSON-mode, temperature=0
  - `filter_citations`: enforces cited ⊆ retrieved_doc_ids
  - `_blocked_matter_or_doc`: abstains if named entity absent from ACL-filtered hits
  - System prompt independently authored ("Ask the Firm for Apex Chambers")
Mike source used as coding basis: NO
New dependencies introduced: httpx (BSD-3-Clause)
IP notes: None

### Feature: Redis retrieval cache + per-stage latency logging
Date: 2026-08-27
Mike observation (product level only): Production legal AI systems need sub-2-second response times and should cache repeated queries.
Requirement (technology-independent): Cache retrieval results keyed on (query, member_id, channel_list, corpus_version) with a configurable TTL. Log wall-clock latency for every pipeline stage (understand, keyword, metadata, vector, graph, fusion, rerank, llm) and return it in the API response.
Our design decisions:
  - SHA-256 key hash of JSON-serialised cache params
  - `redis.setex` with `cache_ttl_seconds` (default 300s)
  - Graceful degradation: if Redis is unavailable, cache is silently bypassed
  - `latency_ms` dict returned in every `/retrieve` and `/ask` response
Mike source used as coding basis: NO
New dependencies introduced: redis 8.x (MIT)
IP notes: None

### Feature: API key authentication layer
Date: 2026-08-27
Mike observation (product level only): Multi-user legal platforms require per-user authentication so ACL enforcement is trustworthy.
Requirement (technology-independent): Validate caller identity from an HTTP header (X-Api-Key) before trusting the claimed member_id. In dev mode (AUTH_ENABLED=false), trust X-Member-Id header directly. In production mode, validate against a hashed keystore in Postgres; reject mismatched identity claims with 401/403.
Our design decisions:
  - SHA-256 key hashing (no plaintext key storage)
  - `api_keys` table: member_id, key_hash, created_at — independently designed schema
  - FastAPI `Depends(resolve_member)` pattern
  - member_id removed from request body entirely (resolved from headers only)
  - `scripts/issue_keys.py` generates one key per corpus member
Mike source used as coding basis: NO
New dependencies introduced: python-jose (MIT), passlib (BSD-3-Clause)
IP notes: None

### Feature: Multi-Project & Workstream Management Architecture
Date: 2026-08-28
Mike observation (product level only): Legal matters in large firms decompose into multi-disciplinary project workstreams (e.g. Legal DD, Tax Review, SPA Drafting, Regulatory Clearance, Closing).
Requirement (technology-independent): Allow users to create, organize, staff, and track multiple discrete projects across the firm and within individual matters, attaching deliverables, documents, milestones, and practice teams.
Our design decisions:
  - Independent `projects` object structure linking project_id, matter_id, client_id, team, lead, milestones, deadline, and documents
  - Top-level `Projects` workspace with multi-status filtering (Planning, In Progress, Diligence, Review, Closing, Completed) and instant project creation modal
  - Multi-team matrix view allowing projects to span Corporate, Tax, Disputes, Regulatory, and Banking teams without a rigid hierarchy
  - Apple/Porsche-grade luxury minimalist UI styling with monochromatic precision, frosted glass header blurs, and tactile micro-interactions
Mike source used as coding basis: NO
New dependencies introduced: None
IP notes: None

### Feature: Project workspace — folders, versioning UI, activity timeline
Date: 2026-09-01
Mike observation (product level only): Legal project workspaces organize matter documents in nested folders, track immutable document versions with diff/history, and maintain an audit trail of folder and document changes.
Requirement (technology-independent): Users working on a project must browse a folder tree, assign and move documents, inspect version history with integrity hashes, compare revisions, and review a chronological activity feed — all ACL-scoped to the parent matter.
Our design decisions:
  - Three-tab project workspace in LEXOS SPA: Overview | Documents | Activity
  - Folder tree sidebar backed by `GET /projects/{id}/directory` with create/delete/move via existing REST endpoints
  - Document table with per-row folder selector and version chip opening immutable history from `GET /documents/{id}/versions` + unified diff
  - Activity timeline from `GET /projects/{id}/activity` with human-readable action labels
  - Export manifest download via `GET /projects/{id}/export`
  - Vanilla JS + CSS grid layout — no Mike components, names, or file structure copied
Mike source used as coding basis: NO
New dependencies introduced: None
IP notes: None

### Feature: Multi-Model Orchestration & Encrypted Tenant Key Vault
Date: 2026-09-05
Mike observation (product level only): Legal platforms allow law firms to bring their own API keys (OpenAI, Anthropic Claude, Google Gemini, Ollama) and select specific models per reasoning task.
Requirement (technology-independent): Encrypt tenant/user API keys using AES-256-GCM, provide a unified LLM interface with fallback routing, support local Ollama inference, and allow task-level model assignment (chat, tabular, extraction, drafting).
Our design decisions:
  - `key_vault.py` with AES-256-GCM authenticated encryption using PBKDF2 key derivation
  - `model_router.py` unified async caller supporting Anthropic Claude 3.7, OpenAI GPT-4o, Google Gemini 2.0, and local Ollama
  - Per-tenant key resolution and token usage auditing
Mike source used as coding basis: NO
New dependencies introduced: cryptography (Apache-2.0)
IP notes: None

### Feature: High-Throughput Tabular Document Review Engine
Date: 2026-09-05
Mike observation (product level only): Legal teams conducting due diligence need to extract structured criteria (governing law, caps, indemnities, change of control) across batches of documents into a matrix with confidence scores, reasoning traces, citations, and spreadsheet export.
Requirement (technology-independent): Given a set of documents and a column schema with typed extraction prompts, execute scoped hybrid retrieval and LLM structured extraction per cell concurrently, record citations/confidence/reasoning trace, support human review overrides, and export formatted .xlsx/.csv workbooks.
Our design decisions:
  - `tabular_service.py` with async batch execution and concurrency control
  - SQL schema for `tabular_reviews`, `tabular_columns`, `tabular_rows`, and `tabular_cells`
  - Citation chip integration linking directly to retrieved chunk IDs
  - OpenPyXL-based styled `.xlsx` workbook exporter with dedicated evidence/citation sheet
Mike source used as coding basis: NO
New dependencies introduced: openpyxl (MIT)
IP notes: None

### Feature: Reusable Declarative Legal Playbooks & Workflow Engine
Date: 2026-09-05
Mike observation (product level only): Legal practices use standardized checklists and multi-step prompt workflows (e.g. C&D letter drafter, contract triage, MSA review, M&A due diligence).
Requirement (technology-independent): Execute multi-step declarative YAML DAG workflows with typed steps (`retrieve`, `ask`, `verify_citation`, `extract_entities`, `compose`), dynamic Jinja2 template parameter interpolation, precedent integration, and persistent execution history.
Our design decisions:
  - YAML catalog loader in `app/workflows/catalog/`
  - Independent step executor without arbitrary code execution
  - Structured output schemas with markdown and downloadable file generation
Mike source used as coding basis: NO
New dependencies introduced: jinja2 (BSD-3-Clause)
IP notes: None

### Feature: Word DOCX Native Track-Changes Redlining Engine
Date: 2026-09-05
Mike observation (product level only): Legal redlining requires native Microsoft Word tracked revisions (`<w:ins>`, `<w:del>`) rather than static text diffs, so exported files open in Microsoft Word ready for counterparty negotiation.
Requirement (technology-independent): Analyze contract clauses against firm standards, generate structured redline suggestions with risk severity ratings, and produce native Word OpenXML `.docx` files containing tracked changes with attribution and timestamps.
Our design decisions:
  - `docx_redline_generator.py` using `python-docx` + `lxml` to inject `<w:ins>` and `<w:del>` XML nodes
  - Clause deviation classifier rating risk (Low, Medium, High, Critical)
  - Side-by-side and inline visual diff renderer for in-browser review
Mike source used as coding basis: NO
New dependencies introduced: lxml (BSD-3-Clause)
IP notes: None

### Feature: Microsoft Word Taskpane Add-in Integration & Auth Handoff
Date: 2026-09-05
Mike observation (product level only): Lawyers work inside Microsoft Word and need a taskpane add-in to query firm knowledge, draft clauses, and insert redlines directly into the active document.
Requirement (technology-independent): Provide a secure browser-to-Word one-time ticket auth handoff, Office.js taskpane client, selection context analyzer, and 1-click text/track-changes insertion.
Our design decisions:
  - One-time cryptographically random tickets with 5-minute TTL stored in Redis/DB (`app/auth/handoff.py`)
  - Office.js React taskpane UI in `word-addin/`
  - Endpoints for `POST /api/word/analyze-selection` and `POST /api/word/draft-clause`
Mike source used as coding basis: NO
New dependencies introduced: None (Office.js)
IP notes: None

### Feature: Case Law Citation Parsing & CourtListener Judicial Opinion Verification
Date: 2026-09-05
Mike observation (product level only): Legal briefs require verifying case law citations against official reporters and checking whether cited opinions remain good law.
Requirement (technology-independent): Detect Bluebook/statutory citations in legal text, query CourtListener API v4 for opinion clusters, docket metadata, and precedential status, and cache opinion records locally.
Our design decisions:
  - Regex citation tokenizer in `app/caselaw/citation_parser.py`
  - Async CourtListener client with Redis-backed cluster cache
  - Flagging overruled, distinguished, or non-precedential authorities
Mike source used as coding basis: NO
New dependencies introduced: None
IP notes: None

### Feature: Tamper-Evident Signed Legal Export Manifests
Date: 2026-09-05
Mike observation (product level only): Regulatory filings and court submissions require cryptographic proof that exported documents, review findings, and audit logs have not been altered.
Requirement (technology-independent): Package matter/project/review outputs into a structured ZIP archive containing a `manifest.json` with SHA-256 hashes of every file and an HMAC-SHA256 / Ed25519 digital signature.
Our design decisions:
  - `manifest_signer.py` computing streaming SHA-256 hashes
  - Digital signature verification endpoint `POST /api/audit/verify-manifest`
  - Immutable audit trail recording every export event
Mike source used as coding basis: NO
New dependencies introduced: None
IP notes: None

### Feature: Firm search vs drafting assistant (two products)
Date: 2026-09-12
Mike observation (product level only): Legal AI products separate finding prior work in the firm's files from a conversational assistant that drafts, reviews, and cites documents.
Requirement (technology-independent): Provide two independently usable capabilities. The DMS retriever answers "have we seen this before" with ACL-filtered ranked documents and citations. The drafting assistant is a multi-turn agent that can search the corpus on demand, read documents, and generate Word/Excel drafts with verified quotes.
Our design decisions:
  - DMS / Ask Firm remains `POST /api/answers` + `POST /api/retrieval` over the hybrid engine
  - Drafting assistant remains `/api/chat/*` with tool calling; it does not replace retrieval
  - New `search_firm_records` tool calls our existing `retrieve()` rather than a second index
  - Ask UI presets aligned to the Harbour Chambers PCIJ/UNSC/India filings corpus
Mike source used as coding basis: NO
New dependencies introduced: None
IP notes: Product requirements abstracted from Mike/Legora/Harvey feature lists only. No Mike source was read for this change.

### Feature: On-demand firm-record search in the chat agent
Date: 2026-09-12
Mike observation (product level only): A drafting assistant must be able to look up firm documents during a conversation, not only from a list attached before the first message.
Requirement (technology-independent): Given a natural-language query in chat, search ACL-filtered firm records, add matching documents to the chat-local document index, and let the model read/cite them.
Our design decisions:
  - Tool name `search_firm_records` with `{query, k}`
  - Implementation reuses `app.retrieval.engine.retrieve`
  - Chat-local slugs (`doc-N`) assigned independently
Mike source used as coding basis: NO
New dependencies introduced: None
IP notes: None

### Feature: Chat request correlation and bounded context
Date: 2026-09-12
Mike observation (product level only): None. Generic operations requirement for debugging multi-turn assistants and keeping prompts inside a token budget.
Requirement (technology-independent): Every API response carries a correlation id that appears in assistant logs. A long chat must not resend the entire transcript, and must not send the current user turn twice.
Our design decisions:
  - `X-Request-ID` accepted only as a short token, otherwise a UUID, stored on a ContextVar and echoed by ASGI middleware that does not buffer SSE
  - LLM history keeps the last 10 user/assistant pairs and drops the just-persisted copy of the current user message
  - No conversation summarization model
Mike source used as coding basis: NO
New dependencies introduced: None
IP notes: Not derived from Mike retry, memory, or analytics implementations.

### Feature: Scoped argument supporting-document lookup
Date: 2026-09-14
Mike observation (product level only): None for this slice. Lawyers need the documents that back a matter's stored argument, not a search of the whole firm.
Requirement (technology-independent): After the system has resolved which matter a question is about, it may use the firm's stored list of documents that support that matter's argument, and must still hide documents the member cannot see.
Our design decisions:
  - Channel name `argument_scope`, used only when the metric label is `argument_support` and hard matter scope already resolved matter ids
  - Lookup is `arguments.supporting_documents` for those matter ids, joined to one chunk head per document, with the existing permission predicate in SQL
  - Fusion weight 2.5 is applied on that path only; frozen `p55_repair_ce_protect` weights are not edited
  - No full-text search of issue/position text, no second embedding column, no new dependency
Mike source used as coding basis: NO
New dependencies introduced: None
IP notes: Not an Argument Bank folder, library route, or Mike citation panel. Issue/position bank search is out of scope.

### Feature: Party-span shortlist with optional LLM pick
Date: 2026-09-14
Mike observation (product level only): None. A lawyer may describe a matter by the parties instead of the title.
Requirement (technology-independent): If the question does not contain a stored title, the system may still bind a matter when two or more party names in the question all appear on one stored matter, and must not invent a matter that was not already shortlisted. When several matters match, a model may choose one of those ids or none.
Our design decisions:
  - Runs only after ILIKE and title-containment return nothing, and never on document-title questions
  - Shortlist is SQL AND of party spans against facts, title, opposing party, and client, with the existing permission predicate
  - A single match is accepted without a model. Two or more matches call the model only when `MATTER_LLM_RESOLVE=on`. The model cannot return an id outside the shortlist. Confidence below 0.70 abstains
  - No new embedding column, no fusion-weight change, no new dependency
Mike source used as coding basis: NO
New dependencies introduced: None
IP notes: Not a copy of a vendor matter-resolver service. The model sees only the shortlist, not the firm.

### Feature: Universal document sync / source connectors (Phase 0)
Date: 2026-09-19
Mike observation (product level only): Enterprise legal products often let firms connect cloud document stores (Drive, SharePoint, OneDrive) so files stay synchronized into search/AI without manual re-upload. Observed only as a product capability category — not as UI or implementation detail from Mike source.
Requirement (technology-independent): A firm member can connect an external document provider, after which the system discovers files, downloads only new/changed items using a stored sync cursor, stores originals in object storage, indexes text for retrieval, and removes or tombstones deleted remote files. Access must still honor firm matter permissions; source ACLs are stored for later intersection. Providers plug into one connector interface so the sync engine does not hard-code a vendor.
Our design decisions:
  - Additive tables: `source_connections`, `source_sync_state`, `source_files`, `source_file_permissions`, `identity_links`
  - Python `DocumentConnector` protocol + `FakeConnector` first; real Drive/Graph adapters later
  - Redis list queues with inline drain for tests; no Kafka in Phase 0
  - Reuse existing object store + extractors + document/version write path
  - v1: one connection bound to one matter; matter-trust ACL (source ACL stored, not yet intersected in SQL)
  - Feature flag `SOURCES_SYNC_ENABLED`
Mike source used as coding basis: NO
New dependencies introduced: None (reuses cryptography, redis already in tree)
IP notes: Independent architecture from requirements in docs/universal-document-sync-engine-plan.md. Not derived from Mike connector code, schemas, or UI.



### Feature: MVP matter-centric DMS (plan 21)
Date: 2026-10-12
Mike observation (product level only): None. Mike was not consulted for this plan.
Other products consulted (product level only): iManage Work and NetDocuments, through their public help pages,
brochures and third-party user guides (listed in `docs/plan/21_mvp_dms_launch.md` §12). Both are proprietary, not
AGPL. They were used to confirm what a legal document management system must do: matter workspaces, document
profiles, versions and check-out, ethical walls, email filing, records and retention, audit, external sharing.
Requirement (technology-independent): A law firm stores every document, email and note in a client matter, with
metadata, versions, permissions, audit and retention, and can find any of it by browsing, searching or asking a
question that is answered only with cited passages.
Our design decisions: Our own schema (extending tables that already existed here), route names, UI copy and visual
design. No vendor code, schema, screenshots, icons or prose were copied. Vendor product names appear only in the
plan's research appendix to say which need a row answers; they are not used in our UI or code.
Mike source used as coding basis: NO
New dependencies introduced: none in P0. Each later one is recorded in `DEPENDENCY_AUDIT.md` before it is added.
IP notes: Awaiting owner read-through (owner requirements L3). Not legal advice.

### Feature: MVP matter-centric DMS, build steps S1 to S16 (plan 21)
Date: 2026-10-13
Mike observation (product level only): None. Mike was not opened or consulted while these steps were built.
Other products consulted (product level only): none beyond the plan-21 entry above. Each step was written from the
requirement rows in `docs/plan/21_mvp_dms_launch.md` and the decisions in `docs/plan/21c_product_decisions.md`.
Requirement (technology-independent): as recorded in plan 21: feature switches; firm settings and pick-lists;
document, client and matter numbers; matter lifecycle with a conflict check; profile fields; matter templates;
document profiles; more file types and OCR; who can do what on a matter; check-out and check-in; recents,
favourites and saved searches; roles and what they allow; walls, two-person removal and access reports; search
operators; email as records and filing by email; records management; sharing outside the firm; follow and updates;
archive import; the audit trail on screen.
Our design decisions: our own tables, route names, module layout, UI copy and visual design, extending what this
repository already had (access model, audit chain, upload pipeline, document versions).
Mike source used as coding basis: NO
New dependencies introduced: none. Everything uses the Python standard library (email, zipfile, hashlib, csv) and
libraries already in the project. One candidate is noted but not added: `olefile` (BSD-2-Clause) to read Outlook
`.msg` files; it waits for the owner's say-so (owner requirements L2).
IP notes: Not legal advice.

### Feature: Plan 23 pile 1 (client completeness, matter notes, `.msg`, opposing-team walls, resumable upload)
Date: 2026-10-14
Mike observation (product level only): None. Mike was not opened or consulted.
Other products consulted (product level only): the capability names in `docs/plan/23_netdocuments_imanage_coverage.md`
(public vendor help pages, read for what a capability does for a firm, not how it is built).
Requirement (technology-independent): a client can belong to a group, have contacts, and be merged with a duplicate
without losing either number; a matter carries notes; a records manager can add to a closed file; a folder downloads as
one archive; an Outlook message file is filed like any other email; two sides of a dispute are kept apart as a standing
rule that covers later matters and later joiners; a large file upload survives an interrupted connection.
Our design decisions: our own tables (`matter_notes`, `client_contacts`, `client_number_aliases`, `opposing_walls` and its
sides and people, `upload_sessions` and its parts), triggers and functions written for this schema, our own routes and
screens. The `.msg` reader (`app/mail/msg.py`) is written from Microsoft's published specifications of the compound
file format ([MS-CFB]) and the message format ([MS-OXMSG]); no third-party reader was consulted or copied, and its
test builds its own sample file from the same specifications.
Mike source used as coding basis: NO
New dependencies introduced: none. The `olefile` candidate noted in the previous entry is no longer needed.
IP notes: Not legal advice.

### Feature: Plan 23 pile 2, items 15 and 16 (practice-system sync, webhooks)
Date: 2026-10-14
Mike observation (product level only): None. Mike was not opened or consulted.
Other products consulted (product level only): none beyond the coverage record's capability names.
Requirement (technology-independent): another system is told when a record changes, by a message it can verify, that is
retried when it fails; a practice or billing system that owns clients and matters can bring them in and keep them in
step without a person retyping them, and without being able to read any document.
Our design decisions: our own tables (`webhook_endpoints`, `webhook_deliveries`, `webhook_cursor`, source columns on
clients and matters), reading our own audit trail as the event source, our own signature header and retry schedule,
our own routes and screen. No vendor API was copied; no vendor-specific connector is included.
Mike source used as coding basis: NO
New dependencies introduced: none (Python standard library: http.client, ssl, hmac, ipaddress).
IP notes: Not legal advice.

### Feature: Plan 23 pile 3, item 20 (MCP endpoint)
Date: 2026-10-14
Mike observation (product level only): None. Mike was not opened or consulted.
Other products consulted (product level only): none. The wire format is the public Model Context Protocol
specification (JSON-RPC 2.0 messages: initialize, tools/list, tools/call), an open standard.
Requirement (technology-independent): a lawyer's own AI client can search and read the firm's documents with exactly
the access that lawyer has, and every read is on record.
Our design decisions: two read-only tools that call the Documents page's own queries; no session state; refusal for
view-only readers; off by default behind a feature switch. Written from the specification; no SDK or sample server used.
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.


### Feature: Plan 25 (auth, permissions, organizations)
Date: 2026-10-16
Mike observation (product level only): None. Mike was not opened or consulted.
Other products consulted (product level only): none. Protocols are open standards: OpenID Connect, RFC 6238 (TOTP),
RFC 7644 (SCIM 2.0).
Requirement (technology-independent): several firms share one deployment without any way to see each other's data;
each firm chooses how its people sign in; accounts are created and removed from the firm's directory; programs hold
revocable, scoped, expiring keys; administrator rights are ordinary role grants.
Our design decisions: our own `firms` tables and row-level-security policies, our own credential, key and SCIM
tables, TOTP written from the RFC on the standard library, extension of our existing role and permission catalogue.
Mike source used as coding basis: NO
New dependencies introduced: planned `argon2-cffi` (MIT, to confirm at install in S4); no TOTP or SCIM library.
IP notes: Not legal advice.

### Feature: Plan 25 production review (Word add-in sign-in, operator tooling, housekeeping)
Date: 2026-10-17
Mike observation (product level only): None. Mike was not opened or consulted.
Other products consulted (product level only): none. The Word dialog API (Office.context.ui.displayDialogAsync,
messageParent) is Microsoft's public Office JavaScript API.
Requirement (technology-independent): the Word pane signs in without the browser's cookie; operators manage firms
and their domains; expired sign-in records are cleared; a manifest is made per deployment.
Our design decisions: a sign-in window on our own origin that hands the pane a one-time ticket; a manifest and
icons generated by our own script (icons drawn with the standard library); policies for the sign-in login
instead of a bypass.
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Feature: Merge of plan 25 branches (sign-in, add-ins, mail connectors)
Date: 2026-10-17
Mike observation (product level only): None. Mike was not opened or consulted.
Other products consulted (product level only): none.
Requirement (technology-independent): one sign-in design across the web app, the Word and Outlook add-ins and the
mail connectors, keeping each firm's data apart.
Our design decisions: our own merge of two of our own branches; firm scoping for the merged tables; add-in sessions
limited to add-in routes.
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Feature: Connected systems (Nango browse-and-import)
Date: 2026-10-17
Mike observation (product level only): None. Mike was not opened or consulted.
Other products consulted (product level only): the public README of Anthropic's `claude-for-legal` repository, for the
list of legal-technology systems firms connect (names only); Nango's public provider catalogue and docs, for which systems
have an OAuth integration and what each vendor's public API paths look like.
Requirement (technology-independent): a lawyer connects the firm's document systems once, browses them as themselves,
and brings chosen files into a matter, with the matter's access rules applied and every import on record.
Our design decisions: our own catalogue, per-system adapters over Nango's proxy, an import path that reuses our upload
policy, our own tables and screens. No code taken from `claude-for-legal` or Nango.
Mike source used as coding basis: NO
New dependencies introduced: none (Nango, Elastic License 2.0, runs as a separate container, as in plan 25).
IP notes: Not legal advice.

### Feature: Plan 32 — context API for AI agents, plain-language filters, source registry
Date: 2026-10-23
Mike observation (product level only): None. Mike was not opened or consulted.
Other products consulted (product level only): none. The Model Context Protocol is an open specification
(modelcontextprotocol.io); the tool names and result shapes are our own.
Requirement (technology-independent): an AI agent acting for a lawyer needs to know which of the firm's documents to
use, why each is relevant, whether the lawyer may use it, how authoritative it is, and where it came from; and a lawyer
should be able to find documents by describing them in ordinary words.
Our design decisions: authority (executed, final, draft, superseded, reference) derived when read from our own version
statuses; reasons for access read from our own access tables; a source registry so email, iManage and NetDocuments
arrive as new kinds of source; rules that turn plain words into our existing search operators, from the firm's own
lists as the signed-in person may see them; a floor on relevance so "nothing relevant" is an answer.
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Feature: Plans 34–35 — agent protocol (agents propose, people approve), risk levels, passage origin, agent evaluation
Date: 2026-10-28
Mike observation (product level only): None. Mike was not opened or consulted.
Other sources consulted (ideas and requirements only; no code taken from any of them):
- OWASP Top 10 for Agentic Applications (Dec 2025) — risks to design against (identity and privilege abuse, goal hijack, tool misuse). Cited, not reproduced.
- Beurer-Kellner et al., "Design Patterns for Securing LLM Agents against Prompt Injections" (arXiv:2506.08837) and Debenedetti et al., "Defeating Prompt Injections by Design" (CaMeL, arXiv:2503.18813) — the idea that untrusted text must never choose an agent's actions; we implement it as a closed list of actions, human approval, origin labels and an instruction-like flag of our own wording.
- AWS Well-Architected Agentic AI Lens and public writing on approval fatigue — risk-tiered approval; our tiers are the owner's decision R2.
- Yao et al., τ-bench (arXiv:2406.12045) — the pass^k reliability measure, applied by us to proposals. No τ-bench tasks or code used.
- RFC 8693 (OAuth 2.0 Token Exchange) — subject/actor separation; our agent keys bind (agent, person) in our own tables. Token issuance was built in phase C (see the plan 35 phase C entry below).
- Harvey LAB firm-knowledge data (MIT) — the lab firm the agent is measured on (plan 29b), unchanged.
- The poisoned filings in `evals/agents/poisoned/` are written by us.
Requirement (technology-independent): an AI agent may read a firm's work only as the lawyer it acts for and may change
nothing without a qualified person's approval; who must approve depends on risk; text from outside the firm is marked;
the agent's behaviour is measured before real matters use it.
Our design decisions: our own protocol (`precentis.agent/1`), tables, routes, screens, approval rules and detector patterns.
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Feature: Plan 35 phase C — the agent protocol on public standards
Date: 2026-10-28
Mike observation (product level only): None. Mike was not opened or consulted.
Standards implemented from their public texts (requirements taken; no code copied from any implementation or library):
- RFC 9457 Problem Details for HTTP APIs — `app/agents/problems.py` (offered on request; precentis.agent/1 body unchanged).
- draft-ietf-httpapi-idempotency-key-header, with RFC 8941 sf-string parsing — `POST /api/agent/proposals`.
- W3C PROV-O / PROV-JSON (W3C member submission) — `app/agents/provenance.py`; ABA Formal Opinion 512 and EU AI Act
  Art. 14 cited as the reason for a supervision record, not reproduced.
- Model Context Protocol 2025-11-25: tool annotations, Tasks (experimental), authorization — `app/agents/mcp_tools.py`,
  `app/agents/mcp_tasks.py`, `app/api/routers/mcp.py`. Deviation recorded: `tasks/result` does not block.
- RFC 6749 §2.3.1/§5, RFC 8693, RFC 8707, RFC 7662, RFC 7009, RFC 8414, RFC 9728, OIDC Core §2 (`azp`) —
  `app/agents/oauth.py`, `app/api/routers/agent_oauth.py`.
- Standard Webhooks specification — `app/integrations/webhooks.py` (HMAC from the standard library; no signing library).
- OpenTelemetry semantic conventions for GenAI and MCP (development status) — `app/agents/telemetry.py`.
Requirement (technology-independent): agents and other systems use the firm's agent infrastructure through published
standards; a firm can show who supervised each AI-made change; an agent's use is bounded per day.
Our design decisions: our own names, tables (migration 20261028c), routes and the decisions in
`docs/designs/agent-standards.md` §R (goldfish review).
Mike source used as coding basis: NO
New dependencies introduced: none. Licences of dependencies this phase relies on, checked 2026-10-28 from the installed
package metadata: opentelemetry-api / opentelemetry-sdk 1.44.0 — Apache-2.0 (already a dependency, used by
`app/observability/tracing.py`; recorded here before the agent spans were added, as the owner required);
opentelemetry-instrumentation-fastapi 0.65b0 — Apache-2.0; python-jose 3.5.0 — MIT (already used for sign-in);
cryptography 50.0.1 — Apache-2.0 OR BSD-3-Clause (already a dependency; used by tests to make a test signing key).
IP notes: Not legal advice.

### Feature: Plan 35 F1 — the desktop-client door (authorization code + PKCE, rotating refresh tokens)
Date: 2026-10-29
Mike observation (product level only): None. Mike was not opened or consulted.
Standards implemented from their public texts (requirements taken; no code copied): RFC 6749 §4.1, §5.2, §10.6, §10.12;
RFC 7636 (PKCE, S256 only); RFC 8252 (native apps; loopback redirects — exact port by the owner's rule R5, a recorded
departure from §7.3); RFC 9207 (`iss` in the authorization response); RFC 9700 (OAuth 2.0 Security BCP: refresh-token
rotation and reuse detection, mix-up, open redirectors); RFC 8707 (resource); RFC 7009 (revocation); RFC 8414
(metadata); MCP 2025-11-25 authorization (client registration approaches). Client callback addresses named in the admin
guide (claude.ai, VS Code) were taken from the clients' public behaviour, to be re-checked against each vendor's current
documentation before a firm relies on them.
Requirement (technology-independent): a lawyer can let an off-the-shelf desktop AI client act for them through the
firm's own identity provider, with explicit per-client permission, a confirmation per sign-in, short-lived tokens and
an immediate off switch; Precentis never takes a password.
Our design decisions: `docs/designs/agent-desktop-door.md` and its review record §R; migration 20261029a.
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Feature: Supabase Auth as the firm's sign-in provider
Date: 2026-10-29
Mike observation (product level only): None. Mike was not opened or consulted.
Requirement (technology-independent): an investor can sign in with an account held at Supabase, and Precentis
accepts that sign-in through the same OpenID Connect path it already uses for any other provider.
Our design decisions: keep `app/auth/oidc.py` unchanged; check the provider's discovery document in
`app/auth/supabase_idp.py`; host the approval page Supabase requires at `/ui/oauth/consent`, which talks to
Supabase with the publishable key only. Settings are in `docs/supabase-sign-in.md`.
Mike source used as coding basis: NO
New dependencies introduced: `@supabase/supabase-js` 2.118.0 — MIT (frontend consent page only).
IP notes: Not legal advice.

### Feature: Plan 36 — Supabase Auth as the sign-in provider, usage limits, investor access, production stack
Date: 2026-10-30
Mike observation (product level only): None. Mike was not opened or consulted.
Sources (requirements only, no code copied): Supabase documentation for its OAuth 2.1 / OpenID Connect server
(enabling it, the custom authorization page, `getAuthorizationDetails` / `approveAuthorization` / `denyAuthorization`,
client registration, endpoints, asymmetric ID-token signing); Caddy and Docker Compose documentation for the stack.
Requirement (technology-independent): lawyers and investors sign in through a hosted identity provider; investor
accounts are time-limited with daily usage caps; the product deploys to one server with HTTPS.
Our design decisions: the approval page (`frontend/src/pages/OAuthConsentPage.tsx`), the discovery check
(`app/auth/supabase_idp.py`), usage limits (`app/usage.py`, migration 20261030a), `scripts/create_demo_access.py`,
`deploy/` (compose, Caddyfile, env example), `app/workers/jobs.py`.
Mike source used as coding basis: NO
New dependencies introduced: @supabase/supabase-js 2.118.0 — MIT (frontend, the approval page only). Container images used
at run time, not bundled: caddy:2 (Apache-2.0), pgvector/pgvector:pg16 (PostgreSQL licence), redis:7-alpine (as published
by Docker Official Images), gotenberg/gotenberg:8 (MIT), clamav/clamav:stable (GPL-2.0, run as a separate service over
its network protocol, not linked).
IP notes: Not legal advice. ClamAV is GPL-2.0 and is used as an unmodified separate container reached over TCP.

### Feature: Plan 38 phase 1 — versions you can trust (locked numbering, files no save can overwrite, file hashes, no rewriting)
Date: 2026-11-04
Mike observation (product level only): in Mike, a version's file can be replaced under the same number, accepting
an edit overwrites the current file, and version numbers are taken without coordination. Observed as product
weaknesses from the plan-38 dossier's product sections; no Mike code, schema, route or test was used.
Requirement (technology-independent): once a version exists, what it says never changes; two saves at the same
moment get distinct consecutive numbers and each keeps exactly its own bytes; every version carries a fingerprint
of its stored file, not only of its text.
Our design decisions: `allocate_version_number` in `app/documents/__init__.py` (row lock on the document, held to the
end of the version's transaction); version files stored under the hash of their bytes through
`app/storage/blobs.store_file` (extends our plan-22 content-addressed blob store); `file_sha256` and `revision_group`
on `document_versions` (migration 20261104a); the plan-22 in-place amend removed, edits accepted one by one from an
Assistant turn become grouped new versions, collapsed in `HistoryPanel.tsx`; `scripts/backfill_file_sha256.py`.
Prior Precentis basis: plan 22 blobs (W0), commits (C2), restore-as-new-version and purge (W-R8).
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Feature: Plan 38 phase 1 (continued) — transactional audit, version-pinned citations, all-versions export, copy lineage, file checks
Date: 2026-11-04
Mike observation (product level only): Mike writes its audit events best-effort and swallows failures; its links follow
whatever bytes are at a path; its exports omit history. Observed as product weaknesses from the plan-38 dossier's
product sections; no Mike code, schema, route or test was used. Transactional audit, pinned citations and the signed
all-versions export have no Mike equivalent.
Requirement (technology-independent): a change to a document or to who may see it never happens without its audit
record; a citation always shows the words it quoted; a matter can be handed over with every version and proof of what
each said; a copy says where it came from; damage to stored files is noticed.
Our design decisions: `audit.record_in` (same transaction, raises) used by `create_version`, purge, holds, records,
dispositions, version lock/official, privacy, walls, screens and matter access; citations carry `version_id`;
`/api/documents/{id}/text?version_id=`; `CitationDocumentPanel` pins every request and shows a newer-version notice;
`records.export_matter(all_versions=True)` with `versions/`, `audit.csv` and a signed `MANIFEST.json`
(`ManifestSigner.sign`); `copied_from_*` on versions (migration 20261104b); `app/storage/integrity.py` daily sample.
Prior Precentis basis: hash-chained audit (plan 08), manifest signer, records export (plan 21 S14), workspace copy.
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Feature: Plan 38 phase 2 — the Assistant works out scope, mode and forum (turn plan)
Date: 2026-11-04
Mike observation (product level only): in Mike the chat's scope comes from where the user is, so nothing has to be set
before asking. Observed from the plan-38 dossier's product sections only; no Mike code, prompt, schema, route or test
was used. Mike has no equivalent of a per-turn plan with confidence, asking instead of guessing, forum selection, or
ethical-wall-aware matter resolution.
Requirement (technology-independent): a lawyer asks without setting anything first; the system works out which matter
or client, what kind of answer, and which legal system, shows what it chose and why, lets the lawyer change any of it
and keeps that change, asks when several matters fit, and never reveals a matter the lawyer cannot see.
Our design decisions: `app/chat/turn_plan.py` (`plan_turn`, staged: lawyer's choices → codes/numbers/dockets →
attachments → named clients → case names and case families → resolver → earlier turn; confidence policy; `ask`);
`turn_plan` SSE event saved with the answer; `chat_sessions.plan_choices` (migration 20261104c);
`ChatMessageCreate.plan`; `POST /api/chat/plan` preview; composer chips `PlanChips.tsx` and the Auto option in
`MatterScopePicker.tsx`; `evals/turn_plan_eval.py` with its own dataset builder.
Prior Precentis basis: Ask-the-Firm scope resolution (`app/km/scope.py`, `app/km/resolver.py`, `app/km/docket.py`),
`app/km/intent.py`, `app/research/legal_systems.forum_from_matter`, the conversation matter pin (plan 23).
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Feature: Plan 38 phase 3 — clarifying questions continue the same answer; one event contract; shared turn engine
Date: 2026-11-04
Mike observation (product level only): in Mike, answering a clarifying form continues the paused answer rather than
starting a new one. Observed from the plan-38 dossier's product sections only; no Mike code, prompt, schema, route,
event name or test was used. The declared event contract with a strict check and generated client type, and
one-use claiming of a paused answer, have no Mike equivalent.
Requirement (technology-independent): when the assistant must ask before it can finish, the lawyer's answers carry
the same answer on with everything it had already read; answers are checked (only what was asked, documents the
lawyer may open) and can be used once; every event the assistant sends is declared once and both server and browser
are held to that list.
Our design decisions: `agent.pause_state` / `index_from_state` / `resume_messages` and `run_chat_agent(resume=…)`;
`chat_messages.resume_state` (migration 20261104d) claimed with `store.claim_resume_state`;
`POST /api/chat/sessions/{id}/messages/{mid}/inputs` with `_checked_answers`; `app/chat/events.py`,
`scripts/gen_chat_event_types.py`, `CHAT_EVENT_CONTRACT_STRICT`; `frontend/src/components/chat/useAssistantTurns.ts`.
Prior Precentis basis: the existing ask_inputs step and AskInputsCard, the chat SSE stream (plan 22), the document
picker, `doc_read` ACL.
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Feature: Plan 38 phase 3.2 — slide decks from the Assistant (create_presentation)
Date: 2026-11-04
Mike observation (product level only): Mike can produce a basic 16:9 white title-and-bullet .pptx; it has no images,
charts or speaker notes. The owner pasted a short description of Mike's implementation approach; only these
product-level facts were used. No Mike code, tool name, function, XML or packaging approach was used: our design was
already set in plan doc 04 §6 (python-pptx rendering a structured outline) before the paste.
Requirement (technology-independent): the assistant turns an outline into a deck a lawyer can present and edit, with
speaker notes, tables, editable charts, a source line and a sources slide naming the firm documents relied on, slide
numbers, long content continued rather than shrunk, and the firm's own template when it has one.
Our design decisions: `app/chat/tools/presentation_tools.py` (`create_presentation`, `expand_outline`,
`render_presentation`, `firm_template`, notes-master listing fix for Keynote/Quick Look); "presentation" deliverable
in the turn plan; `PRESENTATION_TEMPLATE_PATH`.
Prior Precentis basis: generated artifacts (`generation_tools._store`), DocIndex document names.
Mike source used as coding basis: NO
New dependencies introduced: python-pptx 1.0.2 (MIT), Pillow (MIT-CMU), XlsxWriter (BSD-2-Clause); lxml already present.
Open action: doc 10 §3 similarity audit of app/chat/tools/schema.py is still recommended before release.
IP notes: Not legal advice.

### Feature: Plan 38 phase 3.3 — draft from a template or precedent (draft_from_template)
Date: 2026-11-04
Mike observation (product level only): Mike lets a user copy a template and fill it. No Mike code, tool name,
prompt or schema was used.
Requirement (technology-independent): a new document starts from the firm's form without changing the form; the
lawyer sees exactly what was filled; nothing missing is invented; the copy records where it came from.
Our design decisions: `app/chat/tools/template_tools.py` (blank detection, needs_facts / needs_instructions, copy via
`workspaces.documents.copy_document` with `copied_from_*`, fills as edit cards exported as tracked changes,
precedent adaptation through `edit_document`).
Prior Precentis basis: workspace copy (plan 22), version lineage (plan 38 phase 1), edit cards and tracked-change
export (plan 16/22), resumable questions (plan 38 phase 3.1).
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Feature: Plan 38 phase 4 — web research as a governed source (search_web, read_web_page)
Date: 2026-11-04
Mike observation (product level only): Mike cannot search the web; its research is one case-law service. No Mike
equivalent; recorded per doc 10 §1.
Requirement (technology-independent): the assistant may look at the public web for current outside facts, without
any confidential name leaving the firm, with every web fact cited to a saved copy of the page and checked, web pages
treated as untrusted input, and the firm in control.
Our design decisions: `app/research/web/` (provider interface, Firecrawl over REST, fake, guard, policy, snapshots),
`app/chat/tools/web_tools.py`, `web_snapshots` / `web_queries` / `matters.no_external_research` (migration
20261104e), `/api/web/snapshots/{id}`, turn-plan web decision, citation panel snapshot view.
Prior Precentis basis: turn plan (phase 2), DocIndex and quote checking, spotlight fence, content-addressed blobs,
firm settings registry, row-level firm isolation.
Mike source used as coding basis: NO
New dependencies introduced: none (httpx already used). Firecrawl is an external service: hosted terms or a firm's own
unmodified deployment (AGPL-3.0 server, not linked or vendored) — counsel to review the hosted terms before release.
IP notes: Not legal advice.

### Feature: Plan 38 phase 5.1 — review answers go stale when their sources change; lease-safe writes
Date: 2026-11-04
Mike observation (product level only): Mike keeps review answers after their source document changes, and its
request-bound runs can lose work. Observed as product weaknesses; no Mike equivalent of version-aware staleness.
Requirement (technology-independent): an answer in a review table says when what it read has changed, and only those
answers are refreshed; a run that lost its claim on a row never overwrites a later answer.
Our design decisions: `tab_cells.source_versions` / `stale_reason`, `tab_rows.folder_documents` (migration 20261104f);
`tabular.mark_source_changed` called from `create_version`; `tabular.refresh_folder_rows`; lease-owner predicate on
every cell write in `tabular/runner.py`; stale reason shown in `ReviewTable.tsx`.
Prior Precentis basis: durable leased runs and stale-on-question-change (plan 22 W4), immutable versions (phase 1).
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Feature: Plan 38 phase 5.2 — risk flags against a stated position, with lawyer overrides
Date: 2026-11-04
Mike observation (product level only): Mike shows green/yellow/red flags on review cells without saying what they
were judged against. Observed as a product weakness; no Mike code, prompt, schema or UI was used.
Requirement (technology-independent): a review column can judge each answer against the firm's stated position; every
flag says what it was compared with and why, is marked as an AI assessment, and a lawyer can replace it (kept beside
the model's, audited, and shown in the export).
Our design decisions: `tab_columns.assess` / `risk_position`, `tab_cells.flag*` (migration 20261104g); POSITION in the
question and flag fields in `review/batch.MAP_PROMPT`; `runner._flag` (no position → no flag; not found → not_found);
`tabular.override_flag` + `PUT …/cells/{row}/{col}/flag` (audit in the same transaction); export Flag and Reason
columns naming the position; grid badge and cell panel in `ReviewTable.tsx`.
Prior Precentis basis: tabular reviews (plan 22 W4), lawyer cell overrides, verified quotes.
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Feature: Plan 38 phase 5.3 — chat over a review checks citations against the documents
Date: 2026-11-04
Mike observation (product level only): Mike's chat over a review reads cells but does not verify citations.
Requirement (technology-independent): when the assistant relies on a review cell, the citation is checked against the
document the cell drew on and opens that passage.
Our design decisions: `cells_for_assistant` returns each cell's source document, quote check and flag; `agent._cite_review_cells`
registers those documents as doc-N with their full text (up to 20) so citations verify and open the document.
Prior Precentis basis: `read_review_cells` (plan 22), citation verification and the citation panel.
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Feature: Plan 38 phase 5.4 — playbook versions, copies told of updates, positions / asks / forum
Date: 2026-11-04
Mike observation (product level only): Mike's workflows have no edit history and never tell a user their copy is
out of date. Observed as product weaknesses; no Mike code, prompt, schema or workflow text was used (our catalog is
our own, doc 10 §4).
Requirement (technology-independent): every saved playbook version is kept and a review records which it used; a
copy says when the playbook it came from changed, shows what changed, and can take the change; playbooks can state the
firm's positions, the facts to ask for first, and the legal systems they apply to.
Our design decisions: `playbook_versions`, `playbooks.positions/asks/forum/origin_version`, `tab_reviews.playbook_version`
(migration 20261104h); `app/playbooks` `_snapshot`, `update_diff`, `take_update`; `/api/playbooks/{id}/versions`,
`/update`; front matter in `catalog/msa-review.md` and risk columns in `contract-key-terms.columns.md`; the Assistant
receives positions and asks when it reads a playbook; Playbooks dialog banner, diff, positions table, history.
Prior Precentis basis: playbooks and copies (plan 22 W5), risk flags (phase 5.2), resumable questions (phase 3.1).
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Feature: Plan 38 phase 5.5 — "/" playbook commands and quick-action tiles
Date: 2026-11-04
Mike observation (product level only): Mike offers quick actions and "/" commands in its composer. No Mike code,
component, prompt or catalog entry was used.
Requirement (technology-independent): the lawyer can attach a playbook to a message from the keyboard or a tile; the
server reads the playbook (its text never comes from the browser), a playbook the lawyer cannot use cannot be
attached, and the firm and each lawyer choose the tiles.
Our design decisions: `ChatMessageCreate.playbook`; `agent._attach_playbook` (the playbook enters as a read_workflow
result fenced with the turn's nonce; `playbook_used` event); `playbooks.quick_action/quick_prompt/needs_documents`,
`playbook_pins` (migration 20261104i), `/api/playbooks/quick-actions`, `/pin`, `/quick-action` (km.publish);
Composer "/" menu with keyboard selection, EmptyThread tiles, workbench "/" attaches instead of pasting text.
Prior Precentis basis: playbooks (plan 22 W5), the workbench "/" menu, workflow fence.
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Feature: Plan 38 phase 7.1 — the firm's approved AI models
Date: 2026-11-05
Mike observation (product level only): Mike lets each user bring their own provider keys and pick a model per chat,
and does not substitute an explicit choice. We do not copy per-user keys (firms decide centrally where client data
goes). No Mike code was used.
Requirement (technology-independent): a firm approves the models that may handle its data and a default per job;
members choose among approved writers; a withdrawn choice is said, never swapped; the verifier differs from the writer.
Our design decisions: `ai_models` (migration 20261105a), `app/llm/approved.py`, `/api/ai/models`, chat `_turn_model`
and `model_used` event, firm default verifier in `app/grounding`.
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Feature: Plan 38 phase 3.4 + 6.1 — one conversation component; the Word pane's shell, sign-in and document identity
Date: 2026-11-05
Mike observation (product level only): Mike has a Word task pane that chats about the open document. Its identity for
a document is its own id per file. No Mike code, manifest, component or prose was used.
Requirement (technology-independent): a lawyer in Word signs in without retyping a password, sees which firm document
and matter the open file is and whether a newer version was saved since, and talks to the same Assistant as on the web.
Our design decisions: `components/chat/AssistantThread.tsx` (`ThreadMessages`, `useThreadScroll`) and a `pane` variant
of our `Composer`, shared by the Assistant page, the workbench and the pane. Sign-in reuses plan 25's one-time ticket
(`app/auth/handoff.py`, `auth_handoff_tickets`) brought back at `/api/word/handoff/*`; the pane's bearer session
reaches `/api/word`, `/api/chat`, `/api/playbooks`, `/api/ai/models` only. The DMS document is the identity: custom
document properties `PrecentisDocumentId`/`PrecentisVersionId` written on `download?for_word=true`
(`app/documents/docx_identity.py`) and read by the pane; `/api/word/identify`. Separate Vite entry
`frontend/addin/word.html` → `src/addin/` (Office.js host and a browser stand-in behind one `WordHost` interface).
Prior Precentis basis: plan 25 Word sign-in and ticket design; plan 31 Outlook pane; workbench Assistant.
Mike source used as coding basis: NO
New dependencies introduced: none (Office.js is loaded from Microsoft's CDN at run time; no typings package added).
IP notes: Not legal advice.

### Feature: Plan 38 phase 8 — confirm it is you before a sensitive action (step-up)
Date: 2026-11-04
Mike observation (product level only): Mike asks for a fresh second factor before exports, deletion, keys and
connectors, then retries the blocked action. Observed from the plan-38 dossier's product sections only; no Mike code,
schema, route or test was used.
Requirement (technology-independent): a borrowed or hijacked signed-in browser must not be able to export a client's
file, purge a version, release a hold, make keys or webhooks, or change how people sign in without a recent proof of
identity; the person should not lose what they were doing when asked.
Our design decisions: `auth_sessions.verified_at/verified_how` (migration 20261105ra; signing in counts);
`app/auth/step_up.py` (`required` dependency, `methods`, `confirm`), firm setting `auth.step_up_minutes`;
`GET/POST /api/auth/step-up` (authenticator or recovery code; password only without an authenticator) and a single
sign-on round trip (`/api/auth/step-up/sso`, `prompt=login`, `max_age=0`, lookup-only, refreshes the same session,
`auth_time` checked); `403 {code: "step_up_required"}`; the SPA's one API client shows `StepUpPrompt` and resends the
request. Browser sessions only; API keys and development sign-in are not asked. Session times compared on the
database clock only.
Prior Precentis basis: plan 25 password + TOTP sign-in, recovery codes, OIDC login with browser binding, sessions.
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Feature: Plan 38 phase 8 — a person's data export and erasure
Date: 2026-11-04
Mike observation (product level only): Mike offers a personal JSON export that misses newer tables and deletions that
are not atomic. Observed from the dossier's product sections only; no Mike code was used. Mike has no legal holds,
firm records or completeness check, so nothing here has a Mike equivalent.
Requirement (technology-independent): a person (or an administrator acting on their request) can download everything
held about them; an administrator can erase a person's own content and sign-in, keeping the firm's records and
anything under legal hold, with a report; a new table that names a person cannot be forgotten by either.
Our design decisions: `app/privacy/registry.py` (every person-referencing column with export/erase rules, legal-hold
SQL, children), `tests/test_member_data_registry.py` (reads the catalogue: foreign keys to members + person-like
column names), `app/privacy/member_data.py` (export ZIP with manifest; erasure in one transaction with
`audit.record_in`, person row pseudonymised, files removed after commit), `member_erasures` job table
(migration 20261105rc), `/api/privacy/*`, `PersonDataCard.tsx`.
Prior Precentis basis: legal holds and records (plan 21 S14), transactional audit (plan 38 phase 1), object store.
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice; what counts as personal data and how long firm records are kept is the firm's (counsel).

### Feature: Plan 38 phase 8 — outbound address guard, safe spreadsheets, feedback, schema drift, sign-out in every tab
Date: 2026-11-04
Mike observation (product level only): Mike guards connector networking against private addresses, has a CSV export
with formula escaping, a support form whose route does not exist, and a schema-drift CI check. Product level only.
Requirement (technology-independent): calls to addresses people type reach only the public internet; exports never
run formulas; a support message actually reaches support; a database built from nothing matches one migrated over
time and keeps every firm's rows walled off; signing out in one tab signs out all.
Our design decisions: `app/integrations/outbound.py` (resolve once, `is_public` incl. IPv4-mapped/6to4/Teredo/NAT64,
pinned connections, no redirects, caps; webhooks moved onto it); `app/csv_safe.py` + text-only cells in
`app/tabular/export.py`; `feedback_messages` (migration 20261105rb), `app/feedback.py`, `/api/feedback`,
`FeedbackDialog.tsx`; `scripts/check_schema_drift.py` (empty DB → migrations → re-run → compare catalogue; firm
tables the request login can read must have row-level security) in CI; BroadcastChannel in `api/client.ts`.
Prior Precentis basis: webhook address checks (plan 23), RLS (plan 25), mailer, migrate.py.
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Feature: Plan 38 phase 7 — firm tool connectors (MCP client)
Date: 2026-11-04
Mike observation (product level only): Mike lets each user add remote tool servers and switches off tools that write.
Product sections of the dossier only; no Mike code. The client follows the public Model Context Protocol
specification (JSON-RPC over Streamable HTTP).
Requirement (technology-independent): a firm administrator connects approved external tool servers; people's
Assistant may use their read tools; a tool that may change something runs only when the lawyer approves that exact
call; everything is recorded without storing client details; results are labelled as coming from outside the firm.
Our design decisions: firm-level `tool_connectors` / `tool_connector_tools` / `tool_connector_calls` (migration
20261105rd); `app/connectors/mcp_client.py` (initialize, tools/list, tools/call; JSON or event-stream replies; session
id); `app/connectors/service.py` (tools start off; unknown annotations = write; approval bound to call id + person +
argument hash, 15 minutes, once; arguments stored as a hash; 60k-char cap); `/api/connectors`; Admin → Integrations.
Prior Precentis basis: "agents propose, people approve" (plan 34), sealed secrets (plan 35), outbound guard (phase 8).
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Feature: Plan 38 phase 7 — US case law from CourtListener as a research provider
Date: 2026-11-04
Mike observation (product level only): Mike verifies US reporter citations and quotes against fetched opinions; it
does not say what binds the forum. Product level only; no Mike code.
Requirement (technology-independent): a lawyer working in a US forum finds and checks decisions, sees which bind the
forum and why, is never shown a dissent as the holding, and can check a quotation later against exactly what was read.
Our design decisions: `us:` section in `legal_systems.yaml` (federal circuits by state, state courts of last resort,
opinion roles, reasons; marked for US-lawyer review); `legal_systems.us_court_id` / `us_classify` / `_us_label`;
`app/research/courtlistener_provider.py` (search, citation lookup that never guesses between candidates, read with
per-opinion snapshots, `verify_quote` naming whose words they are, per-turn budget, outbound guard);
`authority_snapshots` (migration 20261105re); `/api/caselaw/us/*`; `evals/courtlistener_eval.py` (30 citations).
Prior Precentis basis: research layer and binding labels (plan 20), OCR-tolerant quote matcher, caselaw client.
Mike source used as coding basis: NO
New dependencies introduced: none (CourtListener REST over the outbound guard; Free Law Project terms — counsel).
IP notes: Not legal advice.

### Feature: Plan 38 phase 7.3 (continued) — US case law in the Assistant's research tools
Date: 2026-11-05
Mike observation (product level only): none beyond the R7.3 entry above; this connects our own provider to our own tools.
Requirement (technology-independent): when the forum is the United States, the Assistant finds, reads and checks US
decisions from the firm's case-law provider; nothing confidential leaves the firm; a concurring or dissenting opinion
can never be cited as the court's holding; the lawyer can choose the United States as the forum.
Our design decisions: `app/chat/tools/us_caselaw.py` (turn forum by nonce, the web outbound guard and `web_queries`
log for every query, matter opt-out honoured, one doc-N per opinion with its snapshot id, citation strings only for
lookups); `research_tools` routes search/read/resolve for legal system `us`; turn plan detects US forums (SCOTUS,
circuits, districts, state law, reporter citations); `forum` passed from the turn plan to the agent; Forum chip
"United States"; citation panel opens an opinion snapshot (`/api/caselaw/us/snapshots/{id}`). Provider: all opinions
in one request (combined text dropped when separate opinions exist), duplicate CourtListener records of one decision
collapsed, short rate-limit waits waited out once.
Prior Precentis basis: research tools and binding labels (design doc §22.5), web research guard (phase 4).
Mike source used as coding basis: NO
New dependencies introduced: none.
IP notes: Not legal advice.

### Finding (open): verbatim text shared with Mike in the chat tool schema and system prompt
Date: 2026-11-08
Found by: `scripts/similarity_scan.py` (mechanical screen; report `docs/legal/similarity_scan_2026-11-08.md`, which shows
only Precentis text and reference file paths).
What: 11 tool-description strings in `app/chat/tools/schema.py` (lines ~140–314: fetch_documents, find_in_document,
generate_docx, generate_excel, ask_inputs descriptions) are identical to strings in Mike's
`backend/src/lib/chat/tools/toolSchemas.ts`; the "DOCUMENT NAMES IN PROSE" block of `app/chat/system_prompt.py` (line
~97, and its copy in `evals/research/baseline_system_prompt_bf4eb59.py`) shares 82% of its 8-word sequences with
Mike's `backend/src/lib/chat/prompts.ts`. All were introduced in `1e346f44` (2026-09-21), before plan 38.
Status: **stopped for human review** (clean-room protocol stop condition: an implementation that cannot be confirmed as
independently designed). The engineer who ran the screen has now seen the matching wording and must not write the
replacement. Required: (1) the independent similarity reviewer confirms the scope (plan 38 doc 10 §3, items 1–2);
(2) a person who has not read Mike writes the replacement descriptions and prompt text from a written requirement;
(3) qualified counsel advises on the historical versions. Tool names that mirror Mike's (`ask_inputs`,
`generate_docx`, `generate_excel`) are part of the same review.
Mike source used as coding basis: under review for these strings.
IP notes: Not legal advice. Do not ship a release built from these strings before (2).

### Technical follow-up (not the independent review): 2026-11-11

The comparison in [MIKE_SIMILARITY_TECHNICAL_REVIEW_2026-11-11.md](MIKE_SIMILARITY_TECHNICAL_REVIEW_2026-11-11.md)
found four consecutive safety-prompt sections, totaling 2,334 characters, are exactly equal to the inspected local
Mike snapshot. The same range is in the evaluation baseline. The earlier 82% is a shingle score for a larger literal,
not the matching rate of each section. The 11 reported tool hits are lexical fragments across five tool descriptions
and one parameter description, not 11 complete descriptions; the report gives exact and punctuation-qualified results.
Additional structural similarities in citation parsing, quote verification and fenced content are review leads.

The comparison author had previously inspected Mike source, so this is **not** an independently certified review and
the author cannot be the unexposed writer. The [writer brief](CLEAN_ROOM_WRITER_BRIEF_2026-11-11.md) contains only
functional requirements and does not authorize remediation of those additional code areas. Independent reviewer,
unexposed writer and counsel remain outstanding. Preserve the release stop until those steps are complete.

### Feature: Plan 48 — MatterOps (open a matter, codes, time, billing, invoices, payments, reminders, intake) + OpenUI
Date: 2026-12-02
Mike observation (product level only): None. Mike was not opened or consulted.
Sources (requirements only, no code copied): the co-founders' product concept `docs/product/PRECENTIS_MATTER_OPS.md`
(2 Dec 2026); OpenUI's public documentation and package type declarations (`@openuidev/react-lang`, `@openuidev/lang-core`)
for its component-library API and OpenUI Lang syntax.
Requirement (technology-independent): a partner opens a matter in seconds and gets its code at once; the team records
time from minute one (against a pending matter before opening, moved across with an audit trail); the firm bills under
any fee arrangement, approves invoices through named stages, tracks payments as a checklist, escalates overdue invoices,
and sees matter economics; AI may extract a draft matter or answer partners' questions, but never acts without a person.
Our design decisions: `app/ops/` (codes, time, billing, invoices, payments, readiness, dashboard, intake, assistant, jobs,
openui serializer), `app/api/routers/ops.py`, migration `20261202a_matter_ops.sql`, settings in `app/firm/settings.py`,
SPA pages `OpsHomePage`, `NewMatterPage`, `TimePage`, `BillingPage`, components `src/components/ops/*`, and the MatterOps
OpenUI library `frontend/src/ops/openui/` (our own component names, props and renderers; the system prompt is generated
from our schema by `npm run openui:export`).
Mike source used as coding basis: NO
New dependencies introduced: @openuidev/react-lang 1.2.0 — MIT; @openuidev/lang-core 1.2.0 — MIT; transitive
@openuidev/devtools 0.3.1 — MIT, @openuidev/observability 0.0.4 — MIT; zod 4.x — MIT. Not used: @openuidev/cli (sends
telemetry), the hosted Thesys gateway (would send prompts to a third party); OpenUI's prebuilt chat UI (`react-ui`).
IP notes: Not legal advice. Licences read from the npm registry metadata on 2026-12-02.
