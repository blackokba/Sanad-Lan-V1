from datetime import timedelta
import secrets
import pytest
from sqlalchemy import select

from client.core import ClientError, Connection, validate_site
from server.models import Pairing, Ticket
from server.services.printers import instances, percentage, private_address
from server.settings import utcnow
from .conftest import png


def sample():
    return {'hostname': 'TRAINING-PC', 'cpu_percent': 18.2, 'memory_percent': 52.8,
            'memory_gib': 16.0, 'disk_free_gib': 10.0, 'disk_total_gib': 256.0,
            'sent_mib': 210.2, 'received_mib': 120.9}


def test_pairing_heartbeat_and_announcement(site):
    site.login()
    site.post('/admin/announcements', {'title': 'تنبيه التدريب', 'message': 'العودة بعد الظهر', 'through': str(site.store.settings.today())})
    token = site.issue_token()
    headers = {'Authorization': 'Bearer ' + token}
    url = '/api/client/heartbeat'
    assert site.client.post(url, json=sample()).status_code == 401
    assert site.client.post(url, json={**sample(), 'command': 'ignored'}, headers=headers).status_code == 422
    assert site.client.post(url, json={**sample(), 'disk_free_gib': 600}, headers=headers).status_code == 422
    result = site.client.post(url, json=sample(), headers=headers)
    assert result.status_code == 200
    assert result.json() == {'announcements': [{'id': 1, 'title': 'تنبيه التدريب', 'message': 'العودة بعد الظهر'}]}
    assert 'مساحة القرص منخفضة' in site.get('/alerts').text
    with site.store.sessions() as db:
        row = db.get(Pairing, 1)
        assert row.token_hash != token and row.hostname == 'TRAINING-PC'
        row.last_seen = utcnow() - timedelta(minutes=6)
        db.commit()
    assert 'الجهاز غير متصل' in site.get('/alerts').text
    site.post('/admin/announcements/1/end')
    result = site.client.post(url, json={**sample(), 'disk_free_gib': 80.0}, headers=headers)
    assert result.json() == {'announcements': []} and site.get('/alerts/count').json()['count'] == 0
    assert 'TRAINING-PC' in site.get('/assets/1').text


def test_client_ticket_bound_to_owner_and_rotatable_token(site):
    site.login()
    first = site.issue_token()
    second = site.issue_token()
    assert first != second
    endpoint = '/api/client/tickets'
    form = {'subject': 'بلاغ من العميل', 'description': 'بلاغ تجريبي من عميل الدعم', 'priority': 'urgent'}
    headers = {'Authorization': 'Bearer ' + second}
    assert site.client.post(endpoint, data=form, headers={'Authorization': 'Bearer ' + first}).status_code == 401
    assert site.client.post(endpoint, data={**form, 'asset_id': 2}, headers=headers).status_code == 422
    response = site.client.post(endpoint, data=form, files={'image': ('support.png', png())}, headers=headers)
    assert response.status_code == 201
    with site.store.sessions() as db:
        row = db.get(Ticket, response.json()['id'])
        assert row.owner_id == site.ids['staff'] and row.asset_id == 1
    site.post('/assets/1/revoke')
    assert site.client.post(endpoint, data=form, headers=headers).status_code == 401
    site.client.cookies.clear()
    assert site.get('/admin', headers=headers).status_code == 303


def test_changing_asset_assignment_revokes_client(site):
    site.login()
    token = site.issue_token()
    day = site.store.settings.today()
    site.post('/assets/1/edit', {'kind': 'computer', 'code': 'AS-1', 'serial': 'FAKE-1', 'name': 'حاسوب التدريب',
                                'assignee_id': site.ids['other'], 'status': 'active', 'location': 'غرفة الاختبار',
                                'purchased_on': str(day), 'warranty_end': str(day)})
    assert site.client.post('/api/client/heartbeat', json=sample(), headers={'Authorization': 'Bearer ' + token}).status_code == 401


def test_client_requires_trusted_origin_and_displays_only_text(monkeypatch):
    for address in ('http://site.invalid', 'file:///var', 'https://site.invalid/home', 'https://person@site.invalid'):
        with pytest.raises(ClientError):
            validate_site(address)
    link = Connection('https://support.invalid/', secrets.token_urlsafe(40))
    monkeypatch.setattr(link, '_post', lambda *args, **kwargs: {'announcements': [{'title': 'تنبيه', 'message': 'رسالة نصية'}], 'unknown': 'not an action'})
    assert link.heartbeat(sample()) == [('تنبيه', 'رسالة نصية')]
    with pytest.raises(ClientError):
        link.ticket('', '', 'normal')


def test_read_only_printer_configuration_without_any_network_contact(site, monkeypatch):
    monkeypatch.delenv('SANAD_SNMP_2', raising=False)
    site.login()
    data = {'address': '192.168.33.21', 'device_index': 1, 'tray_index': 1, 'supply_index': 1}
    site.post('/printers/1/config', data, status=422)
    site.post('/printers/2/config', {**data, 'address': '127.0.0.1'}, status=422)
    site.post('/printers/2/config', data)
    site.post('/printers/2/read')
    view = site.get('/printers')
    assert 'إعداد القراءة ناقص' in view.text and 'غير متاح' in view.text
    site.post('/printers/2/config', {'action': 'remove'})
    assert 'غير مُعدّة' in site.get('/printers').text


def test_printer_mib_calculations():
    assert percentage(18, 60) == 30
    assert percentage(0, 40) == 0
    for level, total in [(None, 50), (10, None), (-3, 80), (0, 0), (110, 100)]:
        assert percentage(level, total) is None
    oids = instances(2, 3, 5)
    assert oids[1].endswith('.9.2.3') and oids[3].endswith('.10.2.5')
    for candidate in ('192.0.2.2', '10.0.0.255', 'localhost', '0.0.0.0'):
        with pytest.raises(ValueError):
            private_address(candidate)
