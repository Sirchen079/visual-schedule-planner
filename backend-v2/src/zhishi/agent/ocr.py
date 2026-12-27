"""扫描页 OCR 管道：配置化的 openai_compat 视觉/OCR 模型（默认建议硅基流动
DeepSeek-OCR，任何 openai_compat 图片输入模型均可）。

流程：parse_file 检测出无文本层的扫描页（Markdown 里留「扫描页」占位节）→
ensure_parsed 落 pending 状态并经 ocr_kicker 钩子调度本模块 → 后台任务逐页
渲染 PNG（pypdfium2，已有依赖）调 OCR → 每页完成即替换占位节、重建 blocks
回填 extracted_text（中途可读、进度可见）→ 全部完成后 md_status=done。

失败模式：单页超时/报错保留占位并记警告；存在失败页时 md_status=failed
（资料库「重试未识别页」可继续）。密钥走 keyring，配置内只存引用。"""
from __future__ import annotations

import asyncio
import io
import json
import re
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

CONFIG_KEY = 'ocr_model_config'
KEY_REF = 'ocr_model'
PAGE_TIMEOUT = 90          # 单页 OCR 超时（秒）
MAX_OCR_PAGES = 200        # 单文件扫描页上限，超出部分保留占位并警告

_inflight: set[int] = set()
_futures: set = set()
_main_loop = None   # register() 在启动时捕获：kick 的调用方（工具线程池/to_thread）没有事件循环


def read_ocr_settings(db) -> dict:
    """旧配置使用固定的凭据名。空白工作区不继承其他工作区的密钥。"""
    from zhishi.domain import settingsvc
    try:
        raw = json.loads(settingsvc.get_setting(db, CONFIG_KEY, '') or '{}')
    except (ValueError, TypeError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    if 'key_ref' not in raw:
        raw['key_ref'] = KEY_REF if raw.get('base_url') else ''
    return raw


def load_ocr_config(db) -> dict | None:
    """缺少地址、模型或密钥时暂停识别。"""
    from zhishi.infra.secrets import load_api_key
    raw = read_ocr_settings(db)
    cfg = {
        'base_url': str(raw.get('base_url') or '').strip().rstrip('/'),
        'model': str(raw.get('model') or '').strip(),
        'api_key': load_api_key(raw['key_ref']) if raw['key_ref'] else '',
    }
    if not cfg['base_url'] or not cfg['model'] or not cfg['api_key']:
        return None
    return cfg


def build_ocr_model(cfg: dict):
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.openai import OpenAIProvider
    return OpenAIChatModel(cfg['model'], provider=OpenAIProvider(
        base_url=cfg['base_url'], api_key=cfg['api_key']))


OCR_PROMPT = (
    '把这张文档扫描页转换为 Markdown。规则：只输出页面正文内容本身，不要任何评论或前言；'
    '标题用 #/## 层级表示，表格用 Markdown 表格，列表保持列表；'
    '无法辨认的字符用▢占位，不要猜测补全；印刷模糊导致整行不可读时输出［无法辨认］。'
    '页眉、页脚、页码单独一行放在末尾。')


async def ocr_image(model, png: bytes) -> str:
    """单页图片 → Markdown 文本。模型侧幻觉是 OCR 的主要风险：提示词已禁猜，
    返回后过滤空结果。"""
    from pydantic_ai import Agent
    from pydantic_ai.messages import BinaryContent

    agent = Agent(model, output_type=str)
    result = await agent.run(['请转换为 Markdown。', BinaryContent(data=png, media_type='image/png')],
                             instructions=OCR_PROMPT)
    text = (result.output or '').strip()
    if not text:
        raise ValueError('OCR 返回空结果')
    return text


def _page_pattern(page: int) -> re.Pattern:
    return re.compile(rf'## 第 {page} 页（扫描页）\n.*?(?=\n## |\Z)', re.DOTALL)


def replace_page_section(markdown: str, page: int, text: str) -> str:
    """把占位节替换为 OCR 结果；占位节不在（如被 2M 截断）时追加到末尾。"""
    body = f'## 第 {page} 页（扫描页 · OCR）\n\n{text.strip()}'
    pattern = _page_pattern(page)
    if pattern.search(markdown):
        return pattern.sub(lambda _m: body, markdown, count=1)
    return markdown.rstrip() + '\n\n' + body


def _render_page(source: Path, page: int, resolution: int = 120) -> bytes:
    """渲染 PDF 页为 PNG（pypdfium2 经 pdfplumber，属既有依赖）。"""
    import pdfplumber

    with pdfplumber.open(str(source)) as pdf:
        image = pdf.pages[page - 1].to_image(resolution=resolution)
        buffer = io.BytesIO()
        image.original.save(buffer, format='PNG')
        return buffer.getvalue()


def _session_factory(db):
    return sessionmaker(bind=db.get_bind(), expire_on_commit=False)


def kick(db, file_id: int, storage_root: Path) -> bool:
    """ensure_parsed 的调度钩子：已配置 OCR 且该文件未在转换中 → 投递后台任务。
    请求级 Session 只在 kick 内同步读配置，不进任务；从任意线程可安全调用。"""
    if file_id in _inflight:
        return True
    if _main_loop is None or _main_loop.is_closed():
        return False
    cfg = load_ocr_config(db)
    if cfg is None:
        return False
    factory = _session_factory(db)
    _inflight.add(file_id)
    _spawn(_convert(factory, Path(storage_root), file_id, cfg))
    return True


def _spawn(coro) -> None:
    """把协程投递到主事件循环（线程安全；循环缺失时静默放弃，保持 pending
    由启动清扫 resume_pending 兜底）。"""
    if _main_loop is None or _main_loop.is_closed():
        coro.close()
        return
    future = asyncio.run_coroutine_threadsafe(coro, _main_loop)
    _futures.add(future)
    future.add_done_callback(_futures.discard)


def remaining_pages(snapshot: dict, markdown: str) -> list[int]:
    # 2.35 及更早版本在首个成功页回填时丢失了剩余页码，仍有原始的扫描页占位。
    pages = snapshot.get('ocr_pages') or []
    if pages:
        # A shutdown can fall between replacing the Markdown and committing the database.
        done = {int(n) for n in re.findall(r'^## 第 (\d+) 页（扫描页 · OCR）$', markdown, re.MULTILINE)}
        return [page for page in pages if page not in done]
    return [int(n) for n in re.findall(r'^## 第 (\d+) 页（扫描页）\n\n（此页为扫描图像，等待 OCR 识别）', markdown, re.MULTILINE)]


def recover_legacy_pages(db, storage_root: Path) -> None:
    """从本机 Markdown 恢复旧版漏记的扫描页和被 OCR 标题覆盖的页码。"""
    from zhishi.adapters.parsers import doc_from_markdown
    from zhishi.domain import settingsvc
    from zhishi.domain.library.service import markdown_path
    from zhishi.domain.models import LibraryFile

    marker = 'library.recovered_scan_pages.v1'
    if settingsvc.get_setting(db, marker):
        return
    stmt = select(LibraryFile).where(
        LibraryFile.md_status.in_(('done', 'failed', 'waiting')), LibraryFile.resource_type == 'file',
        LibraryFile.original_name.ilike('%.pdf'),
        (func.instr(LibraryFile.extracted_text, '此页为扫描图像，等待 OCR 识别') > 0)
        | (func.instr(LibraryFile.extracted_text, '扫描页 · OCR') > 0),
    )
    for file in db.scalars(stmt):
        path = markdown_path(storage_root, file.storage_path)
        if path.parent != storage_root.resolve() or not path.is_file():
            continue
        try:
            snapshot = json.loads(file.extracted_text)
            if snapshot.get('kind') != 'pdf':
                continue
            markdown = path.read_text(encoding='utf-8')
            pages = remaining_pages(snapshot, markdown)
        except (OSError, ValueError):
            continue
        blocks = snapshot.get('blocks', [])
        if any(not block['location'].startswith('第 ') for block in blocks):
            rebuilt = doc_from_markdown('pdf', markdown).blocks
            if [b['text'] for b in rebuilt] == [b['text'] for b in blocks]:
                snapshot['blocks'] = rebuilt
        if pages and (file.md_status == 'done' or not snapshot.get('ocr_pages')):
            snapshot.update(partial=True, ocr_pages=pages)
            snapshot.setdefault('warnings', []).append(f'还有 {len(pages)} 个扫描页未识别。')
            if file.md_status == 'done':
                file.md_status = 'waiting'
        file.extracted_text = json.dumps(snapshot, ensure_ascii=False)
    settingsvc.set_setting(db, marker, '1')


async def _convert(factory, storage_root: Path, file_id: int, cfg: dict) -> None:
    from zhishi.adapters.parsers import doc_from_markdown
    from zhishi.domain.library import service
    from zhishi.domain.models import LibraryFile

    _inflight.add(file_id)
    failures: list[int] = []
    stored = None
    try:
        with factory() as db:
            file = db.get(LibraryFile, file_id)
            if file is None or file.deleted_at is not None or file.md_status != 'pending':
                return
            stored = file.storage_path
            md_path = service.markdown_path(storage_root, stored)
            source = (storage_root.parent / stored).resolve()
            if (source.parent != storage_root.resolve() or md_path.parent != source.parent
                    or not md_path.is_file() or not source.is_file()):
                file.md_status = 'failed'
                db.commit()
                return
            snapshot = json.loads(file.extracted_text or '{}')
            markdown = md_path.read_text(encoding='utf-8')
            pages = remaining_pages(snapshot, markdown)
            warnings = [w for w in snapshot.get('warnings', [])
                        if '扫描页' not in w and 'OCR 未完成' not in w]
            if not pages:
                if snapshot.get('ocr_pages'):
                    doc = doc_from_markdown('pdf', markdown, warnings=warnings)
                    file.extracted_text = doc.to_json()
                file.md_status = 'done'
                db.commit()
                return
        model = build_ocr_model(cfg)
        batch = pages[:MAX_OCR_PAGES]
        for i, page in enumerate(batch, 1):
            try:
                png = await asyncio.to_thread(_render_page, source, page)
                text = await asyncio.wait_for(ocr_image(model, png), PAGE_TIMEOUT)
                markdown = replace_page_section(markdown, page, text)
            except Exception:  # noqa: BLE001 -- one failed page must not lose the other pages.
                failures.append(page)
            # 已识别的页立即可读。中途退出只续未完成页，失败页保留在下一次重试中。
            remaining = failures + pages[i:]
            notices = list(warnings)
            if failures:
                notices.append(f'扫描页识别失败：第 {", ".join(map(str, failures[:10]))} 页。可在资料库重试。')
            if len(pages) > MAX_OCR_PAGES:
                notices.append(f'每次最多识别 {MAX_OCR_PAGES} 个扫描页，可在资料库继续。')
            if remaining:
                notices.append(f'还有 {len(remaining)} 个扫描页未识别。')
            doc = doc_from_markdown('pdf', markdown, warnings=notices)
            doc.ocr_pages = remaining
            doc.partial = bool(remaining or warnings) or doc.partial
            with factory() as db:
                file = db.get(LibraryFile, file_id)
                if (file is None or file.deleted_at is not None or file.storage_path != stored
                        or file.md_status != 'pending'):
                    return
                service.write_markdown(storage_root, stored, markdown)
                file.parse_status, file.extracted_text = 'parsed', doc.to_json()
                if i == len(batch):
                    file.md_status = 'failed' if failures else ('waiting' if remaining else 'done')
                db.commit()
    except Exception:
        with factory() as db:
            file = db.get(LibraryFile, file_id)
            if file and file.storage_path == stored and file.md_status == 'pending':
                file.md_status = 'failed'
                db.commit()
        import logging
        logging.getLogger(__name__).warning('扫描页 OCR 任务失败 file=%s', file_id, exc_info=True)
    finally:
        _inflight.discard(file_id)


def resume_pending(session_factory, storage_root: Path) -> int:
    """启动清扫：上次退出时滞留在 pending 的文件继续转换（幂等，in-flight 去重）。"""
    from zhishi.domain.models import LibraryFile
    resumed = 0
    with session_factory() as db:
        recover_legacy_pages(db, storage_root)
        pending_ids = list(db.scalars(select(LibraryFile.id).where(
            LibraryFile.md_status == 'pending', LibraryFile.deleted_at.is_(None))))
        cfg = load_ocr_config(db)
        if cfg is None:
            if pending_ids:
                from sqlalchemy import update
                db.execute(update(LibraryFile).where(LibraryFile.id.in_(pending_ids)).values(md_status='waiting'))
                db.commit()
            return 0
        factory = _session_factory(db)
    for file_id in pending_ids:
        if file_id in _inflight:
            continue
        _inflight.add(file_id)
        _spawn(_convert(factory, Path(storage_root), file_id, cfg))
        resumed += 1
    return resumed


def register() -> None:
    """启动时挂接：注入 library.service 的调度钩子并捕获主事件循环
    （kick 从工具线程池/to_thread 调用，那里没有可用的 loop）。"""
    global _main_loop
    from zhishi.domain.library import service
    service.ocr_kicker = kick
    try:
        _main_loop = asyncio.get_running_loop()
    except RuntimeError:
        _main_loop = None
