#!/usr/bin/env python3
"""File a folder of documents into a firm, one project per top-level folder (operator use, plan 39).

    python scripts/import_folder.py --firm FIRM-00003 --member MEM-00123 --root /import/vinvere \
        [--skip-top Personal] [--batch 100] [--dry-run]

Each top-level folder under ROOT becomes a project of that name (made once, owned by MEMBER); every file below it is
filed into the project keeping its sub-folders. The files go through the ordinary upload path: the same type and size
checks and virus scan, and the ingest worker then reads, parses and embeds them with the firm's own settings
(firms.embedding_profile, firms.pdf_parser).

Files the upload policy refuses (unsupported types, content that does not match its extension, too large) are listed,
not sent, so one bad file never fails a batch. Safe to run again: files already filed (ROOT/_imported.txt) are skipped.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.firm_context import use_firm  # noqa: E402
from app.ingest.upload_batch import create_upload_batch  # noqa: E402
from app.ingest.upload_policy import UploadRejected, check_type  # noqa: E402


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


def project_for(conn, member: str, title: str) -> str:
    row = conn.execute("SELECT project_id FROM projects WHERE title = %s AND owner_member_id = %s AND archived_at IS NULL",
                       (title, member)).fetchone()
    if row:
        return row["project_id"]
    from app.workspaces.projects import create_project

    return create_project(conn, member, {"title": title, "description": "Imported from the firm's office backup"})["project_id"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--firm", required=True)
    ap.add_argument("--member", required=True, help="who files them (owns the projects)")
    ap.add_argument("--root", required=True)
    ap.add_argument("--skip-top", action="append", default=[], help="a top-level folder to leave out (repeatable)")
    ap.add_argument("--batch", type=int, default=100)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    root = Path(a.root)
    done_file = root / "_imported.txt"
    done = set(done_file.read_text().splitlines()) if done_file.exists() else set()
    refused: list[str] = []
    filed = 0
    with use_firm(a.firm):
        with connect() as conn:
            if not conn.execute("SELECT 1 FROM members WHERE member_id = %s AND firm_id = %s AND active",
                                (a.member, a.firm)).fetchone():
                sys.exit(f"{a.member} is not an active member of {a.firm}")
        for top in sorted(p for p in root.iterdir() if p.is_dir() and p.name not in a.skip_top):
            files = sorted(p for p in top.rglob("*") if p.is_file())
            todo = []
            for f in files:
                rel = str(f.relative_to(root))
                if rel in done:
                    continue
                why = acceptable(f)
                if why:
                    refused.append(f"{rel}\t{why}")
                else:
                    todo.append(f)
            print(f"{top.name}: {len(files)} files, {len(todo)} to file", flush=True)
            if a.dry_run or not todo:
                continue
            with connect() as conn:
                project_id = project_for(conn, a.member, top.name)
            for i in range(0, len(todo), a.batch):
                group = todo[i:i + a.batch]
                handles = [f.open("rb") for f in group]
                try:
                    result = create_upload_batch(
                        files=[(str(f.relative_to(top)), h) for f, h in zip(group, handles)],
                        created_by=a.member, container_kind="project", container_id=project_id)
                except UploadRejected as exc:
                    print(f"  batch refused ({exc}); filing one by one", flush=True)
                    result = None
                finally:
                    for h in handles:
                        h.close()
                ok = group if result else []
                if result is None:
                    for f in group:
                        try:
                            with f.open("rb") as h:
                                create_upload_batch(files=[(str(f.relative_to(top)), h)], created_by=a.member,
                                                    container_kind="project", container_id=project_id)
                            ok.append(f)
                        except UploadRejected as exc:
                            refused.append(f"{f.relative_to(root)}\t{exc}")
                with done_file.open("a") as out:
                    out.writelines(f"{f.relative_to(root)}\n" for f in ok)
                filed += len(ok)
                print(f"  {project_id}: {filed} filed", flush=True)
    if refused:
        (root / "_refused.txt").write_text("\n".join(refused) + "\n")
    print(f"done: {filed} filed, {len(refused)} refused (see {root / '_refused.txt'})", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
