"""本机 SQLite 的字面检索。搜索词预先用 Python lower，纯中文等无大小写的词直接查询。"""

import json
import re

from sqlalchemy import func


def normalized(column, term: str):
    return func.search_lower(column) if term.upper() != term else column


def contains_text(column, term: str):
    # instr 以字面方式查找 %、_ 等字符。
    return func.instr(normalized(column, term), term) > 0


def material_score(content: str, *terms: str) -> int:
    """按命中词数、词频和首处命中两侧的上下文排序。"""
    text = content.lower()
    relevance = context = 0
    for term in terms:
        pos = text.find(term)
        if pos >= 0:
            relevance += 20 + min(text.count(term), 10)
            context = max(context, min(pos, 80) + min(len(text) - pos - len(term), 160))
    return relevance * 1000 + context


def question_text(questions_json: str, answer_json: str, status: str) -> str:
    """问题卡只显示题干、已提交的选项和补充说明。"""
    answers = {}
    if status == 'answered':
        for answer in json.loads(answer_json)['answers']:
            parts = [*answer['selected'], answer['text']]
            answers[answer['id']] = '；'.join(part for part in parts if part)
    state = {'skipped': '已跳过', 'pending': '待回答'}.get(status, '已结束')
    return '\n'.join(
        f"问题：{q['question']}\n回答：{answers.get(q['id'], state)}"
        for q in json.loads(questions_json)
    )


# 只折叠成对的常见行内标记。原文始终单独匹配，文件名、代码和标记本身仍可搜。
_LINK = re.compile(r'\[([^\[\]\n]+)\]\([^()\n]*\)')
_INLINE = re.compile(
    r'`([^`\n]+)`'
    r'|\*\*([^*\n]+)\*\*'
    r'|\*(?<!\*\*)(?!\s)([^*\n]+)(?<!\s)\*'
    r'|__(?<!\w__)([^_\n]+)__(?!\w)'
    r'|_(?<!\w_)(?!\s)([^_\n]+)(?<!\s)_(?!\w)'
    r'|~~([^~\n]+)~~'
)
_FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})')


def _inline(source: str) -> str:
    if '](' in source:
        source = _LINK.sub(r'\1', source)
    return _INLINE.sub(lambda m: m[m.lastindex], source)


def message_text(source: str) -> str:
    """匹配跨加粗、链接和行内代码的文句。围栏里的格式符属于代码本身。"""
    if '```' not in source and '~~~' not in source:
        return _inline(source)
    parts = []
    fence = ''
    for line in source.splitlines(keepends=True):
        match = _FENCE.match(line)
        if match and not fence:
            fence = match[1]
        elif match and match[1].startswith(fence) and line.strip() == match[1]:
            fence = ''
        parts.append(line if fence or match else _inline(line))
    return ''.join(parts)


def matches_formatted(source: str | None, term: str) -> bool:
    if not source or len(term) < 2 or not any(char in source for char in '*_`[~'):
        return False
    if term.upper() != term:
        source = source.lower()
    if term[0] not in source or term[-1] not in source:
        return False
    return term in message_text(source)
