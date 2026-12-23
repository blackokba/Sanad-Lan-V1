"""Administration is inaccessible without a server-side admin session."""
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from ..common import audit, choice, day, get_or_404, go, page, text
from ..database import get_db
from ..labels import ROLES
from ..models import Announcement, Audit, Pairing, User, WebSession
from ..security import admin, password_hash, username
from ..services.consents import cancel_related

router = APIRouter(prefix='/admin', dependencies=[Depends(admin)])


@router.get('')
@router.get('/users')
def list_users(request: Request, db: Session = Depends(get_db)):
    return page(request, 'users.html', 'المستخدمون', 'users', users=db.scalars(select(User).order_by(User.id)).all())


@router.post('/users')
def create_user(request: Request, db: Session = Depends(get_db)):
    role = choice(request, 'role', ROLES)
    try:
        name = username(text(request, 'username', 48))
        hashed = password_hash(request.state.form.get('password'))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    user = User(username=name, display_name=text(request, 'display_name', 90, 2), password_hash=hashed,
                role=role, can_remote=role == 'technician' and 'can_remote' in request.state.form)
    db.add(user)
    db.flush()
    audit(db, request, 'user.created', f'user:{user.id}', f'role={role}; remote={user.can_remote}')
    if user.can_remote:
        audit(db, request, 'user.grant_remote', f'user:{user.id}', 'عند إنشاء الحساب')
    db.commit()
    return go('/admin/users')


@router.post('/users/{user_id}/access')
def access(user_id: int, request: Request, db: Session = Depends(get_db)):
    row = get_or_404(db, User, user_id)
    if row.id == request.state.user_id:
        raise HTTPException(409, 'لا يمكنك تغيير صلاحية حسابك الحالي.')
    control = choice(request, 'action', ('enable', 'disable', 'grant_remote', 'revoke_remote'))
    if control in ('grant_remote', 'revoke_remote'):
        if row.role != 'technician' or not row.active:
            raise HTTPException(422, 'يُمنح تفويض الدعم عن بُعد للفنيين النشطين فقط.')
        row.can_remote = control == 'grant_remote'
    else:
        row.active = control == 'enable'
        if not row.active:
            if row.can_remote:
                audit(db, request, 'user.revoke_remote', f'user:{row.id}', 'تعطيل الحساب')
            row.can_remote = False
            for device in db.scalars(select(Pairing).where(Pairing.employee_id == row.id, Pairing.token_hash.is_not(None))):
                device.token_hash = None
                audit(db, request, 'client.revoked', f'asset:{device.asset_id}', 'تعطيل الحساب')
    db.execute(delete(WebSession).where(WebSession.user_id == row.id))
    cancel_related(db, request, user_id=row.id)
    audit(db, request, f'user.{control}', f'user:{row.id}')
    db.commit()
    return go('/admin/users')


@router.get('/announcements')
def announcements(request: Request, db: Session = Depends(get_db)):
    rows = db.scalars(select(Announcement).order_by(Announcement.id.desc())).all()
    return page(request, 'announcements.html', 'إعلانات الإدارة', 'announcements', rows=rows)


@router.post('/announcements')
def publish(request: Request, db: Session = Depends(get_db)):
    end = day(request, 'through')
    if end < request.app.state.settings.today():
        raise HTTPException(422, 'اختر اليوم أو تاريخًا لاحقًا لنهاية الإعلان.')
    row = Announcement(author_id=request.state.user_id, title=text(request, 'title', 120, 2),
                       message=text(request, 'message', 1200, 3, multiline=True), through=end)
    db.add(row)
    db.flush()
    audit(db, request, 'announcement.created', f'announcement:{row.id}')
    db.commit()
    return go('/admin/announcements')


@router.post('/announcements/{notice_id}/end')
def unpublish(notice_id: int, request: Request, db: Session = Depends(get_db)):
    row = get_or_404(db, Announcement, notice_id)
    row.active = False
    audit(db, request, 'announcement.ended', f'announcement:{row.id}')
    db.commit()
    return go('/admin/announcements')


@router.get('/audit')
def audit_page(request: Request, cursor: int = 0, remote: bool = False, db: Session = Depends(get_db)):
    query = select(Audit).order_by(Audit.id.desc())
    if remote:
        query = query.where(or_(Audit.action.startswith('remote.'), Audit.action.in_(('user.grant_remote', 'user.revoke_remote'))))
    if 0 < cursor < 2147483648:
        query = query.where(Audit.id < cursor)
    rows = db.scalars(query.limit(61)).all()
    return page(request, 'audit.html', 'سجل التدقيق', 'audit', rows=rows[:60], more=len(rows) > 60, remote=remote)


@router.get('/backup')
def backup_page(request: Request):
    return page(request, 'backup.html', 'النسخ الاحتياطي', 'backup', postgres=bool(request.app.state.settings.database_url))


@router.post('/backup')
def backup(request: Request, db: Session = Depends(get_db)):
    store = request.app.state.store
    if store.settings.database_url:
        raise HTTPException(409, 'يلزم استخدام pg_dump لقاعدة PostgreSQL.')
    audit(db, request, 'backup.requested', 'sqlite')
    db.commit()
    try:
        path = store.backup()
    except Exception:
        audit(db, request, 'backup.failed', 'sqlite')
        db.commit()
        raise HTTPException(500, 'لم يتم النسخ. راجع صلاحيات المجلد والمساحة على الخادم.') from None
    audit(db, request, 'backup.completed', path.name)
    db.commit()
    return page(request, 'backup.html', 'النسخ الاحتياطي', 'backup', filename=path.name, postgres=False)
