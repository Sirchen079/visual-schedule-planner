from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from zhishi.domain.local_search import SearchGroup, SearchRequest, search
from zhishi.server.deps import get_db

router = APIRouter(prefix="/api/search", tags=["search"])


@router.post("", response_model=list[SearchGroup])
def search_local(body: SearchRequest, response: Response, db: Annotated[Session, Depends(get_db)]):
    """搜索词放在请求正文中，避免在地址或访问日志中记录。"""
    response.headers["Cache-Control"] = "no-store"
    return search(db, body)
