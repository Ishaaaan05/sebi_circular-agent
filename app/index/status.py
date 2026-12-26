"""Which circulars are now part of a master circular, and which newer circulars refer to a master circular.

    python -m app.index.status        # rebuild data/status.json and data/timelines.json (run after adding circulars)

No LLM is used. Both facts are read from the PDFs:
- a master circular ends with a list of the circulars it rescinds or replaces, with their numbers;
- a newer circular names the master circular it refers to, by number or by title and date.

A master circular replaces the listed circulars only for its own subject ("to the extent they relate to
Research Analysts"), so a listed circular can still apply to others. The notes shown to users say this.
"""
import json
import re
from datetime import date
from pathlib import Path

from app.index import timeline
from app.index.chunking import extract_pages

META_FILE = Path("data/metadata.jsonl")
STATUS_FILE = Path("data/status.json")
TEXT_DIR = Path("data/raw/text")        # text of each PDF, so only new circulars are read again

MONTH = "(?:January|February|March|April|May|June|July|August|September|October|November|December)"
ANY_DATE = re.compile(rf"\b(?:{MONTH}\s*\d{{1,2}}\s*,?\s*\d{{4}}|\d{{1,2}}[.\-/]\d{{1,2}}[.\-/]\d{{4}})")
LIST_HEAD = re.compile(r"list of (?:the )?(?:rescinded |superseded )?circulars|\bS(?:r|l)?\.? ?no\.? ?\.? ?.{0,25}circular", re.I)
REFERENCE = re.compile(r"\bCIR\s?/|/\s?CIR|/\s?I\s?/\s?\d{2,6}|/\s?20\d\d\s?/\s?\d", re.I)      # part of a circular number
NOT_TOPIC = {"master", "circular", "for", "on", "of", "the", "and", "or", "to", "an", "a", "with", "by", "framework"}


def own_number(text):
    """Number of a circular, e.g. 'SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/97'. It is printed before the date at the top."""
    head = text[:400]
    m = ANY_DATE.search(head)
    if not m:
        return None
    n = re.search(r"\b(?:SEBI|HO)\s?/.{8,90}$", head[:m.start()].strip())
    return n.group(0).strip() if n else None


def number_pattern(number):
    """Finds the number even if the PDF breaks it with spaces or hyphens ('2/P/CIR/2 020/147'), but not as
    the start of a longer one (2025/9 inside 2025/97)."""
    chars = re.findall(r"[A-Za-z0-9()]", number)
    return re.compile(r"(?<![A-Za-z0-9])" + r"[^A-Za-z0-9()]{0,3}".join(map(re.escape, chars)) + r"(?!\d)", re.I)


def rescinded_list(pages):
    """Text of the list of replaced circulars: the last run of pages that starts with a list heading and
    keeps naming circulars. References in the body and footnotes are not part of it."""
    runs, current = [], None
    for i, (_, text) in enumerate(pages):
        refs = len(REFERENCE.findall(text))
        next_refs = len(REFERENCE.findall(pages[i + 1][1])) if i + 1 < len(pages) else 0
        if current is not None and refs:
            current.append(text)
        elif i > 2 and LIST_HEAD.search(text) and (refs >= 2 or next_refs >= 3):
            current = [text]
            runs.append(current)
        else:
            current = None
    return " ".join(runs[-1]) if runs else ""


def listed_with_short_year(number, day, listed):
    """The list can cut the last year of a number: '.../I/1796/20 dated January 02, 2026' (circular 98831). Then the
    rest of the number and the date must both match. Only for numbers that end with the year: the part before it is unique."""
    m = re.fullmatch(r"(.+/I/\d+)/(20\d\d)", number)
    if not m:
        return False
    cut = re.compile(number_pattern(m[1]).pattern + r"\s?/\s?\d{0,3}(?!\d)\s*(?:dated)?\s*" + _date_forms(day).pattern, re.I)
    return bool(cut.search(listed))


def _date_forms(iso):
    d = date.fromisoformat(iso)
    return re.compile(rf"{d.strftime('%B')}\s*0?{d.day}\s*,?\s*{d.year}")


def _topic(title):
    title = re.sub(r"\(.*?\)", " ", title).lower()
    return {w for w in re.findall(r"[a-z]+", title) if w not in NOT_TOPIC}


def refers_to(text, master, number, same_day):
    """True if the text names this master circular. If several were issued the same day, the subject must match too."""
    if number and number_pattern(number).search(text):
        return True
    day = _date_forms(master["date"])
    for m in re.finditer(r"master\s*circular", text, re.I):
        window = text[m.start():m.end() + 260]
        found = day.search(window)
        if not found:
            continue
        if not same_day:
            return True
        between = window[:found.end() + 80].lower()
        if all(re.search(rf"\b{w}", between) for w in _topic(master["title"])):
            return True
    return False


def find_links(records, pages):
    """records: metadata rows. pages: {id: [(page number, text), ...]}. Returns {"covered": ..., "later": ...}."""
    text = {cid: " ".join(t for _, t in p) for cid, p in pages.items()}
    number = {cid: own_number(t) for cid, t in text.items()}
    masters = [r for r in records if r.get("type") == "master" and r.get("date") and r["id"] in pages]
    others = [r for r in records if r.get("type") != "master" and r.get("date") and r["id"] in pages]
    covered, later = {}, {}
    for m in masters:
        listed = rescinded_list(pages[m["id"]])
        same_day = sum(x["date"] == m["date"] for x in masters) > 1
        for r in others:
            if r["date"] <= m["date"]:
                own = number[r["id"]]
                if own and (number_pattern(own).search(listed) or listed_with_short_year(own, r["date"], listed)):
                    covered.setdefault(r["id"], []).append(m["id"])
            elif refers_to(text[r["id"]], m, number[m["id"]], same_day):
                later.setdefault(m["id"], []).append(r["id"])
    return {"covered": covered, "later": later}


def cached_pages(rec):
    pdf, saved = Path(rec["pdf_path"].replace("\\", "/")), TEXT_DIR / f"{rec['id']}.json"
    if saved.exists() and saved.stat().st_mtime >= pdf.stat().st_mtime:
        return json.loads(saved.read_text(encoding="utf-8"))
    pages = extract_pages(str(pdf))
    TEXT_DIR.mkdir(parents=True, exist_ok=True)
    saved.write_text(json.dumps(pages, ensure_ascii=False), encoding="utf-8")
    return pages


def build():
    records = _read_records()
    pages = {}
    print(f"Reading {len(records)} PDFs (slow only the first time)", flush=True)
    for n, r in enumerate(records, start=1):
        if n % 25 == 0:
            print(f"  {n}/{len(records)}", flush=True)
        try:
            pages[r["id"]] = cached_pages(r)
        except Exception as e:
            print(f"[skip] {r['id']}: {e}")
    links = find_links(records, pages)
    STATUS_FILE.write_text(json.dumps(links, indent=1) + "\n", encoding="utf-8")
    print(f"{len(links['covered'])} circulars are now covered by a master circular, "
          f"{sum(map(len, links['later'].values()))} newer circulars refer to one. Saved to {STATUS_FILE}")

    text = {cid: " ".join(t for _, t in p) for cid, p in pages.items()}
    numbers = {r["id"]: own_number(text[r["id"]]) for r in records if r["id"] in text and r.get("type") != "master"}
    patterns = {cid: number_pattern(n) for cid, n in numbers.items() if n}
    history = timeline.build([r for r in records if r["id"] in text], text, patterns, links)
    timeline.TIMELINES_FILE.write_text(json.dumps(history, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(history['timelines'])} rule histories. Saved to {timeline.TIMELINES_FILE}")


def _read_records():
    if not META_FILE.exists():
        return []
    return [json.loads(line) for line in META_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]


def master_ids():
    return {r["id"] for r in _read_records() if r.get("type") == "master"}


def moved_after_master(master_id):
    """Newer circulars that moved a deadline of this master circular."""
    if not STATUS_FILE.exists():
        return []
    newer = json.loads(STATUS_FILE.read_text(encoding="utf-8"))["later"].get(master_id, [])
    if not newer:
        return []
    title = {r["id"]: r["title"] for r in _read_records()}
    return [c for c in newer if c in title and timeline.kind(title[c]) == "moved"]


def notes(circular_ids):
    """{circular id: {"covered_by": [master], "newer": [circular]}} for the circulars found for one question.

    A master circular can have many newer circulars, so only those also found for this question are given.
    """
    if not STATUS_FILE.exists():
        return {}
    links = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
    info = {r["id"]: {"id": r["id"], "title": r["title"], "date": r["date"], "url": r["page_url"]} for r in _read_records()}
    out = {}
    for cid in set(circular_ids):
        covered = [info[m] for m in links["covered"].get(cid, []) if m in info]
        newer = [info[c] for c in links["later"].get(cid, []) if c in info and c in circular_ids]
        if covered or newer:
            out[cid] = {"covered_by": covered, "newer": sorted(newer, key=lambda c: c["date"], reverse=True)}
    return out


if __name__ == "__main__":
    build()
