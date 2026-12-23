"""All persistent state, including uploaded images, lives in this schema."""
from datetime import date, datetime
from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column as col, relationship

from .settings import utcnow


class Base(DeclarativeBase):
    """Metadata shared by the application and schema export."""


class User(Base):
    __tablename__ = 'users'
    __table_args__ = (CheckConstraint("role in ('admin','technician','employee')"),)
    id: Mapped[int] = col(primary_key=True)
    username: Mapped[str] = col(String(48), unique=True)
    display_name: Mapped[str] = col(String(90))
    password_hash: Mapped[str] = col(String(256))
    role: Mapped[str] = col(String(20))
    active: Mapped[bool] = col(Boolean, default=True)
    can_remote: Mapped[bool] = col(Boolean, default=False)
    created_at: Mapped[datetime] = col(DateTime, default=utcnow)

    @property
    def staff(self):
        return self.role in ('admin', 'technician')

    @property
    def remote_allowed(self):
        return self.active and self.role == 'technician' and self.can_remote


class WebSession(Base):
    __tablename__ = 'web_sessions'
    digest: Mapped[str] = col(String(64), primary_key=True)
    csrf: Mapped[str] = col(String(64))
    user_id: Mapped[int | None] = col(ForeignKey('users.id'), index=True)
    created_at: Mapped[datetime] = col(DateTime, default=utcnow)
    last_seen: Mapped[datetime] = col(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = col(DateTime, index=True)
    user: Mapped[User | None] = relationship()


class LoginWindow(Base):
    __tablename__ = 'login_windows'
    bucket: Mapped[str] = col(String(64), primary_key=True)
    attempts: Mapped[int] = col(Integer)
    started_at: Mapped[datetime] = col(DateTime, index=True)


class Audit(Base):
    __tablename__ = 'audit_log'
    id: Mapped[int] = col(primary_key=True)
    at: Mapped[datetime] = col(DateTime, index=True, default=utcnow)
    actor_id: Mapped[int | None] = col(ForeignKey('users.id'))
    source: Mapped[str] = col(String(96))
    action: Mapped[str] = col(String(64), index=True)
    target: Mapped[str] = col(String(190))
    detail: Mapped[str] = col(Text, default='')
    actor: Mapped[User | None] = relationship()


class Asset(Base):
    __tablename__ = 'assets'
    __table_args__ = (CheckConstraint('warranty_end >= purchased_on'),)
    id: Mapped[int] = col(primary_key=True)
    code: Mapped[str] = col(String(48), unique=True)
    name: Mapped[str] = col(String(100))
    kind: Mapped[str] = col(String(24), index=True)
    serial: Mapped[str] = col(String(100), unique=True)
    location: Mapped[str] = col(String(120))
    assignee_id: Mapped[int | None] = col(ForeignKey('users.id'), index=True)
    purchased_on: Mapped[date] = col(Date)
    warranty_end: Mapped[date] = col(Date)
    status: Mapped[str] = col(String(20), index=True)
    remote_id: Mapped[str | None] = col(String(16), unique=True)
    created_at: Mapped[datetime] = col(DateTime, default=utcnow)
    assignee: Mapped[User | None] = relationship()


class AssetEvent(Base):
    __tablename__ = 'asset_events'
    id: Mapped[int] = col(primary_key=True)
    at: Mapped[datetime] = col(DateTime, default=utcnow)
    asset_id: Mapped[int] = col(ForeignKey('assets.id'), index=True)
    actor_id: Mapped[int | None] = col(ForeignKey('users.id'))
    note: Mapped[str] = col(Text)
    actor: Mapped[User | None] = relationship()


class Ticket(Base):
    __tablename__ = 'tickets'
    __table_args__ = (CheckConstraint("status in ('new','in_progress','resolved')"),)
    id: Mapped[int] = col(primary_key=True)
    subject: Mapped[str] = col(String(140))
    description: Mapped[str] = col(Text)
    priority: Mapped[str] = col(String(16))
    status: Mapped[str] = col(String(20), default='new', index=True)
    asset_id: Mapped[int | None] = col(ForeignKey('assets.id'), index=True)
    owner_id: Mapped[int] = col(ForeignKey('users.id'), index=True)
    technician_id: Mapped[int | None] = col(ForeignKey('users.id'), index=True)
    created_at: Mapped[datetime] = col(DateTime, default=utcnow, index=True)
    resolved_at: Mapped[datetime | None] = col(DateTime)
    asset: Mapped[Asset | None] = relationship()
    owner: Mapped[User] = relationship(foreign_keys=[owner_id])
    technician: Mapped[User | None] = relationship(foreign_keys=[technician_id])


class TicketImage(Base):
    __tablename__ = 'ticket_images'
    ticket_id: Mapped[int] = col(ForeignKey('tickets.id'), primary_key=True)
    image: Mapped[bytes] = col(LargeBinary, deferred=True)


class TicketEvent(Base):
    __tablename__ = 'ticket_events'
    id: Mapped[int] = col(primary_key=True)
    ticket_id: Mapped[int] = col(ForeignKey('tickets.id'), index=True)
    actor_id: Mapped[int | None] = col(ForeignKey('users.id'))
    kind: Mapped[str] = col(String(32))
    message: Mapped[str] = col(Text)
    at: Mapped[datetime] = col(DateTime, default=utcnow)
    actor: Mapped[User | None] = relationship()


class Pairing(Base):
    __tablename__ = 'client_pairings'
    asset_id: Mapped[int] = col(ForeignKey('assets.id'), primary_key=True)
    employee_id: Mapped[int] = col(ForeignKey('users.id'))
    token_hash: Mapped[str | None] = col(String(64), unique=True)
    created_at: Mapped[datetime] = col(DateTime, default=utcnow)
    last_seen: Mapped[datetime | None] = col(DateTime)
    hostname: Mapped[str | None] = col(String(100))
    cpu_percent: Mapped[float | None] = col(Float)
    memory_percent: Mapped[float | None] = col(Float)
    memory_gib: Mapped[float | None] = col(Float)
    disk_free_gib: Mapped[float | None] = col(Float)
    disk_total_gib: Mapped[float | None] = col(Float)
    sent_mib: Mapped[float | None] = col(Float)
    received_mib: Mapped[float | None] = col(Float)
    asset: Mapped[Asset] = relationship()
    employee: Mapped[User] = relationship()


class Announcement(Base):
    __tablename__ = 'announcements'
    id: Mapped[int] = col(primary_key=True)
    title: Mapped[str] = col(String(120))
    message: Mapped[str] = col(Text)
    author_id: Mapped[int] = col(ForeignKey('users.id'))
    created_at: Mapped[datetime] = col(DateTime, default=utcnow)
    through: Mapped[date] = col(Date)
    active: Mapped[bool] = col(Boolean, default=True)


class Printer(Base):
    __tablename__ = 'printers'
    asset_id: Mapped[int] = col(ForeignKey('assets.id'), primary_key=True)
    address: Mapped[str] = col(String(15), unique=True)
    device_index: Mapped[int] = col(Integer)
    tray_index: Mapped[int] = col(Integer)
    supply_index: Mapped[int] = col(Integer)
    checked_at: Mapped[datetime | None] = col(DateTime)
    state: Mapped[str] = col(String(24), default='pending')
    toner: Mapped[int | None] = col(Integer)
    paper: Mapped[int | None] = col(Integer)
    asset: Mapped[Asset] = relationship()


class StockItem(Base):
    __tablename__ = 'stock_items'
    __table_args__ = (CheckConstraint('quantity >= 0 AND minimum >= 0'),)
    id: Mapped[int] = col(primary_key=True)
    sku: Mapped[str] = col(String(48), unique=True)
    name: Mapped[str] = col(String(90))
    category: Mapped[str] = col(String(16))
    quantity: Mapped[int] = col(Integer, default=0)
    minimum: Mapped[int] = col(Integer)


class Movement(Base):
    __tablename__ = 'stock_movements'
    __table_args__ = (CheckConstraint('delta <> 0'),)
    id: Mapped[int] = col(primary_key=True)
    item_id: Mapped[int] = col(ForeignKey('stock_items.id'), index=True)
    asset_id: Mapped[int | None] = col(ForeignKey('assets.id'))
    actor_id: Mapped[int] = col(ForeignKey('users.id'))
    delta: Mapped[int] = col(Integer)
    note: Mapped[str] = col(String(240))
    at: Mapped[datetime] = col(DateTime, default=utcnow)
    item: Mapped[StockItem] = relationship()
    asset: Mapped[Asset | None] = relationship()
    actor: Mapped[User] = relationship()


class Maintenance(Base):
    __tablename__ = 'maintenance'
    id: Mapped[int] = col(primary_key=True)
    asset_id: Mapped[int] = col(ForeignKey('assets.id'), index=True)
    description: Mapped[str] = col(String(240))
    scheduled_on: Mapped[date] = col(Date, index=True)
    remind_days: Mapped[int] = col(Integer)
    technician_id: Mapped[int] = col(ForeignKey('users.id'))
    finished_at: Mapped[datetime | None] = col(DateTime)
    result: Mapped[str | None] = col(Text)
    asset: Mapped[Asset] = relationship()
    technician: Mapped[User] = relationship()


class RemoteConsent(Base):
    __tablename__ = 'remote_consents'
    __table_args__ = (CheckConstraint("state in ('pending','approved','denied','cancelled','expired','launched','closed')"),)
    id: Mapped[int] = col(primary_key=True)
    ticket_id: Mapped[int] = col(ForeignKey('tickets.id'), index=True)
    asset_id: Mapped[int] = col(ForeignKey('assets.id'))
    employee_id: Mapped[int] = col(ForeignKey('users.id'))
    technician_id: Mapped[int] = col(ForeignKey('users.id'))
    state: Mapped[str] = col(String(20), index=True, default='pending')
    # Only one active authorization may exist per ticket. NULL releases the slot.
    open_ticket: Mapped[int | None] = col(Integer, unique=True)
    requested_at: Mapped[datetime] = col(DateTime, default=utcnow)
    valid_until: Mapped[datetime] = col(DateTime)
    decision_at: Mapped[datetime | None] = col(DateTime)
    launched_at: Mapped[datetime | None] = col(DateTime)
    closed_at: Mapped[datetime | None] = col(DateTime)
    outcome: Mapped[str | None] = col(String(400))
    ticket: Mapped[Ticket] = relationship()
    asset: Mapped[Asset] = relationship()
    technician: Mapped[User] = relationship(foreign_keys=[technician_id])
    employee: Mapped[User] = relationship(foreign_keys=[employee_id])
