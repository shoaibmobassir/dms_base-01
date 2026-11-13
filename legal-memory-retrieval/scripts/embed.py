#!/usr/bin/env python3
"""Embed every chunk that has no vector yet, each firm with its own embedding profile.

    python scripts/embed.py                  # every active firm
    python scripts/embed.py --firm FIRM-00002
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")
load_dotenv(ROOT / ".env.example")

from app.db.firm_context import active_firms
from app.embeddings.pending import embed_firm, missing_vectors
from app.embeddings.profiles import profile_for_firm


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--firm", action="append", help="only this firm (repeatable)")
    args = ap.parse_args()
    for firm_id in args.firm or active_firms():
        profile = profile_for_firm(firm_id)
        done = embed_firm(firm_id, progress=lambda n: print(f"  {firm_id}: embedded {n}", flush=True))
        missing, total = missing_vectors(firm_id, profile.key)
        print({"firm": firm_id, "profile": profile.key, "embedded_this_run": done, "chunks": total, "still_missing": missing})


if __name__ == "__main__":
    main()
