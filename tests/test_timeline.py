import json

import pytest
from fastapi.testclient import TestClient

import app.api.main as main
import app.index.answer as answer_mod
import app.index.status as status
import app.index.timeline as timeline

NO_LINKS = {"covered": {}, "later": {}}


def rec(cid, day, title, **extra):
    return {"id": cid, "title": title, "date": day, "page_url": f"https://x/{cid}", **extra}


def build(items, links=NO_LINKS):
    """items: [(record, text)]"""
    records, text = [r for r, _ in items], {r["id"]: t for r, t in items}
    numbers = {cid: status.own_number(t) for cid, t in text.items()}
    return timeline.build(records, text, {c: status.number_pattern(n) for c, n in numbers.items() if n}, links)


def steps(result):
    return [[(s["id"], s["kind"]) for s in t["steps"]] for t in result["timelines"]]


BASE = (rec("base", "2026-06-15", "Norms for Price Bands of Exchange Traded Funds"),
        "CIRCULAR HO/1/2/3(4)2026-X/I/11/2026 June 15, 2026 To, All Exchanges. "
        "The provisions of the circular shall come into effect from 1st September, 2026.")
# wording of circular 104094
EXTENSION = (rec("ext", "2026-08-28", "Extension of timeline for implementation of norms for Price Bands of Exchange Traded Funds"),
             "CIRCULAR HO/1/2/3(5)2026-X/I/12/2026 August 28, 2026 To, All Exchanges. SEBI vide Circular No. "
             "HO/1/2/3(4)2026-X/I/11/2026 dated June 15, 2026 provided norms. The provisions of the circular were to come "
             "into effect from 1st September 2026. It has been decided to extend the timeline for implementation of the said "
             "circular. The circular shall now come into effect from 7th September 2026.")


def test_dates_in_all_formats():
    for text in ("September 07, 2026", "7th September 2026", "Sept 7, 2026", "September 7, 20263"):       # last: footnote mark
        assert timeline.to_iso(timeline.DAY.search(text)) == "2026-09-07"
    assert timeline.to_iso(timeline.DAY.search("February 31, 2026")) is None


def test_extension_is_linked_and_the_old_date_is_not_coming_up():
    result = build([BASE, EXTENSION])
    assert steps(result) == [[("base", "started"), ("ext", "moved")]]
    assert [p["date"] for p in result["timelines"][0]["steps"][1]["points"]] == ["2026-09-07"]
    assert [(d["id"], d["date"]) for d in result["dates"]] == [("ext", "2026-09-07")]


def test_unrelated_circulars_are_not_linked():
    other = (rec("other", "2026-09-10", "Reporting by Custodians"),
             "CIRCULAR HO/9/9/9(9)2026-X/I/99/2026 September 10, 2026 To, All Custodians. " + "Text. " * 700 +
             "See circular HO/1/2/3(4)2026-X/I/11/2026 dated June 15, 2026.")
    assert build([BASE, other])["timelines"] == []


def test_link_by_date_needs_the_subject_and_ignores_master_circulars():
    a = (rec("a", "2025-09-10", "Revised regulatory framework for Angel Funds"), "x September 10, 2025")
    b = (rec("b", "2025-09-10", "Ease of compliances for FPIs investing in Government Securities"), "x September 10, 2025")
    c = (rec("c", "2025-10-15", "Relaxation in timeline for disclosure of allocation by Angel Funds"),
         "CIRCULAR October 15, 2025 " + "To, All Funds. " * 20 + "SEBI vide Circular dated September 10, 2025 prescribed the framework for Angel Funds.")
    assert steps(build([a, b, c])) == [[("a", "started"), ("c", "moved")]]
    m = (c[0], c[1].replace("vide Circular dated", "vide Master Circular dated"))
    assert build([a, b, m])["timelines"] == []


MOVED = rec("m", "2025-12-11", "Deferment of timeline for Nomination")


def one_point(text):
    return [(p["date"], p["tba"]) for p in timeline.points(MOVED, text)]


def test_new_date_not_announced_yet():
    # circular 98314: December 15, 2025 is the old date
    assert one_point("It has been decided to defer the timeline from December 15, 2025 to a further date to be notified separately.") \
        == [(None, True)]
    # circular 97551
    assert one_point("It has been decided to extend the timeline for QSBs. Further guidance shall be intimated at a later date.") \
        == [(None, True)]


def test_date_in_the_next_sentence_and_recalled_dates():
    # circular 101152
    assert one_point("It has been decided to grant additional six months. Accordingly, the provisions shall be implemented "
                     "by October 27, 2026.") == [("2026-10-27", False)]
    assert one_point("Vide circular dated April 29, 2025, it was decided to extend the timeline to January 01, 2026.") == []


# circular 102083
TABLE = ("The timelines shall be as under: S. no. Requirement Existing Timeline New Timeline a. Transfer of activities "
         "July 03, 2026 December 31, 2026 c. Net worth requirements - Phase I January 02, 2027 March 31, 2027")
MB = (rec("mb", "2026-01-02", "Requirements for Merchant Bankers"),
      "CIRCULAR HO/5/5/5(5)2026-X/I/55/2026 January 02, 2026 To, All Merchant Bankers. Existing MBs shall comply with the net "
      "worth requirement on or before January 02, 2027.")
MB_MOVED = (rec("mb2", "2026-06-11", "Extension of timelines for certain provisions for Merchant Bankers"),
            "CIRCULAR HO/5/5/5(6)2026-X/I/56/2026 June 11, 2026 To, All Merchant Bankers. SEBI issued Circular No. "
            "HO/5/5/5(5)2026-X/I/55/2026 dated January 02, 2026. " + TABLE)


def test_table_of_old_and_new_deadlines():
    assert timeline.moves(MB_MOVED[0], MB_MOVED[1]) == [
        {"old": "2026-07-03", "new": "2026-12-31", "text": "Transfer of activities"},
        {"old": "2027-01-02", "new": "2027-03-31", "text": "Net worth requirements - Phase I"}]
    dates = [(d["id"], d["date"]) for d in build([MB, MB_MOVED])["dates"]]
    assert dates == [("mb2", "2026-12-31"), ("mb2", "2027-03-31")]                # not January 02, 2027


def test_duties_that_the_table_does_not_move_keep_their_date():
    # circular 98831: certification was also due on January 02, 2027, and circular 102083 did not move it
    duty = "An existing employee shall obtain requisite certification within one year, i.e., on or before January 02, 2027."
    limit = "Existing MBs shall comply with the underwriting limit by January 02, 2028."
    dates = build([(MB[0], f"{MB[1]} {duty} {limit}"), MB_MOVED])["dates"]
    assert [(d["date"], d["text"]) for d in dates if d["id"] == "mb"] == [("2027-01-02", duty), ("2028-01-02", limit)]


def test_all_duties_of_a_date_that_was_moved_without_a_table_are_dropped():
    duty = "An existing employee shall obtain requisite certification on or before 1st September, 2026."
    result = build([(BASE[0], f"{BASE[1]} {duty}"), EXTENSION])
    assert [(d["id"], d["date"]) for d in result["dates"]] == [("ext", "2026-09-07")]


def test_a_duty_is_recognised_by_the_clause_that_the_table_names():
    # circular 98831, para 11.2.1: the table of circular 102083 calls it "Transfer of activities ... Clause 11.2.1"
    text = ("11.2.1. The activities shall be ring-fenced. The segregation shall be done on or before July 03, 2026. "
            "11.2.2. A report shall be sent on or before July 03, 2026.")
    found = timeline.date_sentences(MB[0], text)["2026-07-03"]
    left = timeline.not_moved(found, ["Transfer of activities in terms of Clause 11.2.1 of the MB Circular"], "", text)
    assert len(left) == 1 and "A report shall be sent" in left[0]


def test_wef_and_a_window_give_a_date():
    r = rec("w", "2026-01-30", "Special window")
    assert timeline.key_dates(r, "The NAV shall be used as the base price w.e.f. April 01, 2027. Next.")[0][0] == "2027-04-01"
    # circular 99411
    window = "This special window shall be open for a period of one year from February 05, 2026 to February 04, 2027."
    assert [d for d, _ in timeline.key_dates(r, window)] == ["2027-02-04"]


@pytest.mark.parametrize("sentence, day", [
    ("The provisions of this circular shall come into force, within 90 days from the date of issuance.", "2027-03-23"),
    ("The intermediary shall within three (3) months from the date of issuance of this circular, inform KRAs.", "2027-03-23"),
    ("It shall take effect after a period of two years from the date of this circular.", "2028-12-23"),
    ("A public issue may be opened within twelve months from the date of issuance of observations by SEBI.", None),
    ("Report within five working days from the date of account closure of a client.", None),
    ("It shall be implemented within 3 months from date of issuance of this circular i.e. by March 21, 2027.", None),   # has a date
])
def test_date_counted_from_a_period(sentence, day):
    r = rec("p", "2026-12-23", "Framework for deployment of funds")
    assert list(timeline.counted_dates(r, sentence)) == ([day] if day else [])


def test_month_end_and_label():
    assert timeline.add_period("2026-12-31", 2, "month") == "2027-02-28"
    [d] = build([(rec("p", "2026-12-23", "Framework"), "This circular shall come into force after 45 days from the date of issuance.")])["dates"]
    assert (d["date"], d["about"]) == ("2027-02-06", True)


def test_deadline_moved_again_by_a_circular_that_names_only_the_master_circular():
    # circular 106170 names the Merchant Bankers master circular, which lists circular 102083
    again = (rec("mb3", "2026-12-09", "Extension of timelines for Separate Business Unit"),
             "CIRCULAR HO/6/6/6(6)2026-X/I/66/2026 December 09, 2026 In terms of the Master Circular, MBs were required to "
             "comply by December 31, 2026. Grant an additional period of six months i.e. up to June 30, 2027 to MBs.")
    result = build([MB, MB_MOVED, again], {"covered": {"mb2": ["MASTER"]}, "later": {"MASTER": ["mb3"]}})
    assert steps(result) == [[("mb", "started"), ("mb2", "moved"), ("mb3", "moved")]]
    assert [(d["id"], d["date"]) for d in result["dates"]] == [("mb2", "2027-03-31"), ("mb3", "2027-06-30")]


def test_replaced_circular_has_no_coming_dates():
    new = (rec("new", "2026-08-01", "Modified norms for Price Bands of Exchange Traded Funds"),
           "CIRCULAR HO/1/2/3(9)2026-X/I/19/2026 August 01, 2026 " + "Text of the new norms. " * 90 +
           "This circular supersedes the earlier circulars: HO/1/2/3(4)2026-X/I/11/2026 dated June 15, 2026")
    result = build([BASE, new])
    assert result["timelines"][0]["steps"][0]["replaced_by"] == "new"
    assert result["dates"] == []


def test_scanned_circular_is_marked():
    scan = (rec("scan", "2026-07-31", "Extension of timelines for Price Bands of Exchange Traded Funds"), "")
    later = (EXTENSION[0], EXTENSION[1] + " Reference: circular HO/x/I/7/2026 July 31, 2026 Extension of timelines for Price Bands")
    marks = {s["id"]: s["no_text"] for s in build([BASE, scan, later])["timelines"][0]["steps"]}
    assert marks == {"base": False, "scan": True, "ext": False}


@pytest.fixture
def saved(monkeypatch, tmp_path):
    path, meta = tmp_path / "timelines.json", tmp_path / "metadata.jsonl"
    result = build([BASE, EXTENSION])
    result["dates"].append({"date": "2999-01-01", "text": "By January 01, 2999.", "id": "base"})
    path.write_text(json.dumps(result), encoding="utf-8")
    meta.write_text("".join(json.dumps(r) + "\n" for r in (BASE[0], EXTENSION[0])), encoding="utf-8")
    monkeypatch.setattr(timeline, "TIMELINES_FILE", path)
    monkeypatch.setattr(main, "META", meta)
    monkeypatch.setattr(status, "STATUS_FILE", tmp_path / "none.json")
    main._meta.update(mtime=None, records=[], titles=[])
    yield path
    main._meta.update(mtime=None, records=[], titles=[])


def test_api(saved):
    client = TestClient(main.app)
    assert [t["id"] for t in client.get("/timelines").json()["timelines"]] == ["base"]
    home = client.get("/home").json()
    assert [c["id"] for c in home["newest"]] == ["ext", "base"]
    assert [(d["date"], d["timeline"]) for d in home["upcoming"]] == [("2999-01-01", "base")]        # past dates are left out
    assert home["moved"][0]["step"]["id"] == "ext"


def test_api_without_a_timelines_file(saved):
    saved.unlink()
    client = TestClient(main.app)
    assert client.get("/timelines").json() == {"timelines": []}
    assert client.get("/home").json()["upcoming"] == []


def hit(cid):
    return {"circular_id": cid, "title": cid, "date": "2026-01-01", "page": 1, "page_url": "https://x", "text": "t"}


def test_answers_point_to_the_later_circular(saved):
    _, [source] = answer_mod.number_sources("A [1].", [hit("base")])
    assert source["history"]["steps"] == 2 and source["history"]["latest"]["id"] == "ext"
    assert "Note: a later circular on the same rule: Extension" in answer_mod.build_sources([hit("base")])
    _, sources = answer_mod.number_sources("A [1][2].", [hit("base"), hit("ext")])
    assert [s["history"]["latest"] for s in sources] == [None, None]                                 # already cited
    assert answer_mod.number_sources("A [1].", [hit("other")])[1][0]["history"] is None


def test_answer_gets_the_date_of_a_later_circular(saved, monkeypatch):
    # search found only the old circular; its extension moved September 1 to September 7
    chunk = {"circular_id": "ext", "title": "Extension", "date": "2026-08-28", "page": 2, "page_url": "u", "text": EXTENSION[1]}
    monkeypatch.setattr(answer_mod, "circular_chunks", lambda cid: [chunk] if cid == "ext" else [])
    extra = answer_mod.date_sources([hit("base")])
    assert [(e["circular_id"], e["page"]) for e in extra] == [("ext", 2)]
    assert "7th September 2026" in extra[0]["text"]
    _, sources = answer_mod.number_sources("From September 7 [2].", [hit("base")] + extra)
    assert [s["title"] for s in sources] == ["Extension"]
