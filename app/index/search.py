import sys

import chromadb
from fastembed import TextEmbedding

MODEL_NAME = "BAAI/bge-small-en-v1.5"

_model = None
_collection = None


def _load():
    global _model, _collection
    if _model is None:
        _model = TextEmbedding(MODEL_NAME)
        _collection = chromadb.PersistentClient(path="data/chroma").get_collection("circulars")
    return _model, _collection


def circular_chunks(circular_id):
    """All chunks of one circular, in document order. Empty list if it is not in the index."""
    col = chromadb.PersistentClient(path="data/chroma").get_collection("circulars")
    res = col.get(where={"circular_id": circular_id}, include=["documents", "metadatas"])
    rows = sorted(zip(res["ids"], res["documents"], res["metadatas"]),
                  key=lambda r: int(r[0].rsplit("_", 1)[1]))              # ids are "<circular_id>_<n>"
    return [{"text": doc, "distance": None, **meta} for _, doc, meta in rows]


def search(query, k=5, where=None):
    """Dense search. `where` is an optional Chroma metadata filter."""
    model, col = _load()
    q_emb = next(iter(model.query_embed(query))).tolist()
    res = col.query(query_embeddings=[q_emb], n_results=k, where=where)
    hits = []
    for chunk_id, doc, meta, dist in zip(res["ids"][0], res["documents"][0], res["metadatas"][0], res["distances"][0]):
        hits.append({"id": chunk_id, "text": doc, "distance": dist, **meta})
    return hits


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]) or "KYC review periodicity for FPIs"
    for i, h in enumerate(search(q), start=1):
        print(f"\n#{i}  {h['title']}  ({h['date']}, page {h['page']})  dist={h['distance']:.3f}")
        print(f"   {h['page_url']}")
        print(f"   {h['text'][:250]}...")
