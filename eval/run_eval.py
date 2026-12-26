"""Retrieval check. A master circular that now includes the expected circular also counts as correct
(data/status.json), because it holds the same rule. Pass --strict to count only the expected circular."""
import csv
import json
import sys

from app.index.rerank import search_rerank
from app.index.hybrid import search_hybrid
from app.index.search import search as search_dense
from app.index.status import STATUS_FILE

K = 5


def run(path, mode, strict=False):
    covered = {}
    if not strict and STATUS_FILE.exists():
        covered = json.loads(STATUS_FILE.read_text(encoding="utf-8"))["covered"]
    # search = (lambda q, k: search_hybrid(q, k)) if mode == "hybrid" else search_dense
    search = {"hybrid": lambda q, k: search_hybrid(q, k),
              "rerank": lambda q, k: search_rerank(q, k, pool=30)}.get(mode, search_dense)
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    c_hits = {1: 0, 3: 0, 5: 0}
    e_hits, e_total = 0, 0
    misses = []

    for r in rows:
        results = search(r["question"], 30)
        exp = {x.strip() for x in r["expected_circular_id"].split("|")}
        exp |= {m for x in list(exp) for m in covered.get(x, [])}

        ranked = []
        for h in results:
            if h["circular_id"] not in ranked:
                ranked.append(h["circular_id"])
        pos = next((i + 1 for i, c in enumerate(ranked) if c in exp), None)
        for k in c_hits:
            if pos and pos <= k:
                c_hits[k] += 1

        kw = (r.get("answer_keyword") or "").strip().lower()
        if kw:
            e_total += 1
            if any(h["circular_id"] in exp and kw in h["text"].lower() for h in results[:K]):
                e_hits += 1
            else:
                misses.append((r["question"], r["expected_circular_id"], kw, ranked[:3]))
        elif not pos or pos > K:
            misses.append((r["question"], r["expected_circular_id"], "-", ranked[:3]))

    n = len(rows)
    print(f"File: {path} | Mode: {mode}{' (strict)' if strict else ''} | Questions: {n}")
    for k in (1, 3, 5):
        print(f"circular hit@{k}: {c_hits[k]}/{n} = {c_hits[k]/n:.0%}")
    if e_total:
        print(f"evidence hit@{K}: {e_hits}/{e_total} = {e_hits/e_total:.0%}")
    print("\nMisses:")
    for q, exp, kw, got in misses:
        print(f"- {q}\n   expected {exp} | keyword '{kw}' | got {got}")


if __name__ == "__main__":
    args = sys.argv[1:]
    # mode = "hybrid" if "--mode" in args and args[args.index("--mode") + 1] == "hybrid" else "dense"
    mode = args[args.index("--mode") + 1] if "--mode" in args else "dense"
    path = next((a for a in args if a.endswith(".csv")), "eval/questions.csv")
    run(path, mode, strict="--strict" in args)
