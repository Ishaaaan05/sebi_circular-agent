import types

import chromadb
import pytest
from fastapi.testclient import TestClient

import app.api.main as main
import app.index.answer as answer_mod
import app.index.rerank as rerank
import app.index.search as search

client = TestClient(main.app)


@pytest.fixture
def index(monkeypatch, tmp_path):
    """A small real Chroma index: circular A has 12 chunks, B has 2."""
    real = chromadb.PersistentClient(path=str(tmp_path / "chroma"))
    col = real.create_collection("circulars")
    for cid, n in (("A", 12), ("B", 2)):
        col.add(ids=[f"{cid}_{i}" for i in range(n)], documents=[f"{cid} text {i}" for i in range(n)],
                embeddings=[[1, i] for i in range(n)],
                metadatas=[{"circular_id": cid, "title": cid, "date": "2026-12-03", "page": i + 1,
                            "page_url": f"https://x/{cid}"} for i in range(n)])
    monkeypatch.setattr(search.chromadb, "PersistentClient", lambda path: real)
    # fake reranker: a higher chunk number is a better match
    fake = types.SimpleNamespace(rerank=lambda q, docs: [int(d.split()[-1]) for d in docs])
    monkeypatch.setattr(rerank, "_enc", lambda: fake)


@pytest.fixture
def llm(monkeypatch):
    prompts = []

    def generate(model, contents):
        prompts.append(contents)
        return types.SimpleNamespace(text="Yes [1].")
    fake = types.SimpleNamespace(models=types.SimpleNamespace(generate_content=generate))
    monkeypatch.setattr(answer_mod, "_get_client", lambda: fake)
    return prompts


def test_chunks_come_in_document_order(index):
    assert [c["page"] for c in search.circular_chunks("A")] == list(range(1, 13))      # not 1, 11, 12, 2 ...


def test_only_that_circular_and_opening_chunk_kept(index):
    hits = rerank.search_circular("summarise this", "A", k=4)
    assert {h["circular_id"] for h in hits} == {"A"}
    assert [h["page"] for h in hits] == [1, 12, 11, 10]


def test_ask_with_circular_id_uses_only_its_text(index, llm):
    r = client.post("/ask", json={"question": "Q", "circular_id": "B"})
    assert r.status_code == 200
    assert [s["title"] for s in r.json()["sources"]] == ["B"]
    assert len(llm) == 1                                  # no extra query-rewrite call
    assert "B text 1" in llm[0] and "A text" not in llm[0]


def test_a_circular_of_normal_length_is_sent_completely(index, llm):
    # regression: with only 8 chunks the effective date near the end was left out
    client.post("/ask", json={"question": "Q?", "circular_id": "A"})
    assert all(f"A text {i}" in llm[0] for i in range(12))


def test_unknown_circular_gives_404_without_llm_call(index, llm):
    r = client.post("/ask", json={"question": "Q?", "circular_id": "nope"})
    assert r.status_code == 404
    assert "No searchable text" in r.json()["error"]
    assert llm == []


def test_without_circular_id_the_whole_index_is_searched(monkeypatch, llm):
    called = []

    def fake_search(q, k):
        called.append(q)
        return [{"circular_id": "A", "title": "A", "date": "2026-12-03", "page": 1, "page_url": "u", "text": "t"}]
    monkeypatch.setattr(answer_mod, "search_rerank", fake_search)
    assert client.post("/ask", json={"question": "Is this ok?"}).status_code == 200
    assert called == ["Is this ok?"]
