"""重复任务跨启动、撤销和回收站操作。"""
import sqlite3

from fastapi.testclient import TestClient

from zhishi.server.app import create_app


def test_recurring_task_survives_upgrade_reopen_and_trash(tmp_path):
    path = "/api/tasks"
    db_path = tmp_path / "v2" / "backend.db"
    old = f"{path}/1"
    db_path.parent.mkdir()
    # 2.29.1 的 tasks 表及其存量待办。
    with sqlite3.connect(db_path) as db:
        db.execute("""CREATE TABLE tasks (
            id INTEGER PRIMARY KEY, title VARCHAR(200) NOT NULL, notes TEXT NOT NULL,
            due_date DATETIME, due_time VARCHAR(5), remind_offsets TEXT NOT NULL,
            priority VARCHAR(10) NOT NULL, status VARCHAR(20) NOT NULL, progress INTEGER NOT NULL,
            start_date DATETIME, recur_rule VARCHAR(20) NOT NULL, recur_interval INTEGER NOT NULL,
            recur_rrule TEXT, estimated_minutes INTEGER, sort_order FLOAT NOT NULL,
            created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL,
            completed_at DATETIME, deleted_at DATETIME)""")
        db.execute("""INSERT INTO tasks VALUES (
            1, '整理访谈', '', '2035-05-15 00:00:00', '09:15', '[15,60]', 'medium', 'todo',
            0, NULL, 'weekly', 2, NULL, 60, 0, '2026-12-26', '2026-12-26', NULL, NULL)""")

    with TestClient(create_app(data_dir=tmp_path)) as client:
        original = client.get(old).json()
        assert original["next_task_id"] is None
        step = client.post(f"{old}/subtasks", json={"title": "录音转写"}).json()
        result = client.patch(f"{old}/subtasks/{step['id']}", json={"done": True})
        assert result.status_code == 200
        parent = client.get(old).json()
        assert parent["status"] == "done"
        new = f"{path}/{parent['next_task_id']}"
        child = client.get(new).json()
        assert child["due_date"][:10] == "2035-05-29"
        assert child["due_time"] == "09:15" and child["remind_offsets"] == [15, 60]
        assert child["subtasks"][0]["id"] != step["id"] and not child["subtasks"][0]["done"]
        client.patch(new, json={"title": "整理访谈第二期"})
        client.delete(new)

    with TestClient(create_app(data_dir=tmp_path)) as client:
        assert client.get(old).json()["next_task_id"] == child["id"]
        client.patch(old, json={"status": "todo"})
        client.patch(old, json={"status": "done"})
        assert len(client.get(path).json()) == 1
        client.post(f"{new}/restore")
        assert client.get(new).json()["title"] == "整理访谈第二期"
        assert len(client.get(path).json()) == 2
        client.delete(new)
        assert client.delete(f"{new}/purge").status_code == 204
        assert client.get(old).json()["next_task_id"] is None
