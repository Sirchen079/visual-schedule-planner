from datetime import date, timedelta

from sqlalchemy import event

from zhishi.domain.models import Task
from zhishi.domain.schedule import conflicts as cf
from zhishi.domain.schedule import service as ss


def _mk(db, day, st, et, title="课"):
    ss.create_event(db, title=title, date=day, start_time=st, end_time=et)


def test_overlap_detected(db):
    d = date(2026, 9, 7)
    _mk(db, d, "08:00", "09:40")
    _mk(db, d, "09:30", "10:10", title="冲突课")
    cs = cf.check_conflicts(db, d, d)
    assert len(cs) == 1
    assert {item["title"] for item in cs[0]["items"]} == {"课", "冲突课"}


def test_weekly_conflicts_include_recurring_events_and_tasks_in_two_queries(db):
    first = date(2026, 12, 28)
    last = first + timedelta(days=6)
    ss.create_event(db, title="晨会", date=first - timedelta(days=1), start_time="08:30",
                    end_time="09:00", recur_rrule="FREQ=DAILY;COUNT=8")
    _mk(db, first, "08:50", "09:10")
    task = Task(title="提交报告")
    db.add(task)
    db.commit()
    ss.assign_task_to_day(db, task.id, last, start_time="08:00", end_time="08:45")
    reads = []

    def count(conn, cursor, statement, *args):
        if statement.lstrip().upper().startswith("SELECT"):
            reads.append(statement)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        rows = cf.check_conflicts(db, first, last)
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert len(reads) == 2
    assert [(row["date"], [item["title"] for item in row["items"]]) for row in rows] == [
        ("2026-12-28", ["晨会", "课"]), ("2027-01-03", ["晨会", "提交报告"])]


def test_adjacent_not_conflict(db):
    d = date(2026, 9, 7)
    _mk(db, d, "08:00", "09:40")
    _mk(db, d, "09:40", "11:20", title="连堂")
    assert cf.check_conflicts(db, d, d) == []


def test_find_free_slots(db):
    d = date(2026, 9, 7)
    _mk(db, d, "09:00", "10:30")
    _mk(db, d, "13:00", "14:00", title="午后")
    slots = cf.find_free_slots(db, d, working=("08:00", "18:00"), min_minutes=60)
    # 08:00-09:00(60) 排除（不足60? 恰60 应保留）、10:30-13:00(150)、14:00-18:00(240)
    spans = [(s["start"], s["end"], s["minutes"]) for s in slots]
    assert ("08:00", "09:00", 60) in spans
    assert ("10:30", "13:00", 150) in spans
    assert ("14:00", "18:00", 240) in spans


def test_outside_hours_do_not_erase_or_extend_free_time(db):
    d = date(2026, 9, 7)
    _mk(db, d, '06:00', '08:00')
    _mk(db, d, '20:00', '21:00')
    assert cf.find_free_slots(db, d, working=('09:00', '18:00')) == [
        {'start':'09:00', 'end':'18:00', 'minutes':540}]
    _mk(db, d, '17:00', '19:00')
    assert cf.find_free_slots(db, d, working=('09:00', '18:00')) == [
        {'start':'09:00', 'end':'17:00', 'minutes':480}]
