#!/bin/zsh
# The audit server (plan 27a §2): this checkout's API and built UI on :8040, real sign-in, row-level security,
# every feature switched on. Build the UI first (cd frontend && npm run build); stop with: kill $(cat var/ui-tour-api.pid)
# DB=dummy runs it on the dummy firm (plan 28: database legal_memory_dummy, firm FIRM-00002, PORT 8041 by default),
# using its object store and with its accounts copied to var/dummy/.
cd "$(dirname "$0")/../.."
if [[ "$DB" == dummy ]]; then
  : ${PORT:=8041}
  # its files are recorded with absolute paths in the dummy worktree's store, so this server reads and writes there too
  export DATABASE_URL=postgresql://legal:legal@localhost:55432/legal_memory_dummy DEFAULT_FIRM_ID=FIRM-00002 \
    OBJECT_STORE_ROOT="${DUMMY_STORE:-$PWD/../../dummy-firm-dataset/legal-memory-retrieval/var/dummy-firm-object-store}"
  # its sign-in secrets were sealed with the vault key its seeding server used (kept in a git-ignored file)
  [[ -f var/dummy/vault.env ]] && source var/dummy/vault.env
  NAME=legal_memory_dummy
else
  NAME=legal_memory
fi
export APP_DATABASE_URL=postgresql://precentis_app:precentis_app@localhost:55432/$NAME
export AUTH_DATABASE_URL=postgresql://precentis_auth:precentis_auth@localhost:55432/$NAME
export AUTH_ENABLED=true HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 MODEL_DEVICE=cpu PUBLIC_BASE_URL=http://127.0.0.1:${PORT:-8040}
export FEATURE_ASK=true FEATURE_ASSISTANT=true FEATURE_AI_REVIEW=true FEATURE_RESEARCH=true FEATURE_WORD_EDITOR=true \
  FEATURE_PROJECTS=true FEATURE_KNOWLEDGE=true FEATURE_MAIL_SYNC=true FEATURE_MCP=true
mkdir -p var
nohup .venv/bin/uvicorn app.api.main:app --port ${PORT:-8040} > var/ui-tour-api-${PORT:-8040}.log 2>&1 &
echo $! > var/ui-tour-api-${PORT:-8040}.pid
echo "API on :${PORT:-8040} ($NAME, pid $!); log var/ui-tour-api-${PORT:-8040}.log; stop: kill \$(cat var/ui-tour-api-${PORT:-8040}.pid)"
