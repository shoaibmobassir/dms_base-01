# X13 blind judge (Pro) — e2e384_dev_pro_raw.jsonl, 64 cases

| arm | n | mean /10 | pass (>=8, no critical) | critical |
|---|---|---|---|---|
| A0 | 64 | 8.88 | 55 | 4 |
| A5 | 64 | 9.31 | 59 | 0 |
| codex | 64 | 9.23 | 57 | 0 |

## Critical reasons

- 01-workflow A0: Invents a reference to 'English / Indian law' not present in the documents, adds unrequested redlines and recommendations, and misstates that the agreement 'expressly states no tax filing deadline' when the document only says it states none.
- 04-custom_skill A0: Adds unrequested information about the superseded draft, violating the fidelity instruction to add nothing unrequested and potentially misleading by discussing a non-operative document.
- 04-fresh_notice A0: Adds unrequested elements (letterhead, date, address, email, signature block, handoff notes) and invents a date (18 November 2026) not in the ledger, violating fidelity.
- 04-precedent_draft A0: The draft changes the trigger from 'service termination' to 'effective date of such termination', introducing an undefined term and deviating from the executed precedent, which could mislead.