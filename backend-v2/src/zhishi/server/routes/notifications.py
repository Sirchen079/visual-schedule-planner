from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from zhishi.domain import notifications as service
from zhishi.domain.notification_center import (
    NotificationDigest,
    NotificationOut,
    NotificationPage,
    NotificationQuery,
    open_notification,
    pending_digest,
    search_notifications,
)
from zhishi.server.deps import get_db
from zhishi.server.routes.ai import EnableOut

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


class UnreadOut(BaseModel):
    """未读数（前端 30s 轮询依据）。"""
    count: int


@router.get("", response_model=list[NotificationOut])
def list_notifications(limit: int = 50, unread_only: bool = False, db: Session = Depends(get_db)):
    return service.list_notifications(db, limit=limit, unread_only=unread_only)


@router.post("/search", response_model=NotificationPage)
def search(filters: NotificationQuery, db: Session = Depends(get_db)):
    return search_notifications(db, **filters.model_dump())


@router.get("/pending", response_model=NotificationDigest)
def pending(after_id: int = 0, db: Session = Depends(get_db)):
    return pending_digest(db, after_id)


@router.post("/{notification_id}/open", response_model=NotificationOut)
def open_item(notification_id: int, db: Session = Depends(get_db)):
    item = open_notification(db, notification_id)
    if item is None:
        raise HTTPException(404, "通知已不存在")
    return item


@router.get("/unread", response_model=UnreadOut)
def unread(db: Session = Depends(get_db)):
    return {"count": service.unread_count(db)}


@router.post("/{notification_id}/read", response_model=EnableOut,
             response_model_exclude_none=True)   # 回 {"ok": true}，无 enabled 键（实形守恒）
def mark_read(notification_id: int, db: Session = Depends(get_db)):
    service.mark_read(db, notification_id)
    return {"ok": True}


@router.post("/read-all", response_model=EnableOut,
             response_model_exclude_none=True)   # 同上
def mark_all_read(db: Session = Depends(get_db)):
    service.mark_read(db)
    return {"ok": True}
