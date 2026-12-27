from datetime import datetime
from io import BytesIO

import pytest
from fastapi import UploadFile
from sqlalchemy import event

from zhishi.domain import notifications
from zhishi.domain.inbox import service as inbox
from zhishi.domain.inbox.schemas import CaptureBatch, Revision
from zhishi.domain.library import service as library
from zhishi.domain.schedule import service as calendar
from zhishi.domain.schedule.schemas import EventUpdate
from zhishi.domain.tasks import service as tasks
from zhishi.domain.tasks.schemas import TaskCreate


def pair(db):
    rows = inbox.capture(db, CaptureBatch(capture_key="手头材料", items=[
        dict(item_key="m", source_excerpt="通知原文", proposal=dict(kind="event", data=dict(
            title="面试", date="2026-12-24", start_time="11:00", end_time="12:00", remind_offsets=[5]))),
        dict(item_key="t", source_excerpt="备注原文", proposal=dict(kind="task", data=dict(
            title="报销", due_date="2026-12-24", due_time="11:00", remind_offsets=[5]))),
    ]))
    return [inbox.apply_item(db, row.id, row.version) for row in rows]


@pytest.mark.parametrize("settings", [{"remind_offsets": [30]}, {"recur_rule": "weekly"},
                                      {"recur_rrule": "FREQ=DAILY;COUNT=3"}])
def test_unscheduled_reminder_and_repetition_remain_editable_drafts(db, settings):
    draft, = inbox.capture(db, CaptureBatch(capture_key="1", items=[dict(
        item_key="m", source_excerpt="交稿", proposal=dict(kind="task", data=dict(title="交稿", **settings)))]))
    with pytest.raises(inbox.InboxConflict, match="截止日期"):
        inbox.apply_item(db, draft.id, 1)
    assert not tasks.list_tasks(db) and inbox.list_items(db).total == 1
    assert inbox.list_items(db, uncertain_only=True).total == 1
    draft.proposal.data.due_date = datetime(2026, 12, 24, 11)
    fixed = inbox.revise(db, draft.id, Revision(version=1, proposal=draft.proposal))
    assert inbox.list_items(db, uncertain_only=True).total == 0
    assert inbox.apply_item(db, draft.id, fixed.version).target_state == "active"


def test_series_links_resolve_to_an_occurrence_even_after_a_weekday_change(db):
    ev, _ = pair(db)
    notifications.record_due_reminders(db, datetime(2026, 12, 24, 10, 55))
    rule = "FREQ=WEEKLY;BYDAY=MO;COUNT=2"
    series = calendar.update_event(db, ev.target_id, EventUpdate(recur_rrule=rule))
    assert str(inbox.to_read(db, inbox.get_item(db, ev.id)).target_day) == "2026-12-28"
    notice = next(row for row in notifications.list_notifications(db) if row.kind == "event_reminder")
    assert notice.target_path == f"/calendar?date=2026-12-28&event={ev.target_id}"
    assert str(calendar.occurrence_day(series.date, rule, datetime(2027, 1, 1).date())) == "2027-01-04"
    assert str(calendar.occurrence_day(series.date, rule, datetime(2027, 1, 10).date())) == "2026-12-28"


def test_resolve_live_targets_after_changes_purge_and_number_reuse(db):
    ev, task = pair(db)
    assert notifications.record_due_reminders(db, datetime(2026, 12, 24, 10, 55)) == 2
    calendar.update_event(db, ev.target_id, EventUpdate(date="2026-12-25", title="二面"))
    tasks.soft_delete_task(db, task.target_id)
    old_task, moved = inbox.list_items(db, "applied").items
    assert str(moved.target_day) == "2026-12-25" and moved.target_title == "二面"
    assert moved.proposal.data.title == "面试"
    assert old_task.target_state == "deleted" and old_task.target_title == "报销"
    tasks.restore_task(db, task.target_id)
    assert inbox.to_read(db, inbox.get_item(db, task.id)).target_state == "active"
    calendar.delete_event(db, ev.target_id)
    tasks.purge_task(db, task.target_id)
    assert calendar.create_event(db, title="其他日程", date="2026-12-24").id == ev.target_id
    assert tasks.create_task(db, TaskCreate(title="其他待办")).id == task.target_id
    assert all(n.target_path is None and n.task_id is None for n in notifications.list_notifications(db))
    for old in [ev, task]:
        replayed = inbox.apply_item(db, old.id, old.version - 1)
        assert replayed.source_excerpt == old.source_excerpt and replayed.status == "applied"
        assert replayed.target_id is replayed.target_day is replayed.target_title is None
        assert replayed.target_state == "missing"


def test_deleted_source_can_still_be_read_and_never_links_to_reused_id(db, tmp_path):
    root = tmp_path / "attachments"

    def upload(content):
        return library.save_upload(db, storage_root=root, upload=UploadFile(
            filename="École-下午.pdf", file=BytesIO(content)))

    source = upload(b"First")
    row, = inbox.capture(db, CaptureBatch(capture_key="chat", items=[dict(
        item_key="p1", source_file_id=source.id, source_excerpt="原文摘要",
        proposal=dict(kind="task", data=dict(title="办理手续")))]))
    assert row.source_state == "active"
    library.soft_delete(db, source.id)
    assert inbox.list_items(db, query="éCOLE").items[0].source_state == "deleted"
    library.restore(db, source.id)
    assert inbox.list_items(db).items[0].source_state == "active"
    library.purge(db, source.id, storage_root=root)
    assert upload(b"Second").id == source.id
    db.expire_all()
    missing = inbox.list_items(db).items[0]
    assert missing.source_state == "missing" and missing.source_file_id is None
    assert missing.source_excerpt == "原文摘要"
    assert inbox.apply_item(db, row.id, 1).source_state == "missing"


def test_page_cost_depends_on_kinds_not_number_of_targets(db):
    for i in range(30):
        row, = inbox.capture(db, CaptureBatch(capture_key=str(i), items=[
            dict(item_key="m", source_excerpt="核对单据", proposal=dict(
                kind="task", data=dict(title=f"报销 {i}")))]))
        inbox.apply_item(db, row.id, 1)

    statements = []

    def count(_conn, _cursor, sql, *_args):
        if sql.startswith("SELECT"):
            statements.append(sql)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        for limit in (1, 30):
            db.expunge_all()
            statements.clear()
            page = inbox.list_items(db, "applied", limit=limit)
            assert page.total == 30 and len(page.items) == limit
            assert page.items[-1].target_title == f"报销 {30 - limit}"
            assert len(statements) == 3
    finally:
        event.remove(engine, "before_cursor_execute", count)
