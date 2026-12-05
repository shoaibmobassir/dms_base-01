#!/usr/bin/env python3
"""Show or change which embedding model each firm uses.

    python scripts/firm_embedding_profile.py show
    python scripts/firm_embedding_profile.py set --firm FIRM-00003 --profile bge-m3-1024
    python scripts/firm_embedding_profile.py parser --firm FIRM-00003 --parser nvidia   # or text, or default

Changing a firm's model happens in this order, so its search never compares vectors from two models:
  1. every chunk and matter profile of the firm is embedded with the new model, in the new model's column,
     while search keeps using the old one;
  2. the firm is switched to the new model;
  3. after the servers' profile cache has expired, a last pass embeds anything uploaded meanwhile.
The old model's vectors are left in place, so switching back is immediate. Run it again after an interruption:
it only fills what is still empty.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from app.db.connection import connect
from app.db.firm_context import use_firm
from app.embeddings import profiles
from app.embeddings.pending import embed_firm, missing_vectors


def show() -> None:
    with connect("system") as conn:
        firms = conn.execute("SELECT firm_id, slug, status, embedding_profile, pdf_parser FROM firms WHERE status <> 'system' ORDER BY firm_id").fetchall()
    for f in firms:
        cover = []
        for key in profiles.PROFILES:
            missing, total = missing_vectors(f["firm_id"], key)
            cover.append(f"{key} {total - missing}/{total}")
        print(f"{f['firm_id']}  {f['slug']:<24} {f['status']:<9} uses {f['embedding_profile']:<12} pdf {f['pdf_parser'] or 'default':<7} vectors: " + ", ".join(cover))


def switch(firm_id: str, key: str) -> None:
    profile = profiles.get_profile(key)
    with connect("system") as conn:
        row = conn.execute("SELECT embedding_profile FROM firms WHERE firm_id = %s", (firm_id,)).fetchone()
    if row is None:
        raise SystemExit(f"no firm {firm_id}")
    print(f"{firm_id}: {row['embedding_profile']} -> {key}")
    profiles.embedder_for(profile).encode(["check the embedding service answers"])

    print("1/3 embedding chunks with the new model (search still uses the old one)")
    n = embed_firm(firm_id, profile_key=key, progress=lambda done: print(f"    {done} chunks", flush=True))
    missing, total = missing_vectors(firm_id, key)
    if missing:
        raise SystemExit(f"{missing} of {total} chunks still have no {key} vector; nothing was switched. Run again.")
    from app.km.profiles import rebuild

    with use_firm(firm_id), connect() as conn:
        matters = rebuild(conn, profile_key=key)
    print(f"    {n} chunks embedded, {total} in all; {matters} matter profiles rebuilt")

    print("2/3 switching the firm")
    with connect("system") as conn:
        conn.execute("UPDATE firms SET embedding_profile = %s WHERE firm_id = %s", (key, firm_id))
        conn.commit()
    from app.audit import events as audit

    with use_firm(firm_id):
        audit.record("firm.embedding_profile.change", member_id=None, object_type="firm", object_id=firm_id,
                     detail={"from": row["embedding_profile"], "to": key, "chunks": total})

    wait = profiles._TTL + 5
    print(f"3/3 waiting {wait:.0f} s for running servers to see the change, then embedding late uploads")
    time.sleep(wait)
    late = embed_firm(firm_id, profile_key=key)
    print(f"done: {firm_id} uses {key}; {late} late chunks embedded")


def set_parser(firm_id: str, parser: str) -> None:
    """How the firm's PDFs and scans are read from now on. 'nvidia' sends its pages to NVIDIA's parsing model."""
    value = None if parser == "default" else parser
    with connect("system") as conn:
        row = conn.execute("UPDATE firms SET pdf_parser = %s WHERE firm_id = %s RETURNING firm_id", (value, firm_id)).fetchone()
        conn.commit()
    if row is None:
        raise SystemExit(f"no firm {firm_id}")
    from app.audit import events as audit

    with use_firm(firm_id):
        audit.record("firm.pdf_parser.change", member_id=None, object_type="firm", object_id=firm_id,
                     detail={"to": parser})
    print(f"{firm_id}: PDFs read with {parser} (servers see it within {profiles._TTL:.0f} s)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show")
    s = sub.add_parser("set")
    s.add_argument("--firm", required=True)
    s.add_argument("--profile", required=True, choices=sorted(profiles.PROFILES))
    pp = sub.add_parser("parser")
    pp.add_argument("--firm", required=True)
    pp.add_argument("--parser", required=True, choices=["nvidia", "text", "default"])
    args = ap.parse_args()
    if args.cmd == "show":
        show()
    elif args.cmd == "parser":
        set_parser(args.firm, args.parser)
    else:
        switch(args.firm, args.profile)


if __name__ == "__main__":
    main()
