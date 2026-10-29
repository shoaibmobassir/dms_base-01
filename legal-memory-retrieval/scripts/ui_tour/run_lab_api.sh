#!/bin/zsh
# The Calderwood & Harkness lab server (plan 29 W9) in the foreground, for a supervised background task.
# Port 8072 unless PORT is set; AUTH=false for seeding (X-Member-Id), sign-in otherwise.
cd "$(dirname "$0")/../.."
export DATABASE_URL=postgresql://legal:legal@localhost:55432/legal_memory_lab DEFAULT_FIRM_ID=FIRM-00002 \
  OBJECT_STORE_ROOT="$PWD/var/lab/object-store" \
  APP_DATABASE_URL=postgresql://precentis_app:precentis_app@localhost:55432/legal_memory_lab \
  AUTH_DATABASE_URL=postgresql://precentis_auth:precentis_auth@localhost:55432/legal_memory_lab \
  AUTH_ENABLED=${AUTH:-true} HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 MODEL_DEVICE=cpu PUBLIC_BASE_URL=http://127.0.0.1:${PORT:-8072} \
  FEATURE_ASK=true FEATURE_ASSISTANT=true FEATURE_AI_REVIEW=true FEATURE_RESEARCH=true FEATURE_WORD_EDITOR=true \
  FEATURE_PROJECTS=true FEATURE_KNOWLEDGE=true FEATURE_MCP=true
mkdir -p var/lab/object-store
exec .venv/bin/uvicorn app.api.main:app --port ${PORT:-8072} > var/lab/api-${PORT:-8072}.log 2>&1
