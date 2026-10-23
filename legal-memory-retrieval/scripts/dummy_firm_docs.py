"""Generate substantive .docx / .xlsx / .csv / .eml bytes for dummy-firm seeding (plan 28).

Seeded matters never include a .txt file. People can still upload .txt; that stays
an upload-policy choice, not something the dummy set contains.
"""
from __future__ import annotations

import csv
import io
import random
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime

from docx import Document
from openpyxl import Workbook

from app.documents import docx_comments
from app.drafting.docx_tracked import apply_tracked_changes


def docx_bytes(title: str, paragraphs: list[str]) -> bytes:
    d = Document()
    d.add_heading(title, level=1)
    for p in paragraphs:
        d.add_paragraph(p)
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def review_docx(
    title: str,
    paragraphs: list[str],
    *,
    tracked_author: str,
    comment_author: str,
    replace_pid: int,
    new_text: str,
    comment_text: str,
    quote: str,
) -> bytes:
    """A .docx with real OOXML tracked changes and comments the Word-review importer reads."""
    base = docx_bytes(title, paragraphs)
    tracked, _stats = apply_tracked_changes(
        base,
        [{"op": "replace", "pid": replace_pid, "text": new_text}],
        author=tracked_author,
        date=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    commented, _ids = docx_comments.write_comments(tracked, [{
        "annotation_id": "dummy-spa-comment-1",
        "parent_id": None,
        "source": "precentis",
        "external_id": None,
        "author": comment_author,
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "text": comment_text,
        "status": "open",
        "quote": quote,
        "pid": replace_pid,
    }])
    return commented


def xlsx_bytes(title: str, rows: list[list[str]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = title[:31]
    for i, row in enumerate(rows, 1):
        for j, val in enumerate(row, 1):
            ws.cell(i, j, val)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def csv_bytes(rows: list[list[str]]) -> bytes:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    return buf.getvalue().encode("utf-8")


def schedule_csv(
    *,
    title: str,
    client: str,
    practice: str,
    opposing: str = "",
    claim: str = "",
    currency: str = "USD",
) -> tuple[str, str, bytes, str]:
    """One data-room CSV for a matter: cap table, chronology, filing index, or checklist.

    Returns (filename, mime, bytes, folder). The filename always ends in .csv.
    """
    short = (title.split("—")[-1].strip() or title).strip()[:48]
    low = f"{practice} {title}".lower()
    mix = sum(ord(c) for c in title) or 1
    figure = claim or str(250_000 + (mix % 80) * 25_000)
    money = currency or "USD"
    party = opposing or "the counterparty"
    if any(k in low for k in ("series", "financing", "subscription", "acquisition", "merger", "spa")):
        name, folder = f"Cap table — {short}.csv", "Corporate"
        rows = [
            ["Holder", "Security", "Shares", "Ownership %", "Notes"],
            [client, "Ordinary", str(8_000_000 + mix % 2_000_000), "64.0", title],
            ["Founders", "Ordinary", str(2_200_000 + mix % 400_000), "18.0", "Subject to vesting"],
            [party, "Series preferred", str(1_400_000 + mix % 300_000), "11.0", f"Consideration {figure} {money}"],
            ["Option pool", "Options", str(900_000 + mix % 100_000), "7.0", "Unissued reserve"],
        ]
    elif "fund" in low:
        name, folder = f"Investor commitments — {short}.csv", "Corporate"
        rows = [
            ["Investor", "Commitment", "Currency", "Close", "Status"],
            [client, figure, money, "First close", "Documented"],
            ["Anchor LP", str(5_000_000 + mix % 1_000_000), money, "First close", "Signed"],
            ["Employees LP", str(750_000 + mix % 50_000), money, "Later close", "Circulating"],
        ]
    elif any(k in low for k in ("employment", "esop", "executive", "staff")):
        name, folder = f"Staff schedule — {short}.csv", "Employment"
        rows = [
            ["Role", "Grade", "Headcount", "Notice", "Notes"],
            ["Counsel", "Senior", str(2 + mix % 3), "3 months", title],
            ["Analyst", "Junior", str(4 + mix % 4), "1 month", client],
            ["Operations", "Support", str(1 + mix % 2), "1 month", "No garden leave"],
        ]
    elif any(k in low for k in ("regulat", "licen", "filing", "authority")):
        name, folder = f"Filing index — {short}.csv", "Regulatory"
        rows = [
            ["Exhibit", "Description", "Date", "Status"],
            ["A", f"Application for {client}", "2025-03-12", "Filed"],
            ["B", f"Correspondence with the authority — {short}", "2025-06-01", "Filed"],
            ["C", f"Figure relied on: {figure} {money}", "2025-09-18", "Internal"],
        ]
    elif any(k in low for k in ("lease", "real estate", "property", "rent")):
        name, folder = f"Rent roll — {short}.csv", "Corporate"
        rows = [
            ["Unit", "Tenant", "Rent", "Currency", "Term end"],
            ["Level 4", client, str(40_000 + mix % 9_000), money, "2028-03-31"],
            ["Level 5", party, str(28_000 + mix % 6_000), money, "2027-11-30"],
            ["Store", "Vacant", "0", money, ""],
        ]
    elif any(k in low for k in ("arbitration", "dispute", "claim", "litigation", "injunction")):
        name, folder = f"Chronology — {short}.csv", "Evidence"
        rows = [
            ["Date", "Event", "Source", "Relevance"],
            ["2024-11-04", f"Engagement for {client}", "Engagement letter", title],
            ["2025-02-18", f"Notice involving {party}", "Correspondence", "Liability"],
            ["2025-08-01", f"Figure stated at {figure} {money}", "Schedule", "Quantum"],
        ]
    else:
        name, folder = f"Closing checklist — {short}.csv", "Closing"
        rows = [
            ["Item", "Owner", "Status", "Notes"],
            ["Board approval", client, "Done", title],
            ["Disclosure letter", party, "In review", f"Figure {figure} {money}"],
            ["Signature pages", "Matter team", "Open", practice or "General"],
        ]
    if not name.lower().endswith(".csv"):
        raise RuntimeError(name)
    return name, "text/csv", csv_bytes(rows), folder


def eml_bytes(subject: str, sender: tuple[str, str], to: list[tuple[str, str]], when: datetime,
              body: str, msg_id: str, *, reply_to: str | None = None,
              attachment: tuple[str, bytes] | None = None) -> bytes:
    m = EmailMessage()
    m["Subject"] = subject
    m["From"] = f"{sender[0]} <{sender[1]}>"
    m["To"] = ", ".join(f"{n} <{a}>" for n, a in to)
    m["Date"] = format_datetime(when)
    m["Message-ID"] = msg_id
    if reply_to:
        m["In-Reply-To"] = reply_to
        m["References"] = reply_to
    m.set_content(body)
    if attachment:
        name, data = attachment
        m.add_attachment(
            data,
            maintype="application",
            subtype="vnd.openxmlformats-officedocument.wordprocessingml.document",
            filename=name,
        )
    return bytes(m)


def matter_document_pack(spec, *, rng: random.Random) -> list[tuple[str, str, bytes, str, object]]:
    """Return list of (filename, mime, bytes, folder_hint, doc_date)."""
    from datetime import date as date_cls

    client = spec.client
    title = spec.title
    claim = spec.claim or "undisclosed"
    currency = spec.currency
    forum = spec.forum or "the competent forum"
    opposing = spec.opposing or "the opposing party"
    files: list[tuple[str, str, bytes, str, date_cls]] = []
    n = spec.doc_count
    if n <= 0:
        return files

    base_paras = [
        f"Matter: {title}.",
        f"Client: {client}.",
        f"Our role: {spec.our_role}.",
        f"Opposing party: {opposing}.",
        f"Forum: {forum}.",
        f"Claim amount: {claim} {currency}." if spec.claim else f"No quantified claim is pleaded.",
        *(spec.facts or []),
        *(f"Legal issue: {i}" for i in (spec.issues or [])),
        "This document is Harbour International Chambers work product prepared for the named client.",
        "Public judgments and regulatory orders, where quoted, are cited as public sources only.",
    ]

    kinds = [
        ("Pleadings", "Statement of claim — {short}.docx", "Pleading",
         ["1. The claimant seeks the relief set out below.",
          "2. The facts giving rise to the claim are as follows.",
          "3. Particulars of loss are particularised in Schedule A."]),
        ("Pleadings", "Defence — {short}.docx", "Pleading",
         ["1. Save as expressly admitted, each allegation is denied.",
          "2. Without prejudice to that denial, the respondent states as follows."]),
        ("Evidence", "Affidavit of {who}.docx", "Evidence",
         ["I, {who}, make oath and say as follows.",
          "1. I am authorised to make this affidavit on behalf of {client}.",
          "2. The facts in paragraphs 1 to 4 of the statement of claim are true to the best of my knowledge."]),
        ("Advice", "Opinion letter — {short}.docx", "Opinion",
         ["Dear Client,",
          "You asked us to advise on the issues summarised below.",
          "In our view, the better reading of the materials supports the position set out in Part B.",
          "Please treat this letter as privileged and confidential."]),
        ("Correspondence", "Letter to opposing counsel — {short}.docx", "Correspondence",
         ["Dear Colleagues,",
          "We act for {client} in the above matter.",
          "Please find enclosed our client's position on the open points.",
          "Yours faithfully,"]),
        ("Correspondence", "Hearing note — {short}.docx", "Hearing note",
         ["Hearing before {forum}.",
          "Appearances as on the record.",
          "The tribunal indicated interest in the quantum methodology at paragraphs 12–18."]),
        ("Transaction documents", "Agreement — {short}.docx", "Agreement",
         ["THIS AGREEMENT is made between {client} and {opposing}.",
          "1. Definitions. Capitalised terms have the meanings given in Schedule 1.",
          "7.2 Indemnity. Cap and survival as negotiated.",
          "9. Governing law and dispute resolution: {forum}."]),
        ("Board", "Board resolution — {short}.docx", "Board paper",
         ["RESOLVED that the Company approve the transaction described in the board paper dated for this meeting.",
          "RESOLVED FURTHER that any director be authorised to execute the transaction documents."]),
        ("Employment", "Employment agreement — {role}.docx", "Employment",
         ["This Employment Agreement is between {client} and the Employee.",
          "1. Role and duties.",
          "2. Remuneration and benefits.",
          "3. Confidentiality and post-termination restrictions."]),
        ("Regulatory", "Regulatory petition — {short}.docx", "Regulatory petition",
         ["IN THE MATTER OF: {title}",
          "The petitioner {client} respectfully submits as under.",
          "Grounds: the impugned decision is contrary to the governing statute and the materials on record."]),
        ("Internal", "Internal memo — {short}.docx", "Internal memo",
         ["From: matter team",
          "Re: {title}",
          "Open points and next steps are listed below. Figures must match the pleadings and the disclosure set."]),
    ]

    short = title.split("—")[-1].strip()[:40]
    who = rng.choice(["A. Sharma", "M. Okonkwo", "L. Berg", "S. Patel", "J. Novak"])
    role = rng.choice(["Counsel", "Analyst", "Director of Operations"])
    ctx = {"short": short, "who": who, "client": client, "opposing": opposing, "forum": forum,
           "title": title, "role": role}

    today = date_cls.today()
    span_days = 540  # ~18 months

    def _date_for(i: int) -> date_cls:
        return today - timedelta(days=(i * 17 + rng.randint(0, 6)) % span_days)

    for i, (folder, name_t, _cls, extra) in enumerate(kinds[: min(len(kinds), max(6, n // 3))]):
        name = name_t.format(**ctx)
        paras = [p.format(**ctx) for p in (base_paras + extra)]
        files.append((name, "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                      docx_bytes(name.replace(".docx", ""), paras), folder, _date_for(i)))

    while len(files) < n:
        folder, name_t, _cls, extra = kinds[len(files) % len(kinds)]
        idx = len(files) + 1
        name = name_t.format(**ctx).replace(".docx", f" ({idx}).docx")
        paras = [p.format(**ctx) for p in (base_paras[:6] + extra + [f"Working draft number {idx}."])]
        files.append((name, "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                      docx_bytes(name.replace(".docx", ""), paras), folder, _date_for(idx)))

    if n >= 10:
        rows = [["Item", "Description", "Amount", "Currency"],
                ["1", f"Claim quantum — {short}", str(claim), currency],
                ["2", "Costs reserve", str(rng.randint(50_000, 500_000)), currency],
                ["3", "Interest estimate", str(rng.randint(10_000, 80_000)), currency]]
        files.append((f"Quantum schedule — {short}.xlsx",
                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                      xlsx_bytes("Quantum", rows), "Evidence", _date_for(n)))

    # Ten agreements across the pack carry OOXML review markup from a second author.
    marked = 0
    for i, (name, mime, blob, folder, doc_date) in enumerate(files):
        if marked >= 10:
            break
        if not name.startswith("Agreement —") or not name.endswith(".docx"):
            continue
        paras = [
            f"THIS AGREEMENT is made between {client} and {opposing}.",
            "1. Definitions. Capitalised terms have the meanings given in Schedule 1.",
            "7.2 Indemnity. Cap and survival as negotiated.",
            f"9. Governing law and dispute resolution: {forum}.",
        ]
        files[i] = (
            name, mime,
            review_docx(
                name.replace(".docx", ""),
                paras,
                tracked_author="Priya Menon",
                comment_author="Helena Voss",
                replace_pid=3,  # heading is pid 0; body paras 1..
                new_text="7.2 Indemnity. Cap at 60% of the purchase consideration; survival 18 months.",
                comment_text="Confirm the indemnity figure against paragraph 7.2 of the disclosure schedule.",
                quote="Cap and survival as negotiated",
            ),
            folder, doc_date,
        )
        marked += 1

    out = files[:n]
    if out:
        name, mime, blob, folder = schedule_csv(
            title=title,
            client=client,
            practice=getattr(spec, "practice", "") or "",
            opposing=opposing,
            claim=str(claim or ""),
            currency=currency or "USD",
        )
        out[-1] = (name, mime, blob, folder, _date_for(n))
    if any(row[0].lower().endswith(".txt") for row in out):
        raise RuntimeError("dummy pack must not contain a .txt file")
    return out


def acme_special_docs() -> list[tuple[str, str, bytes, str, object]]:
    """Flagship Acme documents with consistent figures and real Word review markup."""
    from datetime import date as date_cls

    spa_paras = [
        "Parties: Acme Technologies Private Limited (Company) and the Series B Investors.",
        "Purchase consideration: INR 185 crore.",
        "Clause 7.2 (Indemnity cap): the Investors propose a cap at 100% of the purchase consideration; "
        "the seller's counsel has proposed 25%.",
        "Clause 7.5 (Time limit for claims): 18 months from Closing for general warranties; 36 months for tax "
        "(seller proposes 12 months for general warranties).",
        "Clause 9.1 (Conditions precedent): include receipt of the FC-TRS acknowledgement from the authorised dealer bank.",
        "Schedule 3 (Disclosure): seller to disclose the pending GST demand of INR 18.4 lakh against the Company.",
        "Closing is targeted for 31 October 2026.",
        "Governing law: India. Disputes: NCLT Bengaluru (if invoked).",
    ]
    # Heading = pid 0; clause 7.2 paragraph is pid 3.
    spa = review_docx(
        "Share Purchase Agreement — Acme Technologies Series B",
        spa_paras,
        tracked_author="Priya Menon",
        comment_author="Helena Voss",
        replace_pid=3,
        new_text=(
            "Clause 7.2 (Indemnity cap): the Investors propose a cap at 100% of the purchase consideration; "
            "Harbour's markup (Priya Menon) discusses 60%; the seller's counsel has proposed 25%."
        ),
        comment_text="Please confirm the figure against paragraph 7.2 and the disclosure schedule GST line.",
        quote="the seller's counsel has proposed 25%",
    )
    disclosure = docx_bytes(
        "Disclosure Schedule — Acme Technologies Series B",
        [
            "Open items as at 14 October 2026:",
            "1. GST demand of INR 18.4 lakh — documents requested from the Company.",
            "2. Lease renewal for the Whitefield office.",
            "3. ESOP grants made after the Series A; pool increase from 8% to 12% under separate pending matter.",
            "FC-TRS to be filed with the AD bank within 60 days of the consideration arriving.",
        ],
    )
    board = docx_bytes(
        "Board resolution — approve Series B documents",
        [
            "RESOLVED that the Company approve the Series B preferred share subscription for INR 185 crore.",
            "RESOLVED FURTHER that the indemnity discussions proceed on the basis set out in the Share Purchase Agreement.",
            "Closing target: 31 October 2026.",
        ],
    )
    return [
        ("Share Purchase Agreement.docx",
         "application/vnd.openxmlformats-officedocument.wordprocessingml.document", spa, "Transaction documents",
         date_cls.today() - timedelta(days=45)),
        ("Disclosure Schedule.docx",
         "application/vnd.openxmlformats-officedocument.wordprocessingml.document", disclosure, "Transaction documents",
         date_cls.today() - timedelta(days=40)),
        ("Board resolution — Series B.docx",
         "application/vnd.openxmlformats-officedocument.wordprocessingml.document", board, "Board",
         date_cls.today() - timedelta(days=38)),
    ]


def spa_version_docx(version: int) -> bytes:
    """Later SPA versions keep OOXML tracked changes (not plain-text bodies)."""
    base_cap = {2: "40%", 3: "50%", 4: "60%"}.get(version, "60%")
    paras = [
        "Parties: Acme Technologies Private Limited (Company) and the Series B Investors.",
        "Purchase consideration: INR 185 crore.",
        f"Clause 7.2 (Indemnity cap): active negotiation — Harbour mark-up at {base_cap}; seller still at 25%.",
        "Clause 7.5 (Time limit for claims): 18 months from Closing for general warranties; 36 months for tax.",
        "Closing is targeted for 31 October 2026.",
        f"Version {version} negotiation markup — indemnity discussions ongoing.",
    ]
    return review_docx(
        f"Share Purchase Agreement — Acme Technologies Series B (v{version})",
        paras,
        tracked_author="Priya Menon",
        comment_author="Helena Voss",
        replace_pid=3,
        new_text=(
            f"Clause 7.2 (Indemnity cap): Harbour proposes {base_cap} of the purchase consideration; "
            "seller's counsel remains at 25%."
        ),
        comment_text=f"v{version}: can we land between {base_cap} and seller's 25% before the board pack?",
        quote=f"Harbour proposes {base_cap} of the purchase consideration",
    )


def days_ago(n: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=n)


def days_ahead(n: int) -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=n)
