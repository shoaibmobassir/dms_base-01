"""Every event the Assistant streams or saves with an answer: one list, one meaning each (plan 38, phase 3).

The Python enum (``app.chat.models.SSEEventType``) and the TypeScript type (``frontend/src/api/chatEvents.ts``,
written by ``scripts/gen_chat_event_types.py``) both come from this list. ``agent.sse_event`` refuses an event that
is not here when ``CHAT_EVENT_CONTRACT_STRICT`` is on (the test suite turns it on), so a new event cannot reach the
browser without being declared; ``tests/test_chat_event_contract.py`` also checks the code and the generated file.
"""
from __future__ import annotations

EVENT_TYPES: dict[str, str] = {
    # The turn
    "session_id": "First event: the conversation and the id of the answer being written.",
    "turn_plan": "What the turn is about (scope, mode, forum, deliverable), or a question about which matter.",
    "reasoning": "A plain status line shown while the answer is prepared.",
    "text_delta": "More answer text.",
    "text_final": "The whole answer after every statement was checked; replaces the streamed text.",
    "citation_data": "One checked citation of the answer.",
    "grounding": "How the answer's statements were checked against their sources.",
    "chat_title": "The conversation's new title.",
    "error": "The answer failed; a message for the lawyer.",
    "done": "End of the stream.",
    "stopped": "Saved only: the lawyer stopped the answer.",
    "working_set": "Saved only: the documents the turn worked on, carried into later turns.",
    # Search turns: Ask the Firm inside a conversation
    "search_turn": "Saved only, on a question: it was asked in Search mode.",
    "search_standalone": "The question being searched, rewritten from the conversation when it was a follow-up.",
    "search_evidence": "The records found, before the answer is written.",
    "search_progress": "Where a search answer has got to: writing, then checking.",
    "search_result": "The checked answer from the firm's records, with its sources; saved with the message.",
    # Steps
    "tool_started": "A step began (with a plain label).",
    "tool_finished": "A step ended, with whether it worked.",
    "doc_read": "A document was read.",
    "doc_find": "Words were looked for in a document.",
    "doc_created": "A new document was made (Word, Excel).",
    "ui": "A generated view shown inside the answer: live practice records or a layout (plan 48, OpenUI).",
    "search_results": "Firm records found by a search.",
    "firm_answer": "An answer from Ask the Firm used inside the turn.",
    "matter_resolution": "Which matter a description points to.",
    "matter_profile": "A matter's record was opened.",
    "people_results": "People found.",
    "precedents": "Earlier firm work found as precedent.",
    "authority_results": "Authorities found.",
    "authority_read": "An authority was read.",
    "authority_status": "Whether an authority is still in force or good law.",
    "citation_check": "Citations in a text were checked.",
    "web_search": "A web search was sent (the guarded query) and what it found.",
    "web_read": "A web page was read and saved as a snapshot.",
    "review_table": "A review table over several documents.",
    "edit_proposals": "Suggested changes to a document, to accept or reject.",
    "comments_added": "Comments added to a document.",
    # Questions to the lawyer
    "ask_inputs": "The answer needs details from the lawyer before it continues.",
    "inputs_answered": "The lawyer's answers; the same answer continues.",
    "playbook_used": "The playbook the lawyer chose for this message (title and version).",
    "skill_used": "The Assistant procedure selected for this turn (version and content digest).",
    "turn_timing": "Saved only: query, first answer and completion timings for this request.",
    "composer": "Saved only: how the one-call writer handled the turn (task type, problems its checks found, repair, calls).",
    "model_used": "The approved model that wrote the answer, and whether the lawyer chose it.",
    "open_document": "The document open in Word that this answer read (its live text, plan 38 phase 6.2).",
}


def is_declared(event_type: str) -> bool:
    return event_type in EVENT_TYPES
