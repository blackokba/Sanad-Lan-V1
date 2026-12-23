"""Stock ledger, maintenance work orders and explicitly configured printers."""
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..common import audit, choice, code, day, get_or_404, go, history, number, page, people, person, text
from ..database import get_db
from ..labels import STOCK_KINDS
from ..models import Asset, Maintenance, Movement, Printer, StockItem
from ..security import admin, staff
from ..services.printers import apply_reading, private_address, read_status
from ..settings import utcnow

router = APIRouter(dependencies=[Depends(staff)])


def asset_options(db):
    return db.scalars(select(Asset).where(Asset.status != 'retired').order_by(Asset.code)).all()


@router.get('/stock')
def stock(request: Request, db: Session = Depends(get_db)):
    return page(request, 'stock.html', 'المخزون', 'stock', assets=asset_options(db),
                items=db.scalars(select(StockItem).order_by(StockItem.id.desc())).all(),
                ledger=db.scalars(select(Movement).order_by(Movement.id.desc())).all())


@router.post('/stock')
def create_item(request: Request, db: Session = Depends(get_db)):
    item = StockItem(sku=code(request, 'sku'), name=text(request, 'name', 90, 2), category=choice(request, 'category', STOCK_KINDS),
                     minimum=number(request, 'minimum', 0, 100000), quantity=number(request, 'quantity', 0, 100000))
    db.add(item)
    db.flush()
    if item.quantity:
        db.add(Movement(item_id=item.id, actor_id=request.state.user_id, delta=item.quantity, note='رصيد افتتاحي'))
    audit(db, request, 'stock.created', f'item:{item.id}', f'{item.sku} · {item.quantity}')
    db.commit()
    return go('/stock')


@router.post('/stock/{item_id}/movement')
def move(item_id: int, request: Request, db: Session = Depends(get_db)):
    item = get_or_404(db, StockItem, item_id)
    amount = number(request, 'amount', 1, 100000)
    outgoing = choice(request, 'direction', ('out', 'in')) == 'out'
    asset_id = number(request, 'asset_id', optional=True) if outgoing else None
    asset = get_or_404(db, Asset, asset_id) if asset_id else None
    if asset and asset.status == 'retired':
        raise HTTPException(422, 'الأصل خارج الخدمة.')
    if item.category == 'toner' and outgoing and (not asset or asset.kind != 'printer'):
        raise HTTPException(422, 'اختر طابعة محددة عند صرف الحبر.')
    note = text(request, 'note', 240, 0)
    delta = -amount if outgoing else amount
    result = db.execute(update(StockItem).where(StockItem.id == item.id, StockItem.quantity + delta >= 0,
                                               StockItem.quantity + delta <= 1000000000)
                        .values(quantity=StockItem.quantity + delta).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        raise HTTPException(409, 'الرصيد غير كافٍ أو تجاوز الحد الأقصى.')
    db.add(Movement(item_id=item.id, actor_id=request.state.user_id, delta=delta, note=note, asset_id=asset_id))
    history(db, asset_id, request.state.user_id, f'صرف {amount} من {item.name}')
    audit(db, request, 'stock.moved', f'item:{item.id}', f'delta={delta}; asset={asset_id}; {note}')
    db.commit()
    return go(f'/stock#item-{item.id}')


@router.get('/maintenance')
def maintenance(request: Request, db: Session = Depends(get_db)):
    order = select(Maintenance).order_by(Maintenance.finished_at.is_not(None), Maintenance.scheduled_on, Maintenance.id)
    return page(request, 'maintenance.html', 'جدول الصيانة', 'maintenance', tasks=db.scalars(order).all(),
                assets=asset_options(db), technicians=people(db, 'technician'))


@router.post('/maintenance')
def schedule(request: Request, db: Session = Depends(get_db)):
    asset = get_or_404(db, Asset, number(request, 'asset_id'))
    if asset.status == 'retired':
        raise HTTPException(422, 'لا يمكن جدولة صيانة لأصل خارج الخدمة.')
    tech = person(db, number(request, 'technician_id'), 'technician')
    task = Maintenance(asset_id=asset.id, description=text(request, 'description', 240, 3),
                       scheduled_on=day(request, 'scheduled_on'), technician_id=tech.id,
                       remind_days=number(request, 'remind_days', 0, 365))
    db.add(task)
    db.flush()
    history(db, asset.id, request.state.user_id, f'صيانة بتاريخ {task.scheduled_on}: {task.description}')
    audit(db, request, 'maintenance.scheduled', f'task:{task.id}', f'asset={asset.id}; technician={tech.id}')
    db.commit()
    return go('/maintenance')


@router.post('/maintenance/{task_id}/finish')
def complete(task_id: int, request: Request, db: Session = Depends(get_db)):
    task = get_or_404(db, Maintenance, task_id)
    if request.state.user.role != 'admin' and task.technician_id != request.state.user_id:
        raise HTTPException(403, 'يجب أن ينهي المهمة الفني المسؤول أو المدير.')
    result = text(request, 'result', 900, 3, multiline=True)
    updated = db.execute(update(Maintenance).where(Maintenance.id == task.id, Maintenance.finished_at.is_(None))
                         .values(finished_at=utcnow(), result=result))
    if updated.rowcount != 1:
        raise HTTPException(409, 'هذه المهمة منتهية بالفعل.')
    history(db, task.asset_id, request.state.user_id, f'إتمام صيانة رقم {task.id}: {result}')
    audit(db, request, 'maintenance.completed', f'task:{task.id}', result)
    db.commit()
    return go(f'/maintenance#task-{task.id}')


@router.get('/printers')
def printers(request: Request, db: Session = Depends(get_db)):
    assets = db.scalars(select(Asset).where(Asset.kind == 'printer').order_by(Asset.code)).all()
    configs = {item.asset_id: item for item in db.scalars(select(Printer))}
    return page(request, 'printers.html', 'مراقبة الطابعات', 'printers', assets=assets, configs=configs)


@router.post('/printers/{asset_id}/config', dependencies=[Depends(admin)])
def configure(asset_id: int, request: Request, db: Session = Depends(get_db)):
    asset = get_or_404(db, Asset, asset_id)
    if asset.kind != 'printer' or asset.status != 'active':
        raise HTTPException(422, 'اختر طابعة نشطة مسجلة في الجرد.')
    printer = db.get(Printer, asset.id)
    if request.state.form.get('action') == 'remove':
        if not printer:
            raise HTTPException(404, 'لا توجد إعدادات.')
        db.delete(printer)
        audit(db, request, 'printer.removed', f'asset:{asset.id}')
    else:
        try:
            address = private_address(text(request, 'address', 15))
        except ValueError:
            raise HTTPException(422, 'استخدم عنوان IPv4 خاصًا بالطابعة داخل الشبكة.') from None
        if not printer:
            printer = Printer(asset_id=asset.id)
            db.add(printer)
        printer.address = address
        printer.device_index = number(request, 'device_index', 1, 65535)
        printer.supply_index = number(request, 'supply_index', 1, 65535)
        printer.tray_index = number(request, 'tray_index', 1, 65535)
        printer.state, printer.toner, printer.paper, printer.checked_at = 'pending', None, None, None
        audit(db, request, 'printer.configured', f'asset:{asset.id}', address)
    db.commit()
    return go(f'/printers#printer-{asset.id}')


@router.post('/printers/{asset_id}/read')
async def poll_one(asset_id: int, request: Request, db: Session = Depends(get_db)):
    printer = get_or_404(db, Printer, asset_id)
    if printer.asset.status != 'active':
        raise HTTPException(409, 'الطابعة غير نشطة.')
    result = await read_status(printer)
    apply_reading(printer, result)
    audit(db, request, 'printer.read', f'asset:{asset_id}', result.state)
    db.commit()
    return go(f'/printers#printer-{asset_id}')
