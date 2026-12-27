import json

from zhishi.adapters import parsers


def test_text_full_blocks_survive_cache_and_limit_is_explicit(tmp_path, monkeypatch):
    path = tmp_path/'long.txt'
    path.write_text('前文。'*10000+'真正的最后一段', encoding='utf8')
    doc = parsers.ParsedDoc(**json.loads(parsers.parse_file(path).to_json()))
    assert '最后一段' in doc.blocks[-1]['text'] and len(doc.text) == parsers.MAX_CHARS
    monkeypatch.setattr(parsers, 'MAX_DOCUMENT_CHARS', 100)
    partial = parsers.parse_file(path)
    assert partial.partial and partial.warnings and sum(len(b['text']) for b in partial.blocks) == 100


def test_csv_and_xlsx_tail_rows_and_later_sheets_are_preserved(tmp_path):
    from openpyxl import Workbook
    csv = tmp_path/'rows.csv'
    csv.write_text('项目,金额\n'+'普通项目,1\n'*100+'尾部凭据,456.78', encoding='utf8')
    doc = parsers.parse_file(csv)
    assert len(doc.tables[0]) == 60 and '尾部凭据' in doc.blocks[-1]['text']
    assert '正文' in doc.blocks[-1]['location']   # md 管道下无标题文档整篇一节，尾部不丢
    wb = Workbook()
    for i in range(22):
        sheet = wb.create_sheet('资料'+str(i))
        sheet.append(['第'+str(i)+'张表的内容'])
    path = tmp_path/'sheets.xlsx'
    wb.save(path)
    doc = parsers.parse_file(path)
    assert any('第21张表' in b['text'] and '资料21' in b['location'] for b in doc.blocks)


def test_chinese_csv_and_cells_beyond_legacy_preview_limits(tmp_path):
    from openpyxl import Workbook
    csv = tmp_path / 'export.csv'
    csv.write_text('科目,费用\n' + '服务,2\n' * 999 + ',' * 30 + '末行凭据', encoding='gb18030')
    workbook = Workbook()
    workbook.active.cell(row=1001, column=31, value='末行凭据')
    xlsx = tmp_path / 'workbook.xlsx'
    workbook.save(xlsx)
    for path in (csv, xlsx):
        doc = parsers.parse_file(path)
        assert not doc.partial and not doc.warnings
        assert '末行凭据' in doc.blocks[-1]['text']
        assert '�' not in doc.markdown
    assert len(doc.blocks) == 1
    assert doc.blocks[0]['location'].endswith('第 1001 行')
    assert doc.blocks[0]['first_row'] == 1001


def test_sheet_formatting_does_not_expand_blank_ranges_or_hide_later_sheets(tmp_path):
    from openpyxl import Workbook
    from openpyxl.styles import PatternFill

    from zhishi.adapters.markdown_convert import _sheet_rows

    workbook = Workbook()
    sheet = workbook.active
    sheet['B2'] = '标题'
    sheet.merge_cells('B2:C3')
    sheet['B6'] = 0
    sheet['C6'] = False
    sheet.cell(row=50001, column=350).fill = PatternFill('solid', fgColor='FFFF00')
    workbook.create_sheet('下一表')['A1'] = '后续凭据'
    before = len(sheet._cells)
    assert list(_sheet_rows(sheet)) == [
        [], [None, '标题', '标题'], [None, '标题', '标题'], [], [], [None, 0, False],
    ]
    assert len(sheet._cells) == before
    file = tmp_path / 'format.xlsx'
    workbook.save(file)
    doc = parsers.parse_file(file)
    assert not doc.partial and '后续凭据' in doc.markdown
    assert doc.markdown.count('标题') == 4


def test_delimiters_and_quoted_line_breaks_do_not_shift_spreadsheet_rows(tmp_path):
    csv = tmp_path / 'literal.csv'
    csv.write_bytes(b'header,amount\r\n"left|right",3.5\r\n"a\rb",2\r\n')
    doc = parsers.parse_file(csv)
    assert doc.tables[0] == [['header', 'amount'], ['left|right', '3.5'], ['a b', '2']]
    assert doc.blocks[0]['first_row'] == 1


def test_row_and_character_boundaries_only_warn_if_data_was_omitted(tmp_path, monkeypatch):
    csv = tmp_path / 'limits.csv'
    csv.write_text('项目,金额\n' + '交易,1\n' * 999, encoding='utf8')
    monkeypatch.setattr(parsers, 'MAX_DOCUMENT_ROWS', 1000)
    doc = parsers.parse_file(csv)
    assert not doc.partial and '超过' not in doc.markdown
    with csv.open('a', encoding='utf8') as out:
        out.write('最后一行,42\n')
    short = parsers.parse_file(csv)
    assert short.partial and '1000 行' in short.warnings[0]
    assert '最后一行' not in short.markdown
    csv.write_text('项目,金额\n宽,2,列,加宽\n', encoding='utf8')
    full = parsers.parse_file(csv)
    monkeypatch.setattr(parsers, 'MAX_DOCUMENT_CHARS', len(full.markdown))
    same = parsers.parse_file(csv)
    assert same.markdown == full.markdown and not same.warnings
    monkeypatch.setattr(parsers, 'MAX_DOCUMENT_CHARS', len(full.markdown) - 1)
    partial = parsers.parse_file(csv)
    assert partial.partial and '容量上限' in partial.warnings[0]
    assert '加宽' not in partial.markdown


def test_workbook_limits_account_for_sheet_names_and_table_rules(tmp_path, monkeypatch):
    from openpyxl import Workbook
    workbook = Workbook()
    workbook.active.append(['一', '二'])
    workbook.create_sheet('新表').append(['三', '四'])
    xlsx = tmp_path / 'limits.xlsx'
    workbook.save(xlsx)
    full = parsers.parse_file(xlsx)
    monkeypatch.setattr(parsers, 'MAX_DOCUMENT_CHARS', len(full.markdown))
    assert parsers.parse_file(xlsx).markdown == full.markdown
    monkeypatch.setattr(parsers, 'MAX_DOCUMENT_CHARS', len(full.markdown) - 1)
    short = parsers.parse_file(xlsx)
    assert short.partial and '新表' in short.warnings[0]
    assert '四' not in short.markdown and '二' in short.markdown


def test_docx_preserves_text_table_order_and_late_paragraphs(tmp_path):
    from docx import Document
    source = Document()
    source.add_paragraph('开头')
    table = source.add_table(rows=1, cols=1)
    table.cell(0,0).text = '中间的表格'
    for i in range(100):
        source.add_paragraph(f'第{i}段说明。' * 80)
    source.add_paragraph('正文最后的实际要求。')
    path = tmp_path/'long.docx'
    source.save(path)
    doc = parsers.parse_file(path)
    # 文档流顺序保留：开头 → 表格（管道化） → 后续段落
    assert doc.markdown.index('开头') < doc.markdown.index('中间的表格') < doc.markdown.index('第0段说明')
    assert doc.tables and doc.tables[0] == [['中间的表格']]
    assert '实际要求' in doc.blocks[-1]['text'] and not doc.partial


def test_pdf_reads_after_fifth_page_and_reports_blank_scanned_pages(tmp_path):
    # Minimal real PDF, including its xref table; no optional PDF-creation dependency.
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>', b'']
    kids = []
    for number in range(1, 9):
        page_id, content_id = len(objects)+1, len(objects)+2
        kids.append(f'{page_id} 0 R')
        objects.append(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> /Contents {content_id} 0 R >>'.encode())
        stream = f'BT /F1 12 Tf 50 750 Td (PAGE {number}: important conclusion) Tj ET'.encode() if number != 4 else b''
        objects.append(f'<< /Length {len(stream)} >>\nstream\n'.encode()+stream+b'\nendstream')
    objects[1] = f'<< /Type /Pages /Kids [{" ".join(kids)}] /Count 8 >>'.encode()
    pdf, offsets = b'%PDF-1.4\n', [0]
    for number, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += f'{number} 0 obj\n'.encode()+obj+b'\nendobj\n'
    xref = len(pdf)
    pdf += f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode()
    pdf += b''.join(f'{offset:010d} 00000 n \n'.encode() for offset in offsets[1:])
    pdf += f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF'.encode()
    path = tmp_path/'eight-pages.pdf'
    path.write_bytes(pdf)
    doc = parsers.parse_file(path)
    assert any('PAGE 8' in b['text'] and b['location'] == '第 8 页' for b in doc.blocks)
    assert doc.partial and any('第 4 页' in warning for warning in doc.warnings)
