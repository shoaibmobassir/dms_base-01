"""Demo-firm documents that read and print like the real thing (plan 33 §5).

Each builder takes a ``Ctx`` (the matter's facts) and returns a .docx laid out the way a firm would issue it: A4, firm
styles, numbered clauses with hanging indents, defined terms in bold, tables, a header with the privilege marking, a
footer with the reference and "Page X of Y", court and tribunal title blocks, cover pages, execution blocks and
statements of truth. Content is deterministic for a given context, so a reseed makes the same files.

Only python-docx and openpyxl are used; the PDF copies of executed and filed documents are made by the seed through
the same converter the viewer uses.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# ── the matter's facts ───────────────────────────────────────────────────────

@dataclass
class Ctx:
    firm: str
    firm_city: str
    client: str
    matter_title: str
    matter_ref: str
    lead: str
    team: list[str]
    when: date
    opposing: str | None = None
    forum: str | None = None
    currency: str = "USD"
    amount: str | None = None  # digits, or words such as "185 crore"
    our_role: str = "Counsel for the claimant"
    facts: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    governing_law: str = "England and Wales"
    short: str = ""

    @property
    def client_short(self) -> str:
        return _short_name(self.client)

    @property
    def other(self) -> str:
        return self.opposing or "the Counterparty"

    @property
    def other_short(self) -> str:
        return _short_name(self.opposing) if self.opposing else "the Counterparty"

    @property
    def money(self) -> str:
        if not self.amount:
            return f"an amount to be agreed in {self.currency}"
        return f"{self.currency} {_group(self.amount)}"

    @property
    def we_claim(self) -> bool:
        return "respondent" not in self.our_role.lower() and "defendant" not in self.our_role.lower()

    @property
    def associate(self) -> str:
        return next((t for t in self.team if t != self.lead), self.lead)


def _group(amount: str) -> str:
    return f"{int(amount):,}" if amount.isdigit() else amount


def _short_name(name: str | None) -> str:
    if not name:
        return ""
    words = re.sub(r"\b(Private|Pvt\.?|Limited|Ltd\.?|LLP|LLC|Inc\.?|Pte\.?|AG|plc|S\.A\.|GmbH|B\.V\.)\b", "", name).split()
    return " ".join(words[:2]).strip(" ,") or name


def long_date(d: date) -> str:
    return f"{d.day} {d.strftime('%B %Y')}"


# ── the page ─────────────────────────────────────────────────────────────────

_MARK = re.compile(r"(\*\*[^*]+\*\*|\*[^*]+\*)")


def _field(run, instr: str) -> None:
    """A Word field (PAGE, NUMPAGES) inside ``run``: Word and LibreOffice fill it when the page is laid out."""
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    text = OxmlElement("w:instrText")
    text.set(qn("xml:space"), "preserve")
    text.text = instr
    sep = OxmlElement("w:fldChar")
    sep.set(qn("w:fldCharType"), "separate")
    shown = OxmlElement("w:t")
    shown.text = "1"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    for el in (begin, text, sep, shown, end):
        run._r.append(el)


def _right_tab_only(p) -> None:
    """Header/footer line: text on the left, the rest flush right at the text margin. The template's own header and
    footer styles carry centre and right stops set for US Letter, which would catch the tab first."""
    tabs = p.paragraph_format.tab_stops
    tabs.add_tab_stop(Cm(8.255), alignment=WD_TAB_ALIGNMENT.CLEAR)
    tabs.add_tab_stop(Cm(16.51), alignment=WD_TAB_ALIGNMENT.CLEAR)
    tabs.add_tab_stop(Cm(15.92), alignment=WD_TAB_ALIGNMENT.RIGHT)


def _borders(table, size: int = 4) -> None:
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), str(size))
        el.set(qn("w:color"), "808080")
        borders.append(el)
    tbl_pr.append(borders)


def _shade(cell, hex_fill: str) -> None:
    pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    pr.append(shd)


class Drafter:
    """One document on firm paper. Text may mark **bold** (defined terms) and *italic* (case names)."""

    def __init__(self, ctx: Ctx, label: str, *, marking: str | None = "PRIVILEGED & CONFIDENTIAL",
                 line: float = 1.15, font: str = "Times New Roman", size: int = 12):
        self.ctx = ctx
        self.doc = Document()
        sec = self.doc.sections[0]
        sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
        sec.top_margin = sec.bottom_margin = Cm(2.54)
        sec.left_margin = sec.right_margin = Cm(2.54)
        sec.header_distance = sec.footer_distance = Cm(1.25)
        normal = self.doc.styles["Normal"]
        normal.font.name = font
        normal.font.size = Pt(size)
        normal.element.rPr.rFonts.set(qn("w:eastAsia"), font)
        pf = normal.paragraph_format
        pf.space_after = Pt(6)
        pf.line_spacing = line
        for name in ("Heading 1", "Heading 2", "Title"):
            st = self.doc.styles[name]
            st.font.name = font
            st.font.color.rgb = RGBColor(0, 0, 0)
            fonts = st.element.rPr.rFonts
            fonts.set(qn("w:eastAsia"), font)
            # The template's headings follow the theme font (a sans face); the firm's style is one serif throughout.
            for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
                fonts.attrib.pop(qn(attr), None)
        self.doc.styles["Heading 1"].font.size = Pt(size)
        self.doc.styles["Heading 2"].font.size = Pt(size)
        self._page_furniture(sec, label, marking)

    def _page_furniture(self, sec, label: str, marking: str | None) -> None:
        head = sec.header.paragraphs[0]
        head.text = ""
        _right_tab_only(head)
        r = head.add_run(self.ctx.firm)
        r.font.size = Pt(9)
        r.font.small_caps = True
        if marking:
            r = head.add_run(f"\t{marking}")
            r.font.size = Pt(8)
            r.bold = True
        foot = sec.footer.paragraphs[0]
        _right_tab_only(foot)
        r = foot.add_run(f"{self.ctx.matter_ref} · {label}")
        r.font.size = Pt(8)
        r = foot.add_run("\tPage ")
        r.font.size = Pt(8)
        for instr, after in (("PAGE", " of "), ("NUMPAGES", "")):
            r = foot.add_run()
            r.font.size = Pt(8)
            _field(r, instr)
            if after:
                foot.add_run(after).font.size = Pt(8)

    # text
    def _runs(self, p, text: str, *, bold: bool = False, italic: bool = False, size: int | None = None) -> None:
        for piece in _MARK.split(text):
            if not piece:
                continue
            if piece.startswith("**"):
                run = p.add_run(piece[2:-2])
                run.bold = True
            elif piece.startswith("*"):
                run = p.add_run(piece[1:-1])
                run.italic = True
            else:
                run = p.add_run(piece)
                run.bold = bold or None
            if italic:
                run.italic = True
            if size:
                run.font.size = Pt(size)

    def para(self, text: str = "", *, align: str = "justify", bold: bool = False, italic: bool = False,
             indent: float = 0, first: float = 0, after: float = 6, before: float = 0, size: int | None = None,
             keep: bool = False):
        p = self.doc.add_paragraph()
        p.alignment = {"justify": WD_ALIGN_PARAGRAPH.JUSTIFY, "center": WD_ALIGN_PARAGRAPH.CENTER,
                       "left": WD_ALIGN_PARAGRAPH.LEFT, "right": WD_ALIGN_PARAGRAPH.RIGHT}[align]
        f = p.paragraph_format
        f.left_indent = Cm(indent) if indent else None
        f.first_line_indent = Cm(first) if first else None
        f.space_after, f.space_before = Pt(after), Pt(before)
        f.keep_with_next = keep or None
        self._runs(p, text, bold=bold, italic=italic, size=size)
        return p

    def center(self, text: str, *, bold: bool = True, size: int | None = None, after: float = 6, caps: bool = True):
        return self.para(text.upper() if caps else text, align="center", bold=bold, size=size, after=after)

    def heading(self, text: str, *, number: str | None = None):
        p = self.doc.add_paragraph(style="Heading 1")
        p.paragraph_format.space_before = Pt(12)
        p.paragraph_format.space_after = Pt(6)
        p.paragraph_format.keep_with_next = True
        if number:
            p.paragraph_format.left_indent = Cm(1.25)
            p.paragraph_format.first_line_indent = Cm(-1.25)
            p.add_run(f"{number}\t").bold = True
        p.add_run(text.upper()).bold = True
        return p

    def clause(self, number: str, text: str, *, heading: str | None = None, level: int = 1):
        """A numbered paragraph with a hanging indent: 1. / 1.1 / (a) / (i)."""
        indent = {1: 1.25, 2: 1.25, 3: 2.5, 4: 3.75}[level]
        hang = 1.25
        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        f = p.paragraph_format
        f.left_indent = Cm(indent)
        f.first_line_indent = Cm(-hang)
        f.tab_stops.add_tab_stop(Cm(indent))
        f.space_after = Pt(6)
        p.add_run(f"{number}\t").bold = level == 1
        if heading:
            p.add_run(f"{heading}. ").bold = True
        self._runs(p, text)
        return p

    def items(self, entries: list[str], *, start: int = 0, style: str = "alpha", level: int = 3) -> None:
        for i, text in enumerate(entries, start):
            label = f"({'abcdefghijklmnopqrstuvwxyz'[i]})" if style == "alpha" else f"({_roman(i + 1)})"
            self.clause(label, text, level=level)

    def table(self, header: list[str], rows: list[list[str]], widths: list[float] | None = None, *, size: int = 10) -> None:
        t = self.doc.add_table(rows=1, cols=len(header))
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        _borders(t)
        for i, h in enumerate(header):
            cell = t.rows[0].cells[i]
            cell.text = ""
            run = cell.paragraphs[0].add_run(h)
            run.bold = True
            run.font.size = Pt(size)
            _shade(cell, "E7E6E6")
        for row in rows:
            cells = t.add_row().cells
            for i, value in enumerate(row):
                cells[i].text = ""
                self._runs(cells[i].paragraphs[0], str(value), size=size)
                cells[i].paragraphs[0].paragraph_format.space_after = Pt(2)
        if widths:
            for row in t.rows:
                for i, w in enumerate(widths):
                    row.cells[i].width = Cm(w)
        self.doc.add_paragraph().paragraph_format.space_after = Pt(2)

    def signatures(self, blocks: list[tuple[str, str, str]], *, intro: str | None = None) -> None:
        """Execution blocks: (party, signatory, capacity)."""
        if intro:
            self.para(intro, keep=True)
        for party, who, capacity in blocks:
            self.para(f"**SIGNED** by {who}, {capacity}, for and on behalf of **{party}**", align="left", before=12, keep=True)
            self.para("…………………………………………………", align="left", before=18, after=0, keep=True)
            self.para(f"{who}\n{capacity}", align="left", after=12)

    def page_break(self) -> None:
        self.doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    def landscape_section(self) -> None:
        sec = self.doc.add_section(WD_SECTION.NEW_PAGE)
        sec.orientation = 1
        sec.page_width, sec.page_height = Cm(29.7), Cm(21.0)

    def bytes(self) -> bytes:
        out = io.BytesIO()
        self.doc.save(out)
        return out.getvalue()


def _roman(n: int) -> str:
    return {1: "i", 2: "ii", 3: "iii", 4: "iv", 5: "v", 6: "vi", 7: "vii", 8: "viii", 9: "ix", 10: "x"}[n]


# ── shared parts ─────────────────────────────────────────────────────────────

def _letterhead(d: Drafter, to: list[str], *, ref_line: str, via: str = "By email") -> None:
    c = d.ctx
    d.para(f"**{c.firm}**", align="right", after=0)
    d.para(c.firm_city, align="right", after=18)
    for line in to:
        d.para(line, align="left", after=0)
    d.para("", after=6)
    d.para(f"Our ref: {c.matter_ref}/{_initials(c.lead)}", align="left", after=0)
    d.para(ref_line, align="left", after=0)
    d.para(long_date(c.when), align="left", after=0)
    d.para(via, align="left", italic=True, after=12)


def _initials(name: str) -> str:
    return "".join(w[0] for w in name.split() if w[:1].isalpha()).upper()


def _sign_off(d: Drafter, *, firm: bool = True) -> None:
    c = d.ctx
    d.para("Yours faithfully," if firm else "Yours sincerely,", align="left", before=6, after=30, keep=True)
    d.para(f"**{c.firm}**" if firm else f"**{c.lead}**", align="left", after=0)
    if not firm:
        d.para(f"Partner, {c.firm}", align="left")


def _facts(c: Ctx, default: str) -> list[str]:
    return [f.rstrip(".") + "." for f in c.facts] or [default]


def _issue(c: Ctx, i: int = 0, default: str = "the construction of the operative provisions") -> str:
    return c.issues[i] if len(c.issues) > i else default


def _court_heading(d: Drafter, *, title: str, claim_no: str) -> None:
    c = d.ctx
    forum = c.forum or "the High Court"
    d.para(f"Claim No. {claim_no}", align="right", bold=True, after=12)
    d.center(f"IN THE {forum}" if not forum.lower().startswith("the ") else f"IN {forum}", after=18)
    d.center("BETWEEN:", bold=True, after=12, caps=True)
    claimant, defendant = (c.client, c.other) if c.we_claim else (c.other, c.client)
    d.center(claimant, after=0)
    d.para("Claimant", align="right", italic=True, after=12)
    d.center("— and —", bold=False, after=12, caps=False)
    d.center(defendant, after=0)
    d.para("Defendant", align="right", italic=True, after=18)
    d.para("_" * 60, align="center", after=0)
    d.center(title, size=14, after=0)
    d.para("_" * 60, align="center", after=18)


def _tribunal_heading(d: Drafter, *, title: str, case_no: str) -> None:
    c = d.ctx
    forum = c.forum or "an arbitral tribunal"
    d.center(f"IN THE MATTER OF AN ARBITRATION UNDER THE RULES OF {forum}", after=6)
    d.center(f"{forum} Case No. {case_no}", bold=False, caps=False, after=18)
    d.center("BETWEEN", after=12)
    claimant, respondent = (c.client, c.other) if c.we_claim else (c.other, c.client)
    d.center(claimant, after=0)
    d.para("Claimant", align="center", italic=True, after=12)
    d.center("and", bold=False, caps=False, after=12)
    d.center(respondent, after=0)
    d.para("Respondent", align="center", italic=True, after=18)
    d.para("_" * 60, align="center", after=0)
    d.center(title, size=14, after=0)
    d.para("_" * 60, align="center", after=18)


_INSTITUTIONS = ("SIAC", "ICC", "LCIA", "PCA", "ICSID", "HKIAC", "SCC", "DIAC", "MCIA", "UNCITRAL")


def is_arbitral(c: Ctx) -> bool:
    forum = c.forum or ""
    return "arbitra" in forum.lower() or any(k in forum for k in _INSTITUTIONS)


def _caption(d: Drafter, title: str) -> None:
    """Court or tribunal title block, whichever the matter's forum calls for."""
    if is_arbitral(d.ctx):
        _tribunal_heading(d, title=title, case_no=_case_no(d.ctx, "ARB"))
    else:
        _court_heading(d, title=title, claim_no=_case_no(d.ctx, "CL"))


def _respondent_word(c: Ctx) -> str:
    return "Respondent" if is_arbitral(c) else "Defendant"


def _case_no(c: Ctx, prefix: str) -> str:
    digits = re.sub(r"\D", "", c.matter_ref)[-5:] or "00001"
    return f"{prefix}-{c.when.year}-{digits}"


# ── engagement and intake ────────────────────────────────────────────────────

def engagement_letter(c: Ctx) -> bytes:
    d = Drafter(c, "Engagement letter")
    _letterhead(d, [f"The Board of Directors", c.client], ref_line=f"Re: {c.matter_title} — terms of engagement")
    d.para("Dear Sirs,", align="left")
    d.para(f"**{c.matter_title.upper()}**", align="left")
    d.clause("1.", f"Thank you for instructing {c.firm} (the **\"Firm\"**) in connection with {c.short or c.matter_title} "
                   f"(the **\"Matter\"**). This letter and the enclosed Standard Terms of Business set out the basis on "
                   "which we will act. Please read them carefully.", heading="Introduction")
    d.clause("2.", f"Our client is {c.client} (the **\"Client\"**). We will act for no other person in the Matter. "
                   + ("We have conducted conflict checks and have identified no conflict of interest." ),
             heading="Client")
    d.clause("3.", "The scope of our engagement is:", heading="Scope")
    d.items([f"advising the Client on {_issue(c, 0)};",
             "reviewing and negotiating the principal documents and correspondence;",
             "attending meetings and calls with the Client and its other advisers as required; and",
             "such other work as the Client may request and we agree to undertake in writing."])
    d.clause("4.", "Our engagement does not extend to tax, accounting or the laws of any jurisdiction other than "
                   f"{c.governing_law}, save as expressly agreed.", heading="Exclusions")
    d.clause("5.", f"{c.lead} will be the partner responsible for the Matter, assisted by {c.associate}. "
                   "We may involve other lawyers of the Firm where appropriate.", heading="Staffing")
    d.clause("6.", "Our fees will be charged on the basis of time spent at the hourly rates in the Schedule. "
                   "We will provide an estimate before any significant phase of work and will tell you promptly if "
                   "it is likely to be exceeded.", heading="Fees")
    d.clause("7.", "Communications between us are confidential and, where the law allows, privileged. We will hold "
                   "documents in accordance with our records policy and any legal hold you ask us to observe.",
             heading="Confidentiality")
    d.clause("8.", "Please countersign and return a copy of this letter to confirm your agreement.", heading="Acceptance")
    _sign_off(d, firm=False)
    d.page_break()
    d.center("SCHEDULE — HOURLY RATES", after=12)
    d.table(["Grade", "Hourly rate", "Notes"], [
        ["Partner", f"{c.currency} 950", "Lead and strategy"],
        ["Counsel", f"{c.currency} 780", "Specialist input"],
        ["Senior associate", f"{c.currency} 620", "Day-to-day conduct"],
        ["Associate", f"{c.currency} 450", "Drafting and research"],
        ["Paralegal", f"{c.currency} 210", "Bundles, filings and records"],
    ], [5, 4, 7])
    d.para("Countersigned for and on behalf of the Client:", before=24, keep=True)
    d.para("…………………………………………  Name:                      Date:", align="left", before=18)
    return d.bytes()


def conflict_memo(c: Ctx) -> bytes:
    d = Drafter(c, "Conflict clearance memo", marking="INTERNAL — RISK")
    d.center("Conflict clearance memorandum", after=12)
    d.table(["", ""], [
        ["To", "Risk & Compliance"], ["From", c.lead], ["Date", long_date(c.when)],
        ["Prospective client", c.client], ["Matter", c.matter_title],
        ["Adverse / interested parties", c.opposing or "None identified at intake"],
    ], [5, 11])
    d.heading("Searches run", number="1.")
    d.clause("1.1", f"Names searched against the client, matter and adverse-party records: {c.client}"
                    + (f"; {c.opposing}" if c.opposing else "") + "; their parents and principal subsidiaries.")
    d.clause("1.2", "Results: no current matter acting against the prospective client; no matter acting for an adverse "
                    "party in a related transaction or dispute.")
    d.heading("Assessment", number="2.")
    d.clause("2.1", "No actual or potential conflict has been identified. No information barrier is required.")
    d.clause("2.2", "Recommendation: accept the instruction, subject to completion of client due diligence.")
    d.para(f"{c.lead}", align="left", before=24, after=0)
    d.para("Partner", align="left", italic=True)
    return d.bytes()


# ── transactions ─────────────────────────────────────────────────────────────

def term_sheet(c: Ctx) -> bytes:
    d = Drafter(c, "Term sheet", marking="SUBJECT TO CONTRACT")
    d.center("Indicative term sheet", size=14, after=0)
    d.center(c.short or c.matter_title, bold=False, caps=False, after=12)
    d.para("This term sheet summarises the principal terms of the proposed transaction. Save for the paragraphs headed "
           "Confidentiality, Exclusivity, Costs and Governing law, it is not legally binding.", italic=True)
    d.table(["Term", "Proposal"], [
        ["Parties", f"{c.client} (the **Company**) and {c.other} (the **Investor**)"],
        ["Transaction", _facts(c, "Subscription for new shares in the Company.")[0]],
        ["Consideration", c.money],
        ["Use of proceeds", "Working capital and the expansion plan in the business plan dated " + long_date(c.when - timedelta(days=30))],
        ["Conditions", "Satisfactory due diligence; board and shareholder approvals; regulatory filings; no material adverse change"],
        ["Warranties", "Customary title, capacity, business and tax warranties, disclosed against in a disclosure letter"],
        ["Indemnities", f"Specific indemnities for known matters; {_issue(c, 0, 'cap to be agreed')}"],
        ["Board", "Investor to appoint one director and one observer"],
        ["Investor protections", "Reserved matters, pre-emption, information rights, tag-along and drag-along"],
        ["Exclusivity", "60 days from signature of this term sheet"],
        ["Costs", "Each party bears its own costs"],
        ["Governing law", c.governing_law],
    ], [4.5, 11.5])
    d.signatures([(c.client, "Authorised signatory", "Director"), (c.other, "Authorised signatory", "Partner")],
                 intro="Acknowledged as a fair summary of the parties' current intentions:")
    return d.bytes()


def subscription_agreement(c: Ctx, *, version: int = 3, executed: bool = False) -> bytes:
    label = "Subscription agreement" + ("" if executed else f" — draft {version}")
    d = Drafter(c, label, marking=None if executed else f"DRAFT ({version}) — {long_date(c.when)} — SUBJECT TO CONTRACT")
    for _ in range(4):
        d.para("")
    d.center(f"Dated {long_date(c.when)}" if executed else "Dated                                    20[  ]", bold=False, caps=False, after=36)
    d.center(c.client, after=6)
    d.center("(as the Company)", bold=False, caps=False, after=12)
    d.center(c.other, after=6)
    d.center("(as the Investor)", bold=False, caps=False, after=48)
    d.para("_" * 50, align="center", after=6)
    d.center("Share subscription agreement", size=16, after=6)
    d.center(f"relating to {c.short or c.matter_title}", bold=False, caps=False, after=6)
    d.para("_" * 50, align="center", after=48)
    d.center(c.firm, bold=False, caps=False, size=10, after=0)
    d.center(c.firm_city, bold=False, caps=False, size=10)
    d.page_break()
    d.center("Contents", after=12)
    d.table(["Clause", "Heading"], [[str(i), h] for i, h in enumerate([
        "Definitions and interpretation", "Subscription", "Conditions", "Completion", "Warranties", "Indemnities",
        "Limitations", "Confidentiality", "Termination", "Notices", "Governing law and disputes"], 1)]
            + [["Schedule 1", "The Subscription Shares"], ["Schedule 2", "Warranties"]], [3, 13])
    d.page_break()
    d.para(f"**THIS AGREEMENT** is dated {long_date(c.when) if executed else '[●]'}", align="left")
    d.para("**BETWEEN:**", align="left")
    d.clause("(1)", f"**{c.client.upper()}**, a company incorporated under the laws of its jurisdiction of incorporation "
                    "whose registered office is as stated in the register (the **\"Company\"**); and")
    d.clause("(2)", f"**{c.other.upper()}** (the **\"Investor\"**).")
    d.para("**BACKGROUND:**", align="left", before=6)
    d.clause("(A)", _facts(c, "The Company wishes to raise new capital.")[0])
    d.clause("(B)", f"The Investor has agreed to subscribe for the Subscription Shares for {c.money} on the terms of this agreement.")
    d.heading("Definitions and interpretation", number="1.")
    d.clause("1.1", "In this agreement:", level=2)
    for term, meaning in [
        ("Business Day", "a day other than a Saturday, Sunday or public holiday on which banks are open for business"),
        ("Completion", "completion of the subscription in accordance with clause 4"),
        ("Conditions", "the conditions set out in clause 3.1"),
        ("Disclosure Letter", "the letter from the Company to the Investor dated the date of this agreement"),
        ("Long Stop Date", f"{long_date(c.when + timedelta(days=90))}"),
        ("Subscription Price", c.money),
        ("Subscription Shares", "the shares described in Schedule 1"),
        ("Warranties", "the warranties in Schedule 2"),
    ]:
        d.para(f"**\"{term}\"** means {meaning};", indent=2.5)
    d.clause("1.2", "Clause and Schedule headings do not affect interpretation. A reference to a statute includes it as "
                    "amended or re-enacted.", level=2)
    d.heading("Subscription", number="2.")
    d.clause("2.1", "Subject to the Conditions, the Investor shall subscribe for, and the Company shall allot and issue, "
                    "the Subscription Shares at the Subscription Price.", level=2)
    d.clause("2.2", "The Subscription Shares shall rank pari passu with the existing shares of the same class.", level=2)
    d.heading("Conditions", number="3.")
    d.clause("3.1", "Completion is conditional on:", level=2)
    d.items(["the passing of the shareholder resolutions in the agreed form;",
             "all necessary regulatory filings having been made and any required approvals obtained; and",
             "no breach of the Warranties having occurred that would entitle the Investor to terminate."])
    d.clause("3.2", "If the Conditions are not satisfied or waived by the Long Stop Date, either party may terminate this "
                    "agreement by notice.", level=2)
    d.heading("Completion", number="4.")
    d.clause("4.1", "Completion shall take place electronically on the fifth Business Day after the last Condition is "
                    "satisfied.", level=2)
    d.clause("4.2", "At Completion the Investor shall pay the Subscription Price to the Company's account and the "
                    "Company shall deliver duly executed share certificates and updated registers.", level=2)
    d.heading("Warranties", number="5.")
    d.clause("5.1", "The Company warrants to the Investor that each Warranty is true and accurate at the date of this "
                    "agreement and at Completion, save as fairly disclosed in the Disclosure Letter.", level=2)
    d.heading("Indemnities", number="6.")
    cap = {1: "100 per cent.", 2: "50 per cent.", 3: "35 per cent."}.get(version, "35 per cent.")
    d.clause("6.1", "The Company shall indemnify the Investor against all losses arising from any breach of the "
                    "Warranties relating to title, capacity or tax.", level=2)
    d.clause("6.2", f"The aggregate liability of the Company under clause 6.1 shall not exceed {cap} of the Subscription "
                    f"Price (the **\"Cap\"**).", level=2)
    d.heading("Limitations", number="7.")
    d.clause("7.1", "No claim may be brought unless notified within 24 months after Completion (seven years for tax).", level=2)
    d.clause("7.2", "The Company is not liable for a claim to the extent the matter was fairly disclosed.", level=2)
    d.heading("Confidentiality", number="8.")
    d.clause("8.1", "Each party shall keep the terms of this agreement confidential, save as required by law or a "
                    "regulator.", level=2)
    d.heading("Termination", number="9.")
    d.clause("9.1", "The Investor may terminate this agreement before Completion if any Warranty is or becomes "
                    "materially untrue.", level=2)
    d.heading("Notices", number="10.")
    d.clause("10.1", "Notices shall be in writing and delivered by hand or email to the addresses notified by each party.", level=2)
    d.heading("Governing law and disputes", number="11.")
    d.clause("11.1", f"This agreement is governed by the law of {c.governing_law}.", level=2)
    d.clause("11.2", f"Any dispute shall be resolved by {c.forum or 'the courts of ' + c.governing_law}.", level=2)
    d.page_break()
    d.center("Schedule 1 — The Subscription Shares", after=12)
    d.table(["Investor", "Class", "Number", "Subscription Price"],
            [[c.other, "Series preferred", "[●]" if not executed else "1,250,000", c.money]], [5.5, 3.5, 3, 4])
    d.center("Schedule 2 — Warranties", after=12)
    for i, w in enumerate(["The Company is duly incorporated and has power to enter into this agreement.",
                           "The Subscription Shares will be free from encumbrances.",
                           "The accounts give a true and fair view of the Company's financial position.",
                           "The Company is not party to any litigation that is material to its business.",
                           "The Company has complied with all applicable laws in all material respects.",
                           "All tax returns have been filed and all tax paid when due."], 1):
        d.clause(f"{i}.", w)
    d.page_break()
    d.center("Execution", after=12)
    d.signatures([(c.client, "Director" if not executed else _signatory(c.client), "Director"),
                  (c.other, "Authorised signatory" if not executed else _signatory(c.other), "Authorised signatory")],
                 intro="This agreement has been entered into on the date stated at the beginning of it.")
    return d.bytes()


def _signatory(party: str) -> str:
    first = ["Anil", "Sarah", "Rahul", "Claire", "Daniel", "Mei", "Omar", "Ingrid"]
    last = ["Mehta", "Collins", "Iyer", "Laurent", "Fischer", "Tan", "Haddad", "Larsen"]
    h = sum(map(ord, party))
    return f"{first[h % 8]} {last[(h // 8) % 8]}"


def disclosure_letter(c: Ctx) -> bytes:
    d = Drafter(c, "Disclosure letter")
    _letterhead(d, [c.other, "Attention: the Directors"], ref_line=f"Re: {c.short or c.matter_title} — Disclosure Letter",
                via="By hand")
    d.para("Dear Sirs,", align="left")
    d.clause("1.", "This is the Disclosure Letter referred to in the share subscription agreement between the Company and "
                   "the Investor (the **\"Agreement\"**). Terms defined in the Agreement have the same meaning here.",
             heading="Introduction")
    d.clause("2.", "The following general disclosures are made against each of the Warranties:", heading="General disclosures")
    d.items(["all matters contained in the public registers on the day before the date of the Agreement;",
             "all documents in the virtual data room as at the date of the index annexed to this letter; and",
             "all matters apparent from the accounts."])
    d.clause("3.", "The following specific disclosures are made:", heading="Specific disclosures")
    d.table(["Warranty", "Disclosure"], [
        ["Schedule 2, para 4 (litigation)", "Correspondence regarding a supplier invoice dispute of a value below the materiality threshold."],
        ["Schedule 2, para 5 (compliance)", f"Pending filing relating to {_issue(c, 1, 'a routine regulatory return')}."],
        ["Schedule 2, para 6 (tax)", "An open enquiry into the 2024 return; no assessment has been raised."],
    ], [5.5, 10.5])
    _sign_off(d)
    return d.bytes()


def board_minutes(c: Ctx) -> bytes:
    d = Drafter(c, "Board minutes", marking="CONFIDENTIAL")
    d.center(c.client, after=0)
    d.center("Minutes of a meeting of the board of directors", bold=False, caps=False, after=12)
    d.table(["", ""], [["Date", long_date(c.when)], ["Place", "By video conference"],
                       ["Present", "The Chair; the Chief Executive; two non-executive directors"],
                       ["In attendance", f"{c.lead} and {c.associate} ({c.firm}); the Company Secretary"]], [4, 12])
    d.heading("Quorum and declarations", number="1.")
    d.clause("1.1", "The Chair noted that a quorum was present. Each director declared that they had no interest in the "
                    "business of the meeting other than as disclosed in the register.", level=2)
    d.heading("Business", number="2.")
    d.clause("2.1", f"The meeting considered {c.short or c.matter_title}. " + _facts(c, "The proposal was summarised.")[0], level=2)
    d.clause("2.2", f"{c.lead} summarised the principal terms and the key risks, including {_issue(c, 0)}.", level=2)
    d.heading("Resolutions", number="3.")
    d.clause("3.1", "**IT WAS RESOLVED** that the transaction be approved on substantially the terms presented.", level=2)
    d.clause("3.2", "**IT WAS FURTHER RESOLVED** that any two directors be authorised to execute the transaction "
                    "documents and to make any amendments they consider necessary.", level=2)
    d.heading("Close", number="4.")
    d.clause("4.1", "There being no further business, the Chair declared the meeting closed.", level=2)
    d.para("……………………………………", align="left", before=30, after=0)
    d.para("Chair", align="left", italic=True)
    return d.bytes()


def closing_checklist(c: Ctx) -> bytes:
    d = Drafter(c, "Closing checklist", marking="PRIVILEGED & CONFIDENTIAL")
    d.center("Signing and closing checklist", after=0)
    d.center(c.short or c.matter_title, bold=False, caps=False, after=12)
    d.para(f"Status as at {long_date(c.when)}. Responsible: **F** = {c.firm}; **C** = Client; **I** = Investor's counsel.", size=10)
    rows = [["1", "Term sheet signed", "C / I", "Done"], ["2", "Due diligence report issued", "F", "Done"],
            ["3", "Share subscription agreement agreed", "F / I", "Done"], ["4", "Disclosure letter agreed", "F / C", "Done"],
            ["5", "Board resolutions approving transaction", "C", "Done"], ["6", "Shareholder resolutions", "C", "In progress"],
            ["7", "Regulatory filings", "F", "In progress"], ["8", "Funds flow memorandum", "C / I", "Open"],
            ["9", "Share certificates and register updates", "C", "Open"], ["10", "Post-completion filings", "F", "Open"]]
    d.table(["No.", "Document / action", "Responsible", "Status"], rows, [1.2, 9, 3, 2.8])
    return d.bytes()


# ── advice ───────────────────────────────────────────────────────────────────

def advice_memo(c: Ctx) -> bytes:
    d = Drafter(c, "Advice memorandum")
    d.center("Memorandum", size=14, after=12)
    d.table(["", ""], [["To", c.client], ["From", f"{c.lead}, {c.firm}"], ["Date", long_date(c.when)],
                       ["Re", c.short or c.matter_title]], [3, 13])
    d.heading("Summary", number="1.")
    d.clause("1.1", f"You asked us to advise on {_issue(c, 0)}. In short, our view is that the client's position is "
                    "well supported, provided the steps in section 4 are taken before the relevant deadline.", level=2)
    d.heading("Background", number="2.")
    for i, f in enumerate(_facts(c, "The background is as set out in your instructions."), 1):
        d.clause(f"2.{i}", f, level=2)
    d.heading("Analysis", number="3.")
    d.clause("3.1", f"The first question is {_issue(c, 0)}. The governing provisions must be read in their statutory "
                    "context and with regard to their purpose. On the materials provided, we consider the better view "
                    "is that the conditions are met.", level=2)
    d.clause("3.2", f"The second question is {_issue(c, 1, 'whether any approval or notification is required')}. "
                    "This turns on facts we have not yet verified; we set out below the information we need.", level=2)
    d.clause("3.3", "We have considered the contrary arguments. They rely on a literal reading that, in our view, a court "
                    "or regulator is unlikely to adopt, for the reasons in paragraph 3.1.", level=2)
    d.heading("Recommended next steps", number="4.")
    d.items(["confirm the factual assumptions in paragraph 2;",
             "provide the documents listed in the annex;",
             "authorise us to prepare the necessary filing or correspondence."], level=3)
    d.heading("Assumptions and qualifications", number="5.")
    d.clause("5.1", f"This memorandum is limited to the law of {c.governing_law} as at its date and is given solely for "
                    "the benefit of the addressee.", level=2)
    d.para(f"{c.lead}", align="left", before=18, after=0)
    d.para(f"Partner, {c.firm}", align="left", italic=True)
    return d.bytes()


def research_note(c: Ctx) -> bytes:
    d = Drafter(c, "Research note", marking="PRIVILEGED — INTERNAL")
    d.center("Research note", after=0)
    d.center(_issue(c, 0).rstrip("."), bold=False, caps=False, after=12)
    d.table(["", ""], [["Prepared by", c.associate], ["For", c.lead], ["Date", long_date(c.when)]], [3.5, 12.5])
    d.heading("Question", number="1.")
    d.clause("1.1", f"What is the correct approach to {_issue(c, 0)} on the facts of this matter?", level=2)
    d.heading("Short answer", number="2.")
    d.clause("2.1", "The authorities favour a purposive reading; the leading decisions are summarised below.", level=2)
    d.heading("Authorities", number="3.")
    d.table(["Authority", "Proposition", "Weight"], [
        ["*Investors Compensation Scheme v West Bromwich BS* [1998] 1 WLR 896", "Contractual interpretation in context", "Binding"],
        ["*Arnold v Britton* [2015] UKSC 36", "Primacy of the natural meaning of words", "Binding"],
        ["*Wood v Capita Insurance Services* [2017] UKSC 24", "Iterative approach; textualism and contextualism", "Binding"],
    ], [7, 6.5, 2.5])
    d.heading("Application", number="4.")
    d.clause("4.1", "Applied here, the natural meaning and the commercial context point the same way.", level=2)
    return d.bytes()


# ── disputes ─────────────────────────────────────────────────────────────────

def statement_of_claim(c: Ctx) -> bytes:
    arb = is_arbitral(c)
    d = Drafter(c, "Statement of claim", marking=None, line=1.5)
    _caption(d, "Statement of claim")
    claimant = c.client_short if c.we_claim else c.other_short
    respondent = c.other_short if c.we_claim else c.client_short
    d.heading("The parties", number="A.")
    d.clause("1.", f"The Claimant (**\"{claimant}\"**) is a company carrying on business as described in its constitutional documents.")
    d.clause("2.", f"The {'Respondent' if arb else 'Defendant'} (**\"{respondent}\"**) is its counterparty under the contract described below.")
    d.heading("The contract", number="B.")
    d.clause("3.", f"By a written agreement (the **\"Agreement\"**) the parties agreed the terms on which {c.short or 'the project'} would be performed.")
    d.clause("4.", "It was an express term of the Agreement that each party would perform its obligations with reasonable skill and care and in accordance with the agreed specification.")
    d.heading("The facts", number="C.")
    n = 5
    for f in _facts(c, f"In breach of the Agreement, {respondent} failed to perform its obligations."):
        d.clause(f"{n}.", f)
        n += 1
    d.clause(f"{n}.", f"By letter dated {long_date(c.when - timedelta(days=60))} the Claimant gave notice of the breach and called on {respondent} to remedy it within 30 days. It did not do so.")
    n += 1
    d.heading("Breach and loss", number="D.")
    d.clause(f"{n}.", f"By reason of the matters set out above, {respondent} is in breach of the Agreement. The central issue is {_issue(c, 0)}.")
    n += 1
    d.clause(f"{n}.", f"As a result the Claimant has suffered loss and damage, which it quantifies at {c.money}.")
    d.clause("", "**Particulars of loss**", level=2)
    d.table(["Head of loss", "Amount"], [["Direct costs of remedial works", "[●]"], ["Delay and disruption", "[●]"],
                                          ["Wasted expenditure", "[●]"], ["Total", c.money]], [11, 5])
    n += 1
    d.clause(f"{n}.", "The Claimant claims interest on such sums as are found due at such rate and for such period as the "
                      + ("Tribunal" if arb else "Court") + " thinks fit.")
    d.heading("Relief", number="E.")
    d.para("**AND THE CLAIMANT CLAIMS:**", align="left")
    d.items(["a declaration that the " + ("Respondent" if arb else "Defendant") + " is in breach of the Agreement;",
             f"damages of {c.money}, or such other sum as is assessed;", "interest;", "costs."], style="roman", level=2)
    d.para("**STATEMENT OF TRUTH**", align="left", before=18, keep=True)
    d.para("The Claimant believes that the facts stated in this statement of case are true. The Claimant understands that "
           "proceedings for contempt of court may be brought against anyone who makes, or causes to be made, a false "
           "statement in a document verified by a statement of truth without an honest belief in its truth.", keep=True)
    d.para("Signed: ……………………………   Position: Director   Date: " + long_date(c.when), align="left", before=12)
    d.para(f"Served by {c.firm}, {c.firm_city}, solicitors for the Claimant.", align="left", italic=True, before=12)
    return d.bytes()


def defence(c: Ctx) -> bytes:
    title = "Statement of defence" if is_arbitral(c) else "Defence"
    pleading = "Statement of Claim" if is_arbitral(c) else "Particulars of Claim"
    d = Drafter(c, title, marking=None, line=1.5)
    _caption(d, title)
    d.heading("Introduction", number="A.")
    d.clause("1.", f"Save where expressly admitted, each allegation in the {pleading} is denied. References to paragraphs are to the {pleading}.")
    d.heading("Response", number="B.")
    d.clause("2.", "Paragraphs 1 and 2 are admitted.")
    d.clause("3.", "Paragraph 3 is admitted. The Agreement is relied on for its full terms and effect.")
    d.clause("4.", f"Paragraph 4 is denied. The Agreement contained no such term; the parties' obligations are set out exhaustively in its schedules, and {_issue(c, 0)} is governed by those provisions.")
    d.clause("5.", "As to the remaining facts alleged, the Defendant has no knowledge and the Claimant is required to prove them.")
    d.clause("6.", "It is denied that the Claimant gave valid notice of breach. The letter relied on did not comply with the notice provisions of the Agreement.")
    d.heading("Loss", number="C.")
    d.clause("7.", "Loss is denied. Further or alternatively, any loss was caused by the Claimant's own failure to mitigate, and is in any event limited by the cap on liability in the Agreement.")
    d.heading("Counterclaim", number="D.")
    d.clause("8.", f"The {_respondent_word(c)} counterclaims the unpaid balance of its invoices, together with interest.")
    d.para("**STATEMENT OF TRUTH**", align="left", before=18, keep=True)
    d.para(f"The {_respondent_word(c)} believes that the facts stated in this {title} are true.", keep=True)
    d.para("Signed: ……………………………   Position: Director   Date: " + long_date(c.when), align="left", before=12)
    return d.bytes()


def witness_statement(c: Ctx, *, witness: str, role: str, number: int = 1) -> bytes:
    d = Drafter(c, f"Witness statement of {witness}", marking=None, line=1.5)
    d.para(f"Party: {'Claimant' if c.we_claim else _respondent_word(c)}\nWitness: {witness}\nStatement: {_ordinal(number)}\n"
           f"Exhibits: {_initials(witness)}1–{_initials(witness)}3\nDate: {long_date(c.when)}", align="right", size=10, after=12)
    _caption(d, f"Witness statement of {witness}")
    d.clause("1.", f"I am {role} of {c.client}. I make this statement from my own knowledge, save where I say otherwise, in which case I identify the source of my information and belief.")
    d.clause("2.", f"There is now produced and shown to me a paginated bundle marked **\"{_initials(witness)}1\"**. Page references in this statement are to that exhibit.")
    d.heading("Background", number="")
    n = 3
    d.clause(f"{n}.", "I was responsible for the relationship from its inception and was directly involved in the events below.")
    n += 1
    for f in _facts(c, "The project ran to plan until the events described below."):
        d.clause(f"{n}.", f)
        n += 1
    d.heading("The events in dispute", number="")
    d.clause(f"{n}.", f"I attended the meeting with representatives of {c.other_short} on {long_date(c.when - timedelta(days=95))}. My contemporaneous note is at page 14 of {_initials(witness)}1.")
    d.clause(f"{n + 1}.", f"At that meeting I raised {_issue(c, 0)}. I was told that it would be dealt with; it never was.")
    d.clause(f"{n + 2}.", f"I have read the {'Statement of Defence' if is_arbitral(c) else 'Defence'}. Insofar as it suggests that the delay was caused by my team, that is wrong, for the reasons above.")
    d.para("**Statement of truth**", align="left", before=18, keep=True)
    d.para("I believe that the facts stated in this witness statement are true. I understand that proceedings for contempt of court may be brought against anyone who makes, or causes to be made, a false statement in a document verified by a statement of truth without an honest belief in its truth.", keep=True)
    d.para(f"Signed: ……………………………\n{witness}\nDated: {long_date(c.when)}", align="left", before=12)
    return d.bytes()


def _ordinal(n: int) -> str:
    return {1: "First", 2: "Second", 3: "Third"}.get(n, f"{n}th")


def request_for_arbitration(c: Ctx) -> bytes:
    d = Drafter(c, "Request for arbitration", marking=None, line=1.5)
    _tribunal_heading(d, title="Request for arbitration", case_no="[to be assigned]")
    d.heading("Introduction", number="I.")
    d.clause("1.", f"The Claimant submits this Request for Arbitration under the arbitration agreement in the parties' contract and the rules of {c.forum or 'the chosen institution'}.")
    d.heading("The parties and their counsel", number="II.")
    d.table(["", "Claimant", "Respondent"], [["Name", c.client if c.we_claim else c.other, c.other if c.we_claim else c.client],
                                             ["Counsel", f"{c.firm}, {c.firm_city}" if c.we_claim else "[to be notified]",
                                              "[to be notified]" if c.we_claim else f"{c.firm}, {c.firm_city}"]], [3, 6.5, 6.5])
    d.heading("The arbitration agreement", number="III.")
    d.clause("2.", f"The contract provides for disputes to be referred to arbitration seated as agreed and administered by {c.forum or 'the institution'}, before three arbitrators, in English.")
    d.heading("Nature of the dispute", number="IV.")
    n = 3
    for f in _facts(c, "A dispute has arisen under the contract."):
        d.clause(f"{n}.", f)
        n += 1
    d.clause(f"{n}.", f"The principal issue is {_issue(c, 0)}.")
    d.heading("Relief sought", number="V.")
    d.items(["a declaration of breach;", f"damages presently estimated at {c.money};", "interest and costs."], style="roman", level=2)
    d.heading("Nomination of arbitrator", number="VI.")
    d.clause(f"{n + 1}.", "The Claimant nominates as co-arbitrator a candidate whose details and declaration of independence are annexed.")
    d.para(f"Respectfully submitted,\n\n{c.firm}\nCounsel for the Claimant\n{long_date(c.when)}", align="left", before=18)
    return d.bytes()


def procedural_order(c: Ctx, *, number: int = 1) -> bytes:
    d = Drafter(c, f"Procedural order no. {number}", marking=None)
    _tribunal_heading(d, title=f"Procedural order no. {number}", case_no=_case_no(c, "ARB"))
    d.clause("1.", f"Following the case management conference held by video on {long_date(c.when - timedelta(days=7))}, and having considered the parties' submissions, the Tribunal makes the following order.")
    d.clause("2.", "The procedural timetable is as follows:")
    start = c.when
    d.table(["Step", "Party", "Date"], [
        ["Statement of claim with documents and witness statements", "Claimant", long_date(start + timedelta(days=42))],
        ["Statement of defence (and any counterclaim)", "Respondent", long_date(start + timedelta(days=98))],
        ["Document production requests (Redfern schedules)", "Both", long_date(start + timedelta(days=126))],
        ["Reply and defence to counterclaim", "Claimant", long_date(start + timedelta(days=168))],
        ["Rejoinder", "Respondent", long_date(start + timedelta(days=210))],
        ["Hearing", "—", long_date(start + timedelta(days=280))],
    ], [9, 3, 4])
    d.clause("3.", "The IBA Rules on the Taking of Evidence (2020) shall guide the Tribunal.")
    d.clause("4.", "Submissions shall be filed electronically, with hyperlinked exhibits, by 18:00 at the seat on the due date.")
    d.clause("5.", "The Tribunal may amend this order after consulting the parties.")
    d.para(f"Seat of the arbitration. {long_date(c.when)}.", align="left", before=12)
    d.para("For the Tribunal:\n\n……………………………\nPresiding Arbitrator", align="left", before=6)
    return d.bytes()


def chronology(c: Ctx) -> bytes:
    d = Drafter(c, "Chronology", marking="PRIVILEGED — PREPARED FOR LITIGATION")
    d.center("Chronology of key events", after=12)
    base = c.when - timedelta(days=400)
    rows = [[long_date(base), "Agreement signed", "Bundle C/1"],
            [long_date(base + timedelta(days=120)), "First reported delay", "Bundle C/14"],
            [long_date(base + timedelta(days=210)), f"Meeting with {c.other_short}; issue raised", "Bundle C/22"],
            [long_date(base + timedelta(days=300)), "Notice of breach", "Bundle C/31"],
            [long_date(base + timedelta(days=340)), "Response denying liability", "Bundle C/35"],
            [long_date(base + timedelta(days=380)), "Proceedings commenced", "Bundle A/1"]]
    for i, f in enumerate(c.facts[:3]):
        rows.insert(2 + i, [long_date(base + timedelta(days=150 + 20 * i)), f, f"Bundle C/{16 + i}"])
    d.table(["Date", "Event", "Source"], rows, [3.5, 9.5, 3])
    return d.bytes()


def bundle_index(c: Ctx) -> bytes:
    d = Drafter(c, "Hearing bundle index", marking=None)
    d.center(f"Hearing bundle — index", after=12)
    rows, page = [], 1
    for tab, (title, pages) in enumerate([("Claim form and particulars of claim", 18), ("Defence and counterclaim", 14),
                                          ("Reply and defence to counterclaim", 9), ("Orders", 6),
                                          ("Witness statements", 42), ("Expert reports", 88), ("Correspondence", 64)], 1):
        rows.append([f"A{tab}" if tab <= 4 else f"B{tab - 4}", title, f"{page}–{page + pages - 1}"])
        page += pages
    d.table(["Tab", "Document", "Pages"], rows, [2, 11, 3])
    return d.bytes()


def letter_to_opponent(c: Ctx, *, subject: str = "Without prejudice save as to costs") -> bytes:
    d = Drafter(c, "Letter to opposing counsel", marking=subject.upper() if "prejudice" in subject.lower() else None)
    _letterhead(d, [f"Counsel for {c.other}", "By email"], ref_line=f"Re: {c.matter_title}")
    d.para("Dear Colleagues,", align="left")
    d.para(f"**{c.matter_title}**", align="left")
    d.clause("1.", f"We write further to your letter of {long_date(c.when - timedelta(days=14))}.")
    d.clause("2.", f"Your client's position on {_issue(c, 0)} is, with respect, unsustainable for the reasons set out in our earlier correspondence, which we do not repeat.")
    d.clause("3.", f"Our client remains willing to discuss resolution. We propose a meeting of principals within 21 days, failing which our client will proceed without further notice.")
    d.clause("4.", "We reserve all of our client's rights.")
    _sign_off(d)
    return d.bytes()


def letter_to_client(c: Ctx, topic: str) -> bytes:
    d = Drafter(c, "Letter to client")
    _letterhead(d, ["The General Counsel", c.client], ref_line=f"Re: {c.matter_title} — {topic}")
    d.para("Dear General Counsel,", align="left")
    d.para(f"**{topic}**", align="left")
    d.clause("1.", f"We write to update you on {topic.lower()}.")
    d.clause("2.", _facts(c, "Progress has been made since our last report.")[0])
    d.clause("3.", f"The key open point is {_issue(c, 0)}. We recommend that you approve the approach in our memorandum, which we will then implement.")
    d.clause("4.", "Please let us know if you would like to discuss. We will report again after the next step.")
    _sign_off(d, firm=False)
    return d.bytes()


def attendance_note(c: Ctx, *, topic: str) -> bytes:
    d = Drafter(c, "Attendance note", marking="PRIVILEGED")
    d.center("Attendance note", after=12)
    d.table(["", ""], [["Matter", c.matter_title], ["Date", long_date(c.when)], ["Attending", f"{c.lead}; {c.associate}"],
                       ["Other attendees", f"{c.client_short} (General Counsel)"], ["Subject", topic], ["Time engaged", "1.2 hours"]], [3.5, 12.5])
    d.clause("1.", f"Call with the client on {topic.lower()}.")
    d.clause("2.", f"Client confirmed instructions on {_issue(c, 0)}.")
    d.clause("3.", "Agreed actions: (a) we circulate a draft within five working days; (b) the client sends the board pack; (c) next call in two weeks.")
    return d.bytes()


# ── regulatory, employment, investigations ───────────────────────────────────

def regulatory_application(c: Ctx) -> bytes:
    d = Drafter(c, "Regulatory application")
    d.center(f"Before {c.forum or 'the Regulator'}", after=0)
    d.center(f"Application by {c.client}", bold=False, caps=False, after=12)
    d.heading("Applicant", number="1.")
    d.clause("1.1", f"{c.client}, represented by {c.firm}.", level=2)
    d.heading("Relief sought", number="2.")
    d.clause("2.1", _facts(c, "The Applicant seeks the approval described in this application.")[0], level=2)
    d.heading("Grounds", number="3.")
    d.clause("3.1", f"The application satisfies each statutory criterion. In particular, {_issue(c, 0)} is addressed in the annexed compliance memorandum.", level=2)
    d.clause("3.2", "The Applicant has the systems, controls and resources required.", level=2)
    d.heading("Documents enclosed", number="4.")
    d.table(["Annex", "Document"], [["A", "Constitutional documents"], ["B", "Compliance memorandum"],
                                     ["C", "Board resolution authorising the application"], ["D", "Fee payment confirmation"]], [2, 14])
    d.heading("Declaration", number="5.")
    d.clause("5.1", "The Applicant declares that the information in this application is true and complete.", level=2)
    d.signatures([(c.client, "Authorised signatory", "Director")])
    return d.bytes()


def employment_agreement(c: Ctx, role: str) -> bytes:
    d = Drafter(c, f"Employment agreement — {role}", marking="DRAFT — CONFIDENTIAL")
    d.center("Contract of employment", size=14, after=12)
    d.para(f"**THIS AGREEMENT** is made on {long_date(c.when)} between **{c.client}** (the **\"Employer\"**) and the person named in Schedule 1 (the **\"Employee\"**).", align="left")
    for n, (h, t) in enumerate([
        ("Appointment", f"The Employer employs the Employee as {role}, reporting to the Chief Executive Officer."),
        ("Commencement", "Employment begins on the date in Schedule 1. The first six months are a probationary period."),
        ("Duties", "The Employee shall devote the whole of their working time to the Employer's business."),
        ("Remuneration", "The Employer shall pay the salary in Schedule 1 by equal monthly instalments in arrears."),
        ("Holidays", "The Employee is entitled to 25 working days' paid holiday in each holiday year, plus public holidays."),
        ("Confidentiality", "The Employee shall not, during or after employment, disclose any confidential information of the Employer."),
        ("Restrictions", "For six months after termination the Employee shall not solicit the Employer's clients or employees."),
        ("Termination", "Either party may terminate on three months' written notice. The Employer may pay in lieu of notice."),
        ("Governing law", f"This agreement is governed by the law of {c.governing_law}."),
    ], 1):
        d.clause(f"{n}.", t, heading=h)
    d.page_break()
    d.center("Schedule 1 — Particulars", after=12)
    d.table(["Item", "Particular"], [["Employee", "[Name]"], ["Job title", role], ["Start date", long_date(c.when + timedelta(days=30))],
                                     ["Salary", f"{c.currency} [●] per annum"], ["Place of work", c.firm_city]], [5, 11])
    d.signatures([(c.client, "Authorised signatory", "Director")])
    return d.bytes()


def investigation_report(c: Ctx) -> bytes:
    d = Drafter(c, "Investigation report", marking="PRIVILEGED & CONFIDENTIAL — PREPARED AT THE REQUEST OF COUNSEL")
    d.center("Report of internal investigation", size=14, after=0)
    d.center(c.short or c.matter_title, bold=False, caps=False, after=12)
    d.heading("Executive summary", number="1.")
    d.clause("1.1", f"{c.firm} was instructed by the Audit Committee of {c.client} to investigate {_issue(c, 0)}.", level=2)
    d.clause("1.2", "We found no evidence of deliberate misconduct, but identified control weaknesses that require remediation.", level=2)
    d.heading("Scope and methodology", number="2.")
    d.table(["Workstream", "Work done"], [["Documents", "Review of 14,200 documents from 12 custodians"],
                                          ["Interviews", "9 interviews under Upjohn warnings"], ["Data", "Ledger analytics for FY2023–FY2025"]], [4, 12])
    d.heading("Findings", number="3.")
    for i, f in enumerate(_facts(c, "The relevant transactions were approved without the second signature required by policy."), 1):
        d.clause(f"3.{i}", f, level=2)
    d.heading("Recommendations", number="4.")
    d.items(["strengthen the dual-approval control for payments above the threshold;",
             "refresh training for the finance team;", "report to the Audit Committee quarterly on remediation."], level=3)
    return d.bytes()


def settlement_agreement(c: Ctx, *, executed: bool = False) -> bytes:
    d = Drafter(c, "Settlement agreement", marking=None if executed else "WITHOUT PREJUDICE — SUBJECT TO CONTRACT")
    d.center("Settlement agreement", size=14, after=12)
    d.para(f"**THIS AGREEMENT** is dated {long_date(c.when) if executed else '[●]'} and made between **{c.client}** and **{c.other}** (together the **\"Parties\"**).", align="left")
    d.para("**BACKGROUND:** A dispute has arisen between the Parties (the **\"Dispute\"**), which they wish to settle on the terms below without any admission of liability.", align="left")
    for n, (h, t) in enumerate([
        ("Settlement sum", f"Within 14 days, the paying party shall pay {c.money} in full and final settlement of the Dispute."),
        ("Release", "Upon receipt of the settlement sum, each Party releases the other from all claims arising out of the Dispute."),
        ("Proceedings", "The Parties shall within seven days file a consent order staying the proceedings."),
        ("Confidentiality", "The terms of this agreement are confidential."),
        ("No admission", "This agreement is entered into without admission of liability by either Party."),
        ("Governing law", f"This agreement is governed by the law of {c.governing_law}."),
    ], 1):
        d.clause(f"{n}.", t, heading=h)
    d.signatures([(c.client, _signatory(c.client) if executed else "Authorised signatory", "Director"),
                  (c.other, _signatory(c.other) if executed else "Authorised signatory", "Director")])
    return d.bytes()


# ── spreadsheets ─────────────────────────────────────────────────────────────

def cap_table(c: Ctx) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Cap table"
    ws.append([f"{c.client} — capitalisation table (pre and post {c.short or 'round'})"])
    ws["A1"].font = Font(bold=True, size=12)
    ws.append([])
    ws.append(["Holder", "Class", "Shares pre", "% pre", "New shares", "Shares post", "% post"])
    for cell in ws[3]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="E7E6E6")
    rows = [("Founders", "Ordinary", 6_000_000, 0), ("ESOP pool", "Ordinary", 800_000, 400_000),
            ("Seed investors", "Series A preferred", 1_700_000, 0), (c.other_short or "New investor", "Series preferred", 0, 2_250_000)]
    total_pre = sum(r[2] for r in rows)
    total_post = sum(r[2] + r[3] for r in rows)
    for i, (holder, cls, pre, new) in enumerate(rows, 4):
        ws.append([holder, cls, pre, f"=C{i}/C{4 + len(rows)}", new, f"=C{i}+E{i}", f"=F{i}/F{4 + len(rows)}"])
    ws.append(["Total", "", total_pre, 1, sum(r[3] for r in rows), total_post, 1])
    for row in ws.iter_rows(min_row=4, max_row=4 + len(rows)):
        row[3].number_format = row[6].number_format = "0.0%"
        for cell in (row[2], row[4], row[5]):
            cell.number_format = "#,##0"
    for col, width in zip("ABCDEFG", (24, 20, 14, 9, 14, 14, 9)):
        ws.column_dimensions[col].width = width
    ws["A1"].alignment = Alignment(horizontal="left")
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def costs_schedule(c: Ctx) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Costs"
    ws.append([f"{c.matter_title} — costs to date and estimate"])
    ws["A1"].font = Font(bold=True, size=12)
    ws.append([])
    ws.append(["Phase", "Hours to date", f"Fees to date ({c.currency})", "Estimate to complete", "Total"])
    for cell in ws[3]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="E7E6E6")
    phases = [("Pre-action", 42, 31_500, 0), ("Statements of case", 96, 70_200, 12_000), ("Disclosure", 180, 118_000, 45_000),
              ("Witness evidence", 64, 47_300, 30_000), ("Experts", 22, 19_800, 60_000), ("Trial preparation", 0, 0, 140_000)]
    for i, (phase, h, fees, est) in enumerate(phases, 4):
        ws.append([phase, h, fees, est, f"=C{i}+D{i}"])
    last = 3 + len(phases)
    ws.append(["Total", f"=SUM(B4:B{last})", f"=SUM(C4:C{last})", f"=SUM(D4:D{last})", f"=SUM(E4:E{last})"])
    for row in ws.iter_rows(min_row=4, max_row=last + 1):
        for cell in row[2:]:
            cell.number_format = "#,##0"
    for col, width in zip("ABCDE", (22, 14, 18, 20, 14)):
        ws.column_dimensions[col].width = width
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
