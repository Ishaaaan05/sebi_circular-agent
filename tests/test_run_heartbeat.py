import json
import sys
import types
from datetime import date

import app.agent.run as run

MONDAY = (2026, 12, 14)
TUESDAY = (2026, 12, 15)


def fake_date(y, m, d):
    class FakeDate(date):
        @classmethod
        def today(cls):
            return date(y, m, d)
    return FakeDate


def setup(monkeypatch, tmp_path, today, argv):
    meta = tmp_path / "metadata.jsonl"
    meta.write_text(json.dumps({"id": "1", "title": "T", "date": "2026-12-03"}) + "\n", encoding="utf-8")
    monkeypatch.setattr(run, "META", meta)
    monkeypatch.setattr(run, "OUT", tmp_path / "digests")
    monkeypatch.setattr(run, "PENDING", tmp_path / "pending.json")
    monkeypatch.setattr(run, "date", fake_date(*today))
    monkeypatch.setattr("app.ingest.sebi.main", lambda limit, pages: None)            # nothing new on SEBI
    monkeypatch.setitem(sys.modules, "app.index.add_docs", types.SimpleNamespace(add_records=lambda r: 0))
    sent = []
    monkeypatch.setattr("app.notify.email.send_email", lambda subject, body, html=None: sent.append((subject, body)))
    monkeypatch.setattr(sys, "argv", ["run"] + argv)
    return sent


def test_monday_heartbeat_is_sent_when_nothing_is_new(monkeypatch, tmp_path):
    sent = setup(monkeypatch, tmp_path, MONDAY, ["--new", "--email", "--heartbeat"])
    run.main()
    assert len(sent) == 1
    assert "no new circulars" in sent[0][0]
    assert "2026-12-03" in sent[0][1]                 # newest indexed circular is mentioned


def test_no_heartbeat_on_other_days(monkeypatch, tmp_path):
    sent = setup(monkeypatch, tmp_path, TUESDAY, ["--new", "--email", "--heartbeat"])
    run.main()
    assert sent == []


def test_no_heartbeat_without_the_flag(monkeypatch, tmp_path):
    sent = setup(monkeypatch, tmp_path, MONDAY, ["--new", "--email"])
    run.main()
    assert sent == []