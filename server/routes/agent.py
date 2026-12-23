"""The machine credential has exactly two capabilities. It cannot log in to the UI."""
from typing import Annotated
import re
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..common import audit, notices
from ..database import get_db
from ..models import Pairing
from ..security import digest, read_form
from ..services.tickets import create_ticket
from ..settings import utcnow

router = APIRouter(prefix='/api/client')
Percent = Annotated[float, Field(ge=0, le=100)]
Size = Annotated[float, Field(ge=0, le=10**12)]


class Metrics(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)
    hostname: str = Field(min_length=1, max_length=100, pattern=r'^[\p{L}\p{N}_.-]+$')
    cpu_percent: Percent
    memory_percent: Percent
    memory_gib: Size
    disk_free_gib: Size
    disk_total_gib: Size
    sent_mib: Size
    received_mib: Size

    @model_validator(mode='after')
    def check_space(self):
        if self.disk_total_gib <= 0 or self.memory_gib <= 0 or self.disk_free_gib > self.disk_total_gib:
            raise ValueError('Invalid disk or memory size')
        return self


def authenticate(request: Request, db: Session = Depends(get_db)):
    match = re.fullmatch(r'Bearer ([a-zA-Z0-9_-]{54})', request.headers.get('authorization', ''))
    pair = db.scalar(select(Pairing).where(Pairing.token_hash == digest(match.group(1)))) if match else None
    if not pair or pair.asset.kind != 'computer' or pair.asset.assignee_id != pair.employee_id or pair.asset.status != 'active' or not pair.employee.active or pair.employee.role != 'employee':
        raise HTTPException(401, 'رمز العميل غير صالح أو لم يعد مرتبطًا بالموظف.')
    request.state.agent_id = pair.asset_id
    return pair


@router.post('/heartbeat')
def heartbeat(metrics: Metrics, request: Request, pair: Pairing = Depends(authenticate), db: Session = Depends(get_db)):
    if not pair.last_seen:
        audit(db, request, 'client.first_contact', f'asset:{pair.asset_id}')
    for field, value in metrics.model_dump().items():
        setattr(pair, field, value)
    pair.last_seen = utcnow()
    announcements = notices(db, request.app.state.settings.today())
    payload = [{'id': entry.id, 'title': entry.title, 'message': entry.message} for entry in announcements]
    db.commit()
    return {'announcements': payload}


@router.post('/tickets', status_code=201)
async def ticket(request: Request, pair: Pairing = Depends(authenticate), db: Session = Depends(get_db)):
    form = await read_form(request)
    try:
        if set(form.keys()) - {'subject', 'description', 'priority', 'image'}:
            raise HTTPException(422, 'تُحدَّد هوية الجهاز والموظف بالرمز فقط.')
        row = create_ticket(db, request, pair.employee, pair.asset, agent=True)
        db.commit()
        return {'id': row.id}
    finally:
        await form.close()
