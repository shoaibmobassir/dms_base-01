# S6 skill selection — dev (45 requests, 28 skills)

| arm | n | exact % | single-skill % | no-skill % | multi recall % | wrong skill loaded | ms p50 | ms p95 | prompt tok/req |
|---|---|---|---|---|---|---|---|---|---|
| K0 today (no auto-selection) | 45 | 13.3 | 0.0 | 100.0 | 0.0 | 0 | 0 | 0 | 0 |
| K1 BM25@4.0 | 45 | 73.3 | 80.6 | 83.3 | 50.0 | 5 | 0 | 0 | 0 |
| K2 MiniLM@0.35 | 45 | 73.3 | 75.0 | 66.7 | 83.3 | 8 | 9 | 26 | 0 |
| K3 router (Flash, all skills) | 45 | 97.8 | 100.0 | 83.3 | 100.0 | 1 | 1891 | 2447 | 1131 |
| K3p router (Pro, all skills) | 45 | 97.8 | 97.2 | 100.0 | 100.0 | 1 | 2097 | 3064 | 1131 |
| K4 hybrid (MiniLM top-8 → Flash) | 45 | 88.9 | 91.7 | 66.7 | 100.0 | 5 | 1809 | 41697 | 421 |

## Misses: K1 BM25@4.0

- Can you put together a timeline of everything that happened in the Kestrel matter from the — gold ['chronology'] got ['client-update', 'written-submissions-outline']
- The other side is selling knock-offs under our client's registered mark. Send them a stron — gold ['cease-and-desist'] got ['msa-review', 'client-update']
- Pull the parties, term, governing law, cap and termination rights from these twelve contra — gold ['contract-key-terms.columns'] got ['clause-comparison']
- Research whether an arbitration clause survives novation under English law and write it up — gold ['research-memo'] got ['research-memo', 'legal-notice-india']
- What is the liability cap in the attached agreement? — gold [] got ['clause-comparison']
- Build a chronology from the record and then draft grounds of appeal from it — gold ['chronology', 'appeal-grounds'] got ['appeal-grounds']
- Find our previous mezzanine precedents and draft a new facility agreement from the best on — gold ['find-previous-work', 'draft-from-precedent'] got ['find-previous-work']
- Do the diligence table on the target's contracts and compare their liability caps against  — gold ['due-diligence-table', 'clause-comparison'] got ['clause-comparison']
- Has anyone here done a CERC tariff case for a solar developer? — gold ['find-previous-work'] got []
- Their confidentiality terms look one-sided — fix them for us — gold ['nda-review'] got []
- Do the usual first look at this outsourcing MSA for the customer — gold ['msa-review'] got []
- Give me the gist of the plaint — gold ['pleading-summary'] got []

## Misses: K2 MiniLM@0.35

- What kind of contract is this and where is it off-market? — gold ['contract-triage'] got ['contract-key-terms.columns', 'contract-triage']
- Pull the parties, term, governing law, cap and termination rights from these twelve contra — gold ['contract-key-terms.columns'] got ['clause-comparison']
- Have we ever advised on a share pledge enforcement in Singapore before? Who worked on it? — gold ['find-previous-work'] got []
- Research whether an arbitration clause survives novation under English law and write it up — gold ['research-memo'] got ['clause-comparison']
- Prepare board resolutions approving the allotment of Series B shares — gold ['board-resolution-draft'] got []
- What is the liability cap in the attached agreement? — gold [] got ['clause-comparison']
- How many documents are in this matter? — gold [] got ['written-submissions-outline', 'chronology']
- Find our previous mezzanine precedents and draft a new facility agreement from the best on — gold ['find-previous-work', 'draft-from-precedent'] got ['draft-from-precedent']
- The counterparty's paper is miles off market. Where should we push back? — gold ['contract-triage'] got ['cease-and-desist']
- Has anyone here done a CERC tariff case for a solar developer? — gold ['find-previous-work'] got ['electricity-petition-review']
- Spot the red flags across the target's leases and supply contracts for the buyer — gold ['due-diligence-table'] got ['lease-review.columns', 'cease-and-desist']
- Give me the gist of the plaint — gold ['pleading-summary'] got []

## Misses: K3 router (Flash, all skills)

- What is the liability cap in the attached agreement? — gold [] got ['contract-key-terms.columns']

## Misses: K3p router (Pro, all skills)

- Spot the red flags across the target's leases and supply contracts for the buyer — gold ['due-diligence-table'] got ['lease-review.columns', 'due-diligence-table']

## Misses: K4 hybrid (MiniLM top-8 → Flash)

- What is the liability cap in the attached agreement? — gold [] got ['clause-comparison']
- When is the next hearing in the Aurelia case? — gold [] got ['orders-and-judgments.columns']
- The counterparty's paper is miles off market. Where should we push back? — gold ['contract-triage'] got ['master_services_agreement_review']
- Has anyone here done a CERC tariff case for a solar developer? — gold ['find-previous-work'] got ['electricity-petition-review']
- Spot the red flags across the target's leases and supply contracts for the buyer — gold ['due-diligence-table'] got ['lease-review.columns', 'contract-triage']