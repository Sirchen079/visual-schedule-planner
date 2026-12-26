"""本机记录检索。返回短摘要和定位信息，正文按原页面的读取流程加载。"""

from datetime import date, datetime
from typing import Literal

from dateutil.rrule import rrulestr
from pydantic import BaseModel, Field
from sqlalchemy import String, case, cast, func, or_, select
from sqlalchemy.orm import Session, load_only, selectinload

from zhishi.domain.models import (
    AIConversation,
    Event,
    JournalEntry,
    LibraryFile,
    ResearchProject,
    Subtask,
    Tag,
    Task,
    TaskScheduleEntry,
    task_tag,
)
from zhishi.domain.schedule.schemas import reminder_recurrence_supported
from zhishi.domain.tasks.deadlines import deadline_time
from zhishi.infra.local_clock import local_now

Kind = Literal["task", "event", "journal", "file", "project", "chat"]
MOODS = {"calm": "平静", "focused": "专注", "happy": "愉快", "tired": "疲惫", "anxious": "焦虑"}
STATUS = {"todo": "待办", "doing": "进行中", "done": "已完成"}


class SearchRequest(BaseModel):
    query: str
    scope: Kind | Literal["all"] = "all"
    limit: int = Field(4, ge=1, le=100)
    offset: int = Field(0, ge=0)


class LocalSearchHit(BaseModel):
    id: int
    title: str
    field: str = "标题"
    excerpt: str = ""
    detail: str = ""
    day: date | None = None
    clock: str | None = None


class SearchGroup(BaseModel):
    kind: Kind
    total: int
    items: list[LocalSearchHit]


def _snippet(text: str, query: str) -> str:
    pos = text.lower().find(query)
    left = max(0, pos - 10)
    right = max(0, pos) + min(len(query), 120) + 42
    return ("…" if left else "") + text[left:right].strip() + ("…" if right < len(text) else "")


def _event_day(event: Event, today: date) -> date:
    """重复系列只显示一次。优先今天或下次，已结束的系列定位到起始日。"""
    rule = event.recur_rrule
    if rule and reminder_recurrence_supported(rule):
        try:
            series = rrulestr(rule, dtstart=datetime.combine(event.date, datetime.min.time()))
            upcoming = series.after(datetime.combine(today, datetime.min.time()), inc=True)
            if upcoming:
                return upcoming.date()
        except (TypeError, ValueError, OverflowError):
            pass  # 与日历保持一致，无法展开的旧记录仍可从首日打开。
    return event.date


def search(db: Session, request: SearchRequest) -> list[SearchGroup]:
    term = request.query.strip().lower()
    today = local_now().date()
    groups = []

    # 中文、日期等无大小写的查询直接用 SQLite 匹配，英文和其他字母与前端统一。
    ignore_case = term.upper() != term

    def normalized(column):
        return func.search_lower(column) if ignore_case else column

    def contains(column):
        # instr 按原文匹配 % 和 _，不把它们当成 SQL 通配符。
        return func.instr(normalized(column), term) > 0

    def group(kind: Kind, stmt, render):
        total = 0
        if term:
            total = db.scalar(
                stmt.order_by(None).with_only_columns(func.count(), maintain_column_froms=True)
            )
        rows = db.execute(stmt.limit(request.limit).offset(request.offset)) if total else []
        groups.append(SearchGroup(kind=kind, total=total, items=[render(*row) for row in rows]))

    def rank(title):
        return case((normalized(title) == term, 0), (contains(title), 1), else_=2)

    if request.scope in ("all", "task"):
        notes = select(TaskScheduleEntry.task_id).where(contains(TaskScheduleEntry.note))
        tagged = select(task_tag.c.task_id).join(Tag).where(contains(Tag.name))
        steps = select(Subtask.task_id).where(contains(Subtask.title))
        stmt = (
            select(Task)
            .where(
                Task.deleted_at.is_(None),
                or_(
                    contains(Task.title),
                    contains(Task.notes),
                    Task.id.in_(tagged),
                    Task.id.in_(steps),
                    Task.id.in_(notes),
                ),
            )
            .options(selectinload(Task.subtasks), selectinload(Task.tags))
            .order_by(
                Task.status == "done", rank(Task.title), Task.updated_at.desc(), Task.id.desc()
            )
        )
        # 排期备注只取当前结果页命中的一条，不加载整个任务的历史排期。
        schedule_note = (
            notes.where(TaskScheduleEntry.task_id == Task.id)
            .order_by(
                TaskScheduleEntry.date.desc(),
                TaskScheduleEntry.id.desc(),
            )
            .with_only_columns(TaskScheduleEntry.note)
            .limit(1)
        )
        stmt = stmt.add_columns(schedule_note.scalar_subquery())

        def task_hit(task, note):
            hit = LocalSearchHit(
                id=task.id,
                title=task.title,
                detail=STATUS.get(task.status, task.status),
                day=task.due_date.date() if task.due_date else None,
                clock=deadline_time(task),
            )
            if term not in task.title.lower():
                for field, value in (
                    *(("子任务", s.title) for s in task.subtasks),
                    *(("标签", tag.name) for tag in task.tags),
                    ("说明", task.notes),
                    ("排期备注", note or ""),
                ):
                    if term in value.lower():
                        hit.field, hit.excerpt = field, _snippet(value, term)
                        break
            return hit

        group("task", stmt, task_hit)

    if request.scope in ("all", "event"):
        stmt = (
            select(Event)
            .where(or_(contains(Event.title), contains(Event.location), contains(Event.notes)))
            .order_by(rank(Event.title), Event.date.desc(), Event.id.desc())
        )

        def event_hit(event):
            hit = LocalSearchHit(
                id=event.id,
                title=event.title,
                day=_event_day(event, today),
                clock=event.start_time,
                detail="重复日程" if event.recur_rrule else "",
            )
            if term not in event.title.lower():
                if term in event.location.lower():
                    hit.field, hit.excerpt = "地点", _snippet(event.location, term)
                else:
                    hit.field, hit.excerpt = "备注", _snippet(event.notes, term)
            return hit

        group("event", stmt, event_hit)

    if request.scope in ("all", "journal"):
        mood = case(MOODS, value=JournalEntry.mood, else_=JournalEntry.mood)
        stmt = (
            select(JournalEntry)
            .where(
                or_(
                    contains(cast(JournalEntry.date, String)),
                    contains(JournalEntry.content),
                    contains(mood),
                )
            )
            .order_by(JournalEntry.date.desc())
        )

        def journal_hit(row):
            label = MOODS.get(row.mood, row.mood or "")
            field = "日期" if term in str(row.date) else "心情" if term in label.lower() else "正文"
            return LocalSearchHit(
                id=row.id,
                day=row.date,
                title=row.date.isoformat(),
                field=field,
                excerpt=_snippet(row.content, term),
                detail=label,
            )

        group("journal", stmt, journal_hit)

    if request.scope in ("all", "file"):
        stmt = (
            select(LibraryFile)
            .options(
                load_only(
                    LibraryFile.original_name,
                    LibraryFile.notes,
                    LibraryFile.uploaded_at,
                )
            )
            .where(
                LibraryFile.deleted_at.is_(None),
                or_(
                    contains(LibraryFile.original_name),
                    contains(LibraryFile.notes),
                ),
            )
            .order_by(
                rank(LibraryFile.original_name),
                LibraryFile.uploaded_at.desc(),
                LibraryFile.id.desc(),
            )
        )

        def file_hit(row):
            hit = LocalSearchHit(id=row.id, title=row.original_name, day=row.uploaded_at.date())
            if term not in row.original_name.lower():
                hit.field, hit.excerpt = "备注", _snippet(row.notes, term)
            return hit

        group("file", stmt, file_hit)

    if request.scope in ("all", "project"):
        stmt = (
            select(ResearchProject)
            .options(
                load_only(
                    ResearchProject.title,
                    ResearchProject.updated_at,
                    ResearchProject.status,
                )
            )
            .where(contains(ResearchProject.title))
            .order_by(
                rank(ResearchProject.title),
                ResearchProject.updated_at.desc(),
                ResearchProject.id.desc(),
            )
        )
        group(
            "project",
            stmt,
            lambda row: LocalSearchHit(
                id=row.id,
                title=row.title,
                day=row.updated_at.date(),
                detail="已归档" if row.status == "archived" else "",
            ),
        )

    if request.scope in ("all", "chat"):
        stmt = (
            select(AIConversation)
            .options(
                load_only(
                    AIConversation.title,
                    AIConversation.updated_at,
                )
            )
            .where(contains(AIConversation.title))
            .order_by(
                rank(AIConversation.title),
                AIConversation.updated_at.desc(),
                AIConversation.id.desc(),
            )
        )
        group(
            "chat",
            stmt,
            lambda row: LocalSearchHit(id=row.id, title=row.title, day=row.updated_at.date()),
        )
    return groups
