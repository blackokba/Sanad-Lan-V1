"""Opaque server sessions, synchronizer CSRF tokens and durable login buckets."""
from datetime import timedelta
import hashlib
import re
import secrets

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request
from sqlalchemy import case, delete, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from .common import source
from .database import get_db
from .models import LoginWindow, User, WebSession
from .settings import utcnow

HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2, type=Type.ID)
DUMMY = HASHER.hash(secrets.token_urlsafe(32))
SESSION_LIFE = 10 * 3600
IDLE = timedelta(minutes=45)
WINDOW = timedelta(minutes=15)
ACCOUNT_LIMIT = 7
SOURCE_LIMIT = 35


def digest(value: str) -> str:
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def username(value: str) -> str:
    value = value.strip().lower()
    if not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{2,47}', value):
        raise ValueError('اسم المستخدم من 3 إلى 48 محرفًا إنجليزيًا أو رقمًا دون مسافات.')
    return value


def password_hash(value: str) -> str:
    if not isinstance(value, str) or not 12 <= len(value) <= 200 or not value.strip():
        raise ValueError('اختر كلمة مرور من 12 إلى 200 محرف غير فارغة.')
    return HASHER.hash(value)


def verify(user: User | None, password: str) -> bool:
    encoded = user.password_hash if user else DUMMY
    try:
        ok = HASHER.verify(encoded, password[:201])
    except (VerificationError, InvalidHashError):
        return False
    return bool(ok and user and user.active and len(password) <= 200)


def reserve_attempt(db, request, name):
    """Atomically reserve a slot per source and per account, independent of cookies."""
    now = utcnow()
    cutoff = now - WINDOW
    scopes = ((digest('ip:' + source(request)), SOURCE_LIMIT), (digest('name:' + name), ACCOUNT_LIMIT))
    dialect_insert = sqlite_insert if db.get_bind().dialect.name == 'sqlite' else pg_insert
    for key, maximum in scopes:
        old = LoginWindow.started_at <= cutoff
        stmt = dialect_insert(LoginWindow).values(bucket=key, attempts=1, started_at=now)
        stmt = stmt.on_conflict_do_update(index_elements=['bucket'], set_={
            'attempts': case((old, 1), else_=LoginWindow.attempts + 1),
            'started_at': case((old, now), else_=LoginWindow.started_at),
        })
        count = db.execute(stmt.returning(LoginWindow.attempts)).scalar_one()
        if count > maximum:
            db.commit()
            raise HTTPException(429, 'تجاوزت حدّ محاولات الدخول. انتظر 15 دقيقة قبل المحاولة مجددًا.', headers={'Retry-After': '900'})
    db.commit()
    return [key for key, _ in scopes]


def release_success(db, keys):
    # Refund this successful reservation only; previous failed attempts remain counted.
    db.execute(update(LoginWindow).where(LoginWindow.bucket.in_(keys), LoginWindow.attempts > 0)
               .values(attempts=LoginWindow.attempts - 1))


def create_session(db, user_id=None):
    now = utcnow()
    token = secrets.token_urlsafe(32)
    lifetime = SESSION_LIFE if user_id is not None else 900
    row = WebSession(digest=digest(token), user_id=user_id, csrf=secrets.token_urlsafe(32),
                     created_at=now, last_seen=now, expires_at=now + timedelta(seconds=lifetime))
    db.add(row)
    db.execute(delete(WebSession).where(WebSession.expires_at <= now))
    db.execute(delete(LoginWindow).where(LoginWindow.started_at < now - timedelta(days=2)))
    return token, row


def set_cookie(response, settings, token, *, guest=False):
    response.set_cookie(settings.cookie_name, token, max_age=900 if guest else SESSION_LIFE,
                        path='/', secure=settings.secure, httponly=True, samesite='lax')
    return response


def get_session(request, db):
    token = request.cookies.get(request.app.state.settings.cookie_name, '')
    if not re.fullmatch(r'[A-Za-z0-9_-]{43}', token):
        return None
    session = db.get(WebSession, digest(token))
    now = utcnow()
    if not session:
        return None
    if session.expires_at <= now or session.last_seen < now - IDLE or (session.user_id and not session.user.active):
        db.delete(session)
        db.commit()
        return None
    # Automated badge updates must not extend a user's idle session.
    if session.user_id and request.url.path != '/alerts/count' and now - session.last_seen > timedelta(minutes=1):
        session.last_seen = now
        db.commit()
    request.state.csrf = session.csrf
    request.state.web_session = session
    return session


async def read_form(request):
    # Closing the form is the responsibility of the dependency that owns it.
    form = await request.form(max_files=1, max_fields=24, max_part_size=32768)
    if len(form) != len(form.multi_items()):
        await form.close()
        raise HTTPException(400, 'تم إرسال حقل مكرر.')
    request.state.form = form
    return form


async def protected_form(request: Request):
    if request.method == 'GET':
        yield
        return
    origin = request.headers.get('origin')
    if (origin and origin != request.app.state.settings.base_url) or request.headers.get('sec-fetch-site') == 'cross-site':
        raise HTTPException(403, 'مصدر الطلب غير مقبول.')
    form = await read_form(request)
    try:
        token = form.get('csrf')
        expected = getattr(request.state, 'csrf', '')
        if not expected or not isinstance(token, str) or not token.isascii() or not secrets.compare_digest(expected, token):
            raise HTTPException(403, 'رمز حماية النموذج غير صالح. أعد فتح الصفحة من الموقع.')
        yield
    finally:
        await form.close()


def login_session(request: Request, db: Session = Depends(get_db)):
    row = get_session(request, db)
    if not row or row.user_id:
        raise HTTPException(403, 'أعد فتح صفحة الدخول للحصول على جلسة جديدة.')
    return row


def identify(request: Request, db: Session = Depends(get_db)):
    row = get_session(request, db)
    if not row or not row.user_id:
        if request.method != 'GET':
            raise HTTPException(401, 'انتهت الجلسة. سجّل الدخول من جديد.')
        target = '/login'
        match = re.fullmatch(r'/assets/([1-9][0-9]{0,8})', request.url.path)
        if match:
            target += '?asset=' + match.group(1)
        raise HTTPException(303, headers={'Location': target})
    request.state.user = row.user
    request.state.user_id = row.user_id
    return row.user


def browser(user: User = Depends(identify), _form=Depends(protected_form)):
    return user


def staff(user: User = Depends(browser)):
    if not user.staff:
        raise HTTPException(403, 'هذه الصفحة مخصصة لفريق الدعم فقط.')
    return user


def admin(user: User = Depends(browser)):
    if user.role != 'admin':
        raise HTTPException(403, 'هذه الصفحة مخصصة للمدير فقط.')
    return user


def remote_technician(user: User = Depends(browser)):
    if not user.remote_allowed:
        raise HTTPException(403, 'يلزم حساب فني لديه تفويض صريح للدعم عن بُعد.')
    return user
