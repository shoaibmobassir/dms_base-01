---
title: Legal research memo
summary: A structured research memorandum on a legal question, separating what the sources say from advice.
kind: prompt
practice_area: Research
language: English
asks:
  - id: question
    question: "What is the legal question?"
    kind: text
  - id: jurisdiction
    question: "Which jurisdiction?"
    kind: text
  - id: audience
    question: "Who will read the memo?"
    kind: choice
    options: ["Partner", "Client", "Court team"]
---
Prepare a research memo for a {{audience}} on this question: {{question}} (jurisdiction: {{jurisdiction}}). Structure it as: Question; Short answer; What the sources say (each authority with its official title and pinpoint, quoting only words copied from the source); Analysis; Open points and evidence still needed. Say plainly where the sources available do not answer part of the question rather than filling the gap.
