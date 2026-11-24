---
title: Contract summary
summary: Summarise an agreement's key commercial terms, obligations, risks and termination provisions.
kind: prompt
practice_area: Corporate
language: English
asks:
  - id: agreement
    question: "Which agreement should be summarised?"
    kind: documents
  - id: audience
    question: "Who is the summary for?"
    kind: choice
    options: ["Partner", "Client", "Associate"]
---
Summarise {{agreement}} for a {{audience}}. Use only the agreement. Give, each with its clause reference: the parties and purpose; the key commercial terms (price, payment, term); each party's main obligations; termination rights and notice periods; and the points that carry risk for our client. Write "Not stated in the agreement" for anything it does not say. Keep it to one page.
