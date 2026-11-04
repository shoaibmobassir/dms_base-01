"""One list of Assistant events (plan 38, phase 3): app/chat/events.py.

The suite runs with CHAT_EVENT_CONTRACT_STRICT on (conftest), so every chat test that streams an event also checks it
is declared. These tests check the rest: the event types written in the code, the generated TypeScript type, and the
strict refusal itself.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.chat import agent
from app.chat.events import EVENT_TYPES
from app.chat.models import SSEEventType

ROOT = Path(__file__).resolve().parents[1]
# Files that build Assistant events. JSON-schema and response-format "type" values are not events.
SOURCES = [*sorted((ROOT / "app" / "chat").rglob("*.py")), ROOT / "app" / "api" / "routers" / "chat_router.py"]
NOT_EVENTS = {"array", "boolean", "integer", "number", "object", "string", "null", "function", "json_object", "auto",
              "text", "matter", "client", "firm", "attachments", "workspace", "choice", "documents", "date"}


def _written_types() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in SOURCES:
        text = path.read_text()
        names = set(re.findall(r"sse_event\(\s*[\"']([a-z_]+)[\"']", text))
        names |= {n for n in re.findall(r"[{,]\s*[\"']type[\"']\s*:\s*[\"']([a-z_]+)[\"']", text) if n not in NOT_EVENTS}
        for name in names:
            found.setdefault(name, set()).add(str(path.relative_to(ROOT)))
    return found


def test_every_event_written_in_the_code_is_declared():
    undeclared = {name: where for name, where in _written_types().items() if name not in EVENT_TYPES}
    assert not undeclared, f"declare these in app/chat/events.py: {undeclared}"


def test_the_python_enum_is_the_declared_list():
    assert {e.value for e in SSEEventType} == set(EVENT_TYPES)
    assert SSEEventType.turn_plan == "turn_plan" and SSEEventType.inputs_answered == "inputs_answered"


def test_the_typescript_type_is_up_to_date():
    import importlib.util

    spec = importlib.util.spec_from_file_location("gen", ROOT / "scripts" / "gen_chat_event_types.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    current = (ROOT / "frontend" / "src" / "api" / "chatEvents.ts").read_text()
    assert current == gen.render(), "run: python scripts/gen_chat_event_types.py"


def test_an_undeclared_event_is_refused(monkeypatch):
    monkeypatch.setattr(agent.settings, "chat_event_contract_strict", True)
    with pytest.raises(ValueError, match="undeclared"):
        agent.sse_event("made_up_event", {})
    assert agent.sse_event("text_delta", {"text": "ok"}).startswith("data: ")

