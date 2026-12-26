"""任务的本地截止分钟，与今日、看板和时间轴的分组一致。"""
import re
from datetime import datetime, time

from zhishi.domain.models import Task


def deadline_time(task: Task) -> str | None:
    """独立的 HH:MM 优先。旧记录可能将时间写入 due_date，零点日期默认只表示日期。"""
    if task.due_time:
        return task.due_time if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", task.due_time) else None
    if task.due_date and task.due_date.time() != time.min:
        return task.due_date.strftime("%H:%M")
    return None


def deadline_minute(task: Task) -> datetime | None:
    """只定日期的任务在次日才逾期。此值用于排序和统计，不影响提醒的触发时刻。"""
    if task.due_date is None:
        return None
    clock = deadline_time(task) or "23:59"
    return datetime.combine(task.due_date.date(), time.fromisoformat(clock))
