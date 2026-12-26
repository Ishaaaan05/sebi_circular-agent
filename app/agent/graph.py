import json
import os
import re
from typing import Optional, TypedDict

from dotenv import load_dotenv
from google import genai
from langgraph.graph import END, StateGraph

from app.index.chunking import extract_pages
from app.index.rerank import search_rerank

load_dotenv()
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

MAX_CHARS = 400_000     # about 100k tokens; only a very long circular is cut, and the digest then says so
CUT_MARK = "\n[... middle of the circular left out ...]\n"

TOPICS = [
    "Mutual Funds", "Markets & Trading", "KYC & Investor Protection", "Foreign Investors (FPI)",
    "Alternative Investments (AIF/SIF)", "REITs & InvITs", "Debt & Securitisation",
    "Intermediaries & Compliance", "Technology & Cybersecurity", "Other",
]

PROMPT = """You analyse a SEBI circular. Use ONLY the text below.
Return ONLY JSON with these keys:
- "topic": one of {topics}
- "summary": 1-2 sentences, plain English, what changed
- "applies_to": who must comply (short)
- "effective_date": ONLY if the text explicitly says when the circular comes into force or takes effect (e.g. "with immediate effect", "with effect from ..."), copied exactly. Do NOT use the date the circular was issued. Otherwise null.
- "deadline": ONLY a date or period by which regulated entities must comply or implement, stated explicitly in the text, copied exactly. If there are several, copy only the earliest one. Do NOT use the issue date. Otherwise null.
- "recurring": duties that regulated entities must repeat (each time an event happens, or every month, quarter or year), most important first, at most 3. Each item is {{"duty": what must be done and to whom it is sent, short plain English, without the time limit, "when": ONLY the time limit, copied exactly from the text, e.g. "within three working days"}}. Do NOT include one-time implementation steps, or duties of SEBI, supervisory bodies or stock exchanges, unless the circular is addressed only to them. Otherwise [].

TITLE: {title}
TEXT:
{text}"""

MAX_RECURRING = 3
TIME_WORDS = r"(day|week|fortnight|month|quarter|half[- ]year|year|annual|daily|hour|immediately)"

CUES = {
    "effective_date": r"(force|effect|effective|implement|applicable|w\.e\.f)",
    "deadline": r"(by |within|before|not later than|deadline|timeline|latest|on or before|till|until|extension|extended)",
}


class State(TypedDict, total=False):
    record: dict
    text: str
    extraction: Optional[dict]
    attempts: int
    error: str
    candidates: list
    related: list
    digest: str


def load_text(record):
    """Full text of the circular. A deadline is often in the middle, so nothing is dropped below MAX_CHARS."""
    pages = extract_pages(record["pdf_path"])
    full = " ".join(t for _, t in pages)
    if len(full) <= MAX_CHARS:
        return full
    half = MAX_CHARS // 2
    return full[:half] + CUT_MARK + full[-half:]


def extract(state):
    attempts = state.get("attempts", 0) + 1
    client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
    prompt = PROMPT.format(topics=TOPICS, title=state["record"]["title"], text=state["text"])
    try:
        resp = client.models.generate_content(model=MODEL, contents=prompt)
        extraction = json.loads(re.search(r"\{.*\}", resp.text, re.S).group(0))
        return {"extraction": extraction, "attempts": attempts, "error": ""}
    except Exception as e:
        return {"extraction": None, "attempts": attempts, "error": str(e)[:150]}


def _clean(text):
    """Single spaces, no footnote marks glued to a word ("three working days1 of" in the PDF text)."""
    return re.sub(r"([A-Za-z])\d{1,2}\b", r"\1", re.sub(r"\s+", " ", str(text))).strip()


def _norm(text):
    return _clean(text).lower()


def valid_recurring(items, text):
    """Keep a repeating duty only if its time limit is really in the circular, word for word."""
    norm, out = _norm(text), []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        duty, when = item.get("duty"), item.get("when")
        if not (isinstance(duty, str) and duty.strip() and isinstance(when, str) and when.strip()):
            continue
        if re.search(TIME_WORDS, _norm(when)) and re.search(rf"(?<!\w){re.escape(_norm(when))}(?!\w)", norm):
            out.append({"duty": duty.strip().rstrip("."), "when": _clean(when)})
    return out[:MAX_RECURRING]


def validate(state):
    ex = state.get("extraction")
    if not ex:
        return {}
    norm = re.sub(r"\s+", " ", state["text"]).lower()
    ok = isinstance(ex.get("summary"), str) and ex["summary"].strip() and ex.get("topic") in TOPICS
    for key, cue in CUES.items():
        val = ex.get(key)
        if not val:
            continue
        v = re.sub(r"\s+", " ", str(val)).lower()
        spots = [m.start() for m in re.finditer(re.escape(v), norm)]
        if not any(re.search(cue, norm[max(0, p - 120): p + len(v) + 120]) for p in spots):
            ex[key] = None  # date text me hai par sahi context me nahi, to hata di
    ex["recurring"] = valid_recurring(ex.get("recurring"), state["text"])
    if ex.get("deadline") and _norm(ex["deadline"]) in [_norm(r["when"]) for r in ex["recurring"]]:
        ex["deadline"] = None  # repeats every month or quarter, so it is not the deadline for this circular
    return {"extraction": ex if ok else None}


def route(state):
    if state.get("extraction"):
        return "related"
    return "extract" if state.get("attempts", 0) < 2 else "render"


def related(state):
    rec, ex = state["record"], state["extraction"]
    query = f"{rec['title']}. {ex['summary']}"
    seen, out = {rec["id"]}, []
    for h in search_rerank(query, k=20):
        if h["circular_id"] in seen:
            continue
        if rec.get("date") and h["date"] and h["date"] > rec["date"]:
            continue
        seen.add(h["circular_id"])
        out.append({"title": h["title"], "date": h["date"], "url": h["page_url"]})
        if len(out) == 6:
            break
    return {"candidates": out}


def judge(state):
    cands = state.get("candidates") or []
    if not cands:
        return {"related": []}
    listing = "\n".join(f"{i}. {c['title']} ({c['date']})" for i, c in enumerate(cands, 1))
    prompt = (
        f"New SEBI circular: {state['record']['title']}\nSummary: {state['extraction']['summary']}\n\n"
        f"Earlier circulars:\n{listing}\n\n"
        "Which earlier circulars are about the same subject, or may amend, extend or be amended by the new one? "
        "Be strict: exclude anything that only shares general words. "
        'Return ONLY JSON like {"related": [1, 3]} (empty list if none).'
    )
    try:
        client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
        resp = client.models.generate_content(model=MODEL, contents=prompt)
        nums = json.loads(re.search(r"\{.*\}", resp.text, re.S).group(0)).get("related", [])
        return {"related": [cands[n - 1] for n in nums if isinstance(n, int) and 1 <= n <= len(cands)][:3]}
    except Exception:
        return {"related": []}


def render(state):
    rec, ex = state["record"], state.get("extraction")
    lines = [f"## {rec['title']}", f"{rec['date']} | SEBI | {rec['page_url']}", ""]
    if not ex:
        lines.append("_Summary unavailable (extraction failed validation). " + (state.get("error") or "") + "_")
    else:
        lines += [
            f"**Topic:** {ex['topic']}",
            f"**What changed:** {ex['summary']}",
            f"**Applies to:** {ex.get('applies_to') or 'not stated in the circular'}",
            f"**Effective date:** {ex.get('effective_date') or 'not stated in the circular'}",
            f"**Deadline:** {ex.get('deadline') or 'not stated in the circular'}",
        ]
        if ex.get("recurring"):
            lines.append("**Repeating duties:**")
            lines += [f"- {r['duty']}: {r['when']}" for r in ex["recurring"]]
        if CUT_MARK in state.get("text", ""):
            lines.append("**Note:** very long circular, its middle part was not read. Check the original for dates.")
        if state.get("related"):
            lines.append("**Related earlier circulars (checked by LLM from titles):**")
            lines += [f"- {r['title']} ({r['date']}) {r['url']}" for r in state["related"]]
    return {"digest": "\n".join(lines)}


def build_graph():
    g = StateGraph(State)
    g.add_node("extract", extract)
    g.add_node("validate", validate)
    g.add_node("related", related)
    g.add_node("judge", judge)
    g.add_node("render", render)
    g.set_entry_point("extract")
    g.add_edge("extract", "validate")
    g.add_conditional_edges("validate", route, {"related": "related", "extract": "extract", "render": "render"})
    g.add_edge("related", "judge")
    g.add_edge("judge", "render")
    g.add_edge("render", END)
    return g.compile()
