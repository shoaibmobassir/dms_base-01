"""How many people must approve an agent's proposal (plan 35, owner decision R2).

| Kind | Default | A firm may change it to |
|---|---|---|
| Note, chronology entry | One reviewer | Automatic, by an audited opt-in |
| Draft that stays in the matter as a Draft | One lawyer | Two lawyers |
| Court deadline (hearing, filing, limitation) | Two lawyers, locked | — |
| Other deadlines | Two lawyers | One lawyer, never automatic |
| Anything that would leave the firm (none yet) | Two lawyers, locked | — |

For a court deadline the second lawyer is the diary's own confirmation (``firm.calendar.confirm_deadline``: not the
lawyer who entered it, not its owner), so one approval is taken here and the second happens there. Automatic approval
never applies when a cited passage came from outside the firm. The number is fixed on the proposal when it is made;
changing the firm's rule later does not move proposals already waiting.

Risk-tiered approval follows the human-oversight guidance that every-action review leads to rubber-stamping (AWS
Well-Architected Agentic AI Lens; OWASP Top 10 for Agentic Applications, 2025).
"""
from __future__ import annotations

from dataclasses import dataclass

from app.firm.calendar import CONFIRM_KINDS


@dataclass(frozen=True)
class Rule:
    approvals: int              # 0 automatic, 1 one person, 2 two different people
    lawyer: bool                # every approver must be a lawyer
    diary_confirms: bool        # the second lawyer is the diary's confirmation (court deadlines)
    locked: bool                # the firm cannot lower it
    words: str                  # for the reviewer: who must approve


def _setting(conn, key: str, default: str) -> str:
    from app.firm import settings as firm_settings

    try:
        return str(firm_settings.get(conn, key))
    except Exception:  # noqa: BLE001 — a firm without the setting gets the default
        return default


def rule_for(conn, kind: str, payload: dict) -> Rule:
    if kind in ("matter.note", "matter.timeline_event"):
        if _setting(conn, "agents.notes_review", "single") == "auto":
            return Rule(0, False, False, False, "Approved automatically under the firm's setting")
        return Rule(1, False, False, False, "One person with edit access")
    if kind == "document.draft":
        if _setting(conn, "agents.draft_review", "one_lawyer") == "two_lawyers":
            return Rule(2, True, False, False, "Two lawyers")
        return Rule(1, True, False, False, "One lawyer")
    if kind == "matter.deadline":
        if (payload.get("kind") or "filing") in CONFIRM_KINDS:
            return Rule(1, True, True, True, "Two lawyers: one approves, a second confirms the date in the diary")
        if _setting(conn, "agents.other_deadline_review", "two_lawyers") == "one_lawyer":
            return Rule(1, True, False, False, "One lawyer")
        return Rule(2, True, False, False, "Two lawyers")
    # Anything new that would leave the firm is two lawyers until a rule says otherwise.
    return Rule(2, True, False, True, "Two lawyers")
