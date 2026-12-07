"""Restrict tool descriptions for a frozen, attached-document crossover."""
from __future__ import annotations


def focused_call(original):
    from app.observability.request_id import current_request_id

    readers = {"read_document", "fetch_documents", "find_in_document", "ask_inputs"}

    def call(messages, tools, model=None):
        if current_request_id().startswith("e2e400-focused-"):
            request = next((str(m["content"]).casefold() for m in reversed(messages) if m["role"] == "user"), "")
            names = readers | ({"generate_docx"} if "word" in request and "draft" in request else set())
            eligible = [tool for tool in tools if tool["function"]["name"] in names]
            tools = eligible or tools
        return original(messages, tools, model)

    return call
