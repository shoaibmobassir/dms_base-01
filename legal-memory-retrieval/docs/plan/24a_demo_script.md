# 24a — Demo script: one matter, three people, twenty minutes

For the presenter. Companion to `24_demo_readiness.md` (why the flow is this one).

## Before the call (10 minutes)

1. Build the app and start the server **without** `--reload` (a reload mid-demo drops the page):
   ```
   cd legal-memory-retrieval/frontend && npm run build
   cd .. && AUTH_ENABLED=false HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 .venv/bin/python -m uvicorn app.api.main:app --port 8000
   ```
   Open `http://127.0.0.1:8000/ui/` — the built app, not the Vite dev server.
2. Make the demo data once (safe to run again): `python scripts/seed_demo_story.py --base http://127.0.0.1:8000`
3. Switch person from the name at the top right. You need **Helena Voss** (partner), **Arjun Nair** (associate) and **Clara Dufour** (administrator and Risk).
4. Open each page below once as Helena, so Home's "Recent" lists are warm.
5. Browser zoom 110–125% for a shared screen. Close other tabs.

## The script

### 1. Home — "your work, first" (Helena) · 1 min
- Recent documents and recent matters sit under the Ask box: the iManage-style "pick up where you left off".
- "Needs your attention": what is due, what waits on her. Point at the Updates badge.

### 2. Search — "one box" · 2 min
- `⌘K`, type `indemnity`, Enter → the results page.
- Tabs: Documents, **Email**, Matters, Clients, People, each with its count. The matching passage is highlighted.
- "Filter documents" carries the words to the Documents list, where `type:`, `status:`, `before:` narrow further. Type a document number (e.g. `3113`) in `⌘K` to jump straight to it.

### 3. The matter — Acme Technologies, Series B (00901-0001) · 3 min
- Header: client and matter numbers, the reference, status, Following.
- **Documents** tab: folder tree on the left, counts, crumbs. Every document has the number lawyers quote (`3113.2` = document 3113, version 2). The Share Purchase Agreement shows a **padlock: Priya has it checked out**.
- Click a folder; Back returns. "Download all as a zip" for a folder or the whole matter.

### 4. A document — Share Purchase Agreement · 3 min
- Identity bar: title, number, version, matter. Actions: Download, Check out / New version, Share.
- Details panel: profile (class, status, date, author), related documents, where it lives.
- History: every version with its note; compare two; mark one official; lock it.
- Say: "Priya has it out; nobody can save over her. When she checks in, she must leave a note."

### 5. Email on the matter · 2 min
- Email tab: the conversation with the seller's counsel (Kesar Legal), two messages, and Priya's internal note.
- Open the first message: the marked-up agreement was filed **beside it as its own document** (with its own number).
- Say how mail arrives: a filing address per matter, or drag `.eml` / `.msg` files in. Outlook add-in and mailbox sync come with the firm's Microsoft 365 tenant.

### 6. Sharing outside the firm · 1 min
- Disclosure Schedule → Share: a read-only link for the seller's counsel, 14 days, optional passcode. Matter → Access lists live links and withdraws them at once.

### 7. Ask the Firm · 2 min
- From the matter: "Ask about this matter". Ask: *What are the open items on the disclosure schedule?* Answers cite the passages they rely on; a second check confirms each sentence is supported.

### 8. The wall (switch to **Arjun Nair**) · 2 min
- Arjun leads the Northbridge fund matter. Search `acme`: the client is there, **the matter is not** — not in lists, not in search, not in Ask. Opening its address directly says "not found", not "forbidden", so its existence is not confirmed.

### 9. Risk and governance (switch to **Clara Dufour**) · 3 min
- Admin → Security → Ethical walls: the **opposing-team wall** "Acme / Northbridge — Series B", two sides, covers matters opened later and people who join later. Ending it takes two people.
- Admin → Governance → Audit: every action and refusal, with names; "Check the trail is intact" verifies the hash chain; download as a spreadsheet.
- Admin → Governance → Records: retention by matter type, legal holds, disposal proposed by one person and approved by another, with a certificate.

### 10. Intake (as Clara or Helena) · 1 min
- Matters → filter **Pending**: "Acme Technologies — ESOP pool expansion" is waiting for its conflict check. It accepts no documents and no email until the check clears and it is opened.

## Questions they will ask, and the straight answer

| Question | Answer |
|---|---|
| Does it work inside Outlook and Word? | Not yet. The Outlook and Office add-ins need the firm's Microsoft 365 tenant; that is the next build. Today: filing address, drag-and-drop `.eml`/`.msg`, check-out and versions in the browser. |
| Can several people edit at once? | Check-out is the model today (one editor, others read). Co-authoring through Microsoft 365 is on the list after the add-ins. |
| Can we bring our iManage / NetDocuments archive? | Yes: archive import maps folders to matters by number, keeps dates and hashes, and files nothing until you run it. Vendor ACLs and version chains are not imported yet. |
| Where is the data? | Hosting is in India (decision D17). Encryption keys held by the firm are not offered yet. |
| Does the AI see walled matters? | No. Access is applied in the database before search and before Ask ranks anything. |

## After the call

Nothing to undo: the demo data is ordinary data. To remove the trashed test copies for good, use Admin → Data → Trash.
