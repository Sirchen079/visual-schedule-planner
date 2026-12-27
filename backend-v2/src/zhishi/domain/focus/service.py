"""专注和休息共享一只本机计时器。历史按本地自然日查询，专注统计只含已结束的专注。"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from zhishi.domain.focus.schemas import LogInput, TimerStart
from zhishi.domain.focus.timeline import encode, finish, minutes_until, pauses
from zhishi.domain.models import Task, TimeLog
from zhishi.infra.local_clock import local_now


def current_log(db: Session) -> TimeLog | None:
    return db.scalar(select(TimeLog).where(TimeLog.ended_at.is_(None)).order_by(TimeLog.id.desc())
                     .execution_options(populate_existing=True))


def _begin(db: Session) -> None:
    # 主窗和对话工具都能操作计时器。先锁定再读取当前记录，再在同一事务内完成切换。
    conn = db.connection()
    if not conn.connection.driver_connection.in_transaction:
        conn.exec_driver_sql("BEGIN IMMEDIATE")


def _title(db: Session, payload: TimerStart, previous: TimeLog | None = None) -> str:
    if payload.task_id is None:
        return payload.task_title.strip()
    if previous and previous.task_id == payload.task_id and previous.task_title:
        return previous.task_title
    title = db.scalar(select(Task.title).where(Task.id == payload.task_id, Task.deleted_at.is_(None)))
    if title is None:
        raise LookupError("关联任务已移除，请重新选择。")
    return title


def _stop(log: TimeLog, end: datetime) -> None:
    log.ended_at = max(log.started_at, end)
    log.pauses_json, log.minutes = finish(log.started_at, log.ended_at, log.pauses_json)


def start_timer(db: Session, payload: TimerStart) -> TimeLog:
    _begin(db)
    title = _title(db, payload)
    running = current_log(db)
    now = local_now().replace(tzinfo=None)
    if running is not None:
        _stop(running, now)
    log = TimeLog(task_id=payload.task_id, task_title=title, kind=payload.kind, started_at=now)
    db.add(log)
    db.commit()
    db.refresh(log)
    return log


def stop_timer(db: Session, log_id: int | None) -> TimeLog | None:
    _begin(db)
    log = current_log(db)
    if log is None or (log_id is not None and log.id != log_id):
        db.commit()
        return None
    _stop(log, local_now().replace(tzinfo=None))
    db.commit()
    db.refresh(log)
    return log


def set_paused(db: Session, log_id: int, paused: bool) -> TimeLog:
    _begin(db)
    log = current_log(db)
    if not log or log.id != log_id:
        raise ValueError("这段计时已结束，请查看当前计时。")
    items = pauses(log.pauses_json)
    active = bool(items and items[-1][1] is None)
    if paused != active:
        now = local_now().replace(tzinfo=None)
        if paused:
            items.append((max(now, log.started_at), None))
        else:
            items[-1] = (items[-1][0], max(items[-1][0], now))
        log.pauses_json = encode(items)
    db.commit()
    db.refresh(log)
    return log


def save_log(db: Session, payload: LogInput, log_id: int | None = None) -> TimeLog:
    """补记、校正已结束的计时。半开区间允许两条记录首尾相接。"""
    start, end = payload.started_at, payload.ended_at
    if end <= start:
        raise ValueError("结束时间须晚于开始时间。")
    if end > local_now().replace(tzinfo=None):
        raise ValueError("只能记录已过去的时间，请调整结束时间。")
    _begin(db)
    if log_id is None:
        log = TimeLog(pauses_json="[]")
    else:
        log = db.get(TimeLog, log_id, populate_existing=True)
        if not log:
            raise LookupError("这条记录已删除。")
        if log.ended_at is None:
            raise ValueError("请先结束计时，再修改这条记录。")
    conflict = db.scalar(select(TimeLog).where(
        TimeLog.id != log_id, TimeLog.started_at < end,
        or_(TimeLog.ended_at.is_(None), TimeLog.ended_at > start),
        or_(TimeLog.ended_at.is_(None), TimeLog.ended_at > TimeLog.started_at),
    ).order_by(TimeLog.started_at))
    if conflict:
        label = conflict.task_title or ("休息" if conflict.kind == "break" else "专注")
        raise ValueError(f"和 {conflict.started_at:%m-%d %H:%M} 的「{label}」重叠，请调整时间。")
    log.task_title = _title(db, payload, log)
    log.task_id = payload.task_id
    log.kind = payload.kind
    log.started_at = start
    _stop(log, end)
    db.add(log)
    db.commit()
    db.refresh(log)
    return log


def period(days: int, through: date | None = None) -> tuple[datetime, datetime]:
    last = through or local_now().date()
    first = date.fromordinal(max(1, last.toordinal() - days + 1))
    until = (datetime.combine(last, time.max) if last == date.max
             else datetime.combine(last + timedelta(days=1), time.min))
    return datetime.combine(first, time.min), until


def list_logs(db: Session, days: int = 7, task_id: int | None = None,
              *, through: date | None = None) -> list[TimeLog]:
    since, until = period(days, through)
    stmt = select(TimeLog).where(
        TimeLog.started_at < until,
        or_(TimeLog.started_at >= since, TimeLog.ended_at > since, TimeLog.ended_at.is_(None)),
    )
    if task_id is not None:
        stmt = stmt.where(TimeLog.task_id == task_id)
    return list(db.scalars(stmt.order_by(TimeLog.started_at.desc(), TimeLog.id.desc())))


def daily_minutes(log: TimeLog, since: datetime, until: datetime):
    """分钟在累计满 60 秒时计入。先减去暂停，再切片，避免跨午夜重复截断。"""
    if log.ended_at is None:
        return
    start = log.started_at
    left = max(since, start)
    right = min(until, log.ended_at)
    if left >= right:
        return
    if start.date() == log.ended_at.date():
        yield left.date(), log.minutes
        return
    items = pauses(log.pauses_json)
    before = minutes_until(start, left, items)
    while left < right:
        stop = right if left.date() == right.date() else datetime.combine(
            left.date() + timedelta(days=1), time.min)
        after = minutes_until(start, stop, items)
        yield left.date(), after - before
        before = after
        left = stop


def time_stats(db: Session, days: int = 7, *, through: date | None = None) -> dict:
    through = through or local_now().date()
    since, until = period(days, through)
    by_day = {since.date() + timedelta(days=i): 0 for i in range((through - since.date()).days + 1)}
    by_task: dict[int | str, int] = defaultdict(int)
    titles: dict[int | str, str] = {}
    for log in list_logs(db, days, through=through):
        if log.ended_at is None or log.kind != "focus":
            continue
        label = log.task_title or "自由专注"
        key = log.task_id if log.task_id is not None else label
        titles.setdefault(key, label)
        for day, minutes in daily_minutes(log, since, until):
            by_day[day] += minutes
            by_task[key] += minutes
    return {
        "by_day": [{"date": d.isoformat(), "minutes": m} for d, m in by_day.items()],
        "by_task": [{"task_title": titles[key], "minutes": minutes,
                     **({"task_id": key} if isinstance(key, int) else {})}
                    for key, minutes in sorted(by_task.items(), key=lambda x: -x[1])],
        "total_minutes": sum(by_day.values()),
    }
