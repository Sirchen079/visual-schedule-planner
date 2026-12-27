# Date 别名：类体内 `date: Date | None` 避开字段名 date 遮蔽类型的求值坑（同 schedule/schemas.py）
from datetime import date as Date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from zhishi.domain.habits import service
from zhishi.domain.habits.schemas import HabitCreate, HabitUpdate
from zhishi.infra.local_clock import local_now
from zhishi.server.deps import get_db

DbSession = Annotated[Session, Depends(get_db)]

router = APIRouter(prefix="/api/habits", tags=["habits"])


# ---- typed 响应（openapi 从空 schema 变 $ref，字段与实际返回形状一致） ----


class HabitStatusOut(BaseModel):
    """period_count 为今日或本周累计，streak 对应连续达标天数或周数。"""

    today_count: int
    period_count: int
    streak: int
    done_today: bool


class HabitLogOut(BaseModel):
    date: str
    count: int


class HabitOut(BaseModel):
    id: int
    name: str
    notes: str
    period: str  # daily/weekly
    target_count: int
    color: str
    status: HabitStatusOut | None = None  # 创建返回不带，列表携带
    recent_logs: list[HabitLogOut] | None = None


class CheckInOut(BaseModel):
    id: int
    habit_id: int
    date: str  # YYYY-MM-DD
    count: int


class UncheckOut(BaseModel):
    ok: bool


class UncheckBody(BaseModel):
    """date 可省略（缺省=今天），与 check_in 的 day=None 语义一致。"""

    date: Date | None = None


@router.post(
    "", status_code=201, response_model=HabitOut, response_model_exclude_none=True
)  # 创建返回不带 status（载荷与既有形状一致）
def create_habit(payload: HabitCreate, db: DbSession):
    return _habit_dict(service.create_habit(db, payload))


@router.get("", response_model=list[HabitOut], response_model_exclude_none=True)
def list_habits(db: DbSession, history_days: Annotated[int, Query(ge=0, le=366)] = 0):
    return [
        {**_habit_dict(h), "status": status, "recent_logs": recent if history_days else None}
        for h, status, recent in service.snapshots(db, service.list_habits(db), history_days)
    ]


@router.get("/trash", response_model=list[HabitOut], response_model_exclude_none=True)
def list_trash(db: DbSession):
    return [_habit_dict(h) for h in service.list_trash(db)]


@router.post("/{habit_id}/restore", response_model=HabitOut, response_model_exclude_none=True)
def restore(habit_id: int, db: DbSession):
    try:
        return _habit_dict(service.restore_habit(db, habit_id))
    except LookupError:
        raise HTTPException(404, "习惯不存在") from None


@router.patch("/{habit_id}", response_model=HabitOut, response_model_exclude_none=True)
def update(habit_id: int, payload: HabitUpdate, db: DbSession):
    try:
        habit = service.update_habit(db, habit_id, payload)
        return {**_habit_dict(habit), "status": service.habit_status(db, habit.id)}
    except LookupError:
        raise HTTPException(404, "习惯不存在") from None


@router.post("/{habit_id}/check-in", response_model=CheckInOut)
def check_in(habit_id: int, db: DbSession, body: UncheckBody | None = None):
    try:
        log = service.check_in(db, habit_id, body.date if body else None)
    except LookupError:
        raise HTTPException(404, "习惯不存在")
    return {
        "id": log.id,
        "habit_id": log.habit_id,
        "date": log.date.isoformat(),
        "count": log.count,
    }


@router.post("/{habit_id}/uncheck", response_model=UncheckOut)
def uncheck(habit_id: int, db: DbSession, body: UncheckBody | None = None):
    """撤销一笔打卡：date 缺省=今天（openapi schema 与实现对齐）。"""
    try:
        day = body.date if body else None
        service.uncheck(db, habit_id, day or local_now().date())
    except (LookupError, ValueError):
        raise HTTPException(422, "日期无效或习惯不存在")
    return {"ok": True}


@router.get("/{habit_id}/logs", response_model=list[HabitLogOut])
def list_logs(habit_id: int, db: DbSession, days: Annotated[int, Query(ge=1)] = 30):
    return [
        {"date": l.date.isoformat(), "count": l.count}
        for l in service.list_logs(db, habit_id, days=days)
    ]


@router.delete("/{habit_id}", status_code=204)
def delete_habit(habit_id: int, db: DbSession) -> None:
    try:
        service.delete_habit(db, habit_id)
    except LookupError:
        raise HTTPException(404, "习惯不存在")


def _habit_dict(h):
    return {
        "id": h.id,
        "name": h.name,
        "notes": h.notes,
        "period": h.period,
        "target_count": h.target_count,
        "color": h.color,
    }
