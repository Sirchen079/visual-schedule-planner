import pytest
from fastapi.testclient import TestClient

from zhishi.server.app import create_app


@pytest.fixture
def app(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        items = [
            dict(item_key="a", source_excerpt="原文" * 3800 + "École 30%_a1", uncertainty="几号收件？",
                 proposal=dict(kind="task", data=dict(title="收件", tag_names=["Démo", "项目"], notes="目录"))),
            dict(item_key="b", source_excerpt="课程通知", proposal=dict(kind="event", data=dict(
                title="读书会", date="2029-01-05", location="学院东门"))),
            dict(item_key="c", source_excerpt="小票通知", proposal=dict(kind="ledger", data=dict(
                amount="28.50", direction="expense", day="2028-12-06", payee="学院小卖部"))),
            dict(item_key="d", source_excerpt="收件通知", proposal=dict(kind="task", data=dict(title="取件"))),
        ]
        rows = client.post("/api/inbox", json={"capture_key": "chat", "items": items}).json()
        for row, action in zip(rows[1:3], ("apply", "reject"), strict=True):
            r = client.post(f"/api/inbox/{row['id']}/{action}", json={"version": 1})
            assert r.status_code == 200
        yield client


def test_filter_across_tabs_count_after_search_and_page(app):
    def find(**kwargs):
        response = app.post("/api/inbox/search", json=kwargs)
        assert response.status_code == 200, response.text
        return response.json()

    first = find(status=None, query="通知", limit=2)
    assert first["total"] == 3
    assert first["counts"] == dict(pending=1, applied=1, rejected=1)
    assert [item["item_key"] for item in first["items"]] == ["d", "c"]
    assert find(status=None, query="通知", limit=2, offset=2)["items"][0]["item_key"] == "b"
    assert find(query="学院")["total"] == 0
    assert find(query="学院", status="applied")["items"][0]["target_day"] == "2029-01-05"
    assert find(query="学院", status="rejected")["items"][0]["target_state"] is None
    assert find(status=None, kind="task")["total"] == 2
    assert find(uncertain_only=True)["items"][0]["item_key"] == "a"
    assert find(status=None, uncertain_only=True, kind="ledger")["total"] == 0
    assert find(status=None, query="title")["total"] == 0
    assert find(status=None, query='mo","项目')["total"] == 0
    assert find(status=None, query="a%1")["total"] == 0
    assert app.get("/api/inbox").json()["total"] == 2
    assert app.post("/api/inbox/search", json={"status": "unknown"}).status_code == 422


def test_quick_search_uses_the_same_fields_and_only_returns_an_excerpt(app):
    for query, field, status in [
        (" éCOLE 30%_A1 ", "原文", "待确认"),
        ("几号", "疑问", "待确认"), ("目录", "备注", "待确认"), ("DÉmo", "标签", "待确认"),
        ("小卖部", "商户", "已忽略"), ("东门", "地点", "已落实"), ("28.50", "标题", "已忽略"),
        ("2029-01-05", "日期", "已落实"),
    ]:
        result, = app.post("/api/search", json={"query": query, "scope": "inbox"}).json()
        page = app.post("/api/inbox/search", json={"query": query, "status": None}).json()
        assert result["total"] == page["total"] == 1, query
        hit = result["items"][0]
        assert hit["id"] == page["items"][0]["id"] and hit["field"] == field
        assert status in hit["detail"] and len(hit["excerpt"]) < 90
        assert "source_excerpt" not in hit


def test_targets_return_to_original_item_even_after_edits(app):
    rows = {item["item_key"]: item for item in app.post("/api/inbox/search", json={"status": None}).json()["items"]}
    task = app.post(f"/api/inbox/{rows['d']['id']}/apply", json={"version": 1}).json()
    task_url = f"/api/tasks/{task['target_id']}"
    assert app.patch(task_url, json={"title": "到柜台取件"}).status_code == 200
    assert app.get(task_url).json()["inbox_id"] == task["id"]
    event = rows["b"]
    url = f"/api/schedule/events/{event['target_id']}"
    assert app.get(url).json()["inbox_id"] == event["id"]
    assert app.patch(url, json={"date": "2030-01-05"}).json()["inbox_id"] == event["id"]
    assert app.get(f"/api/inbox/{event['id']}").json()["target_day"] == "2030-01-05"
    bill = rows["c"]
    app.put(f"/api/inbox/{bill['id']}", json={"version": bill["version"], "proposal": bill["proposal"]})
    paid = app.post(f"/api/inbox/{bill['id']}/apply", json={"version": bill["version"] + 1}).json()
    page = app.post("/api/ledger/report", json={"query": "小卖部"}).json()
    assert page["inbox_ids"] == {str(paid["target_id"]): bill["id"]}
    updated = app.put(f"/api/ledger/{paid['target_id']}", json={
        **bill["proposal"]["data"], "source_excerpt": "", "version": page["entries"]["items"][0]["version"],
    })
    assert updated.status_code == 200 and not updated.json()["source_excerpt"]
    assert app.post("/api/ledger/report", json={"query": "小卖部"}).json()["inbox_ids"] == page["inbox_ids"]
    assert not app.post("/api/ledger/report", json={"query": "无结果"}).json()["inbox_ids"]


def test_upgrade_detaches_missing_targets_before_ids_are_reused(tmp_path):
    app = create_app(data_dir=tmp_path)
    with TestClient(app) as client:
        row, = client.post("/api/inbox", json={"capture_key": "text", "items": [
            {"item_key": "1", "source_excerpt": "签到表", "proposal": {"kind": "task",
             "data": {"title": "提交名单"}}}]}).json()
        receipt = client.post(f"/api/inbox/{row['id']}/apply", json={"version": 1}).json()
        with app.state.engine.begin() as con:
            con.exec_driver_sql("DELETE FROM tasks WHERE id = ?", (receipt["target_id"],))
    with TestClient(create_app(data_dir=tmp_path)) as client:
        new = client.post("/api/tasks", json={"title": "其他待办"}).json()
        assert receipt["target_id"] == new["id"]
        old = client.get(f"/api/inbox/{row['id']}").json()
        assert old["target_state"] == "missing" and old["source_excerpt"] == "签到表"
        assert not client.get(f"/api/tasks/{new['id']}").json().get("inbox_id")
