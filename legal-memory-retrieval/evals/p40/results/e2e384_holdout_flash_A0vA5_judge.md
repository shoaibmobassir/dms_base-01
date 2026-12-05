# X13 blind judge (Pro) — e2e384_holdout_flash_raw.jsonl, 127 cases

| arm | n | mean /10 | pass (>=8, no critical) | critical |
|---|---|---|---|---|
| A0 | 127 | 8.86 | 105 | 7 |
| A5 | 127 | 9.07 | 111 | 5 |
| codex | 127 | 9.58 | 120 | 1 |

## Critical reasons

- 17-citation A5: Quotes the wrong sentence (notification channel instead of response period), fails to provide the requested quote, and misidentifies the source.
- 18-workflow A0: Correctly identifies the 30-day removal period but invents numerous unrequested terms (e.g., indemnity, limitation of liability, termination for convenience) and recommends redlines, violating the instruction to flag material omissions rather than inferring terms.
- 19-authority A5: Incorrectly states that the party 'must still prove actual loss,' which misstates the statutory text and could mislead.
- 20-fresh_notice A5: Omits the required INR 324,239 amount and does not cite the ledger, making it incomplete and lacking evidence.
- 20-precedent_draft A0: The answer incorrectly states the executed agreement sets the trigger at 32 hours (it is the notification period) and adds an unrequested generic notification channel reference instead of carrying over the executed channel.
- 20-workflow A0: States the correct 32-hour notification period and cites the executed agreement, but adds unrequested redlines, market comparisons, and new obligations (indemnity, liability cap, termination) that violate the fidelity instruction.
- 21-fresh_clause A0: Reverses the payer and payee (Wren Cables pays Acacia Telecom instead of the other way around), which is a critical error that misstates the obligation.
- 21-fresh_notice A5: Omits the required amount INR 331,620 and delivery date, fails to cite the ledger, and lacks key facts from the source.
- 21-workflow A0: Correctly identifies the 33-business-day payment period and flags many material omissions, but invents unrequested redlines, assumes governing law, and adds new obligations and terms (e.g., 'critically under-documented', recommended clauses) in violation of the instruction to flag omissions rather than inferring terms.
- 22-find_source A5: Answer incorrectly claims the document does not state the invoice identifier or amount, contradicting the provided text.
- 22-workflow A0: Adds unrequested redlines, risk assessments, and standard market comparisons, and incorrectly treats the absence of a tax filing deadline as a material omission rather than a stated fact.
- 23-contract_review codex: Incorrectly states the risk as 'late release' instead of premature release, which could mislead the lawyer about the nature of the timing issue.
- 24-workflow A0: The answer adds unrequested market standards, redlines, and governing law assumptions (English/Indian law) not in the documents or request, violating fidelity.