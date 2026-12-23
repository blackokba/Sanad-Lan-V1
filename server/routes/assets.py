"""Inventory pages and QR codes with object-level checks on every read."""
from io import BytesIO
import re
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response
import qrcode
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..common import audit, choice, code, day, get_or_404, go, history, number, page, people, person, text
from ..database import get_db
from ..labels import ASSET_STATES, KINDS
from ..models import Asset, AssetEvent, Pairing, Printer, Ticket, User
from ..security import admin, browser, digest
from ..services.consents import cancel_related
from ..settings import utcnow

router = APIRouter(prefix='/assets')


def inventory(user):
    query = select(Asset)
    if not user.staff:
        query = query.where(Asset.assignee_id == user.id)
    return query


def visible_asset(db, user, asset_id):
    asset = get_or_404(db, Asset, asset_id)
    if not user.staff and asset.assignee_id != user.id:
        raise HTTPException(404, 'لم يُعثر على الأصل.')
    return asset


def fields(request, db):
    employee_id = number(request, 'assignee_id', optional=True)
    if employee_id:
        person(db, employee_id, 'employee')
    purchase, warranty = day(request, 'purchased_on'), day(request, 'warranty_end')
    if purchase > request.app.state.settings.today() or warranty < purchase:
        raise HTTPException(422, 'تحقق من تاريخ الشراء ونهاية الضمان.')
    return dict(code=code(request, 'code'), name=text(request, 'name', 100, 2),
                kind=choice(request, 'kind', KINDS), serial=text(request, 'serial', 100).upper(),
                location=text(request, 'location', 120), assignee_id=employee_id,
                purchased_on=purchase, warranty_end=warranty, status=choice(request, 'status', ASSET_STATES))


@router.get('')
def assets(request: Request, q: str = '', kind: str = '', status: str = '',
           user: User = Depends(browser), db: Session = Depends(get_db)):
    stmt = inventory(user)
    q = q.strip()[:90]
    if q:
        stmt = stmt.where(or_(*(field.icontains(q, autoescape=True) for field in (Asset.name, Asset.code, Asset.serial, Asset.location))))
    if kind in KINDS:
        stmt = stmt.where(Asset.kind == kind)
    if status in ASSET_STATES:
        stmt = stmt.where(Asset.status == status)
    return page(request, 'assets.html', 'الأصول', 'assets', rows=db.scalars(stmt.order_by(Asset.id.desc())).all(), q=q, kind=kind, status=status)


@router.get('/new')
def new_asset(request: Request, user: User = Depends(admin), db: Session = Depends(get_db)):
    return page(request, 'asset_form.html', 'إضافة أصل', 'assets', asset=None, employees=people(db, 'employee'))


@router.post('')
def create(request: Request, user: User = Depends(admin), db: Session = Depends(get_db)):
    asset = Asset(**fields(request, db))
    db.add(asset)
    db.flush()
    history(db, asset.id, user.id, f'تسجيل الأصل {asset.code} · {asset.location} · {ASSET_STATES[asset.status]}')
    audit(db, request, 'asset.created', f'asset:{asset.id}', asset.code)
    db.commit()
    return go(f'/assets/{asset.id}')


@router.get('/{asset_id}')
def detail(asset_id: int, request: Request, user: User = Depends(browser), db: Session = Depends(get_db)):
    asset = visible_asset(db, user, asset_id)
    events = db.scalars(select(AssetEvent).where(AssetEvent.asset_id == asset.id).order_by(AssetEvent.id.desc())).all() if user.staff else []
    tickets = select(Ticket).where(Ticket.asset_id == asset.id).order_by(Ticket.id.desc())
    if not user.staff:
        tickets = tickets.where(Ticket.owner_id == user.id)
    return page(request, 'asset.html', asset.name, 'assets', asset=asset, events=events,
                pairing=db.get(Pairing, asset.id) if user.staff else None,
                printer=db.get(Printer, asset.id) if user.staff else None, tickets=db.scalars(tickets).all())


@router.get('/{asset_id}/qr.png')
def qr(asset_id: int, request: Request, user: User = Depends(browser), db: Session = Depends(get_db)):
    asset = visible_asset(db, user, asset_id)
    target = f'{request.app.state.settings.base_url}/assets/{asset.id}'
    code_img = qrcode.make(target, box_size=9, border=4)
    buffer = BytesIO()
    code_img.save(buffer, format='PNG')
    return Response(buffer.getvalue(), media_type='image/png', headers={'Content-Disposition': f'inline; filename="asset-{asset.id}.png"'})


@router.get('/{asset_id}/edit')
def edit(asset_id: int, request: Request, user: User = Depends(admin), db: Session = Depends(get_db)):
    return page(request, 'asset_form.html', 'تعديل الأصل', 'assets', asset=get_or_404(db, Asset, asset_id), employees=people(db, 'employee'))


@router.post('/{asset_id}/edit')
def save(asset_id: int, request: Request, user: User = Depends(admin), db: Session = Depends(get_db)):
    asset = get_or_404(db, Asset, asset_id)
    data = fields(request, db)
    if data['kind'] != asset.kind or data['code'] != asset.code:
        raise HTTPException(409, 'المعرّف والنوع ثابتان. أخرج الأصل من الخدمة عند استبداله.')
    names = {'name': 'الاسم', 'serial': 'التسلسل', 'location': 'الموقع', 'assignee_id': 'رقم الموظف',
             'purchased_on': 'الشراء', 'warranty_end': 'الضمان', 'status': 'الحالة'}
    changes = []
    if any(data[key] != getattr(asset, key) for key in ('assignee_id', 'serial', 'status')):
        cancel_related(db, request, asset_id=asset.id)
        pair = db.get(Pairing, asset.id)
        if pair and pair.token_hash:
            pair.token_hash = None
            audit(db, request, 'client.revoked', f'asset:{asset.id}', 'تغيير تكليف الأصل أو حالته')
        if asset.remote_id:
            asset.remote_id = None
            audit(db, request, 'remote.removed', f'asset:{asset.id}', 'تغيير تكليف الأصل أو حالته أو الرقم التسلسلي')
    for field, title in names.items():
        before, after = getattr(asset, field), data[field]
        if before != after:
            changes.append(f'{title}: {ASSET_STATES.get(before, before) or "—"} ← {ASSET_STATES.get(after, after) or "—"}')
            setattr(asset, field, after)
    if changes:
        note = ' • '.join(changes)
        history(db, asset.id, user.id, note)
        audit(db, request, 'asset.updated', f'asset:{asset.id}', note)
    db.commit()
    return go(f'/assets/{asset.id}')


@router.post('/{asset_id}/pair')
def pair_device(asset_id: int, request: Request, user: User = Depends(admin), db: Session = Depends(get_db)):
    asset = get_or_404(db, Asset, asset_id)
    if asset.kind != 'computer' or asset.status != 'active' or not asset.assignee_id:
        raise HTTPException(409, 'يلزم حاسوب نشط مكلّف به موظف.')
    person(db, asset.assignee_id, 'employee')
    token = secrets.token_urlsafe(40)
    old = db.get(Pairing, asset.id)
    if old:
        db.delete(old)
        db.flush()
    db.add(Pairing(asset_id=asset.id, employee_id=asset.assignee_id, token_hash=digest(token), created_at=utcnow()))
    audit(db, request, 'client.paired', f'asset:{asset.id}')
    history(db, asset.id, user.id, 'إصدار رمز ربط جديد للعميل وإبطال أي رمز سابق.')
    db.commit()
    return page(request, 'pair.html', 'ربط عميل Windows', 'assets', asset=asset, token=token, base_url=request.app.state.settings.base_url)


@router.post('/{asset_id}/revoke')
def revoke(asset_id: int, request: Request, user: User = Depends(admin), db: Session = Depends(get_db)):
    pair = get_or_404(db, Pairing, asset_id)
    pair.token_hash = None
    audit(db, request, 'client.revoked', f'asset:{asset_id}')
    history(db, asset_id, user.id, 'إبطال ربط عميل Windows.')
    db.commit()
    return go(f'/assets/{asset_id}')


@router.post('/{asset_id}/remote')
def set_remote(asset_id: int, request: Request, user: User = Depends(admin), db: Session = Depends(get_db)):
    asset = get_or_404(db, Asset, asset_id)
    value = text(request, 'remote_id', 16, 0)
    if asset.kind != 'computer' or (value and not re.fullmatch(r'[0-9]{6,16}', value)):
        raise HTTPException(422, 'يتطلب الربط حاسوبًا ومعرّف RustDesk رقميًا من 6 إلى 16 رقمًا.')
    if value and ('manual' not in request.state.form or not asset.assignee_id or asset.status != 'active'):
        raise HTTPException(422, 'تحقّق من تكليف الحاسوب النشط ومن تفعيل الموافقة بالنقر فقط.')
    cancel_related(db, request, asset_id=asset.id)
    asset.remote_id = value or None
    audit(db, request, 'remote.configured' if value else 'remote.removed', f'asset:{asset.id}')
    history(db, asset.id, user.id, 'تحديث إعدادات الإحالة إلى RustDesk.')
    db.commit()
    return go(f'/assets/{asset.id}')
