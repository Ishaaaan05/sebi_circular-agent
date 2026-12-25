"""Repair stored publish dates that do not match the month in the circular's URL.

    python -m app.ingest.fix_dates --dry-run    # only list the wrong records, no requests
    python -m app.ingest.fix_dates              # re-read those pages, fix metadata.jsonl and Chroma

Only wrong records are fetched again, and no re-embedding is needed. Restart the web server afterwards.
"""
import argparse
import json
import os
import time
from pathlib import Path

from app.ingest import sebi

CHROMA_DIR = Path("data/chroma")


def needs_fix(rec):
    """True if the date is missing or falls outside the URL's month."""
    month = sebi.url_month(rec["page_url"])
    if not month:
        return False
    return (rec.get("date") or "")[:7] != f"{month[0]}-{month[1]:02d}"


def sync_chroma(records):
    """Copy the metadata.jsonl date to every Chroma chunk that has a different one. Returns chunks updated."""
    if not CHROMA_DIR.exists():
        print("[info] no local Chroma index, nothing to sync")
        return 0
    import chromadb

    dates = {r["id"]: r["date"] or "" for r in records}
    col = chromadb.PersistentClient(path=str(CHROMA_DIR)).get_collection("circulars")
    got = col.get(include=["metadatas"])
    stale = [(i, {**m, "date": dates[m["circular_id"]]}) for i, m in zip(got["ids"], got["metadatas"])
             if m["circular_id"] in dates and m["date"] != dates[m["circular_id"]]]
    if stale:
        col.update(ids=[i for i, _ in stale], metadatas=[m for _, m in stale])
    return len(stale)


def write_records(records):
    tmp = sebi.META_FILE.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(tmp, sebi.META_FILE)      # the old file stays intact if writing fails half way


def main(dry_run=False):
    records = [json.loads(l) for l in sebi.META_FILE.read_text(encoding="utf-8").splitlines() if l.strip()]
    wrong = [r for r in records if needs_fix(r)]
    print(f"{len(wrong)} of {len(records)} records have a date outside their URL month")

    new_dates = {}
    for r in wrong:
        if dry_run:
            print(f"[wrong] {r['id']} | {r['date']} | {r['page_url']}")
            continue
        try:
            _, day, _ = sebi.parse_circular_page(sebi.get(r["page_url"]).text, r["page_url"])
        except Exception as e:
            print(f"[error] {r['id']}: {e}")
            continue
        finally:
            time.sleep(sebi.DELAY)
        if not day:
            print(f"[warn] {r['id']}: no date matching the URL month, left as {r['date']}")
            continue
        print(f"[fix] {r['id']}: {r['date']} -> {day}")
        new_dates[r["id"]] = day

    if dry_run:
        return new_dates
    if new_dates:
        records = [{**r, "date": new_dates.get(r["id"], r["date"])} for r in records]
        write_records(records)
    # always sync: metadata.jsonl may already be right (git pull) while the local index still has old dates
    print(f"Fixed {len(new_dates)} records, updated {sync_chroma(records)} Chroma chunks")
    return new_dates


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="only list wrong records")
    main(ap.parse_args().dry_run)
