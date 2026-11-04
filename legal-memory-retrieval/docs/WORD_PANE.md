# The Word pane (plan 38, phase 6)

A task pane in Microsoft Word that runs the Assistant beside the open document. It is part of the Assistant feature
(`FEATURE_ASSISTANT`); the MVP build has none of it.

## What the lawyer can do

1. **Ask** about the open document and the firm's records, in the same conversation component as the web app
   (`components/chat/AssistantThread.tsx`, narrow form). The live text goes with each question, unsaved edits
   included; citations of it select the words in Word, other citations open in Precentis.
2. **Get changes as tracked revisions.** Each suggested change goes in only where its words appear exactly once, and
   always as a tracked change. Missing or repeated words are refused with the reason. Accept and Reject in the pane act
   only on the revision that change made.
3. **Save to Precentis** as the next version of the document the file came from, or **file** an unfiled document in a
   matter. A copy older than the latest version is not saved silently: the pane says so and offers to save on top.

## How it fits together

| Piece | Where |
|---|---|
| Pane page (separate Vite entry) | `frontend/addin/word.html` → `src/addin/` (`WordApp`, `WordPane`, `WordEdits`, `wordHost`) |
| Sign-in dialog | `frontend/public/addin/word-signin.{html,js,css}` |
| Word access (Office.js) and the browser stand-in | `src/addin/wordHost.ts` (`officeHost`, `standInHost`) |
| Server routes | `app/api/routers/word_router.py` at `/api/word/*` |
| One-time tickets | `app/auth/handoff.py`, table `auth_handoff_tickets` |
| Which document a file is | custom properties `PrecentisDocumentId`, `PrecentisVersionId` (`app/documents/docx_identity.py`; written by `GET /api/documents/{id}/download?for_word=true` and by the pane after filing or saving) |
| Live text in a turn | `ChatMessageCreate.open_document` → `app/chat/open_document.py` |

**Sign-in.** The pane opens `/ui/addin/word-signin.html` in an Office dialog. That page carries the browser's session,
asks for a one-time ticket (five minutes, one use) and hands it to the pane, which spends it at
`/api/word/handoff/exchange` for a session of its own, sent as `Authorization: Bearer`. That session reaches
`/api/word`, `/api/chat`, `/api/playbooks` and `/api/ai/models` only; it cannot ask for tickets; signing out ends it.

**Live text instead of a client-tool round trip.** The pane sends the document's paragraphs with every question. The
server puts them in the turn's document store, so the Assistant's reading, outline, search and quote checking work on
them. Long documents go to the model as headings to read in parts. Nothing waits for the pane mid-answer, so several
API workers need nothing shared.

## Trying it

- **In a browser (no Word):** open `/ui/addin/word.html` on a dev server. Outside Word the pane draws a stand-in
  document beside itself; `?doc=DOC-…&ver=VER-…` makes it a copy of a DMS document. With sign-in off, the sign-in
  dialog acts as the persona chosen in the web app.
- **In Word:** `python scripts/word_manifest.py --base-url https://<server> --out word-pane.xml`, then sideload (see the
  script's help). Office loads add-ins over https only.

## Before a pilot (6.5): Word matrix

The Office.js paths (custom properties, search and select, tracked changes, accept/reject, `getFileAsync`, dialog)
were built from Microsoft's documentation and checked only through the stand-in. They need one pass in each of:

| Check | Word for Windows | Word for Mac | Word on the web |
|---|---|---|---|
| Sign in through the dialog; sign out | | | |
| Open a copy downloaded "for Word": banner shows document, matter, version; "newer saved" when it is | | | |
| Ask; citation of the open document selects the words | | | |
| Track one change, track all; repeated and missing words refused | | | |
| Accept / Reject touches only that change (another author's revision stays) | | | |
| Save to Precentis (new version; tracked changes and comments imported); stale copy offers "save on top" | | | |
| File an unfiled document in a matter; save again makes v2 | | | |

Requirement sets (checked against Microsoft's Word API reference on 2026-11-05): the pane runs on WordApi 1.3
(custom properties, `expandTo`, `getRange`; search, `insertText` and `getSelection` are 1.1). Placing a tracked change
needs 1.4 (`changeTrackingMode`): on older Word the pane refuses rather than risk an untracked edit. Accept/Reject
from the pane needs 1.6 (`getTrackedChanges`, `TrackedChange.type` "Added"/"Deleted"); older Word is told to use Review.
