"""Check the agent's effective dates and deadlines against labelled circulars.

    python -m eval.check_dates        # about 20 Gemini calls, 3 to 4 minutes

Labels are in eval/dates_labels.csv: 20 circulars picked at random, labelled from the circular text.
A label is a pattern the extracted text must contain; empty means the circular states no such date,
and "NONE|..." means that both leaving it out and giving that date are fine.
"""
import csv
import json
import re
import time

from app.agent.graph import extract, load_text, validate

FIELDS = ("effective_date", "deadline")
LABELS = "eval/dates_labels.csv"


def judge(label, value):
    """correct: right date, or rightly none. missed: a date exists but none was given. wrong: a wrong date."""
    options = [o for o in label.split("|") if o]
    if not value:
        return "correct" if not options or "NONE" in options else "missed"
    text = re.sub(r"\s+", " ", str(value)).lower()
    return "correct" if any(re.search(o, text) for o in options if o != "NONE") else "wrong"


def run_agent(rec):
    """Same steps as the daily agent: extract, validate, one retry."""
    state = {"record": rec, "text": load_text(rec)}
    for _ in range(2):
        state.update(extract(state))
        state.update(validate(state))
        time.sleep(8)                       # free-tier rate limit
        if state["extraction"]:
            break
    return state


def main():
    with open("data/metadata.jsonl", encoding="utf-8") as f:
        records = {r["id"]: r for r in map(json.loads, filter(str.strip, f))}
    with open(LABELS, encoding="utf-8") as f:
        labels = list(csv.DictReader(f))
    counts = {k: {"correct": 0, "missed": 0, "wrong": 0} for k in FIELDS}
    with_date = {k: [0, 0] for k in FIELDS}             # [found, circulars that do state one]
    failed = 0
    for row in labels:
        state = run_agent(records[row["circular_id"]])
        ex = state["extraction"]
        if not ex:
            failed += 1
            print(f"{row['circular_id']} | FAILED {state.get('error')}", flush=True)
            continue
        for k in FIELDS:
            result = judge(row[k], ex.get(k))
            counts[k][result] += 1
            if row[k] and "NONE" not in row[k].split("|"):
                with_date[k][1] += 1
                with_date[k][0] += result == "correct"
            print(f"{row['circular_id']} | {k:14} | {result:7} | got: {ex.get(k)} | label: {row[k] or '-'}", flush=True)

    print(f"\nCirculars: {len(labels)}, extraction failed: {failed}")
    for k in FIELDS:
        print(f"{k}: {counts[k]} | found when stated: {with_date[k][0]}/{with_date[k][1]}")


if __name__ == "__main__":
    main()
