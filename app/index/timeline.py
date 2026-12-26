"""The history of a rule: which circular started it, moved its deadline, changed it or replaced it.

Built by `python -m app.index.status` together with the out-of-date notes, and saved in data/timelines.json.
No LLM is used. A circular is linked to an earlier one only if it names it, by number or by date and subject.
"""
import calendar
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

TIMELINES_FILE = Path("data/timelines.json")

MONTHS = ("Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|"
          "Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?")
# "August 08, 2025", also with a footnote mark glued to the year ("July 30, 20253"), or "7th September 2026"
DAY = re.compile(rf"\b(?:({MONTHS})\s*(\d{{1,2}})\s*,?\s*(20\d\d)|(\d{{1,2}})(?:st|nd|rd|th)?\s+({MONTHS})\s*,?\s*(20\d\d))")
STOP = set("""a an and as at by for from in into is it its of on or other the their through to under via vide with sebi
circular circulars dated framework respect regard relating related certain provisions implementation compliance timeline
timelines extension further review ease doing business investment measures securities market regulations regulation
norms new revised revision clarification clarifications modification modifications amendment addendum guidelines""".split())
MOVED = re.compile(r"\bexten(?:sion|ded?|ding)\b|\bdefer|relaxation in (?:the )?timeline", re.I)
CLARIFIED = re.compile(r"\bclarif|\bfaqs?\b|frequently asked|compliance guidelines", re.I)
CHANGED = re.compile(r"\bmodif|\bamend|\baddendum|\brevis|\breview|\brelax|\brationalis|\bupdat", re.I)
REPLACES = re.compile(r"supersed|rescind|stands? withdrawn", re.I)
EARLY = 1600            # a circular names the rule it continues in its first paragraphs
OPENING = 500           # a circular that carries out one clause of an older one names it in its first sentence


def words(text):
    """Subject words, singular, so that 'Funds' matches 'fund'."""
    return {w[:-1] if len(w) > 4 and w.endswith("s") else w
            for w in re.findall(r"[a-z]{3,}", text.lower()) if w not in STOP}


def to_iso(match):
    month, day, year, day2, month2, year2 = match.groups()
    try:
        return datetime.strptime(f"{(month or month2)[:3]} {day or day2} {year or year2}", "%b %d %Y").date().isoformat()
    except ValueError:
        return None


def kind(title):
    """What a later circular did to the rule, from its title."""
    if MOVED.search(title):
        return "moved"
    if CLARIFIED.search(title):
        return "clarified"
    if CHANGED.search(title):
        return "changed"
    return "followed"


def _overlap(a, b):
    return len(words(a) & words(b))


def _by_date(rec, text, same_day):
    """Earlier circulars named only by date: [(record, position)]. The subject decides if several share the date."""
    found = {}
    for m in DAY.finditer(text, 300):
        day = to_iso(m)
        if not day or day >= rec["date"] or day not in same_day:
            continue
        before = text[max(0, m.start() - 130):m.start()]
        if not re.search(r"circular|/20\d\d|\bvide\b", before, re.I) or re.search(r"master\s*circular[^.;]*$", before, re.I):
            continue
        near = rec["title"] + " " + text[max(0, m.start() - 350):m.end() + 200]
        scored = sorted(((_overlap(c["title"], near) / max(1, len(words(c["title"]))), c["id"]) for c in same_day[day]), reverse=True)
        if scored[0][0] >= .5 and (len(scored) == 1 or scored[0][0] > scored[1][0]):
            found.setdefault(scored[0][1], m.start())
    return found


def find_edges(records, text, patterns):
    """[(newer id, older id, replaces)]: the newer circular continues, moves, changes or replaces the older one."""
    normal = sorted((r for r in records if r.get("type") != "master" and r.get("date")), key=lambda r: r["date"])
    by_id = {r["id"]: r for r in normal}
    same_day = {}
    for r in normal:
        same_day.setdefault(r["date"], []).append(r)
    edges = []
    # two circulars that each move the deadline of the same older circular, named by its date in both titles
    moved = [(r, {to_iso(m) for m in DAY.finditer(r["title"])} - {None}) for r in normal if kind(r["title"]) == "moved"]
    for i, (a, days_a) in enumerate(moved):
        edges += [(b["id"], a["id"], False) for b, days_b in moved[i + 1:] if days_a & days_b and a["date"] < b["date"]]
    for r in normal:
        t = text.get(r["id"], "")
        found = _by_date(r, t, same_day)
        for old in normal:
            if old["date"] >= r["date"]:
                break
            m = patterns[old["id"]].search(t) if patterns.get(old["id"]) else None
            if m:
                found[old["id"]] = m.start()
        for old_id, at in found.items():
            around = t[max(0, at - 700):at + 350]
            replaces = bool(REPLACES.search(around)) and at > EARLY
            same_subject = _overlap(r["title"], by_id[old_id]["title"]) >= 2
            carries_out = at <= OPENING and re.match(r"implementation of\b", r["title"].strip(), re.I)
            if replaces or carries_out or (at <= EARLY and (same_subject or kind(r["title"]) != "followed")) or (same_subject and at <= 2 * EARLY):
                edges.append((r["id"], old_id, replaces))
    return edges


def groups(edges):
    parent = {}

    def root(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            x = parent[x]
        return x
    for a, b, _ in edges:
        parent[root(a)] = root(b)
    out = {}
    for x in parent:
        out.setdefault(root(x), []).append(x)
    return list(out.values())


def sentences(text):
    text = re.sub(r"\s+", " ", text)
    return [s.strip() for s in re.split(r"(?<=[a-z)\d”\"’][.;:])(?<!w\.e\.f\.)(?<!i\.e\.)\s+(?=[A-Z(\d“])", text)]


WHEN = re.compile(r"come into (?:force|effect)|with effect from|effective from|on or before|not later than|latest by|"
                  r"\bexten(?:d|ded|sion)\b|\bdefer|\btill\b|\buntil\b|\bupto\b|\bup to\b|\bby\s+(?=[A-Z][a-z]+ \d)|"
                  r"applicable from|\bw\.?e\.?f\b", re.I)
# "This special window shall be open ... from February 05, 2026 to February 04, 2027"
WINDOW = re.compile(r"\b(?:open|window|available)\b", re.I)
# the sentence that sets a new date, not the one that recalls the old date
DECIDED = re.compile(r"decided to (?:extend|defer|grant)|extension is granted|stands? deferred|now come into|"
                     r"decided that .{0,250}come into|now be (?:applicable|effective)", re.I)
STARTS = re.compile(r"(?:circular|provisions?|modifications?|framework)\b.{0,200}?(?:come into (?:force|effect)|"
                    r"be implemented|be applicable|be effective)", re.I)
AT_ONCE = re.compile(r"immediate effect|effect immediately|from the date of (?:this|the|its) (?:circular|issu)", re.I)
RECALLS = re.compile(r"\bvide\b|\bwere to\b|\bwas to\b|\bhad been\b|\bwas (?:further )?(?:extended|deferred)|\bwas decided\b|were required to", re.I)
REFERENCE_START = re.compile(r"^[A-Z\d\-]{2,}[/\-]\S*/")       # a sentence cut at a circular number, "HO/47/11 dated ..."
LATER = re.compile(r"to be notified|at a later date|be notified (?:separately|later)|until further notice", re.I)


def _dates_from(sentence, start, published):
    found = [to_iso(m) for m in DAY.finditer(sentence, start)]
    return [d for d in found if d and d >= published]


def moves(rec, text):
    """Rows of an "Existing timeline / New timeline" table: [{"old", "new", "text": the requirement}]."""
    if kind(rec["title"]) != "moved" or not re.search(r"new (?:timeline|date)", text, re.I):
        return []
    days, out, row_start = list(DAY.finditer(text)), [], 0
    for a, b in zip(days, days[1:]):
        old, new = to_iso(a), to_iso(b)
        if not old or not new or b.start() - a.end() > 14 or new <= max(old, rec["date"]):
            continue
        row = re.split(r"new (?:timeline|date)", text[row_start:a.start()], flags=re.I)[-1]
        row = re.sub(r"^\s*(?:[a-z]|\d{1,2})\.?\s+", "", re.sub(r"\s+", " ", row)).strip()
        out.append({"old": old if old > rec["date"] else None, "new": new, "text": row[-300:]})
        row_start = b.end()
    return out


def points(rec, text):
    """What this circular says about dates: at most 2 of {"date", "tba", "text"}. `tba`: SEBI will announce the date."""
    all_sentences, out = sentences(text), []
    for n, s in enumerate(all_sentences):
        m = DECIDED.search(s)
        if not m or len(s) > 900 or re.search(r"\bwas decided\b", s):
            continue
        days = _dates_from(s, m.start(), rec["date"])
        tba = bool(LATER.search(s))
        if not days:                                     # "extended by six months. Accordingly, ... by October 27, 2026."
            for following in all_sentences[n + 1:n + 3]:
                tba = tba or bool(LATER.search(following))
                days = _dates_from(following, 0, rec["date"]) if WHEN.search(following) and not tba else []
                if days:
                    s = following
                    break
        out.append({"date": days[-1] if days and not tba else None, "tba": tba, "text": s})
    if not out:
        for s in all_sentences:
            if len(s) > 600 or not STARTS.search(s) or RECALLS.search(s):
                continue
            days = _dates_from(s, 0, rec["date"])
            if days or AT_ONCE.search(s):
                out.append({"date": days[0] if days else rec["date"], "tba": False, "text": s})
    if not out:
        last = {s: d for d, s in key_dates(rec, text)}   # one entry per sentence, with its last date
        out = [{"date": d, "tba": False, "text": s} for s, d in last.items()]
    seen, unique = set(), []
    for p in out:
        if p["text"] not in seen:
            seen.add(p["text"])
            unique.append(p)
    return unique[:2]


def date_sentences(rec, text):
    """{date: [sentences]} for every date after the publish date that a sentence gives as a start or a deadline.
    Sentences that only recall an earlier circular are left out."""
    found = {}
    for s in sentences(text):
        if len(s) > 600 or not (WHEN.search(s) or WINDOW.search(s)) or RECALLS.search(s) or REFERENCE_START.search(s):
            continue
        previous = 0
        for m in DAY.finditer(s):
            day = to_iso(m)
            window = previous and WINDOW.search(s) and re.fullmatch(r"\s*(?:to|till|until|up\s?to)\s*", s[previous:m.start()])
            if day and day > rec["date"] and (window or WHEN.search(s[max(previous, m.start() - 60):m.end()])):
                if s not in found.setdefault(day, []):
                    found[day].append(s)
            previous = m.end()
    return found


NUMBERS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), start=1)}
NUMBERS |= {"fifteen": 15, "eighteen": 18, "twenty": 20, "thirty": 30, "forty-five": 45, "sixty": 60, "ninety": 90}
# "within three (3) months from the date of issuance of this circular"
PERIOD = re.compile(rf"\b(\d{{1,3}}|{'|'.join(NUMBERS)})\s*(?:\(\s*[\w\s-]+\)\s*)?(day|week|month|year)s?\s+(?:from|of|after)\s+(?:the\s+)?"
                    r"(?:(?:date\s+of\s+)?(?:the\s+)?(?:issue|issuance|publication)(\s+of\s+(?:this|the)\s+circular)?\b|"
                    r"(?:date\s+of\s+)?(this\s+circular))", re.I)
OWN = re.compile(r"\bprovisions? of (?:this|the) circular shall|\bthis circular shall", re.I)


def add_period(day, count, unit):
    d = date.fromisoformat(day)
    if unit in ("day", "week"):
        return (d + timedelta(days=count * (7 if unit == "week" else 1))).isoformat()
    months = d.year * 12 + d.month - 1 + count * (12 if unit == "year" else 1)
    year, month = months // 12, months % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1])).isoformat()


def counted_dates(rec, text):
    """{date: [sentences]} for deadlines given only as a period ("within 90 days from the date of issuance"), counted
    from the publish date. SEBI itself sometimes counts a day or two differently, so these are shown as "about"."""
    found = {}
    for s in sentences(text):
        if len(s) > 600 or RECALLS.search(s) or REFERENCE_START.search(s) or _dates_from(s, 0, rec["date"]):
            continue
        for m in PERIOD.finditer(s):
            if m[3] or m[4] or OWN.search(s):            # not "from the date of issuance of observations by SEBI"
                count = int(m[1]) if m[1].isdigit() else NUMBERS[m[1].lower()]
                day = add_period(rec["date"], count, m[2].lower())
                if s not in found.setdefault(day, []):
                    found[day].append(s)
    return found


def key_dates(rec, text):
    """[(date, sentence)]: the shortest sentence for each date of date_sentences."""
    return sorted((day, min(found, key=len)) for day, found in date_sentences(rec, text).items())


GENERIC = {"requirement", "under", "phase", "clause", "existing", "shall", "date", "effective", "within", "year"}


def _clause(sentence, text):
    """Number of the paragraph a sentence is in: '11.2.1', or None."""
    text = re.sub(r"\s+", " ", text)
    numbers = re.findall(r"(?<!\d)(?<!\.)(\d{1,2}(?:\.\d{1,2})+)\.?\s+(?=[A-Z])", text[:text.find(sentence) + 15])
    return numbers[-1] if numbers else None


def not_moved(found, requirements, title, text=""):
    """Sentences about something else than the requirements in a table of moved deadlines. The table moves only
    those: other duties of the same circular keep the old date. A requirement is recognised by its words (words of
    the circular's title do not count) or by the clause it names ("Clause 11.2.1 of the MB Circular")."""
    moved = words(" ".join(requirements)) - words(title) - GENERIC
    clauses = set(re.findall(r"\bclause\s+(\d+(?:\.\d+)+)", " ".join(requirements), re.I))
    return [s for s in found if not words(s) & moved and not (clauses and _clause(s, text) in clauses)]


PREFIX = re.compile(r"^(?:further )?(?:extension|deferment) (?:of|towards) (?:timelines? )?(?:for |of |with respect to )?"
                    r"(?:mandatory )?(?:implementation of )?(?:provisions of )?", re.I)


def _through_master(records, text, links):
    """A deadline can be moved again by a circular that names only the master circular. It continues the listed
    circular that set the date it moves: [(newer id, older id, False)]."""
    by_id = {r["id"]: r for r in records}
    listed = {}
    for cid, masters in links["covered"].items():
        for m in masters:
            listed.setdefault(m, []).append(cid)
    out = []
    for m, newer in links["later"].items():
        for n in newer:
            if kind(by_id[n]["title"]) != "moved":
                continue
            recalled = {to_iso(d) for d in DAY.finditer(text[n])} - {by_id[n]["date"], None}
            for cid in listed.get(m, []):
                row = moves(by_id[cid], text[cid])
                if recalled & {x["new"] for x in row}:
                    out.append((n, cid, False))
    return out


def build(records, text, patterns, links):
    """{"timelines": [...newest change first...], "dates": [...]}. links: result of status.find_links."""
    by_id = {r["id"]: r for r in records}
    edges = find_edges(records, text, patterns) + _through_master(records, text, links)
    replaced = {old: new for new, old, replaces in edges if replaces}
    timelines, outdated, partly, extended = [], set(), {}, set()      # partly: {(id, date): requirements that a table moved}
    for group in groups(edges):
        rows = sorted((by_id[i] for i in group), key=lambda r: (r["date"], r["id"]))
        steps = []
        for n, r in enumerate(rows):
            k = kind(r["title"])
            steps.append({"id": r["id"], "title": _tidy(r["title"]), "date": r["date"], "url": r["page_url"],
                          "kind": "started" if n == 0 and k in ("followed", "changed") else k,
                          "replaced_by": replaced.get(r["id"]), "no_text": not text.get(r["id"], "").strip(),
                          "points": points(r, text.get(r["id"], "")), "moves": moves(r, text.get(r["id"], ""))})
            if k == "moved":                             # a date that a later circular recalls and moves is out of date
                recalled = {to_iso(d) for d in DAY.finditer(text.get(r["id"], ""))}
                new = {p["date"] for p in steps[-1]["points"]} | {m["new"] for m in steps[-1]["moves"]}
                table = {}
                for m in steps[-1]["moves"]:
                    table.setdefault(m["old"], []).append(m["text"])
                extended |= {older["id"] for older in rows[:n]}
                for older in rows[:n]:
                    for d in recalled - new - {None}:
                        if d in table:
                            partly.setdefault((older["id"], d), []).extend(table[d])
                        else:
                            outdated.add((older["id"], d))
        names = [s["title"] for s in steps if s["kind"] != "moved"]
        title = names[0] if names else PREFIX.sub("", steps[-1]["title"])
        timelines.append({"id": rows[0]["id"], "title": title[:1].upper() + title[1:],
                          "starts_earlier": steps[0]["kind"] in ("moved", "clarified"), "steps": steps})
    timelines.sort(key=lambda t: t["steps"][-1]["date"], reverse=True)

    dates = []
    for r in records:
        if r.get("type") == "master" or not r.get("date") or r["id"] in replaced:
            continue
        found = dict(key_dates(r, text.get(r["id"], "")))
        for d, all_found in date_sentences(r, text.get(r["id"], "")).items():
            if (r["id"], d) in partly:
                found[d] = " / ".join(not_moved(all_found, partly[r["id"], d], r["title"], text[r["id"]]))
        for m in moves(r, text.get(r["id"], "")):
            found[m["new"]] = m["text"] if m["new"] not in found else found[m["new"]] + " / " + m["text"]
        dates += [{"date": d, "text": s, "id": r["id"]} for d, s in found.items() if s and (r["id"], d) not in outdated]
        if r["id"] not in extended:                      # a period may have been extended without naming its last day
            dates += [{"date": d, "text": " / ".join(s), "id": r["id"], "about": True}
                      for d, s in counted_dates(r, text.get(r["id"], "")).items() if d not in found]
    dates.sort(key=lambda d: (d["date"], d["id"]))
    return {"timelines": timelines, "dates": dates}


_saved = {"path": None, "mtime": None, "data": None}


def load():
    """data/timelines.json, read again only when the file changes."""
    if not TIMELINES_FILE.exists():
        return {"timelines": [], "dates": []}
    mtime = TIMELINES_FILE.stat().st_mtime
    if (_saved["path"], _saved["mtime"]) != (TIMELINES_FILE, mtime):
        _saved.update(path=TIMELINES_FILE, mtime=mtime, data=json.loads(TIMELINES_FILE.read_text(encoding="utf-8")))
    return _saved["data"]


def history(circular_id):
    """{"id", "steps", "latest"} of the timeline this circular is in, or None. `latest` is None if it is the newest."""
    for t in load()["timelines"]:
        ids = [s["id"] for s in t["steps"]]
        if circular_id in ids:
            last = t["steps"][-1]
            latest = None if last["id"] == circular_id else {k: last[k] for k in ("id", "title", "date", "url")}
            return {"id": t["id"], "steps": len(ids), "latest": latest}
    return None


def later_steps(circular_id):
    """Steps of the rule history that come after this circular, oldest first."""
    for t in load()["timelines"]:
        ids = [s["id"] for s in t["steps"]]
        if circular_id in ids:
            return t["steps"][ids.index(circular_id) + 1:]
    return []


def date_facts(circular_id):
    """Sentences of this circular that set a date or deadline: [{"find": text as in the PDF, "text": text to show}]."""
    saved, out = load(), {}
    for t in saved["timelines"]:
        for s in t["steps"]:
            if s["id"] == circular_id:
                for m in s["moves"]:
                    out[m["text"]] = f"{m['text']}: " + (f"{m['old']} is moved to {m['new']}" if m["old"] else f"new date {m['new']}")
                for p in s["points"]:
                    out[p["text"]] = p["text"]
    for d in saved["dates"]:
        if d["id"] == circular_id:
            for text in d["text"].split(" / "):
                note = f" (about {d['date']}, counted from the publish date)" if d.get("about") else ""
                out.setdefault(text, text + note)
    return [{"find": find, "text": text} for find, text in out.items()]


def _tidy(title):
    return re.sub(r"\s+", " ", title).strip()
