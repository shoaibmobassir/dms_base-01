"""Generated views in the Assistant (plan 48, OpenUI): the server cleans what the model writes before the page renders it."""
from app.chat.tools import practice_tools as pt


def test_keyword_arguments_land_in_their_positional_slot():
    out = pt.clean_program('x = Stat("Overdue", "₹5,90,000", tone="danger")\nroot = Stack([x])', "")
    # Stat(label, value, hint?, tone?): tone is the fourth argument, hint left empty.
    assert 'Stat("Overdue", "₹5,90,000", null, "danger")' in out


def test_first_argument_keyword_and_commas_inside_strings():
    out = pt.clean_program('n = Note(text="Chase it, then call", tone="warning")', "")
    assert out == 'n = Note("Chase it, then call", "warning")'


def test_statement_spread_over_lines_is_joined():
    prog = 'root = Stack([\n  Heading("A"),\n  Note("b")\n])'
    out = pt.clean_program(prog, "")
    assert len(out.splitlines()) == 1 and out.startswith("root = Stack([")


def test_buttons_only_for_known_ids_or_app_paths():
    prog = "\n".join([
        'a = ActionButton("Open bill", "view_invoice", "INV-1")',
        'b = ActionButton("Made up", "view_invoice", "INV-999")',
        'c = ActionButton("Billing", "open_link", "/billing")',
        'd = ActionButton("Elsewhere", "open_link", "https://evil.example")',
        'e = ActionButton("Approve", "approve_invoice", "INV-1")',
        "root = Stack([a, b, c, d, e])",
    ])
    out = pt.clean_program(prog, known='{"invoice_id": "INV-1"}')
    assert 'ActionButton("Open bill", "view_invoice", "INV-1")' in out
    assert 'ActionButton("Billing", "open_link", "/billing")' in out
    assert 'Note("Made up", "muted")' in out
    assert 'Note("Elsewhere", "muted")' in out
    assert 'Note("Approve", "muted")' in out      # actions that change records are never offered from a view


def test_present_view_needs_a_root_and_emits_a_ui_event():
    result, events = pt.present_view({"program": 'h = Heading("x")'}, "")
    assert "error" in result and events == []
    result, events = pt.present_view({"title": "Steps", "program": 'c = Checklist([CheckItem("Draft", true)])\nroot = Stack([c])'}, "")
    assert result["status"] == "shown"
    assert events[0]["type"] == "ui" and events[0]["source"] == "assistant" and events[0]["title"] == "Steps"


def test_practice_tool_names():
    assert pt.is_practice_tool("practice_receivables")
    assert not pt.is_practice_tool("practice_nothing")
    names = {s["function"]["name"] for s in pt.tool_specs()}
    assert {"practice_receivables", "practice_unbilled_work", "practice_deadlines"} <= names


def test_no_second_view_of_records_already_shown():
    result, events = pt.present_view({"program": 'c = Checklist([CheckItem("x")])\nroot = Stack([c])'}, known='{"invoice_id": "INV-1"}')
    assert "error" in result and events == []
