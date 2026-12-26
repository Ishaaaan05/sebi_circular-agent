import json

import pytest

import app.index.answer as answer_mod
import app.index.rerank as rerank
import app.index.status as status

OLD = "SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/97"


def circ(number, day):
    return f"CIRCULAR {number} {day} To, All Research Analysts Subject: Something"


def rec(cid, day, title="T", **extra):
    return {"id": cid, "title": title, "date": day, "page_url": f"https://x/{cid}", **extra}


def test_own_number_is_the_one_before_the_date():
    assert status.own_number(circ(OLD, "June 11, 2025")) == OLD
    assert status.own_number(circ("HO/38/12/11(1)2026-MIRSD-POD/I/4360/2026", "26-02-2026")) \
        == "HO/38/12/11(1)2026-MIRSD-POD/I/4360/2026"
    # circular 97551 has no number at the top: a number mentioned later must not be taken
    assert status.own_number(f"CIRCULAR October 30, 2025 To, All. In terms of {OLD} dated June 11, 2025") is None


def test_number_is_found_when_the_pdf_breaks_it_but_not_inside_a_longer_one():
    p = status.number_pattern(OLD)
    assert p.search("SEBI/HO/MIRSD/ MIRSD- PoD/P/CIR/2 025/97 11-Jun-25")
    assert not p.search("SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/971")


# layout as in the Research Analysts master circular: footnotes in the body, list at the end
def master_pages(listed):
    return [(1, "MASTER CIRCULAR HO/38/12/11(1)2026-MIRSD-POD/I/4360/2026 February 06, 2026 To, All Research Analysts "
                "circulars listed out in the Appendix shall stand rescinded to the extent they relate to Research Analysts"),
            (2, "Contents. Appendix: List of circulars"), (3, "Fees"),
            (4, "Footnotes: SEBI/HO/X/P/CIR/2025/11, SEBI/HO/X/P/CIR/2025/12, SEBI/HO/X/P/CIR/2025/13"),
            (5, "Forms"),
            (6, "APPENDIX: LIST OF CIRCULARS / NOTIFICATIONS Sr. No. Circular No. Date Subject 1 CIR/ISD/1/2011 2 CIR/ISD/2/2011"),
            (7, f"3 {listed} 11-Jun-25 Something")]


MASTER = rec("M", "2026-02-06", "Master Circular for Research Analysts", type="master")


def test_only_listed_circulars_are_covered():
    records = [MASTER, rec("listed", "2025-06-11"), rec("footnote", "2025-02-01")]
    pages = {"M": master_pages(OLD), "listed": [(1, circ(OLD, "June 11, 2025"))],
             "footnote": [(1, circ("SEBI/HO/X/P/CIR/2025/11", "February 01, 2025"))]}
    assert status.find_links(records, pages) == {"covered": {"listed": ["M"]}, "later": {}}


def test_list_with_a_number_cut_short():
    # list of the Merchant Bankers master circular: ".../I/1796/20 dated January 02, 2026"
    number = "HO/49/11/11(106)2025-CFD-RAC-DIL3/I/1796/2026"
    listed = "26. SEBI Circular No. HO/49/11/11(106)2025-CFD-RAC- DIL3/I/1796/20 dated January 02, 2026 Specification"
    assert status.listed_with_short_year(number, "2026-01-02", listed)
    assert not status.listed_with_short_year(number, "2026-01-03", listed)
    assert not status.listed_with_short_year(number.replace("1796", "1797"), "2026-01-02", listed)


def test_newer_circular_that_refers_to_a_master_circular():
    ia = rec("IA", "2026-02-06", "Master Circular for Investment Advisers", type="master")
    records = [MASTER, ia, rec("ra_only", "2026-10-23"), rec("other", "2026-10-24")]
    pages = {"M": master_pages(OLD), "IA": [(1, "MASTER CIRCULAR HO/38/12/11(2)2026-MIRSD-POD/I/4300/2026 February 06, 2026")],
             "ra_only": [(1, "CIRCULAR HO/1/2/3(4)2026-X/I/1/2026 October 23, 2026 The SEBI Master Circular for Research "
                             "Analysts dated February 6, 20261 provides")],
             "other": [(1, "CIRCULAR HO/1/2/3(5)2026-X/I/2/2026 October 24, 2026 Master Circular for Research Analysts "
                           "dated June 27, 2025")]}
    assert status.find_links(records, pages)["later"] == {"M": ["ra_only"]}        # not the one issued the same day


@pytest.fixture
def linked(monkeypatch, tmp_path):
    meta, st = tmp_path / "metadata.jsonl", tmp_path / "status.json"
    rows = [MASTER, rec("old", "2025-06-11", "Old"), rec("new", "2026-10-23", "New"), rec("new2", "2026-11-01", "New 2")]
    meta.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    st.write_text(json.dumps({"covered": {"old": ["M"]}, "later": {"M": ["new", "new2"]}}), encoding="utf-8")
    monkeypatch.setattr(status, "META_FILE", meta)
    monkeypatch.setattr(status, "STATUS_FILE", st)


def hit(cid, page=1):
    return {"circular_id": cid, "title": cid, "date": "2026-01-01", "page": page, "page_url": f"https://x/{cid}", "text": "t"}


def test_sources_carry_the_notes(linked):
    _, sources = answer_mod.number_sources("A [1]. B [2].", [hit("old"), hit("M"), hit("new")])
    old, master = sources
    assert [m["id"] for m in old["covered_by"]] == ["M"] and old["newer"] == []
    assert [c["id"] for c in master["newer"]] == ["new"]           # new2 was not found for this question
    _, sources = answer_mod.number_sources("B [2][3].", [hit("old"), hit("M"), hit("new")])
    assert sources[0]["newer"] == []                               # the newer circular is already cited


def test_the_llm_is_told_too(linked):
    text = answer_mod.build_sources([hit("old"), hit("M"), hit("new")])
    assert "Note: now included in Master Circular for Research Analysts (2026-02-06)" in text
    assert "Note: a newer circular refers to this one: New (2026-10-23)" in text


def test_no_status_file_means_no_notes(monkeypatch, tmp_path):
    monkeypatch.setattr(status, "STATUS_FILE", tmp_path / "none.json")
    assert status.notes(["old"]) == {}


def ids(hits):
    return "".join(h["circular_id"] for h in hits)


def test_master_circulars_fill_at_most_half_of_every_top_n():
    hits = [{"circular_id": c} for c in "MMMMMMabcd"]
    out = ids(rerank._balance(hits, {"M"}))
    assert out == "MaMbMcMdMM"
    assert sorted(out) == sorted("MMMMMMabcd")
    assert ids(rerank._balance([{"circular_id": c} for c in "abMcMM"], {"M"})) == "abMcMM"      # already balanced
    assert ids(rerank._balance([{"circular_id": c} for c in "MMM"], {"M"})) == "MMM"


def test_search_rerank_searches_both_groups(monkeypatch):
    calls = []

    def hybrid(query, k, only=None, exclude=None):
        calls.append((only, exclude))
        return [{"circular_id": "M", "text": "m"}] if only else [{"circular_id": "a", "text": "a"}]
    monkeypatch.setattr(rerank, "search_hybrid", hybrid)
    monkeypatch.setattr(rerank, "master_ids", lambda: {"M"})
    monkeypatch.setattr(rerank, "_enc", lambda: type("E", (), {"rerank": staticmethod(lambda q, docs: [1.0] * len(docs))}))
    assert len(rerank.search_rerank("q", k=5)) == 2
    assert calls == [(None, {"M"}), ({"M"}, None)]


def test_hybrid_search_keeps_the_two_groups_apart(monkeypatch, tmp_path):
    """Same text in a circular and in the master circular: each search must return only its own copy."""
    import types

    import chromadb
    import numpy as np

    import app.index.hybrid as hybrid
    import app.index.search as search
    real = chromadb.PersistentClient(path=str(tmp_path / "chroma"))
    col = real.create_collection("circulars")
    for cid in ("a", "b", "M"):
        col.add(ids=[f"{cid}_0"], documents=["net worth rule" if cid != "b" else "other"], embeddings=[[1.0, 0.0]],
                metadatas=[{"circular_id": cid}])
    fake = types.SimpleNamespace(query_embed=lambda q: iter([np.array([1.0, 0.0])]))
    monkeypatch.setattr(search, "_load", lambda: (fake, col))
    monkeypatch.setattr(hybrid, "_bm25", None)
    monkeypatch.setattr(hybrid.chromadb, "PersistentClient", lambda path: real)
    assert ids(hybrid.search_hybrid("net worth", only={"M"})) == "M"
    assert sorted(ids(hybrid.search_hybrid("net worth", exclude={"M"}))) == ["a", "b"]
    assert len(hybrid.search_hybrid("net worth")) == 3
