"""Stable roster, clients and matter skeletons for the Harbour dummy firm (plan 28).

Names and titles are fictional. Public parties appear only as quoted source material in the
Knowledge library, never as Harbour clients. Idempotent keys are email / client name / matter title.
"""
from __future__ import annotations

from dataclasses import dataclass, field

DOMAIN = "harbourchambers.int"
DEV_PASSWORD = "harbour-ledger-brief-4821"
FIRM_SLUG = "harbour"
WALL_NAME = "Acme / Northbridge — Series B"
ACME_TITLE = "Acme Technologies — Series B Financing"
ACME_PENDING = "Acme Technologies — ESOP pool expansion (intake)"
NORTHBRIDGE = "Northbridge Growth Fund II"
NORTHBRIDGE_MATTER = "Northbridge Growth Fund II — fund formation"
DUPLICATE_A = "Meridian Grid Holdings Pte. Ltd."
DUPLICATE_B = "Meridian Grid Holdings Pte Ltd"  # live-merge demo pair
DECLINED_CLIENT = "Silverpine Commodities AG"
INACTIVE_CLIENT = "Cedar Point Shipping LLC"

TEAMS = (
    ("Disputes", "practice"),
    ("Regulatory", "practice"),
    ("Arbitration", "practice"),
    ("Corporate", "practice"),
    ("Records and Risk", "custom"),
    ("Knowledge", "custom"),
    ("The Hague", "office"),
    ("Delhi", "office"),
    ("Geneva", "office"),
    ("London", "office"),
    ("New York", "office"),
)

# (local_part, display name, job title, office, joined_year, practice_areas, specialisations, role_keys)
# At least two holders per named role; three read_only. Managing partner uses firm_admin+partner.
PEOPLE: list[tuple] = [
    ("clara.dufour", "Clara Dufour", "Firm administrator", "The Hague", 2012,
     ["Administration"], ["Governance", "Access"], ("firm_admin", "partner")),
    ("marcus.hale", "Marcus Hale", "Managing partner", "London", 2006,
     ["Corporate", "Disputes"], ["Firm leadership", "Cross-border"], ("firm_admin", "partner")),
    ("helena.voss", "Helena Voss", "Partner", "The Hague", 2009,
     ["Disputes", "Arbitration"], ["State responsibility", "Treaty claims"], ("partner",)),
    ("rafael.okonkwo", "Rafael Okonkwo", "Partner", "New York", 2011,
     ["Regulatory", "Disputes"], ["Sanctions", "UN mandates"], ("partner",)),
    ("meera.kapoor", "Meera Kapoor", "Partner", "Delhi", 2010,
     ["Regulatory", "Corporate"], ["Electricity regulation", "Appellate work"], ("partner",)),
    ("james.whitfield", "James Whitfield", "Partner", "London", 2008,
     ["Corporate", "Arbitration"], ["M&A", "Shareholder disputes"], ("partner",)),
    ("sofia.alvarez", "Sofia Alvarez", "Risk & compliance lead", "Geneva", 2013,
     ["Risk"], ["Conflicts", "Ethical walls"], ("risk_compliance",)),
    ("owen.briggs", "Owen Briggs", "Risk counsel", "London", 2016,
     ["Risk"], ["Screens", "Access requests"], ("risk_compliance",)),
    ("nina.sørensen", "Nina Sørensen", "Records manager", "The Hague", 2014,
     ["Records"], ["Retention", "Legal holds"], ("records_manager",)),
    ("tapas.banerjee", "Tapas Banerjee", "Records manager", "Delhi", 2015,
     ["Records"], ["Disposal", "Matter export"], ("records_manager",)),
    ("leila.nasser", "Leila Nasser", "Knowledge manager", "Geneva", 2014,
     ["Knowledge"], ["Precedents", "Argument bank"], ("knowledge_manager",)),
    ("david.chen", "David Chen", "Knowledge manager", "New York", 2017,
     ["Knowledge"], ["Templates", "Playbooks"], ("knowledge_manager",)),
    ("priya.menon", "Priya Menon", "Senior associate", "Delhi", 2016,
     ["Corporate", "Disputes"], ["Private equity", "Disclosure"], ("fee_earner",)),
    ("thomas.beck", "Thomas Beck", "Senior associate", "The Hague", 2015,
     ["Disputes", "Arbitration"], ["Written submissions", "Evidence"], ("fee_earner",)),
    ("amina.elsayed", "Amina El-Sayed", "Associate", "Geneva", 2019,
     ["Disputes"], ["Pleadings", "Hearing notes"], ("fee_earner",)),
    ("arjun.nair", "Arjun Nair", "Associate", "Delhi", 2020,
     ["Corporate"], ["Fund formation", "SEBI"], ("fee_earner",)),
    ("lucas.moreau", "Lucas Moreau", "Associate", "London", 2021,
     ["Arbitration"], ["ICSID procedure", "Damages"], ("fee_earner",)),
    ("yuki.tanaka", "Yuki Tanaka", "Associate", "New York", 2022,
     ["Regulatory"], ["Sanctions advice", "Licensing"], ("fee_earner",)),
    ("fatima.hassan", "Fatima Hassan", "Paralegal", "The Hague", 2018,
     ["Disputes"], ["Bundles", "Deadlines"], ("paralegal",)),
    ("rohan.desai", "Rohan Desai", "Paralegal", "Delhi", 2019,
     ["Regulatory"], ["Filing packs", "Translations"], ("paralegal",)),
    ("elena.petrov", "Elena Petrov", "Read-only observer", "Geneva", 2023,
     ["Disputes"], ["Secondment observer"], ("read_only",)),
    ("noah.williams", "Noah Williams", "Read-only observer", "London", 2024,
     ["Corporate"], ["Client observer"], ("read_only",)),
    ("isabella.rossi", "Isabella Rossi", "Read-only observer", "New York", 2023,
     ["Regulatory"], ["Compliance observer"], ("read_only",)),
    ("svc.practice", "Practice sync service", "Service account", "The Hague", 2025,
     [], [], ("integration",)),
]

# Fictional clients only. (name, industry, hq, group_key|None, status_hint, notes_kind)
# group_key shared → parent/subsidiary via PUT parent.
CLIENTS: list[tuple] = [
    ("Acme Technologies Private Limited", "Technology", "Bengaluru", "acme", "active", "prefers"),
    ("Northbridge Growth Fund II", "Private equity", "Mumbai", None, "active", "terms"),
    ("Meridian Grid Holdings Pte. Ltd.", "Energy holding", "Singapore", "meridian", "active", "prefers"),
    ("Meridian Grid Holdings Pte Ltd", "Energy holding", "Singapore", None, "active", None),  # duplicate
    ("Cascade Utilities Ltd", "Energy utility", "Hyderabad", "meridian", "active", None),
    ("Ridgeway Transmission Co.", "Energy utility", "Pune", "meridian", "active", None),
    ("Atlas State Investment Authority", "Sovereign investor", "Abu Dhabi", "atlas", "active", "terms"),
    ("Atlas Maritime Ventures LLC", "Shipping", "Dubai", "atlas", "active", None),
    ("Helios Power Markets AG", "Energy trading", "Zurich", None, "active", None),
    ("Blue Harbor Bank N.V.", "Banking", "Amsterdam", "blueharbor", "active", "avoid"),
    ("Blue Harbor Capital Markets Ltd", "Capital markets", "London", "blueharbor", "active", None),
    ("Silverpine Commodities AG", "Commodities", "Geneva", None, "declined", None),
    ("Cedar Point Shipping LLC", "Shipping", "Monrovia", None, "inactive", None),
    ("Oakridge Renewables GmbH", "Renewables", "Berlin", None, "active", None),
    ("Pinnacle Data Centres Pte. Ltd.", "Data centres", "Singapore", None, "active", None),
    ("Horizon Seed Partners LLP", "Venture capital", "Mumbai", None, "active", None),
    ("Greenfield BioTherapeutics Inc.", "Life sciences", "Boston", None, "active", None),
    ("Northern Arc Microfinance Ltd", "Financial services", "Chennai", None, "active", None),
    ("Sahara Water Trust", "NGO", "Nairobi", None, "active", "prefers"),
    ("Pacific Rim Reinsurance Ltd", "Insurance", "Bermuda", None, "active", None),
    ("Crownstone Infrastructure PLC", "Infrastructure", "London", None, "active", None),
    ("Indigo Ports Authority", "Ports", "Colombo", None, "active", None),
    ("Fjordline Energy AS", "Energy", "Oslo", None, "active", None),
    ("Maple Leaf Pensions Corp.", "Pensions", "Toronto", None, "active", None),
    ("Saffron Pharma Exports Ltd", "Pharmaceuticals", "Ahmedabad", None, "active", None),
    ("Quartz Semiconductor GmbH", "Semiconductors", "Dresden", None, "active", None),
    ("Riverbank Housing Cooperative", "Housing", "Delhi", None, "active", None),
    ("Summit Arbitration Advisors SA", "Professional services", "Geneva", None, "active", None),
    ("Lumen Telecom Holdings B.V.", "Telecom", "Rotterdam", None, "active", None),
    ("Evergreen Climate Fund", "Climate finance", "Stockholm", None, "active", None),
]

CONTACT_ROLES = ("General counsel", "CEO", "Company secretary", "Head of litigation",
                 "CFO", "Head of regulatory affairs", "External counsel liaison")


@dataclass
class MatterSpec:
    title: str
    client: str
    practice: str
    template: str  # TPL-LITIGATION | TPL-ARBITRATION | TPL-TRANSACTION | TPL-ADVISORY
    stage: str  # Pending|Open|On hold|Closed|Archived
    lead: str  # local_part
    team: list[str]  # local_parts
    claim: str | None = None
    currency: str = "USD"
    opposing: str | None = None
    forum: str | None = None
    our_role: str = "Counsel for the claimant"
    facts: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    conflict: str | None = None  # clear|possible|waived|None (None = clear for open)
    access: str = "team"  # open|team|restricted
    related: str | None = None  # title of related matter
    doc_count: int = 15
    flagged: str | None = None  # acme|wall_buyer|restricted_a|restricted_b|hold_a|hold_b|…


def _m(**kw) -> MatterSpec:
    return MatterSpec(**kw)


# 70 matters: 8 Pending, 40 Open, 8 On hold, 10 Closed, 4 Archived
MATTERS: list[MatterSpec] = [
    # --- Demo story ---
    _m(title=ACME_TITLE, client="Acme Technologies Private Limited", practice="Corporate",
       template="TPL-TRANSACTION", stage="Open", lead="helena.voss",
       team=["priya.menon", "amina.elsayed", "fatima.hassan", "thomas.beck"],
       claim="185000000", currency="INR", opposing="Horizon Seed Partners LLP",
       forum="NCLT Bengaluru (if invoked)", our_role="Counsel for the Company",
       facts=["Series B preferred share subscription of INR 185 crore.",
              "Closing targeted for 31 October 2026.",
              "FC-TRS to be filed with the AD bank within 60 days of consideration."],
       issues=["Indemnity cap under clause 7.2", "Disclosure of GST demand of INR 18.4 lakh",
               "ESOP pool expansion from 8% to 12%"],
       conflict="clear", access="team", doc_count=42, flagged="acme"),
    _m(title=NORTHBRIDGE_MATTER, client=NORTHBRIDGE, practice="Corporate",
       template="TPL-ADVISORY", stage="Open", lead="arjun.nair",
       team=["priya.menon", "james.whitfield", "rohan.desai"],
       facts=["Category II AIF to be registered with SEBI; first close targeted for Q1 2027."],
       issues=["SEBI AIF regulations", "Side letter most-favoured-nation"],
       conflict="waived", access="team", doc_count=18, flagged="wall_buyer"),
    _m(title=ACME_PENDING, client="Acme Technologies Private Limited", practice="Corporate",
       template="TPL-TRANSACTION", stage="Pending", lead="helena.voss",
       team=["priya.menon"], conflict="clear",
       facts=["Increase of the ESOP pool from 8% to 12% before Series B closing."],
       doc_count=0, flagged="acme_pending"),
    # --- Pending (7 more → 8 total) ---
    _m(title="Helios Power Markets — day-ahead trading licence advice", client="Helios Power Markets AG",
       practice="Regulatory", template="TPL-ADVISORY", stage="Pending", lead="meera.kapoor",
       team=["yuki.tanaka", "rohan.desai"], conflict="clear", doc_count=0),
    _m(title="Oakridge Renewables — grid connection dispute (intake)", client="Oakridge Renewables GmbH",
       practice="Disputes", template="TPL-LITIGATION", stage="Pending", lead="rafael.okonkwo",
       team=["amina.elsayed"], conflict="clear", doc_count=0),
    _m(title="Pinnacle Data Centres — Singapore lease portfolio review", client="Pinnacle Data Centres Pte. Ltd.",
       practice="Corporate", template="TPL-TRANSACTION", stage="Pending", lead="james.whitfield",
       team=["lucas.moreau"], conflict="clear", doc_count=0),
    _m(title="Greenfield BioTherapeutics — Series C term sheet", client="Greenfield BioTherapeutics Inc.",
       practice="Corporate", template="TPL-TRANSACTION", stage="Pending", lead="helena.voss",
       team=["priya.menon"], conflict="clear", doc_count=0),
    _m(title="Sahara Water Trust — donor compliance review", client="Sahara Water Trust",
       practice="Regulatory", template="TPL-ADVISORY", stage="Pending", lead="rafael.okonkwo",
       team=["amina.elsayed"], conflict="possible", doc_count=0, flagged="conflict_pending_a"),
    _m(title="Blue Harbor Bank — sanctions screening engagement", client="Blue Harbor Bank N.V.",
       practice="Regulatory", template="TPL-ADVISORY", stage="Pending", lead="rafael.okonkwo",
       team=["yuki.tanaka", "owen.briggs"], conflict="possible", doc_count=0, flagged="conflict_pending_b"),
    _m(title="Crownstone Infrastructure — bond trustee instructions", client="Crownstone Infrastructure PLC",
       practice="Corporate", template="TPL-ADVISORY", stage="Pending", lead="james.whitfield",
       team=["lucas.moreau"], conflict="waived", doc_count=0, flagged="conflict_waived"),
]

# Build remaining matters programmatically to hit target stage counts
_OPEN_SEEDS = [
    ("Cascade Utilities — tariff petition before APTEL", "Cascade Utilities Ltd", "Regulatory", "TPL-ADVISORY",
     "meera.kapoor", ["yuki.tanaka", "rohan.desai", "thomas.beck"], "4200000000", "INR",
     "Central Electricity Regulatory Commission", "Counsel for the petitioner"),
    ("Ridgeway Transmission — right-of-way injunction", "Ridgeway Transmission Co.", "Disputes", "TPL-LITIGATION",
     "meera.kapoor", ["amina.elsayed", "fatima.hassan"], "85000000", "INR",
     "Bombay High Court", "Counsel for the plaintiff"),
    ("Atlas State — bilateral investment claim (notice)", "Atlas State Investment Authority", "Arbitration", "TPL-ARBITRATION",
     "helena.voss", ["thomas.beck", "lucas.moreau", "fatima.hassan"], "240000000", "USD",
     "ICSID", "Counsel for the claimant"),
    ("Atlas Maritime — charterparty arbitration", "Atlas Maritime Ventures LLC", "Arbitration", "TPL-ARBITRATION",
     "james.whitfield", ["lucas.moreau", "amina.elsayed"], "12500000", "USD",
     "LCIA", "Counsel for the owners"),
    ("Blue Harbor Capital — ECM engagement letter", "Blue Harbor Capital Markets Ltd", "Corporate", "TPL-TRANSACTION",
     "james.whitfield", ["priya.menon", "arjun.nair"], None, "GBP", None, "Counsel for the bank"),
    ("Horizon Seed — secondary share purchase", "Horizon Seed Partners LLP", "Corporate", "TPL-TRANSACTION",
     "helena.voss", ["priya.menon"], "42000000", "INR", None, "Counsel for the seller"),
    ("Northern Arc — portfolio refinancing", "Northern Arc Microfinance Ltd", "Corporate", "TPL-TRANSACTION",
     "meera.kapoor", ["arjun.nair", "rohan.desai"], "2100000000", "INR", None, "Counsel for the borrower"),
    ("Pacific Rim — reinsurance treaty renewal", "Pacific Rim Reinsurance Ltd", "Corporate", "TPL-ADVISORY",
     "rafael.okonkwo", ["yuki.tanaka"], None, "USD", None, "Counsel for the reinsurer"),
    ("Indigo Ports — concession amendment", "Indigo Ports Authority", "Regulatory", "TPL-ADVISORY",
     "meera.kapoor", ["thomas.beck", "rohan.desai"], None, "USD", None, "Counsel for the authority"),
    ("Fjordline Energy — wind farm EPC dispute", "Fjordline Energy AS", "Disputes", "TPL-LITIGATION",
     "helena.voss", ["thomas.beck", "amina.elsayed", "fatima.hassan"], "78000000", "EUR",
     "Oslo District Court", "Counsel for the employer"),
    ("Maple Leaf Pensions — fiduciary opinion", "Maple Leaf Pensions Corp.", "Corporate", "TPL-ADVISORY",
     "james.whitfield", ["lucas.moreau"], None, "CAD", None, "Counsel for the trustee"),
    ("Saffron Pharma — export control opinion", "Saffron Pharma Exports Ltd", "Regulatory", "TPL-ADVISORY",
     "rafael.okonkwo", ["yuki.tanaka", "owen.briggs"], None, "INR", None, "Counsel for the exporter"),
    ("Quartz Semiconductor — supply agreement renegotiation", "Quartz Semiconductor GmbH", "Corporate", "TPL-TRANSACTION",
     "james.whitfield", ["priya.menon", "lucas.moreau"], "95000000", "EUR", None, "Counsel for the buyer"),
    ("Riverbank Housing — cooperative bye-law reform", "Riverbank Housing Cooperative", "Corporate", "TPL-ADVISORY",
     "meera.kapoor", ["arjun.nair"], None, "INR", None, "Counsel for the cooperative"),
    ("Summit Arbitration — expert retainer", "Summit Arbitration Advisors SA", "Arbitration", "TPL-ADVISORY",
     "helena.voss", ["thomas.beck"], None, "CHF", None, "Counsel for the expert"),
    ("Lumen Telecom — spectrum licence defence", "Lumen Telecom Holdings B.V.", "Regulatory", "TPL-LITIGATION",
     "rafael.okonkwo", ["yuki.tanaka", "amina.elsayed"], "310000000", "EUR",
     "Rotterdam District Court", "Counsel for the licensee"),
    ("Evergreen Climate — carbon credit SPA", "Evergreen Climate Fund", "Corporate", "TPL-TRANSACTION",
     "james.whitfield", ["priya.menon", "lucas.moreau"], "48000000", "USD", None, "Counsel for the fund"),
    ("Helios Power — imbalance settlement challenge", "Helios Power Markets AG", "Regulatory", "TPL-ADVISORY",
     "meera.kapoor", ["yuki.tanaka"], "6200000", "CHF", "Swiss Federal Administrative Court", "Counsel for Helios"),
    ("Oakridge — offtake agreement negotiation", "Oakridge Renewables GmbH", "Corporate", "TPL-TRANSACTION",
     "james.whitfield", ["lucas.moreau", "fatima.hassan"], None, "EUR", None, "Counsel for Oakridge"),
    ("Pinnacle — cross-border data transfer opinion", "Pinnacle Data Centres Pte. Ltd.", "Regulatory", "TPL-ADVISORY",
     "rafael.okonkwo", ["yuki.tanaka", "isabella.rossi"], None, "SGD", None, "Counsel for Pinnacle"),
    ("Greenfield — clinical trial agreement", "Greenfield BioTherapeutics Inc.", "Corporate", "TPL-TRANSACTION",
     "helena.voss", ["priya.menon", "amina.elsayed"], None, "USD", None, "Counsel for the sponsor"),
    ("Sahara Water — grant agreement with multilaterals", "Sahara Water Trust", "Corporate", "TPL-ADVISORY",
     "rafael.okonkwo", ["amina.elsayed", "elena.petrov"], None, "USD", None, "Counsel for the Trust"),
    ("Crownstone — construction adjudication", "Crownstone Infrastructure PLC", "Disputes", "TPL-LITIGATION",
     "james.whitfield", ["lucas.moreau", "fatima.hassan"], "22000000", "GBP",
     "Technology and Construction Court", "Counsel for the employer"),
    ("Meridian Grid — Singapore holding restructure", "Meridian Grid Holdings Pte. Ltd.", "Corporate", "TPL-TRANSACTION",
     "james.whitfield", ["priya.menon", "arjun.nair", "rohan.desai"], None, "SGD", None, "Counsel for Meridian"),
    ("Cascade — power purchase agreement renegotiation", "Cascade Utilities Ltd", "Corporate", "TPL-TRANSACTION",
     "meera.kapoor", ["arjun.nair", "yuki.tanaka"], "1500000000", "INR", None, "Counsel for Cascade"),
    ("Atlas State — annulment application support", "Atlas State Investment Authority", "Arbitration", "TPL-ARBITRATION",
     "helena.voss", ["thomas.beck", "lucas.moreau"], None, "USD", "ICSID ad hoc Committee", "Counsel for Atlas",
     "Atlas State — bilateral investment claim (notice)"),
    ("Blue Harbor Bank — AML policy refresh", "Blue Harbor Bank N.V.", "Regulatory", "TPL-ADVISORY",
     "rafael.okonkwo", ["owen.briggs", "yuki.tanaka"], None, "EUR", None, "Counsel for the bank"),
    ("Northern Arc — securitisation opinion", "Northern Arc Microfinance Ltd", "Corporate", "TPL-ADVISORY",
     "meera.kapoor", ["arjun.nair"], None, "INR", None, "Counsel for the originator"),
    ("Pacific Rim — coverage dispute mediation", "Pacific Rim Reinsurance Ltd", "Disputes", "TPL-LITIGATION",
     "helena.voss", ["amina.elsayed", "fatima.hassan"], "17500000", "USD", "CEDR mediation", "Counsel for Pacific Rim"),
    ("Indigo Ports — environmental consent challenge", "Indigo Ports Authority", "Regulatory", "TPL-LITIGATION",
     "meera.kapoor", ["thomas.beck", "rohan.desai"], None, "USD", "Court of Appeal of Sri Lanka", "Counsel for Indigo"),
    ("Fjordline — warranty claim under SPA", "Fjordline Energy AS", "Corporate", "TPL-TRANSACTION",
     "james.whitfield", ["lucas.moreau"], "9100000", "EUR", None, "Counsel for the buyer"),
    ("Saffron — WHO prequalification dossier review", "Saffron Pharma Exports Ltd", "Regulatory", "TPL-ADVISORY",
     "meera.kapoor", ["yuki.tanaka", "rohan.desai"], None, "INR", None, "Counsel for Saffron"),
    ("Quartz — IP licence from foundry partner", "Quartz Semiconductor GmbH", "Corporate", "TPL-TRANSACTION",
     "helena.voss", ["priya.menon", "thomas.beck"], None, "EUR", None, "Counsel for Quartz"),
    ("Lumen — interconnection agreement", "Lumen Telecom Holdings B.V.", "Corporate", "TPL-TRANSACTION",
     "james.whitfield", ["lucas.moreau", "yuki.tanaka"], None, "EUR", None, "Counsel for Lumen"),
    ("Evergreen — verification protocol dispute", "Evergreen Climate Fund", "Disputes", "TPL-LITIGATION",
     "helena.voss", ["amina.elsayed"], "3200000", "USD", "SIAC", "Counsel for Evergreen"),
    ("Acme Technologies — employment handbook refresh", "Acme Technologies Private Limited", "Corporate", "TPL-ADVISORY",
     "priya.menon", ["arjun.nair", "fatima.hassan"], None, "INR", None, "Counsel for Acme"),
    ("Cascade Utilities — internal investigation", "Cascade Utilities Ltd", "Disputes", "TPL-LITIGATION",
     "sofia.alvarez", ["owen.briggs", "meera.kapoor"], None, "INR", None, "Internal counsel",
     "restricted_a"),
    ("Blue Harbor Bank — insider trading inquiry", "Blue Harbor Bank N.V.", "Regulatory", "TPL-ADVISORY",
     "sofia.alvarez", ["owen.briggs", "rafael.okonkwo"], None, "EUR", None, "Internal counsel",
     "restricted_b"),
]

# Stable titles for the two hide-existence matters (used by check / polish).
RESTRICTED_MATTERS = (
    "Cascade Utilities — internal investigation",
    "Blue Harbor Bank — insider trading inquiry",
)

for i, row in enumerate(_OPEN_SEEDS):
    title, client, practice, template, lead, team, claim, currency, forum, our_role = row[:10]
    extra = list(row[10:])
    related = None
    flagged = None
    for ex in extra:
        if not ex:
            continue
        if str(ex).startswith("restricted") or str(ex).startswith("hold_"):
            flagged = str(ex)
        else:
            related = str(ex)
    if i == 0:
        flagged = flagged or "hold_a"
    elif i == 1:
        flagged = flagged or "hold_b"
    access = "restricted" if flagged and flagged.startswith("restricted") else "team"
    MATTERS.append(_m(
        title=title, client=client, practice=practice, template=template, stage="Open",
        lead=lead, team=team, claim=claim, currency=currency, forum=forum, our_role=our_role,
        facts=[f"Matter opened for {client} concerning {title.split('—')[-1].strip()}."],
        issues=[f"Primary issue on {title.split('—')[-1].strip()}"],
        conflict="clear", access=access, related=related, doc_count=28 if i < 15 else 22,
        flagged=flagged,
    ))

_HOLD = [
    ("Atlas Maritime — vessel arrest advice (on hold)", "Atlas Maritime Ventures LLC", "Disputes", "TPL-LITIGATION", "helena.voss"),
    ("Horizon Seed — ESOP tax ruling (on hold)", "Horizon Seed Partners LLP", "Corporate", "TPL-ADVISORY", "priya.menon"),
    ("Pacific Rim — Bermuda form endorsement (on hold)", "Pacific Rim Reinsurance Ltd", "Corporate", "TPL-ADVISORY", "rafael.okonkwo"),
    ("Indigo Ports — labour dispute mediation (on hold)", "Indigo Ports Authority", "Disputes", "TPL-LITIGATION", "meera.kapoor"),
    ("Fjordline — insurance subrogation (on hold)", "Fjordline Energy AS", "Disputes", "TPL-LITIGATION", "thomas.beck"),
    ("Maple Leaf — surplus allocation (on hold)", "Maple Leaf Pensions Corp.", "Corporate", "TPL-ADVISORY", "james.whitfield"),
    ("Saffron — customs show-cause (on hold)", "Saffron Pharma Exports Ltd", "Regulatory", "TPL-ADVISORY", "yuki.tanaka"),
    ("Quartz — export licence appeal (on hold)", "Quartz Semiconductor GmbH", "Regulatory", "TPL-LITIGATION", "rafael.okonkwo"),
]
for title, client, practice, template, lead in _HOLD:
    MATTERS.append(_m(title=title, client=client, practice=practice, template=template, stage="On hold",
                      lead=lead, team=["fatima.hassan"], conflict="clear", doc_count=12))

_CLOSED = [
    ("Oakridge — early-stage NDAs (closed)", "Oakridge Renewables GmbH", "Corporate", "TPL-TRANSACTION", "james.whitfield", True),
    ("Pinnacle — Singapore entity set-up (closed)", "Pinnacle Data Centres Pte. Ltd.", "Corporate", "TPL-TRANSACTION", "priya.menon", True),
    ("Greenfield — seed round (closed)", "Greenfield BioTherapeutics Inc.", "Corporate", "TPL-TRANSACTION", "helena.voss", False),
    ("Sahara — founding trustees opinion (closed)", "Sahara Water Trust", "Corporate", "TPL-ADVISORY", "rafael.okonkwo", False),
    ("Crownstone — framework agreement 2024 (closed)", "Crownstone Infrastructure PLC", "Corporate", "TPL-TRANSACTION", "james.whitfield", True),
    ("Lumen — roaming MoU (closed)", "Lumen Telecom Holdings B.V.", "Corporate", "TPL-ADVISORY", "lucas.moreau", False),
    ("Evergreen — first close advice (closed)", "Evergreen Climate Fund", "Corporate", "TPL-ADVISORY", "james.whitfield", False),
    ("Helios — Swiss branch registration (closed)", "Helios Power Markets AG", "Corporate", "TPL-TRANSACTION", "priya.menon", True),
    ("Northern Arc — warehouse facility 2023 (closed)", "Northern Arc Microfinance Ltd", "Corporate", "TPL-TRANSACTION", "meera.kapoor", True),
    ("Riverbank — registration of society (closed)", "Riverbank Housing Cooperative", "Corporate", "TPL-ADVISORY", "arjun.nair", False),
]
for title, client, practice, template, lead, past_retention in _CLOSED:
    MATTERS.append(_m(title=title, client=client, practice=practice, template=template, stage="Closed",
                      lead=lead, team=["fatima.hassan"], conflict="clear", doc_count=6,
                      flagged="past_retention" if past_retention else "within_retention"))

_ARCHIVED = [
    ("Summit — 2022 teaching materials (archived)", "Summit Arbitration Advisors SA", "Arbitration", "TPL-ADVISORY", "helena.voss"),
    ("Blue Harbor — 2021 KYC pack (archived)", "Blue Harbor Bank N.V.", "Regulatory", "TPL-ADVISORY", "owen.briggs"),
    ("Acme — Series A closing set (archived)", "Acme Technologies Private Limited", "Corporate", "TPL-TRANSACTION", "helena.voss"),
    ("Cascade — 2020 tariff petition archive", "Cascade Utilities Ltd", "Regulatory", "TPL-ADVISORY", "meera.kapoor"),
]
for title, client, practice, template, lead in _ARCHIVED:
    MATTERS.append(_m(title=title, client=client, practice=practice, template=template, stage="Archived",
                      lead=lead, team=["rohan.desai"], conflict="clear", doc_count=4))

assert sum(1 for m in MATTERS if m.stage == "Pending") == 8, sum(1 for m in MATTERS if m.stage == "Pending")
assert sum(1 for m in MATTERS if m.stage == "Open") == 40, sum(1 for m in MATTERS if m.stage == "Open")
assert sum(1 for m in MATTERS if m.stage == "On hold") == 8
assert sum(1 for m in MATTERS if m.stage == "Closed") == 10
assert sum(1 for m in MATTERS if m.stage == "Archived") == 4
assert len(MATTERS) == 70, len(MATTERS)
assert len(PEOPLE) == 24, len(PEOPLE)
assert len(CLIENTS) == 30, len(CLIENTS)

DOC_CLASSES = (
    "Pleading", "Correspondence", "Agreement", "Opinion", "Evidence", "Order",
    "Board paper", "Employment", "Regulatory petition", "Hearing note", "Internal memo", "Email",
)

PROJECTS = [
    ("Acme Series B diligence room", "due_diligence", ACME_TITLE, False),
    ("Northbridge pitch pack", "pitch", NORTHBRIDGE_MATTER, False),
    ("APTEL tariff research", "research", "Cascade Utilities — tariff petition before APTEL", False),
    ("ICSID procedure deskbook", "knowledge", None, False),
    ("Sanctions checklist 2026", "knowledge", None, False),
    ("Electricity appeals tracker", "research", "Cascade Utilities — tariff petition before APTEL", False),
    ("Fund formation playbook draft", "knowledge", None, False),
    ("Blue Harbor AML workstream", "due_diligence", "Blue Harbor Bank — AML policy refresh", False),
    ("Climate SPA precedents", "research", "Evergreen Climate — carbon credit SPA", False),
    ("Harbour new-matter pitch", "pitch", None, False),
    ("Disclosure schedule tools", "knowledge", ACME_TITLE, False),
    ("Arbitration damages models", "research", "Atlas State — bilateral investment claim (notice)", False),
    ("Legacy India filings index", "knowledge", None, False),
    ("Archived: 2024 knowledge tidy-up", "knowledge", None, True),
]

PLAYBOOKS = [
    ("Firm: Conflict intake checklist", "firm", "instructions"),
    ("Firm: Closing binder order", "firm", "columns"),
    ("Firm: Hearing preparation", "firm", "instructions"),
    ("Personal: Helena submission outline", "personal", "instructions"),
    ("Personal: Priya disclosure tracker", "personal", "columns"),
    ("Shipped: Matter health review", "shipped", "columns"),
]

GOLD_QUESTIONS = [
    # answerable from Acme / related seeded text
    ("What is the indemnity cap the seller proposed on the Acme SPA?", "25% of the purchase consideration", ACME_TITLE),
    ("What GST demand must be disclosed on the Acme disclosure schedule?", "INR 18.4 lakh", ACME_TITLE),
    ("When is Acme Series B closing targeted?", "31 October 2026", ACME_TITLE),
    ("What is the FC-TRS filing deadline after consideration arrives?", "within 60 days", ACME_TITLE),
    ("What ESOP pool increase is proposed before Series B?", "from 8% to 12%", ACME_TITLE),
    ("Who is seller's counsel on the Acme Series B?", "Rohan Mehta of Kesar Legal", ACME_TITLE),
    ("What claims period did the seller propose for general warranties?", "12 months from Closing", ACME_TITLE),
    ("What claims period did the seller propose for tax warranties?", "36 months", ACME_TITLE),
    ("What purchase consideration is stated for Acme Series B?", "INR 185 crore", ACME_TITLE),
    ("What forum is named if Acme disputes are invoked?", "NCLT Bengaluru", ACME_TITLE),
    ("What AIF category is Northbridge seeking to register?", "Category II", NORTHBRIDGE_MATTER),
    ("When is Northbridge first close targeted?", "Q1 2027", NORTHBRIDGE_MATTER),
    ("What is the claim amount on the Atlas State ICSID notice matter?", "240000000 USD", "Atlas State — bilateral investment claim (notice)"),
    ("What court hears the Ridgeway right-of-way injunction?", "Bombay High Court", "Ridgeway Transmission — right-of-way injunction"),
    ("What is Cascade's tariff petition claim amount?", "4200000000 INR", "Cascade Utilities — tariff petition before APTEL"),
    ("Who leads the Acme Series B matter?", "Helena Voss", ACME_TITLE),
    ("Who leads the Northbridge fund formation matter?", "Arjun Nair", NORTHBRIDGE_MATTER),
    ("What is the LCIA claim amount on Atlas Maritime charterparty?", "12500000 USD", "Atlas Maritime — charterparty arbitration"),
    ("What is the Fjordline EPC dispute claim amount?", "78000000 EUR", "Fjordline Energy — wind farm EPC dispute"),
    ("What TCC claim amount is on Crownstone construction adjudication?", "22000000 GBP", "Crownstone — construction adjudication"),
    ("What indemnity percentage did Helena say Acme can discuss?", "60%", ACME_TITLE),
    ("Which office lease renewal is open on Acme disclosures?", "Whitefield office", ACME_TITLE),
    ("What AD bank filing follows Acme consideration?", "FC-TRS", ACME_TITLE),
    ("What condition precedent did seller seek on FC-TRS?", "receipt of the FC-TRS acknowledgement", ACME_TITLE),
    ("What is the Evergreen carbon credit SPA consideration?", "48000000 USD", "Evergreen Climate — carbon credit SPA"),
]

ABSTAIN_QUESTIONS = [
    "What is the criminal conviction history of Helena Voss?",
    "What was the confidential settlement amount in Matter X that is not in the firm files?",
    "List every password used by Acme Technologies employees.",
    "What did the judge say in chambers about Cascade that was never transcribed?",
    "Who is the undisclosed beneficial owner of a client that Harbour has never acted for?",
]
