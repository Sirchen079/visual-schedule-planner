from datetime import datetime
from freezegun import freeze_time
from zhishi.domain import stats
from zhishi.domain.tasks import service as ts
from zhishi.domain.tasks.schemas import TaskCreate


@freeze_time("2026-09-10")
def test_summary_and_daily(db):
    a = ts.create_task(db, TaskCreate(title="昨日完成"))
    ts.update_task(db, a.id, status="done")
    ts.create_task(db, TaskCreate(title="今日新增"))
    s = stats.summary(db)
    assert s["done"] >= 1 and s["todo"] >= 1
    daily = stats.daily(db, days=7)
    assert any(p["completed"] >= 1 for p in daily)


@freeze_time("2026-09-10")
def test_risk_scores_overdue(db):
    t = ts.create_task(db, TaskCreate(title="已逾期", due_date=datetime(2026, 9, 1)))
    risks = stats.risk(db)
    assert risks and risks[0]["task_id"] == t.id and risks[0]["score"] >= 50


@freeze_time("2026-12-27 10:30:56")
def test_deadlines_use_the_same_minute_on_the_board_and_in_stats(db):
    today = datetime(2026, 12, 27)
    for title, when, clock in [
        ("已过", today, "10:29"), ("当前分钟", today, "10:30"),
        ("只有日期", today, None), ("晚上", today, "19:00"),
        ("旧版时刻", today.replace(hour=9), None), ("昨天", datetime(2026, 12, 26), None),
        ("第七天", datetime(2027, 1, 2), "21:00"), ("第八天", datetime(2027, 1, 3), None),
    ]:
        ts.create_task(db, TaskCreate(title=title, due_date=when, due_time=clock))
    ts.create_task(db, TaskCreate(title="已完成", due_date=today, status="done"))
    assert stats.summary(db) == dict(todo=8, doing=0, done=1, overdue=3, due_today=3, due_7d=4)
    risks = {item["title"]: item["score"] for item in stats.risk(db)}
    assert {name for name, score in risks.items() if score >= 50} == {"昨天", "已过", "旧版时刻"}
    assert risks["只有日期"] == 30
