"""Generate .docx / .xlsx / .csv / .eml bytes for Aster Rowe matter packs.

Fact-first design (Harvey LAB methodology): matter parameters are planted in
named draft/execution files so gold questions have known supporting titles.
Folder trees vary by archetype. Content is substantive but size-capped so the
full firm stays under SIZE_BUDGET_GB (~3GB including object-store overhead).

Reuses Harbour helpers for OOXML/email bytes; does not vendor Harvey/SOLI content.
"""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta, timezone
from typing import TYPE_CHECKING

import legal_docs as L
import legal_packs
from dummy_firm_docs import docx_bytes, eml_bytes, review_docx, schedule_csv, xlsx_bytes

if TYPE_CHECKING:
    from aster_rowe_content import MatterSpec

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EML = "message/rfc822"

# Soft per-matter raw-byte ceiling (~2.8MB) keeps 266 matters under ~0.7GB files.
MAX_PACK_BYTES = 2_800_000


def days_ago(n: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=n)


def days_ahead(n: int) -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=n)


def _short(title: str) -> str:
    return title.split("—")[-1].strip()[:40]


def _support_name(key: str, short: str, *, draft: bool) -> str:
    prefix = "Draft" if draft else "Execution"
    return f"{prefix} — {key.replace('_', ' ')} — {short}.docx"


def _narrative(spec: MatterSpec, params: dict) -> list[str]:
    """Shared background paragraphs that make files feel like real work product."""
    return [
        f"Matter: {spec.title}.",
        f"Client: {spec.client}. Our role: {spec.our_role}.",
        f"Counterparty: {params.get('counterparty', spec.opposing or 'n/a')}.",
        f"Governing law: {params.get('governing_law', 'as agreed')}. "
        f"Forum / seat: {spec.forum or params.get('forum') or params.get('seat') or 'as agreed'}.",
        f"This file is Aster Rowe Legal LLP work product prepared for the named client. "
        f"It is privileged and confidential unless and until the client authorises wider circulation.",
        f"Practice: {spec.practice}. Archetype: {spec.archetype.replace('_', ' ')}. "
        f"Matter stage on the docket: {spec.stage}.",
    ]


# Where each pinned fact lives in a real file: the document a lawyer would open to find it (plan 33 §5).
FACT_DOCUMENTS: dict[str, dict[str, str]] = {
    "financing": {"consideration": "Share subscription agreement", "indemnity_cap_pct": "Indemnity letter",
                  "closing_date": "Completion timetable", "governing_law": "Shareholders' agreement",
                  "clause_no": "Disclosure letter"},
    "fund_formation": {"fund_category": "Private placement memorandum", "first_close": "First closing notice",
                       "target_size": "Limited partnership agreement", "governing_law": "Investment management agreement",
                       "regulator": "Registration application"},
    "commercial_arbitration": {"claim_amount": "Statement of claim", "currency": "Quantum expert report",
                               "seat": "Notice of arbitration", "rules": "Terms of reference",
                               "hearing_date": "Procedural order no. 2"},
    "court_claim": {"claim_amount": "Particulars of claim", "currency": "Schedule of loss", "forum": "Claim form",
                    "cause_of_action": "Counsel's advice on merits", "filing_date": "Notice of issue"},
    "regulatory_inquiry": {"regulator": "Response to information request", "reference_no": "Regulator's notice",
                           "response_deadline": "Extension request", "exposure": "Exposure assessment",
                           "currency": "Remediation plan"},
    "employment": {"employee_role": "Contract of employment", "notice_months": "Termination letter",
                   "settlement_band": "Settlement agreement", "currency": "Settlement calculation",
                   "forum": "Response to tribunal claim"},
    "acquisition": {"consideration": "Share purchase agreement", "indemnity_cap_pct": "Tax deed",
                    "closing_date": "Completion timetable", "governing_law": "Transitional services agreement",
                    "earnout": "Earn-out schedule"},
    "joint_venture": {"jv_share_pct": "Joint venture agreement", "capital_commit": "Funding agreement",
                      "currency": "Business plan", "governing_law": "Shareholders' agreement",
                      "deadlock_forum": "Deadlock resolution protocol"},
    "sanctions_advice": {"regime": "Sanctions opinion", "licence_needed": "Licence application",
                         "exposure": "Exposure memorandum", "currency": "Transaction screening report",
                         "opinion_date": "Board briefing note"},
    "insolvency": {"claim_amount": "Statutory demand", "currency": "Proof of debt", "forum": "Winding-up petition",
                   "petition_date": "Witness statement in support of petition", "moratorium": "Restructuring plan"},
    "ip_licence": {"royalty_pct": "Licence agreement", "territory": "Territory schedule", "term_years": "Licence term sheet",
                   "governing_law": "Technology transfer agreement", "field_of_use": "Field-of-use side letter"},
    "internal_investigation": {"allegation": "Scoping memorandum", "scope_start": "Investigation engagement letter",
                               "interview_count": "Interview log", "privilege_holder": "Privilege protocol",
                               "status_note": "Report to the audit committee"},
}
_TEMPLATE_OF = {"financing": "TRANSACTION", "fund_formation": "ADVISORY", "commercial_arbitration": "ARBITRATION",
                "court_claim": "LITIGATION", "regulatory_inquiry": "ADVISORY", "employment": "ADVISORY",
                "acquisition": "TRANSACTION", "joint_venture": "TRANSACTION", "sanctions_advice": "ADVISORY",
                "insolvency": "LITIGATION", "ip_licence": "TRANSACTION", "internal_investigation": "ADVISORY"}
_CLASS_OF = {"agreement": "Contract", "letter": "Correspondence", "memorandum": "Opinion", "opinion": "Opinion",
             "claim": "Pleading", "petition": "Pleading", "order": "Order / judgment", "report": "Opinion",
             "statement": "Evidence / exhibit", "notice": "Correspondence", "application": "Written submission"}


def fact_document_name(archetype: str, key: str, short: str, *, draft: bool = False) -> str:
    """The title of the document that pins ``key`` — the same function names the gold questions' supporting file.
    Plan 36: a draft and its signed or filed version are one document with versions, so ``draft`` no longer changes it."""
    doc = FACT_DOCUMENTS.get(archetype, {}).get(key) or key.replace("_", " ").capitalize()
    return f"{doc} — {short}"


def _fact_class(doc: str) -> str:
    low = doc.lower()
    return next((v for k, v in _CLASS_OF.items() if k in low), "Note")


def _fact_doc(c: L.Ctx, doc: str, key: str, value: str, *, draft: bool) -> bytes:
    """The document that carries one fact, laid out as that kind of document, the fact in an operative clause."""
    label = key.replace("_", " ")
    d = L.Drafter(c, f"{doc}{' — draft' if draft else ''}",
                  marking=f"DRAFT — {L.long_date(c.when)} — FOR DISCUSSION" if draft else "PRIVILEGED & CONFIDENTIAL")
    d.center(doc, size=14, after=0)
    d.center(c.short or c.matter_title, bold=False, caps=False, after=6)
    d.center("Execution version" if not draft else "Draft for discussion — figures under negotiation",
             bold=False, caps=False, size=10, after=12)
    d.table(["Key term", "Agreed position" if not draft else "Current draft"], [
        ["Client", c.client], ["Counterparty", c.other], [label.capitalize(), value],
        ["Governing law", c.governing_law]], [5, 11])
    d.heading("Background", number="1.")
    for i, f in enumerate(L._facts(c, f"This document records the position on {c.short or c.matter_title}."), 1):
        d.clause(f"1.{i}", f, level=2)
    d.heading("Operative terms", number="2.")
    d.clause("2.1", f"{label.capitalize()}. The {label} is **{value}**.", level=2)
    d.clause("2.2", "This term is read together with the principal transaction documents; in case of conflict, the "
                    "execution version of the principal agreement prevails." if not draft else
                    "This figure remains under negotiation and is subject to partner review and client instructions.",
             level=2)
    d.clause("2.3", f"The open points are: {'; '.join(c.issues[:2]) if c.issues else 'none recorded'}.", level=2)
    d.heading("Status", number="3.")
    d.clause("3.1", "Agreed for signing." if not draft else "Not for circulation outside the matter team.", level=2)
    if not draft:
        d.signatures([(c.client, "Authorised signatory", "Director")])
    return d.bytes()


def matter_document_pack(spec: MatterSpec, *, rng: random.Random | None = None, ref: str | None = None) -> list[tuple]:
    """(filename, mime, bytes, folder, doc_date, profile) for the matter: the fact-bearing draft/execution pairs the
    gold questions ask about, the lifecycle documents of a real file, a schedule and a register — no filler."""
    from aster_rowe_content import ARCHETYPES, PEOPLE as _PEOPLE

    arch = ARCHETYPES[spec.archetype]
    folders = list(arch.get("folders") or ("Engagement", "Research", "Drafts", "Correspondence", "Hearings", "Closing"))
    short = _short(spec.title)
    params = spec.params or {}
    draft = spec.draft_params or {}
    names = {p[0]: p[1] for p in _PEOPLE}
    lead = names.get(spec.lead, spec.lead)
    team = [lead] + [names.get(t, t) for t in spec.team]
    office = next((p[3] for p in _PEOPLE if p[0] == spec.lead), "Mumbai")
    stage_back = {"Closed": 200, "Archived": 900, "On hold": 60}.get(spec.stage, 0)
    today = date.today() - timedelta(days=stage_back)
    c = L.Ctx(firm="Aster Rowe Legal LLP", firm_city=office, client=spec.client, matter_title=spec.title,
              matter_ref=ref or spec.title[:24], lead=lead, team=team, when=today,
              opposing=spec.opposing or params.get("counterparty"), forum=spec.forum or params.get("forum"),
              currency=str(params.get("currency") or spec.currency), amount=spec.claim, our_role=spec.our_role,
              facts=list(spec.facts or []), issues=list(spec.issues or []),
              governing_law=str(params.get("governing_law") or "England and Wales"), short=short)
    junior = c.associate

    files: list[tuple] = []
    for ki, key in enumerate(arch["fact_keys"]):
        doc = FACT_DOCUMENTS.get(spec.archetype, {}).get(key, key)
        cls = _fact_class(doc)
        when_draft = today - timedelta(days=90 - 5 * ki)
        when_exec = today - timedelta(days=20 - 2 * ki)
        files.append((fact_document_name(spec.archetype, key, short, draft=True), DOCX,
                      _fact_doc(L.Ctx(**{**c.__dict__, "when": when_draft}), doc, key, str(draft.get(key, params.get(key, "n/a"))), draft=True),
                      folders[min(2, len(folders) - 1)], when_draft, {"document_type": cls, "status": "Superseded"}))
        files.append((fact_document_name(spec.archetype, key, short, draft=False), DOCX,
                      _fact_doc(L.Ctx(**{**c.__dict__, "when": when_exec}), doc, key, str(params.get(key, "n/a")), draft=False),
                      folders[-1], when_exec, {"document_type": cls, "status": "Executed" if cls == "Contract" else "Final"}))

    if spec.stage == "Pending":
        intake = [p for p in legal_packs.matter_pack(c, template="X", stage="Pending", practice=spec.practice)]
        return [(d.name, d.mime, d.data, folders[0], d.when, {"document_type": d.doc_class, "status": d.status})
                for d in intake]

    pack = legal_packs.matter_pack(c, template=f"TPL-{_TEMPLATE_OF.get(spec.archetype, 'ADVISORY')}", stage=spec.stage,
                                   practice=spec.practice)
    own = {f.lower() for f in folders}
    # The fact documents already are this matter's agreement / claim / opinion: no second one of the same kind.
    kinds = {k.lower() for k in FACT_DOCUMENTS.get(spec.archetype, {}).values()}
    for d in pack:
        if d.name.split(" — ")[0].lower() in kinds:
            continue
        folder = d.folder if d.folder.split("/")[0].lower() in own else _nearest_folder(d.folder, folders)
        blob = d.data
        if d.pdf_of:
            from app.documents.pdf_render import to_pdf

            blob = to_pdf(d.data, L.DOCX, "copy.docx")
        files.append((d.name, d.mime, blob, folder, d.when, {"document_type": d.doc_class, "status": d.status}))

    claim = params.get("claim_amount") or params.get("consideration") or "n/a"
    rows = [["Item", "Description", "Value", "Notes"], ["1", f"Primary figure — {short}", str(claim), "execution"]]
    for key in arch["fact_keys"]:
        rows.append([key, key.replace("_", " "), str(params.get(key)), "agreed"])
    files.append((f"Key terms schedule — {short}.xlsx", XLSX, xlsx_bytes("Key terms", rows), folders[-1],
                  today - timedelta(days=15), {"document_type": "Note", "status": "Final"}))
    name, mime, blob, folder = schedule_csv(title=spec.title, client=spec.client, practice=spec.practice,
                                            opposing=c.other, claim=str(claim), currency=c.currency)
    files.append((name, mime, blob, folder if folder in folders else folders[-1], today - timedelta(days=12),
                  {"document_type": "Note", "status": "Final"}))

    seen, out = set(), []
    for row in files:
        if row[0] not in seen:
            seen.add(row[0])
            out.append(row)
    return out


def _nearest_folder(wanted: str, folders: list[str]) -> str:
    """Map a template folder (Pleadings/Ours, Correspondence/Client …) onto this archetype's own folders."""
    head = wanted.split("/")[0].lower()
    for f in folders:
        if head[:6] in f.lower() or f.lower()[:6] in head:
            return f
    hints = {"engagement": 0, "correspondence": next((i for i, f in enumerate(folders) if "corresp" in f.lower()), 1)}
    return folders[hints.get(head, min(2, len(folders) - 1))]


def flagship_version_docx(spec: MatterSpec, version: int) -> bytes:
    from aster_rowe_content import ARCHETYPES

    arch = ARCHETYPES[spec.archetype]
    key = arch["fact_keys"][0]
    short = _short(spec.title)
    val = spec.params.get(key)
    paras = [
        f"Parties: {spec.client} and {spec.opposing}.",
        f"Matter: {spec.title}.",
        f"Version {version} — {key.replace('_', ' ')} under negotiation; execution value {val}.",
        f"Governing law: {spec.params.get('governing_law')}.",
        "Aster Rowe Legal LLP negotiation markup.",
    ]
    return review_docx(
        f"Agreement — {short} (v{version})",
        paras,
        tracked_author="Anika Bose",
        comment_author="Kira Malhotra",
        replace_pid=3,
        new_text=f"Version {version}: {key.replace('_', ' ')} confirmed at {val}.",
        comment_text=f"v{version} markup for the flagship {spec.archetype} file.",
        quote=str(val)[:40],
    )


def email_thread_pack(
    spec: MatterSpec,
    *,
    lead_name: str,
    lead_email: str,
    peer_name: str,
    peer_email: str,
    n: int = 5,
) -> list[tuple[str, str, bytes]]:
    from aster_rowe_content import ARCHETYPES, DOMAIN

    arch = ARCHETYPES[spec.archetype]
    key = arch["fact_keys"][0]
    val = spec.params.get(key)
    short = _short(spec.title)
    out: list[tuple[str, str, bytes]] = []
    prev_id = None
    for i in range(n):
        when = days_ago(90 - i * 5)
        subj = f"{short} — correspondence {i + 1}"
        msg_id = f"<{spec.index:04d}-{i}@{DOMAIN}>"
        body = (
            f"Thread update {i + 1} on {spec.title}.\n\n"
            f"Please note the agreed {key.replace('_', ' ')}: {val}.\n\n"
            f"Client: {spec.client}. Counterparty: {spec.opposing}.\n\n"
            f"Regards,\nAster Rowe team"
        )
        sender = (peer_name, peer_email) if i % 2 else (lead_name, lead_email)
        to = [(lead_name, lead_email)] if i % 2 else [(peer_name, peer_email)]
        att = None
        if i % 3 == 0:
            att = (
                f"Attachment — {short[:28]}.docx",
                docx_bytes(
                    f"Attachment to {subj}",
                    [
                        f"Filed beside the email on {spec.title}.",
                        f"{key.replace('_', ' ').title()}: {val}.",
                    ],
                ),
            )
        data = eml_bytes(subj, sender, to, when, body, msg_id, reply_to=prev_id, attachment=att)
        prev_id = msg_id
        out.append((f"{subj[:50]}.eml", EML, data))
    return out


def estimate_corpus_bytes(matters: list) -> dict:
    """Deterministic size estimate for planning / budget checks."""
    rng = random.Random(42)
    total = 0
    files = 0
    emails = 0
    for m in matters:
        if m.doc_count <= 0:
            continue
        pack = matter_document_pack(m, rng=rng)
        total += sum(len(b) for _, _, b, _, _ in pack)
        files += len(pack)
        if m.stage == "Open":
            ep = email_thread_pack(
                m, lead_name="A", lead_email="a@x", peer_name="B", peer_email="b@x", n=5,
            )
            total += sum(len(b) for _, _, b in ep)
            emails += len(ep)
    return {
        "files": files,
        "emails": emails,
        "raw_bytes": total,
        "raw_gb": round(total / 1e9, 3),
        "est_with_overhead_gb": round(total * 2.5 / 1e9, 3),
    }
