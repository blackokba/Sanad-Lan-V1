"""Use one calculation for the HTML, safe spreadsheet CSV, and native Arabic PDF."""
import csv
from dataclasses import dataclass
from io import BytesIO, StringIO
from threading import Lock

import arabic_reshaper
from bidi.algorithm import get_display
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from sqlalchemy import func, select

from ..models import Asset, Audit, Movement, StockItem, Ticket
from ..settings import PACKAGE


@dataclass
class Table:
    title: str
    columns: tuple
    rows: list
    widths: tuple


@dataclass
class Summary:
    total: int
    resolved: int
    mean_hours: float | None
    toner_units: int
    tables: list[Table]
    training: bool

    def metrics(self):
        return (('التذاكر', self.total), ('المحلولة', self.resolved),
                ('متوسط الحل بالساعات', self.mean_hours if self.mean_hours is not None else '—'),
                ('وحدات الحبر المصروفة', self.toner_units))


def build_summary(db, today):
    count = db.scalar(select(func.count(Ticket.id)))
    times = db.execute(select(Ticket.created_at, Ticket.resolved_at)
                       .where(Ticket.status == 'resolved', Ticket.resolved_at.is_not(None))).all()
    seconds = sum((finish - start).total_seconds() for start, finish in times)
    mean = round(seconds / (3600 * len(times)), 2) if times else None
    incidents = dict(db.execute(select(Ticket.asset_id, func.count(Ticket.id))
                                .where(Ticket.asset_id.is_not(None)).group_by(Ticket.asset_id)).all())
    ranked = []
    replace = []
    for asset in db.scalars(select(Asset).order_by(Asset.code)):
        issues = incidents.get(asset.id, 0)
        if issues:
            ranked.append((asset.code, asset.name, issues))
        purchased = asset.purchased_on
        years = today.year - purchased.year - ((today.month, today.day) < (purchased.month, purchased.day))
        if asset.status != 'retired' and asset.warranty_end < today and (years >= 5 or issues >= 3):
            reason = 'تكرار البلاغات' if issues >= 3 else 'العمر خمس سنوات فأكثر'
            replace.append((asset.code, asset.name, years, reason))
    ranked.sort(key=lambda item: -item[-1])
    toner = db.execute(select(StockItem.sku, StockItem.name, Asset.code, func.sum(-Movement.delta))
                       .select_from(Movement).join(Movement.item).join(Movement.asset)
                       .where(StockItem.category == 'toner', Movement.delta < 0)
                       .group_by(StockItem.sku, StockItem.name, Asset.code).order_by(StockItem.sku, Asset.code)).all()
    tables = [
        Table('الأصول الأكثر بلاغًا', ('المعرّف', 'الأصل', 'البلاغات'), ranked, (0.28, 0.5, 0.22)),
        Table('استهلاك الحبر حسب الصرف', ('الصنف', 'اسم الحبر', 'الطابعة', 'الكمية'), list(toner), (0.22, 0.38, 0.24, 0.16)),
        Table('مرشّحات الاستبدال', ('المعرّف', 'الأصل', 'السنوات', 'انتهى الضمان مع'), replace, (0.21, 0.34, 0.14, 0.31)),
    ]
    training = db.scalar(select(Audit.id).where(Audit.action == 'demo.initialized').limit(1)) is not None
    return Summary(count, len(times), mean, sum(row[-1] for row in toner), tables, training)


def cell(value):
    if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@', '＝', '＋', '－', '＠')):
        return "'" + value
    return value


def csv_bytes(summary):
    stream = StringIO(newline='')
    writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
    if summary.training:
        writer.writerow(('بيانات تدريبية وهمية',))
    for label, value in summary.metrics():
        writer.writerow((label, value))
    for table in summary.tables:
        writer.writerow(())
        writer.writerow([table.title])
        writer.writerow(table.columns)
        writer.writerows([[cell(value) for value in row] for row in table.rows])
    return stream.getvalue().encode('utf-8-sig')


PDF_LOCK = Lock()


def rtl(text):
    return get_display(arabic_reshaper.reshape(str(text)), base_dir='R')


def pdf_bytes(summary, today):
    # ReportLab's dynamic TrueType font instances cannot be shared between active canvases.
    with PDF_LOCK:
        if 'Sanad' not in pdfmetrics.getRegisteredFontNames():
            font = PACKAGE / 'static' / 'fonts' / 'DejaVuSans.ttf'
            pdfmetrics.registerFont(TTFont('Sanad', str(font)))
        stream = BytesIO()
        canvas = Canvas(stream, pagesize=A4, pageCompression=1)
        canvas.setTitle('Sanad - IT Service Report')
        width, height = A4
        margin = 36
        usable = width - margin * 2

        def draw(x, y, value, size=10, color='#18304f'):
            canvas.setFont('Sanad', size)
            canvas.setFillColor(HexColor(color))
            canvas.drawRightString(x, y, rtl(value))

        def header():
            draw(width - margin, height - 50, 'سند  |  تقرير الدعم الفني والأصول', 17, '#2155ce')
            draw(155, height - 50, today.isoformat(), 11)
            if summary.training:
                draw(155, height - 68, 'بيانات تدريبية وهمية', 10, '#995000')
            draw(width - margin, 23, f'صفحة {canvas.getPageNumber()}  •  البلاغات ليست تشخيصًا للعطل. راجع المقترحات يدويًا.', 9)
            return height - 78

        def lines(value, available):
            rows, line = [], ''
            for char in str(value):
                if line and pdfmetrics.stringWidth(rtl(line + char), 'Sanad', 10) > available - 16:
                    rows.append(line)
                    line = ''
                line += char
            return rows + [line]

        y = header()
        for label, value in summary.metrics():
            draw(width - margin, y, f'{label}: {value}', 11)
            y -= 20
        for table in summary.tables:
            def table_head(ypos):
                draw(width - margin, ypos - 15, table.title, 13, '#2254d0')
                canvas.setFillColor(HexColor('#e8efff'))
                canvas.rect(margin, ypos - 50, usable, 24, fill=1, stroke=0)
                x = width - margin - 6
                for label, portion in zip(table.columns, table.widths):
                    draw(x, ypos - 42, label)
                    x -= usable * portion
                return ypos - 51

            if y < 135:
                canvas.showPage()
                y = header()
            y = table_head(y)
            if not table.rows:
                draw(width - margin - 6, y - 16, 'لا توجد سجلات')
                y -= 28
            for record in table.rows:
                cells = [lines(v, usable * size) for v, size in zip(record, table.widths)]
                space = 11 + max(len(c) for c in cells) * 15
                if y - space < 45:
                    canvas.showPage()
                    y = table_head(header())
                x = width - margin - 6
                for bits, portion in zip(cells, table.widths):
                    for i, bit in enumerate(bits):
                        draw(x, y - 17 - i * 15, bit)
                    x -= usable * portion
                y -= space
                canvas.setStrokeColor(HexColor('#dde5ed'))
                canvas.line(margin, y, width - margin, y)
            y -= 14
        canvas.save()
        return stream.getvalue()
