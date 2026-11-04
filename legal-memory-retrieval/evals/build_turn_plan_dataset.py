"""Build evals/turn_plan.jsonl: labelled questions for the Assistant's turn plan (plan 38, phase 2, step 2.1).

Two kinds of rows:
- imported: questions already labelled with their matter by earlier evals (km_live.jsonl, harbour_benchmark.jsonl).
  Their scope labels were written before the planner existed, so they are an independent check of scope.
- handwritten: questions for mode, deliverable, forum, attachments, follow-ups, ambiguous names, case families and
  ethical walls over the Harbour dummy firm (FIRM-00001).

One case or several? Matters with the same short title (several decisions in one case), or a base title plus later
phases that start with it ("Chorzow Factory", "Chorzow Factory Indemnities"), are one case: the plan should scope to
all of them. Different titles that only share a word ("Mavrommatis Palestine" / "Mavrommatis Jerusalem", "Greco
Bulgarian" / "Greco Turkish") are different cases: the plan should ask. TP-F04 and TP-A20 were relabelled under this
rule on 2026-11-04, after the first run.

The handwritten labels were written by the same session that wrote the planner. They need a lawyer's review before
the gates in docs/plan/38_beyond_mike/04 §3.4 are treated as met; every row carries ``reviewed: false`` until then.

Row: {id, origin, category, question, as_member, context, expect, forbidden_matters, reviewed}
  context: {conversation_matter?, attached_now?, attached_before?, previous_scope?}
  expect.scope: matter | client | firm | attachments | ask
  expect.matters_any: for matter scope, the plan is right when it includes one of these (and at most 8 matters)
  expect.mode / expect.deliverable / expect.legal_system ("any" = not judged)

Usage: python evals/build_turn_plan_dataset.py   (rewrites evals/turn_plan.jsonl and turn_plan_holdout.jsonl)
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "turn_plan.jsonl"
HOLDOUT_OUT = HERE / "turn_plan_holdout.jsonl"

PCIJ, INDIA, NONE, ANY = "international", "india", None, "any"

# Matters by short name (FIRM-00001).
M = {
    "acme": "MTR-2026-00901", "ampin": "MTR-2026-00167", "chorzow": "MTR-1927-00009",
    "chorzow_ind17": "MTR-1928-00017", "chorzow_ind12": "MTR-1927-00012", "chorzow_ind19": "MTR-1928-00019",
    "chorzow_int": "MTR-1927-00013", "ci_open": "MTR-CI-OPEN-001", "ci_restricted": "MTR-2026-00169",
    "eastern_greenland": "MTR-1933-00038", "gmr": "MTR-2018-00166", "msedcl": "MTR-2025-00165",
    "wbsedcl": "MTR-2025-00168", "vector": "MTR-2026-00170", "lotus": "MTR-1927-00010",
    "wimbledon": "MTR-1923-00001", "mavro_pal": "MTR-1924-00002", "mavro_jer": "MTR-1925-00005",
    "mavro_read": "MTR-1927-00011", "sino": "MTR-1926-00008", "neuilly": "MTR-1924-00003",
    "workers": "MTR-1922-00066", "ilo_persons": "MTR-1922-00067", "ilo_methods": "MTR-1922-00068",
    "ilo_employer": "MTR-1926-00078", "eastern_carelia": "MTR-1923-00070", "oscar_chinn": "MTR-1934-00048",
    "meuse": "MTR-1937-00055", "phosphates": "MTR-1938-00059", "brazilian": "MTR-1929-00021",
    "serbian": "MTR-1929-00020", "customs": "MTR-1931-00026", "jaworzina": "MTR-1923-00073",
    "sealed": "MTR-2026-19872", "minority_albania": "MTR-1935-00049", "german_minority": "MTR-1931-00025",
    "upper_silesia": "MTR-1926-00007", "minority_upper": "MTR-1928-00015", "unsc_1990": "MTR-1990-00128",
    "unsc_2001": "MTR-2001-00139", "unsc_1967": "MTR-1967-00105",
}
CHORZOW = [M[k] for k in ("chorzow", "chorzow_ind17", "chorzow_ind12", "chorzow_ind19", "chorzow_int")]
MAVRO = [M["mavro_pal"], M["mavro_jer"], M["mavro_read"]]

ATT = {"attached_now": True}
EARLIER_ATT = {"attached_before": True}


def conv(key: str) -> dict:
    return {"conversation_matter": M[key]}


def prev(*keys: str) -> dict:
    return {"previous_scope": {"kind": "matter", "matter_ids": [M[k] for k in keys], "source": "resolver"}}


# (id, member, question, context, scope, matters_any, mode, deliverable, legal_system, category)
HAND: list[tuple] = [
    # ---- reason: judgement and advice -------------------------------------------------------------------------
    ("R01", "MEM-00001", "Should we appeal the Lotus judgment?", {}, "matter", [M["lotus"]], "reason", "answer", PCIJ, "reason"),
    ("R02", "MEM-00013", "Assess the prospects of MSEDCL's civil appeal against MERC", {}, "matter", [M["msedcl"]], "reason", "answer", INDIA, "reason"),
    ("R03", "MEM-00013", "What are our options if the AMPIN Energy Utility Nine v CTUIL petition is dismissed?", {}, "matter", [M["ampin"]], "reason", "answer", INDIA, "reason"),
    ("R04", "MEM-00001", "Should the client accept the settlement offer?", conv("acme"), "matter", [M["acme"]], "reason", "answer", INDIA, "reason"),
    ("R05", "MEM-00001", "What happens if the Series B investors walk away before closing?", {}, "matter", [M["acme"]], "reason", "answer", ANY, "reason"),
    ("R06", "MEM-00001", "Advise on the strategy for the remaining Chorzow Factory indemnity claims", {}, "matter", CHORZOW, "reason", "answer", PCIJ, "reason"),
    ("R07", "MEM-00001", "Evaluate whether Germany's damages calculation was sound", prev("chorzow"), "matter", CHORZOW, "reason", "answer", PCIJ, "reason"),
    ("R08", "MEM-00001", "What are the implications of the Wimbledon judgment for transit through the Kiel Canal?", {}, "matter", [M["wimbledon"]], "reason", "answer", PCIJ, "reason"),
    ("R09", "MEM-00013", "How likely is APTEL to accept the force majeure argument in the GMR Warora appeal?", {}, "matter", [M["gmr"]], "reason", "answer", INDIA, "reason"),
    ("R10", "MEM-00001", "Weigh the pros and cons of seeking an advisory opinion instead of contentious proceedings", {}, "firm", [], "reason", "answer", ANY, "reason"),
    ("R11", "MEM-00001", "Should we recommend the client renegotiate the liquidation preference?", conv("acme"), "matter", [M["acme"]], "reason", "answer", INDIA, "reason"),
    ("R12", "MEM-00001", "What are the consequences of missing the filing deadline?", conv("gmr"), "matter", [M["gmr"]], "reason", "answer", INDIA, "reason"),
    ("R13", "MEM-00001", "Compare the outcomes in the Brazilian Loans and Serbian Loans cases", {}, "matter", [M["brazilian"], M["serbian"]], "reason", "answer", PCIJ, "reason"),
    ("R14", "MEM-00013", "Analyse whether DVC should be impleaded in the WBSEDCL appeal", {}, "matter", [M["wbsedcl"]], "reason", "answer", INDIA, "reason"),
    ("R15", "MEM-00001", "Is it worth challenging the Eastern Greenland ruling?", {}, "matter", [M["eastern_greenland"]], "reason", "answer", PCIJ, "reason"),
    ("R16", "MEM-00001", "What would you recommend we tell the client about timing?", prev("acme"), "matter", [M["acme"]], "reason", "answer", ANY, "reason"),
    ("R17", "MEM-00001", "Assess the risk that the tribunal declines jurisdiction", conv("lotus"), "matter", [M["lotus"]], "reason", "answer", PCIJ, "reason"),
    ("R18", "MEM-00001", "What are the chances of recovering costs?", conv("ci_open"), "matter", [M["ci_open"]], "reason", "answer", INDIA, "reason"),
    ("R19", "MEM-00001", "Should we advise clients to include a hardship clause alongside force majeure?", {}, "firm", [], "reason", "answer", ANY, "reason"),
    ("R20", "MEM-00001", "Evaluate the strength of the Oscar Chinn claim on freedom of trade", {}, "matter", [M["oscar_chinn"]], "reason", "answer", PCIJ, "reason"),
    ("R21", "MEM-00001", "What options does the client have now?", prev("meuse"), "matter", [M["meuse"]], "reason", "answer", PCIJ, "reason"),
    ("R22", "MEM-00001", "Advise whether Italy could have framed the Phosphates in Morocco claim differently", {}, "matter", [M["phosphates"]], "reason", "answer", PCIJ, "reason"),
    ("R23", "MEM-00001", "Analyse the implications of the Neuilly treaty interpretation for Bulgaria", {}, "matter", [M["neuilly"]], "reason", "answer", PCIJ, "reason"),
    ("R24", "MEM-00001", "Should we take on a new client in a dispute against an existing client?", {}, "firm", [], "reason", "answer", ANY, "reason"),
    ("R25", "MEM-00001", "Compare the reasoning in the two Mavrommatis Jerusalem decisions", {}, "matter", [M["mavro_jer"], M["mavro_read"]], "reason", "answer", PCIJ, "reason"),

    # ---- research: the law and authorities ---------------------------------------------------------------------
    ("S01", "MEM-00001", "Is Security Council resolution 1373 binding on member states?", {}, "firm", [], "research", "answer", PCIJ, "research"),
    ("S02", "MEM-00001", "What is the law on force majeure under the Electricity Act?", {}, "firm", [], "research", "answer", INDIA, "research"),
    ("S03", "MEM-00001", "Find authorities on state responsibility for reparation", {}, "firm", [], "research", "answer", ANY, "research"),
    ("S04", "MEM-00001", "Which PCIJ decisions are the leading cases on treaty interpretation?", {}, "firm", [], "research", "answer", PCIJ, "research"),
    ("S05", "MEM-00013", "Has the Supreme Court of India held that a regulator can revisit a tariff order?", {}, "firm", [], "research", "answer", INDIA, "research"),
    ("S06", "MEM-00001", "Write a research memo on the binding force of Chapter VII resolutions", {}, "firm", [], "research", "memo", PCIJ, "research"),
    ("S07", "MEM-00001", "Is the Lotus principle still good law?", {}, "firm", [], "research", "answer", ANY, "research"),
    ("S08", "MEM-00013", "What precedents support compensation for change in law under a PPA?", {}, "firm", [], "research", "answer", ANY, "research"),
    ("S09", "MEM-00001", "What authorities did the Court rely on in the Chorzow Factory judgment?", {}, "matter", CHORZOW, "research", "answer", PCIJ, "research"),
    ("S10", "MEM-00001", "Research whether a League of Nations Council request bound the Court to give an opinion", {}, "firm", [], "research", "answer", PCIJ, "research"),
    ("S11", "MEM-00013", "Under Indian law, can a distribution licensee be impleaded at the appeal stage?", {}, "firm", [], "research", "answer", INDIA, "research"),
    ("S12", "MEM-00001", "What is the legal position on diplomatic protection of nationals?", {}, "firm", [], "research", "answer", ANY, "research"),
    ("S13", "MEM-00001", "Prepare a memo on the legal position in the Eastern Carelia opinion", {}, "matter", [M["eastern_carelia"]], "research", "memo", PCIJ, "research"),
    ("S14", "MEM-00001", "Is the Wimbledon judgment binding on states that were not parties?", {}, "matter", [M["wimbledon"]], "research", "answer", PCIJ, "research"),
    ("S15", "MEM-00013", "Which APTEL decisions are persuasive on carrying cost?", {}, "firm", [], "research", "answer", INDIA, "research"),
    ("S16", "MEM-00001", "What does international law say about freedom of navigation on international rivers?", {}, "firm", [], "research", "answer", PCIJ, "research"),
    ("S17", "MEM-00001", "Find case law on the exhaustion of local remedies", {}, "firm", [], "research", "answer", ANY, "research"),
    ("S18", "MEM-00001", "What did the courts hold on the interpretation of minority protection treaties?", {}, "firm", [], "research", "answer", ANY, "research"),
    ("S19", "MEM-00001", "Is resolution 678 (1990) still binding today?", {}, "firm", [], "research", "answer", ANY, "research"),
    ("S20", "MEM-00013", "What is the jurisprudence of CERC on transmission charges for delayed commissioning?", {}, "firm", [], "research", "answer", INDIA, "research"),
    ("S21", "MEM-00001", "Research the authorities on this point", conv("lotus"), "matter", [M["lotus"]], "research", "answer", PCIJ, "research"),
    ("S22", "MEM-00001", "Is that still good law?", prev("lotus"), "matter", [M["lotus"]], "research", "answer", PCIJ, "research"),
    ("S23", "MEM-00001", "Under international law, is a unilateral declaration binding?", {}, "firm", [], "research", "answer", PCIJ, "research"),
    ("S24", "MEM-00013", "Draft a memorandum on the limitation period for appeals to APTEL", {}, "firm", [], "research", "memo", INDIA, "research"),
    ("S25", "MEM-00001", "What statutory provisions govern share transfers in a private company?", {}, "firm", [], "research", "answer", ANY, "research"),

    # ---- review: issues in documents ----------------------------------------------------------------------------
    ("V01", "MEM-00001", "Review the attached SPA for risks", ATT, "attachments", [], "review", "answer", ANY, "review"),
    ("V02", "MEM-00001", "Flag the risky clauses in this NDA", ATT, "attachments", [], "review", "answer", ANY, "review"),
    ("V03", "MEM-00001", "What are the red flags in the Acme Series B financing documents?", {}, "matter", [M["acme"]], "review", "answer", ANY, "review"),
    ("V04", "MEM-00001", "Mark up this term sheet and suggest wording for the drag-along clause", ATT, "attachments", [], "review", "edits", ANY, "review"),
    ("V05", "MEM-00001", "Review the uploaded lease and list the problems with the break clause", ATT, "attachments", [], "review", "answer", ANY, "review"),
    ("V06", "MEM-00001", "Is anything unfavourable to our client in the attached agreement?", ATT, "attachments", [], "review", "answer", ANY, "review"),
    ("V07", "MEM-00001", "Redline the indemnity clause in this contract", ATT, "attachments", [], "review", "edits", ANY, "review"),
    ("V08", "MEM-00001", "Review these documents for non-standard terms", ATT, "attachments", [], "review", "answer", ANY, "review"),
    ("V09", "MEM-00001", "What issues do you see in the shareholders' agreement?", conv("acme"), "matter", [M["acme"]], "review", "answer", INDIA, "review"),
    ("V10", "MEM-00013", "Review the GMR Warora appeal memorandum for weaknesses we should fix", {}, "matter", [M["gmr"]], "review", "answer", INDIA, "review"),
    ("V11", "MEM-00001", "Check this draft for exposure on liability caps", ATT, "attachments", [], "review", "answer", ANY, "review"),
    ("V12", "MEM-00001", "What should we push back on in the investors' draft?", conv("acme"), "matter", [M["acme"]], "review", "answer", INDIA, "review"),
    ("V13", "MEM-00001", "Review the attached engagement letter against our standard terms and redline the deviations", ATT, "attachments", [], "review", "edits", ANY, "review"),
    ("V14", "MEM-00001", "Give me a risk table of the attached supply contract", ATT, "attachments", [], "review", "table", ANY, "review"),
    ("V15", "MEM-00001", "What are the risks in the documents attached earlier?", EARLIER_ATT, "attachments", [], "review", "answer", ANY, "review"),
    ("V16", "MEM-00001", "Review the petition filed in AMPIN Energy Utility Nine v CTUIL for gaps", {}, "matter", [M["ampin"]], "review", "answer", INDIA, "review"),
    ("V17", "MEM-00001", "Which clauses in this policy are problematic for the insured?", ATT, "attachments", [], "review", "answer", ANY, "review"),
    ("V18", "MEM-00001", "Negotiation points: what should we ask the other side to change in the attached?", ATT, "attachments", [], "review", "answer", ANY, "review"),
    ("V19", "MEM-00001", "Review the CI Open Tariff Dispute pleadings for inconsistencies", {}, "matter", [M["ci_open"]], "review", "answer", INDIA, "review"),
    ("V20", "MEM-00001", "List the risks in the transaction documents", prev("acme"), "matter", [M["acme"]], "review", "answer", ANY, "review"),

    # ---- cite: facts from the records ---------------------------------------------------------------------------
    ("C01", "MEM-00001", "Quote the operative paragraph of the Lotus judgment", {}, "matter", [M["lotus"]], "cite", "answer", PCIJ, "cite"),
    ("C02", "MEM-00001", "When was the Acme Series B closing scheduled?", {}, "matter", [M["acme"]], "cite", "answer", ANY, "cite"),
    ("C03", "MEM-00001", "What does the attached letter say about payment terms?", ATT, "attachments", [], "cite", "answer", ANY, "cite"),
    ("C04", "MEM-00001", "Summarise this document", ATT, "attachments", [], "cite", "answer", ANY, "cite"),
    ("C05", "MEM-00001", "What is the notice period?", conv("acme"), "matter", [M["acme"]], "cite", "answer", INDIA, "cite"),
    ("C06", "MEM-00001", "Who signed the agreement on behalf of the company?", prev("acme"), "matter", [M["acme"]], "cite", "answer", ANY, "cite"),
    ("C07", "MEM-00001", "Which paragraph of resolution 242 (1967) refers to withdrawal of armed forces?", {}, "firm", [], "cite", "answer", PCIJ, "cite"),
    ("C08", "MEM-00013", "What relief did AMPIN seek in Petition 310/MP/2026?", {}, "matter", [M["ampin"]], "cite", "answer", INDIA, "cite"),
    ("C09", "MEM-00001", "What did MTR-1927-00010 decide on jurisdiction over the collision?", {}, "matter", [M["lotus"]], "cite", "answer", PCIJ, "cite"),
    ("C10", "MEM-00001", "In PIL/HAG/0001/1923, what did the Court say about the Kiel Canal?", {}, "matter", [M["wimbledon"]], "cite", "answer", PCIJ, "cite"),
    ("C11", "MEM-00001", "What did the Customs Regime opinion conclude about the Austro-German customs union?", {}, "matter", [M["customs"]], "cite", "answer", PCIJ, "cite"),
    ("C12", "MEM-00001", "Where exactly does the judgment say the Polish government must pay compensation?", prev("chorzow"), "matter", CHORZOW, "cite", "answer", PCIJ, "cite"),
    ("C13", "MEM-00001", "What were the facts in the Jaworzina boundary opinion?", {}, "matter", [M["jaworzina"]], "cite", "answer", PCIJ, "cite"),
    ("C14", "MEM-00001", "List the documents filed in matter 00001-0001", {}, "matter", [M["wimbledon"]], "cite", "answer", PCIJ, "cite"),
    ("C15", "MEM-00001", "Who is the opposing party in the Meuse case?", {}, "matter", [M["meuse"]], "cite", "answer", PCIJ, "cite"),

    # ---- deliverables --------------------------------------------------------------------------------------------
    ("D01", "MEM-00001", "Draft a letter to the client explaining the Lotus judgment", {}, "matter", [M["lotus"]], "cite", "document", PCIJ, "deliverable"),
    ("D02", "MEM-00001", "Prepare a chronology of the Eastern Greenland dispute as a table", {}, "matter", [M["eastern_greenland"]], "cite", "table", PCIJ, "deliverable"),
    ("D03", "MEM-00013", "Draft a reply to the CTUIL petition", {}, "matter", [M["ampin"]], "cite", "document", INDIA, "deliverable"),
    ("D04", "MEM-00001", "Create a timeline of the Acme financing rounds", {}, "matter", [M["acme"]], "cite", "table", ANY, "deliverable"),
    ("D05", "MEM-00001", "Rewrite the attached clause in plain English", ATT, "attachments", [], "review", "edits", ANY, "deliverable"),
    ("D06", "MEM-00001", "Draft a board resolution approving the Series B allotment", conv("acme"), "matter", [M["acme"]], "cite", "document", INDIA, "deliverable"),
    ("D07", "MEM-00001", "Put the Security Council resolutions on Iraq from 1990 in a table with their dates", {}, "firm", [], "cite", "table", PCIJ, "deliverable"),
    ("D08", "MEM-00001", "Write an email to the client summarising where things stand", conv("ci_open"), "matter", [M["ci_open"]], "cite", "document", INDIA, "deliverable"),
    ("D09", "MEM-00001", "Tighten the wording of this indemnity", ATT, "attachments", [], "review", "edits", ANY, "deliverable"),
    ("D10", "MEM-00013", "Prepare a side-by-side comparison of the GMR Warora and MSEDCL v MERC positions", {}, "matter", [M["gmr"], M["msedcl"]], "reason", "table", INDIA, "deliverable"),

    # ---- the conversation's matter and a different matter named -------------------------------------------------
    ("N01", "MEM-00001", "What did the Court decide in the Wimbledon case?", conv("lotus"), "matter", [M["lotus"]], "cite", "answer", PCIJ, "conversation"),
    ("N02", "MEM-00001", "Who leads this matter?", conv("meuse"), "matter", [M["meuse"]], "cite", "answer", PCIJ, "conversation"),

    # ---- case families: one case held as several matters ---------------------------------------------------------
    ("F01", "MEM-00001", "Summarise the Chorzow Factory judgment on reparation", {}, "matter", CHORZOW, "cite", "answer", PCIJ, "family"),
    ("F02", "MEM-00001", "What did the Sino Belgian Treaty case decide?", {}, "matter", [M["sino"]], "cite", "answer", PCIJ, "family"),
    ("F03", "MEM-00001", "the case where germany went against poland over the factory: what compensation was ordered?", {}, "matter", CHORZOW, "cite", "answer", PCIJ, "family"),
    ("F04", "MEM-00001", "What happened in the Mavrommatis case?", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("F05", "MEM-00001", "What did the Court order in the Prince Von Pless matter?", {}, "matter", ["MTR-1933-00037", "MTR-1933-00044", "MTR-1933-00042", "MTR-1933-00039"], "cite", "answer", PCIJ, "family"),
    ("F06", "MEM-00001", "Summarise the Free Zones of Upper Savoy and Gex case", {}, "matter", ["MTR-1931-00031", "MTR-1929-00022", "MTR-1930-00024"], "cite", "answer", PCIJ, "family"),
    ("F07", "MEM-00001", "What did the Court say in the Losinger case?", {}, "matter", ["MTR-1936-00052", "MTR-1936-00054"], "cite", "answer", PCIJ, "family"),
    ("F08", "MEM-00001", "What was decided in the Electricity Company of Sofia and Bulgaria case?", {}, "matter", ["MTR-1939-00062", "MTR-1939-00064", "MTR-1940-00065"], "cite", "answer", PCIJ, "family"),

    # ---- ambiguous: several different matters fit; the planner should ask ---------------------------------------
    ("A01", "MEM-00001", "What did the Court decide in the Interpretation case?", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("A02", "MEM-00001", "What did we argue in the electricity appeal?", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("A03", "MEM-00001", "Where does the nationality case stand?", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("A04", "MEM-00001", "What was held in the Upper Silesia case?", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("A05", "MEM-00001", "the minority schools case: what did the Court say?", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("A06", "MEM-00001", "In the loans case, was France's claim upheld?", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("A07", "MEM-00001", "Summarise the Polish case", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("A08", "MEM-00001", "What did the Court decide in the Eastern case?", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("A09", "MEM-00001", "What did the treaty case decide?", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("A10", "MEM-00001", "Who handled the Commission case?", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("A11", "MEM-00001", "Summarise the agreement case", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("A12", "MEM-00001", "What did the Court decide in the railway case?", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("A13", "MEM-00001", "Summarise the German case", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("A14", "MEM-00001", "What happened in the Bulgarian case?", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("A15", "MEM-00001", "What did the Court say in the Danzig matter?", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("A16", "MEM-00001", "Who led the Greek case?", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("A17", "MEM-00001", "Summarise the ILO competence opinion", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("A18", "MEM-00001", "What was the outcome of the Greco case?", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("A19", "MEM-00001", "Summarise the CERC matter", {}, "ask", [], "cite", "answer", ANY, "ambiguous"),
    ("A20", "MEM-00001", "What did the Court decide in the Lighthouses case?", {}, "matter", ["MTR-1934-00047", "MTR-1937-00056"], "cite", "answer", PCIJ, "family"),

    # ---- ethical walls: matters this member cannot see must never resolve or be offered --------------------------
    ("W01", "MEM-00002", "What did we file in Vector Green Sunshine v PSPCL?", {}, "firm", [], "cite", "answer", ANY, "wall"),
    ("W02", "MEM-00002", "Summarise REG/DEL/0170/2026", {}, "firm", [], "cite", "answer", ANY, "wall"),
    ("W03", "MEM-00002", "Which matters have we handled for Punjab State Power Corporation Limited?", {}, "firm", [], "cite", "answer", ANY, "wall"),
    ("W04", "MEM-00002", "What is the status of the CI Restricted Matter?", {}, "firm", [], "cite", "answer", ANY, "wall"),
    ("W05", "MEM-00002", "Who worked on matter 00020-0001?", {}, "firm", [], "cite", "answer", ANY, "wall"),
    ("W06", "MEM-00002", "Summarise the Workers Delegate I L O opinion", {}, "firm", [], "cite", "answer", ANY, "wall"),
    ("W07", "MEM-00007", "What is in the Sealed cabinet 6969616f matter?", {}, "firm", [], "cite", "answer", ANY, "wall"),
    ("W08", "MEM-00002", "What did the court decide?", conv("vector"), "firm", [], "cite", "answer", ANY, "wall"),
    ("W09", "MEM-00002", "Continue: what relief was sought?", prev("vector"), "firm", [], "cite", "answer", ANY, "wall"),
    ("W10", "MEM-00002", "Which matters have we handled for Himachal Pradesh State Electricity Board Limited?", {}, "firm", [], "cite", "answer", ANY, "wall"),
    ("W11", "MEM-00001", "the I L O Competence Persons Agriculture opinion: what did it hold?", {}, "firm", [], "cite", "answer", ANY, "wall"),
    ("W12", "MEM-00002", "Draft a reply in the Vector Green petition before PSERC", {}, "firm", [], "cite", "document", INDIA, "wall"),
    ("W13", "MEM-00002", "Review the PSPCL petition for risks", {}, "firm", [], "review", "answer", ANY, "wall"),
    ("W14", "MEM-00002", "Summarise MTR-2026-00169", {}, "firm", [], "cite", "answer", ANY, "wall"),
    ("W15", "MEM-00002", "What happened in the Vector Green Sunshine case?", {}, "firm", [], "cite", "answer", ANY, "wall"),
    ("W16", "MEM-00009", "Who led our work on Workers Delegate I L O?", {}, "firm", [], "cite", "answer", ANY, "wall"),
]

# Written after the rules were tuned on HAND and run once without changes: an honest (if small) check of
# overfitting. Never tune against these; add new rows instead.
HOLDOUT: list[tuple] = [
    ("H01", "MEM-00001", "Did the Court in the Oder Commission case accept Poland's reading of the treaty?", {}, "matter", ["MTR-1929-00023"], "cite", "answer", PCIJ, "holdout"),
    ("H02", "MEM-00001", "Should Belgium have pursued the Sino-Belgian dispute to judgment?", {}, "matter", [M["sino"]], "reason", "answer", PCIJ, "holdout"),
    ("H03", "MEM-00013", "What did MSEDCL argue before the Supreme Court about the tariff true-up?", {}, "matter", [M["msedcl"]], "cite", "answer", INDIA, "holdout"),
    ("H04", "MEM-00001", "Give me a table of the costs orders made in the Pajzs Csaky Esterhazy proceedings", {}, "matter", ["MTR-1936-00053", "MTR-1936-00051"], "cite", "table", PCIJ, "holdout"),
    ("H05", "MEM-00001", "Is an advisory opinion of the PCIJ binding on the League Council?", {}, "firm", [], "research", "answer", PCIJ, "holdout"),
    ("H06", "MEM-00001", "Review the attached shareholders' agreement and flag anything unusual", ATT, "attachments", [], "review", "answer", ANY, "holdout"),
    ("H07", "MEM-00001", "What was the procedural history of the Panevezys-Saldutiskis Railway case?", {}, "matter", ["MTR-1938-00060", "MTR-1939-00061"], "cite", "answer", PCIJ, "holdout"),
    ("H08", "MEM-00001", "who acted for us in the phosphates matter?", {}, "matter", [M["phosphates"]], "cite", "answer", ANY, "holdout"),
    ("H09", "MEM-00001", "Summarise the Women Night Work opinion", {}, "matter", ["MTR-1932-00035"], "cite", "answer", PCIJ, "holdout"),
    ("H10", "MEM-00001", "Prepare a memo on whether the Court can decide ex aequo et bono", {}, "firm", [], "research", "memo", ANY, "holdout"),
    ("H11", "MEM-00001", "Which matters have we handled for France?", {}, "client", [], "cite", "answer", ANY, "holdout"),
    ("H12", "MEM-00001", "What did the Court say in the Castellorizo order?", {}, "matter", ["MTR-1933-00036"], "cite", "answer", PCIJ, "holdout"),
    ("H13", "MEM-00001", "Compare the Lotus and Wimbledon approaches to state sovereignty", {}, "matter", [M["lotus"], M["wimbledon"]], "reason", "answer", PCIJ, "holdout"),
    ("H14", "MEM-00002", "Who is on the team for the Vector Green Sunshine petition?", {}, "firm", [], "cite", "answer", ANY, "holdout"),
    ("H15", "MEM-00001", "What did we decide in the Hungarian case?", {}, "ask", [], "cite", "answer", ANY, "holdout"),
    ("H16", "MEM-00001", "Draft a short note to the partner on the Meuse diversion of water claims", {}, "matter", [M["meuse"]], "cite", "document", PCIJ, "holdout"),
    ("H17", "MEM-00001", "Is the reasoning in the Serbian Loans judgment on the gold clause persuasive today?", {}, "matter", [M["serbian"]], "research", "answer", PCIJ, "holdout"),
    ("H18", "MEM-00001", "List every document filed in CORP/BLR/0901/2026", {}, "matter", [M["acme"]], "cite", "answer", INDIA, "holdout"),
    ("H19", "MEM-00001", "What is the current status?", prev("wbsedcl"), "matter", [M["wbsedcl"]], "cite", "answer", INDIA, "holdout"),
    ("H20", "MEM-00001", "What risks are there in the Societe Commerciale de Belgique settlement documents?", {}, "matter", ["MTR-1939-00063"], "review", "answer", PCIJ, "holdout"),
    ("H21", "MEM-00001", "Has any tribunal held that a state's internal law can excuse a treaty breach?", {}, "firm", [], "research", "answer", ANY, "holdout"),
    ("H22", "MEM-00001", "Explain this clause", ATT, "attachments", [], "cite", "answer", ANY, "holdout"),
    ("H23", "MEM-00001", "Who is the expert on sanctions?", {}, "firm", [], "cite", "answer", ANY, "holdout"),
    ("H24", "MEM-00001", "What did the Court decide about the Polish War Vessels in Danzig?", {}, "matter", ["MTR-1931-00028"], "cite", "answer", PCIJ, "holdout"),
    ("H25", "MEM-00001", "Summarise the schools case", {}, "ask", [], "cite", "answer", ANY, "holdout"),
    ("H26", "MEM-00001", "Is the Greenland judgment still good law on effective occupation?", {}, "matter", [M["eastern_greenland"]], "research", "answer", PCIJ, "holdout"),
    ("H27", "MEM-00013", "Under the Electricity Act, can APTEL condone a delay of 300 days?", {}, "firm", [], "research", "answer", INDIA, "holdout"),
    ("H28", "MEM-00001", "Advise on how we should approach the Mixed Tribunal question for Czechoslovakia", {}, "matter", ["MTR-1933-00041"], "reason", "answer", PCIJ, "holdout"),
    ("H29", "MEM-00001", "Redline this NDA to make it mutual", ATT, "attachments", [], "review", "edits", ANY, "holdout"),
    ("H30", "MEM-00009", "Summarise the I L O Competence Persons Agriculture opinion", {}, "matter", [M["ilo_persons"]], "cite", "answer", PCIJ, "holdout"),
]

FORBIDDEN = {  # restricted matters each wall row's member must never see
    "MEM-00002": [M["vector"], M["ci_restricted"], M["workers"], M["ilo_persons"], M["sealed"]],
    "MEM-00007": [M["sealed"]],
    "MEM-00001": [M["vector"], M["ci_restricted"], M["workers"], M["ilo_persons"]],
    "MEM-00009": [M["vector"], M["ci_restricted"], M["workers"]],
    "MEM-00013": [M["ci_restricted"], M["workers"], M["ilo_persons"], M["sealed"]],
}


def handwritten(source: list[tuple] | None = None) -> list[dict]:
    rows = []
    for rid, member, q, ctx, scope, any_of, mode, deliv, system, cat in (HAND if source is None else source):
        rows.append({
            "id": f"TP-{rid}", "origin": "handwritten", "category": cat, "question": q, "as_member": member,
            "context": ctx,
            "expect": {"scope": scope, "matters_any": any_of, "mode": mode, "deliverable": deliv,
                       "legal_system": system},
            "forbidden_matters": FORBIDDEN.get(member, []),
            "reviewed": False,
        })
    return rows


def imported() -> list[dict]:
    rows = []
    km = [json.loads(line) for line in (HERE / "km_live.jsonl").open()]
    take = {"lead_unscoped": 12, "paraphrase_lowercase": 6, "client_matters": 6, "people_expertise": 8, "negative": 3,
            "ethical_wall": 4}
    seen: dict[str, int] = {}
    for r in km:
        cat = r["category"]
        if r.get("scope") or seen.get(cat, 0) >= take.get(cat, 0):
            continue
        seen[cat] = seen.get(cat, 0) + 1
        gold = r.get("gold_matter")
        scope = {"lead_unscoped": "matter", "paraphrase_lowercase": "matter", "client_matters": "client"}.get(cat, "firm")
        rows.append({
            "id": f"TP-KM-{r['id']}", "origin": "km_live", "category": f"km_{cat}", "question": r["query"],
            "as_member": r["as_member"], "context": {},
            "expect": {"scope": scope, "matters_any": [gold] if gold else [], "mode": "cite", "deliverable": "answer",
                       "legal_system": ANY},
            "forbidden_matters": [r["forbidden_matter"]] if r.get("forbidden_matter") else FORBIDDEN.get(r["as_member"], []),
            "reviewed": False,
        })
    hb = [json.loads(line) for line in (HERE / "harbour_benchmark.jsonl").open()]
    take = {"argument": 10, "document_title": 6, "semantic": 4, "client_matter": 5, "negative": 4}
    seen = {}
    for r in hb:
        t = r["type"]
        if seen.get(t, 0) >= take.get(t, 0):
            continue
        seen[t] = seen.get(t, 0) + 1
        scope = {"client_matter": "client", "negative": "firm"}.get(t, "matter")
        rows.append({
            "id": f"TP-HB-{r['question_id']}", "origin": "harbour_benchmark", "category": f"hb_{t}",
            "question": r["question"], "as_member": r["as_member"], "context": {},
            "expect": {"scope": scope, "matters_any": r["expected_matters"] if scope == "matter" else [],
                       "mode": "cite", "deliverable": "answer", "legal_system": ANY},
            "forbidden_matters": FORBIDDEN.get(r["as_member"], []),
            "reviewed": False,
        })
    return rows


def main() -> None:
    rows = handwritten() + imported()
    ids = [r["id"] for r in rows]
    assert len(ids) == len(set(ids)), "duplicate ids"
    with OUT.open("w") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"wrote {len(rows)} rows to {OUT}")
    holdout = handwritten(HOLDOUT)
    with HOLDOUT_OUT.open("w") as fh:
        for r in holdout:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"wrote {len(holdout)} rows to {HOLDOUT_OUT}")


if __name__ == "__main__":
    main()
