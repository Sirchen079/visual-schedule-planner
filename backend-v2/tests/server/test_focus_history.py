import sqlite3
from contextlib import closing

from fastapi.testclient import TestClient

from zhishi.server.app import create_app


def test_record_adjust_link_and_delete(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        task = c.post("/api/tasks", json={"title": "查资料"}).json()
        key = task["id"]
        data = {"task_id": key, "started_at": "2025-10-06T23:50", "ended_at": "2025-10-07T00:30"}
        res = c.post("/api/focus/logs", json=data)
        assert res.status_code == 201
        row = res.json()
        assert row["task_title"] == "查资料" and row["minutes"] == 40
        params = {"days": 1, "through": "2025-10-07", "task_id": key}
        today = c.get("/api/focus/logs", params=params).json()
        assert len(today) == 1 and today[0]["period_minutes"] == 30
        assert c.get(f"/api/tasks/{key}").json()["focus_minutes"] == 40
        assert c.get("/api/focus/stats", params=params).json()["by_task"][0]["task_id"] == key
        assert c.post("/api/focus/logs", json=data).status_code == 409
        address = f"/api/focus/logs/{row['id']}"
        res = c.put(address, json=dict(data, ended_at="2025-10-07T00:15"))
        assert res.status_code == 200 and res.json()["minutes"] == 25
        assert c.get(f"/api/tasks/{key}").json()["focus_minutes"] == 25
        assert c.put(address, json=dict(data, kind="break")).status_code == 200
        assert c.get(f"/api/tasks/{key}").json()["focus_minutes"] == 0
        assert c.delete(address).status_code == 204
        assert c.put(address, json=data).status_code == 404
        assert c.get("/api/focus/logs", params=params).json() == []


def test_stop_or_pause_only_the_timer_on_screen(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        log_id = c.post("/api/focus/start", json={"task_title": "讲义"}).json()["id"]
        link = f"/api/focus/logs/{log_id}"
        data = {"started_at": "2025-12-16T10:00", "ended_at": "2025-12-16T10:35"}
        assert c.put(link, json=data).status_code == 409
        assert c.put(link + "/pause", json={"paused": True}).json()["pauses"][0]["ended_at"] is None
    with TestClient(create_app(data_dir=tmp_path)) as c:
        timer = c.get("/api/focus/current").json()
        assert timer["id"] == log_id and timer["pauses"][0]["ended_at"] is None
        resumed = c.put(link + "/pause", json={"paused": False}).json()
        assert resumed["pauses"][0]["ended_at"]
        new_id = c.post("/api/focus/start", json={"kind": "break"}).json()["id"]
        assert c.put(link + "/pause", json={"paused": True}).status_code == 409
        assert c.post("/api/focus/stop", json={"log_id": log_id}).json() == {"ok": False, "stopped": None}
        assert c.get("/api/focus/current").json()["id"] == new_id


def test_manual_entry_time_range_and_task(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        log = {"started_at": "2025-12-16T10:00", "ended_at": "2025-12-16T10:35"}
        for end in ["2025-12-16T10:00", "2025-12-15T09:00", "2099-12-15T09:00"]:
            error = c.post("/api/focus/logs", json=dict(log, ended_at=end))
            assert error.status_code == 409 and "结束时间" in error.json()["detail"]
        assert c.post("/api/focus/logs", json=dict(log, task_id=999)).status_code == 404
        assert c.post("/api/focus/start", json={"kind": "oops"}).status_code == 422
        assert c.post("/api/focus/logs", json=log).status_code == 201
        assert c.post("/api/focus/logs", json=dict(log, started_at="2025-12-16T09:00",
                                                   ended_at="2025-12-16T10:00")).status_code == 201


def test_existing_232_database_has_usable_empty_pauses_after_two_opens(tmp_path):
    root = tmp_path / "v2"
    root.mkdir()
    with closing(sqlite3.connect(root / "backend.db")) as db, db:
        db.execute("""
            CREATE TABLE time_logs (
                id INTEGER PRIMARY KEY, task_id INTEGER, task_title TEXT NOT NULL, kind TEXT NOT NULL,
                started_at DATETIME NOT NULL, ended_at DATETIME, minutes INTEGER NOT NULL,
                created_at DATETIME NOT NULL)
        """)
        db.execute("""INSERT INTO time_logs VALUES(1,NULL,'复盘','focus',
                      '2025-01-01 12:00:00.000000','2025-01-01 12:10:00.000000',
                      10,'2025-01-01 12:00:00.000000')""")
    for _ in range(2):
        with TestClient(create_app(data_dir=tmp_path)) as c:
            row = c.get("/api/focus/logs?days=1&through=2025-01-01").json()[0]
            assert row["minutes"] == 10 and row.get("pauses", []) == []
