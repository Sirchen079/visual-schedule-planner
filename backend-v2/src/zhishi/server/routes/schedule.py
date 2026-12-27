from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from zhishi.domain import settingsvc
from zhishi.domain.inbox.service import origins
from zhishi.domain.schedule import conflicts as cf
from zhishi.domain.schedule import service
from zhishi.domain.schedule.schemas import (EventCreate, EventUpdate, ScheduledTaskCreate,
                                            ScheduleEntryCreate, ScheduleEntryUpdate)
from zhishi.server.deps import get_db

router = APIRouter(prefix="/api/schedule", tags=["schedule"])


class EventDetailOut(BaseModel):
    """独立日程详情：date 为 ISO 字符串（与既有消费面一致）；repeat_note 透出。"""
    id: int
    title: str
    date: str
    start_time: str | None
    end_time: str | None
    location: str
    category: str
    recur_rrule: str | None
    notes: str
    repeat_note: str | None = None
    remind_offsets: list[int] = []
    reminder_time: str | None = None
    inbox_id: int | None = None


# 只读日程视图的响应模型。

class ScheduledSubtaskOut(BaseModel):
    id: int
    title: str
    done: bool


class DayItemOut(BaseModel):
    """日历与今日条目：event、task、task_due、task_start，保留来源 ID 和子任务。"""
    kind: str
    event_id: int | None = None
    task_id: int | None = None
    entry_id: int | None = None
    task_status: str | None = None
    subtasks: list[ScheduledSubtaskOut] = Field(default_factory=list)
    title: str
    date: str | None = None
    start_time: str | None = None
    end_time: str | None = None
    location: str | None = None
    category: str | None = None
    repeat_note: str | None = None  # 人类可读周次规则（如「双周课（第2-16周）」）


class DayViewOut(BaseModel):
    date: str
    items: list[DayItemOut]


class RangeTaskItem(BaseModel):
    task_id: int
    title: str
    start_time: str | None = None
    end_time: str | None = None
    estimated_minutes: int | None = None


class MonthDayOut(BaseModel):
    """month 视图单日条目：task_count=当日任务排期数；
    event_count=当日独立日程 RRULE 展开计数（双周课隔周 +1）。"""
    date: str
    task_count: int
    event_count: int = 0


class RangeDayLoad(BaseModel):
    """当日排期明细与任务总分钟数。优先使用排定时长，起止时间不完整时用预估。"""
    items: list[RangeTaskItem]
    estimated_minutes: int


class ExpandedEventOut(BaseModel):
    """events/expand：RRULE 展开后的日程出现（含单双周），周视图数据源。"""
    event_id: int
    title: str
    date: str
    start_time: str | None = None
    end_time: str | None = None
    location: str | None = None
    category: str | None = None
    repeat_note: str | None = None  # 人类可读周次规则（可空）


class ConflictItemOut(BaseModel):
    """冲突项：event 展开条目或任务排期条目（字段并集，按存在字段判别）。"""
    event_id: int | None = None
    entry_id: int | None = None
    task_id: int | None = None
    title: str
    date: str | None = None
    start_time: str | None = None
    end_time: str | None = None
    location: str | None = None
    category: str | None = None
    estimated_minutes: int | None = None
    source: str | None = None
    note: str | None = None


class ConflictOut(BaseModel):
    date: str
    items: list[ConflictItemOut]


class BusySlotOut(BaseModel):
    date: date
    title: str
    start_time: str
    end_time: str


class SeriesPreviewOut(BaseModel):
    dates: list[date]
    busy: list[BusySlotOut]


class FreeSlotOut(BaseModel):
    start: str
    end: str
    minutes: int


class ScheduleEntryOut(BaseModel):
    """排期条目本体：列表/创建/更新端点共用同一形状。"""
    id: int
    task_id: int
    date: str                       # YYYY-MM-DD
    start_time: str | None = None
    end_time: str | None = None
    source: str                     # manual/ai/ical
    note: str


@router.get("/entries", response_model=list[ScheduleEntryOut])
def list_entries(task_id: int | None = None, date_from: date | None = None,
                 date_to: date | None = None, db: Session = Depends(get_db)):
    """排期条目列表：默认近 30 天（[今天-29, 今天]），只给一端按 30 天窗推算；
    可按 task_id 过滤。entry_id 不再创建即失联。"""
    return [_entry_dict(e) for e in service.list_entries(
        db, task_id=task_id, date_from=date_from, date_to=date_to)]


@router.get("/tasks/{task_id}/entries", response_model=list[ScheduleEntryOut])
def task_entries(task_id: int, db: Session = Depends(get_db)):
    try:
        return [_entry_dict(e) for e in service.task_entries(db, task_id)]
    except LookupError:
        raise HTTPException(404, "任务不存在")


@router.post("/tasks", status_code=201, response_model=ScheduleEntryOut)
def create_scheduled_task(payload: ScheduledTaskCreate, db: Session = Depends(get_db)):
    """新建待办并返回首次排期。日期仅指计划执行日，备注仅属于本次排期。"""
    try:
        return _entry_dict(service.create_scheduled_task(db, payload))
    except ValueError as ex:
        raise HTTPException(422, str(ex))


@router.post("/entries", status_code=201, response_model=ScheduleEntryOut)
def create_entry(payload: ScheduleEntryCreate, create_only: bool = False, db: Session = Depends(get_db)):
    """create_only 用于手动新增。默认保留按任务和日期补充排期的行为。"""
    db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    try:
        e = service.assign_task_to_day(db, payload.task_id, payload.date,
                                       start_time=payload.start_time, end_time=payload.end_time,
                                       source=payload.source, note=payload.note, create_only=create_only)
    except LookupError:
        raise HTTPException(404, "任务不存在")
    except service.EntryAlreadyExists as ex:
        raise HTTPException(409, str(ex))
    except ValueError as ex:
        raise HTTPException(422, str(ex))
    return _entry_dict(e)


@router.patch("/entries/{entry_id}", response_model=ScheduleEntryOut)
def update_entry(entry_id: int, patch: ScheduleEntryUpdate, db: Session = Depends(get_db)):
    db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    try:
        e = service.update_entry(db, entry_id, patch)
    except LookupError:
        raise HTTPException(404, "排期不存在")
    except service.EntryAlreadyExists as ex:
        raise HTTPException(409, str(ex))
    except ValueError as ex:
        raise HTTPException(422, str(ex))
    return _entry_dict(e)


@router.delete("/entries/{entry_id}", status_code=204)
def delete_entry(entry_id: int, db: Session = Depends(get_db)) -> None:
    try:
        service.delete_entry(db, entry_id)
    except LookupError:
        raise HTTPException(404, "排期不存在")


@router.get("/day", response_model=DayViewOut)
def day_view(day: date = Query(alias="date"), db: Session = Depends(get_db)):
    return service.unified_day(db, day)


@router.get("/month", response_model=list[MonthDayOut])
def month_view(year: int, month: int, db: Session = Depends(get_db)):
    return service.month_schedule(db, year, month)


@router.get("/agenda", response_model=list[DayItemOut])
def agenda(start: date, end: date, db: Session = Depends(get_db)):
    if not 0 <= (end - start).days <= 366:
        raise HTTPException(422, "日期范围应为 1 至 367 天")
    return service.unified_range(db, start, end)


@router.get("/range", response_model=dict[str, RangeDayLoad])
def range_view(start: date, days: int = Query(default=7, ge=1, le=367),
               end: date | None = None, db: Session = Depends(get_db)):
    if end is not None:
        days = (end - start).days + 1
        if not 1 <= days <= 367:
            raise HTTPException(422, "日期范围应为 1 至 367 天")
    return service.range_load(db, start, days)


@router.post("/events", status_code=201, response_model=EventDetailOut, response_model_exclude_unset=True)
def create_event(body: EventCreate, db: Session = Depends(get_db)):
    try:
        e = service.create_event(db, **body.model_dump())
    except ValueError as ex:
        raise HTTPException(422, str(ex))
    return _event_dict(e)


@router.get("/events/expand", response_model=list[ExpandedEventOut])
def expand_events(start: date, end: date, db: Session = Depends(get_db)):
    return service.expand_events_between(db, start, end)


@router.get("/events/{event_id}", response_model=EventDetailOut, response_model_exclude_unset=True)
def get_event(event_id: int, db: Session = Depends(get_db)):
    try:
        return _event_dict(service.get_event(db, event_id), db)
    except LookupError:
        raise HTTPException(404, "日程不存在")


@router.patch("/events/{event_id}", response_model=EventDetailOut, response_model_exclude_unset=True)
def update_event(event_id: int, patch: EventUpdate, db: Session = Depends(get_db)):
    try:
        return _event_dict(service.update_event(db, event_id, patch), db)
    except LookupError:
        raise HTTPException(404, "日程不存在")
    except ValueError as ex:
        raise HTTPException(422, str(ex))


@router.delete("/events/{event_id}", status_code=204)
def delete_event(event_id: int, db: Session = Depends(get_db)) -> None:
    try:
        service.delete_event(db, event_id)
    except LookupError:
        raise HTTPException(404, "日程不存在")


@router.get("/conflicts", response_model=list[ConflictOut])
def find_conflicts(start: date, end: date, db: Session = Depends(get_db)):
    return cf.check_conflicts(db, start, end)


@router.get("/series-preview", response_model=SeriesPreviewOut)
def preview_series(anchor: date, rule: str, start: date, exclude_event_id: int | None = None,
                   db: Session = Depends(get_db)):
    """按系列原始起点展开，从查看日期起 13 周内逐次返回已占用时段。"""
    try:
        return cf.series_preview(db, anchor, rule, start, exclude_event_id)
    except (ValueError, TypeError, OverflowError):
        raise HTTPException(422, "无法预览这组重复规则，请检查日期和重复设置。")


@router.get("/free-slots", response_model=list[FreeSlotOut])
def free_slots(day: date = Query(alias="date"), min_minutes: int = 30,
               exclude_entry_id: int | None = None, db: Session = Depends(get_db)):
    working = settingsvc.working_hours(db)
    return cf.find_free_slots(db, day, working=working, min_minutes=min_minutes,
                              exclude_entry_id=exclude_entry_id)


def _entry_dict(e):
    return {"id": e.id, "task_id": e.task_id, "date": e.date.isoformat(),
            "start_time": e.start_time, "end_time": e.end_time,
            "source": e.source, "note": e.note}


def _event_dict(e, db=None):
    source = origins(db, "event", [e.id]).get(e.id) if db else None
    return {"id": e.id, "title": e.title, "date": e.date.isoformat(),
            **({"inbox_id": source} if source else {}),
            "start_time": e.start_time, "end_time": e.end_time,
            "location": e.location, "category": e.category, "recur_rrule": e.recur_rrule,
            "notes": e.notes, "repeat_note": getattr(e, "repeat_note", None),
            "remind_offsets": service.event_reminder_offsets(e), "reminder_time": e.reminder_time}
