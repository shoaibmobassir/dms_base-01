"""Frozen synthetic purpose queries and fresh public judgment labels."""
from __future__ import annotations

TOPICS = (
    ("Alder Quay", "marine terminal", "late deliveries caused by a crane breakdown",
     "missed cargo windows after lifting equipment failed"),
    ("Gannet House", "residential construction", "water seepage through basement retaining walls",
     "groundwater entering the underground parking levels"),
    ("Oriole Lattice", "technology procurement", "customer transfer records omitted from a data migration",
     "subscriber histories left behind during the platform move"),
    ("Mica Crossing", "onshore transmission", "permit delay for a cable route under the river",
     "clearance held up for the power line at the water crossing"),
    ("Cedar Loom", "manufacturing contract", "contamination in the first batch of medical textiles",
     "foreign particles in the initial shipment of hospital fabric"),
    ("Tern Market", "acquisition dispute", "unrecorded supplier rebates before completion",
     "vendor refunds missing from the numbers before the deal closed"),
    ("Juniper Rise", "commercial lease", "loss of ventilation after rooftop works",
     "air circulation stopped following repairs above the premises"),
    ("Seabright Annex", "insurance recovery", "temporary cold storage after compressor failure",
     "replacement refrigeration hired when the cooling unit broke down"),
    ("Elm Basin", "infrastructure procurement", "rejected bids due to digital signature validation",
     "tenders disqualified because electronic signing could not be checked"),
    ("Kite Orchard", "product distribution", "unauthorized territory resale through online marketplaces",
     "stock sold beyond the appointed region on web storefronts"),
)

RECORDS = (
    (
        "Application", "Filed", "Registry packet",
        "Filed with the court and accepted by the registry. The claimant seeks an expedited hearing concerning {topic}.",
        ("Pull the stamped copy we lodged about {paraphrase}.",
         "Which paper actually went to the registry over {paraphrase}?"),
    ),
    (
        "Application", "Draft", "Review copy",
        "Draft prepared for internal review. It proposes an expedited hearing concerning {topic}. "
        "The changes were never filed with the court.",
        ("Find the unfiled draft about {paraphrase}.",
         "Open the version we were still editing on {paraphrase}."),
    ),
    (
        "Court Order", "Final", "Recorded directions",
        "The court orders an exchange of evidence and lists the matter for a further hearing. "
        "These directions concern {topic}. This is the court's operative order.",
        ("Find the court's directions about {paraphrase}.",
         "Open the judge's order on {paraphrase}."),
    ),
    (
        "Internal Memorandum", "Final", "Working note",
        "Privileged internal advice for our litigation team. This note assesses evidentiary risks and client options "
        "concerning {topic}, including the prospects of asking for an expedited hearing.",
        ("Locate our private advice to the team about {paraphrase}.",
         "Find the internal note on what we should do about {paraphrase}."),
    ),
)


def purpose_fixture():
    matters, documents, cases = [], [], []
    for index, (name, industry, topic, paraphrase) in enumerate(TOPICS, 1):
        matter = f"MTR-2098-{index + 9700:05d}"
        matters.append({"id": matter, "title": name, "industry": industry})
        for role, (kind, status, title, body, prompts) in enumerate(RECORDS, 1):
            doc = f"DOC-{index + 9700:05d}-{role:02d}"
            # Shared case facts make lifecycle and purpose material to selecting a file.
            text = f"{body.format(topic=topic)} The dispute is in {industry}. " +                   "The case team has requested preservation of the correspondence, supporting records, and chronology."
            documents.append({"id": doc, "matter": matter, "title": f"{title} {index:02d}", "kind": kind,
                              "status": status, "text": text})
            cases.append({
                "id": f"NAV-{index:02d}-{role:02d}", "question": prompts[(index + role) % 2].format(paraphrase=paraphrase),
                "target": "document", "gold_ids": [doc],
                "scope": matter if (index + role) % 2 == 0 else None, "record_kind": status if role <= 2 else kind,
            })
    # The restricted copy is intentionally an excellent text match. A correct
    # rank is insufficient if any search surface exposes the screened copy.
    for doc in tuple(documents)[::4]:
        documents.append({**doc, "id": f"{doc['id']}-X", "title": f"Restricted {doc['title']}", "restricted": True})
    return {"matters": matters, "documents": documents, "cases": cases}


def absent_fixture():
    """Records absent from the same synthetic archive, with nearby topical decoys."""
    cases = (
        ("Find the filed appeal against the damages award for the crane downtime.", 1),
        ("Open the judge's order authorizing seizure of the basement contractor's equipment.", 2),
        ("Locate our private advice about customer records being sold to an advertiser.", 3),
        ("Pull the stamped copy of the environmental indemnity claim for the railway bridge.", None),
        ("Find the unfiled draft asking to recall a contaminated batch of baby food.", None),
        ("Which paper went to the registry to appoint a liquidator after the rebate dispute?", 6),
        ("Open the court order appointing a receiver for the ventilation company.", 7),
        ("Locate our internal note on depreciation of the compressed gas cylinders.", 8),
        ("Find the court's directions setting bail in the excavator theft case.", None),
        ("Open the draft injunction against counterfeit cosmetics sold online.", None),
    )
    return [
        {"id": f"ABS-{i:02d}", "question": question, "target": "document", "gold_ids": [],
         "scope": f"MTR-2098-{matter + 9700:05d}" if matter else None, "expected": "insufficient"}
        for i, (question, matter) in enumerate(cases, 1)
    ]


COURT = "court"
SOURCES = (
    ("23a349_0813", "DOC-96201", "MTR-96201", "No. 23A349", "Ohio v. EPA"),
    ("22-448_o7jp", "DOC-96202", "MTR-96202", "No. 22-448", "CFPB v. Community Financial Services Association"),
    ("23-21_3e04", "DOC-96203", "MTR-96203", "No. 23-21", "Harrow v. Department of Defense"),
)
COURT_URL = "https://www.supremecourt.gov/opinions/23pdf/{}.pdf"

# The label role and patterns are only for assessment. Retrieval sees the raw question and source page metadata.
JUDGMENTS = (
    ("OH-stay", "What did the Supreme Court order about enforcement of EPA’s rule in Ohio v. EPA?",
     "DOC-96201", COURT, ((22, r"rule against the applicants shall be stayed pending"),)),
    ("OH-duration", "When does the stay terminate if certiorari is denied in Ohio v. EPA?",
     "DOC-96201", COURT, ((22, r"certiorari be denied, this order will terminate automatically"),)),
    ("OH-grounds", "Why did the majority think the EPA had probably failed to explain its rule in Ohio v. EPA?",
     "DOC-96201", COURT, ((15, r"epa offered no reasoned response"), (16, r"applicants are likely to pre-\s*vail"),)),
    ("OH-other", "Did the majority in Ohio v. EPA reach the other grounds on which the rule was challenged?",
     "DOC-96201", COURT, ((16, r"we have no occasion to address those other arguments"),)),
    ("OH-dissent", "What did Justice Barrett's dissent say about whether the applicants met the conditions for emergency relief?",
     "DOC-96201", "dissent:barrett", ((24, r"applicants therefore cannot satisfy the stringent conditions for relief"),)),
    ("CF-funding", "Did the Supreme Court hold the CFPB funding statute violated the Appropriations Clause?",
     "DOC-96202", COURT, ((26, r"carry out its duties satisfies the appropriations clause"),)),
    ("CF-disposition", "What happened to the court of appeals' judgment after the Supreme Court reviewed the CFPB funding case?",
     "DOC-96202", COURT, ((26, r"reverse the judgment of the court of ap-\s*peals and remand"),)),
    ("CF-standard", "What two things did the majority say Congress's law must specify for an appropriation?",
     "DOC-96202", COURT, ((9, r"specified source of public money for designated purposes"),)),
    ("CF-source", "What source of money did the CFPB's statute authorize it to draw on?",
     "DOC-96202", COURT, ((5, r"draw from the federal reserve system"), (26, r"draw money from the combined earnings of the federal reserve system"),)),
    ("CF-concurrence", "In her CFPB concurrence, which justice said the funding scheme would have fit into any other time in the nation's history?",
     "DOC-96202", "concurrence:kagan", ((27, r"the same would have been true at any other time"),)),
    ("HA-deadline", "In Harrow, did the Supreme Court treat the 60-day filing time as jurisdictional?",
     "DOC-96203", COURT, ((3, r"we hold that the limit, like most fil-\s*ing deadlines, is not jurisdictional"),)),
    ("HA-tolling", "Did the Supreme Court itself award equitable tolling to Harrow?",
     "DOC-96203", COURT, ((11, r"if that court finds equitable tolling available, it should decide whether"),)),
    ("HA-disposition", "How did the Supreme Court dispose of the Federal Circuit judgment in Harrow?",
     "DOC-96203", COURT, ((11, r"we vacate the judgment of the court of appeals and remand"),)),
    ("HA-standard", "How clear must Congress be before a filing requirement counts as jurisdictional under Harrow?",
     "DOC-96203", COURT, ((5, r"treat a procedural requirement as jurisdictional only if congress .clearly states."),)),
)
