import argparse
import os
import re

from dotenv import load_dotenv
from google import genai
from app.index.rerank import search_circular, search_rerank
from app.index.search import circular_chunks
from app.index.status import moved_after_master, notes
from app.index.timeline import date_facts, history, later_steps

load_dotenv()

MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-latest")
_client = None


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        _client = genai.Client()
    return _client


REWRITE_PROMPT = """Convert the user's input into a clear, standalone search query about SEBI circulars.
Keep the exact topic and intent. Do not invent facts or expand beyond SEBI circulars.
Output ONLY the rewritten search query.

Input: {question}
Search query:"""

PROMPT = """You are an assistant answering questions about SEBI circulars.
Answer ONLY from the numbered sources below. Cite sources inline like [1] or [2][3].
If the sources do not contain the answer, say exactly: "I could not find this in the indexed circulars."
If sources disagree, follow the newest one and say in one short sentence that the rule was changed.
For a question about a date or deadline, compare all sources on that rule: a later circular can move the date again or
replace the rule. Give the date that applies now, not an earlier one.
A line starting with "Note:" under a source title says how it relates to other circulars. Do not quote it.
Answer only what the question asks. Do not add related facts from sources about a different topic.
Use plain text only: no markdown, no asterisks. Use "- " at the start of list items.
Be concise. This is not legal or financial advice.

SOURCES:
{sources}

QUESTION: {question}

ANSWER:"""


MAX_DATE_CIRCULARS = 12


def _page_of(sentence, chunks):
    """Page of the chunk that has the start (or else the end) of the sentence."""
    for part in (sentence[:60], sentence[:25], sentence[-40:]):
        for c in chunks:
            if part in c["text"]:
                return c["page"]
    return None


def date_sources(hits):
    """Extra sources: the sentences that set dates, from the circulars found and from later circulars on the same rule.

    Search finds the right circular, but often not the chunk with its date, or only the circular whose deadline was
    moved later. Without these sources the answer would give the old date.
    """
    ids = list(dict.fromkeys(h["circular_id"] for h in hits))
    later = [s["id"] for cid in ids for s in later_steps(cid)] + [c for cid in ids for c in moved_after_master(cid)]
    out = []
    for cid in list(dict.fromkeys(later + ids))[:MAX_DATE_CIRCULARS]:
        facts = date_facts(cid)
        chunks = circular_chunks(cid) if facts else []
        pages = {}
        for f in facts:
            page = _page_of(f["find"], chunks)
            if page is not None:
                pages.setdefault(page, []).append(f["text"][:900])
        for page, texts in sorted(pages.items()):
            out.append({**chunks[0], "page": page, "text": "Dates in this circular:\n" + "\n".join(f"- {t}" for t in texts)})
    return out


def build_sources(hits):
    about = notes([h["circular_id"] for h in hits])
    blocks = []
    for i, h in enumerate(hits, start=1):
        note = about.get(h["circular_id"], {})
        lines = [f"[{i}] {h['title']} ({h['date']}, page {h['page']})"]
        lines += [f"Note: now included in {m['title']} ({m['date']})" for m in note.get("covered_by", [])]
        lines += [f"Note: a newer circular refers to this one: {c['title']} ({c['date']})" for c in note.get("newer", [])]
        rule = history(h["circular_id"])
        if rule and rule["latest"]:
            lines.append(f"Note: a later circular on the same rule: {rule['latest']['title']} ({rule['latest']['date']})")
        blocks.append("\n".join(lines + [h["text"]]))
    return "\n\n".join(blocks)


def rewrite_for_search(client: genai.Client, question: str) -> str:
    words = question.strip().split()
    if len(words) >= 5 or "?" in question:
        return question
    resp = client.models.generate_content(
        model=MODEL,
        contents=REWRITE_PROMPT.format(question=question),
    )
    rewritten = (resp.text or "").strip().strip('"')
    return rewritten or question


class CircularNotSearchable(LookupError):
    """The circular is not in the index, or its PDF has no extractable text."""


def answer(question, k=8, circular_id=None):
    if circular_id:
        hits = search_circular(question, circular_id)
        if not hits:
            raise CircularNotSearchable(circular_id)      # before any LLM call
        client = _get_client()
    else:
        client = _get_client()
        search_q = rewrite_for_search(client, question)
        hits = search_rerank(search_q, k=k)
        hits = hits + date_sources(hits)
    resp = client.models.generate_content(
        model=MODEL,
        contents=PROMPT.format(sources=build_sources(hits), question=question),
    )
    return resp.text, hits


def number_sources(text, hits):
    """Renumber citations so that [1], [2] in the answer match the source list, one number per circular.

    The model cites chunks, and several chunks can come from one circular. Returns (answer text, sources).
    """
    sources, by_id = [], {}

    def renumber(match):
        numbers = []
        for n in map(int, re.findall(r"\d+", match.group(0))):
            if not 1 <= n <= len(hits):
                continue                                  # the model cited a source that does not exist
            h = hits[n - 1]
            src = by_id.get(h["circular_id"])
            if src is None:
                src = {"n": len(sources) + 1, "title": h["title"], "date": h["date"], "pages": [], "url": h["page_url"]}
                by_id[h["circular_id"]] = src
                sources.append(src)
            if h["page"] not in src["pages"]:
                src["pages"].append(h["page"])
            if src["n"] not in numbers:
                numbers.append(src["n"])
        return "".join(f"[{n}]" for n in numbers)

    # a run of citations such as [2][8] or [2, 8] is handled together, so it cannot become [1][1]
    cite = r"\[\d{1,2}(?:\s*,\s*\d{1,2})*\]"
    text = re.sub(rf"{cite}(?:\s*{cite})*", renumber, text or "")
    text = re.sub(r"[ \t]+([.,;])", r"\1", text)         # space left behind by a removed citation
    about = notes([h["circular_id"] for h in hits])
    for cid, s in by_id.items():
        s["pages"].sort()
        note = about.get(cid, {})
        s["covered_by"] = note.get("covered_by", [])
        s["newer"] = [c for c in note.get("newer", []) if c["id"] not in by_id]     # already used in the answer
        s["history"] = history(cid)
        if s["history"] and s["history"]["latest"] and s["history"]["latest"]["id"] in by_id:
            s["history"]["latest"] = None
    return text.strip(), sources


def list_models():
    client = _get_client()
    for m in client.models.list():
        if "generateContent" in (getattr(m, "supported_actions", None) or []):
            print(m.name)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="*")
    ap.add_argument("--list-models", action="store_true")
    args = ap.parse_args()

    if args.list_models:
        list_models()
    else:
        q = " ".join(args.question) or "Can mutual funds borrow money?"
        try:
            text, hits = answer(q)
        except Exception as e:
            print("LLM call failed:", str(e)[:400])
            raise SystemExit(1)

        text, sources = number_sources(text, hits)
        print("\n" + text + "\n")
        if sources:
            print("Sources:")
        for s in sources:
            print(f"[{s['n']}] {s['title']} ({s['date']}, page {', '.join(map(str, s['pages']))})\n    {s['url']}")
            for m in s["covered_by"]:
                print(f"    ! older circular, now included in: {m['title']} ({m['date']})")
            if s["history"] and s["history"]["latest"]:
                print(f"    ! a later circular on the same rule: {s['history']['latest']['title']} ({s['history']['latest']['date']})")
            for c in s["newer"]:
                print(f"    ! a newer circular refers to this one: {c['title']} ({c['date']})")
