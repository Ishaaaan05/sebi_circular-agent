# import re
# from pathlib import Path

# from fastapi import FastAPI
# from fastapi.responses import FileResponse, JSONResponse
# from pydantic import BaseModel

# from app.index.answer import answer

# app = FastAPI(title="SEBI Circular Assistant")
# INDEX_HTML = Path(__file__).parent / "index.html"


# class Question(BaseModel):
#     question: str


# @app.get("/")
# def home():
#     return FileResponse(INDEX_HTML)


# @app.post("/ask")
# def ask(body: Question):
#     q = body.question.strip()
#     if not q or len(q) > 500:
#         return JSONResponse({"error": "Question must be 1-500 characters."}, status_code=400)
#     try:
#         text, hits = answer(q)
#     except Exception as e:
#         return JSONResponse({"error": "LLM call failed: " + str(e)[:200]}, status_code=502)

#     cited = sorted({int(n) for n in re.findall(r"\[(\d+)\]", text) if 1 <= int(n) <= len(hits)})
#     sources, seen = [], set()
#     for n in cited:
#         h = hits[n - 1]
#         if h["circular_id"] in seen:
#             continue
#         seen.add(h["circular_id"])
#         sources.append({"title": h["title"], "date": h["date"], "page": h["page"], "url": h["page_url"]})
#     return {"answer": text.strip(), "sources": sources}
import json
import logging
import re
from datetime import date, timedelta
from pathlib import Path

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from app.index.answer import CircularNotSearchable, answer

log = logging.getLogger("uvicorn.error")

app = FastAPI(title="SEBI Circular Assistant")
INDEX_HTML = Path(__file__).parent / "index.html"
META = Path("data/metadata.jsonl")
CALENDAR_DAYS = 365

STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "what", "how", "when",
    "where", "why", "which", "who", "do", "does", "did", "can", "could",
    "should", "would", "in", "on", "at", "to", "for", "of", "with", "by",
    "from", "and", "or", "about", "sebi", "circular", "circulars", "rules",
    "rule", "guidelines", "indian", "india",
}

_meta = {"mtime": None, "records": [], "titles": []}


class Question(BaseModel):
    question: str
    circular_id: str | None = None      # set by "Ask about this circular"


def _clean(text):
    text = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", text or "")   # zero-width characters
    return re.sub(r"\s+", " ", text).strip().rstrip(".")


def _terms(text):
    return [t for t in re.findall(r"[a-z0-9]{2,}", (text or "").lower()) if t not in STOPWORDS]


def _match(q, t):
    """Typed term q matches title term t: exact, prefix while typing ('mutu'), or plural/singular ('fpi'/'fpis')."""
    if q == t:
        return True
    return len(q) >= 3 and len(t) >= 3 and (t.startswith(q) or q.startswith(t))


def _title_to_question(title):
    clean = _clean(title)
    if not clean:
        return ""
    if clean.endswith("?"):
        return clean
    if clean.lower().startswith(("what ", "how ", "when ", "where ", "why ", "which ", "who ",
                                 "can ", "is ", "are ", "do ", "does ")):
        return clean + "?"
    clean = re.sub(r"^(?:SEBI\s+)?Circular\s+(?:on|regarding|for)\s+", "", clean, flags=re.IGNORECASE)
    return f"What are the SEBI guidelines on {clean}?"


def _load_meta():
    """data/metadata.jsonl, re-read only when the file changes."""
    try:
        mtime = META.stat().st_mtime
    except FileNotFoundError:
        return {"records": [], "titles": []}
    if _meta["mtime"] != mtime:
        records = [json.loads(line) for line in META.read_text(encoding="utf-8").splitlines() if line.strip()]
        titles = []
        for r in records:
            title = _clean(r.get("title"))
            if title:
                titles.append({"title": title, "date": r.get("date") or "", "terms": _terms(title)})
        _meta.update(mtime=mtime, records=records, titles=titles)
    return _meta


def _suggestions(query, limit):
    items = _load_meta()["titles"]
    q_terms = _terms(query)
    if not query.strip():                                   # nothing typed: newest circulars
        picked = sorted(items, key=lambda i: i["date"], reverse=True)
    elif not q_terms:                                       # only stop words ("what is the")
        return []
    else:
        scored = []
        for it in items:
            score = sum(any(_match(q, t) for t in it["terms"]) for q in q_terms)
            if score:
                scored.append((score, it["date"], it))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)  # more matches first, newer first
        picked = [x[2] for x in scored]
    out, seen = [], set()
    for it in picked:
        q = _title_to_question(it["title"])
        if q and q not in seen:
            seen.add(q)
            out.append(q)
        if len(out) == limit:
            break
    return out


@app.get("/")
def home():
    return FileResponse(INDEX_HTML)


@app.get("/suggest")
def suggest(q: str = "", limit: int = 5):
    limit = max(1, min(limit, 8))
    try:
        return {"suggestions": _suggestions(q[:100], limit)}
    except Exception:
        log.exception("suggest failed")
        return {"suggestions": []}


@app.get("/circulars")
def circulars(from_: str | None = Query(None, alias="from"), to: str | None = None):
    """Circulars published between two dates (both included), newest first. Default: the last 365 days."""
    try:
        end = date.fromisoformat(to) if to else date.today()
        start = date.fromisoformat(from_) if from_ else end - timedelta(days=CALENDAR_DAYS)
    except (ValueError, OverflowError):
        return JSONResponse({"error": "Dates must be valid and look like 2026-12-03."}, status_code=400)
    if start > end:
        return JSONResponse({"error": "'from' must not be after 'to'."}, status_code=400)
    if (end - start).days > CALENDAR_DAYS + 1:            # +1: a full leap year is allowed
        return JSONResponse({"error": "The range can be at most one year."}, status_code=400)

    first, last = start.isoformat(), end.isoformat()      # ISO dates sort correctly as text
    items = [
        {"id": r["id"], "title": _clean(r.get("title")), "date": r["date"], "link": r["page_url"]}
        for r in _load_meta()["records"] if r.get("date") and first <= r["date"] <= last
    ]
    items.sort(key=lambda c: c["date"], reverse=True)
    return {"from": first, "to": last, "total": len(items), "circulars": items}


@app.post("/ask")
def ask(body: Question):
    q = body.question.strip()
    if not q or len(q) > 500:
        return JSONResponse({"error": "Question must be 1-500 characters."}, status_code=400)
    try:
        text, hits = answer(q, circular_id=body.circular_id) if body.circular_id else answer(q)
    except CircularNotSearchable:
        return JSONResponse({"error": "No searchable text for this circular. Open it on the SEBI site instead."},
                            status_code=404)
    except Exception as e:
        return JSONResponse({"error": "LLM call failed: " + str(e)[:200]}, status_code=502)

    cited = sorted({int(n) for n in re.findall(r"\[(\d+)\]", text) if 1 <= int(n) <= len(hits)})
    sources, seen = [], set()
    for n in cited:
        h = hits[n - 1]
        if h["circular_id"] in seen:
            continue
        seen.add(h["circular_id"])
        sources.append({"title": h["title"], "date": h["date"], "page": h["page"], "url": h["page_url"]})
    return {"answer": text.strip(), "sources": sources}
