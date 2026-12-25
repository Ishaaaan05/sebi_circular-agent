"""Compare SEBI's newest listed circulars with the local index: python -m eval.check_listing"""
import json
import time

from app.ingest.sebi import circular_id, get, get_listing_links, parse_circular_page

done = {json.loads(l)["id"] for l in open("data/metadata.jsonl", encoding="utf-8") if l.strip()}
links = get_listing_links(1)
print(f"Listing page 1 has {len(links)} circulars; {len(done)} indexed locally.\n")
for u in links[:8]:
    cid = circular_id(u)
    title, date_iso, pdf = parse_circular_page(get(u).text, u)
    print(f"{cid} | {date_iso} | {'indexed' if cid in done else 'NOT INDEXED locally'} | {title[:70]}")
    time.sleep(1)
