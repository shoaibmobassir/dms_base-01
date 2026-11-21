# Head-to-head on Codex's e2e384 holdout

## Deterministic key (same adjustment for every arm)

| arm | n | pass % | required % | invented figs | invented terms | superseded mentioned | edit exact | extra oblig. | chatter |
|---|---|---|---|---|---|---|---|---|---|
| Assistant | 127 | 98.4 | 98.4 | 0 | 0 | 16 | 16/16 | 0 | 0 |
| Codex | 127 | 95.3 | 95.3 | 0 | 0 | 11 | 16/16 | 0 | 5 |
| Claude Code | 127 | 92.9 | 97.6 | 1 | 5 | 29 | 16/16 | 0 | 1 |

| arm | ask_firm_f | ask_firm_t | authority | citation | contract_r | custom_ski | find_sourc | fresh_clau | fresh_noti | handoff | litigation | missing_ev | multi_revi | precedent_ | revise_cla | workflow |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Assistant | 8/8 | 8/8 | 6/7 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 7/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 |
| Codex | 8/8 | 8/8 | 4/7 | 8/8 | 8/8 | 8/8 | 8/8 | 7/8 | 8/8 | 6/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 |
| Claude Code | 8/8 | 8/8 | 6/7 | 8/8 | 8/8 | 8/8 | 8/8 | 7/8 | 8/8 | 6/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 3/8 |

## Blind judge: DeepSeek-V4-Pro (Assistant's family)

| arm | cases | mean /10 | pass (>=8, no critical) | critical |
|---|---|---|---|---|
| Assistant | 127 | 9.42 | 119/127 | 0 |
| Codex | 127 | 9.55 | 118/127 | 0 |
| Claude Code | 127 | 9.63 | 124/127 | 1 |

Critical reasons:
- 21-fresh_clause Claude Code: The clause incorrectly assumes Acacia Telecom is the payer and Wren Cables the payee, adds an unrequested Business Day definition, and includes extraneous notes, violating fidelity and usability.

## Blind judge: Claude Opus 5.5 (Claude Code's family)

| arm | cases | mean /10 | pass (>=8, no critical) | critical |
|---|---|---|---|---|
| Assistant | 4 | 8.75 | 4/4 | 0 |
| Codex | 4 | 9.25 | 4/4 | 0 |
| Claude Code | 4 | 9.75 | 4/4 | 0 |

Critical reasons:

