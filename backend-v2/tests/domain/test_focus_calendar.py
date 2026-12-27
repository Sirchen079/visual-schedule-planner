import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from itertools import pairwise

import pytest
from freezegun import freeze_time
from sqlalchemy import select
from sqlalchemy.orm import Session

from zhishi.agent.tools.atomic_read import get_time_stats
from zhishi.domain.focus import service as fs
from zhishi.domain.focus.schemas import LogInput, TimerStart
from zhishi.domain.focus.timeline import pauses
from zhishi.domain.models import Task, TimeLog
from zhishi.domain.tasks import service as tasks
from zhishi.domain.tasks.schemas import TaskCreate


def entry(start: str, end: str, **kwargs):
    return LogInput(started_at="2025-" + start, ended_at="2025-" + end, **kwargs)


def test_calendar_days_ignore_yesterday_break_and_unfinished_work(db):
    fs.save_log(db, entry("12-26 20:00", "12-26 20:40", task_title="昨晚"))
    fs.save_log(db, entry("12-26 23:50", "12-27 00:20", task_title="写作"))
    fs.save_log(db, entry("12-27 10:00", "12-27 10:15", task_title="泡茶", kind="break"))
    fs.save_log(db, entry("12-27 11:00", "12-27 11:25", task_title="校稿"))
    with freeze_time("2025-12-27 12:00"):
        fs.start_timer(db, TimerStart(task_title="未结束"))
    with freeze_time("2025-12-27 13:00"):
        assert [log.task_title for log in fs.list_logs(db, 1)] == ["未结束", "校稿", "泡茶", "写作"]
        stats = fs.time_stats(db, 1)
        assert stats["total_minutes"] == 45
        assert stats["by_day"] == [{"date": "2025-12-27", "minutes": 45}]
        assert stats["by_task"] == [{"task_title": "校稿", "minutes": 25},
                                    {"task_title": "写作", "minutes": 20}]
        assert fs.time_stats(db, 2)["total_minutes"] == 95
        assert fs.time_stats(db, 1, through=date(2025, 12, 26))["total_minutes"] == 50
    assert json.loads(get_time_stats(db, days=1, through="2025-12-27")) == stats


def test_free_timer_distinct_from_a_literal_title(db):
    fs.save_log(db, entry("12-27 10:00", "12-27 10:25"))
    fs.save_log(db, entry("12-27 11:00", "12-27 11:10", task_title="未命名"))
    stats = fs.time_stats(db, 1, through=date(2025, 12, 27))
    assert stats["by_task"] == [{"task_title": "自由专注", "minutes": 25},
                                {"task_title": "未命名", "minutes": 10}]


def test_pause_reopen_across_days_end_while_paused(db):
    with freeze_time("2025-12-30 23:48:20"):
        row = fs.start_timer(db, TimerStart(task_title="专题"))
    with freeze_time("2025-12-30 23:59:00"):
        fs.set_paused(db, row.id, True)
    with Session(db.get_bind()) as other, freeze_time("2025-12-31 00:12:00"):
        active = fs.current_log(other)
        assert pauses(active.pauses_json) == [(datetime.fromisoformat("2025-12-30 23:59"), None)]
        fs.set_paused(other, row.id, True)
        fs.set_paused(other, row.id, False)
        fs.set_paused(other, row.id, False)
    with freeze_time("2025-12-31 00:13:20"):
        fs.set_paused(db, row.id, True)
    with freeze_time("2026-01-01 22:00:00"):
        log = fs.stop_timer(db, None)
        assert log.minutes == 12
        assert len(pauses(log.pauses_json)) == 2
        assert pauses(log.pauses_json)[-1][1] == log.ended_at
        stats = fs.time_stats(db, 3)
        assert [d["minutes"] for d in stats["by_day"]] == [10, 2, 0]
        assert stats["total_minutes"] == sum(t["minutes"] for t in stats["by_task"]) == 12
        assert fs.time_stats(db, 1)["total_minutes"] == 0


def test_multiple_midnights_and_one_minute_spanning_two_dates(db):
    fs.save_log(db, entry("11-01 23:59:30", "11-02 00:00:30", task_title="跨天"))
    fs.save_log(db, entry("11-02 23:45", "11-05 00:00", task_title="出差"))
    assert fs.list_logs(db, days=1, through=date(2025, 11, 5)) == []
    stats = fs.time_stats(db, days=4, through=date(2025, 11, 4))
    assert [d["minutes"] for d in stats["by_day"]] == [0, 16, 1440, 1440]
    assert stats["total_minutes"] == sum(t["minutes"] for t in stats["by_task"]) == 2896
    assert fs.time_stats(db, 1, through=date(2025, 11, 3))["total_minutes"] == 1440


def test_same_name_different_tasks_and_title_snapshot(db):
    a, b = [tasks.create_task(db, TaskCreate(title="写作")) for _ in range(2)]
    fs.save_log(db, entry("11-01 08:00", "11-01 08:13", task_id=a.id, task_title="错误"))
    fs.save_log(db, entry("11-01 08:13", "11-01 08:25", task_id=b.id))
    tasks.update_task(db, a.id, title="改名")
    fs.save_log(db, entry("11-01 09:00", "11-01 09:02", task_id=a.id))
    end = date(2025, 11, 1)
    assert fs.time_stats(db, through=end)["by_task"] == [
        {"task_id": a.id, "task_title": "改名", "minutes": 15},
        {"task_id": b.id, "task_title": "写作", "minutes": 12},
    ]
    old_id = a.id
    tasks.purge_task(db, old_id)
    assert db.get(Task, old_id) is None
    history = fs.list_logs(db, through=end)
    assert [x.task_title for x in history] == ["改名", "写作", "写作"]
    assert [x.task_id for x in history] == [None, b.id, None]


def test_unknown_or_deleted_task_does_not_terminate_active_timer(db):
    task = tasks.create_task(db, TaskCreate(title="待删"))
    tasks.soft_delete_task(db, task.id)
    first = fs.start_timer(db, TimerStart(task_title="原来的计时"))
    with pytest.raises(LookupError, match="任务"):
        fs.start_timer(db, TimerStart(task_id=task.id))
    db.rollback()
    assert fs.current_log(db).id == first.id


def test_paused_timer_superseded_and_old_commands_cannot_stop_new_timer(db):
    with freeze_time("2025-11-20 17:25"):
        first = fs.start_timer(db, TimerStart(task_title="写作"))
    with freeze_time("2025-11-20 17:42"):
        fs.set_paused(db, first.id, True)
    with freeze_time("2025-11-20 17:55"):
        second = fs.start_timer(db, TimerStart(kind="break"))
        assert first.minutes == 17
        assert fs.stop_timer(db, first.id) is None
        with pytest.raises(ValueError, match="结束"):
            fs.set_paused(db, first.id, False)
        assert fs.current_log(db).id == second.id


def test_edit_keeps_only_pauses_inside_new_range(db):
    with freeze_time("2025-11-20 17:25"):
        first = fs.start_timer(db, TimerStart(task_title="初稿"))
    with freeze_time("2025-11-20 17:42"):
        fs.set_paused(db, first.id, True)
    with freeze_time("2025-11-20 17:55"):
        fs.set_paused(db, first.id, False)
    with freeze_time("2025-11-20 22:11"):
        fs.stop_timer(db, first.id)
    saved = fs.save_log(db, entry("11-20 17:45", "11-20 18:15", task_title="校对"), first.id)
    assert saved.minutes == 20 and saved.task_title == "校对"
    assert pauses(saved.pauses_json)[0][0] == saved.started_at
    saved = fs.save_log(db, entry("11-20 18:00", "11-20 18:15", kind="break"), first.id)
    assert saved.minutes == 15 and pauses(saved.pauses_json) == []
    assert fs.time_stats(db, through=date(2025, 11, 20))["total_minutes"] == 0


def test_simultaneous_starts_leave_one_active_timer(db):
    engine = db.get_bind()

    def start(i):
        with Session(engine, expire_on_commit=False) as other:
            return fs.start_timer(other, TimerStart(task_title=str(i))).id

    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(start, range(4)))
    rows = db.scalars(select(TimeLog).order_by(TimeLog.id)).all()
    assert [r.id for r in rows if r.ended_at is None] == [max(ids)]
    assert all(a.ended_at == b.started_at for a, b in pairwise(rows))
