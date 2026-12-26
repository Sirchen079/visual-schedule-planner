import json
from datetime import date, datetime
from freezegun import freeze_time
from zhishi.domain.schedule import planner
from zhishi.domain.tasks import service as ts
from zhishi.domain.tasks.schemas import TaskCreate


def _mk(db, title, *, priority="medium", due=None, est=60):
    return ts.create_task(db, TaskCreate(title=title, priority=priority,
                                         due_date=due, estimated_minutes=est))


@freeze_time("2026-09-08 09:00")
def test_plan_day_orders_and_fits(db):
    hi = _mk(db, "高优任务", priority="high", est=60)
    lo = _mk(db, "低优任务", priority="low", est=60)
    od = _mk(db, "逾期任务", priority="medium", due=datetime(2026, 9, 7, 18), est=60)
    plan = planner.plan_day(db, date(2026, 9, 8))
    titles = [p["task_id"] for p in plan["assignments"]]
    assert titles[0] == od.id      # 逾期最优先
    assert titles[1] == hi.id      # 其次高优
    assert titles[-1] == lo.id
    assert plan["unassigned"] == []   # 工作时段装得下 3×60min


@freeze_time("2026-09-08 09:00")
def test_plan_day_respects_capacity(db):
    for i in range(6):
        _mk(db, f"任务{i}", est=120)           # 6×120min 远超全天
    plan = planner.plan_day(db, date(2026, 9, 8))
    total = sum(a["estimated_minutes"] for a in plan["assignments"])
    assert total <= 8 * 60                      # 容量约束
    assert plan["unassigned"]                   # 装不下的进入未安排


def test_reschedule_overdue(db):
    from zhishi.agent.tools import macro
    with freeze_time("2026-09-08 09:00"):
        t = _mk(db, "过期任务", due=datetime(2026, 9, 6, 18), est=60)
        out = __import__("json").loads(macro.reschedule_overdue(db))
    # 至少有一条逾期任务被重新排期。
    assert len(out["moved"]) >= 1
    from zhishi.domain.schedule import service as ss
    day = ss.day_schedule(db, date(2026, 9, 8))
    assert any(i["task_id"] == t.id for i in day["tasks"])


@freeze_time("2026-12-27 14:12:34")
def test_today_uses_the_remaining_workday_and_respects_task_dates(db):
    from zhishi.domain.schedule import service as ss
    day = date(2026, 12, 27)
    for title, clock in [("已过期", "14:00"), ("还有时间", "17:00"), ("只定日期", None)]:
        ts.create_task(db, TaskCreate(title=title, due_date=datetime(2026, 12, 27),
                                     due_time=clock, estimated_minutes=30))
    ts.create_task(db, TaskCreate(title="明天才开始", start_date=datetime(2026, 12, 28)))
    ss.create_event(db, title="周会", date=day, start_time="15:00", end_time="16:00")
    plan = planner.plan_day(db, day)
    assert [(a["title"], a["start"]) for a in plan["assignments"]] == [
        ("已过期", "14:12"), ("还有时间", "16:00"), ("只定日期", "16:30"),
    ]
    from zhishi.agent.tools import macro
    moved = json.loads(macro.reschedule_overdue(db))["moved"]
    assert [item["title"] for item in moved] == ["已过期"]
    assert moved[0]["start"] == "14:12"


@freeze_time("2026-12-27 19:00")
def test_after_hours_overdue_moves_to_the_next_available_workday(db):
    from zhishi.agent.tools import macro
    _mk(db, "过期任务", due=datetime(2026, 12, 26))
    assert planner.plan_day(db, date(2026, 12, 27))["assignments"] == []
    moved = json.loads(macro.reschedule_overdue(db, horizon_days=2))["moved"]
    assert [(item["to"], item["start"]) for item in moved] == [("2026-12-28", "09:00")]


@freeze_time("2026-12-27 09:00")
def test_workload_counts_planned_duration_then_estimate(db):
    from zhishi.domain.schedule import service as ss
    day = date(2026, 12, 27)
    short = _mk(db, "拆分首段", est=450)
    undated = _mk(db, "待定时间", est=45)
    _mk(db, "新任务", est=60)
    ss.assign_task_to_day(db, short.id, day, start_time="09:00", end_time="09:30")
    ss.assign_task_to_day(db, undated.id, day)
    assert ss.range_load(db, day, 1)[day.isoformat()]["estimated_minutes"] == 75
    assert ss.day_schedule(db, day)["total_estimated_minutes"] == 75
    assert [row["title"] for row in planner.plan_day(db, day)["assignments"]] == ["新任务"]


@freeze_time("2026-12-27 09:00")
def test_evening_deadline_cannot_be_placed_after_its_due_time(db):
    from zhishi.domain.schedule import service as ss
    day = date(2026, 12, 27)
    ss.create_event(db, title="全天讨论", date=day, start_time="09:00", end_time="16:30")
    ts.create_task(db, TaskCreate(title="提交", due_date=datetime(2026, 12, 27),
                                 due_time="17:00", estimated_minutes=60))
    _mk(db, "整理", est=30)
    plan = planner.plan_day(db, day)
    assert [row["title"] for row in plan["assignments"]] == ["整理"]
    assert plan["unassigned"][0]["reason"] == "截止前无连续空闲时段"


@freeze_time('2026-09-08 09:00')
def test_booked_work_uses_capacity_and_is_not_reassigned(db):
    from zhishi.domain.schedule import service as ss
    booked = _mk(db, '已经安排', est=450)
    ss.assign_task_to_day(db, booked.id, date(2026,9,8))
    _mk(db, '新任务', est=60)
    plan = planner.plan_day(db, date(2026,9,8))
    assert not plan['assignments']
    assert len(plan['unassigned']) == 1
    assert plan['unassigned'][0]['reason'] == '超出当日容量'


@freeze_time('2026-09-08 09:00')
def test_small_task_can_use_earlier_gap_and_nothing_escapes_working_hours(db):
    from zhishi.domain.schedule import service as ss
    day = date(2026,9,8)
    ss.create_event(db,title='上午会',date=day,start_time='09:30',end_time='10:00')
    ss.create_event(db,title='晚间会',date=day,start_time='20:00',end_time='21:00')
    _mk(db,'长任务',priority='high',est=90)
    short = _mk(db,'短任务',est=30)
    for i in range(6):
        _mk(db,f'余下{i}',est=90)
    plan = planner.plan_day(db,day)
    assert next(a for a in plan['assignments'] if a['task_id'] == short.id)['start'] == '09:00'
    assert all('09:00' <= a['start'] < a['end'] <= '18:00' for a in plan['assignments'])


@freeze_time("2026-12-27 09:00")
def test_plan_includes_in_progress_but_not_finished_or_already_booked_work(db):
    from zhishi.domain.schedule import service
    from zhishi.domain.subtasks import create_subtask

    working = _mk(db, "整理数据")
    create_subtask(db, working.id, title="分组")
    done = _mk(db, "已提交")
    ts.update_task(db, done.id, status="done")
    future = _mk(db, "已排到明天")
    service.assign_task_to_day(db, future.id, date(2026, 12, 28))
    plan = planner.plan_day(db, date(2026, 12, 27))
    assert [item["title"] for item in plan["assignments"]] == ["整理数据"]


@freeze_time("2026-12-27 11:30")
def test_reschedule_picks_up_overdue_in_progress_without_moving_future_entries(db):
    from zhishi.agent.tools import macro
    from zhishi.domain.subtasks import create_subtask
    from zhishi.domain.schedule import service

    for title, due in [("应重排", "11:29"), ("已安排", "10:30"), ("尚未过期", "11:30")]:
        task = ts.create_task(db, TaskCreate(title=title, due_date=datetime(2026, 12, 27), due_time=due))
        create_subtask(db, task.id, title="核对")
        if title == "已安排":
            service.assign_task_to_day(db, task.id, date(2026, 12, 28))
    moved = json.loads(macro.reschedule_overdue(db))["moved"]
    assert [item["title"] for item in moved] == ["应重排"]


@freeze_time("2026-12-27 09:00")
def test_unexpired_tasks_are_not_suggested_for_dates_after_the_deadline(db):
    _mk(db, "明早到期", due=datetime(2026, 12, 28, 9))
    plan = planner.plan_day(db, date(2026, 12, 29))
    assert plan["assignments"] == []
    assert plan["unassigned"][0]["reason"] == "所选日期晚于截止日期"
