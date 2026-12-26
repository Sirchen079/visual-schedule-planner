"""日历编辑重复日程所用的只读预览，与日历的展开规则保持一致。"""
import pytest
from fastapi.testclient import TestClient

from zhishi.server.app import create_app

SCHEDULE = "/api/schedule"
PREVIEW = f"{SCHEDULE}/series-preview"
ANCHOR = "2026-12-28"


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        yield client


def test_preview_skips_off_weeks_and_the_original_series(client):
    meeting = {"title": "例会", "date": ANCHOR, "start_time": "13:00", "end_time": "14:00"}
    rule = "FREQ=WEEKLY;INTERVAL=2;COUNT=3"
    event = client.post(f"{SCHEDULE}/events", json={**meeting, "recur_rrule": rule}).json()
    client.post(f"{SCHEDULE}/events", json={**meeting, "date": "2027-01-04"})
    client.post(f"{SCHEDULE}/events", json={"title": "全天记录", "date": ANCHOR})
    client.post(f"{SCHEDULE}/tasks", json={
        "title": "核对材料", "date": "2027-01-11", "start_time": "13:45",
        "end_time": "14:15", "note": "私人备注",
    })
    client.post(f"{SCHEDULE}/events", json={**meeting, "date": "2027-01-25", "title": "面试"})
    params = {"anchor": ANCHOR, "start": ANCHOR, "rule": rule, "exclude_event_id": event["id"]}
    res = client.get(PREVIEW, params=params)
    assert res.status_code == 200
    assert res.json() == {
        "dates": [ANCHOR, "2027-01-11", "2027-01-25"],
        "busy": [
            {"title": "核对材料", "date": "2027-01-11", "start_time": "13:45", "end_time": "14:15"},
            {**meeting, "date": "2027-01-25", "title": "面试"},
        ],
    }
    later = client.get(PREVIEW, params={**params, "start": "2027-01-11"}).json()
    assert later["dates"] == ["2027-01-11", "2027-01-25"]
    assert client.get(f"{SCHEDULE}/events/{event['id']}").json() == event


@pytest.mark.parametrize("anchor, rule, expected", [
    ("2026-12-31", "FREQ=MONTHLY", ["2026-12-31", "2027-01-31", "2027-03-31"]),
    ("2028-02-29", "FREQ=YEARLY", ["2028-02-29"]),
    (ANCHOR, "FREQ=WEEKLY;BYDAY=MO,WE;COUNT=3", [ANCHOR, "2026-12-30", "2027-01-04"]),
])
def test_preview_dates_match_calendar(client, anchor, rule, expected):
    res = client.get(PREVIEW, params={"anchor": anchor, "start": anchor, "rule": rule})
    assert res.status_code == 200
    assert res.json() == {"dates": expected, "busy": []}


def test_preview_covers_only_thirteen_weeks(client):
    params = {"anchor": ANCHOR, "start": ANCHOR, "rule": "FREQ=DAILY"}
    res = client.get(PREVIEW, params=params)
    assert res.status_code == 200
    days = res.json()["dates"]
    assert len(days) == 91
    assert (days[0], days[-1]) == (ANCHOR, "2027-03-28")
    assert client.get(PREVIEW, params={**params, "rule": "FREQ=MINUTELY"}).status_code == 422
