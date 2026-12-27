"""历史复盘、模型输入、本机保存和查找。日期与表中本地时刻一致。"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from zhishi.domain import reports, review
from zhishi.domain.models import AIConfig, AIReport, Tag, Task, TimeLog
from zhishi.server.app import create_app


def stamp(s: str) -> datetime:
    return datetime.fromisoformat("2025-" + s)


def seed(db):
    tag = Tag(name="阅读")
    db.add_all([
        Task(title="上月创建，周一完成", status="done", created_at=stamp("11-30 11:00"),
             completed_at=stamp("12-01 07:00"), tags=[tag]),
        Task(title="写 [A](x)", status="done", created_at=stamp("12-03 11:00"),
             completed_at=stamp("12-03 13:00"), tags=[tag]),
        Task(title="之后才完成", created_at=stamp("12-03 11:45"), status="done",
             completed_at=stamp("12-13 08:10")),
        Task(title="去图书馆", created_at=stamp("12-03 00:00"), due_date=stamp("12-03 12:30")),
        Task(title="到期未交", created_at=stamp("11-22 11:02"), due_date=stamp("11-30 17:00")),
        Task(title="下周的任务", created_at=stamp("12-08 10:30"),
             due_date=stamp("12-01 12:00"), tags=[tag]),
        Task(title="已经删除", created_at=stamp("12-03 11:00"), status="done",
             completed_at=stamp("12-03 13:00"), deleted_at=stamp("12-03 15:00")),
        TimeLog(task_title="跨日", started_at=stamp("12-02 23:45"),
                ended_at=stamp("12-03 00:25"), minutes=40),
        TimeLog(task_title="临近周一", started_at=stamp("12-07 23:40"),
                ended_at=stamp("12-08 00:40"), minutes=60),
        TimeLog(task_title="休息", kind="break", started_at=stamp("12-03 10:40"),
                ended_at=stamp("12-03 11:10"), minutes=30),
        TimeLog(task_title="下周的专注", started_at=stamp("12-08 09:45"),
                ended_at=stamp("12-08 10:15"), minutes=30),
    ])
    db.commit()


def test_selected_period_controls_every_total_and_model_input(db):
    seed(db)
    day = date(2025, 12, 3)
    snapshot = review.overview(db, "daily", day)
    assert snapshot.created_count == 3 and snapshot.completed_count == 1
    assert snapshot.focus_minutes == 25
    assert snapshot.due_count == snapshot.overdue_count == 1
    assert snapshot.due_in_period[0].title == "去图书馆"
    generated = reports.collect_data(db, "daily", day)
    assert generated["trend"] == [{"date": "2025-12-03", "created": 3, "completed": 1}]
    assert generated["by_tag"] == [{"tag": "阅读", "total": 1, "done": 1}]
    assert generated["summary"]["done"] == snapshot.completed_count
    assert generated["focus"]["total_minutes"] == snapshot.focus_minutes
    assert generated["completed"] == ["写 [A](x)"]
    assert generated["overdue"] == ["到期未交"]
    assert "下周" not in json.dumps(generated, ensure_ascii=False)
    weekly = reports.collect_data(db, "weekly", day)
    assert weekly["period"] == {"start": "2025-12-01", "end": "2025-12-07"}
    assert weekly["summary"]["done"] == 2
    assert weekly["by_tag"] == [{"tag": "阅读", "total": 2, "done": 2}]
    assert [d["minutes"] for d in weekly["focus"]["by_day"]] == [0, 15, 25, 0, 0, 0, 20]
    assert weekly["focus"]["total_minutes"] == 60
    assert weekly["summary"]["created"] == 3
    assert "下周" not in json.dumps(weekly, ensure_ascii=False)


def test_briefing_keeps_seven_days(db):
    seed(db)
    data = reports.collect_data(db, "briefing", date(2025, 12, 8))
    assert data["focus"]["total_minutes"] == 130
    assert "近 7 天专注 130 分钟" in reports.build_rule_briefing(data)


def test_briefing_uses_current_minute_and_retains_completed_tasks(db, monkeypatch):
    moment = stamp("12-03 14:30:57")
    monkeypatch.setattr(reports, "local_now", lambda: moment)
    seed(db)
    db.add_all([
        Task(title="当前分钟", created_at=moment, due_date=stamp("12-03 00:00"), due_time="14:30"),
        Task(title="没有时刻", created_at=moment, due_date=stamp("12-03 00:00")),
        Task(title="上午送达", created_at=moment, due_date=stamp("12-03 00:00"), due_time="09:53"),
    ])
    db.commit()
    data = reports.collect_data(db, "briefing", moment.date())
    assert data["summary"]["overdue"] == 3
    assert data["summary"]["due_today"] == 2
    assert data["overdue"] == ["到期未交", "上午送达", "去图书馆"]
    assert data["due_in_period"] == ["当前分钟", "没有时刻"]
    assert data["completed"] == ["写 [A](x)"]
    assert data["trend"][0]["completed"] == 1
    assert data["by_tag"][0]["tag"] == "阅读"


def test_final_microseconds_stay_on_the_right_day(db):
    first = stamp("12-07 23:59:59.999999")
    db.add_all([Task(title="上一周", created_at=first),
                Task(title="下一周", created_at=first + timedelta(microseconds=1))])
    db.commit()
    assert review.overview(db, "daily", first.date()).created_count == 1
    assert review.overview(db, "weekly", first.date()).days[-1].created == 1
    assert review.overview(db, "weekly", date(2025, 12, 8)).days[0].created == 1


def test_create_done_and_reopen_consistent_across_views(db):
    from freezegun import freeze_time

    from zhishi.domain import stats
    from zhishi.domain.tasks import service
    from zhishi.domain.tasks.schemas import TaskCreate

    when = stamp("12-03 10:15:42")
    with freeze_time(when):
        task = service.create_task(db, TaskCreate(title="复核", status="done",
                                                priority="high", tag_names=["实验"]))
        assert task.created_at == task.completed_at == when
        assert review.overview(db, "daily", when.date()).completed_count == 1
        assert stats.daily(db, 1) == [{"date": "2025-12-03", "completed": 1, "created": 1}]
        assert stats.by_priority(db)[0] == {"priority": "high", "todo": 0, "doing": 0, "done": 1}
        assert stats.by_tag(db) == [{"tag": "实验", "total": 1, "done": 1}]
        service.update_task(db, task.id, status="todo")
        assert review.overview(db, "weekly", when.date()).completed_count == 0
        assert stats.daily(db, 1)[0]["completed"] == 0


def test_cross_year_and_empty_period(db):
    data = review.overview(db, "weekly", date(2026, 1, 1))
    assert data.period_start == date(2025, 12, 29)
    assert data.period_end == date(2026, 1, 4)
    assert len(data.days) == 7 and data.focus_minutes == 0 and not data.by_task


def test_sample_limit_keeps_total_and_prior_snapshots(db):
    stamp_at = stamp("12-01 07:00")
    db.add_all(Task(title=f"项{i}", status="done", created_at=stamp_at, completed_at=stamp_at)
               for i in range(25))
    db.commit()
    data = review.overview(db, "daily", stamp_at.date())
    assert data.completed_count == data.days[0].completed == 25 and len(data.completed) == 20
    assert "共 25 项，列出 20 项" in review.markdown(data)
    saved = reports.generate(db, None, "daily", stamp_at.date())
    assert reports.generate(db, None, "daily", stamp_at.date()).id == saved.id
    db.add(Task(title="新增", status="done", created_at=stamp_at, completed_at=stamp_at))
    db.commit()
    assert reports.generate(db, None, "daily", stamp_at.date()).id != saved.id
    assert "**25**" in saved.content


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(reports, "should_run_briefing_now", lambda *_args, **_kwargs: False)
    with TestClient(create_app(data_dir=tmp_path)) as c:
        with c.app.state.session_factory() as db:
            seed(db)
        yield c


def test_local_report_save_without_credentials_and_ai_uses_same_scope(client, monkeypatch):
    calls = []
    monkeypatch.setattr(reports, "build_model", lambda *_: "测试")
    monkeypatch.setattr(reports, "_oneshot_text",
                        lambda m, s, content: calls.append(json.loads(content)) or "本期回顾")
    body = {"target_date": "2025-12-03"}
    get = client.get("/ai/review", params={"report_type": "daily", **body})
    assert get.status_code == 200
    assert get.json()["focus_minutes"] == 25
    assert not client.get("/ai/reports").json()
    local = client.post("/ai/reports/daily", json={"local": True, **body}).json()
    assert local["model_name"] == "local"
    assert "专注 **25** 分钟" in local["content"] and r"写 \[A\]\(x\)" in local["content"]
    assert client.post("/ai/reports/daily", json=body).status_code == 400
    assert client.post("/ai/reports/briefing", json={"local": True}).status_code == 422
    with client.app.state.session_factory() as db:
        db.add(AIConfig(name="t", provider_kind="openai_compat", model="test-model",
                        base_url="http://example.invalid", enabled=True))
        db.commit()
    assert client.post("/ai/reports/daily", json={"local": True, **body}).json() == local
    assert calls == []
    result = client.post("/ai/reports/weekly", json=body).json()
    assert len(calls) == 1
    assert result["content"] == "本期回顾"
    assert result["period_start"] == "2025-12-01" and result["period_end"] == "2025-12-07"
    assert calls[0]["focus"]["total_minutes"] == 60
    assert client.get("/ai/review", params={"report_type": "weekly", **body}).json()["focus_minutes"] == 60
    assert len(client.get("/ai/reports", params={"day": "2025-12-03"}).json()) == 2
    assert client.get("/ai/reports", params={"day": "2025-12-07"}).json() == [result]


def test_find_past_reports_with_cursor_and_literal_search(client):
    with client.app.state.session_factory() as db:
        for i in range(61):
            day = date(2025, 1, 1) + timedelta(days=i)
            db.add(AIReport(report_type="daily", period_start=day, period_end=day,
                            title=f"日报 {day}", content=f"ÉCOLE {i}" + (" 100%_x" if i == 3 else "")))
        db.commit()
    found = client.post("/ai/reports/search", json={"q": "école"})
    assert found.headers["cache-control"] == "no-store"
    first = found.json()
    assert len(first) == 50 and not any("content" in r for r in first)
    second = client.get("/ai/reports", params={"before_id": first[-1]["id"]}).json()
    assert len(second) == 11
    assert len({row["id"] for row in first + second}) == 61
    hit_entry = {k: v for k, v in second[-4].items() if k != "content"}
    assert client.post("/ai/reports/search", json={"q": "%_"}).json() == [hit_entry]
    assert client.post("/ai/reports/search", json={
        "day": "2025-01-04", "report_type": "daily", "before_id": first[-1]["id"],
    }).json() == [hit_entry]
    assert client.post("/ai/reports/search", json={"q": "日报 2025-02-28"}).json() == [first[2]]
    assert client.get("/ai/reports", params={"report_type": "weekly"}).json() == []
    result = client.post("/api/search", json={"query": "%_x", "scope": "report"}).json()[0]
    assert result["total"] == 1
    hit = result["items"][0]
    assert hit["id"] == second[-4]["id"] and hit["field"] == "正文"
    assert hit["day"] == "2025-01-04" and "100%_x" in hit["excerpt"]
    assert client.get(f"/ai/reports/{hit['id']}").json() == second[-4]
