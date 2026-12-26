from datetime import date

from fastapi.testclient import TestClient

from zhishi.agent.tools.atomic_read import list_journal_entries
from zhishi.agent.tools.atomic_write import write_journal
from zhishi.server.app import create_app


DAY = '2026-09-12'
ENTRY = f'/api/journal/{DAY}'
DRAFTS = '/api/journal/drafts'
DRAFT = f'{DRAFTS}/{DAY}'
TEXT = {'content': '私密手稿\n第二行', 'mood': 'happy', 'base_updated_at': None}


def test_drafts_survive_restart_and_are_not_formal_entries(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        assert client.put(DRAFT, json=TEXT).status_code == 204
        assert client.put(f'{DRAFTS}/2026-09-11', json={**TEXT, 'content': '前一天'}).status_code == 204
    with TestClient(create_app(data_dir=tmp_path)) as client:
        items = client.get(DRAFTS).json()
        assert items[0] == {**TEXT, 'date': DAY}
        assert items[1]['content'] == '前一天'
        assert client.get(ENTRY).json() is None
        assert client.get('/api/journal').json() == []
        with client.app.state.session_factory() as db:
            assert '私密手稿' not in list_journal_entries(db)
        saved = client.put(ENTRY, json={'content': TEXT['content'], 'mood': TEXT['mood'],
                                        'expected_updated_at': None}).json()
        assert saved['content'] == TEXT['content']
        assert client.get(DRAFTS).json() == items[1:]
        assert client.delete(f'{DRAFTS}/2026-09-11').status_code == 204
        assert client.get(DRAFTS).json() == []
        assert client.get(ENTRY).json() == saved


def test_changes_since_open_require_new_review_and_preserve_draft(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        first = client.put(ENTRY, json={'content': '原文'}).json()
        ts = first['updated_at']
        draft = {**TEXT, 'base_updated_at': ts}
        assert client.put(DRAFT, json=draft).status_code == 204
        with client.app.state.session_factory() as db:
            write_journal(db, content='稍后修改的版本', day=DAY)
        latest = client.get(ENTRY).json()
        assert latest['content'] == '稍后修改的版本'
        assert client.get(DRAFTS).json() == [{**draft, 'date': DAY}]
        payload = {'content': TEXT['content'], 'mood': TEXT['mood']}
        for expected in (None, ts):
            assert client.put(ENTRY, json={**payload, 'expected_updated_at': expected}).status_code == 409
        assert client.delete(ENTRY, params={'expected_updated_at': ts}).status_code == 409
        assert client.get(ENTRY).json() == latest
        assert client.put(ENTRY, json={**payload, 'expected_updated_at': latest['updated_at']}).status_code == 200
        assert client.get(DRAFTS).json() == []
        updated = client.get(ENTRY).json()
        assert client.delete(ENTRY, params={'expected_updated_at': updated['updated_at']}).status_code == 204
        assert client.get(ENTRY).json() is None


def test_interleaved_newer_draft_survives_save(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        client.put(DRAFT, json=TEXT)
        client.put(ENTRY, json={'content': '入库前的旧副本', 'expected_updated_at': None})
        assert client.get(DRAFTS).json()[0]['content'] == TEXT['content']
        with client.app.state.session_factory() as db:
            from zhishi.domain.journal.service import get_entry
            assert get_entry(db, date.fromisoformat(DAY)).content == '入库前的旧副本'
