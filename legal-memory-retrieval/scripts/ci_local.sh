#!/usr/bin/env bash
# Runs the CI jobs (.github/workflows/ci.yml: api, isolation, frontend; plus the schema drift check) on this machine,
# against a throwaway Postgres on :55511 that this script creates and removes. For when hosted CI cannot run.
#
#   scripts/ci_local.sh            # all jobs
#   scripts/ci_local.sh api        # one of: api isolation drift frontend
# Needs docker, a Python venv (set PY=… if .venv is not here) and node. Never touches any other database.
set -uo pipefail
cd "$(dirname "$0")/.."
PY="${PY:-.venv/bin/python}"
PORT=55511; NAME=legal-ci-local
base="postgresql://legal:legal@127.0.0.1:$PORT/legal_memory"
jobs=("$@"); [ ${#jobs[@]} -eq 0 ] && jobs=(api isolation drift frontend)
fail=0

fresh_db() {  # a new empty database named legal_memory
  docker rm -f $NAME >/dev/null 2>&1
  docker run -d --name $NAME --shm-size=512m -p 127.0.0.1:$PORT:5432 -e POSTGRES_USER=legal -e POSTGRES_PASSWORD=legal \
    -e POSTGRES_DB=legal_memory pgvector/pgvector:pg16 >/dev/null || exit 2
  for _ in $(seq 1 60); do docker exec $NAME pg_isready -U legal -d legal_memory >/dev/null 2>&1 && break; sleep 1; done
  sleep 2
}
env_base() { export DATABASE_URL="$base" REDIS_URL=redis://127.0.0.1:6380 AUTH_ENABLED=false RERANK_ENABLED=false WARM_MODELS=0
             unset APP_DATABASE_URL AUTH_DATABASE_URL; }
tests_in() { grep -A40 "$1" ../.github/workflows/ci.yml | grep -oE 'tests/[a-z_0-9]+\.py' | awk '!s[$0]++'; }

job_api() {
  fresh_db; env_base
  "$PY" scripts/migrate.py >/dev/null && "$PY" scripts/provision_roles.py --dev >/dev/null &&
  "$PY" scripts/seed_ci_minimal.py >/dev/null && "$PY" scripts/seed_demo.py --anchor 2026-09-24 >/dev/null || return 1
  # The contract suite named in ci.yml (job "api"), minus the isolation list.
  export APP_DATABASE_URL="postgresql://precentis_app:precentis_app@127.0.0.1:$PORT/legal_memory"   # requests run as the provisioned logins, as in ci.yml
  export AUTH_DATABASE_URL="postgresql://precentis_auth:precentis_auth@127.0.0.1:$PORT/legal_memory"
  # shellcheck disable=SC2046
  "$PY" -m pytest -q --tb=line $(awk '/Production contract suite/{f=1} f&&/tests\/test_/{print $1} /frontend:/{f=0}' ../.github/workflows/ci.yml)
}
job_isolation() {
  fresh_db; env_base
  "$PY" scripts/migrate.py >/dev/null && "$PY" scripts/provision_roles.py --dev >/dev/null &&
  "$PY" scripts/seed_ci_minimal.py >/dev/null && "$PY" scripts/seed_demo.py --anchor 2026-09-24 >/dev/null || return 1
  export APP_DATABASE_URL="postgresql://precentis_app:precentis_app@127.0.0.1:$PORT/legal_memory"
  export AUTH_DATABASE_URL="postgresql://precentis_auth:precentis_auth@127.0.0.1:$PORT/legal_memory"
  # shellcheck disable=SC2046
  "$PY" -m pytest -q --tb=line $(awk '/Firm isolation, sign-in/{f=1} f&&/tests\/test_/{print $1}' ../.github/workflows/ci.yml)
}
job_drift() { fresh_db; env_base; "$PY" scripts/check_schema_drift.py; }
job_frontend() { (cd frontend && npm ci --no-audit --no-fund >/dev/null && npm run build); }

for j in "${jobs[@]}"; do
  echo "=== $j"; "job_$j"; rc=$?; echo "=== $j: $([ $rc -eq 0 ] && echo ok || echo FAILED)"; [ $rc -ne 0 ] && fail=1
done
docker rm -f $NAME >/dev/null 2>&1
exit $fail
