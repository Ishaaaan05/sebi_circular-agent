from fastembed.rerank.cross_encoder import TextCrossEncoder

from app.index.hybrid import search_hybrid
from app.index.search import circular_chunks

RERANK_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"
CIRCULAR_CHUNKS = 30     # most circulars fit completely, so a detail like the effective date is not dropped
_encoder = None


def _enc():
    global _encoder
    if _encoder is None:
        _encoder = TextCrossEncoder(model_name=RERANK_MODEL)
    return _encoder


def search_rerank(query, k=5, pool=30):
    return _rerank(query, search_hybrid(query, k=pool), k)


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
