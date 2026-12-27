"""本机 SQLite 的字面检索。搜索词预先用 Python lower，纯中文等无大小写的词直接查询。"""

from sqlalchemy import func


def normalized(column, term: str):
    return func.search_lower(column) if term.upper() != term else column


def contains_text(column, term: str):
    # instr 以字面方式查找 %、_ 等字符。
    return func.instr(normalized(column, term), term) > 0
