import argparse
import json
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

LISTING_URL = "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=1&ssid={ssid}&smid=0"
CIRCULARS = {"ssid": "7", "name": "Circulars", "folder": "/legal/circulars/"}
MASTER_CIRCULARS = {"ssid": "6", "name": "Master Circulars", "folder": "/legal/master-circulars/"}
HEADERS = {"User-Agent": "Mozilla/5.0 (research project; +https://github.com/Ishaaaan05/sebi_circular-agent)"}
PDF_DIR = Path("data/raw/sebi")
META_FILE = Path("data/metadata.jsonl")
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
DELAY = 2  # seconds between requests, be polite to the site


SESSION = requests.Session()
SESSION.headers.update(HEADERS)
AJAX_URL = "https://www.sebi.gov.in/sebiweb/ajax/home/getnewslistinfo.jsp"


def get(url):
    r = SESSION.get(url, timeout=60)
    r.raise_for_status()
    return r


def download(url, tries=6):
    """Bytes of a file. SEBI's server can cut a large PDF off part-way, so continue from where it stopped."""
    data = b""
    for attempt in range(tries):
        headers = {"Accept-Encoding": "identity"}
        if data:
            headers["Range"] = f"bytes={len(data)}-"
        try:
            with SESSION.get(url, timeout=60, stream=True, headers=headers) as r:
                r.raise_for_status()
                if r.status_code != 206:
                    data = b""                           # the server sent the file from the start
                size = len(data) + int(r.headers.get("Content-Length") or 0)
                for block in r.iter_content(64 * 1024):
                    data += block
            if len(data) >= size:
                return data
        except (requests.exceptions.ChunkedEncodingError, requests.exceptions.ConnectionError):
            pass
        print(f"[retry] connection cut at {len(data) / 1e6:.1f} MB, continuing")
        time.sleep(DELAY)
    raise IOError(f"download still incomplete after {tries} tries")


def extract_circular_links(html, section=CIRCULARS):
    soup = BeautifulSoup(html, "html.parser")
    links = []
    for a in soup.find_all("a", href=True):
        if section["folder"] in a["href"]:
            full = urljoin("https://www.sebi.gov.in/", a["href"])
            if full not in links:
                links.append(full)
    return links


def get_listing_links(pages=1, section=CIRCULARS):
    """Page 1 normal GET se, aage ke pages POST (nextValue = page_index) se."""
    listing_url = LISTING_URL.format(ssid=section["ssid"])
    all_links = extract_circular_links(get(listing_url).text, section)  # page 1 (cookies bhi set hote hain)
    if not all_links:       # the listing is never empty: fail loudly instead of reporting "no new circulars"
        raise RuntimeError(f"No links found on SEBI's {section['name']} listing. The page may be down or changed.")
    for p in range(1, pages):
        time.sleep(DELAY)
        data = {
            "nextValue": str(p), "next": "n", "search": "", "fromDate": "", "toDate": "",
            "fromYear": "", "toYear": "", "deptId": "-1", "sid": "1", "ssid": section["ssid"],
            "smid": "0", "ssidhidden": section["ssid"], "intmid": "-1", "sText": "Legal",
            "ssText": section["name"], "smText": "", "doDirect": "-1",
        }
        r = SESSION.post(AJAX_URL, data=data, timeout=60,
                         headers={"Referer": listing_url, "X-Requested-With": "XMLHttpRequest"})
        links = [l for l in extract_circular_links(r.text, section) if l not in all_links]
        if not links:
            print(f"[warn] page {p + 1}: no circular links found (status {r.status_code}).")
            print("Response starts with:", r.text[:300].replace("\n", " "))
            break
        all_links.extend(links)
        print(f"[listing] page {p + 1}: +{len(links)} links")
    return all_links


def master_topic(url):
    """'.../master-circular-for-debenture-trustees-dts-_96073.html' -> 'debenture-trustees-dts'"""
    slug = url.rsplit("/", 1)[-1].rsplit("_", 1)[0].lower()
    return re.sub(r"^master-circular-(for|on)-(the-)?", "", slug).strip("-")


def latest_masters(links):
    """SEBI reissues a master circular every year or so. Keep only the newest of each topic (links are newest first).

    The same topic may or may not end in its short form ("debenture-trustees", "debenture-trustees-dts").
    """
    kept, topics = [], []
    for url in links:
        topic = master_topic(url)
        if any(f"{topic}-".startswith(f"{t}-") or f"{t}-".startswith(f"{topic}-") for t in topics):
            continue
        topics.append(topic)
        kept.append(url)
    return kept


def circular_id(url):
    m = re.search(r"_(\d+)\.html", url)
    return m.group(1) if m else None


def url_month(page_url):
    """'.../legal/circulars/mar-2025/...' -> (2025, 3); None if the URL has no month folder."""
    m = re.search(r"/([a-z]{3})-(\d{4})/", page_url or "", re.IGNORECASE)
    if not m or m.group(1).lower() not in MONTHS:
        return None
    return int(m.group(2)), MONTHS.index(m.group(1).lower()) + 1


def pick_date(text, page_url):
    """Publish date = first date on the page that falls in the URL's month.

    The first date alone is not safe: a title like "... dated May 15, 2024" comes before the real date.
    If the URL has a month but no date on the page matches it, return None instead of a wrong date.
    """
    dates = []
    for raw in re.findall(r"\b[A-Z][a-z]{2} \d{1,2}, \d{4}\b", text):
        try:
            dates.append(datetime.strptime(raw, "%b %d, %Y").date())
        except ValueError:                       # looks like a date but is not one, e.g. "Feb 31, 2025"
            continue
    month = url_month(page_url)
    if month:
        dates = [d for d in dates if (d.year, d.month) == month]
    return dates[0].isoformat() if dates else None


def parse_circular_page(html, page_url):
    soup = BeautifulSoup(html, "html.parser")

    title = soup.title.get_text(strip=True) if soup.title else ""
    title = re.sub(r"^SEBI\s*\|\s*", "", title)

    date_iso = pick_date(soup.get_text(" "), page_url)

    pdf_url = None
    for tag in soup.find_all(["a", "iframe", "embed", "object"]):
        for attr in ("href", "src", "data"):
            val = tag.get(attr)
            if val and ".pdf" in val.lower():
                f = re.search(r"file=(https?://[^&\s]+\.pdf)", val, re.IGNORECASE)
                pdf_url = f.group(1) if f else urljoin(page_url, val)
                break
        if pdf_url:
            break

    return title, date_iso, pdf_url


def load_done_ids():
    if not META_FILE.exists():
        return set()
    with open(META_FILE, encoding="utf-8") as f:
        return {json.loads(line)["id"] for line in f if line.strip()}


def main(limit, pages, master=False):
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    done = load_done_ids()
    links = get_listing_links(pages, MASTER_CIRCULARS if master else CIRCULARS)
    if master:
        links = latest_masters(links)
    print(f"Found {len(links)} circulars on listing, processing up to {limit}")

    saved = 0
    for page_url in links:
        if saved >= limit:
            break
        cid = circular_id(page_url)
        if not cid or cid in done:
            continue
        try:
            html = get(page_url).text
            time.sleep(DELAY)
            title, date_iso, pdf_url = parse_circular_page(html, page_url)
            if not date_iso:
                print(f"[warn] no date matching the URL month: {cid} {page_url}")
            if not pdf_url:
                print(f"[skip] no PDF found: {cid} {title[:50]}")
                continue

            pdf = download(pdf_url)
            time.sleep(DELAY)
            if not pdf.startswith(b"%PDF"):
                print(f"[skip] not a real PDF: {cid}")
                continue

            pdf_path = PDF_DIR / f"{cid}.pdf"
            pdf_path.write_bytes(pdf)

            reader = PdfReader(str(pdf_path))
            n_pages = len(reader.pages)
            sample = "".join((p.extract_text() or "") for p in reader.pages[:2])

            record = {
                "id": cid, "regulator": "SEBI", "title": title, "date": date_iso,
                "page_url": page_url, "pdf_url": pdf_url, "pdf_path": str(pdf_path),
                "pages": n_pages, "text_chars_first2pages": len(sample),
            }
            if master:
                record["type"] = "master"
            with open(META_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

            saved += 1
            flag = "" if len(sample) > 200 else "  <-- little text, maybe scanned (OCR needed)"
            print(f"[ok] {cid} | {date_iso} | {n_pages}p | {len(sample)} chars | {title[:55]}{flag}")
        except Exception as e:
            print(f"[error] {cid}: {e}")

    print(f"Done. Saved {saved} new circulars. Metadata: {META_FILE}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--pages", type=int, default=1)
    args = ap.parse_args()
    main(args.limit, args.pages)
