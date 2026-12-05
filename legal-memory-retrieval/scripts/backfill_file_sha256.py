"""Record the SHA-256 of each stored version file that has none yet (plan 38, phase 1).

New versions record it when they are made. Older rows only had content_sha256 (a hash of the extracted text). A row
whose file cannot be read keeps NULL and is reported: it is shown as "not verifiable", never given a guessed hash.

    python scripts/backfill_file_sha256.py            # dry run: count what would be hashed
    python scripts/backfill_file_sha256.py --apply    # hash and record
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.connection import connect  # noqa: E402
from app.storage.object_store import content_sha256_bytes, get_object_store  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="write the hashes (default is a dry run)")
    parser.add_argument("--batch", type=int, default=200)
    args = parser.parse_args()
    store = get_object_store()
    hashed = unreadable = 0
    after = ""
    with connect("system") as conn:  # every firm's versions; each row already carries its firm
        total = conn.execute("SELECT count(*) AS n FROM document_versions WHERE storage_uri IS NOT NULL "
                             "AND file_sha256 IS NULL AND deleted_at IS NULL").fetchone()["n"]
        print(f"{total} versions have a stored file and no file hash")
        if not args.apply:
            return 0
        while True:
            rows = conn.execute(
                "SELECT version_id, storage_uri FROM document_versions WHERE storage_uri IS NOT NULL "
                "AND file_sha256 IS NULL AND deleted_at IS NULL AND version_id > %s ORDER BY version_id LIMIT %s",
                (after, args.batch)).fetchall()
            if not rows:
                break
            after = rows[-1]["version_id"]
            for r in rows:
                try:
                    digest = content_sha256_bytes(store.get(r["storage_uri"]))
                except Exception as exc:  # noqa: BLE001 — reported, left NULL
                    unreadable += 1
                    print(f"  not readable: {r['version_id']} {r['storage_uri']} ({type(exc).__name__})")
                    continue
                conn.execute("UPDATE document_versions SET file_sha256 = %s WHERE version_id = %s AND file_sha256 IS NULL",
                             (digest, r["version_id"]))
                hashed += 1
            conn.commit()
    print(f"hashed {hashed}; not readable {unreadable}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
