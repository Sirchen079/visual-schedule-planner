"""会话历史与搜索基于展示内容，独立于模型上下文和运行状态。"""

import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from zhishi.domain.models import AIConversation, AIMessage, AIRun, AIUserInput
from zhishi.server.app import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as app:
        with app.app.state.session_factory() as db:
            now = datetime(2026, 9, 26, 9)
            for cid, title in enumerate(['访谈', '访谈计划', '访谈计划', '往来'], 1):
                db.add(AIConversation(id=cid, title=title, updated_at=now,
                                      meta_json=json.dumps({'summary': '内部摘要', 'title_auto': True})))
            db.flush()
            db.add(AIRun(run_id='x', conversation_id=1, status='completed'))
            db.flush()
            db.add(AIUserInput(conversation_id=1, run_id='x', tool_call_id='q', questions_json='[]'))
            entries = [
                (1, 'user', '初稿访谈 100%_ École', dict(run_id='x', attachments=[
                    {'name': '研究访谈.pdf', 'id': 2, 'excerpt': '内部摘要'},
                    {'name': '结账表.xlsx', 'id': 3},
                ])),
                (1, 'assistant', '访谈 **中场**', dict(run_id='x', reasoning='隐藏思考', tools=[{'key': '内部工具'}])),
                (1, 'user', '补充 1', dict(run_id='x', steered=True)),
                (2, 'user', '访谈与结果', {}),
                (1, 'user', '补充 2', dict(run_id='x', steered=True)),
                (1, 'user', '摘要', {}),
                (1, 'assistant', '结论。' * 70 + '访谈结束', dict(run_id='new', working_rounds=2)),
                (2, 'assistant', '', dict(working_rounds=1)),
                (3, 'user', '整理文件', dict(attachments=[{'name': '访谈笔记.pdf', 'id': 5}])),
                (3, 'system', '访谈内部系统', {}),
            ]
            for mid, (cid, role, text, props) in enumerate(entries, 1):
                db.add(AIMessage(id=mid, conversation_id=cid, role=role,
                                 display_json=json.dumps(dict(text=text, **props), ensure_ascii=False),
                                 history_json='["隐藏历史"]' if mid in (7, 8) else '[]',
                                 created_at=now + timedelta(minutes=mid)))
            db.commit()
        yield app


def get(client, path, **params):
    result = client.get('/ai/conversations' + path, params=params)
    assert result.status_code == 200, result.text
    return result.json()


def search(client, query, scope='chat', **kw):
    result = client.post('/api/search', json=dict(query=query, scope=scope, limit=30, **kw))
    assert result.status_code == 200 and result.headers['cache-control'] == 'no-store'
    return next(row for row in result.json() if row['kind'] == 'chat')


def ids(rows):
    return [row['id'] for row in rows]


def test_list_stable_pages_without_metadata_or_internal_messages(client):
    assert ids(get(client, '')) == [4, 3, 2, 1]
    assert 'preview' not in get(client, '')[0]
    first = get(client, '', limit=2)
    assert first[0]['preview'] is None and first[1]['preview'] == '整理文件'
    second = get(client, '', limit=2, offset=2)
    assert ids(first + second) == [4, 3, 2, 1]
    assert second[0]['preview'] == '访谈与结果' and second[1]['preview'] == '摘要'
    assert ids(get(client, '', limit=200, ids=[1, 4, 99])) == [4, 1]
    assert '内部' not in str(first + second)
    assert get(client, '/4', limit=40) == []


@pytest.mark.parametrize('limit', (1, 2, 3, 4, 5, 6, 40))
def test_message_pages_have_no_gaps_and_do_not_split_steering(client, limit):
    full = get(client, '/1')
    assert ids(full) == [1, 3, 5, 2, 6, 7]
    assert full[3]['display']['questions'][0]['call_id'] == 'q'
    assert 'questions' not in full[-1]['display']
    cursor, result = {}, []
    for _ in range(len(full) + 1):
        page = get(client, '/1', limit=limit, **cursor)
        if not page:
            break
        if 2 in ids(page):
            assert 3 in ids(page) and 5 in ids(page)
        result = page + result
        cursor = {'before': min(ids(page))}
    assert result == full


@pytest.mark.parametrize('mid', (1, 2, 3, 5, 6, 7))
def test_context_can_reach_both_ends_from_any_turn(client, mid):
    path = '/1/context/'
    hit = get(client, path + str(mid), limit=2)
    assert mid in ids(hit['messages']) and hit['title'] == '访谈'
    assert not any(word in str(hit) for word in ('隐藏', '内部', 'questions', 'run_id', 'reasoning'))
    seen = ids(hit['messages'])
    older = newer = hit
    for _ in range(6):
        if not older['has_older']:
            break
        older = get(client, path + str(min(seen)), direction='before', limit=2)
        seen = ids(older['messages']) + seen
    for _ in range(6):
        if not newer['has_newer']:
            break
        newer = get(client, path + str(max(seen)), direction='after', limit=2)
        seen.extend(ids(newer['messages']))
    assert seen == [1, 3, 5, 2, 6, 7]
    assert not older['has_older'] and not newer['has_newer']


def test_overview_matches_titles_only_and_chat_finds_each_message(client):
    assert search(client, '访谈', 'all')['total'] == 3
    results = search(client, '访谈')
    assert results['total'] == 8
    assert [r['excerpt'] for r in results['items'][1:3]] == ['整理文件', '访谈与结果']
    assert results['items'][1]['field'] == '最近发送'
    assert ids(results['items']) == [1, 3, 2, 3, 1, 2, 1, 1]
    assert [row['message_id'] for row in results['items']] == [None, None, None, 9, 7, 4, 2, 1]
    assert results['items'][3]['field'] == '附件'
    assert results['items'][4]['excerpt'].endswith('访谈结束') and results['items'][4]['field'] == '知时'
    assert results['items'][-1]['field'] == '我'
    assert len(str(results)) < 2000
    assert search(client, '访谈', conversation_id=1)['total'] == 3
    assert search(client, '100%_ éCOLE')['items'][0]['message_id'] == 1
    assert search(client, '结账表')['items'][0]['excerpt'] == '结账表.xlsx'
    assert search(client, '访谈', conversation_id=4)['total'] == 0
    assert search(client, '访谈', offset=55) == dict(kind='chat', items=[], total=8)
    assert search(client, '访谈', offset=3)['items'] == results['items'][3:]


def test_search_and_export_only_read_user_and_assistant_text_and_attachment_names(client):
    for term in ('内部', '隐藏', 'steered', 'run_id', '附件', '   '):
        assert not search(client, term)['total']
    response = client.post('/ai/conversations/1/markdown')
    assert response.headers['content-type'].startswith('text/markdown')
    assert response.headers['cache-control'] == 'no-store'
    content = response.text
    assert content.startswith('# 访谈\n\n## 我 · 2026-09-26 09:01:00')
    assert content.count('## ') == 6
    assert content.index('附件名：研究访谈.pdf、结账表.xlsx') < content.index('补充 1') < content.index('补充 2')
    assert content.index('补充 2') < content.index('访谈 **中场**') < content.index('访谈结束')
    assert '内部' not in content and '隐藏' not in content
    assert '内部系统' not in client.post('/ai/conversations/3/markdown').text
    assert client.post('/ai/conversations/4/markdown').text == '# 往来\n'


def test_answered_and_skipped_cards_visible_once_per_message_without_options_or_notes(client):
    with client.app.state.session_factory() as db:
        db.add_all([
            AIUserInput(conversation_id=1, run_id='x', tool_call_id='a', status='answered',
                        questions_json=json.dumps([dict(id='when', question='访谈选哪天？',
                                                        options=[dict(label='不选的日期')])]),
                        answer_json=json.dumps(dict(answers=[dict(id='when', selected=['下周三', '下周五'],
                                                                    text='考虑上午十点')]))),
            AIUserInput(conversation_id=1, run_id='x', tool_call_id='b', status='skipped',
                        questions_json=json.dumps([dict(id='where', question='访谈地点呢？')]),
                        answer_json=json.dumps(dict(note='隐藏备注'))),
        ])
        db.commit()
    for text in ('选哪天', '下周三', '下周五', '考虑上午十点', '访谈地点'):
        result = search(client, text)
        assert result['total'] == 1
        hit = result['items'][0]
        assert hit['message_id'] == 2 and hit['field'] == '问答' and text in hit['excerpt']
        assert not search(client, text, 'all')['total']
        assert not search(client, text, conversation_id=2)['total']
    assert search(client, '访谈', conversation_id=1)['total'] == 3
    rows = get(client, '/1/context/2')['messages']
    text = next(r['question_text'] for r in rows if r['id'] == 2)
    assert '回答：下周三；下周五；考虑上午十点' in text and '回答：已跳过' in text
    assert sum(bool(r['question_text']) for r in rows) == 1
    markdown = client.post('/ai/conversations/1/markdown').text
    assert markdown.count('考虑上午十点') == markdown.count('访谈地点') == 1
    for hidden in ('不选的日期', '隐藏备注'):
        assert not search(client, hidden)['total'] and hidden not in text and hidden not in markdown


def test_pending_question_without_message_body(client):
    with client.app.state.session_factory() as db:
        db.add(AIRun(run_id='blank', conversation_id=4, status='waiting_input'))
        db.flush()
        db.add(AIMessage(id=11, conversation_id=4, role='assistant', display_json='{"run_id":"blank"}'))
        db.add(AIUserInput(conversation_id=4, run_id='blank', tool_call_id='pending',
                           questions_json=json.dumps([dict(id='file', question='用哪一份报告？')])))
        db.commit()
    assert search(client, '哪一份', conversation_id=4)['items'][0]['message_id'] == 11
    assert '待回答' in get(client, '/4/context/11')['messages'][0]['question_text']
    assert '用哪一份报告？' in client.post('/ai/conversations/4/markdown').text


def test_previews_of_shared_titles_use_recent_user_text_not_repeated_reply(client):
    with client.app.state.session_factory() as db:
        for cid in (2, 3):
            for role, text in [('user', f'**第{cid}次汇报**' + '准备材料' * 80), ('assistant', '好的。')]:
                db.add(AIMessage(conversation_id=cid, role=role, display_json=json.dumps({'text': text})))
        db.commit()
    previews = [r['preview'] for r in get(client, '', ids=[2, 3], limit=2)]
    assert all(len(p) <= 120 for p in previews)
    assert [p[:5] for p in previews] == ['第3次汇报', '第2次汇报']
    assert [h['excerpt'] for h in search(client, '访谈计划')['items']] == previews
    assert all(not h['excerpt'] for h in search(client, '访谈计划', 'all')['items'])


def test_search_across_inline_formatting_and_keep_matching_source_syntax(client):
    text = '请**明天**复核[第三稿](notes.md)\n\n更新`样本`数量\n\n```\n保留**代码**符号\n```'
    with client.app.state.session_factory() as db:
        db.add(AIMessage(conversation_id=4, role='assistant', display_json=json.dumps({'text': text})))
        db.commit()
    for term in ('请明天复核第三稿', '更新样本数量', 'notes.md', '**明天**', '保留**代码**符号'):
        page = search(client, term)
        assert page['total'] == 1
        assert term in page['items'][0]['excerpt']
    assert not search(client, '保留代码符号')['total']
    assert not search(client, '第三稿更新')['total']
    assert 'notes.md' not in search(client, '第三稿')['items'][0]['excerpt']


def test_context_wrong_conversation_and_missing_or_invalid_pages(client):
    for path in ['/1/context/4', '/3/context/10', '/9', '/9/context/1']:
        assert client.get('/ai/conversations' + path).status_code == 404
    assert client.post('/ai/conversations/9/markdown').status_code == 404
    for path in ['?limit=201', '?offset=-1', '/1?limit=0', '/1?before=-1', '/1/context/2?direction=all']:
        assert client.get('/ai/conversations' + path).status_code == 422


@pytest.mark.parametrize(('page_size', 'extra_for_steering'), [(4, 1), (5, 0)])
def test_sync_title_and_only_fetch_display_fields(client, page_size, extra_for_steering):
    calls = []
    with client.app.state.session_factory() as db:
        engine = db.get_bind()

    def record(_conn, _cursor, sql, *_args):
        if sql.startswith(('SELECT', 'WITH')) and any(table in sql for table in (
            'ai_conversations', 'ai_messages', 'ai_user_inputs', 'ai_runs',
        )):
            calls.append(sql)

    event.listen(engine, 'before_cursor_execute', record)
    try:
        get(client, '', limit=30)
        get(client, '/1', limit=page_size)
        get(client, '/1/context/3')
        search(client, '访谈')
        assert 'history_json' not in ' '.join(calls) and 'meta_json' not in ' '.join(calls)
        # 列表 1，历史 3，上下文 5（含批量问题卡），搜索 1。
        assert len(calls) == 10 + extra_for_steering
        calls.clear()
        client.patch('/ai/conversations/1/title', json={'title': '  新的访谈标题  '}).raise_for_status()
        assert get(client, '/1/state')['title'] == '新的访谈标题'
        assert 'tool_calls_json' not in ' '.join(calls)
    finally:
        event.remove(engine, 'before_cursor_execute', record)

    with client.app.state.session_factory() as db:
        meta = db.scalar(select(AIConversation.meta_json).where(AIConversation.id == 1))
        assert json.loads(meta) == {'summary': '内部摘要'}
    assert ids(get(client, '', limit=30)) == [4, 3, 2, 1]
