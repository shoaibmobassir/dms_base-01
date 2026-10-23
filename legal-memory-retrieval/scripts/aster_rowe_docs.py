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


def matter_document_pack(spec: MatterSpec, *, rng: random.Random | None = None) -> list[tuple]:
    """Return list of (filename, mime, bytes, folder, doc_date) up to spec.doc_count."""
    rng = rng or random.Random(spec.index + 42)
    n = spec.doc_count
    if n <= 0:
        return []

    from aster_rowe_content import ARCHETYPES

    arch = ARCHETYPES[spec.archetype]
    folders = list(arch.get("folders") or (
        "Intake", "Research", "Drafts", "Correspondence", "Hearings", "Closing",
    ))
    short = _short(spec.title)
    client = spec.client
    opposing = spec.opposing or "the counterparty"
    params = spec.params or {}
    draft = spec.draft_params or {}
    today = date.today()
    span = 540
    base = _narrative(spec, params)

    def d_for(i: int) -> date:
        return today - timedelta(days=(i * 17 + rng.randint(0, 6)) % span)

    files: list[tuple] = []

    # --- Fact-bearing draft + execution pairs (gold anchors) ---
    for ki, key in enumerate(arch["fact_keys"]):
        final_val = params.get(key, "n/a")
        draft_val = draft.get(key, final_val)
        draft_name = _support_name(key, short, draft=True)
        files.append((
            draft_name, DOCX,
            docx_bytes(draft_name.replace(".docx", ""), base + [
                "WORKING DRAFT — figures subject to revision and partner review.",
                f"Recorded {key.replace('_', ' ')} in this draft: {draft_val}.",
                "Do not circulate outside the matter team. Compare against the execution set before board papers.",
                f"Open issues: {'; '.join(spec.issues[:2]) if spec.issues else 'as listed in the matter profile'}.",
            ]),
            folders[min(1, len(folders) - 1)], d_for(ki),
        ))
        exec_name = _support_name(key, short, draft=False)
        files.append((
            exec_name, DOCX,
            docx_bytes(exec_name.replace(".docx", ""), base + [
                "EXECUTION SET — agreed figures for filing / signing.",
                f"The {key.replace('_', ' ')} is: {final_val}.",
                "Earlier drafts may show different figures; rely on this execution set unless a later amendment is filed.",
                f"Related facts: {'; '.join((spec.facts or [])[:3])}",
            ]),
            folders[-1] if ki == 0 else folders[min(2, len(folders) - 1)], d_for(ki + 10),
        ))

    # --- Lifecycle documents tied to archetype folders ---
    key0 = arch["fact_keys"][0]
    val0 = params.get(key0)
    lifecycle = [
        (folders[0], f"Engagement letter — {short}.docx", [
            f"We confirm our engagement for {client} on {spec.title}.",
            f"Scope covers the {spec.archetype.replace('_', ' ')} workstream described in the matter profile.",
            "Conflicts were cleared on the firm's records before opening.",
            "Billing and reporting follow the firm's standard engagement terms unless a side letter applies.",
        ]),
        (folders[0], f"Conflict clearance note — {short}.docx", [
            f"Conflict check for {client} versus {opposing}: cleared.",
            "Screens or opposing-team walls, if any, are recorded separately in the access register.",
        ]),
        (folders[min(2, len(folders) - 1)], f"Partner advice — {short}.docx", [
            f"Partner note on strategy for {spec.title}.",
            f"Recommended position on {key0.replace('_', ' ')}: {val0}.",
            "Next steps: align the execution set, update the disclosure pack, and diary the next milestone.",
        ]),
        (folders[min(3, len(folders) - 1)] if len(folders) > 3 else folders[-1],
         f"Letter to client — {short}.docx", [
            "Dear Client,",
            f"Please find the current drafts relating to {spec.title}.",
            f"Kindly confirm the {key0.replace('_', ' ')} of {val0} before we circulate the next mark-up.",
            "Yours faithfully, Aster Rowe Legal LLP",
        ]),
        (folders[min(3, len(folders) - 1)] if len(folders) > 3 else folders[-1],
         f"Letter to opposing counsel — {short}.docx", [
            "Dear Colleagues,",
            f"We act for {client} in {spec.title}.",
            f"Please address correspondence to the undersigned regarding {opposing}.",
            "Yours faithfully,",
        ]),
        (folders[-1], f"Closing checklist — {short}.docx", [
            f"Closing / file checklist for {spec.title}.",
            f"Confirm execution figures, including {key0} = {val0}.",
            "Board approvals, signatures, post-closing filings, and privilege logs as applicable.",
        ]),
        (folders[-1], f"Outcome note — {short}.docx", [
            f"Matter outcome / status: {spec.stage}.",
            f"Client: {client}. Counterparty: {opposing}.",
            *(spec.facts[:4] if spec.facts else [f"Primary figure {key0}: {val0}."]),
        ]),
        (folders[min(1, len(folders) - 1)], f"Research memo — {short}.docx", [
            f"Research for {spec.title} under {params.get('governing_law')}.",
            "Authorities and statutory references are summarised for the matter team; public sources are cited as public.",
            *(f"Issue: {i}" for i in (spec.issues or [])[:3]),
        ]),
    ]
    for i, (folder, name, paras) in enumerate(lifecycle):
        files.append((name, DOCX, docx_bytes(name.replace(".docx", ""), base[:3] + paras),
                      folder, d_for(20 + i)))

    # Quantum / commercial schedule
    claim = params.get("claim_amount") or params.get("consideration") or "n/a"
    rows = [["Item", "Description", "Value", "Notes"],
            ["1", f"Primary figure — {short}", str(claim), "execution"],
            ["2", "Costs reserve", str(50_000 + (spec.index * 1_000) % 400_000), "internal"],
            ["3", "Contingency", str(10_000 + (spec.index * 500) % 80_000), "internal"]]
    for key in arch["fact_keys"]:
        rows.append([key, key.replace("_", " "), str(params.get(key)), "pinned fact"])
    files.append((
        f"Schedule — {short}.xlsx", XLSX, xlsx_bytes("Schedule", rows),
        folders[-1], d_for(40),
    ))

    # Principal agreement (flagships get OOXML review markup)
    agree_paras = base + [
        f"THIS AGREEMENT is made between {client} and {opposing}.",
        "1. Definitions. Capitalised terms have the meanings given in Schedule 1.",
        f"Key commercial term ({key0}): {val0}.",
        f"Dispute resolution: {spec.forum or params.get('forum') or 'as agreed'}.",
        "Schedules and disclosure packs form part of this agreement.",
    ]
    agree_name = f"Agreement — {short}.docx"
    if spec.flagged and "flagship" in str(spec.flagged):
        blob = review_docx(
            agree_name.replace(".docx", ""),
            agree_paras,
            tracked_author="Anika Bose",
            comment_author="Kira Malhotra",
            replace_pid=min(5, len(agree_paras)),
            new_text=(
                f"Key commercial term ({key0}): {val0} "
                f"(confirmed for execution; draft had {draft.get(key0)})."
            ),
            comment_text="Confirm against the execution set before the board pack.",
            quote=str(val0)[:40],
        )
    else:
        blob = docx_bytes(agree_name.replace(".docx", ""), agree_paras)
    files.append((agree_name, DOCX, blob, folders[min(2, len(folders) - 1)], d_for(45)))

    # Pad with folder-rotated working papers
    seen = {r[0] for r in files}
    unique = list(files)
    idx = 1
    while len(unique) < n:
        folder = folders[idx % len(folders)]
        name = f"Working paper — {short} ({idx}).docx"
        if name in seen:
            idx += 1
            continue
        unique.append((
            name, DOCX,
            docx_bytes(name.replace(".docx", ""), base[:4] + [
                f"Working paper {idx} in folder '{folder}'.",
                f"Cross-check {key0}: {val0}.",
                "Internal working paper — not for external circulation.",
            ]),
            folder, d_for(50 + idx),
        ))
        seen.add(name)
        idx += 1

    # Enforce per-matter byte ceiling (drop trailing working papers first)
    out = unique[:n]
    total = sum(len(b) for _, _, b, _, _ in out)
    while total > MAX_PACK_BYTES and len(out) > 12:
        out.pop()
        total = sum(len(b) for _, _, b, _, _ in out)
    if out:
        name, mime, blob, folder = schedule_csv(
            title=spec.title,
            client=client,
            practice=spec.practice,
            opposing=opposing,
            claim=str(params.get("claim_amount") or params.get("consideration") or ""),
            currency=str(params.get("currency") or "USD"),
        )
        use_folder = folder if folder in folders else folders[-1]
        out[-1] = (name, mime, blob, use_folder, d_for(41))
    if any(row[0].lower().endswith(".txt") for row in out):
        raise RuntimeError("dummy pack must not contain a .txt file")
    return out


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
