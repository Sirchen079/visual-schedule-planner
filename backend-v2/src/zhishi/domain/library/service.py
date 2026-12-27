"""资料库：文件落盘（防重名）+ 链接资源 + 任务关联 + 回收站。
extracted_text/parse_status 由 解析管道回填，本层只留列。"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from fastapi import UploadFile
from sqlalchemy import Integer, case, cast, func, or_, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session, defer, selectinload

from zhishi.domain.library.media import MEDIA_EXTENSIONS
from zhishi.domain.library.schemas import FileQuery, LinkCreate
from zhishi.domain.models import AIWorkspace, AppSetting, LibraryFile, MaterialIndex, Task
from zhishi.infra.local_clock import local_now
from zhishi.infra.search_text import contains_text

if TYPE_CHECKING:
    from zhishi.adapters.parsers import ParsedDoc

_SAFE = re.compile(r"[^\w.\-\u4e00-\u9fff]+")


def _safe_name(filename: str) -> str:
    return _SAFE.sub("_", filename).strip("_") or "file"


def _unique_path(storage_root: Path, filename: str) -> Path:
    storage_root.mkdir(parents=True, exist_ok=True)
    safe = _safe_name(filename)
    stem, dot, ext = safe.rpartition(".")
    digest = uuid.uuid4().hex
    return storage_root / f"{stem[:100]}_{digest}.{ext[:20]}" if dot else storage_root / f"{safe[:100]}_{digest}"


LAST_REMOVED = 'library.last_removed_id'


def next_file_id():
    # SQLite can reuse the largest deleted rowid. Compute this inside each INSERT, including on
    # databases created before 2.36, without rebuilding a library full of extracted text.
    latest = select(func.max(LibraryFile.id)).scalar_subquery()
    removed = select(cast(AppSetting.value, Integer)).where(AppSetting.key == LAST_REMOVED).scalar_subquery()
    return func.max(func.coalesce(latest, 0), func.coalesce(removed, 0)) + 1


def reserve_file_id(db: Session, file_id: int) -> None:
    db.execute(insert(AppSetting).values(key=LAST_REMOVED, value=str(file_id))
               .on_conflict_do_update(index_elements=['key'], set_={'value': str(file_id)},
                                      where=cast(AppSetting.value, Integer) < file_id))


def reserve_draft_ids(db: Session) -> None:
    # Older backups can contain drafts whose attachments were already purged.
    current = db.scalar(select(func.max(LibraryFile.id))) or 0
    highest = max((a['id'] for raw in db.scalars(select(AIWorkspace.state_json))
                   for draft in json.loads(raw).get('drafts', {}).values()
                   for a in draft.get('attachments', [])), default=0)
    if highest > current:
        reserve_file_id(db, highest)
        db.commit()


def save_upload(db: Session, *, storage_root: Path, upload: UploadFile, notes: str = "") -> LibraryFile:
    data = upload.file.read()
    path = _unique_path(storage_root, upload.filename or "unnamed")
    path.write_bytes(data)
    row = LibraryFile(id=next_file_id(), original_name=upload.filename or "unnamed",
                      storage_path=str(path.relative_to(storage_root.parent)),
                      size=len(data), mime_type=upload.content_type or "application/octet-stream",
                      content_sha256=hashlib.sha256(data).hexdigest(),
                      notes=notes)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def save_local_file(db: Session, *, storage_root: Path, source: Path, notes: str = "") -> LibraryFile:
    path = _unique_path(storage_root, source.name)
    data = source.read_bytes()
    path.write_bytes(data)
    row = LibraryFile(id=next_file_id(), original_name=source.name,
                      storage_path=str(path.relative_to(storage_root.parent)),
                      size=len(data), content_sha256=hashlib.sha256(data).hexdigest(), notes=notes)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def save_link(db: Session, *, commit: bool = True, **fields) -> LibraryFile:
    """字段即 LinkCreate 字段（title/url/notes/resource_type）。"""
    payload = LinkCreate(**fields)
    payload.title, payload.url = payload.title.strip(), payload.url.strip()
    if not payload.title:
        raise ValueError("请填写链接名称。")
    url = urlsplit(payload.url)
    if url.scheme not in ("http", "https") or not url.hostname:
        raise ValueError("请输入以 http:// 或 https:// 开头的完整网址。")
    if url.username or url.password:
        raise ValueError("请移除网址中的用户名和密码。")
    existing = db.execute(select(LibraryFile.id, LibraryFile.deleted_at)
                          .where(LibraryFile.storage_path == payload.url)).first()
    if existing:
        if existing.deleted_at:
            raise ValueError("此链接已在回收站，可直接恢复。")
        raise ValueError("此链接已保存，可在资料库按网址查找。")
    row = LibraryFile(id=next_file_id(), original_name=payload.title, storage_path=payload.url, size=0,
                      mime_type="text/uri-list", notes=payload.notes,
                      source_url=payload.url, resource_type=payload.resource_type)
    db.add(row)
    if commit:
        db.commit()
    else:
        db.flush()
    db.refresh(row)
    return row


def _listing(q: str | None = None):
    stmt = select(LibraryFile).options(defer(LibraryFile.extracted_text)).where(LibraryFile.deleted_at.is_(None))
    if term := (q or '').strip().lower():
        stmt = stmt.where(or_(*(contains_text(field, term) for field in
                                (LibraryFile.original_name, LibraryFile.notes, LibraryFile.source_url))))
    return stmt


def list_files(db: Session, q: str | None = None) -> list[LibraryFile]:
    return list(db.scalars(_listing(q).order_by(LibraryFile.uploaded_at.desc(), LibraryFile.id.desc())))


def remaining_scan_pages():
    f = LibraryFile
    return case((f.md_status.in_(('waiting','failed','pending')),
                 func.json_array_length(f.extracted_text, '$.ocr_pages')))


def file_page(db: Session, params: FileQuery):
    f = LibraryFile
    stmt = _listing(params.query)
    if params.kind in ("media", "document", "attention"):
        media = or_(f.parse_status.in_(("needs_media", "needs_vision")),
                    *(f.mime_type.startswith(kind + "/") for kind in ("image", "audio", "video")),
                    *(f.original_name.ilike("%" + ext) for ext in MEDIA_EXTENSIONS))
    if params.kind in ("media", "document"):
        stmt = stmt.where(f.resource_type == "file", media if params.kind == "media" else ~media)
    elif params.kind == "link":
        stmt = stmt.where(f.resource_type != "file")
    elif params.kind == "attachment":
        stmt = stmt.where(or_(f.resource_type == "file", f.parse_status == "parsed"))
    elif params.kind == "attention":
        stmt = stmt.where(or_((f.parse_status == "failed") & ~media,
                              f.md_status.in_(("waiting", "failed", "pending"))))
    order = {"name": func.search_lower(f.original_name), "size": f.size.desc(),
             "recent": f.uploaded_at.desc()}[params.order], f.id.desc()
    total = db.scalar(stmt.with_only_columns(func.count(f.id)))
    offset = min(params.offset, max(0, total - 1))
    if params.locate is not None:
        positions = stmt.with_only_columns(f.id, func.row_number().over(order_by=order).label('pos')).subquery()
        pos = db.scalar(select(positions.c.pos).where(positions.c.id == params.locate))
        offset = (pos or 1) - 1
    offset = offset // params.limit * params.limit
    rows = db.execute(stmt.outerjoin(MaterialIndex)
        .add_columns(MaterialIndex.revision, func.json_extract(MaterialIndex.metadata_json, '$.reading_part'),
                     remaining_scan_pages())
        .order_by(*order).offset(offset).limit(params.limit)).all()
    return rows, offset, total


def get_file(db: Session, file_id: int) -> LibraryFile:
    row = db.get(LibraryFile, file_id)
    if row is None or row.deleted_at is not None:
        raise LookupError(f"file {file_id} 不存在")
    return row


def list_trash(db: Session) -> list[LibraryFile]:
    return list(db.scalars(select(LibraryFile).options(defer(LibraryFile.extracted_text))
                           .where(LibraryFile.deleted_at.is_not(None))
                           .order_by(LibraryFile.deleted_at.desc())))


def soft_delete(db: Session, file_id: int, *, commit: bool = True) -> None:
    file = get_file(db, file_id)
    file.deleted_at = local_now().replace(tzinfo=None)
    if file.md_status == 'pending':
        file.md_status = 'waiting'
    if commit:
        db.commit()
    else:
        db.flush()


def restore(db: Session, file_id: int) -> LibraryFile:
    row = db.get(LibraryFile, file_id)  # 回收站流程：文件已软删，须含已删行
    if row is None:
        raise LookupError(f"file {file_id} 不存在")
    if row.deleted_at and row.md_status == 'pending':
        row.md_status = 'waiting'
    row.deleted_at = None
    db.commit()
    db.refresh(row)
    return row


def purge(db: Session, file_id: int, *, storage_root: Path | None = None) -> None:
    row = db.get(LibraryFile, file_id)  # 回收站流程：文件已软删，须含已删行
    if row is None:
        raise LookupError(f"file {file_id} 不存在")
    if storage_root is not None and row.resource_type == "file":
        target = storage_root.parent / row.storage_path
        target.unlink(missing_ok=True)
        markdown_path(storage_root, row.storage_path).unlink(missing_ok=True)  # Markdown 副本一并清理
    # 先解除任务关联（FK 开启下直接删文件会被 task_file 阻断）；
    # 走集合 remove 保持 ORM 关联行删除与内存一致
    for t in db.scalars(select(Task).where(Task.files.any(LibraryFile.id == file_id))):
        t.files.remove(row)
    reserve_file_id(db, file_id)
    db.delete(row)
    db.commit()


def attach_to_task(db: Session, task_id: int, file_id: int) -> None:
    task = db.get(Task, task_id)
    file = get_file(db, file_id)
    if task is None or task.deleted_at is not None:
        raise LookupError(f"task {task_id} 不存在")
    if file not in task.files:
        task.files.append(file)
        db.commit()


def detach_from_task(db: Session, task_id: int, file_id: int) -> None:
    task = db.get(Task, task_id)
    if task is None:
        raise LookupError(f"task {task_id} 不存在")
    file = db.get(LibraryFile, file_id)
    if file in task.files:
        task.files.remove(file)
        db.commit()


def update_notes(db: Session, file_id: int, notes: str, previous: str | None = None) -> LibraryFile:
    stmt = update(LibraryFile).where(LibraryFile.id == file_id, LibraryFile.deleted_at.is_(None))
    if previous is not None:
        stmt = stmt.where(LibraryFile.notes == previous)
    if not db.execute(stmt.values(notes=notes)).rowcount:
        get_file(db, file_id)
        raise ValueError("备注已被修改，请先核对最新内容。")
    db.commit()
    return db.get(LibraryFile, file_id, populate_existing=True, options=[defer(LibraryFile.extracted_text)])


def list_task_files(db: Session, task_id: int) -> list[LibraryFile]:
    task = db.scalar(select(Task).where(Task.id == task_id).options(selectinload(Task.files)))
    return list(task.files) if task else []


def markdown_path(storage_root: Path, storage_path: str) -> Path:
    """Markdown 副本与原文件同目录同名加 .md 后缀（abc.docx → abc.docx.md）。"""
    return (storage_root.parent / (storage_path + '.md')).resolve()


def write_markdown(storage_root: Path, storage_path: str, text: str) -> None:
    """原子写 Markdown 副本：先写临时文件再替换，读者不会看到半篇。"""
    target = markdown_path(storage_root, storage_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix('.md.tmp')
    tmp.write_text(text, encoding='utf-8')
    tmp.replace(target)


def update_markdown(storage_root: Path, storage_path: str, text: str) -> None:
    write_markdown(storage_root, storage_path, text)


# 由 agent.ocr.register 挂接，后台任务使用独立的 Session。
ocr_kicker = None


def start_ocr(db: Session, file: LibraryFile, storage_root: Path) -> bool:
    """先提交文档，再让后台任务读取本次扫描页。缺少配置时保留可续的页码。"""
    if file.md_status != 'pending':
        file.md_status = 'pending'
        db.commit()
    if ocr_kicker is not None and ocr_kicker(db, file.id, storage_root):
        return True
    file.md_status = 'waiting'
    db.commit()
    return False


def _parse_error(path: Path, exc: Exception) -> str:
    if not path.is_file():
        return '找不到原文件，请重新上传。'
    if isinstance(exc, PermissionError):
        return '无法读取原文件。请关闭占用它的程序并检查读取权限。'
    ext = path.suffix.lower()
    if ext == '.pdf':
        from pdfminer.pdfdocument import PDFEncryptionError
        if isinstance(exc, PDFEncryptionError) or isinstance(exc.__context__, PDFEncryptionError):
            return 'PDF 已加密。请上传可直接打开的副本。'
    if ext in ('.docx', '.pptx', '.xlsx', '.pdf'):
        return f'无法读取 {ext[1:].upper()}。请用原软件打开，另存为未加密的副本后上传。'
    return '无法读取文件。请检查格式和内容，或转换为纯文本后重新上传。'


def ensure_parsed(db: Session, file: LibraryFile, *, storage_root: Path,
                  allow_ocr: bool = True) -> ParsedDoc:
    """资料库阅读和检索只建本机索引。对话附件和主动识别允许调度已配置的 OCR。"""
    from zhishi.adapters.parsers import ParsedDoc, parse_file, parser_version
    path = (storage_root.parent / file.storage_path).resolve() if file.resource_type == 'file' else None
    if path is not None and not path.is_relative_to(storage_root.resolve()):
        raise ValueError('附件路径不在资料目录内')
    if not file.content_sha256 and path is not None and path.is_file():
        # Old v2 attachments are fingerprinted lazily when actually read, not at startup.
        file.content_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        db.commit()
    if file.parse_status in ("parsed", "needs_vision") and file.extracted_text:
        data = json.loads(file.extracted_text)
        if data.get('parser_version') == parser_version(data.get('kind', '')) or file.parse_status == 'needs_vision':
            doc = ParsedDoc(**data)
            if allow_ocr and doc.ocr_pages and file.md_status in ('waiting', 'pending'):
                start_ocr(db, file, storage_root)
            return doc
        if path is None or not path.is_file():
            data.update(partial=True, warnings=['旧缓存可能只包含开头摘要，不能当作完整原文。'])
            return ParsedDoc(**data)
        # Rebuild truncated legacy previews lazily from the local original.
    if path is None:
        raise ValueError('该链接尚无正文缓存；请先获取网页正文或上传原文件。')
    try:
        doc = parse_file(path)
    except Exception as exc:
        reason = _parse_error(path, exc)
        file.parse_status = "failed"
        file.md_status = "none"
        file.extracted_text = json.dumps(
            {"kind": "failed", "text": reason, "tables": []}, ensure_ascii=False)
        db.commit()
        raise ValueError(reason) from exc
    if doc.kind == "image":
        file.parse_status, file.extracted_text = "needs_vision", doc.to_json()
        file.md_status = "none"
    elif doc.kind == "unsupported":
        file.parse_status = "failed"
        file.md_status = "none"
        file.extracted_text = json.dumps(
            {"kind": "unsupported", "text": "旧版 .doc 等二进制格式暂不支持；请另存为 docx/pdf 后重试",
             "tables": []}, ensure_ascii=False)
    else:
        if doc.markdown:
            write_markdown(storage_root, file.storage_path, doc.markdown)
        file.md_status = 'waiting' if doc.ocr_pages else ('done' if doc.markdown else 'none')
        file.parse_status, file.extracted_text = "parsed", doc.to_json()
    db.commit()
    if allow_ocr and doc.ocr_pages:
        start_ocr(db, file, storage_root)
    return doc
