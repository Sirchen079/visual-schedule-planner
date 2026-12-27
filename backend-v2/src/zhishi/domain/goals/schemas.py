from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel


class GoalCreate(BaseModel):
    title: str
    notes: str = ""
    start_date: date | None = None
    end_date: date | None = None


class GoalUpdate(BaseModel):
    title: str | None = None
    notes: str | None = None
    status: Literal["active", "paused", "done", "archived"] | None = None
    start_date: date | None = None
    end_date: date | None = None


class KeyResultCreate(BaseModel):
    title: str
    kind: str = "manual"  # manual/tag_task_count/habit_checkins
    target_value: float = 100.0
    unit: str = ""
    link: str = ""
    habit_id: int | None = None


class KeyResultUpdate(BaseModel):
    title: str | None = None
    target_value: float | None = None
    unit: str | None = None
    current_value: float | None = None
