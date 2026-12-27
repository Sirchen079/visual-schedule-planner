"""本机计时、暂停与历史记录。所有时间为本地时刻。"""
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from zhishi.domain.focus import service
from zhishi.domain.focus.schemas import LogInput, TimerPause, TimerStart
from zhishi.domain.focus.timeline import pauses
from zhishi.domain.models import TimeLog
from zhishi.infra.local_clock import local_now
from zhishi.server.deps import get_db

DbSession = Annotated[Session, Depends(get_db)]

router = APIRouter(prefix="/api/focus", tags=["focus"])
Days = Annotated[int, Query(ge=1, le=3660)]


class PauseOut(BaseModel):
    started_at: datetime
    ended_at: datetime | None


class TimeLogOut(BaseModel):
    id: int
    task_id: int | None = None
    task_title: str
    kind: str
    started_at: datetime
    ended_at: datetime | None = None
    minutes: int
    pauses: list[PauseOut] = []
    period_minutes: int | None = None


class FocusStopMissOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ok: bool = False
    stopped: None = None


class ByDayItem(BaseModel):
    date: str
    minutes: int


class ByTaskItem(BaseModel):
    task_id: int | None = None
    task_title: str
    minutes: int


class FocusStatsOut(BaseModel):
    by_day: list[ByDayItem]
    by_task: list[ByTaskItem]
    total_minutes: int


def _log_dict(log: TimeLog, window: tuple[datetime, datetime] | None = None) -> dict:
    row = {"id": log.id, "task_id": log.task_id, "task_title": log.task_title, "kind": log.kind,
           "started_at": log.started_at, "ended_at": log.ended_at, "minutes": log.minutes}
    if log.pauses_json != "[]":
        row["pauses"] = [{"started_at": a, "ended_at": b} for a, b in pauses(log.pauses_json)]
    if window and log.ended_at and (log.started_at < window[0] or log.ended_at > window[1]):
        row["period_minutes"] = sum(m for _, m in service.daily_minutes(log, *window))
    return row


@router.post("/start", status_code=201, response_model=TimeLogOut, response_model_exclude_unset=True)
def start(payload: TimerStart, db: DbSession):
    try:
        return _log_dict(service.start_timer(db, payload))
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/stop", response_model=TimeLogOut | FocusStopMissOut, response_model_exclude_unset=True)
def stop(db: DbSession, body: dict | None = None):
    log_id = body.get("log_id") if body else None
    log = service.stop_timer(db, log_id)
    return _log_dict(log) if log is not None else {"ok": False, "stopped": None}


@router.put("/logs/{log_id}/pause", response_model=TimeLogOut, response_model_exclude_unset=True)
def pause(log_id: int, payload: TimerPause, db: DbSession):
    try:
        return _log_dict(service.set_paused(db, log_id, payload.paused))
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/current", response_model=TimeLogOut | None, response_model_exclude_unset=True)
def current(db: DbSession):
    log = service.current_log(db)
    return _log_dict(log) if log is not None else None


@router.get("/logs", response_model=list[TimeLogOut], response_model_exclude_unset=True)
def logs(db: DbSession, days: Days = 7, task_id: int | None = None, through: date | None = None):
    through = through or local_now().date()
    window = service.period(days, through)
    return [_log_dict(log, window) for log in service.list_logs(db, days, task_id, through=through)]


@router.get("/stats", response_model=FocusStatsOut, response_model_exclude_unset=True)
def stats(db: DbSession, days: Days = 7, through: date | None = None):
    return service.time_stats(db, days=days, through=through)


def _save(db: Session, payload: LogInput, log_id: int | None = None):
    try:
        return _log_dict(service.save_log(db, payload, log_id))
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/logs", status_code=201, response_model=TimeLogOut, response_model_exclude_unset=True)
def add_log(payload: LogInput, db: DbSession):
    return _save(db, payload)


@router.put("/logs/{log_id}", response_model=TimeLogOut, response_model_exclude_unset=True)
def update_log(log_id: int, payload: LogInput, db: DbSession):
    return _save(db, payload, log_id)


@router.delete("/logs/{log_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_log(log_id: int, db: DbSession) -> None:
    log = db.get(TimeLog, log_id)
    if log is None:
        raise HTTPException(404, "计时记录不存在")
    if log.ended_at is None:
        raise HTTPException(409, "请先结束计时，再删除这条记录。")
    db.delete(log)
    db.commit()
