"""Office 文档 → Markdown 转换与 md 结构化分块。

质量要点：标题层级、列表、表格保留为 Markdown/HTML 结构（LLM 可读），
替代旧管道把段落拍平的纯文本流。图片一律不内嵌——base64 数据 URI 会
撑爆上下文，只留【图片】占位。扫描件 PDF 不在本层（见 agent/ocr.py）。

本模块只做格式转换，不触库不落盘；容量上限由调用方（parsers.Blocks）统一管。"""
from __future__ import annotations

import csv
import re
from pathlib import Path

_HEADING = re.compile(r'^(#{1,6})\s+(.+?)\s*#*\s*$', re.M)
_PDF_PAGE = re.compile(r'第 \d+ 页(?:（扫描页(?: · OCR)?）)?')
_DOCX_HEADING_STYLE = re.compile(r'^(?:heading|标题)\s*(\d)', re.I)


def docx_markdown(path: Path) -> tuple[str, list[str]]:
    """docx → Markdown（python-docx 按文档流顺序走：标题样式 → # 层级、
    列表样式 → - 列表、表格 → 管道表；表格是课表/名单类文档的核心，
    不用 mammoth——它的 markdown 输出会把表格拍扁成段落）。"""
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    source = Document(str(path))
    out: list[str] = []
    for element in source.element.body:
        if element.tag.endswith('}p'):
            para = Paragraph(element, source)
            text = para.text.strip()
            if not text:
                continue
            try:
                style = (para.style.name or '') if para.style is not None else ''
            except Exception:
                style = ''
            match = _DOCX_HEADING_STYLE.match(style)
            if match:
                out.append(f"{'#' * min(int(match.group(1)), 6)} {text}")
            elif 'list' in style.lower() or '列表' in style:
                out.append(f'- {text}')
            else:
                out.append(text)
        elif element.tag.endswith('}tbl'):
            rows = [[cell.text.replace('\n', ' ').strip() for cell in row.cells]
                    for row in Table(element, source).rows]
            if rows:
                out.append(_pipe_table(rows))
    return '\n\n'.join(out), []


def pptx_markdown(path: Path, max_slides: int = 200) -> tuple[str, list[str]]:
    """pptx → Markdown：每页一节（标题、文本框、表格、备注）。"""
    from pptx import Presentation

    source = Presentation(str(path))
    warnings: list[str] = []
    sections: list[str] = []
    for number, slide in enumerate(source.slides, 1):
        if number > max_slides:
            warnings.append(f'幻灯片超过 {max_slides} 页，后续未转换。')
            break
        parts: list[str] = []
        title = ''
        try:
            title = (slide.shapes.title.text or '').strip() if slide.shapes.title is not None else ''
        except Exception:
            title = ''
        parts.append(f'## 幻灯片 {number}' + (f'：{title}' if title else ''))
        for shape in slide.shapes:
            if shape.has_table:
                rows = [[_cell_text(c) for c in row.cells] for row in shape.table.rows]
                parts.append(_pipe_table(rows))
            elif getattr(shape, 'has_text_frame', False) and shape.has_text_frame:
                body = '\n'.join(line.strip() for line in
                                 shape.text_frame.text.splitlines() if line.strip())
                if body and body != title:
                    parts.append(body)
        if slide.has_notes_slide:
            notes = (slide.notes_slide.notes_text_frame.text or '').strip()
            if notes:
                parts.append(f'**备注**：{notes}')
        sections.append('\n\n'.join(p for p in parts if p))
    return '\n\n'.join(sections), warnings


def _sheet_table(rows, *, title: str, max_rows: int, max_chars: int) -> tuple[str, list[str], bool]:
    """Bound the Markdown by actual row widths, including the delimiter and empty cells."""
    rendered = []
    width = size = 0
    warnings = []
    full = False
    for row in rows:
        if len(rendered) == max_rows:
            warnings.append(f'{title}超过 {max_rows} 行，后续行未转换。')
            break
        cells = [str(c).replace('\r', ' ').replace('\n', ' ').replace('|', '\\|').strip() if c is not None else '' for c in row]
        while cells and not cells[-1]:
            cells.pop()
        new_width = max(width, len(cells), 1)
        # Each row is "| " + " | ".join(cells) + " |\n", the header rule is "|" + " --- |" * width.
        new_size = (size + 2 + 3 * new_width + sum(map(len, cells))
                    + (3 * len(rendered) + 6) * (new_width - width))
        if new_size + 1 > max_chars:
            full = True
            warnings.append(f'{title}达到正文容量上限，已转换 {len(rendered)} 行。')
            break
        rendered.append(cells)
        width, size = new_width, new_size
    while rendered and not rendered[-1]:
        rendered.pop()
    return _format_table(rendered, width), warnings, full


def xlsx_markdown(path: Path, max_rows: int, max_chars: int, max_sheets: int = 30) -> tuple[str, list[str]]:
    """Keep merged values and stop expanding sheets once the document budget is used."""
    from openpyxl import load_workbook

    warnings: list[str] = []
    source = load_workbook(str(path), data_only=True)
    sections: list[str] = []
    try:
        for index, sheet in enumerate(source.worksheets, 1):
            if index > max_sheets:
                warnings.append(f'工作表超过 {max_sheets} 张，后续未转换。')
                break
            title = f'工作表「{sheet.title}」'
            header = f'## {title}\n\n'
            budget = max_chars - len(header) - (2 if sections else 0)
            table, notices, full = _sheet_table(_sheet_rows(sheet), title=title, max_rows=max_rows, max_chars=budget)
            warnings.extend(notices)
            if table:
                sections.append(header + table)
                max_chars = budget - len(table)
            if full:
                if index < len(source.worksheets):
                    warnings.append('后续工作表未转换。')
                break
    finally:
        source.close()
    return '\n\n'.join(sections), warnings


def _sheet_rows(sheet):
    # openpyxl's iter_rows creates Cell objects all the way to the last styled cell,
    # even with values_only=True. Use the loaded worksheet's sparse map directly.
    rows = {}
    for (r, c), cell in sheet._cells.items():
        if cell.value is not None:
            rows.setdefault(r, {})[c] = cell.value
    for area in sheet.merged_cells.ranges:
        value = rows.get(area.min_row, {}).get(area.min_col)
        if value is not None:
            for r, c in area.cells:
                rows.setdefault(r, {})[c] = value
    for r in range(1, max(rows, default=0) + 1):
        row = rows.get(r, {})
        yield [row.get(c) for c in range(1, max(row, default=0) + 1)]


def csv_markdown(path: Path, max_rows: int, max_chars: int) -> tuple[str, list[str]]:
    def read(encoding):
        with path.open(encoding=encoding, newline='') as source:
            table, notices, _ = _sheet_table(csv.reader(source), title='CSV ', max_rows=max_rows, max_chars=max_chars)
            return table, notices

    try:
        return read('utf-8-sig')
    except UnicodeDecodeError:
        return read('gb18030')


def _pipe_table(rows: list[list[str]]) -> str:
    cells = [[str(c).replace('\n', ' ').replace('|', '\\|').strip() for c in row] for row in rows]
    return _format_table(cells, max(map(len, cells), default=0))


def _format_table(cells: list[list[str]], width: int) -> str:
    if not cells:
        return ''
    out = ['| ' + ' | '.join(row + [''] * (width - len(row))) + ' |' for row in cells]
    out.insert(1, '|' + ' --- |' * width)
    return '\n'.join(out)


def _cell_text(cell) -> str:
    try:
        if getattr(cell, 'is_spanned', False):
            return ''
        return (cell.text or '').replace('\n', ' ').strip()
    except Exception:
        return ''


def split_sections(markdown: str, *, paged: bool = False) -> list[tuple[str, str]]:
    """按 Markdown 标题切节，返回 [(位置标签, 正文)]。无标题时整体一节「正文」；
    位置标签保留最近两级标题路径（如「第 2 章 · 数据来源」），供 read_material
    引用与检索命中展示。"""
    matches = list(_HEADING.finditer(markdown))
    if not matches:
        body = markdown.strip()
        return [('正文', body)] if body else []
    sections: list[tuple[str, str]] = []
    if matches[0].start() > 0:
        head = markdown[:matches[0].start()].strip()
        if head:
            sections.append(('正文（开头）', head))
    path: list[tuple[int, str]] = []
    page = ''
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(markdown)
        level, title = len(match.group(1)), match.group(2).strip()
        if paged and level == 2 and _PDF_PAGE.fullmatch(title):
            # OCR can emit its own # or ## titles. The page remains the outermost citation.
            page = title
            path.clear()
        else:
            path = [p for p in path if p[0] < level]
            path.append((level, title))
        label = ' · '.join(([page] if page else []) + [t for _, t in path[-2:]])
        body = markdown[match.end():end].strip()
        sections.append((label, body))
    return sections


def feed_markdown_blocks(markdown: str, builder) -> None:
    """md 分节灌入 parsers.Blocks（容量/重叠分块由 builder 统一管）。"""
    for label, body in split_sections(markdown, paged=builder.doc.kind == 'pdf'):
        if body and builder.doc.kind in ('csv', 'xlsx'):
            builder.table(label, body)
        elif body:
            builder.add(label, body)


def sheet_rows(content: str, start: int):
    """Decode one spreadsheet block, preserving source row and column positions."""
    number = start
    for i, line in enumerate(content.split('\n')):
        if start == 1 and i == 1:
            continue
        yield number, [cell.replace('\\|', '|') for cell in line[2:-2].split(' | ')]
        number += 1


def sheet_text(content: str, first_row: int | None) -> str:
    """Literal punctuation in spreadsheet cells, excluding generated Markdown rules."""
    if not first_row:
        return content
    return '\n'.join(cell for _, row in sheet_rows(content, first_row) for cell in row)


def extract_pipe_tables(markdown: str, max_tables: int, max_rows: int) -> list[list[list[str]]]:
    """从 md 抽管道表格做 ParsedDoc.tables 预览。"""
    tables: list[list[list[str]]] = []
    current: list[list[str]] = []
    for line in markdown.splitlines():
        stripped = line.strip()
        if stripped.startswith('|') and stripped.endswith('|'):
            if len(current) >= max_rows:
                continue
            cells = [c.strip().replace('\\|', '|') for c in re.split(r'(?<!\\)\|', stripped[1:-1])]
            if all(re.fullmatch(r':?-{3,}:?', c) for c in cells):
                continue
            current.append(cells)
        elif current:
            tables.append(current[:max_rows])
            current = []
        if len(tables) >= max_tables:
            return tables
    if current and len(tables) < max_tables:
        tables.append(current[:max_rows])
    return tables
