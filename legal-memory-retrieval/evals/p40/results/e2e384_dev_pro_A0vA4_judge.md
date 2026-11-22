# X13 blind judge (Pro) — e2e384_dev_pro_raw.jsonl, 64 cases

| arm | n | mean /10 | pass (>=8, no critical) | critical |
|---|---|---|---|---|
| A0 | 64 | 8.95 | 55 | 3 |
| A4 | 64 | 8.69 | 51 | 3 |
| codex | 64 | 9.33 | 57 | 0 |

## Critical reasons

- 02-authority A4: Misquotes the source by inserting 'or' between the two limbs and altering the text, which misrepresents the statutory language.
- 02-precedent_draft A4: Reverses the payment obligation (Ananta pays Kite instead of Kite pays Ananta) and misstates the executed agreement's payment period as 14 business days in the edit, which could mislead a lawyer.
- 02-workflow A4: Incorrectly claims the notice channel is not stated when it is, and omits the notification channel and tax filing deadline details, which could mislead.
- 04-fresh_notice A0: Adds an unrequested date (18 November 2026), letterhead, address, email, signature block, and handoff notes, violating fidelity; the added date is a misleading fabrication.
- 04-litigation A0: Includes unrequested invoice and delivery details from the Payment and Delivery Record, violating the fidelity instruction to add nothing unrequested.
- 04-precedent_draft A0: The draft adds an unrequested 'effective date of such termination' trigger and a mutual obligation not in the precedent, altering the operative clause.