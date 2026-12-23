"""Ticket ownership, assignments, state transitions and comments."""
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from ..common import audit, choice, get_or_404, go, history, number, page, people, person, text
from ..database import get_db
from ..labels import PRIORITIES, TICKET_STATES
from ..models import Asset, RemoteConsent, Ticket, TicketEvent, TicketImage, User
from ..security import browser, staff
from ..services.consents import cancel_related, eligible, expire_due
from ..services.tickets import create_ticket, visible_ticket
from ..settings import utcnow
from .assets import inventory, visible_asset

router = APIRouter(prefix='/tickets')


def ticket_query(user):
    stmt = select(Ticket)
    return stmt if user.staff else stmt.where(Ticket.owner_id == user.id)


@router.get('')
def tickets(request: Request, q: str = '', status: str = '', mine: bool = False,
            user: User = Depends(browser), db: Session = Depends(get_db)):
    stmt = ticket_query(user)
    if status in TICKET_STATES:
        stmt = stmt.where(Ticket.status == status)
    q = q.strip()[:100]
    if q:
        numeric_id = int(q) if q.isascii() and q.isdigit() and len(q) < 10 else -1
        stmt = stmt.where(or_(Ticket.id == numeric_id, Ticket.subject.icontains(q, autoescape=True)))
    if mine and user.role == 'technician':
        stmt = stmt.where(Ticket.technician_id == user.id)
    rows = db.scalars(stmt.order_by(Ticket.id.desc())).all()
    return page(request, 'tickets.html', 'تذاكر الدعم', 'tickets', rows=rows, q=q, status=status, mine=mine)


@router.get('/new')
def new(request: Request, asset: int | None = None, user: User = Depends(browser), db: Session = Depends(get_db)):
    options = db.scalars(inventory(user).where(Asset.status != 'retired').order_by(Asset.code)).all()
    return page(request, 'ticket_form.html', 'تذكرة جديدة', 'tickets', assets=options, selected=asset)


@router.post('')
def submit(request: Request, user: User = Depends(browser), db: Session = Depends(get_db)):
    asset_id = number(request, 'asset_id', optional=True)
    asset = visible_asset(db, user, asset_id) if asset_id else None
    if asset and asset.status == 'retired':
        raise HTTPException(422, 'الأصل خارج الخدمة.')
    ticket = create_ticket(db, request, user, asset)
    db.commit()
    return go(f'/tickets/{ticket.id}')


@router.get('/{ticket_id}')
def details(ticket_id: int, request: Request, user: User = Depends(browser), db: Session = Depends(get_db)):
    row = visible_ticket(db, user, ticket_id)
    expire_due(db, row.id)
    consent = db.scalar(select(RemoteConsent).where(RemoteConsent.ticket_id == row.id).order_by(RemoteConsent.id.desc()).limit(1))
    if consent:
        audit(db, request, 'remote.viewed', f'consent:{consent.id}', f'ticket={row.id}; state={consent.state}')
    db.commit()
    events = db.scalars(select(TicketEvent).where(TicketEvent.ticket_id == row.id).order_by(TicketEvent.id)).all()
    open_request = consent and consent.state in ('pending', 'approved', 'launched')
    return page(request, 'ticket.html', f'تذكرة رقم {row.id}', 'tickets', ticket=row, events=events,
                has_image=bool(db.get(TicketImage, row.id)), technicians=people(db, 'technician') if user.staff else [],
                consent=consent, can_request=eligible(row, user) and not open_request)


@router.get('/{ticket_id}/image')
def image(ticket_id: int, user: User = Depends(browser), db: Session = Depends(get_db)):
    visible_ticket(db, user, ticket_id)
    photo = get_or_404(db, TicketImage, ticket_id)
    return Response(content=photo.image, media_type='image/jpeg', headers={'Content-Disposition': f'inline; filename="ticket-{ticket_id}.jpg"'})


@router.post('/{ticket_id}/comment')
def comment(ticket_id: int, request: Request, user: User = Depends(browser), db: Session = Depends(get_db)):
    ticket = visible_ticket(db, user, ticket_id)
    note = text(request, 'message', 3000, multiline=True)
    db.add(TicketEvent(ticket_id=ticket.id, actor_id=user.id, kind='comment', message=note))
    audit(db, request, 'ticket.commented', f'ticket:{ticket.id}')
    db.commit()
    return go(f'/tickets/{ticket.id}#timeline')


@router.post('/{ticket_id}/manage')
def manage(ticket_id: int, request: Request, user: User = Depends(staff), db: Session = Depends(get_db)):
    ticket = get_or_404(db, Ticket, ticket_id)
    state = choice(request, 'status', TICKET_STATES)
    priority = choice(request, 'priority', PRIORITIES)
    tech_id = number(request, 'technician_id', optional=True)
    tech = person(db, tech_id, 'technician') if tech_id else None
    if state != 'new' and not tech:
        raise HTTPException(422, 'عيّن فنيًا قبل البدء بالتذكرة أو حلّها.')
    if user.role == 'technician' and (ticket.technician_id not in (None, user.id) or tech_id != user.id):
        raise HTTPException(403, 'يحق للفني استلام تذكرة متاحة لنفسه فقط. إعادة التعيين من صلاحية المدير.')
    # Serialize competing claims and reject a stale update rather than changing another technician's work.
    scope = update(Ticket).where(Ticket.id == ticket.id, Ticket.status == ticket.status,
                                 Ticket.priority == ticket.priority, Ticket.technician_id == ticket.technician_id)
    claimed = db.execute(scope.values(technician_id=tech_id).execution_options(synchronize_session=False))
    if claimed.rowcount != 1:
        raise HTTPException(409, 'تم تعديل التذكرة بالتزامن مع طلبك. أعد فتحها وراجع المسؤول والحالة.')
    changes = []
    if ticket.technician_id != tech_id:
        ticket.technician_id = tech_id
        changes.append('الفني: ' + (tech.display_name if tech else 'غير معيّن'))
        cancel_related(db, request, ticket_id=ticket.id)
    if ticket.status != state:
        changes.append(f'{TICKET_STATES[ticket.status]} ← {TICKET_STATES[state]}')
        ticket.status = state
        ticket.resolved_at = utcnow() if state == 'resolved' else None
        if state == 'resolved':
            cancel_related(db, request, ticket_id=ticket.id)
        history(db, ticket.asset_id, user.id, f'التذكرة {ticket.id} · {TICKET_STATES[state]}')
    if ticket.priority != priority:
        ticket.priority = priority
        changes.append('الأولوية: ' + PRIORITIES[priority])
    if changes:
        message = ' • '.join(changes)
        db.add(TicketEvent(ticket_id=ticket.id, actor_id=user.id, kind='change', message=message))
        audit(db, request, 'ticket.updated', f'ticket:{ticket.id}', message)
    db.commit()
    return go(f'/tickets/{ticket.id}')
