#!/usr/bin/env bash
# Make Word documents show as pages in the demo (plan 48).
#  1. A converter: Gotenberg in Docker on :3055 (the server reads GOTENBERG_URL).
#  2. The document files: the demo DB's cloned documents point at /app/data/object_store/... (a path inside the
#     image they were built in). Copy the golden Aster Rowe files under ./data/object_store and repoint the rows.
# Usage: scripts/demo_files.sh <golden object_store dir> [--allow <db name>]   (the DB comes from DATABASE_URL)
set -euo pipefail
cd "$(dirname "$0")/.."
GOLDEN="${1:?path to the golden object_store folder}"; DB="${3:?--allow <database name>}"
[ "${2:-}" = "--allow" ] || { echo "pass --allow <database name>" >&2; exit 2; }
docker inspect gotenberg-demo >/dev/null 2>&1 || docker run -d --name gotenberg-demo -p 127.0.0.1:3055:3000 gotenberg/gotenberg:8 >/dev/null
docker start gotenberg-demo >/dev/null 2>&1 || true
mkdir -p data/object_store && cp -R "$GOLDEN/aster-rowe" data/object_store/
"${PY:-python}" - "$PWD" "$DB" <<'PY'
import os, sys, psycopg
root, db = sys.argv[1], sys.argv[2]
new, old = f"file://{root}/data/object_store/aster-rowe/", "file:///app/data/object_store/aster-rowe/"
with psycopg.connect(os.environ["DATABASE_URL"]) as c:
    if c.execute("select current_database()").fetchone()[0] != db:
        sys.exit(f"refusing: connected database is not {db}")
    for tbl, col in (("documents", "source_uri"), ("document_versions", "storage_uri")):
        n = c.execute(f"update {tbl} set {col} = %s || substr({col}, %s) where {col} like %s", (new, len(old) + 1, old + "%")).rowcount
        print(f"{tbl}: {n} rows repointed")
PY
echo "Start the API with GOTENBERG_URL=http://127.0.0.1:3055"
