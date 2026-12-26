from datetime import date, datetime
from icalendar import Calendar
from zhishi.domain import ical
from zhishi.domain.models import Event
from zhishi.domain.schedule import service as ss
from zhishi.domain.schedule.schemas import ScheduleEntryUpdate
from zhishi.domain.tasks import service as tasks
from zhishi.domain.tasks.schemas import TaskCreate


def test_export_and_roundtrip(db):
    ss.create_event(db, title="高数", date=date(2026, 9, 7), start_time="08:00", end_time="09:40",
                    recur_rrule="FREQ=WEEKLY;INTERVAL=2;BYDAY=MO", notes="带课本\n第二章", location="教室 205")
    ics_text = ical.export_ics(db)
    cal = Calendar.from_ical(ics_text)
    events = [c for c in cal.walk("VEVENT")]
    assert len(events) == 1
    assert events[0]["SUMMARY"] == "高数"

    count = ical.import_ics(db, ics_text)
    assert count == 1  # 再导入一次生成一条新日程
    copy = db.query(Event).order_by(Event.id.desc()).first()
    assert (copy.date, copy.start_time, copy.end_time) == (date(2026, 9, 7), "08:00", "09:40")
    assert (copy.notes, copy.location) == ("带课本\n第二章", "教室 205")
    assert len(ss.expand_events_between(db, date(2026, 9, 21), date(2026, 9, 21))) == 2


def test_export_mobile_calendar_fields_and_stable_identity(db):
    timed = ss.create_event(db, title="只有开始时间", date=date(2026, 9, 7), start_time="08:30",
                            notes="第一行\n中文，分号;反斜杠\\", location="会议室",
                            recur_rrule="FREQ=WEEKLY;COUNT=4")
    ss.create_event(db, title="全天", date=date(2026, 9, 8))
    first = Calendar.from_ical(ical.export_ics(db)).walk('VEVENT')
    assert first[0].decoded('DTSTART') == datetime(2026, 9, 7, 8, 30)
    assert 'DTEND' not in first[0]
    assert str(first[0]['DESCRIPTION']) == timed.notes
    assert first[0]['RRULE']['COUNT'] == [4]
    assert first[1].decoded('DTSTART') == date(2026, 9, 8)
    assert first[1].decoded('DTEND') == date(2026, 9, 9)
    assert first[1]['DTSTART'].params['VALUE'] == 'DATE'
    assert first[0]['UID'] != first[1]['UID']
    assert all(e.decoded('DTSTAMP').tzinfo is not None for e in first)
    timed.title = '修改名称'; db.commit()
    second = Calendar.from_ical(ical.export_ics(db)).walk('VEVENT')
    assert [e['UID'] for e in first] == [e['UID'] for e in second]


def test_optional_task_export_keeps_ids_and_omits_private_notes(db):
    day = date(2026, 12, 28)
    ss.create_event(db, title='会议', date=day)
    task = tasks.create_task(db, TaskCreate(
        title='准备汇报', due_date=datetime(2026, 12, 29), due_time='18:00',
        notes='不应出现在导出中', remind_offsets=[30],
    ))
    entry = ss.assign_task_to_day(db, task.id, day, start_time='14:00', end_time='15:30', note='排期备注')
    ss.assign_task_to_day(db, task.id, date(2026, 12, 29))
    assert len(Calendar.from_ical(ical.export_ics(db)).walk('VEVENT')) == 1

    content = ical.export_ics(db, events=False, schedules=True, deadlines=True)
    rows = Calendar.from_ical(content).walk('VEVENT')
    assert len(rows) == 3 and len(set(str(e['UID']) for e in rows)) == 3
    assert '会议' not in content and '不应出现在导出中' not in content and '排期备注' not in content
    assert 'VALARM' not in content
    slot, undated, due = rows
    assert slot.decoded('DTSTART') == datetime(2026, 12, 28, 14)
    assert slot.decoded('DTEND') == datetime(2026, 12, 28, 15, 30)
    assert undated.decoded('DTSTART') == date(2026, 12, 29)
    assert undated.decoded('DTEND') == date(2026, 12, 30)
    assert undated['TRANSP'] == 'TRANSPARENT'
    assert due.decoded('DTSTART') == datetime(2026, 12, 29, 18)
    assert str(due['SUMMARY']) == '截止 · 准备汇报'
    assert 'DTEND' not in due and due['TRANSP'] == 'TRANSPARENT'
    ss.update_entry(db, entry.id, ScheduleEntryUpdate(start_time='14:30'))
    exported = Calendar.from_ical(ical.export_ics(db, schedules=True)).walk('VEVENT')
    assert exported[1]['UID'] == slot['UID']
    assert exported[1].decoded('DTSTART') == datetime(2026, 12, 28, 14, 30)


def test_ics_omits_completed_and_deleted_tasks(db):
    for status in ('done', 'todo', 'doing'):
        task = tasks.create_task(db, TaskCreate(title=status, due_date=datetime(2027, 1, 1), status=status))
        ss.assign_task_to_day(db, task.id, date(2026, 12, 31), end_time='16:00')
        if status == 'todo':
            tasks.soft_delete_task(db, task.id)
    events = Calendar.from_ical(ical.export_ics(db, schedules=True, deadlines=True)).walk('VEVENT')
    assert len(events) == 2 and all('doing' in row['SUMMARY'] for row in events)
    assert events[0].decoded('DTSTART') == datetime(2026, 12, 31, 16)
    assert events[1].decoded('DTSTART') == date(2027, 1, 1)
