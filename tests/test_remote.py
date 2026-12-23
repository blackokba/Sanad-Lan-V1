"""Validate consent and the URI response only; no remote application is opened."""
from datetime import timedelta
from sqlalchemy import select

from server.models import Audit, RemoteConsent
from server.settings import utcnow


def prepare(site):
    site.login('staff')
    number = site.ticket()
    site.login()
    site.post('/assets/1/remote', {'remote_id': '000000001'}, status=422)
    site.post('/assets/1/remote', {'remote_id': '000000001', 'manual': 'on'})
    site.post(f'/tickets/{number}/manage', {'technician_id': site.ids['tech'], 'status': 'in_progress', 'priority': 'normal'})
    site.post(f'/remote/request/{number}', status=403)
    site.login('tech')
    site.post(f'/remote/request/{number}', status=403)
    site.login()
    site.post(f"/admin/users/{site.ids['tech']}/access", {'action': 'grant_remote'})
    site.login('tech')
    site.post(f'/remote/request/{number}')
    return number


def test_only_employee_can_approve_and_handoff_is_consumed_once(site):
    number = prepare(site)
    site.post('/remote/1/launch', status=409)
    site.post('/remote/1/decision', {'decision': 'approve'}, status=403)
    site.login('other')
    site.post('/remote/1/decision', {'decision': 'approve'}, status=403)
    site.login('staff')
    assert 'أوافق' in site.get(f'/tickets/{number}').text
    site.post('/remote/1/decision', {'decision': 'approve'})
    site.post('/remote/1/launch', status=403)
    site.login('tech')
    assert '000000001' not in site.get(f'/tickets/{number}').text
    response = site.post('/remote/1/launch')
    assert response.headers['location'] == 'rustdesk://connection/new/000000001'
    site.post('/remote/1/launch', status=409)
    site.post('/remote/1/finish', {'outcome': 'إحالة تجريبية فقط، لم نفتح التطبيق.'})
    with site.store.sessions() as db:
        events = set(db.scalars(select(Audit.action)))
        assert {'remote.requested', 'remote.approved', 'remote.launched', 'remote.closed', 'remote.rejected'} <= events
        assert db.get(RemoteConsent, 1).state == 'closed'


def test_denial_and_withdrawal_prevent_handoff(site):
    number = prepare(site)
    site.login('staff')
    site.post('/remote/1/decision', {'decision': 'deny'})
    site.login('tech')
    site.post('/remote/1/launch', status=409)
    site.post(f'/remote/request/{number}')
    site.login('staff')
    site.post('/remote/2/decision', {'decision': 'approve'})
    site.post('/remote/2/cancel')
    site.login('tech')
    site.post('/remote/2/launch', status=409)


def test_expiration_and_grant_revocation(site):
    number = prepare(site)
    site.login('staff')
    site.post('/remote/1/decision', {'decision': 'approve'})
    with site.store.sessions() as db:
        db.get(RemoteConsent, 1).valid_until = utcnow() - timedelta(seconds=5)
        db.commit()
    site.login('tech')
    site.post('/remote/1/launch', status=409)
    assert 'انتهت المهلة' in site.get(f'/tickets/{number}').text
    site.post(f'/remote/request/{number}')
    site.login()
    site.post(f"/admin/users/{site.ids['tech']}/access", {'action': 'revoke_remote'})
    with site.store.sessions() as db:
        assert db.get(RemoteConsent, 2).state == 'cancelled'
    site.login('tech')
    site.post('/remote/2/launch', status=403)
