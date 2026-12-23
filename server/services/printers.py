"""SNMP v2c GET only, fixed Printer-MIB instances on one registered LAN address."""
import asyncio
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network
import os

from pysnmp.hlapi.v3arch.asyncio import (
    CommunityData, ContextData, ObjectIdentity, ObjectType, SnmpEngine, UdpTransportTarget, get_cmd,
)
from pysnmp.proto.rfc1905 import EndOfMibView, NoSuchInstance, NoSuchObject
from sqlalchemy import select
from ..models import Asset, Printer
from ..settings import utcnow

LAN = tuple(IPv4Network(n) for n in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))


def private_address(raw):
    address = IPv4Address(raw)
    if not any(address in block for block in LAN) or address.packed[-1] in (0, 255):
        raise ValueError('Use a single private unicast address.')
    return str(address)


def percentage(level, capacity):
    if level is None or capacity is None or not 0 <= level <= capacity or capacity <= 0:
        return None
    return round(100 * level / capacity)


def numeric(value):
    if isinstance(value, (NoSuchObject, NoSuchInstance, EndOfMibView)):
        return None
    try:
        return int(value)
    except (ValueError, TypeError, OverflowError):
        return None


@dataclass(frozen=True)
class Reading:
    state: str
    toner: int | None = None
    paper: int | None = None


def instances(device, supply, tray):
    return (
        '1.3.6.1.2.1.1.3.0',
        f'1.3.6.1.2.1.43.11.1.1.9.{device}.{supply}',
        f'1.3.6.1.2.1.43.11.1.1.8.{device}.{supply}',
        f'1.3.6.1.2.1.43.8.2.1.10.{device}.{tray}',
        f'1.3.6.1.2.1.43.8.2.1.9.{device}.{tray}',
    )


async def read_status(printer):
    community = os.environ.get(f'SANAD_SNMP_{printer.asset_id}')
    if not community:
        return Reading('no_secret')
    engine = SnmpEngine()
    try:
        address = private_address(printer.address)
        oids = instances(printer.device_index, printer.supply_index, printer.tray_index)
        target = await UdpTransportTarget.create((address, 161), timeout=2, retries=0)
        indication, status, _, bindings = await get_cmd(
            engine, CommunityData(community, mpModel=1), target, ContextData(),
            *(ObjectType(ObjectIdentity(oid)) for oid in oids), lookupMib=False,
        )
        if indication:
            return Reading('offline')
        if status or len(bindings) != 5:
            return Reading('error')
        _, ink, capacity, paper, maximum = (numeric(item[1]) for item in bindings)
        return Reading('online', percentage(ink, capacity), percentage(paper, maximum))
    except Exception:
        # Never log transport internals which could include the read-only credential.
        return Reading('error')
    finally:
        engine.close_dispatcher()


def apply_reading(printer, result):
    printer.checked_at = utcnow()
    printer.state = result.state
    printer.toner = result.toner
    printer.paper = result.paper


async def poll_all(store):
    with store.sessions() as db:
        printers = db.scalars(select(Printer).join(Printer.asset).where(Asset.status == 'active')).all()
        db.expunge_all()
    for printer in printers:
        result = await read_status(printer)
        with store.sessions() as db:
            live = db.get(Printer, printer.asset_id)
            keys = ('address', 'device_index', 'supply_index', 'tray_index')
            if live and all(getattr(live, attr) == getattr(printer, attr) for attr in keys):
                apply_reading(live, result)
                db.commit()
        await asyncio.sleep(0.05)
