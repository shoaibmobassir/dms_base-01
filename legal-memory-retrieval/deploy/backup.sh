#!/usr/bin/env bash
# Nightly backup of the production stack (plan 36). Run on the server from cron as the user that runs docker:
#   30 2 * * * /opt/precentis/deploy/backup.sh >> /opt/precentis/backups/backup.log 2>&1
# Writes db.dump (pg_dump custom format), objects.tar.gz (stored originals) and SHA256SUMS to
# /opt/precentis/backups/<UTC stamp>/, keeps the newest KEEP copies, and uploads each copy to s3://$BACKUP_BUCKET/
# when the instance has a role that may write there (no keys are stored on the server).
set -euo pipefail
export PATH="$PATH:/usr/local/bin:/snap/bin"   # cron starts with a bare PATH

cd "$(dirname "$0")"
ROOT=/opt/precentis/backups
KEEP=${KEEP:-7}
BACKUP_BUCKET=${BACKUP_BUCKET:-}
C="docker compose -f docker-compose.prod.yml --env-file .env.compose"
stamp=$(date -u +%Y%m%dT%H%M%SZ)
dir="$ROOT/$stamp"
umask 077
mkdir -p "$dir"

$C exec -T postgres pg_dump -U legal -d legal_memory -Fc > "$dir/db.dump"
$C exec -T api tar czf - -C /app/data/object_store . > "$dir/objects.tar.gz"
(cd "$dir" && sha256sum db.dump objects.tar.gz > SHA256SUMS)
test -s "$dir/db.dump"
echo "$(date -u +%FT%TZ) backup $stamp db=$(stat -c %s "$dir/db.dump") objects=$(stat -c %s "$dir/objects.tar.gz")"

if [ -n "$BACKUP_BUCKET" ]; then
  if aws s3 cp --recursive --only-show-errors "$dir" "s3://$BACKUP_BUCKET/$stamp/"; then
    echo "$(date -u +%FT%TZ) uploaded $stamp to s3://$BACKUP_BUCKET/"
  else
    echo "$(date -u +%FT%TZ) UPLOAD FAILED for $stamp (does the instance have its backup role?)"
  fi
fi

ls -1d "$ROOT"/20*Z 2>/dev/null | sort | head -n -"$KEEP" | xargs -r rm -rf
