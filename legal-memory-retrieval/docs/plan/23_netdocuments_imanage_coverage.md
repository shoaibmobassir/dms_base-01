# 23 — NetDocuments, iManage, and Precentis: what exists, what is missing, what to add

Status date: 13 October 2026. Pile 1 update: 14 October 2026 (see the box below).

> **Update, 14 October 2026.** Pile 1 items 1 to 7 are built on `mvp-v1-impl` and the rows below are corrected to say so.
> - Clients: parent group, contacts, look-alike warning on entry (name or tax number), merge that moves everything and keeps both numbers.
> - Matters: notes; a records manager can file onto a closed matter without reopening it (audited); folder or matter download as a zip.
> - Email: Outlook `.msg` files are read by our own reader of the published file format (no library added); the filer can choose who reads a filed message when the firm allows it.
> - Walls: opposing-team walls as a standing rule with two sides, covering later matters and later joiners.
> - Upload: large files go up in parts and carry on after an interruption (500 MB default limit). Retry of a failed upload was already there (Recent uploads).
> - A share link stops working when the person who made it loses access to the matter or leaves.
> - Still open in pile 1: turning the virus scanner on (owner sign-off I5) and guest accounts (only if a pilot needs them).
> - Pile 2, the two items that need no outside account, are built too: **webhooks** (item 16) and the **practice-system sync** (item 15).
>   Mail sync, the Outlook, Gmail and Office add-ins and the desktop folder (items 10 to 14) need the firm's Microsoft or Google tenant and are not started.
Built code this file describes: branch `mvp-v1-impl` at `4d58094` (17 commits ahead of the checked-out `mvp-v1`).
The tracker on `mvp-v1` (`21b`) stops at S4. The tracker on `mvp-v1-impl` is current through S16; its section 2 tables are partly stale. This file is the coverage record. Item-level vendor actions remain in `21_mvp_dms_launch.md` Appendix A.

Vendor names are used only to name a public capability. Schema, routes, and screens are ours. Public sources checked for this file: NetDocuments support (workspace templates, ndMail, Workspace Security Manager, CollabSpaces, glossary), NetDocuments legal-AI and productivity pages, iManage Work / Control Center / Security Policy Manager / Records Manager / Drive / Outlook help, and the iManage Work 10 buyer guide (2023). A listed vendor capability is often a separate product, a bundle, or an administrator setting. Do not treat a brochure line as “every firm has this on”.

---

## 1. How to read this

Precentis is not a folder of files. Neither is NetDocuments or iManage. All three are matter operating systems: client, matter, documents, email, people, permissions, versions, and the life of the file after the work is done.

Two axes decide whether a person can act:

1. **Firm permission** — a role grant such as “open new matters” or “manage walls”. It applies across the firm. It never opens a matter’s documents by itself.
2. **Matter level** — `none`, `read`, `edit`, or `manage` on that one matter, from the team, a grant, the access mode, and any screen. A screen always wins.

A lawyer needs both where the action touches a file. Opening a matter needs the firm permission. Uploading into it needs `edit` on that matter.

---

## 2. What each product actually is

| Layer | NetDocuments | iManage | Precentis today |
|---|---|---|---|
| Core store | Cabinets, matter workspaces, folders, filters, saved searches, document profiles, versions | Libraries, workspaces, tabs, folders, search folders, profiles, versions, check-out | One firm library. Matters, folders, profiles, versions, check-out. No second cabinet. |
| Email | ndMail (predictive filing), M365 Outlook add-in, folder mapping | Work for Outlook (modern add-in, early access) and Work Desktop for Windows (classic). Send and File, linked folders, Inbox Filer | `.eml` filing, one copy per message per matter, attachments as documents, conversations, a filing address per matter, a filing inbox. No Outlook add-in, no folder sync, `.msg` not read. |
| Desktop | ndOffice, ndClick, ndSync, Echo local copy | iManage Drive (including offline), Work Desktop, document echo / shadow | Browser only. In-browser Word editor exists in the code and is switched off. |
| Security | Cabinet and document rights, Workspace Security Manager policies, “set as a wall”, persistent locks | Need-to-know, Security Policy Manager (also covers billing and conflicts systems), Threat Manager | Matter modes, grants, screens, client walls, two-person removal, view-only, document privacy, SQL ACL before search and Ask. No opposing-team policy, no threat product. |
| Governance | Retention and disposition depend on configuration | Records Manager and Disposition Manager are add-ons. Physical and electronic records. | Retention by matter type, legal hold, declared records, two-person disposal with a certificate, client-file export. No boxes or barcodes. |
| External work | CollabSpaces, secure links, DocuSign | iManage Share, collaboration links | Expiring links and upload requests. No guest accounts, no branded room, no e-sign. |
| AI | ndMAX assistant, Studio apps, Tabular Review, ndConnect (MCP), Legal Context Graph | Productivity AI and agent connectivity, sold in bundles, not in every subscription | Ask the Firm is on: cited answers, grounding check, ACL first. Assistant, review, tabular review, research, and the Word editor are built and switched off. |
| Around the DMS | Practice systems, billing, and conflicts often stay outside | Security Policy Manager is designed to reach those outside systems | Clients, matters, conflict search, and calendar live here. No billing or practice-system sync. |

The useful distinction from both vendors: **a workspace in the DMS is not the same object as a matter in the practice system.** Precentis currently is the system of record for the client and the matter. A later firm may want those records mirrored from Clio, Elite, Aderant, or a billing export. The model has to keep a source system and a source id on the matter before that sync exists.

---

## 3. Matter ingestion and CRUD

This is the spine. Documents, email, search, and Ask all hang off it.

### 3.1 Objects

| Object | What it is | Human id | Internal id |
|---|---|---|---|
| Client | The person or entity the firm represents | Client number (format is a firm setting; seeded clients look like `00007`) | `CLI-00007` style key. Never shown as the label. |
| Matter | One engagement | Matter number per client (`00007-0068`) plus the older reference code (`CORP/BEN/10042/2026`), both searchable | `MTR-2026-00142` |
| Workspace folders | The tree inside the matter, usually from a template | Folder name | folder id |
| Team | People on the matter, with a role on that matter (Lead, Associate, and the firm’s other matter roles) | — | `matter_members` |
| Access | Who can see the matter, separate from the team | — | `matter_access`, `matter_grants`, `matter_screens` |
| Tombstone | What is left after a mistaken matter is deleted, so the number is never reused | the old number | `matter_tombstones` |

A matter also carries profile fields (Appendix B.1 of plan 21, plus fields the firm adds), a template id, a conflict-check id, status, and an access mode.

### 3.2 How a matter is created

`POST /api/matters` → `create_matter`. The caller must hold the firm permission `matters.create`.

1. **Client must already exist and be active.** A new client is a separate step (`clients.create`) and itself requires a conflict check that covers the client’s name. A conflict decision of `conflict` blocks the client. A clear or waived check makes the client `active`; anything still undecided makes the client `prospective`, and a prospective client cannot receive a matter.
2. **Required on the matter:** title, practice area, and a lead. The lead defaults to the person creating it. The creator does not automatically sit on the matter unless they are the lead or are listed on the team.
3. **Template (optional).** Supplies the folder tree, a default access mode, and default profile values. Values typed on the form win over the template. Retired templates are refused. Five templates are seeded (litigation-style trees and the other practice shapes). Re-applying a template later adds missing folders only; it does not wipe what people have filed.
4. **Access mode.** Taken from the form, else the template, else the firm setting `matters.default_access`. One of `open`, `team`, `restricted`.
5. **Team.** Each person is checked against client walls. A person screened from that client cannot be placed on the matter.
6. **Conflict gate.** If `matters.require_conflict_check` is on (the default), the matter is created as **Pending** unless a covering check is already clear or waived. Pending matters refuse documents and inbound email (setting `matters.pending_accepts_documents`, default off). Email for them waits in the filing inbox.
7. **Number.** A client-scoped sequence produces the matter number. The internal key uses a separate sequence. Neither is reused. An optional reference code must be unique.
8. **What gets written.** The matter row, access mode, team rows, and — when the mode is `restricted` — a grant per team member (lead `manage`, others `edit`). Client-wall screens are copied onto the new matter. Template folders are created. Audit: `matter.create`.

Opening it (`POST /api/matters/{id}/open`) is a second step: Pending → Open, and only if the covering check is clear or waived when the firm requires one. The person needs `manage` on that matter.

### 3.3 Other ways a matter’s files arrive

| Path | What it does | Who |
|---|---|---|
| CSV import | Clients, matters, and people, with a dry run | Firm admin (`settings` / import routes) |
| Archive import | A zip of folders, one folder per matter. A number in the folder name is trusted; a name match is a guess; anything weaker waits for a person. Nothing is filed until Run. A second run does not duplicate. | `settings.manage`. The chooser lists every matter, not only matters the admin sits on. Closed matters can receive an import. |
| Upload | Files, folders, and zips into a folder. Profile inherited from folder, then matter. | `edit` on an Open (or On hold) matter. Pending, Closed, and Archived refuse filing. |
| Filing address | Each matter has an address. Mail the firm’s server hands to `POST /api/mail/inbound` is filed when the sender is an active person at the firm who may add documents. Otherwise it sits in the filing inbox with a reason. | Needs `MAIL_INBOUND_DOMAIN` and `MAIL_INBOUND_SECRET`. Not live until the firm’s mail route exists. |
| Email upload | A saved `.eml` becomes one email record per matter (Message-ID), with attachments as their own documents. | `edit` |

There is no live sync from a practice-management system. CSV and the archive wizard are the ingestion paths.

### 3.4 Update, staff, relate, close

| Action | Route | Who | Rule |
|---|---|---|---|
| Edit details and profile | `PATCH /api/matters/{id}` | `manage` | Optimistic `row_version`. Closed and Archived are read-only for content; life cycle, team, and the access list stay available to managers. |
| Staff / unstaff | `PUT` / `DELETE …/team/{person}` | `manage` | A client wall blocks adding that person. |
| Related matters | `POST` / `DELETE …/related` | `manage` | |
| Events | `POST` / `PATCH` / `DELETE …/events` | `edit` | |
| Attach a conflict check | `POST …/conflict-check` | `manage` | Does not itself open the matter. |
| Open | `POST …/open` | `manage` | Only from Pending, and only with a cleared check when required. |
| Close | `GET …/close-check` then `POST …/close` | `manage` | Records an outcome. Closing is what starts the retention clock for that matter type. |
| Reopen | `POST …/reopen` | `manage` | Reason required. This is how a closed file becomes writable again. |
| Archive | `POST …/archive` | `manage` | Only from Closed. Leaves everyday lists. Deletes nothing. |
| Bring back | `POST …/unarchive` | `manage` | Archived → Closed, with a reason. Still read-only until reopened. |
| Re-apply template | `POST …/template` | `manage` | Adds folders that are missing. |

Status path, and no jumping:

`Pending → Open → (On hold) → Closed → Archived`

and back only by reopen / unarchive.

### 3.5 Delete

`DELETE /api/matters/{id}` with a reason. `GET …/delete-check` reports blockers first.

Who may delete:

- A holder of `matters.delete` (firm administrator and Risk, and the records manager) who can reach the matter. Risk can reach a matter it does not sit on, for deletion and for walls, without being given the documents.
- Or the lead (`manage`) while the matter is still **Pending**.

Who may not: anyone else. A matter that is merely finished is closed and archived, not deleted.

Refused when the matter holds documents (including trash), arguments, or projects, or when a legal hold covers it. An empty matter’s leftover upload rows are removed. A tombstone keeps the number, title, client, status, who deleted it, and why. The number is never issued again.

### 3.6 Who can see a matter

Access mode (`matter_access.mode`):

| Mode | Who sees it |
|---|---|
| `open` | Anyone at the firm, except people who are screened. |
| `team` | The matter team, plus explicit grants (a person or a team). |
| `restricted` | Grants only. At creation the team is written in as grants: lead `manage`, others `edit`. |

A **screen** (`matter_screens`, or a client wall copied onto the matter) yields `none` even on an open matter. The matter should not appear in lists, search, or Ask. `hide_existence` is available when the mode is not open.

Level on a matter the person can see (`matter_level`):

| Level | How it is reached | What it allows |
|---|---|---|
| `manage` | Lead, or a manage grant (direct or through a team) | Edit details, team, access list, life cycle. Also everything `edit` allows. |
| `edit` | On the team and not the lead, or an edit grant | Add and change contents: upload, new version, email filing, folders, profile, events. |
| `read` | Can see the matter but has no edit grant and is not on the team; or their firm role is read-only; or the matter is Closed or Archived | Open, preview, search, Ask. No uploads, no new versions. |
| `none` | Screened, or not allowed by the mode | The matter is absent. API answers 404, not 403, so existence is not confirmed. |

Closed and Archived cap `edit` and `manage` down to `read` for content (`matters.closed_read_only`, on by default). Managers keep life cycle, team, and the access list (`frozen_ok`).

**View-only** (`readers_view_only`) is not a fifth level. Readers of that matter can open a rendition and cannot download. The download routes refuse and write an audit row.

**Document privacy** can narrow one document inside a matter the person can otherwise read: owner, named shares, or the matter’s managers. Risk (`walls.manage`) may read a restricted document without being on the matter; that read is marked privileged and audited.

The matter page is driven by an `abilities` object the server computes and the server enforces again:

| Flag | True when |
|---|---|
| `edit` | level is `edit` or `manage` (already capped if the matter is frozen) |
| `manage` | level is `manage` |
| `lifecycle` | they would be `manage` even on a frozen matter |
| `read_only` | they would be able to edit, but the matter is frozen |
| `access` | they manage the matter, or they hold `walls.manage` |
| `delete` | they can reach it, and they hold `matters.delete`, or it is Pending and they manage it |

### 3.7 Firm roles (shipped defaults)

A role is editable in Admin. These are the permissions the migrations install. A firm can change the matrix. The product refuses a change that would leave nobody able to manage roles. System roles cannot be deleted. A firm-made role starts with `content.edit` only.

`content.edit` is the switch between a working person and a read-only person. Every shipped role except `read_only` has it. A person with only `read_only` is capped at `read` on every matter, even if they are on the team.

| Permission | Admin | Risk | Records | Knowledge | Partner | Fee earner | Paralegal | Staff | Read-only |
|---|---|---|---|---|---|---|---|---|---|
| Add and change content | yes | yes | yes | yes | yes | yes | yes | yes | no |
| Add and edit clients | yes | yes | yes | | yes | | | | |
| Open new matters | yes | yes | yes | | yes | | | | |
| Delete an empty matter | yes | yes | yes | | | | | | |
| Release anyone’s check-out | yes | | yes | | | | | | |
| Manage walls and any matter’s access list | | yes | | | | | | | |
| Decide access requests | | yes | | | | | | | |
| Decide conflict checks | | yes | | | | | | | |
| Read the firm audit trail | yes | yes | yes | | | | | | |
| Retention, holds, disposal, client-file export | | yes | yes | | | | | | |
| People, roles, teams, settings, integrations | yes | | | | | | | | |
| Curate the knowledge base | | | | yes | | | | | |
| Publish templates and playbooks | yes | | | yes | yes | | | | |

Matter managers can release a check-out on their own matter without `documents.release_checkout`. Associates do not get `matters.create` unless the firm adds it to the fee-earner role. That matches Appendix G’s “firm setting” cell: today it is off for associates.

Risk’s `walls.manage` is not a back door into the file. Risk can change who is screened and who is granted, and can delete an empty matter, and can read a document that was marked private (audited). Risk cannot edit the draft because of the role alone.

### 3.8 What matter ingestion still does not do

| Gap | Why it matters |
|---|---|
| ~~No client group, contacts, government ids, or client merge~~ | **Built 14 Oct.** Parent group, contacts with a main contact, PAN/GSTIN and registration number as profile fields, a warning before the same client is entered twice, and a merge that keeps both numbers findable. |
| ~~No matter notes~~ | **Built 14 Oct.** Notes on a matter, edited by their author or the matter's managers. |
| ~~No practice-system sync~~ | **Built 14 Oct (inbound).** A service account sends "this is my client" and "this is my matter" (number, title, lead, open or closed); the record here remembers the other system's id, takes its matter number, and follows later changes. It still passes the conflict search. Outbound is a webhook on `matter.*`. No vendor-specific connector is written: the firm's integrator maps Clio, Elite or Aderant fields onto these two calls. |
| ~~No opposing-team wall~~ | **Built 14 Oct.** Two sides (clients or single matters). Anyone who has worked on one side is screened from the other, including matters opened later and people who join later; nobody can be staffed or granted across it; someone found on both sides is given one before the wall goes up; ending it takes two people when the firm requires that for screens. Access given to a whole team does not put its members on a side. |
| Conflict search is inside Precentis | Good for a firm with no other system. A firm with an external conflicts tool needs the check recorded as “run elsewhere”, which the gate already allows, but not a live feed. |
| Closed files are read-only | Built. Reopen is the way back. **Since 14 Oct** a person with `records.manage` can file onto a closed matter without reopening it, and each such filing is in the audit trail. |

---

## 4. Coverage by area

Legend: **Built** on `mvp-v1-impl`. **Partial** — the legal outcome exists, the vendor’s full workflow does not. **Off** — code exists, the MVP surface hides it. **Missing** — not built. **Later** — real vendor product, not required to replace the DMS core. **No** — do not build a copy.

### 4.1 Firm, identity, administration

| Capability | ND / iManage | Precentis |
|---|---|---|
| Firm profile, offices, captions (Client/Matter vs Department/Project) | Both | Built. Captions drive navigation; some page titles still say Client/Matter. |
| Users, disable, roles, teams | Both. iManage Control Center. | Built. Disable, not anonymise-on-delete. |
| SSO (OIDC) | Entra, Google | Built (OIDC + PKCE). Local username/password and TOTP are not built; MFA is expected from the identity provider. |
| API keys | Service accounts | Built. Audit does not yet record “on behalf of”. |
| Lookup lists (classes, matter types, courts, statuses) | Both | Built, including an Indian court list. |
| Firm settings registry | Cabinet / library settings | Built (Admin → Settings). |
| Custom profile fields | custom1…N with captions; ND lookup attributes | Built for client, matter, and document. |
| Matter templates | Both. ND: once created, the workspace is disconnected from the template. | Built, and re-apply adds missing folders. Stronger than the ND default. |
| Several cabinets or libraries | Both, for large firms | Missing. One library per firm. |
| SCIM / directory group sync | Both | Column for an external group id exists. Sync is missing. |
| Webhooks | ND; iManage events | **Built 14 Oct.** Admin, Integrations. An endpoint asks for kinds of event; each delivery is a short signed HTTPS message read from the audit trail, retried for about a day, logged, and can be sent again by hand. Reads, searches and questions are never sent. Private-network addresses are refused. |
| Status page, IP allow list | Both | Missing. |

### 4.2 Documents

| Capability | ND / iManage | Precentis |
|---|---|---|
| Upload files, folders, zip (structure kept) | Both | Built, with size and count caps, unsafe paths dropped and reported. |
| Resumable upload | iManage activities; large ND files | **Built 14 Oct.** A file over 50 MB is sent in 8 MB parts; the server says which parts it has, so an interrupted upload continues. Limit 500 MB (`MAX_RESUMABLE_FILE_MB`). |
| Virus scan | Expected | ClamAV client built, off until the firm signs off (owner item I5). |
| Text extraction | Office, PDF, email | PDF, DOCX, xlsx, pptx, rtf, eml, msg, and old Office via a PDF rendition. |
| OCR | ND background OCR | Scanned PDFs and png/jpg/tif. Languages are a firm setting (English + Hindi). Hindi tessdata is an operations item. |
| Permanent document number `85423.4` | iManage `library!number.version` | Built. Numbers are not reused. |
| Profile on upload, inheritance, mass edit | Both | Built. Saved profile templates per class are not. |
| Folders, move, copy, file in a second folder (one copy) | Both | Built. |
| Related documents, tags, duplicate detection by hash | Both | Built. |
| Preview, find in document, outline, Office→PDF | Both | Built (Gotenberg). Download of a folder or a whole matter as a zip: built 14 Oct. |
| Trash and restore | Both | Built. |
| Recents, favourites, added-by-me, checked-out list, saved searches | Both | Built. Subscribing to another person’s My Matters list is not. |
| Version list, compare, restore, comment required, official version, locked version | Both | Built. |
| Check-out with a due date, check-in, cancel, force-unlock with a reason | Both | Built. Desktop auto check-out on Edit is not, because there is no desktop add-in. |
| Activities panel with undo and retry for every job | iManage | Partial. Recent uploads lists each batch with every file's outcome and retries the failed ones. A general activities dialog for every kind of job is not built. |
| Declare record, retention, hold, disposition, export | iManage Records Manager; ND governance | Built. Physical files, barcodes, and off-site boxes: do not build. |
| Approve / mark final as its own stamp | ND Approve | Partial. Status values (draft, final, executed) exist. A one-click Approve that clears on the next edit is not a separate action. |
| Comments and margin notes that do not change the file | Both, often via Office | Missing in the DMS. The Word editor (off) has comments. |
| Co-authoring | Microsoft 365, when the firm turns it on | Missing. Check-out is the concurrency model. |
| Bates, watermark, redaction, paper books, SetBuilder / closing binders | ND SetBuilder; iManage closing folders | Missing. High value for Indian litigation. Plan 21 defers it. |

### 4.3 Email

| Capability | ND / iManage | Precentis |
|---|---|---|
| File a received message into a matter | Both | Built for `.eml` and for the filing address. |
| One stored copy; a second filing is a location, not a second blob | ND | Built per matter, by Message-ID. |
| Attachments become their own documents | Both | Built. Signature images left out. |
| Conversations | Both | Built from the first message id, else the subject. |
| Filing inbox for what could not be filed | Both (queues) | Built, with a reason: unknown sender, no access, unknown address, matter not open. |
| Send and File | Both, client-dependent | Missing. Needs Outlook. |
| Predict a destination | ndMail | Missing. Rules and recent locations can come first; a model suggestion must stay a suggestion. |
| Map an Outlook folder or a Gmail label | Both | Missing. Flag `feature_mail_sync` exists and is off. Needs the firm’s Entra or Google app (owner items I1, I2). |
| Shared mailbox and delegate filing | iManage documents it; ND depends on the add-in | Missing. |
| `.msg` and PST | Both | `.msg` accepted as a file and not parsed. PST not accepted. Licence of a reader has to be checked before adding one. |
| Filed-email access: same as folder, participants only, or filer only | ND | Same as the folder today. The per-message choice (owner decision D22) is not built. |
| Remove from Outlook is not delete in the DMS | Both | True by design for the filing address. Not enforceable inside Outlook until an add-in exists. |

### 4.4 Search, Ask, and the AI that is already written

| Capability | ND / iManage | Precentis |
|---|---|---|
| Metadata and full-text search, ACL before results | Both | Built. Operators: words, phrases, OR, exclusions, `type:`, `status:`, `author:`, `matter:`, `client:`, `number:`, `title:`, `folder:`, `ext:`, `before:`, `after:`, `date:`, `is:`. |
| Go to a document or matter number | Both | Built, including the command palette. |
| Ask with citations, refuse when nothing qualifies | ndMAX; iManage AI bundles | Built and on. A second model checks that displayed sentences are supported. Numbers behind a wall resolve to nothing. |
| Matter facts card, find-only (no drafting follow-up) | — | Not built. The owner asked for the Ask screen to stay as it was. |
| Tabular review across a set of documents | ndMAX Tabular Review | Built, switched off (`feature_ai_review`). |
| App builder / Studio | ndMAX Studio, PatternBuilder | Do not clone the no-code platform. Playbooks exist and are switched off. |
| Drafting, assistant, workflows | Both, as add-ons | Built, switched off (`feature_assistant`). |
| In-browser Word editing | Not the vendor model (they hand off to Word) | Built, switched off (`feature_word_editor`). |
| Case-law extraction | Research integrations | Built, switched off (`feature_research`). |
| MCP so an outside agent can read the DMS under the same walls | ndConnect; iManage agent connectivity | Missing as a server we expose. |
| Personalised ranking, federated search across other systems | Both | Missing. |

### 4.5 Security and walls

| Capability | ND / iManage | Precentis |
|---|---|---|
| Matter and document permissions, enforced in SQL before search | Both claim this; it is the failure mode if it is only in the prompt | Built. `permissions` is compiled; retrieval joins it. |
| Ethical wall on one matter | Both | Built (screens). |
| Wall on a client, including matters opened later | iManage SPM; ND WSM | Built (`client_screens`). |
| Opposing-team and conflicted-user policies that also cover time-and-billing | iManage SPM's actual product | **DMS half built 14 Oct** (Admin, Access and walls, Opposing-team walls): two sides, later matters and joiners, a person placed on a side by name. Covering an outside billing system is an integration and is not built. |
| Two people to lift a wall | Firm policy; ND lock is sticky | Built (`walls.two_person_removal`, on by default). |
| Access request and decision | Both | Built. |
| Bulk grant, revoke, screen; handover of one person’s matters | iManage “apply to contents”, staffing changes | Built, with a plan that changes nothing until confirmed. |
| View-only (no download) | ND DLP-style | Built per matter. |
| Audit of blocked attempts, between dates | Both | Built on the matter’s Access tab (JSON or CSV). |
| Unusual-activity / Threat Manager | iManage add-on | Missing. |
| Customer-managed keys, per-matter region | Both, enterprise | Missing. Firm-wide India region is the hosting decision (D17), not a feature in the app yet. |

### 4.6 Collaboration, Office, and integrations

| Capability | ND / iManage | Precentis |
|---|---|---|
| Secure link: expiry, passcode, download on or off, withdraw | ND secure link; iManage Share | Built. Max 90 days is the product default (D13). Guest accounts are not: the link is the identity. A link dies when its maker loses access to the matter or is deactivated. |
| Upload request into a folder | iManage | Built. Goes through the normal upload checks. |
| Watermark, branded deal room, mixed rights inside one share | Both, higher tiers | Missing. |
| Word, Excel, PowerPoint ribbon | ndOffice; iManage Work Desktop | Missing. |
| Mapped drive and offline | iManage Drive; ndSync | Missing. |
| Microsoft Teams | Both | Missing. |
| DocuSign, return the signed file | ND documents it; iManage via partners | Missing. |
| Practice management and billing | Both partner ecosystems | Missing. CSV is the stand-in. |
| Mobile apps | Both | Responsive web only. No native app, no biometric unlock. |

### 4.7 What Precentis already does that is not a DMS checkbox

These stay. They are the reason to build the DMS rather than only to copy one.

- Conflict search across clients, aliases, subsidiaries, and every matter’s other side, with a Risk decision, wired to whether a matter may open.
- Ask the Firm grounded in retrieved passages, with a second-model check, and with permissions applied before ranking.
- A hash-chained audit log that can be verified, plus a screen, filters, a spreadsheet export, and a per-person usage view.
- Document identity that survives a move: one number, many folders, versions, and a content hash.
- Follow a matter or a document. Updates are read from history at request time, so a wall raised yesterday hides yesterday’s news.
- Matter timeline, related matters, and (when the knowledge surface is on) arguments tied to documents.

---

## 5. What to add, in order

“Every feature” splits into four piles. Build pile 1 and 2 before calling the product a replacement. Pile 3 is the Precentis product on top of a DMS. Pile 4 is a vendor’s other business; take it only when a pilot firm names it.

### Pile 1 — finish the matter system lawyers feel on day one

1. *(Built 14 Oct.)* **Client completeness.** Parent group, contacts, optional ids (PAN/GSTIN), duplicate warning, merge that re-points matters and keeps both numbers.
2. *(Built 14 Oct.)* **Matter notes**, and a records-manager path to file a signed copy onto a closed matter without a full reopen.
3. *(Built 14 Oct.)* **`.msg` reading** after a licence check, so Outlook’s own files join the email pipeline.
4. *(Built 14 Oct.)* **Filed-email access choice** (folder, participants, or filer) per message.
5. *(Built 14 Oct.)* **Opposing-team walls** as a policy, not only a per-matter screen.
6. *(Built 14 Oct.)* **Folder and matter download as a zip**, and an activities list that can retry a failed upload.
7. *(Built 14 Oct.)* **Resumable upload** for the large scans courts still produce.
8. **Turn the virus scanner on** for any firm that uploads real files.
9. **Guest accounts** only if links prove too weak for a pilot. Links already cover “send this document” and “please upload the KYC”.

### Pile 2 — live where the work already happens

10. **Microsoft 365 mail sync**: connect a mailbox, map a folder, file on move, mark Filed, shared mailboxes. Filing address stays as the path that needs no add-in.
11. **Outlook add-in**: file, send-and-file, save attachment as a new version, insert a DMS link. Predictions as suggestions with a confidence, never as an automatic file.
12. **Gmail** after Outlook works, same mapping model.
13. **Office add-in**: open, save as the next version, document number in the file name, check-out while it is open.
14. **A desktop folder** that saves back as versions. Offline is a later slice of the same feature, not a separate product.
15. *(Built 14 Oct, inbound and lookup.)* **Practice-system adapter**: inbound client and matter upsert (number, name, status, lead), outbound “workspace exists”. Precentis keeps the documents. The other system keeps billing.
16. *(Built 14 Oct.)* **Webhooks** on the events already emitted (`matter.created`, `document.created`, `mail.filed`, access changes) so that adapter is not a poll.

### Pile 3 — the intelligence layer, on top of a record that is already right

Turn on only under the same ACL. A cached answer must not outlive a wall.

17. Assistant, tabular review, and the Word editor, already written, currently off.
18. Matter timeline built from filed email and versions, with draft / final / executed called out from profile status rather than from the model.
19. Write an approved memorandum back into the matter as a normal document (number, profile, audit).
20. *(Built 14 Oct, off by default: `FEATURE_MCP`.)* An MCP endpoint that exposes search and fetch under the caller’s matter level. This is the ndConnect / iManage-agent equivalent, and it is useless until pile 1’s walls are trusted.
21. Citation comparison and “what did we accept last time” as an Ask scope, not as a new database.

### Pile 4 — only when a named firm asks

DocuSign and return of the executed PDF. Teams link-back. Closing binder (order, index, pagination, one PDF). Watermarks on external links. Threat-style alerts (download spikes, mass export). SCIM. A second library. Branded client room. Mobile native app.

### Do not build

- A clone of PatternBuilder / ndMAX Studio as a general application platform.
- Physical records, barcodes, and warehouse locations.
- Biometric unlock, quantum-safe marketing claims, or a customer-managed key ceremony, until a contract requires the last of those.
- Automatic filing that treats a predicted matter as proof. Similar client names are the usual confidentiality incident.
- AI classification as a gate on migration. If a model cannot label a file, the file still moves, with its bytes, hash, dates, and folder.

---

## 6. Matter workflow the product must survive

These are the journeys both vendors are judged on. Status is Precentis on `mvp-v1-impl`.

| Journey | Status |
|---|---|
| Intake → conflict record → client → matter from a template → team → Pending until the check clears → Open | Built |
| Team and a client wall that blocks the wrong person, including on matters opened later | Built |
| Draft in a folder, versions, official version, check-out, compare | Built in the browser. Not inside Word. |
| File the email that carried the other side’s draft, and keep the attachment as its own document | Built for `.eml` and the filing address. Not from inside Outlook. |
| Search by matter, type, and words, without seeing a walled matter | Built |
| Ask what the firm did last time, with the passage it came from | Built for documents already indexed. Weak where the answer lives only in email that was never filed, or in `.msg` that was never read. |
| External counsel gets a link, not an account | Built |
| Lawyer leaves the team; search, Ask, and old news stop showing the file | Built for team removal, screens, and follow. Shared links must still be withdrawn by a person; there is no automatic revoke of every link on team removal. |
| Close, hold, keep, and destroy only with a second person and a certificate | Built |
| Replace iManage or NetDocuments without losing numbers, versions, and who could see what | Partial. Archive import keeps folders, dates, and hashes. It does not yet import vendor ACLs, version chains, or audit history. |

---

## 7. Sources checked for this pass

- NetDocuments: workspace templates, workspace overview, glossary (CollabSpaces, DocuSign, ndOffice, PatternBuilder, SetBuilder), ndMail, Workspace Security Manager, CollabSpaces administration, legal AI and productivity pages.
- iManage: Security Policy Manager overview, Records Manager, sharing under SPM (open, open with exclusions, restricted), Work for Outlook administration (modern add-in, early access), Control Center containers and metadata, Drive, Work 10 buyer guide (templates, default profiles, Share).
- Our plan: `21_mvp_dms_launch.md` Appendices A–J. Our code: `app/firm/matters.py`, `app/firm/clients.py`, `app/access/__init__.py`, `app/access/catalog.py`, migrations `20260927a`, `20260928d`, `20261007h`, `20261013e`, `20261013f`, `20261013h`, `20261013m`, and the S0–S16 log in `21b` on `mvp-v1-impl`.

Where a vendor page and a marketing page disagree, the help page wins. Where our tracker’s section 2 and the S5–S16 log disagree, the log wins.
