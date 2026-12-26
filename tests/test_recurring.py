from app.agent.graph import PROMPT, TOPICS, render, valid_recurring, validate
from app.notify.email import build_html

# wording and the glued footnote mark ("days1") are from the Common Advertisement Code circular, 18 Dec 2026
TEXT = ("5. The entities shall report all advertisements issued by them to their respective supervisory bodies "
        "within three working  days1 of the issuance of such advertisements. A report is due every quarter.")
REPORT = {"duty": "Report every advertisement to the supervisory body.", "when": "within three working days"}


def test_time_limit_found_in_the_text_is_kept():
    assert valid_recurring([REPORT], TEXT) == [
        {"duty": "Report every advertisement to the supervisory body", "when": "within three working days"}]


def test_footnote_mark_does_not_hide_a_longer_quote():
    quote = {**REPORT, "when": "within three working days of the issuance"}
    assert valid_recurring([quote], TEXT)[0]["when"] == "within three working days of the issuance"
    copied = {**REPORT, "when": "within three working days1 of the issuance"}               # Gemini copies the mark too
    assert valid_recurring([copied], TEXT)[0]["when"] == "within three working days of the issuance"


def test_repeating_time_limit_is_not_also_shown_as_the_deadline():
    # seen in the Electronic Gold Receipts circular, 16 Dec 2026
    text = "Vault Managers shall disclose complaints data latest by 7th of succeeding month. Comply by March 01, 2027."
    duty = {"duty": "Disclose complaints data", "when": "latest by 7th of succeeding month"}
    base = {"topic": "Other", "summary": "S", "recurring": [duty]}
    ex = validate({"text": text, "extraction": {**base, "deadline": "Latest by 7th of succeeding month"}})["extraction"]
    assert ex["deadline"] is None and len(ex["recurring"]) == 1
    ex = validate({"text": text, "extraction": {**base, "deadline": "by March 01, 2027"}})["extraction"]
    assert ex["deadline"] == "by March 01, 2027"


def test_invented_or_partial_time_limit_is_dropped():
    assert valid_recurring([{**REPORT, "when": "within five working days"}], TEXT) == []
    assert valid_recurring([{"duty": "D", "when": "three working day"}], TEXT) == []
    assert valid_recurring([{"duty": "D", "when": "supervisory bodies"}], TEXT) == []       # not a time limit


def test_bad_shapes_do_not_break_validation():
    for bad in (None, "daily", {"duty": "x"}, [None, "x", {"duty": "D"}, {"duty": 1, "when": 2}]):
        assert valid_recurring(bad, TEXT) == []
    ex = validate({"text": TEXT, "extraction": {"topic": "Other", "summary": "S"}})["extraction"]
    assert ex["recurring"] == []


def test_at_most_three():
    assert len(valid_recurring([REPORT] * 5, TEXT)) == 3


def test_shown_in_digest_and_email_only_when_present():
    rec = {"id": "1", "title": "T", "date": "2026-12-18", "page_url": "https://x/1"}
    ex = {"topic": "Other", "summary": "S", "recurring": [{"duty": "Report <ads>", "when": "within three working days"}]}
    st = {"record": rec, "extraction": ex}
    assert "- Report <ads>: within three working days" in render(st)["digest"]
    page = build_html([st], "d")
    assert "Repeating duties" in page and "Report &lt;ads&gt;" in page
    ex["recurring"] = []
    assert "Repeating" not in render(st)["digest"] + build_html([st], "d")


def test_prompt_still_formats():
    assert '{"duty":' in PROMPT.format(topics=TOPICS, title="T", text="x")
