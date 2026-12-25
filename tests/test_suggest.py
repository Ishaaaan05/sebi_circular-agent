import json

import pytest
from fastapi.testclient import TestClient

import app.api.main as main

TITLES = [
    ("1", "Rationalisation of periodicity of KYC review for FPIs", "2026-10-30"),
    ("2", "Intraday borrowing facility availed by mutual funds", "2026-07-10"),
    ("3", "Borrowing by Mutual Funds", "2026-03-13"),
    ("4", "Review of Framework related to exit offer in case of change in sponsor for REITs\u200b", "2026-12-03"),
]


@pytest.fixture
def client(tmp_path, monkeypatch):
    meta = tmp_path / "metadata.jsonl"
    meta.write_text("\n".join(json.dumps({"id": i, "title": t, "date": d}) for i, t, d in TITLES), encoding="utf-8")
    monkeypatch.setattr(main, "META", meta)
    main._meta.update(mtime=None, records=[], titles=[])
    return TestClient(main.app)


def sugg(client, q, **kw):
    return client.get("/suggest", params={"q": q, **kw}).json()["suggestions"]


def test_whole_word_match(client):
    out = sugg(client, "intraday")
    assert out == ["What are the SEBI guidelines on Intraday borrowing facility availed by mutual funds?"]


def test_partial_word_while_typing(client):
    assert len(sugg(client, "mutu")) == 2          # both mutual fund titles


def test_singular_matches_plural(client):
    out = sugg(client, "fpi")
    assert len(out) == 1 and "KYC review for FPIs" in out[0]


def test_more_matching_words_rank_higher(client):
    out = sugg(client, "mutual funds borrowing")
    assert "Borrowing by Mutual Funds" in out[0] or "Intraday borrowing" in out[0]
    assert len(out) == 2


def test_only_stopwords_returns_nothing(client):
    assert sugg(client, "what is the") == []


def test_empty_query_returns_newest_first(client):
    out = sugg(client, "")
    assert "exit offer" in out[0]                  # 2026-12-03 is the newest title


def test_zero_width_characters_removed(client):
    out = sugg(client, "REITs")
    assert out and "\u200b" not in out[0]


def test_limit_is_clamped(client):
    assert len(sugg(client, "", limit=100)) <= 8
    assert len(sugg(client, "", limit=0)) == 1


def test_missing_metadata_file_returns_empty(client, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "META", tmp_path / "does_not_exist.jsonl")
    assert sugg(client, "kyc") == []


def test_title_to_question():
    assert main._title_to_question("Borrowing by Mutual Funds") == "What are the SEBI guidelines on Borrowing by Mutual Funds?"
    assert main._title_to_question("How are things?") == "How are things?"