"""会话历史按消息编号翻页。这里只读取展示字段，不读取模型上下文。"""

import json
from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from zhishi.domain.models import AIConversation, AIMessage, AIUserInput
from zhishi.infra.search_text import question_text


def latest_preview():
    """只取当前页用户最近发出的文字。助手的简短确认语经常重复。"""
    body = func.json_extract(AIMessage.display_json, '$.text')
    return select(func.substr(body, 1, 120)).where(
        AIMessage.conversation_id == AIConversation.id, AIMessage.role == 'user',
        body != '',
    ).order_by(AIMessage.id.desc()).limit(1).correlate(AIConversation).scalar_subquery()


def window(db: Session, cid: int, *, before=None, after=None, limit=None, transcript=False):
    """取一段连续记录。插话写在助手消息之后，翻页边界要落到同一轮之外。"""
    display = AIMessage.display_json
    if transcript:
        # 查前后文和导出时在数据库投影，长会话的工具日志、推理过程不进内存。
        display = func.json_object(
            'text', func.json_extract(display, '$.text'),
            'run_id', func.json_extract(display, '$.run_id'),
            'steered', func.json_extract(display, '$.steered'),
            'attachments', func.json_extract(display, '$.attachments'),
        ).label('display_json')
    stmt = select(AIMessage.id, AIMessage.role, display, AIMessage.created_at).where(
        AIMessage.conversation_id == cid
    )
    if transcript:
        stmt = stmt.where(AIMessage.role.in_(('user', 'assistant')))
    forward = after is not None or limit is None
    if before is not None:
        stmt = stmt.where(AIMessage.id < before)
    if after is not None:
        stmt = stmt.where(AIMessage.id > after)
    stmt = stmt.order_by(AIMessage.id if forward else AIMessage.id.desc())

    def read(statement):
        for row in db.execute(statement):
            yield dict(id=row.id, role=row.role, display=json.loads(row.display_json),
                       created_at=row.created_at.isoformat())

    if limit is None:
        return list(read(stmt)), False

    def steered(item):
        return item['role'] == 'user' and item['display'].get('steered')

    items = list(read(stmt.limit(limit + 1)))
    # 正向保留末尾所有插话，反向则继续读到这批插话所属的助手行。
    while len(items) > limit and steered(items[limit if forward else limit - 1]):
        limit += 1
        if limit == len(items):
            cursor = items[-1]['id']
            items.extend(read(stmt.where(AIMessage.id > cursor if forward else AIMessage.id < cursor).limit(16)))
    more = len(items) > limit
    return items[:limit] if forward else items[:limit][::-1], more


def in_display_order(items):
    """同一轮的插话移到助手回复前，保留多次插话的先后顺序。"""
    pending = defaultdict(list)
    rows = []
    for item in items:
        display = item['display']
        if item['role'] == 'user' and display.get('steered'):
            pending[display.get('run_id')].append(item)
        else:
            rows.append(item)
    result = []
    for item in rows:
        if item['role'] == 'assistant':
            result.extend(pending.pop(item['display'].get('run_id'), ()))
        result.append(item)
    for group in pending.values():
        result.extend(group)
    return result


def detail(db: Session, cid: int, limit: int | None, before: int | None):
    from zhishi.agent.user_input import to_read

    items, _ = window(db, cid, before=before, limit=limit)
    run_ids = {r['display'].get('run_id') for r in items if r['role'] == 'assistant'}
    if run_ids:
        stmt = select(AIUserInput).where(AIUserInput.conversation_id == cid)
        if limit is not None:
            stmt = stmt.where(AIUserInput.run_id.in_(run_ids))
        questions = defaultdict(list)
        for row in db.scalars(stmt.order_by(AIUserInput.id)):
            questions[row.run_id].append(to_read(row).model_dump())
        for item in items:
            display = item['display']
            if item['role'] == 'assistant' and display.get('run_id') in questions:
                display['questions'] = questions[display['run_id']]
    return in_display_order(items)


def transcript(db: Session, cid: int, items, *, complete=False):
    run_ids = {item['display'].get('run_id') for item in items if item['role'] == 'assistant'} - {None}
    cards = defaultdict(list)
    if run_ids:
        q = AIUserInput
        stmt = select(q.run_id, q.questions_json, q.answer_json, q.status).where(q.conversation_id == cid)
        if not complete:
            stmt = stmt.where(q.run_id.in_(run_ids))
        for row in db.execute(stmt.order_by(q.id)):
            cards[row.run_id].append(question_text(row.questions_json, row.answer_json, row.status))
    for item in in_display_order(items):
        display = item['display']
        user = item['role'] == 'user'
        names = [a['name'] for a in display.get('attachments') or []] if user else []
        questions = '' if user else '\n'.join(cards.get(display.get('run_id'), ()))
        yield dict(id=item['id'], role=item['role'], created_at=item['created_at'],
                   text=display.get('text') or '', attachments=names, question_text=questions)


def context(db: Session, cid: int, message_id: int, direction: str, limit: int):
    target = db.execute(select(AIMessage.id).where(AIMessage.id == message_id,
                        AIMessage.conversation_id == cid, AIMessage.role.in_(('user', 'assistant')))).first()
    if target is None:
        return None
    if direction == 'around':
        older, has_older = window(db, cid, before=message_id + 1, limit=limit // 2 + 1, transcript=True)
        newer, has_newer = window(db, cid, after=message_id, limit=limit // 2, transcript=True)
        items = older + newer
    elif direction == 'before':
        items, has_older = window(db, cid, before=message_id, limit=limit, transcript=True)
        has_newer = True
    else:
        items, has_newer = window(db, cid, after=message_id, limit=limit, transcript=True)
        has_older = True
    return dict(messages=list(transcript(db, cid, items)),
                has_older=has_older, has_newer=has_newer)


def markdown(db: Session, cid: int, title: str):
    lines = [f'# {title}']
    items, _ = window(db, cid, transcript=True)
    for row in transcript(db, cid, items, complete=True):
        if not (row['text'] or row['attachments'] or row['question_text']):
            continue
        who = '我' if row['role'] == 'user' else '知时'
        lines.append(f"## {who} · {row['created_at'][:19].replace('T', ' ')}")
        if row['attachments']:
            lines.append('附件名：' + '、'.join(row['attachments']))
        if row['text']:
            lines.append(row['text'])
        if row['question_text']:
            lines.append('> ' + row['question_text'].replace('\n', '  \n> '))
    return '\n\n'.join(lines) + '\n'
