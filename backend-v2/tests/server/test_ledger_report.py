from datetime import timedelta
from decimal import Decimal
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import event

from zhishi.domain.ledger import bills, service
from zhishi.domain.ledger.bill_schemas import BillCreate, BillPayment, BillSkip
from zhishi.domain.ledger.schemas import EntryCreate, LedgerFilter
from zhishi.infra.local_clock import local_now
from zhishi.server.app import create_app

TODAY = local_now().date()


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as conn:
        yield conn


def entry(**fields):
    return {
        "day": str(TODAY),
        "direction": "expense",
        "amount": "12.30",
        "category": "学习",
        **fields,
    }


def test_ledger_filters_and_export_cover_the_same_rows(client):
    records = [
        entry(day="2026-02-28", notes="30%_b", payee="=2+3", source_excerpt="=TEST()"),
        entry(day="2026-03-01", amount="3.50", notes="30%_b"),
        entry(amount="12", currency="JPY", notes="30%_b"),
        entry(direction="income", notes="30%_b", category="补贴", account="现金"),
        entry(notes="30Xab"),
    ]
    for item in records:
        assert client.post("/api/ledger", json=item).status_code == 201

    def report(**params):
        r = client.post("/api/ledger/report", json=params)
        assert r.status_code == 200, r.text
        return r.json()

    assert report(query="30%_b")["entries"]["total"] == 4
    assert report(query="12.30")["entries"]["total"] == 3
    assert report(query="12")["entries"]["items"][0]["currency"] == "JPY"
    assert report(query=".12")["entries"]["total"] == 0
    assert report(query="#2")["entries"]["items"][0]["amount"] == "3.50"
    assert report(direction="income", category="补贴")["currencies"][0]["income"] == "12.30"
    assert (
        report(
            start="2026-02-01", end="2026-02-28", query="30%_b", currency="CNY", direction="expense"
        )["entries"]["total"]
        == 1
    )
    assert (
        client.post(
            "/api/ledger/report", json={"start": "2026-01-01", "end": "2025-01-01"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/ledger/export", json={"start": "2026-01-01", "end": "2025-01-01"}
        ).status_code
        == 422
    )
    filters = {"direction": "expense", "query": "30%_b", "category": "学习"}
    data = report(**filters)
    assert set(data["accounts"]) == {"现金", "默认账户"}
    assert data["entries"]["total"] == 3
    cny, jpy = data["currencies"]
    assert cny["count"] == 2 and cny["expense"] == "15.80" and cny["net"] == "-15.80"
    assert cny["categories"][0]["amount"] == "15.80"
    assert jpy["count"] == 1 and jpy["expense"] == "12"

    exported = client.post("/api/ledger/export", json=filters)
    assert "spreadsheetml.sheet" in exported.headers["content-type"]
    sheet = load_workbook(BytesIO(exported.content)).active
    assert sheet.auto_filter.ref == "A1:K4"
    assert all(cell.data_type != "f" for row in sheet for cell in row)
    cells = {r[0].value: r for r in list(sheet.rows)[1:]}
    assert list(cells) == [row["id"] for row in data["entries"]["items"]]
    assert cells[1][7].value == "=2+3" and cells[1][10].value == "=TEST()"
    assert cells[1][3].value == 12.3 and cells[1][3].number_format == "#,##0.00"
    assert cells[3][3].value == 12 and cells[3][3].number_format == "#,##0"

    assert client.delete("/api/ledger/1?version=1").is_success
    assert report(**filters)["currencies"][0]["expense"] == "3.50"
    assert report(deleted=True)["currencies"] == []
    assert report(deleted=True)["entries"]["total"] == 1
    deleted = client.post("/api/ledger/export", json={"deleted": True})
    assert load_workbook(BytesIO(deleted.content)).active.title == "账本回收站"


def test_export_crosses_page_boundary_and_report_falls_back_after_last_removal(client):
    with client.app.state.session_factory() as db:
        for _ in range(51):
            service.create_entry(db, EntryCreate(**entry()))
        second = service.report(db, LedgerFilter(), offset=50)
        assert [row.id for row in second.entries.items] == [1]
        assert second.currencies[0].expense == "627.30"
    book = load_workbook(BytesIO(client.post("/api/ledger/export", json={}).content))
    assert book.active.max_row == 52
    assert [row[0] for row in list(book.active.values)[1:]] == list(range(51, 0, -1))
    assert client.delete("/api/ledger/1?version=1").is_success
    r = client.post("/api/ledger/report?offset=50", json={}).json()
    assert r["entries"]["offset"] == 0 and len(r["entries"]["items"]) == 50
    assert r["currencies"][0]["expense"] == "615.00"


def test_match_payment_strictly_by_date_currency_amount_account_and_unused_status(client):
    data = [
        entry(day=str(TODAY - timedelta(days=1))),
        entry(amount="12.31"),
        entry(currency="USD"),
        entry(account="现金"),
        entry(direction="income"),
        entry(notes="删除"),
        entry(notes="已关联"),
        *[entry(notes=f"候选{i}") for i in range(12)],
    ]
    for item in data:
        assert client.post("/api/ledger", json=item).status_code == 201
    assert client.delete("/api/ledger/6?version=1").is_success
    bill = client.post(
        "/api/bills",
        json={
            "title": "会员",
            "first_due": str(TODAY),
            "request_key": "a",
            "cycle": "weekly",
        },
    ).json()
    actual = {"day": str(TODAY), "amount": "12.3", "account": "默认账户"}
    pay = {**actual, "existing_entry_id": 7, "version": 1}
    base = "/api/bills/occurrences/"
    assert client.post(f"{base}{bill['pending']['id']}/pay", json=pay).is_success
    current = client.get(f"/api/bills/{bill['id']}").json()["pending"]
    path = f"{base}{current['id']}"
    matches = client.post(path + "/matches", json=actual).json()
    assert matches["total"] == 12
    assert [row["id"] for row in matches["items"]] == list(range(19, 9, -1))
    page = client.post(path + "/matches?offset=10", json=actual).json()
    assert [row["id"] for row in page["items"]] == [9, 8]
    assert client.post(path + "/pay", json=pay).status_code == 409
    response = client.post(path + "/pay", json={**pay, "existing_entry_id": 8})
    assert response.json()["ledger_entry"]["id"] == 8
    assert client.get("/api/ledger").json()["total"] == len(data) - 1


def test_first_bill_page_prioritizes_enabled_earliest_due_and_reads_in_two_queries(db):
    def create(name, ahead, enabled=True, cycle="once"):
        return bills.create(
            db,
            BillCreate(
                title=name,
                first_due=TODAY + timedelta(days=ahead),
                request_key=name,
                enabled=enabled,
                cycle=cycle,
            ),
        )

    early = create("过期", -1)
    paused = create("暂停", -5, False)
    finished = create("已处理", -3)
    bills.skip(db, finished.pending.id, BillSkip(version=1, reason="免租"))
    for i in range(23):
        create(f"定期 {i}", i)
    history = create("历史", -365, cycle="monthly")
    for _ in range(21):
        bills.pay(
            db,
            history.pending.id,
            BillPayment(
                day=TODAY,
                amount=Decimal("15.35"),
                account="默认账户",
                version=1,
            ),
        )
        history = bills.read(db, history.id)

    selects = []

    def count(_conn, _cursor, sql, *_args):
        if sql.startswith("SELECT"):
            selects.append(sql)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        page = bills.list_bills(db)
        assert (
            page.total == 27 and page.active_pending == 25 and page.overdue == page.due_today == 1
        )
        assert page.items[0].id == early.id and page.items[1].pending.due == TODAY
        assert len(selects) == 2
        last = bills.list_bills(db, offset=20)
        assert [item.id for item in last.items[-2:]] == [paused.id, finished.id]
        selects.clear()
        records = bills.history(db, history.id)
        assert len(records.items) == 20 and records.next_before == records.items[-1].id
        assert records.items[1].ledger_entry.amount == "15.35"
        assert len(selects) == 2
        previous = bills.history(db, history.id, before=records.next_before)
        assert len(previous.items) == 2 and previous.next_before is None
    finally:
        event.remove(engine, "before_cursor_execute", count)
