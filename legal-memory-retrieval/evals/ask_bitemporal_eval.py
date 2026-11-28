"""Offline Ask evidence ablation on a contract, amendments, and an intake correction.

Run with Python alone. Add --semantica in an environment with the upstream
checkout importable to cross-check source selection against its public adapter.
The time coordinates and exact source versions are graded together.
"""

from __future__ import annotations

import argparse
import json
import runpy
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path


@dataclass(frozen=True)
class Assertion:
    record_id: str
    clause: str
    value: str
    effective_from: str
    recorded_from: str
    effective_until: str | None = None
    recorded_until: str | None = None

    @property
    def id(self) -> str:
        return f"{self.record_id}:{self.clause}"

    @property
    def source_version(self) -> str:
        return self.record_id.split("-after-", 1)[0]


# V1's notice was the firm's understanding until V2 was received. At that
# point V2 was read as retroactive to Feb 1. V3 corrected that to Feb 10.
# V4 changes only the payment term, with a prospective effective date.
ROWS = (
    Assertion("v1", "notice", "30_days", "2026-01-01", "2026-01-02", recorded_until="2026-02-10"),
    Assertion("v1-after-v2", "notice", "30_days", "2026-01-01", "2026-02-10", "2026-02-01", "2026-02-18"),
    Assertion("v2", "notice", "45_days", "2026-02-01", "2026-02-10", recorded_until="2026-02-18"),
    Assertion("v1-after-v3", "notice", "30_days", "2026-01-01", "2026-02-18", "2026-02-10"),
    Assertion("v3", "notice", "60_days", "2026-02-10", "2026-02-18"),
    Assertion("v1", "payment", "net_30", "2026-01-01", "2026-01-02", recorded_until="2026-02-21"),
    Assertion("v1-after-v4", "payment", "net_30", "2026-01-01", "2026-02-21", "2026-03-01"),
    Assertion("v4", "payment", "net_15", "2026-03-01", "2026-02-21"),
    Assertion("v1", "forum", "mumbai", "2026-01-01", "2026-01-02", "2026-03-06"),
    # This conflicting source is deliberately left unresolved. The correct
    # outcome is to return both source IDs for review.
    Assertion("side-letter", "forum", "delhi", "2026-03-02", "2026-03-04"),
)


@dataclass(frozen=True)
class Case:
    name: str
    clause: str
    effective: str
    known: str
    expected: tuple[str, ...]


CASES = (
    Case("first contract not yet on file", "notice", "2026-01-01", "2026-01-01", ()),
    Case("original after intake", "notice", "2026-01-01", "2026-01-02", ("v1:notice",)),
    Case("before late amendment was received", "notice", "2026-02-05", "2026-02-09", ("v1:notice",)),
    Case("recording boundary", "notice", "2026-02-05", "2026-02-10", ("v2:notice",)),
    Case("validity boundary before correction", "notice", "2026-02-01", "2026-02-11", ("v2:notice",)),
    Case("date before amendment's original effective date", "notice", "2026-01-31", "2026-02-11", ("v1-after-v2:notice",)),
    Case("hindsight for the same day", "notice", "2026-02-05", "2026-02-18", ("v1-after-v3:notice",)),
    Case("corrected validity boundary", "notice", "2026-02-10", "2026-02-18", ("v3:notice",)),
    Case("historic belief after a later correction", "notice", "2026-02-10", "2026-02-17", ("v2:notice",)),
    Case("payment survives notice amendment", "payment", "2026-02-15", "2026-02-19", ("v1:payment",)),
    Case("prospective payment change before effective day", "payment", "2026-02-28", "2026-03-01", ("v1-after-v4:payment",)),
    Case("prospective payment change on effective day", "payment", "2026-03-01", "2026-03-01", ("v4:payment",)),
    Case("prospective payment change unknown", "payment", "2026-03-02", "2026-02-20", ("v1:payment",)),
    Case("conflicting amendment still unknown", "forum", "2026-03-03", "2026-03-03", ("v1:forum",)),
    Case("conflict in authorized evidence", "forum", "2026-03-03", "2026-03-04", ("side-letter:forum", "v1:forum")),
    Case("prior forum expires on its end date", "forum", "2026-03-06", "2026-03-06", ("side-letter:forum",)),
)


def covers(day: str, start: str, end: str | None) -> bool:
    return start <= day and (end is None or day < end)


def selections(case: Case, replay=None) -> dict[str, tuple[str, ...]]:
    clause = [row for row in ROWS if row.clause == case.clause]
    current = [row for row in clause if row.recorded_until is None]
    latest = max(current, key=lambda row: (row.effective_from, row.recorded_from))

    def ids(rows) -> tuple[str, ...]:
        return tuple(sorted(row.id for row in rows))

    result = {
        "latest_only": (latest.id,),
        "effective_time_only": ids(r for r in current if covers(case.effective, r.effective_from, r.effective_until)),
        "both_clocks": ids(r for r in clause
                           if covers(case.effective, r.effective_from, r.effective_until)
                           and covers(case.known, r.recorded_from, r.recorded_until)),
    }
    if replay:
        snapshot = replay.query_at(valid_at=case.effective, known_at=case.known)
        result["semantica"] = tuple(sorted(
            support.support_id for support in snapshot.active_supports if support.support_id.endswith(f":{case.clause}")
        ))
    return result


def semantica_replay():
    from semantica.reasoning import Rule, TemporalTruthMaintenanceAdapter

    def relationship(r: Assertion) -> dict:
        return {
            "source": "SupplyAgreement",
            "target": r.value,
            "type": r.clause,
            "valid_from": r.effective_from,
            "valid_until": r.effective_until,
            "recorded_at": r.recorded_from,
            "superseded_at": r.recorded_until,
            "metadata": {
                "source_version": r.source_version,
                "truth_maintenance": {
                    "support_id": r.id, "fact": f"{r.clause.capitalize()}(SupplyAgreement,{r.value})",
                },
            },
        }

    # Load the first intake and subsequent evidence in waves. Closing corrected
    # supports leaves earlier queries replayable on the same adapter.
    managed = TemporalTruthMaintenanceAdapter(
        rules=[Rule("payment", "Payment", ["Payment(SupplyAgreement,net_15)"], "Expedited(SupplyAgreement)")]
    )
    first_day = "2026-01-02"
    managed.sync({"relationships": [
        relationship(r) | {"superseded_at": None} for r in ROWS if r.recorded_from == first_day
    ]}, valid_at=first_day, known_at=first_day)
    last_day = "2026-03-06"
    managed.sync({"relationships": [relationship(r) for r in ROWS]}, valid_at=last_day, known_at=last_day)
    prior = managed.query_at(valid_at="2026-02-28", known_at=last_day)
    active = managed.query_at(valid_at="2026-03-01", known_at=last_day)
    assert "Expedited(SupplyAgreement)" not in prior.facts
    assert active.explain("Expedited(SupplyAgreement)").derivations[0].premises == (
        "Payment(SupplyAgreement, net_15)",
    )
    return managed


def utopia_lease_replay(checkout: Path) -> dict:
    """Use Utopia's distributed grader on its published lease timeline subset."""
    bench = runpy.run_path(str(checkout / "scripts/bench/corpora/contracts/lease_bench.py"))
    # Amendment dates and terms from the chronology in Utopia's contracts README.
    # The 10th amendment is conditional, so preserve its formula as text.
    amendments = [
        ("2020-02-18", "2020-03-17", "2020-05-07"),
        ("2020-03-17", "2020-04-14", "2020-06-04"),
        ("2020-04-14", "2020-05-26", "2020-07-16"),
        ("2020-05-26", "2020-06-09", "2020-07-30"),
        ("2020-06-08", "2020-06-23", "2020-08-13"),
        ("2020-06-26", "trigger date + 45 days", "trigger date + 96 days"),
    ]

    def timeline(values: list[tuple[str, str]]) -> list[dict]:
        return [{"holds_from": day, "holds_to": values[i + 1][0] if i + 1 < len(values) else None, "value": value}
                for i, (day, value) in enumerate(values)]

    facts = {
        "expansion_option_deadline": timeline([(start, option) for start, option, _ in amendments]),
        "expansion_budget_deadline": timeline([(start, budget) for start, _, budget in amendments]),
        "landlord": timeline([("2016-05-16", "HPBB1"), ("2020-08-13", "BBHQ1")]),
    }
    questions = [(prompt, clause, at, expected)
                 for prompt, _, clause, at, expected in bench["QUESTIONS"] if clause in facts]
    checks = []
    for prompt, clause, at, expected in questions:
        latest = facts[clause][-1]["value"]
        historical = [r["value"] for r in facts[clause] if bench["holds"](r, at)]
        checks.append({"question": prompt, "expected": expected, "latest": latest, "historical": historical})
    return {"cases": len(checks), "latest_only": sum(c["latest"] == c["expected"] for c in checks),
            "valid_time_filter": sum(c["historical"] == [c["expected"]] for c in checks), "details": checks}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--semantica", action="store_true")
    parser.add_argument("--utopia", type=Path, help="Optional checkout for the published lease replay")
    args = parser.parse_args()
    # Fail fast if a fixture coordinate has a typo.
    for case in CASES:
        date.fromisoformat(case.effective)
        date.fromisoformat(case.known)
    replay = semantica_replay() if args.semantica else None
    rows = [{**asdict(c), "retrieved": selections(c, replay)} for c in CASES]
    scores = {arm: sum(row["expected"] == row["retrieved"][arm] for row in rows)
              for arm in rows[0]["retrieved"]}
    result = {"cases": len(rows), "exact_with_provenance": scores, "details": rows}
    if args.utopia:
        replayed = utopia_lease_replay(args.utopia)
        result["utopia_lease_replay"] = replayed
        if replayed["valid_time_filter"] != replayed["cases"]:
            raise SystemExit(1)
    print(json.dumps(result, indent=2))
    if any(scores[arm] != len(rows) for arm in ("both_clocks", "semantica") if arm in scores):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
