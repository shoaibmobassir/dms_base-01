"""Change records keep both wordings of a rewritten section.

The current-version index cannot contain a phrase that was deleted. A change
record can, and a question about the text in force still reads the latest version.
"""
from __future__ import annotations

from app.retrieval.version_timeline import (
    ChangeRecord,
    VersionBlock,
    block_text,
    build_change_records,
    contains_window,
    distinctive_window,
    rank_texts,
    record_text,
    route,
    tokens,
    topic_phrase,
)

TITLE = "Share purchase agreement — carve-out sale.docx"


def _block(number: int, status: str, section: str, text: str, when: str) -> VersionBlock:
    return VersionBlock(
        version_number=number,
        version_status=status,
        recorded_at=when,
        section_id=section,
        text=text,
        text_hash=f"{number}:{section}:{text}",
    )


OLD = (
    "4.2 Indemnity cap. The Seller's aggregate liability under this clause "
    "shall not exceed twelve months of the purchase price actually received. "
    "The cap applies to all claims notified before the end of that period and "
    "does not limit liability for fraud or wilful misconduct."
)
NEW = (
    "4.2 Indemnity cap. The Seller's aggregate liability under this clause "
    "shall not exceed twenty four months of the purchase price actually received. "
    "The cap applies to all claims notified before the end of that period and "
    "does not limit liability for fraud or wilful misconduct."
)
OTHER = (
    "9.1 Governing law. This agreement is governed by the laws of England and Wales, "
    "and the courts of London have exclusive jurisdiction."
)


def _corpus() -> list[VersionBlock]:
    return [
        _block(1, "superseded", "4.2", OLD, "2026-03-01T09:00:00"),
        _block(1, "superseded", "9.1", OTHER, "2026-03-01T09:00:00"),
        _block(3, "executed", "4.2", NEW, "2026-06-15T16:40:00"),
        _block(3, "executed", "9.1", OTHER, "2026-06-15T16:40:00"),
    ]


def test_route_separates_history_from_the_text_in_force():
    assert route('What changed in section 4.2 between the first draft and the current version?') == "history"
    assert route("Why did we change the indemnity clause on MNA/DEL/0001/2019?") == "history"
    assert route('In the first draft of the agreement, what did section 4.2 say?') == "asof"
    assert route("What does section 4.2 say in the version in force now?") == "current"
    assert route("Who is on the matter team?") == "current"


def test_unchanged_section_is_not_a_change_record():
    records = build_change_records(_corpus())
    assert [r.section_id for r in records] == ["4.2"]
    assert records[0].earliest.version_status == "superseded"
    assert records[0].latest.version_status == "executed"
    assert "twelve months" in records[0].earliest.text
    assert "twenty four months" in records[0].latest.text


def test_history_record_holds_both_wordings_and_current_search_does_not():
    records = build_change_records(_corpus())
    record = records[0]
    old_window = distinctive_window(record.earliest.text, record.latest.text)
    new_window = distinctive_window(record.latest.text, record.earliest.text)
    assert old_window and "twelve" in old_window
    assert new_window and "twenty" in new_window

    current_blocks = [b for b in _corpus() if b.version_number == 3]
    current_ranked = rank_texts(
        f'What changed in section 4.2 of "{TITLE}" between the first draft and the current version?',
        [(b.text_hash, block_text(TITLE, b)) for b in current_blocks],
    )
    assert not any(contains_window(text, old_window) for text in current_ranked)

    ledger_ranked = rank_texts(
        f'What changed in section 4.2 of "{TITLE}" between the first draft and the current version?',
        [(record.section_id, record_text(TITLE, record))],
    )
    assert contains_window(ledger_ranked[0], old_window)
    assert contains_window(ledger_ranked[0], new_window)

    in_force = rank_texts(
        f'What does section 4.2 of "{TITLE}" say in the version in force now?',
        [(b.text_hash, block_text(TITLE, b)) for b in current_blocks],
    )
    assert contains_window(in_force[0], new_window)
    assert not contains_window(in_force[0], old_window)


def test_topic_phrase_is_shared_and_not_the_edited_words():
    phrase = topic_phrase(OLD, NEW)
    assert phrase
    assert "twelve" not in phrase and "twenty" not in phrase
    assert phrase in " ".join(tokens(OLD))


def test_record_text_names_the_version_and_the_time_it_was_stored():
    record = ChangeRecord(
        section_id="4.2",
        steps=build_change_records(_corpus())[0].steps,
    )
    text = record_text(TITLE, record)
    assert "version 1 superseded recorded 2026-03-01T09:00:00" in text
    assert "version 3 executed recorded 2026-06-15T16:40:00" in text


def test_renumbered_clause_outranks_the_new_clause_that_reused_its_number():
    moved = _block(2, "draft", "4.3", NEW.replace("4.2", "4.3"), "2026-04-01")
    reused = _block(2, "draft", "4.2", OTHER.replace("9.1", "4.2"), "2026-04-01")
    record, = build_change_records([_corpus()[0], reused, moved])
    assert [step.section_id for step in record.steps] == ["4.2", "4.3"]


def test_a_restored_clause_keeps_the_intermediate_wording():
    first = _corpus()[0]
    middle = _corpus()[2]
    restored = _block(4, "draft", "4.2", first.text, "2026-07-01")
    record, = build_change_records([first, middle, restored])
    assert [step.version_number for step in record.steps] == [1, 3, 4]
    assert record.earliest.text == record.latest.text
