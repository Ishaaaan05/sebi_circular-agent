import app.agent.graph as graph
from app.notify.email import build_html

REC = {"id": "1", "title": "T", "date": "2026-12-03", "page_url": "https://x/1", "pdf_path": "x.pdf"}


def pages(monkeypatch, *texts):
    monkeypatch.setattr(graph, "extract_pages", lambda path: list(enumerate(texts, 1)))


def test_deadline_in_the_middle_of_a_long_circular_is_kept(monkeypatch):
    # regression: only the first and last 3,500 characters were read
    pages(monkeypatch, "a" * 10_000, "Entities shall comply by June 30, 2027.", "b" * 10_000)
    text = graph.load_text(REC)
    assert "comply by June 30, 2027" in text
    out = graph.validate({"text": text, "extraction": {
        "topic": "Other", "summary": "S", "effective_date": None, "deadline": "June 30, 2027"}})
    assert out["extraction"]["deadline"] == "June 30, 2027"


def test_only_a_very_long_circular_is_cut_and_the_digest_says_so(monkeypatch):
    ex = {"topic": "Other", "summary": "S"}
    pages(monkeypatch, "a" * graph.MAX_CHARS)
    whole = {"record": REC, "text": graph.load_text(REC), "extraction": ex}
    pages(monkeypatch, "a" * (graph.MAX_CHARS + 1))
    cut = {"record": REC, "text": graph.load_text(REC), "extraction": ex}
    assert "not read" not in graph.render(whole)["digest"] + build_html([whole], "d")
    assert "not read" in graph.render(cut)["digest"]
    assert "not read" in build_html([cut], "d")
