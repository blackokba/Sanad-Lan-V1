"""One-shot consent transitions are written together with their audit events."""
from fastapi import HTTPException
from sqlalchemy import or_, select, update

from ..common import audit
from ..models import RemoteConsent, TicketEvent
from ..settings import utcnow

LIVE = ('pending', 'approved')


def eligible(ticket, technician):
    return bool(technician.remote_allowed and ticket.technician_id == technician.id
                and ticket.status != 'resolved' and ticket.asset
                and ticket.asset.kind == 'computer' and ticket.asset.status == 'active'
                and ticket.asset.remote_id and ticket.owner.active and ticket.owner.role == 'employee'
                and ticket.asset.assignee_id == ticket.owner_id)


def record(db, row, request, state, message):
    actor = getattr(request.state, 'user_id', None) if request else None
    db.add(TicketEvent(ticket_id=row.ticket_id, actor_id=actor, kind='remote', message=message))
    audit(db, request, f'remote.{state}', f'consent:{row.id}',
          f'ticket={row.ticket_id}; asset={row.asset_id}; technician={row.technician_id}; employee={row.employee_id}; {message}')


def transition(db, request, row, before, after, message, *, timeout=False, optional=False, **values):
    stmt = update(RemoteConsent).where(RemoteConsent.id == row.id, RemoteConsent.state.in_(before))
    if 'launched' not in before:
        stmt = stmt.where(RemoteConsent.valid_until <= utcnow() if timeout else RemoteConsent.valid_until > utcnow())
    if after not in LIVE:
        values['open_ticket'] = None
    result = db.execute(stmt.values(state=after, **values).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        if optional:
            return False
        raise HTTPException(409, 'تغيّر الإذن أو انتهت صلاحيته. حدّث التذكرة.')
    record(db, row, request, after, message)
    db.expire(row)
    return True


def expire_due(db, ticket_id=None):
    stmt = select(RemoteConsent).where(RemoteConsent.state.in_(LIVE), RemoteConsent.valid_until <= utcnow())
    if ticket_id:
        stmt = stmt.where(RemoteConsent.ticket_id == ticket_id)
    for row in db.scalars(stmt).all():
        transition(db, None, row, LIVE, 'expired', 'انتهت مهلة إذن الدعم عن بُعد.', timeout=True, optional=True)


def cancel_related(db, request, *, user_id=None, asset_id=None, ticket_id=None):
    stmt = select(RemoteConsent).where(RemoteConsent.state.in_(LIVE))
    if user_id is not None:
        stmt = stmt.where(or_(RemoteConsent.employee_id == user_id, RemoteConsent.technician_id == user_id))
    elif asset_id is not None:
        stmt = stmt.where(RemoteConsent.asset_id == asset_id)
    elif ticket_id is not None:
        stmt = stmt.where(RemoteConsent.ticket_id == ticket_id)
    else:
        raise ValueError('A consent scope is required')
    for row in db.scalars(stmt).all():
        transition(db, request, row, LIVE, 'cancelled', 'أُلغي الإذن بسبب تغيير بيانات التذكرة أو الجهاز أو الحساب.', optional=True)
