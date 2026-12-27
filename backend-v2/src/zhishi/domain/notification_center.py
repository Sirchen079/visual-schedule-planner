"""Search and resolve local notifications without rewriting the original reminder text."""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, load_only

from zhishi.domain.models import AIRun, Event, NotificationLog, Task
from zhishi.infra.search_text import contains_text


class NotificationOut(BaseModel):
    id: int
    task_id: int | None = None
    kind: str
    title: str
    body: str
    remind_at: datetime
    read_at: datetime | None = None
    target_path: str | None = None


class NotificationQuery(BaseModel):
    query: str = ""
    kind: Literal["reminder", "event_reminder", "bill_reminder", "ai_run", "followup", "research_watch"] | None = None
    unread_only: bool = False
    limit: int = Field(20, ge=1, le=100)
    offset: int = Field(0, ge=0)


class NotificationPage(BaseModel):
    items: list[NotificationOut]
    total: int
    offset: int
    unread: int


class NotificationDigest(BaseModel):
    latest: NotificationOut | None
    count: int
    through_id: int


def pending_digest(db: Session, after_id: int) -> NotificationDigest:
    # The clock on a recovered reminder can be older than every visible notification.
    # Group all newly inserted unread rows by id and present the newest scheduled time.
    clauses = (NotificationLog.id > after_id, NotificationLog.read_at.is_(None))
    count, highest = db.execute(select(func.count(), func.max(NotificationLog.id)).where(*clauses)).one()
    latest = None
    if count:
        rows = recent(db, 1, clauses=(*clauses, NotificationLog.id <= highest))
        latest = rows[0] if rows else None
    return NotificationDigest(latest=latest, count=count, through_id=highest or after_id)


def _event_link(item: NotificationLog, events: dict[int, Event]) -> str | None:
    from zhishi.domain.schedule.service import occurrence_day

    stored = re.fullmatch(r"/calendar\?date=(\d{4}-\d{2}-\d{2})&event=([1-9]\d*)", item.target_path)
    if not stored:
        return None
    event = events.get(int(stored[2]))
    if not event or not (item.dedupe_key or "").startswith(f"event:{event.id}:{event.created_at.isoformat()}:"):
        return None
    day = occurrence_day(event.date, event.recur_rrule, date.fromisoformat(stored[1]), exact=True)
    return f"/calendar?date={day}&event={event.id}"


def resolve(db: Session, rows: list[NotificationLog]) -> list[NotificationOut]:
    task_ids = {row.task_id for row in rows if row.task_id}
    tasks = dict(db.execute(select(Task.id, Task.deleted_at).where(Task.id.in_(task_ids))).all()) if task_ids else {}
    event_ids = {int(key[1]) for row in rows if row.kind == "event_reminder" and row.target_path
                 and (key := re.match(r"event:([1-9]\d*):", row.dedupe_key or ""))}
    events = {e.id: e for e in db.scalars(select(Event).where(Event.id.in_(event_ids)).options(
        load_only(Event.id, Event.date, Event.created_at, Event.recur_rrule)))} if event_ids else {}
    runs = {r.id: r.dedupe_key[len("ai-run-"):].rsplit("-", 1)[0] for r in rows
            if r.kind == "ai_run" and (r.dedupe_key or "").startswith("ai-run-")}
    conversations = dict(db.execute(select(AIRun.run_id, AIRun.conversation_id).where(
        AIRun.run_id.in_(runs.values()))).all()) if runs else {}

    result = []
    for item in rows:
        target = item.target_path
        if item.kind == "reminder":
            target = None
            if item.task_id in tasks:
                page = "trash" if tasks[item.task_id] else "board"
                target = f"/{page}?task={item.task_id}"
        elif item.kind == "event_reminder":
            target = _event_link(item, events)
        elif item.id in runs:
            cid = conversations.get(runs[item.id])
            target = f"/chat?conversation={cid}" if cid else None
        result.append(NotificationOut(
            id=item.id, task_id=item.task_id, kind=item.kind, title=item.title, body=item.body,
            remind_at=item.remind_at, read_at=item.read_at, target_path=target or None,
        ))
    return result


def recent(db: Session, limit: int = 50, *, unread_only: bool = False, offset: int = 0,
           clauses=()) -> list[NotificationOut]:
    stmt = select(NotificationLog).where(*clauses)
    if unread_only:
        stmt = stmt.where(NotificationLog.read_at.is_(None))
    rows = db.scalars(stmt.order_by(NotificationLog.remind_at.desc(), NotificationLog.id.desc())
                      .offset(offset).limit(limit))
    return resolve(db, list(rows))


def unread_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(NotificationLog).where(
        NotificationLog.read_at.is_(None))) or 0


def search_notifications(db: Session, *, query: str = "", kind: str | None = None,
                         unread_only: bool = False, offset: int = 0, limit: int = 20) -> NotificationPage:
    clauses = []
    term = query.strip().lower()
    if term:
        clauses.append(or_(contains_text(NotificationLog.title, term), contains_text(NotificationLog.body, term)))
    if kind:
        clauses.append(NotificationLog.kind == kind)
    unread = unread_count(db)
    if unread_only and not clauses:
        total = unread
    else:
        count = select(func.count()).select_from(NotificationLog).where(*clauses)
        if unread_only:
            count = count.where(NotificationLog.read_at.is_(None))
        total = db.scalar(count)
    offset = min(offset, max(0, (total - 1) // limit * limit))
    items = recent(db, limit, unread_only=unread_only, offset=offset, clauses=clauses) if total else []
    return NotificationPage(items=items, total=total, offset=offset, unread=unread)


def open_notification(db: Session, notification_id: int) -> NotificationOut | None:
    item = db.get(NotificationLog, notification_id)
    if item is None:
        return None
    if not item.read_at:
        item.read_at = datetime.now()
    opened, = resolve(db, [item])
    db.commit()
    return opened
