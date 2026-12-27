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


async def test_completed_markdown_is_not_sent_again_after_interrupted_commit(db, scan, monkeypatch):
    file, folder = scan
    path = service.markdown_path(folder, file.storage_path)
    markdown = path.read_text(encoding='utf-8')
    for number in (2, 3, 4):
        markdown = ocr.replace_page_section(markdown, number, f'已识别的第 {number} 页')
    service.write_markdown(folder, file.storage_path, markdown)
    monkeypatch.setattr(ocr, 'build_ocr_model', lambda _: pytest.fail('已完成的内容不重新发起识别'))
    await ocr._convert(ocr._session_factory(db), folder, file.id, {})
    db.refresh(file)
    assert file.md_status == 'done'
    assert '已识别的第 4 页' in file.extracted_text and '等待 OCR' not in file.extracted_text


def test_legacy_done_with_unprocessed_pages_becomes_waiting_on_upgrade(db, scan, monkeypatch):
    file, folder = scan
    doc = scanned(2, 3, 4, legacy=True)
    markdown = ocr.replace_page_section(doc.markdown, 2, '已识别的第二页')
    service.write_markdown(folder, file.storage_path, markdown)
    file.extracted_text = parsers.doc_from_markdown('pdf', markdown).to_json()
    file.md_status = 'done'
    db.commit()
    monkeypatch.setattr(ocr, 'load_ocr_config', lambda _: {'model':'test'})
    monkeypatch.setattr(ocr, '_spawn', lambda _: pytest.fail('升级不自动发送历史扫描页'))
    for _ in range(2):
        assert ocr.resume_pending(ocr._session_factory(db), folder) == 0
        db.refresh(file)
        cache = json.loads(file.extracted_text)
        assert file.md_status == 'waiting' and cache['partial']
        assert cache['ocr_pages'] == [3, 4] and len(cache['warnings']) == 1
        assert '已识别的第二页' in cache['text']


def test_upgrade_restores_page_numbers_in_saved_ocr_headings(db, scan, monkeypatch):
    file, folder = scan
    markdown = '## 第 2 页（扫描页 · OCR）\n\n# 预算\n\n## 金额\n\n差旅费\n\n## 第 3 页\n\n附注'
    snapshot = parsers.doc_from_markdown('pdf', markdown, warnings=['保留原有提示'])
    snapshot.blocks[0]['location'] = '预算 · 金额'
    snapshot.blocks[1]['location'] = '预算 · 第 3 页'
    file.extracted_text = snapshot.to_json()
    file.md_status = 'done'
    service.write_markdown(folder, file.storage_path, markdown)
    db.commit()
    monkeypatch.setattr(ocr, '_spawn', lambda _: pytest.fail('页码校正仅使用本机原文'))
    assert ocr.resume_pending(ocr._session_factory(db), folder) == 0
    db.refresh(file)
    cache = json.loads(file.extracted_text)
    assert cache['blocks'][0]['location'] == '第 2 页（扫描页 · OCR） · 预算 · 金额'
    assert cache['blocks'][1]['location'] == '第 3 页'
    assert file.md_status == 'done' and cache['warnings'] == snapshot.warnings
    assert cache['partial'] and cache['text'] == snapshot.text


async def test_delete_stops_recognition_and_restore_is_resumable(db, scan, monkeypatch):
    file, folder = scan
    calls = []

    async def recognize(_model, page):
        calls.append(page)
        if page == 3:
            db.expire_all()
            service.soft_delete(db, file.id)
        return f'已识别的第 {page} 页'

    monkeypatch.setattr(ocr, 'ocr_image', recognize)
    await ocr._convert(ocr._session_factory(db), folder, file.id, {})
    db.refresh(file)
    assert file.deleted_at and calls == [2, 3]
    restored = service.restore(db, file.id)
    assert restored.md_status == 'waiting'
    assert '已识别的第 2 页' in restored.extracted_text
    assert json.loads(restored.extracted_text)['ocr_pages'] == [3, 4]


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
        assert c.get(path).json()['remaining_scan_pages'] == 2
        page = c.post('/api/files/search',json={'kind':'attention'}).json()
        assert page['items'][0]['remaining_scan_pages'] == 2
        assert c.post(path + '/reparse').status_code == 422
        assert c.get(path).json()['md_status'] == 'waiting'
        state = c.post(path + '/reparse').json()
        assert (state['md_status'], state['remaining_scan_pages']) == ('pending', 2)
        assert c.post(path + '/reparse').json()['remaining_scan_pages'] == 2
        assert c.patch(path, json={'notes':'抽查'}).json()['remaining_scan_pages'] == 2
        assert calls == [('pending', [2, 3]), ('pending', [2, 3])]
