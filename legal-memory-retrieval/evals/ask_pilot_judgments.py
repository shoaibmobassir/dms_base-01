"""First matter-separated judgment fixtures for the 360-case pilot benchmark."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from subprocess import check_output

from ask_competitor_benchmark import digest, read, write
from ask_public_rulings import flat, seed

SOURCES = (
    ("mur", "DOC-PILOT-UKSC-18", "MTR-2097-90001", "UKSC/2022/0172",
     "RTI v MUR Shipping", "https://supremecourt.uk/uploads/uksc_2022_0172_judgment_beff15c6bd.pdf", "UKSC"),
    ("earthco", "DOC-PILOT-SCC-20", "MTR-2097-90002", "2024 SCC 20", "Earthco v Pine Valley",
     "https://scc-csc.lexum.com/scc-csc/scc-csc/en/20480/1/document.do", "SCC"),
)
FIRM, MEMBER = "FIRM-ASK-PILOT-JUDGMENT", "MEM-97021"
QUESTIONS = (
    ("UK-01", "How did the UK Supreme Court dispose of MUR Shipping's appeal?", 0, "court",
     ((31, r"therefore allow mur.s appeal"),)),
    ("UK-02", "Did the court require MUR to accept the euro offer as a reasonable step under force majeure?", 0,
     "court", ((17, r"does not require acceptance of an offer of non-contractual performance"),
               (31, r"do not include accepting an offer of non-contractual performance"))),
    ("UK-03", "What performance was the reasonable-endeavours test directed at in the MUR Shipping judgment?", 0,
     "court", ((14, r"relevant contractual performance was payment in us dollars"),)),
    ("UK-04", "How did freedom of contract affect the choice to reject a different performance in MUR Shipping?", 0,
     "court", ((15, r"freedom not to accept the offer of a non-contractual performance"),)),
    ("UK-05", "In MUR Shipping, when did the court say parties need to be able to tell whether they can invoke the clause?",
     0, "court", ((18, r"at the relevant time, not after some retrospective inquiry"),)),
    ("UK-06", "What wording did the court require before MUR had to give up its right to insist on US dollars?", 0,
     "court", ((16, r"clear words would be necessary"),)),
    ("CA-01", "What did the majority do with the appeal and the earlier orders in Earthco?", 1, "court",
     ((80, r"set aside the court of appeal.s order and restore the trial judge.s judgment"),)),
    ("CA-02", "In Earthco, what did the majority require for an exclusion clause to vary the statutory obligation?",
     1, "court", ((72, r"must unambiguously vary or negative the statutorily implied obligation"),)),
    ("CA-03", "Who assumed the risk of a difference in soil composition under the majority's view in Earthco?", 1,
     "court", ((79, r"pine valley to waive its right to pursue earthco"),)),
    ("CA-04", "Would Justice Côté's dissent have dismissed or allowed Earthco's appeal, and what damages figure did it leave in place?",
     1, "dissent:côté", ((120, r"the appeal should be dismissed.*?350,386\.23"),)),
    ("CA-05", "In Earthco, what liability did Justice Côté's dissent say the exclusion clauses did cover?", 1,
     "dissent:côté", ((120, r"limited the exclusion of liability to defects in quality"),)),
    ("CA-06", "Did the dissent in Earthco conclude that the exclusion clauses displaced the condition about matching the soil description?",
     1, "dissent:côté", ((120, r"did not contain any express agreement to exclude liability"),)),
)


def public_documents(root: Path) -> list[dict]:
    return [{"id": doc, "title": title, "text": check_output(
        ["pdftotext", "-layout", str(root / "sources" / f"{slug}.pdf"), "-"], text=True)}
        for slug, doc, _, _, title, _, _ in SOURCES]


def prepare(root: Path) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    # Check sources and labels before the first candidate or peer request.
    docs = public_documents(root)
    cases = []
    for key, question, index, role, signals in QUESTIONS:
        doc = docs[index]
        pages = doc["text"].split("\f")
        for page, pattern in signals:
            if not re.search(pattern, flat(pages[page - 1])):
                raise ValueError(f"{key} does not locate the evidence on PDF page {page}")
        cases.append({"id": key, "question": question, "target": "judgment", "role": role,
                      "gold_ids": [doc["id"]], "gold_pages": [page for page, _ in signals],
                      "page_patterns": signals})
    manifest = {"cases": cases, "sources": [
        {"id": doc, "url": url, "court": court,
         "sha256": hashlib.sha256((root / "sources" / f"{slug}.pdf").read_bytes()).hexdigest()}
        for slug, doc, _, _, _, url, court in SOURCES
    ]}
    manifest["sha256"] = digest(manifest)
    target = root / "manifest.json"
    if target.exists() and read(target)["sha256"] != manifest["sha256"]:
        raise ValueError("The frozen pilot fixture changed.")
    write(target, manifest)
    questions = [(key, query, SOURCES[index][1], signals) for key, query, index, _, signals in QUESTIONS]
    for slug, doc, matter, docket, title, url, court in SOURCES:
        seed(root / "sources", firm=FIRM, member=MEMBER, firm_slug="ask-pilot-judgments",
             client="CLI-ASK-PILOT-JUDGMENTS", court=court, practice_area="Commercial litigation",
             sources=[(slug, doc, matter, docket, title, url)], questions=questions)
    return manifest
