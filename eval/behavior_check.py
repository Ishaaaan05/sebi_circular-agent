"""Check that the assistant answers from the right circular, and refuses when the answer is not there.

    python -m eval.behavior_check     # 22 Gemini calls, about 4 minutes
"""
import csv
import re
import time

from app.index.answer import answer

REFUSAL = "could not find this in the indexed circulars"

# not in any SEBI circular
REFUSE = [
    "What is the current RBI repo rate?",
    "What is the GST rate on restaurant food?",
    "What was the closing value of the Nifty 50 yesterday?",
    "What is the capital gains tax rate on equity mutual funds?",
    "What is the minimum net worth for an RBI-licensed payment aggregator?",
    "What solvency ratio must life insurance companies maintain under IRDAI rules?",
    "Which mutual fund should I buy for the best returns next year?",
]
# (circular, question, pattern the answer must contain; None = the answer is in another circular, so refuse)
ONE_CIRCULAR = [
    ("105989", "From which date does this circular apply?", r"june 0?1, 2027|1 june 2027"),
    ("84390", "How long is the tender period in the exit offer?", r"five working days|5 working days"),
    ("101152", "By when must debenture trustees comply?", r"october 27, 2026|27 october 2026"),
    ("99122", "From when does the closing auction session apply in the cash segment?", r"august 0?3, 2026|3 august 2026"),
    ("84390", "How often must FPIs do a KYC review?", None),
    ("105989", "What net worth must a mutual fund AMC have under Route 2?", None),
    ("99122", "How must an exit offer to dissenting REIT unitholders be made?", None),
]


def cases():
    with open("eval/questions_final.csv", encoding="utf-8") as f:
        for r in list(csv.DictReader(f))[:8]:
            yield "answer", r["question"], None, set(r["expected_circular_id"].split("|")), None
    for q in REFUSE:
        yield "refuse", q, None, None, None
    for cid, q, pattern in ONE_CIRCULAR:
        yield ("one circular: answer" if pattern else "one circular: refuse"), q, cid, {cid}, pattern


def passed(kind, text, hits, expected, pattern):
    refused = REFUSAL in text.lower()
    if kind.endswith("refuse"):
        return refused
    cited = {hits[int(n) - 1]["circular_id"] for n in re.findall(r"\[(\d+)\]", text) if 1 <= int(n) <= len(hits)}
    return not refused and bool(cited & expected) and (not pattern or bool(re.search(pattern, text.lower())))


def main():
    score = {}
    for kind, q, cid, expected, pattern in cases():
        try:
            text, hits = answer(q, circular_id=cid)
            result = "pass" if passed(kind, text or "", hits, expected, pattern) else "FAIL"
        except Exception as e:                      # e.g. rate limit: not a wrong answer, so counted apart
            text, result = str(e)[:150], "error"
        score.setdefault(kind, {"pass": 0, "FAIL": 0, "error": 0})[result] += 1
        print(f"{result} | {kind} | {q}\n    {' '.join((text or '').split())[:300]}", flush=True)
        time.sleep(8)                               # free-tier rate limit
    print()
    for kind, s in score.items():
        print(f"{kind}: {s['pass']}/{sum(s.values())} passed, {s['error']} errors")


if __name__ == "__main__":
    main()
