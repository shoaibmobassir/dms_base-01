"""What a matter's file holds at its stage, by matter type (plan 33 §5).

``matter_pack`` returns the documents a lawyer would expect to find in the matter: the right kinds for its type
(no statement of claim on a financing), filed in the template's folders, each with a class, status, author and date,
later versions with notes where drafts go round, and a PDF copy of what was executed or filed. A Pending matter holds
its intake documents only.
"""
from __future__ import annotations

import zlib
from dataclasses import dataclass, field
from datetime import date, timedelta

import legal_docs as L

PDF = "application/pdf"


@dataclass
class PackDoc:
    name: str
    mime: str
    data: bytes
    folder: str
    when: date
    doc_class: str  # a value of the firm's document_class list
    status: str  # Draft | Final | Executed | Filed | Superseded
    author: str
    versions: list[tuple[bytes, str, str]] = field(default_factory=list)  # (file, version note, author), oldest first
    tags: tuple[str, ...] = ()
    pdf_of: bool = False  # True: make a PDF copy of ``data`` named ``name`` (.pdf) instead of uploading the .docx


def _docx(name: str) -> str:
    return f"{name}.docx"


def _when(c: L.Ctx, days_before: int) -> date:
    return c.when - timedelta(days=days_before)


def _at(c: L.Ctx, days_before: int) -> L.Ctx:
    """The same matter on an earlier day (a document's own date)."""
    return L.Ctx(**{**c.__dict__, "when": _when(c, days_before)})


def _case_name(c: L.Ctx) -> str:
    a, b = (c.client_short, c.other_short) if c.we_claim else (c.other_short, c.client_short)
    return f"{a} v {b}"


# progress through a matter's life: 0 intake … 3 finished
_PROGRESS = {"Pending": 0, "On hold": 1, "Open": 2, "Closed": 3, "Archived": 3}


def matter_pack(c: L.Ctx, *, template: str, stage: str, practice: str, paralegal: str | None = None) -> list[PackDoc]:
    step = _PROGRESS.get(stage, 2)
    docs = _intake(c, step)
    if step == 0:
        return docs
    kind = template.split("-")[1] if "-" in template else template
    if kind == "LITIGATION" and L.is_arbitral(c):
        kind = "ARBITRATION"  # a dispute before SIAC/ICC/LCIA… is pleaded as an arbitration whatever its template
    if kind in ("LITIGATION", "ARBITRATION") and not c.opposing:
        kind = "ADVISORY"  # an investigation or advice on a dispute file: memoranda, not pleadings against nobody
    build ={"TRANSACTION": _transaction, "LITIGATION": _litigation, "ARBITRATION": _arbitration,
             "ADVISORY": _advisory}.get(kind, _advisory)
    docs += build(c, step, practice, paralegal or c.associate)
    return docs


def _intake(c: L.Ctx, step: int) -> list[PackDoc]:
    signed = step >= 1
    out = [
        PackDoc(_docx(f"Engagement letter — {c.client_short}"), L.DOCX, L.engagement_letter(_at(c, 120)), "Engagement",
                _when(c, 120), "Correspondence", "Executed" if signed else "Draft", c.lead, tags=("engagement",)),
        PackDoc(_docx(f"Conflict clearance memo — {c.client_short}"), L.DOCX, L.conflict_memo(_at(c, 125)), "Engagement",
                _when(c, 125), "Internal", "Final" if signed else "Draft", c.lead),
    ]
    if signed:
        out.append(PackDoc(f"Engagement letter — {c.client_short} (countersigned).pdf", PDF, L.engagement_letter(_at(c, 118)),
                           "Engagement", _when(c, 118), "Correspondence", "Executed", c.lead, pdf_of=True))
    return out


def _transaction(c: L.Ctx, step: int, practice: str, junior: str) -> list[PackDoc]:
    deal = c.short or c.matter_title
    docs = [
        PackDoc(_docx(f"Term sheet — {deal}"), L.DOCX, L.term_sheet(_at(c, 100)), "Structure and term sheet",
                _when(c, 100), "Contract", "Superseded" if step >= 3 else "Final", c.lead, tags=("term-sheet",)),
        PackDoc(f"Capitalisation table — {deal}.xlsx", L.XLSX, L.cap_table(_at(c, 95)), "Structure and term sheet",
                _when(c, 95), "Note", "Final", junior),
        PackDoc(_docx(f"Due diligence report — {deal}"), L.DOCX, L.advice_memo(_at(c, 70)), "Due diligence/Report",
                _when(c, 70), "Opinion", "Final", c.lead, tags=("due-diligence",)),
        PackDoc(_docx(f"Attendance note — kick-off call — {c.client_short}"), L.DOCX,
                L.attendance_note(_at(c, 110), topic="Kick-off call and transaction timetable"), "Correspondence/Client",
                _when(c, 110), "Note", "Final", junior),
    ]
    spa_name = _docx(f"Share subscription agreement — {deal}")
    drafts = [(L.subscription_agreement(_at(c, 60 - 15 * v), version=v), note, who) for v, note, who in (
        (2, f"Second draft: {c.other_short} comments on warranties and the indemnity cap (35% → 50%)", junior),
        (3, "Third draft: agreed position on the cap; conditions and long stop date settled", c.lead))]
    docs.append(PackDoc(spa_name, L.DOCX, L.subscription_agreement(_at(c, 75), version=1), "Transaction documents/Drafts",
                        _when(c, 75), "Contract", "Final" if step >= 3 else "Draft", junior,
                        versions=drafts if step >= 2 else drafts[:1], tags=("key-document",)))
    if step >= 2:
        docs += [
            PackDoc(_docx(f"Disclosure letter — {deal}"), L.DOCX, L.disclosure_letter(_at(c, 30)), "Disclosure",
                    _when(c, 30), "Contract", "Final", c.lead),
            PackDoc(_docx(f"Board minutes — approval of {deal}"), L.DOCX, L.board_minutes(_at(c, 25)), "Approvals and filings",
                    _when(c, 25), "Internal", "Final", junior),
            PackDoc(_docx(f"Signing and closing checklist — {deal}"), L.DOCX, L.closing_checklist(_at(c, 5)), "Signing and closing",
                    _when(c, 5), "Note", "Draft", junior),
            PackDoc(_docx(f"Letter to client — transaction update"), L.DOCX, L.letter_to_client(_at(c, 20), "Transaction update"),
                    "Correspondence/Client", _when(c, 20), "Correspondence", "Final", c.lead),
        ]
    if step >= 3:
        docs.append(PackDoc(f"Share subscription agreement — {deal} (executed).pdf", PDF,
                            L.subscription_agreement(_at(c, 2), version=3, executed=True), "Signing and closing/Executed",
                            _when(c, 2), "Contract", "Executed", c.lead, tags=("executed",), pdf_of=True))
    return docs


def _litigation(c: L.Ctx, step: int, practice: str, junior: str) -> list[PackDoc]:
    case = _case_name(c)
    docs = [
        PackDoc(_docx(f"Particulars of claim — {case}"), L.DOCX, L.statement_of_claim(_at(c, 90)), "Pleadings/Ours",
                _when(c, 90), "Pleading", "Filed", c.lead, tags=("pleading",),
                versions=[(L.statement_of_claim(_at(c, 88)), "Settled by counsel: particulars of loss tabulated", c.lead)]),
        PackDoc(f"Particulars of claim — {case} (as filed).pdf", PDF, L.statement_of_claim(_at(c, 86)), "Pleadings/Ours",
                _when(c, 86), "Pleading", "Filed", junior, pdf_of=True),
        PackDoc(_docx(f"Chronology — {case}"), L.DOCX, L.chronology(_at(c, 80)), "Research", _when(c, 80), "Research memo",
                "Draft", junior),
        PackDoc(_docx(f"Letter before claim — {case}"), L.DOCX, L.letter_to_opponent(_at(c, 120), subject="Letter before claim"),
                "Correspondence/Other side", _when(c, 120), "Correspondence", "Final", c.lead),
        PackDoc(_docx(f"Attendance note — strategy call — {c.client_short}"), L.DOCX,
                L.attendance_note(_at(c, 100), topic="Merits and strategy"), "Correspondence/Client", _when(c, 100), "Note",
                "Final", junior),
    ]
    if step >= 2:
        docs += [
            PackDoc(_docx(f"Defence — {case}"), L.DOCX, L.defence(_at(c, 50)), "Pleadings/Other side", _when(c, 50),
                    "Pleading", "Filed", c.lead),
            PackDoc(_docx(f"Witness statement of {_witness(c, 0)}"), L.DOCX,
                    L.witness_statement(_at(c, 30), witness=_witness(c, 0), role=_witness_role(0)), "Evidence/Witnesses",
                    _when(c, 30), "Evidence / exhibit", "Draft", junior,
                    versions=[(L.witness_statement(_at(c, 22), witness=_witness(c, 0), role=_witness_role(0)),
                               "Witness's corrections incorporated after proofing session", c.lead)]),
            PackDoc(_docx(f"Witness statement of {_witness(c, 1)}"), L.DOCX,
                    L.witness_statement(_at(c, 28), witness=_witness(c, 1), role=_witness_role(1), number=1),
                    "Evidence/Witnesses", _when(c, 28), "Evidence / exhibit", "Final", junior),
            PackDoc(_docx(f"Without prejudice letter — {case}"), L.DOCX, L.letter_to_opponent(_at(c, 15)),
                    "Correspondence/Other side", _when(c, 15), "Correspondence", "Final", c.lead, tags=("without-prejudice",)),
            PackDoc(f"Costs schedule — {case}.xlsx", L.XLSX, L.costs_schedule(_at(c, 10)), "Costs and bills", _when(c, 10),
                    "Note", "Draft", junior),
            PackDoc(_docx(f"Letter to client — case update"), L.DOCX, L.letter_to_client(_at(c, 12), "Case update"),
                    "Correspondence/Client", _when(c, 12), "Correspondence", "Final", c.lead),
        ]
    if step >= 3:
        docs += [
            PackDoc(_docx(f"Trial bundle index — {case}"), L.DOCX, L.bundle_index(_at(c, 8)), "Hearings", _when(c, 8), "Note",
                    "Final", junior),
            PackDoc(f"Settlement agreement — {case} (executed).pdf", PDF, L.settlement_agreement(_at(c, 3), executed=True),
                    "Settlement", _when(c, 3), "Contract", "Executed", c.lead, tags=("executed",), pdf_of=True),
        ]
    elif step == 1:
        docs.append(PackDoc(_docx(f"Settlement agreement — {case}"), L.DOCX, L.settlement_agreement(_at(c, 6)), "Settlement",
                            _when(c, 6), "Contract", "Draft", c.lead, tags=("without-prejudice",)))
    return docs


def _arbitration(c: L.Ctx, step: int, practice: str, junior: str) -> list[PackDoc]:
    case = _case_name(c)
    docs = [
        PackDoc(_docx(f"Request for arbitration — {case}"), L.DOCX, L.request_for_arbitration(_at(c, 150)), "Pleadings/Ours",
                _when(c, 150), "Pleading", "Filed", c.lead, tags=("pleading",)),
        PackDoc(f"Request for arbitration — {case} (as filed).pdf", PDF, L.request_for_arbitration(_at(c, 149)),
                "Pleadings/Ours", _when(c, 149), "Pleading", "Filed", junior, pdf_of=True),
        PackDoc(f"Procedural order no. 1 — {case}.pdf", PDF, L.procedural_order(_at(c, 110)), "Procedural orders",
                _when(c, 110), "Order / judgment", "Final", junior, pdf_of=True),
        PackDoc(_docx(f"Chronology — {case}"), L.DOCX, L.chronology(_at(c, 100)), "Research", _when(c, 100), "Research memo",
                "Draft", junior),
        PackDoc(_docx(f"Attendance note — strategy call — {c.client_short}"), L.DOCX,
                L.attendance_note(_at(c, 140), topic="Tribunal constitution and strategy"), "Correspondence/Client",
                _when(c, 140), "Note", "Final", junior),
    ]
    if step >= 2:
        docs += [
            PackDoc(_docx(f"Statement of claim — {case}"), L.DOCX, L.statement_of_claim(_at(c, 68)), "Pleadings/Ours",
                    _when(c, 68), "Pleading", "Filed", c.lead,
                    versions=[(L.statement_of_claim(_at(c, 66)), "Final for filing: quantum section updated", c.lead)]),
            PackDoc(_docx(f"Statement of defence — {case}"), L.DOCX, L.defence(_at(c, 20)), "Pleadings/Other side",
                    _when(c, 20), "Pleading", "Filed", c.lead),
            PackDoc(_docx(f"Witness statement of {_witness(c, 0)}"), L.DOCX,
                    L.witness_statement(_at(c, 70), witness=_witness(c, 0), role=_witness_role(0)), "Evidence/Witnesses",
                    _when(c, 70), "Evidence / exhibit", "Final", junior),
            PackDoc(_docx(f"Letter to the Tribunal — document production"), L.DOCX, L.letter_to_opponent(_at(c, 12), subject="Open"),
                    "Correspondence/Tribunal", _when(c, 12), "Correspondence", "Final", c.lead),
            PackDoc(f"Costs schedule — {case}.xlsx", L.XLSX, L.costs_schedule(_at(c, 10)), "Drafts", _when(c, 10), "Note",
                    "Draft", junior),
        ]
    if step >= 3:
        docs.append(PackDoc(_docx(f"Hearing bundle index — {case}"), L.DOCX, L.bundle_index(_at(c, 8)), "Hearings",
                            _when(c, 8), "Note", "Final", junior))
    return docs


def _advisory(c: L.Ctx, step: int, practice: str, junior: str) -> list[PackDoc]:
    topic = c.short or c.matter_title
    docs = [
        PackDoc(_docx(f"Attendance note — instructions — {c.client_short}"), L.DOCX,
                L.attendance_note(_at(c, 60), topic="Initial instructions"), "Instructions and facts", _when(c, 60), "Note",
                "Final", junior),
        PackDoc(_docx(f"Research note — {L._issue(c, 0).rstrip('.')[:70]}"), L.DOCX, L.research_note(_at(c, 45)), "Research",
                _when(c, 45), "Research memo", "Final", junior),
        PackDoc(_docx(f"Advice memorandum — {topic}"), L.DOCX, L.advice_memo(_at(c, 30)), "Advice/Drafts", _when(c, 30),
                "Opinion", "Final" if step >= 2 else "Draft", junior,
                versions=[(L.advice_memo(_at(c, 24)), "Partner review: analysis in section 3 tightened", c.lead)]),
    ]
    if step >= 2:
        docs += [
            PackDoc(f"Advice memorandum — {topic} (as issued).pdf", PDF, L.advice_memo(_at(c, 20)), "Advice/Issued",
                    _when(c, 20), "Opinion", "Final", c.lead, tags=("advice-issued",), pdf_of=True),
            PackDoc(_docx(f"Letter to client — advice"), L.DOCX, L.letter_to_client(_at(c, 19), "Our advice"), "Correspondence",
                    _when(c, 19), "Correspondence", "Final", c.lead),
        ]
    if practice == "Regulatory" and step >= 2:
        docs.append(PackDoc(_docx(f"Application to the regulator — {topic}"), L.DOCX, L.regulatory_application(_at(c, 10)),
                            "Regulator", _when(c, 10), "Written submission", "Filed" if step >= 3 else "Draft", c.lead))
    if "investigation" in topic.lower():
        docs.append(PackDoc(_docx(f"Investigation report — {topic}"), L.DOCX, L.investigation_report(_at(c, 15)), "Advice",
                            _when(c, 15), "Opinion", "Final", c.lead, tags=("privileged",)))
    if "employ" in topic.lower() or practice == "Employment":
        docs.append(PackDoc(_docx(f"Employment agreement — senior hire"), L.DOCX,
                            L.employment_agreement(_at(c, 14), "Chief Operating Officer"), "Advice/Drafts", _when(c, 14),
                            "Contract", "Draft", junior))
    return docs


_WITNESSES = ["Jana Novak", "Martin Okafor", "Priyanka Rao", "Henrik Dahl", "Lucia Ferreira", "Tomás Brennan",
              "Aiko Mori", "David Mensah", "Sophie Laurent", "Karan Malhotra"]
_ROLES = ["Head of Operations", "Chief Financial Officer", "Project Director", "Commercial Manager"]


def _witness(c: L.Ctx, i: int) -> str:
    h = zlib.crc32(c.matter_title.encode())
    return _WITNESSES[(h + 3 * i) % len(_WITNESSES)]


def _witness_role(i: int) -> str:
    return _ROLES[i % len(_ROLES)]


_COUNTERPARTIES = ["Meridian Offshore Services Ltd", "Calder Engineering Group plc", "Northgate Infrastructure B.V.",
                   "Solace Shipping Pte. Ltd.", "Brightwater Utilities S.A.", "Kestrel Capital Partners LLP",
                   "Halden Construction AG", "Orion Logistics FZE", "Vantage Telecom Ltd", "Redfern Pharma GmbH"]


# The other side should fit the dispute: a shipping matter against a shipowner, a carbon-credit one against a registry.
_COUNTERPARTIES_BY_SUBJECT = (
    (r"\b(carbon|climate|verification|registry)\b", ["Verity Carbon Registry B.V.", "Greenledger Standards Ltd"]),
    (r"\b(annulment|investment claim|bilateral|treaty)\b", ["Corvania Mining Holdings Ltd", "the Republic of Corvania"]),
    (r"\b(spectrum|licence defence)\b", ["the Telecommunications Regulatory Authority"]),
    (r"\b(environmental consent|consent challenge)\b", ["the Ministry of Environment and Climate Change"]),
    (r"\bexport licence\b", ["the Directorate General of Export Control"]),
    (r"\b(labour|employment|union)\b", ["the Port Workers' Union", "the Dock Labour Board"]),
    (r"\b(coverage|insurance|reinsurance|subrogation)\b", ["Kestrel Mutual Insurance plc", "Harrow Re Ltd"]),
    (r"\b(charterparty|vessel|maritime|shipping|cargo)\b", ["Solace Shipping Pte. Ltd.", "Nordic Bulk Carriers AS"]),
    (r"\b(EPC|construction|adjudication|wind farm|contractor)\b", ["Halden Construction AG", "Calder Engineering Group plc"]),
    (r"\b(grid|tariff|transmission|right-of-way|utilities)\b", ["Brightwater Utilities S.A.", "Northgate Infrastructure B.V."]),
    (r"\b(pharma|clinical|biotech|trial)\b", ["Redfern Pharma GmbH", "Aldine Clinical Research Ltd"]),
    (r"\b(customs|show-cause)\b", ["the Commissioner of Customs"]),
)
# Work where there is no other side: nobody is named against the client.
NO_OPPONENT = r"\b(investigation|internal review|compliance review|advice)\b"


def counterparty_for(title: str) -> str:
    """A stable, plausible opposing party for a dispute whose spec names none."""
    import re

    pick = zlib.crc32(title.encode())
    for pattern, names in _COUNTERPARTIES_BY_SUBJECT:
        if re.search(pattern, title, re.I):
            return names[pick % len(names)]
    return _COUNTERPARTIES[pick % len(_COUNTERPARTIES)]


def governing_law_for(currency: str, forum: str | None) -> str:
    forum = forum or ""
    if currency == "INR" or "India" in forum or "Delhi" in forum or "Bombay" in forum:
        return "India"
    if currency == "SGD" or "SIAC" in forum or "Singapore" in forum:
        return "Singapore"
    if "Netherlands" in forum or "Hague" in forum or currency == "EUR":
        return "the Netherlands"
    return "England and Wales"
