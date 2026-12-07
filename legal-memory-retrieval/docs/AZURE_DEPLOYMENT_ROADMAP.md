# Azure deployment plan — Beta 1 (Assistant off)

End-to-end plan to deploy `legal-memory-retrieval` on Azure for the **first firm beta**.

**Beta product decision:** **Ask the Firm is on. The Assistant (`/chat`, tool agent) is off.**  
Drafting / multi-step review / long-doc agent work ships later. Institutional KM Q&A, DMS browse, upload → index, and ACL stay in scope.

Companions: [`SYSTEM_ARCHITECTURE.md`](SYSTEM_ARCHITECTURE.md), [`ASK_THE_FIRM_ARCHITECTURE.md`](ASK_THE_FIRM_ARCHITECTURE.md), [`ASSISTANT_ARCHITECTURE.md`](ASSISTANT_ARCHITECTURE.md).

This document replaces the earlier all-features Azure sketch. It is infrastructure + beta scope, not a retrieval-weight change.

---

## 0. Beta scope at a glance

| Surface | Beta 1 | Notes |
|---------|--------|--------|
| Sign-in (Entra OIDC) | **On** | Required by `ENV=production` |
| Home | **On** | Ask history; hide Assistant / recent chat shortcuts |
| **Ask the Firm** (`/ask`, `/api/answers`) | **On** | Core AI product for beta |
| **Assistant** (`/chat`, `/api/chat`) | **Off** | Unmount API + hide nav / routes / deep links |
| Matters / Clients / People | **On** | Firm write/read layer |
| Documents + upload + versions | **On** | Queue ingest + ClamAV |
| Exact PDF view (Gotenberg) | **On** | Internal only |
| Calendar + ICS feed | **On** | |
| Arguments / Knowledge browse | **On** | |
| Search / retrieval API | **On** | Powers Ask + document search |
| Settings / Admin / Access / Audit | **On** | Least privilege for pilot users |
| Word add-in / drafting agent / batch review agent | **Off or hidden** | Tied to Assistant workflows; leave APIs unadvertised |
| Universal source sync (Drive/Graph) | **Off** | `SOURCES_SYNC_ENABLED=false` already |
| Legacy projects / activity | **Off** | `ENABLE_LEGACY_PROJECTS=false` already |
| Caselaw research plane | **Defer** | Not required for KM desk beta |

```text
Beta lawyer path
  Entra login → Home → Ask the Firm (SSE) → citations from ACL’d evidence
                 → Matters / Documents / Calendar as the DMS
                 → Upload → ClamAV → worker → MiniLM embed → searchable
```

---

## 1. Target architecture (all Azure services)

One region. Private VNet. **Azure Container Apps** for process-shaped workloads. Managed PaaS for data and identity.

```text
                              Internet (firm users)
                                      │
                        ┌─────────────▼──────────────┐
                        │ Azure Front Door + WAF     │
                        │ TLS · SSE-friendly timeout │
                        │ no cache on /api /ui auth  │
                        └─────────────┬──────────────┘
                                      │
                        ┌─────────────▼──────────────┐
                        │ Container Apps Environment │
                        │ (VNet injected)            │
                        │                            │
                        │  ● api          :8000  ◄── external HTTPS
                        │  ● ingest-worker       ◄── no ingress
                        │  ● migrate (job)       ◄── pipeline only
                        │  ● seed/embed (job)    ◄── optional one-shot
                        │  ● gotenberg    :3000  ◄── internal only
                        │  ● clamav       :3310  ◄── internal only
                        └──────┬───────────┬─────────┘
                               │           │
              private endpoints│           │ user-assigned managed identity
                               │           │
          ┌────────────────────▼──┐   ┌────▼─────────────────────┐
          │ Data plane            │   │ Control / secrets / AI   │
          │ PostgreSQL Flexible   │   │ Key Vault                │
          │   + pgvector + HNSW   │   │ Container Registry (ACR) │
          │ Cache for Redis (TLS) │   │ Blob Storage (firmos)    │
          │                       │   │ Azure OpenAI (Ask)       │
          │                       │   │ Log Analytics            │
          │                       │   │ Application Insights     │
          │                       │   │ Microsoft Entra ID       │
          └───────────────────────┘   └──────────────────────────┘
```

### 1.1 Complete Azure service catalog

| # | Azure service | Role in this product | Beta |
|---|---------------|----------------------|------|
| 1 | **Resource Group** | One RG per env (`dev`, `beta`/`prod`) | Required |
| 2 | **Virtual Network + subnets** | ACA infrastructure + private endpoints | Required |
| 3 | **Private DNS zones** | Resolve Postgres, Redis, Blob, Key Vault, OpenAI privately | Required |
| 4 | **Azure Container Registry** | Holds the API image (SPA + MiniLM + CE baked in) | Required |
| 5 | **Container Apps Environment** | Hosts api, worker, gotenberg, clamav, jobs | Required |
| 6 | **Container App — `api`** | FastAPI + SPA `/ui`; Ask SSE; DMS APIs | Required |
| 7 | **Container App — `ingest-worker`** | `python -m app.workers.ingest` | Required |
| 8 | **Container Apps Job — `migrate`** | `python scripts/migrate.py` before traffic | Required |
| 9 | **Container Apps Job — `corpus-seed`** | Optional ingest + embed of dummy-firm / pilot dump | Optional |
| 10 | **Container App — `gotenberg`** | Office → PDF for exact view | Required if exact view ships |
| 11 | **Container App — `clamav`** | `MALWARE_SCANNER=clamd` (production gate) | Required |
| 12 | **Azure Database for PostgreSQL Flexible Server** | Firm data, chunks, vectors, ACL, Ask history | Required |
| 13 | **Azure Cache for Redis** | Retrieval / embedding cache; readiness dependency | Required |
| 14 | **Azure Blob Storage** | Document originals + renditions (`OBJECT_STORE`) | Required |
| 15 | **Azure Key Vault** | DB URL, OIDC secret, token encryption, OpenAI key | Required |
| 16 | **User-assigned Managed Identity** | ACR pull, KV secrets, Blob, optional OpenAI | Required |
| 17 | **Azure OpenAI** | Ask writer (+ optional grounding verifier) | Required for LLM Ask |
| 18 | **Microsoft Entra ID** | OIDC authorization code + PKCE | Required |
| 19 | **Azure Front Door (Standard) + WAF** | Public hostname, TLS, WAF, long origin timeout | Required |
| 20 | **Log Analytics Workspace** | Central logs | Required |
| 21 | **Application Insights** | Traces via `OTEL_EXPORTER_OTLP_ENDPOINT` | Required |
| 22 | **Azure Monitor alerts** | Ready / OOM / ingest lag / OpenAI 429 | Required before cutover |
| 23 | **Azure Bastion** (or jump Container App) | Operator access to private Postgres/Redis | Recommended |
| 24 | **Microsoft Defender for Cloud / Storage** | Platform posture; does **not** replace ClamAV | Recommended |
| 25 | **Azure Policy / budget alerts** | Cost + region lock | Recommended |
| 26 | **GitHub Actions or Azure DevOps** | Build → ACR → migrate job → revision | Required |
| 27 | **Azure Files** | Only if Blob backend is deferred (pilot mount) | Escape hatch |
| 28 | **AKS / Neo4j / Kafka / OpenSearch** | Explicitly **out** of beta | Deferred |

### 1.2 Runtime process → Azure mapping

| Process today (`docker-compose`) | Azure | Ingress |
|----------------------------------|-------|---------|
| `uvicorn app.api.main:app` | Container App `api` | External via Front Door |
| `python -m app.workers.ingest` | Container App `ingest-worker` | None |
| `pgvector/pgvector:pg16` | PostgreSQL Flexible Server 16 | Private endpoint only |
| `redis:7-alpine` | Azure Cache for Redis | Private endpoint, TLS (`rediss://`) |
| `gotenberg/gotenberg:8` | Container App `gotenberg` | **Internal only** |
| ClamAV daemon (not in compose today) | Container App `clamav` | **Internal only** |
| MinIO / local `data/object_store` | Blob container `firmos` | Private endpoint |
| Bedrock / Groq / Gemini | Azure OpenAI deployments | Private endpoint |

Embeddings (`all-MiniLM-L6-v2`) and the cross-encoder stay **inside the API image** (CPU). Do not move retrieval embeddings to Azure OpenAI in beta — dimension is frozen at **384**.

---

## 2. Logical app services (what the API still exposes)

One FastAPI process. Beta turns **product surfaces** on/off; it does not split microservices.

### 2.1 In beta (mounted and used)

| Prefix | Product job |
|--------|-------------|
| `/api/auth` | Entra OIDC sessions |
| `/api/system` | Health, ready, firm branding, metrics |
| `/api/home` | Home stats / recent Ask |
| `/api/answers` | **Ask the Firm** (sync + SSE + saved answers) |
| `/api/retrieval` | Hybrid retrieve (Ask + search tooling) |
| `/api/matters`, `/api/clients`, `/api/people` | Firm directory + write layer |
| `/api/documents`, `/api/uploads`, `/api/editor` | Document lifecycle, text, privacy |
| `/api/search`, `/api/knowledge` | Browse / KM |
| `/api/calendar`, `/api/calendar-feed`, `/api/events` | Deadlines / calendar |
| `/api/access`, `/api/admin`, `/api/audit` | Roles, walls, audit |
| `/api/tabular`, `/api/workflows` | Keep if UI uses them; otherwise leave quiet |
| `/ui/*` | SPA (Assistant nav/routes hidden) |

### 2.2 Disabled for beta (Assistant and agent plane)

| Prefix / UI | Action |
|-------------|--------|
| `/api/chat/**` | Do not mount when `ASSISTANT_ENABLED=false` |
| SPA `/chat`, `/assistant` | Redirect to `/ask` or 404; remove Sidebar “Assistant” item |
| Home “recent conversations” (chat) | Hide |
| Documents / workspace “Open in Assistant” | Hide |
| `/api/drafting`, `/api/word`, `/api/reviews` (agent-facing) | Prefer unmount or 404 when Assistant is off — they exist mainly for the agent / Word add-in loop |
| Grounding verifier for **chat** | N/A |
| Long chat turn budgets (180s + 60s wrap) | N/A — only Ask SSE matters |

There is **no** `ASSISTANT_ENABLED` flag in the repo today. Adding it (API + SPA feature bit from `/api/system/info`) is a **Phase 1 hard requirement** for beta.

### 2.3 Production boot gates (unchanged)

`ENV=production` still refuses to start unless (`app/config.py`):

- `AUTH_ENABLED=true`
- Explicit `CORS_ORIGINS`
- `OIDC_ISSUER` / `OIDC_CLIENT_ID` / `OIDC_REDIRECT_URI`
- `ALLOW_API_KEY_BROWSER_LOGIN=false`
- `SESSION_COOKIE_SECURE=true`
- `INGEST_MODE=queue`
- `INGEST_ALLOWED_ROOTS` set
- Non-dev `DATABASE_URL` and `SOURCES_TOKEN_ENCRYPTION_SECRET`
- `MALWARE_SCANNER` ≠ `off` → run ClamAV
- Non-dev object-store secret if using S3-compatible backend

Image behaviour: SPA baked to `/ui`; MiniLM + CE under `/opt/models`; readiness `GET /api/system/ready`; liveness `GET /api/system/health`. On Azure, **do not** run migrate inside the API command — use the migrate job.

---

## 3. Gaps to close before beta cutover

| # | Gap | Beta impact | Work |
|---|-----|-------------|------|
| **B1** | No `ASSISTANT_ENABLED` flag | Chat still mounted and linked | Add setting default `true` locally, `false` in Azure beta. Unmount `chat_router` (and ideally drafting/word/reviews). SPA: hide nav, block routes, hide deep links. Expose flag on `/api/system/info`. |
| **B2** | Ask LLM is Bedrock / Groq / Gemini only | Answers leave Azure or become extractive | Azure OpenAI chat path for Ask (`ANSWER_PROVIDER=azure` or equivalent). Prefer `httpx` REST to avoid a new SDK if possible; audit any package in `docs/legal/DEPENDENCY_AUDIT.md`. |
| **B3** | Grounding verifier uses Bedrock model ids | Claim verify fails or skips | Second Azure OpenAI **deployment** (verifier ≠ writer), or set `GROUNDING_ENABLED=false` for a thinner first week (document the trade-off). |
| **B4** | Object store is local or S3 (`boto3` not locked) | API and worker cannot share files | Azure Blob `ObjectStore` backend **or** temporary Azure Files mount on both apps with `OBJECT_STORE_BACKEND=local`. |
| **B5** | ClamAV not in compose | Production gate fails | Deploy ClamAV Container App; `CLAMD_HOST` internal DNS. Record GPL decision. |
| **B6** | Migrate races on multi-replica start | Empty DB hazard | Advisory lock in `migrate.py` + **job-only** migrate before revision. |
| **B7** | In-process Ask rate limit | Wrong limits if `replicas > 1` | Beta: `WEB_CONCURRENCY=1`, `minReplicas=1`. Redis shared limiter before scale-out. |
| **B8** | Ask SSE + Gotenberg need long timeouts | Streams / PDF convert cut off | Front Door + ACA request timeout ≥ **120–180s** for Ask (Assistant’s 240s+ not required in beta). Disable buffering on `/api/answers/stream`. |
| **B9** | pgvector HNSW on Flexible Server | Index may be unsupported on wrong SKU/version | Phase 0 smoke: `VECTOR` + `PG_TRGM` + `CREATE INDEX ... USING hnsw`. |
| **B10** | Model warm-up 10–17s+ | Probe kills the replica | Startup probe ≥ 180s on `/ready`; liveness on `/health` only. |
| **B11** | Fonts/icons from Google CDN (frontend audit D17) | Some firms block third-party CDN | Self-host fonts/icons in the SPA build before beta if the pilot firm’s network is locked down. |

**Frozen (do not touch in this deploy program)**

- `EMBEDDING_PROVIDER=minilm`, `EMBEDDING_DIM=384`
- Fusion `p55_repair_ce_protect`, `MATTER_SCOPE=hard`
- C7 / CE-on-evidence / GraphRAG flags stay off
- No Kafka, Neo4j, AKS, second retrieval service

---

## 4. Phased delivery

### Phase 0 — Decisions (2–3 days)

Lock before Bicep or feature flags:

1. **Region** (data residency for the pilot firm).
2. **Env names**: `dev` then `beta` (or `prod` if beta is the first public).
3. **Entra tenant** + who the pilot lawyers are.
4. **Corpus**: empty firm (uploads only) vs seed dump.
5. **Grounding in beta**: on (second OpenAI deployment) vs off for week one.
6. **Object store**: Blob (preferred) vs Files escape hatch.
7. **pgvector HNSW smoke** on a throwaway Flexible Server.
8. **Hostname** for Front Door (e.g. `beta.precentis.example`).

**Exit:** one-page decision record + HNSW green.

### Phase 1 — App changes for beta (≈1 week)

1. **`ASSISTANT_ENABLED`** (config + main.py mount + SPA). Default false in Azure.
2. Azure OpenAI Ask provider; wire `ANSWER_PROVIDER`; optional verifier deployment.
3. Blob object store (or Files runbook).
4. `migrate.py` advisory lock; Azure API command = uvicorn only.
5. `.env.beta.example` that satisfies `production_problems()` with placeholders.
6. Confirm `sslmode=require` and `rediss://` from the app.
7. Smoke: Ask sync + Ask stream + save/reopen answer; upload → worker → retrieve under ACL. **No Assistant smoke.**

**Exit:** laptop or jump box against Azure `dev` data plane can Ask with citations.

### Phase 2 — Platform foundation (≈1 week, parallel with Phase 1)

Bicep (or Terraform) under `deploy/azure/` when implementation starts:

| Resource | Suggested name |
|----------|----------------|
| RG | `rg-precentis-<env>-<region>` |
| VNet | `vnet-precentis-<env>` |
| ACR | `acrprecentis<env>` |
| Key Vault | `kv-precentis-<env>` |
| Log + App Insights | `log-precentis-<env>`, `appi-precentis-<env>` |
| PostgreSQL | `psql-precentis-<env>` (PG 16, private) |
| Redis | `redis-precentis-<env>` (TLS, private) |
| Storage | `stprecentis<env>` / container `firmos` |
| Azure OpenAI | `oai-precentis-<env>` — deployments `ask-writer` (+ `ask-verifier` if grounding on) |
| Front Door + WAF | `afd-precentis-<env>` |
| Identity | `id-precentis-<env>` |
| Bastion / jump | `bas-precentis-<env>` or jump ACA |

Prod/beta: **no public network** on Postgres, Redis, Blob, Key Vault, OpenAI.

**Exit:** private DNS works; jump can `psql` and Redis PING over TLS.

### Phase 3 — Images and Container Apps (3–5 days)

| App / job | Image | CPU / memory (start) | Notes |
|-----------|-------|----------------------|-------|
| `migrate` job | same API image | 0.5 vCPU / 1 GiB | Pipeline step before revision |
| `api` | Dockerfile build | **2 vCPU / 8 GiB**, min=1 | Warm MiniLM+CE; Ask only |
| `ingest-worker` | same | 2 vCPU / 4 GiB, replicas=1 | `FOR UPDATE SKIP LOCKED` |
| `gotenberg` | `gotenberg/gotenberg:8` | 1 vCPU / 2 GiB | Internal; `--api-timeout=120s` |
| `clamav` | ClamAV image (pin digest) | 1 vCPU / 2 GiB | Internal `:3310` |
| `corpus-seed` job | same API image | 2 vCPU / 8 GiB | Optional |

Pipeline: test → `docker build` → push `acr…/precentis-api:<git-sha>` → migrate job → deploy api + worker (+ sidecars).

Probes: startup + readiness `/api/system/ready` (≥180s budget); liveness `/api/system/health`.

**Exit:** `/ready` = 200; Gotenberg and ClamAV have no public hostname.

### Phase 4 — Data (1–2 days + embed time)

1. Migrate job green (`vector`, `pg_trgm`, HNSW).
2. Seed or empty firm.
3. Entra-mapped first members / admin.
4. Service API keys via `issue_keys.py` only for automation — browsers use OIDC.
5. ACL smoke: allowed member sees matter chunks; denied member does not.
6. Retrieval eval **only** if the frozen eval corpus is loaded; otherwise skip claiming retrieval numbers.

**Exit:** ACL + Ask on a real matter.

### Phase 5 — Identity and edge (2–3 days)

1. Entra app: redirect `https://<host>/api/auth/callback`, issuer `https://login.microsoftonline.com/<tenant>/v2.0`.
2. Front Door → ACA origin; managed cert; WAF detection → prevention after a quiet week.
3. `CORS_ORIGINS=https://<host>`; `SESSION_COOKIE_SECURE=true`; `ALLOW_API_KEY_BROWSER_LOGIN=false`.
4. Confirm Ask SSE completes without proxy buffering.
5. Confirm `/chat` is unreachable and Sidebar has no Assistant.

**Exit:** pilot lawyer: Entra → Ask stream → citation chips → upload lands in the matter.

### Phase 6 — Operate (2–3 days)

| Alert | Why |
|-------|-----|
| `/api/system/ready` ≠ 200 | Models / Redis / Postgres / migrations |
| API OOM / restart loop | Undersized replica or warm-up |
| Postgres CPU / connections / disk | Pool max 20 **per process** |
| Redis memory / evictions | Cache pressure |
| Ingest `running` > `INGEST_STALE_MINUTES` | Worker stuck |
| Azure OpenAI 429 / content filter | Legal text; tune filters; watch Ask abstentions |
| Front Door 5xx / origin timeout | Ask SSE cut |

Backups: Postgres PITR, Blob versioning + soft delete, Key Vault purge protection. One restore drill before inviting the firm.

**Exit:** on-call dashboard + restore note.

### Phase 7 — Beta cutover

1. Promote the same pattern to `beta`/`prod` RG.
2. Front Door hostname cutover.
3. Rollback = previous Container Apps revision (immutable SHA tags).
4. Scale-out only after Redis rate limiter (B7).

**Exit checklist (Assistant must fail closed)**

- [ ] Entra sign-in works  
- [ ] Ask sync + stream + reopen saved answer  
- [ ] Upload → ClamAV → worker → searchable under ACL  
- [ ] Denied member sees no restricted passages  
- [ ] `/api/chat` returns 404 / not mounted  
- [ ] SPA has no Assistant nav; `/chat` does not load the agent  
- [ ] `/docs` absent  
- [ ] Previous revision retained ≥ 1 hour  

---

## 5. Environment contract (Azure beta)

Secrets as files under `SECRETS_DIR=/run/secrets/precentis` (Key Vault → mount). Same vars on api and worker unless noted.

| Variable | Beta value |
|----------|------------|
| `ENV` | `production` |
| `ASSISTANT_ENABLED` | `false` ← new |
| `AUTH_ENABLED` | `true` |
| `DATABASE_URL` | `postgresql://…:5432/legal_memory?sslmode=require` |
| `REDIS_URL` | `rediss://:<key>@<host>:6380/0` |
| `INGEST_MODE` | `queue` |
| `INGEST_ALLOWED_ROOTS` | e.g. `/app/data/ingest-inbox` |
| `MALWARE_SCANNER` | `clamd` |
| `CLAMD_HOST` / `CLAMD_PORT` | internal clamav |
| `GOTENBERG_URL` | `http://gotenberg:3000` (api only) |
| `OBJECT_STORE_BACKEND` | `azure` (or `local` + Files) |
| `OBJECT_STORE_BUCKET` | `firmos` |
| `OIDC_*` | Entra |
| `ALLOW_API_KEY_BROWSER_LOGIN` | `false` |
| `SESSION_COOKIE_SECURE` | `true` |
| `CORS_ORIGINS` | `https://<public-host>` |
| `SOURCES_TOKEN_ENCRYPTION_SECRET` | random ≥32 bytes |
| `SOURCES_SYNC_ENABLED` | `false` |
| `ENABLE_LEGACY_PROJECTS` | `false` |
| `EMBEDDING_PROVIDER` | `minilm` |
| `EMBEDDING_DIM` | `384` |
| `ANSWER_PROVIDER` | azure OpenAI path |
| `GROUNDING_ENABLED` | `true` if verifier deployment exists, else `false` for week one |
| `WEB_CONCURRENCY` | `1` |
| `RATE_LIMIT_ASK_PER_MINUTE` | `30` (tune with pilots) |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | App Insights OTLP |
| `TENANT_ID` | firm slug (default `harbour`) |

**Unset in Azure:** `AWS_BEARER_TOKEN_BEDROCK`, `GROQ_API_KEY`, `GEMINI_API_KEY` — no accidental cross-cloud fallback.

---

## 6. Sizing and cost shape (beta, one region)

Confirm in the Azure calculator. Figures are order-of-magnitude for a small pilot firm.

| Piece | Beta shape | Why |
|-------|------------|-----|
| API | 2 vCPU, 8 GiB, 1 replica | Models in-process |
| Worker | 2 vCPU, 4 GiB, 1 replica | Parse + embed uploads |
| Gotenberg | 1 vCPU, 2 GiB | LibreOffice spikes |
| ClamAV | 1 vCPU, 2 GiB | Signatures |
| PostgreSQL | GP 2 vCores, ≥128 GB storage | HNSW + FTS |
| Redis | Standard C1 (Basic OK in `dev`) | Cache + future shared limiter |
| Blob | Hot + versioning | Originals |
| Front Door + WAF | Standard | Edge |
| Azure OpenAI | Pay-per-token, **Ask only** | Much lower than Assistant agent loops |

Disabling Assistant removes multi-round tool calls, long turn budgets, and most token spend variance. Ask is one (or two, with grounding) completion(s) per question.

---

## 7. Security (beta-specific)

- Never set `AUTH_ENABLED=false` or `DEV_AUTH_ANY_HOST` in Azure.
- ACL-before-retrieve is a product invariant; Phase 4 denial test is mandatory.
- Gotenberg and ClamAV: **no public ingress**.
- Front Door must not cache authenticated `/api/*` or `/ui` shells.
- Upload limits: 100 MB/file, 1 GB / 500 files per batch — align WAF/body limits.
- Azure OpenAI content filters: test real matter text (violence / abuse in case facts). Prefer Ask abstention over hard 400s.
- Assistant off reduces prompt-injection surface from tool loops; still treat Ask evidence packing and citation ⊆ evidence as non-negotiable.
- ClamAV is GPL — record the enablement decision (same as local production gate).

---

## 8. Delivery sequence

```text
Phase 0  decisions + HNSW smoke
    │
    ├────────────────────┐
    ▼                    ▼
Phase 1  ASSISTANT_ENABLED=false   Phase 2  Bicep (dev)
         Azure OpenAI Ask
         Blob / Files
         migrate lock
    │                    │
    └────────┬───────────┘
             ▼
      Phase 3  ACR + Container Apps
             ▼
      Phase 4  migrate + data + ACL
             ▼
      Phase 5  Entra + Front Door
             ▼
      Phase 6  alerts + restore drill
             ▼
      Phase 7  beta hostname cutover
```

**Calendar (two people: app + Azure):** ~3 weeks to a signed-in Ask beta on `dev`, ~1 more week to firm-facing hostname after smoke tests.

**Long poles:** B1 (Assistant kill switch), B2/B3 (Azure OpenAI), B9 (pgvector HNSW).

---

## 9. Implementation order (when approved)

1. Phase 0 decision record + HNSW smoke.  
2. Land `ASSISTANT_ENABLED` (API unmount + SPA hide) and set false in beta env.  
3. Azure OpenAI Ask provider (+ verifier or explicit `GROUNDING_ENABLED=false`).  
4. Blob store (or Files) + dependency audit.  
5. Migrate advisory lock + `.env.beta.example`.  
6. `deploy/azure/` Bicep for the service catalog in §1.1.  
7. Pipeline: build Dockerfile → ACR → migrate job → api / worker / gotenberg / clamav.  
8. Entra + Front Door.  
9. Beta smoke checklist in Phase 7 (Assistant must fail closed).  

**Later (post-beta):** flip `ASSISTANT_ENABLED=true`, add Redis rate limiter, raise Ask/chat timeouts for 180s+ agent turns, mount drafting/word/reviews, scale API replicas.

---

## 10. What “done” means for Beta 1

A pilot lawyer can sign in with Entra, ask institutional questions with cited evidence, browse matters and documents under ACL, upload filings that become searchable, and use calendar — on Azure, in one region, without the Assistant agent, without Bedrock/Groq/Gemini, and without public databases.

Retrieval quality is measured separately (`evals/retrieval_eval.py`) and is **not** retuned as part of this deploy.
