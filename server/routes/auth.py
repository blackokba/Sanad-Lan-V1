"""Session establishment always rotates both the cookie and the CSRF token."""
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..common import audit, go, number, page, text
from ..database import get_db
from ..models import User, WebSession
from ..services.consents import cancel_related
from ..security import (HASHER, browser, create_session, get_session, login_session,
                        password_hash, protected_form, release_success, reserve_attempt, set_cookie, verify)

router = APIRouter()


@router.get('/login')
def login(request: Request, asset: int | None = None, db: Session = Depends(get_db)):
    row = get_session(request, db)
    dest = asset if asset and 0 < asset < 2147483648 else None
    if row and row.user_id:
        return go(f'/assets/{dest}' if dest else '/')
    if row:
        return page(request, 'login.html', 'تسجيل الدخول', asset=dest)
    token, row = create_session(db)
    db.commit()
    request.state.csrf = row.csrf
    response = page(request, 'login.html', 'تسجيل الدخول', asset=dest)
    return set_cookie(response, request.app.state.settings, token, guest=True)


@router.post('/login')
def sign_in(request: Request, guest=Depends(login_session), checked=Depends(protected_form), db: Session = Depends(get_db)):
    name = text(request, 'username', 48).lower()
    password = request.state.form.get('password')
    dest = number(request, 'asset', optional=True)
    keys = reserve_attempt(db, request, name)
    user = db.scalar(select(User).where(User.username == name))
    if not isinstance(password, str) or not verify(user, password):
        audit(db, request, 'login.failed', 'browser', 'محاولة دخول مرفوضة')
        db.commit()
        return page(request, 'login.html', 'تسجيل الدخول', http_status=401, asset=dest, error='اسم المستخدم أو كلمة المرور غير صحيحة، أو الحساب غير نشط.')
    deleted = db.execute(delete(WebSession).where(WebSession.digest == guest.digest, WebSession.user_id.is_(None)))
    if not deleted.rowcount:
        raise HTTPException(403, 'تم استخدام جلسة تسجيل الدخول.')
    if HASHER.check_needs_rehash(user.password_hash):
        user.password_hash = password_hash(password)
    release_success(db, keys)
    raw, _ = create_session(db, user.id)
    request.state.user_id = user.id
    audit(db, request, 'login.success', f'user:{user.id}')
    db.commit()
    return set_cookie(go(f'/assets/{dest}' if dest else '/'), request.app.state.settings, raw)


@router.post('/logout')
def logout(request: Request, user: User = Depends(browser), db: Session = Depends(get_db)):
    db.delete(request.state.web_session)
    audit(db, request, 'logout', f'user:{user.id}')
    db.commit()
    response = go('/login')
    response.delete_cookie(request.app.state.settings.cookie_name, path='/', secure=request.app.state.settings.secure, httponly=True)
    return response


@router.get('/account')
def profile(request: Request, user: User = Depends(browser)):
    return page(request, 'account.html', 'حسابي', 'account')


@router.post('/account/password')
def change_password(request: Request, user: User = Depends(browser), db: Session = Depends(get_db)):
    form = request.state.form
    old = form.get('current_password')
    if not isinstance(old, str) or not verify(user, old):
        raise HTTPException(403, 'كلمة المرور الحالية غير صحيحة.')
    if form.get('password') != form.get('confirm') or form.get('password') == old:
        raise HTTPException(422, 'استخدم كلمة مرور جديدة وأكّدها بدقة.')
    try:
        user.password_hash = password_hash(form.get('password'))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    db.execute(delete(WebSession).where(WebSession.user_id == user.id))
    cancel_related(db, request, user_id=user.id)
    audit(db, request, 'user.password_changed', f'user:{user.id}')
    db.commit()
    return go('/login')
