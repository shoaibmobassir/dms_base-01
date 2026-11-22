# S6 skill selection — holdout (45 requests, 28 skills)

| arm | n | exact % | single-skill % | no-skill % | multi recall % | wrong skill loaded | ms p50 | ms p95 | prompt tok/req |
|---|---|---|---|---|---|---|---|---|---|
| K0 today (no auto-selection) | 45 | 15.6 | 0.0 | 100.0 | 0.0 | 0 | 0 | 0 | 0 |
| K1 BM25@4.0 | 45 | 64.4 | 68.6 | 85.7 | 50.0 | 6 | 0 | 0 | 0 |
| K2 MiniLM@0.35 | 45 | 57.8 | 57.1 | 100.0 | 50.0 | 9 | 9 | 24 | 0 |
| K3 router (Flash, all skills) | 45 | 93.3 | 94.3 | 85.7 | 100.0 | 3 | 1855 | 2697 | 1131 |
| K3p router (Pro, all skills) | 45 | 95.6 | 94.3 | 100.0 | 100.0 | 0 | 2180 | 2870 | 1131 |
| K4 hybrid (MiniLM top-8 → Flash) | 45 | 86.7 | 85.7 | 85.7 | 100.0 | 3 | 1833 | 20134 | 420 |

## Misses: K1 BM25@4.0

- Prepare a letter asking the distributor to stop using our client's confidential price list — gold ['cease-and-desist'] got ['msa-review']
- Quick risk read on the attached supply agreement — flag anything unusual and suggest fixes — gold ['contract-triage'] got []
- Tabulate the filings in the six connected matters: who filed, when, and what relief — gold ['pleadings-at-a-glance.columns'] got ['regulatory-filings.columns']
- Prepare the skeleton of our arguments for the final hearing, issue by issue with the recor — gold ['written-submissions-outline'] got ['regulatory-filings.columns']
- Use the Orchid engagement letter as a base and prepare one for Sapphire Telecom — gold ['draft-from-precedent'] got []
- Verify the authorities in the opinion — citations, paragraphs, still good law? — gold ['citation-check'] got []
- Is the governing law clause in this SPA English or Singapore law? — gold [] got ['clause-comparison']
- Review the NDA against our positions and then email the client a short summary of the issu — gold ['nda-review', 'client-update'] got ['nda-review']
- Research the law on penalty clauses in Singapore and check the citations in the memo befor — gold ['research-memo', 'citation-check'] got ['research-memo']
- Summarise the respondent's reply and then outline our written submissions in response — gold ['pleading-summary', 'written-submissions-outline'] got ['written-submissions-outline']
- I need to know what happened when, with sources, before Monday's conference — gold ['chronology'] got ['client-update']
- Is this clause penal? Give me the law with authorities — gold ['research-memo'] got []
- Spreadsheet of key terms across the client's customer contracts — gold ['contract-key-terms.columns'] got ['contract-key-terms.columns', 'client-update']
- Take the CEO through where we are on the claim in a few lines — gold ['client-update'] got []
- What did we say last time we advised a lender on an Indian share pledge? — gold ['find-previous-work'] got []
- How do the indemnities in the two vendor agreements differ? — gold ['clause-comparison'] got []

## Misses: K2 MiniLM@0.35

- Quick risk read on the attached supply agreement — flag anything unusual and suggest fixes — gold ['contract-triage'] got []
- Review our draft APTEL appeal petition for gaps before we file — gold ['electricity-petition-review'] got ['appeal-grounds']
- Tabulate the filings in the six connected matters: who filed, when, and what relief — gold ['pleadings-at-a-glance.columns'] got ['regulatory-filings.columns', 'pleadings-at-a-glance.columns']
- Prepare the skeleton of our arguments for the final hearing, issue by issue with the recor — gold ['written-submissions-outline'] got ['witness-statement-draft', 'research-memo']
- Find me a precedent where we acted for a lender on a mezzanine facility — gold ['find-previous-work'] got []
- Is a liquidated damages clause enforceable in India if no loss is proved? I need a memo wi — gold ['research-memo'] got ['legal-notice-india']
- Use the Orchid engagement letter as a base and prepare one for Sapphire Telecom — gold ['draft-from-precedent'] got []
- Go through the data room and list every contract with a red flag for the acquisition — gold ['due-diligence-table'] got ['contract-triage', 'contract-key-terms.columns']
- Mark up the confidentiality agreement they sent — mutual, two years, no non-solicit — gold ['nda-review'] got ['cease-and-desist', 'cease_and_desist_drafter']
- Draft a status update to the GC on the Vantage matter — next steps and dates — gold ['client-update'] got []
- Verify the authorities in the opinion — citations, paragraphs, still good law? — gold ['citation-check'] got ['citation-check', 'research-memo']
- Review the NDA against our positions and then email the client a short summary of the issu — gold ['nda-review', 'client-update'] got ['nda-review']
- Research the law on penalty clauses in Singapore and check the citations in the memo befor — gold ['research-memo', 'citation-check'] got ['research-memo']
- Summarise the respondent's reply and then outline our written submissions in response — gold ['pleading-summary', 'written-submissions-outline'] got ['written-submissions-outline']
- I need to know what happened when, with sources, before Monday's conference — gold ['chronology'] got []
- Is this clause penal? Give me the law with authorities — gold ['research-memo'] got []
- Take the CEO through where we are on the claim in a few lines — gold ['client-update'] got ['cease-and-desist']
- What did we say last time we advised a lender on an Indian share pledge? — gold ['find-previous-work'] got []
- How do the indemnities in the two vendor agreements differ? — gold ['clause-comparison'] got ['contract-key-terms.columns', 'clause-comparison']

## Misses: K3 router (Flash, all skills)

- Review our draft APTEL appeal petition for gaps before we file — gold ['electricity-petition-review'] got ['appeal-grounds', 'pleading-summary', 'citation-check']
- Tabulate the filings in the six connected matters: who filed, when, and what relief — gold ['pleadings-at-a-glance.columns'] got ['regulatory-filings.columns']
- Is the governing law clause in this SPA English or Singapore law? — gold [] got ['clause-comparison']

## Misses: K3p router (Pro, all skills)

- Is this clause penal? Give me the law with authorities — gold ['research-memo'] got []
- Take the CEO through where we are on the claim in a few lines — gold ['client-update'] got []

## Misses: K4 hybrid (MiniLM top-8 → Flash)

- Quick risk read on the attached supply agreement — flag anything unusual and suggest fixes — gold ['contract-triage'] got ['msa-review']
- Tabulate the filings in the six connected matters: who filed, when, and what relief — gold ['pleadings-at-a-glance.columns'] got ['regulatory-filings.columns']
- Is the governing law clause in this SPA English or Singapore law? — gold [] got ['clause-comparison']
- Is this clause penal? Give me the law with authorities — gold ['research-memo'] got []
- Take the CEO through where we are on the claim in a few lines — gold ['client-update'] got []
- What did we say last time we advised a lender on an Indian share pledge? — gold ['find-previous-work'] got []