# Precentis Matter & Client Operations

**Product concept for co-founders**  
**Status:** Draft for discussion  
**Date:** 2 December 2026  
**Positioning:** Not another billing tool — the Matter & Client Operations layer that becomes the front door to Precentis.

---

## 1. Strategic idea

Law firms already hold a huge amount of information across people, Excel sheets, email, finance systems and matter folders. Much of the friction appears **before the legal work starts**: client details, matter opening, matter codes, billing setup, time recording, invoices and payments.

Precentis can ship a lightweight **Matter & Client Operations** layer that handles this process — offered free or near-free — so lawyers use Precentis every day. Once the firm opens matters, records time, bills, tracks invoices and looks up clients inside Precentis, it becomes natural to introduce the core product: **institutional memory**.

> **MatterOps is not the end product. It is the entry point.**

**One-line positioning**

> Precentis starts where a matter starts and stays with the matter until the work is billed, paid and preserved as institutional memory.

Or more simply:

> From opening the matter to finding the firm’s previous work, Precentis becomes the operating layer for legal work.

---

## 2. What happens today

### 2.1 A new matter comes in

A new client approaches a partner, or an existing client gives a new mandate. The partner wants work to start immediately.

> “Client X has approached us regarding a dispute arising out of its renewable energy project. We need to start preparing the response today.”

The partner and lawyers are focused on the **legal problem**, not administration. Before the matter can move through firm systems, several things still have to happen.

### 2.2 Matter creation today

Most firms still use a matter-opening form — often an Excel sheet or a chain of forms and emails. Information typically includes:

**Client information**

- Client name, legal entity name, registered address  
- PAN / tax details, GST, company registration  
- Industry / sector  
- Client contact, designated email, phone  
- Billing contact, finance contact  
- Parent / subsidiary information  

**Matter information**

- Matter name and description  
- Practice area  
- Partner / associate responsible  
- Office / location  
- Client type (new / existing)  
- Related matters  
- Expected duration, estimated value  
- Billing arrangement  
- Conflict-check status  
- Engagement letter status  

**Commercial information**

- Hourly rates, fixed fee, retainer, cap, outcome-based fee  
- Currency, tax treatment  
- Billing frequency, payment terms  
- Special billing instructions  

This is often collected by an EA, finance, BD or another admin person. The lawyer provides some of it — then waits.

### 2.3 Why this fails lawyers

Matter creation is not intellectually hard. It is **slow, fragmented and disconnected from the lawyer’s workflow**.

The partner has already won the mandate. The client wants work to begin. Internally the firm is still waiting for:

> “Matter creation to be completed.”

Until a matter code exists, lawyers often cannot record time correctly. They put time under **BD / Business Development / Miscellaneous** and later reallocate — more admin, more error.

The lawyer’s real question is usually:

> “Has the matter been opened yet?”

---

## 3. Matter codes

Once approved, the firm generates a unique matter / file code, for example:

**`ABC/ENERGY/2026/00127`**

That code becomes the identifier for timesheets, billing, invoices, folders, financial reporting, profitability and client reporting. It is critical — and it must be available **immediately**, not hours later.

**Non-negotiable product requirement:** matter-code generation and matter updates must feel **real-time** (Google Docs / Notion class), not batch / “finance will process overnight.”

Firms must be able to configure conventions. The system must enforce:

- no duplicate codes  
- correct numbering  
- practice-area prefix  
- office code  
- financial year  
- client identifier  

---

## 4. The Precentis solution

Instead of:

**Partner → EA → Finance → Matter Creation → Matter Code → Lawyer**

Precentis creates:

**Partner → Precentis → Matter Created + Code Generated + Team Added**

almost immediately.

### 4.1 “Open a Matter”

Simple entry point: **+ New Matter**.

Ask only what is needed to begin. The partner might type:

> “Open a new matter for ABC Solar Pvt. Ltd. relating to its dispute with XYZ DISCOM.”

Precentis identifies gaps and confirms a short draft, for example:

| Field | Value |
| --- | --- |
| Client | ABC Solar Pvt. Ltd. |
| Matter | XYZ DISCOM Dispute |
| Practice area | Electricity / Arbitration |
| Lead partner | [Partner] |
| Billing | Hourly |
| Expected start | Today |
| Team | Yash (PA), Ameya (SA), Ali (A), Mukut (A) |

Everything else can be completed by the relevant team later. Do not force a 30-field Excel form on the lawyer.

### 4.2 AI-assisted matter creation (optional / differentiating)

Extract draft matter information from emails and documents. A partner forwards:

> “Please open a matter for ABC Solar Pvt. Ltd. We have been instructed to challenge the Court’s order dated 14 November 2026…”

Precentis drafts:

- Client, matter description, opposing party  
- Regulator (if any), practice area, date  
- Lead partner, urgency, potential billing arrangement  

Partner reviews → **Confirm & Open Matter**.

The review surface should be **structured UI**, not a wall of chat text: confirmable fields, team chips, billing radio, conflict flags. See **§16 OpenUI** for the generative-UI approach.

### 4.3 Matter intake channels

| Channel | Behaviour | Notes |
| --- | --- | --- |
| In-product **+ New Matter** | Core free path | Minimal fields + progressive completion |
| Email to `newmatter@firm.precentis.ai` | Creates **Draft Matter**; partner confirms | Removes admin ping-pong |
| WhatsApp / mobile message | Draft from short instruction | **Paid / distinguishing** — senior lawyers avoid forms |

Example mobile instruction:

> “Open ABC Solar matter. Arbitration against XYZ. I am lead partner. Fixed fee 12 lakh.”

### 4.4 Existing client recognition → bridge to memory

When the partner enters **ABC Solar Pvt. Ltd.**, show **Existing Client** with:

- Client profile  
- Previous matters and matter codes  
- Previous partners and billing arrangements  
- Previous invoices  
- Related entities  
- Previous work product (upsell surface to institutional memory)

The partner is not only opening a matter. They immediately see:

> “What have we previously done for this client?”

That is the core Precentis value, surfaced at the moment of highest intent.

---

## 5. Team, time and billing

### 5.1 Team allocation

After open, the partner adds Senior / Principal Associates, Associates, Counsel, Paralegals, Trainees, EAs and Finance. Access follows role. The matter appears immediately on each person’s dashboard.

### 5.2 Automatic timesheet integration (critical)

Once created, the matter (and code) is available in timesheets **immediately**. Lawyers should not wait, memorise codes, or park time under BD.

**Example**

At 18:30 an associate records:

- Matter: ABC Solar – XYZ DISCOM Dispute  
- 4.5 hours  
- “Drafted response to show-cause notice”  

Associated automatically with **`TRI/ABC/ENE/2026/0145`**.

### 5.3 Pending Matter → official matter conversion (high delight)

For work started before formal opening, allow time tagged as **Pending Matter** (not BD). When the matter opens:

> “Move 17.5 hours recorded against ABC Solar from Pending Matter to TRI/ABC/ENE/2026/0145?”

**Approve → Done**, with a clean audit trail.

### 5.4 Billing models

Do not assume hourly-only. Support:

| Model | Example |
| --- | --- |
| Hourly | Partner ₹25,000/hr; SA ₹15,000; A ₹8,000 |
| Fixed fee | Matter fee ₹10 lakh |
| Retainer | Monthly ₹5 lakh |
| Capped | Maximum ₹15 lakh |
| Milestone | Filing ₹3L; Hearing ₹2L; Final arguments ₹5L |
| Outcome / success-linked | Configurable by lead lawyer |

### 5.5 Matter economics dashboard

Especially for fixed / outcome matters:

| Metric | Example |
| --- | --- |
| Matter value | ₹25 lakh |
| Amount billed | ₹10 lakh |
| Internal cost | ₹4.8 lakh |
| Current margin | ₹5.2 lakh |
| Remaining fee | ₹15 lakh |

Partners see **matter economics**, not only hours.

### 5.6 Invoice generation & real-time approval

At period end, draft invoice from who worked, when, hours, rates and arrangement. Example:

- Client: ABC Solar Pvt. Ltd.  
- Period: November 2026  
- Billable time: 183.5 hours  
- Fees: ₹27,40,000  
- Expenses: ₹1,12,500  
- Taxes: ₹5,13,450  
- **Total: ₹33,65,950**

**Approval workflow (must feel real-time):**

`Drafted → Partner Review → Finance Review → Approved → Sent → Paid`

Every stage has an owner. Everyone can see where an invoice is stuck — no email ping-pong.

### 5.7 Unbilled work alerts (regular feature; strong differentiator)

> “₹8.4 lakh worth of recorded time has not yet been invoiced.”

Direct revenue recovery. Treat as a first-class MatterOps feature, not a later nicety.

### 5.8 Invoice narratives (later)

Generate professional invoice narratives from approved time entries so lawyers do not write “Reviewed documents and advised client” by hand every month.

---

## 6. Payments & receivables

### 6.1 Payment tracker (critical; checklist UX)

Once issued:

- Invoice #10452 — ₹33,65,950  
- Issued 30 Nov 2026 · Due 30 Dec 2026  

**Outstanding receivables** (simple, checklist-style, partner-friendly):

- ABC Solar – ₹33.6L – Due in 28 days  
- XYZ Infra – ₹12.2L – Overdue by 14 days  
- DEF Power – ₹8.4L – Due in 5 days  

Partners should not have to ask “Has this client paid?”

### 6.2 Automated reminders & escalation

Configurable rules, for example:

| Trigger | Action |
| --- | --- |
| Due in 5 days | Finance reminder |
| 7 days overdue | Finance reminder |
| 15 days overdue | Partner notification |
| 30 days overdue | Optional client email from template (AI fills matter / invoice details from opening data) |

### 6.3 Client payment behaviour

Over time, build a payment profile:

- Average payment time, average delay  
- Invoices raised / paid  
- Outstanding balance  

Helps partners identify commercially difficult clients.

---

## 7. Client 360° (internal first)

### 7.1 Internal client dashboard

Single firm-facing profile, for example **ABC Solar Pvt. Ltd.**:

- Relationship partner  
- Active / closed matters  
- Outstanding invoices; FY billing  
- Average payment time  
- Practice areas  
- Recent work  

This is the operational client 360° view. **People like seeing “their” portal** — firm users should feel they have a living home for clients and matters.

### 7.2 Client-facing portal — caution

A client-facing portal (status, invoices, docs, hearings) can become firm relationship infrastructure later. Treat carefully: do not push firms into “tell the client to use our portal” if that risks relationship friction. Optional, firm-controlled, and not the wedge.

### 7.3 Relationship intelligence

Examples:

- “ABC Solar currently has 7 active matters across 3 practice groups.”  
- “Previously instructed on 4 electricity disputes.”  
- “No corporate matter in 14 months.”  
- “Billing up 38% year-on-year.”  

Useful for partners and BD.

---

## 8. Conflict check, KYC, readiness, deadlines

### 8.1 Conflict-check assistance — critical; separate deep-dive call

Opening a matter must trigger conflict workflow. Search existing / former clients, opposing parties, subsidiaries, directors, affiliates, previously adverse parties. Flag, do not decide:

> **Potential conflict identified** — XYZ DISCOM appears as opposing party in Matter #2048.

Surface information for the firm’s conflict team. **Needs a dedicated product call** — importance cannot be overstated.

### 8.2 Matter templates by practice

| Type | Example fields |
| --- | --- |
| Arbitration | Opponent, agreement, clause, seat, institution, amount, limitation |
| Litigation | Court, case number, parties, filing, next hearing, relief |
| Regulatory | Regulator, proceeding no., order challenged, statute, limitation |
| Transaction | Counterparty, value, signing / closing, key docs, deal team |

### 8.3 Deadlines & limitation tracking

Once matter facts exist, create reminders (limitation, hearings, filings, notice periods, invoice dates, engagement / retainer renewals). Example:

- CERC Order dated 14 November 2026 → potential limitation **14 December 2026**  
- Flag: “Potential limitation deadline approaching in 12 days.”

Position as a **matter command centre** — useful daily without becoming a standalone calendar product that only emails reminders.

### 8.4 Engagement / matter readiness checklist

Track:

- Conflict cleared  
- KYC completed  
- Engagement letter issued / signed  
- Fee terms agreed  
- Matter code generated  
- Team allocated  
- Billing activated  

### 8.5 KYC / onboarding vault

Store PAN, GST, incorporation docs, authorised signatory, address, bank details, beneficial ownership against the client. On a new matter for an existing client:

> “Client KYC already complete.”

---

## 9. Partner surfaces

### 9.1 Partner dashboard (daily home)

One morning screen:

- Active matters; new this month  
- Pending matter openings  
- Invoices awaiting approval  
- Outstanding / overdue receivables  
- Upcoming deadlines  
- High-risk matters  
- Clients with unpaid invoices  

### 9.2 Matter profitability

Revenue, internal hours, average realisation, estimated cost, margin — so partners know which work is actually profitable.

### 9.3 Matter health score (later)

Green / Amber / Red from deadlines, missing docs, overdue invoices, unbilled time, inactivity, limitation risk, pending approvals.

### 9.4 Automatic matter summaries (later)

**Matter at a Glance:** dispute, parties, amount, what happened, what is pending, next deadline, lead lawyer, billing status.

### 9.5 AI partner assistant (paid / differentiating)

Answers from **the firm’s own operational data**, for example:

- Which of my clients have unpaid invoices?  
- How much have we billed ABC Solar this year?  
- Show active electricity matters  
- Which matters have not been billed this month?  
- Invoices overdue > 30 days  
- Hearings next week  
- New matters in the last six months  

Reinforces Precentis positioning: answers from firm data, not generic public information.

Responses should stream as **interactive MatterOps UI** (tables, receivables checklists, matter cards, approve/reject actions) via OpenUI (§16) — not prose dumps the partner has to re-parse.

### 9.6 Unrecorded time alerts (later; design carefully)

If activity suggests work but timesheets lag, gentle reminders — must not feel invasive or surveillance-heavy.

---

## 10. Bridge to Institutional Memory (the point of MatterOps)

After open, Precentis can say:

> “This client has 12 previous matters. View previous work.”

The lawyer sees pleadings, opinions, research, contracts, submissions, judgments, correspondence, drafts, partner notes, chronologies — **firm-wide**, not only that team’s folder.

From **“Open my matter”** to **“Help me work on my matter.”** That is where Precentis becomes valuable.

### 10.1 The killer workflow

1. Partner clicks **+ New Matter** (or forwards email / WhatsApp).  
2. Precentis drafts; partner confirms.  
3. Matter code generated; team added — **real-time**.  
4. Associate opens matter → “8 previous ABC Solar matters; 14 related XYZ DISCOM matters.”  
5. Associate asks: “Show previous submissions on compensation under the PPA.”  
6. Precentis retrieves authorised firm work → drafts with that memory.  
7. Time records against the matter automatically.  
8. Month-end draft invoice → real-time approval.  
9. Payment tracked to close.  

**Entire lifecycle inside Precentis.**

### 10.2 Matter closure → memory

On close, prompt:

- Final invoice / payment?  
- Docs archived?  
- Status closed?  
- Key work product preserved?  
- Lessons / precedents tagged?  
- Related matters linked?  

Closed matters feed institutional memory.

---

## 11. Free vs paid

### Free / low-cost — **Precentis MatterOps**

- Client database  
- Matter creation + real-time matter codes  
- Team allocation  
- Timesheets + Pending Matter conversion  
- Billing models + draft invoices  
- Invoice approval + payment tracking / reminders  
- Basic dashboards and client profiles  
- Basic conflict-check workflow  
- Basic document storage  
- Unbilled work alerts  

### Paid — **Precentis Institutional Memory**

- Firm-wide semantic search across previous matters  
- Source-linked answers  
- Precedent and drafting retrieval  
- Similar matter discovery  
- Version history  
- Permissions / ethical walls  
- Practice-group knowledge  
- AI-assisted drafting  
- Matter knowledge spaces  
- Firm knowledge graph  
- Lawyer-supervised agents  
- Deep DMS / repository integrations  
- WhatsApp / mobile intake (optional paid)  
- AI partner assistant over firm ops + knowledge (optional paid)  

**Pitch for free (not “buy our AI”):**

> Use Precentis to eliminate the administrative friction between winning a matter and getting the matter billed.

Low behavioural change. Daily usage. Natural upsell when “previous work” appears on the new matter.

---

## 12. Product flywheel

```
Free MatterOps
        ↓
Daily lawyer usage
        ↓
Client + matter + billing data
        ↓
More matters opened in Precentis
        ↓
More lawyers in Precentis
        ↓
Previous work accessible through Precentis
        ↓
Lawyers feel institutional memory value
        ↓
Firm adopts paid Precentis
        ↓
More firm data enters the system
        ↓
Precentis becomes increasingly valuable
```

Stronger than selling an AI knowledge product cold.

---

## 13. Suggested build priority (discussion draft)

| Priority | Capability | Why |
| --- | --- | --- |
| P0 | Open matter (minimal fields) + real-time matter codes | Removes the “is it open yet?” bottleneck |
| P0 | Team allocation + immediate timesheet availability | Daily habit |
| P0 | Pending Matter → convert on open | Lawyer delight + clean audit |
| P0 | Partner dashboard (openings, invoices, receivables, deadlines) | Morning home |
| P1 | Billing models + draft invoices + real-time approval | Path to payment |
| P1 | Payment tracker (checklist UX) + reminders | “Has the client paid?” |
| P1 | Existing client recognition + “previous work” teaser | Bridge to paid |
| P1 | Conflict-check workflow (surface, don’t decide) | Trust / risk; needs design call |
| P1 | Unbilled work alerts | Revenue recovery differentiator |
| P2 | Email intake → draft matter | Admin elimination |
| P2 | Matter templates + readiness / KYC checklists | Speed + compliance hygiene |
| P2 | Limitation / deadline flags | Command centre |
| P2 | OpenUI spike: MatterOps component library + draft-matter confirm stream | Makes AI intake feel product-grade, not chatbot |
| P3 | WhatsApp intake | Paid differentiator |
| P3 | AI partner assistant (OpenUI tables / checklists / actions) | Paid differentiator |
| P3 | Matter health / auto summaries / client portal | Later expansion |
| P3 | OpenUI email generation for payment reminders / escalation templates | Fits reminder workflow; keep lawyer-approved |

---

## 14. Open questions for co-founder discussion

1. **Conflict check** — depth of entity graph, who owns clearance, audit requirements (dedicated call).  
2. **Free vs paid boundary** — exactly which MatterOps features stay free forever vs soft-paywall.  
3. **Client portal** — whether / when; how to avoid pushing clients into a portal they resent.  
4. **Integrations first vs replace** — timesheet / finance systems many firms already have; import vs native.  
5. **Matter code schemes** — how configurable on day one for Indian and international firms.  
6. **Real-time architecture** — what “Notion-class” sync means for codes, team access and invoice status.  
7. **Unrecorded time alerts** — value vs creep; defaults and opt-in.  
8. **IP / clean-room** — MatterOps requirements must stay independent of any AGPL reference product; design from requirements only.  
9. **OpenUI adoption** — adopt `@openuidev/*` for MatterOps generative surfaces now, or ship static forms first and add OpenUI when AI intake / partner assistant land? Confirm MIT package set before install and record in `docs/legal/DEPENDENCY_AUDIT.md`.

---

## 15. Closing

The firm should eventually say:

> “Precentis isn’t just where we open matters. It’s where we know what we’ve done, what we’re doing, and what we need to do next.”

MatterOps earns the daily habit. Institutional memory earns the revenue and the moat.

---

## 16. Generative UI layer — OpenUI

**Candidate stack:** [OpenUI](https://github.com/thesysdev/openui) (`thesysdev/openui`) — open standard for Generative UI.  
**License:** MIT (permissive; audit before add).  
**Docs / site:** [openui.com](https://www.openui.com)

### 16.1 Why it belongs in MatterOps

MatterOps is full of **structured, confirmable objects**: draft matters, team maps, conflict flags, invoice drafts, receivables checklists, deadline cards, profitability tiles. If the AI only returns chat text, partners will bounce back to Excel. OpenUI lets the model stream **allowed Precentis components** so “Confirm & Open Matter”, “Approve invoice”, and “Move pending time” are one click inside the stream.

Flow OpenUI is built for:

```
Precentis MatterOps component library
        → system prompt (only those components)
        → LLM
        → OpenUI Lang stream (token-efficient vs JSON)
        → renderer
        → live UI the lawyer can act on
```

### 16.2 MatterOps surfaces to render with OpenUI

| Surface | Generated UI (examples) | Action |
| --- | --- | --- |
| AI / email / WhatsApp matter intake | Draft matter form, missing-field prompts, team chips, billing model picker | Confirm & Open |
| Existing client hit | Client card + previous matters table + “view previous work” CTA | Open matter / jump to memory |
| Conflict flag | Alert + related-matter list (surface only; no auto-clear) | Send to conflict team |
| Pending → matter convert | Hours summary + matter code + approve | Approve reallocation |
| Draft invoice | Line items, totals, tax, owner stage | Partner / finance approve |
| Receivables | Checklist of outstanding invoices with due / overdue | Mark paid / escalate |
| Partner dashboard ask | Tables / cards for unpaid clients, unbilled matters, hearings | Drill into matter |
| Payment reminder emails | Templated email body via `@openuidev/react-email` | Lawyer / finance approve send |

Hard rule: the model may only emit components we register. No free-form HTML. Confidential choices (matter open, invoice send, client email) stay **explicit human confirm**.

### 16.3 Packages to evaluate (React path)

| Package | Role for Precentis |
| --- | --- |
| `@openuidev/lang-core` | Framework-agnostic parse + prompt generation |
| `@openuidev/react-lang` | Define MatterOps library; render stream in React |
| `@openuidev/react-ui` / `react-headless` | Fast chat shell vs bring-our-own Precentis chrome |
| `@openuidev/react-email` | Payment reminder / escalation email generation |
| `@openuidev/langchain` | Only if / when agent graph streaming is needed |
| `@openuidev/cli` | Scaffold spike + prompt generation from library |

Prefer **our design system + OpenUI Lang library**, not a generic chat skin that fights Precentis brand.

### 16.4 Why OpenUI Lang vs raw JSON tool UIs

- Streaming-first — draft matter UI appears as tokens arrive (fits real-time MatterOps feel).  
- Token efficiency — benchmarks claim ~50–67% fewer tokens than JSON-style generative UI formats.  
- Controlled rendering — Zod-typed component contracts; lawyers only see firm-approved widgets.  
- Multi-surface — same library idea for in-app stream and email generation.

### 16.5 Implementation notes (when we build)

1. Define a **MatterOps OpenUI library**: `DraftMatterCard`, `ClientMatchBanner`, `ConflictFlag`, `TeamAllocator`, `BillingModelPicker`, `PendingTimeConvert`, `InvoiceDraft`, `ReceivablesChecklist`, `DeadlineAlert`, `MatterEconomicsTile`.  
2. Generate the system prompt from that library; never hand-write unbounded “you may output any UI”.  
3. Spike on **Confirm & Open Matter** only; measure latency, malformed stream rate, and lawyer confirm time vs static form.  
4. Keep institutional-memory Ask / Assistant on existing citation paths; OpenUI is for **ops objects and actions**, not for inventing legal answers without sources.  
5. Before merge: add chosen `@openuidev/*` packages to `docs/legal/DEPENDENCY_AUDIT.md` (MIT expected; re-verify).  
6. Optional: install OpenUI agent skill (`npx skills add thesysdev/skills --skill openui`) for scaffolding during the spike.

### 16.6 What OpenUI is not

- Not a replacement for Postgres matter / billing truth.  
- Not a conflict-check decision engine.  
- Not a reason to skip permissions — every generated action still hits our ACL APIs.  
- Not tied to any OpenUI “token/coin” claims; use the MIT open-source project only.
