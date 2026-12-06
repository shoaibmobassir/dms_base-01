# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Lawyers and staff in Indian law firms (litigation, arbitration, corporate). Confirmed roles in the product:

- **Partners** — lead matters, approve openings, conflicts and bills, chase money, need the firm's past work.
- **Associates and paralegals** — the daily users: draft, research the firm's own documents, record time, meet deadlines.
- **Finance** — prebills, invoices, payments, reminders.
- **Firm administrators** — people, access, walls, settings.

Inferred from research (owner asked us to decide from evidence, 2026-12-03): legal software is judged on how fast a
lawyer reaches *their* work and how little friction time capture adds. One home screen whose sections follow the
signed-in person's role (associate first: my matters, today's deadlines, time; partner and finance add decisions and
money) beats separate dashboards per role.

## Product Purpose

Precentis is the firm's institutional memory: every document, matter and argument the firm has produced, searchable
and answerable with citations (Ask the Firm), plus an assistant that drafts from that memory. MatterOps (open a matter,
codes, time, billing, payments, intake and conflicts) is the free front door that earns daily use; memory is the paid
product. Success: lawyers open Precentis first thing each day and stop keeping parallel spreadsheets.

## Positioning

Answers come from the firm's own past work, with exact citations, inside the same place the matter is run. The
operations data (matters, clients, time, bills) and the memory share one record, so the assistant can answer "what do
we know and what is owed" in one place.

## Operating Context

Desktop browser during the working day; phone for quick checks and time entry. Documents are Word/PDF. Matter codes
follow each firm's convention. Money in INR with 18% GST by default; Indian financial year from April. Client emails
and conflict clearance always need a person's approval; AI never decides.

## Capabilities and Constraints

- React 19 SPA (Vite, TanStack Query, React Router) served by FastAPI; PostgreSQL with row-level security per firm.
- Features switch on and off per firm (`/api/system` surface flags); the UI hides what a firm does not have.
- Live updates come from a domain-event stream; screens should refresh without reload.
- Generative answers in the assistant are rendered with OpenUI (`src/ops/openui`); record data shown in them comes
  from the server, the model writes framing only.
- Design system: Meta's Astryx (`@astryxdesign/core`, MIT), chosen by the owner 2026-12-03.
- AGPL clean-room: nothing may be copied from the Mike project.
- Open decision for the owner: success-fee billing for Indian litigation (Bar Council rule 20).

## Brand Commitments

Name: Precentis. Existing colour identity wine / ink; the owner allows changing the cream background to white.

## Evidence on Hand

Demo firms in the local database (Aster Rowe, Vinvere) with real-shaped matters, clients, documents, invoices. No
customer testimonials or metrics exist; never invent them.

## Product Principles

1. The lawyer's own work first: every screen answers "what do I do next" before showing totals.
2. Every number opens its records; nothing on screen is a dead end.
3. People decide; AI drafts, finds and explains, with its source visible.
4. One consistent vocabulary of components and words across the whole app.
5. Fast enough to use between calls: common actions within two clicks or one keyboard shortcut.

## Accessibility & Inclusion

WCAG 2.2 AA: keyboard reachable, visible focus, 4.5:1 text contrast, reduced-motion respected.
