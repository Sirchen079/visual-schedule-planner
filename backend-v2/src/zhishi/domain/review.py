"""按天或自然周汇总本地记录。历史复盘和模型使用同一份数据。"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date, datetime, time, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from zhishi.domain.focus.service import time_stats
from zhishi.domain.models import AIReport, Tag, Task, task_tag
from zhishi.infra.search_text import contains_text

TASK_LIMIT = 20
ReviewKind = Literal["daily", "weekly"]


def matches(term: str):
    return or_(contains_text(AIReport.title, term), contains_text(AIReport.content, term))


class ReviewDay(BaseModel):
    date: date
    created: int = 0
    completed: int = 0
    minutes: int = 0


class ReviewTask(BaseModel):
    id: int
    title: str
    date: date


class FocusItem(BaseModel):
    task_id: int | None = None
    task_title: str
    minutes: int


class Review(BaseModel):
    report_type: ReviewKind
    period_start: date
    period_end: date
    days: list[ReviewDay]
    created_count: int
    completed_count: int
    due_count: int
    overdue_count: int
    completed: list[ReviewTask]
    due_in_period: list[ReviewTask]
    overdue: list[ReviewTask]
    focus_minutes: int
    by_task: list[FocusItem]


def window(kind: str, day: date) -> tuple[date, date]:
    if kind != "weekly":
        return day, day
    monday = day - timedelta(days=day.weekday())
    return monday, date.fromordinal(min(monday.toordinal() + 6, date.max.toordinal()))


def overview(db: Session, kind: ReviewKind, day: date) -> Review:
    """按实际完成时间归档，从仍未完成的任务中找出本期截止及此前积压。"""
    start, end = window(kind, day)
    first, last = datetime.combine(start, time.min), datetime.combine(end, time.max)
    days = (end - start).days + 1
    stats = time_stats(db, days=days, through=end)
    daily = {item.date: item for item in (ReviewDay(**r) for r in stats["by_day"])}
    # SQLite date() 将 23:59:59.999500 四舍五入到次日，直接按本地日期前缀分组。
    created_day = func.substr(Task.created_at, 1, 10)
    for created, count in db.execute(
        select(created_day, func.count(Task.id))
        .where(Task.deleted_at.is_(None), Task.created_at.between(first, last))
        .group_by(created_day)
    ):
        daily[date.fromisoformat(created)].created = count

    done = db.execute(
        select(Task.id, Task.title, Task.completed_at)
        .where(Task.deleted_at.is_(None), Task.status == "done",
               Task.completed_at.between(first, last))
        .order_by(Task.completed_at.desc(), Task.id.desc())
    ).all()
    for _, _, stamp in done:
        daily[stamp.date()].completed += 1

    pending = db.execute(
        select(Task.id, Task.title, Task.due_date)
        .where(Task.deleted_at.is_(None), Task.status != "done",
               Task.created_at <= last, Task.due_date <= last)
        .order_by(Task.due_date, Task.due_time, Task.id)
    ).all()
    due, past = [], []
    for row in pending:
        (past if row.due_date < first else due).append(row)

    def sample(rows):
        return [ReviewTask(id=tid, title=title, date=stamp.date())
                for tid, title, stamp in rows[:TASK_LIMIT]]

    return Review(
        report_type=kind, period_start=start, period_end=end, days=list(daily.values()),
        created_count=sum(d.created for d in daily.values()), completed_count=len(done),
        due_count=len(due), overdue_count=len(past), completed=sample(done),
        due_in_period=sample(due), overdue=sample(past),
        focus_minutes=stats["total_minutes"],
        by_task=[FocusItem.model_validate(item) for item in stats["by_task"][:TASK_LIMIT]
                 if item["minutes"]],
    )


def by_tag(db: Session, review: Review) -> list[dict]:
    """标签只涵盖本期新增或完成的任务。"""
    first = datetime.combine(review.period_start, time.min)
    last = datetime.combine(review.period_end, time.max)
    completed = (Task.status == "done") & Task.completed_at.between(first, last)
    rows = db.execute(
        select(Tag.name, func.count().label("n"), func.count().filter(completed))
        .select_from(task_tag).join(Task, Task.id == task_tag.c.task_id)
        .join(Tag, Tag.id == task_tag.c.tag_id)
        .where(Task.deleted_at.is_(None), or_(Task.created_at.between(first, last), completed))
        .group_by(Tag.id).order_by(func.count().desc(), Tag.name).limit(10)
    )
    return [{"tag": tag, "total": total, "done": done} for tag, total, done in rows]


def _literal(value: str) -> str:
    # 任务名是纯文本。避免标题中的符号生成链接、公式、HTML 或额外段落。
    return re.sub(r"([\\`*_{}\[\]()<>#$|~^!=])", r"\\\1", " ".join(value.splitlines()))


def markdown(review: Review) -> str:
    """保存本机快照。计数覆盖全部记录，清单显示范围明确标注。"""
    lines = [(f"完成 **{review.completed_count}** 项任务，新增 **{review.created_count}** 项，"
              f"专注 **{review.focus_minutes}** 分钟。")]
    if len(review.days) > 1:
        lines.extend(["", "## 每日记录", "", "| 日期 | 完成 | 新增 | 专注（分钟） |",
                      "| --- | ---: | ---: | ---: |"])
        lines.extend(f"| {d.date:%m-%d} | {d.completed} | {d.created} | {d.minutes} |"
                     for d in review.days)
    for heading, items, count in (
        ("已完成", review.completed, review.completed_count),
        ("本期截止，仍未完成", review.due_in_period, review.due_count),
        ("更早截止，仍未完成", review.overdue, review.overdue_count),
    ):
        if items:
            extra = f"（共 {count} 项，列出 {len(items)} 项）" if count > len(items) else ""
            lines.extend(["", "## " + heading + extra, ""])
            lines.extend(f"- {task.date}　{_literal(task.title)}" for task in items)
    if review.by_task:
        lines.extend(["", "## 专注用时", ""])
        duplicates = Counter(item.task_title for item in review.by_task)
        for item in review.by_task:
            suffix = f"（任务 #{item.task_id}）" if item.task_id and duplicates[item.task_title] > 1 else ""
            lines.append(f"- {_literal(item.task_title)}{suffix}　{item.minutes} 分钟")
        other = review.focus_minutes - sum(item.minutes for item in review.by_task)
        if other:
            lines.append(f"- 其他　{other} 分钟")
    return "\n".join(lines)
