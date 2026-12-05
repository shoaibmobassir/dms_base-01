#!/usr/bin/env bash
# Put new AI provider keys on the production server and restart what reads them (plan 39). Prints no secrets.
#
#   deploy/set_ai_keys.sh ../seceret_pre/client-ai.env
#
# The file (KEY=value lines; only these are read):
#   OPENROUTER_API_KEY=sk-or-v1-...                 BGE-M3 embeddings (firms on bge-m3-1024)
#   NVIDIA_API_KEY=nvapi-...                        document parsing (firms with pdf_parser nvidia)
#   NVIDIA_API_KEY_2=nvapi-...   NVIDIA_API_KEY_3=  optional: more keys, requests take turns
#
# They become the server's secret files embedding_api_key and nvidia_api_key (owned by the app's user, 0400), which
# the app reads at start; api, worker and jobs are then restarted (a few seconds; uploads already queued carry on).
# Needs SSH to the server (a temporary security-group rule, as for deploy/release.sh).
set -euo pipefail
FILE="${1:?usage: deploy/set_ai_keys.sh <env file>}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
REPO="$(cd "$(git -C "$HERE" rev-parse --path-format=absolute --git-common-dir)/.." && pwd)"
SECRETS="${SECRETS:-$(dirname "$REPO")/seceret_pre}"
HOST="${HOST:-15.252.33.110}"
KEY="$SECRETS/precentis-prod-mumbai.pem"
SSH=(ssh -i "$KEY" -o "UserKnownHostsFile=\"$SECRETS/known_hosts_prod\"" -o StrictHostKeyChecking=yes -o BatchMode=yes "ubuntu@$HOST")

value() { sed -n "s/^$1=//p" "$FILE" | tail -1 | tr -d '\r'; }
embed=$(value OPENROUTER_API_KEY)
nv=$(for k in NVIDIA_API_KEY NVIDIA_API_KEY_2 NVIDIA_API_KEY_3 NVIDIA_API_KEY_4; do value "$k"; done | grep -v '^$' | paste -sd, -)
[ -n "$embed" ] || [ -n "$nv" ] || { echo "no OPENROUTER_API_KEY or NVIDIA_API_KEY in $FILE" >&2; exit 1; }

put() {  # put <secret file name> <value>
  printf %s "$2" | "${SSH[@]}" "f=/opt/precentis/deploy/secrets/$1; sudo rm -f \$f.new; umask 077; cat > /tmp/.k && sudo mv /tmp/.k \$f.new && sudo chown 10001:1000 \$f.new && sudo chmod 400 \$f.new && sudo mv \$f.new \$f"
  echo "  $1 updated (${#2} characters)"
}
[ -n "$embed" ] && put embedding_api_key "$embed"
[ -n "$nv" ] && put nvidia_api_key "$nv"
"${SSH[@]}" 'cd /opt/precentis/deploy && docker compose -f docker-compose.prod.yml --env-file .env.compose restart api worker jobs >/dev/null 2>&1 && echo "  api, worker and jobs restarted"'
for _ in $(seq 1 40); do
  code=$(curl -s -o /dev/null -w '%{http_code}' https://app.precentis.com/api/system/ready || true)
  [ "$code" = 200 ] && break; sleep 3
done
echo "  ready: $code"
