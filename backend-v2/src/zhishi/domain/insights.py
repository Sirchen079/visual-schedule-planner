"""幕僚洞察：跨域确定性观察，短句输出（注入系统提示词'幕僚观察'段）。"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from zhishi.domain.habits.service import list_habits, snapshots
from zhishi.domain.models import Task
from zhishi.infra.local_clock import local_now


def compute_insights(db: Session, limit: int = 5) -> list[dict]:
    out: list[dict] = []
    out += _habit_insights(db)
    out += _task_insights(db, limit)
    out.sort(key=lambda x: {"high": 0, "mid": 1, "low": 2}[x["severity"]])
    return out[:limit]


def _habit_insights(db: Session) -> list[dict]:
    out = []
    for habit, st, _ in snapshots(db, list_habits(db)):
        if st["streak"] >= 2 and st["period_count"] < habit.target_count:
            unit, period = ("周", "本周") if habit.period == "weekly" else ("天", "今天")
            out.append(
                {
                    "kind": "habit_streak_risk",
                    "severity": "mid",
                    "text": f"「{habit.name}」已连续达标 {st['streak']} {unit}，"
                    f"{period}还差 {habit.target_count - st['period_count']} 次。",
                }
            )
    return out


def _task_insights(db: Session, limit: int) -> list[dict]:
    out = []
    soon = local_now().replace(tzinfo=None) + timedelta(days=2)
    tasks = db.execute(
        select(Task.title, Task.due_date, Task.subtasks.any()).where(
            Task.deleted_at.is_(None),
            Task.status != "done",
            Task.priority == "high",
            Task.due_date.is_not(None),
            Task.due_date <= soon,
        ).order_by(Task.due_date, Task.id).limit(limit)
    ).all()
    for title, due_date, has_subs in tasks:
        out.append(
            {
                "kind": "urgent_unplanned",
                "severity": "high",
                "text": f"高优任务「{title}」临近截止（{due_date:%m-%d}），"
                f"{'尚无子任务拆解' if not has_subs else '注意检查拆解与排期'}。",
            }
        )
    return out
