"""Session factory and engine-specific operations. No global database connection."""
from collections.abc import Iterator
import os
from pathlib import Path
import secrets
import sqlite3
from fastapi import Request
from sqlalchemy import URL, create_engine, event, inspect
from sqlalchemy.orm import Session, sessionmaker

from .models import Base
from .settings import Settings, utcnow


class Store:
    def __init__(self, settings: Settings):
        self.settings = settings
        if settings.database_url:
            self.engine = create_engine(settings.database_url, pool_pre_ping=True)
        else:
            url = URL.create('sqlite', database=str(settings.sqlite_path))
            self.engine = create_engine(url, connect_args={'check_same_thread': False, 'timeout': 15})

            @event.listens_for(self.engine, 'connect')
            def configure(connection, _record):
                connection.execute('PRAGMA foreign_keys=ON')
                connection.execute('PRAGMA busy_timeout=15000')
                connection.execute('PRAGMA journal_mode=WAL')
                connection.execute('PRAGMA synchronous=FULL')

        self.sessions = sessionmaker(bind=self.engine, expire_on_commit=False)

    def create(self):
        self.settings.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        Base.metadata.create_all(self.engine)

    def ensure_ready(self):
        if not self.settings.database_url and not self.settings.sqlite_path.is_file():
            raise RuntimeError('Run python -m server.cli init first.')
        if not inspect(self.engine).has_table('users'):
            raise RuntimeError('The database is not initialized. Run python -m server.cli init.')

    def backup(self) -> Path:
        """Take a consistent SQLite online snapshot, including uncheckpointed WAL pages."""
        if self.settings.database_url:
            raise ValueError('For PostgreSQL use pg_dump and your server backup policy.')
        source = self.settings.sqlite_path
        if not source.is_file():
            raise FileNotFoundError('SQLite is not initialized.')
        directory = self.settings.data_dir / 'backups'
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        name = f'sanad-{utcnow():%Y%m%d-%H%M%S}-{secrets.token_hex(5)}.db'
        dest = directory / name
        staging = dest.with_suffix('.part')
        staging.touch(mode=0o600, exist_ok=False)
        try:
            src = sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)
            try:
                out = sqlite3.connect(staging)
                try:
                    src.backup(out, pages=256)
                    # A restored snapshot must never re-enable a browser session.
                    out.execute('DELETE FROM web_sessions')
                    out.commit()
                    if out.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                        raise RuntimeError('Snapshot integrity check failed.')
                finally:
                    out.close()
            finally:
                src.close()
            os.replace(staging, dest)
        finally:
            staging.unlink(missing_ok=True)
        return dest


def get_db(request: Request) -> Iterator[Session]:
    with request.app.state.store.sessions() as session:
        yield session
