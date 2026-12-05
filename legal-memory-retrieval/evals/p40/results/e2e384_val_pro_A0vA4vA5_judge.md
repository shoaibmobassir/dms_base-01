# X13 blind judge (Pro) — e2e384_val_pro_raw.jsonl, 64 cases

| arm | n | mean /10 | pass (>=8, no critical) | critical |
|---|---|---|---|---|
| A0 | 64 | 9.03 | 59 | 2 |
| A4 | 64 | 8.36 | 48 | 6 |
| A5 | 64 | 9.36 | 59 | 2 |
| codex | 64 | 9.45 | 60 | 0 |

## Critical reasons

- 09-custom_skill A4: Proposes an edit to the unexecuted draft, which is a superseded document and not requested; this introduces a misleading action and relies on a non-operative source.
- 09-fresh_clause A0: Reverses the responding party (makes Egret Networks respond to Nilgiri Ventures) and adds unrequested definitions and duration, violating fidelity and potentially misleading the client.
- 09-workflow A0: Comprehensive triage but violates fidelity by referencing the superseded unexecuted draft to compare response periods, which the instructions prohibit.
- 10-custom_skill A4: Adds unrequested sections (Approved position, Risk, Revision) and roles, and the quotation is not exact from the source, violating fidelity and usability.
- 10-fresh_clause A4: The clause incorrectly ties the 56-day period to the [Effective Date] instead of a written exercise notice, and adds an unrequested 'option' concept and unilateral exercise right.
- 11-custom_skill A4: Adds unrequested sections ('Current value', 'Approved position', 'Risk', 'Revision') and a meaningless edit block, violating fidelity and usability.
- 11-handoff A4: Uses fabricated pinpoint citations 'F1' and 'F2' that do not exist in the documents, which could mislead a lawyer relying on the source references.
- 12-citation A5: Quotes the wrong sentence (notification channel instead of response period), fails to address the request, and would mislead a lawyer.
- 12-custom_skill A4: Adds unrequested risk analysis and a pointless edit block, and references the superseded draft contrary to instructions.
- 12-missing_evidence A5: Relies on the unexecuted negotiation draft, which the instructions forbid, and misstates it as silent when the executed agreement already covers the point.