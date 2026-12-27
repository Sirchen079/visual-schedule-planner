"""OCR progress survives interruption and only unfinished pages are retried."""
import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from zhishi.adapters import parsers
from zhishi.agent import ocr
from zhishi.domain.library import service
from zhishi.domain.models import LibraryFile
from zhishi.server.app import create_app


def scanned(*pages: int, legacy=False):
    markdown = '## 第 1 页\n\n印刷文字。\n\n' + '\n\n'.join(
        f'## 第 {n} 页（扫描页）\n\n（此页为扫描图像，等待 OCR 识别）' for n in pages
    )
    doc = parsers.doc_from_markdown('pdf', markdown)
    doc.ocr_pages = [] if legacy else list(pages)
    doc.partial = True
    return doc


@pytest.fixture
def scan(db, tmp_path, monkeypatch):
    folder = tmp_path / 'attachments'
    folder.mkdir()
    source = folder / 'three.pdf'
    source.write_bytes(b'test')
    file = LibraryFile(original_name=source.name, storage_path='attachments/three.pdf', size=4,
                       parse_status='parsed', md_status='pending')
    db.add(file)
    doc = scanned(2, 3, 4)
    file.extracted_text = doc.to_json()
    service.write_markdown(folder, file.storage_path, doc.markdown)
    db.commit()
    monkeypatch.setattr(ocr, '_render_page', lambda _, page: page)
    monkeypatch.setattr(ocr, 'build_ocr_model', lambda cfg: None)
    return file, folder


async def test_resume_only_unfinished_pages(db, scan, monkeypatch):
    file, folder = scan
    factory = ocr._session_factory(db)
    calls = []

    async def recognize(model, page):
        calls.append(page)
        if page == 3 and len(calls) == 2:
            raise asyncio.CancelledError()
        return f'核对图表 {page}'

    monkeypatch.setattr(ocr, 'ocr_image', recognize)
    with pytest.raises(asyncio.CancelledError):
        await ocr._convert(factory, folder, file.id, {})
    db.refresh(file)
    cache = json.loads(file.extracted_text)
    assert cache['ocr_pages'] == [3, 4] and cache['partial'] and file.md_status == 'pending'
    assert '核对图表 2' in cache['text']
    await ocr._convert(factory, folder, file.id, {})
    db.refresh(file)
    cache = json.loads(file.extracted_text)
    assert calls == [2, 3, 3, 4]
    assert cache['ocr_pages'] == [] and not cache['partial'] and file.md_status == 'done'
    for n in range(2, 5):
        assert cache['text'].count(f'核对图表 {n}') == 1


async def test_failure_then_retry_legacy_page_and_respect_limit(db, scan, monkeypatch):
    file, folder = scan
    file.extracted_text = scanned(2, 3, 4, legacy=True).to_json()
    db.commit()
    factory = ocr._session_factory(db)
    calls = []

    async def recognize(model, page):
        calls.append(page)
        if len(calls) == 1:
            raise ValueError('合成单页失败')
        return f'第{page}页核对完成'

    monkeypatch.setattr(ocr, 'ocr_image', recognize)
    monkeypatch.setattr(ocr, 'MAX_OCR_PAGES', 2)
    await ocr._convert(factory, folder, file.id, {})
    db.refresh(file)
    cache = json.loads(file.extracted_text)
    assert file.md_status == 'failed' and cache['ocr_pages'] == [2, 4] and cache['partial']
    assert '第3页核对完成' in cache['text'] and len(cache['warnings']) >= 2
    file.md_status = 'pending'
    db.commit()
    await ocr._convert(factory, folder, file.id, {})
    db.refresh(file)
    cache = json.loads(file.extracted_text)
    assert calls == [2, 3, 2, 4]
    assert file.md_status == 'done' and cache['warnings'] == [] and not cache['partial']
    assert '等待 OCR' not in cache['text']


async def test_cap_preserves_waiting_pages(db, scan, monkeypatch):
    file, folder = scan

    async def recognize(model, page):
        return f'第{page}页核对完成'

    monkeypatch.setattr(ocr, 'ocr_image', recognize)
    monkeypatch.setattr(ocr, 'MAX_OCR_PAGES', 1)
    await ocr._convert(ocr._session_factory(db), folder, file.id, {})
    db.refresh(file)
    assert file.md_status == 'waiting'
    assert json.loads(file.extracted_text)['ocr_pages'] == [3, 4]


def test_local_read_does_not_dispatch_and_start_sees_committed_file(tmp_path, monkeypatch):
    calls = []
    with TestClient(create_app(data_dir=tmp_path)) as c:
        def dispatch(db, fid, root):
            with c.app.state.session_factory() as other:
                row = other.get(LibraryFile, fid)
                calls.append((row.md_status, json.loads(row.extracted_text)['ocr_pages']))
            return len(calls) > 1

        monkeypatch.setattr(service, 'ocr_kicker', dispatch)
        monkeypatch.setattr(parsers, 'parse_file', lambda _: scanned(2, 3))
        file = c.post('/api/files', files={'file': ('local.pdf', b'test')}).json()
        path = f'/api/files/{file["id"]}'
        res = c.get(f'/api/materials/{file["id"]}').raise_for_status().json()
        assert '印刷文字' in res['parts'][0]['text']
        assert c.get(path).json()['md_status'] == 'waiting' and not calls
        assert c.post(path + '/reparse').status_code == 422
        assert c.get(path).json()['md_status'] == 'waiting'
        assert c.post(path + '/reparse').json()['md_status'] == 'pending'
        assert c.post(path + '/reparse').json()['md_status'] == 'pending'
        assert calls == [('pending', [2, 3]), ('pending', [2, 3])]
