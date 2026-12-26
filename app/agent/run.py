import argparse
import json
import time
from datetime import date
from pathlib import Path

from app.agent.graph import build_graph, load_text, render

META = Path("data/metadata.jsonl")
OUT = Path("data/digests")
PENDING = Path("data/raw/pending.json")   # {circular id: failed runs so far}; data/raw is kept between GitHub runs
MAX_TRIES = 5


def read_meta():
    return [json.loads(l) for l in META.read_text(encoding="utf-8").splitlines() if l.strip()]


def read_pending():
    return json.loads(PENDING.read_text(encoding="utf-8")) if PENDING.exists() else {}


def write_pending(pending):
    PENDING.parent.mkdir(parents=True, exist_ok=True)
    PENDING.write_text(json.dumps(pending, indent=1), encoding="utf-8")


def still_pending(pending, states):
    """What is left to retry after this run: circulars without a summary, until MAX_TRIES runs have failed."""
    left = {}
    for s in states:
        cid = s["record"]["id"]
        if s.get("extraction"):
            continue
        tries = pending.get(cid, 0) + 1
        if tries < MAX_TRIES:
            left[cid] = tries
        else:
            print(f"[give up] {cid}: no summary after {tries} runs")
    return left


def process(records):
    graph = build_graph()
    states = []
    for rec in records:
        print("Processing", rec["id"], rec["title"][:60])
        try:
            states.append(graph.invoke({"record": rec, "text": load_text(rec)}))
        except Exception as e:                       # one bad circular must not stop the others
            print(f"[error] {rec['id']}: {e}")
            states.append({"record": rec, "extraction": None, **render({"record": rec, "error": str(e)[:150]})})
        time.sleep(10)  # free-tier quota ke liye
    return states


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", type=int, default=0, help="process N newest already-indexed circulars")
    ap.add_argument("--new", action="store_true", help="download + index new circulars, then process them")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--email", action="store_true", help="email the digest")
    ap.add_argument("--heartbeat", action="store_true",
                    help="with --email: on Mondays, send a short 'still running' note when nothing is new")
    args = ap.parse_args()

    pending = {}
    if args.new:
        from app.index.add_docs import add_records
        from app.ingest import sebi

        before = {r["id"] for r in read_meta()}
        sebi.main(limit=args.limit, pages=1)
        pending = read_pending()
        records = [r for r in read_meta() if r["id"] not in before or r["id"] in pending]
        for r in records:
            pending.setdefault(r["id"], 0)
        write_pending(pending)                       # saved first, so a crash below cannot lose a circular
        print(f"Indexed {add_records(records)} chunks from {len(records)} circulars (new or retried)")
    elif args.demo:
        records = sorted(read_meta(), key=lambda r: r["date"] or "", reverse=True)[: args.demo]
    else:
        raise SystemExit("Use --demo N or --new")

    if not records:
        print("No new circulars.")
        if args.email and args.heartbeat and date.today().weekday() == 0:   # Monday
            from app.notify.email import send_email

            latest = max((r.get("date") or "" for r in read_meta()), default="n/a")
            send_email(
                "SEBI digest: no new circulars this week",
                f"The daily job ran on {date.today()} and found no new circulars.\n"
                f"Newest indexed circular: {latest}.",
            )
            print("Heartbeat email sent.")
        return

    states = process(records)
    left = still_pending(pending, states) if args.new else {}
    # A circular that fails again was already emailed as "Summary unavailable", so do not repeat it every day.
    states = [s for s in states if s.get("extraction") or not pending.get(s["record"]["id"])]
    if not states:
        write_pending(left)
        print("Retried circulars failed again, nothing to send.")
        return

    digest = "\n\n---\n\n".join(s["digest"] for s in states)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{date.today()}.md"
    path.write_text(digest, encoding="utf-8")
    print("\n" + digest + f"\n\nSaved to {path}")

    if args.email:
        from app.notify.email import build_html, send_email

        day = date.today()
        send_email(f"SEBI digest: {len(states)} new circular(s) ({day})", digest, build_html(states, day))
        print("Email sent.")
    if args.new:
        write_pending(left)                          # after the email, so a failed send is repeated next time


if __name__ == "__main__":
    main()
