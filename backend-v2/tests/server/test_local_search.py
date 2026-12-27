"""本机搜索只返回匹配的记录摘要，不读取正文之外的聊天数据或手写草稿。"""

from datetime import date, datetime, time, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from zhishi.domain import local_search
from zhishi.domain.models import (
    AIConversation,
    AIMessage,
    Event,
    JournalEntry,
    LibraryFile,
    ResearchProject,
    Subtask,
    Tag,
    Task,
    TaskScheduleEntry,
)
from zhishi.infra.local_clock import local_now
from zhishi.server.app import create_app


@pytest.fixture
def app(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        yield client


def search(client, query, scope="all", **extra):
    result = client.post("/api/search", json={"query": query, "scope": scope, **extra})
    assert result.status_code == 200, result.text
    return {g["kind"]: g for g in result.json()}


def test_search_all_dates_mood_literal_symbols_and_pages(app):
    first = date(2025, 6, 1)
    with app.app.state.session_factory() as db:
        for i in range(91):
            content = "每周回顾"
            if i == 1:
                content = "前文不相关。" * 70 + "开题答辩 30%_A1" + "末段。" * 75
            if i == 0:
                content = "开题答辩 30aaBA1，École 的来信"
            db.add(
                JournalEntry(
                    date=first + timedelta(days=i),
                    content=content,
                    mood="happy" if i % 2 else "calm",
                )
            )
        db.commit()
    group = search(app, "开题答辩", "journal", limit=1)["journal"]
    assert group["total"] == 2 and len(group["items"]) == 1
    hit = group["items"][0]
    assert hit["day"] == "2025-06-02" and hit["detail"] == "愉快"
    assert "开题答辩" in hit["excerpt"] and len(hit["excerpt"]) < 90
    second = search(app, "开题答辩", "journal", limit=1, offset=1)["journal"]
    assert second["items"][0]["day"] == "2025-06-01"
    assert search(app, "  30%_a1  ", "journal")["journal"]["total"] == 1
    assert search(app, "éCOLE", "journal")["journal"]["total"] == 1
    assert search(app, "平静", "journal")["journal"]["total"] == 46
    assert search(app, "2025-06", "journal")["journal"]["total"] == 30
    assert search(app, " ", "journal")["journal"]["total"] == 0


def test_only_matching_sources_and_one_result_per_task(app):
    now = datetime.combine(date(2032, 1, 14), time(11, 35))
    with app.app.state.session_factory() as db:
        t = Task(
            title="导师汇报",
            due_date=now,
            notes="内部备注",
            subtasks=[Subtask(title="开题答辩前打印"), Subtask(title="开题答辩服装")],
            tags=[Tag(name="汇报附件"), Tag(name="开题答辩")],
        )
        db.add_all(
            [
                t,
                Task(title="开题答辩", status="done"),
                Task(title="开题答辩回收站", deleted_at=now),
                Task(title="其他工作", notes="说明里的开题答辩"),
                LibraryFile(
                    original_name="开题答辩资料.pdf",
                    storage_path="local/secret",
                    extracted_text="本轮不读文件",
                ),
                LibraryFile(original_name="开题答辩旧稿.pdf", storage_path="trash", deleted_at=now),
                ResearchProject(title="开题答辩研究", spec_json="{}", original_payload="{}"),
                AIConversation(title="聊一聊开题答辩"),
                AIConversation(title="未命中"),
                Event(title="碰面", date=date(2031, 1, 20), location="开题答辩厅"),
                JournalEntry(date=date(2024, 2, 29), content="开题答辩笔记"),
            ]
        )
        db.flush()
        db.add(TaskScheduleEntry(task_id=t.id, date=now.date(), note="先联系打印店"))
        db.add(AIMessage(role="user", conversation_id=2, display_json='{"text":"开题答辩"}'))
        db.commit()
    groups = search(app, "开题答辩")
    assert {k: g["total"] for k, g in groups.items()} == {
        "task": 3,
        "event": 1,
        "file": 1,
        "journal": 1,
        "project": 1,
        "chat": 1,
        "habit": 0,
        "goal": 0,
        "ledger": 0,
        "bill": 0,
        "report": 0,
        "inbox": 0,
    }
    tasks = groups["task"]["items"]
    assert tasks[-1]["detail"] == "已完成"
    found = next(item for item in tasks if item["title"] == "导师汇报")
    assert found["day"] == "2032-01-14" and found["clock"] == "11:35"
    assert found["field"] == "子任务" and "开题答辩" in found["excerpt"]
    assert groups["event"]["items"][0]["field"] == "地点"
    assert "secret" not in str(groups) and "内部备注" not in str(groups)
    assert search(app, "汇报附件", "task")["task"]["items"][0]["field"] == "标签"
    assert search(app, "打印店", "task")["task"]["items"][0]["field"] == "排期备注"
    assert search(app, "本轮不读文件", "file")["file"]["total"] == 0


def test_journal_drafts_stay_separate_and_never_in_global_results(app):
    day = "2025-03-16"
    app.put("/api/journal/" + day, json={"content": "已保存的清单"})
    app.put(
        "/api/journal/drafts/" + day,
        json={
            "content": "我的手稿",
            "mood": "happy",
            "base_updated_at": None,
        },
    )
    assert all(g["total"] == 0 for g in search(app, "手稿").values())
    assert search(app, "清单", "journal")["journal"]["total"] == 1
    assert app.get("/api/journal/drafts").json()[0]["content"] == "我的手稿"


def test_recurring_event_opens_nearest_future_occurrence_once(app):
    today = local_now().date()
    with app.app.state.session_factory() as db:
        db.add_all(
            [
                Event(
                    title="例会",
                    date=today - timedelta(days=35),
                    start_time="13:30",
                    recur_rrule="FREQ=WEEKLY;INTERVAL=2;COUNT=8",
                ),
                Event(
                    title="例会结束",
                    date=today - timedelta(days=35),
                    recur_rrule="FREQ=WEEKLY;COUNT=3",
                ),
                Event(title="例会今天", date=today - timedelta(days=14), recur_rrule="FREQ=WEEKLY"),
            ]
        )
        db.commit()
    group = search(app, "例会", "event")["event"]
    assert group["total"] == 3
    hits = {item["title"]: item for item in group["items"]}
    assert hits["例会"]["day"] == str(today + timedelta(days=7))
    assert hits["例会"]["clock"] == "13:30"
    assert hits["例会今天"]["day"] == str(today)
    assert hits["例会结束"]["day"] == str(today - timedelta(days=35))


def test_limits_apply_independently_and_titles_win(app):
    with app.app.state.session_factory() as db:
        db.add_all([Task(title="质量反馈"), Task(title="反馈"), Task(title="整理", notes="反馈")])
        db.add_all([Event(title="反馈", date=local_now().date()), AIConversation(title="反馈")])
        db.commit()
    groups = search(app, "反馈", limit=1)
    assert groups["task"]["total"] == 3 and len(groups["task"]["items"]) == 1
    assert groups["task"]["items"][0]["title"] == "反馈"
    assert groups["chat"]["total"] == groups["event"]["total"] == 1
    assert set(search(app, "反馈", "task")) == {"task"}
    assert app.post("/api/search", json={"query": "反馈", "scope": "settings"}).status_code == 422


def test_index_results_load_steps_and_tags_in_batches_and_omit_long_columns(db):
    for number in range(35):
        db.add(Task(title=f"任务 {number}", subtasks=[Subtask(title="文字定位")]))
    db.add(AIConversation(title="文字定位", meta_json='{"hidden": true}'))
    db.add(LibraryFile(original_name="文字定位", storage_path="a", extracted_text="长文" * 10000))
    db.commit()
    selects = []

    def count(_conn, _cursor, sql, *_args):
        if sql.startswith("SELECT"):
            selects.append(sql)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        for limit in (1, 30):
            selects.clear()
            query = local_search.SearchRequest(query="文字定位", scope="task", limit=limit)
            (group,) = local_search.search(db, query)
            assert group.total == 35 and len(group.items) == limit
            assert group.items[-1].field == "子任务"
            assert len(selects) == 4
        selects.clear()
        results = local_search.search(db, local_search.SearchRequest(query="文字定位"))
        assert {group.kind for group in results if group.total} == {"file", "task", "chat"}
        statements = " ".join(selects)
        assert "extracted_text" not in statements and "meta_json" not in statements
    finally:
        event.remove(engine, "before_cursor_execute", count)


def test_search_habits_goals_and_archived_key_results_once_per_goal(app):
    def post(path, **args):
        r = app.post("/api/" + path, json=args)
        r.raise_for_status()
        return r.json()["id"]

    h = post("habits", name="习惯一", notes="听 ÉCOLE%_ 课程", target_count=3, period="weekly")
    deleted = post("habits", name="École%_")
    first = post("goals", title="学期成果", notes="École%_")
    old = post("goals", title="上学期")
    gone = post("goals", title="已删除的 ÉCOLE%_")
    for _ in range(2):
        post(f"goals/{old}/key-results", title="École%_ 的作业")
    post(f"goals/{first}/key-results", title="听力", kind="habit_checkins", habit_id=h)
    app.patch(f"/api/goals/{old}", json={"status": "archived"}).raise_for_status()
    app.delete(f"/api/habits/{deleted}").raise_for_status()
    app.delete(f"/api/goals/{gone}").raise_for_status()
    groups = search(app, "école%_")
    assert groups["habit"]["total"] == 1
    found = groups["habit"]["items"][0]
    assert found["id"] == h and found["field"] == "备注" and "每周 3 次" in found["detail"]
    goals = groups["goal"]
    assert goals["total"] == 2 and [g["id"] for g in goals["items"]] == [first, old]
    assert goals["items"][-1]["detail"] == "已归档"
    assert goals["items"][-1]["field"] == "关键结果"
    assert search(app, "习惯一", "goal")["goal"]["items"][0]["field"] == "关联"


def test_ledger_search_matches_report_and_omits_evidence(app):
    ids = []
    for currency, amount in (("JPY", "28"), ("USD", "28.50"), ("CNY", "28.00"), ("CNY", "280")):
        response = app.post(
            "/api/ledger",
            json={
                "day": "2025-06-07",
                "direction": "expense",
                "amount": amount,
                "currency": currency,
                "payee": "ÉCOLE",
                "notes": "打印费 100%_a",
                "account": "校园卡",
                "category": "资料",
            },
        )
        response.raise_for_status()
        ids.append(response.json()["id"])
    app.delete(f"/api/ledger/{ids[3]}?version=1").raise_for_status()
    for term, expected in (
        ("école", 3),
        ("打印费", 3),
        ("100%_a", 3),
        ("校园卡", 3),
        ("28", 2),
        ("28.5", 1),
        ("280", 0),
        (f"#{ids[1]}", 1),
    ):
        group = search(app, term, "ledger")["ledger"]
        report = app.post("/api/ledger/report", json={"query": term}).json()["entries"]
        assert group["total"] == report["total"] == expected
        assert [i["id"] for i in group["items"]] == [i["id"] for i in report["items"]]
    one = search(app, "28.50", "ledger")["ledger"]["items"][0]
    assert one["detail"] == "−28.50 USD" and one["day"] == "2025-06-07"
    assert "打印费" not in str(one) and "校园卡" not in str(one)
    assert "打印费" in search(app, "100%_", "ledger")["ledger"]["items"][0]["excerpt"]


def test_bill_hits_use_pending_due_and_do_not_repeat_the_history(app):
    created = app.post(
        "/api/bills",
        json={
            "title": "设备续订",
            "first_due": "2026-12-31",
            "request_key": "单次请求标识",
            "payee": "École",
            "notes": "课题组打印",
            "account": "转账",
            "cycle": "monthly",
        },
    )
    created.raise_for_status()
    row = created.json()
    p = row["pending"]
    app.post(
        f"/api/bills/occurrences/{p['id']}/skip",
        json={"version": p["version"], "reason": "单次备注"},
    ).raise_for_status()
    for term, field in (("设备", "标题"), ("école", "收款方"), ("打印", "备注"), ("转账", "账户")):
        group = search(app, term, "bill")["bill"]
        assert group["total"] == 1
        result = group["items"][0]
        assert result["id"] == row["id"] and result["field"] == field
        assert result["day"] == "2027-01-31" and result["detail"] == "待付"
    assert search(app, "单次", "bill")["bill"]["total"] == 0
