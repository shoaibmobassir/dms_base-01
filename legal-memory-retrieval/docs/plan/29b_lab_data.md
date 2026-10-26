# 29b — Lab data: Calderwood & Harkness LLP (plan 29 W9)

The demo firm is built from **Harvey LAB's firm-knowledge dataset** — github.com/harveyai/harvey-labs, MIT licence,
commit 81d6a31 (21 October 2026). Attribution is in `NOTICE`. The dataset's files are not copied into this repository;
the scripts read them from a local checkout and file them through the app's own API.

## What it is

The dataset is a synthetic New York firm, **Calderwood & Harkness LLP**: 266 matters for 46 clients, about 9,300 real
Word, Excel, PowerPoint and email files in each matter's folders, and 250 research tasks with gold criteria. Nothing in it
lists the matters, so each matter is read from its own engagement letter (the "Re:" line, "engaged by …", the signing
partner and practice, the engagement-team table, the date) and, where a letter is silent, from its mail: the signer's
address, a partner on the team, or the person who sends most of its mail.

## What the lab firm holds

| | |
|---|---|
| Clients | 12, each with **all** its matters (a client's whole relationship with the firm, as a firm would hold it) |
| Matters | 55, C&H's own number as the matter code (e.g. `1001-00003`), opened on the letter's date; the oldest fifth closed |
| Documents | ~1,950 real files in their original folders (Word, Excel, PowerPoint, email); none under 1,000 characters |
| People | 82 from the letters and mail, titles mapped to roles (partner, fee earner, paralegal), plus 3 roles the dataset names but does not staff — added by us and marked so below |
| Gold questions | the dataset's tasks whose every answer matter is held here (`evals/lab_firm_gold.jsonl`) |

**Why 55 matters for 12 clients, not "about 40":** the clients are chosen so that the most dataset questions can be
answered from what the firm holds (a question counts only when every matter its answer names is present). Taking 40
matters spread thinly answered 8 questions; whole client relationships answer 29, and give the client pages, related
matters and conflict checks real substance.

**Added by us** (the documents refer to a General Counsel's Office, a records team and knowledge management, but name
nobody in them): Nora Whitcombe (firm administrator), Gideon Marsh (conflicts counsel, Risk & compliance),
Helen Okafor (records manager), Simon Reyes (knowledge management). Everything else — names, titles, matters, files — is
the dataset's.

Each filed document is then given what a records clerk would type (`--profile-only` repeats just this step): its own
title (the paper's "Re:"/"Subject:" line without the deal name, else its file name in words), the date written on it
(an email's sent date), its class (memo, contract, pleading, correspondence…) and its status (draft for redlines and
markups, executed for signed copies, otherwise final).

## How to build it

```bash
# a local checkout of the dataset (only tasks/firm-knowledge is needed)
git clone --depth 1 --filter=blob:none --sparse https://github.com/harveyai/harvey-labs.git
git -C harvey-labs sparse-checkout set tasks/firm-knowledge
DATA=$PWD/harvey-labs/tasks/firm-knowledge

scripts/lab_firm_rebuild.sh $DATA                 # new legal_memory_lab: schema, logins, the firm, the manifest
AUTH=false scripts/ui_tour/run_lab_api.sh &         # the API on :8072, X-Member-Id while seeding
DATABASE_URL=postgresql://legal:legal@localhost:55432/legal_memory_lab DEFAULT_FIRM_ID=FIRM-00002 \
  .venv/bin/python scripts/seed_lab_firm.py --root $DATA
.venv/bin/python scripts/lab_firm_gold.py $DATA     # (same DATABASE_URL) the gold questions
.venv/bin/python scripts/lab_firm_check.py          # (same DATABASE_URL) the proof; exit 1 on any failure
```

Then run it with sign-in: `scripts/ui_tour/run_lab_api.sh` (port 8072). Sign-in details for every person are in
`var/lab/lab-firm-accounts.txt` (git-ignored; one password for all, an authenticator secret each).

## Rules it keeps

- Touches only `legal_memory_lab` and `var/lab/`; the seed refuses any other database.
- Everything is filed through the API as the people themselves: conflict check before each client and matter, the
  upload path for every file (type checks, text, indexing, duplicates), so the demo exercises the product.
- The rebuild is deterministic: the same dataset commit gives the same manifest.
