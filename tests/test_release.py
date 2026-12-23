"""Acceptance tests for persistence, recovery, and the desktop HTTP contract."""
import os
from pathlib import Path
from shutil import copy2
from subprocess import run
import sys
from datetime import timedelta
import re
import secrets

import requests
from sqlalchemy import select
from fastapi.testclient import TestClient

from client.core import Connection
from server.main import build_app
from server.models import Audit, Pairing, RemoteConsent, Ticket, TicketImage, User, WebSession
from server.settings import PACKAGE, Settings, utcnow
from .conftest import csrf_of, png


def test_real_agent_request_encoding_via_in_process_asgi(site, monkeypatch, tmp_path):
    """Replace only the wire transport. Exercise actual requests serialization and server parsing."""
    site.login()
    token = site.issue_token()
    site.post('/admin/announcements', {'title': 'تجربة', 'message': 'إعلان تدريب', 'through': site.store.settings.today().isoformat()})
    link = Connection(site.store.settings.base_url, token)
    image = tmp_path / 'training.png'
    image.write_bytes(png())
    site.client.cookies.clear()

    def asgi_send(session, request, **kwargs):
        assert session.trust_env is False
        assert kwargs['verify'] is True and kwargs['allow_redirects'] is False
        assert request.headers['Authorization'] == f'Bearer {token}'
        result = site.client.request(request.method, request.url, content=request.body, headers=dict(request.headers))
        response = requests.Response()
        response.status_code = result.status_code
        response._content = result.content
        response._content_consumed = True
        response.headers.update(result.headers)
        return response

    monkeypatch.setattr(requests.Session, 'send', asgi_send)
    announcements = link.heartbeat({'hostname': 'TRAINING-1', 'cpu_percent': 9.1, 'memory_percent': 55.0,
                                    'memory_gib': 32.0, 'disk_free_gib': 34.0, 'disk_total_gib': 128.0,
                                    'sent_mib': 12.55, 'received_mib': 20.7})
    assert announcements == [('تجربة', 'إعلان تدريب')]
    first = link.ticket('صوت المروحة', 'صوت مرتفع عند التشغيل', 'normal', image)
    second = link.ticket('الطباعة', 'تجربة بدون مرفق', 'high')
    with site.store.sessions() as db:
        assert db.get(Pairing, 1).hostname == 'TRAINING-1'
        assert db.get(Ticket, first).owner_id == site.ids['staff']
        assert db.get(TicketImage, first).image[:2] == bytes.fromhex('ffd8')
        assert not db.get(TicketImage, second)
        assert db.get(Ticket, second).asset_id == 1
        record = db.scalar(select(Audit).where(Audit.action == 'ticket.created').order_by(Audit.id.desc()))
        assert 'client=1;' in record.detail and token not in record.detail


def test_recover_copied_snapshot_and_revoke_live_authorizations(site, tmp_path):
    site.login('staff')
    ticket_id = site.ticket(image=True)
    site.login()
    token = site.issue_token()
    site.post('/assets/1/remote', {'remote_id': '000000002', 'manual': 'on'})
    site.post(f"/admin/users/{site.ids['tech']}/access", {'action': 'grant_remote'})
    site.post(f'/tickets/{ticket_id}/manage', {'technician_id': site.ids['tech'], 'status': 'in_progress', 'priority': 'normal'})
    site.login('tech')
    site.post(f'/remote/request/{ticket_id}')
    snapshot = site.store.backup()
    settings = Settings(tmp_path / 'recovered', polling=False)
    settings.data_dir.mkdir()
    copy2(snapshot, settings.sqlite_path)
    env = {**os.environ, 'SANAD_DATA': str(settings.data_dir), 'SANAD_BASE_URL': settings.base_url, 'SANAD_TIMEZONE': 'UTC'}
    env.pop('SANAD_DATABASE_URL', None)
    result = run([sys.executable, '-m', 'server.cli', 'after-restore'], env=env, cwd=PACKAGE.parent,
                 capture_output=True, check=True, text=True, timeout=60)
    assert 'pair devices again' in result.stdout
    restored = build_app(settings)
    with TestClient(restored, base_url=settings.base_url, follow_redirects=False) as browser:
        with restored.state.store.sessions() as db:
            assert db.scalar(select(WebSession)) is None
            assert db.get(RemoteConsent, 1).state == 'cancelled'
            assert not db.get(User, site.ids['tech']).can_remote
            assert db.get(Pairing, 1).token_hash is None
            assert db.scalar(select(Audit).where(Audit.action == 'database.restored'))
        assert browser.post('/api/client/tickets', data={'subject': 'تجربة'}, headers={'Authorization': 'Bearer ' + token}).status_code == 401
        form = {'csrf': csrf_of(browser.get('/login')), 'username': 'staff', 'password': site.passwords['staff']}
        assert browser.post('/login', data=form).status_code == 303
        assert browser.get(f'/tickets/{ticket_id}/image').headers['content-type'] == 'image/jpeg'
        assert browser.get('/admin').status_code == 403
    with site.store.sessions() as db:
        assert db.get(RemoteConsent, 1).state == 'pending' and db.get(Pairing, 1).token_hash


def test_real_app_restart_preserves_account_and_ticket(site):
    site.login('staff')
    number = site.ticket()
    cfg = site.store.settings
    with TestClient(build_app(cfg), base_url=cfg.base_url, follow_redirects=False) as fresh:
        csrf = csrf_of(fresh.get('/login'))
        result = fresh.post('/login', data={'username': 'staff', 'password': site.passwords['staff'], 'csrf': csrf},
                            headers={'Origin': cfg.base_url, 'Sec-Fetch-Site': 'same-origin'})
        assert result.status_code == 303
        assert 'حساب التدريب' in fresh.get(f'/tickets/{number}').text
        assert fresh.get('/admin/audit').status_code == 403


def test_badge_polling_does_not_extend_session(site):
    site.login()
    last = utcnow() - timedelta(minutes=44)
    with site.store.sessions() as db:
        db.scalar(select(WebSession).where(WebSession.user_id == site.ids['admin'])).last_seen = last
        db.commit()
    assert site.get('/alerts/count').status_code == 200
    with site.store.sessions() as db:
        assert db.scalar(select(WebSession).where(WebSession.user_id == site.ids['admin'])).last_seen == last


def test_all_ui_resources_are_local():
    static = PACKAGE / 'static'
    for path in (PACKAGE / 'templates').glob('*.html'):
        markup = path.read_text(encoding='utf-8')
        assert not re.search(r'(?:src|href)=["\'](?:https?:|//)', markup)
        assert '<script>' not in markup
    fonts = (static / 'fonts.css').read_text(encoding='utf-8')
    urls = re.findall(r'url\(([^)]*)\)', fonts)
    assert len(urls) >= 2
    for font in urls:
        assert (static / font.strip('"\'')).is_file()
    assert (static / 'app.css').stat().st_size > 5000
    assert (static / 'fonts' / 'DejaVuSans.ttf').is_file()


def test_technician_cannot_change_another_technicians_assigned_work(site):
    site.login('staff')
    number = site.ticket()
    site.login()
    password = secrets.token_urlsafe(20)
    site.post('/admin/users', {'username': 'alternate', 'display_name': 'فني بديل', 'role': 'technician', 'password': password})
    with site.store.sessions() as db:
        second = db.scalar(select(User.id).where(User.username == 'alternate'))
    change = {'technician_id': second, 'status': 'in_progress', 'priority': 'high'}
    site.post(f'/tickets/{number}/manage', change)
    site.login('tech')
    site.post(f'/tickets/{number}/manage', {**change, 'technician_id': site.ids['tech']}, status=403)
    with site.store.sessions() as db:
        assert db.get(Ticket, number).technician_id == second
