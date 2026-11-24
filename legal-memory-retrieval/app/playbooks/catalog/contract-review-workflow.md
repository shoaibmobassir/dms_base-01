---
title: Contract review
summary: Read an agreement, compare it with the firm's positions, have a lawyer approve the findings, and produce a review report.
kind: workflow
practice_area: Commercial
language: English
asks:
  - id: agreement
    question: "Which agreement should be reviewed?"
    kind: documents
  - id: client_side
    question: "Which side does the firm act for?"
    kind: text
steps:
  - type: search
    title: Read the agreement
    document_input: agreement
    instruction: "The agreement {{agreement}}"
  - type: analyze
    title: Extract and assess the clauses
    instruction: "For the {{client_side}}, list each clause of the agreement that sets an obligation, a period, a liability or a termination right, quoting it with its clause reference. Note any clause the agreement does not contain as 'Not stated in the agreement'."
  - type: skill
    title: Compare with the firm's positions
    playbook_id: PBK-MSA-REVIEW
    instruction: "Compare the clauses found with the firm's positions for the {{client_side}}: for each, say whether it meets the standard, falls within the fallback, or reaches the walk-away point, quoting the clause."
  - type: review
    title: Lawyer approves the findings
  - type: draft
    title: Review report
    instruction: "Write the review report for the {{client_side}}: an issue table (clause, what it says, the firm's position, the gap, a suggested revision) followed by the points for the partner. Use only the findings above."
  - type: output
    title: Final report
---
Reads the agreement, compares each clause with the firm's MSA positions, stops for a lawyer to approve the findings, then writes the report.
