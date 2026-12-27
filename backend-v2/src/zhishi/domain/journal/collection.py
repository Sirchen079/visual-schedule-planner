"""已保存日记的检索、导出和按删除版本恢复。手写草稿始终独立。"""

from datetime import date, datetime

from pydantic import BaseModel, Field
from sqlalchemy import String, case, cast, delete, func, or_, select
from sqlalchemy.orm import Session

from zhishi.domain.journal import service
from zhishi.domain.models import DeletedJournal, JournalDraft, JournalEntry
from zhishi.infra.local_clock import local_now
from zhishi.infra.search_text import contains_text

MOODS = {"calm": "平静", "focused": "专注", "happy": "愉快", "tired": "疲惫", "anxious": "焦虑"}


class JournalFilter(BaseModel):
    start: date | None = None
    end: date | None = None
    query: str = ""


class JournalRange(BaseModel):
    count: int
    first: date | None
    last: date | None


class JournalPreview(BaseModel):
    date: date
    content: str
    mood: str | None


class JournalTrashItem(BaseModel):
    id: int
    date: date
    deleted_at: datetime
    length: int
    occupied: bool


class JournalTrashPage(JournalTrashItem):
    content: str
    mood: str | None
    suggestion: date | None = None


class MoveJournal(BaseModel):
    expected_updated_at: datetime


class RestoreJournal(BaseModel):
    day: date | None = Field(default=None, description="默认恢复到原日期")


class JournalConflict(ValueError):
    pass


def matches(term: str):
    mood = case(MOODS, value=JournalEntry.mood, else_=JournalEntry.mood)
    return or_(
        contains_text(cast(JournalEntry.date, String), term),
        contains_text(JournalEntry.content, term),
        contains_text(mood, term),
    )


def history(db: Session, before: date | None, limit: int) -> list[JournalPreview]:
    """以日期为游标，只取目录需要的开头。旧版全文列表保持原样。"""
    stmt = select(
        JournalEntry.date,
        func.substr(func.ltrim(JournalEntry.content, " \r\n\t　"), 1, 80).label("content"),
        JournalEntry.mood,
    )
    if before:
        stmt = stmt.where(JournalEntry.date < before)
    rows = db.execute(stmt.order_by(JournalEntry.date.desc()).limit(limit)).mappings()
    return [JournalPreview(**row) for row in rows]


def _selection(filters: JournalFilter):
    stmt = select(JournalEntry)
    if filters.start:
        stmt = stmt.where(JournalEntry.date >= filters.start)
    if filters.end:
        stmt = stmt.where(JournalEntry.date <= filters.end)
    if term := filters.query.strip().lower():
        stmt = stmt.where(matches(term))
    return stmt


def describe(db: Session, filters: JournalFilter) -> JournalRange:
    count, first, last = db.execute(
        _selection(filters).with_only_columns(
            func.count(JournalEntry.id), func.min(JournalEntry.date), func.max(JournalEntry.date)
        )
    ).one()
    return JournalRange(count=count, first=first, last=last)


def export(db: Session, filters: JournalFilter) -> str:
    rows = db.scalars(_selection(filters).order_by(JournalEntry.date))
    pages = []
    for entry in rows:
        mood = MOODS.get(entry.mood, entry.mood)
        header = f"## {entry.date}" + (f" · {mood}" if mood else "")
        pages.append(f"{header}\n\n{entry.content}\n")
    if not pages:
        raise LookupError("这个范围内没有已保存的日记。")
    return "# 知时日记\n\n" + "\n".join(pages)


def _summary():
    return select(
        DeletedJournal.id,
        DeletedJournal.date,
        DeletedJournal.deleted_at,
        func.length(func.trim(DeletedJournal.content)).label("length"),
        JournalEntry.id.is_not(None).label("occupied"),
    ).outerjoin(JournalEntry, JournalEntry.date == DeletedJournal.date)


def trash(db: Session) -> list[JournalTrashItem]:
    stmt = _summary().order_by(DeletedJournal.deleted_at.desc(), DeletedJournal.id.desc())
    return [JournalTrashItem(**row) for row in db.execute(stmt).mappings()]


def _nearest_empty(db: Session, day: date) -> date | None:
    occupied = set(db.scalars(select(JournalEntry.date).union_all(select(JournalDraft.date))))
    today = local_now().date().toordinal()
    center = min(day.toordinal(), today)
    for distance in range(len(occupied) + 1):
        for candidate in (center - distance, center + distance):
            if 1 <= candidate <= today and date.fromordinal(candidate) not in occupied:
                return date.fromordinal(candidate)
    return None


def preview(db: Session, item_id: int) -> JournalTrashPage:
    stmt = _summary().add_columns(DeletedJournal.content, DeletedJournal.mood)
    item = db.execute(stmt.where(DeletedJournal.id == item_id)).mappings().one_or_none()
    if item is None:
        raise LookupError("该日记已离开回收站。")
    result = JournalTrashPage(**item)
    if result.occupied:
        result.suggestion = _nearest_empty(db, result.date)
    return result


def move(db: Session, day: date, expected: datetime) -> JournalTrashItem:
    if not service.matches_version(db, day, expected):
        raise JournalConflict("日记已变更，请核对最新内容后再删除。")
    entry = service.get_entry(db, day)
    item = DeletedJournal(
        date=day,
        content=entry.content,
        mood=entry.mood,
        created_at=entry.created_at,
        updated_at=entry.updated_at,
    )
    db.add(item)
    db.delete(entry)
    db.commit()
    return JournalTrashItem(
        id=item.id,
        date=day,
        deleted_at=item.deleted_at,
        length=len(item.content.strip(" ")),
        occupied=False,
    )


def restore(db: Session, item_id: int, day: date | None) -> JournalEntry:
    db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    item = db.get(DeletedJournal, item_id)
    if item is None:
        raise LookupError("该日记已离开回收站。")
    target = day or item.date
    if service.get_entry(db, target):
        raise JournalConflict(f"{target} 已有日记，换一个空白日期再恢复。")
    entry = JournalEntry(
        date=target,
        content=item.content,
        mood=item.mood,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )
    db.add(entry)
    db.delete(item)
    db.commit()
    return entry


def purge(db: Session, item_id: int) -> None:
    if not db.execute(delete(DeletedJournal).where(DeletedJournal.id == item_id)).rowcount:
        raise LookupError("该日记已离开回收站。")
    db.commit()
