"""End-to-end tests for the library, its local search, and agent pagination."""
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from zhishi.domain.models import LibraryFile, MaterialIndex
from zhishi.server.app import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        yield c


def add(c, name, content='核对内容', notes=''):
    file = (name, content.encode(), 'application/octet-stream')
    return c.post('/api/files', files={'file': file}, data={'notes': notes}).raise_for_status().json()


def find(c, query='核对', **kwargs):
    return c.post('/api/materials/search', json={'query': query, **kwargs}).raise_for_status().json()


def page(c, **kwargs):
    return c.post('/api/files/search', json=kwargs).raise_for_status().json()


def test_table_results_preview_the_matching_row_with_the_original_coordinate(client):
    c = client
    add(c, '旧账.csv', '事项,金额\n' + '差旅,15\n' * 999 + '会议,233.72')
    add(c, '导出.csv', '说明,序号\n' + ',' * 30 + '收|入')
    hit, = find(c, '233.72')['hits']
    assert hit['location'].endswith(' · B1001')
    assert hit['excerpt'] == '会议 · 233.72'
    hit, = find(c, '收|入')['hits']
    assert hit['location'].endswith(' · AE2')
    assert hit['excerpt'] == '收|入'
    assert len(find(c, '|')['hits']) == 1  # Never match generated separators.
    assert not find(c, '入1')['hits']
    add(c, '日志.txt', '收|入')
    assert len(find(c, '收|入')['hits']) == 2


def test_file_cursor_and_agent_hit_pages(client):
    c = client
    ids = [add(c, f'资料 {i}.txt')['id'] for i in range(32)]
    first = find(c)
    assert first['checked'] == 20 and first['remaining'] == 12
    assert [item['file_id'] for item in first['hits']] == ids[::-1][:20]
    # New arrivals and removing an already returned record cannot displace the next file.
    c.delete(f'/api/files/{ids[-1]}').raise_for_status()
    new = add(c, '更新.txt')
    tail = find(c, before_file_id=first['next_before'])
    assert tail['checked'] == 12 and tail['remaining'] == 0 and tail['next_before'] is None
    assert [item['file_id'] for item in tail['hits']] == ids[11::-1]

    params = {'query':'核对', 'limit':6}
    seen = []
    while params:
        result = c.get('/api/materials/search', params=params).raise_for_status().json()
        assert len(result['hits']) <= 6
        seen.extend(hit['file_id'] for hit in result['hits'])
        args = result['next_call'] and result['next_call']['args']
        params = {k:v for k,v in args.items() if v is not None} if args else None
        assert len(seen) <= 32
    assert seen == [*ids[:-1], new['id']]


def test_late_hit_after_two_thousand_sections_and_section_names(client):
    c = client
    body = '\n'.join(f'## 位置 {i}\n\n核对预算，请检查。\n' for i in range(2005))
    file = add(c, '明细.md', body + '\n## 最后一页\n\n核对预算 ' + '核对'*12)
    result = find(c)
    assert len(result['hits']) == 1
    hit = result['hits'][0]
    assert hit['parts'] == list(range(1, 2007))
    assert find(c, '最后一页')['hits'][0]['parts'] == [2006]
    ranked = c.get('/api/materials/search', params={'query':'核对'}).json()
    assert ranked['hits'][0]['part'] == 2006
    assert ranked['next_call']['args']['hit_offset'] == 6
    one = c.get(f'/api/materials/{file["id"]}', params={'revision':hit['revision'],'part':2006}).json()
    assert one['parts'][0]['location'] == '最后一页'


def test_matches_do_not_require_network_and_isolate_unreadable_files(client):
    c = client
    doc = add(c, 'école.txt', '内容 %_ RÉSUMÉ\n' + '表达'*1200 + '附录')
    add(c, 'file.txt', '开头只有 %X 符号')
    bad = add(c, '不可读.docx', 'broken')
    image = add(c, '图片.png')
    link = c.post('/api/files/links', json={'url':'https://example.org/résumé','title':'标题'}).json()
    result = find(c, ' résumé，%_；Résumé ')
    assert result['terms'] == ['résumé','%_']
    assert [h['file_id'] for h in result['hits']] == [doc['id']]
    assert {e['name'] for e in result['errors']} == {bad['original_name'],image['original_name'],link['original_name']}
    assert len(find(c, '附录')['hits']) == 1
    assert len(page(c, kind='attention')['items']) == 1
    for term in (' ，；', '1 2 3 4 5 6 7 8 9', 'x'*201):
        assert c.post('/api/materials/search',json={'query':term}).status_code == 422
    assert c.post('/api/materials/search',json={'query':'内容','project_id':999}).status_code == 404
    assert c.post('/api/materials/search',json={'query':'内容','file_id':999}).status_code == 404


def test_damaged_office_file_reports_a_recovery_step_without_the_storage_path(client):
    doc = add(client, '破损材料.docx', 'broken')
    err = find(client)['errors'][0]['error']
    assert 'DOCX' in err and '另存为' in err and 'attachments' not in err
    retry = client.post(f'/api/files/{doc["id"]}/reparse')
    assert retry.status_code == 422 and retry.json()['detail'] == err
    with client.app.state.session_factory() as db:
        assert 'attachments' not in db.get(LibraryFile, doc['id']).extracted_text


def test_media_and_plain_links_do_not_attempt_text_conversion_or_pollute_the_retry_list(client):
    c = client
    items = [add(c, f'附件.{ext}') for ext in ('MP4','webm','mp3','wav','heic','avif','jpg')]
    assert [f['parse_status'] for f in items] == ['needs_media'] * 4 + ['needs_vision'] * 3
    c.post('/api/files/links', json={'url':'https://example.org','title':'链接'}).raise_for_status()
    c.post('/api/files', files={'file': ('其他格式', b'ABC', 'audio/x-wav')}).raise_for_status()
    assert page(c, kind='media')['total'] == 8
    assert page(c, kind='document')['total'] == 0
    assert page(c, kind='attachment', limit=3)['total'] == 8
    errors = find(c)['errors']
    assert len(errors) == 9
    assert all('解析失败' not in row['error'] for row in errors)
    assert page(c, kind='attention')['total'] == 0
    assert find(c)['errors'] == errors
    with c.app.state.session_factory() as db:
        assert all(db.get(LibraryFile, f['id']).extracted_text is None for f in items)


def test_choose_only_files_and_captured_webpages_for_chat(client):
    c = client
    doc = add(c, '材料.txt')
    for i in (1, 2):
        c.post('/api/files/links', json={'url': f'https://example.org/{i}', 'title': f'材料{i}'}).raise_for_status()
    with c.app.state.session_factory() as db:
        snapshot = db.get(LibraryFile, doc['id'] + 2)
        snapshot.parse_status = 'parsed'
        snapshot.extracted_text = '{"kind":"web","text":"本地网页快照"}'
        db.commit()
    p = page(c, kind='attachment', query='材料', limit=1)
    assert p['total'] == 2 and p['items'][0]['original_name'] == '材料2'
    assert page(c, kind='attachment', offset=1, limit=1)['items'][0]['id'] == doc['id']
    assert page(c, kind='document')['total'] == 1


def test_unchanged_documents_have_no_writes_and_two_queries_per_batch(client):
    c = client
    file = add(c, '文档.txt')
    for i in range(8):
        add(c, f'其他{i}.md')
    before = find(c)
    with c.app.state.session_factory() as db:
        engine = db.get_bind()
    queries = []

    def count(_conn, _cursor, statement, *_):
        if 'material_' in statement or 'library_files' in statement:
            queries.append(statement.split()[0])

    event.listen(engine, 'before_cursor_execute', count)
    assert find(c) == before
    assert queries == ['SELECT', 'SELECT']
    queries.clear()
    c.get(f'/api/materials/{file["id"]}').raise_for_status()
    assert queries == ['SELECT', 'SELECT']
    event.remove(engine, 'before_cursor_execute', count)


def test_revision_and_original_download_survive_notes_and_reject_stale_cache(client):
    from zhishi.adapters.parsers import doc_from_markdown

    c = client
    file = add(c, '稿件 📝.txt', '旧版本的核对内容')
    fid = file['id']
    route = f'/api/files/{fid}'
    read = f'/api/materials/{fid}'
    hit = find(c)['hits'][0]
    assert c.patch(route, json={'notes':'新备注','previous':''}).status_code == 200
    assert c.patch(route, json={'notes':'过期','previous':''}).status_code == 409
    assert c.get(route).json()['notes'] == '新备注'
    assert c.patch(route, json={}).status_code == 422
    assert c.get(read).json()['document']['revision'] == hit['revision']
    with c.app.state.session_factory() as db:
        # Like a page being added by the OCR worker.
        db.get(LibraryFile, fid).extracted_text = doc_from_markdown('text', '最新内容').to_json()
        db.commit()
        assert db.get(MaterialIndex, fid) is None
    assert c.get(read, params={'revision':hit['revision']}).status_code == 409
    assert find(c, '旧版本')['hits'] == []
    assert find(c, '最新内容')['hits'][0]['revision'] != hit['revision']
    out = c.post(route+'/download')
    assert out.content.decode() == '旧版本的核对内容'
    assert file['original_name'] in unquote(out.headers['content-disposition'])
    assert out.headers['content-type'] == 'application/octet-stream'
    c.delete(route).raise_for_status()
    assert find(c, '最新内容')['hits'] == []
    assert c.post(route+'/download').status_code == 404
    assert c.post(route+'/restore').json()['notes'] == '新备注'
    assert c.post(route+'/download').content == out.content
    c.post(route+'/reparse').raise_for_status()
    assert find(c)['hits'][0]['revision'] == hit['revision']


def test_file_filters_paging_and_urls(client):
    c = client
    ids = [add(c, f'f{i}.txt', 'data', '跨月联席会议' if i == 3 else '')['id'] for i in range(8)]
    named = add(c, '100%_计划.md', '字'*100)
    media = add(c, '海报.jpg')
    params = {'url':'https://example.org/École','title':'项目首页','notes':'RÉSUMÉ'}
    link = c.post('/api/files/links',json=params).raise_for_status().json()
    assert c.post('/api/files/links',json=params).status_code == 422
    assert c.post('/api/files/links',json={**params,'url':'http://'}).status_code == 422
    assert c.post(f'/api/files/{link["id"]}/download').status_code == 400
    for term, ident in [('100%_', named['id']), ('联席会议', ids[3]), ('résumé', link['id']), ('/école',link['id'])]:
        assert [f['id'] for f in c.get('/api/files',params={'q':term}).json()] == [ident]
        result = c.post('/api/search',json={'query':term,'scope':'file'}).json()[0]
        assert result['total'] == 1 and result['items'][0]['id'] == ident
        assert page(c, query=term)['items'][0]['id'] == ident
    assert page(c, kind='document')['total'] == 9
    assert page(c, kind='media')['items'] == [media]
    assert page(c, kind='link')['items'] == [link]
    assert page(c, order='size')['items'][0] == named
    assert page(c, order='name')['items'][0] == named
    result = page(c, locate=ids[1], limit=4)
    assert result['offset'] == 8 and result['total'] == 11
    assert [f['id'] for f in result['items']] == ids[:3][::-1]
    assert page(c, offset=400, limit=4) == result
    assert page(c, query='没有匹配项', limit=4, offset=400) == {'items':[], 'positions':{}, 'total':0, 'offset':0}
    c.delete(f'/api/files/{link["id"]}').raise_for_status()
    assert '回收站' in c.post('/api/files/links',json=params).json()['detail']
    invalid = c.post('/api/files/links', json={**params, 'url':'https://me:private@example.org'})
    assert invalid.status_code == 422 and 'private' not in invalid.text


def test_reading_position_matches_the_saved_version_and_survives_restore(client):
    c = client
    fid = add(c, '多节.md', '## 第一节\n\n核对\n\n## 第二节\n\n结尾')['id']
    route = f'/api/files/{fid}'
    material = f'/api/materials/{fid}'
    save = material + '/position'
    result = find(c)
    position = {'revision':result['hits'][0]['revision'], 'part':2}
    assert page(c)['positions'] == {}
    assert c.put(save, json=position).raise_for_status().json() == position
    assert c.put(save, json={**position,'part':3}).status_code == 409
    assert c.put(save, json={**position,'revision':'0'*64}).status_code == 409
    # Neither agent reads nor a file search move the user's place.
    opened = c.get(material).json()
    assert opened['parts'][0]['part'] == 1 and opened['reading_part'] == 2
    assert find(c) == result
    c.patch(route, json={'notes':'已读至第二节'}).raise_for_status()
    assert page(c)['positions'] == {str(fid):position}
    c.delete(route).raise_for_status()
    assert c.put(save, json={**position,'part':1}).status_code == 409
    c.post(route+'/restore').raise_for_status()
    assert page(c)['positions'] == {str(fid):position}
    c.post(route+'/reparse').raise_for_status()
    assert page(c)['positions'] == {}


def test_deleted_attachment_never_points_to_another_upload_or_link(client):
    c = client
    one = add(c, '周报.txt')
    two = add(c, '周报.txt')
    for row in (two, one):
        path = f'/api/files/{row["id"]}'
        c.delete(path).raise_for_status()
        assert c.post('/ai/chat/stream', json={'message':'核对', 'attachment_ids':[row['id']]}).status_code == 422
        c.delete(path+'/purge').raise_for_status()
    assert 'library.last_removed_id' not in c.get('/api/settings').json()
    assert c.put('/api/settings',json={'settings':{'library.last_removed_id':'0'}}).status_code == 400
    new = add(c, '周报.txt')
    assert new['id'] > two['id']
    reply = c.post('/ai/chat/stream', json={'message':'核对', 'attachment_ids':[two['id'],new['id']],
                                           'attachment_names':{str(two['id']):'周报.txt'}})
    assert reply.status_code == 422 and '周报.txt' in reply.json()['detail']
    mismatch = c.post('/ai/chat/stream', json={'message':'核对', 'attachment_ids':[new['id']],
                                               'attachment_names':{str(new['id']):'旧文件.txt'}})
    assert mismatch.status_code == 422 and '旧文件.txt' in mismatch.json()['detail']
    assert c.get('/ai/conversations').json() == []
    c.delete(f'/api/files/{new["id"]}').raise_for_status()
    c.delete(f'/api/files/{new["id"]}/purge').raise_for_status()
    link = c.post('/api/files/links',json={'title':'资料','url':'https://example.org/'}).raise_for_status().json()
    assert link['id'] > new['id']


def test_legacy_attachment_numbers_survive_restart_and_portable_backup(tmp_path):
    from pathlib import Path

    from zhishi.infra import backup
    with TestClient(create_app(data_dir=tmp_path)) as c:
        for surface, fid in (('main',99), ('widget',112)):
            draft = {'text':'检查','attachments':[{'id':fid,'name':'已删除的附件.pdf'}]}
            body = {'revision':0,'state':{'drafts':{'new':draft}}}
            c.put(f'/ai/workspaces/{surface}',json=body).raise_for_status()
    with TestClient(create_app(data_dir=tmp_path)) as c:
        row = add(c, '已删除的附件.pdf')
        assert row['id'] > 112
        c.delete(f'/api/files/{row["id"]}').raise_for_status()
        c.delete(f'/api/files/{row["id"]}/purge').raise_for_status()
    info = backup.create_backup(tmp_path/'v2', tmp_path)
    restored = backup.restore_copy(tmp_path, Path(info['path']))
    with TestClient(create_app(data_dir=tmp_path/restored['id'])) as c:
        assert add(c, '已删除的附件.pdf')['id'] > row['id']
        for surface, fid in (('main',99), ('widget',112)):
            saved = c.get(f'/ai/workspaces/{surface}').json()['state']['drafts']['new']
            assert saved == {'text':'检查','attachments':[{'id':fid,'name':'已删除的附件.pdf'}]}
            assert c.get(f'/api/files/{fid}').status_code == 404


def test_concurrent_uploads_keep_distinct_numbers_after_purge(client):
    from concurrent.futures import ThreadPoolExecutor

    c = client
    row = add(c, '最早的记录.txt')
    c.delete(f'/api/files/{row["id"]}').raise_for_status()
    c.delete(f'/api/files/{row["id"]}/purge').raise_for_status()
    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(lambda i: add(c, f'并行附件 {i}.txt')['id'], range(12)))
    assert len(set(ids)) == 12 and min(ids) > row['id']
