# import argparse
# import os
# import re

# from dotenv import load_dotenv
# from google import genai
# from app.index.rerank import search_rerank

# load_dotenv()

# MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-latest")

# PROMPT = """You are an assistant answering questions about SEBI circulars.
# Answer ONLY from the numbered sources below. Cite sources inline like [1] or [2][3].
# If the sources do not contain the answer, say exactly: "I could not find this in the indexed circulars."
# Answer only what the question asks. Do not add related facts from sources about a different topic.
# Use plain text only: no markdown, no asterisks. Use "- " at the start of list items.
# Be concise. This is not legal or financial advice.

# SOURCES:
# {sources}

# QUESTION: {question}

# ANSWER:"""


# def build_sources(hits):
#     return "\n\n".join(
#         f"[{i}] {h['title']} ({h['date']}, page {h['page']})\n{h['text']}"
#         for i, h in enumerate(hits, start=1)
#     )


# def answer(question, k=6):
#     hits = search_rerank(question, k=k)
#     client = genai.Client()  # GEMINI_API_KEY .env se aata hai
#     resp = client.models.generate_content(
#         model=MODEL,
#         contents=PROMPT.format(sources=build_sources(hits), question=question),
#     )
#     return resp.text, hits


# def list_models():
#     client = genai.Client()
#     for m in client.models.list():
#         if "generateContent" in (getattr(m, "supported_actions", None) or []):
#             print(m.name)


# if __name__ == "__main__":
#     ap = argparse.ArgumentParser()
#     ap.add_argument("question", nargs="*")
#     ap.add_argument("--list-models", action="store_true")
#     args = ap.parse_args()

#     if args.list_models:
#         list_models()
#     else:
#         q = " ".join(args.question) or "Can mutual funds borrow money?"
#         try:
#             text, hits = answer(q)
#         except Exception as e:
#             print("LLM call failed:", str(e)[:400])
#             raise SystemExit(1)

#         print("\n" + text.strip() + "\n")

#         cited = sorted({int(n) for n in re.findall(r"\[(\d+)\]", text) if 1 <= int(n) <= len(hits)})
#         seen = set()
#         if cited:
#             print("Sources:")
#         for n in cited:
#             h = hits[n - 1]
#             if h["circular_id"] in seen:
#                 continue
#             seen.add(h["circular_id"])
#             print(f"- {h['title']} ({h['date']}, page {h['page']})\n  {h['page_url']}")

import argparse
import os
import re

from dotenv import load_dotenv
from google import genai
from app.index.rerank import search_circular, search_rerank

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
Answer only what the question asks. Do not add related facts from sources about a different topic.
Use plain text only: no markdown, no asterisks. Use "- " at the start of list items.
Be concise. This is not legal or financial advice.

SOURCES:
{sources}

QUESTION: {question}

ANSWER:"""


def build_sources(hits):
    return "\n\n".join(
        f"[{i}] {h['title']} ({h['date']}, page {h['page']})\n{h['text']}"
        for i, h in enumerate(hits, start=1)
    )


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
    resp = client.models.generate_content(
        model=MODEL,
        contents=PROMPT.format(sources=build_sources(hits), question=question),
    )
    return resp.text, hits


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

        print("\n" + text.strip() + "\n")

        cited = sorted({int(n) for n in re.findall(r"\[(\d+)\]", text) if 1 <= int(n) <= len(hits)})
        seen = set()
        if cited:
            print("Sources:")
        for n in cited:
            h = hits[n - 1]
            if h["circular_id"] in seen:
                continue
            seen.add(h["circular_id"])
            print(f"- {h['title']} ({h['date']}, page {h['page']})\n  {h['page_url']}")
