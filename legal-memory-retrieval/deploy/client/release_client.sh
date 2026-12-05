#!/usr/bin/env bash
# Ship the checked-out commit to a client's own stack on the production server (plan 39):
#   CLIENT_SLUG=<slug> CLIENT_DOMAIN=<domain> deploy/client/release_client.sh
# Builds image precentis-api:<slug>-<rev> from /opt/precentis-<slug>/src, so the main stack's source and image are
# never touched, then rolls only the client's services. One-time server setup: docs/runbooks/client-stack.md.
# Reads the server keys from SECRETS (default: seceret_pre beside the repository); prints no secrets.
set -euo pipefail

: "${CLIENT_SLUG:?set CLIENT_SLUG}"
: "${CLIENT_DOMAIN:?set CLIENT_DOMAIN}"
[[ "$CLIENT_SLUG" =~ ^[a-z0-9][a-z0-9-]{1,30}$ ]] || { echo "CLIENT_SLUG must be lower-case letters, digits, hyphens" >&2; exit 1; }
HERE="$(cd "$(dirname "$0")/../.." && pwd)"
REPO="$(cd "$(git -C "$HERE" rev-parse --path-format=absolute --git-common-dir)/.." && pwd)"
SECRETS="${SECRETS:-$(dirname "$REPO")/seceret_pre}"
HOST="${HOST:-15.252.33.110}"
KEY="$SECRETS/precentis-prod-mumbai.pem"
SSH="ssh -i '$KEY' -o 'UserKnownHostsFile=\"$SECRETS/known_hosts_prod\"' -o StrictHostKeyChecking=yes -o BatchMode=yes"
ROOT="/opt/precentis-$CLIENT_SLUG"

cd "$HERE"
if [ -n "$(git status --porcelain -- app scripts frontend/src requirements.lock Dockerfile deploy)" ]; then
  echo "Uncommitted changes under app/ scripts/ frontend/src deploy/ — commit first." >&2
  exit 1
fi
rev=$(git rev-parse --short HEAD)
echo "→ shipping $rev to client stack $CLIENT_SLUG on $HOST"

eval "$SSH ubuntu@$HOST" "test -f $ROOT/deploy/.env.production" \
  || { echo "$ROOT/deploy/.env.production is missing on the server: do the one-time setup first" >&2; exit 1; }
rsync -az --delete --exclude node_modules --exclude __pycache__ --exclude '.env*' -e "$SSH" \
  app scripts frontend requirements.lock Dockerfile "ubuntu@$HOST:$ROOT/src/"
rsync -az -e "$SSH" deploy/client/docker-compose.client.yml "ubuntu@$HOST:$ROOT/deploy/"

eval "$SSH ubuntu@$HOST" bash -s -- "$rev" "$CLIENT_SLUG" "$ROOT" <<'REMOTE'
set -euo pipefail
rev=$1; slug=$2; root=$3
image="precentis-api:$slug-$rev"
cd "$root/src"
docker build -q --label "precentis.rev=$rev" --label "precentis.client=$slug" -t "$image" . >/dev/null
cd "$root/deploy"
printf 'CLIENT_SLUG=%s\nIMAGE=%s\n' "$slug" "$image" > .env.compose
docker compose -f docker-compose.client.yml --env-file .env.compose up -d >/dev/null 2>&1
api="precentis-$slug-client-api-1"
for _ in $(seq 1 60); do
  [ "$(docker inspect -f '{{.State.Health.Status}}' "$api")" = healthy ] && break; sleep 5
done
echo "  $api $(docker inspect -f '{{.State.Health.Status}}' "$api"), image $image"
REMOTE

code=$(curl -s -o /dev/null -w '%{http_code}' "https://$CLIENT_DOMAIN/api/system/ready")
echo "→ https://$CLIENT_DOMAIN/api/system/ready: $code"
[ "$code" = 200 ]
