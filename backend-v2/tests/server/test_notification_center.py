from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from zhishi.domain import notifications
from zhishi.domain.models import AIConversation, AIRun, Event, NotificationLog
from zhishi.domain.schedule import service as calendar
from zhishi.domain.schedule.schemas import EventUpdate
from zhishi.domain.tasks import service as tasks
from zhishi.domain.tasks.schemas import TaskCreate
from zhishi.server.app import create_app

NOW = datetime(2026, 9, 15, 16)
PATH = "/api/notifications"


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        yield c


def test_unread_below_first_page_can_be_found_and_opened(client):
    with client.app.state.session_factory() as db:
        db.add_all(NotificationLog(title=f"已看过{i}", kind="followup", read_at=NOW,
                                   remind_at=NOW + timedelta(days=1)) for i in range(50))
        db.add(NotificationLog(title="核对通知", kind="research_watch", body="École 50%_ 资料",
                               target_path="/research?project=4", remind_at=NOW))
        db.commit()
    assert all(x["read_at"] for x in client.get(PATH).json())
    only, = client.get(PATH + "?unread_only=true").json()
    assert only["title"] == "核对通知"
    query = {"unread_only": True, "kind": "research_watch", "query": " école 50%_ "}
    page = client.post(PATH + "/search", json=query).json()
    assert page == {"items": [only], "total": 1, "offset": 0, "unread": 1}
    assert client.post(PATH + "/search", json={**query, "kind": "followup"}).json()["total"] == 0
    assert client.post(PATH + "/search", json={"query": "50%资料"}).json()["total"] == 0
    assert client.post(PATH + "/search", json={"limit": -1}).status_code == 422
    assert client.post(PATH + "/search", json={"offset": 100}).json()["offset"] == 40
    opened = client.post(f"{PATH}/{only['id']}/open").json()
    assert opened["read_at"] and opened["target_path"] == only["target_path"]
    assert client.post(f"{PATH}/{only['id']}/open").json() == opened
    assert client.post(PATH + "/search", json=query).json()["items"] == []
    assert client.get(PATH + "/unread").json() == {"count": 0}
    assert client.post(PATH + "/99999/open").status_code == 404


def test_unread_pages_and_desktop_digest_have_no_gaps_or_repeated_bursts(client):
    with client.app.state.session_factory() as db:
        db.add_all(NotificationLog(title=f"提醒 {i}", remind_at=NOW) for i in range(71))
        db.commit()
    digest = client.get(PATH + "/pending").json()
    assert digest["count"] == digest["through_id"] == digest["latest"]["id"] == 71
    assert client.get(PATH + "/pending?after_id=71").json() == {"count": 0, "through_id": 71, "latest": None}
    ids = []
    for start in range(0, 71, 20):
        page = client.post(PATH + "/search", json={"offset": start, "unread_only": True}).json()
        assert page["unread"] == 71 and page["total"] == 71
        ids.extend(item["id"] for item in page["items"])
    assert ids == list(range(71, 0, -1))
    with client.app.state.session_factory() as db:
        db.add(NotificationLog(title="旧日期补发", remind_at=NOW - timedelta(days=1)))
        db.commit()
    late = client.get(PATH + "/pending?after_id=71").json()
    assert late["latest"]["title"] == "旧日期补发"
    client.post(PATH + "/71/open")
    assert client.get(PATH + "/unread").json()["count"] == 71
    client.post(PATH + "/read-all")
    assert client.get(PATH + "/pending").json()["count"] == 0


def test_open_resolves_the_current_target_without_changing_the_reminder(client):
    with client.app.state.session_factory() as db:
        event = calendar.create_event(db, title="面试", date=NOW.date(), start_time="16:00", end_time="17:00",
                                      remind_offsets=[0])
        task = tasks.create_task(db, TaskCreate(title="复核", due_date=NOW, remind_offsets=[0]))
        assert notifications.record_due_reminders(db, NOW) == 2
    first = client.get(PATH).json()
    alert, reminder = first
    assert alert["target_path"].startswith("/calendar?date=2026-09-15&")
    assert reminder["target_path"] == f"/board?task={task.id}"
    with client.app.state.session_factory() as db:
        calendar.update_event(db, event.id, EventUpdate(date="2026-09-18", title="复试"))
        tasks.soft_delete_task(db, task.id)
    seen = client.post(f"{PATH}/{alert['id']}/open").json()
    assert seen["target_path"] == f"/calendar?date=2026-09-18&event={event.id}"
    assert (seen["title"], seen["body"]) == (alert["title"], alert["body"])
    assert client.post(f"{PATH}/{reminder['id']}/open").json()["target_path"] == f"/trash?task={task.id}"
    with client.app.state.session_factory() as db:
        tasks.restore_task(db, task.id)
        # Old databases can retain a stale path after a hard deletion.
        db.delete(db.get(Event, event.id))
        db.commit()
        assert calendar.create_event(db, title="其他日程", date=NOW.date()).id == event.id
    current = client.get(PATH).json()
    assert current[0]["target_path"] is None
    assert current[1]["target_path"] == reminder["target_path"]


def test_series_opens_original_occurrence_if_it_still_exists(client):
    with client.app.state.session_factory() as db:
        event = calendar.create_event(db, title="周例会", date=NOW.date() - timedelta(days=14),
                                      start_time="16:00", end_time="17:00", recur_rrule="FREQ=WEEKLY;COUNT=5",
                                      remind_offsets=[0])
        assert notifications.record_due_reminders(db, NOW) == 1
    assert "date=2026-09-15" in client.get(PATH).json()[0]["target_path"]
    with client.app.state.session_factory() as db:
        calendar.update_event(db, event.id, EventUpdate(date="2026-09-03"))
    assert "date=2026-09-03" in client.get(PATH).json()[0]["target_path"]


def test_deleted_conversation_notification_does_not_reopen_reused_id(client):
    with client.app.state.session_factory() as db:
        thread = AIConversation(title="旧对话")
        db.add(thread)
        db.flush()
        db.add(AIRun(conversation_id=thread.id, run_id="old-run", status="completed"))
        db.add(NotificationLog(title="回复完成", body="旧对话", kind="ai_run", remind_at=NOW,
                               target_path=f"/chat?conversation={thread.id}", dedupe_key="ai-run-old-run-completed"))
        db.commit()
    assert client.get(PATH).json()[0]["target_path"] == f"/chat?conversation={thread.id}"
    assert client.delete(f"/ai/conversations/{thread.id}").status_code == 204
    with client.app.state.session_factory() as db:
        db.add(AIConversation(title="其他对话"))
        db.commit()
        assert db.scalar(select(AIConversation.id)) == thread.id
    assert client.get(PATH).json()[0]["target_path"] is None
