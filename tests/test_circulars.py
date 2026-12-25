import json
import os
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import app.api.main as main

client = TestClient(main.app)


def rec(cid, day, title="T"):
    return {"id": cid, "title": title, "date": day, "page_url": f"https://x/{cid}.html", "pdf_url": "p", "pages": 3}


@pytest.fixture
def meta(monkeypatch, tmp_path):
    path = tmp_path / "metadata.jsonl"

    def write(*records):
        path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    monkeypatch.setattr(main, "META", path)
    main._meta.update(mtime=None, records=[], titles=[])
    yield write
    main._meta.update(mtime=None, records=[], titles=[])


def get(**params):
    return client.get("/circulars", params=params)


def ids(response):
    return [c["id"] for c in response.json()["circulars"]]


def test_both_ends_of_the_range_are_included(meta):
    meta(rec("1", "2026-11-30"), rec("2", "2026-12-01"), rec("3", "2026-12-03"), rec("4", "2026-12-04"))
    assert sorted(ids(get(**{"from": "2026-12-01", "to": "2026-12-03"}))) == ["2", "3"]


def test_fields_and_newest_first(meta):
    meta(rec("1", "2026-12-01"), rec("2", "2026-12-03", title="REITs\u200b"))
    body = get(**{"from": "2026-12-01", "to": "2026-12-31"}).json()
    assert body == {
        "from": "2026-12-01", "to": "2026-12-31", "total": 2,
        "circulars": [
            {"id": "2", "title": "REITs", "date": "2026-12-03", "link": "https://x/2.html"},
            {"id": "1", "title": "T", "date": "2026-12-01", "link": "https://x/1.html"},
        ],
    }


def test_default_is_every_circular_up_to_today(meta):
    today = date.today()
    meta(rec("new", today.isoformat()), rec("old", "2020-03-28"),
         rec("future", (today + timedelta(days=1)).isoformat()))
    r = get()
    assert ids(r) == ["new", "old"]
    assert (r.json()["from"], r.json()["to"]) == ("2020-03-28", today.isoformat())


@pytest.mark.parametrize("params", [
    {"from": "03-12-2026"},
    {"to": "2026-02-30"},
    {"from": "2026-12-03", "to": "2026-12-01"},
])
def test_bad_ranges_are_rejected(meta, params):
    r = get(**params)
    assert r.status_code == 400
    assert r.json()["error"]


def test_range_can_be_longer_than_a_year(meta):
    meta(rec("1", "2024-01-01"), rec("2", "2026-12-01"))
    assert ids(get(**{"from": "2024-01-01", "to": "2026-12-01"})) == ["2", "1"]


def test_empty_index_is_ok(meta):
    meta()
    body = get().json()
    assert (body["total"], body["from"]) == (0, body["to"])


def test_record_without_date_is_skipped(meta):
    meta(rec("1", None), rec("2", "2026-12-03"))
    assert ids(get(**{"from": "2026-12-01", "to": "2026-12-31"})) == ["2"]


def test_empty_range_is_ok(meta):
    meta(rec("1", "2026-12-03"))
    r = get(**{"from": "2026-01-01", "to": "2026-01-31"})
    assert r.status_code == 200
    assert (r.json()["total"], r.json()["circulars"]) == (0, [])


def test_changed_file_is_read_again(meta):
    span = {"from": "2026-12-01", "to": "2026-12-31"}
    meta(rec("1", "2026-12-03"))
    assert ids(get(**span)) == ["1"]
    meta(rec("1", "2026-12-03"), rec("2", "2026-12-04"))
    os.utime(main.META, (1, 1))                          # make sure the mtime differs
    assert ids(get(**span)) == ["2", "1"]
