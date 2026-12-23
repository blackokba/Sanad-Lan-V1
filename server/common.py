"""Form validation, rendering, and append-only application audit records."""
from datetime import date, timedelta
import re
from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import i18n, labels
from .models import Announcement, AssetEvent, Audit, User
from .settings import PACKAGE, OFFLINE_MINUTES, utcnow

TEMPLATES = Jinja2Templates(directory=str(PACKAGE / 'templates'))
TEMPLATES.env.globals.update(labels=labels)
LOCALIZED = {lang: i18n.templates(PACKAGE / 'templates', lang) for lang in i18n.WORDS}


def text(request: Request, name: str, limit: int, minimum: int = 1, *, multiline: bool = False) -> str:
    value = request.state.form.get(name, '')
    if not isinstance(value, str):
        raise HTTPException(422, 'حقل نصي غير صالح.')
    value = value.strip()
    if not minimum <= len(value) <= limit:
        raise HTTPException(422, f'أدخل قيمة بين {minimum} و{limit} محرفًا للحقل {name}.')
    if re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069]', value) or (not multiline and re.search(r'[\r\n\t]', value)):
        raise HTTPException(422, 'النص يحتوي على محارف تحكم غير مسموحة.')
    return value


def choice(request, name, allowed):
    value = text(request, name, 32)
    if value not in allowed:
        raise HTTPException(422, 'اختر قيمة من القائمة المتاحة.')
    return value


def number(request, name, lower=1, upper=2_147_483_647, *, optional=False):
    val = text(request, name, 10, 0)
    if not val and optional:
        return None
    if not val.isascii() or not val.isdigit() or not lower <= int(val) <= upper:
        raise HTTPException(422, f'أدخل عددًا صحيحًا بين {lower} و{upper} للحقل {name}.')
    return int(val)


def day(request, name):
    raw = text(request, name, 10, 10)
    try:
        value = date.fromisoformat(raw)
    except ValueError:
        raise HTTPException(422, 'تحقق من صحة التاريخ.') from None
    if not 1970 <= value.year <= 2200:
        raise HTTPException(422, 'سنة التاريخ خارج المجال المسموح.')
    return value


def code(request, name):
    value = text(request, name, 48).upper()
    if not re.fullmatch(r'[A-Z0-9][A-Z0-9._-]{0,47}', value):
        raise HTTPException(422, 'استخدم أحرفًا إنجليزية وأرقامًا وشرطات أو نقاطًا للمعرّف.')
    return value


def get_or_404(db, entity, record_id):
    if not 0 < record_id <= 2147483647:
        raise HTTPException(404, 'لم يُعثر على السجل.')
    item = db.get(entity, record_id)
    if item is None:
        raise HTTPException(404, 'لم يُعثر على السجل.')
    return item


def person(db, user_id, role):
    user = get_or_404(db, User, user_id)
    if not user.active or user.role != role:
        raise HTTPException(422, 'الحساب غير نشط أو لا يحمل الدور المطلوب.')
    return user


def people(db, role):
    return db.scalars(select(User).where(User.role == role, User.active.is_(True)).order_by(User.display_name)).all()


def notices(db, today):
    query = select(Announcement).where(Announcement.active.is_(True), Announcement.through >= today)
    return db.scalars(query.order_by(Announcement.id.desc()).limit(10)).all()


def source(request):
    return (request.client.host if request.client else 'local')[:96]


def audit(db: Session, request: Request | None, action: str, target: str, detail: str = '', *, actor=None, origin='system'):
    if request:
        actor = getattr(request.state, 'user_id', actor)
        origin = source(request)
        if getattr(request.state, 'agent_id', None):
            detail = f'client={request.state.agent_id}; {detail}'
    db.add(Audit(actor_id=actor, source=origin, action=action[:64], target=str(target)[:190], detail=detail[:1800]))


def history(db, asset_id, actor_id, note):
    if asset_id:
        db.add(AssetEvent(asset_id=asset_id, actor_id=actor_id, note=note))


def page(request, template, title, section='', *, http_status=200, **context):
    settings = request.app.state.settings
    now = utcnow()

    def stamp(value, seconds=False):
        pattern = '%Y-%m-%d %H:%M:%S' if seconds else '%Y-%m-%d %H:%M'
        return settings.localtime(value).strftime(pattern) if value else '—'

    lang = request.cookies.get('lang', 'ar')
    title = i18n.tr(title, lang)

    return LOCALIZED.get(lang, TEMPLATES).TemplateResponse(request=request, name=template, status_code=http_status, context={
        'title': title, 'section': section, 'user': getattr(request.state, 'user', None),
        'csrf': getattr(request.state, 'csrf', ''), 'stamp': stamp, 'today': settings.today(),
        'online_since': now - timedelta(minutes=OFFLINE_MINUTES), 'zone': settings.timezone_name,
        **context,
    })


def go(path):
    return RedirectResponse(path, status_code=303)
