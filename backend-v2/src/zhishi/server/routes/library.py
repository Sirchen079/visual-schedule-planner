import json
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from zhishi.domain.library import service
from zhishi.domain.library.media import detect_media
from zhishi.domain.library.reading_schemas import ReadingPosition
from zhishi.domain.library.schemas import FileQuery, LinkCreate, NotesEdit
from zhishi.server.deps import get_db

DbSession = Annotated[Session, Depends(get_db)]

router = APIRouter(prefix="/api/files", tags=["library"])


# ---- typed 响应（openapi 从空 schema 变 $ref，字段与实际返回形状一致） ----

class FileOut(BaseModel):
    id: int
    original_name: str
    storage_path: str               # 本地相对路径或内部资源键；链接地址使用 source_url
    size: int
    mime_type: str
    notes: str
    source_url: str | None = None
    resource_type: str              # file/link/video
    parse_status: str               # pending/parsed/failed/needs_vision
    md_status: str = 'none'         # none/done/waiting（待识别）/pending（识别中）/failed
    remaining_scan_pages: int | None = None
    uploaded_at: datetime


class OkOut(BaseModel):
    ok: bool


class FilePage(BaseModel):
    items: list[FileOut]
    positions: dict[int, ReadingPosition]
    total: int
    offset: int


@router.post("/search", response_model=FilePage)
def file_page(params: FileQuery, db: DbSession):
    rows, offset, total = service.file_page(db, params)
    positions = {file.id: {"part": part, "revision": rev} for file, rev, part, _ in rows if part and part > 1}
    return {"items": [_file_dict(f, remaining) for f, _, _, remaining in rows],
            "positions": positions, "offset": offset, "total": total}


@router.post("", status_code=201, response_model=FileOut)
def upload(file: UploadFile, request: Request, db: DbSession, notes: str = Form("")):
    """上传文件。notes 为 multipart 表单域。"""
    storage_root = request.app.state.storage_root
    row = service.save_upload(db, storage_root=storage_root, upload=file, notes=notes)
    return _file_dict(row)


@router.post("/links", status_code=201, response_model=FileOut)
def create_link(payload: LinkCreate, db: DbSession):
    try:
        return _file_dict(service.save_link(db, **payload.model_dump()))
    except ValueError as ex:
        raise HTTPException(422, str(ex))


@router.get("", response_model=list[FileOut])
def list_files(db: DbSession, q: str | None = None):
    return [_file_dict(f) for f in service.list_files(db, q=q)]


@router.get("/trash", response_model=list[FileOut])
def list_trash(db: DbSession):
    return [_file_dict(f) for f in service.list_trash(db)]


@router.get("/tasks/{task_id}", response_model=list[FileOut])
def task_files(task_id: int, db: DbSession):
    return [_file_dict(f) for f in service.list_task_files(db, task_id)]


@router.get("/{file_id}", response_model=FileOut)
def get_file(file_id: int, db: DbSession):
    f = service.LibraryFile
    row = db.execute(select(f, service.remaining_scan_pages()).options(defer(f.extracted_text))
                     .where(f.id == file_id, f.deleted_at.is_(None)).execution_options(populate_existing=True)).first()
    if not row:
        raise HTTPException(404, "文件不存在")
    return _file_dict(*row)


@router.post("/{file_id}/download", response_class=FileResponse,
             responses={200: {"content": {"application/octet-stream": {
                 "schema": {"type": "string", "format": "binary"}}}}})
def download(file_id: int, request: Request, db: DbSession):
    try:
        file = service.get_file(db, file_id)
    except LookupError:
        raise HTTPException(404, "文件不存在或已移到回收站")
    root = request.app.state.storage_root
    if file.resource_type != "file":
        raise HTTPException(400, "网页链接没有本地原件")
    path = (root.parent / file.storage_path).resolve()
    if path.parent != root.resolve() or not path.is_file():
        raise HTTPException(404, "找不到本机保存的原件")
    return FileResponse(path, filename=Path(file.original_name).name, media_type="application/octet-stream",
                        headers={"X-Content-Type-Options": "nosniff"})


@router.patch("/{file_id}", response_model=FileOut)
def update_notes(file_id: int, body: NotesEdit, db: DbSession):
    try:
        service.update_notes(db, file_id, body.notes, body.previous)
        return get_file(file_id, db)
    except LookupError:
        raise HTTPException(404, "文件不存在")
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@router.delete("/{file_id}", status_code=204)
def soft_delete(file_id: int, db: DbSession) -> None:
    try:
        service.soft_delete(db, file_id)
    except LookupError:
        raise HTTPException(404, "文件不存在")


@router.post("/{file_id}/restore", response_model=FileOut)
def restore(file_id: int, db: DbSession):
    try:
        service.restore(db, file_id)
        return get_file(file_id, db)
    except LookupError:
        raise HTTPException(404, "文件不存在")


@router.delete("/{file_id}/purge", status_code=204)
def purge(file_id: int, db: DbSession, request: Request) -> None:
    try:
        service.purge(db, file_id, storage_root=request.app.state.storage_root)
    except LookupError:
        raise HTTPException(404, "文件不存在")


@router.post("/{file_id}/reparse", response_model=FileOut)
def reparse(file_id: int, request: Request, db: DbSession):
    """清除解析缓存重建（Markdown 管道升级或扫描页 OCR 失败后的重试入口）。
    office/文本同步重建；含扫描页的 PDF 重建后交后台 OCR（md_status=pending）。"""
    row = db.get(service.LibraryFile, file_id)
    if row is None or row.deleted_at is not None:
        raise HTTPException(404, "文件不存在")
    if row.resource_type != 'file':
        raise HTTPException(400, "链接资源没有可重建的文件正文")
    if row.md_status == "pending":
        return get_file(file_id, db)
    storage_root = request.app.state.storage_root
    if row.md_status in ("waiting", "failed") and service.markdown_path(storage_root, row.storage_path).is_file():
        from zhishi.agent.ocr import remaining_pages
        snapshot = json.loads(row.extracted_text or '{}')
        path = service.markdown_path(storage_root, row.storage_path)
        if (path.parent == storage_root.resolve() and snapshot.get('kind') == 'pdf'
                and remaining_pages(snapshot, path.read_text(encoding='utf-8'))):
            if not service.start_ocr(db, row, storage_root):
                raise HTTPException(422, "请先在设置中填写扫描件 OCR 服务地址、模型和密钥。")
            return get_file(file_id, db)
    row.parse_status, row.extracted_text, row.md_status = 'pending', None, 'none'
    db.commit()
    try:
        service.ensure_parsed(db, row, storage_root=storage_root)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except OSError as exc:
        raise HTTPException(500, "无法写入解析结果，请检查资料库目录。") from exc
    return get_file(file_id, db)


@router.post("/{file_id}/attach/{task_id}", response_model=OkOut)
def attach(file_id: int, task_id: int, db: DbSession):
    try:
        service.attach_to_task(db, task_id, file_id)
    except LookupError:
        raise HTTPException(404, "任务不存在")
    return {"ok": True}


@router.post("/{file_id}/detach/{task_id}", response_model=OkOut)
def detach(file_id: int, task_id: int, db: DbSession):
    try:
        service.detach_from_task(db, task_id, file_id)
    except LookupError:
        raise HTTPException(404, "任务不存在")
    return {"ok": True}


def _file_dict(f, remaining=None):
    status = f.parse_status
    if f.resource_type == 'file' and status in ('pending', 'failed') and (kind := detect_media(f)):
        status = 'needs_vision' if kind == 'image' else 'needs_media'
    return {"id": f.id, "original_name": f.original_name, "storage_path": f.storage_path,
            "size": f.size, "mime_type": f.mime_type, "notes": f.notes,
            "source_url": f.source_url, "resource_type": f.resource_type,
            "parse_status": status, "md_status": f.md_status or 'none', "remaining_scan_pages": remaining or None,
            "uploaded_at": f.uploaded_at}
