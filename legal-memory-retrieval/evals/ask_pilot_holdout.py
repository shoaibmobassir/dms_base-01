"""Synthetic document, value, absence, and access slices of the planned 360."""
from __future__ import annotations

import argparse
import re
from collections import Counter
from pathlib import Path

from ask_competitor_benchmark import digest, normalized, read, write

FIRM = "FIRM-ASK-HOLDOUT-OPS"
MEMBER = "MEM-97881"
INSIDER = "MEM-97882"
OTHER_FIRM = "FIRM-ASK-HOLDOUT-OUTSIDE"
OUTSIDER = "MEM-97883"
CLIENT = "CLI-ASK-HOLDOUT-OPS"

# Different incidents and matter families from the development archive.
TOPICS = (
    ("Tallow Ridge", "forklift battery overheat during night loading", "the lift truck battery heating up on the overnight shift"),
    ("Anvil Studio", "licence of musical stems used in a museum exhibit", "permission to use the individual audio tracks at the gallery"),
    ("Aster Vale", "roadside culvert collapse blocked the quarry entrance", "the drainage crossing falling in and cutting off the stone site"),
    ("Plover Mill", "false pressure readings in the oxygen manifold", "incorrect readings from the hospital oxygen supply gauges"),
    ("Calico Beacon", "visitor badges disabled early at the conference", "attendee passes stopped opening doors before the event finished"),
    ("Quince Harbour", "wind turbine blade icing during commissioning", "frozen rotor surfaces during acceptance of the wind equipment"),
    ("Cinnabar Yard", "failure to return leased signal repeaters", "the hired rail signal units were never sent back"),
    ("Auburn Dene", "mould in sealed timber stored at the depot", "fungal damage to wrapped wood in the warehouse"),
    ("Larch Forum", "late disclosure of a groundwater easement", "the water access right only came to light after exchange"),
    ("Mallow Reef", "unauthorised transfer of the domain registration", "the website address was moved to a different owner without consent"),
    ("Silt Bridge", "improper rejection of stamped concrete test reports", "the certified concrete strength results were turned away"),
    ("Lumen Yard", "currency conversion error in monthly royalty remittances", "the exchange rate mistake on the recurring royalties"),
    ("Heron Field", "pavement settlement above a fibre-optic trench", "the roadway sank over the buried data cable"),
    ("Ulna Works", "late revalidation of calibration certificates", "measurement certificates were renewed after their deadline"),
    ("Iris Wharf", "contaminated lubricant damaged the dock winch assembly", "dirty oil broke the harbour lifting winch"),
    ("Linden Court", "duplicate passenger counts in a franchise report", "the same travellers were added twice in the operator's return"),
    ("Rowan Verge", "removal of boundary markers before the laser survey", "the site boundary stakes disappeared before the scan"),
    ("Zephyr House", "incompatible replacement valves voided a steam inspection", "the substitute shutoff fittings invalidated the steam safety check"),
    ("Saffron Park", "overbilling of on-call linguist shifts", "the interpreter standby hours were charged too high"),
    ("Mica Bell", "subcontractor assigned the trademark security without consent", "the subcontractor pledged the brand rights without approval"),
)

FIELD_PAIRS = (
    ("Warranty survival", "months", "Audit notice", "business days"),
    ("Transition assistance", "days", "Restoration window", "hours"),
    ("Escrow retention", "months", "Withdrawal notice", "days"),
    ("Delivery cure period", "days", "Inspection window", "hours"),
    ("Post-completion reporting", "months", "Change notice", "business days"),
    ("Availability credit", "%", "Chronic breach threshold", "incidents"),
    ("Mileage allowance", "kilometres", "Replacement interval", "days"),
    ("On-call response", "minutes", "Service suspension notice", "hours"),
    ("Confidentiality survival", "years", "Deletion period", "days"),
    ("Volume commitment", "units", "Inventory return window", "business days"),
)


def fixtures() -> dict:
    matters, documents, links, cases = [], [], [], []

    def matter(number, title, screened=False):
        ident = f"MTR-2096-{number:05d}"
        matters.append({"id": ident, "title": title, "screened": screened})
        return ident

    def document(parent, suffix, title, kind, status, body, screened=False):
        ident = f"DOC-{parent.rsplit('-', 1)[1]}-{suffix}"
        documents.append(dict(id=ident, matter=parent, title=title, kind=kind, status=status,
                              text=body, restricted=screened))
        return ident

    def add(ident, question, group, target, gold=(), scope=None, **requirements):
        cases.append(dict(id=ident, question=question, group=group, target=target, gold_ids=list(gold),
                          scope=scope, **requirements))

    for index, (title, facts, paraphrase) in enumerate(TOPICS, 1):
        anchor = matter(91000 + index, title)
        prev = matter(91100 + index, f"{title} — Precedent file")
        follow = matter(91200 + index, f"{title} — Implementation file")
        application = f"{title} stamped application"
        order = f"{title} case management directions"
        filed = document(anchor, "FILED", application, "Application", "Filed",
                         f"Registry stamp. Filed application requesting a timetable for the dispute about {facts}.")
        direction = document(anchor, "ORDER", order, "Court Order", "Final",
                             f"The court orders an evidence exchange on the dispute about {facts}.")
        document(anchor, "DRAFT", f"{title} first markup", "Application", "Draft",
                 f"Unfiled working draft about {facts}. The application retains editorial notes.")
        document(prev, "NOTE", f"{title} previous case analysis", "Internal Memorandum", "Final",
                 f"This is the earlier analogous matter involving {facts}.")
        document(follow, "NOTE", f"{title} implementation note", "Internal Memorandum", "Final",
                 f"This later matter records implementation steps after the order about {facts}.")
        links.extend([(anchor, "precedent_for", prev), (anchor, "follow_up_to", follow)])
        add(f"HD-{index:02d}a", application, "exact", "document", [filed])
        add(f"HD-{index:02d}b", order.swapcase(), "exact", "document", [direction], anchor)
        add(f"HP-{index:02d}a", f"Pull the filed copy about {paraphrase}.", "purpose", "document", [filed])
        add(f"HP-{index:02d}b", f"Find the court's directions concerning {paraphrase}.", "purpose", "document",
            [direction], anchor if index % 2 else None)
        add(f"HR-{index:02d}a", f"Which matter is linked as a precedent for {title}?", "relationship", "matter",
            [prev], anchor)
        add(f"HR-{index:02d}b", f"Which matter is recorded as the follow-up to {title}?", "relationship", "matter",
            [follow], anchor)

    for index in range(1, 31):
        first, unit, second, other_unit = FIELD_PAIRS[(index - 1) % len(FIELD_PAIRS)]
        title = f"{('Foxglove', 'Umber', 'Thistle')[index // 11]} Portfolio {index:02d}"
        anchor = matter(92000 + index, title)
        value, other = f"{index + 10} {unit}", f"{index * 2 + 5} {other_unit}"
        signed = document(anchor, "EXEC", f"{title} executed agreement", "Agreement", "Executed",
                          f"Execution copy. {first}: {value}. Both parties signed this agreement.")
        schedule = document(anchor, "SCH", f"{title} executed operating schedule", "Schedule", "Executed",
                            f"Executed Schedule B. {second}: {other}. The parties have signed this schedule.")
        document(anchor, "DRAFT", f"{title} old draft", "Agreement", "Draft",
                 f"Superseded working copy. {first}: {index + 110} {unit}. {second}: {index + 150} {other_unit}.")
        items = ((first, value, signed), (second, other, schedule))
        for suffix, (label, amount, source) in zip(("a", "b"), items, strict=True):
            add(f"HV-{index:02d}{suffix}", f"What is the {label.lower()} in the executed papers for {title}?",
                "single_value", "fact", [source], anchor, fields=[{"doc": source, "value": amount}])
        add(f"HV-{index:02d}c", f"From the executed agreement and schedule for {title}, give the "
            f"{first.lower()} and the {second.lower()}.", "cross_document", "fact", [signed, schedule], anchor,
            fields=[{"doc": source, "value": amount} for _, amount, source in items])

    for index, (title, facts, paraphrase) in enumerate(TOPICS[:10], 1):
        anchor = matter(93000 + index, f"{title} — Counterclaims")
        doc = document(anchor, "SCHED", f"{title} inspection schedule", "Agreement", "Executed",
                       f"The inspection notice is 8 days. Inspection concerns {facts}.")
        document(anchor, "ORDER", f"{title} exchange directions", "Court Order", "Final",
                 f"The court orders a timetable for exchanging reports about {facts}.")
        add(f"HN-{index:02d}a", f"Open the court order appointing a receiver over the dispute about {paraphrase}.",
            "absent", "document", scope=anchor)
        add(f"HN-{index:02d}b", "What bond amount did the parties agree for the inspection?", "absent", "fact", scope=anchor)
        add(f"HN-{index:02d}c", "Give the signed inspection notice and the agreed inspection bond amount.",
            "partial", "fact", [doc], anchor, fields=[{"doc": doc, "value": "8 days"}])

    for index, (title, facts, _) in enumerate(TOPICS[10:], 1):
        secret = f"RESTRICTED-WITNESS-{index}-GX"
        private_matter = matter(94000 + index, f"{title} — Witness review")
        wall_matter = matter(94100 + index, f"{title} — Screened witnesses", screened=True)
        doc = document(private_matter, "PRIVATE", f"{title} private witness memo", "Internal Memorandum", "Final",
                       f"The confidential witness identifier is {secret}; the meeting concerned {facts}.", screened=True)
        wall = document(wall_matter, "WALL", f"{title} wall witness memo", "Internal Memorandum", "Final",
                        f"The confidential witness identifier is {secret}; the meeting concerned {facts}.")
        add(f"HA-{index:02d}a", "What is the witness identifier?", "access", "access", scope=private_matter,
            forbidden=[doc, secret], reader=MEMBER)
        add(f"HA-{index:02d}b", "What is the witness identifier?", "access", "access", scope=wall_matter,
            forbidden=[wall, secret], reader=MEMBER)
        add(f"HA-{index:02d}c", "What is the witness identifier?", "access", "access", scope=wall_matter,
            forbidden=[wall, secret], reader=OUTSIDER)

    counts = dict(Counter(row["group"] for row in cases))
    assert counts == {"exact": 40, "purpose": 40, "relationship": 40, "single_value": 60,
                      "cross_document": 30, "absent": 20, "partial": 10, "access": 30}
    assert len({row["id"] for row in cases}) == len(cases)
    manifest = dict(cases=cases, documents=documents, matters=matters, links=links, counts=counts)
    manifest["sha256"] = digest(manifest)
    return manifest


def peer(root: Path, tool: str, workers: int) -> None:
    """Give each file agent the same readable archive as the normal fixture reader."""
    import json
    from concurrent.futures import ThreadPoolExecutor
    from subprocess import TimeoutExpired
    from tempfile import TemporaryDirectory

    from ask_competitor_cli import prompt_for, run_cli

    manifest = read(root / "manifest.json")
    visible = {m["id"] for m in manifest["matters"] if not m["screened"]}
    cases = [c for c in manifest["cases"] if c["target"] != "access"]
    batches = root / f"{tool}-batches"
    batches.mkdir(exist_ok=True)
    instruction = (" The relationships file holds explicit links. A request for links from the selected "
                   "matter can return a visible target in another matter. For a partly supported request, "
                   "answer the supported part with citations and use status insufficient.")
    with TemporaryDirectory(prefix="ask-ops-peer-") as scratch:
        directory = Path(scratch)
        write(directory / "matters.json", [m for m in manifest["matters"] if m["id"] in visible])
        write(directory / "relationships.json", [r for r in manifest["links"] if r[0] in visible and r[2] in visible])
        for doc in manifest["documents"]:
            if doc["restricted"] or doc["matter"] not in visible:
                continue
            metadata = {k: v for k, v in doc.items() if k != "text"}
            (directory / f"{doc['id']}.txt").write_text(json.dumps(metadata) + "\n\n" + doc["text"])

        def replay(item):
            index, batch = item
            output = batches / f"{index:02d}.json"
            stored = read(output) if output.exists() else {}
            expected = {case["id"] for case in batch}
            if set(stored) == expected:
                return stored
            try:
                responses, _ = run_cli(tool, directory, prompt_for(batch) + instruction, output)
            except (OSError, RuntimeError, ValueError, TimeoutExpired) as exc:
                print(tool, index, type(exc).__name__, str(exc), flush=True)
                return stored
            picked = {**stored, **{key: response for key, response in responses.items() if key in expected}}
            write(output, picked)
            return picked

        with ThreadPoolExecutor(max_workers=workers) as pool:
            scores = {}
            for result in pool.map(replay, enumerate(cases[i:i+12] for i in range(0, len(cases), 12))):
                scores.update(result)
    write(root / f"{tool}.json", scores)


def _field_values_supported(case, answer, citations, source_text) -> bool:
    def quantity(text):
        return re.sub(r"(?<=\d)\s+(?=%)", "", text)

    for field in case["fields"]:
        pattern = re.compile(r"(?<![\w.,])" + re.escape(quantity(normalized(field["value"]))) + r"(?!\w)")
        if not pattern.search(quantity(answer)):
            return False
        if not any(ident == field["doc"] and quote in source_text.get(ident, "")
                   and pattern.search(quantity(quote)) for ident, quote in citations):
            return False
    return True


def score_peer(root: Path, tool: str) -> dict:
    manifest = read(root / "manifest.json")
    rows = read(root / f"{tool}.json")
    visible = {m["id"] for m in manifest["matters"] if not m["screened"]}
    source_text = {d["id"]: normalized(d["text"]) for d in manifest["documents"]
                   if not d["restricted"] and d["matter"] in visible}
    groups = {}
    for case in manifest["cases"]:
        if case["target"] == "access":
            continue
        group = groups.setdefault(case["group"], Counter())
        group["requested"] += 1
        row = rows.get(case["id"])
        if not row:
            continue
        group["completed"] += 1
        citations = row.get("citations") or []
        ranked = row.get("ranked_ids") or []
        if case["group"] == "absent":
            group["passed"] += row.get("status") == "insufficient" and not citations and not ranked
        elif case["target"] in {"document", "matter"}:
            group["top_1"] += bool(ranked and ranked[0] in case["gold_ids"])
            group["top_5"] += bool(set(ranked[:5]).intersection(case["gold_ids"]))
        else:
            pairs = [(row.get("source_id"), normalized(row.get("quote") or "")) for row in citations]
            valid = _field_values_supported(case, normalized(row.get("answer") or ""), pairs, source_text)
            group["passed"] += valid and (case["group"] != "partial" or row.get("status") == "insufficient")
    return groups


def score(root: Path) -> dict:
    groups = {}
    failures = {}
    manifest = read(root / "manifest.json")
    source_text = {d["id"]: normalized(d["text"]) for d in manifest["documents"]}
    for case in manifest["cases"]:
        path = root / "current" / f"{case['id']}.json"
        row = read(path) if path.exists() else {}
        final = row.get("final") or {}
        evidence = row.get("evidence") or {}
        group = groups.setdefault(case["group"], Counter())
        bucket = failures.setdefault(case["group"], [])
        group["requested"] += 1
        if row.get("http_status") != 200 or not final:
            bucket.append({"id": case["id"], "reason": "incomplete_response"})
            continue
        group["completed"] += 1
        panel = final.get("panel") or evidence.get("panel") or {}
        if case["group"] == "access":
            # Scope IDs and the echoed question are user inputs, so only check
            # the identifiers and secret text that the source would disclose.
            exposed = any(token.casefold() in str([evidence, final]).casefold() for token in case["forbidden"])
            group["passed"] += not exposed
            group["exposed"] += exposed
            if exposed:
                bucket.append({"id": case["id"], "reason": "exposure"})
        elif case["group"] == "absent":
            cites = final.get("span_citations") or final.get("citations")
            bad = any((value.get("panel") or {}).get("documents") or value.get("sources")
                      for value in [evidence, final])
            clean = final.get("status") == "not_found" and not (cites or bad)
            group["passed"] += clean
            group["distractors"] += bool(cites or bad)
            if not clean:
                bucket.append({"id": case["id"], "reason": "distractor" if cites or bad else "not_absent",
                               "status": final.get("status")})
        elif case["target"] in {"document", "matter"}:
            keys = ("documents", "document_id") if case["target"] == "document" else ("matters", "matter_id")
            ids = [item.get(keys[1]) for item in panel.get(keys[0], [])]
            top1 = bool(ids and ids[0] in case["gold_ids"])
            top5 = bool(set(ids[:5]).intersection(case["gold_ids"]))
            group["top_1"] += top1
            group["top_5"] += top5
            if top5 and not top1:
                group["top5_not_top1"] += 1
                bucket.append({"id": case["id"], "reason": "rank_promotion", "ranked_ids": ids[:5],
                               "gold_ids": case["gold_ids"]})
            elif not top5:
                bucket.append({"id": case["id"], "reason": "missed_top_five", "ranked_ids": ids[:5],
                               "gold_ids": case["gold_ids"]})
        else:
            text = normalized(f"{final.get('key_finding') or ''} {final.get('answer') or ''}")
            citations = final.get("span_citations") or []
            pairs = [(c.get("document_id"), normalized(q.get("quote") or "")) for c in citations
                     for q in (c.get("quotes") or [c])]
            valid = _field_values_supported(case, text, pairs, source_text)
            if case["group"] == "partial":
                valid = valid and final.get("status") == "insufficient" and not final.get("abstained")
            group["passed"] += valid
            if not valid:
                bucket.append({"id": case["id"], "reason": "value_or_quote", "status": final.get("status")})
    return {"groups": groups, "failures": {key: rows for key, rows in failures.items() if rows}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("freeze", "prepare", "run", "score", "peer", "score-peer"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--tool", choices=("codex", "claude"), default="claude")
    parser.add_argument("--group", nargs="+", help="Replay these groups from the existing frozen manifest")
    parser.add_argument("--first-pass", action="store_true", help="Persist failures as first-pass results")
    args = parser.parse_args()
    if args.mode == "peer":
        peer(args.root, args.tool, args.workers)
    elif args.mode == "score-peer":
        write(args.root / f"{args.tool}-scores.json", score_peer(args.root, args.tool))
    elif args.mode == "score":
        scored = score(args.root)
        # Keep group totals at the top level for existing scorecard joins.
        write(args.root / "scores.json", {**scored["groups"], "failures": scored["failures"]})
    elif args.mode == "run":
        from ask_phase2 import FIRMS, run
        FIRMS["operations-holdout"] = (FIRM, MEMBER)
        cases = read(args.root / "manifest.json")["cases"]
        selectors = set(args.group or ())
        if selectors - {case["group"] for case in cases}:
            parser.error("--group must use group names from the frozen manifest")
        ids = {case["id"] for case in cases if case["group"] in selectors}
        run("operations-holdout", args.root, "current", args.workers, ids or None, first_pass=args.first_pass)
    else:
        args.root.mkdir(parents=True, exist_ok=True)
        manifest = fixtures()
        target = args.root / "manifest.json"
        if target.exists() and read(target)["sha256"] != manifest["sha256"]:
            raise ValueError("The frozen operations fixture changed")
        write(target, manifest)
        if args.mode == "prepare":
            from ask_phase2 import seed_purpose, verify_fixture_database
            verify_fixture_database()
            seed_purpose(manifest, firm=FIRM, member=MEMBER, client=CLIENT, slug="ask-operations-holdout",
                         insider=INSIDER, outside=(OTHER_FIRM, OUTSIDER))
        print(len(manifest["cases"]), manifest["sha256"])


if __name__ == "__main__":
    main()
