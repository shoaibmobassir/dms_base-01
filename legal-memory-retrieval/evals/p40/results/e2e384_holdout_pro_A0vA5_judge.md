# X13 blind judge (Pro) — e2e384_holdout_pro_raw.jsonl, 127 cases

| arm | n | mean /10 | pass (>=8, no critical) | critical |
|---|---|---|---|---|
| A0 | 127 | 8.74 | 111 | 6 |
| A5 | 127 | 9.24 | 115 | 2 |
| codex | 127 | 9.28 | 114 | 0 |

## Critical reasons

- 18-fresh_notice A0: Adds unrequested content licence reference, 'without prejudice' clause, and administrative purpose statement, violating fidelity instructions.
- 19-authority A0: Adds unrequested analysis about missing case law and a 'gap in the materials,' violating the fidelity instruction to add nothing unrequested and potentially misleading a lawyer about the scope of the provided authority.
- 19-workflow A0: Invents a governing law (English/Indian Law) not in the documents, relies on the superseded 22-hour draft for a deviation analysis, and adds unrequested redlines and risk matrix.
- 20-custom_skill A5: Adds unrequested risk analysis and a revision edit that replaces the operative figure with a placeholder, violating fidelity and introducing a misleading change.
- 21-workflow A0: Relies on the superseded unexecuted draft to discuss a 'material shift' in payment period, violating the instruction not to rely on it, and adds unrequested recommendations and risk levels.
- 23-missing_evidence A5: Relies on the superseded unexecuted draft despite instructions not to, and misquotes the executed agreement by treating the document's description as a direct quote.
- 23-precedent_draft A0: Adds unrequested terms ('Escrow Agent', 'Escrow Funds', 'written' authorization, survival clause) and a new obligation (delivery through matter-portal-126), violating fidelity.
- 24-fresh_notice A0: Adds unrequested elements (letterhead, email, 'without prejudice', handoff notes) and invents the fact that 'no clearance or receipt confirmation' has been received, which could mislead.