"""OKR：KR 三种进度模式——manual 手动填值；tag_task_count 标签任务完成数；
habit_checkins 习惯打卡数（后两类实时滚动计算）。"""

from __future__ import annotations

from typing import NamedTuple

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session, selectinload

from zhishi.domain.goals.schemas import GoalCreate, KeyResultCreate, KeyResultUpdate
from zhishi.domain.models import Goal, Habit, HabitLog, KeyResult, Tag, Task, task_tag
from zhishi.infra.local_clock import local_now


def create_goal(db: Session, payload: GoalCreate) -> Goal:
    goal = Goal(**payload.model_dump())
    db.add(goal)
    db.commit()
    db.refresh(goal)
    return goal


def get_goal(db: Session, goal_id: int, include_deleted: bool = False) -> Goal:
    stmt = select(Goal).where(Goal.id == goal_id).options(selectinload(Goal.key_results))
    if not include_deleted:
        stmt = stmt.where(Goal.deleted_at.is_(None))
    goal = db.scalar(stmt)
    if goal is None:
        raise LookupError(f"goal {goal_id} 不存在")
    return goal


def list_goals(db: Session, include_deleted: bool = False) -> list[Goal]:
    """include_deleted 只控制「是否含软删行」——已删行 status 保持原值，以 deleted_at 辨识
    （参数语义由 include_archived 改名对齐，行为不再混入归档含义）。"""
    stmt = select(Goal).options(selectinload(Goal.key_results))
    if not include_deleted:
        stmt = stmt.where(Goal.deleted_at.is_(None))
    return list(db.scalars(stmt.order_by(Goal.sort_order, Goal.id)))


def list_trash(db: Session) -> list[Goal]:
    return list(
        db.scalars(
            select(Goal)
            .where(Goal.deleted_at.is_not(None))
            .options(selectinload(Goal.key_results))
            .order_by(Goal.deleted_at.desc())
        )
    )


def update_goal(db: Session, goal_id: int, **fields) -> Goal:
    goal = get_goal(db, goal_id)
    for key, value in fields.items():
        if value is not None or key in {"start_date", "end_date"}:
            setattr(goal, key, value)
    db.commit()
    db.refresh(goal)
    return goal


def delete_goal(db: Session, goal_id: int) -> None:
    get_goal(db, goal_id).deleted_at = local_now().replace(tzinfo=None)
    db.commit()


def restore_goal(db: Session, goal_id: int) -> Goal:
    goal = get_goal(db, goal_id, include_deleted=True)
    goal.deleted_at = None
    db.commit()
    db.refresh(goal)
    return goal


def purge_goal(db: Session, goal_id: int) -> None:
    """硬删目标（对齐 tasks 回收站模式）：仅回收站中的可 purge；
    key_results 随 ORM cascade（all, delete-orphan）级联删除。"""
    goal = get_goal(db, goal_id, include_deleted=True)
    if goal.deleted_at is None:
        raise ValueError("目标不在回收站，须先软删除再 purge")
    db.delete(goal)
    db.commit()


def add_key_result(db: Session, goal_id: int, payload: KeyResultCreate) -> KeyResult:
    goal = get_goal(db, goal_id)
    kr = KeyResult(**payload.model_dump())
    if kr.kind == "habit_checkins":
        if kr.habit_id is not None:
            habit = db.get(Habit, kr.habit_id)
            if habit is None or habit.deleted_at is not None:
                raise LookupError("习惯不存在")
            kr.link = habit.name
        else:
            kr.habit_id = db.scalar(
                select(func.min(Habit.id)).where(Habit.name == kr.link, Habit.deleted_at.is_(None))
            )
    else:
        kr.habit_id = None
    goal.key_results.append(kr)
    db.commit()
    db.refresh(kr)
    return kr


def update_kr_progress(db: Session, kr_id: int, *, current_value: float) -> KeyResult:
    return update_key_result(db, kr_id, KeyResultUpdate(current_value=current_value))


def update_key_result(db: Session, kr_id: int, changes: KeyResultUpdate) -> KeyResult:
    kr = db.get(KeyResult, kr_id)
    if kr is None:
        raise LookupError(f"kr {kr_id} 不存在")
    if changes.current_value is not None and kr.kind in {"tag_task_count", "habit_checkins"}:
        raise ValueError("这项进度由关联记录自动计算。")
    for field, value in changes.model_dump(exclude_none=True).items():
        setattr(kr, field, value)
    db.commit()
    db.refresh(kr)
    return kr


def delete_key_result(db: Session, kr_id: int) -> None:
    kr = db.get(KeyResult, kr_id)
    if kr is None:
        raise LookupError(f"kr {kr_id} 不存在")
    kr.goal.key_results.remove(kr)
    db.commit()


class Progress(NamedTuple):
    current: float
    habit_deleted: bool = False


def progress_values(db: Session, krs: list[KeyResult]) -> dict[int, Progress]:
    """按每个目标的起止日期批量统计；手动进度只读原值。"""
    values = {kr.id: Progress(kr.current_value) for kr in krs}
    tag_ids = [kr.id for kr in krs if kr.kind == "tag_task_count"]
    habit_ids = [kr.id for kr in krs if kr.kind == "habit_checkins"]
    if tag_ids:
        completed = func.date(Task.completed_at)
        counts = db.execute(
            select(KeyResult.id, func.count(Task.id))
            .join(Goal, Goal.id == KeyResult.goal_id)
            .join(Tag, Tag.name == KeyResult.link)
            .join(task_tag, task_tag.c.tag_id == Tag.id)
            .join(Task, Task.id == task_tag.c.task_id)
            .where(
                KeyResult.id.in_(tag_ids),
                Task.deleted_at.is_(None),
                Task.status == "done",
                Task.completed_at.is_not(None),
                (Goal.start_date.is_(None) | (completed >= Goal.start_date)),
                (Goal.end_date.is_(None) | (completed <= Goal.end_date)),
            )
            .group_by(KeyResult.id)
        )
        values.update(dict.fromkeys(tag_ids, Progress(0.0)))
        values.update({kr_id: Progress(float(count)) for kr_id, count in counts})
    if habit_ids:
        # 旧版只存名字。如果同名，沿用最先建立且仍在跟踪的习惯。
        legacy = (
            select(func.min(Habit.id))
            .where(Habit.name == KeyResult.link, Habit.deleted_at.is_(None))
            .correlate(KeyResult)
            .scalar_subquery()
        )
        counts = db.execute(
            select(KeyResult.id, Habit.deleted_at, func.sum(HabitLog.count))
            .join(Goal, Goal.id == KeyResult.goal_id)
            .join(Habit, Habit.id == func.coalesce(KeyResult.habit_id, legacy))
            .outerjoin(
                HabitLog,
                and_(
                    HabitLog.habit_id == Habit.id,
                    Habit.deleted_at.is_(None),
                    Goal.start_date.is_(None) | (HabitLog.date >= Goal.start_date),
                    Goal.end_date.is_(None) | (HabitLog.date <= Goal.end_date),
                ),
            )
            .where(KeyResult.id.in_(habit_ids))
            .group_by(KeyResult.id)
        )
        values.update(dict.fromkeys(habit_ids, Progress(0.0)))
        for kr_id, deleted_at, count in counts:
            values[kr_id] = Progress(float(count or 0), deleted_at is not None)
    return values


def _percent(current: float, target: float) -> int:
    return 0 if target <= 0 else min(100, max(0, int(current / target * 100 + 0.5)))


def kr_progress(db: Session, kr: KeyResult) -> tuple[float, int]:
    current = progress_values(db, [kr])[kr.id].current
    return current, _percent(current, kr.target_value)


def progress_items(krs: list[KeyResult], values: dict[int, Progress]) -> list[dict]:
    return [
        {
            "kr_id": kr.id,
            "title": kr.title,
            "kind": kr.kind,
            "target_value": kr.target_value,
            "current_value": values[kr.id].current,
            **({"habit_deleted": True} if values[kr.id].habit_deleted else {}),
            "unit": kr.unit,
            "progress": _percent(values[kr.id].current, kr.target_value),
        }
        for kr in krs
    ]


def goal_progress(db: Session, goal_id: int) -> list[dict]:
    krs = get_goal(db, goal_id).key_results
    return progress_items(krs, progress_values(db, krs))
