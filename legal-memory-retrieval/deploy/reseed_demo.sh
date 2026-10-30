#!/usr/bin/env bash
# Rebuild the demo firm on the production server from scratch (plan 36), keeping the access accounts' passwords and
# authenticators. Run on the server from /opt/precentis/deploy, after copying the drafted matter files
# (var/case_corpus, made by scripts/case_corpus.py) to /opt/precentis/src/var/case_corpus:
#
#   ./reseed_demo.sh            # backup → keep sign-in secrets → empty database and file store → migrate → seed
#                               # → lock down → access accounts back with their old secrets → diary, arguments,
#                               #   templates, projects, news → start
#
# Destroys every matter, document and person on the server and puts the demo firm back. Prints no secrets.
set -euo pipefail
cd "$(dirname "$0")"
C="docker compose -f docker-compose.prod.yml --env-file .env.compose"
KEEP_EMAILS=${KEEP_EMAILS:-"precentis@gmail.com e2e-check@example.com investor@asterrowe.example"}
CORPUS=/opt/precentis/src/var/case_corpus
WORK=/opt/precentis/backups/reseed-$(date -u +%Y%m%dT%H%M%SZ)
umask 077   # the log and the kept secrets are owner-only
mkdir -p "$WORK"
psql() { $C exec -T postgres psql -v ON_ERROR_STOP=1 -U legal "$@"; }
in_list=$(printf "'%s'," $KEEP_EMAILS); in_list=${in_list%,}

[ -d "$CORPUS" ] && [ "$(ls "$CORPUS" | wc -l)" -ge 1 ] || { echo "no drafted matter files in $CORPUS" >&2; exit 1; }

echo "1/8 backup"
./backup.sh

echo "2/8 keep the access accounts' sign-in secrets"
psql -d legal_memory -At -c "COPY (SELECT lower(m.email), c.password_hash, t.secret_enc, t.confirmed_at, coalesce(t.last_step, 0)
    FROM members m JOIN member_credentials c USING (member_id) LEFT JOIN member_totp t USING (member_id)
    WHERE lower(m.email) IN ($in_list)) TO STDOUT WITH CSV" > "$WORK/keep.csv"
echo "   kept $(wc -l < "$WORK/keep.csv") accounts"

echo "3/8 empty the database and the file store"
$C stop api worker jobs
psql -d postgres -c "DROP DATABASE IF EXISTS legal_memory WITH (FORCE)" -c "CREATE DATABASE legal_memory OWNER legal"
$C run --rm --no-deps -u 0 api sh -c 'rm -rf /app/data/object_store/* /app/data/object_store/.[!.]* 2>/dev/null; true'

echo "4/8 migrate and provision the request logins"
$C run --rm --no-deps -e ENV=development -e APP_DATABASE_URL= -e AUTH_DATABASE_URL= api python scripts/migrate.py | tail -1
$C run --rm --no-deps -e ENV=development -e APP_DATABASE_URL= -e AUTH_DATABASE_URL= api python scripts/provision_roles.py > /dev/null   # it prints connection strings

echo "5/8 seed the demo firm (development sign-in exists only inside this one-off container)"
$C run --rm --no-deps --name precentis-seed -v "$CORPUS:/app/var/case_corpus:ro" \
  -e ENV=development -e AUTH_ENABLED=false -e INGEST_MODE=inline -e RUN_BACKGROUND_JOBS=false -e WARM_MODELS=0 \
  api sh -c 'uvicorn app.api.main:app --host 127.0.0.1 --port 8070 > /tmp/seed-api.log 2>&1 &
    for i in $(seq 1 120); do python -c "import urllib.request; urllib.request.urlopen(\"http://127.0.0.1:8070/api/system/health\")" 2>/dev/null && break; sleep 2; done
    python scripts/seed_aster_rowe.py --base http://127.0.0.1:8070 --force-db --limit-matters 40' > "$WORK/seed.log" 2>&1 || {
  echo "   seed failed; see $WORK/seed.log" >&2; tail -20 "$WORK/seed.log" >&2; exit 1; }
grep -c "· docs on" "$WORK/seed.log" | sed 's/^/   matters with documents: /'

echo "6/8 lock down: no seeded logins or keys, the empty default firm suspended"
FIRM=$(psql -d legal_memory -At -c "SELECT firm_id FROM firms WHERE slug = 'aster-rowe'")
psql -d legal_memory -q <<SQL
DELETE FROM member_totp WHERE member_id IN (SELECT member_id FROM members WHERE firm_id = '$FIRM');
DELETE FROM member_recovery_codes WHERE member_id IN (SELECT member_id FROM members WHERE firm_id = '$FIRM');
DELETE FROM member_credentials WHERE member_id IN (SELECT member_id FROM members WHERE firm_id = '$FIRM');
UPDATE api_keys SET revoked_at = now() WHERE revoked_at IS NULL AND firm_id = '$FIRM';
SQL
$C run --rm --no-deps api python scripts/create_firm.py --suspend FIRM-00001 > /dev/null

echo "7/8 the access accounts, with their old passwords and authenticators"
$C run --rm --no-deps -v "$WORK:/out" -u 0 api python scripts/create_demo_access.py --firm aster-rowe \
  --admin "Precentis Owner <precentis@gmail.com>" --investor "E2E Check <e2e-check@example.com>" --days 30 \
  --out /out/access-admin.md | tail -2
$C run --rm --no-deps -v "$WORK:/out" -u 0 api python scripts/create_demo_access.py --firm aster-rowe \
  --investor "Demo Investor <investor@asterrowe.example>" --investor-role partner --days 60 --ai-requests 150 \
  --uploads 50 --agent-calls 1500 --ai-tokens 1000000 --mcp-keys --out /out/access-investor.md | tail -1
docker cp "$WORK/keep.csv" "$($C ps -q postgres):/tmp/keep.csv"
psql -d legal_memory -q <<SQL
SELECT set_config('app.firm_id', '$FIRM', false);
CREATE TEMP TABLE keep (email text, password_hash text, secret_enc text, confirmed_at timestamptz, last_step bigint);
\copy keep FROM '/tmp/keep.csv' WITH CSV
UPDATE member_credentials c SET password_hash = k.password_hash, failed_count = 0, locked_until = NULL
  FROM keep k JOIN members m ON lower(m.email) = k.email WHERE c.member_id = m.member_id;
INSERT INTO member_totp (member_id, firm_id, secret_enc, confirmed_at, last_step)
  SELECT m.member_id, m.firm_id, k.secret_enc, k.confirmed_at, k.last_step FROM keep k JOIN members m ON lower(m.email) = k.email
  WHERE k.secret_enc IS NOT NULL ON CONFLICT (member_id) DO UPDATE SET secret_enc = EXCLUDED.secret_enc,
  confirmed_at = EXCLUDED.confirmed_at, last_step = EXCLUDED.last_step;
-- the shared investor account: knowledge and risk roles, edit access to every demo matter while the account lasts
INSERT INTO member_roles (member_id, firm_id, role_key, granted_by)
  SELECT m.member_id, m.firm_id, r, 'demo-access' FROM members m, unnest(ARRAY['knowledge_manager', 'risk_compliance']) r
  WHERE lower(m.email) = 'investor@asterrowe.example' ON CONFLICT DO NOTHING;
INSERT INTO matter_grants (grant_id, matter_id, principal_type, principal_id, level, reason, expires_at, granted_by, firm_id)
  SELECT 'GRT-' || substr(md5(random()::text || x.matter_id), 1, 12), x.matter_id, 'member', m.member_id, 'edit',
         'Investor demo: access to every demo matter', m.expires_at, 'demo-access', x.firm_id
  FROM matters x JOIN members m ON m.firm_id = x.firm_id AND lower(m.email) = 'investor@asterrowe.example'
  ON CONFLICT (matter_id, principal_type, principal_id) DO UPDATE SET level = 'edit', expires_at = EXCLUDED.expires_at;
SQL
$C exec -T -u 0 postgres rm -f /tmp/keep.csv
# The passwords in these files were replaced by the kept ones; the investor's new AI-tool key is in access-investor.md
# (owner-only): copy that line into the credentials file, then delete the file.
rm -f "$WORK/access-admin.md"

echo "7b/8 the diary, arguments, templates, projects and the investor's news (from the case files)"
$C run --rm --no-deps --name precentis-seed-extras -v "$CORPUS:/app/var/case_corpus:ro" \
  -e ENV=development -e AUTH_ENABLED=false -e INGEST_MODE=inline -e RUN_BACKGROUND_JOBS=false -e WARM_MODELS=0 \
  api sh -c 'uvicorn app.api.main:app --host 127.0.0.1 --port 8070 > /tmp/seed-api.log 2>&1 &
    for i in $(seq 1 120); do python -c "import urllib.request; urllib.request.urlopen(\"http://127.0.0.1:8070/api/system/health\")" 2>/dev/null && break; sleep 2; done
    python scripts/seed_demo_extras.py --base http://127.0.0.1:8070 --investor investor@asterrowe.example' > "$WORK/extras.log" 2>&1 \
  || { echo "   extras failed; see $WORK/extras.log" >&2; tail -20 "$WORK/extras.log" >&2; }
grep -c '^  !' "$WORK/extras.log" | sed 's/^/   requests refused: /'

echo "8/8 start"
$C up -d > /dev/null 2>&1
for _ in $(seq 1 60); do [ "$(docker inspect -f '{{.State.Health.Status}}' precentis-api-1)" = healthy ] && break; sleep 5; done
echo "   api $(docker inspect -f '{{.State.Health.Status}}' precentis-api-1); log and backup in $WORK"
