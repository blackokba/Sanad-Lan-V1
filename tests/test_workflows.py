from datetime import timedelta
from io import BytesIO
import secrets

from PIL import Image
from sqlalchemy import func, select

from server.demo import populate
from server.labels import KINDS
from server.models import Asset, AssetEvent, StockItem, Ticket, TicketEvent
from server.services.analytics import build_summary, cell
from .conftest import csrf_of


def asset_fields(site, **changes):
    info = {'name': 'جهاز جديد', 'serial': 'demo-unit-3', 'location': 'وحدة التدريب', 'kind': 'display',
            'code': 'DS-3', 'status': 'active', 'assignee_id': site.ids['staff'],
            'purchased_on': str(site.store.settings.today() - timedelta(days=3)), 'warranty_end': str(site.store.settings.today())}
    return {**info, **changes}


def test_eight_asset_categories_and_real_change_history(site):
    site.login()
    for num, kind in enumerate(KINDS):
        site.post('/assets', asset_fields(site, code=f'IT-{num}', kind=kind, serial=f'train-{num}'))
    site.post('/assets/3/edit', asset_fields(site, code='IT-0', kind='computer', serial='train-0', location='القاعة الغربية'))
    assert 'القاعة الغربية' in site.get('/assets/3').text
    assert 'IT-0' in site.get('/assets?kind=computer&q=IT-0').text
    assert site.get('/assets?kind=printer&q=IT-0').status_code == 200
    with site.store.sessions() as db:
        assert db.scalar(select(func.count(Asset.id))) == 10
        assert db.scalar(select(func.count(AssetEvent.id)).where(AssetEvent.asset_id == 3)) == 2


def test_validation_duplicate_serial_and_invalid_dates(site):
    site.login()
    site.post('/assets', asset_fields(site, serial='FAKE-1'), status=409)
    site.post('/assets', asset_fields(site, warranty_end='2000-01-01'), status=422)
    site.post('/assets', asset_fields(site, kind='unknown'), status=422)
    site.post('/assets', asset_fields(site, assignee_id=site.ids['tech']), status=422)
    assert site.get('/assets').status_code == 200


def test_qr_links_require_login_and_check_asset_assignment(site):
    guest = site.get('/assets/1')
    assert guest.status_code == 303 and guest.headers['location'] == '/login?asset=1'
    login = site.get(guest.headers['location'])
    response = site.post('/login', {'csrf': csrf_of(login), 'asset': '1', 'username': 'staff', 'password': site.passwords['staff']})
    assert response.headers['location'] == '/assets/1'
    assert 'AS-2' not in site.get('/assets').text
    file = site.get('/assets/1/qr.png')
    assert file.status_code == 200 and Image.open(BytesIO(file.content)).format == 'PNG'
    assert site.get('/assets/2/qr.png').status_code == 404
    assert site.get('/assets/2').status_code == 404
    site.csrf = csrf_of(site.get('/'))
    site.post('/tickets', {'asset_id': 2}, status=404)


def test_private_image_ticket_and_comments(site):
    site.login('staff')
    number = site.ticket(image=True)
    url = f'/tickets/{number}'
    image = site.get(url + '/image')
    assert Image.open(BytesIO(image.content)).format == 'JPEG'
    assert image.headers['content-type'] == 'image/jpeg'
    site.post(url + '/comment', {'message': '<b>تدريب</b>'})
    assert '&lt;b&gt;تدريب&lt;/b&gt;' in site.get(url).text
    site.login('other')
    assert site.get(url).status_code == site.get(url + '/image').status_code == 404
    assert 'حساب التدريب' not in site.get('/tickets').text
    site.post(url + '/comment', {'message': 'رد تجريبي'}, status=404)


def test_invalid_and_oversized_attachments_are_not_saved(site):
    site.login('staff')
    ticket = {'subject': 'الطابعة', 'description': 'ورق عالق في الطابعة', 'priority': 'normal'}
    site.post('/tickets', ticket, files={'image': ('file.jpg', b'Not an image', 'image/jpeg')}, status=422)
    site.post('/tickets', ticket, files={'image': ('file.png', b'X' * (4*1024*1024 + 1), 'image/png')}, status=413)
    site.post('/tickets', ticket, files={'image': ('file.png', b'X' * (5*1024*1024 + 1), 'image/png')}, status=413)
    with site.store.sessions() as db:
        assert db.scalar(select(func.count(Ticket.id))) == 0


def test_ticket_assignment_resolution_and_reports(site):
    site.login('staff')
    number = site.ticket()
    site.login('tech')
    manage = f'/tickets/{number}/manage'
    config = {'technician_id': site.ids['tech'], 'status': 'in_progress', 'priority': 'high'}
    site.post(manage, config)
    site.post(manage, {**config, 'status': 'resolved'})
    with site.store.sessions() as db:
        row = db.get(Ticket, number)
        assert row.status == 'resolved' and row.technician_id == site.ids['tech'] and row.resolved_at
        assert db.scalar(select(func.count(TicketEvent.id))) == 3
        row.created_at = row.resolved_at - timedelta(minutes=150)
        db.commit()
        summary = build_summary(db, site.store.settings.today())
        assert summary.mean_hours == 2.5 and summary.tables[0].rows[0][2] == 1
        assert len(summary.tables[2].rows) == 2
    assert '2.5' in site.get('/reports').text
    csv = site.get('/reports/csv')
    assert csv.content.startswith(b'\xef\xbb\xbf') and 'متوسط الحل' in csv.text
    pdf = site.get('/reports/pdf')
    assert pdf.content.startswith(b'%PDF-') and pdf.content.rstrip().endswith(b'%%EOF')
    assert cell('=1+1').startswith("'")
    site.post(manage, config)
    with site.store.sessions() as db:
        assert db.get(Ticket, number).resolved_at is None


def test_stock_movements_and_maintenance_reminders(site):
    site.login('tech')
    site.post('/stock', {'sku': 'T-1', 'name': 'حبر', 'category': 'toner', 'minimum': 2, 'quantity': 5})
    url = '/stock/1/movement'
    site.post(url, {'direction': 'out', 'amount': 3, 'asset_id': 1}, status=422)
    site.post(url, {'direction': 'out', 'amount': 3, 'asset_id': 2})
    site.post(url, {'direction': 'out', 'amount': 3, 'asset_id': 2}, status=409)
    assert 'انخفاض المخزون' in site.get('/alerts').text
    with site.store.sessions() as db:
        assert db.get(StockItem, 1).quantity == 2
        assert build_summary(db, site.store.settings.today()).toner_units == 3
    site.post(url, {'direction': 'in', 'amount': 2})
    assert site.get('/alerts/count').json()['count'] == 0
    site.post('/maintenance', {'asset_id': 1, 'description': 'تنظيف جهاز التدريب', 'scheduled_on': str(site.store.settings.today()),
                               'technician_id': site.ids['tech'], 'remind_days': 1})
    assert 'صيانة اليوم' in site.get('/alerts').text
    site.post('/maintenance/1/finish', {'result': 'تمت الصيانة'})
    site.post('/maintenance/1/finish', {'result': 'تمت الصيانة'}, status=409)
    assert site.get('/alerts/count').json()['count'] == 0
    assert 'تمت الصيانة' in site.get('/assets/1').text


def test_all_demo_pages_and_local_resources_render(tmp_path):
    from fastapi.testclient import TestClient
    from server.settings import Settings
    from server.main import build_app
    from server.cli import initialize
    config = Settings(tmp_path, polling=False)
    app = build_app(config)
    admin_password = secrets.token_urlsafe(20)
    initialize(app.state.store, 'demo.owner', 'حساب التدريب', admin_password)
    with app.state.store.sessions() as db:
        populate(db, config, secrets.token_urlsafe(18), secrets.token_urlsafe(20))
    with TestClient(app, base_url=config.base_url) as client:
        csrf = csrf_of(client.get('/login'))
        home = client.post('/login', data={'csrf': csrf, 'username': 'demo.owner', 'password': admin_password})
        assert 'بيانات تدريبية' in home.text
        assert 'بيانات تدريبية وهمية' in client.get('/reports/csv').text
        assert client.get('/reports/pdf').content.startswith(b'%PDF-')
        for path in ('/assets', '/assets/new', '/assets/1/edit', '/assets/1', '/tickets', '/tickets/9', '/tickets/new',
                     '/stock', '/maintenance', '/printers', '/reports', '/alerts', '/admin/users', '/admin/audit',
                     '/admin/backup', '/admin/announcements', '/account', '/static/app.css', '/static/fonts.css',
                     '/static/ui.js', '/static/icons.svg', '/static/fonts/ibm-plex-sans-arabic-arabic-400-normal.woff2'):
            assert client.get(path).status_code == 200, path
