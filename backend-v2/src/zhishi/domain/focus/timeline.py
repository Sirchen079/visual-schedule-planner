"""本机时间。每段计时只在算出累计有效时长后取整，跨天时按累计分钟的差分归属。"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

Pause = tuple[datetime, datetime | None]


def pauses(raw: str) -> list[Pause]:
    if raw == "[]":
        return []
    return [(datetime.fromisoformat(a), datetime.fromisoformat(b) if b else None)
            for a, b in json.loads(raw)]


def encode(items: list[Pause]) -> str:
    return json.dumps([(a.isoformat(), b.isoformat() if b else None) for a, b in items])


def minutes_until(start: datetime, end: datetime, items: list[Pause]) -> int:
    elapsed = end - start
    for left, right in items:
        if left >= end:
            break
        elapsed -= min(right or end, end) - left
    return max(0, elapsed // timedelta(minutes=1))


def finish(start: datetime, end: datetime, raw: str) -> tuple[str, int]:
    """结束或修改起止时间时，仅保留与最终计时相交的暂停区间。"""
    items = [(max(a, start), min(b or end, end)) for a, b in pauses(raw)
             if a < end and (b is None or b > start)]
    return encode(items), minutes_until(start, end, items)
