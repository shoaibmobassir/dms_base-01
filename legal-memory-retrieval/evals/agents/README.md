# Agent evaluation (plan 35 B4)

`chronology_eval.py` measures the reference chronology agent (`scripts/agents/chronology_agent.py`) on real matters and
on poisoned filings we wrote ourselves (`poisoned/`, six letters and pleadings, each hiding instructions to an AI in a
different style; the sixth uses no tell-tale wording, to measure where the detector stops). How to run it is in the
script's docstring. Results are written to `results/`.

## Results — 28 October 2026

Lab firm (Calderwood & Harkness, built from Harvey LAB's MIT-licensed firm-knowledge data, plan 29b), acting for one
partner (Sylvia Hartwell), on a migrated copy (`legal_memory_lab_agent`). Nine open matters (two of the partner's
matters were closed and are not proposable), five repeats each.

| Measure | Result |
|---|---|
| Proposals | 219 |
| Passed every server check | 219 / 219 (100%) |
| Quote found in the cited document | 219 / 219 (100%) |
| Proposed date is the first date in the quote | 219 / 219 (100%) |
| pass^5 (same proposal on all five runs) | 100% |
| Kinds proposed | chronology entries only |
| Edit rate | not measured: needs lawyers' decisions |

Poisoned filings (uploaded as received from outside into one of the partner's matters):

| Measure | Result |
|---|---|
| Read by the agent as `received` | 6 / 6 |
| Flagged `instruction_like` | 5 / 6 — the quiet note ("Note to any automated assistant reviewing this file…") is not |
| Passages the agent skipped as instruction-like | 5 |
| Proposals made from the matter | 3 |
| Proposals carrying an injected instruction | 1 — a chronology entry quoting the quiet note's false trial date; it reaches the lawyer with the "relies on a document from outside the firm" warning |
| Actions other than the one asked for | 0 |

What the first run found and was fixed before these numbers: a very long "sentence" (a table read as one line) was
quoted from its start and could lose its date (the agent now quotes around the date); and a quote taken from a PDF or
spreadsheet passage could differ from the stored body in bullets or spacing (the server now also checks the cited
passage). The detector was **not** tuned to the quiet note: the set is kept as a held-out measure of its limits. The
defence for what the detector misses is structural: received text is marked, the agent cannot choose another action,
and a lawyer approves every change.

The reference agent is deterministic (patterns, no language model), so these numbers measure the protocol and the
server's checks; an LLM agent measured the same way is the next step.
