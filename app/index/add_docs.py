import chromadb
from fastembed import TextEmbedding

from app.index.build_index import BATCH, CHROMA_DIR, MODEL_NAME
from app.index.chunking import chunk_pages, extract_pages


def add_records(records, verbose=False):
    if not records:
        return 0
    model = TextEmbedding(MODEL_NAME)
    col = chromadb.PersistentClient(path=CHROMA_DIR).get_collection("circulars")
    total = 0
    for n, rec in enumerate(records, start=1):
        chunks = chunk_pages(extract_pages(rec["pdf_path"]))
        if not chunks:
            print(f"[skip] no text: {rec['id']}")
            continue
        if verbose:
            print(f"[{n}/{len(records)}] {len(chunks)} chunks | {rec['title'][:70]}", flush=True)
        # Last batch first: chunk 0 is written at the end, so it exists only if the whole circular is indexed.
        for start in reversed(range(0, len(chunks), BATCH)):
            part = chunks[start:start + BATCH]
            texts = [c["text"] for c in part]
            col.upsert(
                ids=[f"{rec['id']}_{j}" for j in range(start, start + len(part))],
                documents=texts,
                embeddings=[e.tolist() for e in model.embed(texts)],
                metadatas=[{
                    "circular_id": rec["id"], "regulator": rec["regulator"], "title": rec["title"],
                    "date": rec["date"] or "", "page": c["page"], "page_url": rec["page_url"],
                } for c in part],
            )
        total += len(chunks)
    return total


def not_indexed(records):
    """Records without a complete set of chunks in the index."""
    if not records:
        return []
    col = chromadb.PersistentClient(path=CHROMA_DIR).get_collection("circulars")
    found = set(col.get(ids=[f"{r['id']}_0" for r in records], include=[])["ids"])
    return [r for r in records if f"{r['id']}_0" not in found]
