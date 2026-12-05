# Assistant flow (plan 38, phase 3)

How one Assistant answer runs from question to finished text, beyond the turn plan (`docs/ASSISTANT_TURN_PLAN.md`).
Plan: `docs/plan/38_beyond_mike/04` §5 and §8.

## Clarifying questions continue the same answer

When the model needs details (the `ask_inputs` step), the turn pauses. Before it stops, `agent.pause_state` keeps
what the turn needs to go on, in `chat_messages.resume_state` (migration `20261104d`):

- the model's messages up to and including its question (calls asked for in the same round but not run get a
  "not run" reply, so every call has an answer);
- the documents in play under the same `doc-N` labels, and the text already read (`DocStore`), so nothing is read
  twice and citations to those documents can still be checked;
- the records gathered for grounding, the text written so far, the questions asked, and the turn's mode, matter
  and workspace.

Over 2 MB it is not kept, and the answers go as a new message as before. Messages report `resumable`.

`POST /api/chat/sessions/{id}/messages/{mid}/inputs` with `{"answers": {question_id: value}}`:

1. Checks the answers before anything else: only the questions asked, every one answered, a choice among the
   offered values, at most 4,000 characters, documents (a list of ids, from the firm picker or an upload) the member
   can open (404 for missing and walled alike). A refused submission leaves the question open.
2. Claims the saved state in one statement (`store.claim_resume_state`): it is cleared as it is read, so the same
   answers cannot continue the answer twice, and it is not available once a newer message exists (409; the UI then
   sends the answers as a new message).
3. Gives the answers back to the model as the reply to its question (`agent.resume_messages`), adds picked
   documents under new labels, and re-enters the loop (`run_chat_agent(resume=…)`), streaming into the same
   message: `session_id` (the same message id), `inputs_answered`, then the rest of the answer. The saved message
   keeps the events of both halves, and the answers are shown in place of the form.
4. Stop during the continuation saves what was written; another question pauses again.

UI: `AskInputsCard` (choice, text, documents by upload or "Choose from the firm"), `useAssistantTurns.continueAnswer`.

## One event contract

`app/chat/events.py` declares every event type streamed or saved with an answer, with its meaning. The Python enum
(`models.SSEEventType`) is built from it; `scripts/gen_chat_event_types.py` writes `frontend/src/api/chatEvents.ts`,
and `ChatEvent.type` in the frontend is that union, so the UI cannot listen for an event that does not exist.
`agent.sse_event` refuses an undeclared type when `CHAT_EVENT_CONTRACT_STRICT` is on (the test suite turns it on, so
every chat test checks it); `tests/test_chat_event_contract.py` checks the event types written in the code and that
the generated file is current.

## One turn engine for both surfaces

`frontend/src/components/chat/useAssistantTurns.ts` runs the turns of a conversation (ask, stream into the thread,
continue a paused answer, stop) for the Assistant page and the workbench's Assistant panel. Each surface keeps what
differs: how the conversation is created and found, its composer, and what happens after an answer (the page
refreshes its history; the workbench refreshes documents open in tabs). Both now show the turn plan step, the
"which matter?" card and continued answers. A single shared thread component (composer and message list) is the
next step.

## Slide decks

`create_presentation` (`app/chat/tools/presentation_tools.py`): the model writes an outline (section, bullets, two
columns, table, chart, quote; speaker notes and doc-N sources per slide); python-pptx lays it out at 16:9 with slide
numbers, a source line, a closing Sources slide and an optional agenda. Lists split evenly (one over the limit still
fits), tables repeat their header on continuation slides, a divider on the same topic as the next slide is folded
in, charts are native and editable, a chart without usable numbers is left out with a warning. The firm's template
is used when `PRESENTATION_TEMPLATE_PATH` is set or the template library has a `.pptx` titled "…template…". The
notes master is listed in the presentation part (python-pptx leaves it out; Keynote and Quick Look hang without it).
The turn plan's "presentation" deliverable points the model at the tool. Saved like other generated files (owner-only
download).

## Drafting from a template or precedent

`draft_from_template` (`app/chat/tools/template_tools.py`): finds the template (doc-N, DOC id, or the template
library by title, ACL'd), lists its blanks (`[Client Name]`, `{{date}}`, `<<party>>`, `[●]`, `____`; numbers such as
`[1]` are not blanks). Missing facts → `needs_facts` with each blank's context, nothing copied (the model asks, the
answer continues via `/inputs`). All facts → `copy_document` into the matter (lineage recorded, template untouched,
stored file shared) and one edit card per filled paragraph; accepted cards export into the Word file as tracked
changes. A precedent without blanks → `needs_instructions` with its text, then a copy adapted by `edit_document`.
