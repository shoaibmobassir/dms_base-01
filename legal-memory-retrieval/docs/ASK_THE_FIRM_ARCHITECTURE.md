# Ask the Firm architecture — in depth

How **Ask the Firm** (the KM desk) is built: scope → docket pin → intent → ACL-filtered evidence → one LLM answer (Azure OpenAI preferred, Bedrock fallback) → claim grounding on a different model → store → DMS envelope + panel. Shared core with the Assistant’s `ask_firm` tool; different entry, streaming, persistence, and UI.

> Companions: platform map [`SYSTEM_ARCHITECTURE.md`](SYSTEM_ARCHITECTURE.md); Assistant deep dive [`ASSISTANT_ARCHITECTURE.md`](ASSISTANT_ARCHITECTURE.md); product plan [`plan/15_km_desk_and_assistant_scale.md`](plan/15_km_desk_and_assistant_scale.md); docket + stored answers plan [`plan/19_ask_docket_and_stored_answers.md`](plan/19_ask_docket_and_stored_answers.md) (implemented); grounding plan [`plan/GROUNDING_ROADMAP.md`](plan/GROUNDING_ROADMAP.md); stored-answer test [`experiments/ask_saved_answers_test_2026-10-02.md`](experiments/ask_saved_answers_test_2026-10-02.md).
>
> Reviewed against the code on 2026-10-09 (branch `new_frontend_v2`, including uncommitted changes in `app/km/answer.py`, `app/km/profiles.py`, `app/grounding/compose.py`). §19 lists what is broken or missing today; §20 lists improvements and experiments.

---

## 1. What Ask the Firm is (and is not)

| | **Ask the Firm** | **Assistant** |
|--|------------------|---------------|
| Product job | KM desk: which matter, who, which docs, facts | Reasoning, drafting, review, long-doc work |
| UI | `/ask`, `/ask/:answerId` → `AskPage` | `/chat` → `ChatPage` |
| API | `POST /api/answers` (+ `/stream`) + `GET /saved*` | `POST /api/chat/sessions/{id}/messages` |
| Loop | **One pipeline** — no tool agent | Multi-round tool agent |
| Citations | Firm ids `DOC-` / `MTR-` / `MEM-` (+ span `[n]` after grounding) | Chat-local `doc-N` + chat grounding |
| Persistence | **`ask_answers`** (full grounded payload) + legacy `ask_history` index | Full chat sessions / messages |
| Reopen | `GET /api/answers/saved/{id}` — no model re-run | `GET /api/chat/sessions/{id}` |
| Bridge | Shared `app/km/` | Tool `ask_firm` calls `ask_the_firm(...)` (sync; no Ask cache) |

**North star:** given tens of thousands of documents across hundreds of matters, surface the **correct institutional knowledge** under **ACL before ranking**, then produce an **evidence-backed** answer — not “can an LLM talk about these PDFs?”

Ask answers: *which matters, which documents, who worked on it, what the records say.*  
Assistant answers: *draft, edit, review, reason across many / long documents* — and **calls Ask** when it needs the KM desk.

Ask only sees documents that belong to a **matter**. Documents whose home is a project or the personal library (plan 21 workspaces) are not in its evidence, because every passage query joins `permissions` on the chunk’s `matter_id`.

---

## 2. Big picture

```text
┌────────────────────────────────────────────────────────────────────────────┐
│  Browser SPA                                                               │
│  AskPage · AskComposer · AIAnswer / AIStreaming · KmPanel · AnswerContext  │
│  MatterBrief · DocumentPanelDrawer                                         │
│  frontend/src/api/ask.ts  →  getSavedAskById / getSavedAsk / useAskStream  │
└───────────────────────────────┬────────────────────────────────────────────┘
                                │ GET /api/answers/saved/{id}   (reopen)
                                │ GET /api/answers/saved?q=     (probe before a new ask)
                                │ POST /api/answers/stream      (fresh / refresh / follow-up)
                                │ SSE: evidence → key_finding → delta* → verifying → final
┌───────────────────────────────▼────────────────────────────────────────────┐
│  answers router  (app/api/routers/answers.py)                              │
│  rate limit → follow_up? → remember history → load saved? → KM → _publish  │
│  (_publish: metrics, DMS envelope, audit, ask_answers.save)                │
└───────────────────────────────┬────────────────────────────────────────────┘
                                │
┌───────────────────────────────▼────────────────────────────────────────────┐
│  app/km/answer.py                                                          │
│  gather_evidence (SQL, no LLM) → pack → commit reads → writer LLM          │
│  → validate citations → _finish (_ground) → panel mark_cited               │
└───┬──────────┬──────────┬──────────┬──────────┬──────────┬─────────────────┘
    │          │          │          │          │          │
    ▼          ▼          ▼          ▼          ▼          ▼
 scope.py   docket.py  intent.py  directory  passages   panel.py
 ACL SQL    pin appeal classify   matter     scoped /   KM desk
            / petition people/    cards +    unscoped   matters/
                       overview   people     retrieve   docs/people
                                     │
                     writer: app/llm/chat_gateway.py (Azure → Bedrock)
                     verifier: app/grounding (kimi-k2.5 on Bedrock by default)
```

Also: Assistant `ask_firm_tool` → **same** `ask_the_firm` (non-streaming), then remaps passages to `doc-N` for the chat agent. That path does **not** read or write `ask_answers`.

Infrastructure: Postgres+pgvector, Redis (rate limit + retrieval caches), the chat gateway, MiniLM embeddings and a local cross-encoder. No separate Ask microservice.

Writer and verifier are deliberately split:

| Role | Route | Default |
|------|--------|---------|
| Answer writer (sync JSON and stream) | Azure OpenAI when `AZURE_OPENAI_ENDPOINT` + key are set; else Bedrock Mantle | Deployment `DeepSeek-V4-Flash` (Bedrock: `zai.glm-5`) |
| Claim verifier | Bedrock when the id looks like `vendor.model` (not DeepSeek) and Bedrock is configured; otherwise Azure | `moonshotai.kimi-k2.5` |
| Embeddings / rerank | Local, not the gateway | MiniLM 384-d; `cross-encoder/ms-marco-MiniLM-L-6-v2` |

`ANSWER_PROVIDER=auto` (default) picks Azure if configured, then Bedrock. `azure` or `bedrock` forces that backend and yields `none` when it is not configured — Ask then uses the deterministic records fallback. Groq and Gemini are not on this path (see §18).

---

## 3. Entry points

### 3.1 HTTP — `app/api/routers/answers.py` (`/api/answers`)

| Method | Path | Role |
|--------|------|------|
| `POST` | `/api/answers` | Sync JSON — `ask_the_firm` (or stored answer if cache hit) |
| `POST` | `/api/answers/stream` | SSE — `ask_the_firm_stream` (what the SPA uses for fresh runs) |
| `GET` | `/api/answers/saved/{answer_id}` | Reopen one stored answer by id (owner + matter ACL re-checked) |
| `GET` | `/api/answers/saved?q=&scope=&scopeType=` | Lookup stored standalone answer by question + scope |
| `GET` | `/api/answers/history` | Recent answers — `ask_answers.recent` (fallback: legacy `ask_history`) |
| `DELETE` | `/api/answers/history/{id}` | Drop saved answer (or legacy history row) |
| `DELETE` | `/api/answers/history` | Clear all Ask history + saved answers for member |
| `GET` | `/api/answers/health` | Liveness |

**Request** (`AskRequest` in `app/api/schemas.py`):

```text
query: str
k: int = 10                    # accepted; KM uses its own internal k
scope: { type, value } | null  # type: matter | client | auto
refresh: bool = false          # drop the standalone row, re-run model + grounding
follow_up_of: str | null       # saved answer id this question follows
```

Both POSTs: `check_rate_limit` (`ask:{member_id}`, `rate_limit_ask_per_minute`, default 30) → optional follow-up rewrite → `ask_history.record` → serve saved **or** run KM → `_publish`.

Auth: `Depends(resolve_member)` (OIDC / API key / trusted `X-Member-Id` in dev).

### 3.2 Frontend

| Piece | Path | Role |
|-------|------|------|
| Routes | `/ask/:answerId?` | Empty desk vs reopen by id (`App.tsx`, lazy route) |
| Page | `frontend/src/pages/AskPage.tsx` | After a fresh run, `replace` to `/ask/{saved_id}`; Refresh bumps `runKey` |
| Empty desk | same page, no `q` and no id | Composer + starter ideas (`GET /api/chat/suggestions`) + last five recent questions |
| Composer | `components/ai/AskComposer.tsx` | Navigate to Ask URL; follow-ups pass `?follow=` |
| Client | `frontend/src/api/ask.ts` | `getSavedAskById`, `getSavedAsk`, `streamAsk`, `useAskStream`, history CRUD |
| Answer | `components/ai/AIAnswer.tsx` | Assembling, streaming, final Markdown, abstain, saved banner, copy answer / link, span chips |
| Context | `AnswerContext` (right column) | Cited sources first, then retrieved-but-unused; people; scope |
| Brief | `components/ai/MatterBrief.tsx` | Shown when exactly one matter card and the answer did not abstain |
| Panel | `components/ai/KmPanel.tsx` | Matters · Documents · People + “Continue in the Assistant” |
| Reader | `components/ai/DocumentPanelDrawer.tsx` | A document or span chip opens the rendered document beside the answer |

Layout with an answer open: recent questions (left) · answer (centre) · sources (right). Opening the document drawer hides the side columns. A follow-up shows an “In reply to” link back to `/ask/{follow_up_of}`. “Clear all” history asks for confirmation.

Phases in `useAskStream`: `idle` → `gathering` → `writing` → `verifying` → `done` | `error`.

**Client decision tree:**

| Situation | Transport |
|-----------|-----------|
| Open `/ask/{id}` | `GET /saved/{id}` only — no stream. 404 → error state |
| New `?q=` | `GET /saved?q=` first. Hit → navigate to `/ask/{saved_id}`. Miss → `POST /stream` |
| Server cache on stream | If a row exists, the stream emits `evidence` + `final` with `saved: true` and skips the model |
| Refresh (`runKey > 0`) | `POST /stream` with `refresh=true`. On `/ask/{id}` the client loads the stored question first, then refreshes it. **Currently loops — see §19.1** |
| Follow-up (`?follow=`) | Always `POST /stream` — no cache probe |

### 3.3 Assistant bridge

`app/chat/tools/firm_tools.py` → `ask_firm_tool` → `ask_the_firm` (sync). Schema: `ASK_FIRM` in `app/chat/tools/schema.py`.

- Timeout: `max(chat_tool_timeout_seconds, 75)` — the call includes retrieval, the writer (60 s gateway timeout) and grounding.
- Does **not** read or write `ask_history` / `ask_answers`.
- Returns a compact payload: `draft_answer`, `key_finding`, passages as `doc-N`, matters (≤8), people. DMS ids in the prose are rewritten to `doc-N` labels.
- `scope_not_found` → one retry unscoped with “(regarding {scope})” appended to the question.
- Afterwards the agent loads each quoted document’s full text into the turn’s doc store (`_load_passage_documents`) so chat grounding can check those citations. The Ask draft is therefore grounded twice: once inside Ask, once as part of the agent’s final prose (§20.3 E7).

---

## 4. Pipeline — stage by stage

Core orchestrator: `app/km/answer.py`.

### 4.1 `gather_evidence` (no LLM)

```mermaid
flowchart TD
  Q[Question + optional scope] --> S[resolve_scope]
  S -->|unresolved| A1[Abstain scope_not_found]
  S --> I[classify intent]
  I --> B{Scope kind?}
  B -->|matter| M[matter_cards + scoped_passages]
  B -->|client| C[client matter cards + optional passages]
  B -->|none + matter_list| L[client_named_in → cards]
  B -->|else unscoped| D[pin_docket]
  D -->|title match| M
  D -->|no docket / no title| R[resolve_matter]
  R -->|clear winner| M
  R -->|ambiguous / none| U[retrieve + rank_passages + candidates + people]
  M --> P[build_panel]
  C --> P
  L --> P
  U --> P
  P -->|empty all| A2[Abstain no_evidence]
  P -->|ok| E[Evidence bundle ready]
```

1. Empty query → `no_evidence`, done.
2. **`resolve_scope`** (`scope.py`) — structured `{type,value}`, `"Matter: …"` / `"Client: …"` prefixes, or inline matter codes.
3. **`classify`** (`intent.py`) → `KMIntent(people, overview, matter_list)` (regex; overview also if scoped and ≤3 words).
4. Unresolved scope → abstain `scope_not_found`.
5. Still unscoped: **`pin_docket`** **before** the stem resolver (§5.4).
6. Collect **matter cards** (≤3 for a matter, ≤12 for a client, ≤25 for a named client list), **people**, **passages**, **candidates** under ACL.
7. **`build_panel`** — KM desk payload.
8. Nothing usable → `no_evidence`.

Timings recorded: `scope_ms`, `docket_ms`, `resolver_ms`, `evidence_ms`, `panel_ms`, `engine` (unscoped only), later `llm_ms`, `first_token_ms`, `grounding_ms`, `total_ms`.

### 4.2 Pack evidence (`evidence.py`)

`g.context()` turns records into labelled blocks the LLM may cite:

- Matter cards → `[MTR-…]`
- People → `[MEM-…]` (plus “people connected to these matters” from the panel)
- Passages → `[DOC-…]` (chunk text + metadata)
- Candidate matters (unscoped, no card) — nearest records by name

A character budget keeps the prompt bounded. The ids that appear form the citation allow-list. A docket pin or scope adds a one-line scope note ahead of the question.

**Then the evidence transaction is committed** (`_end_reads`, uncommitted change). The writer can take a minute; a stream whose client disconnects used to leave its generator suspended inside `with connect()`, holding table locks for hours and blocking migrations. Reads now finish before any model call.

### 4.3 LLM answer (`app/llm/chat_gateway.py`)

| Path | Function | Shape | Gateway |
|------|----------|--------|---------|
| Sync | `_llm` | Strict JSON: `status`, `key_finding`, `answer`, `citations` (`json_mode`, 60 s, 3000 tokens) | `chat_complete` |
| Stream | `_stream_llm` | Plain text: `STATUS` / `KEY FINDING` / `---` / body (90 s) | `chat_stream` |

`preferred_provider()`: `ANSWER_PROVIDER` if `azure`/`bedrock` → else `DEFAULT_LLM_PROVIDER` → else Azure if configured → else Bedrock if configured → else `none`. Temperature 0. A registry URI such as `azureml://…/DeepSeek-V4-Flash/…` is aliased to the deployment name (`app/llm/azure_openai_client.py`, httpx against the OpenAI-compatible `/openai/v1` route — no Azure SDK).

If the gateway is unconfigured or the call fails, **`_fallback`** builds a deterministic answer from cards, people and passages (`status=fallback`, `provider=records` or `extractive_after_{provider}`). A stream that returns prose without the header is parsed as `answered` when the provider is `azure`/`bedrock`; it survives only if `_validate` finds allow-listed ids, otherwise the fallback replaces it (`replaced: true`).

Prompt rules (condensed): cite only evidence ids; `not_found` if the wrong matter; `insufficient` if the right matter but the fact is missing; overview intent covers parties, issues, status, docs and team; ≤~180 words unless overview / list.

### 4.4 Validate (`_validate`)

- Normalise `status`: `answered` | `not_found` | `insufficient`.
- Track **invented** ids (cited but not in the allow-list) in `invented_citations`; they are not kept as citations.
- A draft with no surviving citations (and not `not_found`) goes to the fallback.

### 4.5 Finish + grounding (`_finish` / `_ground`)

```text
validated LLM answer            (records fallback skips grounding)
        │
        ▼
_dedupe_key_finding             drop the finding when the body's first paragraph repeats it
        │
        ▼
if grounding_enabled:
    ground_answer(key_finding) ∥ ground_answer(answer)       ThreadPoolExecutor, 2 workers
    sources      = passages + matter blocks + person blocks + panel people
    full_sources = whole text of in-scope documents (≤25 docs, ≤400 000 chars)
                   via fetch_document_pages; packed sources if none loads
    verifier_llms(): first model supplies spans; consensus models can only veto
        │
        ├─ body [n] renumbered to continue after the key finding's spans
        ├─ unsupported / contradicted sentences removed; partial ones flagged
        ├─ nothing kept            → abstain not_supported_by_sources
        ├─ verifier raised         → abstain grounding_failed (fails closed)
        └─ grounding report (counts summed over finding + body)
        │
        ▼
_dedupe_key_finding again (after successful grounding)
mark_cited(panel, cited ids ∪ span document ids)
```

Sentence splitting (`compose._pieces`, uncommitted change) no longer breaks on a quoted clause number (`"3. Remuneration"`, `(2.1. Term`) or, on arrow lines, on `Section 5.` — previously such a sentence was verified as two half-sentences. `ground_answer` also gained a `non_claim` hook (units kept as written and never judged); only the Assistant uses it today.

Stream emits `verifying` **before** `_finish` so the UI can show a “checking sources” phase.

Plan 37 additions: table rows / CSV records are quotable units; a quote over 280 chars is narrowed to the clauses
holding the claim's figures (`verify.narrow`); spans carry the passage's `page_number`; an executed document is cited
instead of a draft stating the same element; ≤ 2 documents per statement; one `[n]` per passage across key finding
and body; afterwards `citations` is rebuilt from the shown answer (`shown_citations`), so nothing removed by the
check is still called cited.

### 4.6 Publish + store (`_publish`)

After a fresh run:

1. Latency histogram + breakdown by provider; `ABSTENTIONS` counter when abstained. The ask runs inside a tracing span `ask`.
2. Highlight hits → DMS fields (`format_dms_response`); failures here are swallowed.
3. Audit `ask` with prompt, scope, abstained, cited document ids, provider.
4. **`ask_answers.save`** (upsert) → `saved_id`. A store failure is logged; the answer still returns without `saved_id`.
5. SPA `onSaved` replaces the URL with `/ask/{saved_id}`.

A cache hit goes through `_publish_saved`: latency + audit (`saved: true`), no model, no re-grounding.

---

## 5. Scope, intent, resolver, docket

### 5.1 Scope (`app/km/scope.py`)

| Input | Outcome |
|-------|---------|
| Explicit `scope.type=matter` + value | Resolve code / id / title (prefix or trigram ≥ 0.45) under ACL |
| Explicit `client` | Matters for that client |
| `auto` / prefix in query | Parse `"Matter:…"`, `"Client:…"`, or matter codes |
| None | Unscoped path (docket pin → resolver → corpus retrieve) |

Exports `ACL_SQL` (matter: unrestricted or allowed, never denied) and `DOC_SQL` (document `visible_to`; narrows, never widens). Archived documents compile to an empty `visible_to` (migration `20261007c` restored that rule), so they drop out of every Ask query.

### 5.2 Intent (`app/km/intent.py`)

| Flag | Typical questions |
|------|-------------------|
| `people` | Who is on the matter / staffing / expertise (staffing verbs only — “drafted” stays document-answerable) |
| `overview` | Explain / summarise / status / brief |
| `matter_list` | What matters for client X |

Intent steers which directory queries run and how the prompt is framed — it never invents evidence.

### 5.3 Resolver (`app/km/resolver.py` + `profiles.py`)

When unscoped, without a docket pin, and the question looks matter-specific:

1. IDF lexical match over matter titles / parties / codes.
2. Vector match on `matter_profiles` embeddings.
3. Thresholds (`RESOLVE_MIN` / margin) and clustering → clear winner, or **candidates** for the model and UI.

Profile text (uncommitted change): code, title, client, parties, practice area, facts, issues, **distinct titles of live documents (archived excluded, at most 12)**, argument issues. Before this, duplicate uploads and copies could drown a matter’s identity. **Profiles must be rebuilt** (`python scripts/build_matter_profiles.py`) for the change to take effect on existing matters.

### 5.4 Docket pinning (`app/km/docket.py`) — before stem resolve

Lawyers name proceedings as phrases (`Appeal No. 163 of 2018`, `APL. 163 of 2018`, `Civil Appeal 10046 of 2025`, `Petition 310/MP/2026`), not bags of stems. Stem matching alone can tie two matters that share filing titles.

1. Parse the **first** appeal / petition in the question (`parse_docket`; also on `ParsedQuery.docket` for retrieval eval visibility — fusion weights unchanged).
2. Match the phrase against **matter titles** under ACL.
3. One title hit → scope to that matter (`method=docket`). Document-title hits on other matters become `docket_copies`, not evidence.
4. No title match → stem resolver.

---

## 6. Evidence sources

### 6.1 Directory (`directory.py`)

- **`matter_cards`** — title, code, client, opposing party, status, forum, facts / issues, team, documents, deadlines — ACL-filtered.
- **`people_search`** — members by expertise / role / office, or team on a matter. Also used for “experts” (score ≥ 1.0) on non-people questions.

### 6.2 Passages (`passages.py`)

| Mode | Mechanism |
|------|-----------|
| **Scoped** | In-matter BM25 (`tsv`, top 60) + exact vector distance (top 60) + optional overview opening chunks → CE rerank → per-doc cap |
| **Unscoped** | `app.retrieval.engine.retrieve` (hybrid fusion, `MATTER_SCOPE`, CE as configured) then `rank_passages`. If the engine narrows to 1–2 matters, their cards are added |

ACL is applied **in SQL before ranking** (`ACL_SQL AND DOC_SQL`).

### 6.3 Panel (`panel.py`) — KM desk UI

`build_panel` assembles three columns, each row with a **why**:

- **Matters** — asked, evidence, similar, related (via `relationships`)
- **Documents** — from evidence; `mark_cited` flags the ones the answer used
- **People** — matter teams (lead first), authors, experts

Sent in the `evidence` SSE event so it renders before the answer. “Continue in the Assistant” opens `/chat?matter={top matter}&q={question}` (a new chat). Chips: `DOC-` and `[n]` open the document drawer; `MTR-` → `/matters/{id}`; `MEM-` → `/people/{id}`.

---

## 7. Stored answers and history

### 7.1 `ask_answers` (`app/km/ask_answers.py`)

| Concern | Behaviour |
|---------|-----------|
| Unique key | `(member_id, query, scope, scope_type, follow_up_of)` — upsert |
| Written | End of `_publish` |
| Read | `load` (standalone only) / `load_by_id` (owner). **Matter** ACL re-checked over panel matters, cards, sources and resolved scope |
| Lost matter ACL | Row deleted, 404 |
| Document ACL | **Not re-checked** — see §19.2 |
| Content changes | **Not detected** — a saved answer stays as it was when asked (§19.3) |
| Refresh | Deletes the standalone row, then re-runs (new id — §19.1) |
| Response flags | `saved_id`; `saved: true` and `answered_at` when served from the store |

### 7.2 `ask_history` (legacy index)

Still recorded on every ask. `GET /history` prefers `ask_answers.recent` and falls back to `ask_history` only when the member has no saved rows. Clicks open `/ask/{id}`.

### 7.3 Follow-ups (`app/km/follow_up.py`)

| Concern | Behaviour |
|---------|-----------|
| Request | `follow_up_of` = earlier `saved_id` (UI `?follow=`). Missing / ACL-denied previous → 404 |
| Retrieval question | `standalone_question(earlier, new)` = `"{earlier} Follow-up: {new}"`; `earlier` is the previous `retrieval_query` when present, so a chain keeps its topic. >400 chars: first and last 200 |
| Scope | Explicit scope wins; else the earlier answer’s scope |
| Cache | Never served from the store |
| Storage | Own row keyed by `follow_up_of`; `query` = member wording, `retrieval_query` = folded question, `follow_up_query` = previous question |

---

## 8. Response envelope

| Field | Meaning |
|-------|---------|
| `query` | Member’s question (follow-ups keep their short form) |
| `answer` / `key_finding` | Full prose + one–two sentence finding |
| `citations` | Allowed `DOC-` / `MTR-` / `MEM-` ids |
| `invented_citations` | Ids the writer cited that were not in the evidence |
| `span_citations` | Verified `[n]` spans (quote, offsets, chunk, support) |
| `grounding` | Claim report (`checked` / `supported` / `partial` / `contradicted` / `removed`, removed statements) |
| `status` | `answered` \| `not_found` \| `insufficient` \| `fallback` |
| `abstained` / `reason` | `scope_not_found`, `no_evidence`, `no_matching_matter`, `partial_evidence`, `not_supported_by_sources`, `grounding_failed` |
| `provider` / `model` | `azure` / `bedrock` + model id; fallback `records` / `extractive_after_*`; `none`; `error` |
| `people` / `matter_cards` | Structured evidence |
| `hits` → `sources` | Highlighted passages (≤380 chars), cited first |
| `panel` | KM desk columns |
| `resolved_scope` / `resolution` / `km_intent` | Scope + resolver + intent |
| `docket` / `docket_copies` | Proceeding pin + copy matters |
| `saved_id` / `saved` / `answered_at` | Store key / served from store / when grounded |
| `follow_up_of` / `follow_up_query` / `retrieval_query` | Follow-up lineage |
| `matchedMatters` / `tags` / `structured_citations` | DMS portal fields |
| `latency_ms` | Timings (§4.1) |

---

## 9. SSE protocol (`POST /api/answers/stream`)

Wire: `data: {json}\n\n`, terminator `data: [DONE]`.

| Event | When | UI |
|-------|------|-----|
| `evidence` | After `gather_evidence` (router reshapes `hits` → ≤8 highlighted `sources`) | `gathering` → sources + KmPanel |
| `key_finding` | Header parsed | Finding banner, `writing` |
| `delta` | Body chunks | `writing` |
| `verifying` | Before `_finish` | `verifying` |
| `final` | Complete envelope; `replaced=true` if fallback replaced the draft | `done` |
| `error` | Router catch (`type(exc).__name__` only) | `error` |
| `[DONE]` | End | close |

Saved fast path: `evidence` (`saved: true`) → `final` (`saved: true`, `replaced: false`) → `[DONE]`. Sync `POST /api/answers` returns the `final` envelope only.

---

## 10. Ask UI vs Assistant `ask_firm`

| Concern | Ask UI | Assistant tool |
|---------|--------|----------------|
| Transport | SSE or GET saved | Sync tool JSON |
| Scope | URL / composer `{type,value}` | String `scope`; retried unscoped on `scope_not_found` |
| Store | `ask_answers` + history | Not written |
| Envelope | Full DMS + panel + sources | Draft, passages → `doc-N`, matters, people |
| Grounding | Inside `_finish` | Inside Ask **and** again on the agent’s final prose |
| Rate limit | `rate_limit_ask_per_minute` | Chat rate limit + tool timeout ≥75 s |
| Follow-ups | `follow_up_of` | Next message in the thread |

---

## 11. ACL and safety

| Layer | Mechanism |
|-------|-----------|
| AuthN | `resolve_member` |
| Matter ACL | `permissions` compiled from access mode, grants, screens: unrestricted OR allowed; never denied |
| Document ACL | `visible_to` (Private / Restricted / archived = nobody) — narrows matter ACL |
| Citation honesty | Citations ⊆ evidence ids; invented ids tracked and dropped |
| Claim honesty | `ground_answer` on a different model; fails closed |
| Stored-answer ACL | Owner + matter ACL on every read (document ACL gap: §19.2) |
| Abstention | `not_found` / `insufficient` / empty over invented matters |
| Locks | Evidence reads committed before the model call |
| Rate limit / audit | Per-member throttle; `ask` audit events with cited ids |

**Invariant:** restricted matters/docs never enter cards, passages or the panel for an unauthorised member. The model never receives secrets to “not mention.”

---

## 12. Configuration

| Setting | Default | Effect |
|---------|---------|--------|
| `answer_provider` | `auto` | Azure if configured, else Bedrock; `azure` / `bedrock` force |
| `azure_openai_endpoint` / `_api_key` | empty | Both required for the Azure writer |
| `azure_openai_deployment` | `DeepSeek-V4-Flash` | Writer on Azure |
| `bedrock_model` | `zai.glm-5` | Writer on Bedrock |
| `aws_bearer_token_bedrock` / `bedrock_region` | empty / `us-east-1` | Bedrock writer fallback and Mantle verifier |
| `grounding_enabled` | `true` | Claim gate |
| `grounding_verifier_model` | `moonshotai.kimi-k2.5` | Verifier (must differ from writer) |
| `grounding_consensus_models` | empty | Extra veto verifiers (tested in v4, not deployed) |
| `grounding_verify_batch` | `6` | Units per verifier call |
| `rate_limit_ask_per_minute` | `30` | Throttle |
| `use_engine_v2` | `true` | Unscoped `retrieve()` |
| `embedding_provider` | `minilm` | Do not switch without schema change + full re-embed |
| `FUSION_POLICY` / `MATTER_SCOPE` | `p55_repair_ce_protect` / `hard` | Unscoped retrieval only |

---

## 13. How Ask connects to everything

```text
Ask the Firm
  ├─ Identity / ACL ──── SQL filters on every card / passage / panel / saved-answer read
  ├─ Docket pin ──────── proceeding phrase → matter title before stem resolve
  ├─ Directory ───────── matters, team, people, deadlines
  ├─ Passages ────────── scoped BM25+vector+CE; or firm-wide retrieve()
  ├─ Resolver ────────── unscoped disambiguation (+ matter_profiles)
  ├─ Panel ───────────── Matters / Documents / People desk
  ├─ Stored answers ──── ask_answers (reopen without re-grounding)
  ├─ Follow-ups ──────── inherit scope + fold prior question into retrieval
  ├─ Chat gateway ────── Azure writer (DeepSeek-V4-Flash) → Bedrock fallback
  ├─ Grounding ───────── kimi-k2.5 verifier; full document text for absences
  ├─ Format / audit ──── DMS envelope; metrics; tracing
  ├─ Redis ───────────── rate limits, retrieval caches (ACL-epoch keyed)
  ├─ Postgres ────────── firm graph, chunks, ACL, ask_answers, ask_history
  └─ Assistant ───────── ask_firm reuses ask_the_firm (no Ask cache)
```

---

## 14. Worked examples

### Scoped fact

*Scope: matter MTR-… · “What is the Long Stop Date?”*

1. `resolve_scope` → that matter; intent is a fact question.
2. `matter_cards` + `scoped_passages` hit the SPA clause; panel lists matter, SPA, team.
3. Reads committed; writer answers with `(DOC-…)`; validate; ground → `[n]` spans; `status=answered`.
4. `_publish` stores the row; UI navigates to `/ask/{saved_id}`. Reload → GET saved, no model call.

### Docket pin (Appeal 163 of 2018)

*“Appeal No. 163 of 2018, have we prepared a brief note of arguments?”*

1. `pin_docket` locks the matter whose **title** contains the appeal phrase.
2. Copies of the same filings on another client matter appear only in `docket_copies`.
3. Scoped passages answer from that matter only.

### Follow-up

*On `/ask/{id}`: “Who leads that matter?”* → retrieval question = earlier question + “Follow-up: …”, scope inherited, fresh stream, new row keyed by `follow_up_of`.

### Abstain

Unresolvable scope → `scope_not_found`, no LLM. Right matter, fact missing → `insufficient` or grounding removes the claim. Loses matter access → GET saved 404.

---

## 15. File map

```text
app/km/
  answer.py          # ask_the_firm, ask_the_firm_stream, gather_evidence, _end_reads, _finish, _ground
  scope.py           # resolve_scope, ACL_SQL, DOC_SQL
  docket.py          # parse_docket, pin_docket, docket_scope_note
  intent.py          # classify → KMIntent
  directory.py       # matter_cards, people_search
  passages.py        # scoped_passages, rank_passages
  panel.py           # build_panel, mark_cited
  evidence.py        # pack, blocks, evidence_ids
  resolver.py        # resolve_matter
  profiles.py        # matter_profiles text + embeddings
  ask_answers.py     # save / load / load_by_id / recent / drop
  ask_history.py     # question-only index (legacy)
  follow_up.py       # standalone_question, inherited_scope, load_previous
app/api/routers/answers.py
app/api/schemas.py               # AskRequest, AskScope
app/answers/format.py            # DMS envelope
app/answers/generate.py          # legacy path, not mounted on /api/answers (§18)
app/llm/chat_gateway.py          # preferred_provider, chat_complete, chat_stream
app/llm/azure_openai_client.py   # httpx OpenAI-compatible client
app/llm/bedrock_client.py        # Mantle client
app/grounding/                   # compose.ground_answer, verify, verifier_llm(s)
app/chat/tools/firm_tools.py     # ask_firm → ask_the_firm
app/chat/tools/document_tools.py # fetch_document_pages (grounding full text)
app/retrieval/engine*.py         # unscoped retrieve
frontend/src/pages/AskPage.tsx
frontend/src/api/ask.ts
frontend/src/components/ai/{AskComposer,AIAnswer,KmPanel,MatterBrief,DocumentPanelDrawer}.tsx
evals/km_live_eval.py · evals/build_km_live.py
evals/grounding_eval.py          # ask + chat surfaces
evals/ask_store_check.py         # stored-answer HTTP check
evals/ask_refresh_loop_check.cjs # browser Refresh-loop check
tests/test_ask_the_firm.py · test_ask_docket_and_saved.py · test_ask_follow_up.py
tests/test_km_panel.py · test_firm_tools.py · test_grounding.py
frontend/e2e/ask.spec.ts
```

---

## 16. Evals and current numbers

| Harness | Measures | Last result |
|---------|----------|-------------|
| `evals/ask_quality_eval.py` (n=75, plan 37) | Lawyer's view: fact, guarded questions, **what the viewer paints** (viewer's own `findQuote.ts` on pdf.js text, table view for sheets), phantom "cited" documents, off-matter panel rows, reading load, latency | 2026-11-01: highlight found 58 → 100 %, fact shown on opening a citation 64 → 98 %, phantom cited 87 % → 0, off-matter panel rows 3.7 → 0, guarded 74 → 95 %, fact accuracy 100 %, total p50 6.4 s |
| `evals/scoped_rerank_bench.py` (n=80) | In-scope passage recall@14 and cross-encoder time per setting (interleaved) | 40 × 700 chars: 736 → 429 ms p50, recall unchanged (adopted) |
| `evals/km_live_eval.py` (n=109) | Matter hit, grounded, facts, people, no leak, panel recall, latency | **109/109** on 2026-09-28, all on Bedrock (pre-Azure). Total p50 12.8 s / p95 24.6 s; evidence p50 0.3 s / p95 1.7 s; writer p50 4.3 s / p95 14.7 s; grounding + rest p50 ≈ 7.0 s / p95 ≈ 17.9 s |
| `evals/grounding_eval.py` (41 q) | Shown-as-supported precision, unverified shown, fact recall | Ask v5: 0.949 shown-as-supported, 14.9 % unverified shown, fact recall 0.804, p50 17.9 s (2026-09-27) |
| `evals/ask_store_check.py` + `ask_refresh_loop_check.cjs` | Store, reopen, ACL on reopen, Refresh | Store OK; **Refresh loop open** (2026-10-02) |
| `tests/test_ask_*`, `test_km_panel`, `test_firm_tools` | Pipeline, docket, store, follow-up, panel, bridge | 60 passed across the Ask suites (last CHANGELOG entry) |
| `frontend/e2e/ask.spec.ts` | Streamed UX; reopen by id without POST | not re-run in this review |

Retrieval quality for the **unscoped** path rolls up through `evals/retrieval_eval.py`. Missing gold docs are a retrieval bug, not an LLM bug.

Two warnings about these numbers: the KM live set is **saturated** (100 % — it can no longer show improvement), and **no Ask eval has been run with the Azure DeepSeek writer** that is now the default.

---

## 17. Mental model to keep

1. **Ask is retrieve-then-answer once; Assistant is a tool loop that can call Ask.**
2. **Evidence before language** — `gather_evidence` never calls the LLM; empty evidence abstains; reads are committed before the model runs.
3. **Citations ⊆ packed evidence** — invented ids die in `_validate`.
4. **ACL in SQL** — matter and document ACL before ranking.
5. **Panel is part of the product** — Matters / Documents / People with reasons.
6. **Grounding fails closed** and checks absences against whole documents.
7. **Writer ≠ verifier** — Azure DeepSeek drafts, Bedrock Kimi checks.
8. **`ask_answers` freezes the grounded answer**; Refresh and follow-ups are the only re-run paths.
9. **Docket phrases pin by matter title before stem resolve.**
10. **One KM core for both surfaces** — don’t fork the pipeline.

---

## 18. Not this pipeline

`POST /api/answers` does not call `app/answers/generate.answer_question`. That older retrieve-then-answer helper (Azure / Bedrock / Groq / Gemini / extractive, `DOC-` citations only, no docket, panel, store or grounding) is still used by `evals/answer_eval.py` and `scripts/test_firm_demo.py`. The Assistant has its own Gemini → Groq fallback after the gateway; it does not write Ask answers.

---

## 19. Known issues (2026-10-09)

### 19.1 Refresh loops forever (severe, open since 2026-10-02)

`useAskStream` sets `refresh = runKey > 0` and `runKey` is never reset. The router deletes the standalone row before re-running (`_drop_saved`), so the re-saved answer gets a **new id**; `onSaved` navigates to it, `answerId` changes, the effect re-runs still in refresh mode, and so on — a full writer + grounding call every ~10 s until the tab closes. It also breaks any link shared before a refresh.

Fix: in `answers.py` skip only the *read* on refresh (the upsert keeps the id); in `ask.ts` make refresh one-shot (`lastRunKey` ref). Verify with `evals/ask_refresh_loop_check.cjs` (expect one POST, unchanged id).

### 19.2 Saved answers skip the document ACL

`_row_to_payload` re-checks matter visibility only. A document made Private / Restricted or archived after the answer was saved still shows its quotes, spans and sources to a member who can see the matter. Fix: collect `DOC-` ids from `citations`, `span_citations` and `sources`, check them with `DOC_SQL`, and treat any loss as “re-run needed” (or strip them and mark the answer stale). An answer with no matters at all passes the check today (`member_can_see` returns `True` for an empty set).

### 19.3 Saved answers never go stale

A new document, a new version, or an edited matter record does not invalidate a stored answer. The lawyer sees “Saved answer — not re-run” with no signal that the records changed.

### 19.4 Smaller gaps

- Refresh is offered only on a saved view, not right after a fresh answer.
- During a refresh from `/ask/{id}` the heading shows “…”.
- `ask_history` is still written beside `ask_answers` (dual write, legacy fallback).
- Docket parsing takes only the first proceeding in the question.
- Matter-profile change needs a rebuild to apply to existing matters (§5.3).
- Project / library documents are invisible to Ask (§1); there is no “collection” scope.
- Stream errors return only the exception class name; there is no request id to correlate with logs.

---

## 20. Improvements and experiments

Each experiment must name its metric and baseline, be recorded in `docs/experiments/`, and add a `CHANGELOG.md` entry with numbers. Retrieval changes also run `evals/retrieval_eval.py` (Hit@10 + MRR must not regress).

### 20.1 Fix first (correctness)

| # | Change | Done when |
|---|--------|-----------|
| F1 | Refresh loop + stable id (§19.1) | `ask_refresh_loop_check.cjs`: one POST per click, same id; new unit test for refresh keeping `saved_id` |
| F2 | Document ACL on saved reads (§19.2) | Test: make a cited doc Private → reopen returns 404 / stale for the non-owner |
| F3 | Commit the `_end_reads`, profile and sentence-split changes with tests, then rebuild profiles | `pytest tests/` green; KM live re-run; `pg_stat_activity` shows no `idle in transaction` during a cancelled stream |
| F4 | Re-baseline on the Azure writer | KM live + grounding eval with `DeepSeek-V4-Flash`, compared with the 2026-09-28 Bedrock numbers |

### 20.2 Product improvements

| # | Idea | Why |
|---|------|-----|
| P1 | **Staleness marker** — store a fingerprint (max `documents.updated_at` / version ids / matter `updated_at` of cited matters, plus `knowledge_version`) on save; on reopen show “Records changed since this answer — Refresh” | Fixes §19.3 without re-running every reopen |
| P2 | **Answer feedback** (correct / wrong matter / missing fact / bad citation) stored with the row | Turns real use into new gold questions for the saturated eval |
| P3 | **Collections scope** — Ask over a project, library folder or curated set (GROUNDING_ROADMAP WS4) | Ask is blind to non-matter documents today |
| P4 | **Share an answer** with a colleague, re-checked against *their* ACL | Answers are per-member; KM output is often passed on |
| P5 | Retire `ask_history` after migrating old rows | Removes the dual write and the fallback branch |
| P6 | Stream verified sentences as they clear (or show the draft dimmed and replace sentence by sentence) | Perceived latency: today the lawyer waits ~7 s after writing ends |
| P7 | Multiple dockets in one question → pin all, or ask which | “Compare Appeal 163/2018 and Appeal 10046/2025” |
| P8 | Request id on every SSE `error` and in audit | Debuggable failures |

### 20.3 Experiments

| # | Experiment | Hypothesis | Metric / gate |
|---|-----------|------------|---------------|
| E1 | **Harder KM gold set** (v2): follow-up chains, multi-docket, false premise, absence (“did we ever file X?”), cross-matter comparisons, renamed / archived documents, Private documents | 109/109 hides regressions | New set where the current system scores < 90 %; becomes the gate |
| E2 | **Writer bake-off** on Ask: DeepSeek-V4-Flash vs GLM-5 vs Kimi-K2.5 (verifier fixed, ≠ writer) | Writer choice moves fact recall and the share of sentences grounding removes | Fact recall, `removed`/`checked`, shown-as-supported, `first_token_ms`, cost per answer |
| E3 | **Grounding latency**: cache verdicts by (claim text, source chunk hash); skip the LLM for claims a deterministic check proves (exact quote, figure / date match against a single span); batch size 6 vs 12 vs 0 | Most of the ~7 s p50 is repeat or trivial checks | Grounding p50 / p95 down ≥ 40 % with shown-as-supported within noise (±1.5 pts) |
| E4 | **Record-only claims**: ground `MTR-` statements against structured fields (deterministic field match) instead of the LLM judge | Record sentences are the weakest category (−5–7 pts unverified shown) | “Unverified shown” on Ask ≤ 10 % |
| E5 | **Extract-then-write**: the writer first outputs claim + quote pairs, then prose built from verified claims | Fewer removed sentences, cheaper verification | Removed / checked, fact recall, total latency |
| E6 | **Follow-up rewriting**: string concat vs LLM standalone rewrite vs earlier answer’s cited doc ids as a retrieval prior | Concat drifts on long chains and pronoun-heavy follow-ups | Follow-up slice of E1: matter hit, fact recall |
| E7 | **Single grounding for the Assistant bridge**: `ask_the_firm(..., ground=False)` inside `ask_firm`, relying on chat grounding of the final prose | The draft is grounded twice today | Assistant turn latency −(grounding_ms) with chat grounding precision unchanged |
| E8 | **Bridge cache**: let `ask_firm` reuse a fresh (non-stale, P1) `ask_answers` row for the same member + question + scope | Repeated firm questions in chat pay full cost | Hit rate; no ACL test regressions |
| E9 | **Intent router**: regex `classify` vs an LLM JSON router (GROUNDING_ROADMAP WS3), cached | Regex misses paraphrases, false premises and public-law questions | Router test set accuracy; KM v2 pass rate |
| E10 | **Resolver after the profile change**: before / after rebuild, plus profile text variants (with / without document titles, with deadlines) | Duplicate titles were causing ties | `lead_unscoped` + `paraphrase_lowercase` slices, `resolution.method == ambiguous` rate |
| E11 | **Scoped passage tuning**: CE on / off, BM25 vs vector top-k 60 vs 30, per-doc cap, overview opening chunks | Scoped evidence p95 1.7 s may be cut without losing facts | Fact recall, evidence p95 |
| E12 | **Abstention calibration**: questions with answers just outside the evidence | Writer may answer `insufficient` too often or too rarely | Precision / recall of `not_found` and `insufficient` vs gold |

Suggested order: F1–F4 → E1 (a gate that can move) → E2 and E3 (biggest quality and latency levers) → P1 + P2 → the rest. Do not tune global fusion for Ask (rule: typed ablation only); keep scoped changes inside `app/km/`.

---

## 21. Plan 37 (2026-11-01): exact highlights, valid references

Plan: `docs/plan/37_ask_exact_highlights_and_retrieval.md` (branch `ask-answer-trust`). What changed in the flow:

| Stage | Before | After |
|---|---|---|
| Quote unit | Sentence; a table had no sentence ends, so the whole table was one "quote" | Sentence, table row or CSV record; long sentences narrowed to the clauses with the claim's figures |
| Page | `null` for passage spans | Chunk `page_number`; viewer searches that page first |
| Viewer matching | Exact, else 14/9/6-word window **widened to the quote's length** (random paint) | Exact, else word alignment (Smith–Waterman); only aligned words painted; nothing below 70 % |
| Spreadsheets | Rendered PDF with clipped cells | "Table" view from extracted text, cited row marked |
| Document chip | First span of the document, else the search snippet highlighted | Every verified passage from that document behind the switcher; an uncited document opens unmarked ("Not cited in this answer") |
| `citations` | The writer's list, including removed statements | Rebuilt from the shown answer |
| Panel (one matter asked) | + resolver runners-up ("a matter like this one") + their teams + firm experts | The matter, its team, its documents; recorded relationships only; runners-up only if nothing was settled or similar matters are asked for |
| Resolver index | One per process (second firm → HTTP 500 for 5 min) | One per firm |
| Stored answers | Replayed forever | `answer_version`; older answers re-run when asked again |
| Scoped rerank | CE over all candidates × 1,200 chars | RRF top 40 × 700 chars |

Next (plan 37 §E): a connections graph preview (client → matters → documents → people + recorded relationships),
ACL-filtered like the panel, under the answer and on the matter page.
