from typing import Literal

from pydantic import BaseModel, Field


class HabitCreate(BaseModel):
    name: str = Field(min_length=1)
    notes: str = ""
    period: Literal["daily", "weekly"] = "daily"
    target_count: int = Field(default=1, ge=1)
    color: str = "#22c55e"


class HabitUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1)
    notes: str | None = None
    period: Literal["daily", "weekly"] | None = None
    target_count: int | None = Field(default=None, ge=1)
    color: str | None = None
