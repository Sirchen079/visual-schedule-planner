from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class LinkCreate(BaseModel):
    title: str
    url: str
    notes: str = ""
    resource_type: Literal["link", "video"] = "link"


class FileQuery(BaseModel):
    query: str = ""
    kind: Literal["all", "document", "media", "link", "attention", "attachment"] = "all"
    order: Literal["recent", "name", "size"] = "recent"
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=30, ge=1, le=100)
    locate: int | None = Field(default=None, gt=0)


class NotesEdit(BaseModel):
    notes: str
    previous: str | None = None
