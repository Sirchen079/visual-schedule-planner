from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, NaiveDatetime


class TimerStart(BaseModel):
    task_id: int | None = None
    task_title: str = ""
    kind: Literal["focus", "break"] = "focus"


class TimerPause(BaseModel):
    paused: bool


class LogInput(TimerStart):
    started_at: NaiveDatetime
    ended_at: NaiveDatetime
