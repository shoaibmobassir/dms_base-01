#!/bin/zsh
# The audit server (plan 27a §2): this checkout's API and built UI on :8040, real sign-in, row-level security,
# every feature switched on. Build the UI first (cd frontend && npm run build); stop with: kill $(cat var/ui-tour-api.pid)
cd "$(dirname "$0")/../.."
export APP_DATABASE_URL=postgresql://precentis_app:precentis_app@localhost:55432/legal_memory
export AUTH_DATABASE_URL=postgresql://precentis_auth:precentis_auth@localhost:55432/legal_memory
export AUTH_ENABLED=true HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 MODEL_DEVICE=cpu PUBLIC_BASE_URL=http://127.0.0.1:${PORT:-8040}
export FEATURE_ASK=true FEATURE_ASSISTANT=true FEATURE_AI_REVIEW=true FEATURE_RESEARCH=true FEATURE_WORD_EDITOR=true \
  FEATURE_PROJECTS=true FEATURE_KNOWLEDGE=true FEATURE_MAIL_SYNC=true FEATURE_MCP=true
mkdir -p var
nohup .venv/bin/uvicorn app.api.main:app --port ${PORT:-8040} > var/ui-tour-api.log 2>&1 &
echo $! > var/ui-tour-api.pid
echo "API on :${PORT:-8040} (pid $(cat var/ui-tour-api.pid)); log var/ui-tour-api.log"
