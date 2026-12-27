"""本机记录检索。返回短摘要和定位信息，正文按原页面的读取流程加载。"""

import json
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import and_, case, func, literal, or_, select, tuple_
from sqlalchemy.orm import Session, load_only, selectinload

from zhishi.domain.conversation_history import latest_preview
from zhishi.domain.inbox.service import SEARCH_FIELDS
from zhishi.domain.inbox.service import matches as matches_inbox
from zhishi.domain.journal.collection import MOODS
from zhishi.domain.journal.collection import matches as matches_journal
from zhishi.domain.ledger.service import matches_entry, money
from zhishi.domain.models import (
    AIConversation,
    AIMessage,
    AIReport,
    AIUserInput,
    Bill,
    BillOccurrence,
    Event,
    Goal,
    Habit,
    InboxItem,
    JournalEntry,
    KeyResult,
    LedgerEntry,
    LibraryFile,
    ResearchProject,
    Subtask,
    Tag,
    Task,
    TaskScheduleEntry,
    task_tag,
)
from zhishi.domain.review import matches as matches_report
from zhishi.domain.schedule.service import occurrence_day
from zhishi.domain.tasks.deadlines import deadline_time
from zhishi.infra.local_clock import local_now
from zhishi.infra.search_text import contains_text, message_text, normalized

Kind = Literal[
    "task", "event", "journal", "file", "project", "chat", "habit", "goal", "ledger", "bill", "report", "inbox"
]
STATUS = {"todo": "待办", "doing": "进行中", "done": "已完成"}


class SearchRequest(BaseModel):
    query: str
    scope: Kind | Literal["all"] = "all"
    limit: int = Field(4, ge=1, le=100)
    offset: int = Field(0, ge=0)
    conversation_id: int | None = Field(None, gt=0)


class LocalSearchHit(BaseModel):
    id: int
    title: str
    field: str = "标题"
    excerpt: str = ""
    detail: str = ""
    day: date | None = None
    clock: str | None = None
    message_id: int | None = None


class SearchGroup(BaseModel):
    kind: Kind
    total: int
    items: list[LocalSearchHit]


def _snippet(text: str, query: str) -> str:
    pos = text.lower().find(query)
    left = max(0, pos - 10)
    right = max(0, pos) + min(len(query), 120) + 42
    return ("…" if left else "") + text[left:right].strip() + ("…" if right < len(text) else "")


def _chat_search(db: Session, request: SearchRequest, term: str) -> SearchGroup:
    """明确选择对话后才匹配消息。正文、问答、附件名按消息去重。"""
    group = SearchGroup(kind='chat', total=0, items=[])
    if not term:
        return group

    conv, msg = AIConversation, AIMessage
    body = func.json_extract(msg.display_json, '$.text')
    files = func.json_each(msg.display_json, '$.attachments').table_valued('value')
    names = select(1).select_from(files).where(
        contains_text(func.json_extract(files.c.value, '$.name'), term)
    ).correlate(msg).exists()
    q = AIUserInput
    card = func.question_text(q.questions_json, q.answer_json, q.status)
    questions = select(q.id, q.conversation_id, q.run_id, card.label('content')).where(contains_text(card, term))
    if request.conversation_id is not None:
        questions = questions.where(q.conversation_id == request.conversation_id)
    cards = questions.cte('cards')
    run_id = func.json_extract(msg.display_json, '$.run_id')
    has_card = tuple_(msg.conversation_id, run_id).in_(select(cards.c.conversation_id, cards.c.run_id))
    matches = select(
        msg.conversation_id.label('cid'), msg.id.label('mid'), msg.created_at.label('stamp'),
        literal(2).label('rank'),
    ).where(
        msg.role.in_(('user', 'assistant')),
        or_(contains_text(body, term), and_(msg.role == 'user', names), func.matches_formatted(body, term),
            and_(msg.role == 'assistant', has_card)),
    )
    if request.conversation_id is not None:
        matches = matches.where(msg.conversation_id == request.conversation_id)
    else:
        titles = select(
            conv.id.label('cid'), literal(None).label('mid'), conv.updated_at.label('stamp'),
            case((normalized(conv.title, term) == term, 0), else_=1).label('rank'),
        ).where(contains_text(conv.title, term))
        matches = titles.union_all(matches)

    # 只给本页加载正文和文件名，统计总数时不搬运消息内容。
    hits = matches.subquery()
    page = select(hits, func.count().over().label('total')).order_by(
        hits.c.rank, hits.c.stamp.desc(), hits.c.cid.desc(), hits.c.mid.desc(),
    ).limit(request.limit).offset(request.offset).subquery()
    matching_card = select(cards.c.content).where(
        cards.c.conversation_id == msg.conversation_id, cards.c.run_id == run_id,
    ).order_by(cards.c.id).limit(1).correlate(msg).scalar_subquery()
    rows = db.execute(select(
        page, conv.title, msg.role, body.label('body'),
        case((page.c.mid.is_(None), latest_preview())).label('preview'),
        matching_card.label('card'),
        func.json_extract(msg.display_json, '$.attachments').label('files'),
    ).select_from(page).join(conv, conv.id == page.c.cid).outerjoin(msg, msg.id == page.c.mid).order_by(
        page.c.rank, page.c.stamp.desc(), page.c.cid.desc(), page.c.mid.desc(),
    ))
    for row in rows:
        group.total = row.total
        hit = LocalSearchHit(id=row.cid, message_id=row.mid, title=row.title,
                             day=row.stamp.date(), clock=row.stamp.strftime('%H:%M'))
        if row.mid is None and row.preview:
            hit.field = '最近发送'
            hit.excerpt = message_text(row.preview)
        if row.mid is not None:
            author = '我' if row.role == 'user' else '知时'
            plain = message_text(row.body) if row.body else ''
            if term in plain.lower() or term in (row.body or '').lower():
                hit.field = author
                hit.excerpt = _snippet(plain if term in plain.lower() else row.body, term)
            elif row.role == 'assistant':
                hit.field = '问答'
                hit.excerpt = _snippet(row.card, term)
            else:
                hit.field = '附件'
                name = next(a['name'] for a in json.loads(row.files) if term in a['name'].lower())
                hit.excerpt = _snippet(name, term)
        group.items.append(hit)
    if not group.items and request.offset:
        group.total = db.scalar(select(func.count()).select_from(hits))
    return group


def search(db: Session, request: SearchRequest) -> list[SearchGroup]:
    term = request.query.strip().lower()
    today = local_now().date()
    groups = []

    def contains(column):
        return contains_text(column, term)

    def annotate(hit, *fields):
        if term not in hit.title.lower():
            for label, value in fields:
                if value and term in value.lower():
                    hit.field, hit.excerpt = label, _snippet(value, term)
                    break
        return hit

    def group(kind: Kind, stmt, render):
        total = 0
        if term:
            total = db.scalar(
                stmt.order_by(None).with_only_columns(func.count(), maintain_column_froms=True)
            )
        rows = db.execute(stmt.limit(request.limit).offset(request.offset)) if total else []
        groups.append(SearchGroup(kind=kind, total=total, items=[render(*row) for row in rows]))

    def rank(title):
        return case((normalized(title, term) == term, 0), (contains(title), 1), else_=2)

    if request.scope in ("all", "task"):
        notes = select(TaskScheduleEntry.task_id).where(contains(TaskScheduleEntry.note))
        tagged = select(task_tag.c.task_id).join(Tag).where(contains(Tag.name))
        steps = select(Subtask.task_id).where(contains(Subtask.title))
        stmt = (
            select(Task)
            .where(
                Task.deleted_at.is_(None),
                or_(
                    contains(Task.title),
                    contains(Task.notes),
                    Task.id.in_(tagged),
                    Task.id.in_(steps),
                    Task.id.in_(notes),
                ),
            )
            .options(selectinload(Task.subtasks), selectinload(Task.tags))
            .order_by(
                Task.status == "done", rank(Task.title), Task.updated_at.desc(), Task.id.desc()
            )
        )
        # 排期备注只取当前结果页命中的一条，不加载整个任务的历史排期。
        schedule_note = (
            notes.where(TaskScheduleEntry.task_id == Task.id)
            .order_by(
                TaskScheduleEntry.date.desc(),
                TaskScheduleEntry.id.desc(),
            )
            .with_only_columns(TaskScheduleEntry.note)
            .limit(1)
        )
        stmt = stmt.add_columns(schedule_note.scalar_subquery())

        def task_hit(task, note):
            hit = LocalSearchHit(
                id=task.id,
                title=task.title,
                detail=STATUS.get(task.status, task.status),
                day=task.due_date.date() if task.due_date else None,
                clock=deadline_time(task),
            )
            return annotate(
                hit,
                *(("子任务", s.title) for s in task.subtasks),
                *(("标签", tag.name) for tag in task.tags),
                ("说明", task.notes),
                ("排期备注", note),
            )

        group("task", stmt, task_hit)

    if request.scope in ("all", "event"):
        stmt = (
            select(Event)
            .where(or_(contains(Event.title), contains(Event.location), contains(Event.notes)))
            .order_by(rank(Event.title), Event.date.desc(), Event.id.desc())
        )

        def event_hit(event):
            hit = LocalSearchHit(
                id=event.id,
                title=event.title,
                day=occurrence_day(event.date, event.recur_rrule, today),
                clock=event.start_time,
                detail="重复日程" if event.recur_rrule else "",
            )
            return annotate(hit, ("地点", event.location), ("备注", event.notes))

        group("event", stmt, event_hit)

    if request.scope in ("all", "journal"):
        stmt = select(JournalEntry).where(matches_journal(term)).order_by(JournalEntry.date.desc())

        def journal_hit(row):
            label = MOODS.get(row.mood, row.mood or "")
            field = "日期" if term in str(row.date) else "心情" if term in label.lower() else "正文"
            return LocalSearchHit(
                id=row.id,
                day=row.date,
                title=row.date.isoformat(),
                field=field,
                excerpt=_snippet(row.content, term),
                detail=label,
            )

        group("journal", stmt, journal_hit)

    if request.scope in ("all", "file"):
        stmt = (
            select(LibraryFile)
            .options(
                load_only(
                    LibraryFile.original_name,
                    LibraryFile.notes,
                    LibraryFile.source_url,
                    LibraryFile.uploaded_at,
                )
            )
            .where(
                LibraryFile.deleted_at.is_(None),
                or_(
                    contains(LibraryFile.original_name),
                    contains(LibraryFile.notes),
                    contains(LibraryFile.source_url),
                ),
            )
            .order_by(
                rank(LibraryFile.original_name),
                LibraryFile.uploaded_at.desc(),
                LibraryFile.id.desc(),
            )
        )

        def file_hit(row):
            hit = LocalSearchHit(id=row.id, title=row.original_name, day=row.uploaded_at.date())
            return annotate(hit, ("备注", row.notes), ("网址", row.source_url))

        group("file", stmt, file_hit)

    if request.scope in ("all", "project"):
        stmt = (
            select(ResearchProject)
            .options(
                load_only(
                    ResearchProject.title,
                    ResearchProject.updated_at,
                    ResearchProject.status,
                )
            )
            .where(contains(ResearchProject.title))
            .order_by(
                rank(ResearchProject.title),
                ResearchProject.updated_at.desc(),
                ResearchProject.id.desc(),
            )
        )
        group(
            "project",
            stmt,
            lambda row: LocalSearchHit(
                id=row.id,
                title=row.title,
                day=row.updated_at.date(),
                detail="已归档" if row.status == "archived" else "",
            ),
        )

    if request.scope == 'chat':
        groups.append(_chat_search(db, request, term))
    elif request.scope == 'all':
        stmt = (
            select(AIConversation)
            .options(
                load_only(
                    AIConversation.title,
                    AIConversation.updated_at,
                )
            )
            .where(contains(AIConversation.title))
            .order_by(
                rank(AIConversation.title),
                AIConversation.updated_at.desc(),
                AIConversation.id.desc(),
            )
        )
        group(
            "chat",
            stmt,
            lambda row: LocalSearchHit(id=row.id, title=row.title, day=row.updated_at.date()),
        )

    if request.scope in ("all", "habit"):
        stmt = (
            select(Habit)
            .where(
                Habit.deleted_at.is_(None),
                or_(contains(Habit.name), contains(Habit.notes)),
            )
            .order_by(rank(Habit.name), Habit.sort_order, Habit.id)
        )

        def habit_hit(row):
            unit = "周" if row.period == "weekly" else "日"
            hit = LocalSearchHit(
                id=row.id, title=row.name, detail=f"每{unit} {row.target_count} 次 · #{row.id}"
            )
            return annotate(hit, ("备注", row.notes))

        group("habit", stmt, habit_hit)

    if request.scope in ("all", "goal"):
        matching_kr = select(KeyResult.goal_id).where(
            or_(contains(KeyResult.title), contains(KeyResult.link))
        )
        stmt = (
            select(Goal)
            .where(
                Goal.deleted_at.is_(None),
                or_(contains(Goal.title), contains(Goal.notes), Goal.id.in_(matching_kr)),
            )
            .options(selectinload(Goal.key_results).load_only(KeyResult.title, KeyResult.link))
            .order_by(Goal.status == "archived", rank(Goal.title), Goal.sort_order, Goal.id)
        )

        def goal_hit(row):
            states = {"active": "进行中", "paused": "暂停", "done": "已达成", "archived": "已归档"}
            hit = LocalSearchHit(
                id=row.id, title=row.title, detail=states.get(row.status, ""), day=row.end_date
            )
            return annotate(
                hit,
                *(("关键结果", k.title) for k in row.key_results),
                *(("关联", k.link) for k in row.key_results),
                ("备注", row.notes),
            )

        group("goal", stmt, goal_hit)

    if request.scope in ("all", "ledger"):
        stmt = (
            select(LedgerEntry)
            .options(
                load_only(
                    LedgerEntry.day,
                    LedgerEntry.direction,
                    LedgerEntry.amount_minor,
                    LedgerEntry.currency,
                    LedgerEntry.category,
                    LedgerEntry.payee,
                    LedgerEntry.account,
                    LedgerEntry.notes,
                )
            )
            .where(LedgerEntry.deleted_at.is_(None), matches_entry(term))
            .order_by(LedgerEntry.day.desc(), LedgerEntry.id.desc())
        )

        def entry_hit(row):
            sign = "+" if row.direction == "income" else "−"
            amount = money(row.amount_minor, row.currency)
            title = " · ".join(filter(None, (row.category, row.payee, f"#{row.id}")))
            hit = LocalSearchHit(
                id=row.id, title=title, day=row.day, detail=f"{sign}{amount} {row.currency}"
            )
            return annotate(hit, ("账户", row.account), ("备注", row.notes))

        group("ledger", stmt, entry_hit)

    if request.scope in ("all", "bill"):
        # 只匹配账单当前设置，已付或跳过的历史不重复列出。
        title, payee, category, account, notes = (
            func.json_extract(Bill.spec_json, "$." + field)
            for field in ("title", "payee", "category", "account", "notes")
        )
        stmt = (
            select(
                Bill.id, Bill.enabled, BillOccurrence.due, title, payee, category, account, notes
            )
            .outerjoin(
                BillOccurrence,
                and_(BillOccurrence.bill_id == Bill.id, BillOccurrence.status == "pending"),
            )
            .where(or_(*(contains(field) for field in (title, payee, category, account, notes))))
            .order_by(
                rank(title),
                BillOccurrence.due.is_(None),
                Bill.enabled.desc(),
                BillOccurrence.due,
                Bill.id.desc(),
            )
        )

        def bill_hit(bill_id, enabled, due, title, payee, category, account, notes):
            detail = "已暂停" if not enabled else "已结束" if not due else "待付"
            hit = LocalSearchHit(id=bill_id, title=title, day=due, detail=detail)
            return annotate(
                hit, ("收款方", payee), ("分类", category), ("账户", account), ("备注", notes)
            )

        group("bill", stmt, bill_hit)

    if request.scope in ("all", "report"):
        stmt = (select(AIReport.id, AIReport.title, AIReport.content, AIReport.period_start)
                .where(matches_report(term)).order_by(rank(AIReport.title), AIReport.id.desc()))

        def report_hit(report_id, title, content, start):
            hit = LocalSearchHit(id=report_id, title=title, day=start)
            return annotate(hit, ("正文", content))

        group("report", stmt, report_hit)

    if request.scope in ("all", "inbox"):
        stmt = (select(InboxItem).where(matches_inbox(term))
                .order_by((InboxItem.status != "pending"), InboxItem.id.desc()))

        def inbox_hit(row):
            data = json.loads(row.payload_json)["data"]
            if row.kind == "ledger":
                direction = "收入" if data["direction"] == "income" else "支出"
                title = f"{direction} {data['amount']} {data['currency']}"
            else:
                title = data["title"]
            status = {"pending": "待确认", "applied": "已落实", "rejected": "已忽略"}[row.status]
            kind = {"task": "待办", "event": "日程", "ledger": "收支"}[row.kind]
            hit = LocalSearchHit(id=row.id, title=title, detail=f"{kind} · {status}")
            return annotate(hit, ("原文", row.source_excerpt), ("来源", row.source_name),
                            ("疑问", row.uncertainty),
                            *((label, str(data[key])) for key, label in SEARCH_FIELDS.items() if data.get(key)))

        group("inbox", stmt, inbox_hit)
    return groups
