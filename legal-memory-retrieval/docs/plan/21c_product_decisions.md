# 21c — Product decisions (owner delegated them on 2026-10-13)

The owner's instruction: build Precentis as close as possible to iManage and NetDocuments, every feature, plus what
only we offer; keep Ask the Firm as it was; make the identifier logic sound; never let the DMS work make it harder to
launch the Assistant, tabular review and the rest later; and take the product calls myself. This file is where those
calls are written down, with the reason for each, so they can be challenged.

Companions: `21_mvp_dms_launch.md` (plan and feature catalog), `21a_mvp_owner_requirements.md` (what only the owner
can supply), `21b_mvp_implementation_tracker.md` (status and log).

---

## 1. What Precentis is

**A complete legal document management system with the firm's memory built in.** Not a layer on someone else's DMS
and not an AI tool with a file store attached. A firm that has nothing (shared drives, email, WhatsApp) can run on it
alone; a firm that has iManage or NetDocuments can later connect it (the connector framework in `app/sources` is kept
for that), but the product must stand without them.

Three consequences drive everything below:

1. **One store, one permission rule, one history.** Every feature, present and future (Ask, Assistant, tabular
   review, drafting, research), reads the same documents through the same access check and writes to the same audit
   trail. No feature gets a private copy of documents or its own idea of who may see what.
2. **Features are switches, not branches.** The Assistant, AI review, research, in-browser editing, projects and the
   arguments page stay in this code base, tested on every run, and switched off in the launch build
   (`app/api/surface.py`). Launching one later is a configuration change plus its own readiness review, not a merge.
3. **Parity is the floor, not the goal.** Every capability in the plan's catalog (Appendix A) gets built unless it is
   a vendor's internal mechanism rather than something a lawyer or administrator uses. What we add on top is that the
   system understands what it stores.

## 2. Launch scope and the waves after it

"Out" is retired as a decision. Every catalog row is now **Launch**, **Wave 2**, **Wave 3** or **Not ours** (a vendor
internal with no user-visible job, listed in §2.4).

### 2.1 Launch (the MVP: a firm can run on it)
Sign-in (SSO), users, roles, teams · clients and matters with numbers, lifecycle, conflict check, templates, profile
fields · documents with numbers, profiles, folders, single-copy filing in several places, versions, check-out,
compare, restore, preview, OCR, full text · email capture without installing anything (upload, filing address,
Outlook and Gmail folder sync, Filing inbox, dedupe, attachments as documents, threads) · access modes, grants,
ethical walls, access requests, view-only, access reports · search with filters and saved searches · **Ask the Firm**
· records (declare, retention, legal hold, disposition, matter export) · audit · external links, guests and upload
requests · import from drives, SharePoint and mail archives · admin console · recents, favourites, My Matters,
follow and notifications.

### 2.2 Wave 2 (what a firm leaving iManage or NetDocuments will ask for in the first month)
Outlook add-in (send-and-file prompt, side panel, suggestions) and Gmail extension · Word, Excel and PowerPoint
add-in (open, save, version, footer stamp) · court paper books and closing binders (order, index, pagination,
bookmarks) · PDF tools (merge, stamps, redaction) · in-browser Word editing and co-authoring (already built, switched
off; launch after a readiness review) · matter tasks and checklists · comments and margin notes · client portal and
deal rooms · predictive filing from the firm's own history · Assistant and tabular review (already built, switched
off).

### 2.3 Wave 3 (enterprise and scale)
Customer-managed keys and bring-your-own-key · per-matter storage region · desktop sync and a mapped drive · native
mobile apps · practice-management, billing and e-signature connectors · a workflow and intake-form builder ·
federated search over outside systems · an MCP server so approved outside agents can use the firm's documents under
the same permissions · insider-risk analytics · connectors that read from and write to iManage and NetDocuments.

### 2.4 Not ours
Quantum random number generation, near-site encryption caches, a vendor's own hosting topology, a vendor's app-builder
block names. We meet the *need* (strong encryption, residency, automation) our own way.

## 3. Identifiers (the "random numbers" problem)

Today a person can see `DOC-3C5E492AE0`, `MTR-2026-10042`, `CLI-20903` and `CORP/BEN/10042/2026`. Some are internal
keys that leaked onto the screen; none is a number a lawyer would quote on a call. The rule from now on:

**Every record has three kinds of identifier, and people only ever see the second.**

| Layer | What it is | Rules | Examples |
|---|---|---|---|
| 1. Internal key | The record's permanent identity inside the system | Opaque. Never changes (not on rename, move, re-numbering or migration). Never reused. Can be made anywhere without coordination. Used in URLs, the API, the audit trail and AI citations. Never the thing a person is asked to read or type. | `DOC-3C5E492AE0`, `MTR-2026-10042`, `CLI-00903`, `VER-…` |
| 2. Number | What people say, print and type | Sequential and short. Permanent once given. Never reused, even after a purge. A firm chooses the *format*; a format change affects new records only. Accepted everywhere a person can type. | Client `00903` · Matter `00903-0004` · Document `85423`, version `85423.4` |
| 3. Outside reference | Someone else's identifier for the same thing | Stored as an attribute, searchable, never used as identity. Many per record. | Court case number `CS(COMM) 123/2024`, the client's own reference, the number the document had in the old system |

Decisions that follow:

- **Clients**: one firm-wide running number, format a firm setting (default five digits). From now on a new client's
  internal key carries the same number (`CLI-00903`), replacing the count-based key that could race.
- **Matters**: the client's number plus a running number *per client* (`00903-0004`). Lawyers think "the fourth matter
  for this client"; billing systems and court staff use the same shape. This is the one matter identifier shown in
  lists, headers, breadcrumbs, exports and downloads.
- **The older matter reference** (`CORP/BEN/10042/2026`, practice/office/sequence/year) stays as a searchable
  *reference* on the matter's details, because search, Ask and saved citations recognise it and firms like a
  mnemonic. It is no longer shown as the identifier, and new matters can leave it to be generated.
- **Documents**: one firm-wide running number, never per matter. A document can be filed in several matters and can
  move; a number tied to a matter would have to change, which a number must never do. Versions are `number.version`.
- **Emails** are documents: a filed email gets a document number. Its message-id is an outside reference used for
  de-duplication.
- **Numbers from a previous system** come in as outside references during migration, and a firm may also choose to
  start our sequences above their highest old number so old and new never collide.
- **AI citations** keep using internal keys under the hood (they must survive renumbering) and are *shown* as
  numbers.
- **One place makes identifiers** (`app/firm/numbering.py` for numbers; a single key helper for internal keys), so no
  screen or service invents its own.

Work this creates is in the tracker as step S4b (below).

## 4. The decisions in 21a, decided

| Id | Decision | Why |
|---|---|---|
| D1 | Client `00903`, matter `00903-0004`; formats are firm settings | §3 |
| D2 | "Client / Matter", renamable per firm, applied to every heading and label (not only the sidebar) | In-house teams are a real second market; one setting is cheap |
| D3 | A new matter is visible to **its team only** | Need-to-know is the defensible default for a law firm; a partner can open one firm-wide in one click. (Existing code already defaults to team.) |
| D4 | A conflict check must be on record and clear before a matter opens; a firm may switch this off | Regulatory expectation; the search already exists |
| D5 | No filing into a pending matter (a firm may allow it) | A matter that fails its conflict check must not already hold the client's documents |
| D6 | Roles: Firm administrator, Records manager, Partner, Fee earner (associate), Paralegal, Staff, Read-only, Guest. The six existing roles map onto these; "Risk & compliance" and "Knowledge manager" remain as additional roles | Keeps every existing permission working while adding the two the catalog needs |
| D7 | Twelve document classes, firm-editable | Built |
| D8 | Practice areas and matter types are firm-editable lists | Built |
| D9 | Check-out reminder after 7 days, then every 3; force-unlock by the matter lead, records manager or administrator, with a reason | Standard |
| D10 | Every change is a new version; nothing overwrites | Immutability is what makes audit, restore and AI citations trustworthy |
| D11 | Every document sits in a folder (firm may relax) | Templates only help if they are used |
| D12 | Removing or weakening an ethical wall needs a second approver (records manager or a partner flagged as general counsel) | One compromised or careless account must not be able to drop a wall |
| D13 | External sharing on at launch: expiring links (7 days default, 90 max), passcode optional, download off by default, guests verify by emailed code | Firms share by email attachment today; this is strictly safer |
| D14 | No retention schedules shipped; nothing is destroyed without a records manager approving | Retention law varies; we never guess |
| D15 | Ask the Firm answers only from retrieved passages, with citations, and says so when it finds nothing. **Its interface stays as it is** | It is the product's best feature; the launch must not disturb it |
| D16 | Demo data may use the current model setup. A real firm's documents go only to a provider and region that firm approves; until then Ask is off for that firm | Confidentiality is the product |
| D17 | India region on Azure by default | DPDP and client expectations |
| D18 | Switched off at launch: Assistant, AI review and tabular review, research, in-browser editing, projects and personal library, arguments page. Calendar stays | §1.2 |
| D19 | Product name "Precentis" | |
| D20 | OCR in English and Hindi by default; a firm can add languages | |
| D21 | Email may be filed into any folder the filer can edit | Fewer rules, fewer misfiled emails left in inboxes |
| D22 | A filed email is readable by whoever can read its folder; the filer may narrow it to the people on the email or to themselves | Matches how firms treat correspondence |
| D23 | Superseded by §3: the matter number is the identifier; the older reference stays as a searchable field | |
| D24 | The conflict check must cover every party on the other side, or the client when none is named | Built |
| D25 | Closed and archived matters are **read-only**; reopening is the way back and is audited | A closed file that keeps changing is not a record. Enforced in one write guard (S14) so every route obeys it |
| D26 | Sequences start after the highest number in the database; migration can raise the starting point per firm | §3 |

## 5. Engineering rules that keep later features cheap

1. **One access predicate.** Every read path (lists, search, Ask, preview, download, export, share links, email
   threads, and any AI feature) uses the same SQL condition. New features call it; they never re-implement it.
2. **One write guard.** Whether a matter or document may change right now (pending, closed, archived, on legal hold,
   declared a record, checked out by someone else) is answered in one function that every write route calls.
3. **Everything that happens is an event.** Writes add a row to the domain-event table in the same transaction.
   Notifications, webhooks, mail sync, search indexing and, later, Assistant memory and workflow triggers subscribe to
   it instead of being called from each route.
4. **Additive schema.** New tables and nullable columns only; old columns stay until nothing reads them. The Assistant
   and tabular review keep working against the same tables.
5. **The whole code base is tested on every run**, with every feature switched on; the launch build's reduced surface
   has its own tests, including a browser sweep that fails if any launch screen calls a switched-off service.
6. **AI is never in the critical path of the record.** Filing, versioning, search by number or field, permissions and
   migration work with every model unreachable. AI adds to the record; it is never needed to keep it.
7. **Clean-room.** Vendor documentation tells us what lawyers need; schema, names, screens and words are our own.

## 5a. Matters: who can do what

A person's power over a matter comes from two places only: a **firm permission** (what their role lets them
do anywhere) and their **level on that matter** (none, read, edit, manage). The page shows controls from the
same answer the server enforces (`abilities` on the matter), so nobody sees a button that will be refused.

**Level on a matter**

| Level | Who has it |
|---|---|
| manage | The lead; anyone given a manage grant (directly or through a team) |
| edit | Everyone on the matter team within their dates; anyone given an edit grant |
| read | Anyone the matter's access mode lets in: *open* = the whole firm, *team* = the team and grants, *restricted* = named people only |
| none | Everyone else, and anyone screened off (a screen beats every grant and every role) |

Two things sit beside the level. **Read-only people**: a person whose roles all lack "Add and change content" is capped at read wherever they are placed. **Risk** holds no level by its role: `walls.manage` lets Risk change who can see any matter, never read or change what is in it.

**What each action needs**

| Action | Needs | Notes |
|---|---|---|
| Open a new matter | `matters.create` (partners, Risk, administrators) | An administrator who opens a matter gets no place on it: opening is clerical. The lead named on the form manages it. |
| See it, list it, find it, ask about it | read | One compiled access list feeds pages, search, Ask the Firm and counts alike. A hidden matter answers "not found", never "forbidden". |
| Add or change contents: documents, folders, timeline, dates, arguments, related matters | edit | Reading is not enough to add a document, even on a matter open to the whole firm. |
| Change its details, profile, template folders, team | manage | |
| Change who can see it: access mode, grants, view-only, document access reset | manage, or `walls.manage` (Risk) | Stays possible after the matter is closed. |
| The same grant or screen on many matters; hand one person's matters to another | `walls.manage` (Risk) | A reason is required; each matter gets its own audit entry. |
| Download a document | read; edit when the matter is view-only | A view-only matter is read on screen by those who can only read it. |
| Screen a person off; decide access requests | `walls.manage` / `access_requests.decide` (Risk) | |
| Record the conflict check, open a pending matter | manage | Opening needs a cleared or waived check when the firm requires one. |
| Close, reopen, archive, bring back | manage | Reopening and bringing back need a reason. Open court dates must be dealt with before closing. |
| Delete | `matters.delete` (administrators, Risk) and being able to see the matter; or manage, while the matter is still Pending | Only a matter that holds nothing: no documents (the trash counts), synced files, arguments or projects. Otherwise: close and archive. A reason is required and audited. The number is never given to another matter. |

**Closed and archived matters are read-only.** Whoever asks, the level is capped at read: nothing is added
or changed until the matter is reopened. Three things stay possible for those who manage it, because the
world keeps moving after a matter closes: its life cycle (reopen, archive, bring back), its team (people
leave), and its access list (walls go up). A firm can switch the rule off (`matters.closed_read_only`).

**Why this shape.** iManage and NetDocuments both separate *who administers the system* from *who can read a
client's file*, and both make a closed workspace read-only. We keep both ideas and add two of our own: the
reason for every refusal is said in plain words, and an empty matter created by mistake can be removed
cleanly instead of lingering as a closed stub. Deleting a matter with documents is deliberately impossible
from the matter page; destroying records is a retention decision with its own approval (step S14).

**Records.** Holders of `records.manage` (records managers, Risk) run retention schedules, legal holds and
disposal, and may export any client file as its custodian. Destroying a closed matter's documents takes two of
them: the one who proposes cannot approve. Declaring one document a record is for anyone who can edit it;
undeclaring is records management. A legal hold beats everything: nothing under one is deleted, archived or
destroyed by anyone, including administrators, until it is released.

**Roles.** Nine ship with the product (administrator, Risk, records manager, knowledge manager, partner, fee
earner, paralegal, staff, read-only); a firm can add its own and change what any role allows on the Roles
screen (Admin). Guard: a change that would leave nobody able to manage roles is refused.

## 5b. Decisions made while closing the gaps in plan 23 (14 October 2026)

**Opposing-team walls.** A wall has two sides, each a list of clients and single matters. A person is on a side
by having been staffed on one of its matters (now or in the past), by a grant in their own name, or by being
placed there by Risk. Access given to a whole team does not put its members on a side, because an office-wide
grant would then wall the whole office; the screen still wins for anyone who is on a side. Someone found on both
sides must be given one before the wall goes up, and leaves the other side's matters. A screen that comes from a
wall cannot be lifted on its own. Ending a wall follows the two-person rule that lifting a screen follows.

**The firm's day.** Days are counted in the firm's time zone (default Asia/Kolkata), not the server's. Moments
are stored and sent as UTC. One firm, one zone: an office in another zone sees the firm's dates.

**Merging clients.** For one client entered twice. Everything moves to the record that stays; the other stays as
a marker, its name becomes an alias and its number keeps finding the client. Matter numbers do not change.
There is no un-merge. Two clients on opposite sides of a wall cannot be merged.

**A share link lives as long as its maker's place on the matter.** When the person who made it is taken off the
matter, screened, made read-only or deactivated, the link stops working and says why on the Access tab.

**Large files.** Up to 500 MB, sent in parts and resumed. The limit is a server setting; raising it means giving
the indexing worker the memory to read such a file.

**Webhooks are thin.** A message says what happened to which record, when and by whom. The receiver reads the
record through the API under its own key. Sending the audit entry's detail as well is a per-endpoint choice.
What people read, search and ask is never sent, whatever an endpoint asks for.

**The practice system does not skip the conflict gate.** A client or matter that arrives from billing is searched
against the firm like one typed in by hand, and waits for Risk when something matches. A firm whose conflict
checks live wholly elsewhere switches the gate off in Settings; that is a decision for the firm, not the sync.
The sync's key works on the sync routes only. It takes the other system's matter number as ours. It closes and
reopens on the other system's word, and reports rather than applies a change of lead.

**An AI client is the person holding the key.** The MCP endpoint gives an outside assistant search and fetch, nothing
that writes, and nothing the key's owner could not open on the Documents page. Text handed to another program
counts as taking the document away, so a view-only reader is refused. It is off until the firm switches it on.

**No vendor connector.** The two sync calls and the webhooks are the whole contract. Mapping Clio, Elite,
Aderant or a spreadsheet export onto them is a small script on the firm's side and is not written here until a
pilot firm names its system.

## 6. What still needs the owner

Only things I cannot create or sign: the identity and mail accounts (I1–I3), cloud account and region approval (I4,
D17), the virus-scanner and OCR choices that have licence or data-location consequences (I5, I6), a pilot firm's real
files and lists (F1–F8), and the legal sign-offs (L1–L3). Until they arrive each is built and tested against a local
stand-in, and the tracker says which parts have never touched the real service.

## 5c. Decisions for auth, permissions and organizations (16 October 2026)

**Many firms in one database.** Every firm-owned row carries a firm; the database itself refuses to show one
firm's rows to another (row-level security), so a coding mistake in a query cannot leak across firms. This replaces
"one stack per firm" as the way to host several firms. A platform operator can create and suspend firms but holds
no right to read their content.

**Four ways to sign in, chosen per firm.** Single sign-on through the firm's own identity provider; email and
password with an authenticator-app code; automatic user and group provisioning (SCIM); keys for programs. A firm
with an identity provider can switch passwords off. A firm can require the code for everyone.

**Administrator is a role, not a flag.** Whatever an administrator may do is granted by a role like anything else.
Audit export and ending someone's sessions follow the audit and user-management permissions.

**No identity, no access.** With sign-in switched off for development, a request that names nobody is refused;
the "everything allowed" identity is kept for the system's own background jobs only.

**A key is a person or a program, and says which.** A key can expire, be revoked, carry a label and a list of what
it may do; the audit trail records the key as well as the person it acts for. A program's key works only on the
routes its scope names.

**Provisioning removes access quickly.** Deactivating someone through SCIM ends their sessions and keys at once
and keeps their history. People are not created by signing in unless the firm turns that on.

## 5d. Decisions from the production review of sign-in (17 October 2026)

**No login bypasses the firm boundary.** The login that finds who is calling has its own policy on the sign-in
tables instead of a bypass. That is narrower, and managed Postgres allows it.

**A key cannot make a key.** Keys are made, replaced and given to service accounts from a signed-in session. A
leaked key must not be able to leave itself a successor.

**An administrator cannot choose someone's password.** A set-password link goes only to someone with no password
yet. Everyone else resets their own. The link is shown to the administrator only when the server cannot email it.

**Failures all look alike.** A wrong password, an unknown email and a locked account get the same answer.

**A sign-in form is posted from Precentis only.** Sign-in posts from another site are refused, so another site
cannot sign a visitor into an account it controls.

**Ended sessions are kept 30 days, then cleared.** Keys and the audit trail are never cleared.

## 5e. One sign-in design from two branches (17 October 2026)

Sign-in work was done twice in parallel: on `auth-orgs` (firms, row-level security, passwords and codes,
directory provisioning, managed keys) and on `mvp-v1-impl` (plan 25 "auth fixes, Nango, add-ins"). They were
merged on `auth-orgs` and keep the stronger rule from each:

- **An add-in's session reaches the add-in routes only** (`/api/addin/`, `/api/word/`), and cannot ask for further
  tickets. The Word pane and the Outlook pane both sign in this way.
- **Sign-in is bound to the identity provider's own id** once the person has signed in. Email only makes the first
  link, and only within the person's firm and on one of its domains. A Microsoft tenant lock is available.
- **Anonymous refusals are recorded at most once per address and reason every five minutes**, with a count, so
  traffic from strangers cannot swamp the audit trail.
- **One kind of key.** A key has a list of scopes (`full`, `read`, `mcp`, `addin`, `sync`, `scim`). Keys from the
  other design keep working, and `/api/me/keys` remains as another way in. A revoked or expired key says which.
- **Every table belongs to a firm.** Tables added without one (mailboxes, folder links, identities, consents) were
  given one. Migration `20261017b` does the same for any later table, and a test fails until it is done.
