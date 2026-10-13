# 21a — What the build needs from the owner

Companion to `21_mvp_dms_launch.md`. Every item here is a decision, an account, a file or a sign-off that only
you (or the pilot firm) can supply. Each has a **default I will build against if you say nothing**, so work is
never blocked; changing a default later costs the rework noted in the last column.

How to answer: edit the **Your answer** column in place (or reply in chat with the id, e.g. `D3: firm-wide view`).

Status key: ⏳ waiting · ✅ answered · 🔒 blocks a phase (cannot be defaulted)

---

## 1. Product decisions

| Id | Decision | Default I will build | Needed by | Your answer | Cost of changing later |
|---|---|---|---|---|---|
| D1 | **Client and matter numbers.** Format shown to lawyers. Today the data has `CLI-00007` and `MTR-1922-00068`. | Keep both as internal ids. Show a client number `00007` and a matter number `00007-0068` (client number + running number per client). Format is a firm setting. | P1 | ⏳ | Low (display format only) |
| D2 | **Words on screen.** "Client / Matter" or "Department / Project" (in-house teams). | Client / Matter, renamable per firm. | P1 | ⏳ | Low |
| D3 | **Who can see a new matter by default.** | *Team only* (people on the matter + anyone granted). Partner can open it firm-wide. | P4 | ⏳ | Medium (existing matters need a one-time setting) |
| D4 | **Must a conflict check be recorded before a matter opens?** | Yes. A matter stays *Pending* until a conflict record with a result exists. Firm can switch this off. | P1 | ⏳ | Low |
| D5 | **Can documents be filed into a Pending matter?** | No (email sent to it waits in the Filing inbox). | P1/P6 | ⏳ | Low |
| D6 | **Roles.** Admin, Records Manager, Partner, Associate, Paralegal, Staff, Read-only, Guest, with the rights in plan 21 Appendix G. | Exactly Appendix G. The six roles already in the database are mapped onto it. | P1/P4 | ⏳ | Medium |
| D7 | **Document classes** (pleading, written submission, order/judgment, evidence/exhibit, contract, opinion, research memo, correspondence, email, note, invoice, internal). | That list, editable by the firm admin. | P1 | ⏳ | Low |
| D8 | **Practice areas and matter types.** | Keep what the demo data has; admin-editable lookups. | P1 | ⏳ | Low |
| D9 | **Check-out.** How long before a reminder, and who may force-unlock. | Reminder at the due date (default 7 days) then every 3 days. Partner on the matter, Records Manager or Admin may force-unlock, with a reason. | P3 | ⏳ | Low |
| D10 | **Every change is a new version** (no "overwrite the current version"). | Yes. | P3 | ⏳ | High (immutability is assumed everywhere) |
| D11 | **Loose documents at the top of a matter**, or must everything sit in a folder? | Must sit in a folder (firm setting, on by default). | P2 | ⏳ | Low |
| D12 | **Removing an ethical wall needs a second approver.** Who? | Records Manager or a partner flagged as General Counsel / Managing Partner. | P4 | ⏳ | Low |
| D13 | **External sharing at launch.** Links with expiry and passcode; guests verify by emailed code. | On, max 90 days, download off by default. | P8 | ⏳ | Low |
| D14 | **Retention.** Years per document class, and what starts the clock. | No schedules shipped. Nothing is ever deleted without a Records Manager approving. | P7 | ⏳ | Low |
| D15 | **Ask the Firm answer style.** Passages + a short answer built only from those passages; never drafts. | As described; "No relevant material found" when nothing qualifies. | P5 | ⏳ | Medium |
| D16 | **Which AI provider may see pilot documents** for Ask (today: Azure-hosted model for answers, a second model for checking). | Keep today's setup for the demo corpus. For a real firm: only a provider and region you approve in D17. | P5 | 🔒 before real data | High |
| D17 | **Hosting region and data residency.** | India region on Azure (Central India). | P9 | ⏳ | High |
| D18 | **What stays switched off.** Assistant, AI review/tabular, case-law research, in-browser editing, projects/personal library/firm templates, arguments page. Calendar and deadlines stay on. | As listed (already built in P0). | P0 | ⏳ | Low (each is one switch) |
| D19 | **Product name on screen.** | "Precentis" (as now). | P9 | ⏳ | Low |
| D20 | **OCR languages.** | English + Hindi. | P2 | ⏳ | Low |
| D21 | **Where email may be filed.** Any folder, or only folders marked for email? | Any folder the user can edit. | P6 | ⏳ | Low |
| D22 | **Who can read a filed email.** Same as its folder, only the people on the email, or only the filer. | Same as its folder; the filer can choose the other two per email. | P6 | ⏳ | Low |
| D23 | **Two identifiers on a matter.** The old reference (`CORP/BEN/10042/2026`, used in search and Ask citations) and the new matter number (`00007-0068`). Show both, or retire the old one from screens? | Show both: number first, reference beside it. *(Built this way in S4.)* | P1 | ⏳ | Low |
| D24 | **What the conflict check must cover.** | Every party named as the other side (separated by `;`), or the client when no other side is named yet. A hit needs a decision from Risk (clear, waived or conflict). *(Built in S4.)* | P1 | ⏳ | Low |
| D25 | **Closed and archived matters: read-only?** Today documents can still be added to a closed matter. Most of the demo matters (162 of 172) are closed. | Make closed and archived matters read-only in the records step (S14), with reopen as the way back. | P7 | ⏳ | Medium |
| D26 | **Starting numbers.** Should document, client and matter numbers continue from your current system's numbers? | Start after the highest number already in the database (documents from 1; new clients from 903). | P8 | ⏳ | Medium (numbers are permanent once issued) |

**Built so far against these defaults:** D1 (S4), D4 and D5 (S4), D7 and D8 (S2), D18 (S1), D2 for the navigation only (S2).

## 2. Accounts and infrastructure (I cannot create these)

| Id | Item | What I need | Default until supplied | Needed by | Status |
|---|---|---|---|---|---|
| I1 | **Microsoft Entra app** for sign-in and Outlook sync | Tenant id, client id, client secret (as a secret, not in chat), and a tenant admin who can grant consent for mail access | Build and test against a recorded fake of Microsoft's API; real mailbox untested | P1 (sign-in), P6 (mail) | 🔒 for real Outlook |
| I2 | **Google Cloud OAuth app** for Gmail sync | Project, OAuth client, and Google's verification for mail access (weeks) | Same: fake only. Outlook first. | P6 | ⏳ |
| I3 | **Inbound mail domain** for filing addresses (e.g. `file.<your-domain>`) | The domain, DNS access for MX/SPF/DKIM, and a receiving service (Amazon SES, Postmark, or our own SMTP receiver) | Local SMTP receiver for development and tests | P6 | 🔒 for real mail |
| I4 | **Cloud account** | Azure subscription, resource group, who approves spend | Local Docker only | P9 | ⏳ |
| I5 | **Virus scanner** | Sign-off to run ClamAV as a separate service (it is GPL; we call it over the network, we do not link it), or a commercial scanner | Scanner off in development (as today) | P2 | 🔒 before real uploads |
| I6 | **OCR engine** | Choice: Tesseract on our servers (Apache-2.0, data stays in) or a cloud OCR (better on poor scans, data leaves our servers) | Tesseract, local | P2 | ⏳ |
| I7 | **Penetration test vendor** | A vendor and a date | None | P9 | ⏳ |
| I8 | **Domain and certificates** for the pilot | Hostname | localhost | P9 | ⏳ |

**Where these stand (2026-10-13).** All product decisions in section 1 were delegated and are recorded in
`21c_product_decisions.md`. Of the accounts above:

- **I3 (inbound mail domain) is the next thing I need.** Filing by email is built and tested: set
  `MAIL_INBOUND_DOMAIN` (e.g. `file.<your-domain>`) and `MAIL_INBOUND_SECRET`, and have the receiving service
  post each message it accepts for that domain to `POST /api/mail/inbound` with the secret in
  `X-Inbound-Secret` (and `?to=` for the accepted address). Until then each matter shows no address.
- **I1 / I2 (Microsoft 365, Google) block mailbox folder sync and the Outlook add-in** (step S13c). Not built:
  it cannot be verified without a tenant to test against.
- **F4 (sample `.msg` files)**: Outlook's own file format is stored and findable by name today, but its text
  is not read. Reading it needs a small permissively-licensed library (`olefile`, BSD) added to the server;
  I have not added it without your say-so (L2).

## 3. Pilot firm inputs

| Id | Item | Why | Needed by | Status |
|---|---|---|---|---|
| F1 | Pilot firm name, size (lawyers, staff), offices | Sizing, seats, test data shape | P8 | ⏳ |
| F2 | A sample of their real archive (even 500 files) and where it lives (Drive, SharePoint, file server, PST) | The import wizard is tuned on real mess, not demo data | P2 (CLI import), P8 | 🔒 for P8 gate |
| F3 | Their client and matter list (CSV from their billing or practice system) | Bulk matter import and number format | P1 | ⏳ |
| F4 | 20–50 real emails as `.msg` / `.eml` with attachments | Email parsing round-trip test | P6 | ⏳ |
| F5 | Their mail system (Microsoft 365, Google Workspace, on-prem Exchange) | Decides Outlook vs Gmail priority | P6 | ⏳ |
| F6 | Their folder habits per matter type (what folders a litigation file has) | Matter templates | P1 | ⏳ |
| F7 | Their retention policy and any standing ethical walls | Realistic tests | P4, P7 | ⏳ |
| F8 | Courts and tribunals they appear in | Court lookup list | P1 | ⏳ |
| F9 | Their practice or billing system (Clio, Elite, Aderant, a spreadsheet) and someone who can run a small script against it | The sync is built (two calls: client, matter). Mapping their system's fields onto it is written once we know the system. F4's `.msg` samples are still wanted: the reader is tested on files we built, not on a real Outlook's. | Pile 2 | ⏳ |
| F10 | A public HTTPS address on their side to receive webhooks, if they want their system told of new matters | Webhooks are built and tested against a local receiver only | Pile 2 | ⏳ |

## 4. Legal and compliance sign-offs

| Id | Item | Default | Needed by | Status |
|---|---|---|---|---|
| L1 | Data-processing agreement and DPDP Act notice for the pilot | None (not needed for demo data) | P9 | 🔒 before real data |
| L2 | Licence approvals for new dependencies (email parsing, OCR, scanner). I list each in `DEPENDENCY_AUDIT.md` before adding it and avoid GPL/AGPL/LGPL libraries. | I only add MIT / BSD / Apache-2.0 libraries without asking | each phase | ⏳ |
| L3 | Sign-off on `docs/legal/IP_ORIGIN_RECORD.md` entry for this plan (iManage and NetDocuments public docs used as requirements research only) | Entry written; awaiting your read | P0 | ⏳ |

## 5. Working agreement

| Id | Question | Default |
|---|---|---|
| W1 | **Branch flow.** `mvp-v1` is checked out in your main folder, so I cannot commit to it from an isolated session. | I commit to `mvp-v1-impl` (branched from `mvp-v1`) and push it; you fast-forward `mvp-v1` when you are happy (`git merge --ff-only mvp-v1-impl`). |
| W2 | **Shared database.** Your other sessions use the same Postgres. | Every migration I add is additive (new tables / new nullable columns), never a drop or rename. |
| W3 | **Built UI bundle** (`static/`) is committed in this repo. | I rebuild and commit it once per phase, not per change. |
| W4 | **Order of work.** | The series in `21b_mvp_implementation_tracker.md`. Tell me if a pilot need should jump the queue. |
