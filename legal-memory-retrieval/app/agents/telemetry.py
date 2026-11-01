"""Tracing spans for agents (plan 35 C7), named after the OpenTelemetry semantic conventions for generative AI and for
MCP — both still at "development" status, so names may move; see OTEL_SEMCONV_STABILITY_OPT_IN.

- MCP ``tools/call`` → span ``tools/call <tool>`` (kind SERVER) with ``mcp.method.name``, ``mcp.protocol.version``,
  ``jsonrpc.request.id``, ``gen_ai.operation.name = execute_tool``, ``gen_ai.tool.name``;
- the agent routes → ``precentis.agent <operation>``; decisions → ``precentis.approval <decision>``;
- every span names the agent (``gen_ai.agent.id``, ``gen_ai.agent.name``) when there is one.

Attributes carry identifiers only — never titles, quotes, payloads or queries. Exceptions are not recorded on spans
(their messages can carry content); a failure sets the span's status and ``error.type`` (our error code, or the
exception's class). Licence of the SDK recorded in docs/legal/IP_ORIGIN_RECORD.md (Apache-2.0).
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

from opentelemetry import trace
from opentelemetry.trace import SpanKind, Status, StatusCode

from app.agents import AgentError

TRACER = "precentis.agents"


def _agent_attributes() -> dict[str, Any]:
    from app.agents import runtime

    agent = runtime.current_agent()
    return {"gen_ai.agent.id": agent.agent_id, "gen_ai.agent.name": agent.name} if agent else {}


def fail(span, error_type: str) -> None:
    span.set_attribute("error.type", error_type)
    span.set_status(Status(StatusCode.ERROR))


@contextmanager
def span(name: str, attributes: dict[str, Any] | None = None, *, kind: SpanKind = SpanKind.INTERNAL) -> Iterator[Any]:
    tracer = trace.get_tracer(TRACER)
    attrs = {**_agent_attributes(), **{k: v for k, v in (attributes or {}).items() if v is not None}}
    with tracer.start_as_current_span(name, kind=kind, attributes=attrs, record_exception=False, set_status_on_exception=False) as current:
        try:
            yield current
        except AgentError as exc:
            fail(current, exc.code)
            raise
        except Exception as exc:
            detail = getattr(exc, "detail", None)        # an AgentError already turned into an HTTP error
            fail(current, detail["code"] if isinstance(detail, dict) and isinstance(detail.get("code"), str) else type(exc).__name__)
            raise


def tool_call(tool: str, version: str | None, request_id: Any):
    return span(f"tools/call {tool}", {"mcp.method.name": "tools/call", "mcp.protocol.version": version,
                                       "jsonrpc.request.id": None if request_id is None else str(request_id),
                                       "gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": tool}, kind=SpanKind.SERVER)
