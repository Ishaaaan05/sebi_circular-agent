import json
import sys
import types

import pytest

import app.agent.run as run


@pytest.fixture
def job(monkeypatch, tmp_path):
    """Runs the daily job. SEBI lists circular 2 from the first run; `ok` decides if the LLM works."""
    meta = tmp_path / "metadata.jsonl"
    rec = {"title": "T", "date": "2026-12-03", "page_url": "u", "pdf_path": "p"}
    meta.write_text(json.dumps({"id": "1", **rec}) + "\n", encoding="utf-8")
    monkeypatch.setattr(run, "META", meta)
    monkeypatch.setattr(run, "OUT", tmp_path / "digests")
    monkeypatch.setattr(run, "PENDING", tmp_path / "pending.json")
    monkeypatch.setattr(run.time, "sleep", lambda s: None)

    def scrape(limit, pages):
        if len(run.read_meta()) == 1:
            with meta.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"id": "2", **rec}) + "\n")
    monkeypatch.setattr("app.ingest.sebi.main", scrape)
    monkeypatch.setitem(sys.modules, "app.index.add_docs", types.SimpleNamespace(add_records=len))
    j = types.SimpleNamespace(ok=True, read_fails=False, smtp_ok=True, sent=[], processed=[])

    def load(rec):
        if j.read_fails:
            raise ValueError("bad PDF")
        return "text"

    def invoke(state):
        j.processed.append(state["record"]["id"])
        ex = {"topic": "Other", "summary": "S"} if j.ok else None
        return {**state, "extraction": ex, "digest": "D"}

    def send(subject, body, html=None):
        if not j.smtp_ok:
            raise OSError("smtp down")
        j.sent.append(html)
    monkeypatch.setattr(run, "load_text", load)
    monkeypatch.setattr(run, "build_graph", lambda: types.SimpleNamespace(invoke=invoke))
    monkeypatch.setattr("app.notify.email.send_email", send)
    monkeypatch.setattr(sys, "argv", ["run", "--new", "--email"])
    return j


def test_failed_circular_is_retried_and_then_emailed(job):
    job.ok = False
    run.main()
    assert "Summary unavailable" in job.sent[0]
    run.main()                                        # fails again: no second "unavailable" email
    assert len(job.sent) == 1
    job.ok = True
    run.main()
    assert len(job.sent) == 2 and "What changed" in job.sent[1]
    run.main()                                        # done, not processed again
    assert job.processed == ["2", "2", "2"]
    assert run.read_pending() == {}


def test_gives_up_after_max_tries(job):
    job.ok = False
    for _ in range(run.MAX_TRIES + 2):
        run.main()
    assert len(job.processed) == run.MAX_TRIES
    assert len(job.sent) == 1


def test_circular_is_not_lost_when_the_email_fails(job):
    job.smtp_ok = False
    with pytest.raises(OSError):
        run.main()
    job.smtp_ok = True
    run.main()
    assert len(job.sent) == 1 and run.read_pending() == {}


def test_unreadable_pdf_does_not_crash_the_job(job):
    job.read_fails = True
    run.main()
    assert "Summary unavailable" in job.sent[0]
    assert run.read_pending() == {"2": 1}
