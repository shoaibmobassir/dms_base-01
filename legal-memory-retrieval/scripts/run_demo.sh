#!/bin/sh
# Run the app for a demo WITH sign-in on, against the database and files in .env (legal_memory_ctx: the two
# demo firms). Opens at http://localhost:8000/ui/ — sign in with an email and password from var/demo-firm-logins.md,
# then the six-digit code: `python scripts/demo_code.py "Clara Dufour"`.
#
#   scripts/run_demo.sh            # port 8000
#   scripts/run_demo.sh 8010       # another port
#
# Development and staging only. It never touches another server: it stops if the port is taken.
set -eu
cd "$(dirname "$0")/.."
PORT="${1:-8000}"

if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Port $PORT is already in use by:" >&2
  lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >&2
  echo "Stop that server or choose another port: scripts/run_demo.sh 8010" >&2
  exit 1
fi
if [ ! -f static/index.html ]; then
  echo "The screens are not built. Run: (cd frontend && npm run build)" >&2
  exit 1
fi
[ -f var/demo-firm-logins.md ] || echo "No var/demo-firm-logins.md yet: run python scripts/write_demo_firm_logins.py" >&2

# The database and file locations come from .env. Sign-in is on; the address must match what the browser shows.
export AUTH_ENABLED=true
export PUBLIC_BASE_URL="http://localhost:$PORT"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
PY=".venv/bin/python"
[ -x "$PY" ] || PY="python3"
DB=$("$PY" -c "from urllib.parse import urlparse; from app.config import settings; print(urlparse(settings.database_url).path.lstrip('/'))")
echo "Database: $DB   Files: $("$PY" -c "from app.config import settings; print(settings.object_store_root)")"
if [ "$DB" = "legal_memory" ] && [ -z "${DEMO_ALLOW_SHARED_DB:-}" ]; then
  echo "Refusing: .env points at the shared database 'legal_memory', not the demo firms (legal_memory_ctx)." >&2
  echo "Run from the checkout whose .env names the demo database, or set DEMO_ALLOW_SHARED_DB=1 if you mean it." >&2
  exit 1
fi
echo "Demo at http://localhost:$PORT/ui/   (sign-in on; Ctrl-C to stop)"
exec "$PY" -m uvicorn app.api.main:app --host 127.0.0.1 --port "$PORT"
