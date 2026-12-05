#!/usr/bin/env python3
"""File a folder of documents into a firm's matters (operator use, plan 39).

    python scripts/import_folder.py --firm FIRM-00003 --member MEM-00123 --root /import/vinvere \
        [--skip-top Personal] [--client "Office backup (imported)"] [--practice Litigation] [--batch 100] [--dry-run]

Each second-level folder (ROOT/<top>/<case>) becomes a matter "<top> — <case>", and the loose files of a top-level
folder a matter "<top> — general". The matters are open to the whole firm, led by MEMBER, under one client (CLIENT,
taken on once through a conflict check recorded as an import). Files keep their sub-folders inside the matter. Search
and Ask read matter documents, so this is where an existing archive belongs (projects and libraries are left out of
firm-wide retrieval). The files go through the ordinary upload path: the same type and size
checks and virus scan, and the ingest worker then reads, parses and embeds them with the firm's own settings
(firms.embedding_profile, firms.pdf_parser).

Files the upload policy refuses (unsupported types, content that does not match its extension, too large) are listed,
not sent, so one bad file never fails a batch. Safe to run again: files already filed (ROOT/_imported.txt) are skipped.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.firm_context import use_firm  # noqa: E402
from app.ingest.upload_batch import create_upload_batch  # noqa: E402
from app.ingest.upload_policy import UploadRejected, check_type  # noqa: E402
from app.workers.ingest import enqueue  # noqa: E402


def acceptable(path: Path) -> str | None:
    """None when the upload policy would take the file, else why not."""
    if path.name.startswith("~$") or path.name.startswith("."):
        return "temporary or hidden file"
    size = path.stat().st_size
    if size == 0:
        return "empty"
    if size > settings.max_upload_file_mb * 1024 * 1024:
        return f"larger than {settings.max_upload_file_mb} MB"
    try:
        with path.open("rb") as f:
            check_type(path.name, f.read(8192))
    except UploadRejected as exc:
        return str(exc)
    return None


def client_for(conn, member: str, name: str) -> tuple[str, str]:
    """The import's client (client_id, its intake conflict check), taken on once."""
    from app.firm import clients

    row = conn.execute("SELECT client_id, intake_check_id FROM clients WHERE lower(name) = lower(%s) AND merged_into IS NULL",
                       (name,)).fetchone()
    if row:
        return row["client_id"], row["intake_check_id"]
    check = clients.run_check(conn, member, [name], purpose=f"Import of the firm's existing files: {name}")
    check_id = check.get("check_id") or check.get("id")
    if (check.get("decision") or "") not in ("clear", "waived"):
        clients.decide(conn, member, check_id, "clear", "The firm's own archive, imported by the operator")
    made = clients.create_client(conn, member, {"name": name, "check_id": check_id, "confirm_not_duplicate": True})
    return (made.get("client") or made)["client_id"], check_id


def matter_for(conn, member: str, client: tuple[str, str], title: str, practice: str) -> str:
    row = conn.execute("SELECT matter_id FROM matters WHERE client_id = %s AND title = %s", (client[0], title)).fetchone()
    if row:
        return row["matter_id"]
    from app.firm.matters import create_matter

    made = create_matter(conn, member, {"title": title, "client_id": client[0], "practice_area": practice,
                                        "access_mode": "open", "lead_member_id": member, "conflict_check_id": client[1]})
    return (made.get("matter") or made)["matter_id"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--firm", required=True)
    ap.add_argument("--member", required=True, help="who files them (owns the projects)")
    ap.add_argument("--root", required=True)
    ap.add_argument("--skip-top", action="append", default=[], help="a top-level folder to leave out (repeatable)")
    ap.add_argument("--client", default="Office backup (imported)")
    ap.add_argument("--practice", default="Litigation")
    ap.add_argument("--batch", type=int, default=100)
    ap.add_argument("--exclude-regex", default="", help="file names never to file (case-insensitive), e.g. personal papers")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    root = Path(a.root)
    done_file = root / "_imported.txt"
    done = set(done_file.read_text().splitlines()) if done_file.exists() else set()
    # Taken out on purpose (scripts/exclude_documents.py): "<matter title>\t<path inside it>"; never filed again.
    excluded_file = root / "_excluded.txt"
    excluded = set(excluded_file.read_text().splitlines()) if excluded_file.exists() else set()
    skip_name = re.compile(a.exclude_regex, re.I) if a.exclude_regex else None
    refused: list[str] = []
    filed = 0
    with use_firm(a.firm):
        with connect() as conn:
            if not conn.execute("SELECT 1 FROM members WHERE member_id = %s AND firm_id = %s AND active",
                                (a.member, a.firm)).fetchone():
                sys.exit(f"{a.member} is not an active member of {a.firm}")
        groups: dict[tuple[str, str], list[Path]] = {}
        for top in sorted(p for p in root.iterdir() if p.is_dir() and p.name not in a.skip_top):
            for f in sorted(p for p in top.rglob("*") if p.is_file()):
                inner = f.relative_to(top)
                case = inner.parts[0] if len(inner.parts) > 1 else ""
                groups.setdefault((top.name, case), []).append(f)
        client = None
        for (top, case), files in groups.items():
            base = root / top / case if case else root / top
            todo = []
            title = f"{top} — {case or 'general'}"
            for f in files:
                rel = str(f.relative_to(root))
                if rel in done or f"{title}\t{f.relative_to(base)}" in excluded or (skip_name and skip_name.search(f.name)):
                    continue
                why = acceptable(f)
                if why:
                    refused.append(f"{rel}\t{why}")
                else:
                    todo.append(f)
            print(f"{title}: {len(files)} files, {len(todo)} to file", flush=True)
            if a.dry_run or not todo:
                continue
            with connect() as conn:
                client = client or client_for(conn, a.member, a.client)
                matter_id = matter_for(conn, a.member, client, title, a.practice)
            for i in range(0, len(todo), a.batch):
                group = todo[i:i + a.batch]
                handles = [f.open("rb") for f in group]
                try:
                    result = create_upload_batch(
                        files=[(str(f.relative_to(base)), h) for f, h in zip(group, handles)],
                        created_by=a.member, container_kind="matter", container_id=matter_id)
                except UploadRejected as exc:
                    print(f"  batch refused ({exc}); filing one by one", flush=True)
                    result = None
                finally:
                    for h in handles:
                        h.close()
                ok = group if result else []
                if result:
                    enqueue(result["batch_id"])  # the ingest worker reads, parses and embeds it
                if result is None:
                    for f in group:
                        try:
                            with f.open("rb") as h:
                                one = create_upload_batch(files=[(str(f.relative_to(base)), h)], created_by=a.member,
                                                          container_kind="matter", container_id=matter_id)
                            enqueue(one["batch_id"])
                            ok.append(f)
                        except UploadRejected as exc:
                            refused.append(f"{f.relative_to(root)}\t{exc}")
                with done_file.open("a") as out:
                    out.writelines(f"{f.relative_to(root)}\n" for f in ok)
                filed += len(ok)
                print(f"  {matter_id}: {filed} filed", flush=True)
    if refused:
        (root / "_refused.txt").write_text("\n".join(refused) + "\n")
    print(f"done: {filed} filed, {len(refused)} refused (see {root / '_refused.txt'})", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
