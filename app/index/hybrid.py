import re

import chromadb
from rank_bm25 import BM25Okapi

from app.index.search import search as dense_search

_ids = _docs = _metas = _bm25 = None


def _tok(text):
    return re.findall(r"\w+", text.lower())


def _load():
    global _ids, _docs, _metas, _bm25
    if _bm25 is None:
        col = chromadb.PersistentClient(path="data/chroma").get_collection("circulars")
        data = col.get(include=["documents", "metadatas"])
        _ids, _docs, _metas = data["ids"], data["documents"], data["metadatas"]
        _bm25 = BM25Okapi([_tok(d) for d in _docs])


def search_hybrid(query, k=5, pool=40, rrf_k=60, only=None, exclude=None):
    """`only` / `exclude`: optional sets of circular ids to search in / to leave out."""
    _load()
    where = None
    if only:
        where = {"circular_id": {"$in": sorted(only)}}
    elif exclude:
        where = {"circular_id": {"$nin": sorted(exclude)}}

    def allowed(i):
        cid = _metas[i]["circular_id"]
        return (not only or cid in only) and (not exclude or cid not in exclude)

    scores = _bm25.get_scores(_tok(query))
    bm25_rank = sorted(filter(allowed, range(len(scores))), key=lambda i: scores[i], reverse=True)[:pool]
    bm25_ids = [_ids[i] for i in bm25_rank]

    dense_ids = [h["id"] for h in dense_search(query, k=pool, where=where)]

    fused = {}
    for rank, cid in enumerate(bm25_ids):
        fused[cid] = fused.get(cid, 0) + 1 / (rrf_k + rank + 1)
    for rank, cid in enumerate(dense_ids):
        fused[cid] = fused.get(cid, 0) + 1 / (rrf_k + rank + 1)

    idx = {cid: i for i, cid in enumerate(_ids)}
    top = sorted(fused, key=fused.get, reverse=True)[:k]
    return [{"text": _docs[idx[c]], "distance": None, **_metas[idx[c]]} for c in top if c in idx]
