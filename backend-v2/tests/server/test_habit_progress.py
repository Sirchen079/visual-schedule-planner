"""习惯按天或自然周达标，关联进度在列表、进度详情、助手内保持相同。"""

import json
import sqlite3
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from zhishi.agent.tools import atomic_read
from zhishi.domain import insights
from zhishi.domain.goals import service as goals
from zhishi.domain.goals.schemas import GoalCreate, KeyResultCreate
from zhishi.domain.habits import service as habits
from zhishi.domain.habits.schemas import HabitCreate
from zhishi.domain.models import HabitLog
from zhishi.domain.tasks import service as tasks
from zhishi.domain.tasks.schemas import TaskCreate
from zhishi.server.app import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        yield c


def post(c, path, **data):
    response = c.post(f"/api/{path}", json=data)
    response.raise_for_status()
    return response.json()


def test_daily_threshold_uncheck_and_backfill(client, monkeypatch):
    monkeypatch.setattr(habits, "local_now", lambda: datetime(2026, 12, 27, 10, tzinfo=UTC))
    h = post(client, "habits", name="活动", target_count=3)["id"]
    path = f"habits/{h}"

    def record():
        return client.get("/api/habits?history_days=14").json()[0]

    for day in ("2026-12-13", "2026-12-14", "2026-12-26", "2026-12-28"):
        for _ in range(3):
            post(client, f"{path}/check-in", date=day)
    assert record()["recent_logs"] == [
        {"date": "2026-12-14", "count": 3},
        {"date": "2026-12-26", "count": 3},
    ]
    for count in (1, 2, 3, 4):
        assert post(client, f"{path}/check-in")["count"] == count
        assert record()["status"] == {
            "today_count": count,
            "period_count": count,
            "streak": 2 if count >= 3 else 1,
            "done_today": count >= 3,
        }
    for _ in range(3):
        post(client, f"{path}/check-in", date="2026-12-25")
    assert record()["status"]["streak"] == 3
    post(client, f"{path}/uncheck", date="2026-12-25")
    assert record()["status"]["streak"] == 2
    for _ in range(4):
        post(client, f"{path}/uncheck", date="2026-12-27")
    assert record()["status"]["streak"] == 1
    assert record()["recent_logs"][-1]["date"] == "2026-12-26"
    assert client.get(f"/api/{path}/logs?days=14").json() == record()["recent_logs"]


def test_weekly_boundaries_and_insights(db, monkeypatch):
    # 周日，上一年 12 月 28 日周一开始了本周。
    monkeypatch.setattr(habits, "local_now", lambda: datetime(2027, 1, 3, 11, tzinfo=UTC))
    h = habits.create_habit(db, HabitCreate(name="慢跑", period="weekly", target_count=3))
    for d in (14, 19, 20, 21, 26, 27, 28, 31):
        habits.check_in(db, h.id, date(2026, 12, d))
    assert habits.habit_status(db, h.id) == {
        "period_count": 2,
        "today_count": 0,
        "streak": 2,
        "done_today": False,
    }
    assert insights.compute_insights(db)[0]["text"] == "「慢跑」已连续达标 2 周，本周还差 1 次。"
    habits.check_in(db, h.id, date(2027, 1, 2))
    assert insights.compute_insights(db) == []
    item = json.loads(atomic_read.list_habits(db))[0]
    assert (item["period"], item["today_count"], item["period_count"], item["streak"]) == (
        "weekly",
        0,
        3,
        3,
    )
    monkeypatch.setattr(habits, "local_now", lambda: datetime(2027, 1, 4, 0, 1, tzinfo=UTC))
    assert habits.habit_status(db, h.id)["period_count"] == 0
    assert habits.habit_status(db, h.id)["streak"] == 3


def test_one_grouped_log_read_and_long_streaks(db, monkeypatch):
    today = date(2026, 12, 27)  # 周日
    monkeypatch.setattr(habits, "local_now", lambda: datetime(2026, 12, 27, 15, tzinfo=UTC))
    for period in ("daily", "weekly", "daily", "weekly"):
        h = habits.create_habit(db, HabitCreate(name=period, period=period))
        db.add_all(
            HabitLog(habit_id=h.id, date=today - timedelta(days=i), count=1) for i in range(520)
        )
    db.commit()
    db.expunge_all()
    selects = []

    def record(_conn, _cursor, sql, *_args):
        if sql.lstrip().upper().startswith("SELECT"):
            selects.append(sql)

    event.listen(db.bind, "before_cursor_execute", record)
    rows = habits.snapshots(db, habits.list_habits(db), history_days=14)
    event.remove(db.bind, "before_cursor_execute", record)
    assert [row[1]["streak"] for row in rows] == [520, 75, 520, 75]
    assert all(len(logs) == 14 for _, _, logs in rows)
    assert len(selects) == 2


def test_duplicate_habit_names_rename_delete_restore(client):
    a, b = (post(client, "habits", name="阅读")["id"] for _ in range(2))
    goal = post(client, "goals", title="读书计划")["id"]
    for key in (a, a, b):
        post(client, f"habits/{key}/check-in")
    kr = post(
        client,
        f"goals/{goal}/key-results",
        title="每日一章",
        kind="habit_checkins",
        habit_id=b,
        link="旧名字",
        target_value=4,
    )
    assert (kr["habit_id"], kr["link"], kr["current_value"]) == (b, "阅读", 1)
    assert client.get(f"/api/goals/{goal}/progress").json()[0]["progress"] == 25
    assert (
        client.patch(f"/api/goals/key-results/{kr['id']}", json={"current_value": 42}).status_code
        == 422
    )
    client.patch(f"/api/habits/{a}", json={"name": "另一项"}).raise_for_status()
    assert client.get("/api/goals").json()[0]["key_results"][0]["link"] == "阅读"
    edited = client.patch(
        f"/api/habits/{b}",
        json={
            "name": "文学阅读",
            "notes": "原著",
            "period": "weekly",
            "target_count": 4,
        },
    ).json()
    assert edited["status"]["period_count"] == 1
    assert client.delete(f"/api/habits/{b}").status_code == 204
    assert client.get("/api/habits/trash").json()[0]["name"] == "文学阅读"
    deleted = client.get("/api/goals").json()[0]["key_results"][0]
    assert (deleted["current_value"], deleted["habit_deleted"]) == (0, True)
    assert client.get(f"/api/goals/{goal}/progress").json()[0]["habit_deleted"]
    post(client, f"habits/{b}/restore")
    assert client.get("/api/habits/trash").json() == []
    item = client.get(f"/api/goals/{goal}").json()["key_results"][0]
    assert "habit_deleted" not in item
    assert (item["habit_id"], item["link"], item["current_value"]) == (b, "文学阅读", 1)
    with client.app.state.session_factory() as db:
        assert json.loads(atomic_read.list_goals(db))[0]["key_results"][0]["progress"] == 25


def test_tag_progress_inclusive_local_dates_and_manual_edits(client):
    with client.app.state.session_factory() as db:
        for day, tag, deleted in [
            (8, "稿件", False),
            (9, "稿件", False),
            (10, "稿件", False),
            (11, "稿件", False),
            (10, "其他", False),
            (9, "稿件", True),
        ]:
            task = tasks.create_task(db, TaskCreate(title="交稿", tag_names=[tag]))
            task.status = "done"
            task.completed_at = datetime(2026, 12, day, 23, 59, 59, 999999, tzinfo=UTC).replace(
                tzinfo=None
            )
            if deleted:
                task.deleted_at = task.completed_at
        db.commit()
    gid = post(client, "goals", title="写作", start_date="2026-12-09", end_date="2026-12-10")["id"]
    kr = post(
        client,
        f"goals/{gid}/key-results",
        title="完成稿件",
        kind="tag_task_count",
        target_value=16,
        link="稿件",
    )
    assert kr["current_value"] == 2
    assert client.get(f"/api/goals/{gid}/progress").json()[0]["progress"] == 13
    assert client.get("/api/goals").json()[0]["key_results"][0]["current_value"] == 2
    edited = client.patch(f"/api/goals/{gid}", json={"start_date": None, "end_date": None}).json()
    assert edited["key_results"][0]["current_value"] == 4
    endpoint = f"/api/goals/key-results/{kr['id']}"
    assert client.patch(endpoint, json={"current_value": 99}).status_code == 422
    fixed = client.patch(endpoint, json={"title": "投稿", "target_value": 8, "unit": "篇"}).json()
    assert (fixed["title"], fixed["target_value"], fixed["unit"], fixed["current_value"]) == (
        "投稿",
        8,
        "篇",
        4,
    )
    manual = post(client, f"goals/{gid}/key-results", title="字数")
    client.patch(
        f"/api/goals/key-results/{manual['id']}", json={"current_value": 75}
    ).raise_for_status()
    output = client.get(f"/api/goals/{gid}/progress").json()
    with client.app.state.session_factory() as db:
        assert json.loads(atomic_read.list_goals(db))[0]["key_results"] == output
    assert {x["title"]: x["progress"] for x in output} == {"投稿": 50, "字数": 75}


def test_migrate_name_links_once_and_keep_same_habit_after_delete(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        a, b = (post(c, "habits", name="阅读")["id"] for _ in range(2))
        for h in (a, b, b):
            post(c, f"habits/{h}/check-in")
        gid = post(c, "goals", title="阅读计划")["id"]
        post(c, f"goals/{gid}/key-results", title="章节", kind="habit_checkins", link="阅读")
    # 复原 2.30 的旧表结构，旧行只存习惯名。
    with sqlite3.connect(tmp_path / "v2" / "backend.db") as conn:
        conn.executescript("""
            ALTER TABLE key_results RENAME TO new_results;
            CREATE TABLE key_results (
                id INTEGER PRIMARY KEY, goal_id INTEGER NOT NULL REFERENCES goals(id),
                title VARCHAR(200) NOT NULL, kind VARCHAR(20) NOT NULL,
                target_value FLOAT NOT NULL, current_value FLOAT NOT NULL,
                unit VARCHAR(20) NOT NULL, link TEXT NOT NULL, created_at DATETIME NOT NULL
            );
            INSERT INTO key_results SELECT id, goal_id, title, kind, target_value,
                current_value, unit, link, created_at FROM new_results;
            DROP TABLE new_results;
        """)
    conn.close()
    with TestClient(create_app(data_dir=tmp_path)) as c:
        old = c.get("/api/goals").json()[0]["key_results"][0]
        assert (old["habit_id"], old["current_value"]) == (a, 1)
        c.delete(f"/api/habits/{a}").raise_for_status()
        new = c.get("/api/goals").json()[0]["key_results"][0]
        assert (new["habit_id"], new["current_value"]) == (a, 0)
    with TestClient(create_app(data_dir=tmp_path)) as c:
        post(c, f"habits/{a}/restore")
        assert c.get("/api/goals").json()[0]["key_results"][0] == old


def test_same_session_progress_after_create_and_remove(db):
    goal = goals.create_goal(db, GoalCreate(title="课题"))
    kr = goals.add_key_result(db, goal.id, KeyResultCreate(title="写作"))
    assert goals.goal_progress(db, goal.id)[0]["kr_id"] == kr.id
    goals.delete_key_result(db, kr.id)
    assert goals.goal_progress(db, goal.id) == []
