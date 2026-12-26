import json

import chromadb
import pytest

import app.index.add_docs as add_docs
from app.ingest import add_master, sebi

BASE = "https://www.sebi.gov.in/legal/master-circulars/"
DT_2026 = BASE + "sep-2026/master-circular-for-debenture-trustees_104743.html"
DT_2025 = BASE + "aug-2025/master-circular-for-debenture-trustees-dts-_96073.html"
RA_2026 = BASE + "feb-2026/master-circular-for-research-analysts_99571.html"
REIT = BASE + "jul-2025/master-circular-for-real-estate-investment-trusts-reits-_95232.html"
INVIT = BASE + "jul-2025/master-circular-for-infrastructure-investment-trusts-invits-_95233.html"


def test_master_topic():
    assert sebi.master_topic(DT_2025) == "debenture-trustees-dts"
    assert sebi.master_topic(BASE + "may-2026/master-circular-on-surveillance-of-securities-market_1.html") \
        == "surveillance-of-securities-market"


def test_only_the_newest_of_each_topic_is_kept():
    assert sebi.latest_masters([DT_2026, RA_2026, DT_2025, REIT, INVIT]) == [DT_2026, RA_2026, REIT, INVIT]


def test_a_longer_word_is_not_the_same_topic():
    a, b = BASE + "x/master-circular-for-depositories_1.html", BASE + "x/master-circular-for-depositories2_2.html"
    assert sebi.latest_masters([a, b]) == [a, b]


def test_sections_do_not_mix():
    html = '<a href="/legal/circulars/dec-2026/a_1.html">A</a><a href="/legal/master-circulars/feb-2026/m_2.html">M</a>'
    assert sebi.extract_circular_links(html) == ["https://www.sebi.gov.in/legal/circulars/dec-2026/a_1.html"]
    assert sebi.extract_circular_links(html, sebi.MASTER_CIRCULARS) == [BASE + "feb-2026/m_2.html"]


class FakeModel:
    def __init__(self, name):
        pass

    def embed(self, texts):
        import numpy as np
        return [np.ones(4) for _ in texts]


@pytest.fixture
def index(monkeypatch, tmp_path):
    monkeypatch.setattr(add_docs, "CHROMA_DIR", str(tmp_path / "chroma"))
    monkeypatch.setattr(add_docs, "TextEmbedding", FakeModel)
    monkeypatch.setattr(add_docs, "extract_pages", lambda path: [(1, "word " * 30_000)])      # more than 2 batches
    return chromadb.PersistentClient(path=str(tmp_path / "chroma")).create_collection("circulars")


REC = {"id": "9", "regulator": "SEBI", "title": "Master Circular", "date": "2026-02-06", "page_url": "u", "pdf_path": "p"}


def test_long_circular_is_indexed_in_batches(index):
    n = add_docs.add_records([REC])
    assert n > 2 * add_docs.BATCH and index.count() == n
    assert sorted(int(i.split("_")[1]) for i in index.get(include=[])["ids"]) == list(range(n))


def test_interrupted_indexing_is_finished_on_the_next_run(index, monkeypatch):
    calls = []

    class Stops(FakeModel):
        def embed(self, texts):
            calls.append(1)
            if len(calls) == 2:
                raise KeyboardInterrupt
            return super().embed(texts)
    monkeypatch.setattr(add_docs, "TextEmbedding", Stops)
    with pytest.raises(KeyboardInterrupt):
        add_docs.add_records([REC])
    assert index.count() > 0 and add_docs.not_indexed([REC]) == [REC]
    monkeypatch.setattr(add_docs, "TextEmbedding", FakeModel)
    add_docs.add_records([REC])
    assert add_docs.not_indexed([REC]) == []


def test_add_master_indexes_only_master_circulars_that_are_missing(monkeypatch, tmp_path):
    meta = tmp_path / "metadata.jsonl"
    rows = [{"id": "1", "title": "Circular"}, {"id": "2", "title": "M", "type": "master"}, {"id": "3", "title": "M", "type": "master"}]
    meta.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    seen = {}
    monkeypatch.setattr(sebi, "META_FILE", meta)
    monkeypatch.setattr(sebi, "main", lambda limit, pages, master: seen.update(master=master))
    monkeypatch.setattr(add_master, "not_indexed", lambda records: [r for r in records if r["id"] != "2"])
    monkeypatch.setattr(add_master.status, "build", lambda: None)
    monkeypatch.setattr(add_master, "add_records", lambda records, verbose: seen.update(ids=[r["id"] for r in records]) or 1)
    add_master.main(30, 2)
    assert seen == {"master": True, "ids": ["3"]}
