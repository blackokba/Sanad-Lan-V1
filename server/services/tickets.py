"""The browser and device endpoints use the same validation and image pipeline."""
from io import BytesIO
import warnings

from fastapi import HTTPException
from PIL import Image, ImageOps, UnidentifiedImageError
from starlette.datastructures import UploadFile

from ..common import audit, choice, get_or_404, history, text
from ..labels import PRIORITIES
from ..models import Ticket, TicketEvent, TicketImage
from ..settings import UPLOAD_LIMIT


def safe_image(upload):
    if upload is None or upload == '':
        return None
    if not isinstance(upload, UploadFile):
        raise HTTPException(422, 'اختر ملف صورة صالحًا.')
    if not upload.filename and not upload.size:
        return None
    raw = upload.file.read(UPLOAD_LIMIT + 1)
    if len(raw) > UPLOAD_LIMIT:
        raise HTTPException(413, 'الحد الأقصى للصورة 4 ميبيبايت.')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw), formats=('PNG', 'JPEG')) as check:
                if check.width * check.height > 12_000_000 or max(check.size) > 6000 or getattr(check, 'is_animated', False):
                    raise ValueError('image dimensions')
                check.verify()
            with Image.open(BytesIO(raw), formats=('PNG', 'JPEG')) as image:
                image.load()
                frame = ImageOps.exif_transpose(image).convert('RGB')
                frame.thumbnail((2800, 2800))
                dest = BytesIO()
                frame.save(dest, format='JPEG', quality=89, optimize=True)
                if dest.tell() > UPLOAD_LIMIT:
                    raise ValueError('encoded size')
                return dest.getvalue()
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, OverflowError,
            Image.DecompressionBombWarning, Image.DecompressionBombError):
        raise HTTPException(422, 'أرفق صورة PNG أو JPEG ثابتة وصحيحة، حتى 12 مليون بكسل.') from None


def create_ticket(db, request, owner, asset, *, agent=False):
    ticket = Ticket(owner_id=owner.id, asset_id=asset.id if asset else None,
                    subject=text(request, 'subject', 140, 3), description=text(request, 'description', 4000, 5, multiline=True),
                    priority=choice(request, 'priority', PRIORITIES))
    encoded = safe_image(request.state.form.get('image'))
    db.add(ticket)
    db.flush()
    if encoded is not None:
        db.add(TicketImage(ticket_id=ticket.id, image=encoded))
        audit(db, request, 'ticket.image', f'ticket:{ticket.id}', f'jpeg_bytes={len(encoded)}')
    channel = 'عميل Windows' if agent else 'المتصفح'
    db.add(TicketEvent(ticket_id=ticket.id, actor_id=owner.id, kind='opened', message=f'فُتحت التذكرة عبر {channel}.'))
    history(db, ticket.asset_id, owner.id, f'فتح تذكرة دعم رقم {ticket.id}: {ticket.subject}')
    audit(db, request, 'ticket.created', f'ticket:{ticket.id}', f'{channel} · asset={ticket.asset_id}')
    return ticket


def visible_ticket(db, user, ticket_id):
    row = get_or_404(db, Ticket, ticket_id)
    if not user.staff and row.owner_id != user.id:
        raise HTTPException(404, 'لم يُعثر على التذكرة.')
    return row
