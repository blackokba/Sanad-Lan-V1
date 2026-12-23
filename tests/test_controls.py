"""Supplemental tests for configuration boundaries and audited consent."""
import asyncio
import secrets

from pysnmp.proto.rfc1902 import Integer32, TimeTicks
from pysnmp.proto.rfc1905 import NoSuchInstance
import pytest
from sqlalchemy import select

from server.models import Audit, Printer, RemoteConsent, User
from server.services import printers
from server.settings import PACKAGE, Settings
from .test_remote import prepare


def test_database_storage_cannot_be_inside_public_static_files():
    with pytest.raises(ValueError, match='private'):
        Settings(PACKAGE / 'static' / 'nested-data')
    with pytest.raises(ValueError, match='private'):
        Settings(PACKAGE / 'static' / '..' / 'static')


def test_support_grant_cannot_be_preassigned_to_a_disabled_account(site):
    site.login()
    url = f"/admin/users/{site.ids['tech']}/access"
    site.post(url, {'action': 'grant_remote'})
    site.post(url, {'action': 'disable'})
    site.post(url, {'action': 'grant_remote'}, status=422)
    site.post(url, {'action': 'enable'})
    with site.store.sessions() as db:
        tech = db.get(User, site.ids['tech'])
        assert tech.active and not tech.can_remote
    log = site.get('/admin/audit?remote=true')
    assert 'منح تفويض الدعم' in log.text and 'سحب تفويض الدعم' in log.text


def test_password_change_invalidates_unused_approval(site):
    number = prepare(site)
    site.login('staff')
    site.post('/remote/1/decision', {'decision': 'approve'})
    fresh = secrets.token_urlsafe(21)
    site.post('/account/password', {'current_password': site.passwords['staff'], 'password': fresh, 'confirm': fresh})
    assert site.get(f'/tickets/{number}').status_code == 303
    site.login('tech')
    site.post('/remote/1/launch', status=409)
    with site.store.sessions() as db:
        assert db.get(RemoteConsent, 1).state == 'cancelled'
        assert db.scalar(select(Audit.id).where(Audit.action == 'remote.cancelled'))


def test_consent_views_and_configuration_denials_are_audited(site):
    number = prepare(site)
    site.login('staff')
    assert site.get(f'/tickets/{number}').status_code == 200
    site.post('/assets/1/remote', status=403)
    site.login()
    log = site.get('/admin/audit?remote=true')
    assert 'remote.viewed' in log.text and 'remote.rejected' in log.text
    assert '000000001' not in log.text
    with site.store.sessions() as db:
        view = db.scalar(select(Audit).where(Audit.action == 'remote.viewed'))
        assert view.actor_id == site.ids['staff'] and view.target == 'consent:1'


def test_printer_mib_fixtures_without_sending_network_packets(site, monkeypatch):
    """Exercise both polling paths with synthetic MIB values, not a hardware test."""
    site.login()
    site.post('/printers/2/config', {'address': '192.168.42.90', 'device_index': 2, 'tray_index': 4, 'supply_index': 3})
    secret = secrets.token_urlsafe(18)
    monkeypatch.setenv('SANAD_SNMP_2', secret)
    calls = []
    samples = iter((
        (TimeTicks(600), Integer32(7), Integer32(70), Integer32(30), Integer32(50)),
        (TimeTicks(900), Integer32(-3), Integer32(70), NoSuchInstance(), Integer32(80)),
        None,
    ))

    async def fixture_get(engine, credentials, target, context, *objects, **options):
        calls.append((target.transport_address, len(objects), options['lookupMib']))
        sample = next(samples)
        if sample is None:
            return 'test timeout', 0, 0, []
        return None, 0, 0, [(None, value) for value in sample]

    monkeypatch.setattr(printers, 'get_cmd', fixture_get)
    asyncio.run(printers.poll_all(site.store))
    with site.store.sessions() as db:
        row = db.get(Printer, 2)
        assert (row.state, row.toner, row.paper) == ('online', 10, 60)
        assert row.checked_at is not None
    assert 'انخفاض مستوى الحبر' in site.get('/alerts').text
    site.post('/printers/2/read')
    with site.store.sessions() as db:
        row = db.get(Printer, 2)
        assert (row.state, row.toner, row.paper) == ('online', None, None)
    assert 'انخفاض مستوى الحبر' not in site.get('/alerts').text
    site.post('/printers/2/read')
    assert 'تعذّر رصد الطابعة' in site.get('/alerts').text
    assert calls == [(('192.168.42.90', 161), 5, False)] * 3
    assert secret not in site.get('/printers').text and secret not in site.get('/admin/audit').text
