# 32 — MVP: legal context infrastructure, document DMS first

Status: **waiting for approval**. Nothing in this file is built by writing it.
Date: 23 October 2026. Revised the same day for file types: `.txt` is an upload, never a seeded file; `.csv` is part of both dummy firms.
Product name on screen: **Precentis**.

This plan replaces the launch scope in plans 21 and 21c for the next ship. Those files stay as the record of the wider DMS catalog and of the email work. Email workflow plans 30 and 31 stay on their branches and are not part of this ship.

Vendor names below name a public capability. Tables, routes, screens, and copy are ours.

---

## 1. What we are shipping

Precentis is legal context infrastructure for AI agents. The first product a firm can use is institutional memory: given a question, return the context an agent is allowed to use, why that context is the one to use, and the passage it came from.

A lawyer using the application sees a document management system. Clients, matters, folders, profiles, versions, check-out, walls, search, and audit behave as they do in a matter workspace. The same records are what an agent reads. There is one store, one permission check, and one history.

The long-term job is to decide which context an agent should use. A firm's file store holds drafts, outdated work, conflicting advice, and documents with different authority. An agent that can see all of that will use the wrong thing. Precentis exists to narrow that to the context that is permitted, current, and evidenced.

This ship does the document half of that job. Email, mailbox sync, add-ins, and drafting agents wait.

## 2. What this ship includes

| In this ship | Why it is here |
|---|---|
| Two firms, each with its own sign-in | Harbour International Chambers and Aster Rowe Legal LLP already exist as separate firms. A person in one firm cannot read the other. |
| Document DMS | Clients, matters, folders, profiles, versions, check-out, trash, search, walls, audit. Uploads accept PDF, Office, CSV, and `.txt`. |
| Natural-language questions | Ask the Firm over the indexed text of those documents, inside the caller's firm and permissions. Citations resolve to retrieved passages. |
| A record shape that a later email integration can fill | Same matter, same access check, same index. The email product is switched off. |

## 3. What waits

Parked on the existing branches. Not deleted from git history.

- Mailbox sync, filing inbox, filing addresses, capture review, Outlook and Word add-ins, Nango, SCIM.
- Assistant, tabular review, playbooks, in-browser Word editing, case-law research, projects.
- Any new ranker whose job is "pick the authoritative context among conflicting documents." The fields that ranker will need are in this ship. The ranker is the next product.

## 4. Branch

The working checkout today is `email-workflows-phase1` (`72f20c3`). That line is the email plan. It is the wrong base.

`mvp-v1` (`1c61e2c`) is also the wrong base. That commit removed multi-firm sign-in, row-level security, SCIM, and the connector hub so the branch would stay a single-firm DMS. This ship needs the firm boundary back.

`mvp-v1-impl` (`d85fed7`) is the DMS with firm isolation still in the tree. It diverged before `1c61e2c`. It has clients, matters, documents, versions, walls, search, Ask on Azure, `firms`, `firm_domains`, `current_firm_id()`, and the two database roles `precentis_app` and `precentis_auth`. It also still contains email and connector code. This ship turns that product surface off. It does not start from the email branches, and it does not re-apply the deletion on `mvp-v1`.

**Proposed branch:** `mvp-context`, cut from `mvp-v1-impl` at `d85fed7`.

Work in a worktree for `mvp-context`. Leave `email-workflows-phase1` checked out here so the email plans and commits stay put. Bring this file onto `mvp-context` as the first commit of that branch.

`dummy-firm-dataset` (`f7b1d2b`) is the source of the two-firm seed (plans 28 and 29) and the gold questions. Port the document seed. Leave the email seed behind.

## 5. Two firms, two sign-in layers

Both firms live in one database, `legal_memory_dummy`. The shared `legal_memory` database and the frozen PCIJ / UNSC corpus under `dummy-firm/data` stay as the retrieval benchmark. They are not presented as either firm's client work.

| Firm | Slug | Role in the MVP |
|---|---|---|
| Harbour International Chambers | `harbour` | First demo firm. Plan 28. Document work product only. |
| Aster Rowe Legal LLP | `aster-rowe` | Second demo firm. Plan 29. Document work product only. |

Auth is two layers, already designed on `mvp-v1-impl`:

1. **Sign-in layer** (`precentis_auth`). Looks up a credential before the firm is known. A domain in `firm_domains` belongs to one firm and routes the sign-in. It does not read matters or documents.
2. **Application layer** (`precentis_app`). Every request sets `app.firm_id`. Row-level security returns only that firm's rows. With no firm set, the request sees nothing. Cross-firm reads answer 404.

Each firm has its own people, roles, matters, documents, numbers, and audit chain. Harbour and Aster Rowe do not share a team, a wall, or a search index result.

SCIM and a customer identity provider are not required to run these two firms. Dev sign-in is the firm's own accounts (the accounts files from the dummy-firm seed). A later firm can attach its own OIDC issuer on the same `firm_idp` row. That column stays. The directory-sync product stays off.

## 6. Documents only

The Aster Rowe seed currently builds about 5.5k work-product files and about 760 emails, and Harbour's seed builds emails on open matters. This ship seeds files only.

Harvey's published firm-knowledge corpus (Calderwood & Harkness, 9,288 files) is the reference for how a dummy firm is shaped: a short matter spec is rendered into a folder of work product, mostly `.docx`, with `.xlsx` schedules and a few `.pptx` decks. That corpus also contains `.eml`. Ours does not. We do not copy their names, files, or tasks.

### 6.1 What a person can upload

PDF, DOCX, XLSX, PPTX, CSV, and TXT. The text of each is extracted into the same chunk index, including CSV headers and rows and the body of a `.txt` file. Profile is required. The file lands in a folder on a matter the person can edit.

`.txt` stays a real upload so a lawyer can file notes, transcripts, and exports. It is not a seeded type.

### 6.2 What the dummy firms contain

Both firms are generated the Harvey way: each matter has a spec, and the spec is rendered into that matter's folders. Seeded extensions:

| Extension | In the dummy firms | Role |
|---|---|---|
| `.docx` | Yes, the majority | Engagement, advice, drafts, execution copies, memos, letters |
| `.pdf` | Yes | Executed or filed copies of the same work product |
| `.xlsx` | Yes | Schedules, cap tables, working papers |
| `.pptx` | Yes, a few per active matter | Board and client decks |
| `.csv` | Yes, at least one per matter that has files | A register the spec's facts also live in: closing index, chronology, party list, or data-room index. Headers and rows are indexed, so a natural-language question can cite a row |
| `.txt` | No | Upload only. The seed report fails if any seeded filename ends in `.txt` |
| `.eml`, `.msg` | No | Email stays out of this ship |

Skip `email_thread_pack` and any other mail seed. Hide filing inbox, conversations, filing addresses, and mailbox admin from navigation. `FEATURE_MAIL_SYNC` stays false, so connector routes are not mounted. Mail routes that file a message into a matter stay unmounted in this deployment. The tables from the existing migrations stay in the schema so a later integration writes into them without a new store. Migrations stay additive.

The Aster Rowe gold file (`evals/aster_rowe_gold.jsonl`, 242 questions: single fact, cross-document, permission, abstain, cross-firm, wall) does not depend on email. Where a gold fact can live in a register, the seed pins it to that matter's CSV as well as to the memo or agreement, the same way Harvey pins a feature to a specific file. It is the natural-language gate for the second firm. Harbour's document gold is the gate for the first.

## 7. How email fits later, without building it now

NetDocuments and iManage file a message into the same matter workspace as the documents. The message gets a profile, a number, access inherited from the workspace, and a place in search. The mailbox is a source. The matter is the record.

Precentis will do the same job later, with our own tables. This ship keeps that path open by refusing a second store.

A future filed message is a record in the same firm, on a matter, with:

| Field | This ship | Later email integration |
|---|---|---|
| `firm_id` | Required on every firm-owned row | Unchanged |
| Matter and folder | Required for a filed document | The filer, or a rule the firm already set, chooses the matter |
| Profile | Class, status, author, dates | Class `email`; status carries authority |
| Version | Immutable versions, human number `85423.4` | The filed message is version 1; a later correction is a new version |
| Access | Matter mode, grants, walls, applied in SQL before search | The same check. A message never enters another firm's index |
| Text | Chunks + full text for PDF, Office, CSV, and TXT | The message body is extracted into the same chunk table |
| Source | Upload, attributed to a member | A connector row: source system, external id, matter map. The Nango mailbox code on `auth-orgs` is the reference for the *job*, not code to merge |

The connector catalogue, mailbox OAuth, and add-in sign-in stay on `auth-orgs` and the email branches. This ship does not port them. When email returns, it returns as a writer into this record, under the same `precentis_app` role.

## 8. Indexing and natural language

Ask is the MVP's agent surface. It finds and cites. It does not draft.

Pipeline, unchanged in policy:

1. Resolve the firm from the session.
2. Resolve the matter when the question names one (`MATTER_SCOPE=hard`). A matter narrows the universe.
3. Drop every chunk the caller cannot access. Permissions are a SQL filter before ranking.
4. Hybrid retrieval over the surviving chunks (lexical + local MiniLM 384-d, fusion `p55_repair_ce_protect`).
5. Answer only from retrieved ids. Abstain when nothing qualifies.
6. Show the citation as the document number and version. Store the internal id.

Each firm is indexed on its own rows. A question asked as an Aster Rowe member never ranks a Harbour chunk, because step 1 and row-level security have already removed it.

Document status is part of the indexed profile (draft, final, and the other values the firm already has). Ask may cite a draft when it is the only support, and the citation shows that status. Choosing *among* conflicting authorities — preferring the executed copy over an earlier draft, and saying why — is the next product. The profile field is what that product will read. This ship does not add a new model or a new vector size.

After the document seed, embed that firm's chunks and run:

- Aster Rowe: `evals/aster_rowe_gold.jsonl` as the member named on each row. Cross-firm rows must fail closed.
- Harbour: the document gold from plan 28, same rule.
- A short permission pass: a walled associate searches the opposing matter and gets an empty result, not a redacted one.

Claim an improvement only with those numbers written into `legal-memory-retrieval/docs/CHANGELOG.md`. The frozen Harbour PCIJ benchmark is not the score for this demo corpus.

## 9. What the lawyer sees

The shell is the DMS.

- Sign in to one firm. The workspace name is the firm. The product mark is Precentis.
- Home, clients, matters, documents, search, Ask, admin for that firm.
- Matter home lists documents, team, notes, and activity.
- Upload accepts PDF, DOCX, XLSX, PPTX, CSV, and TXT (section 6.1). Profile is required. The file lands in a folder on a matter the person can edit.
- Search is profile plus full text, inside the firm.
- Ask takes a natural-language question, optionally on one matter, and returns a short answer with citations or an abstention.

Screens for mail, capture review, connectors, the assistant, review tables, and the in-browser editor are absent because their flags are off and their routes are unmounted. `app/api/surface.py` is the switch. Launch flags:

| Flag | This ship |
|---|---|
| `ask` | on |
| `assistant` | off |
| `ai_review` | off |
| `research` | off |
| `word_editor` | off |
| `projects` | off |
| `knowledge` | off |
| `mail_sync` | off |
| `mcp` | off |
| `workbench` | off |

Check-out, version compare, and history stay. They are document operations. The in-browser editor routes stay off.

## 10. What an agent will see later

The same API the lawyer's screen calls. An agent is a member, or a service account acting for a member, with the same role and the same matter grants. It receives passages, document numbers, versions, status, and matter ids. It does not receive a private copy of the corpus.

A later workflow — reading mail, replying, drafting a document — is a caller of this API plus a writer back into the same matter. That caller is not in this ship. The database does not need a second schema for it. It needs the firm boundary, the matter, the version, the status, the audit row, and the chunk. Those exist on `mvp-v1-impl`.

## 11. Build order after approval

Each step is done when its check passes. Do not start the next step in the same change.

| Step | Work | Check |
|---|---|---|
| 0 | Cut `mvp-context` from `d85fed7`. Copy this plan onto it. | Branch contains firm migrations `20261016b_firms.sql` through `20261016d_rls.sql` and does not contain the email-workflow commits. |
| 1 | Confirm launch flags in section 9. Unmount mail filing routes in this deployment. Hide mail navigation. | OpenAPI has no `/api/mail` and no `/api/connectors`. The SPA has no filing inbox. |
| 2 | Provision `legal_memory_dummy` with `precentis_app` and `precentis_auth`. Create both firms. | A Harbour session listing matters returns only Harbour. An Aster Rowe id fetched as Harbour is 404. |
| 3 | Port the document seed from `dummy-firm-dataset`. Skip every email pack. Add one CSV register per filed matter. Emit no `.txt`. | Seed report shows documents, zero emails, zero `.txt`, and a CSV count equal to the number of matters that have files. Object store holds the two firms' files. |
| 4 | Extract and embed. Firm id is on every chunk. | Ask as each firm's admin answers one gold question with a citation from that firm only. |
| 5 | Run the two gold files and the wall check. Append the numbers to the changelog. | Cross-firm and walled rows abstain or 404. No regression in the permission tests. |
| 6 | Browser pass on both firms: sign-in, matter, upload a PDF and a `.txt`, search, Ask, and a walled miss. Confirm the seeded matter shows a CSV and no `.txt`. | Recorded in the tracker section below. |

## 12. Decisions to approve

Reply with the id and any change. The build uses these as written if you approve the plan.

| Id | Decision |
|---|---|
| D1 | Base is `mvp-v1-impl` at `d85fed7`. New branch `mvp-context`. Email branches stay parked. |
| D2 | Demo database is `legal_memory_dummy` with Harbour and Aster Rowe. Frozen PCIJ corpus stays the benchmark, not client work. |
| D3 | Sign-in is the two-role design already on that branch. Cross-firm access is 404. SCIM stays off. |
| D4 | Email tables stay. Email routes, screens, and seeds stay off. Connectors are not ported. |
| D5 | The only model feature on is Ask: find, cite, abstain. |
| D6 | Authority selection (executed over draft, and why) is the next product. This ship stores status and shows it on the citation. |
| D7 | Implementation uses a worktree. This checkout stays on `email-workflows-phase1` until you say to switch it. |
| D8 | Uploads accept PDF, DOCX, XLSX, PPTX, CSV, and TXT. Dummy firms follow the Harvey matter-spec layout and contain DOCX, PDF, XLSX, PPTX, and CSV. They contain no TXT and no email. |

## 13. Tracker

Filled in as steps complete. Empty until approval.

| Step | Status | Evidence |
|---|---|---|
| 0 Branch | | |
| 1 Surface | | |
| 2 Firms and auth | | |
| 3 Document seed | | |
| 4 Index | | |
| 5 Gold | | |
| 6 Browser | | |
