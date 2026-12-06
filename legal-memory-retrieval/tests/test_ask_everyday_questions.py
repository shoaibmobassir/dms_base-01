"""Questions people actually type into Ask the Firm (6 Dec 2026 probe): file names pasted with a request,
document ids, greetings, counts, "list all the documents", and answers that must not start mid-sentence."""
from __future__ import annotations

import pytest

from app.db.connection import session_options
from app.documents.exact_search import _OPEN_REQUEST, lookup_only, split_named_file
from app.km import answer


@pytest.mark.parametrize(
    ("question", "title", "rest", "only_lookup"),
    [
        ("Investment committee minutes — first meeting.docx\ncan you find thi s",
         "Investment committee minutes — first meeting.docx", "can you find thi s", True),
        ("Investor commitments register — side letter programme.xlsx\nexplain the details of this sheet",
         "Investor commitments register — side letter programme.xlsx", "explain the details of this sheet", False),
        ("Investor commitments register — side letter programme.xlsx", "Investor commitments register — side letter programme.xlsx",
         "", True),
        ("summarise DOC-DAC1A09BF7", "DOC-DAC1A09BF7", "summarise", False),
        ("doc-dac1a09bf7", "DOC-DAC1A09BF7", "", True),
        ("find the document called Lease.docx", "Lease.docx", "", True),
    ],
)
def test_a_question_that_names_its_file(question, title, rest, only_lookup):
    named, wanted = split_named_file(question)
    assert named == title
    assert wanted == rest
    assert lookup_only(wanted) is only_lookup


@pytest.mark.parametrize("question", ["who led the Fjordwind inquiry?", "what does the lease say about rent", ""])
def test_a_question_without_a_file_is_left_to_the_search(question):
    assert split_named_file(question)[0] is None


@pytest.mark.parametrize("text", ["can you find this", "please open it", "find", "could you locate the file for me?",
                                  "show me this document"])
def test_lookup_words_ask_nothing_of_the_file(text):
    assert lookup_only(text)


@pytest.mark.parametrize("text", ["explain the details of this sheet", "which investor has the largest commitment?",
                                  "summarise"])
def test_a_real_request_is_not_a_lookup(text):
    assert not lookup_only(text)


def test_an_open_request_keeps_the_description():
    assert _OPEN_REQUEST.match("can you open the side letter register excel").group("rest") == "the side letter register excel"
    assert _OPEN_REQUEST.match("what does the lease say") is None


@pytest.mark.parametrize("text", ["hi", "Hello!", "thanks!", "thank you so much", "good morning", "ok thanks"])
def test_small_talk_is_not_searched(text):
    assert answer._SMALL_TALK.fullmatch(text)


@pytest.mark.parametrize("text", ["hi, who leads Fjordwind?", "thanks for the Quartz memo, what is next?", "history"])
def test_a_question_after_a_greeting_is_searched(text):
    assert not answer._SMALL_TALK.fullmatch(text)


@pytest.mark.parametrize(
    ("text", "status"),
    [("how many matters do we have open?", "open"), ("number of active matters", "active"),
     ("how many closed cases", "closed"), ("total matters", None)],
)
def test_matter_counts_are_recognised(text, status):
    found = answer._MATTER_COUNT.search(text)
    assert found
    assert (found.group("status") or found.group("status2")) == status


def test_document_counts_are_not_matter_counts():
    assert not answer._MATTER_COUNT.search("how many documents are on Quartz?")


@pytest.mark.parametrize("text", ["list all documents on the side letter programme matter",
                                  "build a table of all the docs related to quartz",
                                  "what are the files on Fjordwind?"])
def test_document_lists_are_recognised(text):
    assert answer._LISTS_DOCUMENTS.search(text) and not answer._ASKS_CONTENT.search(text)


def test_a_question_about_what_documents_say_is_not_a_list():
    text = "what do all the documents say about the break clause?"
    assert answer._ASKS_CONTENT.search(text)


def test_an_abbreviation_does_not_end_the_first_sentence():
    key = ("The SEC inquiry (File No. HO-2026-0042) relates to revenue recognition practices of Quartz Chip "
           "Distribution Inc. and is addressed in the Funding Agreement [1].")
    body = ("The SEC inquiry (File No. HO-2026-0042) concerns the revenue recognition practices of Quartz Chip "
            "Distribution Inc., the JV entity [1]. The Funding Agreement requires cooperation [3].")
    assert answer._dedupe_key_finding(key, body) == (key, body)


def test_a_repeated_first_sentence_is_still_dropped():
    key = "Anya Shah leads the Fjordwind inquiry [1]."
    body = "Anya Shah leads the Fjordwind inquiry [1]. Two associates support her [2]."
    assert answer._dedupe_key_finding(key, body) == (key, "Two associates support her [2].")


@pytest.mark.parametrize(
    ("text", "first"),
    [("Quartz Chip Inc. is the client. It is German.", "Quartz Chip Inc. is the client."),
     ("See s. 4 of the Act. Then file.", "See s. 4 of the Act."),
     ("The order (para. 12. above) stands. Costs follow.", "The order (para. 12. above) stands."),
     ("No full stop here", "No full stop here")],
)
def test_first_sentence(text, first):
    assert answer._first_sentence(text)[0] == first


def test_a_role_in_the_login_url_is_kept_with_the_time_zone():
    url = "postgresql://owner@localhost:55432/db?options=-c%20role%3Dprecentis_app"
    options = session_options(url)
    assert "-c role=precentis_app" in options
    assert "-c timezone=" in options
    assert session_options("postgresql://app@localhost/db").startswith("-c timezone=")
