from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from ..common import notices, page
from ..database import get_db
from ..models import RemoteConsent, Ticket, User
from ..security import browser, staff
from ..services.alerts import alerts
from ..settings import utcnow
from .assets import inventory
from .tickets import ticket_query

router = APIRouter()


def count(db, query):
    return db.scalar(select(func.count()).select_from(query.subquery()))


@router.get('/')
def dashboard(request: Request, db: Session = Depends(get_db), user: User = Depends(browser)):
    settings = request.app.state.settings
    tickets = ticket_query(user)
    recent = db.scalars(tickets.order_by(Ticket.id.desc()).limit(6)).all()
    counters = dict(db.execute(tickets.with_only_columns(Ticket.status, func.count(Ticket.id)).group_by(Ticket.status)).all())
    warnings = alerts(db, settings) if user.staff else []
    query = select(RemoteConsent).where(RemoteConsent.valid_until > utcnow())
    if user.remote_allowed:
        query = query.where(RemoteConsent.technician_id == user.id, RemoteConsent.state == 'approved')
    else:
        query = query.where(RemoteConsent.employee_id == user.id, RemoteConsent.state == 'pending')
    pending = db.scalars(query).all()
    return page(request, 'dashboard.html', 'لوحة التحكم', 'dashboard', recent=recent,
                counts=counters, inventory_count=count(db, inventory(user)), warnings=warnings,
                notices=notices(db, settings.today()), pending=pending)


@router.get('/alerts', dependencies=[Depends(staff)])
def alert_page(request: Request, db: Session = Depends(get_db)):
    return page(request, 'alerts.html', 'التنبيهات', 'alerts', warnings=alerts(db, request.app.state.settings))


@router.get('/alerts/count', dependencies=[Depends(staff)])
def alert_count(request: Request, db: Session = Depends(get_db)):
    return {'count': len(alerts(db, request.app.state.settings))}
