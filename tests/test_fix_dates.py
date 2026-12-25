import json
import types

import chromadb
import pytest

import app.ingest.fix_dates as fix
from app.ingest import sebi

BASE = "https://www.sebi.gov.in/legal/circulars"
GOOD = {"id": "1", "title": "Good\u200b", "date": "2026-12-03", "page_url": f"{BASE}/dec-2026/good_1.html"}
WRONG = {"id": "2", "title": "Dated May 15, 2024", "date": "2024-05-15", "page_url": f"{BASE}/mar-2025/wrong_2.html"}


@pytest.fixture
def env(monkeypatch, tmp_path):
    meta = tmp_path / "metadata.jsonl"
    meta.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in (GOOD, WRONG)), encoding="utf-8")
    monkeypatch.setattr(sebi, "META_FILE", meta)
    monkeypatch.setattr(sebi, "DELAY", 0)
    monkeypatch.setattr(fix, "CHROMA_DIR", tmp_path / "chroma")
    state = types.SimpleNamespace(html="<p>dated May 15, 2024</p><p>Mar 05, 2025</p>", fetched=[], meta=meta)

    def fake_get(url):
        state.fetched.append(url)
        return types.SimpleNamespace(text=state.html)
    monkeypatch.setattr(sebi, "get", fake_get)
    state.read = lambda: [json.loads(l) for l in meta.read_text(encoding="utf-8").splitlines()]
    return state


def test_only_wrong_records_are_fetched_and_fixed(env):
    assert fix.main() == {"2": "2025-03-05"}
    assert env.fetched == [WRONG["page_url"]]
    assert env.read() == [GOOD, {**WRONG, "date": "2025-03-05"}]      # order and other fields unchanged


def test_second_run_makes_no_requests(env):
    fix.main()
    env.fetched.clear()
    assert fix.main() == {}
    assert env.fetched == []


def test_dry_run_changes_nothing(env):
    fix.main(dry_run=True)
    assert env.fetched == []
    assert env.read() == [GOOD, WRONG]


def test_record_is_kept_when_page_has_no_matching_date(env):
    env.html = "<p>dated May 15, 2024</p>"
    assert fix.main() == {}
    assert env.read() == [GOOD, WRONG]


def test_chroma_chunks_get_the_new_date(env, tmp_path):
    col = chromadb.PersistentClient(path=str(tmp_path / "chroma")).create_collection("circulars")
    col.add(ids=["1_0", "2_0", "2_1"], documents=["a", "b", "c"], embeddings=[[1, 0], [0, 1], [1, 1]],
            metadatas=[{"circular_id": "1", "date": GOOD["date"], "page": 1},
                       {"circular_id": "2", "date": WRONG["date"], "page": 1},
                       {"circular_id": "2", "date": WRONG["date"], "page": 2}])
    fix.main()
    got = col.get(include=["metadatas", "documents"])
    rows = {i: (m["date"], m["page"], d) for i, m, d in zip(got["ids"], got["metadatas"], got["documents"])}
    assert rows == {"1_0": ("2026-12-03", 1, "a"), "2_0": ("2025-03-05", 1, "b"), "2_1": ("2025-03-05", 2, "c")}


def test_chroma_is_synced_when_metadata_is_already_right(env, tmp_path):
    # e.g. the corrected metadata.jsonl came with git pull, but the local index still has the old date
    fix.main()
    col = chromadb.PersistentClient(path=str(tmp_path / "chroma")).create_collection("circulars")
    col.add(ids=["2_0"], documents=["b"], embeddings=[[0, 1]],
            metadatas=[{"circular_id": "2", "date": WRONG["date"], "page": 1}])
    assert fix.main() == {}
    assert col.get()["metadatas"][0]["date"] == "2025-03-05"
