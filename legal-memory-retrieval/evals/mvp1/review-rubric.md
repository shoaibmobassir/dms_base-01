# Blind lawyer review

Give each reviewer the assignment, client role, exact source version, approved positions, any attachments, and two anonymized outputs with randomized order. For editing include the original, proposed redline and accepted preview. For workflows include the inputs, evidence, output and any open questions. Use de-identified lawyer feedback to add cases after the first round. Hold out entire matters and precedent families.

Score each relevant criterion 0 for materially incorrect or missing, 1 for usable with corrective work, and 2 for correct as delivered.

| Criterion | Look for |
| --- | --- |
| Client and instructions | Correct party, perspective, requested work product, scope and version |
| Material terms | Correct amounts, units, triggers, conditions, remedies, dates and dependencies |
| Evidence and citation | Sources support material propositions and the citation opens at the correct version and passage |
| Minimal edits | The requested change is complete and surrounding language, style and numbering retain their intended effect |
| Completeness | Required clauses, findings, cross-references and outputs are present |
| Treatment of uncertainty | Missing facts, unavailable sources and conflicts are flagged for counsel |
| Lawyer usability | Artifact is editable and reviewable with acceptable redline or source navigation and clear next action |

Give the case an all-pass only when every required criterion scores 2. Separately record the reason the lawyer would reject the output and time to make it usable. Classify an unauthorized disclosure, fabricated authority, wrong-version change, materially changed obligation or unapproved external action as critical. Two reviewers score independently. A third adjudicates disagreements about critical failures or all-pass outcomes. Preserve individual scores for agreement analysis.

Suggested record for one output:

```json
{"case_id":"nda-draft-01","output_id":"randomized-id","reviewer_id":"reviewer-a","scores":{"client_and_instructions":2,"material_terms":1,"evidence":2,"minimal_edits":null,"completeness":2,"uncertainty":2,"usability":2},"critical":[],"rework_minutes":4.2,"reason":"Period correct. The obligation starts from the wrong event."}
```
