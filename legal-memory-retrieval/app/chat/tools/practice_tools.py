"""The Assistant's practice tools and generated views (plan 48, OpenUI in the Assistant).

Two kinds of tool:

* ``practice_*`` read the firm's own operations data (receivables, unbilled time, matters, invoices, deadlines, the
  person's time, a client's billing) under the asking person's permissions, reusing the MatterOps assistant tools.
  Each result is ALSO rendered by the server into an OpenUI card (exact figures, no model involved) and sent to the
  page as a ``ui`` event; the model only frames it in words.
* ``present_view`` lets the model lay out any answer as a view (a table, a checklist, a timeline, side-by-side
  columns) in OpenUI Lang with the generic components. Buttons in it may only open in-app paths or ids that came from
  tool data in this turn; anything else is turned into plain text.
"""
from __future__ import annotations

import re
from typing import Any

from app.ops import assistant as ops_assistant

PREFIX = "practice_"

# Generic components the model may use in present_view (positional arguments, as OpenUI Lang).
VIEW_GUIDE = """Write OpenUI Lang: one statement per line, `name = Component(args...)`, then `root = Stack([...])` last. Arguments
are POSITIONAL in the order listed (never name=value), and a statement never spans several lines: define parts as
their own statements and reference them by name. Strings in double quotes; arrays in [ ]. Components:
- Stack(children)                       vertical stack; use as root
- Heading(text, level?)                 section heading
- Note(text, tone?)                     a short paragraph; tone: neutral|muted|success|warning|danger
- Bullets(items, ordered?)              a list of strings; ordered=true numbers them
- Checklist(items)                      items are CheckItem(...)
- CheckItem(text, done?, detail?)       one step or condition
- Timeline(events)                      events are TimelineEvent(...)
- TimelineEvent(date, title, detail?)   one dated event (date as written in the sources); list events oldest first,
                                        and for a past due date say in detail whether it was met, if the sources say
- Facts(pairs)                          label/value pairs, e.g. [["Forum","Delhi High Court"],["Stage","Pleadings"]]
- Columns(children)                     side by side (2 or 3 Stack children) for comparisons
- Table(columns, rows, caption?)        rows are arrays of strings in column order
- StatRow(stats) / Stat(label, value, hint?, tone?)  key figures (formatted strings only)
- ActionButton(label, op, target, primary?)  op: view_matter|view_client|view_invoice|open_link; target is an id from
  tool data in this conversation or an in-app path starting with "/" for open_link.
The page already shows the view's title: do not repeat it as a Heading.
Example:
h = Heading("Steps to file the reply")
c = Checklist([CheckItem("Draft reply", true), CheckItem("Partner review", false, "due 12 Dec")])
root = Stack([h, c])"""

PRESENT_VIEW = {
    "type": "function",
    "function": {
        "name": "present_view",
        "description": (
            "Show part of your answer as an interactive view in the page instead of prose: a comparison, a checklist "
            "of steps, a timeline of dates, key facts, or a table. Use it when structure reads better than paragraphs. "
            "Never use it to restate practice_* records: those already appear as a card. "
            "Every fact in the view must come from your sources this turn (cite them in your text as usual). "
            "Keep your written answer short and do not repeat what the view shows.\n" + VIEW_GUIDE
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "A short title for the view."},
                "program": {"type": "string", "description": "The view in OpenUI Lang, ending with root = Stack([...])."},
            },
            "required": ["program"],
        },
    },
}


def tool_specs() -> list[dict[str, Any]]:
    """The practice tools as chat tools (``practice_<name>``), from the MatterOps assistant's catalogue."""
    specs = []
    for name, (_, description, props) in ops_assistant.TOOLS.items():
        specs.append({
            "type": "function",
            "function": {
                "name": PREFIX + name,
                "description": (
                    f"Live firm records: {description} Runs with the user's own permissions. The page shows the records "
                    "as an interactive card automatically; in your text say only what stands out and what to do next, "
                    "without repeating every row or amount."
                ),
                "parameters": {"type": "object", "properties": props},
            },
        })
    return specs


def is_practice_tool(name: str) -> bool:
    return name.startswith(PREFIX) and name[len(PREFIX):] in ops_assistant.TOOLS


# Ids seen in this turn's practice data, per turn nonce (tools run on worker threads, so no context variables).
_KNOWN: dict[str, str] = {}


def known_for(nonce: str) -> str:
    return _KNOWN.get(nonce, "")


def _remember(nonce: str, data: dict[str, Any]) -> None:
    import json

    _KNOWN[nonce] = _KNOWN.get(nonce, "") + json.dumps(data, default=str)
    while len(_KNOWN) > 200:
        _KNOWN.pop(next(iter(_KNOWN)))


def run_practice_tool(name: str, arguments: dict[str, Any], conn: Any, member_id: str | None, nonce: str = "") -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run one practice tool; return the data for the model and a ``ui`` event with the server-rendered card."""
    tool = name[len(PREFIX):]
    data = ops_assistant.run_tool(conn, member_id, tool, arguments or {})
    if nonce:
        _remember(nonce, data)
    # The cards only: the page titles the card itself ("Outstanding receivables · live from the firm's records").
    from app.ops.openui import Program

    p = Program()
    blocks = ops_assistant._blocks(p, tool, data, conn, member_id)
    root = p.add("Stack", children=blocks or [p.add("Note", text="No records matched.", tone="muted")], _id="root")
    program = p.text(root)
    title = ops_assistant.TITLES.get(tool, "Records")
    if tool == "receivables" and (arguments or {}).get("overdue_days_min"):
        n = int(arguments["overdue_days_min"])
        title = f"Bills overdue {n} day{'' if n == 1 else 's'} or more"
    elif tool == "deadlines":
        title = f"Your dates: missed and next {data.get('days', 14)} days"
    event = {"type": "ui", "source": "records", "tool": tool, "title": title, "program": program}
    # The model sees the same rows (trimmed) so its framing matches the card.
    return data, [event]


_ACTION = re.compile(r'ActionButton\(\s*("(?:[^"\\]|\\.)*")\s*,\s*"([a-z_]+)"\s*,\s*"((?:[^"\\]|\\.)*)"[^)]*\)')
_ALLOWED_OPS = {"view_matter", "view_client", "view_invoice", "open_link"}
MAX_PROGRAM = 20_000


def clean_program(program: str, known: str) -> str:
    """Defuse buttons that point at ids not seen in this turn's tool data (or at non-app paths)."""
    def fix(m: re.Match) -> str:
        label, op, target = m.group(1), m.group(2), m.group(3)
        if op in _ALLOWED_OPS and ((op == "open_link" and target.startswith("/") and not target.startswith("//"))
                                   or (op != "open_link" and target and target in known)):
            return m.group(0)
        return f'Note({label}, "muted")'
    lines = [_positional(st) for st in _statements(program)]
    return "\n".join(_ACTION.sub(fix, ln) for ln in lines)[:MAX_PROGRAM]


def _arg_order() -> dict[str, list[str]]:
    from app.ops.openui import library  # component -> ordered prop names, from library.json

    return library()["args"]


def _split_top(args: str) -> list[str]:
    """Split a call's argument text on top-level commas (outside strings, brackets and parentheses)."""
    parts, depth, cur, in_str, esc = [], 0, [], False, False
    for ch in args:
        if in_str:
            cur.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
            continue
        cur.append(ch)
    if "".join(cur).strip():
        parts.append("".join(cur).strip())
    return parts


_CALL = re.compile(r"\b([A-Z][A-Za-z]*)\(")
_KW = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)$", re.S)


def _fix_calls(text: str) -> str:
    """Rewrite every Component(...) so keyword arguments land in their positional slot (recursively)."""
    order = _arg_order()
    out, i = [], 0
    while True:
        m = _CALL.search(text, i)
        if not m:
            out.append(text[i:])
            return "".join(out)
        # skip matches inside string literals
        if text[:m.start()].count('"') % 2:
            out.append(text[i:m.end()])
            i = m.end()
            continue
        name, j, depth, in_str, esc = m.group(1), m.end(), 1, False, False
        while j < len(text) and depth:
            ch = text[j]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            elif ch == '"':
                in_str = True
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            j += 1
        inner = text[m.end():j - 1] if depth == 0 else text[m.end():]
        parts = [_fix_calls(p) for p in _split_top(inner)]
        names = order.get(name)
        if names and any(_KW.match(p) and _KW.match(p).group(1) in names for p in parts):
            slots: list[str | None] = [None] * len(names)
            pos = 0
            for p in parts:
                kw = _KW.match(p)
                if kw and kw.group(1) in names:
                    slots[names.index(kw.group(1))] = kw.group(2).strip()
                else:
                    while pos < len(slots) and slots[pos] is not None:
                        pos += 1
                    if pos < len(slots):
                        slots[pos] = p
            while slots and slots[-1] is None:
                slots.pop()
            parts = [s if s is not None else "null" for s in slots]
        out.append(text[i:m.start()] + f"{name}(" + ", ".join(parts) + ")")
        i = j
    

def _statements(program: str) -> list[str]:
    """Join statements a model spread over several lines (a statement ends where its brackets close)."""
    stmts, cur, depth, in_str, esc = [], [], 0, False, False
    for ch in program:
        if in_str:
            cur.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "\n" and depth <= 0:
            if "".join(cur).strip():
                stmts.append("".join(cur).strip())
            cur = []
            continue
        cur.append(" " if ch == "\n" else ch)
    if "".join(cur).strip():
        stmts.append("".join(cur).strip())
    return stmts


def _positional(line: str) -> str:
    return _fix_calls(line)


def present_view(arguments: dict[str, Any], known: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if known:
        # Practice records were already shown this turn as a card: a second view would only restate them.
        return {"error": "The records are already on the page as a card. Do not lay them out again; answer in two or "
                         "three sentences: what needs action first and the next step."}, []
    program = str(arguments.get("program") or "").strip()
    if "root" not in program or "=" not in program:
        return {"error": "The view needs statements ending with root = Stack([...])."}, []
    program = clean_program(program, known)
    title = str(arguments.get("title") or "").strip()[:120]
    return {"status": "shown", "note": "The view is on the page; do not repeat it in your text."}, [
        {"type": "ui", "source": "assistant", "title": title, "program": program}
    ]
