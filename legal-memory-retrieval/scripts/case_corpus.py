"""Full-length, coherent matter files for the demo firm, drafted from one case file per matter (plan 36).

The earlier packs held one-page stubs, each twice ("draft" and "execution version"), and CSV copies of spreadsheets.
A real matter file holds full documents that agree with one another. So, for each matter:

1. ``case_file`` asks the model once for the matter's facts: parties with addresses and signatories, the other side's
   lawyers, witnesses and experts, a dated chronology, the story, the issues, the figures — with the facts the Ask
   evaluation pins (``spec.params``) written in verbatim.
2. ``FILE_PLAN`` says which documents a lawyer would find in that kind of matter: its agreements or pleadings at real
   length (an agreement 8–11,000 words, a pleading 4–6,000, a witness statement 3–4,000), advice, minutes, notes and
   letters, the other side's documents as PDFs, and spreadsheets as .xlsx. Nothing appears twice: a draft that became the
   signed or filed version is one document with its versions (v1 draft, v2 negotiated, v3 final).
3. Each document is drafted section by section from the case file (sections in parallel), in a small line markup that
   ``render`` lays out on the firm's paper with ``legal_docs.Drafter``: numbered clauses with hanging indents, court and
   tribunal title blocks, cover pages, execution blocks, statements of truth, tables, "Page X of Y".

Drafted text is cached as JSON under ``var/case_corpus/<matter>/`` so rendering and reseeding are offline and free.

    python scripts/case_corpus.py --env <file with AZURE_* settings> --limit-matters 40 [--workers 16]
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import legal_docs as L  # noqa: E402

CACHE = ROOT / "var" / "case_corpus"
DOCX = L.DOCX
XLSX = L.XLSX
PDF = "application/pdf"
SECTION_WORDS = 1400  # one model call drafts about this much


# ── what a matter file holds ─────────────────────────────────────────────────

@dataclass(frozen=True)
class DocPlan:
    key: str                 # stable id inside the matter (cache file name)
    title: str               # "{short}" is the matter's subject
    form: str                # agreement | pleading | witness | expert | memo | letter | minutes | note | order | notice | report | schedule | xlsx
    folder: int              # index into the archetype's folders
    words: int               # target length
    cls: str                 # document class (firm list)
    status: str              # Draft | Final | Executed | Filed | Received
    days_before: int         # how long before the matter's "today" it is dated
    brief: str               # what it is for, in a sentence or two
    author: str = "lead"     # lead | junior | client | other_side | tribunal | regulator | expert
    versions: int = 1        # 3 = draft, negotiated, final (one document with its history)
    pdf: bool = False        # the file is a PDF (documents that arrive from outside, signed and scanned)
    facts: tuple[str, ...] = ()  # pinned facts this document carries (keys of spec.params)


def _p(*a, **k) -> DocPlan:
    return DocPlan(*a, **k)


# Folders by index follow aster_rowe_content.ARCHETYPES[...]["folders"].
FILE_PLAN: dict[str, list[DocPlan]] = {
    "financing": [
        _p("engagement", "Engagement letter — {client_short}", "letter", 0, 1800, "Correspondence", "Final", 150, "Terms of engagement for the round: scope, team, fees, conflicts, limitation of liability.", versions=1),
        _p("termsheet", "Term sheet — {short}", "schedule", 1, 2600, "Contract", "Final", 130, "Non-binding term sheet: valuation, instrument, liquidation preference, anti-dilution, board, protective provisions, conditions.", author="lead"),
        _p("captable", "Capitalisation table — {short}", "xlsx", 1, 0, "Note", "Final", 40, "Pre- and post-money cap table by holder and class, option pool, fully diluted percentages."),
        _p("dd", "Legal due diligence report — {short}", "report", 3, 7500, "Opinion", "Final", 95, "Red-flag legal due diligence on the company: corporate, material contracts, IP, employment, litigation, regulatory, tax, data.", author="junior"),
        _p("ssa", "Share subscription agreement — {short}", "agreement", 2, 10500, "Contract", "Executed", 20, "The subscription: definitions, subscription and price, conditions, completion, warranties, indemnities and limits, covenants, termination, governing law and disputes, schedules.", versions=3, facts=("consideration", "clause_no")),
        _p("sha", "Shareholders' agreement — {short}", "agreement", 2, 9500, "Contract", "Executed", 20, "Governance after the round: board, reserved matters, information rights, pre-emption, transfer restrictions, drag and tag, exit, deadlock.", versions=3, facts=("governing_law",)),
        _p("disclosure", "Disclosure letter — {short}", "letter", 3, 4200, "Correspondence", "Executed", 22, "General and specific disclosures against the warranties, referenced to warranty numbers, with the data room index.", versions=2, facts=("clause_no",)),
        _p("indemnity", "Indemnity letter — {short}", "letter", 2, 2400, "Correspondence", "Executed", 21, "Specific indemnities for identified risks with the cap, basket, time limits and conduct of claims.", versions=3, facts=("indemnity_cap_pct",)),
        _p("timetable", "Completion timetable — {short}", "schedule", 6, 1700, "Note", "Final", 30, "Step plan from signing to completion: conditions, deliverables, responsibilities, dates.", facts=("closing_date",)),
        _p("board", "Board minutes — approval of {short}", "minutes", 5, 2200, "Internal", "Final", 24, "Board meeting approving the issue, the documents and the authorised signatories; declarations of interest."),
        _p("checklist", "Signing and closing checklist — {short}", "schedule", 6, 1800, "Note", "Final", 18, "Every closing deliverable, who provides it and its status."),
        _p("call", "Attendance note — negotiation call with {other_short}'s counsel", "note", 4, 1100, "Note", "Final", 45, "Call with the investor's counsel on the open points; positions and next steps.", author="junior"),
        _p("update", "Letter to client — status of {short}", "letter", 4, 1300, "Correspondence", "Final", 35, "Update to the client on the negotiated position and the steps to completion."),
        _p("counsel_markup", "{other_counsel_short} comments on the shareholders' agreement", "letter", 4, 1600, "Correspondence", "Received", 60, "The investor's counsel's covering letter with their issues list on our draft.", author="other_side", pdf=True),
    ],
    "fund_formation": [
        _p("engagement", "Engagement letter — {client_short}", "letter", 0, 1800, "Correspondence", "Final", 170, "Terms of engagement for the fund's formation and registration."),
        _p("structure", "Structuring memorandum — {short}", "memo", 1, 4200, "Opinion", "Final", 150, "Fund structure options under the SEBI (AIF) Regulations, tax, offshore feeder, recommendation."),
        _p("ppm", "Private placement memorandum — {short}", "report", 1, 9500, "Contract", "Final", 90, "Offering document: the fund, strategy, terms, fees, risk factors, conflicts, regulatory and tax, subscription process.", versions=3, facts=("fund_category",)),
        _p("lpa", "Limited partnership agreement — {short}", "agreement", 1, 10000, "Contract", "Executed", 60, "Indenture/contribution agreement: commitments, drawdowns, distributions waterfall, fees, key person, removal, term.", versions=3, facts=("target_size",)),
        _p("ima", "Investment management agreement — {short}", "agreement", 1, 7500, "Contract", "Executed", 60, "Appointment of the manager: duties, fees, delegation, conflicts, liability, termination.", versions=2, facts=("governing_law",)),
        _p("application", "Registration application — {short}", "report", 2, 3600, "Written submission", "Filed", 110, "Application to the regulator for registration with the required disclosures and annexures.", versions=2, facts=("regulator",)),
        _p("regulator_query", "{regulator} observations on the registration application", "notice", 2, 1500, "Correspondence", "Received", 80, "The regulator's observation letter on the application.", author="regulator", pdf=True),
        _p("reply", "Response to {regulator} observations — {short}", "letter", 2, 2600, "Written submission", "Filed", 72, "Point-by-point reply to the regulator's observations."),
        _p("side_letter", "Side letter — {anchor_investor}", "letter", 3, 2400, "Contract", "Executed", 50, "Anchor investor side letter: fee discount, co-investment, MFN, reporting, excuse rights.", versions=2),
        _p("mfn", "MFN election notice — {short}", "schedule", 3, 1500, "Note", "Final", 30, "Compendium of side letter terms offered under the MFN clause and elections."),
        _p("commitments", "Investor commitments register — {short}", "xlsx", 5, 0, "Note", "Final", 25, "Investors, commitment, drawdown percentages, KYC status, side letter, closing."),
        _p("closing", "First closing notice — {short}", "letter", 6, 1400, "Correspondence", "Final", 20, "Notice to investors of the first close, commitments and the first drawdown.", facts=("first_close",)),
        _p("ic_minutes", "Investment committee minutes — first meeting", "minutes", 6, 1800, "Internal", "Final", 15, "First meeting of the investment committee: constitution, policies, pipeline."),
        _p("call", "Attendance note — call with the sponsor on key person terms", "note", 4, 1000, "Note", "Final", 70, "Call with the sponsor on key person, removal and fee terms.", author="junior"),
    ],
    "commercial_arbitration": [
        _p("engagement", "Engagement letter — {client_short}", "letter", 0, 1800, "Correspondence", "Final", 260, "Terms of engagement for the arbitration."),
        _p("merits", "Advice on merits and quantum — {short}", "memo", 0, 4500, "Opinion", "Final", 240, "Merits, jurisdiction, limitation, quantum, costs and recommended strategy."),
        _p("notice", "Notice of arbitration — {short}", "pleading", 1, 3800, "Pleading", "Filed", 220, "Commencing the arbitration under the clause: parties, agreement, dispute, relief, tribunal constitution.", versions=2, facts=("seat",)),
        _p("response", "Response to the notice of arbitration", "pleading", 1, 3000, "Pleading", "Received", 190, "The respondent's response and jurisdictional objections.", author="other_side", pdf=True),
        _p("po1", "Procedural order no. 1", "order", 6, 2600, "Order / judgment", "Received", 160, "Procedural rules, timetable, document production, hearing arrangements.", author="tribunal", pdf=True, facts=("rules",)),
        _p("soc", "Statement of claim — {short}", "pleading", 2, 6500, "Pleading", "Filed", 130, "Full statement of the claim: facts, breaches, causation, loss, relief with the claimed sum.", versions=3, facts=("claim_amount",)),
        _p("ws1", "Witness statement of {witness1}", "witness", 3, 3800, "Evidence / exhibit", "Filed", 128, "The client's commercial witness on the contract, its performance and the breaches."),
        _p("ws2", "Witness statement of {witness2}", "witness", 3, 3200, "Evidence / exhibit", "Filed", 128, "The client's operational witness on the events and the loss."),
        _p("expert", "Quantum expert report — {short}", "expert", 3, 7500, "Opinion", "Filed", 125, "Independent expert on quantum: instructions, methodology, scenarios, conclusions.", author="expert", pdf=True, facts=("currency",)),
        _p("redfern", "Redfern schedule — document production requests", "schedule", 3, 2200, "Note", "Final", 100, "Document requests, objections and the tribunal's decisions in a Redfern schedule."),
        _p("po2", "Procedural order no. 2 — {short}", "order", 6, 1600, "Order / judgment", "Received", 70, "Hearing directions: dates, venue, time allocation, witnesses, transcripts.", author="tribunal", pdf=True, facts=("hearing_date",)),
        _p("skeleton", "Claimant's pre-hearing skeleton submissions", "pleading", 5, 5200, "Written submission", "Filed", 30, "Skeleton argument for the hearing on liability and quantum."),
        _p("tor", "Terms of reference — {short}", "order", 1, 2400, "Order / judgment", "Final", 150, "Terms of reference agreed with the tribunal: parties, claims, issues, applicable rules, procedure.", author="tribunal", facts=("rules",)),
        _p("letter_opp", "Letter to {other_counsel_short} — without prejudice offer", "letter", 4, 1300, "Correspondence", "Final", 60, "Without prejudice save as to costs settlement proposal."),
    ],
    "court_claim": [
        _p("engagement", "Engagement letter — {client_short}", "letter", 0, 1800, "Correspondence", "Final", 220, "Terms of engagement for the claim."),
        _p("lba", "Letter before action to {other_short}", "letter", 4, 2200, "Correspondence", "Final", 200, "Pre-action letter setting out the claim, the documents and the relief sought."),
        _p("lba_reply", "{other_counsel_short} response to letter before action", "letter", 4, 1800, "Correspondence", "Received", 185, "The defendant's lawyers' response denying liability.", author="other_side", pdf=True),
        _p("counsel", "Counsel's advice on merits — {short}", "memo", 0, 4500, "Opinion", "Final", 175, "Opinion on liability, limitation, causation, quantum and interim relief.", facts=("cause_of_action",)),
        _p("claimform", "Claim form — {short}", "pleading", 1, 1500, "Pleading", "Filed", 160, "The claim form with brief details of claim and value.", facts=("forum",)),
        _p("poc", "Particulars of claim — {short}", "pleading", 1, 5800, "Pleading", "Filed", 160, "Full particulars: parties, contract, terms, breaches, loss and damage, interest, prayer.", versions=3, facts=("claim_amount",)),
        _p("issue", "Notice of issue — {short}", "order", 6, 900, "Order / judgment", "Received", 158, "The court's notice of issue with the claim number and date.", author="tribunal", pdf=True, facts=("filing_date",)),
        _p("defence", "Defence — {short}", "pleading", 1, 4600, "Pleading", "Received", 130, "The defendant's defence and counterclaim.", author="other_side", pdf=True),
        _p("reply", "Reply and defence to counterclaim — {short}", "pleading", 1, 3500, "Pleading", "Filed", 110, "Our reply and defence to the counterclaim.", versions=2),
        _p("loss", "Schedule of loss — {short}", "xlsx", 2, 0, "Evidence / exhibit", "Filed", 105, "Heads of loss with amounts, interest and supporting documents.", facts=("currency",)),
        _p("ws1", "Witness statement of {witness1}", "witness", 2, 3800, "Evidence / exhibit", "Filed", 80, "The client's principal witness on the contract and the breach."),
        _p("app", "Application for interim relief — {short}", "pleading", 3, 3200, "Written submission", "Filed", 95, "Application notice and grounds for an interim injunction and security for costs."),
        _p("order", "Order on case management conference", "order", 6, 1500, "Order / judgment", "Received", 60, "Directions to trial: disclosure, witness statements, experts, trial window.", author="tribunal", pdf=True),
        _p("hearing", "Attendance note — case management conference", "note", 5, 1200, "Note", "Final", 60, "Note of the CMC: submissions, the judge's comments, directions given.", author="junior"),
    ],
    "regulatory_inquiry": [
        _p("engagement", "Engagement letter — {client_short}", "letter", 0, 1800, "Correspondence", "Final", 120, "Terms of engagement to respond to the regulator."),
        _p("notice", "Regulator's notice — {short}", "notice", 1, 2200, "Correspondence", "Received", 115, "The regulator's notice: powers relied on, matters under inquiry, information required, deadline.", author="regulator", pdf=True, facts=("reference_no",)),
        _p("scoping", "Scoping and strategy memorandum — {short}", "memo", 5, 4200, "Opinion", "Final", 110, "The regulator's powers, the exposure, privilege, the response plan and team."),
        _p("extension", "Extension request — {short}", "letter", 1, 1300, "Correspondence", "Filed", 105, "Request for more time with reasons and a revised production timetable.", facts=("response_deadline",)),
        _p("privilege", "Privilege protocol — {short}", "schedule", 5, 2200, "Internal", "Final", 100, "How privilege is claimed and protected during collection and production."),
        _p("analysis", "Exposure assessment — {short}", "memo", 3, 4800, "Opinion", "Final", 80, "Provisions engaged, facts found, penalties and settlement exposure, mitigation.", facts=("exposure",)),
        _p("response", "Response to information request — {short}", "report", 2, 8000, "Written submission", "Filed", 60, "Full written response to each item in the notice with annexures.", versions=3, facts=("regulator",)),
        _p("index", "Production index — {short}", "xlsx", 4, 0, "Note", "Final", 58, "Every produced document with Bates range, date, custodian, privilege status."),
        _p("board", "Board briefing note — {short}", "memo", 5, 2200, "Internal", "Final", 55, "Briefing to the board on the inquiry and recommended decisions."),
        _p("remediation", "Remediation plan — {short}", "report", 3, 3800, "Opinion", "Final", 40, "Control failures found and the remediation actions with owners and dates.", facts=("currency",)),
        _p("meeting", "Attendance note — meeting with {regulator} officials", "note", 5, 1200, "Note", "Final", 30, "Meeting with the regulator's case team: points raised, undertakings, next steps.", author="junior"),
        _p("followup", "{regulator} follow-up questions — {short}", "notice", 1, 1300, "Correspondence", "Received", 20, "The regulator's follow-up questions on the response.", author="regulator", pdf=True),
        _p("letter", "Letter to client — outcome and next steps", "letter", 6, 1200, "Correspondence", "Final", 10, "Advice to the client on where the inquiry stands."),
    ],
    "employment": [
        _p("engagement", "Engagement letter — {client_short}", "letter", 0, 1700, "Correspondence", "Final", 130, "Terms of engagement on the executive's exit."),
        _p("contract", "Contract of employment — {short}", "agreement", 1, 6500, "Contract", "Executed", 1500, "The executive's service agreement: role, pay, bonus, equity, notice, garden leave, restrictive covenants, IP, confidentiality.", author="client", pdf=True, facts=("employee_role",)),
        _p("advice", "Advice on termination options — {short}", "memo", 2, 4200, "Opinion", "Final", 120, "Options: notice, PILON, summary dismissal, settlement; risks of claims; restrictive covenants."),
        _p("grievance", "Grievance letter from {employee}", "letter", 1, 1800, "Correspondence", "Received", 110, "The executive's formal grievance.", author="other_side", pdf=True),
        _p("investigation", "Grievance investigation report — {short}", "report", 1, 4200, "Opinion", "Final", 95, "Independent investigation of the grievance: interviews, findings, conclusions.", author="junior"),
        _p("termination", "Termination letter — {short}", "letter", 3, 1500, "Correspondence", "Final", 80, "Notice of termination with the notice period and garden leave terms.", facts=("notice_months",)),
        _p("calc", "Settlement calculation — {short}", "xlsx", 4, 0, "Note", "Final", 60, "Notice pay, bonus, equity, holiday, tax, the offer range.", facts=("currency",)),
        _p("settlement", "Settlement agreement — {short}", "agreement", 4, 6000, "Contract", "Executed", 25, "Settlement terms: payments, tax, waiver of claims, covenants, references, adviser's certificate.", versions=3, facts=("settlement_band",)),
        _p("et1", "Claim to the tribunal by {employee}", "pleading", 5, 3000, "Pleading", "Received", 70, "The executive's claim form and grounds.", author="other_side", pdf=True),
        _p("et3", "Response to tribunal claim — {short}", "pleading", 5, 3800, "Pleading", "Filed", 50, "The employer's grounds of resistance.", versions=2, facts=("forum",)),
        _p("wp", "Without prejudice letter to {employee}'s solicitors", "letter", 3, 1300, "Correspondence", "Final", 45, "Protected settlement proposal."),
        _p("call", "Attendance note — call with the HR director", "note", 2, 1000, "Note", "Final", 115, "Call with HR on the background and the documents.", author="junior"),
    ],
    "acquisition": [
        _p("engagement", "Engagement letter — {client_short}", "letter", 0, 1800, "Correspondence", "Final", 180, "Terms of engagement for the acquisition."),
        _p("loi", "Letter of intent — {short}", "letter", 0, 2200, "Contract", "Executed", 165, "Non-binding offer: price, structure, exclusivity, diligence, timetable."),
        _p("dd", "Legal due diligence report — {short}", "report", 1, 9000, "Opinion", "Final", 110, "Red-flag report on the target: corporate, contracts, change of control, IP, employment, real estate, litigation, regulatory, tax.", author="junior"),
        _p("spa", "Share purchase agreement — {short}", "agreement", 2, 11000, "Contract", "Executed", 20, "The sale: definitions, sale and purchase, consideration and adjustment, conditions, pre-completion conduct, completion, warranties, limitations, restrictive covenants, governing law.", versions=3, facts=("consideration",)),
        _p("taxdeed", "Tax deed — {short}", "agreement", 2, 5500, "Contract", "Executed", 20, "Tax covenant: covenant, exclusions, limitations, conduct of claims, gross-up.", versions=2, facts=("indemnity_cap_pct",)),
        _p("earnout", "Earn-out schedule — {short}", "schedule", 2, 2600, "Contract", "Executed", 20, "Earn-out targets, accounting principles, statements, disputes, protections.", facts=("earnout",)),
        _p("tsa", "Transitional services agreement — {short}", "agreement", 2, 6000, "Contract", "Executed", 20, "Services the seller provides after completion, service levels, charges, term.", facts=("governing_law",)),
        _p("disclosure", "Disclosure letter — {short}", "letter", 3, 4500, "Correspondence", "Executed", 22, "Disclosures against the warranties."),
        _p("timetable", "Completion timetable — {short}", "schedule", 6, 1600, "Note", "Final", 30, "Steps, conditions and deliverables to completion.", facts=("closing_date",)),
        _p("financing", "Facility agreement term sheet — acquisition financing", "schedule", 5, 2400, "Contract", "Final", 70, "Acquisition finance terms: facilities, margin, covenants, security."),
        _p("board", "Board minutes — approval of {short}", "minutes", 6, 2000, "Internal", "Final", 24, "Buyer board approving the acquisition and financing."),
        _p("wi", "W&I insurance policy summary — {short}", "memo", 3, 2000, "Opinion", "Final", 40, "Cover, retention, exclusions and the claims process under the W&I policy."),
        _p("sellers_counsel", "{other_counsel_short} markup letter on the SPA", "letter", 4, 1600, "Correspondence", "Received", 60, "The seller's counsel's covering letter and issues list on our SPA draft.", author="other_side", pdf=True),
        _p("call", "Attendance note — all-parties call on the price mechanism", "note", 4, 1100, "Note", "Final", 50, "Negotiation of locked box vs completion accounts and leakage.", author="junior"),
    ],
    "joint_venture": [
        _p("engagement", "Engagement letter — {client_short}", "letter", 0, 1700, "Correspondence", "Final", 170, "Terms of engagement for the joint venture."),
        _p("termsheet", "Joint venture term sheet — {short}", "schedule", 1, 2600, "Contract", "Final", 150, "Heads of terms: purpose, contributions, shareholding, governance, funding, exit."),
        _p("jva", "Joint venture agreement — {short}", "agreement", 2, 10500, "Contract", "Executed", 25, "The JV: business, contributions, shareholding, board, reserved matters, funding, transfers, deadlock, termination.", versions=3, facts=("jv_share_pct",)),
        _p("sha", "Shareholders' agreement — {short}", "agreement", 2, 8000, "Contract", "Executed", 25, "Rights between the shareholders of the JV company.", versions=2, facts=("governing_law",)),
        _p("funding", "Funding agreement — {short}", "agreement", 3, 5500, "Contract", "Executed", 25, "Capital commitments, calls, default remedies.", facts=("capital_commit",)),
        _p("deadlock", "Deadlock resolution protocol — {short}", "schedule", 3, 2200, "Contract", "Executed", 25, "Escalation, mediation, arbitration and buy-sell mechanics.", facts=("deadlock_forum",)),
        _p("plan", "Business plan — {short}", "report", 3, 4500, "Note", "Final", 60, "The JV's business plan: market, operations, budget, KPIs.", author="client", facts=("currency",)),
        _p("budget", "Three-year budget — {short}", "xlsx", 3, 0, "Note", "Final", 60, "Revenue, costs, capex and funding by quarter."),
        _p("competition", "Merger control analysis — {short}", "memo", 5, 3800, "Opinion", "Final", 90, "Whether notification is required and the substantive analysis."),
        _p("cci", "Competition filing — {short}", "report", 5, 3500, "Written submission", "Filed", 75, "Notification form summary to the competition authority."),
        _p("board", "Board minutes — first meeting of the JV company", "minutes", 6, 1800, "Internal", "Final", 15, "First board meeting: appointments, policies, bank accounts, business plan."),
        _p("call", "Attendance note — deadlock mechanics negotiation", "note", 4, 1000, "Note", "Final", 80, "Negotiation of the deadlock and exit provisions.", author="junior"),
        _p("partner_counsel", "{other_counsel_short} issues list on the JV agreement", "letter", 4, 1500, "Correspondence", "Received", 70, "The JV partner's counsel's issues list.", author="other_side", pdf=True),
    ],
    "sanctions_advice": [
        _p("engagement", "Engagement letter — {client_short}", "letter", 0, 1700, "Correspondence", "Final", 90, "Terms of engagement for the sanctions advice."),
        _p("screening", "Transaction screening report — {short}", "report", 1, 4200, "Opinion", "Final", 80, "Screening of the parties, owners, vessels and banks against the lists, with results.", facts=("currency",)),
        _p("hits", "Screening results — counterparties and ownership", "xlsx", 1, 0, "Note", "Final", 80, "Entities screened, lists checked, match score, ownership percentage, conclusion."),
        _p("opinion", "Sanctions opinion — {short}", "memo", 2, 6000, "Opinion", "Final", 40, "Formal opinion: facts, regimes, jurisdictional nexus, prohibitions, ownership and control, licensing, conclusions.", versions=3, facts=("regime", "opinion_date")),
        _p("exposure", "Exposure memorandum — {short}", "memo", 2, 3800, "Opinion", "Final", 55, "Exposure of the client and its banks; penalties; mitigations.", facts=("exposure",)),
        _p("licence", "Licence application — {short}", "report", 3, 3800, "Written submission", "Filed", 30, "Application to the authority for a licence with grounds and supporting facts.", facts=("licence_needed",)),
        _p("authority", "{regulator} acknowledgement and questions", "notice", 3, 1200, "Correspondence", "Received", 20, "The authority's acknowledgement and further questions.", author="regulator", pdf=True),
        _p("briefing", "Board briefing note — {short}", "memo", 5, 2200, "Internal", "Final", 35, "Briefing for the board on the risk, the date of our formal opinion and the decision required.", facts=("opinion_date",)),
        _p("bank", "Letter to the paying bank — sanctions comfort", "letter", 4, 1500, "Correspondence", "Final", 25, "Comfort letter to the bank on the screening and the licence position."),
        _p("call", "Attendance note — call with the client's compliance team", "note", 4, 1000, "Note", "Final", 85, "Background, documents needed, urgency.", author="junior"),
        _p("policy", "Sanctions compliance policy — review and redline", "report", 6, 4500, "Opinion", "Final", 15, "Review of the client's sanctions policy with recommended changes."),
    ],
    "insolvency": [
        _p("engagement", "Engagement letter — {client_short}", "letter", 0, 1700, "Correspondence", "Final", 200, "Terms of engagement for the recovery and insolvency proceedings."),
        _p("demand", "Statutory demand — {short}", "notice", 1, 1800, "Pleading", "Filed", 180, "Demand for the debt with its particulars and the consequences of non-payment.", facts=("claim_amount",)),
        _p("advice", "Advice on insolvency options — {short}", "memo", 0, 4200, "Opinion", "Final", 185, "Options: demand, petition, administration, scheme; ranking; set-off; recovery prospects."),
        _p("petition", "Winding-up petition — {short}", "pleading", 4, 3800, "Pleading", "Filed", 150, "Petition: the company, the debt, insolvency, relief.", versions=2, facts=("forum",)),
        _p("affidavit", "Witness statement in support of petition — {short}", "witness", 0, 3200, "Evidence / exhibit", "Filed", 150, "Evidence of the debt and the company's inability to pay.", facts=("petition_date",)),
        _p("proof", "Proof of debt — {short}", "schedule", 2, 1500, "Pleading", "Filed", 100, "Proof of debt with the account and supporting documents.", facts=("currency",)),
        _p("creditors", "Schedule of creditors — {short}", "xlsx", 2, 0, "Note", "Final", 95, "Creditors, class, amount, security, voting value."),
        _p("plan", "Restructuring plan — {short}", "report", 5, 7000, "Contract", "Final", 60, "Plan: classes, compromise, comparator, cross-class cram down, implementation.", versions=2, facts=("moratorium",)),
        _p("response", "Company's evidence in opposition — {short}", "pleading", 4, 3200, "Pleading", "Received", 120, "The company's evidence disputing the debt.", author="other_side", pdf=True),
        _p("order", "Order on the petition — {short}", "order", 6, 1400, "Order / judgment", "Received", 40, "The court's order with directions.", author="tribunal", pdf=True),
        _p("hearing", "Attendance note — hearing of the petition", "note", 4, 1100, "Note", "Final", 40, "Note of the hearing.", author="junior"),
        _p("creditors_letter", "Letter to the creditors' committee — plan update", "letter", 3, 1300, "Correspondence", "Final", 30, "Update to the committee on the plan and the vote."),
    ],
    "ip_licence": [
        _p("engagement", "Engagement letter — {client_short}", "letter", 0, 1700, "Correspondence", "Final", 160, "Terms of engagement for the licence."),
        _p("dd", "IP due diligence report — {short}", "report", 1, 6000, "Opinion", "Final", 130, "Ownership, registrations, chain of title, encumbrances, open source, infringement risks.", author="junior"),
        _p("register", "IP schedule — registered rights", "xlsx", 3, 0, "Note", "Final", 125, "Patents, marks and software: number, jurisdiction, owner, status, renewal date."),
        _p("termsheet", "Licence term sheet — {short}", "schedule", 2, 2200, "Contract", "Final", 110, "Key commercial terms of the licence.", facts=("term_years",)),
        _p("licence", "Licence agreement — {short}", "agreement", 2, 10000, "Contract", "Executed", 25, "Grant, field and territory, exclusivity, royalties and reports, audit, improvements, IP enforcement, warranties, liability, term and termination.", versions=3, facts=("royalty_pct",)),
        _p("territory", "Territory schedule — {short}", "schedule", 3, 1400, "Contract", "Executed", 25, "Territories, exclusivity by country and conditions.", facts=("territory",)),
        _p("tta", "Technology transfer agreement — {short}", "agreement", 2, 6500, "Contract", "Executed", 25, "Transfer of know-how, training, support and confidentiality.", versions=2, facts=("governing_law",)),
        _p("fou", "Field-of-use side letter — {short}", "letter", 2, 1500, "Contract", "Executed", 24, "Clarification of the licensed field of use.", facts=("field_of_use",)),
        _p("royalty", "Royalty model — {short}", "xlsx", 3, 0, "Note", "Final", 60, "Projected net sales, royalty rate, minimums, by year."),
        _p("filing", "Recordal of licence — application", "report", 5, 1800, "Written submission", "Filed", 15, "Application to record the licence with the IP office."),
        _p("call", "Attendance note — negotiation of audit rights", "note", 4, 1000, "Note", "Final", 70, "Negotiation of royalty reports and audit.", author="junior"),
        _p("licensee_counsel", "{other_counsel_short} comments on the licence agreement", "letter", 4, 1500, "Correspondence", "Received", 60, "Licensee's counsel's issues list.", author="other_side", pdf=True),
    ],
    "internal_investigation": [
        _p("engagement", "Investigation engagement letter — {short}", "letter", 0, 1900, "Correspondence", "Final", 140, "Engagement by the audit committee: independence, scope, privilege, reporting.", facts=("scope_start",)),
        _p("scoping", "Scoping memorandum — {short}", "memo", 1, 4200, "Opinion", "Final", 135, "The allegation, scope, custodians, data sources, workplan, risks.", facts=("allegation",)),
        _p("privilege", "Privilege protocol — {short}", "schedule", 0, 2200, "Internal", "Final", 133, "Privilege, Upjohn warnings, handling of interview notes.", facts=("privilege_holder",)),
        _p("hold", "Document preservation notice — {short}", "letter", 3, 1300, "Correspondence", "Final", 132, "Legal hold to custodians."),
        _p("interviews", "Interview log — {short}", "xlsx", 2, 0, "Note", "Final", 60, "Interviews: date, interviewee, role, interviewers, topics, follow-up.", facts=("interview_count",)),
        _p("int1", "Interview memorandum — {witness1}", "note", 2, 2600, "Note", "Final", 90, "Memorandum of interview with the first key witness, with Upjohn warning given.", author="junior"),
        _p("int2", "Interview memorandum — {witness2}", "note", 2, 2400, "Note", "Final", 80, "Memorandum of interview with the second key witness.", author="junior"),
        _p("review", "Document review findings — {short}", "memo", 3, 4200, "Opinion", "Final", 55, "Key documents found, timeline, hot documents and what they show."),
        _p("chronology", "Chronology of key events — {short}", "schedule", 3, 2400, "Note", "Final", 50, "Dated chronology with document references."),
        _p("interim", "Interim report to the audit committee", "report", 6, 3800, "Opinion", "Final", 40, "Interim findings and recommendations."),
        _p("report", "Report to the audit committee — {short}", "report", 6, 9000, "Opinion", "Final", 10, "Final report: mandate, methodology, findings, conclusions, recommendations, appendices.", versions=3, facts=("status_note",)),
        _p("remediation", "Remediation plan — {short}", "schedule", 5, 2200, "Opinion", "Final", 8, "Remedial actions with owners and dates."),
    ],
}

# Facts that FACT_DOCUMENTS (the evaluation) names but the plan files under another document of the same kind.
_LABEL = {"clause_no": "the warranty clause number for the financial statements warranty",
          "indemnity_cap_pct": "the indemnity cap (as a percentage of the consideration)",
          "jv_share_pct": "the client's shareholding in the joint venture"}


def fact_label(key: str) -> str:
    return _LABEL.get(key, key.replace("_", " "))


# ── the model ────────────────────────────────────────────────────────────────

_USAGE = {"calls": 0, "prompt": 0, "completion": 0}
_LOCK = threading.Lock()


def _llm(system: str, user: str, *, max_tokens: int = 4000, json_mode: bool = False, temperature: float = 0.55) -> str:
    from app.llm.azure_openai_client import chat_complete

    for attempt in range(8):
        try:
            r = chat_complete([{"role": "system", "content": system}, {"role": "user", "content": user}],
                              max_tokens=max_tokens, temperature=temperature, json_mode=json_mode, timeout=420)
            with _LOCK:
                _USAGE["calls"] += 1
                _USAGE["prompt"] += int(r["usage"].get("prompt_tokens") or 0)
                _USAGE["completion"] += int(r["usage"].get("completion_tokens") or 0)
            text = r["content"].strip()
            if r.get("finish_reason") == "length" and not json_mode and "\n" in text:
                text = text.rsplit("\n", 1)[0]  # cut at the allowance: drop the unfinished last line
            if json_mode:
                text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
                json.loads(text)
            return text
        except Exception as exc:  # rate limits, timeouts, a malformed JSON answer: wait and try again
            if attempt == 7:
                raise
            limited = "429" in str(exc)
            time.sleep((20 if limited else 5) * (attempt + 1))
    raise RuntimeError("unreachable")


SYSTEM = ("You are a senior partner at Aster Rowe Legal LLP, a leading Indian and Singapore law firm with a London office. "
          "You draft documents exactly as they appear in a real matter file: precise, complete, specific to these parties "
          "and facts, with real-sounding clause content, numbers, dates and names drawn from the case file. Never use "
          "placeholders such as [Name] or [date], never explain what you are doing, never add commentary or markdown "
          "headings other than the line conventions you are given. Every document must be internally consistent with the "
          "case file. Every person is fictional: never name a real judge, arbitrator, regulator's official, politician, "
          "executive or other real person.")


# ── 1. the case file ─────────────────────────────────────────────────────────

def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:70]


def matter_dir(spec) -> Path:
    return CACHE / _slug(spec.title)


def matter_today(spec) -> date:
    back = {"Closed": 200, "Archived": 900, "On hold": 60}.get(spec.stage, 0)
    return date(2026, 10, 30) - timedelta(days=back)


def relevant_params(spec) -> dict:
    from aster_rowe_content import ARCHETYPES

    keys = list(ARCHETYPES[spec.archetype]["fact_keys"]) + ["counterparty", "governing_law", "currency"]
    keys += [k for k in ("forum", "seat", "rules", "regulator") if k in spec.params and spec.params[k]]
    return {k: spec.params[k] for k in dict.fromkeys(keys) if k in spec.params}


def case_file(spec) -> dict:
    path = matter_dir(spec) / "case_file.json"
    if path.exists():
        return json.loads(path.read_text())
    from aster_rowe_content import CLIENTS, PEOPLE

    names = {p[0]: p[1] for p in PEOPLE}
    client_row = next((c for c in CLIENTS if c[0] == spec.client), None)
    today = matter_today(spec)
    pinned = relevant_params(spec)
    draft_diff = {k: spec.draft_params[k] for k in pinned if spec.draft_params.get(k) != spec.params.get(k)}
    prompt = f"""Create the case file for this matter of Aster Rowe Legal LLP. Today's date for the matter is {today.isoformat()}.

Matter: {spec.title}
Kind of work: {spec.archetype.replace('_', ' ')} ({spec.practice})
Our client: {spec.client} ({client_row[1] if client_row else ''}, based in {client_row[2] if client_row else ''})
Other side: {spec.params.get('counterparty')}
Our partner: {names.get(spec.lead, spec.lead)}; team: {', '.join(names.get(t, t) for t in spec.team)}
Issues: {'; '.join(spec.issues)}
Facts fixed for this matter (use these values exactly, character for character, wherever they are relevant):
{json.dumps(pinned, indent=1)}
{('Earlier draft positions that changed during negotiation (the final value above prevails): ' + json.dumps(draft_diff)) if draft_diff else ''}

Return JSON with these keys:
"client": {{"legal_name", "short_name", "registration", "registered_office", "signatory", "signatory_title", "in_house_counsel", "in_house_counsel_title"}},
"other_side": {{"legal_name", "short_name", "registration", "registered_office", "signatory", "signatory_title"}},
"other_counsel": {{"firm", "short_name", "partner", "associate", "address"}},
"other_parties": [{{"name", "role"}}] (0-4 others: banks, guarantors, target company, anchor investor, auditors, regulator case officer, etc.),
"witnesses": [{{"name", "role", "employer", "side"}}] (3-4 people; for an investigation, the interviewees),
"experts": [{{"name", "discipline", "firm"}}] (1-2 where the matter would have them),
"decision_maker": the judge, tribunal members, or regulator case officer by name and title (or "" for a transaction),
"employee": for employment matters the executive's full name, else "",
"anchor_investor": for fund matters the anchor investor's name, else "",
"background": 5-7 paragraphs telling the matter's story in detail: how the relationship began, the commercial context, what happened, the money involved, where things stand today,
"chronology": 18-24 entries {{"date": "YYYY-MM-DD", "event"}} ending before {today.isoformat()}, consistent with the background,
"key_figures": 8-12 entries {{"label", "value"}} (prices, sums, percentages, share numbers, interest rates, losses),
"positions": {{"client": "our client's position in 2-3 sentences", "other_side": "the other side's position in 2-3 sentences"}},
"issues": 5-7 specific legal issues for this matter,
"documents_referred": 10-15 earlier documents in the story (contracts, emails, board papers) with dates, to be cited.

Use realistic Indian, Singaporean, British and international names and companies; nothing generic."""
    data = json.loads(_llm(SYSTEM, prompt, max_tokens=7000, json_mode=True, temperature=0.7))
    data["pinned"] = pinned
    data["draft_positions"] = draft_diff
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    return data


# ── 2. drafting ──────────────────────────────────────────────────────────────

FORMS = {
    "agreement": "a full commercial agreement. Sections are its clauses (definitions and interpretation first), then its schedules",
    "pleading": "a formal pleading or submission filed with the court or tribunal, in numbered paragraphs",
    "witness": "a witness statement in the first person, in numbered paragraphs, referring to exhibits by number",
    "expert": "an independent expert report with an executive summary, instructions, methodology, analysis, tables of figures and conclusions",
    "memo": "a privileged legal advice memorandum with an executive summary, background, analysis by issue and recommendations",
    "letter": "a formal letter on letterhead in continuous prose paragraphs, with headed sections where a long letter needs them",
    "minutes": "minutes of a meeting with numbered minutes, resolutions in full and actions",
    "note": "an attendance note or interview memorandum recording who said what, in numbered paragraphs",
    "order": "an order or procedural direction issued by a court or tribunal, in numbered paragraphs",
    "notice": "a formal notice or letter issued by an authority or a party, in numbered paragraphs",
    "report": "a formal report or submission with numbered sections, findings and annexures described",
    "schedule": "a schedule-style document that is mostly tables with short explanatory paragraphs",
    "xlsx": "a working spreadsheet kept on the matter file",
}

_BODY_ONLY = {
    "letter": "Start with the first sentence of the letter's text and stop at its last paragraph. Do NOT write the letterhead, "
              "any address, date, reference, subject line, 'Dear …', 'Yours …', a signature or a name block: they are added.",
    "notice": "Start with the first sentence of the notice's text. Do NOT write the issuer's letterhead, addresses, date, "
              "reference, subject line, salutation, sign-off or signature: they are added.",
    "default": "Start with the first heading or paragraph of the content. Do NOT write a title block, addresses, a memo header, "
               "a salutation, a sign-off or a signature block: they are added.",
}

MARKUP = """Write using ONLY these line conventions, one element per line:
## Heading            a section heading (no number; numbering is added)
- text                a numbered paragraph or clause in the running sequence (pleadings, statements, notes, minutes, orders)
1.1 text              a numbered clause inside the current section (agreements, memos, reports); 1.1.1 for a sub-clause
(a) text              a lettered sub-paragraph; (i) text for a romanised one
| cell | cell |       a table row; the first row of a table is its header row
plain text            an ordinary paragraph
Use **bold** for a defined term where it is defined, *italic* for case names. No other markdown, no comments, no placeholders."""


def _who(spec, cf: dict, plan: DocPlan) -> str:
    from aster_rowe_content import PEOPLE

    names = {p[0]: p[1] for p in PEOPLE}
    return {"lead": names.get(spec.lead, spec.lead), "junior": names.get(spec.team[0], spec.team[0]) if spec.team else names.get(spec.lead),
            "client": cf["client"]["legal_name"], "other_side": cf["other_counsel"]["firm"],
            "tribunal": cf.get("decision_maker") or "the court", "regulator": spec.params.get("regulator", "the regulator"),
            "expert": (cf.get("experts") or [{"name": "the expert"}])[0]["name"]}[plan.author]


def title_for(spec, cf: dict, plan: DocPlan) -> str:
    from aster_rowe_docs import _short

    w = cf.get("witnesses") or [{"name": "the first witness"}, {"name": "the second witness"}]
    e = cf.get("experts") or [{"name": "the expert"}]
    return plan.title.format(
        short=_short(spec.title), client_short=cf["client"].get("short_name") or L._short_name(spec.client),
        other_short=cf["other_side"].get("short_name") or L._short_name(spec.params.get("counterparty")),
        other_counsel_short=cf["other_counsel"].get("short_name") or cf["other_counsel"]["firm"],
        witness1=w[0]["name"], witness2=w[min(1, len(w) - 1)]["name"], expert1=e[0]["name"],
        regulator=spec.params.get("regulator", "Regulator"), employee=cf.get("employee") or "the executive",
        anchor_investor=cf.get("anchor_investor") or "the anchor investor")


def _brief(spec, cf: dict, plan: DocPlan, title: str, *, draft: bool = False) -> str:
    when = matter_today(spec) - timedelta(days=plan.days_before)
    facts = {k: (spec.draft_params.get(k) if draft else spec.params.get(k)) for k in plan.facts}
    must = "".join(f"\n- It must state {fact_label(k)} as exactly: {v}" for k, v in facts.items())
    return f"""Document: {title}
Kind: {FORMS[plan.form]}
Dated: {when.isoformat()}. Author: {_who(spec, cf, plan)}. Status: {'draft for negotiation' if draft else plan.status}.
Purpose: {plan.brief}{must}

CASE FILE (the only source of facts; stay consistent with it):
{json.dumps({k: v for k, v in cf.items() if k not in ('draft_positions',)}, ensure_ascii=False)}"""


def outline(spec, cf: dict, plan: DocPlan, title: str) -> list[dict]:
    n = max(2, round(plan.words / SECTION_WORDS))
    prompt = f"""{_brief(spec, cf, plan, title)}

Plan this document's sections. Return JSON {{"sections": [{{"heading", "brief", "words"}}]}} with {n} to {n + 2} sections in
order, each with a 2-4 sentence brief of exactly what it covers (names, figures, dates from the case file) and its share of
about {plan.words} words in total. Do not include the title block, parties block or signature block; those are added."""
    data = json.loads(_llm(SYSTEM, prompt, max_tokens=1600, json_mode=True, temperature=0.4))
    raw = data.get("sections") or next((v for v in data.values() if isinstance(v, list)), [])
    sections = []
    for i, sec in enumerate(raw):  # the model sometimes says "title" or "name" for "heading"
        sec = sec if isinstance(sec, dict) else {"heading": str(sec)}
        heading = sec.get("heading") or sec.get("title") or sec.get("name") or f"Part {i + 1}"
        sections.append({"heading": heading, "brief": sec.get("brief") or sec.get("description") or heading,
                         "words": int(sec.get("words") or SECTION_WORDS)})
    if not sections:
        raise ValueError("the outline had no sections")
    return sections


def draft_section(spec, cf: dict, plan: DocPlan, title: str, sections: list[dict], i: int) -> str:
    s = sections[i]
    numbering = ("Number clauses " + f"{i + 1}.1, {i + 1}.2 …" if plan.form in ("agreement", "memo", "report", "expert")
                 else "Use '- ' for each numbered paragraph.")
    prompt = f"""{_brief(spec, cf, plan, title)}

The whole document's sections: {json.dumps([x['heading'] for x in sections], ensure_ascii=False)}
Write section {i + 1}, "{s['heading']}": {s['brief']}
Length: about {s.get('words') or SECTION_WORDS} words. Start with the line "## {s['heading']}". {numbering}
{_BODY_ONLY.get(plan.form, _BODY_ONLY['default'])}
{MARKUP}"""
    return _llm(SYSTEM, prompt, max_tokens=min(6000, int((s.get("words") or SECTION_WORDS) * 1.75) + 400))


def draft_short(spec, cf: dict, plan: DocPlan, title: str) -> str:
    prompt = f"""{_brief(spec, cf, plan, title)}

Write the body of this document, about {plan.words} words. {_BODY_ONLY.get(plan.form, _BODY_ONLY['default'])}
{MARKUP}"""
    return _llm(SYSTEM, prompt, max_tokens=int(plan.words * 1.75) + 500)


def earlier_drafts(spec, cf: dict, plan: DocPlan, title: str, body: str) -> list[dict]:
    """What changed in negotiation: clause-level replacements that turn the final text back into its first draft."""
    clauses = [ln for ln in body.splitlines() if re.match(r"^(\d+\.\d+(\.\d+)?|- )\s", ln)]
    sample = "\n".join(clauses[:: max(1, len(clauses) // 60)][:60])
    draft_facts = {k: spec.draft_params[k] for k in plan.facts if spec.draft_params.get(k) != spec.params.get(k)}
    prompt = f"""This is the final text of "{title}" ({plan.status}). Show how it was negotiated. Pick 6-9 of the clauses below that a
real negotiation would have changed (price mechanics, caps, conditions, dates, covenants, wording) and give, for each, the
text it had in the FIRST draft. {('In the first draft ' + '; '.join(f"{fact_label(k)} was {v}" for k, v in draft_facts.items()) + ' — include that change.') if draft_facts else ''}
Return JSON {{"changes": [{{"final": exact final line copied from below, "first_draft": the first-draft line, "round": 1 or 2}}]}};
round 2 changes were agreed in the second turn of drafts, round 1 in the last.

Clauses:
{sample}"""
    try:
        return json.loads(_llm(SYSTEM, prompt, max_tokens=3200, json_mode=True, temperature=0.5)).get("changes") or []
    except Exception:
        return []


def xlsx_data(spec, cf: dict, plan: DocPlan, title: str) -> dict:
    prompt = f"""{_brief(spec, cf, plan, title)}

Produce this spreadsheet. Return JSON {{"sheets": [{{"name", "columns": [...], "rows": [[...]], "totals": [indexes of numeric columns to total], "notes": "one line"}}]}}
with 1-3 sheets, 15-45 rows on the main sheet, real values (numbers as numbers, dates as YYYY-MM-DD), consistent with the
case file and any fixed facts."""
    return json.loads(_llm(SYSTEM, prompt, max_tokens=5000, json_mode=True, temperature=0.4))


def draft_document(spec, cf: dict, plan: DocPlan) -> dict:
    path = matter_dir(spec) / f"{plan.key}.json"
    if path.exists():
        return json.loads(path.read_text())
    title = title_for(spec, cf, plan)
    out: dict = {"title": title, "key": plan.key}
    if plan.form == "xlsx":
        out["xlsx"] = xlsx_data(spec, cf, plan, title)
    else:
        if plan.words <= 1900:
            out["body"] = draft_short(spec, cf, plan, title)
        else:
            sections = outline(spec, cf, plan, title)
            with ThreadPoolExecutor(max_workers=6) as pool:
                parts = list(pool.map(lambda i: draft_section(spec, cf, plan, title, sections, i), range(len(sections))))
            out["body"] = "\n".join(parts)
        if plan.versions > 1:
            out["changes"] = earlier_drafts(spec, cf, plan, title, out["body"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    return out


DISPUTES = {"commercial_arbitration", "court_claim", "insolvency", "employment", "regulatory_inquiry", "internal_investigation"}


def extras(spec, cf: dict) -> dict:
    """What else a live matter has besides its documents: dates coming up in the diary, the arguments run (disputes),
    recent developments for the matter's news, and work an AI agent would propose for a lawyer to approve."""
    path = matter_dir(spec) / "extras.json"
    if path.exists():
        return json.loads(path.read_text())
    today = matter_today(spec)
    titles = [title_for(spec, cf, p) for p in FILE_PLAN[spec.archetype]]
    dispute = spec.archetype in DISPUTES
    prompt = f"""Today is {today.isoformat()}. From the case file and the matter's documents, return JSON with:
"upcoming": 4-6 dated items between {(today + timedelta(days=3)).isoformat()} and {(today + timedelta(days=75)).isoformat()} that would be in
  the firm diary: {{"type": "hearing" | "deadline" | "meeting" | "closing", "title", "date": "YYYY-MM-DD", "time": "HH:MM" or "",
  "where": court, tribunal, office or video link, "notes": one or two sentences, "owner": "lead" or "junior"}};
"arguments": {('3-4 arguments run in this matter: {"issue", "position": "Claimant" | "Respondent" | "Applicant" | "Client" (max 30 chars), "argument": 250-400 words, the reasoning with authorities and facts, "outcome": "Pending" or a short result, "supporting_titles": 1-3 titles from the list below}' if dispute else '[] (a transaction or advisory matter)')};
"developments": 3 recent developments (dated in the last 10 days before today) for the matter's chronology: {{"title", "date", "detail": 2-3 sentences}};
"agent_notes": 2 notes an AI drafting agent would propose to the team after reading the latest documents: {{"summary": one line, "text": 120-220 words, specific, citing documents by title}};
"agent_deadline": one deadline an AI docketing agent would compute from the documents: {{"title", "due_date": "YYYY-MM-DD" after today,
  "kind": "filing" | "hearing" | "limitation" | "compliance" | "other", "court": "", "notes", "trigger_event", "trigger_date": "YYYY-MM-DD" before today,
  "rule": the rule or clause relied on, "calculation": how the date was computed}}.

Document titles on file: {json.dumps(titles, ensure_ascii=False)}

{_brief(spec, cf, FILE_PLAN[spec.archetype][0], spec.title)}"""
    data = json.loads(_llm(SYSTEM, prompt, max_tokens=6000, json_mode=True, temperature=0.5))
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    return data


# Fictional replacements come from these lists, not from the model (which tends to suggest other real people).
_FAMILY = {"indian": ("Bhandarkar", "Chitnavis", "Dharwadker", "Gadkari", "Kesavamurthy", "Mahajani", "Palshikar", "Ranadive", "Sathaye", "Velankar"),
           "western": ("Ashcombe", "Brightwater", "Calloway-Reid", "Draycott", "Everleigh", "Fairbourne", "Hollingsworth", "Penhallow", "Quarrington", "Wexcombe")}


_INDIAN_SURNAMES = {"sen", "rao", "shah", "iyer", "nair", "gupta", "singh", "das", "bose", "roy", "jain", "mehta", "patel",
                    "reddy", "menon", "pillai", "kumar", "sharma", "verma", "khan", "kapoor", "malhotra", "chopra", "joshi",
                    "desai", "kulkarni", "banerjee", "chatterjee", "mukherjee", "ghosh", "sinha", "mishra", "pandey", "agarwal"}


_TITLES = {"lord", "lady", "sir", "dame", "justice", "judge", "dr", "dr.", "prof", "prof.", "mr", "mr.", "ms", "ms.", "mrs", "mrs."}


def _fictional(real: str) -> str:
    """A fictional name for a real one: an initial and an uncommon surname of the same style (an initial avoids
    guessing gender, and reads naturally in legal text: "Mr K. Draycott", "Justice H. Palshikar")."""
    import hashlib

    parts = [p for p in real.split() if p.lower() not in _TITLES] or real.split()
    indian = bool(re.search(r"\b[A-Z]\.\s*[A-Z]?\.?", real)) or parts[-1].lower() in _INDIAN_SURNAMES \
        or bool(re.search(r"(a|i|an|ar|ra|esh|ji|kar|dhar)$", parts[-1].lower()))
    style = "indian" if indian else "western"
    h = int(hashlib.md5(real.encode()).hexdigest(), 16)
    return f"{'ABCDEGHKMNPRSTV'[h % 15]}. {_FAMILY[style][h % len(_FAMILY[style])]}"


def real_names(spec, cf: dict) -> dict[str, str]:
    """Real people named in the case file (judges, officials, public figures), each mapped to a fictional name, applied
    wherever the matter's text is laid out, so no document puts a real person into a fictional matter."""
    if "renames" in cf:
        return cf["renames"]
    candidates = sorted({str(v) for v in _strings(cf) if 3 <= len(str(v)) <= 120})
    prompt = f"""These strings come from a fictional law-firm matter file. Which of them name a real, identifiable person — a sitting or
former judge, arbitrator, regulator's official, minister, politician, well-known executive, lawyer or public figure?
Return JSON {{"real": ["the person's name only, as written, without titles such as Justice, Dr or Sir"]}}; {{"real": []}} when none.

{json.dumps(candidates[:400], ensure_ascii=False)}"""
    found = json.loads(_llm(SYSTEM, prompt, max_tokens=800, json_mode=True, temperature=0.0)).get("real") or []
    renames: dict[str, str] = {}
    for real in found:
        if not isinstance(real, str) or len(real.split()) < 1 or len(real) > 60:
            continue
        real = " ".join(p for p in real.split() if p.lower() not in _TITLES) or real.strip()
        fake = _fictional(real)
        renames[real] = fake
        surname, fake_surname = real.split()[-1], fake.split()[-1]
        if len(surname) > 3 and surname not in renames:
            renames[surname] = fake_surname
    cf["renames"] = renames
    (matter_dir(spec) / "case_file.json").write_text(json.dumps(cf, indent=1, ensure_ascii=False))
    return renames


# Fictional organisations by kind, for the real ones the model names (law firms, banks, auditors, companies, schools).
_ORGS = {
    "law_firm": ("Ashworth Kale LLP", "Varma Ranganathan & Co.", "Halden Pryce LLP", "Corwin Lisle LLP", "Thakral Menon Associates",
                 "Brennock & Vail LLP", "Selvan Iyer & Partners", "Marchetti Dowd LLP", "Okonjo Reiss LLP", "Pemberton Quayle LLP",
                 "Tirath & Sabharwal", "Lowell Harcourt LLP", "Quayside Lim LLC", "Wexford Rana LLP"),
    "bank": ("Meridian Crown Bank plc", "Harbourline Bank Limited", "Indus Ridge Bank Limited", "Straits Union Bank Ltd",
             "Alpenhof Bank AG", "Northgate Commercial Bank plc", "Coromandel Bank Limited", "Atlantic Guaranty Bank N.A.",
             "Sentosa Merchant Bank Ltd", "Malabar Federal Bank Limited"),
    "advisory": ("Halvorsen Grant LLP", "Clearwater Forensics LLP", "Ravel & Kaur Advisory LLP", "Brightline Valuation Partners",
                 "Stonebridge Forensic Accounting Ltd", "Kestrel Economics Ltd", "Arden Lowe Consulting", "Ferncastle Audit LLP"),
    "company": ("Corvane Holdings SE", "Takamura Trading Europe plc", "Helvetia Mutual Re AG", "Northbridge Securities Ltd",
                "Saranga Capital Limited", "Ostrava Luxury Group SE", "Lakeshore Asset Management Ltd", "Vantara Finance Ltd"),
    "school": ("Lindqvist Institute of Law", "Deccan School of Law", "Straits Law Institute", "Ashdown College, London",
               "Keswick Chambers", "Harrowgate Chambers"),
}


def real_orgs(spec, cf: dict) -> dict[str, str]:
    """Real private-sector organisations named anywhere in the case file (law firms, banks, auditors and consultancies,
    companies, universities and chambers), with the short forms used for them, each mapped to a fictional one of the
    same kind. Regulators, courts, governments and arbitral institutions stay: they act here in their public role."""
    if "org_renames" in cf:
        return cf["org_renames"]
    import hashlib

    text = json.dumps({k: v for k, v in cf.items() if k not in ("renames", "org_renames", "pinned", "draft_positions")},
                      ensure_ascii=False)
    prompt = f"""This is a fictional law-firm matter file. List every REAL private-sector organisation it names: law firms, barristers'
chambers, banks, accounting, audit and consulting firms, real companies and investors, universities. Do NOT list regulators,
courts, tribunals, governments, ministries, stock exchanges or arbitral institutions, and do NOT list invented names.
Return JSON {{"orgs": [{{"name": exactly as written, "kind": "law_firm" | "bank" | "advisory" | "company" | "school",
"variants": [other forms used for the same organisation in the file, e.g. "Davis Polk", "KPMG"]}}]}}.

{text[:24000]}"""
    found = json.loads(_llm(SYSTEM, prompt, max_tokens=2500, json_mode=True, temperature=0.0)).get("orgs") or []
    renames: dict[str, str] = {}
    used: set[str] = set()
    for org in found:
        name, kind = str(org.get("name") or "").strip(), org.get("kind")
        if not name or kind not in _ORGS:
            continue
        pool = _ORGS[kind]
        h = int(hashlib.md5(name.encode()).hexdigest(), 16)
        fake = next(pool[(h + i) % len(pool)] for i in range(len(pool)) if pool[(h + i) % len(pool)] not in used) \
            if len(used & set(pool)) < len(pool) else pool[h % len(pool)]
        used.add(fake)
        for form in [name, *[str(v).strip() for v in (org.get("variants") or [])]]:
            if len(form) >= 3 and form not in renames:
                renames[form] = fake if form == name or len(form) > 12 else fake.split(" ")[0].rstrip(",")
    cf["org_renames"] = renames
    (matter_dir(spec) / "case_file.json").write_text(json.dumps(cf, indent=1, ensure_ascii=False))
    return renames


_ORG_CANDIDATE = re.compile(
    r"\b(?:[A-Z][\w&.'’-]*\s){0,5}(?:Bank|Banking Corporation|LLP|LLC|Ltd\.?|Limited|Inc\.?|AG|SE|SA|plc|PLC|N\.A\.|"
    r"& Co\.?|Consulting|Partners|Chambers|University|Securities|Insurance|Assurance|Reinsurance|Advisory|Associates|"
    r"Mutual Fund|Asset Management|Capital Markets)\b"
    r"|\b[A-Z]{2,6}\b"
    r"|\b[A-Z][a-z]+(?: [A-Z][a-z]+)? & [A-Z][a-z]+(?: [A-Z][a-z]+)?\b")


def doc_orgs(spec, cf: dict) -> dict[str, str]:
    """Real organisations the drafted documents name although the case file does not (a lender in a facility clause,
    an auditor in an expert report): candidates found in the matter's text, classified by the model, mapped like
    ``real_orgs``."""
    if "doc_org_renames" in cf:
        return cf["doc_org_renames"]
    import collections
    import hashlib

    counts: collections.Counter = collections.Counter()
    for f in matter_dir(spec).glob("*.json"):
        if f.name == "case_file.json":
            continue
        for cand in _ORG_CANDIDATE.findall(f.read_text()):
            cand = cand.strip()
            if 3 <= len(cand) <= 80:
                counts[cand] += 1
    candidates = [c for c, _ in counts.most_common(450)]
    prompt = f"""These names appear in a fictional law-firm matter file. Which are REAL, existing private-sector organisations: law
firms, barristers' chambers, banks, accounting, audit and consulting firms, real companies, funds and investors, universities?
Do NOT list regulators, courts, tribunals, governments, ministries, exchanges, arbitral institutions, statutes, currencies,
abbreviations for legal terms (SPA, NDA, LIBOR ...) or invented names.
Return JSON {{"orgs": [{{"name": exactly as listed, "kind": "law_firm" | "bank" | "advisory" | "company" | "school"}}]}}.

{json.dumps(candidates, ensure_ascii=False)}"""
    found = json.loads(_llm(SYSTEM, prompt, max_tokens=3000, json_mode=True, temperature=0.0)).get("orgs") or []
    taken = set(real_orgs(spec, cf).values())
    renames: dict[str, str] = {}
    for org in found:
        name, kind = str(org.get("name") or "").strip(), org.get("kind")
        if not name or kind not in _ORGS or name in renames:
            continue
        pool = _ORGS[kind]
        h = int(hashlib.md5(name.encode()).hexdigest(), 16)
        fake = next((pool[(h + i) % len(pool)] for i in range(len(pool)) if pool[(h + i) % len(pool)] not in taken), pool[h % len(pool)])
        taken.add(fake)
        renames[name] = fake if len(name.split()) > 1 or not name.isupper() else fake.split(" ")[0].rstrip(",")
    cf["doc_org_renames"] = renames
    (matter_dir(spec) / "case_file.json").write_text(json.dumps(cf, indent=1, ensure_ascii=False))
    return renames


# Well-known real organisations, always replaced whatever the model noticed (a backstop for the checks above).
_KNOWN = {
    "bank": ("Standard Chartered", "Barclays", "HSBC", "NatWest", "National Westminster", "Lloyds", "Santander", "Deutsche Bank",
             "Credit Suisse", "UBS", "BNP Paribas", "Société Générale", "Citibank", "Citigroup", "JPMorgan", "J.P. Morgan",
             "Goldman Sachs", "Morgan Stanley", "Bank of America", "Wells Fargo", "Mizuho", "MUFG", "Sumitomo Mitsui", "DBS",
             "OCBC", "UOB", "Maybank", "State Bank of India", "SBI", "ICICI", "HDFC", "Axis Bank", "Kotak", "Yes Bank", "ING",
             "ABN AMRO", "Rabobank", "Commerzbank", "Julius Baer", "Anand Rathi", "SBI Mutual Fund", "Edelweiss"),
    "advisory": ("KPMG", "Deloitte", "Ernst & Young", "EY", "PwC", "PricewaterhouseCoopers", "Price Waterhouse", "Grant Thornton",
                 "BDO", "RSM", "Mazars", "FTI Consulting", "Kroll", "Alvarez & Marsal", "AlixPartners", "Duff & Phelps",
                 "Berkeley Research Group", "McKinsey", "Boston Consulting Group", "BCG", "Bain & Company", "Accenture",
                 "Moody's", "S&P Global", "Fitch", "CRISIL", "ICRA"),
    "law_firm": ("Khaitan", "AZB & Partners", "Trilegal", "Cyril Amarchand Mangaldas", "Shardul Amarchand Mangaldas", "Amarchand",
                 "J. Sagar Associates", "Luthra", "Clifford Chance", "Linklaters", "Allen & Overy", "A&O Shearman", "Freshfields",
                 "Slaughter and May", "Herbert Smith Freehills", "Latham & Watkins", "Latham", "Skadden", "Sullivan & Cromwell",
                 "Davis Polk", "Cleary Gottlieb", "Simpson Thacher", "White & Case", "Baker McKenzie", "DLA Piper", "Norton Rose",
                 "Hogan Lovells", "Drew & Napier", "Rajah & Tann", "WongPartnership", "Allen & Gledhill", "Matrix Chambers",
                 "Essex Court Chambers", "Fountain Court", "Brick Court"),
    "company": ("LVMH", "Mitsui", "Mitsubishi", "Swiss Re", "Munich Re", "Tata", "Reliance", "Infosys", "Wipro", "Adani", "Siemens",
                "Blackstone", "KKR", "Sequoia", "Temasek", "GIC", "SoftBank", "Glencore", "Trafigura", "Vitol"),
    "school": ("Columbia Law School", "Columbia", "Harvard", "Oxford University", "University of Oxford", "Cambridge University",
               "University of Cambridge", "National University of Singapore", "NUS", "NALSAR", "National Law School of India",
               "Queen Mary University", "London School of Economics", "LSE", "Stanford"),
}


def _known_renames() -> dict[str, str]:
    import hashlib

    out = {}
    for kind, names in _KNOWN.items():
        pool = _ORGS[kind]
        for name in names:
            fake = pool[int(hashlib.md5(name.encode()).hexdigest(), 16) % len(pool)]
            out[name] = fake if len(name) > 5 else fake.split(" ")[0].rstrip(",")
    return out


_COMMON_WORDS = _INDIAN_SURNAMES | {"tan", "wong", "lee", "lim", "ng", "chen", "goh", "koh", "smith", "jones", "brown", "khan",
                                    "partners", "associates", "bank", "capital", "group", "holdings", "advisors", "chambers"}


def _protected() -> set[str]:
    """Names of the demo's own cast that a rename must never touch: the firm, its clients, counterparties and people."""
    from aster_rowe_content import CLIENTS, COUNTERPARTIES, FIRM_NAME, PEOPLE

    names = {FIRM_NAME, "Aster Rowe", *(c[0] for c in CLIENTS), *COUNTERPARTIES, *(p[1] for p in PEOPLE)}
    return {n.lower() for n in names} | {n.split()[0].lower() for n in names if n.split()}


def _keep(real: str, protected: set[str]) -> bool:
    low = real.lower().strip(" .,")
    if any(low in p or p in low for p in protected if len(p) >= 4):
        return False
    words = low.split()
    return not (len(words) == 1 and not real.isupper() and (low in _COMMON_WORDS or len(low) < 5))


def all_renames(spec, cf: dict) -> dict[str, str]:
    """People and organisations together: what ``scrub`` replaces wherever the matter's text is laid out. Never the
    demo's own firm, clients or people, and never a bare common surname."""
    protected = _protected()
    merged = {**_known_renames(), **doc_orgs(spec, cf), **real_orgs(spec, cf), **real_names(spec, cf)}
    return {real: fake for real, fake in merged.items() if _keep(real, protected)}


def _strings(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("name", "signatory", "partner", "associate", "decision_maker", "in_house_counsel", "employee", "anchor_investor"):
                yield v
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)
    elif isinstance(obj, str) and len(obj) < 80 and re.search(r"\b(Justice|Judge|Hon'?ble|Lord|Dr|Mr|Ms|Mrs)\b", obj):
        yield obj


def scrub_all(obj, renames: dict[str, str]):
    """``scrub`` every string inside a JSON-like structure (on the strings themselves: in encoded JSON a line break is
    the two characters "\\n", which would hide a name at the start of a line from the whole-word match)."""
    if isinstance(obj, str):
        return scrub(obj, renames)
    if isinstance(obj, list):
        return [scrub_all(v, renames) for v in obj]
    if isinstance(obj, dict):
        return {k: scrub_all(v, renames) for k, v in obj.items()}
    return obj


_BANK_CODE = re.compile(r"((?:SWIFT|BIC)(?:/BIC)?(?: [Cc]ode)?:?\s*)([A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b"
                        r"|((?:IFSC)(?: [Cc]ode)?:?\s*)([A-Z]{4}0[A-Z0-9]{6})\b")


def _fake_bank_code(m: re.Match) -> str:
    """A real bank's SWIFT or IFSC code becomes a fictional one of the same shape (ZZ is no country)."""
    import hashlib

    h = hashlib.md5((m.group(2) or m.group(4)).encode()).hexdigest().upper()
    if m.group(2):
        return f"{m.group(1)}ARWZZZ{h[:2]}{'XXX' if len(m.group(2)) == 11 else ''}"
    return f"{m.group(3)}ARWZ0{h[:6]}"


# The same codes on their own (a table cell apart from their label): IFSC is 4 letters, 0, 6 digits; a branch SWIFT code
# ends in XXX after a country code.
_LONE_CODE = re.compile(r"\b(?:[A-Z]{4}0\d{6}|[A-Z]{4}(?:IN|SG|GB|US|CH|HK|AE|DE|FR|JP|NL)[A-Z0-9]{2}XXX)\b")


def scrub(text: str, renames: dict[str, str]) -> str:
    text = _BANK_CODE.sub(_fake_bank_code, text)
    text = _LONE_CODE.sub(lambda m: ("ARWZ0" + str(abs(hash(m.group(0))) % 10**6).zfill(6)) if m.group(0)[4] == "0"
                          else "ARWZZZ01XXX", text)
    for real in sorted(renames, key=len, reverse=True):  # full names before the surnames inside them
        text = re.sub(rf"(?<!\w){re.escape(real)}(?!\w)", renames[real], text)  # whole names, even "Khaitan & Co."
    return text


# ── 3. layout ────────────────────────────────────────────────────────────────

_CLAUSE = re.compile(r"^(\d+(?:\.\d+){1,3})\s+(.*)$")
_SUB = re.compile(r"^\(([a-z]{1,2}|[ivx]{1,6})\)\s+(.*)$")


def _ctx(spec, cf: dict, when: date) -> L.Ctx:
    from aster_rowe_content import PEOPLE
    from aster_rowe_docs import _short

    names = {p[0]: p[1] for p in PEOPLE}
    office = next((p[3] for p in PEOPLE if p[0] == spec.lead), "Mumbai")
    return L.Ctx(firm="Aster Rowe Legal LLP", firm_city=office, client=cf["client"]["legal_name"], matter_title=spec.title,
                 matter_ref=getattr(spec, "_ref", None) or spec.title[:24], lead=names.get(spec.lead, spec.lead),
                 team=[names.get(spec.lead, spec.lead)] + [names.get(t, t) for t in spec.team], when=when,
                 opposing=cf["other_side"]["legal_name"], forum=spec.params.get("forum") or None,
                 currency=spec.params.get("currency", "USD"), amount=spec.claim, our_role=spec.our_role,
                 issues=list(cf.get("issues") or spec.issues), governing_law=spec.params.get("governing_law", "India"),
                 short=_short(spec.title))


def _body(d: L.Drafter, text: str, *, running: bool, section_no: list[int], para_no: list[int]) -> None:
    """Lay out the drafted markup. ``running``: '- ' paragraphs share one number sequence (pleadings, statements)."""
    table: list[list[str]] = []

    def flush():
        if table:
            width = max(len(r) for r in table)
            rows = [r + [""] * (width - len(r)) for r in table]
            d.table(rows[0], rows[1:])
            table.clear()

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                continue
            table.append(cells)
            continue
        flush()
        if line.startswith("## "):
            section_no[0] += 1
            d.heading(line[3:].strip().rstrip("."), number=None if running else f"{section_no[0]}.")
        elif line.startswith("- "):
            para_no[0] += 1
            d.clause(f"{para_no[0]}.", line[2:].strip(), level=1)
        elif m := _CLAUSE.match(line):
            depth = m.group(1).count(".")
            d.clause(m.group(1), m.group(2), level=2 if depth == 1 else 3)
        elif m := _SUB.match(line):
            d.clause(f"({m.group(1)})", m.group(2), level=3 if running else 4)
        elif line.startswith("#"):
            d.heading(line.lstrip("# ").strip())
        else:
            d.para(line)
    flush()


_HEAD_NO = re.compile(r"^(?:(?:clause|article|section)\s+[\divxlc]+[:.\s—–-]*|\d+(?:\.\d+)*\.?\s*[–—:-]?\s+)", re.I)
_PLACEHOLDER = re.compile(r"^\[[^\]]{1,40}\]$")
_SIGN_OFF = re.compile(r"^(yours (faithfully|sincerely|truly)|kind regards|best regards|regards)\b", re.I)


def _clean(body: str, form: str) -> str:
    """Take out what the layout adds itself: a letterhead, salutation or sign-off the model wrote anyway, placeholders,
    and numbers the model put on its own headings (the layout numbers them)."""
    lines = [ln.rstrip() for ln in body.splitlines()]
    if form in ("letter", "notice"):
        head = [i for i, ln in enumerate(lines[:40]) if re.match(r"^(dear\b|to whom)", ln.strip(), re.I)]
        if head:
            lines = lines[head[-1] + 1:]
        lines = [ln for ln in lines if not re.match(r"^\**(re|subject)\s*:", ln.strip(), re.I)] if head else lines
        tail = next((i for i, ln in enumerate(lines) if _SIGN_OFF.match(ln.strip())), None)
        if tail is not None:
            lines = lines[:tail]
    out = []
    for ln in lines:
        t = ln.strip()
        if _PLACEHOLDER.match(t):
            continue
        if t.startswith("## "):
            t = "## " + (_HEAD_NO.sub("", t[3:].strip()) or t[3:].strip())
            ln = t
        out.append(ln)
    return "\n".join(out)


def _apply(body: str, changes: list[dict], upto_round: int) -> str:
    """The text as it stood before the changes of rounds ≥ upto_round were agreed."""
    for ch in changes:
        if int(ch.get("round") or 1) >= upto_round and ch.get("final") and ch.get("first_draft"):
            body = body.replace(ch["final"].strip(), ch["first_draft"].strip(), 1)
    return body


def render(spec, cf: dict, plan: DocPlan, doc: dict, *, stage: str = "final") -> bytes:
    """One document on the firm's (or the sender's) paper. stage: final | draft1 | draft2."""
    when = matter_today(spec) - timedelta(days=plan.days_before + {"final": 0, "draft2": 9, "draft1": 21}[stage])
    c = _ctx(spec, cf, when)
    body = doc["body"]
    if stage == "draft1":
        body = _apply(body, doc.get("changes") or [], 1)
    elif stage == "draft2":
        body = _apply(body, doc.get("changes") or [], 2)
    body = _clean(body, plan.form)
    draft = stage != "final"
    marking = (f"DRAFT ({'1' if stage == 'draft1' else '2'}) — {L.long_date(when)} — SUBJECT TO CONTRACT"
               if draft and plan.form == "agreement" else f"DRAFT — {L.long_date(when)}" if draft
               else "PRIVILEGED & CONFIDENTIAL" if plan.form in ("memo", "note", "report") and plan.author in ("lead", "junior")
               else None)
    d = L.Drafter(c, doc["title"], marking=marking)
    section_no, para_no = [0], [0]
    client = cf["client"]
    f = plan.form
    if f == "agreement":
        _agreement_front(d, c, cf, doc["title"], when, executed=not draft and plan.status == "Executed")
        _body(d, body, running=False, section_no=section_no, para_no=para_no)
        _execution(d, cf, executed=not draft and plan.status == "Executed")
    elif f in ("pleading", "order"):
        L._caption(d, doc["title"].split(" — ")[0])
        _body(d, body, running=True, section_no=section_no, para_no=para_no)
        if f == "pleading":
            _statement_of_truth(d, c, cf, plan, when, signed=not draft)
        else:
            d.para(f"Dated {L.long_date(when)}", align="left", before=12, after=0)
            d.para(f"**{cf.get('decision_maker') or 'By the Court'}**", align="left")
    elif f == "witness":
        w = next((x for x in (cf.get("witnesses") or []) if x["name"] in doc["title"]), (cf.get("witnesses") or [{}])[0])
        L._caption(d, f"WITNESS STATEMENT OF {w.get('name', '').upper()}")
        d.para(f"I, **{w.get('name')}**, {w.get('role')} of {w.get('employer') or client['legal_name']}, say as follows:", align="left")
        _body(d, body, running=True, section_no=section_no, para_no=para_no)
        d.heading("Statement of truth")
        d.para("I believe that the facts stated in this witness statement are true. I understand that proceedings for "
               "contempt of court may be brought against anyone who makes, or causes to be made, a false statement in a "
               "document verified by a statement of truth without an honest belief in its truth.")
        d.para(f"Signed: {'/s/ ' + w.get('name', '') if not draft else '…………………………'}", align="left", before=18, after=0)
        d.para(f"{w.get('name')}\nDated {L.long_date(when)}", align="left")
    elif f in ("letter", "notice"):
        _letter(d, c, cf, plan, doc["title"], body, when, section_no, para_no, spec=spec)
    elif f in ("memo", "note"):
        _memo_head(d, c, cf, plan, doc["title"], when)
        _body(d, body, running=f == "note", section_no=section_no, para_no=para_no)
        d.para(f"{_who(spec, cf, plan)}\n{c.firm}\n{L.long_date(when)}", align="left", before=18)
    elif f == "minutes":
        d.center(client["legal_name"], after=0)
        d.center(f"(Registration no. {client.get('registration', '')})", bold=False, caps=False, size=10, after=12)
        d.center(doc["title"].split(" — ")[0], size=13, after=0)
        d.center(f"held on {L.long_date(when)} at {client.get('registered_office', '')}", bold=False, caps=False, size=10, after=12)
        _body(d, body, running=True, section_no=section_no, para_no=para_no)
        d.para("…………………………………………\nChair", align="left", before=24)
    else:  # report, expert, schedule
        _cover(d, c, cf, plan, doc["title"], when)
        _body(d, body, running=False, section_no=section_no, para_no=para_no)
        if f == "expert":
            d.heading("Expert's declaration")
            d.para("I confirm that I understand my duty to the tribunal, that I have complied with it, and that the opinions "
                   "expressed are my own and represent my true and complete professional opinion.")
            d.para(f"{_who(spec, cf, plan)}\n{L.long_date(when)}", align="left", before=18)
    return d.bytes()


def _agreement_front(d: L.Drafter, c: L.Ctx, cf: dict, title: str, when: date, *, executed: bool) -> None:
    client, other = cf["client"], cf["other_side"]
    d.para("", after=60)
    d.center(f"DATED {L.long_date(when) if executed else '__________ ' + str(when.year)}", after=48)
    d.center(f"(1) {client['legal_name'].upper()}", bold=True, after=12)
    d.center("— and —", bold=False, caps=False, after=12)
    d.center(f"(2) {other['legal_name'].upper()}", bold=True, after=48)
    d.para("_" * 50, align="center", after=6)
    d.center(title.split(" — ")[0], size=16, after=6)
    d.center(title.split(" — ")[-1] if " — " in title else "", bold=False, caps=False, after=6)
    d.para("_" * 50, align="center", after=60)
    d.center("Aster Rowe Legal LLP", bold=False, caps=False, size=11, after=0)
    d.center(c.firm_city, bold=False, caps=False, size=10, after=0)
    d.page_break()
    d.para(f"**THIS AGREEMENT** is dated {L.long_date(when) if executed else '__________ ' + str(when.year)}", align="left")
    d.heading("Parties")
    d.clause("(1)", f"**{client['legal_name']}**, a company incorporated under registration number {client.get('registration')} "
                    f"whose registered office is at {client.get('registered_office')} (the **{client.get('short_name') or 'Company'}**); and", level=1)
    d.clause("(2)", f"**{other['legal_name']}**, a company incorporated under registration number {other.get('registration')} "
                    f"whose registered office is at {other.get('registered_office')} (the **{other.get('short_name') or 'Counterparty'}**).", level=1)


def _execution(d: L.Drafter, cf: dict, *, executed: bool) -> None:
    d.page_break()
    d.heading("Execution")
    d.para("This agreement has been entered into on the date stated at the beginning of it.")
    for party in (cf["client"], cf["other_side"]):
        d.para(f"**SIGNED** by {party.get('signatory')}, {party.get('signatory_title')}, for and on behalf of "
               f"**{party['legal_name']}**", align="left", before=14, keep=True)
        d.para(f"/s/ {party.get('signatory')}" if executed else "…………………………………………………", align="left", before=14, after=0, keep=True)
        d.para(f"{party.get('signatory')}\n{party.get('signatory_title')}", align="left", after=10)


def _statement_of_truth(d: L.Drafter, c: L.Ctx, cf: dict, plan: DocPlan, when: date, *, signed: bool) -> None:
    ours = plan.author not in ("other_side", "tribunal")
    party = cf["client"] if ours else cf["other_side"]
    firm = c.firm if ours else cf["other_counsel"]["firm"]
    d.heading("Statement of truth")
    d.para(f"The {'claimant' if ours == c.we_claim else 'respondent'} believes that the facts stated in this document are true. "
           f"I am duly authorised by {party['legal_name']} to sign this statement.")
    d.para(f"Signed: {'/s/ ' + party.get('signatory', '') if signed else '…………………………'}   Position: {party.get('signatory_title', '')}",
           align="left", before=12, after=0)
    d.para(f"Dated {L.long_date(when)}", align="left")
    d.para(f"**{firm}**\n{'Counsel for ' + party['legal_name']}", align="left", before=12)


def _addressee(spec, cf: dict, title: str) -> tuple[list[str], str]:
    """Who a letter we send goes to, and how it greets them."""
    t = title.lower()
    client, other, oc = cf["client"], cf["other_side"], cf["other_counsel"]
    bank = next((p["name"] for p in (cf.get("other_parties") or []) if "bank" in p.get("role", "").lower()), None)
    if any(k in t for k in ("extension", "response to", "observations", "recordal")):
        reg = spec.params.get("regulator", "the Regulator")
        return [cf.get("decision_maker") or "The Case Officer", reg], "Dear Sir or Madam,"
    if any(k in t for k in ("without prejudice", "letter before action")) and "letter before action" not in t:
        return [oc.get("partner", ""), oc["firm"], oc.get("address", "")], "Dear Colleagues,"
    if any(k in t for k in ("letter before action", "termination letter", "indemnity letter", "disclosure letter",
                            "side letter", "letter of intent")):
        return [other.get("signatory", ""), other.get("signatory_title", ""), other["legal_name"], other.get("registered_office", "")], \
            f"Dear {other.get('signatory', 'Sir or Madam')},"
    if "bank" in t:
        return ["The Head of Sanctions Compliance", bank or "The Paying Bank"], "Dear Sir or Madam,"
    if "preservation" in t:
        return ["The custodians listed in the Annex", client["legal_name"]], "Dear Colleagues,"
    if "closing notice" in t:
        return ["The Investors", f"{client['legal_name']} (the Fund)"], "Dear Investor,"
    if "creditors" in t:
        return ["The Members of the Creditors' Committee"], "Dear Members of the Committee,"
    return [client.get("in_house_counsel") or client.get("signatory", ""), client.get("in_house_counsel_title") or client.get("signatory_title", ""),
            client["legal_name"], client.get("registered_office", "")], f"Dear {client.get('in_house_counsel') or client.get('signatory', 'Sir or Madam')},"


def _letter(d: L.Drafter, c: L.Ctx, cf: dict, plan: DocPlan, title: str, body: str, when: date, section_no, para_no, spec=None) -> None:
    oc = cf["other_counsel"]
    if plan.author in ("other_side", "regulator", "client"):
        org, addr, signer = {
            "other_side": (oc["firm"], oc.get("address", ""), oc.get("partner", "")),
            "regulator": (spec.params.get("regulator", "The Regulator") if spec else "The Regulator", "",
                          cf.get("decision_maker") or "Case Officer"),
            "client": (cf["client"]["legal_name"], cf["client"].get("registered_office", ""), cf["client"].get("signatory", "")),
        }[plan.author]
        d.para(f"**{org}**", align="right", after=0)
        if addr:
            d.para(addr, align="right", after=0)
        d.para("", after=12)
        for line in ("Aster Rowe Legal LLP", c.firm_city):
            d.para(line, align="left", after=0)
        d.para(f"Your ref: {c.matter_ref}", align="left", before=8, after=0)
        d.para(L.long_date(when), align="left", after=12)
        d.para(f"**{title}**", align="left", after=12)
        d.para("Dear Sir or Madam," if plan.author == "regulator" else "Dear Colleagues,", align="left")
        _body(d, body, running=plan.form == "notice", section_no=section_no, para_no=para_no)
        d.para("Yours faithfully,", align="left", before=8, after=26, keep=True)
        d.para(f"**{signer}**\n{org}", align="left")
        return
    to, greeting = _addressee(spec, cf, title) if spec else ([cf["client"]["legal_name"]], "Dear Sir or Madam,")
    L._letterhead(d, [x for x in to if x], ref_line=f"Re: {title}")
    d.para(f"**{title}**", align="left", after=12)
    d.para(greeting, align="left")
    _body(d, body, running=plan.form == "notice", section_no=section_no, para_no=para_no)
    d.para("Yours sincerely," if not greeting.startswith(("Dear Sir", "Dear Colleagues", "Dear Investor", "Dear Members")) else "Yours faithfully,",
           align="left", before=8, after=26, keep=True)
    d.para(f"**{c.lead}**\nPartner, {c.firm}", align="left")


def _memo_head(d: L.Drafter, c: L.Ctx, cf: dict, plan: DocPlan, title: str, when: date) -> None:
    d.center("Memorandum" if plan.form == "memo" else "Attendance note", size=14, after=12)
    rows = [["To", f"{cf['client'].get('in_house_counsel', '')}, {cf['client']['legal_name']}" if plan.form == "memo" else "File"],
            ["From", f"{c.lead if plan.author == 'lead' else c.associate}, {c.firm}"],
            ["Date", L.long_date(when)], ["Matter", f"{c.matter_title} ({c.matter_ref})"], ["Subject", title]]
    d.table(["", ""], rows, [3.5, 12.5])
    d.para("Privileged and confidential — prepared for the purpose of giving legal advice.", italic=True, size=9, after=12)


def _cover(d: L.Drafter, c: L.Ctx, cf: dict, plan: DocPlan, title: str, when: date) -> None:
    d.para("", after=90)
    d.center(title.split(" — ")[0], size=18, after=8)
    d.center(title.split(" — ")[-1] if " — " in title else c.matter_title, bold=False, caps=False, size=12, after=36)
    d.center(f"Prepared for {cf['client']['legal_name']}", bold=False, caps=False, after=4)
    d.center(f"by {'Aster Rowe Legal LLP' if plan.author in ('lead', 'junior') else cf.get('experts', [{}])[0].get('firm', '') if plan.author == 'expert' else cf['client']['legal_name']}",
             bold=False, caps=False, after=4)
    d.center(L.long_date(when), bold=False, caps=False, after=4)
    d.page_break()


def render_xlsx(doc: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = Workbook()
    wb.remove(wb.active)
    thin = Side(style="thin", color="BFBFBF")
    for sheet in doc["xlsx"]["sheets"][:3]:
        ws = wb.create_sheet(str(sheet.get("name") or "Sheet")[:31])
        cols = sheet["columns"]
        ws.append(cols)
        for row in sheet["rows"]:
            ws.append(list(row)[: len(cols)])
        totals = [i for i in (sheet.get("totals") or []) if isinstance(i, int) and i < len(cols)]
        if totals and sheet["rows"]:
            n = len(sheet["rows"]) + 1
            total_row = ["Total"] + [""] * (len(cols) - 1)
            for i in totals:
                letter = ws.cell(row=1, column=i + 1).column_letter
                total_row[i] = f"=SUM({letter}2:{letter}{n})"
            ws.append(total_row)
            for cell in ws[ws.max_row]:
                cell.font = Font(bold=True)
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="5B1A2E")
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        for row in ws.iter_rows(min_row=1, max_row=ws.max_row):
            for cell in row:
                cell.border = Border(top=thin, bottom=thin, left=thin, right=thin)
                if isinstance(cell.value, (int, float)):
                    cell.number_format = "#,##0.00" if isinstance(cell.value, float) else "#,##0"
        for i, col in enumerate(cols, 1):
            width = max([len(str(col))] + [len(str(r[i - 1])) for r in sheet["rows"] if len(r) >= i])
            ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(48, max(10, width + 2))
        ws.freeze_panes = "A2"
        if sheet.get("notes"):
            ws.cell(row=ws.max_row + 2, column=1, value=str(sheet["notes"])).font = Font(italic=True, size=9)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ── the pack the seed uploads ────────────────────────────────────────────────

@dataclass
class PackItem:
    name: str
    mime: str
    versions: list[tuple[bytes, str]]  # (file, version note), oldest first; the last is current
    folder: str
    when: date
    profile: dict = field(default_factory=dict)
    pdf: bool = False                  # convert each version to PDF at upload time
    author: str = ""


def build_pack(spec, *, ref: str | None = None) -> list[PackItem]:
    """The matter's documents from the cache (draft them first with ``generate``)."""
    from aster_rowe_content import ARCHETYPES

    if ref:
        spec._ref = ref
    folders = ARCHETYPES[spec.archetype]["folders"]
    cf = case_file(spec)
    renames = all_renames(spec, cf)
    cf = scrub_all(cf, renames)
    items: list[PackItem] = []
    for plan in FILE_PLAN[spec.archetype]:
        raw = draft_document(spec, cf, plan)
        doc = scrub_all({**raw, "title": title_for(spec, cf, plan)}, renames)
        when = matter_today(spec) - timedelta(days=plan.days_before)
        folder = folders[min(plan.folder, len(folders) - 1)]
        profile = {"document_type": plan.cls, "status": {"Received": "Final"}.get(plan.status, plan.status)}
        if plan.form == "xlsx":
            items.append(PackItem(f"{doc['title']}.xlsx", XLSX, [(render_xlsx(doc), "")], folder, when, profile,
                                  author=_who(spec, cf, plan)))
            continue
        if plan.versions >= 3:
            vers = [(render(spec, cf, plan, doc, stage="draft1"), "First draft"),
                    (render(spec, cf, plan, doc, stage="draft2"), f"Revised draft after comments from {cf['other_counsel'].get('short_name') or 'the other side'}"),
                    (render(spec, cf, plan, doc), {"Executed": "Execution version — signed", "Filed": "As filed"}.get(plan.status, "Final"))]
        elif plan.versions == 2:
            vers = [(render(spec, cf, plan, doc, stage="draft1"), "Draft"),
                    (render(spec, cf, plan, doc), {"Executed": "Signed version", "Filed": "As filed"}.get(plan.status, "Final"))]
        else:
            vers = [(render(spec, cf, plan, doc), "")]
        ext = ".pdf" if plan.pdf else ".docx"
        items.append(PackItem(f"{doc['title']}{ext}", PDF if plan.pdf else DOCX, vers, folder, when, profile, pdf=plan.pdf,
                              author=_who(spec, cf, plan)))
    return items


def generate(matters: list, *, workers: int = 16) -> None:
    """Draft and cache every matter's case file and documents, many documents at once."""
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=max(2, workers // 4)) as pool:
        files = {pool.submit(case_file, m): m for m in matters}
        cfs = {}
        for fut in as_completed(files):
            m = files[fut]
            try:
                cfs[m.title] = fut.result()
            except Exception as exc:
                print(f"! case file {m.title}: {exc}", flush=True)
    print(f"· {len(cfs)} case files in {time.time() - t0:.0f}s", flush=True)
    jobs = [(m, cfs[m.title], plan) for m in matters if m.title in cfs for plan in FILE_PLAN[m.archetype]]
    done = 0
    with ThreadPoolExecutor(max_workers=max(2, workers // 3)) as pool:
        futs = {pool.submit(draft_document, m, cf, plan): (m, plan) for m, cf, plan in jobs}
        for fut in as_completed(futs):
            m, plan = futs[fut]
            done += 1
            try:
                doc = fut.result()
                words = len((doc.get("body") or "").split())
                if done % 10 == 0 or words and words < plan.words * 0.6:
                    print(f"· {done}/{len(jobs)} {m.title[:40]} / {plan.key}: {words} words "
                          f"(tokens so far {_USAGE['completion']:,} out, {_USAGE['prompt']:,} in)", flush=True)
            except Exception as exc:
                print(f"! {m.title} / {plan.key}: {exc}", flush=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        for m, fut in [(m, pool.submit(lambda m: (extras(m, cfs[m.title]), all_renames(m, cfs[m.title])), m))
                       for m in matters if m.title in cfs]:
            try:
                fut.result()
            except Exception as exc:
                print(f"! extras {m.title}: {exc}", flush=True)
    print(f"done: {done} documents in {time.time() - t0:.0f}s; {_USAGE['calls']} calls, "
          f"{_USAGE['completion']:,} output and {_USAGE['prompt']:,} input tokens", flush=True)


def selected_matters(limit: int) -> list:
    from aster_rowe_content import MATTERS, gold_tasks
    from seed_aster_rowe import balanced_selection

    wanted = {t.get("matter_title") for t in gold_tasks(MATTERS)}
    return balanced_selection([m for m in MATTERS if m.title in wanted], limit)


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--env", help="a file of KEY=value lines; only AZURE_* settings are read from it")
    ap.add_argument("--limit-matters", type=int, default=40)
    ap.add_argument("--only", help="draft only matters whose title contains this text")
    ap.add_argument("--workers", type=int, default=16)
    a = ap.parse_args()
    if a.env:
        for line in Path(a.env).read_text().splitlines():
            if line.startswith("AZURE_") and "=" in line:
                k, v = line.split("=", 1)
                os.environ[k] = v
    matters = selected_matters(a.limit_matters)
    if a.only:
        matters = [m for m in matters if a.only.lower() in m.title.lower()]
    print(f"drafting {len(matters)} matters, {sum(len(FILE_PLAN[m.archetype]) for m in matters)} documents", flush=True)
    generate(matters, workers=a.workers)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
