from app.index.answer import number_sources


def hit(cid, page):
    return {"circular_id": cid, "title": cid, "date": "2026-01-01", "page": page, "page_url": f"https://x/{cid}", "text": "t"}


HITS = [hit("A", 1), hit("B", 5), hit("C", 1), hit("B", 2)]


def test_numbers_in_the_answer_match_the_source_list():
    text, sources = number_sources("Eight years [2][4]. Ten years [3][2].", HITS)
    assert text == "Eight years [1]. Ten years [2][1]."
    assert [(s["n"], s["title"], s["pages"]) for s in sources] == [(1, "B", [2, 5]), (2, "C", [1])]


def test_comma_and_spaced_citations():
    assert number_sources("Yes [2, 4]. No [1] [3].", HITS)[0] == "Yes [1]. No [2][3]."


def test_citation_of_a_missing_source_is_removed():
    text, sources = number_sources("Yes [1]. Also this [9].", HITS)
    assert text == "Yes [1]. Also this."
    assert len(sources) == 1


def test_other_brackets_and_line_breaks_are_left_alone():
    raw = "- Regulation 5(a)(i) [1]\n- SEBI [2026] rules"
    assert number_sources(raw, HITS)[0] == raw


def test_no_citations_or_empty_answer():
    assert number_sources("I could not find this.", HITS) == ("I could not find this.", [])
    assert number_sources(None, HITS) == ("", [])
