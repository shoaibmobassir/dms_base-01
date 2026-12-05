"""Questions in other languages: the gate, the guards, and English left exactly as it was (plan 47). No model calls."""
from __future__ import annotations

import pytest

from app.db.connection import connect
from app.km import answer, language

HINDI = "Atlas की debt recovery action में दावे की रकम कितनी है?"
ENGLISH = "What is the claim amount in the Atlas debt recovery action?"


@pytest.mark.parametrize("text", [
    HINDI,
    "ما هو مبلغ المطالبة في قضية Atlas؟",
    "Atlas کے مقدمے میں دعوے کی رقم کتنی ہے؟",
    "Atlas debt recovery mein claim amount kitna hai?",
    "Falcon bridge financing ka consideration kya hai",
    "Quel est le montant de la demande dans le dossier Atlas ?",
])
def test_other_languages_reach_the_translator(text):
    assert language.may_need_translation(text)


@pytest.mark.parametrize("text", [
    ENGLISH,
    "who led the Series B for Société Générale?",
    "BEFORE THE CHANDIGARH STATE CONSUMER DISPUTES REDRESSAL COMMISSION, AT CHANDIGARH",
    "summarise matter MTR-2026-10000",
])
def test_english_never_calls_the_translator(text, monkeypatch):
    assert not language.may_need_translation(text)
    monkeypatch.setattr(language, "_model", lambda *a, **k: pytest.fail("no model for English"))
    assert language.understand(text) == language.Question(text, text)


def _reply(monkeypatch, **payload):
    monkeypatch.setattr(language, "_model", lambda *a, **k: dict(payload))


def test_a_question_is_put_into_english(monkeypatch):
    _reply(monkeypatch, language="hi", language_name="Hindi", english=ENGLISH)
    q = language.understand(HINDI)
    assert q.english == ENGLISH and q.asked == HINDI
    assert q.language == language.Language("hi", "Hindi") and not q.language.rtl


def test_a_changed_figure_keeps_the_question_as_typed(monkeypatch):
    asked = "वाद संख्या ६३ में क्या हुआ?"
    _reply(monkeypatch, language="hi", language_name="Hindi", english="What happened in case number 36?")
    q = language.understand(asked)
    assert q.english == asked and q.language is None and q.untranslated


def test_native_digits_count_as_the_same_figures(monkeypatch):
    _reply(monkeypatch, language="hi", language_name="Hindi", english="What happened in case number 63 of 2017?")
    assert language.understand("वाद संख्या ६३ / २०१७ में क्या हुआ?").language.code == "hi"


def test_arabizi_digits_are_letters_but_real_figures_count(monkeypatch):
    asked = "shu el mablagh bel qadiye taba3 Atlas sene 2017?"
    _reply(monkeypatch, language="ar-Latn", language_name="Arabizi", english="What is the amount in the Atlas case of 2017?")
    assert language.understand(asked).language.code == "ar-Latn"
    _reply(monkeypatch, language="ar-Latn", language_name="Arabizi", english="What is the amount in the Atlas case?")
    assert language.understand(asked).untranslated


def test_the_translator_gets_the_names_the_member_can_see(walls):
    wall = walls[0]
    with connect() as conn:
        assert wall.title in language.known_names(conn, wall.insider)
        assert wall.title not in language.known_names(conn, wall.outsider)


def test_a_reply_left_in_english_is_refused(monkeypatch):
    source = "The claim is 2887000 and it is stated in the signed version [1]."
    _reply(monkeypatch, answer=source)
    assert language.translate({"answer": source}, language.Language("hi-Latn", "Hinglish")) is None


def test_english_with_a_marker_word_stays_english(monkeypatch):
    _reply(monkeypatch, language="en", language_name="English", english="What did Kaun Mehta advise?")
    q = language.understand("What did Kaun Mehta advise?")
    assert q.language is None and q.english == q.asked


def test_a_model_failure_searches_the_words_as_typed(monkeypatch):
    def broken(*a, **k):
        raise TimeoutError

    monkeypatch.setattr(language, "_model", broken)
    q = language.understand(HINDI)
    assert q.english == HINDI and q.untranslated


@pytest.mark.parametrize("asked,said,expected", [
    ("Jade compliance audit response में नियामक कौन है?", "hi-Latn", "hi"),
    ("Jade ka regulator kaun hai?", "hi", "hi-Latn"),
    ("Jade کا ریگولیٹر کون ہے؟", "ar", "ur"),
    ("من هي الجهة التنظيمية لـ Jade؟", "ar", "ar"),
    ("Quel est le régulateur pour Jade ?", "fr", "fr"),
])
def test_the_script_follows_the_characters_typed(monkeypatch, asked, said, expected):
    _reply(monkeypatch, language=said, language_name="x", english="Who is the regulator for Jade?")
    assert language.understand(asked).language.code == expected


@pytest.mark.parametrize("code,rtl", [("ar", True), ("ur", True), ("fa", True), ("he", True), ("hi", False),
                                      ("ur-Latn", False), ("ar-Latn", False), ("hi-Latn", False)])
def test_direction(code, rtl):
    assert language.Language(code, code).rtl is rtl


SOURCE = "The claim is INR 28,87,000 [1], filed on 12.09.2026 (MTR-2026-10001)."


@pytest.mark.parametrize("translated,kept", [
    ("दावा INR 28,87,000 का है [1], जो 12.09.2026 को दायर हुआ (MTR-2026-10001).", True),
    ("दावा INR 2887000 का है [1], जो 12.09.2026 को दायर हुआ (MTR-2026-10001).", True),
    ("दावा INR २८,८७,००० का है [१], जो १२.०९.२०२६ को दायर हुआ (MTR-2026-10001).", True),
    ("दावा INR 28,87,000 का है, जो 12.09.2026 को दायर हुआ (MTR-2026-10001).", False),        # citation lost
    ("दावा INR 28,78,000 का है [1], जो 12.09.2026 को दायर हुआ (MTR-2026-10001).", False),    # figure changed
    ("दावा 28.87 लाख का है [1], जो 12.09.2026 को दायर हुआ (MTR-2026-10001).", False),       # figure converted
    ("दावा INR 28,87,000 का है [1], जो 12.09.2026 को दायर हुआ।", False),                      # record id lost
])
def test_translation_guard(translated, kept):
    assert language._faithful(SOURCE, translated) is kept


def _checked():
    return {"key_finding": "The claim is 2887000 [1].", "answer": "It is stated in the execution version [1].",
            "reason": None, "abstained": False, "span_citations": [{"ref": 1, "quote": "claim of 2887000"}],
            "latency_ms": {}}


def test_localise_keeps_english_beside_the_translation(monkeypatch):
    _reply(monkeypatch, key_finding="दावा 2887000 का है [1]।", answer="यह निष्पादन प्रति में लिखा है [1]।")
    asked = language.Question(HINDI, ENGLISH, language.Language("hi", "Hindi"))
    out = language.localise(_checked(), asked)
    assert out["answer"].startswith("यह") and out["language"]["translated"] is True
    assert out["english"]["answer"].startswith("It is stated") and out["english"]["question"] == ENGLISH
    assert out["span_citations"][0]["quote"] == "claim of 2887000"  # quotations are the document's words


def test_a_translation_that_fails_the_guard_is_not_shown(monkeypatch):
    _reply(monkeypatch, key_finding="दावा 9999 का है [1]।", answer="यह लिखा है।")
    asked = language.Question(HINDI, ENGLISH, language.Language("hi", "Hindi"))
    out = language.localise(_checked(), asked)
    assert out["answer"] == "It is stated in the execution version [1]."
    assert out["language"]["translated"] is False


def test_a_rejected_translation_is_told_what_it_lost(monkeypatch):
    seen = []

    def model(system, payload, **kwargs):
        seen.append(system)
        return {"answer": "یکم مئی کو [1]۔" if len(seen) == 1 else "1 مئی کو [1]۔"}

    monkeypatch.setattr(language, "_model", model)
    out = language.translate({"answer": "On 1 May [1]."}, language.Language("ur", "Urdu"))
    assert out == {"answer": "1 مئی کو [1]۔"}
    assert "write these as digits" in seen[1] and ": 1" in seen[1]


def test_ask_searches_in_english_and_answers_in_the_askers_language(seeded, monkeypatch):
    seen = {}

    def model(system, payload, **kwargs):
        if "question" in payload:
            return {"language": "hi", "language_name": "Hindi", "english": "Which matter is zqxjv about?"}
        return {k: "रिकॉर्ड में उत्तर नहीं मिला।" for k in payload}

    def writer(question, context, note):
        seen["question"] = question
        return '{"status": "not_found", "key_finding": "", "answer": ""}', "stub"

    monkeypatch.setattr(language, "_model", model)
    monkeypatch.setattr(answer, "_llm", writer)
    asked = "zqxjv किस मामले के बारे में है?"
    with connect() as conn:
        result = answer.ask_the_firm(conn, asked, "MEM-00001")
    assert result["query"] == asked
    assert result["abstained"] and result["language"]["code"] == "hi"
    if "question" in seen:  # the writer runs only when something was retrieved
        assert seen["question"] == "Which matter is zqxjv about?"
        assert result["answer"] == "रिकॉर्ड में उत्तर नहीं मिला।"
