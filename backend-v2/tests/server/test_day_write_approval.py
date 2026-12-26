"""A new day can be recorded directly. Replacing a saved day needs a review."""
from datetime import date
import json

from fastapi.testclient import TestClient
import pytest
from pydantic_ai.models.function import DeltaToolCall

from tests.server.test_ai_routes import parse_sse
from tests.server.test_approval_flow import _enable_test_model, _result_seen, _set_autonomy
from zhishi.domain.journal import service as journal
from zhishi.domain.schedule import service as schedule
from zhishi.domain.tasks import service as tasks
from zhishi.domain.tasks.schemas import TaskCreate
from zhishi.server.app import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    from zhishi.server.routes import ai
    monkeypatch.setattr(ai, 'build_model', ai.build_model)
    with TestClient(create_app(data_dir=tmp_path)) as c:
        yield c


def chat(c, *calls):
    async def stream(messages, info):
        if _result_seen(messages, 'call0'):
            yield '处理结束'
        else:
            yield {i: DeltaToolCall(name='execute_tool', tool_call_id=f'call{i}',
                                    json_args=json.dumps({'name': tool, 'arguments': args}))
                   for i, (tool, args) in enumerate(calls)}

    _enable_test_model(c, stream)
    events = parse_sse(c.post('/ai/chat/stream', json={'message': '整理今天的记录'}).text)
    assert not any(e['type'] == 'run_error' for e in events), events
    return events[0]['conversation_id'], [e for e in events if e['type'] == 'tool_approval_requested']


def resume(c, cid):
    events = parse_sse(c.post(f'/ai/conversations/{cid}/resume/stream').text)
    assert not any(e['type'] == 'run_error' for e in events), events
    return events


@pytest.mark.parametrize('decision', ['approve', 'reject'])
def test_existing_days_preview_and_resume(client, decision):
    day = date.today()
    with client.app.state.session_factory() as db:
        task = tasks.create_task(db, TaskCreate(title='完善报告'))
        schedule.assign_task_to_day(db, task.id, day, start_time='09:00', end_time='10:00',
                                    note='301 室')
        journal.upsert(db, day, content='手写原文\n第二行', mood='calm')
    cid, cards = chat(client, ('write_journal', {'content': '改写内容'}),
                      ('assign_task_to_day', {'task_id': task.id, 'day': day.isoformat(),
                                              'note': '302 室'}))
    assert {card['tool'] for card in cards} == {'write_journal', 'assign_task_to_day'}
    state = client.get(f'/ai/conversations/{cid}/state').json()
    for source in [cards, state['approvals']]:
        assert not any(a['grant_available'] for a in source)
        by_tool = {a['tool']: a for a in source}
        diary = by_tool['write_journal']
        assert diary['args']['day'] == day.isoformat()
        assert diary['before']['content'] == '手写原文\n第二行'
        assert diary['before']['mood'] == 'calm'
        slot = by_tool['assign_task_to_day']
        assert '完善报告' in slot['preview']
        assert slot['before'] == {'start_time': '09:00', 'end_time': '10:00', 'note': '301 室'}
    for card in cards:
        assert client.post(f"/ai/actions/{card['action_id']}/approve",
                           json={'grant_always': True}).status_code == 400
        assert client.post(f"/ai/actions/{card['action_id']}/{decision}").status_code == 200
    with client.app.state.session_factory() as db:
        assert journal.get_entry(db, day).content == '手写原文\n第二行'
        assert schedule.task_entries(db, task.id)[0].note == '301 室'
    events = resume(client, cid)
    results = [e for e in events if e['type'] == 'tool_call_result']
    assert len(results) == 2
    assert all(e['denied'] == (decision == 'reject') for e in results)
    assert all(e['ok'] == (decision == 'approve') for e in results)
    saved = client.get(f'/ai/conversations/{cid}').json()[-1]['display']['tools']
    assert [e for e in saved if e['type'] == 'tool_call_result'] == results
    with client.app.state.session_factory() as db:
        entry = journal.get_entry(db, day)
        assert entry.content == ('改写内容' if decision == 'approve' else '手写原文\n第二行')
        assert entry.mood == 'calm'
        slot = schedule.task_entries(db, task.id)[0]
        assert (slot.start_time, slot.end_time) == ('09:00', '10:00')
        assert slot.note == ('302 室' if decision == 'approve' else '301 室')


def test_new_day_writes_without_confirmation(client):
    day = date.today()
    with client.app.state.session_factory() as db:
        task = tasks.create_task(db, TaskCreate(title='整理照片'))
    _, cards = chat(client, ('write_journal', {'content': '第一次记录'}),
                    ('assign_task_to_day', {'task_id': task.id, 'day': day.isoformat()}))
    assert not cards
    with client.app.state.session_factory() as db:
        assert journal.get_entry(db, day).content == '第一次记录'
        assert schedule.task_entries(db, task.id)[0].date == day


def test_new_day_in_careful_mode_still_asks(client):
    _set_autonomy(client, 'careful')
    _, cards = chat(client, ('write_journal', {'content': '刚开始写'}))
    assert len(cards) == 1
    assert cards[0]['before'] is None
    with client.app.state.session_factory() as db:
        assert journal.get_entry(db, date.today()) is None


def test_approved_card_cannot_replace_a_later_manual_edit(client):
    day = date.today().isoformat()
    client.put(f'/api/journal/{day}', json={'content': '原文'})
    cid, cards = chat(client, ('write_journal', {'content': '准备替换'}))
    assert len(cards) == 1
    assert client.post(f"/ai/actions/{cards[0]['action_id']}/approve").status_code == 200
    client.put(f'/api/journal/{day}', json={'content': '刚刚补写的日记'})
    events = resume(client, cid)
    assert client.get(f'/api/journal/{day}').json()['content'] == '刚刚补写的日记'
    assert any(e['type'] == 'tool_call_result' and not e['ok'] for e in events)


def test_edit_before_approval_disables_accept_but_allows_rejection(client):
    day = date.today().isoformat()
    client.put(f'/api/journal/{day}', json={'content': '旧日记'})
    cid, cards = chat(client, ('write_journal', {'content': '准备替换'}))
    client.put(f'/api/journal/{day}', json={'content': '另一次编辑'})
    action = f"/ai/actions/{cards[0]['action_id']}"
    assert client.post(action + '/approve').status_code == 409
    card = client.get(f'/ai/conversations/{cid}/state').json()['approvals'][0]
    assert card['stale'] and not card.get('before')
    assert client.post(action + '/reject').status_code == 200
    resume(client, cid)
    assert client.get(f'/api/journal/{day}').json()['content'] == '另一次编辑'


def test_missing_date_is_fixed_at_request_time(client, monkeypatch):
    from zhishi.agent import approval_preview

    class Earlier(date):
        @classmethod
        def today(cls):
            return cls(2024, 2, 29)

    _set_autonomy(client, 'careful')
    with monkeypatch.context() as patch:
        patch.setattr(approval_preview, 'date', Earlier)
        cid, cards = chat(client, ('write_journal', {'content': '闰日'}))
    assert cards[0]['args']['day'] == '2024-02-29'
    assert client.post(f"/ai/actions/{cards[0]['action_id']}/approve").status_code == 200
    resume(client, cid)
    assert client.get('/api/journal/2024-02-29').json()['content'] == '闰日'


def test_invalid_day_in_careful_mode_is_a_tool_error(client):
    _set_autonomy(client, 'careful')
    _, cards = chat(client, ('write_journal', {'content': '不应保存', 'day': '2024-02-31'}))
    assert not cards


def test_partial_time_change_keeps_the_other_endpoint(client):
    with client.app.state.session_factory() as db:
        task = tasks.create_task(db, TaskCreate(title='访谈'))
        day = date.today()
        schedule.assign_task_to_day(db, task.id, day, start_time='09:00', end_time='10:00')
        with pytest.raises(ValueError):
            schedule.assign_task_to_day(db, task.id, day, start_time='11:00', source='ai')
        entry = schedule.assign_task_to_day(db, task.id, day, start_time='09:30', source='ai')
        assert (entry.start_time, entry.end_time) == ('09:30', '10:00')


def test_concurrent_calls_to_same_day_do_not_overwrite_silently(client):
    _, cards = chat(client, ('write_journal', {'content': '甲'}),
                    ('write_journal', {'content': '乙'}))
    assert len(cards) == 1
    with client.app.state.session_factory() as db:
        current = journal.get_entry(db, date.today())
        assert cards[0]['before']['content'] == current.content
        assert {current.content, cards[0]['args']['content']} == {'甲', '乙'}
