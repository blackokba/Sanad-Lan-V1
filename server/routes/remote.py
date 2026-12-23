"""Consent gate for a browser hand-off to an installed RustDesk client only."""
from datetime import timedelta
import re
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..common import choice, get_or_404, go, text
from ..database import get_db
from ..models import RemoteConsent, Ticket, User
from ..security import browser, remote_technician
from ..services.consents import LIVE, eligible, expire_due, record, transition
from ..settings import utcnow

router = APIRouter(prefix='/remote')


def require_current(row):
    if (row.ticket.owner_id != row.employee_id or row.ticket.asset_id != row.asset_id
            or not eligible(row.ticket, row.technician)):
        raise HTTPException(403, 'لم تعد شروط هذا الإذن متحققة.')


@router.post('/request/{ticket_id}')
def ask(ticket_id: int, request: Request, user: User = Depends(remote_technician), db: Session = Depends(get_db)):
    ticket = get_or_404(db, Ticket, ticket_id)
    if not eligible(ticket, user):
        raise HTTPException(403, 'يلزم بلاغ مفتوح مسند إليك من الموظف المكلّف بهذا الحاسوب.')
    expire_due(db, ticket.id)
    last = db.scalar(select(RemoteConsent).where(RemoteConsent.ticket_id == ticket.id).order_by(RemoteConsent.id.desc()).limit(1))
    if last and last.state in (*LIVE, 'launched'):
        raise HTTPException(409, 'يوجد طلب لم يكتمل بعد.')
    row = RemoteConsent(ticket_id=ticket.id, open_ticket=ticket.id, asset_id=ticket.asset_id,
                        employee_id=ticket.owner_id, technician_id=user.id, valid_until=utcnow() + timedelta(minutes=10))
    db.add(row)
    db.flush()
    record(db, row, request, 'requested', 'طلب الفني إذنًا لمرة واحدة لفتح RustDesk.')
    db.commit()
    return go(f'/tickets/{ticket.id}')


@router.post('/{consent_id}/decision')
def decision(consent_id: int, request: Request, user: User = Depends(browser), db: Session = Depends(get_db)):
    row = get_or_404(db, RemoteConsent, consent_id)
    if user.role != 'employee' or user.id != row.employee_id:
        raise HTTPException(403, 'صاحب البلاغ وحده يستطيع اتخاذ القرار.')
    require_current(row)
    approve = choice(request, 'decision', ('approve', 'deny')) == 'approve'
    now = utcnow()
    values = {'decision_at': now}
    if approve:
        values['valid_until'] = now + timedelta(minutes=5)
    transition(db, request, row, ('pending',), 'approved' if approve else 'denied',
               'وافق الموظف لمدة خمس دقائق ولمرة واحدة.' if approve else 'رفض الموظف طلب الإذن.', **values)
    db.commit()
    return go(f'/tickets/{row.ticket_id}')


@router.post('/{consent_id}/cancel')
def cancel(consent_id: int, request: Request, user: User = Depends(browser), db: Session = Depends(get_db)):
    row = get_or_404(db, RemoteConsent, consent_id)
    if not ((user.id == row.employee_id and user.role == 'employee') or (user.id == row.technician_id and user.remote_allowed)):
        raise HTTPException(403, 'لا يمكنك إلغاء هذا الطلب.')
    transition(db, request, row, LIVE, 'cancelled', 'سُحب الإذن قبل تمريره للأداة الخارجية.')
    db.commit()
    return go(f'/tickets/{row.ticket_id}')


@router.post('/{consent_id}/launch')
def launch(consent_id: int, request: Request, user: User = Depends(remote_technician), db: Session = Depends(get_db)):
    row = get_or_404(db, RemoteConsent, consent_id)
    if row.technician_id != user.id:
        raise HTTPException(403, 'هذا الإذن ليس لك.')
    require_current(row)
    target = row.asset.remote_id
    if not re.fullmatch(r'[0-9]{6,16}', target or ''):
        raise HTTPException(409, 'راجع إعداد المعرّف مع المدير.')
    transition(db, request, row, ('approved',), 'launched',
               'أُرسل رابط الفتح إلى متصفح الفني. لا يثبت ذلك حصول اتصال.', launched_at=utcnow())
    db.commit()
    # No credentials, command line, network service, or code execution on the agent.
    return go(f'rustdesk://connection/new/{target}')


@router.post('/{consent_id}/finish')
def finish(consent_id: int, request: Request, user: User = Depends(remote_technician), db: Session = Depends(get_db)):
    row = get_or_404(db, RemoteConsent, consent_id)
    if row.technician_id != user.id:
        raise HTTPException(403, 'يجب أن يوثّق الفني الأصلي النتيجة.')
    outcome = text(request, 'outcome', 400, 3)
    transition(db, request, row, ('launched',), 'closed', 'إفادة الفني: ' + outcome, outcome=outcome, closed_at=utcnow())
    db.commit()
    return go(f'/tickets/{row.ticket_id}')
