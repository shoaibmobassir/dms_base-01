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
