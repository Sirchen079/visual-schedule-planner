"""模型服务切换和移除。用内存凭据库与独立数据库，不请求任何模型服务。"""
import json

import pytest
from fastapi.testclient import TestClient

from zhishi.agent import ocr
from zhishi.domain import settingsvc
from zhishi.domain.models import AIConfig, AIConversation, AIUsageLog
from zhishi.infra import secrets
from zhishi.server.app import create_app


@pytest.fixture
def vault(monkeypatch):
    items = {}
    monkeypatch.setattr(secrets, 'store_api_key', items.__setitem__)
    monkeypatch.setattr(secrets, 'load_api_key', items.get)
    monkeypatch.setattr(secrets, 'delete_api_key', lambda name: items.pop(name, None))
    return items


@pytest.fixture
def client(tmp_path, vault):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        yield c


def add(c, name='日常用'):
    data = {'name': name, 'model': 'm', 'base_url': 'https://one.example/v1'}
    created = c.post('/ai/configs', json={**data, 'api_key': 'first-sample'})
    assert created.status_code == 201
    return created.json()['id'], data


@pytest.mark.parametrize('change', [
    {'base_url': 'https://two.example/v1'},
    {'provider_kind': 'anthropic'},
    {'base_url': None},
])
def test_changed_connection_requires_key(client, vault, change):
    cid, data = add(client)
    endpoint = f'/ai/configs/{cid}'
    client.post(endpoint + '/enable')
    before = client.get('/ai/configs').json()
    for missing in [None, '', '  ']:
        res = client.put(endpoint, json={**data, **change, 'api_key': missing})
        assert res.status_code == 400 and '密钥' in res.json()['detail']
        assert client.get('/ai/configs').json() == before
        assert list(vault.values()) == ['first-sample']
    saved = client.put(endpoint, json={**data, **change, 'api_key': 'second-sample'})
    assert saved.status_code == 200 and saved.json()['enabled']
    assert all(saved.json()[k] == v for k, v in change.items())
    assert list(vault.values()) == ['second-sample']
    assert 'second-sample' not in saved.text


def test_same_connection_keeps_key_and_allows_preparing_a_config(client, vault):
    cid, data = add(client)
    body = {**data, 'model': 'edited', 'base_url': ' https://one.example/v1/ ', 'api_key': ' '}
    assert client.put(f'/ai/configs/{cid}', json=body).status_code == 200
    assert list(vault.values()) == ['first-sample']
    assert client.get('/ai/configs').json()[0]['model'] == 'edited'
    other = client.post('/ai/configs', json=data).json()['id']
    saved = client.put(f'/ai/configs/{other}', json={**data, 'base_url': 'https://two.example/v1'})
    assert saved.status_code == 200 and not saved.json()['has_api_key']


def test_restoring_without_local_credentials_never_reconnects_old_key(client, vault):
    cid, data = add(client)
    ocr_data = {'base_url': data['base_url'], 'model': 'reader'}
    url = '/api/settings/ocr'
    assert client.put(url, json={**ocr_data, 'api_key': 'ocr-sample'}).json()['has_api_key']
    old = vault.copy()
    vault.clear()
    assert not client.get('/ai/configs').json()[0]['has_api_key']
    assert not client.get(url).json()['has_api_key']
    change = {'base_url': 'https://different.example/v1'}
    assert client.put(f'/ai/configs/{cid}', json={**data, **change}).status_code == 200
    assert client.put(url, json={**ocr_data, **change}).status_code == 200
    vault.update(old)
    assert not client.get('/ai/configs').json()[0]['has_api_key']
    assert not client.get(url).json()['has_api_key']


def test_store_failure_preserves_both_configs_and_never_echoes_key(client, vault, monkeypatch):
    cid, data = add(client)
    ocr_data = {'base_url': data['base_url'], 'model': 'reader'}
    url = '/api/settings/ocr'
    assert client.put(url, json={**ocr_data, 'api_key': 'ocr-sample'}).json()['has_api_key']
    old = vault.copy()
    models = client.get('/ai/configs').json()

    def unavailable(_, value):
        raise RuntimeError(value)

    monkeypatch.setattr(secrets, 'store_api_key', unavailable)
    change = {'base_url': 'https://two.example/v1', 'api_key': 'private-replacement'}
    for result in (
        client.post('/ai/configs', json={**data, **change}),
        client.put(f'/ai/configs/{cid}', json={**data, **change}),
        client.put(url, json={**ocr_data, **change}),
    ):
        assert result.status_code == 500 and '凭据库' in result.text
        assert change['api_key'] not in result.text
    assert vault == old
    assert client.get('/ai/configs').json() == models
    assert client.get(url).json() == {**ocr_data, 'has_api_key': True}


def test_ocr_failed_database_write_retires_only_temporary_key(client, vault, monkeypatch):
    url = '/api/settings/ocr'
    data = {'base_url': 'https://one.example/v1', 'model': 'reader'}
    assert client.put(url, json={**data, 'api_key': 'ocr-sample'}).json()['has_api_key']
    old = vault.copy()
    assert client.put(url, json={**data, 'model': '  '}).status_code == 400

    def full(*args):
        raise OSError('full')

    monkeypatch.setattr(settingsvc, 'set_setting', full)
    assert client.put(url, json={**data, 'api_key': 'next', 'model': 'other'}).status_code == 500
    assert vault == old
    assert client.get(url).json() == {**data, 'has_api_key': True}


@pytest.mark.parametrize('remove', [True, False])
async def test_pending_usage_retains_model_without_linking_to_reused_id(client, remove):
    from pydantic_ai.models.test import TestModel

    from zhishi.agent.runtime import AgentRuntime

    cid, _ = add(client)
    with client.app.state.session_factory() as db:
        config = db.get(AIConfig, cid)
        meta = {'config_id': cid, 'config_created_at': config.created_at,
                'provider': config.provider_kind, 'model': config.model}
        runtime = AgentRuntime(model=TestModel(call_tools=[]), db=db, model_config=config)
        events = []
        async for event in runtime.run_stream(user_text='你好', conversation_id=None, usage_meta=meta):
            events.append(event['type'])
            if len(events) == 1 and remove:
                assert client.delete(f'/ai/configs/{cid}').status_code == 204
                assert add(client, '替换配置')[0] == cid
        assert 'run_completed' in events
        usage = db.query(AIUsageLog).one()
        assert usage.config_id == (None if remove else cid)
        assert usage.total_tokens > 0 and usage.model == 'm'


def test_disable_then_remove_while_retaining_chat_and_usage(client, vault):
    cid, _ = add(client)
    other, _ = add(client, '备用')
    endpoint = f'/ai/configs/{cid}'
    client.post(endpoint + '/enable')
    assert client.post(endpoint + '/disable').status_code == 200
    assert not any(c['enabled'] for c in client.get('/ai/configs').json())
    assert len(vault) == 2
    client.post(f'/ai/configs/{other}/enable')
    assert client.post(endpoint + '/disable').json()['ok']
    assert client.get('/ai/configs').json()[1]['enabled']
    with client.app.state.session_factory() as db:
        db.add(AIConversation(title='现有对话'))
        db.add(AIUsageLog(config_id=cid, provider='openai_compat', model='m', total_tokens=20))
        db.commit()
        other_ref = db.get(AIConfig, other).api_key_ref
    assert client.delete(endpoint).status_code == 204
    assert list(vault) == [other_ref]
    remaining = client.get('/ai/configs').json()
    assert len(remaining) == 1 and remaining[0]['enabled']
    assert client.delete(endpoint).status_code == 404
    assert client.post(endpoint + '/disable').status_code == 404
    assert client.delete(f'/ai/configs/{other}').status_code == 204
    assert client.get('/ai/configs').json() == [] and not vault
    with client.app.state.session_factory() as db:
        assert db.query(AIConversation).one().title == '现有对话'
        usage = db.query(AIUsageLog).one()
        assert usage.config_id is None and (usage.total_tokens, usage.model) == (20, 'm')


def test_ocr_preserves_config_until_new_key_or_explicit_removal(client, vault):
    data = {'base_url': 'https://one.example/v1', 'model': 'reader'}
    url = '/api/settings/ocr'
    assert client.put(url, json={**data, 'api_key': 'first-sample'}).json()['has_api_key']
    assert client.put(url, json={**data, 'base_url': data['base_url'] + '/'}).status_code == 200
    saved = client.get(url).json()
    changed = {**data, 'base_url': 'https://two.example/v1'}
    assert client.put(url, json=changed).status_code == 400
    assert client.get(url).json() == saved
    assert list(vault.values()) == ['first-sample']
    assert client.put(url, json={**changed, 'api_key': 'next-sample'}).json()['has_api_key']
    assert list(vault.values()) == ['next-sample']
    assert client.put(url, json={**changed, 'api_key': ''}).json() == {**changed, 'has_api_key': False}
    assert not vault


def test_legacy_ocr_is_readable_only_for_an_existing_config(client, vault):
    vault[ocr.KEY_REF] = 'old-sample'
    data = {'base_url': 'https://one.example/v1', 'model': 'reader'}
    url = '/api/settings/ocr'
    assert not client.get(url).json()['has_api_key']
    assert not client.put(url, json=data).json()['has_api_key']
    assert vault[ocr.KEY_REF] == 'old-sample'
    with client.app.state.session_factory() as db:
        settingsvc.set_setting(db, ocr.CONFIG_KEY, json.dumps(data))
        assert ocr.load_ocr_config(db)['api_key'] == 'old-sample'
    assert client.get(url).json()['has_api_key']
    assert client.put(url, json={**data, 'model': 'reader2'}).json()['has_api_key']
    with client.app.state.session_factory() as db:
        assert ocr.load_ocr_config(db)['model'] == 'reader2'
    assert client.put(url, json={**data, 'api_key': 'changed'}).json()['has_api_key']
    assert list(vault.values()) == ['changed']
    generic = client.get('/api/settings').json()
    assert ocr.CONFIG_KEY not in generic
    assert client.put('/api/settings', json={'settings': {ocr.CONFIG_KEY: '{}'}}).status_code == 400
    assert client.get(url).json()['has_api_key']
