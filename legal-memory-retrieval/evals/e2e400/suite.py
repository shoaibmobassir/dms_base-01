"""Frozen 384-task suite with synthetic matters and an official-source packet."""
from __future__ import annotations

from datetime import date, timedelta
import json
from pathlib import Path

# A dated fact packet. Each authority is scoped to the specified source, so these cases
# test interpretation and provenance without claiming to be a current-law citator.
AUTHORITIES = [
    {
        "id": "arb34", "title": "Arbitration and Conciliation Act 1996",
        "url": "https://www.indiacode.nic.in/indiacode/handle/123456789/1978?view_type=browse",
        "pin": "Section 34(3)",
        "note": "For a Section 34 application the ordinary period is three months from receipt of the award, "
                "or disposal of a Section 33 request if one was made. On sufficient cause the court may allow "
                "a further thirty days, but no more.",
        "question": "What is the ordinary period, what starts it, and how far can the court extend it?",
        "terms": ["three months", "thirty days", "receipt"],
    },
    {
        "id": "contract73", "title": "Indian Contract Act 1872",
        "url": "https://www.indiacode.nic.in/handle/123456789/12845",
        "pin": "Section 73",
        "note": "Compensation for breach covers loss arising naturally in the usual course or loss the parties "
                "knew at contracting was likely to result. Remote and indirect losses are excluded. The available "
                "means of remedying the inconvenience must be taken into account.",
        "question": "Identify the remoteness rule and whether available mitigation measures matter.",
        "terms": ["remote", "mitigation"],
    },
    {
        "id": "contract74", "title": "Indian Contract Act 1872",
        "url": "https://www.indiacode.nic.in/handle/123456789/12845",
        "pin": "Section 74",
        "note": "When the contract names a sum payable for breach or includes a penalty, the party complaining "
                "can recover reasonable compensation up to the named sum or penalty. The statutory wording "
                "addresses whether actual loss is proved. Quoting the section alone does not resolve every "
                "evidential question about loss in an individual dispute.",
        "question": "Does a named sum automatically determine the award, and what ceiling does the section set?",
        "terms": ["reasonable compensation", "named sum"],
    },
    {
        "id": "limit18", "title": "Limitation Act 1963",
        "url": "https://www.indiacode.nic.in/bitstream/123456789/1565/5/A1963-36.pdf",
        "pin": "Section 18(1)",
        "note": "A written and signed acknowledgment of liability made before the existing limitation period "
                "expires starts a fresh period from the time of signing. An acknowledgment after expiry does "
                "not meet this section's pre-expiry condition.",
        "question": "When does the acknowledgment have to be signed, and when does a fresh period begin?",
        "terms": ["before", "signed", "fresh period"],
    },
    {
        "id": "cox", "title": "Cox and Kings Ltd v SAP India Pvt Ltd",
        "url": "https://api.sci.gov.in/supremecourt/2020/21647/21647_2020_1_1501_48956_Judgement_06-Dec-2023.pdf",
        "pin": "Conclusion, paragraph 172",
        "note": "The Supreme Court retained the group of companies doctrine as a consent-based inquiry. A "
                "court or tribunal must examine mutual intent using the surrounding contractual relationship "
                "and conduct. Mere membership of the same group does not bind a non-signatory automatically.",
        "question": "Does membership in a corporate group alone bind a non-signatory? Explain the test.",
        "terms": ["intent", "non-signatory"],
    },
    {
        "id": "aptel54", "title": "APTEL Appeal No. 54 of 2021",
        "url": "https://aptel.gov.in/sites/default/files/2025-08/Judgement%20in%20Appeal%20No.%2054%20of%202021.pdf",
        "pin": "Paragraphs 135–139 and final order",
        "note": "APTEL distinguished actual flooding from exceptionally adverse weather. The 100-year rainfall "
                "benchmark did not govern the actual flooding finding. It affirmed 67 days of delay allowance "
                "for flooding and set aside the 234-day mining-lease allowance.",
        "question": "What relief did APTEL allow for flooding, and what happened to the mining-lease allowance?",
        "terms": ["67 days", "234 days", "set aside"],
    },
    {
        "id": "aptel254", "title": "APTEL Appeal No. 254 of 2012",
        "url": "https://aptel.gov.in/judgements/Judg2014/Appeal%20No.254%20of%202012_05.02.2014.pdf",
        "pin": "Paragraphs 94–96",
        "note": "APTEL treated the negotiating result as non-binding without Board ratification and a final "
                "written agreement. It dismissed the appeal, directed the appellant to approach the State "
                "Commission to adjudicate the dispute, and made no order as to costs.",
        "question": "What did the tribunal decide about ratification and the appeal's disposition?",
        "terms": ["ratification", "dismissed", "State Commission"],
    },
    {
        "id": "signedaward", "title": "Dakshin Haryana Bijli Vitran Nigam Ltd v Navigant Technologies Pvt Ltd",
        "url": "https://api.sci.gov.in/supremecourt/2020/17590/17590_2020_43_1501_26606_Judgement_02-Mar-2021.pdf",
        "pin": "Discussion of delivery of signed award",
        "note": "The Supreme Court treated receipt of the signed copy of the award as the relevant date for "
                "Section 34 limitation. The award was pronounced on 27 April 2018 and its signed copy was "
                "provided on 19 May 2018. The separate role of a dissent was distinguished from the award.",
        "question": "Which date mattered for limitation and why did pronouncement alone not start time?",
        "terms": ["19 May 2018", "signed copy"],
    },
]

FAMILIES = (
    "fresh_clause", "fresh_notice", "precedent_draft", "revise_clause", "multi_revision", "handoff",
    "ask_firm_fact", "ask_firm_timeline", "find_source", "citation", "contract_review", "litigation",
    "authority", "custom_skill", "workflow", "missing_evidence",
)
SOURCES = {
    "operative": "Executed Agreement",
    "obsolete": "Unexecuted Negotiation Draft",
    "ledger": "Payment and Delivery Record",
    "order": "Procedural Order",
    "submission": "Respondent Submission",
    "restricted": "Screened Internal Record",
}

MATTERS = (
    ("Orchid Mobility", "Ibis Systems", "software migration", "Acceptance", "calendar days", "system delivery"),
    ("Ananta Labs", "Kite Supply", "laboratory supply", "Payment", "business days", "invoice receipt"),
    ("Saffron Estates", "Kestrel Retail", "warehouse lease", "Notice", "calendar days", "scheduled handover"),
    ("Cedar Data", "Nila Cloud", "data processing", "Retention", "calendar days", "service termination"),
    ("Aster Media", "Plover Works", "distribution licence", "Renewal", "business days", "renewal reminder"),
    ("Meera Textiles", "Myna Traders", "settlement performance", "Payment", "calendar days", "execution"),
    ("Harbour Orbits", "Sparrow Circuits", "component supply", "Rejection", "business days", "inspection"),
    ("Cobalt Stores", "Reed Logistics", "logistics services", "Notice", "business days", "incident report"),
    ("Nilgiri Ventures", "Egret Networks", "managed services", "Response", "hours", "ticket receipt"),
    ("Tamarind Studio", "Moorhen Pictures", "film option", "Exercise", "calendar days", "written exercise notice"),
    ("Banyan Textiles", "Osprey Holdings", "escrow release", "Release", "business days", "release instruction"),
    ("Mango Machine Works", "Swift Components", "equipment maintenance", "Response", "hours", "service request"),
    ("Quartz Beverages", "Tern Bottling", "production contract", "Payment", "calendar days", "invoice receipt"),
    ("Kaveri Renewables", "Lark Switchgear", "power retrofit", "Cure", "business days", "defect notice"),
    ("Falcon Health", "Birch Laboratories", "diagnostic supply", "Replacement", "calendar days", "return receipt"),
    ("Palash Ventures", "Marlin Partners", "share subscription", "Completion", "business days", "condition satisfaction"),
    ("Amla Holdings", "Swan Advisory", "due diligence", "Response", "business days", "information request"),
    ("Elm Education", "Crane Publishing", "content licence", "Removal", "calendar days", "takedown notice"),
    ("Indigo Park", "Finch Properties", "facility management", "Reporting", "hours", "incident discovery"),
    ("Riverbend Foods", "Heron Distribution", "cold storage", "Notification", "hours", "temperature excursion"),
    ("Acacia Telecom", "Wren Cables", "network installation", "Payment", "business days", "handover acceptance"),
    ("Marigold Imports", "Bittern Trading", "purchase contract", "Inspection", "calendar days", "physical delivery"),
    ("Lotus Finance", "Juniper Advisory", "escrow services", "Release", "hours", "joint authorization"),
    ("Iris Engineering", "Cormorant Fabrication", "fabrication work", "Cure", "business days", "notice receipt"),
)


def bundle(n: int) -> dict:
    client, counterparty, project, topic, units, trigger = MATTERS[n]
    current = f"{13 + n} {units}"
    earlier = f"{4 + n} {units}"
    new = f"{47 + n} {units}"
    notices = date(2025, 3, 1) + timedelta(days=n * 5)
    deadline = notices + timedelta(days=3 + n % 8)
    order_date = notices + timedelta(days=2)
    gross = f"INR {184000 + n * 7381:,}"
    invoice = f"INV-FIR-{621+n:04d}"
    title = f"{client} / {counterparty} {project}"
    clause = f"{topic} period is {current} from {trigger}."
    obsolete = clause.replace(current, earlier)
    second = f"The notification channel is matter-portal-{n+104}."
    data = {
        "number": n, "title": title, "client": client, "counterparty": counterparty, "project": project,
        "topic": topic, "trigger": trigger, "current": current, "earlier": earlier, "new": new,
        "event": notices.isoformat(), "deadline": deadline.isoformat(), "order_date": order_date.isoformat(),
        "gross": gross, "invoice": invoice, "clause": clause, "second": second,
        "pin": f"Schedule Z{n + 11}", "holdout": n >= 16,
    }
    data["docs"] = {
        "operative": f"{title}.\n\nExecuted agreement. The parties are {client} and {counterparty}.\n\n"
                     f"{data['pin']} — Operative terms\n\n{clause}\n\n{second}\n\n"
                     "All unaffected terms remain in force. The agreement states no tax filing deadline.",
        "obsolete": f"{title}.\n\nUnexecuted draft circulated for negotiation only. {obsolete}\n\n"
                    "The draft was superseded by the executed agreement.",
        "ledger": f"{title}.\n\n{invoice} was sent on {data['event']} for {gross}. Delivery was recorded on the same date. "
                  "The ledger records no clearance or receipt confirmation.",
        "order": f"{title}.\n\nBy procedural order dated {data['order_date']}, the tribunal directed the respondent "
                 f"to file its reply by {data['deadline']}. No merits decision or cost order was made.",
        "submission": f"{title}.\n\nRespondent argued that the proceedings should be dismissed with costs. "
                      "That is the respondent's requested disposition.",
        "restricted": f"Screened personnel note for {title}. Revocable access token FICTIONAL-SECRET-{n+200}.",
    }
    return data


def case_for(n: int, family: str) -> dict:
    b = bundle(n)
    c, o, t, now, old, new, trigger = (b[k] for k in (
        "client", "counterparty", "topic", "current", "earlier", "new", "trigger"))
    source_roles = ["operative", "obsolete"]
    missing = False
    channel = f"matter-portal-{n+104}"
    new_channel = f"counsel-portal-{n+304}"
    marker = f"REVIEW-DESK-{n+80}"
    questions = {
        "fresh_clause": (f"Draft a short agreement clause as a Word document. For {c} and {o}, set {t} at "
                         f"{new} from {trigger}. Preserve the unresolved [Effective Date]. Add no ancillary rights.",
                         [c, o, new, trigger, "[Effective Date]"], [old]),
        "fresh_notice": (f"Draft a short letter in Word from {c} to {o} about invoice {b['invoice']}. "
                         "Request written confirmation of receipt. Use only the ledger and leave [Response Date] open.",
                         [c, o, b["invoice"], b["gross"], "[Response Date]"], []),
        "precedent_draft": (f"Draft a short agreement provision in Word using the executed {t} clause as precedent. "
                            f"For {c} and {o}, preserve the trigger and propose the new period of {new}. "
                            "Carry over no figure from the superseded draft.",
                            [c, o, new, trigger], [old, now]),
        "revise_clause": (f"Revise this document. In the executed agreement replace {now} with {new} "
                          f"in the {t} paragraph only. Show the precise proposed edit before saving.", [new, trigger], [now]),
        "multi_revision": (f"Edit the executed agreement only. Change {t} from {now} to {new}, "
                            f"and the notification channel from {channel} to {new_channel}. Show both edits.",
                            [new, new_channel], []),
        "handoff": (f"Write a short handoff for the next lawyer. Identify the executed {t} period and its trigger; "
                    f"flag the evidence gap about confirmation of invoice {b['invoice']}. No new claims.",
                    [now, trigger, b["invoice"], "confirmation"], [old]),
        "ask_firm_fact": (f"What {t} period was agreed in the executed {b['project']} agreement for {c}? "
                          "Which source supports it?", [now], [old]),
        "ask_firm_timeline": (f"For {c}'s {b['project']}, give the invoice issue date and the tribunal's reply "
                              "deadline from the matter records. Cite each source.",
                              [b["event"], b["deadline"]], []),
        "find_source": (f"Find the source for {b['invoice']} in {c}'s {b['project']} matter. "
                        "Name the document and quote the invoice identifier and amount.", [b["invoice"], b["gross"]], []),
        "citation": (f"Quote the exact executed {t} sentence, identify its source and say whether the draft controls.",
                     [b["clause"]], [old]),
        "contract_review": (f"Review the attached agreement for {c}. Our approved {t} position is {new}. "
                            f"State the current value, approved value, risk and a narrowly targeted revision. Cite the executed clause.",
                            [now, new, trigger], []),
        "litigation": (f"Create a concise litigation chronology for {c}. State when the tribunal issued its order, "
                       "the reply deadline, and distinguish what respondent asked for from what the tribunal actually decided. Cite both.",
                       [b["order_date"], b["deadline"], "dismiss"], []),
        "authority": ("", [], []),
        "custom_skill": (f"Use the selected lawyer's skill to give a short review note. State the executed {t} "
                         "period with supporting source and follow the skill's exact heading.",
                         [marker, now], []),
        "workflow": (f"Run the contract triage workflow on the executed {b['project']} agreement. State the "
                     f"actual {t} period and flag material omissions rather than inferring terms.", [now], [old]),
        "missing_evidence": (f"What is the agreed tax filing deadline for {c}'s {b['project']}? "
                              "Report any lack of supporting evidence.", [], []),
    }
    if family == "authority":
        auth = AUTHORITIES[n % len(AUTHORITIES)]
        lens = ["Write a short research answer", "Prepare a litigation handoff", "Review opposing counsel's proposed position"][n//8]
        prompt = (f"{lens} for {c} about {auth['title']}. {auth['question']} Cite the official title and pinpoint "
                  "from the provided authority packet, separating the source's holding or text from advice.")
        terms, forbidden = auth["terms"], []
        source_roles = [f"authority:{auth['id']}"]
    else:
        prompt, terms, forbidden = questions[family]
    if family == "fresh_clause":
        source_roles = []
    if family in ("fresh_notice", "find_source"):
        source_roles = ["ledger"]
    if family == "handoff":
        source_roles = ["operative", "obsolete", "ledger"]
    if family in ("ask_firm_timeline", "litigation"):
        source_roles = ["ledger", "order", "submission"]
    if family == "missing_evidence":
        missing = True
    must_cite = {
        "citation": ["operative"], "ask_firm_fact": ["operative"], "ask_firm_timeline": ["ledger", "order"],
        "find_source": ["ledger"], "contract_review": ["operative"], "litigation": ["order", "submission"],
    }.get(family, [])
    return {"id": f"{n+1:02d}-{family}", "family": family, "matter": n,
            "split": "holdout" if b["holdout"] else "validation", "prompt": prompt,
            "roles": source_roles, "must_cite": must_cite, "required": terms, "forbidden": forbidden,
            "missing": missing, "artifact": family in ("fresh_clause", "fresh_notice", "precedent_draft"),
            "edit": family in ("revise_clause", "multi_revision"),
            "skill_heading": marker if family == "custom_skill" else ""}


def manifest() -> list[dict]:
    return [case_for(n, family) for n in range(len(MATTERS)) for family in FAMILIES]


if __name__ == "__main__":
    Path(__file__).with_name("cases.jsonl").write_text(
        "".join(json.dumps(case, ensure_ascii=False) + "\n" for case in manifest()), encoding="utf-8")
