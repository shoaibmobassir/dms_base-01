"""Seeded benchmark corpus for plan 40: realistic matter packs from ``scripts/legal_packs.py``.

``corpus(seed)`` builds a handful of matters (transaction, litigation, arbitration, advisory) with varied clients,
forums, currencies and governing laws, and returns every .docx document with its version chain (oldest first).
Dev seeds (1–99) are for design; holdout seeds (1000+) are only run for the decision.
"""
from __future__ import annotations

import io
import random
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

import docx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

import legal_docs as L  # noqa: E402
import legal_packs as P  # noqa: E402

DEV_SEEDS = (1, 2, 3)
HOLDOUT_SEEDS = (1001, 1002)

_CLIENTS = [
    ("Meridian Renewables Private Limited", "Solaris Grid Holdings Pte. Ltd."),
    ("Halcyon Biotech Limited", "Pinewood Capital Partners LLP"),
    ("Kestrel Logistics Inc.", "Northgate Freight Corporation"),
    ("Aurelia Foods S.A.", "Danube Agri Trading GmbH"),
    ("Tarragon Software Pvt. Ltd.", "Bluewater Ventures Fund II LP"),
    ("Orchid Hospitality Group plc", "Cedar Point Developers Limited"),
    ("Vantage Mining Corporation", "Ironbridge Engineering Ltd."),
    ("Sapphire Telecom Limited", "Quanta Network Services AG"),
]
_FORUMS = [None, "SIAC", "ICC", "High Court of Justice, Business and Property Courts", "Bombay High Court", "LCIA"]
_LAWS = ["England and Wales", "Singapore", "India", "New York", "Switzerland"]
_CURRENCIES = ["USD", "GBP", "INR", "EUR", "SGD"]
_TEMPLATES = ["TPL-TRANSACTION", "TPL-LITIGATION", "TPL-ARBITRATION", "TPL-ADVISORY"]
_PEOPLE = ["Helena Voss", "Arjun Mehta", "Clara Dufour", "Tomasz Nowak", "Priya Raman", "Daniel Okafor"]


@dataclass
class Doc:
    doc_id: str  # stable within a seed: s{seed}-m{matter}-{n}
    name: str
    matter: str
    template: str
    versions: list[bytes] = field(default_factory=list)  # .docx files, oldest first

    @property
    def current(self) -> bytes:
        return self.versions[-1]


def paragraphs(data: bytes) -> list[str]:
    """Non-empty paragraph texts of a .docx (body paragraphs and table cells, in order)."""
    d = docx.Document(io.BytesIO(data))
    out = [p.text for p in d.paragraphs if p.text.strip()]
    for t in d.tables:
        for row in t.rows:
            for cell in row.cells:
                out += [p.text for p in cell.paragraphs if p.text.strip()]
    return out


def _ctx(rng: random.Random, i: int, template: str) -> L.Ctx:
    client, other = rng.choice(_CLIENTS)
    lead, assoc = rng.sample(_PEOPLE, 2)
    forum = rng.choice(_FORUMS) if template != "TPL-TRANSACTION" else None
    title = {"TPL-TRANSACTION": f"Series B investment in {L._short_name(client)}",
             "TPL-LITIGATION": f"{L._short_name(client)} v {L._short_name(other)} — supply contract claim",
             "TPL-ARBITRATION": f"{L._short_name(client)} v {L._short_name(other)} — EPC dispute",
             "TPL-ADVISORY": f"Regulatory advice to {L._short_name(client)}"}[template]
    return L.Ctx(firm="Harbour International Chambers", firm_city="London", client=client, matter_title=title,
                 matter_ref=f"MTR-B{rng.randint(10000, 99999)}", lead=lead, team=[lead, assoc],
                 when=date(2026, 10, 1) - timedelta(days=rng.randint(0, 300)), opposing=other, forum=forum,
                 currency=rng.choice(_CURRENCIES), amount=str(rng.randint(2, 900) * 100000),
                 our_role=rng.choice(["Counsel for the claimant", "Counsel for the respondent"]),
                 governing_law=rng.choice(_LAWS), short=L._short_name(client))


@lru_cache(maxsize=8)
def corpus(seed: int, matters: int = 6) -> tuple[Doc, ...]:
    rng = random.Random(seed)
    out: list[Doc] = []
    for m in range(matters):
        template = _TEMPLATES[m % len(_TEMPLATES)]
        c = _ctx(rng, m, template)
        for n, pd in enumerate(P.matter_pack(c, template=template, stage=rng.choice(["Active", "Closing", "Completed"]),
                                             practice="Commercial")):
            if pd.mime != L.DOCX or pd.pdf_of:
                continue
            out.append(Doc(f"s{seed}-m{m}-{n}", pd.name, c.matter_ref, template,
                           [pd.data] + [v[0] for v in pd.versions]))
    return tuple(out)


if __name__ == "__main__":
    for s in DEV_SEEDS + HOLDOUT_SEEDS:
        docs = corpus(s)
        sizes = [len(paragraphs(d.current)) for d in docs]
        print(f"seed {s}: {len(docs)} docs, {sum(len(d.versions) for d in docs)} versions, "
              f"multi-version {sum(len(d.versions) > 1 for d in docs)}, paragraphs median {sorted(sizes)[len(sizes)//2]} max {max(sizes)}")
