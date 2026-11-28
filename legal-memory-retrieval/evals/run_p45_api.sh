#!/usr/bin/env bash
set -euo pipefail
: "${DATABASE_URL:?Set DATABASE_URL to the Plan 45 Codex clone}"
if [[ "$(psql "$DATABASE_URL" -Atqc 'SELECT current_database()')" != legal_memory_p45_codex ]]; then
  echo "Use legal_memory_p45_codex" >&2
  exit 1
fi
export APP_DATABASE_URL="$DATABASE_URL" AUTH_DATABASE_URL="$DATABASE_URL"
export ALLOW_SHARED_OWNER_DB=1 AUTH_ENABLED=false ASK_VERSION_HISTORY=1
export REDIS_URL="${P45_REDIS_URL:-redis://127.0.0.1:6380/13}" RATE_LIMIT_ASK_PER_MINUTE=180
exec "${P45_PYTHON:-python}" -m uvicorn app.api.main:app --host 127.0.0.1 --port 8031
