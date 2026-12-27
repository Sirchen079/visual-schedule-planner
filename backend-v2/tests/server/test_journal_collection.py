from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from zhishi.agent.tools.atomic_read import list_journal_entries
from zhishi.agent.tools.atomic_write import empty_trash
from zhishi.domain.models import JournalEntry
from zhishi.server.app import create_app

BASE = "/api/journal"
DAY = "2026-12-26"
PATH = f"{BASE}/{DAY}"
TRASH = f"{BASE}/trash"


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        yield c


def save(c, content="保留原文\n第二行  ", mood="calm"):
    result = c.put(PATH, json={"content": content, "mood": mood})
    result.raise_for_status()
    return result.json()


def move(c, entry):
    response = c.post(PATH + "/trash", json={"expected_updated_at": entry["updated_at"]})
    response.raise_for_status()
    return response.json()


def test_history_reads_previews_in_date_order_and_does_not_repeat_later_days(client):
    long = "\n　 早会纪要" + "甲乙丙丁" * 48
    save(client, long)
    for day in ("2026-05-01", "2026-12-23", "2026-12-24"):
        client.put(f"{BASE}/{day}", json={"content": day}).raise_for_status()
    first = client.get(BASE + "/history", params={"limit": 2}).json()
    assert [x["date"] for x in first] == [DAY, "2026-12-24"]
    assert first[0] == {"date": DAY, "mood": "calm", "content": long.strip()[:80]}
    assert client.get(BASE).json()[0]["content"] == long
    assert client.get(PATH).json()["content"] == long
    client.put(f"{BASE}/2026-12-25", json={"content": "翻页前新写的一页"}).raise_for_status()
    older = client.get(BASE + "/history", params={"before": first[-1]["date"]}).json()
    assert [x["date"] for x in older] == ["2026-12-23", "2026-05-01"]


def test_move_restart_preview_restore_and_draft_isolation(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        saved = save(c)
        draft = {
            "base_updated_at": saved["updated_at"],
            "content": "尚未完成的文字",
            "mood": "tired",
        }
        c.put(f"{BASE}/drafts/{DAY}", json=draft).raise_for_status()
        deleted = move(c, saved)
        assert deleted["date"] == DAY and deleted["length"] == 8
        assert set(deleted) == {"id", "date", "length", "deleted_at", "occupied"}
        assert c.get(PATH).json() is None
        assert c.get(BASE).json() == []
        assert c.post(f"{BASE}/selection", json={}).json() == {
            "count": 0,
            "first": None,
            "last": None,
        }
        assert c.post(f"{BASE}/export", json={}).status_code == 404
        groups = c.post("/api/search", json={"query": "保留原文"}).json()
        assert all(g["total"] == 0 for g in groups)
        with c.app.state.session_factory() as db:
            assert "保留原文" not in list_journal_entries(db)
            empty_trash(db)
    with TestClient(create_app(data_dir=tmp_path)) as c:
        assert c.get(TRASH).json() == [deleted]
        url = f"{TRASH}/{deleted['id']}"
        preview = c.get(url)
        assert preview.headers["cache-control"] == "no-store"
        assert preview.json() == {
            **deleted,
            "content": saved["content"],
            "mood": "calm",
            "suggestion": None,
        }
        restored = c.post(url + "/restore", json={})
        restored.raise_for_status()
        assert restored.json() == c.get(PATH).json()
        for key in ("content", "date", "created_at", "updated_at", "mood"):
            assert restored.json()[key] == saved[key]
        assert c.get(TRASH).json() == []
        assert c.get(f"{BASE}/drafts").json() == [{"date": DAY, **draft}]
        assert c.post(url + "/restore", json={}).status_code == 404


def test_multiple_deleted_versions_cannot_replace_newer_writing(client):
    a = move(client, save(client, "第一版"))
    b = move(client, save(client, "第二版"))
    new = save(client, "第三版")
    assert a["id"] != b["id"]
    items = client.get(TRASH).json()
    assert all(item["occupied"] for item in items)
    one = f"{TRASH}/{a['id']}"
    two = f"{TRASH}/{b['id']}"
    assert client.post(one + "/restore", json={}).status_code == 409
    assert client.get(PATH).json() == new
    assert client.get(TRASH).json() == items
    other = "2026-12-25"
    result = client.post(two + "/restore", json={"day": other})
    assert result.json()["content"] == "第二版"
    assert client.get(f"{BASE}/{other}").json() == result.json()
    assert client.get(PATH).json() == new
    assert client.post(one + "/restore", json={"day": other}).status_code == 409
    assert client.delete(one).status_code == 204
    assert client.get(one).status_code == 404
    assert client.get(TRASH).json() == []
    third = move(client, new)
    assert third["id"] > b["id"]
    assert client.delete(two).status_code == 404
    assert client.get(TRASH).json() == [third]


def test_suggestion_skips_saved_entries_and_drafts_and_stays_in_past(client, monkeypatch):
    from datetime import UTC, datetime

    from zhishi.domain.journal import collection

    monkeypatch.setattr(collection, "local_now", lambda: datetime(2026, 12, 27, tzinfo=UTC))
    deleted = move(client, save(client))
    save(client, "又写了一篇")
    url = f"{TRASH}/{deleted['id']}"
    assert client.get(url).json()["suggestion"] == "2026-12-25"
    draft = {"base_updated_at": None, "content": "昨天的草稿", "mood": None}
    client.put(f"{BASE}/drafts/2026-12-25", json=draft).raise_for_status()
    assert client.get(url).json()["suggestion"] == "2026-12-27"
    client.put(f"{BASE}/2026-12-27", json={"content": "今日"}).raise_for_status()
    assert client.get(url).json()["suggestion"] == "2026-12-24"
    assert client.get(f"{BASE}/drafts").json()[0]["content"] == draft["content"]


def test_outdated_move_does_not_delete_a_newer_entry(client):
    original = save(client)
    current = save(client, "当天的补充")
    response = client.post(PATH + "/trash", json={"expected_updated_at": original["updated_at"]})
    assert response.status_code == 409
    assert client.get(PATH).json() == current
    assert client.get(TRASH).json() == []
    assert (
        client.delete(PATH, params={"expected_updated_at": current["updated_at"]}).status_code
        == 204
    )
    assert client.get(TRASH).json() == []


def test_export_date_bounds_literal_search_and_order(client):
    start = date(2026, 9, 1)
    text = "École 10%_a\n\n中文 ＆ *原样*  \n😸"
    with client.app.state.session_factory() as db:
        db.add_all(
            JournalEntry(
                date=start + timedelta(days=i),
                mood="happy" if i % 2 else "calm",
                content=text if i % 3 == 0 else f"普通日记 {i}",
            )
            for i in range(93)
        )
        db.commit()
    save(client, "不在所选范围")
    client.put(
        f"{BASE}/drafts/2026-09-10",
        json={
            "base_updated_at": None,
            "content": "不能包含的草稿",
            "mood": None,
        },
    ).raise_for_status()
    selection = {"start": "2026-09-04", "end": "2026-11-30", "query": "  école 10%_A  "}
    info = client.post(f"{BASE}/selection", json=selection)
    assert info.json() == {"count": 30, "first": "2026-09-04", "last": "2026-11-30"}
    result = client.post(f"{BASE}/export", json=selection)
    assert result.headers["content-type"].startswith("text/markdown")
    assert result.headers["cache-control"] == "no-store"
    assert result.text.startswith("# 知时日记\n\n## 2026-09-04 · 愉快")
    assert result.text.endswith(f"## 2026-11-30 · 平静\n\n{text}\n")
    assert (
        result.text.count(text) == 30
        and "草稿" not in result.text
        and "普通日记" not in result.text
    )
    assert client.post(f"{BASE}/selection", json={"query": "愉快"}).json()["count"] == 46
    assert client.post(f"{BASE}/selection", json={"query": "2026-10"}).json()["count"] == 31
    whole = client.post(f"{BASE}/export", json={}).text
    assert whole.count("## 2026-") == 94 and "草稿" not in whole
    assert client.post(f"{BASE}/selection", json={"start": DAY, "end": DAY}).json()["count"] == 1
