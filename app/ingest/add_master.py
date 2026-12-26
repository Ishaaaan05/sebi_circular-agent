"""Download the current SEBI master circulars and add them to the index.

    python -m app.ingest.add_master              # newest master circular of each topic
    python -m app.ingest.add_master --limit 3    # try with 3 first

Safe to stop and run again: what is already downloaded and indexed is skipped.
"""
import argparse
import json

from app.index import status
from app.index.add_docs import add_records, not_indexed
from app.ingest import sebi


def main(limit, pages):
    sebi.main(limit, pages, master=True)
    with open(sebi.META_FILE, encoding="utf-8") as f:
        masters = [r for r in map(json.loads, filter(str.strip, f)) if r.get("type") == "master"]
    todo = not_indexed(masters)
    print(f"{len(masters)} master circulars downloaded, {len(todo)} to index")
    print(f"Indexed {add_records(todo, verbose=True)} chunks")
    status.build()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--pages", type=int, default=2)
    args = ap.parse_args()
    main(args.limit, args.pages)
