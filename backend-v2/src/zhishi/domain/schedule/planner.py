"""确定性日调度器（Motion 心法：LLM 管意图、算法管调度）。
排序：逾期>高优>截止近>创建早；装入工作时段空闲块，尊重每日容量。"""
from __future__ import annotations
from datetime import date, datetime, timedelta
from sqlalchemy import select
from sqlalchemy.orm import Session
from zhishi.domain import settingsvc
from zhishi.domain.models import ResearchTask, Task, TaskScheduleEntry
from zhishi.domain.schedule.conflicts import free_intervals
from zhishi.domain.schedule.service import day_schedule, expand_events_between
from zhishi.domain.tasks.deadlines import deadline_minute


def _to_min(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _priority_rank(p: str) -> int:
    return {"high": 0, "medium": 1, "low": 2}.get(p, 1)


def unscheduled(db: Session, today: date, task_ids: set[int] | None = None) -> list[Task]:
    """日排程和逾期重排共用候选。保留用户已有的计划，研究项目由项目排程管理。"""
    booked = select(TaskScheduleEntry.task_id).where(TaskScheduleEntry.date >= today)
    project = select(ResearchTask.task_id).where(ResearchTask.task_id.is_not(None))
    stmt = select(Task).where(
        Task.deleted_at.is_(None), Task.status.in_(("todo", "doing")),
        ~Task.id.in_(booked), ~Task.id.in_(project))
    if task_ids is not None:
        stmt = stmt.where(Task.id.in_(task_ids))
    return list(db.scalars(stmt))


def plan_day(db: Session, day: date, *, task_ids: set[int] | None = None) -> dict:
    """只读：为 day 生成建议排期（不写库）。返回 assignments/unassigned/capacity。"""
    working = settingsvc.working_hours(db)
    capacity = settingsvc.daily_capacity_minutes(db)
    lo, hi = _to_min(working[0]), _to_min(working[1])
    now = datetime.now().replace(second=0, microsecond=0)
    if day == now.date():
        lo = max(lo, now.hour * 60 + now.minute)
    booked = day_schedule(db, day)
    busy = [(_to_min(i["start_time"]), _to_min(i["end_time"]))
            for i in booked["tasks"] + expand_events_between(db, day, day)
            if i["start_time"] and i["end_time"]]
    blocks = free_intervals(lo, hi, busy)
    booked_ids = {t["task_id"] for t in booked["tasks"]}
    remaining = capacity - booked["total_estimated_minutes"]

    tasks = [t for t in unscheduled(db, now.date(), task_ids)
             if t.id not in booked_ids
             and (t.start_date is None or t.start_date.date() <= day)
             and (t.due_date is None or t.due_date.date() <= day + timedelta(days=3))]
    due = {t.id: deadline_minute(t) or datetime.max for t in tasks}
    tasks.sort(key=lambda t: (
        0 if due[t.id] < now else 1,
        _priority_rank(t.priority),
        due[t.id],
        t.id))
    assignments, unassigned = [], []
    for t in tasks:
        need = t.estimated_minutes or 60
        deadline = due[t.id]
        if deadline >= now and deadline.date() < day:
            unassigned.append({"task_id": t.id, "title": t.title,
                               "reason": "所选日期晚于截止日期", "estimated_minutes": need})
            continue
        if need > remaining:
            unassigned.append({"task_id": t.id, "title": t.title,
                               "reason": "超出当日容量", "estimated_minutes": need})
            continue
        # 已逾期的任务仍可重排。尚未到期的任务优先保留其当天的截止约束。
        cutoff = deadline.hour * 60 + deadline.minute if deadline.date() == day and deadline >= now else hi
        for block_idx, (b0, b1) in enumerate(blocks):
            if min(b1, cutoff) - b0 >= need:
                start, end = b0, b0 + need
                blocks[block_idx] = (b0 + need, b1)
                assignments.append({
                    "task_id": t.id, "title": t.title, "estimated_minutes": need,
                    "start": f"{start // 60:02d}:{start % 60:02d}",
                    "end": f"{end // 60:02d}:{end % 60:02d}"})
                remaining -= need
                break
        else:
            unassigned.append({"task_id": t.id, "title": t.title,
                               "reason": "截止前无连续空闲时段" if cutoff < hi else "无连续空闲时段",
                               "estimated_minutes": need})
    return {"date": day.isoformat(), "assignments": assignments,
            "unassigned": unassigned, "capacity_minutes": capacity}
