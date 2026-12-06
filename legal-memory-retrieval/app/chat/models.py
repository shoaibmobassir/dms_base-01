"""
Chat models: Pydantic schemas for chat sessions, messages, and events.
Clean-room independent implementation for FirmOS legal assistant chatbot.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.chat.events import EVENT_TYPES


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class MessageRole(str, Enum):
    user = "user"
    assistant = "assistant"
    system = "system"


class SessionStatus(str, Enum):
    active = "active"
    archived = "archived"


# ---------------------------------------------------------------------------
# Chat session
# ---------------------------------------------------------------------------

class ChatSessionCreate(BaseModel):
    title: Optional[str] = None
    matter_id: Optional[str] = None
    model: Optional[str] = None
    member_id: Optional[str] = None
    # The workbench's Assistant: the workspace (matter / project / library) the conversation belongs to.
    workspace_kind: Optional[str] = Field(default=None, pattern="^(matter|project|library)$")
    workspace_id: Optional[str] = None


class ChatSession(BaseModel):
    id: str
    title: Optional[str] = None
    matter_id: Optional[str] = None
    workspace_kind: Optional[str] = None
    workspace_id: Optional[str] = None
    model: Optional[str] = None
    member_id: Optional[str] = None
    pinned: bool = False
    # Choices the lawyer made on the composer chips; they stay until changed back to Auto (plan 38).
    plan_choices: dict[str, Any] = Field(default_factory=dict)
    # Listing only: the matter's code and the opening question (for history rows and search).
    matter_code: Optional[str] = None
    first_question: Optional[str] = None
    status: SessionStatus = SessionStatus.active
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ChatSessionPatch(BaseModel):
    title: Optional[str] = None
    model: Optional[str] = None
    status: Optional[SessionStatus] = None
    pinned: Optional[bool] = None
    # A matter id limits the conversation's search to that matter; "" clears it.
    matter_id: Optional[str] = None


# ---------------------------------------------------------------------------
# Chat messages
# ---------------------------------------------------------------------------

class PageReference(BaseModel):
    """The page (or part) of a document the lawyer dragged into the Assistant, addressed as the viewer shows it."""
    unit: str = Field(default="page", pattern="^(page|part)$")
    number: int = Field(ge=1, le=100000)
    version_id: Optional[str] = None
    part_size: int = Field(default=5, ge=1, le=50)
    # The page as rendered in the viewer's Pages mode (a Word file laid out as pages), not the stored text's page.
    rendered: bool = False


class FileAttachment(BaseModel):
    """A document attached to a user message, optionally pointing at one page of it."""
    filename: str
    document_id: Optional[str] = None
    content_type: Optional[str] = None
    reference: Optional[PageReference] = None


class WorkMode(str, Enum):
    """How the next answer should be shaped. Worked out from the question (app/chat/turn_plan.py) unless the
    lawyer chooses one."""

    reason = "reason"
    research = "research"
    review = "review"
    cite = "cite"


class PlanScopeChoice(BaseModel):
    kind: str = Field(pattern="^(matter|client|firm|attachments|auto)$")
    value: Optional[str] = None


class PlanChoices(BaseModel):
    """Chips the lawyer changed with this message. Each one given replaces the conversation's earlier choice;
    "auto" hands that decision back to the Assistant. Omitted ones keep their earlier value."""
    scope: Optional[PlanScopeChoice] = None
    mode: Optional[str] = Field(default=None, pattern="^(cite|reason|research|review|auto)$")
    forum: Optional[str] = Field(default=None, pattern="^(international|india|us|none|auto)$")
    # Web search for this conversation: "on" (still only if the firm allows it), "off", or "auto".
    web: Optional[str] = Field(default=None, pattern="^(on|off|auto)$")


class PlaybookChoice(BaseModel):
    playbook_id: str = Field(max_length=60)
    version: Optional[int] = Field(default=None, ge=1)


class OpenParagraph(BaseModel):
    text: str = Field(max_length=20_000)
    heading: Optional[int] = Field(default=None, ge=0, le=9)
    list: bool = False


class OpenDocument(BaseModel):
    """The document open in the Word pane: its live text, sent with each question (plan 38, phase 6.2)."""
    title: str = Field(default="", max_length=300)
    document_id: Optional[str] = Field(default=None, max_length=64)
    version_id: Optional[str] = Field(default=None, max_length=64)
    paragraphs: list[OpenParagraph] = Field(default_factory=list, max_length=20_000)
    selection: Optional[str] = Field(default=None, max_length=20_000)


class ChatMessageCreate(BaseModel):
    content: str
    role: MessageRole = MessageRole.user
    files: Optional[list[FileAttachment]] = None
    # This turn only (older clients send it every turn). The composer chips use ``plan``, which stays.
    mode: Optional[WorkMode] = None
    plan: Optional[PlanChoices] = None
    # A playbook the lawyer chose with "/" or a quick action: the server reads it; its text never comes from the browser.
    playbook: Optional[PlaybookChoice] = None
    # Plan 40 S6: let the Assistant choose a playbook when none was chosen (the lawyer can turn this off).
    auto_playbook: bool = True
    # The Word pane's open document (live text), for this turn only.
    open_document: Optional[OpenDocument] = None



class SearchTurnCreate(BaseModel):
    """A question asked in Search mode: answered by Ask the Firm from the records, with the conversation's memory."""
    content: str = Field(min_length=1, max_length=2000)
    # Only the scope chip applies to a search; it is kept for the conversation like the Assistant's chips.
    plan: Optional[PlanChoices] = None


class ChatMessage(BaseModel):
    id: str
    session_id: str
    role: MessageRole
    content: str
    files: Optional[list[FileAttachment]] = None
    events: Optional[list[dict[str, Any]]] = None
    citations: Optional[list[dict[str, Any]]] = None
    model: Optional[str] = None
    # The answer paused for the lawyer's answers and can continue where it stopped (plan 38).
    resumable: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class InputAnswers(BaseModel):
    """The lawyer's answers to a paused answer's questions, by question id. A documents question takes a list of
    document ids (picked from the firm or just uploaded)."""
    answers: dict[str, Any]


# ---------------------------------------------------------------------------
# SSE event types streamed to the client
# ---------------------------------------------------------------------------

# Every event type, declared once in app/chat/events.py.
SSEEventType = Enum("SSEEventType", {name: name for name in EVENT_TYPES}, type=str)


# ---------------------------------------------------------------------------
# Source document model (structured citation reference)
# ---------------------------------------------------------------------------

class SourceDocumentAction(BaseModel):
    type: str  # "download" | "link"
    url: str
    label: str
    title: Optional[str] = None


class SourceDocumentQuote(BaseModel):
    quote: str
    verification: Optional[dict[str, Any]] = None
    target: dict[str, Any] = Field(default_factory=dict)  # {page, sheet, cell}


class SourceDocument(BaseModel):
    document_id: str
    title: str
    type: str  # "pdf" | "docx" | "spreadsheet" | "case" | "legislation"
    metadata: list[dict[str, str]] = Field(default_factory=list)
    actions: list[SourceDocumentAction] = Field(default_factory=list)
    quotes: list[SourceDocumentQuote] = Field(default_factory=list)
    version_id: Optional[str] = None
    version_number: Optional[int] = None
