"""日历互通。默认只导出独立日程，按需包含未完成任务的排期与截止节点。"""
from __future__ import annotations
from datetime import UTC, date, datetime, time as dtime, timedelta
from uuid import NAMESPACE_URL, uuid5
from icalendar import Calendar, Event as VEvent
from sqlalchemy import select
from sqlalchemy.orm import Session
from zhishi.domain.models import Event, Task, TaskScheduleEntry
from zhishi.domain.schedule.schemas import EventCreate
from zhishi.domain.schedule.service import create_event
from zhishi.domain.tasks.deadlines import deadline_time


def _component(kind: str, record: Event | TaskScheduleEntry | Task, title: str,
               day: date, start_time: str | None, end_time: str | None = None) -> VEvent:
    ve = VEvent()
    # 标识独立于日期和标题，改期、改名后重复导出沿用原 UID。
    ve.add("UID", str(uuid5(NAMESPACE_URL, f"zhishi:{kind}:{record.id}:{record.created_at.isoformat()}")))
    ve.add("DTSTAMP", datetime.now(UTC))
    ve.add("SUMMARY", title)
    if start_time:
        start = datetime.combine(day, dtime.fromisoformat(start_time))
        ve.add("DTSTART", start)
        if end_time:
            end = datetime.combine(day, dtime.fromisoformat(end_time))
            if end <= start:
                end += timedelta(days=1)
            ve.add("DTEND", end)
    else:
        ve.add("DTSTART", day)
        ve.add("DTEND", day + timedelta(days=1))
    if kind != "event" and not (start_time and end_time):
        ve.add("TRANSP", "TRANSPARENT")
    return ve


def export_ics(db: Session, *, events: bool = True, schedules: bool = False, deadlines: bool = False) -> str:
    cal = Calendar()
    cal.add("PRODID", "-//zhishi backend v2//CN")
    cal.add("VERSION", "2.0")
    cal.add("CALSCALE", "GREGORIAN")
    cal.add("X-WR-CALNAME", "知时日程")
    if events:
        for event in db.scalars(select(Event).order_by(Event.id)):
            ve = _component("event", event, event.title, event.date, event.start_time, event.end_time)
            if event.recur_rrule:
                ve.add("RRULE", event.recur_rrule)
            if event.location:
                ve.add("LOCATION", event.location)
            if event.notes:
                ve.add("DESCRIPTION", event.notes)
            cal.add_component(ve)

    active = (Task.deleted_at.is_(None), Task.status != "done")
    if schedules:
        query = (select(TaskScheduleEntry, Task.title).join(Task)
                 .where(*active).order_by(TaskScheduleEntry.id))
        for entry, title in db.execute(query):
            # 只有结束时间时用透明的时间点表达，避免把整天标为忙碌。
            end_only = not entry.start_time and entry.end_time
            prefix = "任务结束" if end_only else "任务"
            cal.add_component(_component("schedule", entry, f"{prefix} · {title}", entry.date,
                                         entry.start_time or entry.end_time, None if end_only else entry.end_time))
    if deadlines:
        query = select(Task).where(*active, Task.due_date.is_not(None)).order_by(Task.id)
        for task in db.scalars(query):
            cal.add_component(_component("deadline", task, f"截止 · {task.title}", task.due_date.date(),
                                         deadline_time(task)))
    return cal.to_ical().decode("utf-8")


def import_ics(db: Session, content: str) -> int:
    """导入 VEVENT 为独立日程。重复导入会新增记录。"""
    cal = Calendar.from_ical(content)
    created = 0
    for component in cal.walk("VEVENT"):
        summary = str(component.get("SUMMARY", "导入日程"))
        dtstart = component.get("DTSTART")
        if dtstart is None:
            continue
        dt = dtstart.dt
        day = dt.date() if isinstance(dt, datetime) else dt
        end = component["DTEND"].dt if "DTEND" in component else None
        same_day = isinstance(dt, datetime) and isinstance(end, datetime) and end.date() == day
        rrule = None
        if component.get("RRULE") is not None:
            rrule = component["RRULE"].to_ical().decode()
        location = str(component.get("LOCATION", "") or "")
        create_event(db, **EventCreate(
            title=summary, date=day, start_time=_hhmm(dt) if isinstance(dt, datetime) else None,
            end_time=_hhmm(end) if same_day else None, recur_rrule=rrule,
            location=location, notes=str(component.get("DESCRIPTION", "") or ""),
        ).model_dump())
        created += 1
    return created


def _hhmm(dt: datetime) -> str:
    return f"{dt.hour:02d}:{dt.minute:02d}"
