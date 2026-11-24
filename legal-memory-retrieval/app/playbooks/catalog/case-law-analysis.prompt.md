---
title: Case law analysis
summary: Analyse a judgment's holding, reasoning and how it bears on our matter.
kind: prompt
practice_area: Litigation
language: English
asks:
  - id: judgment
    question: "Which judgment?"
    kind: documents
  - id: issue
    question: "Which issue in our matter should it be read against?"
    kind: text
---
Analyse {{judgment}} for this issue in our matter: {{issue}}. Give: the court, date and parties; the question decided; the holding, quoted with its paragraph; the reasoning in short steps, each with its paragraph; whether it helps or hurts our position on the issue and why; and anything the judgment leaves open. Quote only words that appear in the judgment.
