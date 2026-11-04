"""Check that stored version files are still the bytes recorded when each version was made (plan 38, phase 1).

Once a day a sample of versions with a ``file_sha256`` is read back and hashed. A file that is missing or whose
bytes differ is written to the audit trail as ``document.version.integrity`` with outcome ``failure`` (the audit
view filters on it), so an administrator learns of a damaged or altered store before someone relies on it.
"""
from __future__ import annotations

import logging
import threading

log = logging.getLogger(__name__)

INTERVAL_SECONDS = 24 * 3600
SAMPLE = 50
_started = False
_stop = threading.Event()


def check_sample(sample: int = SAMPLE) -> dict[str, int]:
    """Re-hash up to ``sample`` random stored versions of the current firm. Returns counts."""
    from app.audit import events as audit
    from app.db.connection import connect
    from app.storage.object_store import content_sha256_bytes, get_object_store

    with connect() as conn:
        rows = conn.execute(
            """SELECT v.version_id, v.document_id, v.version_number, v.storage_uri, v.file_sha256, d.matter_id
               FROM document_versions v JOIN documents d ON d.document_id = v.document_id
               WHERE v.file_sha256 IS NOT NULL AND v.storage_uri IS NOT NULL AND v.deleted_at IS NULL
               ORDER BY random() LIMIT %s""", (sample,)).fetchall()
    store = get_object_store()
    counts = {"checked": 0, "mismatched": 0, "missing": 0}
    for r in rows:
        counts["checked"] += 1
        try:
            found = content_sha256_bytes(store.get(r["storage_uri"]))
        except FileNotFoundError:
            found = None
        if found == r["file_sha256"]:
            continue
        counts["missing" if found is None else "mismatched"] += 1
        audit.record("document.version.integrity", member_id=None, outcome="failure", object_type="document",
                     object_id=r["document_id"], matter_id=r["matter_id"],
                     detail={"version_id": r["version_id"], "version_number": r["version_number"],
                             "expected_sha256": r["file_sha256"], "found_sha256": found,
                             "problem": "file missing" if found is None else "bytes changed"})
    if counts["mismatched"] or counts["missing"]:
        log.error("version file check: %s", counts)
    return counts


def _loop() -> None:
    from app.db.firm_context import for_each_firm

    while not _stop.is_set():
        try:
            for_each_firm(check_sample)
        except Exception:  # a failed pass is retried on the next tick
            log.exception("version file check failed")
        _stop.wait(INTERVAL_SECONDS)


def start() -> None:
    global _started
    if _started:
        return
    _started = True
    _stop.clear()
    threading.Thread(target=_loop, name="version-integrity", daemon=True).start()


def stop() -> None:
    _stop.set()
