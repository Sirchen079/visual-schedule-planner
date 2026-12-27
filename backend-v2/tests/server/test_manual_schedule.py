"""任务手动排期，与日历及 AI 共用同一条记录。"""
import pytest
from fastapi.testclient import TestClient

from zhishi.server.app import create_app


ENTRIES = "/api/schedule/entries"
DAY = "2026-12-27"
OTHER = "2026-12-28"


@pytest.fixture
def task(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        record = client.post("/api/tasks", json={
            "title": "核对周报数据", "due_date": OTHER, "due_time": "18:00", "estimated_minutes": 45,
        }).json()
        yield client, record


def saved(client, task_id):
    return client.get(f"/api/schedule/tasks/{task_id}/entries").json()


def test_create_scheduled_task_keeps_due_date_and_note_independent(task):
    client, _ = task
    res = client.post("/api/schedule/tasks", json={
        "title": "  讨论预算  ", "date": DAY, "start_time": "15:30",
        "end_time": "16:00", "note": "准备纸质材料",
    })
    assert res.status_code == 201
    entry = res.json()
    record = client.get(f"/api/tasks/{entry['task_id']}").json()
    assert record["title"] == "讨论预算"
    assert record["due_date"] is None and record["due_time"] is None
    assert record["status"] == "todo" and record["notes"] == ""
    assert saved(client, record["id"]) == [entry]
    assert entry["source"] == "manual" and entry["note"] == "准备纸质材料"
    assert entry["date"] == DAY and entry["start_time"] == "15:30" and entry["end_time"] == "16:00"
    only_day = client.post("/api/schedule/tasks", json={"title": "修改提纲", "date": OTHER}).json()
    assert only_day["start_time"] is None and only_day["end_time"] is None
    assert client.get(f"/api/schedule/agenda?start={DAY}&end={DAY}").json()[0]["entry_id"] == entry["id"]


def test_failed_first_schedule_leaves_no_task(task):
    client, record = task
    for times in [{"start_time": "14:00", "end_time": "13:00"},
                  {"start_time": "18:60"}, {"title": "   "}]:
        res = client.post("/api/schedule/tasks", json={"date": DAY, "title": "临时任务", **times})
        assert res.status_code == 422
        assert client.get("/api/tasks").json() == [record]


def test_move_clear_and_remove_leave_task_intact(task):
    client, record = task
    tid = record["id"]
    before = client.get(f"/api/tasks/{tid}").json()
    assert before == {**record, "focus_minutes": 0}
    body = {"task_id": tid, "date": DAY, "start_time": "09:30", "end_time": "10:15", "note": "看原始数据"}
    created = client.post(ENTRIES + "?create_only=true", json=body)
    assert created.status_code == 201
    entry = created.json()
    url = f"{ENTRIES}/{entry['id']}"
    moved = client.patch(url, json={"date": OTHER, "start_time": "09:45"})
    assert moved.json() == {**entry, "date": OTHER, "start_time": "09:45"}
    assert client.patch(url, json={"end_time": None}).json() == {**moved.json(), "end_time": None}
    cleared = client.patch(url, json={"start_time": None, "note": ""})
    assert cleared.json() == {**entry, "date": OTHER, "start_time": None, "end_time": None, "note": ""}
    assert saved(client, tid) == [cleared.json()]
    assert client.delete(url).status_code == 204
    assert saved(client, tid) == []
    assert client.get(f"/api/tasks/{tid}").json() == before
    items = client.get(f"/api/schedule/agenda?start={DAY}&end={OTHER}").json()
    assert [i["kind"] for i in items] == ["task_due"]


def test_conflicting_create_and_move_do_not_replace_entries(task):
    client, record = task
    tid = record["id"]
    body = {"task_id": tid, "date": DAY, "start_time": "09:30", "note": "原排期"}
    first = client.post(ENTRIES, json=body).json()
    second = client.post(ENTRIES, json={**body, "date": OTHER, "note": "下一组"}).json()
    repeated = client.post(ENTRIES + "?create_only=true", json={**body, "start_time": "11:30"})
    assert repeated.status_code == 409
    move = client.patch(f"{ENTRIES}/{first['id']}", json={"date": OTHER, "note": "修改"})
    assert move.status_code == 409
    assert saved(client, tid) == [first, second]
    # 既有 API 仍支持按日期补齐结束时间。
    merged = client.post(ENTRIES, json={"task_id": tid, "date": DAY, "end_time": "10:30"})
    assert merged.json() == {**first, "end_time": "10:30"}


def test_invalid_hours_never_reach_free_slots(task):
    client, record = task
    tid = record["id"]
    body = {"task_id": tid, "date": DAY, "start_time": "09:00", "end_time": "10:00"}
    assert client.post(ENTRIES, json={**body, "start_time": "10:00"}).status_code == 422
    entry = client.post(ENTRIES, json=body).json()
    for patch in ({"start_time": "10:00"}, {"end_time": "08:55"}, {"end_time": "09:60"},
                  {"start_time": "9:30"}, {"end_time": "bad"}):
        res = client.patch(f"{ENTRIES}/{entry['id']}", json=patch)
        assert res.status_code == 422
    assert client.post(ENTRIES, json={"task_id": tid, "date": DAY, "end_time": "08:00"}).status_code == 422
    assert saved(client, tid) == [entry]
    assert client.get(f"/api/schedule/conflicts?start={DAY}&end={DAY}").status_code == 200


def test_edit_slot_releases_only_this_entry_and_respects_working_hours(task):
    client, record = task
    client.put("/api/settings", json={"settings": {
        "working_hours_start": "08:00", "working_hours_end": "13:00",
    }})
    entry = client.post(ENTRIES, json={"task_id": record["id"], "date": DAY,
                                      "start_time": "09:00", "end_time": "10:00"}).json()
    client.post("/api/schedule/events", json={"title": "周会", "date": DAY,
                                              "start_time": "09:45", "end_time": "11:00"})
    url = f"/api/schedule/free-slots?date={DAY}"
    assert client.get(url).json()[0]["end"] == "09:00"
    assert client.get(url + f"&exclude_entry_id={entry['id']}").json() == [
        {"start": "08:00", "end": "09:45", "minutes": 105},
        {"start": "11:00", "end": "13:00", "minutes": 120},
    ]


def test_calendar_export_options_are_independent(task):
    client, record = task
    client.post(ENTRIES, json={"task_id": record["id"], "date": DAY})
    client.post("/api/schedule/events", json={"title": "线下会议", "date": DAY})
    url = "/api/ical/export"
    assert "核对周报数据" not in client.get(url).text
    export = client.get(url + "?events=false&schedules=true")
    assert export.status_code == 200 and "text/calendar" in export.headers['content-type']
    assert '任务 · 核对周报数据' in export.text and '线下会议' not in export.text
    assert '截止 ·' not in export.text
    assert client.get(url + "?deadlines=true").text.count("BEGIN:VEVENT") == 2
