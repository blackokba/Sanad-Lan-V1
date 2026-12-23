"""Read deployment settings without reading secrets from the source tree."""
from dataclasses import dataclass
from datetime import datetime, timezone
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

PACKAGE = Path(__file__).resolve().parent
ROOT = PACKAGE.parent
UPLOAD_LIMIT = 4 * 1024 * 1024
REQUEST_LIMIT = 5 * 1024 * 1024
OFFLINE_MINUTES = 5
LOW_DISK_PERCENT = 10
POLL_SECONDS = 300


def utcnow() -> datetime:
    """Persist naive UTC timestamps across SQLite and PostgreSQL."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    base_url: str = 'http://127.0.0.1:8000'
    database_url: str | None = None
    timezone_name: str = 'UTC'
    polling: bool = True

    def __post_init__(self):
        if self.data_dir.resolve().is_relative_to((PACKAGE / 'static').resolve()):
            raise ValueError('Choose a private SANAD_DATA directory outside server/static.')
        parsed = urlsplit(self.base_url)
        if not parsed.hostname or not re.fullmatch(r'[a-z0-9.-]+(:[0-9]{1,5})?', parsed.netloc):
            raise ValueError('Set SANAD_BASE_URL to a valid lower-case origin without credentials.')
        if parsed.port == 0 or parsed.path or parsed.query or parsed.fragment:
            raise ValueError('Use a site origin, not a URL with a path.')
        if parsed.scheme != 'https' and not (parsed.scheme == 'http' and parsed.hostname in {'localhost', '127.0.0.1'}):
            raise ValueError('HTTPS is required outside the loopback development environment.')
        if self.database_url and not self.database_url.startswith('postgresql+psycopg://'):
            raise ValueError('SANAD_DATABASE_URL accepts postgresql+psycopg URLs only. Unset it for SQLite.')
        ZoneInfo(self.timezone_name)

    @classmethod
    def from_env(cls):
        return cls(
            data_dir=Path(os.getenv('SANAD_DATA', ROOT / 'var')).expanduser().resolve(),
            base_url=os.getenv('SANAD_BASE_URL', 'http://127.0.0.1:8000').strip().rstrip('/'),
            database_url=os.getenv('SANAD_DATABASE_URL') or None,
            timezone_name=os.getenv('SANAD_TIMEZONE', 'UTC'),
        )

    @property
    def secure(self):
        return self.base_url.startswith('https://')

    @property
    def cookie_name(self):
        return '__Host-sanad' if self.secure else 'sanad-local'

    @property
    def host(self):
        return urlsplit(self.base_url).netloc

    @property
    def sqlite_path(self):
        return self.data_dir / 'sanad.db'

    def localtime(self, value: datetime) -> datetime:
        return value.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(self.timezone_name))

    def today(self):
        return self.localtime(utcnow()).date()
