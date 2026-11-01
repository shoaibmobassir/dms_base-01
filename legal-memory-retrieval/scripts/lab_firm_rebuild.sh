#!/bin/zsh
# Rebuild the Calderwood & Harkness lab database from nothing (plan 29 W9). Touches only legal_memory_lab and var/lab.
#   scripts/lab_firm_rebuild.sh <path to harvey-labs/tasks/firm-knowledge>
# Stop any server on legal_memory_lab first. Then run the API with AUTH=false scripts/ui_tour/run_lab_api.sh and
#   scripts/seed_lab_firm.py --root <same path>   (see docs/plan/29b_lab_data.md)
set -euo pipefail
cd "$(dirname "$0")/.."
DATA=${1:?path to harvey-labs tasks/firm-knowledge}
PG=postgresql://legal:legal@localhost:55432
busy=$(psql $PG/postgres -Atc "select count(*) from pg_stat_activity where datname='legal_memory_lab'")
[[ $busy == 0 ]] || { echo "legal_memory_lab is in use ($busy connections): stop its server first"; exit 1; }
psql $PG/postgres -q -c "drop database if exists legal_memory_lab" -c "create database legal_memory_lab"
rm -rf var/lab/object-store var/lab/lab-firm-accounts.txt
export DATABASE_URL=$PG/legal_memory_lab DEFAULT_FIRM_ID=FIRM-00002 OBJECT_STORE_ROOT=$PWD/var/lab/object-store \
  APP_DATABASE_URL=postgresql://precentis_app:precentis_app@localhost:55432/legal_memory_lab \
  AUTH_DATABASE_URL=postgresql://precentis_auth:precentis_auth@localhost:55432/legal_memory_lab
.venv/bin/python scripts/migrate.py | tail -1
.venv/bin/python scripts/provision_roles.py --dev > /dev/null
DEFAULT_FIRM_ID=FIRM-00001 .venv/bin/python scripts/create_firm.py --name "Calderwood & Harkness LLP" --slug calderwood \
  --admin-name "Nora Whitcombe" --admin-email nora.whitcombe@calderwoodharkness.com \
  --domain calderwoodharkness.com --office "New York" | tail -1
.venv/bin/python scripts/lab_firm_extract.py "$DATA" --out var/lab/manifest.json
