"""Fresh file-backed SQLite for every test; never access the operating database."""
from datetime import timedelta
from io import BytesIO
import secrets
from bs4 import BeautifulSoup
from fastapi.testclient import TestClient
from PIL import Image
import pytest
from sqlalchemy import select

from server.cli import initialize
from server.main import build_app
from server.models import Asset, User
from server.security import password_hash
from server.settings import Settings


class Browser:
    def __init__(self, client, store, passwords, ids):
        self.client = client
        self.store = store
        self.passwords = passwords
        self.ids = ids
        self.csrf = None

    def guest(self):
        self.client.cookies.clear()
        login = self.client.get('/login')
        assert login.status_code == 200
        return csrf_of(login)

    def login(self, role='admin'):
        csrf = self.guest()
        response = self.client.post('/login', data={'username': role, 'password': self.passwords[role], 'csrf': csrf})
        assert response.status_code == 303, response.text
        home = self.client.get('/')
        assert home.status_code == 200
        self.csrf = csrf_of(home)
        assert self.csrf != csrf
        return home

    def get(self, path, **kwargs):
        return self.client.get(path, **kwargs)

    def post(self, path, fields=None, *, status=303, **kwargs):
        response = self.client.post(path, data={'csrf': self.csrf, **(fields or {})}, **kwargs)
        assert response.status_code == status, (path, response.status_code, response.text[:1000])
        return response

    def issue_token(self, asset=1):
        result = self.post(f'/assets/{asset}/pair', status=200)
        return BeautifulSoup(result.text, 'html.parser').select_one('#device-token')['value']

    def ticket(self, image=False):
        files = {'image': ('support.png', png(), 'image/png')} if image else None
        res = self.post('/tickets', {'asset_id': '1', 'subject': 'حساب التدريب', 'description': 'مشكلة طباعة تجريبية', 'priority': 'high'}, files=files)
        return int(res.headers['location'].split('/')[-1])


def csrf_of(response):
    return BeautifulSoup(response.text, 'html.parser').select_one('input[name="csrf"]')['value']


def png():
    data = BytesIO()
    Image.new('RGB', (45, 35), '#285afe').save(data, format='PNG')
    return data.getvalue()


@pytest.fixture
def site(tmp_path):
    settings = Settings(tmp_path / 'private', polling=False)
    app = build_app(settings)
    store = app.state.store
    passwords = {name: secrets.token_urlsafe(23) for name in ('admin', 'tech', 'staff', 'other')}
    initialize(store, 'admin', 'مدير التدريب', passwords['admin'])
    with store.sessions() as db:
        for name, role in (('tech', 'technician'), ('staff', 'employee'), ('other', 'employee')):
            db.add(User(username=name, role=role, display_name='تجربة ' + name, password_hash=password_hash(passwords[name])))
        db.flush()
        ids = {u.username: u.id for u in db.scalars(select(User))}
        for index, (kind, owner) in enumerate((('computer', 'staff'), ('printer', 'other')), 1):
            db.add(Asset(code=f'AS-{index}', name=f'جهاز تدريب {index}', kind=kind, location='مختبر وهمي', status='active',
                         serial=f'FAKE-{index}', assignee_id=ids[owner], purchased_on=settings.today() - timedelta(days=2300),
                         warranty_end=settings.today() - timedelta(days=700)))
        db.commit()
    with TestClient(app, base_url=settings.base_url, follow_redirects=False) as client:
        yield Browser(client, store, passwords, ids)
