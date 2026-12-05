"""First matter-separated judgment fixtures for the 360-case pilot benchmark."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from subprocess import check_output

from ask_competitor_benchmark import digest, normalized, read, write
from ask_public_rulings import seed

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


INDEPENDENT_FIRM, INDEPENDENT_MEMBER = "FIRM-ASK-HOLDOUT-COURTS", "MEM-97884"
INDEPENDENT_SOURCES = (
    ("fimbank", "DOC-HOLDOUT-UKSC-38", "MTR-2097-90101", "UKSC/2023/0085",
     "Fimbank v KCH Shipping", "https://supremecourt.uk/uploads/uksc_2023_0085_judgment_updated_3_Dec2024_a5c1ebfaef.pdf", "UKSC"),
    ("skykick", "DOC-HOLDOUT-UKSC-36", "MTR-2097-90102", "UKSC/2021/0181",
     "SkyKick v Sky", "https://supremecourt.uk/uploads/uksc_2021_0181_judgment_updated_3_Dec2024_eaf8c576ea.pdf", "UKSC"),
    ("kruk", "DOC-HOLDOUT-SCC-07", "MTR-2097-90103", "2024 SCC 7", "R v Kruk",
     "https://decisions.scc-csc.ca/scc-csc/scc-csc/en/20315/1/document.do", "SCC"),
)
INDEPENDENT_QUESTIONS = (
    ("FB-01", "What was the formal result of Fimbank's appeal in the Supreme Court?", 0, "court",
     ((38, r"therefore dismiss the appeal"),)),
    ("FB-02", "Did the Fimbank court apply the Hague and Hague Visby deadlines after unloading?",
     0, "court", ((38, r"both the hague rules and the hague visby rules time bars apply"),)),
    ("FB-03", "What connection must the claim have with the goods for the time bar in Fimbank to apply?",
     0, "court", ((32, r"sufficient nexus with identifiable goods"),)),
    ("FB-04", "Did clause 2(c) of the Congenbill strip away the time limit in Fimbank?", 0, "court",
     ((38, r"reject the bank.s case on clause 2\(c\)"),)),
    ("FB-05", "Why did the Fimbank court leave the contractual time-bar issue unanswered?", 0, "court",
     ((38, r"conclusion on issue \(1\), this question does not arise"),)),
    ("SK-01", "Did the Supreme Court reinstate the bad-faith finding about the SKY marks in SkyKick?", 1, "court",
     ((122, r"court of appeal was wrong to reverse that finding"),)),
    ("SK-02", "Which of Cloud Migration and Cloud Backup was found to infringe in the final SkyKick decision?",
     1, "court", ((123, r"infringement by the cloud migration service had not been established.*?cloud backup service did amount to an infringement"),)),
    ("SK-03", "In SkyKick, could UK EU trade mark courts retain jurisdiction over proceedings pending at IP completion day?",
     1, "court", ((122, r"but only for proceedings that were pending"), (123, r"direct effect in the united kingdom in the context of proceedings pending"))),
    ("SK-04", "What issue did Lord Reed address in his SkyKick concurrence?", 1, "concurrence:reed",
     ((135, r"i add this short judgment solely in relation to the effect"),)),
    ("SK-05", "What result did Lord Reed favour in his separate SkyKick judgment?", 1, "concurrence:reed",
     ((146, r"allow the appeal to the extent that he proposes"),)),
    ("KR-01", "What did the majority in R v Kruk do with the two convictions?", 2, "court",
     ((27, r"allow both appeals and restore the convictions"), (95, r"set aside the orders of the british columbia court of appeal, and restore"))),
    ("KR-02", "What standard did the majority in Kruk apply to ordinary factual credibility findings?",
     2, "court", ((27, r"reviewable only for palpable and overriding error"),)),
    ("KR-03", "Did the majority in Kruk adopt the proposed new error of law about common-sense assumptions?",
     2, "court", ((27, r"having rejected this new error of law"),)),
    ("KR-04", "What result did Justice Rowe's separate opinion in Kruk favour?", 2, "separate:rowe",
     ((154, r"allow both appeals and restore the convictions"),)),
    ("KR-05", "What did Justice Rowe's separate opinion say a judge is doing by treating a generalized expectation as a fact?",
     2, "separate:rowe", ((98, r"what the judge is really doing is taking judicial notice"),)),
)


BULK_FIRM, BULK_MEMBER = "FIRM-ASK-HOLDOUT-BULK", "MEM-97885"


def _cohort(name: str):
    if name == "fresh-judgment":
        return SOURCES, QUESTIONS, FIRM, MEMBER
    if name == "independent-judgment":
        return INDEPENDENT_SOURCES, INDEPENDENT_QUESTIONS, INDEPENDENT_FIRM, INDEPENDENT_MEMBER
    labels = read(Path(__file__).with_name("ask_pilot_bulk_labels.json"))
    sources = [(row["slug"], row["document_id"], row["matter"], row["docket"], row["title"],
                row["url"], row["court"]) for row in labels]
    cases = [(f"JH-{index+1:02d}-{q['id']}", q["question"], index, q["role"],
              ((q["page"], re.escape(normalized(q["quote"]))),))
             for index, record in enumerate(labels) for q in record["questions"]]
    return sources, cases, BULK_FIRM, BULK_MEMBER


def public_documents(root: Path, *, cohort: str = "fresh-judgment") -> list[dict]:
    sources, _, _, _ = _cohort(cohort)
    return [{"id": doc, "title": title, "text": check_output(
        ["pdftotext", "-layout", str(root / "sources" / f"{slug}.pdf"), "-"], text=True)}
        for slug, doc, _, _, title, _, _ in sources]


def prepare(root: Path, *, cohort: str = "fresh-judgment") -> dict:
    sources, questions, firm, member = _cohort(cohort)
    if cohort == "bulk-judgment":
        for row in read(Path(__file__).with_name("ask_pilot_bulk_labels.json")):
            actual = hashlib.sha256((root / "sources" / f"{row['slug']}.pdf").read_bytes()).hexdigest()
            if row["sha256"] != actual:
                raise ValueError(f"Source changed for {row['slug']}")
    suffix = "" if cohort == "fresh-judgment" else f"-{cohort}"
    root.mkdir(parents=True, exist_ok=True)
    # Check sources and labels before the first candidate or peer request.
    docs = public_documents(root, cohort=cohort)
    cases = []
    for key, question, index, role, signals in questions:
        doc = docs[index]
        pages = doc["text"].split("\f")
        for page, pattern in signals:
            if not re.search(pattern, normalized(pages[page - 1])):
                raise ValueError(f"{key} does not locate the evidence on PDF page {page}")
        cases.append({"id": key, "question": question, "target": "judgment", "role": role,
                      "gold_ids": [doc["id"]], "gold_pages": [page for page, _ in signals],
                      "page_patterns": signals})
    manifest = {"cases": cases, "sources": [
        {"id": doc, "url": url, "court": court,
         "sha256": hashlib.sha256((root / "sources" / f"{slug}.pdf").read_bytes()).hexdigest()}
        for slug, doc, _, _, _, url, court in sources
    ]}
    manifest["sha256"] = digest(manifest)
    target = root / "manifest.json"
    if target.exists() and read(target)["sha256"] != manifest["sha256"]:
        raise ValueError("The frozen pilot fixture changed.")
    write(target, manifest)
    labels = [(key, query, sources[index][1], signals) for key, query, index, _, signals in questions]
    for slug, doc, matter, docket, title, url, court in sources:
        seed(root / "sources", firm=firm, member=member, firm_slug="ask-pilot-judgments" + suffix,
             client="CLI-ASK-PILOT-JUDGMENTS" + suffix.upper(), court=court, practice_area="Litigation",
             sources=[(slug, doc, matter, docket, title, url)], questions=labels)
    return manifest
