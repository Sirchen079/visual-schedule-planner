from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from zhishi.domain.journal import collection, service
from zhishi.domain.journal.schemas import JournalDraftInput, JournalUpsert
from zhishi.infra.local_clock import local_now
from zhishi.server.deps import get_db

DbSession = Annotated[Session, Depends(get_db)]

router = APIRouter(prefix="/api/journal", tags=["journal"])


# ---- typed 响应（openapi 从空 schema 变 $ref，字段与实际返回形状一致） ----


class JournalEntryOut(BaseModel):
    id: int
    date: str  # YYYY-MM-DD
    content: str
    mood: str | None = None
    created_at: datetime
    updated_at: datetime


class JournalDraftOut(JournalDraftInput):
    date: date


@router.get("/drafts", response_model=list[JournalDraftOut])
def list_drafts(db: DbSession):
    return service.list_drafts(db)


@router.put("/drafts/{day}", status_code=204)
def put_draft(day: date, payload: JournalDraftInput, db: DbSession) -> None:
    service.put_draft(db, day, payload)


@router.delete("/drafts/{day}", status_code=204)
def delete_draft(day: date, db: DbSession) -> None:
    service.delete_draft(db, day)


@router.get("/today", response_model=JournalEntryOut | None)
def today_entry(db: DbSession):
    return _entry_dict(service.get_entry(db, local_now().date()))


@router.get("", response_model=list[JournalEntryOut])
def list_entries(db: DbSession, limit: int = 50):
    return [_entry_dict(e) for e in service.list_entries(db, limit=limit)]


@router.get("/history", response_model=list[collection.JournalPreview])
def history(db: DbSession, limit: int = 30, before: date | None = None):
    return collection.history(db, before, limit)


def _call(operation, *args):
    try:
        return operation(*args)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except collection.JournalConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/selection", response_model=collection.JournalRange)
def count_entries(filters: collection.JournalFilter, db: DbSession):
    return collection.describe(db, filters)


@router.post("/export", response_class=Response)
def export_entries(filters: collection.JournalFilter, db: DbSession):
    return Response(
        _call(collection.export, db, filters),
        media_type="text/markdown",
        headers={
            "Content-Disposition": 'attachment; filename="zhishi-journal.md"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/trash", response_model=list[collection.JournalTrashItem])
def trash(db: DbSession):
    return collection.trash(db)


@router.get("/trash/{item_id}", response_model=collection.JournalTrashPage)
def trash_page(item_id: int, response: Response, db: DbSession):
    response.headers["Cache-Control"] = "no-store"
    return _call(collection.preview, db, item_id)


@router.post("/trash/{item_id}/restore", response_model=JournalEntryOut)
def restore(item_id: int, target: collection.RestoreJournal, db: DbSession):
    return _entry_dict(_call(collection.restore, db, item_id, target.day))


@router.delete("/trash/{item_id}", status_code=204)
def purge(item_id: int, db: DbSession) -> None:
    _call(collection.purge, db, item_id)


@router.post("/{day}/trash", response_model=collection.JournalTrashItem)
def move(day: date, body: collection.MoveJournal, db: DbSession):
    return _call(collection.move, db, day, body.expected_updated_at)


@router.get("/{day}", response_model=JournalEntryOut | None)
def get_entry(day: date, db: DbSession):
    return _entry_dict(service.get_entry(db, day))


@router.put("/{day}", response_model=JournalEntryOut)
def upsert_entry(day: date, payload: JournalUpsert, db: DbSession):
    from_editor = "expected_updated_at" in payload.model_fields_set
    if from_editor and not service.matches_version(db, day, payload.expected_updated_at):
        raise HTTPException(409, "日记已变更，请核对最新内容后再保存。")
    e = service.upsert(db, day, content=payload.content, mood=payload.mood, from_editor=from_editor)
    return _entry_dict(e)


@router.delete("/{day}", status_code=204)
def delete_entry(day: date, db: DbSession, expected_updated_at: datetime | None = None) -> None:
    if expected_updated_at and not service.matches_version(db, day, expected_updated_at):
        raise HTTPException(409, "日记已变更，请核对最新内容后再删除。")
    service.delete_entry(db, day)


def _entry_dict(e):
    if e is None:
        return None
    return {
        "id": e.id,
        "date": e.date.isoformat(),
        "content": e.content,
        "mood": e.mood,
        "created_at": e.created_at,
        "updated_at": e.updated_at,
    }
