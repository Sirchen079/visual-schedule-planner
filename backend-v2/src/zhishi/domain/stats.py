"""确定性统计：summary/daily/by_tag/by_priority + 逾期风险分。不依赖 AI。"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, time, timedelta

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from zhishi.domain.models import Tag, Task, task_tag
from zhishi.domain.tasks.deadlines import deadline_minute
from zhishi.infra.local_clock import local_now

# ---- typed 响应面（openapi 200 schema 定型；字段即各函数回包实形） ----

class StatsSummary(BaseModel):
    """任务面汇总计数。"""
    todo: int
    doing: int
    done: int
    overdue: int
    due_today: int
    due_7d: int


class StatsDailyPoint(BaseModel):
    """单日完成/新建计数（daily 序列项，date 为 YYYY-MM-DD）。"""
    date: str
    completed: int
    created: int


class StatsTagItem(BaseModel):
    """按标签聚合（by-tag 序列项，按 total 降序）。"""
    tag: str
    total: int
    done: int


class StatsPriorityItem(BaseModel):
    """按优先级聚合（by-priority 序列项，fixed high/medium/low）。"""
    priority: str
    todo: int
    doing: int
    done: int


class RiskItem(BaseModel):
    """逾期风险分条目（risk 序列项，score 降序；规则分见 risk）。"""
    task_id: int
    title: str
    score: int
    due_date: str | None = None


def task_snapshot(db: Session, now: datetime, limit: int = 0) -> dict:
    """汇总与晨报名单从同一批截止分钟生成，取样不截断总数。"""
    now = now.replace(second=0, microsecond=0)
    counts = Counter()
    week_end = now.date().toordinal() + 7
    overdue, today = [], []
    due_week = 0
    rows = db.execute(select(Task.id, Task.status, Task.title, Task.due_date, Task.due_time)
                      .where(Task.deleted_at.is_(None), Task.created_at <= datetime.combine(now.date(), time.max)))
    for row in rows:
        counts[row.status] += 1
        if row.status == "done" or row.due_date is None:
            continue
        due = deadline_minute(row)
        if due < now:
            overdue.append((due, row.id, row.title))
        elif due.date().toordinal() < week_end:
            due_week += 1
            if due.date() == now.date():
                today.append((due, row.id, row.title))
    return {
        "summary": {"todo": counts["todo"], "doing": counts["doing"], "done": counts["done"],
                    "overdue": len(overdue), "due_today": len(today), "due_7d": due_week},
        "overdue": [t for _, _, t in sorted(overdue)[:limit]] if limit else [],
        "due_in_period": [t for _, _, t in sorted(today)[:limit]] if limit else [],
    }


def summary(db: Session) -> dict:
    return task_snapshot(db, local_now().replace(tzinfo=None))["summary"]


def daily(db: Session, days: int = 14) -> list[dict]:
    today = local_now().date()
    first = today - timedelta(days=days - 1)
    added, done = Counter(), Counter()
    for created, completed, status in db.execute(
            select(Task.created_at, Task.completed_at, Task.status).where(
                Task.deleted_at.is_(None), (Task.created_at >= first) | (Task.completed_at >= first))):
        added[created.date()] += 1
        if completed and status == "done":
            done[completed.date()] += 1
    return [{"date": d.isoformat(), "completed": done[d], "created": added[d]}
            for d in (first + timedelta(days=n) for n in range(days))]


def by_tag(db: Session, *, through: date | None = None) -> list[dict]:
    stmt = (
        select(Tag.name, func.count(), func.count().filter(Task.status == "done"))
        .select_from(task_tag).join(Task, Task.id == task_tag.c.task_id)
        .join(Tag, Tag.id == task_tag.c.tag_id)
        .where(Task.deleted_at.is_(None))
        .group_by(Tag.id).order_by(func.count().desc(), Tag.name)
    )
    if through:
        stmt = stmt.where(Task.created_at <= datetime.combine(through, time.max))
    return [{"tag": tag, "total": total, "done": done} for tag, total, done in db.execute(stmt)]


def by_priority(db: Session) -> list[dict]:
    counts = Counter(db.execute(select(Task.priority, Task.status)
                                .where(Task.deleted_at.is_(None))))
    return [{"priority": priority, **{s: counts[priority, s] for s in ("todo", "doing", "done")}}
            for priority in ("high", "medium", "low")]


def risk(db: Session, limit: int = 10) -> list[dict]:
    """规则分：逾期 50 起（每满 1 天 +5，至 +20）；2 天内截止且进度<半 30；
    进行中停滞 3 天 20；高优且无截止无排期 15。"""
    now = local_now().replace(tzinfo=None, second=0, microsecond=0)
    out = []
    for t in db.scalars(select(Task).where(Task.deleted_at.is_(None), Task.status != "done")):
        score = 0
        due = deadline_minute(t)
        if due and due < now:
            score = 50 + min(20, (now - due).days * 5)
        elif due and due <= now + timedelta(days=2) and t.progress < 50:
            score = 30
        elif t.status == "doing" and now - t.updated_at > timedelta(days=3):
            score = 20
        elif t.priority == "high" and t.due_date is None:
            score = 15
        if score > 0:
            out.append({"task_id": t.id, "title": t.title, "score": score,
                        "due_date": t.due_date.isoformat() if t.due_date else None})
    return sorted(out, key=lambda x: -x["score"])[:limit]
