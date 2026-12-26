"""按账本的当前筛选导出全部明细，金额按币种精度显示。"""

from collections.abc import Iterable
from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from zhishi.domain.ledger.schemas import DIGITS
from zhishi.domain.models import LedgerEntry

HEADINGS = (
    "编号",
    "日期",
    "收支",
    "金额",
    "币种",
    "分类",
    "账户",
    "商户 / 对方",
    "备注",
    "凭据编号",
    "凭据摘录",
)


def _text(sheet, text: str):
    cell = WriteOnlyCell(sheet, value=text)
    cell.data_type = "s"  # 商户名、备注等原样保存，包括以 = 开头的文字。
    return cell


def workbook(rows: Iterable[LedgerEntry], *, deleted: bool) -> bytes:
    book = Workbook(write_only=True)
    sheet = book.create_sheet("账本回收站" if deleted else "收支明细")
    sheet.freeze_panes = "A2"
    for number, width in enumerate((12, 15, 10, 19, 10, 18, 24, 30, 48, 14, 42), start=1):
        sheet.column_dimensions[get_column_letter(number)].width = width
    header = [_text(sheet, name) for name in HEADINGS]
    for cell in header:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="604631")
    sheet.append(header)

    count = 1
    for row in rows:
        digits = DIGITS[row.currency]
        amount = WriteOnlyCell(sheet, value=Decimal(row.amount_minor).scaleb(-digits))
        amount.number_format = "#,##0.00" if digits else "#,##0"
        sheet.append(
            [
                row.id,
                row.day,
                "收入" if row.direction == "income" else "支出",
                amount,
                row.currency,
                _text(sheet, row.category),
                _text(sheet, row.account),
                _text(sheet, row.payee),
                _text(sheet, row.notes),
                row.source_file_id,
                _text(sheet, row.source_excerpt),
            ]
        )
        count += 1
    sheet.auto_filter.ref = f"A1:K{count}"
    buf = BytesIO()
    book.save(buf)
    return buf.getvalue()
