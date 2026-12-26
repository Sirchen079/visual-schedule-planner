"""日记：一天一篇（date upsert）。"""
from __future__ import annotations
from datetime import date, datetime
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from zhishi.domain.journal.schemas import JournalDraftInput
from zhishi.domain.models import JournalDraft, JournalEntry


def list_drafts(db: Session) -> list[JournalDraft]:
    return list(db.scalars(select(JournalDraft).order_by(JournalDraft.date.desc())))


def put_draft(db: Session, day: date, draft: JournalDraftInput) -> None:
    db.merge(JournalDraft(date=day, **draft.model_dump()))
    db.commit()


def delete_draft(db: Session, day: date) -> None:
    db.execute(delete(JournalDraft).where(JournalDraft.date == day))
    db.commit()


def matches_version(db: Session, day: date, expected: datetime | None) -> bool:
    """在同一写事务中核对用户打开的版本，并完成随后保存或删除。"""
    db.connection().exec_driver_sql('BEGIN IMMEDIATE')
    entry = get_entry(db, day)
    return (entry.updated_at if entry else None) == expected


def upsert(db: Session, day: date, *, content: str = "", mood: str | None = None,
           from_editor: bool = False) -> JournalEntry:
    entry = get_entry(db, day)
    if entry is None:
        entry = JournalEntry(date=day, content=content, mood=mood)
        db.add(entry)
    else:
        entry.content, entry.mood = content, mood
    if from_editor:
        # 只清掉本次保存的内容。AI 或其它来源写入日记时保留手写草稿。
        db.execute(delete(JournalDraft).where(JournalDraft.date == day,
                    JournalDraft.content == content, JournalDraft.mood == mood))
    db.commit()
    db.refresh(entry)
    return entry


def get_entry(db: Session, day: date) -> JournalEntry | None:
    return db.scalar(select(JournalEntry).where(JournalEntry.date == day))


def list_entries(db: Session, limit: int = 50) -> list[JournalEntry]:
    return list(db.scalars(select(JournalEntry).order_by(JournalEntry.date.desc()).limit(limit)))


def delete_entry(db: Session, day: date) -> None:
    entry = get_entry(db, day)
    if entry is not None:
        db.delete(entry)
        db.commit()
