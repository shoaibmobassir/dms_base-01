import os
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Secrets may be files named after the setting (e.g. /run/secrets/precentis/oidc_client_secret),
# as mounted by ECS, Kubernetes or Container Apps from a secrets manager. Environment
# variables still win; files avoid putting secrets in the environment or the image.
_SECRETS_DIR = os.environ.get("SECRETS_DIR")

# The knowledge-base workspace (parent of this project): corpus, docs/, manifests.
_WORKSPACE_ROOT = Path(__file__).resolve().parents[2]


# The switches PRODUCT_PROFILE=full turns on (unless set explicitly). Research needs a CourtListener key to be useful but
# runs without one (citation extraction still works).
FULL_PROFILE = ("feature_ask", "feature_assistant", "feature_ai_review", "feature_research", "feature_word_editor", "feature_projects",
                "feature_knowledge", "feature_context_api", "feature_mcp", "feature_agent_protocol", "feature_agent_oauth",
                "feature_agent_oauth_desktop", "workbench_enabled", "feature_matter_ops", "feature_ops_ai",
                "feature_ops_assistant")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        secrets_dir=_SECRETS_DIR if _SECRETS_DIR and Path(_SECRETS_DIR).is_dir() else None,
    )

    # ── Deployment ───────────────────────────────────────────────────────
    env: str = "development"  # development | production
    # Which product this deployment serves. "mvp": the DMS, Ask and the agent protocol (the defaults below). "full":
    # every feature in the code base — assistant, AI review, research, projects, knowledge, the Word editor, MCP and agent
    # OAuth with the desktop-client door. A feature switch set explicitly (environment or secrets) always wins.
    product_profile: str = "mvp"
    # Supabase Auth as the sign-in provider (plan 36): its project URL lets the sign-in approval page (/ui/oauth/consent)
    # talk to Supabase under the page's security policy. The provider itself is configured as the firm's OIDC issuer.
    supabase_url: str = ""
    # Its secret key (server only): sends and checks the one-time codes of email sign-in (app/auth/email_code.py).
    supabase_secret_key: str = ""
    # The access refresher and the webhooks loop run inside the API process unless this is false (then run
    # `python -m app.workers.jobs` once per deployment).
    run_background_jobs: bool = True
    # false trusts the X-Member-Id header (dev only); true requires X-Api-Key.
    auth_enabled: bool = False
    # With auth off, X-Member-Id is trusted only from loopback clients unless this is
    # set (e.g. a dev container reached over a Docker bridge). Never set it in a cloud.
    dev_auth_any_host: bool = False
    # With auth off, the member a loopback request acts as when it names none (browser test runs whose API calls carry
    # no header). Empty = nobody named means nobody, which is the rule.
    dev_default_member: str = ""
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    # Server directories bulk ingest jobs may read (comma list). Empty = the
    # knowledge-base workspace; set explicitly in production.
    ingest_allowed_roots: str = ""
    # ── Firm sign-in (OIDC, authorization code + PKCE) ────────────────────
    oidc_issuer: str = ""  # e.g. https://login.microsoftonline.com/<tenant>/v2.0
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_redirect_uri: str = ""  # https://<host>/api/auth/callback
    oidc_scopes: str = "openid email profile"
    oidc_tenant_id: str = ""  # Microsoft Entra: refuse sign-ins whose `tid` is not the firm's tenant
    # Encrypts people's own model-provider keys at rest, and signs exports. Development defaults; production refuses them.
    user_api_keys_encryption_secret: str = "firmos-dev-master-encryption-secret-32b-minimum-secure"
    download_signing_secret: str = "firmos-tamper-evident-export-signing-secret-2026"
    # Browser sessions: absolute lifetime and idle timeout.
    session_ttl_hours: int = 12
    session_idle_minutes: int = 60
    # None: automatic. Secure, except when the site's own address is plain-http localhost, where Safari refuses a
    # Secure cookie and a sign-in could never complete. True / False force it (production checks the effective value).
    session_cookie_secure: bool | None = None
    # Lawyers sign in with OIDC; pasting an API key into the SPA is a development aid.
    allow_api_key_browser_login: bool = True

    # ── Uploads (enforced while the request streams in) ──────────────────
    max_upload_file_mb: int = 100
    # A file sent in parts (resumable upload) may be larger than one sent in a single request.
    max_resumable_file_mb: int = 500

    # ── Integrations ─────────────────────────────────────────────────────
    # Webhooks go to public HTTPS addresses only. True (development, tests) also allows http and private addresses.
    webhooks_allow_private: bool = False
    # Firm tool connectors (plan 38 R7.2) may call private addresses: development and tests only.
    connectors_allow_private: bool = False
    # US case law from CourtListener (plan 38 R7.3). Empty: the provider answers that it is not configured.
    courtlistener_api_key: str = ""
    courtlistener_calls_per_turn: int = 8
    # A short rate-limit wait (Retry-After up to this many seconds) is waited out once inside a request; longer is reported.
    courtlistener_max_wait_seconds: int = 15
    webhooks_legacy_signature: bool = True   # X-Precentis-Signature beside the Standard Webhooks headers, for one release (plan 35 R4)
    max_upload_batch_mb: int = 1024
    max_upload_files: int = 500
    # inline: process upload batches inside the request (development, tests)
    # queue:  the API only enqueues; `python -m app.workers.ingest` processes them
    ingest_mode: str = "inline"
    ingest_stale_minutes: int = 30  # a running batch with no heartbeat this long is reclaimed
    ingest_heartbeat_seconds: int = 30  # a worker refreshes its claim this often while it works, even inside one long file
    ingest_max_attempts: int = 3  # claims before a batch that keeps killing its worker is held as failed (dead letter)
    ingest_interactive_files: int = 5  # batches this small (a lawyer's upload) are claimed before bulk imports
    ingest_prerender: bool = True  # the worker makes the page preview of Word/PowerPoint/Excel files as it indexes them
    # off | clamd  (ClamAV daemon over TCP; GPL service — needs legal sign-off to enable)
    malware_scanner: str = "off"
    clamd_host: str = "localhost"
    clamd_port: int = 3310

    # Projects/activity APIs have no UI since the frontend prune; off unless needed.
    enable_legacy_projects: bool = False
    # Plan 22 workbench: projects, workspaces and playbooks APIs (WORKBENCH_ENABLED=false turns them off).
    workbench_enabled: bool = True

    # ── Product surface (plan 21 MVP) ─────────────────────────────────────
    # The MVP is a matter-centric DMS with Ask the Firm as its only AI. Everything
    # else stays in the code base, switched off: a disabled feature's routes are not
    # registered at all (see app/api/surface.py) and its screens leave the navigation.
    feature_ask: bool = True           # Ask the Firm: find and cite, never draft
    feature_assistant: bool = False    # chat agent, drafting, workflows, playbooks, Word add-in
    feature_ai_review: bool = False    # AI document review and tabular review
    feature_research: bool = False     # case-law citation extraction and verification
    feature_word_editor: bool = False  # in-browser editing (drafts, save, AI review markup)
    feature_projects: bool = False     # ad-hoc projects, personal library, firm templates
    feature_knowledge: bool = False    # arguments knowledge base page
    feature_agent_protocol: bool = True  # /api/agent, /api/agents, /api/approvals: registered agents propose, people approve (plan 34)
    feature_agent_oauth: bool = False    # /api/oauth + /.well-known metadata: short-lived agent tokens by token exchange (plan 35 C5, R3)
    agent_token_minutes: int = 15        # lifetime of a token issued by /api/oauth/token (5–60)
    feature_agent_oauth_desktop: bool = False   # the desktop-client door: authorization code + PKCE + refresh (plan 35 F1, R5); needs FEATURE_AGENT_OAUTH
    agent_oauth_allow_localhost: bool = True    # admit exact-registered http://localhost:PORT/... redirects (owner decision F14; a firm may turn it off)
    agent_refresh_hours: int = 12               # absolute life of a refresh-token chain from the sign-in (R5: the browser session length)
    agent_refresh_grace_seconds: int = 10       # the same client re-presenting a just-rotated refresh token gets the same successor (owner decision F17)
    # MatterOps (plan 48): open matters, codes, time, billing, invoices, payments, dashboard — the free tier.
    feature_matter_ops: bool = True
    feature_ops_ai: bool = True          # AI intake: draft a matter from pasted text or a forwarded email
    feature_ops_assistant: bool = False  # paid: the partner assistant over the firm's own ops data (OpenUI answers)
    feature_ops_whatsapp: bool = False   # paid: WhatsApp intake webhook (Meta Cloud API)
    ops_intake_secret: str = ""          # shared secret for the email / WhatsApp intake webhooks (empty = webhooks refuse)
    whatsapp_verify_token: str = ""      # Meta webhook verification token
    feature_context_api: bool = True   # /api/context: find, fetch and explain context for AI agents, under the key holder's access
    nl_filters_llm: bool = False       # plain-language search may ask the model to read a request the rules could not (words and date only)
    feature_mcp: bool = False          # /api/mcp: search and fetch for a person's own AI client, under their access
    # Firm-setting defaults for this deployment, as JSON ({"matters.require_conflict_check": false}).
    # A firm's own choice (made in Admin → Settings) still wins. Unknown keys and bad values are ignored
    # with a warning; see app/firm/settings.py for the keys.
    firm_setting_defaults: str = ""

    database_url: str = "postgresql://legal:legal@localhost:55432/legal_memory"
    # Two further logins, so row-level security can bind the request path (plan 25 S2). Unset, both fall back
    # to DATABASE_URL, which is fine for development and means no row-level security is applied.
    #   app_database_url:  the role requests run as: no BYPASSRLS, sees one firm's rows at a time.
    #   auth_database_url: the role that looks up a credential before the firm is known (sessions, keys,
    #                      sign-in); it is granted only the sign-in tables.
    app_database_url: str = ""
    auth_database_url: str = ""
    # Outgoing email for sign-in links (invites, password resets). Unset: the link is logged, and an
    # administrator's invite also returns it so it can be passed on by hand.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "Precentis <no-reply@localhost>"
    # Where messages from the in-app feedback form go (plan 38 R8.5). Empty: stored for administrators only.
    feedback_email: str = ""
    public_base_url: str = "http://localhost:8000"
    # The firm scripts act for when they do not name one (seeding, re-indexing a single-firm install).
    default_firm_id: str = "FIRM-00001"
    corpus_dir: str = "../dummy-firm/data"
    embedding_dim: int = 384
    index_version: str = "corpus-v2-frozen"
    retrieve_k: int = 20
    retrieval_channels: str = "keyword,metadata,vector,graph"
    rerank_enabled: bool = True
    rerank_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    rerank_candidates: int = 100
    rerank_ce_weight: float = 0.55
    # Rerankers in order of preference; the first that answers scores the candidates and "local" is the
    # in-process cross-encoder above. "azure_cohere" sends the query and the candidate passages to the same
    # Azure resource that serves the answer model; without an Azure key it is skipped.
    rerank_providers: str = "azure_cohere,local"
    azure_rerank_deployment: str = "Cohere-rerank-v5-pro"
    azure_rerank_url: str = ""  # default: https://<resource>.services.ai.azure.com/providers/cohere/v2/rerank
    rerank_timeout_seconds: float = 6.0
    # After this many failures in a row the hosted reranker is skipped for the cool-down; after it, one request
    # probes it, so an outage costs a slow request or two, not one per question.
    rerank_breaker_failures: int = 2
    rerank_breaker_cooldown_seconds: float = 60.0
    groq_api_key: str = ""
    gemini_api_key: str = ""
    answer_provider: str = "auto"
    groq_model: str = "llama3-70b-8192"
    gemini_model: str = "gemini-1.5-flash"
    # Azure OpenAI / AI Foundry (OpenAI-compatible /openai/v1 — httpx only)
    azure_openai_endpoint: str = ""
    azure_openai_api_key: str = ""
    # Chat deployment name (not the azureml:// registry URI — that is aliased in the client).
    azure_openai_deployment: str = "DeepSeek-V4-Flash"
    # Optional provenance / docs: registry URI for the deployment above.
    azure_openai_model_ref: str = (
        "azureml://registries/azureml-deepseek/models/DeepSeek-V4-Flash/versions/2026-04-23"
    )
    azure_ai_project_endpoint: str = ""
    # Claim-level grounding: every displayed sentence is checked against its cited text
    # by a model other than the answer generator (see app/grounding).
    grounding_enabled: bool = True
    ask_deciding_passages_enabled: bool = False
    ask_document_navigation_enabled: bool = False
    # Ask the Firm accepts questions in other languages: translated to English, answered and checked as usual,
    # then written back in the question's language (plan 47). English questions are unaffected.
    ask_languages_enabled: bool = True
    # A model reads short previews of every candidate passage in the requested opinions and
    # puts the ones holding the deciding words first. Off until the judgment gates pass.
    ask_passage_select_enabled: bool = False
    grounding_verifier_model: str = "DeepSeek-V4-Pro"
    # Comma-separated extra verifiers; a sentence counts as supported only if all agree.
    grounding_consensus_models: str = ""
    # Units per verifier call; larger answers are split into parallel calls (0 = one call).
    grounding_verify_batch: int = 6
    # Plan 38 phase 2: the Assistant works out scope, mode and forum before answering (app/chat/turn_plan.py).
    turn_plan_enabled: bool = True
    # A small model settles mode and deliverable only when the wording leaves them open ("" = off).
    turn_plan_model: str = ""
    turn_plan_model_timeout: float = 1.5
    # Refuse to stream a chat event type not declared in app/chat/events.py (on in the test suite).
    chat_event_contract_strict: bool = False
    # A .pptx whose theme, fonts and master the Assistant's slide decks use (else a .pptx in the firm's template
    # library titled "...template...", else the standard layout).
    presentation_template_path: str = ""
    # Web research (plan 38, phase 4): the provider and its secret are the deployment's, not the firm settings'.
    web_provider: str = "auto"               # auto (LangSearch search + Firecrawl reading, whichever keys are set) | langsearch | firecrawl | fake
    langsearch_api_key: str = ""
    langsearch_base_url: str = "https://api.langsearch.com"
    firecrawl_api_key: str = ""
    firecrawl_base_url: str = "https://api.firecrawl.dev"   # or the firm's own Firecrawl service
    web_search_timeout: float = 12.0
    web_fetch_timeout: float = 15.0
    web_pdf_fetch_timeout: float = 45.0      # long judgments as PDF (Firecrawl takes about 0.2 s a page)
    web_pdf_fetch_timeout_cap: float = 90.0  # the most a read waits when Firecrawl says it needs longer
    web_searches_per_turn: int = 3
    web_reads_per_turn: int = 5
    embedding_provider: str = "minilm"
    # With several active firms, sign-in finds a person's firm by email domain or the ?firm= link; anyone else goes to
    # this firm (the server's original firm, whose people use personal addresses). Empty: nobody else is let in.
    sign_in_fallback_firm: str = ""
    # Each firm's embedding model is firms.embedding_profile (app/embeddings/profiles.py). This is the profile of a new
    # firm, and of code acting for no firm. A deployment whose firms all use BGE-M3 sets it to "bge-m3-1024".
    default_embedding_profile: str = "minilm-384"
    # Cohere Embed on the Azure resource (profile cohere-v5-2048). Empty: the embed route on the AZURE_OPENAI_ENDPOINT
    # resource's AI Services host, with the same key.
    azure_cohere_embed_url: str = ""
    # The hosted embedding service for "remote" profiles: any OpenAI-style /embeddings API. OpenRouter by default;
    # NVIDIA's catalogue is https://integrate.api.nvidia.com/v1, a self-hosted NIM is its own address.
    embedding_api_base: str = "https://openrouter.ai/api/v1"
    embedding_api_key: str = ""
    embedding_api_model: str = ""   # overrides the profile's model name where a provider names it differently
    embedding_api_timeout: float = 60.0
    # How PDFs are read. "text": the PDF's own text layer, with OCR for scanned pages. "nvidia": each page is
    # read by NVIDIA's document parsing model (tables, columns, scans), falling back to "text" for a page it fails.
    pdf_parser: str = "text"
    nvidia_api_base: str = "https://integrate.api.nvidia.com/v1"
    nvidia_api_key: str = ""  # one key, or several comma-separated (requests take turns)
    # nvidia/nemotron-3.5-parse goes through the retrieval API below; older parse models through chat completions.
    nvidia_parse_model: str = "nvidia/nemotron-3.5-parse"
    nvidia_retrieval_base: str = "https://ai.api.nvidia.com/v1/retrieval"
    nvidia_rpm_per_key: float = 38.0  # hosted keys allow 40 requests a minute each; a little under, to stay clear
    nvidia_parse_timeout: float = 120.0
    nvidia_parse_max_pages: int = 2000  # pages past this keep the PDF's own text
    redis_url: str = "redis://localhost:6380"
    cache_ttl_seconds: int = 300

    # ── Object storage (FirmOS Phase 3) ───────────────────────────────────
    tenant_id: str = "harbour"
    # Where the embedding and rerank models run. "cpu" is what production has; a laptop's GPU ("mps", "cuda") is opt-in,
    # because the Apple one stalls when the request thread and a background thread use it at the same time.
    model_device: str = "cpu"
    # The firm's own time zone. Days (deadlines, "today", date filters) are counted in it, not in the server's.
    firm_time_zone: str = "Asia/Kolkata"
    object_store_backend: str = "local"  # local | s3
    object_store_root: str = "./data/object_store"
    # Office → PDF renditions (Gotenberg). Empty = try a local LibreOffice binary instead.
    gotenberg_url: str = ""
    object_store_bucket: str = "firmos"
    object_store_endpoint: str = "http://localhost:9000"
    object_store_access_key: str = "minioadmin"
    object_store_secret_key: str = "minioadmin"
    object_store_region: str = "us-east-1"

    # ── Async connection pool ────────────────────────────────────────────
    db_pool_min_size: int = 4
    db_pool_max_size: int = 20
    db_pool_max_idle: float = 300.0

    # ── Version-based cache invalidation ─────────────────────────────────
    knowledge_version: int = 1
    permission_version: int = 1
    embedding_version: str = "minilm-l6-v2"

    # ── Retrieval engine v2 ──────────────────────────────────────────────
    use_engine_v2: bool = True

    # ── Chat agent bounds ────────────────────────────────────────────────
    # Last N user/assistant pairs kept in the LLM prompt (empty assistants dropped).
    chat_history_max_pairs: int = 10
    chat_tool_timeout_seconds: float = 30.0
    chat_find_timeout_seconds: float = 10.0
    # Largest slice of one document a single read returns; longer documents are read by
    # section, page range or cursor (app/chat/doc_nav.py).
    chat_read_max_chars: int = 40000
    # Total size of the agent's working messages; older tool outputs are replaced by stubs beyond it.
    chat_context_max_chars: int = 200000
    # Wall-clock budget for one Assistant turn (all LLM rounds and tools), then a short tool-free wrap-up.
    chat_turn_deadline_seconds: float = 180.0
    chat_wrap_up_seconds: float = 60.0
    # Plan 41 (A5): a turn over attached documents that is not open research is written in one call by the composer
    # (app/chat/composer.py): Flash picks the task type, Pro writes under a short contract for it over the full
    # documents, code checks the draft (quotes, figures, standard terms, superseded figures, edits, chatter) and asks
    # for one repair. Off = every turn uses the agent loop.
    chat_composer_enabled: bool = True
    chat_composer_router_model: str = "DeepSeek-V4-Flash"
    chat_composer_writer_model: str = "DeepSeek-V4-Pro"
    chat_composer_max_tokens: int = 2000
    # Plan 43: a precedent draft is written from the precedent sentence code finds, and a clause draft may add no
    # wording beyond the request and that sentence (repair otherwise).
    chat_composer_precedent_anchor: bool = True
    # Plan 43 (2): letters, chronologies and precedent drafts written the way the judges' remaining reasons asked
    # (records' own verbs, no citations inside a draft, the executed clause cited, request set against decision).
    chat_composer_contracts_v2: bool = True
    # Attached text above this goes to the agent loop, which reads long documents by section.
    chat_composer_max_chars: int = 120000
    # Model verification of the composer's unquoted claims (quotations are always checked by code).
    chat_composer_model_verifier: bool = False
    # Plan 40 (S4, E3b): a mechanical edit instruction is classified by one small call and carried out by code;
    # judgement edits use the plan/verify engine.
    edit_structured_first: bool = True
    # Plan 40 (S1, V6): an uploaded file that is a version of a stored document in the same matter is added as its
    # next version (certain) or filed with a suggestion the lawyer can accept (likely).
    upload_version_match: bool = True
    # Plan 40 (S6): when the lawyer chose no playbook, one call picks the firm's playbook for the request (or none).
    skill_router_enabled: bool = False   # plan 42: on, e2e384 holdout 96.9% → 94.5% (procedures add content)
    skill_router_model: str = "DeepSeek-V4-Pro"
    skill_router_timeout: float = 8.0
    # Largest reply an agent round may ask for (the provider reserves it against the per-minute token quota).
    chat_agent_max_tokens: int = 4096
    # Plan 41 (X14): one token-and-request budget per deployment in this process; calls wait for room instead of
    # hitting 429, honour Retry-After within llm_queue_deadline_seconds, and a Flash call that would wait longer than
    # llm_overflow_after_seconds goes to the overflow model when that is sooner.
    llm_scheduler_enabled: bool = True
    llm_limits: str = "DeepSeek-V4-Flash=250000/250,DeepSeek-V4-Pro=600000/600"
    llm_limit_fraction: float = 0.9
    llm_queue_deadline_seconds: float = 60.0
    llm_overflow_from: str = "DeepSeek-V4-Flash"
    llm_overflow_to: str = "DeepSeek-V4-Pro"
    llm_overflow_after_seconds: float = 4.0
    # Batch review (app/review/batch.py): one model call per document, many in parallel.
    review_map_model: str = "DeepSeek-V4-Flash"
    review_concurrency: int = 24
    review_max_documents: int = 500
    review_tool_timeout_seconds: float = 170.0
    review_include_last_chunk: bool = True
    # Long-document editing (app/editing/engine.py); empty = the chat generator model.
    edit_model: str = ""
    # In-process rate limits for LLM endpoints (per member / anonymous key).
    rate_limit_ask_per_minute: int = 30
    rate_limit_chat_per_minute: int = 20

    # ── Universal source sync (Phase 0) ───────────────────────────────────
    sources_sync_enabled: bool = False
    sources_token_encryption_secret: str = (
        "firmos-dev-sources-token-encryption-secret-32b"
    )
    sources_queue_inline: bool = True  # process jobs in-process when True
    sources_sync_max_retries: int = 5
    sources_sync_backoff_base_seconds: float = 1.0

    @property
    def oidc_enabled(self) -> bool:
        # The return address falls back to PUBLIC_BASE_URL/api/auth/callback (app/auth/oidc.redirect_uri).
        return bool(self.oidc_issuer and self.oidc_client_id)

    @property
    def ingest_root_list(self) -> list[Path]:
        roots = [r.strip() for r in self.ingest_allowed_roots.split(",") if r.strip()]
        return [Path(r).resolve() for r in roots] or [_WORKSPACE_ROOT]

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def cookies_secure(self) -> bool:
        """Whether sign-in cookies carry the Secure flag (see ``session_cookie_secure``)."""
        if self.session_cookie_secure is not None:
            return self.session_cookie_secure
        base = self.public_base_url.lower()
        return not (base.startswith("http://localhost") or base.startswith("http://127.0.0.1"))

    @model_validator(mode="after")
    def _apply_product_profile(self):
        if self.product_profile not in ("mvp", "full"):
            raise ValueError("PRODUCT_PROFILE is mvp or full")
        if self.product_profile == "full":
            explicit = self.model_fields_set
            for name in FULL_PROFILE:
                if name not in explicit:
                    object.__setattr__(self, name, True)
        return self

    def production_problems(self) -> list[str]:
        """Settings that are unsafe outside local development."""
        problems = []
        if not self.auth_enabled:
            problems.append("AUTH_ENABLED must be true (false trusts a client-supplied member header)")
        if "*" in self.cors_origin_list:
            problems.append("CORS_ORIGINS must list explicit origins, not '*'")
        if self.sources_token_encryption_secret == Settings.model_fields["sources_token_encryption_secret"].default:
            problems.append("SOURCES_TOKEN_ENCRYPTION_SECRET is the development default")
        for name in ("user_api_keys_encryption_secret", "download_signing_secret"):
            value = getattr(self, name)
            # Empty counts as unset: an empty secret would derive a key from nothing.
            if not value.strip() or value == Settings.model_fields[name].default or len(value.strip()) < 32:
                problems.append(f"{name.upper()} is unset, too short (under 32 characters) or the development default")
        if self.dev_default_member:
            problems.append("DEV_DEFAULT_MEMBER must be empty (it makes unnamed requests act as that member)")
        if not self.auth_enabled and self.dev_auth_any_host:
            problems.append("DEV_AUTH_ANY_HOST must be false (it lets any address act as anyone)")
        if self.object_store_backend == "s3" and self.object_store_secret_key == "minioadmin":
            problems.append("OBJECT_STORE_SECRET_KEY is the development default")
        if not self.ingest_allowed_roots.strip():
            problems.append("INGEST_ALLOWED_ROOTS must be set explicitly")
        if "legal:legal@" in self.database_url:
            problems.append("DATABASE_URL uses the development credentials")
        if not self.public_base_url.startswith("https://") or "localhost" in self.public_base_url:
            problems.append("PUBLIC_BASE_URL must be the site's public https address (sign-in links, the SSO return"
                            " address and the sign-in origin check depend on it)")
        if not self.app_database_url or not self.auth_database_url:
            problems.append("APP_DATABASE_URL and AUTH_DATABASE_URL must be set (requests must run under row-level security;"
                            " see scripts/provision_roles.py)")
        if self.oidc_issuer and not self.oidc_issuer.startswith("https://"):
            problems.append("OIDC_ISSUER must be an https address")
        # A deployment-wide provider is optional: each firm can bring its own (Admin -> Sign-in) or use passwords.
        if self.allow_api_key_browser_login:
            problems.append("ALLOW_API_KEY_BROWSER_LOGIN must be false (API keys are for service callers)")
        if not self.cookies_secure:
            problems.append("SESSION_COOKIE_SECURE must be true")
        if self.ingest_mode != "queue":
            problems.append("INGEST_MODE must be 'queue' (parsing and embedding off the API process)")
        if self.malware_scanner == "off":
            problems.append("MALWARE_SCANNER is off (uploads would be ingested unscanned)")
        from app.embeddings.profiles import PROFILES

        if self.default_embedding_profile not in PROFILES:
            problems.append(f"DEFAULT_EMBEDDING_PROFILE must be one of {', '.join(sorted(PROFILES))}")
        elif PROFILES[self.default_embedding_profile].provider == "remote" and not self.embedding_api_key:
            problems.append("EMBEDDING_API_KEY is unset but the default embedding profile uses a hosted model")
        if self.pdf_parser not in ("text", "nvidia"):
            problems.append("PDF_PARSER must be 'text' or 'nvidia'")
        elif self.pdf_parser == "nvidia" and not self.nvidia_api_key:
            problems.append("NVIDIA_API_KEY is unset but PDF_PARSER is 'nvidia'")
        return problems


settings = Settings()
