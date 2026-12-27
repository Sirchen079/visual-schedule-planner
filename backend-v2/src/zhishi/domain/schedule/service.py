"""任务排期：task+date 唯一（同日重复 assign = 更新时间）。
day/month/range 聚合视图供前端与AI 排程共用。"""
from __future__ import annotations
import json
from collections import defaultdict
from datetime import date, datetime, time as dtime, timedelta
from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload
from zhishi.domain.models import Task, TaskScheduleEntry
from zhishi.domain.schedule.schemas import ScheduledTaskCreate, ScheduleEntryCreate, ScheduleEntryUpdate
from zhishi.domain.tasks.schemas import TaskCreate
from zhishi.domain.tasks.deadlines import deadline_time
from zhishi.domain.tasks.service import create_task


class EntryAlreadyExists(ValueError):
    def __init__(self, day: date):
        super().__init__(f"这项任务在 {day} 已有排期。请调整当天的排期，或选择其他日期。")


def _check_times(start: str | None, end: str | None) -> None:
    if start and end and end <= start:
        raise ValueError('同一天的结束时间须晚于开始时间。调整排期时请核对起止时间。')


def entry_for_day(db: Session, task_id: int, day: date) -> TaskScheduleEntry | None:
    return db.scalar(select(TaskScheduleEntry).where(
        TaskScheduleEntry.task_id == task_id, TaskScheduleEntry.date == day))


def assign_task_to_day(db: Session, task_id: int, day: date, *,
                       start_time: str | None = None, end_time: str | None = None,
                       source: str = "manual", note: str = "", commit: bool = True,
                       create_only: bool = False) -> TaskScheduleEntry:
    task = db.get(Task, task_id)
    if task is None or task.deleted_at is not None:
        raise LookupError(f"task {task_id} 不存在")
    entry = entry_for_day(db, task_id, day)
    if entry is not None and create_only:
        raise EntryAlreadyExists(day)
    slot = ScheduleEntryCreate(task_id=task_id, date=day, start_time=start_time, end_time=end_time)
    _check_times(slot.start_time or (entry and entry.start_time),
                 slot.end_time or (entry and entry.end_time))
    if entry is None:
        entry = TaskScheduleEntry(task_id=task_id, date=day, source=source)
        db.add(entry)
    # 再次安排同一天或只补充备注时，未提供的时间沿用原值。
    if start_time is not None:
        entry.start_time = start_time
    if end_time is not None:
        entry.end_time = end_time
    if note:
        entry.note = note
    if commit:
        db.commit()
    else:
        db.flush()
    db.refresh(entry)
    return entry


def create_scheduled_task(db: Session, data: ScheduledTaskCreate) -> TaskScheduleEntry:
    """沿用两个领域操作的同一个事务。首次排期写入成功后一起提交。"""
    task = create_task(db, TaskCreate(title=data.title), commit=False)
    return assign_task_to_day(db, task.id, data.date, start_time=data.start_time,
                              end_time=data.end_time, note=data.note)


def update_entry(db: Session, entry_id: int, patch: ScheduleEntryUpdate) -> TaskScheduleEntry:
    entry = db.get(TaskScheduleEntry, entry_id)
    if entry is None:
        raise LookupError(f"entry {entry_id} 不存在")
    if patch.date and patch.date != entry.date and entry_for_day(db, entry.task_id, patch.date):
        raise EntryAlreadyExists(patch.date)
    # 时间字段缺省时保留原值，显式 null 表示清空，支持改回只排日期。
    changes = patch.model_dump(exclude_unset=True)
    _check_times(changes.get("start_time", entry.start_time), changes.get("end_time", entry.end_time))
    for key, value in changes.items():
        if value is not None or key in ("start_time", "end_time"):
            setattr(entry, key, value)
    db.commit()
    db.refresh(entry)
    return entry


def delete_entry(db: Session, entry_id: int) -> None:
    entry = db.get(TaskScheduleEntry, entry_id)
    if entry is None:
        raise LookupError(f"entry {entry_id} 不存在")
    db.delete(entry)
    db.commit()


def list_entries(db: Session, *, task_id: int | None = None,
                 date_from: date | None = None,
                 date_to: date | None = None) -> list[TaskScheduleEntry]:
    """entries 读取面：默认近 30 天窗口 [今天-29, 今天]；
    只给一端时另一端按 30 天窗推算。不过滤任务软删态——清理/管理工具需要看到全部行。"""
    if date_to is None and date_from is None:
        date_to = date.today()
        date_from = date_to - timedelta(days=29)
    elif date_to is None:
        date_to = date_from + timedelta(days=29)
    elif date_from is None:
        date_from = date_to - timedelta(days=29)
    stmt = select(TaskScheduleEntry).where(TaskScheduleEntry.date.between(date_from, date_to))
    if task_id is not None:
        stmt = stmt.where(TaskScheduleEntry.task_id == task_id)
    return list(db.scalars(stmt.order_by(TaskScheduleEntry.date, TaskScheduleEntry.id)))


def _entries_between(db: Session, start: date, end: date) -> list[tuple[TaskScheduleEntry, Task]]:
    stmt = (select(TaskScheduleEntry, Task)
            .join(Task, Task.id == TaskScheduleEntry.task_id)
            .where(Task.deleted_at.is_(None),
                   TaskScheduleEntry.date >= start, TaskScheduleEntry.date <= end))
    return [(entry, task) for entry, task in db.execute(stmt)]


def task_entries(db: Session, task_id: int) -> list[TaskScheduleEntry]:
    """任务详情读取全部已保存排期，不受列表默认的近 30 天窗口限制。"""
    task = db.get(Task, task_id)
    if task is None or task.deleted_at is not None:
        raise LookupError(f"task {task_id} 不存在")
    return list(db.scalars(select(TaskScheduleEntry).where(TaskScheduleEntry.task_id == task_id)
                           .order_by(TaskScheduleEntry.date, TaskScheduleEntry.start_time, TaskScheduleEntry.id)))


def booked_minutes(item: dict) -> int:
    """优先使用当次起止时间，只定日期或单端时间时才使用任务预估。"""
    start, end = item["start_time"], item["end_time"]
    if start and end and start < end:
        a, b = dtime.fromisoformat(start), dtime.fromisoformat(end)
        return (b.hour - a.hour) * 60 + b.minute - a.minute
    return item["estimated_minutes"] or 0


def scheduled_tasks(db: Session, start: date, end: date) -> dict[date, list[dict]]:
    grouped = defaultdict(list)
    for entry, task in _entries_between(db, start, end):
        grouped[entry.date].append({
            "entry_id": entry.id, "task_id": task.id, "title": task.title,
            "start_time": entry.start_time, "end_time": entry.end_time,
            "estimated_minutes": task.estimated_minutes, "source": entry.source, "note": entry.note,
        })
    for items in grouped.values():
        items.sort(key=lambda item: item["start_time"] or "99:99")
    return grouped


def day_schedule(db: Session, day: date) -> dict:
    items = scheduled_tasks(db, day, day).get(day, [])
    return {"date": day.isoformat(),
            "tasks": items, "total_estimated_minutes": sum(map(booked_minutes, items))}


def month_schedule(db: Session, year: int, month: int) -> list[dict]:
    start = date(year, month, 1)
    end = date(year + (month == 12), (month % 12) + 1, 1) - timedelta(days=1)
    by_date: dict[date, int] = defaultdict(int)
    for e, _t in _entries_between(db, start, end):
        by_date[e.date] += 1
    # 独立日程按 RRULE 月窗展开计数（单双周课隔周 +1）
    events_by_date: dict[date, int] = defaultdict(int)
    for item in expand_events_between(db, start, end):
        events_by_date[date.fromisoformat(item["date"])] += 1
    return [{"date": d.isoformat(), "task_count": by_date.get(d, 0),
             "event_count": events_by_date.get(d, 0)}
            for d in _daterange(start, end)]


def range_load(db: Session, start: date, days: int) -> dict[str, dict]:
    """每日任务明细保留原预估，总时长按当次排期计算。"""
    end = start + timedelta(days=days - 1)
    by_date: dict[date, list[dict]] = defaultdict(list)
    for e, t in _entries_between(db, start, end):
        by_date[e.date].append({"task_id": t.id, "title": t.title,
                                "start_time": e.start_time, "end_time": e.end_time,
                                "estimated_minutes": t.estimated_minutes})
    return {d.isoformat(): {
        "items": by_date.get(d, []),
        "estimated_minutes": sum(map(booked_minutes, by_date.get(d, []))),
    } for d in _daterange(start, end)}


def _daterange(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


# ---- 独立日程 events ----
from dateutil.rrule import rrulestr
from zhishi.domain.models import Event, InboxItem, NotificationLog
from zhishi.domain.schedule.schemas import EventCreate, EventUpdate, reminder_recurrence_supported


def create_event(db: Session, *, commit: bool = True, **fields) -> Event:
    """字段即 EventCreate 字段（title/date/start_time/end_time/location/category/recur_rrule/notes）。"""
    values = EventCreate(**fields).model_dump()
    values['remind_offsets'] = json.dumps(values['remind_offsets'])
    event = Event(**values)
    db.add(event)
    if commit:
        db.commit()
    else:
        db.flush()
    db.refresh(event)
    return event


def get_event(db: Session, event_id: int) -> Event:
    event = db.get(Event, event_id)
    if event is None:
        raise LookupError(f"event {event_id} 不存在")
    return event


def update_event(db: Session, event_id: int, patch: EventUpdate) -> Event:
    event = get_event(db, event_id)
    changes = patch.model_dump(exclude_unset=True)
    current = {key: getattr(event, key) for key in EventCreate.model_fields}
    current['remind_offsets'] = event_reminder_offsets(event)
    # Validate the merged state so a partial edit cannot leave an unusable reminder.
    EventCreate(**{**current, **changes})
    if 'remind_offsets' in changes:
        changes['remind_offsets'] = json.dumps(sorted(set(changes['remind_offsets'])))
    for key, value in changes.items():
        setattr(event, key, value)
    db.commit()
    db.refresh(event)
    return event


def event_reminder_offsets(event: Event) -> list[int]:
    try:
        offsets = json.loads(event.remind_offsets or '[]')
        if isinstance(offsets, list):
            return sorted({n for n in offsets if type(n) is int and 0 <= n <= 10080})[:8]
    except (ValueError, TypeError):
        pass
    return []


def delete_event(db: Session, event_id: int) -> None:
    event = get_event(db, event_id)
    # SQLite may reuse the last row's id. Preserve the history, detach its links.
    db.execute(update(InboxItem).where(
        InboxItem.kind == "event", InboxItem.target_id == event_id).values(target_id=None))
    db.execute(update(NotificationLog).where(
        NotificationLog.kind == "event_reminder",
        NotificationLog.dedupe_key.startswith(f"event:{event_id}:")).values(target_path=""))
    db.delete(event)
    db.commit()


def occurrence_day(anchor: date, rule: str | None, preferred: date | None = None, *, exact: bool = False) -> date:
    """优先指定场次。搜索可取之后的场次，旧提醒只能匹配原日。无匹配时回到首场。"""
    if rule and reminder_recurrence_supported(rule):
        try:
            start = datetime.combine(anchor, dtime.min)
            series = rrulestr(rule, dtstart=start)
            first = series.after(datetime.combine(preferred or anchor, dtime.min), inc=True)
            if preferred and (first is None or (exact and first.date() != preferred)):
                first = series.after(start, inc=True)
            if first:
                return first.date()
        except (TypeError, ValueError, OverflowError):
            pass  # 无法展开的旧记录仍可从起始日打开。
    return anchor


def occurrence_dates(anchor: date, rrule: str, start: date, end: date) -> list[date]:
    """日历、提醒和编辑预览共用闭区间内的出现日期。COUNT 从系列首日计算。"""
    rule = rrulestr(rrule, dtstart=datetime.combine(anchor, dtime.min))
    return [dt.date() for dt in rule.between(
        datetime.combine(start, dtime.min), datetime.combine(end, dtime.max), inc=True)]


def _expand_one(event: Event, start: date, end: date) -> list[date]:
    if not event.recur_rrule:
        return [event.date] if start <= event.date <= end else []
    try:
        return occurrence_dates(event.date, event.recur_rrule, start, end)
    except ValueError:
        return [event.date] if start <= event.date <= end else []


def expand_events_between(db: Session, start: date, end: date) -> list[dict]:
    out: list[dict] = []
    # 只展开窗口内的独立日程和可能跨入这个窗口的重复系列。
    query = select(Event).where(Event.date <= end, (Event.date >= start) | Event.recur_rrule.is_not(None))
    for event in db.scalars(query):
        for d in _expand_one(event, start, end):
            out.append({"event_id": event.id, "title": event.title, "date": d.isoformat(),
                        "start_time": event.start_time, "end_time": event.end_time,
                        "location": event.location, "category": event.category,
                        "repeat_note": event.repeat_note})
    return sorted(out, key=lambda x: (x["date"], x["start_time"] or "99:99"))


def unified_day(db: Session, day: date) -> dict:
    return {"date": day.isoformat(), "items": unified_range(db, day, day)}


def unified_range(db: Session, start: date, end: date) -> list[dict]:
    """日历和今日共用：独立日程、任务排期、开始日及截止日。

    子任务没有独立日期，随父任务安排显示；读取时投影，不复制为独立日程。
    """
    from sqlalchemy import or_

    items = [{"kind": "event", **e} for e in expand_events_between(db, start, end)]
    pairs = _entries_between(db, start, end)
    lower = datetime.combine(start, dtime.min)
    upper = datetime.combine(end + timedelta(days=1), dtime.min)
    tasks = list(db.scalars(select(Task).where(
        Task.deleted_at.is_(None),
        or_(Task.id.in_({t.id for _, t in pairs}),
            (Task.due_date >= lower) & (Task.due_date < upper),
            (Task.start_date >= lower) & (Task.start_date < upper)),
    ).options(selectinload(Task.subtasks))))
    details = {t.id: {
        "task_id": t.id, "title": t.title, "task_status": t.status,
        "subtasks": [{"id": s.id, "title": s.title, "done": s.done}
                     for s in sorted(t.subtasks, key=lambda s: s.id)],
    } for t in tasks}
    scheduled_days = {(t.id, e.date) for e, t in pairs}
    for entry, task in pairs:
        items.append({**details[task.id], "kind": "task", "entry_id": entry.id,
                      "date": entry.date.isoformat(), "start_time": entry.start_time,
                      "end_time": entry.end_time, "category": "task"})
    for task in tasks:
        due = task.due_date.date() if task.due_date else None
        if due and start <= due <= end:
            items.append({**details[task.id], "kind": "task_due", "date": due.isoformat(),
                          "start_time": deadline_time(task), "end_time": None, "category": "task"})
        begins = task.start_date.date() if task.start_date else None
        if (begins and start <= begins <= end and begins != due
                and (task.id, begins) not in scheduled_days):
            items.append({**details[task.id], "kind": "task_start", "date": begins.isoformat(),
                          "start_time": None, "end_time": None, "category": "task"})
    return sorted(items, key=lambda x: (x["date"], x.get("start_time") or "99:99", x["kind"],
                                       x.get("event_id", x.get("task_id", 0))))
