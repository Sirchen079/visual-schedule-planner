"""一次打卡增加一次计数，连续纪录以达标的自然日或自然周计算。"""

from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from zhishi.domain.habits.schemas import HabitCreate, HabitUpdate
from zhishi.domain.models import Habit, HabitLog, KeyResult
from zhishi.infra.local_clock import local_now


def create_habit(db: Session, payload: HabitCreate) -> Habit:
    habit = Habit(**payload.model_dump())
    db.add(habit)
    db.commit()
    db.refresh(habit)
    return habit


def _get(db: Session, habit_id: int) -> Habit:
    habit = db.get(Habit, habit_id)
    if habit is None or habit.deleted_at is not None:
        raise LookupError(f"habit {habit_id} 不存在")
    return habit


def update_habit(db: Session, habit_id: int, payload: HabitUpdate) -> Habit:
    habit = _get(db, habit_id)
    if payload.name and payload.name != habit.name:
        linked = KeyResult.habit_id == habit_id
        first = db.scalar(
            select(Habit.id)
            .where(Habit.name == habit.name, Habit.deleted_at.is_(None))
            .order_by(Habit.id)
        )
        if first == habit_id:
            linked = linked | (KeyResult.habit_id.is_(None) & (KeyResult.link == habit.name))
        db.execute(
            update(KeyResult)
            .where(KeyResult.kind == "habit_checkins", linked)
            .values(habit_id=habit_id, link=payload.name)
        )
    for key, value in payload.model_dump(exclude_none=True).items():
        setattr(habit, key, value)
    db.commit()
    return habit


def delete_habit(db: Session, habit_id: int) -> None:
    _get(db, habit_id).deleted_at = local_now().replace(tzinfo=None)
    db.commit()


def restore_habit(db: Session, habit_id: int) -> Habit:
    habit = db.get(Habit, habit_id)
    if habit is None:
        raise LookupError("习惯不存在")
    habit.deleted_at = None
    db.commit()
    return habit


def list_trash(db: Session) -> list[Habit]:
    return list(
        db.scalars(
            select(Habit)
            .where(Habit.deleted_at.is_not(None))
            .order_by(Habit.deleted_at.desc(), Habit.id.desc())
        )
    )


def list_habits(db: Session) -> list[Habit]:
    return list(
        db.scalars(
            select(Habit).where(Habit.deleted_at.is_(None)).order_by(Habit.sort_order, Habit.id)
        )
    )


def check_in(
    db: Session, habit_id: int, day: date | None = None, *, commit: bool = True
) -> HabitLog:
    _get(db, habit_id)
    day = day or local_now().date()
    db.execute(
        insert(HabitLog)
        .values(habit_id=habit_id, date=day, count=1)
        .on_conflict_do_update(
            index_elements=["habit_id", "date"], set_={"count": HabitLog.count + 1}
        )
    )
    log = db.scalars(
        select(HabitLog)
        .filter_by(habit_id=habit_id, date=day)
        .execution_options(populate_existing=True)
    ).one()
    if commit:
        db.commit()
    return log


def uncheck(db: Session, habit_id: int, day: date) -> None:
    _get(db, habit_id)
    where = (HabitLog.habit_id == habit_id, HabitLog.date == day)
    db.execute(update(HabitLog).where(*where).values(count=HabitLog.count - 1))
    db.execute(delete(HabitLog).where(*where, HabitLog.count <= 0))
    db.commit()


def list_logs(db: Session, habit_id: int, days: int = 30) -> list[HabitLog]:
    today = local_now().date()
    since = today - timedelta(days=days - 1)
    return list(
        db.scalars(
            select(HabitLog)
            .where(HabitLog.habit_id == habit_id, HabitLog.date.between(since, today))
            .order_by(HabitLog.date)
        )
    )


def _status(habit: Habit, counts: dict[date, int], today: date) -> dict:
    weekly = habit.period == "weekly"
    step = timedelta(days=7 if weekly else 1)
    target = max(1, habit.target_count)
    start = today - timedelta(days=today.weekday()) if weekly else today
    periods = counts
    if weekly:
        periods = defaultdict(int)
        for day, count in counts.items():
            periods[day - timedelta(days=day.weekday())] += count
    current = periods.get(start, 0)
    # 今天或本周尚未结束，未达标时保留上一周期的连续纪录。
    cursor = start if current >= target else start - step
    streak = 0
    while periods.get(cursor, 0) >= target:
        streak += 1
        cursor -= step
    return {
        "today_count": counts.get(today, 0),
        "period_count": current,
        "streak": streak,
        "done_today": counts.get(today, 0) >= target,
    }


def snapshots(db: Session, habits: list[Habit], history_days: int = 0):
    """一次取齐各习惯的次数。进度和近几天的打卡带来自同一份记录。"""
    if not habits:
        return []
    today = local_now().date()
    first = today - timedelta(days=history_days - 1)
    rows = db.execute(
        select(HabitLog.habit_id, HabitLog.date, HabitLog.count)
        .where(HabitLog.habit_id.in_([h.id for h in habits]), HabitLog.date <= today)
        .order_by(HabitLog.habit_id, HabitLog.date)
    )
    by_id = defaultdict(dict)
    for habit_id, day, count in rows:
        by_id[habit_id][day] = count
    out = []
    for habit in habits:
        counts = by_id[habit.id]
        recent = (
            [{"date": str(day), "count": count} for day, count in counts.items() if day >= first]
            if history_days
            else []
        )
        out.append((habit, _status(habit, counts, today), recent))
    return out


def habit_status(db: Session, habit_id: int) -> dict:
    return snapshots(db, [_get(db, habit_id)])[0][1]
