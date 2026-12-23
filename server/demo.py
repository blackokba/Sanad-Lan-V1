"""Optional fictional training records. Never called by normal startup."""
from datetime import timedelta
from sqlalchemy import func, select

from .common import audit
from .models import (Announcement, Asset, AssetEvent, Maintenance, Movement, StockItem,
                     Ticket, TicketEvent, User)
from .security import password_hash
from .settings import utcnow


def populate(db, settings, technician_password, employee_password):
    if db.scalar(select(func.count(User.id))) != 1 or any(db.scalar(select(entity.id).limit(1)) for entity in (Asset, Ticket, StockItem, Announcement)):
        raise ValueError('Demo requires a clean, dedicated training database containing only the initial admin.')
    manager = db.scalar(select(User).where(User.role == 'admin'))
    if not manager or technician_password == employee_password:
        raise ValueError('An administrator and two distinct training passwords are required.')
    tech = User(username='demo.tech', display_name='مازن الحربي', role='technician', password_hash=password_hash(technician_password))
    employee = User(username='demo.staff', display_name='ريم منصور', role='employee', password_hash=password_hash(employee_password))
    db.add_all([tech, employee])
    db.flush()
    today = settings.today()
    now = utcnow()
    examples = [
        ('PC-101', 'حاسوب المحاسبة', 'computer', 'الطابق الأول · المحاسبة', 6),
        ('PR-102', 'طابعة الليزر المشتركة', 'printer', 'الطابق الأول · المحاسبة', 4),
        ('SC-103', 'ماسح المستندات', 'scanner', 'الأرشيف', 2),
        ('DS-104', 'شاشة المكتب 24 بوصة', 'display', 'الاستقبال', 1),
        ('UP-105', 'وحدة طاقة احتياطية', 'ups', 'غرفة الخوادم', 7),
        ('NW-106', 'مبدّل الشبكة الرئيسي', 'network', 'الطابق الثاني', 3),
        ('CM-107', 'كاميرا المدخل', 'camera', 'المدخل الشرقي', 2),
        ('AC-108', 'لوحة مفاتيح لاسلكية', 'accessory', 'المستودع', 1),
        ('PC-109', 'حاسوب الاستقبال', 'computer', 'الاستقبال', 2),
        ('PR-110', 'طابعة الملصقات', 'printer', 'المستودع', 2),
        ('DS-111', 'شاشة قاعة الاجتماعات', 'display', 'قاعة الاجتماعات', 4),
        ('PC-112', 'حاسوب الأرشيف', 'computer', 'الأرشيف', 1),
    ]
    assets = []
    for i, (code, name, kind, location, years) in enumerate(examples):
        purchase = today - timedelta(days=years * 366)
        asset = Asset(code=code, name=name, kind=kind, location=location, serial=f'TRAIN-{i+101:06d}',
                      purchased_on=purchase, warranty_end=purchase + timedelta(days=1095),
                      status='stored' if i == 7 else 'repair' if i == 2 else 'active',
                      assignee_id=employee.id if i in (0, 1, 2, 3, 4, 5, 8) else None)
        db.add(asset)
        db.flush()
        db.add(AssetEvent(asset_id=asset.id, actor_id=manager.id, note='إضافة أصل تدريبي وهمي.', at=now - timedelta(days=45)))
        assets.append(asset)
    incidents = [
        (0, 'بطء عند تشغيل الحاسوب', 'يستغرق فتح البرامج وقتًا طويلًا صباحًا.', 'normal', 'resolved'),
        (1, 'استبدال الخرطوشة السوداء', 'ظهرت خطوط بيضاء على الفواتير عند الطباعة.', 'normal', 'resolved'),
        (0, 'انطفاء الحاسوب عند العمل', 'انطفأ الجهاز مرتين أثناء تحرير جدول البيانات.', 'high', 'resolved'),
        (3, 'ضعف إضاءة الشاشة', 'يتغير سطوع الشاشة دون تغيير الإعدادات.', 'low', 'resolved'),
        (8, 'لا يعمل منفذ سماعة الرأس', 'تعمل السماعة على جهاز آخر فقط.', 'normal', 'resolved'),
        (4, 'تنبيه متكرر من وحدة الطاقة', 'تصدر الوحدة صفيرًا حتى بعد عودة الكهرباء.', 'high', 'in_progress'),
        (2, 'تعذّر مسح المستندات', 'يتوقف المسح قبل اكتمال المستند الأول.', 'normal', 'in_progress'),
        (5, 'انقطاع الشبكة في المكتب', 'تعذّر الوصول إلى المجلد المشترك من مكتب المحاسبة.', 'urgent', 'new'),
        (0, 'توقف برنامج المحاسبة', 'يتوقف البرنامج عند فتح التقرير الشهري. أحتاج إلى مراجعة الجهاز.', 'high', 'in_progress'),
        (1, 'الطابعة لا تسحب الورق', 'لا تسحب الطابعة الورق من الدرج الأول رغم امتلائه. جرّبت تغيير الورق دون نتيجة.', 'normal', 'new'),
    ]
    for i, (index, subject, body, priority, state) in enumerate(incidents):
        started = now - timedelta(hours=(10-i)**2, minutes=8)
        ended = started + timedelta(minutes=50 + 55*i) if state == 'resolved' else None
        ticket = Ticket(subject=subject, description=body, status=state, priority=priority, asset_id=assets[index].id,
                        owner_id=employee.id, technician_id=None if state == 'new' else tech.id, created_at=started, resolved_at=ended)
        db.add(ticket)
        db.flush()
        db.add(AssetEvent(at=started, asset_id=assets[index].id, actor_id=employee.id, note=f'تذكرة تدريبية: {subject}'))
        db.add(TicketEvent(at=started, ticket_id=ticket.id, actor_id=employee.id, kind='opened', message='فُتحت التذكرة عبر المتصفح.'))
        if state != 'new':
            db.add(TicketEvent(at=started + timedelta(minutes=16), ticket_id=ticket.id, actor_id=tech.id, kind='change', message='استلام التذكرة وبدء العمل عليها.'))
        if ended:
            db.add(TicketEvent(at=ended, ticket_id=ticket.id, actor_id=tech.id, kind='change', message='حُلّت المشكلة.'))
        elif state == 'in_progress':
            db.add(TicketEvent(at=started + timedelta(minutes=23), ticket_id=ticket.id, actor_id=tech.id, kind='comment', message='أراجع المشكلة الآن. هل يمكنك تحديد الوقت المناسب لفحص الجهاز؟'))
    for sku, name, category, amount, floor, used in [('TN-01', 'خرطوشة أسود', 'toner', 6, 3, 4), ('TN-02', 'خرطوشة أزرق', 'toner', 4, 2, 1), ('SP-01', 'بطارية وحدة طاقة', 'part', 1, 2, 0)]:
        item = StockItem(sku=sku, name=name, category=category, quantity=amount-used, minimum=floor)
        db.add(item)
        db.flush()
        db.add(Movement(item_id=item.id, delta=amount, note='رصيد تدريب', actor_id=manager.id, at=now - timedelta(days=20)))
        if used:
            db.add(Movement(item_id=item.id, asset_id=assets[1].id, delta=-used, note='صرف تجريبي', actor_id=tech.id, at=now - timedelta(days=5)))
    for offset, task, idx in [(1, 'تنظيف بكرات التغذية', 1), (-2, 'فحص البطارية', 4), (7, 'مراجعة التهوية', 0)]:
        db.add(Maintenance(asset_id=assets[idx].id, technician_id=tech.id, description=task,
                           scheduled_on=today + timedelta(days=offset), remind_days=3))
    db.add(Announcement(author_id=manager.id, title='إعلان تدريبي · صيانة الشبكة', message='تُجرى صيانة تجريبية بعد نهاية يوم العمل.', through=today + timedelta(days=7)))
    audit(db, None, 'demo.initialized', 'training', 'بيانات تدريب وهمية فقط', origin='cli')
    db.commit()
