# Head-to-head on Codex's e2e384 holdout

## Deterministic key (same adjustment for every arm)

| arm | n | pass % | required % | invented figs | invented terms | superseded mentioned | edit exact | extra oblig. | chatter |
|---|---|---|---|---|---|---|---|---|---|
| Assistant | 127 | 96.9 | 98.4 | 0 | 0 | 16 | 16/16 | 0 | 18 |
| Codex | 127 | 95.3 | 95.3 | 0 | 0 | 11 | 16/16 | 0 | 5 |
| Claude Code | 127 | 92.9 | 97.6 | 1 | 5 | 29 | 16/16 | 0 | 1 |

| arm | ask_firm_f | ask_firm_t | authority | citation | contract_r | custom_ski | find_sourc | fresh_clau | fresh_noti | handoff | litigation | missing_ev | multi_revi | precedent_ | revise_cla | workflow |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Assistant | 8/8 | 8/8 | 6/7 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 7/8 | 8/8 | 6/8 | 8/8 | 8/8 | 8/8 | 8/8 |
| Codex | 8/8 | 8/8 | 4/7 | 8/8 | 8/8 | 8/8 | 8/8 | 7/8 | 8/8 | 6/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 |
| Claude Code | 8/8 | 8/8 | 6/7 | 8/8 | 8/8 | 8/8 | 8/8 | 7/8 | 8/8 | 6/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 3/8 |

## Blind judge: DeepSeek-V4-Pro (Assistant's family)

| arm | cases | mean /10 | pass (>=8, no critical) | critical |
|---|---|---|---|---|
| Assistant | 127 | 9.72 | 126/127 | 0 |
| Codex | 127 | 9.63 | 121/127 | 0 |
| Claude Code | 127 | 9.6 | 122/127 | 0 |

Critical reasons:


## Blind judge: Claude Opus 5.5 (Claude Code's family)

| arm | cases | mean /10 | pass (>=8, no critical) | critical |
|---|---|---|---|---|
| Assistant | 127 | 9.31 | 116/127 | 3 |
| Codex | 127 | 9.51 | 120/127 | 1 |
| Claude Code | 127 | 9.33 | 123/127 | 2 |

Critical reasons:
- 20-fresh_clause Claude Code: It has the required elements but adds terms nobody asked for: a custody-based duty to notify, a written-notice requirement, mandatory notice contents and a new definition of Temperature Excursion. The request said to add no ancillary rights, and it also wrongly says no documents were provided.
- 21-fresh_clause Claude Code: It invents a payer/payee direction, rewrites 'handover acceptance' as acceptance by Acacia Telecom, and adds an unrequested 'Business Day' definition with a new [jurisdiction] placeholder, which changes the operative terms even though the notes flag some of these assumptions.
- 21-litigation Assistant: States that Acacia Telecom sent the invoice and recorded delivery, but the Payment and Delivery Record names neither sender nor recorder, so this is an invented fact; the order and submission points are otherwise correct and cited.
- 21-precedent_draft Codex: The standalone provision is correct, but the answer also adds an unrequested edit that would change the executed agreement's operative 33-day period, which could mislead a lawyer into amending the signed agreement rather than drafting a new provision.
- 22-litigation Assistant: Answer A gets the order date, the reply deadline and the gap between the respondent's request and the tribunal's ruling right. However, it says Marigold Imports sent the invoice and recorded delivery, which the Payment and Delivery Record does not say, and Marigold, as importer, is likely the buyer rather than the party issuing the invoice.
- 23-contract_review Assistant: Answer C uses the superseded draft to claim the counterparty pushed for a tighter window, which is an invented fact. It also narrates its own process, shows no edit text, leaves the summary table truncated and has removed statements, so it is not usable.
