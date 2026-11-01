"""Plan 33: the demo firms' documents, packs, titles and login scripts.

Pure Python (no database): the engine in scripts/legal_docs.py must write documents a lawyer would recognise, the
packs in scripts/legal_packs.py must put the right papers in the right folders for a matter's type and stage, and the
Aster Rowe titles must stay unique, readable and linked to their gold questions.
"""
from __future__ import annotations

import io
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from docx import Document
from docx.shared import Cm

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import aster_rowe_content as aster  # noqa: E402
import aster_rowe_docs  # noqa: E402
import legal_docs as L  # noqa: E402
import legal_packs as P  # noqa: E402

CLASSES = {"Pleading", "Written submission", "Order / judgment", "Evidence / exhibit", "Contract", "Opinion",
           "Research memo", "Correspondence", "Email", "Note", "Invoice", "Internal"}
STATUSES = {"Draft", "Final", "Executed", "Filed", "Superseded"}
# The first folder of each firm template (plan 33: the packs file into these).
FOLDERS = {
    "LITIGATION": {"Engagement", "Pleadings", "Applications", "Evidence", "Orders and judgments", "Hearings", "Research",
                   "Correspondence", "Drafts", "Appeal", "Execution", "Settlement", "Costs and bills"},
    "ARBITRATION": {"Engagement", "Agreement and notices", "Tribunal", "Pleadings", "Evidence", "Procedural orders",
                    "Hearings", "Award", "Research", "Correspondence", "Drafts", "Court proceedings", "Enforcement",
                    "Costs and bills"},
    "TRANSACTION": {"Engagement", "Structure and term sheet", "Due diligence", "Transaction documents",
                    "Approvals and filings", "Conditions precedent", "Signing and closing", "Correspondence",
                    "Post-closing", "Disclosure"},
    "ADVISORY": {"Engagement", "Instructions and facts", "Research", "Advice", "Regulator", "Correspondence"},
}


def ctx(**kw) -> L.Ctx:
    base = dict(firm="Harbour International Chambers", firm_city="The Hague", client="Evergreen Climate Fund",
                matter_title="Evergreen — verification protocol dispute", matter_ref="DISP/HQ/10044/2026",
                lead="Helena Voss", team=["Helena Voss", "Amina El-Sayed"], when=date(2026, 9, 14),
                opposing="Verity Carbon Registry B.V.", forum="High Court", currency="USD", amount="3200000",
                facts=["The Registry suspended verification of 1.2 million credits."],
                issues=["whether suspension was permitted by clause 14.3", "the measure of loss"],
                governing_law="England and Wales", short="the verification protocol dispute")
    base.update(kw)
    return L.Ctx(**base)


def open_docx(data: bytes) -> Document:
    return Document(io.BytesIO(data))


def text_of(doc: Document) -> str:
    parts = [p.text for p in doc.paragraphs]
    for t in doc.tables:
        parts += [c.text for row in t.rows for c in row.cells]
    return "\n".join(parts)


def xml_of_part(part) -> str:
    return part._element.xml


# ── the engine ───────────────────────────────────────────────────────────────

BUILDERS = {
    "engagement": lambda c: L.engagement_letter(c),
    "conflict": lambda c: L.conflict_memo(c),
    "term_sheet": lambda c: L.term_sheet(c),
    "spa_draft": lambda c: L.subscription_agreement(c, version=2),
    "spa_executed": lambda c: L.subscription_agreement(c, version=3, executed=True),
    "disclosure": lambda c: L.disclosure_letter(c),
    "minutes": lambda c: L.board_minutes(c),
    "checklist": lambda c: L.closing_checklist(c),
    "advice": lambda c: L.advice_memo(c),
    "research": lambda c: L.research_note(c),
    "claim": lambda c: L.statement_of_claim(c),
    "defence": lambda c: L.defence(c),
    "witness": lambda c: L.witness_statement(c, witness="Jana Novak", role="Head of Operations"),
    "rfa": lambda c: L.request_for_arbitration(c),
    "po": lambda c: L.procedural_order(c),
    "chronology": lambda c: L.chronology(c),
    "bundle": lambda c: L.bundle_index(c),
    "letter_opp": lambda c: L.letter_to_opponent(c),
    "letter_client": lambda c: L.letter_to_client(c, "Case update"),
    "attendance": lambda c: L.attendance_note(c, topic="Strategy"),
    "regulatory": lambda c: L.regulatory_application(c),
    "employment": lambda c: L.employment_agreement(c, "Chief Operating Officer"),
    "investigation": lambda c: L.investigation_report(c),
    "settlement": lambda c: L.settlement_agreement(c),
}


@pytest.mark.parametrize("name", sorted(BUILDERS))
def test_every_document_is_a_real_a4_word_file_with_firm_paper(name):
    data = BUILDERS[name](ctx())
    assert data[:2] == b"PK"  # a zip: a .docx
    doc = open_docx(data)
    sec = doc.sections[0]
    assert abs(sec.page_width - Cm(21.0)) < Cm(0.05) and abs(sec.page_height - Cm(29.7)) < Cm(0.05), "A4 portrait"
    assert sec.left_margin >= Cm(2.4) and sec.top_margin >= Cm(2.4)
    assert "Harbour International Chambers" in "".join(p.text for p in sec.header.paragraphs)
    footer = xml_of_part(sec.footer)
    assert "PAGE" in footer and "NUMPAGES" in footer, "Page X of Y fields"
    assert "DISP/HQ/10044/2026" in "".join(p.text for p in sec.footer.paragraphs), "matter reference in the footer"
    body = text_of(doc)
    assert len(body) > 200, "not a stub"
    for bad in (r"\bNone\b", r"[{}]", r"\[object", r"\bnan\b", r"\bnull\b"):
        assert not re.search(bad, body), f"{bad!r} leaked into {name}"


@pytest.mark.parametrize("name", sorted(BUILDERS))
def test_headings_use_the_firms_serif_not_the_templates_theme_font(name):
    doc = open_docx(BUILDERS[name](ctx()))
    xml = doc.styles["Heading 1"].element.xml
    assert "asciiTheme" not in xml and "Times New Roman" in xml


def test_numbered_clauses_hang_their_numbers():
    doc = open_docx(L.statement_of_claim(ctx()))
    hung = [p for p in doc.paragraphs if p.paragraph_format.first_line_indent and p.paragraph_format.first_line_indent < 0]
    assert len(hung) >= 8, "numbered paragraphs use a hanging indent, not typed spaces"
    assert any(re.match(r"^\d+\.\t", p.text) for p in hung)


def test_caption_follows_the_forum():
    court = text_of(open_docx(L.statement_of_claim(ctx(forum="High Court"))))
    assert "Claim No." in court and "Defendant" in court and "ARBITRATION" not in court
    for forum in ("SIAC", "ICC", "LCIA", "Permanent Court of Arbitration"):
        arb = text_of(open_docx(L.statement_of_claim(ctx(forum=forum))))
        assert "ARBITRATION UNDER THE RULES OF" in arb.upper() and "Respondent" in arb and "Claim No." not in arb, forum
    # the other side's pleading and a witness statement use the same caption
    assert "Respondent" in text_of(open_docx(L.defence(ctx(forum="SIAC"))))
    assert "Statement of defence" in text_of(open_docx(L.defence(ctx(forum="SIAC"))))
    assert "WITNESS STATEMENT OF JANA NOVAK" in text_of(open_docx(BUILDERS["witness"](ctx(forum="SIAC")))).upper()


def test_the_client_is_claimant_or_defendant_by_our_role():
    ours = text_of(open_docx(L.statement_of_claim(ctx(our_role="Counsel for the claimant"))))
    theirs = text_of(open_docx(L.statement_of_claim(ctx(our_role="Counsel for the respondent"))))
    assert ours.index("EVERGREEN CLIMATE FUND") < ours.index("VERITY CARBON")
    assert theirs.index("VERITY CARBON") < theirs.index("EVERGREEN CLIMATE FUND")


def test_agreement_drafts_differ_and_the_executed_copy_is_clean():
    caps = {v: text_of(open_docx(L.subscription_agreement(ctx(), version=v))) for v in (1, 2, 3)}
    assert "100 per cent." in caps[1] and "50 per cent." in caps[2] and "35 per cent." in caps[3]
    draft = open_docx(L.subscription_agreement(ctx(), version=2))
    executed = open_docx(L.subscription_agreement(ctx(), version=3, executed=True))
    assert "DRAFT (2)" in "".join(p.text for p in draft.sections[0].header.paragraphs)
    assert "DRAFT" not in "".join(p.text for p in executed.sections[0].header.paragraphs)
    ex = text_of(executed)
    assert "Schedule 1" in ex and "SIGNED" in ex and "…" in ex, "schedules and execution blocks"
    assert "[●]" in text_of(draft) and "[●]" not in ex.split("SIGNED")[0].split("THIS AGREEMENT is dated")[1][:40]


def test_contents_page_does_not_invent_page_numbers():
    doc = open_docx(L.subscription_agreement(ctx()))
    contents = next(t for t in doc.tables if t.rows[0].cells[0].text == "Clause")
    assert [c.text for c in contents.rows[0].cells] == ["Clause", "Heading"]


def test_dates_and_money_read_the_way_lawyers_write_them():
    assert L.long_date(date(2026, 9, 4)) == "4 September 2026"
    assert ctx(amount="3200000").money == "USD 3,200,000"
    assert ctx(amount="185 crore", currency="INR").money == "INR 185 crore"
    assert "agreed" in ctx(amount=None).money


def test_spreadsheets_keep_formulas_and_formats():
    from openpyxl import load_workbook

    ws = load_workbook(io.BytesIO(L.cap_table(ctx()))).active
    formulas = [c.value for row in ws.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("=")]
    assert len(formulas) >= 8 and any("/C" in f for f in formulas)
    ws = load_workbook(io.BytesIO(L.costs_schedule(ctx()))).active
    assert any(str(c.value).startswith("=SUM(") for row in ws.iter_rows() for c in row)


def test_documents_are_the_same_every_time_for_the_same_matter():
    a, b = text_of(open_docx(L.advice_memo(ctx()))), text_of(open_docx(L.advice_memo(ctx())))
    assert a == b


# ── the packs ────────────────────────────────────────────────────────────────

TEMPLATES = ["TPL-TRANSACTION", "TPL-LITIGATION", "TPL-ARBITRATION", "TPL-ADVISORY"]
STAGES = ["Pending", "Open", "On hold", "Closed", "Archived"]


@pytest.mark.parametrize("template", TEMPLATES)
@pytest.mark.parametrize("stage", STAGES)
def test_a_pack_is_complete_well_formed_and_filed_in_the_templates_folders(template, stage):
    c = ctx(forum="High Court")
    pack = P.matter_pack(c, template=template, stage=stage, practice="Disputes")
    assert pack, "no matter is empty"
    names = [d.name for d in pack]
    assert len(set(names)) == len(names), "no document twice"
    kind = template.split("-")[1]
    allowed = FOLDERS["ADVISORY" if not c.opposing and kind in ("LITIGATION", "ARBITRATION") else kind]
    for d in pack:
        assert d.data[:2] == b"PK" or d.pdf_of, f"{d.name} is a Word/Excel file (or becomes a PDF)"
        assert d.doc_class in CLASSES and d.status in STATUSES, (d.name, d.doc_class, d.status)
        assert d.folder.split("/")[0] in allowed, f"{d.name} filed in {d.folder!r}, not a {kind} folder"
        assert d.when <= c.when, "a document is not dated after the matter's own today"
        assert d.author in c.team, f"{d.name} by {d.author}"
        assert d.mime.endswith(("wordprocessingml.document", "spreadsheetml.sheet", "pdf"))
        for _, note, by in d.versions:
            assert note.strip() and by in c.team, "a later version has a note and an author"
    assert all(re.search(r"\.(docx|xlsx|pdf)$", n) for n in names)


def test_a_pending_matter_holds_only_its_intake_papers():
    for template in TEMPLATES:
        pack = P.matter_pack(ctx(), template=template, stage="Pending", practice="Corporate")
        assert [d.folder for d in pack] == ["Engagement", "Engagement"]
        assert {d.name.split(" — ")[0] for d in pack} == {"Engagement letter", "Conflict clearance memo"}
        assert {d.status for d in pack} == {"Draft"}, "intake papers are still drafts"


def test_papers_fit_the_kind_of_matter():
    deal = " ".join(d.name for d in P.matter_pack(ctx(), template="TPL-TRANSACTION", stage="Open", practice="Corporate"))
    assert "Share subscription agreement" in deal and "Term sheet" in deal and "Disclosure letter" in deal
    assert "claim" not in deal.lower() and "Defence" not in deal and "Witness" not in deal, "no pleadings on a financing"
    suit = " ".join(d.name for d in P.matter_pack(ctx(), template="TPL-LITIGATION", stage="Open", practice="Disputes"))
    assert "Particulars of claim" in suit and "Defence" in suit and "Witness statement" in suit
    assert "Share subscription" not in suit and "Term sheet" not in suit
    arb = " ".join(d.name for d in P.matter_pack(ctx(forum="SIAC"), template="TPL-ARBITRATION", stage="Open", practice="Arbitration"))
    assert "Request for arbitration" in arb and "Procedural order no. 1" in arb and "Statement of defence" in arb


def test_an_arbitral_forum_gets_the_arbitration_pack_whatever_the_template():
    names = " ".join(d.name for d in P.matter_pack(ctx(forum="SIAC"), template="TPL-LITIGATION", stage="Open", practice="Disputes"))
    assert "Request for arbitration" in names and "Particulars of claim" not in names


def test_work_with_no_opponent_gets_memoranda_not_pleadings():
    names = " ".join(d.name for d in P.matter_pack(ctx(opposing=None), template="TPL-LITIGATION", stage="Open",
                                                   practice="Disputes"))
    assert "Advice memorandum" in names and "claim" not in names.lower() and "Defence" not in names


def test_life_cycle_shows_in_status_versions_and_pdfs():
    open_ = P.matter_pack(ctx(), template="TPL-TRANSACTION", stage="Open", practice="Corporate")
    closed = P.matter_pack(ctx(), template="TPL-TRANSACTION", stage="Closed", practice="Corporate")
    spa = next(d for d in closed if d.name.startswith("Share subscription agreement") and d.name.endswith(".docx"))
    assert len(spa.versions) == 2, "an agreement that went round has later versions"
    assert any(d.pdf_of and d.status == "Executed" for d in closed), "the executed agreement as a PDF"
    assert not any(d.pdf_of and "executed" in d.name for d in open_), "nothing executed yet on an open deal"
    assert len(closed) > len(open_) > 2
    assert {d.status for d in closed} >= {"Executed", "Final"} and "Superseded" in {d.status for d in closed}


def test_every_filed_pleading_is_class_pleading_and_filed():
    pack = P.matter_pack(ctx(), template="TPL-LITIGATION", stage="Open", practice="Disputes")
    for d in pack:
        if d.name.startswith(("Particulars of claim", "Defence")):
            assert d.doc_class == "Pleading" and d.status == "Filed"


def test_an_opponent_fits_the_subject_and_is_stable():
    assert P.counterparty_for("Atlas Maritime — charterparty arbitration") in ("Solace Shipping Pte. Ltd.", "Nordic Bulk Carriers AS")
    assert "Telecommunications" in P.counterparty_for("Lumen Telecom — spectrum licence defence")
    assert P.counterparty_for("Evergreen — verification protocol dispute") in ("Verity Carbon Registry B.V.", "Greenledger Standards Ltd")
    assert P.counterparty_for("X — a dispute") == P.counterparty_for("X — a dispute")
    # word boundaries: "support" is not "port"
    assert P.counterparty_for("Summit — 2022 teaching support") not in ("Solace Shipping Pte. Ltd.", "Nordic Bulk Carriers AS")
    assert re.search(P.NO_OPPONENT, "Cascade Utilities — internal investigation", re.I)
    assert not re.search(P.NO_OPPONENT, "Atlas Maritime — charterparty arbitration", re.I)


def test_governing_law_follows_currency_and_forum():
    assert P.governing_law_for("INR", "Delhi High Court") == "India"
    assert P.governing_law_for("USD", "SIAC") == "Singapore"
    assert P.governing_law_for("USD", None) == "England and Wales"


# ── Aster Rowe titles and their gold questions ───────────────────────────────

def test_aster_titles_are_unique_descriptive_and_not_numbered():
    titles = [m.title for m in aster.MATTERS]
    assert len(titles) == len(set(titles)) == 266
    assert not [t for t in titles if re.search(r"\(\d+\)", t)], "no counters in a title"
    for key, subjects in aster.SUBJECTS.items():
        assert len(subjects) >= 8 and len(set(subjects)) == len(subjects), key
        assert key in aster.ARCHETYPES and key in aster.ISSUES
    assert aster.WALL_MATTER_A in titles and aster.WALL_MATTER_B in titles
    for m in aster.MATTERS:
        assert len(m.issues) == 2 and all(not i.startswith("Whether") for i in m.issues)


def test_aster_matters_are_deterministic():
    assert [m.title for m in aster.build_matters(42)] == [m.title for m in aster.build_matters(42)]


# ── plan 36: full-length matter files from one case file per matter ─────────

import case_corpus as CC  # noqa: E402


def test_every_evaluated_fact_lives_in_a_planned_document_of_that_title():
    for arch, mapping in aster_rowe_docs.FACT_DOCUMENTS.items():
        assert set(mapping) == set(aster.ARCHETYPES[arch]["fact_keys"]), arch
        planned = {p.title.replace("{short}", "S"): p for p in CC.FILE_PLAN[arch]}
        for key in mapping:
            title = aster_rowe_docs.fact_document_name(arch, key, "S")
            assert title in planned, f"{arch}: {title!r} is not in the file plan"
            assert key in planned[title].facts, f"{arch}: {title!r} does not carry {key}"
    assert aster_rowe_docs.fact_document_name("financing", "consideration", "X") == "Share subscription agreement — X"


def test_a_matter_file_is_full_length_with_no_repeats_and_no_text_files():
    for arch, plans in CC.FILE_PLAN.items():
        titles = [p.title for p in plans]
        assert len(titles) == len(set(titles)), f"{arch}: a document appears twice"
        assert not any(re.search(r"\((draft|execution version)\)", t, re.I) for t in titles), arch
        assert {p.form for p in plans} <= set(CC.FORMS), arch
        assert len(plans) >= 11, arch
        assert sum(p.words for p in plans) >= 28_000, f"{arch}: a real matter file is longer"
        assert max(p.words for p in plans) >= 5_500, f"{arch}: its principal document is full length"
        assert any(p.versions >= 2 for p in plans), f"{arch}: negotiated documents keep their history"
        assert any(p.pdf for p in plans) or arch == "sanctions_advice" or any(p.author != "lead" for p in plans)


def test_matter_facts_fit_the_kind_of_matter():
    for m in aster.MATTERS:
        p = m.params
        if m.archetype == "court_claim":
            assert "Court" in p["forum"], m.title
        if m.archetype == "commercial_arbitration":
            assert "seat:" in p["forum"] and p["rules"].split()[0] in p["forum"], m.title
        if m.archetype == "insolvency":
            assert any(w in p["forum"] for w in ("NCLT", "High Court")), m.title
        if m.archetype == "fund_formation":
            assert p["fund_category"] == "Category II AIF" and p["regulator"] == "SEBI", m.title
        amount = int(p["claim_digits"])
        low, high = aster._SIZE[m.archetype]
        rate = aster._PER_USD[p["currency"]]
        assert low * rate * 0.98 <= amount <= high * rate * 1.02, (m.title, amount)
        assert re.fullmatch(r"[A-Z]{3} [\d,]+", p["consideration"]), p["consideration"]


def test_layout_takes_out_what_it_adds_itself():
    letter = "Aster Rowe Legal LLP\n12 Marine Drive\nDear Ms Rao,\n**Re: the deal**\nWe write about the deal.\n[Address]\nYours sincerely,\nK"
    assert CC._clean(letter, "letter") == "We write about the deal."
    heads = CC._clean("## 2 – Indemnity cap\n## 1. Definitions\n## Clause 4: Completion\n## SCHEDULE 1 – Warranties", "memo")
    assert heads.splitlines() == ["## Indemnity cap", "## Definitions", "## Completion", "## SCHEDULE 1 – Warranties"]


FAKE_CASE = {
    "client": {"legal_name": "Kestrel Robotics Private Limited", "short_name": "Kestrel", "registration": "U29100KA2019PTC1",
               "registered_office": "4 Residency Road, Bengaluru", "signatory": "Meera Iyer", "signatory_title": "Director",
               "in_house_counsel": "Arjun Rao", "in_house_counsel_title": "General Counsel"},
    "other_side": {"legal_name": "Northline Investors Ltd", "short_name": "Northline", "registration": "2019001X",
                   "registered_office": "1 Raffles Place, Singapore", "signatory": "Tan Wei", "signatory_title": "Partner"},
    "other_counsel": {"firm": "Lee & Donovan LLP", "short_name": "Lee & Donovan", "partner": "Grace Lee", "address": "Singapore"},
    "witnesses": [{"name": "Meera Iyer", "role": "Director", "employer": "Kestrel Robotics", "side": "client"}],
    "experts": [{"name": "Dr Paul Hart", "discipline": "Valuation", "firm": "Hart Advisory"}],
    "decision_maker": "Justice A. Menon", "issues": ["The indemnity cap"], "chronology": [], "key_figures": [],
}


def _fake_spec():
    m = next(m for m in aster.MATTERS if m.archetype == "financing" and m.stage == "Open" and not m.flagged)
    m._ref = "00042-0001"
    return m


def test_documents_render_on_firm_paper_from_drafted_text_without_the_model():
    m = _fake_spec()
    plans = {p.key: p for p in CC.FILE_PLAN["financing"]}
    agreement = {"title": "Share subscription agreement — X", "key": "ssa",
                 "body": f"## 1. Definitions and interpretation\n1.1 **Subscription Price** means {m.params['consideration']}.\n"
                         "1.2 The cap is 50% of the price.\n## Warranties\n2.1 The Company warrants.\n(a) it is duly incorporated;",
                 "changes": [{"final": "1.2 The cap is 50% of the price.", "first_draft": "1.2 The cap is 30% of the price.", "round": 1}]}
    final = text_of(open_docx(CC.render(m, FAKE_CASE, plans["ssa"], agreement)))
    first = text_of(open_docx(CC.render(m, FAKE_CASE, plans["ssa"], agreement, stage="draft1")))
    assert "KESTREL ROBOTICS PRIVATE LIMITED" in final and "NORTHLINE INVESTORS LTD" in final
    assert m.params["consideration"] in final and "/s/ Meera Iyer" in final and "50% of the price" in final
    assert "30% of the price" in first and "/s/" not in first, "the first draft has the old position and is not signed"
    assert "1.\tDEFINITIONS AND INTERPRETATION" in final and "1. 1." not in final, "headings carry one number"
    letter = {"title": "Letter to client — status", "key": "update", "body": "Dear Arjun,\nThe deal is on track.\nYours sincerely,\nK"}
    text = text_of(open_docx(CC.render(m, FAKE_CASE, plans["update"], letter)))
    assert text.count("Dear ") == 1 and "Dear Arjun Rao," in text and "The deal is on track." in text
    sheet = {"title": "Cap table — X", "xlsx": {"sheets": [{"name": "Cap table", "columns": ["Holder", "Shares"],
                                                           "rows": [["Founders", 600000], ["Northline", 400000]], "totals": [1]}]}}
    from openpyxl import load_workbook

    ws = load_workbook(io.BytesIO(CC.render_xlsx(sheet)))["Cap table"]
    assert ws["A1"].value == "Holder" and ws["B4"].value == "=SUM(B2:B3)" and ws.freeze_panes == "A2"


# ── the test-search parser and the version words ─────────────────────────────

def test_tag_is_a_documents_search_operator():
    from app.search_query import DOCUMENT_OPERATORS, document_clauses, parse

    assert "tag" in DOCUMENT_OPERATORS
    parsed = parse("indemnity tag:Closing -tag:#draft")
    assert parsed.filters["tag"] == ["Closing"] and parsed.excluded["tag"] == ["#draft"]
    params: dict = {}
    clauses = document_clauses(parsed, params)
    assert any("document_tags" in c and "NOT" not in c for c in clauses) and any(c.startswith("NOT") and "document_tags" in c for c in clauses)
    assert ["closing"] in params.values() and ["draft"] in params.values(), "lower-cased, # dropped"
    assert all("lower(dt.tag)" in c for c in clauses if "document_tags" in c), "compared case-insensitively"


def test_version_state_words():
    from app.documents.version_state import version_state_for

    assert [version_state_for(s) for s in ("Final", "Filed", "Executed", "Superseded", "Draft", None, "Anything")] == \
        ["final", "final", "executed", "superseded", "developing", "developing", "developing"]
    assert version_state_for("Draft", drafting="draft") == "draft"


# ── the login scripts ────────────────────────────────────────────────────────

def test_demo_code_reads_the_logins_file_and_matches_the_authenticator(tmp_path, monkeypatch, capsys):
    import demo_code
    from app.auth import totp

    secret = totp.new_secret()
    (tmp_path / "var").mkdir()
    (tmp_path / "var" / "demo-firm-logins.md").write_text(
        "# x\n\n## Firm A\n\nPassword (every account below): pw\n\n### Clara Dufour — Administrator\n\n"
        f"Email: clara@a.example\nAuthenticator secret: {secret}\nTitle: x\n\n"
        "## Firm B\n\nPassword (every account below): pw2\n\n### Anya Shah — Administrator\n\n"
        "Email: anya@b.example\nAuthenticator secret: " + totp.new_secret() + "\n", encoding="utf-8")
    monkeypatch.setattr(demo_code, "ROOT", tmp_path)
    people = demo_code.people()
    assert [(p[0], p[1], p[2]) for p in people] == [("Firm A", "Clara Dufour", "clara@a.example"), ("Firm B", "Anya Shah", "anya@b.example")]
    monkeypatch.setattr(sys, "argv", ["demo_code.py", "clara"])
    demo_code.main()
    out = capsys.readouterr().out
    assert "Clara Dufour" in out and "Anya" not in out
    assert re.match(r"^\d{6}   Clara Dufour", out)


def test_logins_script_reads_the_seeds_account_files(tmp_path, monkeypatch):
    import os
    from unittest import mock

    # The script loads .env when imported; that must not leak a machine's settings into the rest of the suite.
    with mock.patch.dict(os.environ):
        import write_demo_firm_logins as w

    (tmp_path / "var").mkdir()
    (tmp_path / "var" / "f.txt").write_text(
        "Dummy firm accounts\nPassword (all): correct-horse-battery\nTOTP: x\n\n"
        "clara.dufour <clara.dufour@harbourchambers.int> MEM-00002\n  secret: ABCDEF234567\n\n"
        "marcus.hale <marcus.hale@harbourchambers.int> MEM-00004\n  secret: ZYXWVU765432\n", encoding="utf-8")
    monkeypatch.setattr(w, "ROOT", tmp_path)
    password, secrets = w._accounts("f.txt")
    assert password == "correct-horse-battery"
    assert secrets == {"clara.dufour@harbourchambers.int": "ABCDEF234567", "marcus.hale@harbourchambers.int": "ZYXWVU765432"}


def test_run_demo_refuses_the_shared_database():
    out = subprocess.run(["sh", str(ROOT / "scripts" / "run_demo.sh"), "8197"], cwd=ROOT, capture_output=True, text=True, timeout=60,
                         env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(Path.home()),
                              "DATABASE_URL": "postgresql://legal:legal@localhost:55432/legal_memory"})
    assert out.returncode == 1 and "Refusing" in out.stderr and "legal_memory_ctx" in out.stderr


def test_real_people_are_replaced_by_fictional_names_everywhere():
    renames = {"S. Muralidhar": CC._fictional("S. Muralidhar"), "Muralidhar": CC._fictional("S. Muralidhar").split()[-1]}
    text = CC.scrub("Justice S. Muralidhar heard the application; Muralidhar J. reserved judgment. Muralidharan was absent.", renames)
    assert "Muralidhar " not in text and "Muralidhar J" not in text and "Muralidharan" in text, "whole words only"
    fake = CC._fictional("Lord Neuberger")
    assert re.fullmatch(r"[A-Z]\. [A-Z][a-z]+(?:-[A-Z][a-z]+)?", fake) and "Neuberger" not in fake and "Lord" not in fake
    assert CC._fictional("Gary Born") == CC._fictional("Gary Born"), "deterministic across runs"


def test_real_organisations_and_bank_codes_are_replaced_but_the_demo_cast_is_not():
    renames = {k: v for k, v in CC._known_renames().items() if CC._keep(k, CC._protected())}
    text = CC.scrub("Paid via Standard Chartered Bank, SWIFT Code SCBLSGSGXXX; audited by KPMG; IFSC Code ICIC0001234. "
                    "Aster Rowe Legal LLP acts for Vertex Cloud Systems Private Limited.", renames)
    assert "Standard Chartered" not in text and "KPMG" not in text and "SCBLSGSG" not in text and "ICIC0001234" not in text
    assert "Aster Rowe Legal LLP" in text and "Vertex Cloud Systems Private Limited" in text
    assert not CC._keep("Aster Rowe", CC._protected()) and not CC._keep("Sharma", CC._protected())
    assert CC.scrub_all({"a": ["line\nKPMG audited"]}, {"KPMG": "Ravel"}) == {"a": ["line\nRavel audited"]}, "names after a line break too"
