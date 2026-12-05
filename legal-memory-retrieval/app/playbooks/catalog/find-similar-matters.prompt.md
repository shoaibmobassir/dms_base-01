---
title: Find similar matters
summary: Find the firm's previous work closest to a new instruction.
kind: prompt
practice_area: Knowledge
language: English
asks:
  - id: facts
    question: "Describe the new instruction in a few sentences"
    kind: text
---
Find the firm's previous matters and documents closest to this new instruction: {{facts}}. For each, give the matter, the document, why it is similar (the shared facts, clause or issue, quoted with its source), and how it differs. List the closest first and say so if nothing in the records is genuinely similar.
