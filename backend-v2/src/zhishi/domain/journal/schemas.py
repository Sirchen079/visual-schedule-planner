from __future__ import annotations
from datetime import datetime
from pydantic import BaseModel


class JournalUpsert(BaseModel):
    content: str = ""
    mood: str | None = None
    # 未传时保留旧客户端行为，显式 null 表示新建。
    expected_updated_at: datetime | None = None


class JournalDraftInput(BaseModel):
    content: str
    mood: str | None
    base_updated_at: datetime | None
