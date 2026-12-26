"""冲突检测与空闲时段发现：仅对带起止时刻的项生效。"""
from __future__ import annotations
from collections import defaultdict
from datetime import date, timedelta
from itertools import combinations
from sqlalchemy.orm import Session
from zhishi.domain.schedule.schemas import reminder_recurrence_supported
from zhishi.domain.schedule.service import expand_events_between, occurrence_dates, scheduled_tasks


def _to_min(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _timed_items(db: Session, start: date, end: date) -> dict[date, list[dict]]:
    """每个窗口只展开一次重复日程、读取一次排期。保留同日先日程后任务的顺序。"""
    items = defaultdict(list)
    for e in expand_events_between(db, start, end):
        if e["start_time"] and e["end_time"]:
            items[date.fromisoformat(e["date"])].append(e)
    for day, tasks in scheduled_tasks(db, start, end).items():
        items[day].extend(t for t in tasks if t["start_time"] and t["end_time"])
    return items


def series_preview(db: Session, anchor: date, rule: str, start: date,
                   exclude_event_id: int | None = None) -> dict:
    """一次读取所查看日期起 13 周内的占用时段。前端调整时刻时直接重算交集。"""
    if not rule or not reminder_recurrence_supported(rule):
        raise ValueError("仅可预览按天、周、月或年重复的日程")
    days = occurrence_dates(anchor, rule, start, start + timedelta(weeks=13, days=-1))
    if not days:
        return {"dates": [], "busy": []}
    items = _timed_items(db, days[0], days[-1])
    busy = [{"date": day, "title": item["title"], "start_time": item["start_time"], "end_time": item["end_time"]}
            for day in days for item in items.get(day, [])
            if exclude_event_id is None or item.get("event_id") != exclude_event_id]
    return {"dates": days, "busy": busy}


def check_conflicts(db: Session, start: date, end: date) -> list[dict]:
    """逐日找时间重叠对（含跨任务排期与日程）。"""
    conflicts: list[dict] = []
    for day, items in sorted(_timed_items(db, start, end).items()):
        for a, b in combinations(items, 2):
            if a["start_time"] < b["end_time"] and b["start_time"] < a["end_time"]:
                conflicts.append({"date": day.isoformat(), "items": [a, b]})
    return conflicts


def find_free_slots(db: Session, day: date, *, working: tuple[str, str],
                    min_minutes: int = 30, exclude_entry_id: int | None = None) -> list[dict]:
    """工作时段内减去已占用时段，返回 ≥min_minutes 的连续空闲段。"""
    busy = sorted((_to_min(i["start_time"]), _to_min(i["end_time"]))
                  for i in _timed_items(db, day, day).get(day, [])
                  if exclude_entry_id is None or i.get("entry_id") != exclude_entry_id)
    slots = free_intervals(_to_min(working[0]), _to_min(working[1]), busy)
    return [{"start": f"{s // 60:02d}:{s % 60:02d}",
             "end": f"{e // 60:02d}:{e % 60:02d}", "minutes": e - s}
            for s, e in slots if e - s >= min_minutes]


def free_intervals(lo: int, hi: int, busy: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Subtract occupied ranges after clipping to the requested window."""
    if hi <= lo:
        return []
    clipped = sorted((max(lo, s), min(hi, e)) for s, e in busy if s < hi and e > lo and e > s)
    slots, cursor = [], lo
    for s, e in clipped + [(hi, hi)]:
        if s > cursor:
            slots.append((cursor, s))
        cursor = max(cursor, e)
    return slots
