"""Derive the live alert list from current records. No synthetic data or stale flags."""
from dataclasses import dataclass
from datetime import timedelta
from sqlalchemy import select

from ..models import Asset, Maintenance, Pairing, Printer, StockItem
from ..settings import LOW_DISK_PERCENT, OFFLINE_MINUTES, utcnow


@dataclass(frozen=True)
class Alert:
    icon: str
    title: str
    detail: str
    href: str
    urgent: bool = False


def alerts(db, settings):
    result = []
    cutoff = utcnow() - timedelta(minutes=OFFLINE_MINUTES)
    for device in db.scalars(select(Pairing).where(Pairing.token_hash.is_not(None))):
        path = f'/assets/{device.asset_id}'
        name = device.asset.code
        if (device.last_seen or device.created_at) < cutoff:
            result.append(Alert('wifi-off', 'الجهاز غير متصل', f'{name} · لم يستجب منذ أكثر من {OFFLINE_MINUTES} دقائق', path, True))
        if device.disk_total_gib and 100 * device.disk_free_gib <= LOW_DISK_PERCENT * device.disk_total_gib:
            result.append(Alert('hard-drive', 'مساحة القرص منخفضة', f'{name} · متبقٍ {device.disk_free_gib:.1f} GiB حسب آخر قراءة', path, True))
    for item in db.scalars(select(StockItem).where(StockItem.quantity <= StockItem.minimum)):
        result.append(Alert('package-open', 'انخفاض المخزون', f'{item.name} · المتوفر {item.quantity}، الحد {item.minimum}', f'/stock#item-{item.id}', item.quantity == 0))
    today = settings.today()
    for task in db.scalars(select(Maintenance).where(Maintenance.finished_at.is_(None)).order_by(Maintenance.scheduled_on)):
        distance = (task.scheduled_on - today).days
        if distance <= task.remind_days:
            title = 'صيانة متأخرة' if distance < 0 else ('صيانة اليوم' if not distance else 'موعد صيانة قريب')
            result.append(Alert('calendar-clock', title, f'{task.asset.code} · {task.description} · {task.scheduled_on}', f'/maintenance#task-{task.id}', distance < 0))
    stmt = select(Printer).join(Printer.asset).where(Asset.status == 'active')
    for printer in db.scalars(stmt):
        path = f'/printers#printer-{printer.asset_id}'
        if printer.state in ('offline', 'error', 'no_secret'):
            message = 'راجع إعداد القراءة' if printer.state == 'no_secret' else 'لم ترد قراءة صالحة'
            result.append(Alert('printer', 'تعذّر رصد الطابعة', f'{printer.asset.code} · {message}', path))
        for title, value in [('الحبر', printer.toner), ('الورق', printer.paper)]:
            if value is not None and value <= 10:
                result.append(Alert('printer', f'انخفاض مستوى {title}', f'{printer.asset.code} · {value}%', path, not value))
    return sorted(result, key=lambda alert: not alert.urgent)
