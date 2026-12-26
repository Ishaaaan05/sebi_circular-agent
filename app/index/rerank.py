from fastembed.rerank.cross_encoder import TextCrossEncoder

from app.index.hybrid import search_hybrid
from app.index.search import circular_chunks
from app.index.status import master_ids

RERANK_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"
MASTER_POOL = 20         # candidates from master circulars, on top of the normal pool
CIRCULAR_CHUNKS = 30     # most circulars fit completely, so a detail like the effective date is not dropped
_encoder = None


def _enc():
    global _encoder
    if _encoder is None:
        _encoder = TextCrossEncoder(model_name=RERANK_MODEL)
    return _encoder


def search_rerank(query, k=5, pool=30):
    """Best k chunks. Master circulars are 2/3 of all chunks and repeat the text of many circulars, so they
    are searched separately and fill at most half of the results (while other circulars are available)."""
    masters = master_ids()
    if not masters:
        return _rerank(query, search_hybrid(query, k=pool), k)
    cands = search_hybrid(query, k=pool, exclude=masters) + search_hybrid(query, k=MASTER_POOL, only=masters)
    return _balance(_rerank(query, cands, len(cands)), masters)[:k]


def _balance(hits, masters):
    """Keep the order, but in the first n results allow at most half (rounded up) from master circulars."""
    normal = [h for h in hits if h["circular_id"] not in masters]
    out, used, rest = [], 0, list(hits)
    while rest:
        h = rest[0]
        if h["circular_id"] in masters and normal and used + 1 > (len(out) + 2) // 2:
            h = normal[0]
        rest.remove(h)
        if h["circular_id"] in masters:
            used += 1
        else:
            normal.remove(h)
        out.append(h)
    return out


def search_circular(query, circular_id, k=CIRCULAR_CHUNKS):
    """Best k chunks of one circular. The opening chunk is always kept: it says what the circular is
    about, which questions like "summarise this" need. Empty list if the circular has no chunks."""
    chunks = circular_chunks(circular_id)
    if len(chunks) <= k:
        return chunks
    return chunks[:1] + _rerank(query, chunks[1:], k - 1)


def _rerank(query, cands, k):
    scores = list(_enc().rerank(query, [c["text"] for c in cands]))
    order = sorted(range(len(cands)), key=lambda i: scores[i], reverse=True)
    return [{**cands[i], "rerank_score": float(scores[i])} for i in order[:k]]


if __name__ == "__main__":
    print(TextCrossEncoder.list_supported_models()[:5])
