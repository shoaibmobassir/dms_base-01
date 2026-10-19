#!/bin/zsh
# The dummy-firm audit server in the foreground (for a supervised background task, which keeps it alive):
# same settings as `DB=dummy start_audit_api.sh` (27a §5b). Port 8041 unless PORT is set.
cd "$(dirname "$0")/../.."
export DATABASE_URL=postgresql://legal:legal@localhost:55432/legal_memory_dummy DEFAULT_FIRM_ID=FIRM-00002 \
  OBJECT_STORE_ROOT="${DUMMY_STORE:-$PWD/../../dummy-firm-dataset/legal-memory-retrieval/var/dummy-firm-object-store}" \
  APP_DATABASE_URL=postgresql://precentis_app:precentis_app@localhost:55432/legal_memory_dummy \
  AUTH_DATABASE_URL=postgresql://precentis_auth:precentis_auth@localhost:55432/legal_memory_dummy \
  AUTH_ENABLED=true HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 MODEL_DEVICE=cpu PUBLIC_BASE_URL=http://127.0.0.1:${PORT:-8041} \
  FEATURE_ASK=true FEATURE_ASSISTANT=true FEATURE_AI_REVIEW=true FEATURE_RESEARCH=true FEATURE_WORD_EDITOR=true \
  FEATURE_PROJECTS=true FEATURE_KNOWLEDGE=true FEATURE_MAIL_SYNC=true FEATURE_MCP=true
[[ -f var/dummy/vault.env ]] && source var/dummy/vault.env
exec .venv/bin/uvicorn app.api.main:app --port ${PORT:-8041} > var/ui-tour-api-${PORT:-8041}.log 2>&1
