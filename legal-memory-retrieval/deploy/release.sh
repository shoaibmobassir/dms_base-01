#!/usr/bin/env bash
# Ship the checked-out commit to the production server (plan 36), from the owner's machine:
#   deploy/release.sh                     # sync, build, roll api/worker/jobs, wait for ready, run the e2e check
#   SKIP_E2E=1 deploy/release.sh
# Reads the server keys from SECRETS (default: seceret_pre beside the repository); prints no secrets.
# Refuses to ship uncommitted changes, so the deployed build is always a commit you can name.
set -euo pipefail

HERE="$(cd "$(dirname "$0")/.." && pwd)"
REPO="$(cd "$(git -C "$HERE" rev-parse --path-format=absolute --git-common-dir)/.." && pwd)"   # the main checkout, also from a worktree
SECRETS="${SECRETS:-$(dirname "$REPO")/seceret_pre}"
HOST="${HOST:-13.200.57.234}"  # EIP eipalloc-03134836beda7caf4 since 28 Nov (15.252.33.110 was released)
BASE="${BASE:-https://app.precentis.com}"
SUPABASE_URL="${VITE_SUPABASE_URL:-https://rlinmgdscdfcjvamhiyt.supabase.co}"
# The publishable key is meant for browsers (the OAuth consent page); it comes from the owner's Supabase settings file.
SUPABASE_KEY="${VITE_SUPABASE_PUBLISHABLE_KEY:-$(sed -n 's/^SUPABASE_PUBLISHABLE_KEY=//p' "$SECRETS/supabase-prod.env" 2>/dev/null)}"
KEY="$SECRETS/precentis-prod-mumbai.pem"
# ssh splits UserKnownHostsFile on spaces (the secrets folder has one), so the path is double-quoted inside the value.
SSH="ssh -i '$KEY' -o 'UserKnownHostsFile=\"$SECRETS/known_hosts_prod\"' -o StrictHostKeyChecking=yes -o BatchMode=yes"

cd "$HERE"
if [ -n "$(git status --porcelain -- app scripts frontend/src requirements.lock Dockerfile deploy)" ]; then
  echo "Uncommitted changes under app/ scripts/ frontend/src deploy/ — commit first." >&2
  exit 1
fi
rev=$(git rev-parse --short HEAD)
echo "→ shipping $rev to $HOST"

rsync -az --delete --exclude node_modules --exclude __pycache__ --exclude '.env*' -e "$SSH" \
  app scripts frontend requirements.lock Dockerfile "ubuntu@$HOST:/opt/precentis/src/"
rsync -az -e "$SSH" deploy/backup.sh deploy/docker-compose.prod.yml deploy/Caddyfile "ubuntu@$HOST:/opt/precentis/deploy/"

eval "$SSH ubuntu@$HOST" bash -s -- "$rev" "$SUPABASE_URL" "$SUPABASE_KEY" <<'REMOTE'
set -euo pipefail
rev=$1; supabase=$2; supabase_key=${3:-}
cd /opt/precentis/src
docker build -q --build-arg VITE_SUPABASE_URL="$supabase" --build-arg VITE_SUPABASE_PUBLISHABLE_KEY="$supabase_key" --label "precentis.rev=$rev" -t precentis-api:latest -t "precentis-api:$rev" . >/dev/null
cd /opt/precentis/deploy
docker compose -f docker-compose.prod.yml --env-file .env.compose up -d caddy api worker jobs >/dev/null 2>&1
for _ in $(seq 1 60); do
  [ "$(docker inspect -f '{{.State.Health.Status}}' precentis-api-1)" = healthy ] && break; sleep 5
done
echo "  api $(docker inspect -f '{{.State.Health.Status}}' precentis-api-1), image $rev"
docker image prune -f --filter "until=168h" >/dev/null
REMOTE

code=$(curl -s -o /dev/null -w '%{http_code}' "$BASE/api/system/ready")
echo "→ $BASE/api/system/ready: $code"
[ "$code" = 200 ] || exit 1
if [ -z "${SKIP_E2E:-}" ] && [ -f "$SECRETS/precentis-prod-credentials.md" ]; then
  "$HERE/.venv/bin/python" scripts/e2e_production_check.py "$BASE" "$SECRETS/precentis-prod-credentials.md" \
    --check-account "${E2E_ACCOUNT:-e2e-check@example.com}" --admin "${E2E_ADMIN:-precentis@gmail.com}"
fi
