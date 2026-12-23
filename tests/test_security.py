"""Permission tests issue real HTTP requests; missing navigation is not a security check."""
from datetime import timedelta
import secrets
import sqlite3

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select

from server.cli import initialize
from server.main import build_app
from server.models import Audit, User, WebSession
from server.security import ACCOUNT_LIMIT, digest, password_hash
from server.settings import Settings, utcnow
from .conftest import csrf_of


def test_employee_is_denied_every_administration_page(site):
    home = site.login('staff')
    assert '/admin/' not in home.text
    for path in ('/admin', '/admin/users', '/admin/backup', '/admin/announcements', '/admin/audit',
                 '/assets/new', '/assets/1/edit', '/stock', '/maintenance', '/printers', '/reports',
                 '/reports/pdf', '/reports/csv', '/alerts', '/alerts/count'):
        response = site.get(path, headers={'X-Role': 'admin', 'X-User-Id': str(site.ids['admin'])})
        assert response.status_code == 403, path
    assert site.get('/admin/users?role=admin').status_code == 403


def test_employee_cannot_post_management_actions_even_with_own_valid_csrf(site):
    site.login('staff')
    paths = ('/admin/users', '/admin/users/1/access', '/admin/announcements', '/admin/announcements/1/end',
             '/admin/backup', '/assets', '/assets/1/edit', '/assets/1/pair', '/assets/1/revoke', '/assets/1/remote',
             '/tickets/1/manage', '/printers/2/config', '/printers/2/read', '/stock', '/stock/1/movement',
             '/maintenance', '/maintenance/1/finish', '/remote/request/1', '/remote/1/launch')
    for path in paths:
        site.post(path, {'role': 'admin', 'user_id': site.ids['admin']}, status=403)
    with site.store.sessions() as db:
        assert db.scalar(select(func.count(User.id))) == 4
        assert db.scalar(select(func.count(Audit.id)).where(Audit.action.endswith('rejected'))) >= len(paths)


def test_technician_has_operational_not_admin_access(site):
    site.login('tech')
    for path in ('/admin', '/admin/users', '/admin/backup', '/admin/audit', '/admin/announcements'):
        assert site.get(path).status_code == 403
    for path in ('/stock', '/reports', '/maintenance', '/printers', '/tickets', '/assets'):
        assert site.get(path).status_code == 200
    site.post('/printers/2/config', status=403)
    site.post('/remote/request/1', status=403)


def test_anonymous_redirect_and_session_rotation(site):
    assert site.get('/admin').headers['location'] == '/login'
    login = site.get('/login')
    csrf = csrf_of(login)
    old = site.client.cookies.get('sanad-local')
    site.post('/login', {'username': 'staff', 'password': site.passwords['staff'], 'csrf': csrf})
    current = site.client.cookies.get('sanad-local')
    assert current and current != old
    with site.store.sessions() as db:
        assert db.get(WebSession, digest(old)) is None
        assert db.get(WebSession, digest(current)).user_id == site.ids['staff']
    site.csrf = csrf_of(site.get('/'))
    site.post('/logout')
    site.client.cookies.set('sanad-local', current)
    assert site.get('/assets').status_code == 303


def test_idle_session_expires_on_server(site):
    site.login()
    with site.store.sessions() as db:
        row = db.get(WebSession, digest(site.client.cookies.get('sanad-local')))
        row.last_seen = utcnow() - timedelta(hours=1)
        db.commit()
    assert site.get('/admin').headers['location'] == '/login'


def test_csrf_on_login_actions_and_logout(site):
    site.guest()
    site.post('/login', {'username': 'staff', 'password': site.passwords['staff'], 'csrf': 'invalid'}, status=403)
    site.login()
    site.post('/admin/backup', {'csrf': ''}, status=403)
    site.post('/logout', {'csrf': 'غير صالح'}, status=403)
    site.post('/logout', headers={'Origin': 'https://elsewhere.invalid'}, status=403)
    old_token = site.csrf
    site.login('staff')
    site.post('/tickets', {'csrf': old_token}, status=403)
    assert site.get('/').status_code == 200


def test_login_buckets_survive_guest_cookie_changes_and_app_restart(site):
    for index in range(ACCOUNT_LIMIT):
        token = site.guest()
        site.post('/login', {'username': 'STAFF', 'password': secrets.token_urlsafe(16), 'csrf': token},
                  headers={'X-Forwarded-For': f'192.0.2.{index+1}'}, status=401)
    with TestClient(build_app(site.store.settings), base_url=site.store.settings.base_url, follow_redirects=False) as other:
        csrf = csrf_of(other.get('/login'))
        result = other.post('/login', data={'username': 'staff', 'password': site.passwords['staff'], 'csrf': csrf})
        assert result.status_code == 429 and result.headers['retry-after'] == '900'


def test_salts_are_unique_and_second_init_is_refused(site):
    sample = secrets.token_urlsafe(21)
    one, two = password_hash(sample), password_hash(sample)
    assert one.startswith('$argon2id$') and one != two
    with pytest.raises(ValueError):
        password_hash('')
    with pytest.raises(ValueError):
        initialize(site.store, 'another', 'مدير إضافي', sample)


def test_admin_creation_password_change_and_disable(site):
    site.login()
    admin_cookie = site.client.cookies.get('sanad-local')
    admin_token = site.csrf
    pwd = secrets.token_urlsafe(19)
    site.post('/admin/users', {'username': 'tester', 'display_name': 'حساب مؤقت', 'role': 'employee', 'password': pwd, 'can_remote': 'on'})
    with site.store.sessions() as db:
        person = db.scalar(select(User).where(User.username == 'tester'))
        assert not person.can_remote and pwd not in person.password_hash
        uid = person.id
    site.passwords['tester'] = pwd
    site.login('tester')
    new = secrets.token_urlsafe(19)
    site.post('/account/password', {'current_password': pwd, 'password': new, 'confirm': new})
    assert site.get('/').status_code == 303
    site.passwords['tester'] = new
    site.login('tester')
    employee_cookie = site.client.cookies.get('sanad-local')
    site.client.cookies.clear()
    site.client.cookies.set('sanad-local', admin_cookie)
    site.csrf = admin_token
    site.post(f'/admin/users/{uid}/access', {'action': 'disable'})
    site.client.cookies.clear()
    site.client.cookies.set('sanad-local', employee_cookie)
    assert site.get('/account').status_code == 303


def test_secure_cookies_origin_and_headers(tmp_path):
    with pytest.raises(ValueError):
        Settings(tmp_path, base_url='http://lan.invalid')
    config = Settings(tmp_path, 'https://sanad.invalid', polling=False)
    app = build_app(config)
    initialize(app.state.store, 'owner', 'المدير', secrets.token_urlsafe(22))
    with TestClient(app, base_url=config.base_url) as client:
        page = client.get('/login')
        cookie = page.headers['set-cookie']
        assert '__Host-sanad=' in cookie and 'HttpOnly' in cookie and 'Secure' in cookie and 'SameSite=lax' in cookie
        assert "frame-ancestors 'none'" in page.headers['content-security-policy']
        assert page.headers['x-content-type-options'] == 'nosniff'
        assert client.get('/login', headers={'Host': 'wrong.invalid'}).status_code == 400


def test_backup_is_a_readable_snapshot_with_images_but_no_live_sessions(site):
    site.login('staff')
    site.ticket(image=True)
    site.login()
    site.post('/admin/backup', status=200)
    files = list((site.store.settings.data_dir / 'backups').glob('*.db'))
    assert len(files) == 1
    conn = sqlite3.connect(files[0].as_uri() + '?mode=ro', uri=True)
    try:
        assert conn.execute('PRAGMA integrity_check').fetchone() == ('ok',)
        assert conn.execute('SELECT count(*) FROM web_sessions').fetchone() == (0,)
        assert conn.execute('SELECT length(image) FROM ticket_images').fetchone()[0] > 100
    finally:
        conn.close()
    assert site.get('/admin/backup').status_code == 200
