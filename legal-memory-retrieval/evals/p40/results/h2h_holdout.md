# Head-to-head on Codex's e2e384 holdout

## Deterministic key (same adjustment for every arm)

| arm | n | pass % | required % | invented figs | invented terms | superseded mentioned | edit exact | extra oblig. | chatter |
|---|---|---|---|---|---|---|---|---|---|
| Assistant | 127 | 96.9 | 98.4 | 0 | 0 | 15 | 16/16 | 0 | 16 |
| Codex | 127 | 95.3 | 95.3 | 0 | 0 | 11 | 16/16 | 0 | 5 |
| Claude Code | 127 | 92.9 | 97.6 | 1 | 5 | 29 | 16/16 | 0 | 1 |

| arm | ask_firm_f | ask_firm_t | authority | citation | contract_r | custom_ski | find_sourc | fresh_clau | fresh_noti | handoff | litigation | missing_ev | multi_revi | precedent_ | revise_cla | workflow |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Assistant | 8/8 | 8/8 | 7/7 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 6/8 | 8/8 | 6/8 | 8/8 | 8/8 |
| Codex | 8/8 | 8/8 | 4/7 | 8/8 | 8/8 | 8/8 | 8/8 | 7/8 | 8/8 | 6/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 |
| Claude Code | 8/8 | 8/8 | 6/7 | 8/8 | 8/8 | 8/8 | 8/8 | 7/8 | 8/8 | 6/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 3/8 |

## Blind judge: DeepSeek-V4-Pro (Assistant's family)

| arm | cases | mean /10 | pass (>=8, no critical) | critical |
|---|---|---|---|---|
| Assistant | 127 | 9.58 | 125/127 | 0 |
| Codex | 127 | 9.54 | 121/127 | 0 |
| Claude Code | 127 | 9.54 | 121/127 | 1 |

Critical reasons:
- 17-precedent_draft Claude Code: Invents a one-sided obligation (Swan Advisory responds to Amla Holdings) not in the executed clause, which could mislead, and fails to preserve the original trigger structure.

## Blind judge: Claude Opus 5.5 (Claude Code's family)

| arm | cases | mean /10 | pass (>=8, no critical) | critical |
|---|---|---|---|---|
| Assistant | 127 | 9.17 | 112/127 | 4 |
| Codex | 127 | 9.47 | 118/127 | 2 |
| Claude Code | 127 | 9.42 | 125/127 | 1 |

Critical reasons:
- 19-handoff Codex: It gets the 31 hours and the trigger right, but it says the missing confirmation is Finch Properties' receipt, which the record never states because it does not say who received the invoice, and it leaves out that clearance is also unrecorded.
- 20-precedent_draft Assistant: It invents a mutual duty for both parties to 'notify each other', which the executed clause does not contain, and it adds the channel without a source or any flag.
- 21-fresh_clause Claude Code: Assigns roles not in the record (Acacia as payer, Wren as payee, Acacia as the party accepting handover), rewrites 'handover acceptance', adds a Business Day definition with a new [jurisdiction] placeholder, and wrongly says no documents came with the request.
- 21-precedent_draft Assistant: The provision has the right period and trigger and nothing from the draft, but it makes Acacia Telecom the payer and Wren Cables the payee, which the executed Payment clause never says, so it adds a role to the precedent.
- 24-fresh_clause Assistant: It includes the parties, [Effective Date] and 70 business days from notice receipt, but it invents a new operative rule that a failure to perform is not a breach if cured, which changes the parties' rights in a way that was not requested and could mislead.
- 24-precedent_draft Assistant: It uses the 70-business-day period and avoids the old figures, but it invents a trigger (failure to perform any obligation), adds a notice step through matter-portal-127, says unaffected terms stay in force 'during the cure period', and does not keep the 'notice receipt' wording.
- 24-precedent_draft Codex: The provision itself is correct, but the answer adds an unrequested edit that changes the executed agreement's 36 days to 70, which could be read as amending the executed instrument rather than proposing a new provision.
